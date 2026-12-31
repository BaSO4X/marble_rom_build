/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * The donor state a mid-function hook hands to its C++ handler. The stub in
 * context_stub.S saves every register the donor can observe, so a handler may
 * read and write any of them; whatever it leaves in the context is what the
 * donor resumes with.
 *
 * Both hook sites sit inside an ordinary function body whose prologue already
 * built a frame and spilled x30, so the stub may use the stack and call.
 */

#pragma once

#include <cstddef>
#include <cstdint>

namespace hook {

struct Context {
  uint64_t x[31];        // x0 .. x30
  uint64_t nzcv;         // condition flags, in the PSTATE.NZCV bit positions
  uint8_t vector[32][16];  // q0 .. q31
};

static_assert(sizeof(Context) == 0x300, "context_stub.S hard-codes this layout");
static_assert(offsetof(Context, nzcv) == 0xf8, "context_stub.S offset");
static_assert(offsetof(Context, vector) == 0x100, "context_stub.S offset");

// Which continuation the donor resumes at. The installer fixes up one branch
// slot per value, so a hook only needs as many as it actually uses.
enum Continuation : uint64_t {
  kContinue0 = 0,
  kContinue1 = 1,
  kContinue2 = 2,
};

using Handler = uint64_t (*)(Context*);

}  // namespace hook
