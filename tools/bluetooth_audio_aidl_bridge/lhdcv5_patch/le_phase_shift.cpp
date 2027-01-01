/*
 * SPDX-License-Identifier: Apache-2.0
 */

#define LOG_TAG "LhdcLePhase"

#include "le_phase_shift.h"

#include <android/log.h>
#include <sys/system_properties.h>

#include <atomic>
#include <cstdlib>
#include <cstring>

#include "bluetooth_jni_profile.h"
#include "le_phase.h"

namespace le_phase_shift {
namespace {

// Donor registers at the three patched instructions.
constexpr size_t kObjectRegister = 19;  // source at start/stop, timer at tick
constexpr size_t kResultRegister = 0;   // what the replaced `add` produced
constexpr size_t kDueRegister = 8;      // when RunTask wants the next tick

constexpr char kProperty[] = "bluetooth.marble.le_phase_shift_us";
constexpr char kAutoProperty[] = "bluetooth.marble.le_phase_auto";
// The grid is 10 ms, so this looks at the properties about once a second.
constexpr uint32_t kPollTicks = 100;
// Spread over several ticks: one long interval would hand the encoder a
// burst of PCM to catch up on.
constexpr uint32_t kStepPerTickUs = 1000;

// The search. Measured on marble: the share of packets that miss their own
// ISO event runs from about 4 % at the best phase to 99 % at the worst, with
// a usable window around three milliseconds wide.
constexpr uint32_t kGoodEnoughPerMille = 150;
// Between the two the phase is left alone. Without that gap a stream whose
// best phase sits near the target trips the search on half its windows, and
// the grid walks the whole period a step at a time.
constexpr uint32_t kBadEnoughPerMille = 350;
// One step, then a measurement covering both streams before the next. The
// report window is about ten seconds, so this is comfortably longer.
constexpr uint32_t kActTicks = 1500;
// Fine enough to stop well short of the cliff, coarse enough to cross a
// period in a reasonable number of windows.
constexpr uint32_t kSearchStepUs = 500;
// One period at that step, after which every phase has been tried.
constexpr uint32_t kStepsPerSweep = 20;
// A sweep that found nothing good sits on its best phase this long before
// trying again, rather than walking the grid for ever.
constexpr uint32_t kParkWindows = 30;
// Smaller than this and a step has not really bought anything; the windows
// themselves vary by a few per mille.
constexpr uint32_t kProgressPerMille = 30;
// Windows of their own vary by a few tens per mille, so one that fails to
// improve means nothing; two in a row mean the descent is over.
constexpr uint32_t kStallWindows = 2;
// Past this share of packets landing further than one extra interval the
// link is the problem, not the phase: retransmissions push packets wherever
// the grid sits. Measured on marble, a bad phase at good range puts about
// 50 per mille out there; carrying the earphones downstairs put 250 to 350.
constexpr uint32_t kLinkTroublePerMille = 150;

// The timer the LE source registered, and nothing else. Published by the
// start hook on the source's own thread and read by RunTask on the timer
// thread, so it is atomic; zero means no shift applies to anyone.
std::atomic<uintptr_t> g_timer;
// What the knob says, and how much of it is still to be applied.
std::atomic<uint32_t> g_requested_us;
std::atomic<uint32_t> g_pending_us;
// What the knob said when the shift now pending was worked out.
std::atomic<uint32_t> g_honoured_us;
// Ticks since the properties were last read, and since the search last
// acted. Timer thread only.
uint32_t g_ticks_since_poll;
uint32_t g_ticks_since_act;

std::atomic<bool> g_automatic;
// The search's state. Timer thread only.
bool g_hunting;
uint32_t g_stalled;
uint32_t g_steps_taken;
uint32_t g_best_per_mille;
uint32_t g_best_us;
uint32_t g_parked_windows;
bool g_parked;

// Turns a new request into more work for the stepper. The grid is circular,
// so a smaller request is reached by going forward the rest of the way.
void Honour(uint64_t period) {
  const uint32_t requested = g_requested_us.load(std::memory_order_relaxed);
  const uint32_t honoured = g_honoured_us.load(std::memory_order_relaxed);
  if (requested == honoured) return;
  const uint32_t span = period != 0 ? static_cast<uint32_t>(period) : 1;
  const uint32_t forward = (requested % span + span - honoured % span) % span;
  g_honoured_us.store(requested, std::memory_order_relaxed);
  if (forward != 0) g_pending_us.fetch_add(forward, std::memory_order_relaxed);
  __android_log_print(ANDROID_LOG_INFO, LOG_TAG,
                      "shift now %u us, sliding %u us further", requested,
                      forward);
}

void RestartSearch() {
  g_hunting = false;
  g_steps_taken = 0;
  g_stalled = 0;
  g_best_per_mille = 1001;  // worse than any share, so the first one wins
  g_best_us = g_requested_us.load(std::memory_order_relaxed);
  g_parked_windows = 0;
  g_parked = false;
  g_ticks_since_act = 0;
}

void Step() {
  const uint32_t next =
      (g_requested_us.load(std::memory_order_relaxed) + kSearchStepUs) %
      (kMaxShiftUs + 1);
  SetRequestedShift(next);
  ++g_steps_taken;
}

void Settle(uint32_t per_mille) {
  g_hunting = false;
  g_steps_taken = 0;
  g_stalled = 0;
  __android_log_print(ANDROID_LOG_INFO, LOG_TAG,
                      "settling on %u us at %u per mille late",
                      g_requested_us.load(std::memory_order_relaxed),
                      per_mille);
}

// One window's worth of evidence. The grid only ever moves forward, so a
// search that overshoots keeps going and comes round again.
void Search(uint32_t per_mille, uint32_t far_per_mille) {
  if (far_per_mille > kLinkTroublePerMille) {
    // Nothing to be gained and a grid to be walked for nothing.
    return;
  }
  const uint32_t best_before = g_best_per_mille;
  if (per_mille < g_best_per_mille) {
    g_best_per_mille = per_mille;
    g_best_us = g_requested_us.load(std::memory_order_relaxed);
  }

  if (!g_hunting) {
    if (g_parked && ++g_parked_windows < kParkWindows) return;
    g_parked = false;
    // A phase that is merely unremarkable is left alone. Chasing one on
    // marble means stepping on half the windows, because the worse of the
    // two streams sits near the target even at its best.
    if (per_mille <= kBadEnoughPerMille) return;
    g_hunting = true;
    g_steps_taken = 0;
    g_best_per_mille = per_mille;
    g_best_us = g_requested_us.load(std::memory_order_relaxed);
    g_stalled = 0;
    Step();
    return;
  }

  if (per_mille <= kGoodEnoughPerMille) {
    Settle(per_mille);
    return;
  }
  if (g_steps_taken >= kStepsPerSweep) {
    // Every phase has been tried and none was good enough; sit on the least
    // bad rather than walking the grid for ever.
    __android_log_print(ANDROID_LOG_INFO, LOG_TAG,
                        "no phase was good; parking on %u us at %u per mille",
                        g_best_us, g_best_per_mille);
    SetRequestedShift(g_best_us);
    g_hunting = false;
    g_parked = true;
    g_parked_windows = 0;
    return;
  }
  if (per_mille + kProgressPerMille < best_before) {
    // Still descending, so keep going even once the share is unremarkable;
    // the band says when to start looking, not where to stop.
    g_stalled = 0;
    Step();
    return;
  }
  if (g_best_per_mille <= kBadEnoughPerMille &&
      per_mille > g_best_per_mille + 2 * kProgressPerMille) {
    // The step walked off a phase that was working. That phase is behind
    // us, and the way back is forward round the rest of the period.
    SetRequestedShift(g_best_us);
    Settle(g_best_per_mille);
    return;
  }
  if (per_mille > kBadEnoughPerMille) {
    // Nothing worth keeping has been seen yet, and deep in a bad phase one
    // step moves nothing measurable: at 99 % late the first few steps all
    // read 99 %. Stopping for want of progress here would park on the worst
    // phase there is, so keep walking.
    Step();
    return;
  }
  if (++g_stalled < kStallWindows) {
    // Windows vary by a few tens per mille on their own, so one that fails
    // to improve is not evidence that the descent is over.
    Step();
    return;
  }
  SetRequestedShift(g_best_us);
  Settle(g_best_per_mille);
}

}  // namespace

uint32_t ReadRequestedShift() {
  char value[PROP_VALUE_MAX] = {};
  if (__system_property_get(kProperty, value) <= 0) return 0;
  char* end = nullptr;
  const unsigned long shift = std::strtoul(value, &end, 10);
  if (end == value || *end != '\0' || shift > kMaxShiftUs) {
    // Once per poll would be a steady drip; a few lines say enough.
    static uint32_t complaints;
    if (complaints < 3) {
      ++complaints;
      __android_log_print(ANDROID_LOG_WARN, LOG_TAG, "ignoring %s=%s",
                          kProperty, value);
    }
    return 0;
  }
  return static_cast<uint32_t>(shift);
}

bool ReadAutomatic() {
  char value[PROP_VALUE_MAX] = {};
  if (__system_property_get(kAutoProperty, value) <= 0) return false;
  return value[0] == '1' && value[1] == '\0';
}

void SetRequestedShift(uint32_t microseconds) {
  g_requested_us.store(microseconds, std::memory_order_relaxed);
}

void SetAutomatic(bool automatic) {
  g_automatic.store(automatic, std::memory_order_relaxed);
}

}  // namespace le_phase_shift

extern "C" uint64_t le_phase_timer_started(hook::Context* context) {
  const uintptr_t timer =
      context->x[le_phase_shift::kObjectRegister] +
      bluetooth_jni_profile::kLePhaseTimerOffset;
  context->x[le_phase_shift::kResultRegister] = timer;
  le_phase_shift::g_timer.store(timer, std::memory_order_release);
  // A fresh stream draws a fresh phase, so the whole shift is owed again.
  const uint32_t requested =
      le_phase_shift::g_requested_us.load(std::memory_order_relaxed);
  le_phase_shift::g_honoured_us.store(requested, std::memory_order_relaxed);
  le_phase_shift::g_pending_us.store(requested, std::memory_order_relaxed);
  le_phase_shift::RestartSearch();
  if (requested != 0) {
    __android_log_print(ANDROID_LOG_INFO, LOG_TAG,
                        "send timer %zx registered, sliding it %u us later",
                        static_cast<size_t>(timer), requested);
  }
  return hook::kContinue0;
}

extern "C" uint64_t le_phase_timer_stopped(hook::Context* context) {
  const uintptr_t timer =
      context->x[le_phase_shift::kObjectRegister] +
      bluetooth_jni_profile::kLePhaseTimerOffset;
  context->x[le_phase_shift::kResultRegister] = timer;
  uintptr_t registered = timer;
  le_phase_shift::g_timer.compare_exchange_strong(registered, 0,
                                                  std::memory_order_release,
                                                  std::memory_order_relaxed);
  return hook::kContinue0;
}

extern "C" uint64_t le_phase_next_tick(hook::Context* context) {
  const uintptr_t timer = context->x[le_phase_shift::kObjectRegister];
  uint64_t due = context->x[le_phase_shift::kDueRegister];

  if (timer == le_phase_shift::g_timer.load(std::memory_order_acquire)) {
    uint64_t period = 0;
    std::memcpy(&period,
                reinterpret_cast<const void*>(
                    timer + bluetooth_jni_profile::kLePhasePeriodOffset),
                sizeof(period));
    if (++le_phase_shift::g_ticks_since_poll >= le_phase_shift::kPollTicks) {
      le_phase_shift::g_ticks_since_poll = 0;
      le_phase_shift::SetAutomatic(le_phase_shift::ReadAutomatic());
      if (!le_phase_shift::g_automatic.load(std::memory_order_relaxed)) {
        le_phase_shift::SetRequestedShift(le_phase_shift::ReadRequestedShift());
      }
    }
    if (le_phase_shift::g_automatic.load(std::memory_order_relaxed) &&
        ++le_phase_shift::g_ticks_since_act >= le_phase_shift::kActTicks) {
      // The search owns the shift here, so the knob is left alone. Taking
      // the measurement this rarely is what makes each reading cover both
      // streams and a whole window since the last step.
      le_phase_shift::g_ticks_since_act = 0;
      uint32_t per_mille = 0;
      uint32_t far_per_mille = 0;
      if (le_phase::TakeWorstLateShare(&per_mille, &far_per_mille)) {
        le_phase_shift::Search(per_mille, far_per_mille);
      }
    }
    // Two relaxed loads when nothing has changed, which is almost always.
    le_phase_shift::Honour(period);

    uint32_t pending =
        le_phase_shift::g_pending_us.load(std::memory_order_relaxed);
    if (pending != 0) {
      const uint32_t cap = le_phase_shift::kStepPerTickUs;
      uint32_t step = pending < cap ? pending : cap;
      // A step as long as the period would skip a tick outright.
      if (period != 0 && step >= period) step = static_cast<uint32_t>(period - 1);
      if (le_phase_shift::g_pending_us.compare_exchange_strong(
              pending, pending - step, std::memory_order_relaxed)) {
        due += step;
      }
    }
  }

  std::memcpy(reinterpret_cast<void*>(
                  timer + bluetooth_jni_profile::kLePhaseExpectedOffset),
              &due, sizeof(due));
  return hook::kContinue0;
}
