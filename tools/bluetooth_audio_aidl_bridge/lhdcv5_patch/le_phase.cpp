/*
 * SPDX-License-Identifier: Apache-2.0
 */

#define LOG_TAG "LhdcLePhase"

#include "le_phase.h"

#include <android/log.h>
#include <time.h>

#include <atomic>

namespace le_phase {
namespace {

// Two CIS carry a stereo pair; the spare slots cover a reconfiguration that
// moves a stream to a new object before the old one is reported.
constexpr size_t kSlots = 4;
// How many samples a report covers. A thousand is about ten seconds of a
// 100 SDU/s stream: short enough to follow a phase being moved, long enough
// for the mean to settle.
constexpr uint32_t kDefaultSamplesPerReport = 1000;
std::atomic<uint32_t> g_samples_per_report{kDefaultSamplesPerReport};
constexpr uint32_t kBuckets = 6;
// The controller pool is eight packets, so this never fills in practice; a
// stream that somehow outruns it stops being timed rather than mispairing.
constexpr uint32_t kRing = 32;

constexpr uint32_t kLatencyEdgeMs[] = {10, 15, 20, 25, 30};
constexpr uint32_t kLatencyBuckets = 6;
// A packet that clears its own ISO event is back well inside this; one that
// waits for the next event is an interval later. The gap between the two
// clusters is wide, so the exact line matters little.
constexpr uint32_t kLateThresholdMs = 25;
// Further than one extra interval: the link needed retransmissions, which
// no phase can help with.
constexpr uint32_t kFarThresholdMs = 32;

// The worst share seen since a controller last looked, and whether anything
// has been put there. Written by the completion threads, read by the timer
// thread.
std::atomic<uint32_t> g_late_per_mille;
std::atomic<uint32_t> g_far_per_mille;
std::atomic<bool> g_late_fresh;

struct Slot {
  std::atomic<uintptr_t> stream;

  // Written only by the stream's sender thread.
  uint32_t sends;
  uint32_t in_flight_total;
  uint32_t in_flight[kBuckets];

  // One send time per reserved packet. The sender publishes at head, the
  // completion thread consumes at tail: one producer and one consumer, so
  // the indices alone order it.
  std::atomic<uint32_t> head;
  std::atomic<uint32_t> tail;
  uint64_t sent_us[kRing];

  // Written only by the completion thread.
  uint32_t timed;
  uint32_t late;
  uint32_t far;
  uint64_t latency_total_ms;
  uint32_t latency_max_ms;
  uint32_t latency[kLatencyBuckets];
};

Slot g_slots[kSlots];

// Keep the worst a stream reported since a controller last looked.
void Raise(std::atomic<uint32_t>* worst, uint32_t share) {
  uint32_t seen = worst->load(std::memory_order_relaxed);
  while (share > seen &&
         !worst->compare_exchange_weak(seen, share, std::memory_order_relaxed)) {
  }
}

uint64_t now_us() {
  timespec now{};
  if (clock_gettime(CLOCK_BOOTTIME, &now) != 0) return 0;
  return static_cast<uint64_t>(now.tv_sec) * 1000000 + now.tv_nsec / 1000;
}

Slot* slot_for(const void* stream) {
  const auto key = reinterpret_cast<uintptr_t>(stream);
  for (auto& slot : g_slots) {
    if (slot.stream.load(std::memory_order_relaxed) == key) return &slot;
  }
  for (auto& slot : g_slots) {
    uintptr_t empty = 0;
    if (slot.stream.compare_exchange_strong(empty, key,
                                            std::memory_order_relaxed)) {
      return &slot;
    }
    if (empty == key) return &slot;
  }
  return nullptr;  // More streams than slots: stop measuring rather than guess.
}

uint32_t latency_bucket(uint32_t ms) {
  for (uint32_t i = 0; i < kLatencyBuckets - 1; ++i) {
    if (ms < kLatencyEdgeMs[i]) return i;
  }
  return kLatencyBuckets - 1;
}

}  // namespace

void SetReportWindow(uint32_t samples) {
  g_samples_per_report.store(samples != 0 ? samples : kDefaultSamplesPerReport,
                             std::memory_order_relaxed);
}

void NoteSend(const void* stream, uint32_t in_flight, uint32_t packets) {
  Slot* slot = slot_for(stream);
  if (slot == nullptr) return;

  const uint64_t sent = now_us();
  const uint32_t head = slot->head.load(std::memory_order_relaxed);
  const uint32_t tail = slot->tail.load(std::memory_order_acquire);
  if (head - tail + packets <= kRing) {
    for (uint32_t i = 0; i < packets; ++i) {
      slot->sent_us[(head + i) % kRing] = sent;
    }
    slot->head.store(head + packets, std::memory_order_release);
  }

  slot->sends++;
  slot->in_flight_total += in_flight;
  slot->in_flight[in_flight < kBuckets ? in_flight : kBuckets - 1]++;
  if (slot->sends < g_samples_per_report.load(std::memory_order_relaxed)) {
    return;
  }

  // Tenths, so the mean stays readable without pulling in floating point.
  const uint32_t mean =
      (slot->in_flight_total * 10 + slot->sends / 2) / slot->sends;
  __android_log_print(ANDROID_LOG_INFO, LOG_TAG,
                      "stream %zx in flight at send: mean %u.%u over %u sends"
                      " [0]%u [1]%u [2]%u [3]%u [4]%u [5+]%u",
                      reinterpret_cast<size_t>(stream), mean / 10, mean % 10,
                      slot->sends, slot->in_flight[0], slot->in_flight[1],
                      slot->in_flight[2], slot->in_flight[3],
                      slot->in_flight[4], slot->in_flight[5]);
  slot->sends = 0;
  slot->in_flight_total = 0;
  for (uint32_t& count : slot->in_flight) count = 0;
}

void NoteCompletion(const void* stream, uint32_t packets) {
  Slot* slot = slot_for(stream);
  if (slot == nullptr) return;

  const uint64_t done = now_us();
  uint32_t tail = slot->tail.load(std::memory_order_relaxed);
  const uint32_t head = slot->head.load(std::memory_order_acquire);
  for (uint32_t i = 0; i < packets && tail != head; ++i, ++tail) {
    const uint64_t sent = slot->sent_us[tail % kRing];
    const uint32_t waited = static_cast<uint32_t>(
        done > sent ? (done - sent + 500) / 1000 : 0);
    slot->timed++;
    if (waited >= kLateThresholdMs) slot->late++;
    if (waited >= kFarThresholdMs) slot->far++;
    slot->latency_total_ms += waited;
    if (waited > slot->latency_max_ms) slot->latency_max_ms = waited;
    slot->latency[latency_bucket(waited)]++;
  }
  slot->tail.store(tail, std::memory_order_release);
  if (slot->timed < g_samples_per_report.load(std::memory_order_relaxed)) {
    return;
  }

  const uint32_t mean =
      static_cast<uint32_t>((slot->latency_total_ms * 10 + slot->timed / 2) /
                            slot->timed);
  __android_log_print(ANDROID_LOG_INFO, LOG_TAG,
                      "stream %zx credit return: mean %u.%u ms max %u ms over"
                      " %u packets [<10]%u [10-15]%u [15-20]%u [20-25]%u"
                      " [25-30]%u [30+]%u",
                      reinterpret_cast<size_t>(stream), mean / 10, mean % 10,
                      slot->latency_max_ms, slot->timed, slot->latency[0],
                      slot->latency[1], slot->latency[2], slot->latency[3],
                      slot->latency[4], slot->latency[5]);
  // Publish the worst of the streams, so one bad ear is enough to act on.
  Raise(&g_late_per_mille, (slot->late * 1000 + slot->timed / 2) / slot->timed);
  Raise(&g_far_per_mille, (slot->far * 1000 + slot->timed / 2) / slot->timed);
  g_late_fresh.store(true, std::memory_order_release);

  slot->timed = 0;
  slot->late = 0;
  slot->far = 0;
  slot->latency_total_ms = 0;
  slot->latency_max_ms = 0;
  for (uint32_t& count : slot->latency) count = 0;
}

bool TakeWorstLateShare(uint32_t* per_mille, uint32_t* far_per_mille) {
  if (!g_late_fresh.exchange(false, std::memory_order_acquire)) return false;
  *per_mille = g_late_per_mille.exchange(0, std::memory_order_relaxed);
  *far_per_mille = g_far_per_mille.exchange(0, std::memory_order_relaxed);
  return true;
}

}  // namespace le_phase
