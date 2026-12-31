/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * The donor debits one credit per SDU, but the controller returns one per HCI
 * packet and the packet builder prepends a 4-byte SDU header. An SDU that
 * fragments therefore returns more credits than it took. This handler
 * reserves the real packet count before the donor transmits.
 */

#pragma once

#include "hook_context.h"

namespace iso_credit {

// Optional per-stream ceiling on packets in flight, applied when non-zero.
// A deeper controller queue only delays frames, so the experiment can cap it.
void SetInFlightCap(uint32_t packets);

// Continuations, in the order the installer fixes up the stub's branch slots:
//   0  the donor's transmit path, with its own debit already skipped
//   1  the donor's dropped-SDU accounting
//
// `in_flight_cap` is passed in rather than read from the global so the
// reservation can be exercised directly.
uint64_t Reserve(hook::Context* context, uint32_t in_flight_cap);

}  // namespace iso_credit

extern "C" uint64_t iso_credit_reserve(hook::Context* context);
