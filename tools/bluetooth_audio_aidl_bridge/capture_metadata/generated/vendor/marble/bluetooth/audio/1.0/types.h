#ifndef HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_TYPES_H
#define HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_TYPES_H

#include <hidl/HidlSupport.h>
#include <hidl/MQDescriptor.h>
#include <utils/NativeHandle.h>
#include <utils/misc.h>

namespace vendor {
namespace marble {
namespace bluetooth {
namespace audio {
namespace V1_0 {

// Forward declaration for forward reference support:
struct CaptureTrack;

struct CaptureTrack final {
    int32_t source __attribute__ ((aligned(4)));
    float gain __attribute__ ((aligned(4)));
    uint32_t destinationDevice __attribute__ ((aligned(4)));
    ::android::hardware::hidl_string destinationAddress __attribute__ ((aligned(8)));
};

static_assert(offsetof(::vendor::marble::bluetooth::audio::V1_0::CaptureTrack, source) == 0, "wrong offset");
static_assert(offsetof(::vendor::marble::bluetooth::audio::V1_0::CaptureTrack, gain) == 4, "wrong offset");
static_assert(offsetof(::vendor::marble::bluetooth::audio::V1_0::CaptureTrack, destinationDevice) == 8, "wrong offset");
static_assert(offsetof(::vendor::marble::bluetooth::audio::V1_0::CaptureTrack, destinationAddress) == 16, "wrong offset");
static_assert(sizeof(::vendor::marble::bluetooth::audio::V1_0::CaptureTrack) == 32, "wrong size");
static_assert(__alignof(::vendor::marble::bluetooth::audio::V1_0::CaptureTrack) == 8, "wrong alignment");

//
// type declarations for package
//

static inline std::string toString(const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& o);
static inline void PrintTo(const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& o, ::std::ostream*);
static inline bool operator==(const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& lhs, const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& rhs);
static inline bool operator!=(const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& lhs, const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& rhs);

//
// type header definitions for package
//

static inline std::string toString(const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& o) {
    using ::android::hardware::toString;
    std::string os;
    os += "{";
    os += ".source = ";
    os += ::android::hardware::toString(o.source);
    os += ", .gain = ";
    os += ::android::hardware::toString(o.gain);
    os += ", .destinationDevice = ";
    os += ::android::hardware::toString(o.destinationDevice);
    os += ", .destinationAddress = ";
    os += ::android::hardware::toString(o.destinationAddress);
    os += "}"; return os;
}

static inline void PrintTo(const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& o, ::std::ostream* os) {
    *os << toString(o);
}

static inline bool operator==(const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& lhs, const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& rhs) {
    if (lhs.source != rhs.source) {
        return false;
    }
    if (lhs.gain != rhs.gain) {
        return false;
    }
    if (lhs.destinationDevice != rhs.destinationDevice) {
        return false;
    }
    if (lhs.destinationAddress != rhs.destinationAddress) {
        return false;
    }
    return true;
}

static inline bool operator!=(const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& lhs, const ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack& rhs){
    return !(lhs == rhs);
}


}  // namespace V1_0
}  // namespace audio
}  // namespace bluetooth
}  // namespace marble
}  // namespace vendor

//
// global type declarations for package
//


#endif  // HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_TYPES_H
