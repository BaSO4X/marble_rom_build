#pragma once

#include <cstddef>
#include <cstdint>
#include <mutex>

namespace marble::capture {

// Private streamSuspended status for the paired marble bridge and LE Audio HAL.
// HIDL 2.0's standard values are unchanged; both components must support this.
inline constexpr uint8_t kLeAudioReconfiguration = 0x80;

// The HAL has one LE software encoding session. Both the ordinary mixer and
// spatializer can be writing to it. Only count ports after a successful start.
// Keep one writer for silence so an idle mixer cannot slow down its peer.
// Never hold the lock over a queue write, sleep or IPC.
class LePlayback {
 public:
  LePlayback() = default;
  LePlayback(const LePlayback&) = delete;
  LePlayback& operator=(const LePlayback&) = delete;
  ~LePlayback() { release(); }

  void started() {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!held_) ++active_;
    held_ = true;
    if (!writer_) writer_ = this;
  }

  // True if another output still needs the session.
  bool release() {
    std::lock_guard<std::mutex> lock(mutex_);
    if (held_) --active_;
    held_ = false;
    if (writer_ == this) writer_ = nullptr;
    return active_ != 0;
  }

  // The two output threads feed the same FIFO, which does no PCM mixing.
  // Real audio always passes. During a handoff, only the last audible port
  // keeps clocking silence. A sole output still writes all of its buffers.
  bool redundantSilence(const void* buffer, size_t bytes) const {
    if (!buffer || bytes == 0) return false;
    std::lock_guard<std::mutex> lock(mutex_);
    if (!held_ || writer_ == this) return false;
    if (active_ > 1 && writer_) {
      const auto* data = static_cast<const uint8_t*>(buffer);
      size_t i = 0;
      while (i < bytes && data[i] == 0) ++i;
      if (i == bytes) return true;
    }
    writer_ = this;
    return false;
  }

 private:
  __attribute__((visibility("hidden"))) inline static std::mutex mutex_;
  __attribute__((visibility("hidden"))) inline static unsigned active_ = 0;
  __attribute__((visibility("hidden"))) inline static const LePlayback* writer_ = nullptr;
  bool held_ = false;
};

}  // namespace marble::capture
