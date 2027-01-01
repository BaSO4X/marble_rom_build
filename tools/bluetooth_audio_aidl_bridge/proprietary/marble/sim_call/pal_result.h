// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <cstdint>
#include <cstring>

// The stock HAL masks failures in VoiceSetDevice and onRead/WriteError.
// Observe only synchronous calls on the adapter's thread. All requests and
// return values pass through unchanged, including calls outside a SIM route.
extern "C" int pal_stream_set_device(void*, uint32_t, void*);
extern "C" int32_t pal_stream_read(void*, void*);
extern "C" int32_t pal_stream_write(void*, void*);

namespace pal {
thread_local bool proxyApplied;
thread_local int32_t bytesRead, bytesWritten;
}

extern "C" __attribute__((visibility("default")))
int sim_stream_set_device(void* handle, uint32_t count, void* devices) {
  // Marble pal_device has a 220-byte stride. The build checks both vendor libs.
  uint32_t tx = 0, rx = 0;
  if (devices && count == 2) {
    memcpy(&tx, devices, sizeof(tx));
    memcpy(&rx, static_cast<char*>(devices) + 220, sizeof(rx));
  }
  const int status = pal_stream_set_device(handle, count, devices);
  pal::proxyApplied = status == 0 && tx == 34 && rx == 16;
  return status;
}

extern "C" __attribute__((visibility("default")))
int32_t sim_stream_read(void* handle, void* buf) {
  return pal::bytesRead = pal_stream_read(handle, buf);
}

extern "C" __attribute__((visibility("default")))
int32_t sim_stream_write(void* handle, void* buf) {
  return pal::bytesWritten = pal_stream_write(handle, buf);
}
