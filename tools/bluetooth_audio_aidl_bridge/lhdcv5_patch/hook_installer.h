/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * Shared mechanics for modifying the donor image. Callers own the decision to
 * patch and own their log messages; this module only performs the change and
 * reports what state it left behind.
 *
 * The donor is changed in three ways, one section below each:
 *   - replacing a function table in a read-only mapping
 *   - redirecting a call
 *   - branching out of the middle of a function and back
 */

#pragma once

#include <cstddef>
#include <cstdint>

#include "hook_context.h"

namespace hook {

// ---------------------------------------------------------------- tables ---

enum class TableStatus {
  kInstalled,
  // The mapping could not be made writable; the table is untouched.
  kNotWritable,
  // The table was restored because read-only protection could not be
  // reinstated, and the mapping is read-only again.
  kRolledBack,
  // As above, but the mapping is still writable.
  kRolledBackUnprotected,
};

// Replaces a function table living in a read-only or RELRO mapping.
TableStatus ReplaceTable(void* table, const void* replacement, size_t size);

// ------------------------------------------------------------ call sites ---

// Repoints the BL at `site` to `target`, through a range-extension veneer on
// a nearby page. The original BL still supplies the return address, so the
// replacement runs as an ordinary function.
//
// `target` is an address rather than a typed pointer: the replacement keeps
// the donor's own signature, which this module has no way to name.
bool InstallCallRedirect(uintptr_t site, uint32_t original, uintptr_t target);

// ------------------------------------------------- mid-function branches ---

// One instruction replaced in the donor's text.
struct SiteEdit {
  uintptr_t address;
  uint32_t replacement;
  uint32_t original;
};

enum class PatchStatus {
  kInstalled,
  // At least one site no longer contains its audited original instruction.
  kUnexpectedInstruction,
  // The text could not be made writable; every site is untouched.
  kNotWritable,
  // Read-only protection could not be reinstated, so every site was restored.
  kRolledBack,
};

// Replaces the given instructions as one group: either all of them are live or
// none are. A page left writable after a failed restore stops the process
// rather than leaving the Bluetooth stack running on writable text.
PatchStatus PatchInstructions(const SiteEdit* edits, size_t count, size_t max_pages = 2);

size_t ContextStubSize();

// Copies the shared context template into `page` at `offset`, pointing it at
// `handler` and at one continuation per branch slot it uses.
bool RelocateContextStub(uint8_t* page, size_t page_size, size_t offset,
                         Handler handler, const uintptr_t* continuations,
                         size_t count);

// ------------------------------------------------------------- mechanics ---

// An executable page within AArch64 branch range of `site`, for relocated
// stubs. Returns null when the linker leaves no room, which means the caller
// keeps the stock code rather than patching a branch it cannot reach.
void* AllocateTrampoline(uintptr_t site, size_t* page_size);

// Publishes `used` bytes of a trampoline page as executable.
bool PublishTrampoline(void* page, size_t page_size, size_t used);

void ReleaseTrampoline(void* page, size_t page_size);

// An unconditional AArch64 branch from `from` to `to`. Fails when the target
// is out of range or either end is unaligned.
bool BranchInstruction(uintptr_t from, uintptr_t to, uint32_t* word);

}  // namespace hook
