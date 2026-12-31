/* SPDX-License-Identifier: Apache-2.0 */
#include "le_pcm_input.h"

extern "C" __attribute__((visibility("hidden")))
int32_t le_pcm_initialize(void* encoder, const le_pcm::Configuration* local,
                          const le_pcm::Configuration* stream, const void* client,
                          le_pcm::Initialize initialize) {
  return le_pcm::InitializeFromSession(encoder, local, stream, client, initialize);
}
