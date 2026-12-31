/*
 * SPDX-License-Identifier: Apache-2.0
 */

#include "iso_credit_reserve.h"

#include <cstring>

#include "le_phase.h"

namespace iso_credit {
namespace {

// Donor registers live at the patched instruction.
constexpr size_t kSduLengthRegister = 19;
constexpr size_t kImplRegister = 24;
constexpr size_t kStreamRegister = 26;
constexpr size_t kAvailableRegister = 28;

// The controller's ISO data packet length, inside the manager.
constexpr uint32_t kControllerMtuOffset = 0x2a;
// Credits this stream currently holds.
constexpr uint32_t kStreamUsedOffset = 0x10;
// The packet builder always prepends this, without a timestamp.
constexpr uint32_t kSduHeaderBytes = 4;

uint32_t g_in_flight_cap;

}  // namespace

void SetInFlightCap(uint32_t packets) { g_in_flight_cap = packets; }

uint64_t Reserve(hook::Context* context, uint32_t in_flight_cap) {
  const uint32_t sdu = static_cast<uint16_t>(context->x[kSduLengthRegister]);
  uint16_t mtu = 0;
  std::memcpy(&mtu,
              reinterpret_cast<const void*>(context->x[kImplRegister] +
                                            kControllerMtuOffset),
              sizeof(mtu));
  // Keep the donor's own restriction: an SDU larger than one controller
  // buffer is dropped rather than fragmented.
  if (mtu == 0 || sdu > mtu) return hook::kContinue1;
  const uint32_t packets = (sdu + kSduHeaderBytes + mtu - 1) / mtu;

  auto* used = reinterpret_cast<uint16_t*>(context->x[kStreamRegister] +
                                           kStreamUsedOffset);
  // Advisory, like the donor's own read of this counter: one sender thread
  // per stream, so a plain load is enough to decide.
  const uint32_t outstanding = __atomic_load_n(used, __ATOMIC_RELAXED);
  if (in_flight_cap != 0 && outstanding + packets > in_flight_cap) {
    return hook::kContinue1;
  }

  auto* available = reinterpret_cast<uint16_t*>(context->x[kAvailableRegister]);
  uint16_t remaining = __atomic_load_n(available, __ATOMIC_ACQUIRE);
  do {
    if (remaining < packets) return hook::kContinue1;
  } while (!__atomic_compare_exchange_n(
      available, &remaining, static_cast<uint16_t>(remaining - packets),
      /*weak=*/true, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE));

  __atomic_fetch_add(used, static_cast<uint16_t>(packets), __ATOMIC_ACQ_REL);
  le_phase::NoteSend(used, outstanding + packets, packets);
  return hook::kContinue0;
}

}  // namespace iso_credit

extern "C" uint64_t iso_credit_reserve(hook::Context* context) {
  return iso_credit::Reserve(context, iso_credit::g_in_flight_cap);
}
