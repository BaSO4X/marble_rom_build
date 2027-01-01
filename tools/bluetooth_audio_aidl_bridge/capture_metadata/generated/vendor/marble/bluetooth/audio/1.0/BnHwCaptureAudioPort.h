#ifndef HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_BNHWCAPTUREAUDIOPORT_H
#define HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_BNHWCAPTUREAUDIOPORT_H

#include <vendor/marble/bluetooth/audio/1.0/IHwCaptureAudioPort.h>

namespace vendor {
namespace marble {
namespace bluetooth {
namespace audio {
namespace V1_0 {

struct BnHwCaptureAudioPort : public ::android::hidl::base::V1_0::BnHwBase {
    explicit BnHwCaptureAudioPort(const ::android::sp<ICaptureAudioPort> &_hidl_impl);
    explicit BnHwCaptureAudioPort(const ::android::sp<ICaptureAudioPort> &_hidl_impl, const std::string& HidlInstrumentor_package, const std::string& HidlInstrumentor_interface);

    virtual ~BnHwCaptureAudioPort();

    ::android::status_t onTransact(
            uint32_t _hidl_code,
            const ::android::hardware::Parcel &_hidl_data,
            ::android::hardware::Parcel *_hidl_reply,
            uint32_t _hidl_flags = 0,
            TransactCallback _hidl_cb = nullptr) override;


    /**
     * The pure class is what this class wraps.
     */
    typedef ICaptureAudioPort Pure;

    /**
     * Type tag for use in template logic that indicates this is a 'native' class.
     */
    typedef ::android::hardware::details::bnhw_tag _hidl_tag;

    ::android::sp<ICaptureAudioPort> getImpl() { return _hidl_mImpl; }
    // Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.
    static ::android::status_t _hidl_updateCaptureMetadata(
            ::android::hidl::base::V1_0::BnHwBase* _hidl_this,
            const ::android::hardware::Parcel &_hidl_data,
            ::android::hardware::Parcel *_hidl_reply,
            TransactCallback _hidl_cb);



private:
    // Methods from ::android::hardware::bluetooth::audio::V2_0::IBluetoothAudioPort follow.

    // Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.

    // Methods from ::android::hidl::base::V1_0::IBase follow.
    ::android::hardware::Return<void> ping();
    using getDebugInfo_cb = ::android::hidl::base::V1_0::IBase::getDebugInfo_cb;
    ::android::hardware::Return<void> getDebugInfo(getDebugInfo_cb _hidl_cb);

    ::android::sp<ICaptureAudioPort> _hidl_mImpl;
};

}  // namespace V1_0
}  // namespace audio
}  // namespace bluetooth
}  // namespace marble
}  // namespace vendor

#endif  // HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_BNHWCAPTUREAUDIOPORT_H
