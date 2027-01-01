/* SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include <cmath>
#include <cstddef>
#include <cstring>
#include <cstdint>
#include <utility>
#include <memory>
#include <string>
#include <mutex>

namespace marble::capture {
constexpr size_t kMaxTracks = 64;
constexpr size_t kMaxAddress = 32;  // AUDIO_DEVICE_MAX_ADDRESS_LEN

struct CaptureMetadataDiagnostic {
  const char* reason = "unknown";
  int track_index = -1;
  bool has_track = false;
  int32_t source = 0;
  float gain = 0.0f;
  uint32_t destination_device = 0;
  size_t address_length = 0;
};

inline void ResetDiagnostic(CaptureMetadataDiagnostic* diagnostic) {
  if (diagnostic) *diagnostic = CaptureMetadataDiagnostic{};
}

inline bool RejectWithReason(CaptureMetadataDiagnostic* diagnostic,
                             const char* reason) {
  if (diagnostic) diagnostic->reason = reason;
  return false;
}

inline bool ValidSource(int32_t source) {
  return (source >= 0 && source <= 10) || (source >= 1997 && source <= 2000);
}

template <class Track>
bool ValidTrack(const Track& track,
                CaptureMetadataDiagnostic* diagnostic = nullptr,
                int track_index = -1) {
  if (diagnostic) {
    diagnostic->track_index = track_index;
    diagnostic->has_track = true;
    diagnostic->source = static_cast<int32_t>(track.source);
    diagnostic->gain = track.gain;
    diagnostic->destination_device =
        static_cast<uint32_t>(track.destinationDevice);
    diagnostic->address_length = track.destinationAddress.size();
  }
  if (!ValidSource(track.source))
    return RejectWithReason(diagnostic, "invalid_source");
  if (!std::isfinite(track.gain))
    return RejectWithReason(diagnostic, "non_finite_gain");
  if (track.gain < 0)
    return RejectWithReason(diagnostic, "negative_gain");
  if (track.destinationAddress.size() >= kMaxAddress)
    return RejectWithReason(diagnostic, "address_too_long");
  return true;
}

// Own the callback payload before returning to the legacy audio HAL. An empty
// list is an update (clear), not "no change". Never invent a recording source.
template <class Metadata, class Tracks>
bool CopyLegacy(const Metadata* metadata, Tracks* output,
                CaptureMetadataDiagnostic* diagnostic = nullptr) {
  ResetDiagnostic(diagnostic);
  if (!metadata || !output || metadata->track_count > kMaxTracks ||
      (metadata->track_count && !metadata->tracks)) {
    if (!metadata) return RejectWithReason(diagnostic, "null_metadata");
    if (!output) return RejectWithReason(diagnostic, "null_output");
    if (metadata->track_count > kMaxTracks)
      return RejectWithReason(diagnostic, "too_many_tracks");
    return RejectWithReason(diagnostic, "null_tracks");
  }
  Tracks result;
  result.resize(metadata->track_count);
  for (size_t i = 0; i < metadata->track_count; ++i) {
    const auto& input = metadata->tracks[i];
    const size_t length = strnlen(input.dest_device_address, kMaxAddress);
    if (diagnostic) {
      diagnostic->track_index = static_cast<int>(i);
      diagnostic->has_track = true;
      diagnostic->source = static_cast<int32_t>(input.source);
      diagnostic->gain = input.gain;
      diagnostic->destination_device = static_cast<uint32_t>(input.dest_device);
      diagnostic->address_length = length;
    }
    if (length == kMaxAddress)
      return RejectWithReason(diagnostic, "address_too_long");
    auto& track = result[i];
    track.source = static_cast<int32_t>(input.source);
    track.gain = input.gain;
    track.destinationDevice = static_cast<uint32_t>(input.dest_device);
    track.destinationAddress = std::string(input.dest_device_address, length);
    if (!ValidTrack(track, diagnostic, static_cast<int>(i))) return false;
  }
  *output = std::move(result);
  return true;
}
// Never redirect an old input's update to a replacement host. Retire rejects
// subsequent updates; an already snapshotted transaction may finish on the OLD
// host only. No mutex is held over Binder, including reentrant teardown.
template <class Host>
class SessionTarget {
 public:
  explicit SessionTarget(std::shared_ptr<Host> host, bool capture)
      : host_(std::move(host)), capture_(capture) {}
  std::shared_ptr<Host> Snapshot() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return capture_ ? host_ : nullptr;
  }
  void Retire() {
    std::lock_guard<std::mutex> lock(mutex_);
    host_.reset();
  }
 private:
  mutable std::mutex mutex_;
  std::shared_ptr<Host> host_;
  const bool capture_;
};
}  // namespace marble::capture
