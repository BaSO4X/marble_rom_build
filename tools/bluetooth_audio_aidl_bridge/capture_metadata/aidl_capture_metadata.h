/* SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include "capture_metadata.h"
#include <aidl/android/hardware/audio/common/SinkMetadata.h>
#include <aidl/android/media/audio/common/AudioDevice.h>
#include <optional>
#include <vector>


namespace marble::capture {
namespace Types = ::aidl::android::media::audio::common;
namespace Common = ::aidl::android::hardware::audio::common;

// Legacy devices are identifiers (BLE speaker is NOT a bit mask). Reject an
// unsupported destination instead of fabricating a route or silently losing it.
inline bool Destination(uint32_t legacy, const std::string& address,
                        std::optional<Types::AudioDevice>* output,
                        CaptureMetadataDiagnostic* diagnostic = nullptr) {
  if (!output) return RejectWithReason(diagnostic, "null_destination_output");
  if (address.size() >= kMaxAddress)
    return RejectWithReason(diagnostic, "address_too_long");
  if (address.find('\0') != std::string::npos)
    return RejectWithReason(diagnostic, "address_contains_nul");
  if (legacy == 0) {
    if (!address.empty())
      return RejectWithReason(diagnostic, "address_for_no_destination");
    output->reset();
    return true;
  }
  Types::AudioDevice device;
  using Type = Types::AudioDeviceType;
  bool bluetooth = false;
  switch (legacy) {
    case 0x1: device.type.type = Type::OUT_SPEAKER_EARPIECE; break;
    case 0x2: device.type.type = Type::OUT_SPEAKER; break;
    case 0x10000: device.type.type = Type::OUT_TELEPHONY_TX; break;
    case 0x400000: device.type.type = Type::OUT_SPEAKER_SAFE; break;
    case 0x4: device.type.type = Type::OUT_HEADSET; device.type.connection = "analog"; break;
    case 0x8: device.type.type = Type::OUT_HEADPHONE; device.type.connection = "analog"; break;
    case 0x10: device.type.type = Type::OUT_DEVICE; device.type.connection = "bt-sco"; bluetooth = true; break;
    case 0x20: device.type.type = Type::OUT_HEADSET; device.type.connection = "bt-sco"; bluetooth = true; break;
    case 0x40: device.type.type = Type::OUT_CARKIT; device.type.connection = "bt-sco"; bluetooth = true; break;
    case 0x80: device.type.type = Type::OUT_DEVICE; device.type.connection = "bt-a2dp"; bluetooth = true; break;
    case 0x100: device.type.type = Type::OUT_HEADPHONE; device.type.connection = "bt-a2dp"; bluetooth = true; break;
    case 0x200: device.type.type = Type::OUT_SPEAKER; device.type.connection = "bt-a2dp"; bluetooth = true; break;
    case 0x8000000: device.type.type = Type::OUT_HEARING_AID; device.type.connection = "wireless"; bluetooth = true; break;
    case 0x20000000: device.type.type = Type::OUT_HEADSET; device.type.connection = "bt-le"; bluetooth = true; break;
    case 0x20000001: device.type.type = Type::OUT_SPEAKER; device.type.connection = "bt-le"; bluetooth = true; break;
    case 0xa0000000: device.type.type = Type::IN_HEADSET; device.type.connection = "bt-le"; bluetooth = true; break;
    default: return RejectWithReason(diagnostic, "unsupported_destination_device");
  }
  if (bluetooth) {
    std::vector<uint8_t> mac(6, 0);
    if (!address.empty()) {
      if (address.size() != 17)
        return RejectWithReason(diagnostic, "bluetooth_address_length");
      for (size_t i = 0; i < 6; ++i) {
        if (i && address[i * 3 - 1] != ':')
          return RejectWithReason(diagnostic, "bluetooth_address_format");
        auto hex = [](char c) -> int {
          if (c >= '0' && c <= '9') return c - '0';
          if (c >= 'a' && c <= 'f') return c - 'a' + 10;
          if (c >= 'A' && c <= 'F') return c - 'A' + 10;
          return -1;
        };
        int hi = hex(address[i * 3]), lo = hex(address[i * 3 + 1]);
        if (hi < 0 || lo < 0)
          return RejectWithReason(diagnostic, "bluetooth_address_format");
        mac[i] = static_cast<uint8_t>((hi << 4) | lo);
      }
    }
    device.address.set<Types::AudioDeviceAddress::mac>(std::move(mac));
  } else {
    device.address.set<Types::AudioDeviceAddress::id>(address);
  }
  *output = std::move(device);
  return true;
}

template <class Tracks>
bool ToAidl(const Tracks& tracks, Common::SinkMetadata* output,
            CaptureMetadataDiagnostic* diagnostic = nullptr) {
  ResetDiagnostic(diagnostic);
  if (!output) return RejectWithReason(diagnostic, "null_output");
  if (tracks.size() > kMaxTracks)
    return RejectWithReason(diagnostic, "too_many_tracks");
  Common::SinkMetadata result;
  result.tracks.reserve(tracks.size());
  size_t i = 0;
  for (const auto& input : tracks) {
    if (!ValidTrack(input, diagnostic, static_cast<int>(i))) return false;
    Common::RecordTrackMetadata track;
    track.source = static_cast<Types::AudioSource>(input.source);
    track.gain = input.gain;
    if (!Destination(input.destinationDevice, std::string(input.destinationAddress.c_str(), input.destinationAddress.size()),
                     &track.destinationDevice, diagnostic)) return false;
    // The pre-v7 callback contains neither channel mask nor tags.
    result.tracks.push_back(std::move(track));
    ++i;
  }
  *output = std::move(result);
  return true;
}
}  // namespace marble::capture
