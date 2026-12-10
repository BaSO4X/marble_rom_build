/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef _DSI_DISPLAY_LEGACY_ALS_H_
#define _DSI_DISPLAY_LEGACY_ALS_H_

#include "dsi_display_mi.h"

void dsi_legacy_als_init(struct dsi_display *display);
void dsi_legacy_als_deinit(struct dsi_display *display);
void dsi_legacy_als_notify(struct dsi_display *display,
			  enum dsi_display_mi_state state, u32 value);

#endif

