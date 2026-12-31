#define LOG_TAG "vendor.marble.bluetooth.audio@1.0::CaptureAudioPort"

#include <log/log.h>
#include <cutils/trace.h>
#include <hidl/HidlTransportSupport.h>

#include <hidl/Static.h>
#include <hwbinder/ProcessState.h>
#include <utils/Trace.h>
#include <android/hidl/manager/1.0/IServiceManager.h>
#include <vendor/marble/bluetooth/audio/1.0/BpHwCaptureAudioPort.h>
#include <vendor/marble/bluetooth/audio/1.0/BnHwCaptureAudioPort.h>
#include <vendor/marble/bluetooth/audio/1.0/BsCaptureAudioPort.h>
#include <android/hardware/bluetooth/audio/2.0/BpHwBluetoothAudioPort.h>
#include <android/hidl/base/1.0/BpHwBase.h>
#include <hidl/ServiceManagement.h>

namespace vendor {
namespace marble {
namespace bluetooth {
namespace audio {
namespace V1_0 {

const char* ICaptureAudioPort::descriptor("vendor.marble.bluetooth.audio@1.0::ICaptureAudioPort");

__attribute__((constructor)) static void static_constructor() {
    ::android::hardware::details::getBnConstructorMap().set(ICaptureAudioPort::descriptor,
            [](void *iIntf) -> ::android::sp<::android::hardware::IBinder> {
                return new BnHwCaptureAudioPort(static_cast<ICaptureAudioPort *>(iIntf));
            });
    ::android::hardware::details::getBsConstructorMap().set(ICaptureAudioPort::descriptor,
            [](void *iIntf) -> ::android::sp<::android::hidl::base::V1_0::IBase> {
                return new BsCaptureAudioPort(static_cast<ICaptureAudioPort *>(iIntf));
            });
}

__attribute__((destructor))static void static_destructor() {
    ::android::hardware::details::getBnConstructorMap().erase(ICaptureAudioPort::descriptor);
    ::android::hardware::details::getBsConstructorMap().erase(ICaptureAudioPort::descriptor);
}

// Methods from ::android::hardware::bluetooth::audio::V2_0::IBluetoothAudioPort follow.
// no default implementation for: ::android::hardware::Return<void> ICaptureAudioPort::startStream()
// no default implementation for: ::android::hardware::Return<void> ICaptureAudioPort::suspendStream()
// no default implementation for: ::android::hardware::Return<void> ICaptureAudioPort::stopStream()
// no default implementation for: ::android::hardware::Return<void> ICaptureAudioPort::getPresentationPosition(getPresentationPosition_cb _hidl_cb)
// no default implementation for: ::android::hardware::Return<void> ICaptureAudioPort::updateMetadata(const ::android::hardware::audio::common::V5_0::SourceMetadata& sourceMetadata)

// Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.
// no default implementation for: ::android::hardware::Return<bool> ICaptureAudioPort::updateCaptureMetadata(const ::android::hardware::hidl_vec<::vendor::marble::bluetooth::audio::V1_0::CaptureTrack>& tracks)

// Methods from ::android::hidl::base::V1_0::IBase follow.
::android::hardware::Return<void> ICaptureAudioPort::interfaceChain(interfaceChain_cb _hidl_cb){
    _hidl_cb({
        ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort::descriptor,
        ::android::hardware::bluetooth::audio::V2_0::IBluetoothAudioPort::descriptor,
        ::android::hidl::base::V1_0::IBase::descriptor,
    });
    return ::android::hardware::Void();
}

::android::hardware::Return<void> ICaptureAudioPort::debug(const ::android::hardware::hidl_handle& fd, const ::android::hardware::hidl_vec<::android::hardware::hidl_string>& options){
    (void)fd;
    (void)options;
    return ::android::hardware::Void();
}

::android::hardware::Return<void> ICaptureAudioPort::interfaceDescriptor(interfaceDescriptor_cb _hidl_cb){
    _hidl_cb(::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort::descriptor);
    return ::android::hardware::Void();
}

::android::hardware::Return<void> ICaptureAudioPort::getHashChain(getHashChain_cb _hidl_cb){
    _hidl_cb({
        (uint8_t[32]){0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0} /* 0000000000000000000000000000000000000000000000000000000000000000 */,
        (uint8_t[32]){236,237,197,141,188,219,19,80,60,25,192,171,22,10,193,221,5,48,187,20,113,22,65,73,40,45,209,70,60,104,65,133} /* ecedc58dbcdb13503c19c0ab160ac1dd0530bb1471164149282dd1463c684185 */,
        (uint8_t[32]){236,127,215,158,208,45,250,133,188,73,148,38,173,174,62,190,35,239,5,36,243,205,105,87,19,147,36,184,59,24,202,76} /* ec7fd79ed02dfa85bc499426adae3ebe23ef0524f3cd6957139324b83b18ca4c */});
    return ::android::hardware::Void();
}

::android::hardware::Return<void> ICaptureAudioPort::setHALInstrumentation(){
    return ::android::hardware::Void();
}

::android::hardware::Return<bool> ICaptureAudioPort::linkToDeath(const ::android::sp<::android::hardware::hidl_death_recipient>& recipient, uint64_t cookie){
    (void)cookie;
    return (recipient != nullptr);
}

::android::hardware::Return<void> ICaptureAudioPort::ping(){
    return ::android::hardware::Void();
}

::android::hardware::Return<void> ICaptureAudioPort::getDebugInfo(getDebugInfo_cb _hidl_cb){
    ::android::hidl::base::V1_0::DebugInfo info = {};
    info.pid = -1;
    info.ptr = 0;
    info.arch =
    #if defined(__LP64__)
    ::android::hidl::base::V1_0::DebugInfo::Architecture::IS_64BIT
    #else
    ::android::hidl::base::V1_0::DebugInfo::Architecture::IS_32BIT
    #endif
    ;
    _hidl_cb(info);
    return ::android::hardware::Void();
}

::android::hardware::Return<void> ICaptureAudioPort::notifySyspropsChanged(){
    ::android::report_sysprop_change();
    return ::android::hardware::Void();
}

::android::hardware::Return<bool> ICaptureAudioPort::unlinkToDeath(const ::android::sp<::android::hardware::hidl_death_recipient>& recipient){
    return (recipient != nullptr);
}


::android::hardware::Return<::android::sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort>> ICaptureAudioPort::castFrom(const ::android::sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort>& parent, bool /* emitError */) {
    return parent;
}

::android::hardware::Return<::android::sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort>> ICaptureAudioPort::castFrom(const ::android::sp<::android::hardware::bluetooth::audio::V2_0::IBluetoothAudioPort>& parent, bool emitError) {
    return ::android::hardware::details::castInterface<ICaptureAudioPort, ::android::hardware::bluetooth::audio::V2_0::IBluetoothAudioPort, BpHwCaptureAudioPort>(
            parent, "vendor.marble.bluetooth.audio@1.0::ICaptureAudioPort", emitError);
}

::android::hardware::Return<::android::sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort>> ICaptureAudioPort::castFrom(const ::android::sp<::android::hidl::base::V1_0::IBase>& parent, bool emitError) {
    return ::android::hardware::details::castInterface<ICaptureAudioPort, ::android::hidl::base::V1_0::IBase, BpHwCaptureAudioPort>(
            parent, "vendor.marble.bluetooth.audio@1.0::ICaptureAudioPort", emitError);
}

BpHwCaptureAudioPort::BpHwCaptureAudioPort(const ::android::sp<::android::hardware::IBinder> &_hidl_impl)
        : BpInterface<ICaptureAudioPort>(_hidl_impl),
          ::android::hardware::details::HidlInstrumentor("vendor.marble.bluetooth.audio@1.0", "ICaptureAudioPort") {
}

void BpHwCaptureAudioPort::onLastStrongRef(const void* id) {
    {
        std::unique_lock<std::mutex> lock(_hidl_mMutex);
        _hidl_mDeathRecipients.clear();
    }

    BpInterface<ICaptureAudioPort>::onLastStrongRef(id);
}
// Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.
::android::hardware::Return<bool> BpHwCaptureAudioPort::_hidl_updateCaptureMetadata(::android::hardware::IInterface *_hidl_this, ::android::hardware::details::HidlInstrumentor *_hidl_this_instrumentor, const ::android::hardware::hidl_vec<::vendor::marble::bluetooth::audio::V1_0::CaptureTrack>& tracks) {
    #ifdef __ANDROID_DEBUGGABLE__
    bool mEnableInstrumentation = _hidl_this_instrumentor->isInstrumentationEnabled();
    const auto &mInstrumentationCallbacks = _hidl_this_instrumentor->getInstrumentationCallbacks();
    #else
    (void) _hidl_this_instrumentor;
    #endif // __ANDROID_DEBUGGABLE__
    ::android::ScopedTrace PASTE(___tracer, __LINE__) (ATRACE_TAG_HAL, "HIDL::ICaptureAudioPort::updateCaptureMetadata::client");
    #ifdef __ANDROID_DEBUGGABLE__
    if (UNLIKELY(mEnableInstrumentation)) {
        std::vector<void *> _hidl_args;
        _hidl_args.push_back((void *)&tracks);
        for (const auto &callback: mInstrumentationCallbacks) {
            callback(InstrumentationEvent::CLIENT_API_ENTRY, "vendor.marble.bluetooth.audio", "1.0", "ICaptureAudioPort", "updateCaptureMetadata", &_hidl_args);
        }
    }
    #endif // __ANDROID_DEBUGGABLE__

    ::android::hardware::Parcel _hidl_data;
    ::android::hardware::Parcel _hidl_reply;
    ::android::status_t _hidl_err;
    ::android::status_t _hidl_transact_err;
    ::android::hardware::Status _hidl_status;

    bool _hidl_out_accepted;

    _hidl_err = _hidl_data.writeInterfaceToken(BpHwCaptureAudioPort::descriptor);
    if (_hidl_err != ::android::OK) { goto _hidl_error; }

    size_t _hidl_tracks_parent;

    _hidl_err = _hidl_data.writeBuffer(&tracks, sizeof(tracks), &_hidl_tracks_parent);
    if (_hidl_err != ::android::OK) { goto _hidl_error; }

    size_t _hidl_tracks_child;

    _hidl_err = ::android::hardware::writeEmbeddedToParcel(
            tracks,
            &_hidl_data,
            _hidl_tracks_parent,
            0 /* parentOffset */, &_hidl_tracks_child);

    if (_hidl_err != ::android::OK) { goto _hidl_error; }

    for (size_t _hidl_index_0 = 0; _hidl_index_0 < tracks.size(); ++_hidl_index_0) {
        _hidl_err = writeEmbeddedToParcel(
                tracks[_hidl_index_0],
                &_hidl_data,
                _hidl_tracks_child,
                _hidl_index_0 * sizeof(::vendor::marble::bluetooth::audio::V1_0::CaptureTrack));

        if (_hidl_err != ::android::OK) { goto _hidl_error; }

    }

    _hidl_transact_err = ::android::hardware::IInterface::asBinder(_hidl_this)->transact(6 /* updateCaptureMetadata */, _hidl_data, &_hidl_reply, 0 /* flags */);
    if (_hidl_transact_err != ::android::OK)
    {
        _hidl_err = _hidl_transact_err;
        goto _hidl_error;
    }

    _hidl_err = ::android::hardware::readFromParcel(&_hidl_status, _hidl_reply);
    if (_hidl_err != ::android::OK) { goto _hidl_error; }

    if (!_hidl_status.isOk()) { return _hidl_status; }

    _hidl_err = _hidl_reply.readBool(&_hidl_out_accepted);
    if (_hidl_err != ::android::OK) { goto _hidl_error; }

    #ifdef __ANDROID_DEBUGGABLE__
    if (UNLIKELY(mEnableInstrumentation)) {
        std::vector<void *> _hidl_args;
        _hidl_args.push_back((void *)&_hidl_out_accepted);
        for (const auto &callback: mInstrumentationCallbacks) {
            callback(InstrumentationEvent::CLIENT_API_EXIT, "vendor.marble.bluetooth.audio", "1.0", "ICaptureAudioPort", "updateCaptureMetadata", &_hidl_args);
        }
    }
    #endif // __ANDROID_DEBUGGABLE__

    return ::android::hardware::Return<bool>(_hidl_out_accepted);

_hidl_error:
    _hidl_status.setFromStatusT(_hidl_err);
    return ::android::hardware::Return<bool>(_hidl_status);
}


// Methods from ::android::hardware::bluetooth::audio::V2_0::IBluetoothAudioPort follow.
::android::hardware::Return<void> BpHwCaptureAudioPort::startStream(){
    ::android::hardware::Return<void>  _hidl_out = ::android::hardware::bluetooth::audio::V2_0::BpHwBluetoothAudioPort::_hidl_startStream(this, this);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::suspendStream(){
    ::android::hardware::Return<void>  _hidl_out = ::android::hardware::bluetooth::audio::V2_0::BpHwBluetoothAudioPort::_hidl_suspendStream(this, this);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::stopStream(){
    ::android::hardware::Return<void>  _hidl_out = ::android::hardware::bluetooth::audio::V2_0::BpHwBluetoothAudioPort::_hidl_stopStream(this, this);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::getPresentationPosition(getPresentationPosition_cb _hidl_cb){
    ::android::hardware::Return<void>  _hidl_out = ::android::hardware::bluetooth::audio::V2_0::BpHwBluetoothAudioPort::_hidl_getPresentationPosition(this, this, _hidl_cb);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::updateMetadata(const ::android::hardware::audio::common::V5_0::SourceMetadata& sourceMetadata){
    ::android::hardware::Return<void>  _hidl_out = ::android::hardware::bluetooth::audio::V2_0::BpHwBluetoothAudioPort::_hidl_updateMetadata(this, this, sourceMetadata);

    return _hidl_out;
}


// Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.
::android::hardware::Return<bool> BpHwCaptureAudioPort::updateCaptureMetadata(const ::android::hardware::hidl_vec<::vendor::marble::bluetooth::audio::V1_0::CaptureTrack>& tracks){
    ::android::hardware::Return<bool>  _hidl_out = ::vendor::marble::bluetooth::audio::V1_0::BpHwCaptureAudioPort::_hidl_updateCaptureMetadata(this, this, tracks);

    return _hidl_out;
}


// Methods from ::android::hidl::base::V1_0::IBase follow.
::android::hardware::Return<void> BpHwCaptureAudioPort::interfaceChain(interfaceChain_cb _hidl_cb){
    ::android::hardware::Return<void>  _hidl_out = ::android::hidl::base::V1_0::BpHwBase::_hidl_interfaceChain(this, this, _hidl_cb);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::debug(const ::android::hardware::hidl_handle& fd, const ::android::hardware::hidl_vec<::android::hardware::hidl_string>& options){
    ::android::hardware::Return<void>  _hidl_out = ::android::hidl::base::V1_0::BpHwBase::_hidl_debug(this, this, fd, options);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::interfaceDescriptor(interfaceDescriptor_cb _hidl_cb){
    ::android::hardware::Return<void>  _hidl_out = ::android::hidl::base::V1_0::BpHwBase::_hidl_interfaceDescriptor(this, this, _hidl_cb);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::getHashChain(getHashChain_cb _hidl_cb){
    ::android::hardware::Return<void>  _hidl_out = ::android::hidl::base::V1_0::BpHwBase::_hidl_getHashChain(this, this, _hidl_cb);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::setHALInstrumentation(){
    ::android::hardware::Return<void>  _hidl_out = ::android::hidl::base::V1_0::BpHwBase::_hidl_setHALInstrumentation(this, this);

    return _hidl_out;
}

::android::hardware::Return<bool> BpHwCaptureAudioPort::linkToDeath(const ::android::sp<::android::hardware::hidl_death_recipient>& recipient, uint64_t cookie){
    ::android::hardware::ProcessState::self()->startThreadPool();
    ::android::hardware::hidl_binder_death_recipient *binder_recipient = new ::android::hardware::hidl_binder_death_recipient(recipient, cookie, this);
    std::unique_lock<std::mutex> lock(_hidl_mMutex);
    _hidl_mDeathRecipients.push_back(binder_recipient);
    return (remote()->linkToDeath(binder_recipient) == ::android::OK);
}

::android::hardware::Return<void> BpHwCaptureAudioPort::ping(){
    ::android::hardware::Return<void>  _hidl_out = ::android::hidl::base::V1_0::BpHwBase::_hidl_ping(this, this);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::getDebugInfo(getDebugInfo_cb _hidl_cb){
    ::android::hardware::Return<void>  _hidl_out = ::android::hidl::base::V1_0::BpHwBase::_hidl_getDebugInfo(this, this, _hidl_cb);

    return _hidl_out;
}

::android::hardware::Return<void> BpHwCaptureAudioPort::notifySyspropsChanged(){
    ::android::hardware::Return<void>  _hidl_out = ::android::hidl::base::V1_0::BpHwBase::_hidl_notifySyspropsChanged(this, this);

    return _hidl_out;
}

::android::hardware::Return<bool> BpHwCaptureAudioPort::unlinkToDeath(const ::android::sp<::android::hardware::hidl_death_recipient>& recipient){
    std::unique_lock<std::mutex> lock(_hidl_mMutex);
    for (auto it = _hidl_mDeathRecipients.rbegin();it != _hidl_mDeathRecipients.rend();++it) {
        if ((*it)->getRecipient() == recipient) {
            ::android::status_t status = remote()->unlinkToDeath(*it);
            _hidl_mDeathRecipients.erase(it.base()-1);
            return status == ::android::OK;
        }
    }
    return false;
}


BnHwCaptureAudioPort::BnHwCaptureAudioPort(const ::android::sp<ICaptureAudioPort> &_hidl_impl)
        : ::android::hidl::base::V1_0::BnHwBase(_hidl_impl, "vendor.marble.bluetooth.audio@1.0", "ICaptureAudioPort") {
            _hidl_mImpl = _hidl_impl;
            auto prio = ::android::hardware::getMinSchedulerPolicy(_hidl_impl);
            mSchedPolicy = prio.sched_policy;
            mSchedPriority = prio.prio;
            setRequestingSid(::android::hardware::getRequestingSid(_hidl_impl));
}

BnHwCaptureAudioPort::~BnHwCaptureAudioPort() {
    ::android::hardware::details::gBnMap->eraseIfEqual(_hidl_mImpl.get(), this);
}

// Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.
::android::status_t BnHwCaptureAudioPort::_hidl_updateCaptureMetadata(
        ::android::hidl::base::V1_0::BnHwBase* _hidl_this,
        const ::android::hardware::Parcel &_hidl_data,
        ::android::hardware::Parcel *_hidl_reply,
        TransactCallback _hidl_cb) {
    #ifdef __ANDROID_DEBUGGABLE__
    bool mEnableInstrumentation = _hidl_this->isInstrumentationEnabled();
    const auto &mInstrumentationCallbacks = _hidl_this->getInstrumentationCallbacks();
    #endif // __ANDROID_DEBUGGABLE__

    ::android::status_t _hidl_err = ::android::OK;
    if (!_hidl_data.enforceInterface(BnHwCaptureAudioPort::Pure::descriptor)) {
        _hidl_err = ::android::BAD_TYPE;
        return _hidl_err;
    }

    const ::android::hardware::hidl_vec<::vendor::marble::bluetooth::audio::V1_0::CaptureTrack>* tracks;

    size_t _hidl_tracks_parent;

    _hidl_err = _hidl_data.readBuffer(sizeof(*tracks), &_hidl_tracks_parent,  reinterpret_cast<const void **>(&tracks));

    if (_hidl_err != ::android::OK) { return _hidl_err; }

    size_t _hidl_tracks_child;

    _hidl_err = ::android::hardware::readEmbeddedFromParcel(
            const_cast<::android::hardware::hidl_vec<::vendor::marble::bluetooth::audio::V1_0::CaptureTrack> &>(*tracks),
            _hidl_data,
            _hidl_tracks_parent,
            0 /* parentOffset */, &_hidl_tracks_child);

    if (_hidl_err != ::android::OK) { return _hidl_err; }

    for (size_t _hidl_index_0 = 0; _hidl_index_0 < tracks->size(); ++_hidl_index_0) {
        _hidl_err = readEmbeddedFromParcel(
                const_cast<::vendor::marble::bluetooth::audio::V1_0::CaptureTrack &>((*tracks)[_hidl_index_0]),
                _hidl_data,
                _hidl_tracks_child,
                _hidl_index_0 * sizeof(::vendor::marble::bluetooth::audio::V1_0::CaptureTrack));

        if (_hidl_err != ::android::OK) { return _hidl_err; }

    }

    atrace_begin(ATRACE_TAG_HAL, "HIDL::ICaptureAudioPort::updateCaptureMetadata::server");
    #ifdef __ANDROID_DEBUGGABLE__
    if (UNLIKELY(mEnableInstrumentation)) {
        std::vector<void *> _hidl_args;
        _hidl_args.push_back((void *)tracks);
        for (const auto &callback: mInstrumentationCallbacks) {
            callback(InstrumentationEvent::SERVER_API_ENTRY, "vendor.marble.bluetooth.audio", "1.0", "ICaptureAudioPort", "updateCaptureMetadata", &_hidl_args);
        }
    }
    #endif // __ANDROID_DEBUGGABLE__

    bool _hidl_out_accepted = static_cast<ICaptureAudioPort*>(_hidl_this->getImpl().get())->updateCaptureMetadata(*tracks);

    ::android::hardware::writeToParcel(::android::hardware::Status::ok(), _hidl_reply);

    _hidl_err = _hidl_reply->writeBool(_hidl_out_accepted);
    if (_hidl_err != ::android::OK) { goto _hidl_error; }

_hidl_error:
    atrace_end(ATRACE_TAG_HAL);
    #ifdef __ANDROID_DEBUGGABLE__
    if (UNLIKELY(mEnableInstrumentation)) {
        std::vector<void *> _hidl_args;
        _hidl_args.push_back((void *)&_hidl_out_accepted);
        for (const auto &callback: mInstrumentationCallbacks) {
            callback(InstrumentationEvent::SERVER_API_EXIT, "vendor.marble.bluetooth.audio", "1.0", "ICaptureAudioPort", "updateCaptureMetadata", &_hidl_args);
        }
    }
    #endif // __ANDROID_DEBUGGABLE__

    if (_hidl_err != ::android::OK) { return _hidl_err; }
    _hidl_cb(*_hidl_reply);
    return _hidl_err;
}


// Methods from ::android::hardware::bluetooth::audio::V2_0::IBluetoothAudioPort follow.

// Methods from ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort follow.

// Methods from ::android::hidl::base::V1_0::IBase follow.
::android::hardware::Return<void> BnHwCaptureAudioPort::ping() {
    return ::android::hardware::Void();
}
::android::hardware::Return<void> BnHwCaptureAudioPort::getDebugInfo(getDebugInfo_cb _hidl_cb) {
    ::android::hidl::base::V1_0::DebugInfo info = {};
    info.pid = ::android::hardware::details::getPidIfSharable();
    info.ptr = ::android::hardware::details::debuggable()? reinterpret_cast<uint64_t>(this) : 0;
    info.arch =
    #if defined(__LP64__)
    ::android::hidl::base::V1_0::DebugInfo::Architecture::IS_64BIT
    #else
    ::android::hidl::base::V1_0::DebugInfo::Architecture::IS_32BIT
    #endif
    ;
    _hidl_cb(info);
    return ::android::hardware::Void();
}

::android::status_t BnHwCaptureAudioPort::onTransact(
        uint32_t _hidl_code,
        const ::android::hardware::Parcel &_hidl_data,
        ::android::hardware::Parcel *_hidl_reply,
        uint32_t _hidl_flags,
        TransactCallback _hidl_cb) {
    ::android::status_t _hidl_err = ::android::OK;

    switch (_hidl_code) {
        case 1 /* startStream */:
        {
            _hidl_err = ::android::hardware::bluetooth::audio::V2_0::BnHwBluetoothAudioPort::_hidl_startStream(this, _hidl_data, _hidl_reply, _hidl_cb);
            break;
        }

        case 2 /* suspendStream */:
        {
            _hidl_err = ::android::hardware::bluetooth::audio::V2_0::BnHwBluetoothAudioPort::_hidl_suspendStream(this, _hidl_data, _hidl_reply, _hidl_cb);
            break;
        }

        case 3 /* stopStream */:
        {
            _hidl_err = ::android::hardware::bluetooth::audio::V2_0::BnHwBluetoothAudioPort::_hidl_stopStream(this, _hidl_data, _hidl_reply, _hidl_cb);
            break;
        }

        case 4 /* getPresentationPosition */:
        {
            _hidl_err = ::android::hardware::bluetooth::audio::V2_0::BnHwBluetoothAudioPort::_hidl_getPresentationPosition(this, _hidl_data, _hidl_reply, _hidl_cb);
            break;
        }

        case 5 /* updateMetadata */:
        {
            _hidl_err = ::android::hardware::bluetooth::audio::V2_0::BnHwBluetoothAudioPort::_hidl_updateMetadata(this, _hidl_data, _hidl_reply, _hidl_cb);
            break;
        }

        case 6 /* updateCaptureMetadata */:
        {
            _hidl_err = ::vendor::marble::bluetooth::audio::V1_0::BnHwCaptureAudioPort::_hidl_updateCaptureMetadata(this, _hidl_data, _hidl_reply, _hidl_cb);
            break;
        }

        default:
        {
            return ::android::hidl::base::V1_0::BnHwBase::onTransact(
                    _hidl_code, _hidl_data, _hidl_reply, _hidl_flags, _hidl_cb);
        }
    }

    if (_hidl_err == ::android::UNEXPECTED_NULL) {
        _hidl_err = ::android::hardware::writeToParcel(
                ::android::hardware::Status::fromExceptionCode(::android::hardware::Status::EX_NULL_POINTER),
                _hidl_reply);
    }return _hidl_err;
}

BsCaptureAudioPort::BsCaptureAudioPort(const ::android::sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort> impl) : ::android::hardware::details::HidlInstrumentor("vendor.marble.bluetooth.audio@1.0", "ICaptureAudioPort"), mImpl(impl) {
    mOnewayQueue.start(3000 /* similar limit to binderized */);
}

::android::hardware::Return<void> BsCaptureAudioPort::addOnewayTask(std::function<void(void)> fun) {
    if (!mOnewayQueue.push(fun)) {
        return ::android::hardware::Status::fromExceptionCode(
                ::android::hardware::Status::EX_TRANSACTION_FAILED,
                "Passthrough oneway function queue exceeds maximum size.");
    }
    return ::android::hardware::Status();
}

::android::sp<ICaptureAudioPort> ICaptureAudioPort::tryGetService(const std::string &serviceName, const bool getStub) {
    return ::android::hardware::details::getServiceInternal<BpHwCaptureAudioPort>(serviceName, false, getStub);
}

::android::sp<ICaptureAudioPort> ICaptureAudioPort::getService(const std::string &serviceName, const bool getStub) {
    return ::android::hardware::details::getServiceInternal<BpHwCaptureAudioPort>(serviceName, true, getStub);
}

::android::status_t ICaptureAudioPort::registerAsService(const std::string &serviceName) {
    return ::android::hardware::details::registerAsServiceInternal(this, serviceName);
}

bool ICaptureAudioPort::registerForNotifications(
        const std::string &serviceName,
        const ::android::sp<::android::hidl::manager::V1_0::IServiceNotification> &notification) {
    const ::android::sp<::android::hidl::manager::V1_0::IServiceManager> sm
            = ::android::hardware::defaultServiceManager();
    if (sm == nullptr) {
        return false;
    }
    ::android::hardware::Return<bool> success =
            sm->registerForNotifications("vendor.marble.bluetooth.audio@1.0::ICaptureAudioPort",
                    serviceName, notification);
    return success.isOk() && success;
}

static_assert(sizeof(::android::hardware::MQDescriptor<char, ::android::hardware::kSynchronizedReadWrite>) == 32, "wrong size");
static_assert(sizeof(::android::hardware::hidl_handle) == 16, "wrong size");
static_assert(sizeof(::android::hardware::hidl_memory) == 40, "wrong size");
static_assert(sizeof(::android::hardware::hidl_string) == 16, "wrong size");
static_assert(sizeof(::android::hardware::hidl_vec<char>) == 16, "wrong size");

}  // namespace V1_0
}  // namespace audio
}  // namespace bluetooth
}  // namespace marble
}  // namespace vendor
