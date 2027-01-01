// SPDX-License-Identifier: Apache-2.0
#pragma once

#include "hook_context.h"

namespace le_mic {

// The controller timestamps each ear separately. Allow up to 1 ms of skew
// within a pair, well below half the shortest LC3 frame (7.5 ms). Unsigned
// differences in both directions handle the 32-bit microsecond clock wrapping.
constexpr bool SameFrame(uint32_t incoming, uint32_t pending) {
  constexpr uint32_t kMaxSkewUs = 1000;
  return incoming - pending <= kMaxSkewUs || pending - incoming <= kMaxSkewUs;
}

// OnCisEvent has already checked for two distinct decoders and pending PCM.
// Replace only the timestamp branch. Stock code still handles loss and mono.
inline uint64_t SelectFrame(hook::Context* context) {
  return SameFrame(context->x[22], context->x[9]) ? hook::kContinue0 : hook::kContinue1;
}

}  // namespace le_mic
