// SPDX-License-Identifier: Apache-2.0
// Replay the order of the two software patches through the actual HAL callbacks.
#include "adapter.cpp"
#include <cassert>
#include <cstdio>

static bool failDevice, failRead, failWrite;
extern "C" int pal_stream_set_device(void*, uint32_t, void*) { return failDevice ? -EINVAL : 0; }
struct TestBuffer { void* data; size_t size; };
extern "C" int32_t pal_stream_read(void*, void* buf) {
  return failRead ? -EIO : int(static_cast<TestBuffer*>(buf)->size);
}
extern "C" int32_t pal_stream_write(void*, void* size) { return failWrite ? -EIO : int(*static_cast<size_t*>(size)); }

namespace {
Device mainHal{}, btHal{};
In phone{}, ear{}, record{}, tap{};
Out uplink{}, music{}, bleOut{}, spatialOut{};
int standbyResult;
int opens, closes, writes, nativeReads, nativeWrites, standbys;
bool failMode, quiet, failBle;
size_t period = 1920;
audio_mode_t mode;

ssize_t pull(In*, void* data, size_t bytes) {
  assert(bytes == period);
  auto* p = static_cast<int16_t*>(data);
  for (size_t i = 0; i < bytes / 2; ++i) *p++ = 600 + i;
  TestBuffer block{data, bytes};
  sim_stream_read(nullptr, &block);
  return bytes;  // stock can report success on a PAL failure
}

void setup() {
  mainHal.common.version = AUDIO_DEVICE_API_VERSION_3_2;
  mainHal.common.close = btHal.common.close = [](hw_device_t*) { return 0; };
  mainHal.set_mode = [](Device*, audio_mode_t m) {
    if (failMode && m == AUDIO_MODE_CALL_SCREEN) return -EIO;
    if (m == AUDIO_MODE_CALL_SCREEN) {
      uint32_t pair[110] = {34};
      pair[55] = 16;
      sim_stream_set_device(nullptr, 2, pair);  // vendor ignores status
    }
    mode = m;
    return 0;
  };
  mainHal.set_mic_mute = [](Device*, bool) { return 0; };
  mainHal.create_audio_patch = [](Device*, unsigned, const audio_port_config* src, unsigned,
                                  const audio_port_config*, audio_patch_handle_t* id) {
    *id = src->type == AUDIO_PORT_TYPE_DEVICE ? 98 : 99;
    return 0;
  };
  mainHal.release_audio_patch = [](Device*, audio_patch_handle_t) { return 0; };
  mainHal.open_input_stream = btHal.open_input_stream = [](Device* dev, audio_io_handle_t id,
      audio_devices_t, audio_config* cfg, In** stream, audio_input_flags_t, const char*, audio_source_t src) {
    if (id == internalRx) {
      assert(src == AUDIO_SOURCE_VOICE_DOWNLINK && cfg->sample_rate == 48000 && cfg->channel_mask == AUDIO_CHANNEL_IN_MONO);
      *stream = &tap;
      ++opens;
    } else *stream = dev == &btHal ? &ear : src == AUDIO_SOURCE_MIC ? &phone : &record;
    return 0;
  };
  mainHal.close_input_stream = btHal.close_input_stream = [](Device*, In* s) { if (s == &tap) ++closes; };
  mainHal.open_output_stream = [](Device*, audio_io_handle_t id, audio_devices_t device,
      audio_output_flags_t flags, audio_config*, Out** out, const char*) {
    if (id == internalTx) {
      assert(device == AUDIO_DEVICE_OUT_TELEPHONY_TX && uint32_t(flags) == 0x80000000u);
      *out = &music;
    } else *out = &uplink;
    return 0;
  };
  mainHal.close_output_stream = btHal.close_output_stream = [](Device*, Out*) {};
  btHal.open_output_stream = [](Device*, audio_io_handle_t id, audio_devices_t,
      audio_output_flags_t, audio_config*, Out** out, const char*) {
    *out = id == 101 ? &spatialOut : &bleOut;
    return 0;
  };
  bleOut.write = [](Out*, const void*, size_t n) -> ssize_t { return failBle ? -EIO : ssize_t(n); };
  bleOut.common.standby = [](audio_stream*) { return standbyResult; };
  spatialOut = bleOut;
  tap.common.get_buffer_size = [](const audio_stream*) { return period; };
  phone.update_sink_metadata_v7 = [](In*, const sink_metadata_v7*) {};
  ear.update_sink_metadata = [](In*, const sink_metadata*) {};
  phone.read = record.read = [](In*, void*, size_t n) -> ssize_t { ++nativeReads; return n; };
  tap.read = pull;
  record.get_capture_position = [](const In*, int64_t*, int64_t*) { return -EAGAIN; };
  phone.common.standby = record.common.standby = tap.common.standby =
    music.common.standby = uplink.common.standby = [](audio_stream*) { ++standbys; return 0; };
  uplink.write = [](Out*, const void*, size_t n) -> ssize_t { ++nativeWrites; return n; };
  music.write = [](Out*, const void* b, size_t n) -> ssize_t {
    assert(*static_cast<const int16_t*>(b) == (quiet ? 0 : 600));
    sim_stream_write(nullptr, &n);
    ++writes;
    return n;
  };
  attach_call_adapter(&mainHal, false);
  attach_call_adapter(&btHal, true);
}
}  // namespace

void testRecorderMic() {
  RecorderMic micCopy;
  int16_t up[] = {600, 200};
  int16_t down[] = {600, 600};
  micCopy.push(up, sizeof(up));  // no recorder yet
  micCopy.enable(true);
  micCopy.mix(down, 1);
  assert(down[0] == 300);
  micCopy.push(up, sizeof(up));
  micCopy.enable(false);
  micCopy.enable(true);
  micCopy.mix(down + 1, 1);
  assert(down[1] == 300);
  int16_t oldest[] = {-30000, -30000};
  micCopy.push(oldest, sizeof(oldest));
  for (int i = 0; i < 4800; ++i) micCopy.push(up, sizeof(up));
  micCopy.mix(down, 2);
  assert(down[0] == 350 && down[1] == 350);
}

void testResumeFade() {
  ResumeFade fade;
  int16_t music[960]{};
  assert(fade.apply(music, sizeof(music), 100) == music);
  fade.arm(100);
  for (int i = 0; i < 65; ++i) fade.apply(music, sizeof(music), 100 + 10*i);
  for (int i = 0; i < 960; i += 2) {
    music[i] = 30000;
    music[i+1] = -30000;
  }
  int last = 0;
  for (int i = 0; i < 30; ++i) {
    auto* p = static_cast<const int16_t*>(fade.apply(music, sizeof(music), 750 + 10*i));
    for (int j = 0; j < 960; j += 2) {
      assert(p[j] >= last && p[j] <= last + 3 && p[j+1] == -p[j]);
      last = p[j];
    }
  }
  assert(last == 30000 && music[0] == 30000);
  assert(fade.apply(music, sizeof(music), 1100) == music);
  fade.arm(2000);
  assert(fade.apply(music, sizeof(music), 5000) == music);
  fade.arm(6000);
  fade.cancel();
  assert(fade.apply(music, sizeof(music), 6010) == music);
}

// Replay 20 ms hardware periods, an 8 ms bridge and a late 20 ms recorder.
void testConcurrentReaders() {
  using namespace std::chrono;
  rx = {&phone, phone};
  recorder = {&record, record};
  capture = &tap;
  pcm = {};
  assert(pcm.setPeriod(1920));
  static steady_clock::time_point nextBlock;
  tap.read = [](In* s, void* data, size_t n) -> ssize_t {
    nextBlock += milliseconds(20);
    std::this_thread::sleep_until(nextBlock);
    return pull(s, data, n);
  };
  nextBlock = steady_clock::now();
  const auto stop = nextBlock + milliseconds(1500);
  auto run = [&](In* stream, int size) {
    int16_t block[1920];
    int64_t frames, time;
    while (steady_clock::now() < stop) {
      assert(readCall(stream, block, size) == size);
      assert(!position(stream, &frames, &time));
      std::this_thread::sleep_for(microseconds(100));
    }
  };
  std::thread headset(run, &phone, 3072);
  std::this_thread::sleep_for(milliseconds(65));
  std::thread recording(run, &record, 1920);
  recording.join();
  headset.join();
  const auto headsetMs = rx.frames / 96;
  const auto recorderMs = recorder.frames / 48;
  printf("ms: headset=%lld recorder=%lld\n", static_cast<long long>(headsetMs),
         static_cast<long long>(recorderMs));
  assert(!pcm.skippedHeadset && !pcm.skippedRecorder);
  assert(headsetMs >= 1400 && recorderMs >= 1300);
  assert(!standbyIn(&phone.common));
  int16_t block[960];
  assert(readCall(&record, block, sizeof(block)) == sizeof(block));
  closeCapture();
}

int main() {
  testResumeFade();
  testRecorderMic();
  setup();
  audio_config cfg{};
  cfg.sample_rate = 48000;
  cfg.format = AUDIO_FORMAT_PCM_16_BIT;
  cfg.channel_mask = AUDIO_CHANNEL_OUT_STEREO;
  Out* out{};
  assert(!mainHal.open_output_stream(&mainHal, 45, AUDIO_DEVICE_OUT_TELEPHONY_TX,
      AUDIO_OUTPUT_FLAG_NONE, &cfg, &out, ""));
  // AudioFlinger creates mix 45 -> TELEPHONY_TX at service startup. Its
  // in-call software patch reuses that output without another HAL create.
  audio_port_config a{}, b{};
  a.type = AUDIO_PORT_TYPE_MIX;
  a.ext.mix.handle = 45;
  b.type = AUDIO_PORT_TYPE_DEVICE;
  b.ext.device.type = AUDIO_DEVICE_OUT_TELEPHONY_TX;
  audio_patch_handle_t id{};
  assert(!mainHal.create_audio_patch(&mainHal, 1, &a, 1, &b, &id));
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_RINGTONE));
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_IN_CALL));
  In *rec{}, *dl{}, *ul{};
  cfg.channel_mask = AUDIO_CHANNEL_IN_MONO;
  assert(!mainHal.open_input_stream(&mainHal, 142, AUDIO_DEVICE_IN_TELEPHONY_RX, &cfg, &rec,
                                    AUDIO_INPUT_FLAG_NONE, "", AUDIO_SOURCE_VOICE_CALL));
  int16_t data[1920]{};
  assert(rec->read(rec, data, 1920) == 1920 && nativeReads == 1);
  cfg.sample_rate = 96000;
  cfg.channel_mask = AUDIO_CHANNEL_IN_STEREO;
  assert(!mainHal.open_input_stream(&mainHal, 126, AUDIO_DEVICE_IN_TELEPHONY_RX, &cfg, &dl,
                                    AUDIO_INPUT_FLAG_NONE, "", AUDIO_SOURCE_MIC));
  record_track_metadata_v7 sinkTrack{};
  sinkTrack.base.dest_device = AUDIO_DEVICE_OUT_BLE_HEADSET;
  sink_metadata_v7 sinkMeta{1, &sinkTrack};
  dl->update_sink_metadata_v7(dl, &sinkMeta);
  cfg.sample_rate = 48000;
  assert(!btHal.open_input_stream(&btHal, 130, AUDIO_DEVICE_IN_BLE_HEADSET, &cfg, &ul,
                                  AUDIO_INPUT_FLAG_NONE, "", AUDIO_SOURCE_VOICE_COMMUNICATION));
  assert(!opens && mode == AUDIO_MODE_IN_CALL);
  assert(out->write(out, data, 3840) == 3840 && nativeWrites == 1);
  record_track_metadata track{AUDIO_SOURCE_VOICE_COMMUNICATION, 1, AUDIO_DEVICE_OUT_TELEPHONY_TX};
  sink_metadata meta{2, &track};
  ul->update_sink_metadata(ul, &meta);
  assert(!opens);
  meta.track_count = 1;
  ul->update_sink_metadata(ul, &meta);
  assert(!opens && mic.bound && !mic.selected);
  ul->update_sink_metadata(ul, &meta);
  assert(!opens && mic.selected);  // missing the RX patch
  audio_port_config c{}, d{};
  c.type = AUDIO_PORT_TYPE_DEVICE;
  c.ext.device.type = AUDIO_DEVICE_IN_TELEPHONY_RX;
  d.type = AUDIO_PORT_TYPE_MIX;
  d.ext.mix.handle = 126;
  audio_patch_handle_t down{};
  failDevice = true;
  assert(!mainHal.create_audio_patch(&mainHal, 1, &c, 1, &d, &down));
  assert(!capture && !injection && opens == closes && mode == AUDIO_MODE_IN_CALL);
  failDevice = false;
  failMode = true;
  ul->update_sink_metadata(ul, &meta);
  assert(!capture && !injection && opens == closes && mode == AUDIO_MODE_IN_CALL);
  failMode = false;
  for (size_t invalid : {0, 961, 65536}) {
    period = invalid;
    ul->update_sink_metadata(ul, &meta);
    assert(!capture && !injection && opens == closes && mode == AUDIO_MODE_IN_CALL);
  }
  period = 1920;
  ul->update_sink_metadata(ul, &meta);
  assert(opens == closes + 1 && mode == AUDIO_MODE_CALL_SCREEN && standbys == 1);
  assert(dl->read(dl, data, 12) == 12 && data[0] == 600 && data[3] == 600 && data[4] == 601);
  assert(dl->read(dl, data, 4) == 4 && data[0] == 601);
  assert(dl->read(dl, data, 3072) == 3072 && data[0] == 602);
  data[0] = 600;
  assert(out->write(out, data, 4) == 4);
  assert(!mainHal.set_mic_mute(&mainHal, true));
  quiet = true;
  assert(out->write(out, data, 3840) == 3840 && writes == 2);
  const auto start = std::chrono::steady_clock::now();
  assert(rec->read(rec, data, 1920) == 1920 && data[0] == 300 && data[2] == 301);
  assert(std::chrono::steady_clock::now() - start >= std::chrono::milliseconds(19));
  // An active recorder receives the actual post-mute write, never the raw mic.
  data[0] = data[1] = 600;
  assert(out->write(out, data, 4) == 4);
  assert(rec->read(rec, data, 2) == 2 && data[0] == 300);
  quiet = false;
  assert(!mainHal.set_mic_mute(&mainHal, false));
  data[0] = 600;
  data[1] = -200;
  assert(out->write(out, data, 4) == 4);
  assert(rec->read(rec, data, 2) == 2 && data[0] == 400);
  assert(dl->read(dl, data, 4) == 4 && data[0] == 986 && data[1] == 986);
  assert(pal::bytesRead == int(period));
  data[0] = data[1] = 600;
  assert(out->write(out, data, 4) == 4);
  assert(!rec->common.standby(&rec->common));
  assert(rec->read(rec, data, 2) == 2 && data[0] == 300);
  int64_t frames, t;
  assert(!rec->get_capture_position(rec, &frames, &t) && frames == 1923);
  assert(!mainHal.release_audio_patch(&mainHal, down));
  assert(opens == closes && mode == AUDIO_MODE_IN_CALL);
  assert(!mainHal.create_audio_patch(&mainHal, 1, &c, 1, &d, &down));
  assert(!capture && !injection);
  dl->update_sink_metadata_v7(dl, &sinkMeta);
  assert(capture && injection);
  failRead = true;
  assert(dl->read(dl, data, 3072) == -EIO && !injection && opens == closes);
  assert(rec->read(rec, data, 1920) == 1920 && nativeReads == 2);
  assert(!rec->get_capture_position(rec, &frames, &t) && frames == 2883);
  failRead = false;
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_NORMAL));
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_IN_CALL));
  assert(!mainHal.create_audio_patch(&mainHal, 1, &c, 1, &d, &down));
  assert(!capture && !injection && mode == AUDIO_MODE_IN_CALL);
  dl->update_sink_metadata_v7(dl, &sinkMeta);
  assert(!injection && !capture && mode == AUDIO_MODE_IN_CALL);
  // The active track can identify the BLE input itself. It must
  // neither create a binding nor clear an existing telephony destination.
  const auto beforeMic = opens;
  track.dest_device = AUDIO_DEVICE_IN_BLE_HEADSET;
  ul->update_sink_metadata(ul, &meta);
  assert(!mic.bound && !mic.selected && !injection);
  track.dest_device = AUDIO_DEVICE_OUT_TELEPHONY_TX;
  ul->update_sink_metadata(ul, &meta);
  sink_metadata empty{};
  ul->update_sink_metadata(ul, &empty);
  assert(opens == beforeMic && mic.bound && !mic.selected);
  track.dest_device = AUDIO_DEVICE_IN_BLE_HEADSET;
  ul->update_sink_metadata(ul, &meta);
  assert(injection && capture && opens == beforeMic + 1);
  ul->update_sink_metadata(ul, &meta);
  assert(injection && capture && opens == beforeMic + 1);
  track.dest_device = AUDIO_DEVICE_OUT_TELEPHONY_TX;
  assert(!mainHal.release_audio_patch(&mainHal, id));
  assert(!capture && !injection && mode == AUDIO_MODE_IN_CALL);
  assert(!mainHal.create_audio_patch(&mainHal, 1, &a, 1, &b, &id));
  assert(injection && capture);
  // The same mix can be rerouted or closed without a separate release.
  b.ext.device.type = AUDIO_DEVICE_OUT_EARPIECE;
  assert(!mainHal.create_audio_patch(&mainHal, 1, &a, 1, &b, &id));
  assert(!txPatch && !injection && !capture && mode == AUDIO_MODE_IN_CALL);
  b.ext.device.type = AUDIO_DEVICE_OUT_TELEPHONY_TX;
  assert(!mainHal.create_audio_patch(&mainHal, 1, &a, 1, &b, &id));
  assert(injection && capture);
  mainHal.close_output_stream(&mainHal, out);
  assert(!txPatch && !injection && !capture && mode == AUDIO_MODE_IN_CALL);
  cfg.channel_mask = AUDIO_CHANNEL_OUT_STEREO;
  assert(!mainHal.open_output_stream(&mainHal, 45, AUDIO_DEVICE_OUT_TELEPHONY_TX,
      AUDIO_OUTPUT_FLAG_NONE, &cfg, &out, ""));
  assert(!injection && !capture);
  assert(!mainHal.create_audio_patch(&mainHal, 1, &a, 1, &b, &id));
  assert(injection && capture);
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_NORMAL));
  assert(!injection && !capture && opens == closes && mode == AUDIO_MODE_NORMAL);
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_IN_CALL));
  assert(!mainHal.create_audio_patch(&mainHal, 1, &c, 1, &d, &down));
  track.source = AUDIO_SOURCE_MIC;
  track.dest_device = AUDIO_DEVICE_NONE;
  ul->update_sink_metadata(ul, &meta);
  assert(!mic.bound && !mic.selected);
  track.source = AUDIO_SOURCE_VOICE_COMMUNICATION;
  track.dest_device = AUDIO_DEVICE_OUT_TELEPHONY_TX;
  ul->update_sink_metadata(ul, &meta);
  assert(!injection && !capture);
  ul->update_sink_metadata(ul, &meta);
  dl->update_sink_metadata_v7(dl, &sinkMeta);
  assert(injection && capture);
  failWrite = true;
  int16_t failedPacket[1920] = {600};
  assert(out->write(out, failedPacket, sizeof(failedPacket)) == -EIO && !capture && opens == closes);
  failWrite = false;
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_NORMAL));
  mainHal.close_input_stream(&mainHal, dl);
  btHal.close_input_stream(&btHal, ul);

  // Recorder-first call: both patches target the existing mono input.
  Out* ble{};
  assert(!btHal.open_output_stream(&btHal, 69, AUDIO_DEVICE_OUT_BLE_HEADSET,
      AUDIO_OUTPUT_FLAG_NONE, &cfg, &ble, ""));
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_IN_CALL));
  d.ext.mix.handle = 142;
  d.ext.mix.usecase.source = AUDIO_SOURCE_VOICE_CALL;
  d.id = 37;
  assert(!mainHal.create_audio_patch(&mainHal, 1, &c, 1, &d, &down));
  assert(!sharedPatch);
  assert(ble->write(ble, data, 1920) == 1920 && !injection);
  cfg.channel_mask = AUDIO_CHANNEL_IN_STEREO;
  cfg.sample_rate = 16000;
  assert(!btHal.open_input_stream(&btHal, 86, AUDIO_DEVICE_IN_BLE_HEADSET, &cfg, &ul,
                                  AUDIO_INPUT_FLAG_NONE, "", AUDIO_SOURCE_MIC));
  ul->update_sink_metadata(ul, &meta);
  assert(!mic.stream && !mic.bound);
  btHal.close_input_stream(&btHal, ul);
  assert(!btHal.open_input_stream(&btHal, 102, AUDIO_DEVICE_IN_BLE_HEADSET, &cfg, &ul,
                                  AUDIO_INPUT_FLAG_NONE, "", AUDIO_SOURCE_VOICE_COMMUNICATION));
  const auto initialOpens = opens;
  ul->update_sink_metadata(ul, &meta);
  assert(mic.bound && !mic.selected);
  ul->update_sink_metadata(ul, &empty);
  track.dest_device = AUDIO_DEVICE_NONE;
  ul->update_sink_metadata(ul, &meta);
  assert(mic.selected && !injection);
  d.id = AUDIO_PORT_HANDLE_NONE;
  d.ext.mix.usecase.source = AUDIO_SOURCE_MIC;
  assert(!mainHal.create_audio_patch(&mainHal, 1, &c, 1, &d, &down));
  assert(sharedPatch && !injection);
  // No playback metadata for the anonymous patch. Require real BLE I/O.
  failBle = true;
  assert(ble->write(ble, data, 1920) == -EIO && !injection);
  failBle = false;
  assert(ble->write(ble, data, 1920) == 1920);
  assert(injection && !capture && opens == initialOpens && mode == AUDIO_MODE_CALL_SCREEN);
  // The last output can enter standby before the stack sends its ACK.
  standbyResult = -EINPROGRESS;
  assert(ble->common.standby(&ble->common) == -EINPROGRESS && !injection);
  standbyResult = 0;
  ul->update_sink_metadata(ul, &meta);
  assert(!injection);
  // Either output can be opened first. Standby/close cannot retire its peer.
  Out* spatial{};
  audio_config stereo = cfg;
  stereo.channel_mask = AUDIO_CHANNEL_OUT_STEREO;
  stereo.sample_rate = 48000;
  assert(!btHal.open_output_stream(&btHal, 101, AUDIO_DEVICE_OUT_BLE_HEADSET,
      AUDIO_OUTPUT_FLAG_NONE, &stereo, &spatial, ""));
  assert(spatial->write(spatial, data, 1920) == 1920 && injection);
  assert(ble->write(ble, data, 1920) == 1920 && injection);
  assert(!ble->common.standby(&ble->common) && injection);
  btHal.close_output_stream(&btHal, ble);
  assert(injection);
  assert(!spatial->common.standby(&spatial->common) && !injection);
  assert(!btHal.open_output_stream(&btHal, 69, AUDIO_DEVICE_OUT_BLE_HEADSET,
      AUDIO_OUTPUT_FLAG_NONE, &stereo, &ble, ""));
  assert(ble->write(ble, data, 1920) == 1920 && injection);
  btHal.close_output_stream(&btHal, spatial);
  assert(injection);
  assert(!ble->common.standby(&ble->common) && !injection);
  assert(ble->write(ble, data, 1920) == 1920 && injection);
  assert(rec->read(rec, data, 1920) == 1920 && nativeReads == 3);
  ul->update_sink_metadata(ul, &empty);
  assert(!injection);
  track.dest_device = AUDIO_DEVICE_IN_BLE_HEADSET;
  ul->update_sink_metadata(ul, &meta);
  assert(injection && !capture);
  track.source = AUDIO_SOURCE_MIC;
  track.dest_device = AUDIO_DEVICE_NONE;
  ul->update_sink_metadata(ul, &meta);
  assert(!mic.bound && !injection);
  track.source = AUDIO_SOURCE_VOICE_COMMUNICATION;
  track.dest_device = AUDIO_DEVICE_OUT_TELEPHONY_TX;
  ul->update_sink_metadata(ul, &meta);
  assert(!injection && mic.bound);
  track.dest_device = AUDIO_DEVICE_IN_BLE_HEADSET;
  ul->update_sink_metadata(ul, &meta);
  assert(injection);
  track.dest_device = AUDIO_DEVICE_OUT_SPEAKER;
  ul->update_sink_metadata(ul, &meta);
  assert(!injection);
  track.dest_device = AUDIO_DEVICE_IN_BLE_HEADSET;
  ul->update_sink_metadata(ul, &meta);
  assert(!injection && !mic.bound);
  track.dest_device = AUDIO_DEVICE_NONE;
  ul->update_sink_metadata(ul, &meta);
  assert(!injection);
  track.dest_device = AUDIO_DEVICE_OUT_TELEPHONY_TX;
  ul->update_sink_metadata(ul, &meta);
  assert(!injection && mic.bound);
  ul->update_sink_metadata(ul, &meta);
  assert(injection);
  assert(!mainHal.release_audio_patch(&mainHal, down));
  assert(!injection && mode == AUDIO_MODE_IN_CALL);
  assert(!mainHal.create_audio_patch(&mainHal, 1, &c, 1, &d, &down));
  assert(!injection);
  assert(ble->write(ble, data, 1920) == 1920 && injection);
  btHal.close_output_stream(&btHal, ble);
  assert(!injection && mode == AUDIO_MODE_IN_CALL);
  assert(!mainHal.set_mode(&mainHal, AUDIO_MODE_NORMAL));
  assert(!sharedPatch && !mic.bound);
  mainHal.close_input_stream(&mainHal, rec);
  btHal.close_input_stream(&btHal, ul);
  mainHal.close_output_stream(&mainHal, out);
  assert(!btHal.common.close(&btHal.common) && !mainHal.common.close(&mainHal.common));
  assert(!primary && !bluetooth);
  testConcurrentReaders();
  puts("SIM route, rollback, mute, mixed recording, pacing, fade, teardown: OK");
}
