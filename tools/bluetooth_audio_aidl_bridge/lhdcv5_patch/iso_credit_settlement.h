/* SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include <cstdint>

extern "C" void iso_complete_credits(uint16_t* used, uint16_t* available,
                                      uint16_t reported);
extern "C" void iso_disconnect_credits(uint16_t* used, uint16_t* available);
