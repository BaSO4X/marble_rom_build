#ifndef HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_BPHWCAPTUREAUDIOPORT_H
#define HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_BPHWCAPTUREAUDIOPORT_H

#include <hidl/HidlTransportSupport.h>

#include <vendor/marble/bluetooth/audio/1.0/IHwCaptureAudioPort.h>

namespace vendor {
namespace marble {
namespace bluetooth {
namespace audio {
namespace V1_0 {

struct BpHwCaptureAudioPort : public ::android::hardware::BpInterface<ICaptureAudioPort>, public ::android::hardware::details::HidlInstrumentor {
    explicit BpHwCaptureAudioPort(const ::android::sp<::android::hardware::IBinder> &_hidl_impl);

    /**
     * The pure class is what this class wraps.
     */
    typedef ICaptureAudioPort Pure;

    /**
     * Type tag for use in template logic that indicates this is a 'proxy' class.
     */
    typedef ::android::hardware::details::bphw_tag _hidl_tag;

    virtual bool isRemote() const override { return true; }

    void onLastStrongRef(const void* id) override;

    // Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.
    static ::android::hardware::Return<bool>  _hidl_updateCaptureMetadata(::android::hardware::IInterface* _hidl_this, ::android::hardware::details::HidlInstrumentor *_hidl_this_instrumentor, const ::android::hardware::hidl_vec<::vendor::marble::bluetooth::audio::V1_0::CaptureTrack>& tracks);

    // Methods from ::android::hardware::bluetooth::audio::V2_0::IBluetoothAudioPort follow.
    ::android::hardware::Return<void> startStream() override;
    ::android::hardware::Return<void> suspendStream() override;
    ::android::hardware::Return<void> stopStream() override;
    ::android::hardware::Return<void> getPresentationPosition(getPresentationPosition_cb _hidl_cb) override;
    ::android::hardware::Return<void> updateMetadata(const ::android::hardware::audio::common::V5_0::SourceMetadata& sourceMetadata) override;

    // Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.
    ::android::hardware::Return<bool> updateCaptureMetadata(const ::android::hardware::hidl_vec<::vendor::marble::bluetooth::audio::V1_0::CaptureTrack>& tracks) override;

    // Methods from ::android::hidl::base::V1_0::IBase follow.
    ::android::hardware::Return<void> interfaceChain(interfaceChain_cb _hidl_cb) override;
    ::android::hardware::Return<void> debug(const ::android::hardware::hidl_handle& fd, const ::android::hardware::hidl_vec<::android::hardware::hidl_string>& options) override;
    ::android::hardware::Return<void> interfaceDescriptor(interfaceDescriptor_cb _hidl_cb) override;
    ::android::hardware::Return<void> getHashChain(getHashChain_cb _hidl_cb) override;
    ::android::hardware::Return<void> setHALInstrumentation() override;
    ::android::hardware::Return<bool> linkToDeath(const ::android::sp<::android::hardware::hidl_death_recipient>& recipient, uint64_t cookie) override;
    ::android::hardware::Return<void> ping() override;
    ::android::hardware::Return<void> getDebugInfo(getDebugInfo_cb _hidl_cb) override;
    ::android::hardware::Return<void> notifySyspropsChanged() override;
    ::android::hardware::Return<bool> unlinkToDeath(const ::android::sp<::android::hardware::hidl_death_recipient>& recipient) override;

private:
    std::mutex _hidl_mMutex;
    std::vector<::android::sp<::android::hardware::hidl_binder_death_recipient>> _hidl_mDeathRecipients;
};

}  // namespace V1_0
}  // namespace audio
}  // namespace bluetooth
}  // namespace marble
}  // namespace vendor

#endif  // HIDL_GENERATED_VENDOR_MARBLE_BLUETOOTH_AUDIO_V1_0_BPHWCAPTUREAUDIOPORT_H
