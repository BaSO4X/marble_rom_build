/* SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include <cstdint>

namespace le_gatt {
struct Address { uint8_t bytes[6]; };
using Remove = bool (*)(uint8_t, const Address&, bool);
using RemoveBackground = bool (*)(uint8_t, const Address&);

// Called only from the audited successful LE Audio OPEN callback, already on
// Bluetooth's main thread. Cancel background registration, NOT the live hold.
inline void CancelConnectedBackground(uint8_t client, const Address& address,
                                      bool direct, Remove mark,
                                      RemoveBackground remove) {
  if (direct || !client || !mark || !remove) return;
  if (mark(client, address, false)) remove(client, address);
}
}  // namespace le_gatt
