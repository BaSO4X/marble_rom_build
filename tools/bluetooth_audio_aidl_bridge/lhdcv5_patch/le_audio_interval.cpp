/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include "le_audio_interval.h"
#include "bluetooth_jni_profile.h"

#include <cstring>

namespace le_audio {
namespace {

constexpr uint32_t kLc3Format = 0;
constexpr uint32_t kVendorFormat = 6;

template <typename T>
T load(uintptr_t base, uint32_t offset) {
  T value{};
  std::memcpy(&value, reinterpret_cast<const void*>(base + offset), sizeof(value));
  return value;
}

}  // namespace

uint64_t ValidateInterval(hook::Context* context, const Layout& layout) {
  const uint32_t format = static_cast<uint32_t>(context->x[layout.format_register]);
  // Emulate the replaced CMP Wformat, #6 on every continuation. The shared
  // accepted path is separately checked to kill skipped scratch/flag state.
  const uint32_t difference = format - kVendorFormat;
  context->nzcv = (static_cast<uint64_t>(difference >> 31) << 31) |
      (static_cast<uint64_t>(difference == 0) << 30) |
      (static_cast<uint64_t>(format >= kVendorFormat) << 29) |
      (static_cast<uint64_t>(((format ^ kVendorFormat) &
                             (format ^ difference)) >> 31) << 28);
  if (format == kVendorFormat) return hook::kContinue1;
  if (format != kLc3Format) return hook::kContinue2;

  const uintptr_t client = context->x[layout.client_register];
  // A configuration is only usable once every field has been negotiated; the
  // donor's own checks for its vendor format test exactly these four.
  if (load<uint8_t>(client, layout.channels) == 0) return hook::kContinue2;
  if (load<uint32_t>(client, layout.sample_rate) == 0) return hook::kContinue2;
  if (load<uint8_t>(client, layout.bits_per_sample) == 0) return hook::kContinue2;
  const uint32_t interval = load<uint32_t>(client, layout.data_interval_us);
  if (interval == 0) return hook::kContinue2;

  context->x[layout.interval_register] = interval;
  return hook::kContinue0;
}

}  // namespace le_audio

extern "C" uint64_t le_audio_encoder_interval(hook::Context* context) {
  constexpr le_audio::Layout kEncoder{
      bluetooth_jni_profile::kLeAudioEncoderChannels,
      bluetooth_jni_profile::kLeAudioEncoderSampleRate,
      bluetooth_jni_profile::kLeAudioEncoderBitsPerSample,
      bluetooth_jni_profile::kLeAudioEncoderDataIntervalUs,
      bluetooth_jni_profile::kLeAudioEncoderClientRegister,
      bluetooth_jni_profile::kLeAudioEncoderFormatRegister,
      bluetooth_jni_profile::kLeAudioEncoderIntervalRegister};
  return le_audio::ValidateInterval(context, kEncoder);
}

extern "C" uint64_t le_audio_decoder_interval(hook::Context* context) {
  constexpr le_audio::Layout kDecoder{
      bluetooth_jni_profile::kLeAudioDecoderChannels,
      bluetooth_jni_profile::kLeAudioDecoderSampleRate,
      bluetooth_jni_profile::kLeAudioDecoderBitsPerSample,
      bluetooth_jni_profile::kLeAudioDecoderDataIntervalUs,
      bluetooth_jni_profile::kLeAudioDecoderClientRegister,
      bluetooth_jni_profile::kLeAudioDecoderFormatRegister,
      bluetooth_jni_profile::kLeAudioDecoderIntervalRegister};
  return le_audio::ValidateInterval(context, kDecoder);
}
