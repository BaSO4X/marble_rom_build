/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include "hook_installer.h"

#include <sys/mman.h>
#include <unistd.h>

#include <cstdint>
#include <cstring>
#include <initializer_list>

extern "C" {
extern const uint32_t context_stub[], context_end[], context_helper[];
extern const uint32_t context_slot0[], context_slot1[], context_slot2[];
}

namespace hook {
namespace {

size_t offset_in_stub(const uint32_t* label) {
  return reinterpret_cast<uintptr_t>(label) - reinterpret_cast<uintptr_t>(context_stub);
}


struct PageSpan {
  uintptr_t start;
  size_t size;
};

bool page_size_of(size_t* size) {
  const long value = sysconf(_SC_PAGESIZE);
  if (value <= 0 || (value & (value - 1)) != 0) return false;
  *size = static_cast<size_t>(value);
  return true;
}

bool span_of(const void* address, size_t size, PageSpan* span) {
  size_t page_size = 0;
  if (!page_size_of(&page_size)) return false;
  const uintptr_t mask = page_size - 1;
  const uintptr_t begin = reinterpret_cast<uintptr_t>(address) & ~mask;
  const uintptr_t end = (reinterpret_cast<uintptr_t>(address) + size + mask) & ~mask;
  *span = {begin, end - begin};
  return true;
}

// The span covering every edited instruction. Sites may be given in any order.
bool span_of_edits(const SiteEdit* edits, size_t count, size_t max_pages, PageSpan* span) {
  size_t page_size = 0;
  if (count == 0 || !page_size_of(&page_size)) return false;
  uintptr_t lowest = edits[0].address;
  uintptr_t highest = edits[0].address;
  for (size_t i = 1; i < count; ++i) {
    if ((edits[i].address & 3U) != 0) return false;
    if (edits[i].address < lowest) lowest = edits[i].address;
    if (edits[i].address > highest) highest = edits[i].address;
  }
  if ((edits[0].address & 3U) != 0) return false;
  const uintptr_t mask = page_size - 1;
  const uintptr_t start = lowest & ~mask;
  *span = {start, (highest & ~mask) - start + page_size};
  // Bound how much donor text is made writable when a patch edits several sites.
  return span->size / page_size <= max_pages;
}

void write_instructions(const SiteEdit* edits, size_t count, bool restore) {
  for (size_t i = 0; i < count; ++i) {
    const uint32_t value = restore ? edits[i].original : edits[i].replacement;
    std::memcpy(reinterpret_cast<void*>(edits[i].address), &value, sizeof(value));
    __builtin___clear_cache(reinterpret_cast<char*>(edits[i].address),
                            reinterpret_cast<char*>(edits[i].address + 4));
  }
}

}  // namespace

TableStatus ReplaceTable(void* table, const void* replacement, size_t size) {
  // The original is kept on the stack: the mapping may refuse to go read-only
  // again, and a writable function table is worse than no patch.
  uint8_t original[128];
  PageSpan span{};
  if (size == 0 || size > sizeof(original) || !span_of(table, size, &span)) {
    return TableStatus::kNotWritable;
  }
  if (mprotect(reinterpret_cast<void*>(span.start), span.size,
               PROT_READ | PROT_WRITE) != 0) {
    return TableStatus::kNotWritable;
  }
  std::memcpy(original, table, size);
  std::memcpy(table, replacement, size);
  if (mprotect(reinterpret_cast<void*>(span.start), span.size, PROT_READ) == 0) {
    return TableStatus::kInstalled;
  }
  std::memcpy(table, original, size);
  if (mprotect(reinterpret_cast<void*>(span.start), span.size, PROT_READ) != 0) {
    return TableStatus::kRolledBackUnprotected;
  }
  return TableStatus::kRolledBack;
}

PatchStatus PatchInstructions(const SiteEdit* edits, size_t count, size_t max_pages) {
  PageSpan span{};
  if (!span_of_edits(edits, count, max_pages, &span)) return PatchStatus::kNotWritable;
  for (size_t i = 0; i < count; ++i) {
    uint32_t actual;
    std::memcpy(&actual, reinterpret_cast<const void*>(edits[i].address), sizeof(actual));
    if (actual != edits[i].original) return PatchStatus::kUnexpectedInstruction;
  }
  auto protect = [&span](int flags) {
    return mprotect(reinterpret_cast<void*>(span.start), span.size, flags) == 0;
  };
  // Text stays executable across the stores: if the kernel refuses a temporary
  // RWX mapping, leave the donor untouched rather than risk a JNI page that
  // cannot be made executable again.
  if (!protect(PROT_READ | PROT_WRITE | PROT_EXEC)) {
    // A prefix of the range may already have changed before the failure.
    if (!protect(PROT_READ | PROT_EXEC)) _exit(1);
    return PatchStatus::kNotWritable;
  }
  write_instructions(edits, count, /*restore=*/false);
  if (protect(PROT_READ | PROT_EXEC)) return PatchStatus::kInstalled;
  // Reopen the whole range before rolling back: one page may already be RX.
  if (!protect(PROT_READ | PROT_WRITE | PROT_EXEC)) _exit(1);
  write_instructions(edits, count, /*restore=*/true);
  // Never leave the Bluetooth process running with a writable text page.
  if (!protect(PROT_READ | PROT_EXEC)) _exit(1);
  return PatchStatus::kRolledBack;
}

void* AllocateTrampoline(uintptr_t site, size_t* page_size) {
  if (!page_size_of(page_size)) return nullptr;
  const uintptr_t origin = site & ~uintptr_t(*page_size - 1);
  constexpr uintptr_t kStride = 0x10000;
  for (uintptr_t distance = kStride; distance <= 0x4000000; distance += kStride) {
    for (int direction : {1, -1}) {
      if (direction < 0 && origin < distance) continue;
      const uintptr_t candidate = direction > 0 ? origin + distance : origin - distance;
      if ((candidate & (*page_size - 1)) != 0) continue;
      // MAP_FIXED_NOREPLACE must never evict another mapping.
      void* result = mmap(reinterpret_cast<void*>(candidate), *page_size,
                          PROT_READ | PROT_WRITE,
                          MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
      if (result == reinterpret_cast<void*>(candidate)) return result;
      // Old kernels can ignore MAP_FIXED_NOREPLACE and treat the address as a
      // hint. Never patch a branch to a page that landed elsewhere.
      if (result != MAP_FAILED) munmap(result, *page_size);
    }
  }
  return nullptr;
}

bool PublishTrampoline(void* page, size_t page_size, size_t used) {
  if (used > page_size) return false;
  if (mprotect(page, page_size, PROT_READ | PROT_EXEC) != 0) return false;
  auto* bytes = static_cast<char*>(page);
  __builtin___clear_cache(bytes, bytes + used);
  return true;
}

void ReleaseTrampoline(void* page, size_t page_size) { munmap(page, page_size); }

bool InstallCallRedirect(uintptr_t site, uint32_t original, uintptr_t target) {
  size_t page_size = 0;
  auto* page = static_cast<uint8_t*>(AllocateTrampoline(site, &page_size));
  if (page == nullptr) return false;
  // A standard AArch64 range-extension veneer: it interprets no caller
  // registers and no stack offsets, so the callee sees an ordinary call.
  const uint32_t veneer[] = {0x58000050U, 0xd61f0200U};  // ldr x16, +8 ; br x16
  std::memcpy(page, veneer, sizeof(veneer));
  std::memcpy(page + sizeof(veneer), &target, sizeof(target));
  uint32_t call = 0;
  if (!BranchInstruction(site, reinterpret_cast<uintptr_t>(page), &call) ||
      !PublishTrampoline(page, page_size, sizeof(veneer) + sizeof(target))) {
    ReleaseTrampoline(page, page_size);
    return false;
  }
  call |= 0x80000000U;  // B -> BL, so the site still provides the return address
  const SiteEdit edit{site, call, original};
  if (PatchInstructions(&edit, 1) != PatchStatus::kInstalled) {
    ReleaseTrampoline(page, page_size);
    return false;
  }
  return true;
}

bool BranchInstruction(uintptr_t from, uintptr_t to, uint32_t* word) {
  if ((from & 3U) != 0 || (to & 3U) != 0) return false;
  // B has a signed 26-bit word displacement: 128 MiB in either direction.
  const int64_t displacement = static_cast<int64_t>(to) - static_cast<int64_t>(from);
  if (displacement < -(1LL << 27) || displacement >= (1LL << 27)) return false;
  *word = 0x14000000U | (static_cast<uint32_t>(displacement / 4) & 0x03ffffffU);
  return true;
}

size_t ContextStubSize() {
  return reinterpret_cast<uintptr_t>(context_end) -
         reinterpret_cast<uintptr_t>(context_stub);
}

bool RelocateContextStub(uint8_t* page, size_t page_size, size_t offset,
                         Handler handler, const uintptr_t* continuations,
                         size_t count) {
  const size_t size = ContextStubSize();
  if (count == 0 || count > 3 || size == 0 || size % 4 != 0 || offset % 8 != 0 ||
      offset > page_size || size > page_size - offset) {
    return false;
  }
  uint8_t* output = page + offset;
  std::memcpy(output, context_stub, size);
  const size_t helper = offset_in_stub(context_helper);
  if (helper % 8 != 0 || helper + sizeof(handler) > size) return false;
  std::memcpy(output + helper, &handler, sizeof(handler));
  // An unused slot keeps its `b .` placeholder, so a handler returning an
  // unexpected selector would hang the Bluetooth process. Point every slot
  // somewhere real and let the first continuation absorb the surprise.
  const uint32_t* const slots[] = {context_slot0, context_slot1, context_slot2};
  for (size_t i = 0; i < 3; ++i) {
    const uintptr_t target = continuations[i < count ? i : 0];
    const size_t at = offset_in_stub(slots[i]);
    if (at % 4 != 0 || at + 4 > size) return false;
    auto* word = reinterpret_cast<uint32_t*>(output + at);
    if (*word != 0x14000000U ||
        !BranchInstruction(reinterpret_cast<uintptr_t>(word), target, word)) {
      return false;
    }
  }
  return true;
}

}  // namespace hook
