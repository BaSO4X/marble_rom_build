/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Moves the LE Audio send timer later within its interval.
 *
 * The timer advances on a fixed grid: each tick adds the period to the time
 * the next one is due. Adding a little more than the period, once, slides
 * every later tick along with it, which is the only way to change where a
 * send lands relative to the controller's transmission anchor.
 *
 * Only the timer the LE source registered is touched, and only forward:
 * shortening an interval could put two sends in one window. Asking for less
 * than is already applied therefore slides the rest of the way round, which
 * comes to the same place, since a full period of shift returns to the start.
 *
 * The hooks are installed only when one of the two properties below is set
 * for a starting Bluetooth process, but once installed they follow the
 * properties while a stream runs: measuring the latency a phase produces
 * takes seconds, and a stream lasts minutes.
 *
 * A fixed shift is of no use on its own. It is measured from the grid the
 * stack happened to start on, and that starting point is drawn afresh for
 * every stream, so the value that was right for one stream means nothing
 * for the next. What a fixed shift is good for is measuring: the response
 * is monotone over a window about three milliseconds wide and falls off a
 * cliff past it, which is exactly the shape a search can walk. Hence the
 * automatic mode, which walks it.
 */

#pragma once

#include <cstdint>

#include "hook_context.h"

namespace le_phase_shift {

// Largest shift worth asking for: a period is 10 ms and a full period of
// shift is no shift at all.
constexpr uint32_t kMaxShiftUs = 9999;

// The properties, parsed. Unset, malformed or out of range read as zero.
uint32_t ReadRequestedShift();
bool ReadAutomatic();

// Microseconds to slide the grid by, in force until it is set again.
void SetRequestedShift(uint32_t microseconds);

// Hunt for a phase instead of holding the one that was asked for. The
// requested shift becomes the starting point and the search owns it after.
void SetAutomatic(bool automatic);

}  // namespace le_phase_shift

extern "C" {
// The LE source is registering or cancelling its timer; both also perform the
// `add x0, x19, #0x18` they replaced.
uint64_t le_phase_timer_started(hook::Context* context);
uint64_t le_phase_timer_stopped(hook::Context* context);
// RunTask has computed when the next tick is due and is about to store it.
uint64_t le_phase_next_tick(hook::Context* context);
}
