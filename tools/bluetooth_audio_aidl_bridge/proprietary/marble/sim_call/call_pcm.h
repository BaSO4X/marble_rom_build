// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <atomic>
#include <cerrno>
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <mutex>
#include <sys/types.h>

// The control thread arms the next automatic music resume. Only the BLE
// writer owns the ramp and scratch buffer. Never modify AudioFlinger's mix.
class ResumeFade {
  static constexpr int duration = 48000 * 300 / 1000;
  std::atomic<int64_t> until{0};
  int64_t current = 0;
  int frame = 0;
  int16_t scratch[3840];  // up to 40 ms of stereo PCM16

 public:
  void arm(int64_t nowMs) { until = nowMs + 3000; }
  void cancel() { until = 0; }

  const void* apply(const void* data, size_t bytes, int64_t nowMs) {
    const auto deadline = until.load();
    if (deadline <= nowMs || !data || bytes % 4 || bytes > sizeof(scratch)) return data;
    if (deadline != current) {
      current = deadline;
      frame = 0;
    }
    if (frame == duration) return data;
    auto* src = static_cast<const int16_t*>(data);
    for (size_t i = 0; i < bytes / 2; i += 2) {
      // Ignore leading silence and low-level codec noise when starting the ramp.
      if (frame || src[i] > 256 || src[i] < -256 || src[i+1] > 256 || src[i+1] < -256) {
        if (frame < duration) ++frame;
      }
      scratch[i] = int(src[i]) * frame / duration;
      scratch[i+1] = int(src[i+1]) * frame / duration;
    }
    return scratch;
  }
};

// The modem exposes only one call-record session. Capture remote speech
// explicitly. Only the active recorder gets a copy of the post-mute uplink.
class RecorderMic {
  static constexpr size_t capacity = 4800;  // 100 ms at 48 kHz
  std::mutex lock;
  int16_t samples[capacity]{};
  size_t head = 0, count = 0;
  bool active = false;

 public:
  void enable(bool on) {
    std::lock_guard guard(lock);
    head = count = 0;
    active = on;
  }

  // Only copy completed stereo writes. No hardware I/O under this lock.
  void push(const void* data, size_t bytes) {
    std::lock_guard guard(lock);
    if (!active || bytes % 4) return;
    auto* stereo = static_cast<const int16_t*>(data);
    for (size_t i = 0; i < bytes / 4; ++i, stereo += 2) {
      samples[(head + count) % capacity] = (int(stereo[0]) + stereo[1]) / 2;
      if (count < capacity) ++count;
      else head = (head + 1) % capacity;
    }
  }

  void mix(int16_t* down, size_t frames) {
    std::lock_guard guard(lock);
    for (size_t i = 0; i < frames; ++i) {
      const int up = count ? samples[head] : 0;
      if (count) {
        head = (head + 1) % capacity;
        --count;
      }
      down[i] = (int(down[i]) + up) / 2;
    }
  }
};

// One mono 48 kHz downlink, two independently paced readers.
class CallPcm {
  using Frame = int16_t;
  static constexpr size_t capacity = 4800;  // 100 ms at 48 kHz
  static constexpr size_t maxPeriod = 1920;  // 40 ms at 48 kHz
  size_t period = 0;
  Frame history[capacity]{};
  uint64_t end = 0;
  uint64_t playback = 0;  // 96 kHz frames, also remembers a pending half-pair
  uint64_t recording = 0;

 public:
  uint64_t skippedHeadset = 0, skippedRecorder = 0;

  bool recordingReady(size_t bytes) const {
    return end - recording >= bytes / sizeof(Frame);
  }

  bool setPeriod(size_t bytes) {
    if (!bytes || bytes % sizeof(Frame) || bytes > maxPeriod * sizeof(Frame)) return false;
    period = bytes;
    return true;
  }

  void reset() { end = playback = recording = 0; }

  void join(bool headset) {
    if (headset) playback = end * 2;
    else recording = end;
  }

  // Must be serialized with join/teardown. A short physical read advances only
  // by the frames actually delivered. Do not pass uplink back to the headset.
  template <typename Read>
  ssize_t read(bool headset, void* buffer, size_t bytes, Read pull) {
    const size_t width = headset ? 4 : 2;
    if (!buffer || bytes % width || bytes / width > capacity) return -EINVAL;
    auto* pcm = static_cast<int16_t*>(buffer);
    auto& cursor = headset ? playback : recording;
    const size_t factor = headset ? 2 : 1;
    if (end - cursor / factor > capacity) {
      const auto oldest = (end - capacity) * factor;
      (headset ? skippedHeadset : skippedRecorder) += oldest - cursor;
      cursor = oldest;
    }
    for (size_t i = 0; i < bytes / width; ++i, ++cursor) {
      if (cursor / factor == end) {
        Frame block[maxPeriod];
        if (!period) return -EINVAL;
        std::memset(block, 0, period);
        const ssize_t n = pull(block, period);
        if (n <= 0 || size_t(n) > period || n % sizeof(Frame)) {
          return i ? ssize_t(i * width) : -EIO;
        }
        for (size_t j = 0; j < size_t(n) / sizeof(Frame); ++j)
          history[end++ % capacity] = block[j];
      }
      const Frame sample = history[(cursor / factor) % capacity];
      if (headset) {
        *pcm++ = sample;
        *pcm++ = sample;
      } else {
        *pcm++ = sample;
      }
    }
    return bytes;
  }
};
