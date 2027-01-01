/* SPDX-License-Identifier: Apache-2.0 */
#include "aidl_capture_metadata.h"
#include <cassert>
#include <cmath>
#include <cstring>
#include <limits>
#include <vector>
struct Track {
  int32_t source;
  float gain;
  uint32_t destinationDevice;
  std::string destinationAddress;
};
using namespace marble::capture;
int main() {
  Common::SinkMetadata metadata;
  std::vector<Track> tracks{{1, 0.5f, 0x20000000, "01:23:45:67:89:ab"}};
  assert(ToAidl(tracks, &metadata));
  assert(metadata.tracks.size() == 1);
  const auto& track = metadata.tracks[0];
  assert(static_cast<int>(track.source) == 1 && track.gain == 0.5f);
  assert(track.destinationDevice);
  assert(track.destinationDevice->type.type == Types::AudioDeviceType::OUT_HEADSET);
  assert(track.destinationDevice->type.connection == "bt-le");
  assert(track.destinationDevice->address.getTag() == Types::AudioDeviceAddress::mac);
  assert((track.destinationDevice->address.get<Types::AudioDeviceAddress::mac>() ==
          std::vector<uint8_t>{1, 0x23, 0x45, 0x67, 0x89, 0xab}));
  // SIM call capture is routed to the modem with an empty destination address.
  tracks.push_back({7, 1.0f, 0x10000, ""});
  assert(ToAidl(tracks, &metadata));
  assert(metadata.tracks.size() == 2);
  assert(metadata.tracks[0].destinationDevice->type.type == Types::AudioDeviceType::OUT_HEADSET);
  const auto& call = metadata.tracks[1];
  assert(static_cast<int>(call.source) == 7 && call.gain == 1.0f);
  assert(call.destinationDevice);
  assert(call.destinationDevice->type.type == Types::AudioDeviceType::OUT_TELEPHONY_TX);
  assert(call.destinationDevice->type.connection.empty());
  assert(call.destinationDevice->address.getTag() == Types::AudioDeviceAddress::id);
  assert(call.destinationDevice->address.get<Types::AudioDeviceAddress::id>().empty());
  tracks.pop_back();
  tracks[0] = {7, 1, 0x20000001, ""};  // BLE speaker is an identifier, not OR bits
  assert(ToAidl(tracks, &metadata));
  assert(metadata.tracks[0].destinationDevice->type.type == Types::AudioDeviceType::OUT_SPEAKER);
  for (const auto& address : {std::string{}, std::string{"01:23:45:67:89:ab"}}) {
    tracks[0] = {1, 1, 0xa0000000, address};
    assert(ToAidl(tracks, &metadata));
    const auto& input = *metadata.tracks[0].destinationDevice;
    assert(input.type.type == Types::AudioDeviceType::IN_HEADSET);
    assert(input.type.connection == "bt-le");
    assert(input.address.getTag() == Types::AudioDeviceAddress::mac);
    assert((input.address.get<Types::AudioDeviceAddress::mac>() ==
            (address.empty() ? std::vector<uint8_t>(6, 0) :
             std::vector<uint8_t>{1, 0x23, 0x45, 0x67, 0x89, 0xab})));
  }
  tracks[0] = {1, 0, 0, ""};
  assert(ToAidl(tracks, &metadata) && !metadata.tracks[0].destinationDevice);
  tracks[0] = {1, 0, 2, "speaker"};
  assert(ToAidl(tracks, &metadata));
  assert(metadata.tracks[0].destinationDevice->address.get<Types::AudioDeviceAddress::id>() == "speaker");
  struct Invalid {
    Track track;
    const char* reason;
  };
  for (const auto& invalid : std::vector<Invalid>{{{11, 1, 0, ""}, "invalid_source"},
       {{1, -1, 0, ""}, "negative_gain"},
       {{1, std::numeric_limits<float>::quiet_NaN(), 0, ""}, "non_finite_gain"},
       {{1, 1, 0, "not-none"}, "address_for_no_destination"},
       {{1, 1, 0x20000003, ""}, "unsupported_destination_device"},
       {{1, 1, 0xa0000001, ""}, "unsupported_destination_device"},
       {{1, 1, 0xa0000000, "01:23:45:67:89:XZ"}, "bluetooth_address_format"},
       {{1, 1, 0xa0000000, "invalid"}, "bluetooth_address_length"},
       {{1, 1, 0x20000000, "01:23:45:67:89:XZ"}, "bluetooth_address_format"},
       {{1, 1, 0x20000000, "01:23:45:67:89:ab:00"}, "bluetooth_address_length"},
       {{1, 1, 0x20000000, "01-23:45:67:89:ab"}, "bluetooth_address_format"}}) {
    tracks[0] = invalid.track;
    auto previous = metadata;
    CaptureMetadataDiagnostic diagnostic;
    assert(!ToAidl(tracks, &metadata, &diagnostic));
    assert(std::strcmp(diagnostic.reason, invalid.reason) == 0);
    assert(diagnostic.has_track && diagnostic.track_index == 0);
    assert(diagnostic.source == invalid.track.source);
    if (std::isfinite(invalid.track.gain))
      assert(diagnostic.gain == invalid.track.gain);
    assert(diagnostic.destination_device == invalid.track.destinationDevice);
    assert(diagnostic.address_length == invalid.track.destinationAddress.size());
    assert(metadata == previous);  // rejection doesn't partly publish a payload
  }
  tracks.clear();
  assert(ToAidl(tracks, &metadata) && metadata.tracks.empty());
  tracks.resize(kMaxTracks + 1);
  CaptureMetadataDiagnostic diagnostic;
  assert(!ToAidl(tracks, &metadata, &diagnostic));
  assert(std::strcmp(diagnostic.reason, "too_many_tracks") == 0);
  assert(!diagnostic.has_track && diagnostic.track_index == -1);
  std::optional<Types::AudioDevice> device;
  for (uint32_t legacy : {1u, 2u, 0x400000u, 4u, 8u, 0x10u, 0x20u, 0x40u,
                         0x80u, 0x100u, 0x200u, 0x8000000u, 0x20000000u, 0x20000001u})
    assert(Destination(legacy, "", &device) && device);
}
