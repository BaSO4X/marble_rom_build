/* SPDX-License-Identifier: Apache-2.0 */
#include "capture_metadata.h"
#include <cassert>
#include <limits>
#include <thread>
#include <vector>

struct LegacyTrack {
  int32_t source;
  float gain;
  uint32_t dest_device;
  char dest_device_address[32];
};
struct LegacyMetadata { size_t track_count; const LegacyTrack* tracks; };
struct Track {
  int32_t source{};
  float gain{};
  uint32_t destinationDevice{};
  std::string destinationAddress;
};
struct Host { unsigned calls = 0; };
using namespace marble::capture;
int main() {
  LegacyTrack input{1, 0.5f, 0x20000000, "01:23:45:67:89:ab"};
  LegacyMetadata metadata{1, &input};
  std::vector<Track> tracks;
  assert(CopyLegacy(&metadata, &tracks));
  assert(tracks.size() == 1 && tracks[0].source == 1 && tracks[0].gain == 0.5f);
  assert(tracks[0].destinationDevice == 0x20000000);
  assert(tracks[0].destinationAddress == "01:23:45:67:89:ab");
  CaptureMetadataDiagnostic diagnostic;
  input.source = 11;
  input.gain = 0.75f;
  input.dest_device = 0x20000000;
  assert(!CopyLegacy(&metadata, &tracks, &diagnostic));
  assert(std::strcmp(diagnostic.reason, "invalid_source") == 0);
  assert(diagnostic.has_track && diagnostic.track_index == 0);
  assert(diagnostic.source == 11 && diagnostic.gain == 0.75f);
  assert(diagnostic.destination_device == 0x20000000 &&
         diagnostic.address_length == 17);
  input.source = 1;
  input.gain = 0.5f;
  input.dest_device_address[0] = 'F';
  assert(tracks[0].destinationAddress[0] == '0');  // callback payload is owned
  auto unchanged = tracks;
  metadata.tracks = nullptr;
  assert(!CopyLegacy(&metadata, &tracks) && tracks[0].source == unchanged[0].source);
  assert(!CopyLegacy<LegacyMetadata>(nullptr, &tracks));
  metadata.tracks = &input;
  metadata.track_count = kMaxTracks + 1;
  assert(!CopyLegacy(&metadata, &tracks));
  metadata.track_count = 1;
  input.gain = std::numeric_limits<float>::quiet_NaN();
  assert(!CopyLegacy(&metadata, &tracks, &diagnostic));
  assert(std::strcmp(diagnostic.reason, "non_finite_gain") == 0);
  input.gain = std::numeric_limits<float>::infinity();
  assert(!CopyLegacy(&metadata, &tracks, &diagnostic));
  assert(std::strcmp(diagnostic.reason, "non_finite_gain") == 0);
  input.gain = -1;
  assert(!CopyLegacy(&metadata, &tracks, &diagnostic));
  assert(std::strcmp(diagnostic.reason, "negative_gain") == 0);
  input.gain = 0;
  for (int invalid : {-1, 11, 1996, 2001}) {
    input.source = invalid;
    assert(!CopyLegacy(&metadata, &tracks));
  }
  for (int valid : {0, 1, 7, 10, 1997, 2000}) {
    input.source = valid;
    assert(CopyLegacy(&metadata, &tracks) && tracks[0].source == valid);
  }
  std::memset(input.dest_device_address, 'X', sizeof(input.dest_device_address));
  assert(!CopyLegacy(&metadata, &tracks, &diagnostic));
  assert(std::strcmp(diagnostic.reason, "address_too_long") == 0);
  assert(diagnostic.track_index == 0 && diagnostic.address_length == kMaxAddress);
  metadata = {0, nullptr};
  assert(CopyLegacy(&metadata, &tracks) && tracks.empty());  // explicit clear
  std::vector<LegacyTrack> maximum(kMaxTracks, LegacyTrack{7, 1, 0, ""});
  metadata = {maximum.size(), maximum.data()};
  assert(CopyLegacy(&metadata, &tracks) && tracks.size() == kMaxTracks);

  auto old_host = std::make_shared<Host>();
  SessionTarget<Host> old(old_host, true);
  auto in_flight = old.Snapshot();
  old.Retire();
  assert(!old.Snapshot());
  auto new_host = std::make_shared<Host>();
  SessionTarget<Host> replacement(new_host, true);
  ++in_flight->calls;
  assert(old_host->calls == 1 && new_host->calls == 0);
  SessionTarget<Host> playback(new_host, false);
  assert(!playback.Snapshot());
  // Retire can reenter while the remote callback uses the snapshot: no lock
  // survives Snapshot(). A thousand concurrent snapshots remain race-free.
  auto snapshot = replacement.Snapshot();
  replacement.Retire();
  assert(snapshot && !replacement.Snapshot());
  SessionTarget<Host> concurrent(old_host, true);
  std::thread reader([&] { for (unsigned i = 0; i < 1000; ++i) concurrent.Snapshot(); });
  concurrent.Retire();
  reader.join();
  assert(!concurrent.Snapshot());
}
