/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Installs the native LHDCv5 software encoder into audited Xiaomi Bluetooth
 * builds which expose LHDCv5 negotiation but ship an empty encoder table.
 */

#define LOG_TAG "LhdcV5NativePatch"

#include <android/log.h>
#include <elf.h>
#include <link.h>
#include <sys/system_properties.h>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>

#include "bluetooth_jni_profile.h"
#include "donor_image.h"
#include "hook_installer.h"
#include "hook_manifest.h"
#include "lhdc_patch_guard.h"
#include "le_pcm_input.h"
#include "le_gatt_hold.h"
#include "le_mic.h"
#include "iso_credit_reserve.h"
#include "iso_credit_settlement.h"
#include "le_audio_interval.h"
#include "le_phase.h"
#include "le_phase_shift.h"

extern "C" __attribute__((visibility("hidden")))
int32_t le_pcm_initialize(void* encoder, const le_pcm::Configuration* local,
                          const le_pcm::Configuration* stream, const void* client,
                          le_pcm::Initialize initialize);

#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, LOG_TAG, __VA_ARGS__)
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, LOG_TAG, __VA_ARGS__)
#define LOGW(...) __android_log_print(ANDROID_LOG_WARN, LOG_TAG, __VA_ARGS__)

namespace {

constexpr size_t kBtBufferSize = 4096 + 16;
constexpr uint16_t kAvdtMediaOffset = 23;
constexpr uint16_t kLhdcHeaderLength = 2;
constexpr uint16_t kLhdcBufferOffset = kAvdtMediaOffset + kLhdcHeaderLength;
constexpr uint32_t kLhdcVersion1 = 1;
constexpr uint32_t kQualityAuto = 13;
constexpr uint32_t kQualityHigh1 = 8;
constexpr uint32_t kQualityHigh = 7;
constexpr uint32_t kQualityMid = 6;
constexpr uint32_t kQualityLow = 5;
constexpr uint32_t kQualityLow3 = 3;
constexpr uint32_t kQualityLow1 = 1;
constexpr uint32_t kQualityLow0 = 0;
constexpr uint64_t kLhdcVendorCommandMask = 0xc000;
constexpr uint64_t kLhdcQualityMagic = 0x8000;
constexpr uint64_t kLhdcQualityMask = 0xff;
constexpr size_t kCodecConfigStateOffset = 0x60;
// This Xiaomi build extends AVDT_CODEC_SIZE from AOSP's 20 bytes to 45 bytes.
// copyOutOtaCodecConfig() copies the full vendor buffer, even though LHDCv5
// only consumes the standard leading codec fields below.
constexpr size_t kXiaomiOtaCodecInfoSize = 45;

// Derived from the ROM's own libbluetooth_jni.so at build time.
constexpr uintptr_t kCopyOutOtaCodecConfigOffset =
    bluetooth_jni_profile::kCopyOutOtaCodecConfigOffset;
constexpr uintptr_t kExpectedEncoderTableOffset =
    bluetooth_jni_profile::kLhdcV5EncoderTableOffset;

struct BtHdr {
  uint16_t event;
  uint16_t len;
  uint16_t offset;
  uint16_t layer_specific;
  uint8_t data[];
};

struct EncoderPeerParams {
  bool is_peer_edr;
  bool peer_supports_3mbps;
  uint16_t peer_mtu;
};
static_assert(sizeof(EncoderPeerParams) == 4);

using ReadCallback = uint32_t (*)(uint8_t*, uint32_t);
using EnqueueCallback = bool (*)(BtHdr*, size_t, uint32_t);
using EncoderInit = void (*)(const EncoderPeerParams*, void*, ReadCallback, EnqueueCallback);

struct EncoderInterface {
  EncoderInit encoder_init;
  void (*encoder_cleanup)();
  void (*feeding_reset)();
  void (*feeding_flush)();
  uint64_t (*get_encoder_interval_ms)();
  int (*get_effective_frame_size)();
  void (*send_frames)(uint64_t);
  void (*set_transmit_queue_length)(size_t);
};
static_assert(sizeof(EncoderInterface) == 8 * sizeof(void*));

// getCodecConfig() in the audited Xiaomi build copies these 56 bytes from
// A2dpCodecConfig + 0x60. Reading the stored value avoids depending on the
// large C++ return-value ABI while preserving the Android 17 quality setting.
struct BtavCodecConfig {
  int32_t codec_type;
  int32_t codec_priority;
  uint32_t sample_rate;
  uint32_t bits_per_sample;
  uint32_t channel_mode;
  uint32_t reserved;
  uint64_t codec_specific_1;
  uint64_t codec_specific_2;
  uint64_t codec_specific_3;
  uint64_t codec_specific_4;
};
static_assert(sizeof(BtavCodecConfig) == 56);
static_assert(offsetof(BtavCodecConfig, codec_specific_1) == 24);

extern "C" {
int32_t lhdcv5_enc_ffi_get_handle(uint32_t version, void** handle);
int32_t lhdcv5_enc_ffi_free_handle(void* handle);
int32_t lhdcv5_enc_ffi_init_encoder(void* handle, uint32_t sampling_freq,
                                    uint32_t bits_per_sample, uint32_t bitrate_index,
                                    uint32_t mtu, uint32_t interval);
int32_t lhdcv5_enc_ffi_get_block_size(void* handle, uint32_t* samples_per_frame);
int32_t lhdcv5_enc_ffi_encode(void* handle, const uint8_t* pcm, size_t pcm_len,
                              uint8_t* output, size_t output_len, uint32_t* written_bytes,
                              uint32_t* written_frames);
int32_t lhdcv5_enc_ffi_set_max_bitrate(void* handle, uint32_t bitrate_index);
int32_t lhdcv5_enc_ffi_set_min_bitrate(void* handle, uint32_t bitrate_index);
int32_t lhdcv5_enc_ffi_set_bitrate_index(void* handle, uint32_t bitrate_index,
                                         bool update_quality_status);
}

struct CodecParameters {
  uint32_t sample_rate;
  uint32_t bits_per_sample;
  uint32_t channels;
  uint32_t version;
  uint32_t max_bitrate_index;
  uint32_t min_bitrate_index;
  uint32_t quality_mode_index;
  uint32_t interval_ms;
};

struct EncoderState {
  ReadCallback read_callback;
  EnqueueCallback enqueue_callback;
  void* handle;
  CodecParameters codec;
  uint32_t tx_mtu;
  uint32_t bytes_per_tick;
  uint32_t feeding_counter;
  uint64_t last_frame_us;
  uint32_t timestamp;
  uint32_t sequence;
  size_t transmit_queue_length;
  bool ready;
};

EncoderState g_encoder{};

bool is_empty_encoder_table(const EncoderInterface* table) {
  constexpr uint8_t kReturnOnly[] = {0x5f, 0x24, 0x03, 0xd5, 0xc0, 0x03, 0x5f, 0xd6};
  constexpr uint8_t kInterval20[] = {0x5f, 0x24, 0x03, 0xd5, 0x80, 0x02,
                                     0x80, 0x52, 0xc0, 0x03, 0x5f, 0xd6};
  constexpr uint8_t kFrameSizeZero[] = {0x5f, 0x24, 0x03, 0xd5, 0xe0, 0x03,
                                        0x1f, 0x2a, 0xc0, 0x03, 0x5f, 0xd6};
  const uintptr_t cleanup = reinterpret_cast<uintptr_t>(table->encoder_cleanup);
  const uintptr_t reset = reinterpret_cast<uintptr_t>(table->feeding_reset);
  const uintptr_t flush = reinterpret_cast<uintptr_t>(table->feeding_flush);
  const uintptr_t interval = reinterpret_cast<uintptr_t>(table->get_encoder_interval_ms);
  const uintptr_t frame_size = reinterpret_cast<uintptr_t>(table->get_effective_frame_size);
  const uintptr_t send = reinterpret_cast<uintptr_t>(table->send_frames);
  return donor::BytesEqual(cleanup, kReturnOnly, sizeof(kReturnOnly)) &&
         donor::BytesEqual(reset, kReturnOnly, sizeof(kReturnOnly)) &&
         donor::BytesEqual(flush, kReturnOnly, sizeof(kReturnOnly)) &&
         donor::BytesEqual(interval, kInterval20, sizeof(kInterval20)) &&
         donor::BytesEqual(frame_size, kFrameSizeZero, sizeof(kFrameSizeZero)) &&
         donor::BytesEqual(send, kReturnOnly, sizeof(kReturnOnly)) &&
         donor::IsExecutable(reinterpret_cast<uintptr_t>(table->encoder_init)) &&
         donor::IsExecutable(reinterpret_cast<uintptr_t>(table->set_transmit_queue_length));
}

EncoderInterface* find_empty_encoder_table() {
  const donor::Image& image = donor::Get();
  auto* expected = reinterpret_cast<EncoderInterface*>(
      donor::Resolve(kExpectedEncoderTableOffset));
  if (is_empty_encoder_table(expected)) return expected;

  for (size_t i = 0; i < image.phnum; ++i) {
    const ElfW(Phdr)& phdr = image.phdrs[i];
    if (phdr.p_type != PT_LOAD || (phdr.p_flags & PF_R) == 0 ||
        (phdr.p_flags & PF_X) != 0 || phdr.p_memsz < sizeof(EncoderInterface)) {
      continue;
    }
    uintptr_t cursor = (image.base + phdr.p_vaddr + 7U) & ~uintptr_t{7U};
    const uintptr_t end = image.base + phdr.p_vaddr + phdr.p_memsz -
                          sizeof(EncoderInterface);
    for (; cursor <= end; cursor += sizeof(void*)) {
      auto* candidate = reinterpret_cast<EncoderInterface*>(cursor);
      if (is_empty_encoder_table(candidate)) return candidate;
    }
  }
  return nullptr;
}

bool parse_ota_codec_info(const uint8_t* info, CodecParameters* codec) {
  if (info[0] != 13 || (info[1] >> 4) != 0 || info[2] != 0xff || info[3] != 0x3a ||
      info[4] != 0x05 || info[5] != 0x00 || info[6] != 0x00 || info[7] != 0x35 ||
      info[8] != 0x4c) {
    return false;
  }

  switch (info[9] & 0x35) {
    case 0x20: codec->sample_rate = 44100; break;
    case 0x10: codec->sample_rate = 48000; break;
    case 0x04: codec->sample_rate = 96000; break;
    case 0x01: codec->sample_rate = 192000; break;
    default: return false;
  }
  switch (info[10] & 0x07) {
    case 0x04: codec->bits_per_sample = 16; break;
    case 0x02: codec->bits_per_sample = 24; break;
    default: return false;
  }
  switch (info[10] & 0x30) {
    case 0x00: codec->max_bitrate_index = kQualityHigh1; break;
    case 0x30: codec->max_bitrate_index = kQualityHigh; break;
    case 0x20: codec->max_bitrate_index = kQualityMid; break;
    case 0x10: codec->max_bitrate_index = kQualityLow; break;
  }
  switch (info[10] & 0xc0) {
    case 0xc0: codec->min_bitrate_index = kQualityLow; break;
    case 0x80: codec->min_bitrate_index = kQualityLow3; break;
    case 0x40: codec->min_bitrate_index = kQualityLow1; break;
    case 0x00: codec->min_bitrate_index = kQualityLow0; break;
  }
  codec->version = info[11] & 0x0f;
  if (codec->version != kLhdcVersion1 || (info[11] & 0x10) == 0) return false;
  codec->interval_ms = (info[12] & 0x40) != 0 ? 10 : 20;
  codec->channels = 2;
  return true;
}

void read_quality_mode(const void* codec_config, CodecParameters* codec) {
  BtavCodecConfig config{};
  std::memcpy(&config,
              static_cast<const uint8_t*>(codec_config) + kCodecConfigStateOffset,
              sizeof(config));
  codec->quality_mode_index = kQualityAuto;
  if ((config.codec_specific_1 & kLhdcVendorCommandMask) != kLhdcQualityMagic) {
    return;
  }
  const uint32_t quality =
      static_cast<uint32_t>(config.codec_specific_1 & kLhdcQualityMask);
  if (quality <= kQualityAuto) {
    codec->quality_mode_index = quality;
  } else {
    LOGW("unsupported LHDCv5 quality index %u; using ABR", quality);
  }
}

void encoder_cleanup() {
  if (g_encoder.handle != nullptr) {
    const int32_t result = lhdcv5_enc_ffi_free_handle(g_encoder.handle);
    if (result != 0) LOGE("free handle failed: %d", result);
  }
  std::memset(&g_encoder, 0, sizeof(g_encoder));
}

void feeding_reset() {
  g_encoder.feeding_counter = 0;
  g_encoder.last_frame_us = 0;
  g_encoder.timestamp = 0;
  g_encoder.sequence = 0;
  if (g_encoder.codec.interval_ms != 0) {
    g_encoder.bytes_per_tick =
        g_encoder.codec.sample_rate * g_encoder.codec.bits_per_sample / 8 *
        g_encoder.codec.channels * g_encoder.codec.interval_ms / 1000;
  }
}

void feeding_flush() { g_encoder.feeding_counter = 0; }

uint64_t get_encoder_interval_ms() {
  return g_encoder.codec.interval_ms != 0 ? g_encoder.codec.interval_ms : 20;
}

int get_effective_frame_size() { return static_cast<int>(g_encoder.tx_mtu); }

void encoder_init(const EncoderPeerParams* peer, void* codec_config, ReadCallback read_callback,
                  EnqueueCallback enqueue_callback) {
  encoder_cleanup();
  if (peer == nullptr || codec_config == nullptr || read_callback == nullptr ||
      enqueue_callback == nullptr || peer->peer_mtu <= kLhdcHeaderLength) {
    LOGE("encoder init rejected invalid input");
    return;
  }

  uint8_t ota[kXiaomiOtaCodecInfoSize]{};
  using CopyOutOtaCodecConfig = bool (*)(void*, uint8_t*);
  const uintptr_t copy_out_address =
      donor::Resolve(kCopyOutOtaCodecConfigOffset);
  if (!donor::IsExecutable(copy_out_address)) {
    LOGE("LHDCv5 OTA copy function is outside executable mappings");
    return;
  }
  auto copy_out = reinterpret_cast<CopyOutOtaCodecConfig>(copy_out_address);
  if (!copy_out(codec_config, ota) || !parse_ota_codec_info(ota, &g_encoder.codec)) {
    LOGE("failed to read or parse LHDCv5 OTA configuration");
    return;
  }
  read_quality_mode(codec_config, &g_encoder.codec);

  g_encoder.read_callback = read_callback;
  g_encoder.enqueue_callback = enqueue_callback;
  const uint32_t maximum_buffer_mtu =
      kBtBufferSize - kLhdcBufferOffset - sizeof(BtHdr);
  g_encoder.tx_mtu = std::min<uint32_t>(maximum_buffer_mtu, peer->peer_mtu);
  const uint32_t encoder_mtu = g_encoder.tx_mtu - kLhdcHeaderLength;

  int32_t result = lhdcv5_enc_ffi_get_handle(g_encoder.codec.version, &g_encoder.handle);
  if (result != 0 || g_encoder.handle == nullptr) {
    LOGE("get handle failed: %d", result);
    encoder_cleanup();
    return;
  }
  result = lhdcv5_enc_ffi_init_encoder(
      g_encoder.handle, g_encoder.codec.sample_rate, g_encoder.codec.bits_per_sample,
      g_encoder.codec.quality_mode_index, encoder_mtu, g_encoder.codec.interval_ms);
  if (result == 0) {
    result = lhdcv5_enc_ffi_set_max_bitrate(g_encoder.handle,
                                            g_encoder.codec.max_bitrate_index);
  }
  if (result == 0) {
    result = lhdcv5_enc_ffi_set_min_bitrate(g_encoder.handle,
                                            g_encoder.codec.min_bitrate_index);
  }
  if (result == 0) {
    result = lhdcv5_enc_ffi_set_bitrate_index(
        g_encoder.handle, g_encoder.codec.quality_mode_index, true);
  }
  if (result != 0) {
    LOGE("encoder configuration failed: %d", result);
    encoder_cleanup();
    return;
  }

  g_encoder.ready = true;
  feeding_reset();
  LOGI("encoder ready: %u Hz, %u bit, quality %u, mtu %u, interval %u ms",
       g_encoder.codec.sample_rate, g_encoder.codec.bits_per_sample,
       g_encoder.codec.quality_mode_index, g_encoder.tx_mtu,
       g_encoder.codec.interval_ms);
}

bool read_one_frame(uint8_t* pcm, uint32_t bytes_requested, uint32_t* bytes_read) {
  uint32_t actual = g_encoder.read_callback(pcm, bytes_requested);
  if (actual == 0) return false;
  if (actual < bytes_requested) {
    std::memset(pcm + actual, 0, bytes_requested - actual);
    actual = bytes_requested;
  }
  *bytes_read = actual;
  return true;
}

void encode_frames(uint8_t frame_count, uint32_t samples_per_frame) {
  constexpr size_t kMaxPcmFrameBytes = 1920 * 2 * 4;
  uint8_t pcm[kMaxPcmFrameBytes];
  const uint32_t pcm_bytes_per_frame = samples_per_frame * g_encoder.codec.channels *
                                       g_encoder.codec.bits_per_sample / 8;
  if (pcm_bytes_per_frame == 0 || pcm_bytes_per_frame > sizeof(pcm)) {
    LOGE("invalid PCM frame size: %u", pcm_bytes_per_frame);
    return;
  }

  while (frame_count != 0) {
    auto* buffer = static_cast<BtHdr*>(std::malloc(kBtBufferSize));
    if (buffer == nullptr) {
      LOGE("packet allocation failed");
      return;
    }
    buffer->event = 0;
    buffer->len = 0;
    buffer->offset = kLhdcBufferOffset;
    buffer->layer_specific = 0;
    uint32_t packet_pcm_bytes = 0;
    uint32_t packet_frames = 0;
    uint32_t written = 0;

    do {
      uint32_t read_bytes = 0;
      if (!read_one_frame(pcm, pcm_bytes_per_frame, &read_bytes)) {
        g_encoder.feeding_counter += frame_count * pcm_bytes_per_frame;
        frame_count = 0;
        break;
      }
      uint32_t encoded_frames = 0;
      uint8_t* output = buffer->data + buffer->offset + buffer->len;
      const size_t output_capacity =
          kBtBufferSize - sizeof(BtHdr) - buffer->offset - buffer->len;
      const int32_t result = lhdcv5_enc_ffi_encode(
          g_encoder.handle, pcm, read_bytes, output, output_capacity, &written,
          &encoded_frames);
      if (result != 0 || written > output_capacity) {
        LOGE("encode failed: result=%d written=%u capacity=%zu", result, written,
             output_capacity);
        std::free(buffer);
        return;
      }
      buffer->len = static_cast<uint16_t>(buffer->len + written);
      packet_pcm_bytes += read_bytes;
      packet_frames += encoded_frames;
      --frame_count;
    } while (written == 0 && frame_count != 0);

    if (buffer->len == 0) {
      std::free(buffer);
      continue;
    }
    buffer->layer_specific = static_cast<uint16_t>((g_encoder.sequence++ << 8) |
                                                   (packet_frames << 2));
    std::memcpy(buffer->data, &g_encoder.timestamp, sizeof(g_encoder.timestamp));
    g_encoder.timestamp += packet_frames * samples_per_frame;
    if (!g_encoder.enqueue_callback(buffer, 1, packet_pcm_bytes)) return;
  }
}

void send_frames(uint64_t timestamp_us) {
  if (!g_encoder.ready || g_encoder.handle == nullptr) return;
  uint32_t samples_per_frame = 0;
  const int32_t result =
      lhdcv5_enc_ffi_get_block_size(g_encoder.handle, &samples_per_frame);
  if (result != 0 || samples_per_frame == 0) {
    LOGE("get block size failed: %d, samples=%u", result, samples_per_frame);
    return;
  }
  const uint32_t pcm_bytes_per_frame = samples_per_frame * g_encoder.codec.channels *
                                       g_encoder.codec.bits_per_sample / 8;
  const uint32_t interval_us = g_encoder.codec.interval_ms * 1000;
  uint32_t elapsed_us = interval_us;
  if (g_encoder.last_frame_us != 0 && timestamp_us > g_encoder.last_frame_us) {
    elapsed_us = static_cast<uint32_t>(timestamp_us - g_encoder.last_frame_us);
  }
  g_encoder.last_frame_us = timestamp_us;
  g_encoder.feeding_counter +=
      static_cast<uint32_t>(static_cast<uint64_t>(g_encoder.bytes_per_tick) * elapsed_us /
                            interval_us);
  const uint32_t frames = g_encoder.feeding_counter / pcm_bytes_per_frame;
  g_encoder.feeding_counter -= frames * pcm_bytes_per_frame;
  if (frames != 0) encode_frames(static_cast<uint8_t>(std::min<uint32_t>(frames, 255)),
                                 samples_per_frame);
}

void set_transmit_queue_length(size_t length) { g_encoder.transmit_queue_length = length; }

extern "C" {
extern const uint32_t le_pcm_stub[], le_pcm_end[], le_pcm_return[], le_pcm_helper[];
}

// Experimental per-stream limit on ISO packets in the controller, read when a
// new Bluetooth process starts. Unset or invalid means no limit.
uint32_t iso_in_flight_cap() {
  char value[PROP_VALUE_MAX] = {};
  if (__system_property_get("bluetooth.marble.iso_max_inflight", value) <= 0) return 0;
  char* end = nullptr;
  const unsigned long cap = std::strtoul(value, &end, 10);
  if (end == value || *end != '\0' || cap > 255) {
    LOGW("ignoring invalid bluetooth.marble.iso_max_inflight=%s", value);
    return 0;
  }
  return static_cast<uint32_t>(cap);
}

// Every audited function behind a hook still matches the profile.
template <typename Guards>
bool guards_match(const Guards& guards) {
  for (const auto& guard : guards) {
    if (!donor::GuardMatches(guard.va, guard.bytes, guard.size)) return false;
  }
  return true;
}

LHDC_DECLARE_HOOK(le_audio_interval);

bool install_le_audio_interval_patch() {
  if (!bluetooth_jni_profile::kLeAudioIntervalSupported) {
    LOGW("LE Audio interval structure is not verified for this build; leaving it unchanged");
    return false;
  }
  if (!donor::Matches() || !lhdc_patch_guard::AllowInstall()) return false;

  const uintptr_t encoder = donor::Resolve(bluetooth_jni_profile::kLeAudioEncoderHookVa);
  const uintptr_t decoder = donor::Resolve(bluetooth_jni_profile::kLeAudioDecoderHookVa);
  constexpr uint32_t kEncoderCompare = bluetooth_jni_profile::kLeAudioEncoderOriginal;
  constexpr uint32_t kDecoderCompare = bluetooth_jni_profile::kLeAudioDecoderOriginal;
  const uintptr_t block = donor::Resolve(bluetooth_jni_profile::kLeAudioBlockVa);
  if (!donor::IsExecutable(block) ||
      !donor::IsExecutable(block + sizeof(bluetooth_jni_profile::kLeAudioExpectedBlock) - 1) ||
      !donor::IsExecutable(encoder) || !donor::IsExecutable(decoder) ||
      std::memcmp(reinterpret_cast<const void*>(block),
                  bluetooth_jni_profile::kLeAudioExpectedBlock,
                  sizeof(bluetooth_jni_profile::kLeAudioExpectedBlock)) != 0 ||
      std::memcmp(reinterpret_cast<const void*>(encoder), &kEncoderCompare, 4) != 0 ||
      std::memcmp(reinterpret_cast<const void*>(decoder), &kDecoderCompare, 4) != 0) {
    LOGE("LE Audio hook instructions differ from the generated stock profile");
    return false;
  }
  size_t page_size = 0;
  auto* page = static_cast<uint8_t*>(hook::AllocateTrampoline(encoder, &page_size));
  if (page == nullptr) {
    LOGE("no free page within range of the LE Audio hooks");
    return false;
  }
  const size_t stub_size = hook::ContextStubSize();
  const size_t decoder_offset = (stub_size + 7U) & ~size_t{7U};
  const uintptr_t success = donor::Resolve(bluetooth_jni_profile::kLeAudioSuccessVa);
  const uintptr_t encoder_targets[] = {
      success, donor::Resolve(bluetooth_jni_profile::kLeAudioEncoderSixVa),
      donor::Resolve(bluetooth_jni_profile::kLeAudioEncoderFailureVa)};
  const uintptr_t decoder_targets[] = {
      success, donor::Resolve(bluetooth_jni_profile::kLeAudioDecoderSixVa),
      donor::Resolve(bluetooth_jni_profile::kLeAudioDecoderFailureVa)};
  uint32_t branches[2] = {};
  const bool ready =
      decoder_offset <= page_size && stub_size <= page_size - decoder_offset &&
      hook::RelocateContextStub(page, page_size, 0, &le_audio_encoder_interval,
                                encoder_targets, 3) &&
      hook::RelocateContextStub(page, page_size, decoder_offset,
                                &le_audio_decoder_interval, decoder_targets, 3) &&
      hook::BranchInstruction(encoder, reinterpret_cast<uintptr_t>(page), &branches[0]) &&
      hook::BranchInstruction(decoder, reinterpret_cast<uintptr_t>(page + decoder_offset),
                              &branches[1]);
  if (!ready || !hook::PublishTrampoline(page, page_size, decoder_offset + stub_size)) {
    LOGE("LE Audio trampoline relocation or executable protection failed");
    hook::ReleaseTrampoline(page, page_size);
    return false;
  }
  // Constructor runs before JNI_OnLoad. Only the two audited CMP instructions
  // are replaced; the other formats still run stock code.
  const hook::SiteEdit edits[] = {{encoder, branches[0], kEncoderCompare},
                                  {decoder, branches[1], kDecoderCompare}};
  if (hook::PatchInstructions(edits, 2) != hook::PatchStatus::kInstalled) {
    LOGE("LE Audio hooks could not be written; leaving stock code");
    hook::ReleaseTrampoline(page, page_size);
    return false;
  }
  LOGI("LE Audio interval validation installed for coding_format=0");
  return true;
}

void cancel_connected_le_background(uint8_t client, const le_gatt::Address& address,
                                    bool direct) {
  const auto mark = reinterpret_cast<le_gatt::Remove>(
      donor::Resolve(bluetooth_jni_profile::kLeGattHoldMark));
  const auto remove = reinterpret_cast<le_gatt::RemoveBackground>(
      donor::Resolve(bluetooth_jni_profile::kLeGattHoldRemove));
  le_gatt::CancelConnectedBackground(client, address, direct, mark, remove);
}

#ifdef LE_MIC_PAIR
LHDC_DECLARE_HOOK(le_mic_pair);
static_assert(bluetooth_jni_profile::kLeMicSite != 0, "unverified dual microphone ABI");

bool install_le_mic_pair_patch() {
  using namespace bluetooth_jni_profile;
  if (!donor::Matches() || !lhdc_patch_guard::AllowInstall()) return false;
  if (!guards_match(kLeMicGuards)) {
    LOGE("LE microphone pairing code differs from the verified profile");
    return false;
  }
  const uintptr_t site = donor::Resolve(kLeMicSite);
  const uintptr_t targets[] = {site + 4, donor::Resolve(kLeMicMismatch)};
  size_t size = 0;
  auto* page = static_cast<uint8_t*>(hook::AllocateTrampoline(site, &size));
  if (!page) return false;
  hook::SiteEdit edit{site, 0, kLeMicOriginal};
  if (!hook::RelocateContextStub(page, size, 0, &le_mic::SelectFrame, targets, 2) ||
      !hook::BranchInstruction(site, reinterpret_cast<uintptr_t>(page), &edit.replacement) ||
      !hook::PublishTrampoline(page, size, hook::ContextStubSize()) ||
      hook::PatchInstructions(&edit, 1) != hook::PatchStatus::kInstalled) {
    hook::ReleaseTrampoline(page, size);
    LOGE("LE microphone timestamp branch unchanged");
    return false;
  }
  LOGI("LE microphone timestamp pairing installed");
  return true;
}
#endif

LHDC_DECLARE_HOOK(le_gatt_hold);

bool install_le_gatt_hold_patch() {
  if (!bluetooth_jni_profile::kLeGattHoldSupported || !donor::Matches() ||
      !lhdc_patch_guard::AllowInstall()) return false;
  if (!guards_match(bluetooth_jni_profile::kLeGattHoldGuards)) {
    LOGE("LE GATT hold layout differs from audited build; leaving stock code");
    return false;
  }
  const uintptr_t table = donor::Resolve(bluetooth_jni_profile::kLeGattSwitchVa);
  constexpr auto& expected = bluetooth_jni_profile::kLeGattSwitchBytes;
  if (!donor::IsReadOnlyData(table, sizeof(expected)) ||
      std::memcmp(reinterpret_cast<const void*>(table), expected, sizeof(expected)) != 0) {
    LOGE("LE GATT switch table differs from audited build; leaving stock code");
    return false;
  }
  if (!hook::InstallCallRedirect(donor::Resolve(bluetooth_jni_profile::kLeGattHoldSite),
                                 bluetooth_jni_profile::kLeGattHoldOriginal,
                                 reinterpret_cast<uintptr_t>(&cancel_connected_le_background))) {
    LOGE("LE GATT hold call could not be redirected; leaving stock code");
    return false;
  }
  LOGI("LE Audio connected GATT hold preserved while cancelling background registration");
  return true;
}

LHDC_DECLARE_HOOK(le_pcm);

bool install_le_pcm_patch() {
  if (!bluetooth_jni_profile::kLePcmSupported || !donor::Matches() ||
      !lhdc_patch_guard::AllowInstall()) return false;
  if (!guards_match(bluetooth_jni_profile::kLePcmGuards)) {
    LOGE("PCM session ABI differs from audited build; leaving stock code");
    return false;
  }
  const uintptr_t first = donor::Resolve(bluetooth_jni_profile::kLePcmSites[0]);
  const uintptr_t second = donor::Resolve(bluetooth_jni_profile::kLePcmSites[1]);
  size_t page_size = 0;
  auto* page = static_cast<uint8_t*>(hook::AllocateTrampoline(first, &page_size));
  if (!page) return false;
  const size_t stub_size = reinterpret_cast<uintptr_t>(le_pcm_end) -
                           reinterpret_cast<uintptr_t>(le_pcm_stub);
  const size_t ret = reinterpret_cast<uintptr_t>(le_pcm_return) -
                     reinterpret_cast<uintptr_t>(le_pcm_stub);
  const size_t helper = reinterpret_cast<uintptr_t>(le_pcm_helper) -
                        reinterpret_cast<uintptr_t>(le_pcm_stub);
  const uintptr_t helper_address = reinterpret_cast<uintptr_t>(&le_pcm_initialize);
  uint32_t branches[2] = {};
  // The second copy inherits the first copy's alignment, so the literal slot
  // stays 8-byte aligned only while the stub size is a multiple of eight.
  bool ready = helper % 8 == 0 && stub_size % 8 == 0 &&
               helper + sizeof(helper_address) <= stub_size && stub_size &&
               stub_size <= page_size / 2 && ret < stub_size && ret % 4 == 0;
  for (size_t i = 0; ready && i < 2; ++i) {
    auto* stub = reinterpret_cast<uint32_t*>(page + i * stub_size);
    std::memcpy(stub, le_pcm_stub, stub_size);
    std::memcpy(reinterpret_cast<uint8_t*>(stub) + helper, &helper_address,
                sizeof(helper_address));
    const uintptr_t site = i ? second : first;
    ready = stub[ret / 4] == 0x14000000U &&
        hook::BranchInstruction(reinterpret_cast<uintptr_t>(stub) + ret, site + 4,
                           &stub[ret / 4]) &&
        hook::BranchInstruction(site, reinterpret_cast<uintptr_t>(stub), &branches[i]);
  }
  if (!ready || !hook::PublishTrampoline(page, page_size, 2 * stub_size)) {
    hook::ReleaseTrampoline(page, page_size);
    return false;
  }
  constexpr uint32_t kOriginalCall = 0xd63f0100U;  // blr x8
  const hook::SiteEdit edits[] = {{first, branches[0], kOriginalCall},
                                  {second, branches[1], kOriginalCall}};
  if (hook::PatchInstructions(edits, 2) != hook::PatchStatus::kInstalled) {
    hook::ReleaseTrampoline(page, page_size);
    return false;
  }
  LOGI("LE PCM encoder input follows saved software session (16/24-bit)");
  return true;
}

extern "C" {
extern const uint32_t iso_complete_stub[], iso_complete_end[], iso_complete_return[],
    iso_complete_helper[];
extern const uint32_t iso_disconnect_stub[], iso_disconnect_end[], iso_disconnect_return[],
    iso_disconnect_helper[];
}

LHDC_DECLARE_HOOK(iso_credit);
LHDC_DECLARE_HOOK(iso_settlement);

bool install_iso_credit_patch() {
  using namespace bluetooth_jni_profile;
  if (!kIsoCreditsSupported) {
    LOGW("ISO credit layout is not audited for this build; leaving it unchanged");
    return false;
  }
  if (!donor::Matches() || !lhdc_patch_guard::AllowInstall()) return false;
  if (!guards_match(kIsoCreditGuards)) {
    LOGE("ISO credit instructions differ from audited stock");
    return false;
  }

  const uintptr_t send_site = donor::Resolve(kIsoCreditHookVa);
  size_t page_size = 0;
  auto* page = static_cast<uint8_t*>(hook::AllocateTrampoline(send_site, &page_size));
  if (page == nullptr) {
    LOGE("no free page within range of the ISO credit hooks");
    return false;
  }
  const uintptr_t targets[] = {donor::Resolve(kIsoCreditSuccessVa),
                               donor::Resolve(kIsoCreditFailureVa)};
  const size_t slot_size = (page_size / 3) & ~size_t{7};
  hook::SiteEdit edits[] = {
      {send_site, 0, kIsoCreditHookOriginal},
      {donor::Resolve(kIsoCreditCompleteHookVa), 0, kIsoCreditCompleteOriginal},
      {donor::Resolve(kIsoCreditDisconnectHookVa), 0, kIsoCreditDisconnectOriginal},
  };
  bool ready = hook::RelocateContextStub(page, slot_size, 0, &iso_credit_reserve, targets, 2) &&
      hook::BranchInstruction(send_site, reinterpret_cast<uintptr_t>(page), &edits[0].replacement);
  const struct Stub {
    uintptr_t continuation, helper;
    const uint32_t *begin, *end, *ret, *literal;
  } settlement[] = {
      {donor::Resolve(kIsoCreditCompleteReturnVa), reinterpret_cast<uintptr_t>(&iso_complete_credits),
       iso_complete_stub, iso_complete_end, iso_complete_return, iso_complete_helper},
      {donor::Resolve(kIsoCreditDisconnectReturnVa), reinterpret_cast<uintptr_t>(&iso_disconnect_credits),
       iso_disconnect_stub, iso_disconnect_end, iso_disconnect_return, iso_disconnect_helper},
  };
  for (size_t i = 0; i < 2 && ready; ++i) {
    const auto& stub = settlement[i];
    const auto begin = reinterpret_cast<uintptr_t>(stub.begin);
    const size_t bytes = reinterpret_cast<uintptr_t>(stub.end) - begin;
    const size_t ret = reinterpret_cast<uintptr_t>(stub.ret) - begin;
    const size_t literal = reinterpret_cast<uintptr_t>(stub.literal) - begin;
    ready = bytes && bytes <= slot_size && ret % 4 == 0 && ret + 4 <= bytes &&
            literal % 8 == 0 && literal + sizeof(stub.helper) <= bytes;
    if (!ready) break;
    auto* output = page + (i + 1) * slot_size;
    std::memcpy(output, stub.begin, bytes);
    std::memcpy(output + literal, &stub.helper, sizeof(stub.helper));
    auto* branch = reinterpret_cast<uint32_t*>(output + ret);
    auto& edit = edits[i + 1];
    ready = *branch == 0x14000000U &&
        hook::BranchInstruction(reinterpret_cast<uintptr_t>(branch), stub.continuation, branch) &&
        hook::BranchInstruction(edit.address, reinterpret_cast<uintptr_t>(output), &edit.replacement);
  }
  if (!ready || !hook::PublishTrampoline(page, page_size, 3 * slot_size)) {
    LOGE("ISO credit trampoline relocation or protection failed");
    hook::ReleaseTrampoline(page, page_size);
    return false;
  }

  // The constructor runs before streams exist. Reservation and both settlement
  // paths must change together. These three sites can span three 4 KiB pages.
  const uint32_t cap = iso_in_flight_cap();
  iso_credit::SetInFlightCap(cap);
  if (hook::PatchInstructions(edits, 3, 3) != hook::PatchStatus::kInstalled) {
    LOGE("ISO credit hooks could not be installed; leaving stock accounting");
    hook::ReleaseTrampoline(page, page_size);
    return false;
  }
  LOGI("ISO credits reserved per HCI packet (including SDU header)");
  LOGI("ISO completion and disconnect settle only outstanding stream credits");
  if (cap != 0) LOGI("ISO packets in flight capped at %u per stream", cap);
  return true;
}

LHDC_DECLARE_HOOK(encoder_v5);

LHDC_DECLARE_HOOK(le_phase_shift);

bool install_le_phase_shift_patch() {
  if (!bluetooth_jni_profile::kLePhaseSupported) {
    LOGW("LE send timer layout is not audited for this build; leaving it unchanged");
    return false;
  }
  if (!donor::Matches() || !lhdc_patch_guard::AllowInstall()) return false;
  const uint32_t shift = le_phase_shift::ReadRequestedShift();
  const bool automatic = le_phase_shift::ReadAutomatic();
  if (shift == 0 && !automatic) return false;
  if (!guards_match(bluetooth_jni_profile::kLePhaseGuards)) {
    LOGE("LE send timer differs from the audited build; leaving stock timing");
    return false;
  }
  const struct {
    uintptr_t site;
    uint32_t original;
    hook::Handler handler;
  } hooks[] = {
      {donor::Resolve(bluetooth_jni_profile::kLePhaseStartVa),
       bluetooth_jni_profile::kLePhaseStartOriginal, &le_phase_timer_started},
      {donor::Resolve(bluetooth_jni_profile::kLePhaseStopVa),
       bluetooth_jni_profile::kLePhaseStopOriginal, &le_phase_timer_stopped},
      {donor::Resolve(bluetooth_jni_profile::kLePhaseTickVa),
       bluetooth_jni_profile::kLePhaseTickOriginal, &le_phase_next_tick},
  };
  constexpr size_t kCount = sizeof(hooks) / sizeof(hooks[0]);
  const size_t stub_size = hook::ContextStubSize();
  const size_t stride = (stub_size + 7U) & ~size_t{7U};
  // The three sites are far apart, so each takes a page near its own site.
  uint8_t* pages[kCount] = {};
  size_t page_sizes[kCount] = {};
  hook::SiteEdit edits[kCount] = {};
  bool ready = true;
  for (size_t i = 0; i < kCount && ready; ++i) {
    pages[i] = static_cast<uint8_t*>(
        hook::AllocateTrampoline(hooks[i].site, &page_sizes[i]));
    if (pages[i] == nullptr) {
      ready = false;
      break;
    }
    const uintptr_t resume = hooks[i].site + 4;
    ready = stride <= page_sizes[i] &&
            hook::RelocateContextStub(pages[i], page_sizes[i], 0,
                                      hooks[i].handler, &resume, 1) &&
            hook::PublishTrampoline(pages[i], page_sizes[i], stub_size) &&
            hook::BranchInstruction(hooks[i].site,
                                    reinterpret_cast<uintptr_t>(pages[i]),
                                    &edits[i].replacement);
    edits[i].address = hooks[i].site;
    edits[i].original = hooks[i].original;
  }
  // The three must go live together: the tick hook alone would shift a timer
  // nobody registered, and the start hook alone would register for nothing.
  if (ready) {
    ready = hook::PatchInstructions(&edits[0], 1) == hook::PatchStatus::kInstalled;
    for (size_t i = 1; i < kCount && ready; ++i) {
      ready = hook::PatchInstructions(&edits[i], 1) == hook::PatchStatus::kInstalled;
      if (!ready) {
        // Undo the ones already live by writing their originals back.
        for (size_t done = 0; done < i; ++done) {
          hook::SiteEdit undo{edits[done].address, edits[done].original,
                              edits[done].replacement};
          hook::PatchInstructions(&undo, 1);
        }
      }
    }
  }
  if (!ready) {
    LOGE("LE send timer hooks could not be installed; leaving stock timing");
    for (size_t i = 0; i < kCount; ++i) {
      if (pages[i] != nullptr) hook::ReleaseTrampoline(pages[i], page_sizes[i]);
    }
    return false;
  }
  le_phase_shift::SetRequestedShift(shift);
  le_phase_shift::SetAutomatic(automatic);
  LOGI(automatic ? "LE send timer will hunt for a phase, starting at %u us"
                 : "LE send timer will be slid %u us later",
       shift);
  return true;
}

bool install_encoder_interface() {
  if (!donor::Matches()) {
    LOGE("unsupported libbluetooth_jni build; patch not installed");
    return false;
  }
  if (!lhdc_patch_guard::AllowInstall()) return false;
  EncoderInterface* table = find_empty_encoder_table();
  if (table == nullptr) {
    LOGE("LHDCv5 empty encoder table was not found");
    return false;
  }
  if (!donor::IsReadOnlyData(reinterpret_cast<uintptr_t>(table),
                               sizeof(*table))) {
    LOGE("LHDCv5 encoder table is outside a read-only or RELRO mapping");
    return false;
  }
  const EncoderInterface replacement = {
      encoder_init,         encoder_cleanup, feeding_reset, feeding_flush,
      get_encoder_interval_ms, get_effective_frame_size, send_frames,
      set_transmit_queue_length,
  };
  switch (hook::ReplaceTable(table, &replacement, sizeof(replacement))) {
    case hook::TableStatus::kInstalled:
      break;
    case hook::TableStatus::kNotWritable:
      LOGE("cannot make the encoder table writable");
      return false;
    case hook::TableStatus::kRolledBack:
      LOGE("cannot restore read-only protection on the encoder table");
      return false;
    case hook::TableStatus::kRolledBackUnprotected:
      LOGE("cannot restore read-only protection after rolling back the encoder table");
      return false;
  }
  LOGI("Native LHDCv5 encoder interface installed");
  return true;
}

// How many sends a phase measurement averages over. Shorter follows the
// timer being moved; longer settles.
uint32_t le_phase_report_window() {
  char value[PROP_VALUE_MAX] = {};
  if (__system_property_get("bluetooth.marble.le_phase_window", value) <= 0) {
    return 0;
  }
  char* end = nullptr;
  const unsigned long samples = std::strtoul(value, &end, 10);
  if (end == value || *end != '\0' || samples > 100000) {
    LOGW("ignoring invalid bluetooth.marble.le_phase_window=%s", value);
    return 0;
  }
  return static_cast<uint32_t>(samples);
}

__attribute__((constructor)) void initialize_patch() {
  le_phase::SetReportWindow(le_phase_report_window());
  install_encoder_interface();
  install_le_audio_interval_patch();
  install_iso_credit_patch();
  install_le_pcm_patch();
  install_le_gatt_hold_patch();
#ifdef LE_MIC_PAIR
  install_le_mic_pair_patch();
#endif
  install_le_phase_shift_patch();
}

}  // namespace
