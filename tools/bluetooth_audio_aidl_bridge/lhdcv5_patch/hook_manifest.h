/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Each hook records a stable identifier in its own section so the ELF audit
 * can tell which hooks a companion was built with. Keying that check on log
 * messages instead would break the moment someone rewords one.
 *
 * `retain` keeps the entry through --gc-sections; nothing references it.
 */

#pragma once

#define LHDC_DECLARE_HOOK(id)                                             \
  __attribute__((used, retain, section("lhdc.hooks")))                    \
  static const char kLhdcHookId_##id[] = #id
