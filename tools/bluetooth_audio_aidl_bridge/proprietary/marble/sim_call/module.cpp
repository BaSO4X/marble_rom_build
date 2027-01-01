// SPDX-License-Identifier: Apache-2.0
// A module entry point only. Both modules share one coordinator in the audio service.
#include <hardware/audio.h>
#include <dlfcn.h>
#include <cerrno>

extern "C" void attach_call_adapter(audio_hw_device*, bool);

static int open_device(const hw_module_t*, const char* name, hw_device_t** device) {
  static void* library = dlopen(STOCK_MODULE, RTLD_NOW | RTLD_LOCAL);
  if (!library) return -ENODEV;
  auto* module = static_cast<hw_module_t*>(dlsym(library, HAL_MODULE_INFO_SYM_AS_STR));
  if (!module || !module->methods || !module->methods->open ||
      strcmp(module->id, AUDIO_HARDWARE_MODULE_ID)) return -EINVAL;
  module->dso = library;
  int status = module->methods->open(module, name, device);
  if (!status && *device) attach_call_adapter(reinterpret_cast<audio_hw_device*>(*device), IS_BT);
  return status;
}

static hw_module_methods_t methods = {.open = open_device};
extern "C" {
__attribute__((visibility("default"))) audio_module HAL_MODULE_INFO_SYM = {
    .common = {.tag = HARDWARE_MODULE_TAG,
               .module_api_version = AUDIO_MODULE_API_VERSION_0_1,
               .hal_api_version = HARDWARE_HAL_API_VERSION,
               .id = AUDIO_HARDWARE_MODULE_ID,
               .name = "Marble call adapter",
               .author = "Marble",
               .methods = &methods}};
}
