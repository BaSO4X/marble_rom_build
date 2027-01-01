// SPDX-License-Identifier: Apache-2.0
// SIM calls through marble's legacy audio service. No private C++ objects,
// instruction patches or replacement PAL handles. Only matched streams change.
#include <hardware/audio.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <thread>
#ifdef __ANDROID__
#include <android/log.h>
#define ROUTE_LOG(...) __android_log_print(ANDROID_LOG_INFO, "MarbleSimCall", __VA_ARGS__)
#else
#define ROUTE_LOG(...) ((void)0)
#endif
#include "call_pcm.h"
#include "pal_result.h"

namespace {
using Lock = std::lock_guard<std::mutex>;
using In = audio_stream_in;
using Out = audio_stream_out;
using Device = audio_hw_device;

// StreamOutPrimary::Open selects PAL_STREAM_VOICE_CALL_MUSIC for this vendor
// flag, NOT Android's AUDIO_OUTPUT_FLAG_INCALL_MUSIC (0x10000).
constexpr auto voiceMusic = MARBLE_VOICE_MUSIC;
constexpr audio_io_handle_t internalRx = -2, internalTx = -3;

struct Input {
  In* stream = nullptr;
  In saved{};
  audio_io_handle_t id = AUDIO_IO_HANDLE_NONE;
  bool selected = false;
  bool bound = false;
  bool reading = false;
  bool native = false;
  int64_t frames = 0;
  int64_t time = 0;
  std::chrono::steady_clock::time_point next{};
};

// One instance per module in the same 64-bit audio service. Only control
// operations take route. Media reads/writes never take it across buffer I/O.
std::mutex route, input, output;
std::condition_variable captured;
Device *primary, *bluetooth;
Device original{}, bt{};
Input rx, recorder, mic;
Out* tx;
Out savedTx{};
audio_io_handle_t txId;
// The TX mix can outlive a call. Only release/replacement or closing its
// stream invalidates the HAL patch that AudioFlinger creates at startup.
audio_patch_handle_t txPatch, rxPatch, sharedPatch;
bool inCall, switched, muted, failed;
enum class Playback { Idle, AwaitWrite, Playing };
// The mixer and spatializer can open in either order. Each writer owns its
// callbacks and ramp, so media I/O never has to look up a stream under route.
struct BleOutput {
  Out* stream = nullptr;
  Out saved{};
  ResumeFade fade;
  bool stereoPcm = false;
  std::atomic<Playback> state{Playback::Idle};

  void reset() {
    state = stream && inCall && sharedPatch ? Playback::AwaitWrite : Playback::Idle;
  }
};
BleOutput outputs[2];

void resetPlayback() {
  for (auto& port : outputs) port.reset();
}

uint64_t generation;
In* capture;
Out* injection;
CallPcm pcm;
RecorderMic recorderMic;
bool usedHeadset;

int64_t nowMs() {
  using namespace std::chrono;
  return duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}

void closeCapture() {
  if (capture) {
    ROUTE_LOG("downlink frames skipped headset=%llu recorder=%llu",
              static_cast<unsigned long long>(pcm.skippedHeadset),
              static_cast<unsigned long long>(pcm.skippedRecorder));
    original.close_input_stream(primary, capture);
  }
  recorderMic.enable(false);
  capture = nullptr;
  pcm = {};
  rx.reading = recorder.reading = false;
  ++generation;
  captured.notify_all();
}

// Only the separate 96 kHz bridge needs a second reader. If AudioFlinger
// reuses the recorder for both clients, leave that single native input alone.
int openCapture() {
  for (auto* port : {&rx, &recorder}) {
    if (port->native) {
      int rc = port->saved.common.standby(&port->stream->common);
      if (rc) return rc;
      port->native = false;
    }
  }
  audio_config config{};
  config.sample_rate = 48000;
  config.format = AUDIO_FORMAT_PCM_16_BIT;
  config.channel_mask = AUDIO_CHANNEL_IN_MONO;
  int rc = original.open_input_stream(primary, internalRx, AUDIO_DEVICE_IN_TELEPHONY_RX,
      &config, &capture, AUDIO_INPUT_FLAG_NONE, "", AUDIO_SOURCE_VOICE_DOWNLINK);
  if (rc || !capture || !capture->read || !capture->common.standby ||
      !capture->common.get_buffer_size ||
      config.sample_rate != 48000 || config.format != AUDIO_FORMAT_PCM_16_BIT ||
      config.channel_mask != AUDIO_CHANNEL_IN_MONO) {
    closeCapture();
    return rc ? rc : -EINVAL;
  }
  const size_t period = capture->common.get_buffer_size(&capture->common);
  ROUTE_LOG("downlink HAL period=%zu bytes", period);
  if (!pcm.setPeriod(period)) {
    closeCapture();
    return -EINVAL;
  }
  return 0;
}

// Called under route. Never infer BLE from an ordinary recording patch.
int reconcile() {
  const bool separate = rxPatch && rx.selected && !sharedPatch;
  const bool playing = outputs[0].state == Playback::Playing || outputs[1].state == Playback::Playing;
  const bool shared = sharedPatch && recorder.stream && playing && !rxPatch;
  const bool wanted = inCall && !failed && mic.selected && txPatch && tx && (separate || shared);
  if (wanted == switched && (!wanted || separate == (capture != nullptr))) return 0;
  std::scoped_lock io(input, output);
  if (switched) {
    original.close_output_stream(primary, injection);
    injection = nullptr;
    closeCapture();
    switched = false;
    ROUTE_LOG("leaving proxy, io_failure=%d", failed);
    const int rc = original.set_mode(primary, AUDIO_MODE_IN_CALL);
    if (rc || !wanted) return rc;
  }
  if (separate) {
    const int rc = openCapture();
    if (rc) {
      ROUTE_LOG("capture rejected rc=%d", rc);
      return rc;
    }
  }
  audio_config config{};
  config.sample_rate = 48000;
  config.format = AUDIO_FORMAT_PCM_16_BIT;
  config.channel_mask = AUDIO_CHANNEL_OUT_STEREO;
  int rc = original.open_output_stream(primary, internalTx, AUDIO_DEVICE_OUT_TELEPHONY_TX,
      voiceMusic, &config, &injection, "");
  if (!rc && (!injection || config.sample_rate != 48000 || config.format != AUDIO_FORMAT_PCM_16_BIT ||
              config.channel_mask != AUDIO_CHANNEL_OUT_STEREO)) rc = -EINVAL;
  // On this primary, IN_CALL -> CALL_SCREEN invokes the stock VoiceSetDevice
  // proxy pair. Never use HEARING_AID (it selects the built-in microphone).
  if (!rc) {
    pal::proxyApplied = false;
    rc = original.set_mode(primary, AUDIO_MODE_CALL_SCREEN);
    ROUTE_LOG("voice proxy rc=%d applied=%d", rc, pal::proxyApplied);
    if (!rc && !pal::proxyApplied) rc = -EIO;
    if (rc) original.set_mode(primary, AUDIO_MODE_IN_CALL);
  }
  if (rc) {
    if (injection) original.close_output_stream(primary, injection);
    injection = nullptr;
    closeCapture();
    return rc;
  }
  ROUTE_LOG("proxy active, shared=%d", shared);
  ++generation;
  switched = usedHeadset = true;
  return 0;
}

// Never acquire route while holding a data lock. Only the failing generation
// can retire itself. Subsequent recorder reads use the original stream.
ssize_t failIo(std::unique_lock<std::mutex>& io) {
  const auto active = generation;
  io.unlock();
  Lock lock(route);
  if (active == generation && switched) {
    failed = true;
    reconcile();
  }
  return -EIO;
}

int setMode(Device* dev, audio_mode_t mode) {
  Lock lock(route);
  if (mode == AUDIO_MODE_IN_CALL && inCall && switched) return 0;
  for (auto& port : outputs) {
    if (mode != AUDIO_MODE_NORMAL) port.fade.cancel();
    else if (usedHeadset && port.stream && port.stereoPcm) port.fade.arm(nowMs());
  }
  if (mode != AUDIO_MODE_IN_CALL) {
    usedHeadset = false;
    inCall = rx.selected = mic.selected = mic.bound = failed = false;
    rxPatch = sharedPatch = AUDIO_PATCH_HANDLE_NONE;
    resetPlayback();
    reconcile();
  }
  int rc = original.set_mode(dev, mode);
  if (!rc) inCall = mode == AUDIO_MODE_IN_CALL;
  ROUTE_LOG("mode=%d rc=%d tx=%d patch=%d", mode, rc, txId, txPatch);
  return rc;
}

void sink(In* stream, const sink_metadata_v7* meta) {
  rx.saved.update_sink_metadata_v7(stream, meta);
  Lock lock(route);
  // A default-source PatchRecord contributes no track on later updates.
  // Its explicit open destination remains scoped to this live RX patch.
  if (inCall && meta && meta->track_count == 0) return;
  const bool selected = inCall && meta && meta->track_count == 1 && meta->tracks &&
      meta->tracks->base.dest_device == AUDIO_DEVICE_OUT_BLE_HEADSET;
  if (selected != rx.selected) ROUTE_LOG("rx selected=%d", selected);
  rx.selected = selected;
  reconcile();
}

void source(In* stream, const sink_metadata* meta) {
  mic.saved.update_sink_metadata(stream, meta);
  Lock lock(route);
  // The open callback binds TELEPHONY_TX. A later voice track can report
  // the BLE input itself in dest_device. It cannot establish a new route.
  const auto* track = inCall && meta && meta->track_count == 1 ? meta->tracks : nullptr;
  const bool voice = track && track->source == AUDIO_SOURCE_VOICE_COMMUNICATION;
  const bool bind = voice && track->dest_device == AUDIO_DEVICE_OUT_TELEPHONY_TX;
  const bool follow = voice && (track->dest_device == AUDIO_DEVICE_NONE ||
                                track->dest_device == AUDIO_DEVICE_IN_BLE_HEADSET);
  mic.selected = mic.bound && (bind || follow);
  if (bind) mic.bound = true;
  else if (!follow && (!meta || meta->track_count != 0)) mic.bound = false;
  ROUTE_LOG("mic selected=%d bound=%d src=%d dest=%x", mic.selected, mic.bound,
            track ? int(track->source) : -1, track ? unsigned(track->dest_device) : 0u);
  reconcile();
}

// AudioFlinger omits metadata for AUDIO_STREAM_PATCH. Confirm a live BLE
// write after the anonymous recorder patch, even with no media track.
template <size_t index>
ssize_t writeBle(Out* stream, const void* data, size_t bytes) {
  auto& port = outputs[index];
  const auto* buffer = port.fade.apply(data, bytes, nowMs());
  const auto n = port.saved.write(stream, buffer, bytes);
  if (n > 0 && port.state == Playback::AwaitWrite) {
    Lock lock(route);
    if (stream == port.stream && port.state == Playback::AwaitWrite) {
      port.state = Playback::Playing;
      ROUTE_LOG("BLE playback on shared patch=%d", sharedPatch);
      reconcile();
    }
  }
  return n;
}

template <size_t index>
int standbyBle(audio_stream* stream) {
  auto& port = outputs[index];
  const int rc = port.saved.common.standby(stream);
  // SuspendForStandby can return before the Bluetooth stack acknowledges it.
  if (!rc || rc == -EINPROGRESS) {
    Lock lock(route);
    port.reset();
    reconcile();
  }
  return rc;
}

int createPatch(Device* dev, unsigned ns, const audio_port_config* src,
                unsigned nd, const audio_port_config* dst, audio_patch_handle_t* id) {
  Lock lock(route);
  const auto old = id ? *id : AUDIO_PATCH_HANDLE_NONE;
  int rc = original.create_audio_patch(dev, ns, src, nd, dst, id);
  if (rc || !id) return rc;
  const bool onePair = ns == 1 && nd == 1 && src && dst;
  const bool toMix = nd == 1 && dst && dst->type == AUDIO_PORT_TYPE_MIX;
  const bool toRx = toMix && rx.stream && dst->ext.mix.handle == rx.id;
  const bool toRecorder = toMix && recorder.stream && dst->ext.mix.handle == recorder.id;
  const bool phoneInput = inCall && onePair && src->type == AUDIO_PORT_TYPE_DEVICE &&
                          src->ext.device.type == AUDIO_DEVICE_IN_TELEPHONY_RX;
  const bool fromTx = tx && ns == 1 && src && src->type == AUDIO_PORT_TYPE_MIX &&
                      src->ext.mix.handle == txId;
  if (toRx || (rxPatch && old == rxPatch)) {
    if (rxPatch && (!phoneInput || !toRx)) rx.selected = false;
    rxPatch = phoneInput && toRx ? *id : AUDIO_PATCH_HANDLE_NONE;
  }
  if (toRecorder || (sharedPatch && old == sharedPatch)) {
    // PatchPanel uses an anonymous mix with MIC for its software endpoint.
    // The recorder's own named VOICE_CALL patch is never sufficient.
    const bool endpoint = phoneInput && toRecorder && dst->id == AUDIO_PORT_HANDLE_NONE &&
                          dst->ext.mix.usecase.source == AUDIO_SOURCE_MIC;
    sharedPatch = endpoint ? *id : AUDIO_PATCH_HANDLE_NONE;
    resetPlayback();
  }
  if (fromTx || (txPatch && old == txPatch)) {
    txPatch = onePair && fromTx && dst->type == AUDIO_PORT_TYPE_DEVICE &&
              dst->ext.device.type == AUDIO_DEVICE_OUT_TELEPHONY_TX ? *id : AUDIO_PATCH_HANDLE_NONE;
  }
  if (fromTx || toRx || toRecorder)
    ROUTE_LOG("patch tx=%d rx=%d shared=%d", txPatch, rxPatch, sharedPatch);
  reconcile();
  return rc;
}

int releasePatch(Device* dev, audio_patch_handle_t id) {
  Lock lock(route);
  int rc = original.release_audio_patch(dev, id);
  if (!rc && (id == txPatch || id == rxPatch || id == sharedPatch)) {
    if (id == sharedPatch) {
      sharedPatch = AUDIO_PATCH_HANDLE_NONE;
      resetPlayback();
    }
    if (id == txPatch) txPatch = AUDIO_PATCH_HANDLE_NONE;
    if (id == rxPatch) {
      rxPatch = AUDIO_PATCH_HANDLE_NONE;
      rx.selected = false;
    }
    reconcile();
  }
  return rc;
}

ssize_t readCall(In* stream, void* data, size_t bytes) {
  std::unique_lock<std::mutex> lock(input);
  auto& port = stream == rx.stream ? rx : recorder;
  const bool headset = &port == &rx;
  ssize_t count;
  if (!capture) {
    port.native = true;
    count = port.saved.read(stream, data, bytes);
  } else {
    const bool joining = !port.reading;
    if (joining) {
      pcm.join(headset);
      if (!headset) recorderMic.enable(true);
      port.reading = true;
    }
    // The 20 ms recorder must not hold the input lock while waiting for
    // the next physical period. Let the 8 ms headset reader drive capture.
    // The recorder can still run alone if playback pauses without standby.
    if (!headset && rx.reading && !pcm.recordingReady(bytes)) {
      const auto active = generation;
      captured.wait_for(lock, std::chrono::milliseconds(40), [&] {
        return active != generation || !rx.reading || !port.reading || pcm.recordingReady(bytes);
      });
      if (active != generation || !port.reading) return -EIO;
    }
    count = pcm.read(headset, data, bytes, [](void* buf, size_t size) -> ssize_t {
      pal::bytesRead = 0;
      const ssize_t got = capture->read(capture, buf, size);
      if (got != pal::bytesRead || got <= 0 || size_t(got) > size) return -EIO;
      return got;
    });
    if (count < 0 || size_t(count) != bytes) {
      ROUTE_LOG("voice read requested=%zu result=%zd pal=%d", bytes, count, pal::bytesRead);
      return failIo(lock);
    }
    if (headset) captured.notify_one();
    else recorderMic.mix(static_cast<int16_t*>(data), bytes / 2);
    if (joining) port.next = std::chrono::steady_clock::now();
  }
  if (count > 0) {
    port.frames += count / (headset ? 4 : 2);
    timespec now{};
    clock_gettime(CLOCK_MONOTONIC, &now);
    port.time = now.tv_sec * 1000000000LL + now.tv_nsec;
    if (capture) {
      // Some HAL reads complete immediately with a full block of zeros.
      // Bound each reader to its own clock without holding up its peer.
      using namespace std::chrono;
      const auto elapsed = nanoseconds((count / (headset ? 4 : 2)) * 1000000000LL /
                                       (headset ? 96000 : 48000));
      const auto deadline = port.next + elapsed;
      // Allow one hardware period of jitter without accumulating a backlog.
      port.next = std::max(deadline, steady_clock::now() - milliseconds(40));
      lock.unlock();
      std::this_thread::sleep_until(deadline);
    }
  }
  return count;
}

int position(const In* stream, int64_t* frames, int64_t* time) {
  Lock lock(input);
  auto& port = stream == rx.stream ? rx : recorder;
  if (!port.time || !frames || !time) return -EAGAIN;
  *frames = port.frames;
  *time = port.time;
  return 0;
}

int standbyIn(audio_stream* stream) {
  Lock lock(input);
  auto& port = reinterpret_cast<In*>(stream) == rx.stream ? rx : recorder;
  port.reading = port.native = false;
  captured.notify_all();
  if (&port == &recorder) recorderMic.enable(false);
  if (!capture) {
    int rc = port.saved.common.standby(stream);
    port.native = rc != 0;
    return rc;
  }
  if (rx.reading || recorder.reading) return 0;
  pcm.reset();
  return capture->common.standby(&capture->common);
}

int openIn(Device* dev, audio_io_handle_t id, audio_devices_t device, audio_config* cfg,
           In** result, audio_input_flags_t flags, const char* address, audio_source_t src) {
  Lock lock(route);
  const bool isBt = dev == bluetooth;
  int rc = (isBt ? bt : original).open_input_stream(dev, id, device, cfg, result, flags, address, src);
  if (rc || !result || !*result || !cfg) return rc;
  auto* stream = *result;
  if (device == AUDIO_DEVICE_IN_TELEPHONY_RX || device == AUDIO_DEVICE_IN_BLE_HEADSET)
    ROUTE_LOG("input bt=%d io=%d src=%d hz=%u mask=%x fmt=%x flags=%x metadata=%d", isBt, id,
              src, cfg->sample_rate, cfg->channel_mask, cfg->format, flags,
              isBt ? !!stream->update_sink_metadata : !!stream->update_sink_metadata_v7);
  if (isBt) {
    if (!mic.stream && inCall && src == AUDIO_SOURCE_VOICE_COMMUNICATION &&
        device == AUDIO_DEVICE_IN_BLE_HEADSET && stream->update_sink_metadata) {
      mic = {stream, *stream};
      stream->update_sink_metadata = source;
    }
    return 0;
  }
  if (!inCall || device != AUDIO_DEVICE_IN_TELEPHONY_RX || cfg->format != AUDIO_FORMAT_PCM_16_BIT ||
      !stream->common.standby || !stream->read || flags & (AUDIO_INPUT_FLAG_MMAP_NOIRQ | AUDIO_INPUT_FLAG_DIRECT)) return 0;
  Lock io(input);
  const bool bridgeSource = src == AUDIO_SOURCE_MIC || src == AUDIO_SOURCE_VOICE_COMMUNICATION;
  if (!rx.stream && bridgeSource && cfg->sample_rate == 96000 &&
      cfg->channel_mask == AUDIO_CHANNEL_IN_STEREO && stream->update_sink_metadata_v7) {
    rx = {stream, *stream, id};
    stream->update_sink_metadata_v7 = sink;
  } else if (!recorder.stream && src == AUDIO_SOURCE_VOICE_CALL && cfg->sample_rate == 48000 &&
             cfg->channel_mask == AUDIO_CHANNEL_IN_MONO) {
    recorder = {stream, *stream, id};
  } else return 0;
  stream->read = readCall;
  stream->common.standby = standbyIn;
  if (stream->get_capture_position) stream->get_capture_position = position;
  return 0;
}

void closeIn(Device* dev, In* stream) {
  Lock lock(route);
  for (auto* port : {&mic, &rx, &recorder}) {
    if (stream && stream == port->stream) {
      port->selected = false;
      if (port == &rx) rxPatch = AUDIO_PATCH_HANDLE_NONE;
      if (port == &recorder) {
        sharedPatch = AUDIO_PATCH_HANDLE_NONE;
        resetPlayback();
      }
      reconcile();
      Lock io(input);
      if (port == &recorder) recorderMic.enable(false);
      *stream = port->saved;
      *port = {};
      captured.notify_all();
      break;
    }
  }
  (dev == bluetooth ? bt : original).close_input_stream(dev, stream);
}

ssize_t writeCall(Out* stream, const void* data, size_t bytes) {
  std::unique_lock<std::mutex> lock(output);
  if (!injection) return savedTx.write(stream, data, bytes);
  if (muted) {
    static const uint8_t silence[8192]{};
    if (bytes > sizeof(silence)) return -EINVAL;
    data = silence;
  }
  pal::bytesWritten = 0;
  const ssize_t n = injection->write(injection, data, bytes);
  if (n <= 0 || n != pal::bytesWritten || size_t(n) != bytes) {
    ROUTE_LOG("uplink write requested=%zu hal=%zd pal=%d", bytes, n, pal::bytesWritten);
    return failIo(lock);
  }
  if (capture) recorderMic.push(data, bytes);
  return n;
}

int mute(Device* dev, bool state) {
  Lock lock(output);
  int rc = original.set_mic_mute(dev, state);
  if (!rc || state) muted = state;
  return rc;
}

int standbyOut(audio_stream* stream) {
  Lock lock(output);
  if (injection) return injection->common.standby(&injection->common);
  return savedTx.common.standby(stream);
}

int openOut(Device* dev, audio_io_handle_t id, audio_devices_t device, audio_output_flags_t flags,
            audio_config* cfg, Out** result, const char* address) {
  Lock lock(route);
  if (dev == bluetooth) {
    const int rc = bt.open_output_stream(dev, id, device, flags, cfg, result, address);
    if (!rc && device == AUDIO_DEVICE_OUT_BLE_HEADSET && result && *result &&
        (*result)->write && (*result)->common.standby) {
      auto& port = outputs[0].stream ? outputs[1] : outputs[0];
      if (port.stream) return rc;
      port.stream = *result;
      port.saved = **result;
      port.stream->write = &port == &outputs[0] ? writeBle<0> : writeBle<1>;
      port.stream->common.standby = &port == &outputs[0] ? standbyBle<0> : standbyBle<1>;
      port.stereoPcm = cfg && cfg->sample_rate == 48000 && cfg->format == AUDIO_FORMAT_PCM_16_BIT &&
                       cfg->channel_mask == AUDIO_CHANNEL_OUT_STEREO;
      port.reset();
    }
    return rc;
  }
  int rc = original.open_output_stream(dev, id, device, flags, cfg, result, address);
  if (!rc && !tx && device == AUDIO_DEVICE_OUT_TELEPHONY_TX && flags == AUDIO_OUTPUT_FLAG_NONE &&
      cfg && cfg->sample_rate == 48000 && cfg->format == AUDIO_FORMAT_PCM_16_BIT &&
      cfg->channel_mask == AUDIO_CHANNEL_OUT_STEREO && result && *result && (*result)->write &&
      (*result)->common.standby) {
    tx = *result;
    txId = id;
    savedTx = *tx;
    tx->write = writeCall;
    tx->common.standby = standbyOut;
  }
  return rc;
}

void closeOut(Device* dev, Out* stream) {
  Lock lock(route);
  if (dev == bluetooth) {
    for (auto& port : outputs) {
      if (!stream || stream != port.stream) continue;
      *stream = port.saved;
      port.stream = nullptr;
      port.fade.cancel();
      port.reset();
      if (!outputs[0].stream && !outputs[1].stream) usedHeadset = false;
      reconcile();
      break;
    }
    return bt.close_output_stream(dev, stream);
  }
  if (stream && stream == tx) {
    txPatch = AUDIO_PATCH_HANDLE_NONE;
    reconcile();
    *stream = savedTx;
    tx = nullptr;
  }
  original.close_output_stream(dev, stream);
}
}  // namespace

static int closeDevice(hw_device_t* device) {
  auto* dev = reinterpret_cast<Device*>(device);
  Lock lock(route);
  const bool isBt = dev == bluetooth;
  for (auto& port : outputs) {
    port.state = Playback::Idle;
    port.fade.cancel();
  }
  usedHeadset = false;
  if (isBt) mic.selected = mic.bound = false;
  else {
    inCall = failed = false;
    rxPatch = sharedPatch = txPatch = AUDIO_PATCH_HANDLE_NONE;
  }
  reconcile();
  *dev = isBt ? bt : original;
  if (isBt) bluetooth = nullptr;
  else primary = nullptr;
  return device->close(device);
}

extern "C" __attribute__((visibility("default"))) void attach_call_adapter(Device* dev, bool isBt) {
  Lock lock(route);
  if (!dev->open_input_stream || !dev->close_input_stream || dev->open_input_stream == openIn) return;
  if (isBt) {
    if (bluetooth) return;
    bluetooth = dev;
    bt = *dev;
    if (bt.open_output_stream && bt.close_output_stream) {
      dev->open_output_stream = openOut;
      dev->close_output_stream = closeOut;
    }
  } else {
    if (primary || dev->common.version < AUDIO_DEVICE_API_VERSION_3_2 || !dev->set_mode ||
        !dev->create_audio_patch || !dev->release_audio_patch || !dev->set_mic_mute ||
        !dev->open_output_stream || !dev->close_output_stream) return;
    primary = dev;
    original = *dev;
    dev->set_mode = setMode;
    dev->set_mic_mute = mute;
    dev->create_audio_patch = createPatch;
    dev->release_audio_patch = releasePatch;
    dev->open_output_stream = openOut;
    dev->close_output_stream = closeOut;
  }
  if (dev->common.close) dev->common.close = closeDevice;
  dev->open_input_stream = openIn;
  dev->close_input_stream = closeIn;
}
