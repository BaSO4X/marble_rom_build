/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include "donor_image.h"

#include <elf.h>

#include <cstring>

#include "bluetooth_jni_profile.h"

namespace donor {
namespace {

constexpr auto& kExpectedBuildId = bluetooth_jni_profile::kBuildId;

uintptr_t align4(uintptr_t value) { return (value + 3U) & ~uintptr_t{3U}; }

bool note_has_expected_build_id(uintptr_t segment, size_t size) {
  uintptr_t cursor = segment;
  const uintptr_t end = segment + size;
  while (cursor + sizeof(ElfW(Nhdr)) <= end) {
    const auto* note = reinterpret_cast<const ElfW(Nhdr)*>(cursor);
    cursor += sizeof(*note);
    const uintptr_t name = cursor;
    cursor = align4(cursor + note->n_namesz);
    const uintptr_t desc = cursor;
    cursor = align4(cursor + note->n_descsz);
    if (cursor > end) return false;
    if (note->n_type == NT_GNU_BUILD_ID && note->n_namesz >= 3 &&
        std::memcmp(reinterpret_cast<const void*>(name), "GNU", 3) == 0 &&
        note->n_descsz == sizeof(kExpectedBuildId) &&
        std::memcmp(reinterpret_cast<const void*>(desc), kExpectedBuildId,
                    sizeof(kExpectedBuildId)) == 0) {
      return true;
    }
  }
  return false;
}

int find_bluetooth_library(dl_phdr_info* info, size_t, void* data) {
  if (info->dlpi_name == nullptr ||
      std::strstr(info->dlpi_name, "/libbluetooth_jni.so") == nullptr) {
    return 0;
  }
  auto* loaded = static_cast<Image*>(data);
  loaded->base = static_cast<uintptr_t>(info->dlpi_addr);
  loaded->phdrs = info->dlpi_phdr;
  loaded->phnum = info->dlpi_phnum;
  for (size_t i = 0; i < loaded->phnum; ++i) {
    const ElfW(Phdr)& phdr = loaded->phdrs[i];
    if (phdr.p_type == PT_NOTE &&
        note_has_expected_build_id(loaded->base + phdr.p_vaddr, phdr.p_memsz)) {
      loaded->build_id_matches = true;
      break;
    }
  }
  return 1;
}

Image locate() {
  Image image{};
  dl_iterate_phdr(find_bluetooth_library, &image);
  return image;
}

}  // namespace

const Image& Get() {
  static const Image image = locate();
  return image;
}

bool Matches() {
  const Image& image = Get();
  return image.base != 0 && image.build_id_matches;
}

uintptr_t Resolve(uintptr_t offset) {
  const Image& image = Get();
  return image.base == 0 ? 0 : image.base + offset;
}

bool IsExecutable(uintptr_t address) {
  const Image& image = Get();
  for (size_t i = 0; i < image.phnum; ++i) {
    const ElfW(Phdr)& phdr = image.phdrs[i];
    if (phdr.p_type != PT_LOAD || (phdr.p_flags & PF_X) == 0) continue;
    const uintptr_t begin = image.base + phdr.p_vaddr;
    if (address >= begin && address < begin + phdr.p_memsz) return true;
  }
  return false;
}

bool IsReadOnlyData(uintptr_t address, size_t size) {
  if (size == 0 || address > UINTPTR_MAX - size) return false;
  const Image& image = Get();
  const uintptr_t range_end = address + size;
  for (size_t i = 0; i < image.phnum; ++i) {
    const ElfW(Phdr)& phdr = image.phdrs[i];
    const bool is_read_only_load =
        phdr.p_type == PT_LOAD && (phdr.p_flags & PF_R) != 0 &&
        (phdr.p_flags & (PF_W | PF_X)) == 0;
    const bool is_relro = phdr.p_type == PT_GNU_RELRO;
    if (!is_read_only_load && !is_relro) {
      continue;
    }
    const uintptr_t begin = image.base + phdr.p_vaddr;
    const uintptr_t end = begin + phdr.p_memsz;
    if (address >= begin && range_end <= end) return true;
  }
  return false;
}

bool BytesEqual(uintptr_t address, const uint8_t* expected, size_t size) {
  return IsExecutable(address) &&
         std::memcmp(reinterpret_cast<const void*>(address), expected, size) == 0;
}

bool GuardMatches(uintptr_t offset, const uint8_t* bytes, size_t size) {
  const uintptr_t address = Resolve(offset);
  return size != 0 && address != 0 && IsExecutable(address) &&
         IsExecutable(address + size - 1) &&
         std::memcmp(reinterpret_cast<const void*>(address), bytes, size) == 0;
}

}  // namespace donor
