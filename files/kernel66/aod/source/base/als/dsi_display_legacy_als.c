// SPDX-License-Identifier: GPL-2.0-only
/* Read-only event delivery for Marble's stock ambient-light HAL. */
#include <linux/cdev.h>
#include <linux/compat.h>
#include <linux/fs.h>
#include <linux/module.h>
#include <linux/poll.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>

#include "dsi_display.h"
#include "dsi_display_legacy_als.h"
#include "dsi_display_legacy_als_abi.h"

#define EVENT_DEPTH 32

struct als_client {
	struct list_head link;
	wait_queue_head_t wait;
	struct mutex read_lock;
	unsigned long subscriptions;
	bool closed;
	unsigned int head;
	unsigned int tail;
	struct legacy_als_event events[EVENT_DEPTH];
};

struct als_source {
	u32 values[LEGACY_ALS_EVENT_COUNT];
	unsigned long valid;
};

static DEFINE_SPINLOCK(event_lock);
static DEFINE_MUTEX(als_lifecycle_lock);
static LIST_HEAD(clients);
static struct als_source source;
static struct dsi_display *primary;

static void push_event(struct als_client *client, unsigned int type, u32 value)
{
	/* Drop the oldest event when a client falls behind. */
	if (client->tail - client->head == EVENT_DEPTH)
		client->head++;
	client->events[client->tail++ % EVENT_DEPTH] = legacy_als_event(type, value);
	wake_up_interruptible(&client->wait);
}

static void publish_locked(unsigned int type, u32 value)
{
	struct als_client *client;

	if (test_bit(type, &source.valid) && source.values[type] == value)
		return;
	set_bit(type, &source.valid);
	source.values[type] = value;
	list_for_each_entry(client, &clients, link)
		if (test_bit(type, &client->subscriptions))
			push_event(client, type, value);
}

static int als_open(struct inode *inode, struct file *file)
{
	struct als_client *client = kzalloc(sizeof(*client), GFP_KERNEL);
	unsigned long flags;

	if (!client)
		return -ENOMEM;
	mutex_init(&client->read_lock);
	init_waitqueue_head(&client->wait);
	spin_lock_irqsave(&event_lock, flags);
	if (!primary) {
		spin_unlock_irqrestore(&event_lock, flags);
		kfree(client);
		return -ENODEV;
	}
	list_add_tail(&client->link, &clients);
	file->private_data = client;
	spin_unlock_irqrestore(&event_lock, flags);
	return nonseekable_open(inode, file);
}

static int als_release(struct inode *inode, struct file *file)
{
	struct als_client *client = file->private_data;
	unsigned long flags;

	spin_lock_irqsave(&event_lock, flags);
	list_del(&client->link);
	spin_unlock_irqrestore(&event_lock, flags);
	kfree(client);
	return 0;
}

static long als_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	struct als_client *client = file->private_data;
	struct legacy_als_request req;
	unsigned long flags;
	long ret = 0;

	if (cmd != LEGACY_ALS_REGISTER && cmd != LEGACY_ALS_DEREGISTER)
		return -ENOTTY;
	if (copy_from_user(&req, (void __user *)arg, sizeof(req)))
		return -EFAULT;
	if (req.display != 0 || req.type >= LEGACY_ALS_EVENT_COUNT)
		return -EINVAL;
	if (!legacy_als_supported(req.type))
		return -EOPNOTSUPP;

	spin_lock_irqsave(&event_lock, flags);
	if (client->closed) {
		ret = -ENODEV;
	} else if (cmd == LEGACY_ALS_DEREGISTER) {
		clear_bit(req.type, &client->subscriptions);
	} else if (!test_and_set_bit(req.type, &client->subscriptions) &&
		   test_bit(req.type, &source.valid)) {
		push_event(client, req.type, source.values[req.type]);
	}
	spin_unlock_irqrestore(&event_lock, flags);
	return ret;
}

static bool als_ready(struct als_client *client)
{
	unsigned long flags;
	bool ready;

	spin_lock_irqsave(&event_lock, flags);
	ready = client->head != client->tail || client->closed;
	spin_unlock_irqrestore(&event_lock, flags);
	return ready;
}

static ssize_t als_read(struct file *file, char __user *buf, size_t count,
			loff_t *pos)
{
	struct als_client *client = file->private_data;
	struct legacy_als_event event;
	unsigned long flags;
	unsigned int head;
	ssize_t done = 0;
	int ret;

	if (!count)
		return 0;
	if (count < sizeof(event))
		return -EINVAL;
	ret = mutex_lock_interruptible(&client->read_lock);
	if (ret)
		return ret;
	while (count - done >= sizeof(event)) {
		spin_lock_irqsave(&event_lock, flags);
		if (client->head == client->tail) {
			bool removed = client->closed;

			spin_unlock_irqrestore(&event_lock, flags);
			if (done || removed)
				break;
			if (file->f_flags & O_NONBLOCK) {
				done = -EAGAIN;
				break;
			}
			ret = wait_event_interruptible(client->wait, als_ready(client));
			if (ret) {
				done = ret;
				break;
			}
			continue;
		}
		head = client->head;
		event = client->events[head % EVENT_DEPTH];
		spin_unlock_irqrestore(&event_lock, flags);
		if (copy_to_user(buf + done, &event, sizeof(event))) {
			if (!done)
				done = -EFAULT;
			break;
		}
		spin_lock_irqsave(&event_lock, flags);
		if (client->head == head)
			client->head++;
		spin_unlock_irqrestore(&event_lock, flags);
		done += sizeof(event);
	}
	mutex_unlock(&client->read_lock);
	return done;
}

static __poll_t als_poll(struct file *file, poll_table *table)
{
	struct als_client *client = file->private_data;
	unsigned long flags;
	__poll_t mask = 0;

	poll_wait(file, &client->wait, table);
	spin_lock_irqsave(&event_lock, flags);
	if (client->head != client->tail)
		mask = EPOLLIN | EPOLLRDNORM;
	if (client->closed)
		mask |= EPOLLHUP;
	spin_unlock_irqrestore(&event_lock, flags);
	return mask;
}

static const struct file_operations als_fops = {
	.owner = THIS_MODULE,
	.open = als_open,
	.release = als_release,
	.read = als_read,
	.poll = als_poll,
	.unlocked_ioctl = als_ioctl,
#ifdef CONFIG_COMPAT
	.compat_ioctl = compat_ptr_ioctl,
#endif
	.llseek = no_llseek,
};

/*
 * Android's stock ueventd selects /dev/mi_display by SUBSYSTEM, not by
 * the misc device's DEVNAME. Match the stock class and name.
 */
static struct class *als_class;
static struct cdev als_cdev;
static dev_t als_devt;

static int als_create_device(void)
{
	struct device *device;
	int rc;

	rc = alloc_chrdev_region(&als_devt, 0, 1, "disp_feature");
	if (rc)
		return rc;
	als_class = class_create("mi_display");
	if (IS_ERR(als_class)) {
		rc = PTR_ERR(als_class);
		goto release_number;
	}
	cdev_init(&als_cdev, &als_fops);
	als_cdev.owner = THIS_MODULE;
	rc = cdev_add(&als_cdev, als_devt, 1);
	if (rc)
		goto release_class;
	device = device_create(als_class, NULL, als_devt, NULL, "light_events");
	if (!IS_ERR(device))
		return 0;

	rc = PTR_ERR(device);
	cdev_del(&als_cdev);
release_class:
	class_destroy(als_class);
release_number:
	unregister_chrdev_region(als_devt, 1);
	return rc;
}

static void als_remove_device(void)
{
	device_destroy(als_class, als_devt);
	cdev_del(&als_cdev);
	class_destroy(als_class);
	unregister_chrdev_region(als_devt, 1);
}

void dsi_legacy_als_init(struct dsi_display *display)
{
	unsigned long flags;
	int ret;

	if (strcmp(display->display_type, "primary"))
		return;

	mutex_lock(&als_lifecycle_lock);
	if (primary)
		goto unlock;

	spin_lock_irqsave(&event_lock, flags);
	primary = display;
	memset(&source, 0, sizeof(source));
	publish_locked(LEGACY_ALS_POWER, SDE_MODE_DPMS_OFF);
	spin_unlock_irqrestore(&event_lock, flags);

	ret = als_create_device();
	if (ret) {
		spin_lock_irqsave(&event_lock, flags);
		primary = NULL;
		spin_unlock_irqrestore(&event_lock, flags);
		dev_warn(&display->pdev->dev, "could not register legacy ALS events: %d\n", ret);
	}
unlock:
	mutex_unlock(&als_lifecycle_lock);
}

void dsi_legacy_als_deinit(struct dsi_display *display)
{
	struct als_client *client;
	unsigned long flags;

	mutex_lock(&als_lifecycle_lock);
	if (primary != display)
		goto unlock;

	spin_lock_irqsave(&event_lock, flags);
	primary = NULL;
	list_for_each_entry(client, &clients, link) {
		client->subscriptions = 0;
		client->closed = true;
		wake_up_interruptible(&client->wait);
	}
	spin_unlock_irqrestore(&event_lock, flags);
	als_remove_device();
unlock:
	mutex_unlock(&als_lifecycle_lock);
}

void dsi_legacy_als_notify(struct dsi_display *display,
			  enum dsi_display_mi_state state, u32 value)
{
	unsigned long flags;

	spin_lock_irqsave(&event_lock, flags);
	if (display == primary) {
		switch (state) {
		case DSI_DISPLAY_MI_POWER:
			publish_locked(LEGACY_ALS_POWER, value);
			break;
		case DSI_DISPLAY_MI_FPS:
			publish_locked(LEGACY_ALS_FPS, value);
			break;
		case DSI_DISPLAY_MI_DBV:
			publish_locked(LEGACY_ALS_DBV, value);
			publish_locked(LEGACY_ALS_CLONE,
				       READ_ONCE(display->panel->bl_config.brightness));
			break;
		default:
			break;
		}
	}
	spin_unlock_irqrestore(&event_lock, flags);
}


