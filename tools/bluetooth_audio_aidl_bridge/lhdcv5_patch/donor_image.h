/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Read-only access to the loaded libbluetooth_jni.so every patch targets.
 * Both patches share one lookup, so neither depends on the other running
 * first.
 */

#pragma once

#include <link.h>

#include <cstddef>
#include <cstdint>

namespace donor {

struct Image {
  uintptr_t base;
  const ElfW(Phdr)* phdrs;
  size_t phnum;
  bool build_id_matches;
};

// Located on first use.
const Image& Get();

// True when the loaded library is the build the profile was derived from.
// Every patch refuses to install itself otherwise.
bool Matches();

// Runtime address of a profile offset. Zero when the library is not loaded.
uintptr_t Resolve(uintptr_t offset);

bool IsExecutable(uintptr_t address);
bool IsReadOnlyData(uintptr_t address, size_t size);
bool BytesEqual(uintptr_t address, const uint8_t* expected, size_t size);

// An audited function still matches the bytes the profile recorded for it.
bool GuardMatches(uintptr_t offset, const uint8_t* bytes, size_t size);

}  // namespace donor
