#ifndef HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_HWTYPES_H
#define HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_HWTYPES_H

#include <vendor/marble/bluetooth/audio/1.0/types.h>


#include <hidl/Status.h>
#include <hwbinder/IBinder.h>
#include <hwbinder/Parcel.h>

namespace vendor {
namespace marble {
namespace bluetooth {
namespace audio {
namespace V1_0 {
::android::status_t readEmbeddedFromParcel(
        const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack &obj,
        const ::android::hardware::Parcel &parcel,
        size_t parentHandle,
        size_t parentOffset);

::android::status_t writeEmbeddedToParcel(
        const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack &obj,
        ::android::hardware::Parcel *parcel,
        size_t parentHandle,
        size_t parentOffset);

}  // namespace V1_0
}  // namespace audio
}  // namespace bluetooth
}  // namespace marble
}  // namespace vendor

#endif  // HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_HWTYPES_H
