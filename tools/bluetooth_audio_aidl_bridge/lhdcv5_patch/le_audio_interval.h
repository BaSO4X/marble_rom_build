/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Xiaomi's LE Audio session validator only accepts its vendor coding format,
 * so an AOSP LC3 session (coding_format 0) is rejected and the stack starts
 * the stream with data_interval_us 0. These handlers accept format 0 when the
 * negotiated configuration is complete, and hand back the real interval.
 */

#pragma once

#include "hook_context.h"

namespace le_audio {

// Byte offsets of the negotiated configuration inside the client object.
struct Layout {
  uint32_t channels;        // uint8_t
  uint32_t sample_rate;     // uint32_t
  uint32_t bits_per_sample; // uint8_t
  uint32_t data_interval_us;// uint32_t
  uint32_t client_register;
  uint32_t format_register;
  uint32_t interval_register;
};

// Continuations, in the order the installer fixes up the stub's branch slots:
//   0  the donor's accepted path, using the derived interval register
//   1  the donor's own validation for its vendor format
//   2  the donor's rejected path, which forces the interval to zero
uint64_t ValidateInterval(hook::Context* context, const Layout& layout);

}  // namespace le_audio

extern "C" {
uint64_t le_audio_encoder_interval(hook::Context* context);
uint64_t le_audio_decoder_interval(hook::Context* context);
}
