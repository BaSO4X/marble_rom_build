/* SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace le_pcm {
// Audited opaque donor ABI, not a public Android structure definition.
struct Configuration {
  uint8_t bytes[24];
};
static_assert(sizeof(Configuration) == 24);
using Initialize = int32_t (*)(void*, const Configuration*, const Configuration*);

template <typename T>
T Read(const void* object, size_t offset) {
  T value;
  std::memcpy(&value, static_cast<const uint8_t*>(object) + offset, sizeof(value));
  return value;
}

inline int32_t InitializeFromSession(void* encoder, const Configuration* local,
                                     const Configuration* stream, const void* client,
                                     Initialize initialize) {
  const void* codec = Read<const void*>(encoder, 8);
  if (Read<uint8_t>(codec, 0) != 6) return initialize(encoder, local, stream);
  if (!client) return -128;
  const void* source = Read<const void*>(client, 0x278);
  if (!source || Read<uint32_t>(source, 8) != 2 ||
      !Read<const void*>(source, 0xb0)) return -128;
  const uint8_t bits = Read<uint8_t>(source, 0x9c);
  const uint8_t channels = Read<uint8_t>(source, 0x96);
  const uint32_t rate = Read<uint32_t>(source, 0x98);
  if ((bits != 16 && bits != 24) || (channels != 1 && channels != 2) || !rate)
    return -128;

  Configuration input = *local;
  Configuration transport = *stream;
  input.bytes[6] = channels;
  std::memcpy(input.bytes + 8, &rate, sizeof(rate));
  input.bytes[12] = bits;
  transport.bytes[12] = bits;
  return initialize(encoder, &input, &transport);
}
}  // namespace le_pcm
