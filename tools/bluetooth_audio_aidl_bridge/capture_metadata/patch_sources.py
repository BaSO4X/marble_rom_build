#!/usr/bin/env python3
"""Wire real capture metadata into pinned Android 12L source copies."""
import sys
from pathlib import Path


def replace(path: Path, old: str, new: str) -> None:
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f"expected one capture patch site in {path}: {old[:60]}")
    path.write_text(source.replace(old, new))


def session(root: Path) -> None:
    header = root / "BluetoothAudioSession.h"
    if "GetCapturePort(" in header.read_text():
        raise ValueError("session capture patch is already applied")
    replace(header, "#include <mutex>", "#include <vendor/marble/bluetooth/audio/1.0/ICaptureAudioPort.h>\n#include <mutex>")
    replace(header, "  bool StartStream();", """  // Bind a control request to this observer's current stack interface.
  sp<IBluetoothAudioPort> GetControlPort(uint16_t cookie);
  // Snapshot the negotiated callback for this registered input, not a global
  // callback looked up again when a stale input later reports metadata.
  sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort>
  GetCapturePort(uint16_t cookie);
  bool StartStream();""")
    cpp = root / "BluetoothAudioSession.cpp"
    replace(cpp, "bool BluetoothAudioSession::StartStream() {", """sp<IBluetoothAudioPort> BluetoothAudioSession::GetControlPort(uint16_t cookie) {
  std::lock_guard<std::recursive_mutex> guard(mutex_);
  if (!IsSessionReady() || observers_.count(cookie) != 1) return nullptr;
  return stack_iface_;
}

sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort>
BluetoothAudioSession::GetCapturePort(uint16_t cookie) {
  const auto port = GetControlPort(cookie);
  if (!port) return nullptr;
  // Do not hold the session lock over a remote interfaceChain transaction.
  const auto negotiated =
      ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort::castFrom(port);
  if (!negotiated.isOk() || GetControlPort(cookie) != port) return nullptr;
  return negotiated;
}

bool BluetoothAudioSession::StartStream() {""")


def audio(root: Path) -> None:
    header = root / "device_port_proxy.h"
    if "UpdateSinkMetadata(" in header.read_text():
        raise ValueError("audio capture patch is already applied")
    replace(header, "#include <hardware/audio.h>",
            "#include <hardware/audio.h>\n"
            "#include <vendor/marble/bluetooth/audio/1.0/ICaptureAudioPort.h>\n"
            '#include <atomic>\n#include <chrono>\n#include "le_audio_control.h"')
    replace(header, "  BluetoothStreamState state_;",
            "  std::atomic<BluetoothStreamState> state_;")
    replace(header, "  bool Suspend();", """  bool Suspend();
  __attribute__((visibility("hidden"))) bool IsLeAudio() const;
  // LE standby returns -EINPROGRESS until the stack reports completion.
  __attribute__((visibility("hidden"))) int SuspendForStandby();
  __attribute__((visibility("hidden"))) void RecoverLeStandby();
  __attribute__((visibility("hidden"))) bool RedundantSilence(const void*, size_t) const;""")
    replace(header, "  BluetoothStreamState GetState() const;", """  void UpdateSinkMetadata(const sink_metadata* metadata) const;
  BluetoothStreamState GetState() const;""")
    replace(header, "  void ControlResultHandler(\n", """  __attribute__((visibility("hidden")))
  void ControlResultHandler(bool start_resp,
                            const ::android::hardware::bluetooth::audio::V2_0::Status& status);
  void ControlResultHandler(
""")
    replace(header, "  mutable std::mutex cv_mutex_;", """  mutable std::mutex capture_mutex_;
  uint64_t capture_generation_ = 0;
  sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort> capture_port_;
  mutable std::mutex cv_mutex_;
  uint64_t le_session_generation_ = 0;  // Guarded by cv_mutex_.
  bool le_port_closed_ = false;
  std::chrono::steady_clock::time_point standby_deadline_{};
  ::marble::capture::LePlayback le_playback_;
  __attribute__((visibility("hidden"))) bool CloseLeControl();""")
    cpp = root / "device_port_proxy.cc"
    replace(cpp, '#include "device_port_proxy.h"',
            '#include "device_port_proxy.h"\n#include <cerrno>\n'
            '#include "capture_metadata.h"')
    replace(cpp, "    port->ControlResultHandler(status);",
            "    port->ControlResultHandler(start_resp, status);")
    replace(cpp, "void BluetoothAudioPort::ControlResultHandler(\n", """bool BluetoothAudioPort::IsLeAudio() const {
  return session_type_ == SessionType_2_1::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH ||
         session_type_ == SessionType_2_1::LE_AUDIO_SOFTWARE_DECODED_DATAPATH;
}

bool BluetoothAudioPort::RedundantSilence(const void* data, size_t bytes) const {
  return session_type_ == SessionType_2_1::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH &&
         le_playback_.redundantSilence(data, bytes);
}

void BluetoothAudioPort::ControlResultHandler(
    bool start_resp, const BluetoothAudioStatus& status) {
  if (!IsLeAudio()) {
    ControlResultHandler(status);
    return;
  }
  if (!in_use()) return;
  std::unique_lock<std::mutex> port_lock(cv_mutex_);
  if (le_port_closed_ || state_ == BluetoothStreamState::DISABLED) return;
  if (!start_resp) standby_deadline_ = {};
  LOG(INFO) << "control_result_cb: session_type=" << toString(session_type_)
            << ", start_resp=" << start_resp << ", previous_state=" << state_
            << ", status=" << toString(status);
  if (!start_resp &&
      static_cast<uint8_t>(status) == ::marble::capture::kLeAudioReconfiguration) {
    state_ = BluetoothStreamState::RECONFIGURING;
  } else if (start_resp && state_ == BluetoothStreamState::STARTING) {
    state_ = status == BluetoothAudioStatus::SUCCESS
                 ? BluetoothStreamState::STARTED
                 : BluetoothStreamState::STANDBY;
  } else if (!start_resp &&
             (state_ == BluetoothStreamState::SUSPENDING ||
              state_ == BluetoothStreamState::RECONFIGURING)) {
    // A suspend ACK must complete a suspend or reconfiguration, even if a
    // previous standby already returned to the framework.
    state_ = status == BluetoothAudioStatus::SUCCESS
                 ? BluetoothStreamState::STANDBY
                 : BluetoothStreamState::DISABLED;
  } else {
    return;
  }
  if (session_type_ == SessionType_2_1::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH) {
    if (state_ == BluetoothStreamState::STARTED) le_playback_.started();
    else le_playback_.release();
  }
  port_lock.unlock();
  internal_cv_.notify_all();
}

void BluetoothAudioPort::ControlResultHandler(
""")
    replace(cpp, "  state_ = BluetoothStreamState::STANDBY;\n\n  auto control_result_cb", """  state_ = BluetoothStreamState::STANDBY;
  uint64_t capture_generation;
  {
    std::lock_guard<std::mutex> lock(capture_mutex_);
    capture_generation = capture_generation_;
  }

  auto control_result_cb""")
    replace(cpp, """  return (cookie_ != android::bluetooth::audio::kObserversCookieUndefined);
}

bool BluetoothAudioPort::init_session_type""", """  if (cookie_ != android::bluetooth::audio::kObserversCookieUndefined &&
      session_type_ == SessionType_2_1::LE_AUDIO_SOFTWARE_DECODED_DATAPATH) {
    const auto session = BluetoothAudioSessionInstance_2_1::GetSessionInstance(session_type_);
    const auto port = session->GetAudioSession()->GetCapturePort(cookie_);
    std::lock_guard<std::mutex> lock(capture_mutex_);
    if (capture_generation_ == capture_generation) capture_port_ = port;
  }
  return (cookie_ != android::bluetooth::audio::kObserversCookieUndefined);
}

bool BluetoothAudioPort::init_session_type""")
    replace(cpp, "void BluetoothAudioPort::TearDown() {", """void BluetoothAudioPort::TearDown() {
  if (IsLeAudio()) CloseLeControl();
  {
    std::lock_guard<std::mutex> lock(capture_mutex_);
    ++capture_generation_;
    capture_port_.clear();
  }""")
    replace(cpp, "void BluetoothAudioPort::SessionChangedHandler() {", """void BluetoothAudioPort::SessionChangedHandler() {
  {
    std::lock_guard<std::mutex> lock(capture_mutex_);
    ++capture_generation_;
    capture_port_.clear();  // A fresh input must bind the replacement session.
  }
  if (IsLeAudio()) {
    if (!in_use()) return;
    const bool ready = BluetoothAudioSessionControl_2_1::IsSessionReady(session_type_);
    {
      std::lock_guard<std::mutex> lock(cv_mutex_);
      if (le_port_closed_) return;
      ++le_session_generation_;
      le_playback_.release();
      state_ = ready ? BluetoothStreamState::STANDBY : BluetoothStreamState::DISABLED;
    }
    internal_cv_.notify_all();
    return;
  }""")
    replace(cpp, "bool BluetoothAudioPort::Suspend() {", """// A lost standby ACK must not wedge every later read/write. On renewed demand
// retire the abandoned operation on its own port. Never restart a closed or
// replaced session, and leave reconfiguration to its own completion callback.
void BluetoothAudioPort::RecoverLeStandby() {
  if (!IsLeAudio() || state_ != BluetoothStreamState::SUSPENDING) return;
  uint64_t generation;
  uint16_t cookie;
  {
    std::lock_guard<std::mutex> lock(cv_mutex_);
    if (le_port_closed_ || state_ != BluetoothStreamState::SUSPENDING ||
        standby_deadline_ == std::chrono::steady_clock::time_point{} ||
        std::chrono::steady_clock::now() < standby_deadline_) return;
    generation = le_session_generation_;
    cookie = cookie_;
  }
  const auto session = BluetoothAudioSessionInstance_2_1::GetSessionInstance(session_type_);
  const auto port = session->GetAudioSession()->GetControlPort(cookie);
  {
    std::lock_guard<std::mutex> lock(cv_mutex_);
    if (generation != le_session_generation_ || state_ != BluetoothStreamState::SUSPENDING) return;
    standby_deadline_ = {};
    if (session_type_ == SessionType_2_1::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH &&
        le_playback_.release()) {
      state_ = BluetoothStreamState::STANDBY;
      return;
    }
    state_ = BluetoothStreamState::DISABLED;
  }
  const bool stopped = port && port->stopStream().isOk();
  std::lock_guard<std::mutex> lock(cv_mutex_);
  if (stopped && generation == le_session_generation_) state_ = BluetoothStreamState::STANDBY;
}

int BluetoothAudioPort::SuspendForStandby() {
  uint64_t generation;
  uint16_t cookie;
  {
    std::lock_guard<std::mutex> lock(cv_mutex_);
    if (le_port_closed_ || !in_use()) return -ENODEV;
    switch (state_.load()) {
      case BluetoothStreamState::DISABLED:
      case BluetoothStreamState::STANDBY:
        return 0;
      case BluetoothStreamState::SUSPENDING:
      case BluetoothStreamState::RECONFIGURING:
        return -EINPROGRESS;
      case BluetoothStreamState::STARTED:
        generation = le_session_generation_;
        cookie = cookie_;
        break;
      default:
        return -EBUSY;
    }
  }

  // Look up the target without the port lock. Session callbacks run under the
  // session lock and advance the generation before a replacement is visible.
  const auto session = BluetoothAudioSessionInstance_2_1::GetSessionInstance(session_type_);
  const auto port = session->GetAudioSession()->GetControlPort(cookie);
  {
    std::lock_guard<std::mutex> lock(cv_mutex_);
    if (!port || generation != le_session_generation_) return -EIO;
    if (state_ != BluetoothStreamState::STARTED) return -EBUSY;
    // A short system sound must not suspend the spatial music output.
    if (session_type_ == SessionType_2_1::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH &&
        le_playback_.release()) {
      state_ = BluetoothStreamState::STANDBY;
      return 0;
    }
    state_ = BluetoothStreamState::SUSPENDING;
    standby_deadline_ = std::chrono::steady_clock::now() + std::chrono::milliseconds(kMaxWaitingTimeMs);
  }

  // Keep both locks free across IPC. Only the stack callback completes suspend.
  const bool sent = port->suspendStream().isOk();
  std::lock_guard<std::mutex> lock(cv_mutex_);
  if (generation != le_session_generation_) return -EIO;
  if (!sent && state_ == BluetoothStreamState::SUSPENDING) {
    state_ = BluetoothStreamState::DISABLED;
    internal_cv_.notify_all();
    return -EIO;
  }
  switch (state_.load()) {
    case BluetoothStreamState::STANDBY:
      return 0;
    case BluetoothStreamState::SUSPENDING:
    case BluetoothStreamState::RECONFIGURING:
      return -EINPROGRESS;
    default:
      return -EIO;
  }
}

bool BluetoothAudioPort::Suspend() {""")
    replace(cpp, "void BluetoothAudioPort::Stop() {", """bool BluetoothAudioPort::CloseLeControl() {
  bool peer_active;
  {
    std::lock_guard<std::mutex> lock(cv_mutex_);
    peer_active = session_type_ == SessionType_2_1::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH &&
                  le_playback_.release();
    le_port_closed_ = true;
    ++le_session_generation_;
    state_ = BluetoothStreamState::DISABLED;
  }
  internal_cv_.notify_all();
  return peer_active;
}

void BluetoothAudioPort::Stop() {""")
    replace(cpp, """  state_ = BluetoothStreamState::DISABLED;
  BluetoothAudioSessionControl_2_1::StopStream(session_type_);""", """  if (IsLeAudio()) {
    if (CloseLeControl()) return;
  } else {
    state_ = BluetoothStreamState::DISABLED;
  }
  BluetoothAudioSessionControl_2_1::StopStream(session_type_);""")
    replace(cpp, "BluetoothStreamState BluetoothAudioPort::GetState() const { return state_; }", """void BluetoothAudioPort::UpdateSinkMetadata(const sink_metadata* metadata) const {
  using Capture = ::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort;
  using Track = ::vendor::marble::bluetooth::audio::V1_0::CaptureTrack;
  ::android::hardware::hidl_vec<Track> tracks;
  if (!::marble::capture::CopyLegacy(metadata, &tracks)) {
    LOG(WARNING) << "capture metadata rejected: invalid payload";
    return;
  }
  sp<Capture> port;
  {
    std::lock_guard<std::mutex> lock(capture_mutex_);
    port = capture_port_;
  }
  if (!port) {
    LOG(WARNING) << "capture metadata unavailable: no negotiated session callback";
    return;
  }
  const auto result = port->updateCaptureMetadata(tracks);
  if (!result.isOk() || !static_cast<bool>(result)) {
    LOG(WARNING) << "capture metadata forwarding failed";
  }
}

BluetoothStreamState BluetoothAudioPort::GetState() const { return state_; }""")
    replace(root / "stream_apis.h", "  UNKNOWN,\n", "  UNKNOWN,\n  RECONFIGURING,\n")
    stream = root / "stream_apis.cc"
    replace(stream, "    case BluetoothStreamState::UNKNOWN:\n", """    case BluetoothStreamState::RECONFIGURING:
      return os << "RECONFIGURING";
    case BluetoothStreamState::UNKNOWN:
""")
    replace(stream, """  lock.unlock();
  totalWritten = out->bluetooth_output_.WriteData(buffer, bytes);""", """  // The old mixer keeps writing silence until standby. Pace those empty
  // periods locally, retaining the HAL's normal frame accounting.
  constexpr size_t frameBytes = 2 * sizeof(int16_t);
  constexpr size_t maxPeriodBytes = 48000 * frameBytes / 10;  // 100 ms
  const bool paceSilence = out->sample_rate_ == 48000 &&
      out->format_ == AUDIO_FORMAT_PCM_16_BIT &&
      out->channel_mask_ == AUDIO_CHANNEL_OUT_STEREO &&
      bytes <= maxPeriodBytes && bytes % frameBytes == 0 &&
      out->bluetooth_output_.RedundantSilence(buffer, bytes);
  lock.unlock();
  if (paceSilence) {
    usleep(bytes / frameBytes * 1000000ULL / 48000);
    totalWritten = bytes;
  } else {
    totalWritten = out->bluetooth_output_.WriteData(buffer, bytes);
  }""")
    resume = """  } else if (out->bluetooth_output_.GetState() ==
                 BluetoothStreamState::STARTING ||
             out->bluetooth_output_.GetState() ==
                 BluetoothStreamState::SUSPENDING) {"""
    # The same transition check is used by pause, standby and resume.
    source = stream.read_text()
    if source.count(resume) != 3:
        raise ValueError("expected three output transition checks")
    stream.write_text(source.replace(resume, resume.replace(
        "BluetoothStreamState::SUSPENDING)", """BluetoothStreamState::SUSPENDING ||
             out->bluetooth_output_.GetState() ==
                 BluetoothStreamState::RECONFIGURING)""")))
    replace(stream, """               << " being standby (suspend)";
  if (out->bluetooth_output_.GetState() == BluetoothStreamState::STARTED) {""", """               << " being standby (suspend)";
  if (out->bluetooth_output_.IsLeAudio()) {
    if (out->bluetooth_output_.GetState() == BluetoothStreamState::STARTED) {
      out->frames_rendered_ = 0;
    }
    return out->bluetooth_output_.SuspendForStandby();
  }
  if (out->bluetooth_output_.GetState() == BluetoothStreamState::STARTED) {""")
    replace(stream, """               << " being standby (suspend)";

  /* Give some time to start up */""", """               << " being standby (suspend)";
  if (in->bluetooth_input_.IsLeAudio()) {
    return in->bluetooth_input_.SuspendForStandby();
  }

  /* Give some time to start up */""")
    replace(stream, """    } else if (in->bluetooth_input_.GetState() ==
               BluetoothStreamState::SUSPENDING) {""", """    } else if (in->bluetooth_input_.GetState() ==
                   BluetoothStreamState::SUSPENDING ||
               in->bluetooth_input_.GetState() ==
                   BluetoothStreamState::RECONFIGURING) {""")
    replace(stream, '               << ", resuming (start)";\n  if (out->bluetooth_output_.GetState()',
            '               << ", resuming (start)";\n  out->bluetooth_output_.RecoverLeStandby();\n  if (out->bluetooth_output_.GetState()')
    replace(stream, '  size_t totalRead = 0;\n\n  /* Give some time to start up */',
            '  size_t totalRead = 0;\n  in->bluetooth_input_.RecoverLeStandby();\n\n  /* Give some time to start up */')
    replace(stream, """static void in_update_sink_metadata(struct audio_stream_in* stream,
                                    const struct sink_metadata* sink_metadata) {
  const auto* in = reinterpret_cast<const BluetoothStreamIn*>(stream);
  LOG(VERBOSE) << __func__
               << ": NOT HANDLED! state=" << in->bluetooth_input_.GetState();
}""", """static void in_update_sink_metadata(struct audio_stream_in* stream,
                                    const struct sink_metadata* sink_metadata) {
  if (!stream) return;
  const auto* in = reinterpret_cast<const BluetoothStreamIn*>(stream);
  in->bluetooth_input_.UpdateSinkMetadata(sink_metadata);
}""")
    replace(stream, """  *time = (dispersed_timestamp.tv_sec * 1000000000LL +
           dispersed_timestamp.tv_nsec) /
          1000;""", """  *time = dispersed_timestamp.tv_sec * 1000000000LL +
          dispersed_timestamp.tv_nsec;""")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("session", "audio"):
        raise SystemExit("Usage: patch_sources.py session|audio SOURCE_COPY")
    {"session": session, "audio": audio}[sys.argv[1]](Path(sys.argv[2]))
