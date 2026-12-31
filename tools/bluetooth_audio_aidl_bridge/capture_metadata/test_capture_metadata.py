#!/usr/bin/env python3
"""Run capture conversion/lifecycle tests on the host, using real AIDL headers."""
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BRIDGE = ROOT.parent


class CaptureMetadataTest(unittest.TestCase):
    def compile_run(self, source, aidl=False):
        compiler = shutil.which("c++")
        if not compiler:
            self.skipTest("host C++ compiler unavailable")
        includes = ["-I" + str(ROOT)]
        if aidl:
            ndk = os.environ.get("ANDROID_NDK")
            if not ndk:
                self.skipTest("ANDROID_NDK required for real Binder/AIDL headers")
            binder = Path(ndk) / "toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/include"
            includes.extend(["-isystem", str(BRIDGE / "generated/aidl/include"),
                             "-idirafter", str(binder)])
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "capture"
            subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                            "-pthread", *includes, str(ROOT / source), "-o", str(output)],
                           check=True)
            subprocess.run([str(output)], check=True)

    def test_real_legacy_copy_and_session_retirement(self):
        self.compile_run("test_capture_metadata.cpp")

    def test_real_aidl_conversion(self):
        self.compile_run("test_aidl_capture_metadata.cpp", aidl=True)

    def test_le_suspend_status_translation(self):
        bridge = (BRIDGE / "bluetooth_audio_bridge.cpp").read_text()
        begin = bridge.index("Aosp20::Status toAospStatus(")
        end = bridge.index("std::optional<Aosp20::SessionType> toAospSessionType(")
        statuses = (BRIDGE / "generated/aosp/android/hardware/bluetooth/audio/2.0/types.h").read_text()
        begin_enum = statuses.index("enum class Status : uint8_t {")
        end_enum = statuses.index("};", begin_enum) + 2
        source = r"""
#include <cassert>
#include <aidl/android/hardware/bluetooth/audio/BluetoothAudioStatus.h>
#include <aidl/android/hardware/bluetooth/audio/SessionType.h>
#include "le_audio_control.h"
namespace Aidl = aidl::android::hardware::bluetooth::audio;
namespace Aosp20 {
""" + statuses[begin_enum:end_enum] + r"""
}
constexpr auto kLeAudioSoftwareEncodingSession =
    Aidl::SessionType::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH;
constexpr auto kLeAudioSoftwareDecodingSession =
    Aidl::SessionType::LE_AUDIO_SOFTWARE_DECODING_DATAPATH;
""" + bridge[begin:end] + r"""
int main() {
  using AStatus = Aidl::BluetoothAudioStatus;
  using Status = Aosp20::Status;
  static_assert(marble::capture::kLeAudioReconfiguration >
                static_cast<uint8_t>(Status::FAILURE));
  for (auto type : ndk::enum_range<Aidl::SessionType>()) {
    const bool le_audio = type == kLeAudioSoftwareEncodingSession ||
                          type == kLeAudioSoftwareDecodingSession;
    for (auto status : ndk::enum_range<AStatus>()) {
      const auto expected = status == AStatus::SUCCESS ? Status::SUCCESS :
          status == AStatus::UNSUPPORTED_CODEC_CONFIGURATION
              ? Status::UNSUPPORTED_CODEC_CONFIGURATION : Status::FAILURE;
      assert(toAospStatus(status) == expected);  // Start responses stay standard.
      const auto suspended = toAospSuspendStatus(type, status);
      if (le_audio && status == AStatus::RECONFIGURATION) {
        assert(static_cast<uint8_t>(suspended) ==
               marble::capture::kLeAudioReconfiguration);
      } else {
        assert(suspended == expected);
      }
    }
  }
}
"""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "suspend_status.cc"
            path.write_text(source)
            self.compile_run(path, aidl=True)

    def test_pinned_source_patches(self):
        source_root = os.environ.get("CAPTURE_SOURCE_ROOT")
        if not source_root:
            self.skipTest("CAPTURE_SOURCE_ROOT required for pinned-source integration")
        spec = importlib.util.spec_from_file_location("capture_patch", ROOT / "patch_sources.py")
        if spec is None or spec.loader is None:
            raise RuntimeError("capture patch module has no loader")
        patcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(patcher)
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            for kind, directory in (("session", "session"), ("audio", "audio_bluetooth_hw")):
                path = target / directory
                shutil.copytree(Path(source_root) / directory, path)
                getattr(patcher, kind)(path)
                with self.assertRaises(ValueError):
                    getattr(patcher, kind)(path)  # fail closed instead of double patch
            stream = (target / "audio_bluetooth_hw/stream_apis.cc").read_text()
            self.assertIn("in->bluetooth_input_.UpdateSinkMetadata(sink_metadata);", stream)
            self.assertIn("*time = dispersed_timestamp.tv_sec * 1000000000LL", stream)
            self.assertNotIn("dispersed_timestamp.tv_nsec) /\n          1000;", stream)
            proxy = (target / "audio_bluetooth_hw/device_port_proxy.cc").read_text()
            self.assertIn("capture_generation_ == capture_generation", proxy)
            self.assertEqual(proxy.count("++capture_generation_;"), 2)
            self.assertNotIn("AUDIO_SOURCE_VOICE_COMMUNICATION", proxy)
            self.assertIn("port->ControlResultHandler(start_resp, status);", proxy)
            header = (target / "audio_bluetooth_hw/device_port_proxy.h").read_text()
            self.assertIn("  void ControlResultHandler(bool start_resp,", header)
            session = (target / "session/BluetoothAudioSession.cpp").read_text()
            self.check_le_stream_control(proxy, stream, session)

    def check_le_stream_control(self, proxy, stream, session):
        def extract(text, begin, end):
            return text[text.index(begin):text.index(end, text.index(begin))]

        control = extract(proxy, "bool BluetoothAudioPort::IsLeAudio()",
                          "bool BluetoothAudioPort::in_use()")
        start = extract(proxy, "bool BluetoothAudioPort::CondwaitState(",
                        "size_t BluetoothAudioPortOut::WriteData(")
        teardown = extract(proxy, "void BluetoothAudioPort::TearDown()",
                           "bool BluetoothAudioPort::IsLeAudio()")
        callbacks = extract(proxy, "  auto control_result_cb =",
                            "  ::android::bluetooth::audio::PortStatusCallbacks cbacks")
        get_control_port = extract(session, "sp<IBluetoothAudioPort> BluetoothAudioSession::GetControlPort(",
                                   "sp<::vendor::marble::bluetooth::audio::V1_0::ICaptureAudioPort>")
        io = "\n".join([
            extract(stream, "static int out_standby(", "static int out_dump("),
            extract(stream, "static int out_resume(", "static int out_get_presentation_position("),
            extract(stream, "static ssize_t out_write(", "static int out_get_render_position("),
            extract(stream, "static bool in_state_transition_timeout(", "static int in_dump("),
            extract(stream, "static ssize_t in_read(", "static uint32_t in_get_input_frames_lost("),
        ])
        source = r"""
#include <atomic>
#include <cassert>
#include <cerrno>
#include <time.h>
#include <unistd.h>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_set>
#include "le_audio_control.h"

struct TestLog {
  template <class T> TestLog& operator<<(const T&) { return *this; }
};
#define LOG(level) TestLog()
template <class T> const char* toString(T) { return "fixture"; }
const char* StringPrintf(const char*, ...) { return "fixture"; }
enum class BluetoothAudioStatus : uint8_t {
  SUCCESS, UNSUPPORTED_CODEC_CONFIGURATION, FAILURE
};
enum class BluetoothStreamState : uint8_t {
  DISABLED, STANDBY, STARTING, STARTED, SUSPENDING, UNKNOWN, RECONFIGURING
};
enum class SessionType_2_1 {
  LE_AUDIO_SOFTWARE_ENCODING_DATAPATH, LE_AUDIO_SOFTWARE_DECODED_DATAPATH,
  A2DP_SOFTWARE_ENCODING_DATAPATH, HEARING_AID_SOFTWARE_ENCODING_DATAPATH
};
constexpr unsigned int kMaxWaitingTimeMs = 100;
constexpr unsigned int kBluetoothDefaultInputStateTimeoutMs = 2;
constexpr unsigned int kBluetoothDefaultOutputBufferMs = 1;
struct BluetoothAudioSessionControl_2_1 {
  inline static int requests = 0, suspend_requests = 0, stops = 0, unregisters = 0;
  inline static bool ready = true, suspend_sent = true;
  inline static std::function<void()> on_start, on_suspend, on_stop, on_unregister;
  inline static std::function<void()> on_get_port;
  static bool SuspendStream(SessionType_2_1) {
    ++suspend_requests;
    if (on_suspend) on_suspend();
    return suspend_sent;
  }
  static bool StartStream(SessionType_2_1) {
    ++requests;
    on_start();
    return true;
  }
  static bool IsSessionReady(SessionType_2_1) { return ready; }
  static void StopStream(SessionType_2_1) {
    ++stops;
    if (on_stop) on_stop();
  }
  static void UnregisterControlResultCback(SessionType_2_1, uint16_t) {
    ++unregisters;
    if (on_unregister) on_unregister();
  }
};
struct TestControlPort {
  SessionType_2_1 type;
  struct TransportResult {
    bool sent;
    bool isOk() const { return sent; }
  };
  TransportResult stopStream() const {
    BluetoothAudioSessionControl_2_1::StopStream(type);
    return {true};
  }
  TransportResult suspendStream() const {
    return {BluetoothAudioSessionControl_2_1::SuspendStream(type)};
  }
};
template <typename T> using sp = std::shared_ptr<T>;
using IBluetoothAudioPort = TestControlPort;
struct BluetoothAudioSession {
  explicit BluetoothAudioSession(SessionType_2_1 type)
      : stack_iface_(std::make_shared<TestControlPort>(TestControlPort{type})) {}
  sp<IBluetoothAudioPort> GetControlPort(uint16_t cookie);
  std::recursive_mutex mutex_;
  std::unordered_set<uint16_t> observers_{7};
  sp<IBluetoothAudioPort> stack_iface_;
  bool IsSessionReady() const {
    using Session = BluetoothAudioSessionControl_2_1;
    if (Session::on_get_port) Session::on_get_port();
    return Session::ready;
  }
};
""" + get_control_port + r"""
struct BluetoothAudioSessionInstance_2_1 {
  explicit BluetoothAudioSessionInstance_2_1(SessionType_2_1 type) : session(type) {}
  static std::shared_ptr<BluetoothAudioSessionInstance_2_1> GetSessionInstance(
      SessionType_2_1 type) {
    return std::make_shared<BluetoothAudioSessionInstance_2_1>(type);
  }
  BluetoothAudioSession* GetAudioSession() { return &session; }
  BluetoothAudioSession session;
};
namespace android::bluetooth::audio {
inline constexpr uint16_t kObserversCookieUndefined = 0;
}
struct CountingCondition {
  unsigned waits = 0;
  std::condition_variable cv;
  template <class Duration, class Predicate>
  bool wait_for(std::unique_lock<std::mutex>& lock, Duration time, Predicate ready) {
    ++waits;
    return cv.wait_for(lock, time, ready);
  }
  void notify_all() { cv.notify_all(); }
};
struct BluetoothAudioPort {
  uint16_t cookie_ = 7;
  std::atomic<BluetoothStreamState> state_{BluetoothStreamState::STANDBY};
  SessionType_2_1 session_type_;
  bool is_stereo_to_mono_ = false;
  std::mutex cv_mutex_, capture_mutex_;
  uint64_t le_session_generation_ = 0, capture_generation_ = 0;
  bool le_port_closed_ = false;
  std::chrono::steady_clock::time_point standby_deadline_{};
  void RecoverLeStandby();
  std::string capture_port_;
  CountingCondition internal_cv_;
  std::function<void(uint16_t, bool, const BluetoothAudioStatus&)> callback;
  std::function<void(uint16_t)> session_changed;
  bool in_use() const { return cookie_ != 0; }
  bool IsLeAudio() const;
  void ControlResultHandler(bool, const BluetoothAudioStatus&);
  void ControlResultHandler(const BluetoothAudioStatus&);
  void SessionChangedHandler();
  bool CondwaitState(BluetoothStreamState);
  bool Start();
  bool Suspend();
  int SuspendForStandby();
  marble::capture::LePlayback le_playback_;
  bool RedundantSilence(const void*, size_t) const;
  bool CloseLeControl();
  void Stop();
  void TearDown();
  int data_calls = 0;
  BluetoothStreamState GetState() const { return state_; }
  size_t ReadData(void*, size_t bytes) { ++data_calls; return bytes; }
  size_t WriteData(const void*, size_t bytes) { ++data_calls; return bytes; }
  void Register() {
""" + callbacks + r"""
    this->callback = control_result_cb;
    this->session_changed = session_changed_cb;
  }
};
""" + teardown + control + start + r"""
struct audio_stream {};
struct audio_stream_out { audio_stream common; int (*resume)(audio_stream_out*); };
struct audio_stream_in {};
constexpr unsigned AUDIO_FORMAT_PCM_16_BIT = 1, AUDIO_CHANNEL_OUT_STEREO = 3;
struct BluetoothStreamOut {
  audio_stream_out stream_out_{};
  unsigned sample_rate_ = 48000, format_ = AUDIO_FORMAT_PCM_16_BIT;
  unsigned channel_mask_ = AUDIO_CHANNEL_OUT_STEREO;
  BluetoothAudioPort bluetooth_output_;
  int64_t last_write_time_us_ = 0;
  uint64_t frames_rendered_ = 0, frames_presented_ = 0;
  std::mutex mutex_;
};
struct BluetoothStreamIn {
  audio_stream_in stream_in_{};
  BluetoothAudioPort bluetooth_input_;
  int64_t last_read_time_us_ = 0;
  uint64_t frames_presented_ = 0;
  std::mutex mutex_;
};
size_t audio_stream_out_frame_size(const audio_stream_out*) { return 4; }
size_t audio_stream_in_frame_size(const audio_stream_in*) { return 2; }
uint32_t out_get_sample_rate(const audio_stream*) { return 48000; }
""" + io + r"""
int main() {
  using State = BluetoothStreamState;
  using Status = BluetoothAudioStatus;
  using Type = SessionType_2_1;
  for (Type type : {Type::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH,
                    Type::LE_AUDIO_SOFTWARE_DECODED_DATAPATH}) {
    BluetoothAudioPort port;
    port.session_type_ = type;
    port.Register();
    const auto reconfiguration =
        static_cast<Status>(marble::capture::kLeAudioReconfiguration);
    for (State state : {State::STANDBY, State::STARTING, State::STARTED,
                        State::SUSPENDING, State::RECONFIGURING}) {
      port.state_ = state;
      port.callback(7, false, reconfiguration);
      assert(port.state_ == State::RECONFIGURING);
      const int requests = BluetoothAudioSessionControl_2_1::requests;
      assert(!port.Start());
      assert(BluetoothAudioSessionControl_2_1::requests == requests);
      port.callback(7, true, Status::SUCCESS);
      assert(port.state_ == State::RECONFIGURING);
      port.callback(7, true, Status::FAILURE);
      assert(port.state_ == State::RECONFIGURING);
      port.callback(7, false, Status::SUCCESS);
      assert(port.state_ == State::STANDBY);
    }
    port.state_ = State::DISABLED;
    port.callback(7, false, reconfiguration);
    assert(port.state_ == State::DISABLED);
    port.state_ = State::RECONFIGURING;
    port.callback(7, false, Status::FAILURE);
    assert(port.state_ == State::DISABLED);
    port.state_ = State::STARTED;
    port.callback(7, false, Status::FAILURE);
    port.callback(7, false, Status::SUCCESS);
    assert(port.state_ == State::STARTED);
    port.state_ = State::STANDBY;
    const int before = BluetoothAudioSessionControl_2_1::requests;
    BluetoothAudioSessionControl_2_1::on_start = [&] {
      assert(port.state_ == State::STARTING);
      port.callback(7, true, Status::SUCCESS);
    };
    assert(port.Start());
    assert(port.state_ == State::STARTED);
    assert(BluetoothAudioSessionControl_2_1::requests == before + 1);
    assert(!port.Start());
    assert(BluetoothAudioSessionControl_2_1::requests == before + 1);

    port.state_ = State::STARTING;
    port.callback(7, false, Status::SUCCESS);
    assert(port.state_ == State::STARTING);
    port.state_ = State::STANDBY;
    BluetoothAudioSessionControl_2_1::on_start = [] {};
    assert(!port.Start());  // A request without a start ACK is not streaming.
    assert(port.state_ == State::STARTING);
    port.callback(7, false, Status::FAILURE);
    assert(port.state_ == State::STARTING);
    port.callback(7, true, Status::FAILURE);
    assert(port.state_ == State::STANDBY);
    port.callback(7, true, Status::SUCCESS);
    assert(port.state_ == State::STANDBY);

    port.state_ = State::SUSPENDING;
    port.callback(7, true, Status::SUCCESS);
    assert(port.state_ == State::SUSPENDING);
    port.callback(7, false, Status::SUCCESS);
    assert(port.state_ == State::STANDBY);
    port.state_ = State::SUSPENDING;
    port.callback(7, false, Status::FAILURE);
    assert(port.state_ == State::DISABLED);
    port.callback(7, false, Status::SUCCESS);
    assert(port.state_ == State::DISABLED);
    port.state_ = State::STARTING;
    port.callback(8, true, Status::SUCCESS);
    assert(port.state_ == State::STARTING);
    port.cookie_ = 0;
    port.callback(0, false, Status::SUCCESS);
    assert(port.state_ == State::STARTING);
    BluetoothAudioSessionControl_2_1::on_start = {};

    BluetoothStreamIn in;
    BluetoothStreamOut out;
    out.stream_out_.resume = out_resume;
    const bool input = type == Type::LE_AUDIO_SOFTWARE_DECODED_DATAPATH;
    auto& io_port = input ? in.bluetooth_input_ : out.bluetooth_output_;
    io_port.session_type_ = type;
    io_port.Register();
    const auto read_write = [&]() -> ssize_t {
      return input ? in_read(&in.stream_in_, nullptr, 16)
                   : out_write(&out.stream_out_, nullptr, 16);
    };
    const auto standby = [&] {
      return input ? in_standby(reinterpret_cast<audio_stream*>(&in.stream_in_))
                   : out_standby(&out.stream_out_.common);
    };
    using Session = BluetoothAudioSessionControl_2_1;
    const int suspends = Session::suspend_requests;
    io_port.state_ = State::STARTING;
    assert(standby() == -EBUSY);
    assert(Session::suspend_requests == suspends);
    io_port.state_ = State::STARTED;
    assert(standby() == -EINPROGRESS);
    assert(standby() == -EINPROGRESS);
    assert(io_port.internal_cv_.waits == 0);
    assert(Session::suspend_requests == suspends + 1);
    assert(io_port.state_ == State::SUSPENDING);
    assert(read_write() == (input ? -EBUSY : 0));
    assert(io_port.data_calls == 0);
    io_port.callback(7, true, Status::SUCCESS);
    assert(io_port.state_ == State::SUSPENDING);
    std::thread delayed_ack([&] { io_port.callback(7, false, Status::SUCCESS); });
    delayed_ack.join();
    assert(standby() == 0);
    assert(io_port.state_ == State::STANDBY);
    Session::on_start = [&] {
      io_port.callback(7, false, Status::SUCCESS);  // Late suspend during new start.
      assert(io_port.state_ == State::STARTING);
      io_port.callback(7, true, Status::SUCCESS);
    };
    assert(read_write() == 16);
    io_port.callback(7, false, Status::SUCCESS);  // Late suspend after new start.
    assert(io_port.state_ == State::STARTED);
    // Lost ACK: no timeout wait in standby, one stop on fresh demand, then
    // data only after the genuine start callback above. A late ACK is ignored.
    const int old_stops = Session::stops;
    assert(standby() == -EINPROGRESS);
    io_port.standby_deadline_ = std::chrono::steady_clock::now();
    assert(read_write() == 16);
    assert(Session::stops == old_stops + 1);
    io_port.callback(7, false, Status::SUCCESS);
    assert(io_port.state_ == State::STARTED);
    io_port.data_calls = 0;

    Session::on_suspend = [&] { io_port.callback(7, false, Status::SUCCESS); };
    const auto waits = io_port.internal_cv_.waits;
    assert(standby() == 0);
    assert(io_port.internal_cv_.waits == waits);
    assert(io_port.state_ == State::STANDBY);
    io_port.state_ = State::STARTED;
    BluetoothAudioSessionControl_2_1::on_suspend = [&] {
      io_port.callback(7, false, reconfiguration);
      assert(io_port.state_ == State::RECONFIGURING);
    };
    assert(!io_port.Suspend());
    const int requests = BluetoothAudioSessionControl_2_1::requests;
    for (int i = 0; i != 2; ++i) {
      assert(read_write() == (input ? -EBUSY : 0));
      assert(io_port.data_calls == 0);
      assert(BluetoothAudioSessionControl_2_1::requests == requests);
    }
    io_port.callback(7, true, Status::SUCCESS);
    assert(io_port.state_ == State::RECONFIGURING);
    io_port.callback(7, false, Status::SUCCESS);
    BluetoothAudioSessionControl_2_1::on_start = [&] {
      io_port.callback(7, true, Status::SUCCESS);
    };
    assert(read_write() == 16);
    assert(io_port.state_ == State::STARTED);
    assert(io_port.data_calls == 1);
    assert(BluetoothAudioSessionControl_2_1::requests == requests + 1);
    assert(read_write() == 16);
    assert(BluetoothAudioSessionControl_2_1::requests == requests + 1);
    io_port.callback(7, false, reconfiguration);
    io_port.callback(7, false, Status::FAILURE);
    assert(io_port.state_ == State::DISABLED);
    io_port.callback(7, false, Status::SUCCESS);
    assert(io_port.state_ == State::DISABLED);
    const int data_calls = io_port.data_calls;
    assert(read_write() == (input ? -EINVAL : 16));
    assert(io_port.data_calls == data_calls);
    assert(BluetoothAudioSessionControl_2_1::requests == requests + 1);
    Session::on_start = {};
    Session::on_suspend = {};

    // Submission failure, real failure ACK and session loss never produce
    // a successful suspend or re-enable the retired port.
    io_port.state_ = State::STARTED;
    Session::suspend_sent = false;
    assert(standby() == -EIO);
    assert(io_port.state_ == State::DISABLED);
    Session::suspend_sent = true;
    Session::ready = false;
    io_port.session_changed(7);
    assert(io_port.state_ == State::DISABLED);
    Session::ready = true;
    io_port.session_changed(7);
    assert(io_port.state_ == State::STANDBY);
    io_port.state_ = State::STARTED;
    Session::on_suspend = [&] { io_port.callback(7, false, Status::FAILURE); };
    assert(standby() == -EIO);
    assert(io_port.state_ == State::DISABLED);

    io_port.state_ = State::STARTED;
    Session::on_suspend = [&] {
      Session::ready = false;
      io_port.session_changed(7);
      assert(io_port.state_ == State::DISABLED);
      Session::ready = true;
      io_port.session_changed(7);
      assert(io_port.state_ == State::STANDBY);
    };
    assert(standby() == -EIO);  // Replacement readiness is not a suspend ACK.
    assert(io_port.state_ == State::STANDBY);
    Session::on_suspend = {};
    io_port.state_ = State::STARTED;
    Session::on_get_port = [&] { io_port.session_changed(7); };
    const auto before_replacement = Session::suspend_requests;
    assert(standby() == -EIO);
    assert(Session::suspend_requests == before_replacement);
    assert(io_port.state_ == State::STANDBY);
    Session::on_get_port = {};
    io_port.state_ = State::STARTED;
    assert(standby() == -EINPROGRESS);
    Session::on_stop = [&] {
      io_port.callback(7, false, Status::SUCCESS);
      assert(io_port.state_ == State::DISABLED);
    };
    Session::on_unregister = [&] {
      io_port.session_changed(7);
      io_port.callback(7, false, Status::SUCCESS);
      assert(io_port.state_ == State::DISABLED);
    };
    const int stops = Session::stops, unregisters = Session::unregisters;
    io_port.Stop();
    io_port.TearDown();
    assert(Session::stops == stops + 1 && Session::unregisters == unregisters + 1);
    assert(!io_port.in_use());
    Session::on_stop = {};
    Session::on_unregister = {};
  }
  // The ordinary mixer and spatial output share one LE encoding session.
  // Replay a system sound ending while music is still playing, in both orders.
  using Session = BluetoothAudioSessionControl_2_1;
  for (bool closeFirst : {false, true}) {
    BluetoothStreamOut music, sound;
    auto& a = music.bluetooth_output_;
    auto& b = sound.bluetooth_output_;
    for (auto* out : {&music, &sound}) {
      out->stream_out_.resume = out_resume;
      auto& p = out->bluetooth_output_;
      p.session_type_ = Type::LE_AUDIO_SOFTWARE_ENCODING_DATAPATH;
      p.Register();
    }
    Session::on_start = [&] {
      a.callback(7, true, Status::SUCCESS);
      b.callback(7, true, Status::SUCCESS);
    };
    assert(out_write(&music.stream_out_, nullptr, 16) == 16);
    assert(out_write(&sound.stream_out_, nullptr, 16) == 16);
    // 20 ms of muted UI output should take real time but no queue space.
    int16_t zero[1920]{}, signal[960]{};
    signal[959] = 1;
    const int a_before = a.data_calls, b_before = b.data_calls;
    const auto begin = std::chrono::steady_clock::now();
    assert(out_write(&sound.stream_out_, zero, sizeof(zero)) == sizeof(zero));
    assert(std::chrono::steady_clock::now() - begin >= std::chrono::milliseconds(18));
    assert(b.data_calls == b_before && sound.frames_rendered_ == 964);
    assert(out_write(&music.stream_out_, zero, sizeof(signal)) == sizeof(signal));
    assert(a.data_calls == a_before + 1);
    // A real sample, even at the end, must pass and own the silent tail.
    assert(out_write(&sound.stream_out_, signal, sizeof(signal)) == sizeof(signal));
    assert(b.data_calls == b_before + 1);
    assert(out_write(&music.stream_out_, zero, sizeof(signal)) == sizeof(signal));
    assert(a.data_calls == a_before + 1);
    music.sample_rate_ = 16000;
    assert(out_write(&music.stream_out_, zero, sizeof(signal)) == sizeof(signal));
    assert(a.data_calls == a_before + 2);
    music.sample_rate_ = 48000;
    const int suspends = Session::suspend_requests, stops = Session::stops;
    auto& leaving = closeFirst ? music : sound;
    auto& remaining = closeFirst ? sound : music;
    if (!closeFirst) {
      assert(out_standby(&leaving.stream_out_.common) == 0);
      assert(leaving.bluetooth_output_.state_ == State::STANDBY);
    }
    leaving.bluetooth_output_.Stop();
    leaving.bluetooth_output_.TearDown();
    assert(Session::suspend_requests == suspends && Session::stops == stops);
    assert(remaining.bluetooth_output_.state_ == State::STARTED);
    const int calls = remaining.bluetooth_output_.data_calls;
    assert(out_write(&remaining.stream_out_, zero, sizeof(signal)) == sizeof(signal));
    assert(remaining.bluetooth_output_.data_calls == calls + 1);
    assert(out_standby(&remaining.stream_out_.common) == -EINPROGRESS);
    assert(Session::suspend_requests == suspends + 1);
    remaining.bluetooth_output_.callback(7, false, Status::SUCCESS);
    assert(remaining.bluetooth_output_.state_ == State::STANDBY);
    remaining.bluetooth_output_.TearDown();
    Session::on_start = {};
  }
  for (Type type : {Type::A2DP_SOFTWARE_ENCODING_DATAPATH,
                    Type::HEARING_AID_SOFTWARE_ENCODING_DATAPATH}) {
    BluetoothAudioPort port;
    port.session_type_ = type;
    port.Register();
    port.state_ = State::STARTED;
    port.callback(7, false, Status::SUCCESS);
    assert(port.state_ == State::STARTED);
    port.state_ = State::STARTING;
    port.callback(7, true, Status::SUCCESS);
    assert(port.state_ == State::STARTED);
    port.state_ = State::SUSPENDING;
    port.callback(7, false, Status::SUCCESS);
    assert(port.state_ == State::STANDBY);
    port.state_ = State::SUSPENDING;
    port.callback(7, false, Status::FAILURE);
    assert(port.state_ == State::DISABLED);
    BluetoothStreamOut out;
    auto& out_port = out.bluetooth_output_;
    out_port.session_type_ = type;
    out_port.Register();
    out_port.state_ = State::STARTED;
    BluetoothAudioSessionControl_2_1::on_suspend = [&] {
      out_port.callback(7, false, Status::SUCCESS);
    };
    assert(out_standby(&out.stream_out_.common) == 0);
    assert(out_port.internal_cv_.waits == 1);
    assert(out_port.state_ == State::STANDBY);
    BluetoothAudioSessionControl_2_1::on_suspend = {};
  }
}
"""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "control.cc"
            path.write_text(source)
            self.compile_run(path)


if __name__ == "__main__":
    unittest.main()
