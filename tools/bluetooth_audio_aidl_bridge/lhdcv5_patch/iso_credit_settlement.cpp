/* SPDX-License-Identifier: Apache-2.0 */
#include "iso_credit_settlement.h"

#include "le_phase.h"

// Pointers refer to the donor's aligned atomic_uint16_t fields. A completion
// owns only the credits it removes from used; disconnect owns exchange(0).
// No global clamp: it would hide stream underflow and break other streams.
extern "C" void iso_complete_credits(uint16_t* used, uint16_t* available,
                                      uint16_t reported) {
  uint16_t before = __atomic_load_n(used, __ATOMIC_ACQUIRE);
  uint16_t claimed;
  do {
    claimed = reported < before ? reported : before;
    if (!claimed) return;
  } while (!__atomic_compare_exchange_n(used, &before,
                                        static_cast<uint16_t>(before - claimed),
                                        false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE));
  __atomic_fetch_add(available, claimed, __ATOMIC_ACQ_REL);
  le_phase::NoteCompletion(used, claimed);
}

extern "C" void iso_disconnect_credits(uint16_t* used, uint16_t* available) {
  const uint16_t claimed = __atomic_exchange_n(used, 0, __ATOMIC_ACQ_REL);
  if (claimed) __atomic_fetch_add(available, claimed, __ATOMIC_ACQ_REL);
}
