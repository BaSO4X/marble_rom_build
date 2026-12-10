/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _DSI_DISPLAY_LEGACY_ALS_ABI_H_
#define _DSI_DISPLAY_LEGACY_ALS_ABI_H_

#include <linux/ioctl.h>
#include <linux/types.h>

/* Subset of the stock mi_disp.h used to report primary-panel state. */
enum legacy_als_type {
	LEGACY_ALS_POWER = 0,
	LEGACY_ALS_FPS = 4,
	LEGACY_ALS_CLONE = 5,
	LEGACY_ALS_DBV = 6,
	LEGACY_ALS_EVENT_COUNT = 13,
};

struct legacy_als_request {
	__u32 flag;
	__u32 display;
	__u32 type;
};

struct legacy_als_event {
	__s32 display;
	__u32 type;
	__u32 length;
	__u32 value;
};

#define LEGACY_ALS_REGISTER _IOW('D', 0x07, struct legacy_als_request)
#define LEGACY_ALS_DEREGISTER _IOW('D', 0x08, struct legacy_als_request)

static inline int legacy_als_supported(unsigned int type)
{
	return type == LEGACY_ALS_POWER || type == LEGACY_ALS_FPS ||
	       type == LEGACY_ALS_CLONE || type == LEGACY_ALS_DBV;
}

static inline struct legacy_als_event legacy_als_event(unsigned int type,
						      __u32 value)
{
	return (struct legacy_als_event) {
		.display = 0,
		.type = type,
		.length = sizeof(struct legacy_als_event),
		.value = value,
	};
}

#endif

