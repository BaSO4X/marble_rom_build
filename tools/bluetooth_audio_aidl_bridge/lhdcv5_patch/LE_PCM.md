# Session-driven LE PCM input

The optional companion hook uses the PCM snapshot already stored in the owning
`SourceImpl` when the software audio session starts. `SendAudioData` and the ASRC
constructor use that same snapshot for byte width, sample rate and channels.
The two `StartSendingAudio` encoder calls normally use later group configurations,
which can disagree with the opened PCM session.

The PCM validation and configuration copying are implemented in C++
(`le_pcm_input.h` / `le_pcm_input.cpp`). The 48-byte assembly adapter only
preserves the caller's frame/link registers, loads the saved client, calls the
C++ helper through a patched function-pointer literal and returns to the donor.
The helper is normal compiled code in the companion, not copied executable code.

For LC3 only, the C++ helper copies both encoder arguments onto its stack. It replaces
local channels/rate/bits from the saved session and replaces only the stream
configuration's input bits (used by `GetNumOfBytesPerSample`). Codec interval,
remote rate, encoded frame length and vendor extensions remain unchanged. The
original objects are never written. There is no global cache or per-frame guess.
Non-LC3 calls remain stock. Missing SourceImpl/HAL, inactive state, invalid channel
count, zero rate or bits other than 16/24 return the stock initialization error.

On this audited donor, format 0 is S16 (2 bytes) and format 1 is S24 in a 32-bit
container (4 bytes). Format 2, NOT 1, is packed S24_3LE. Do not substitute the
packed format or assume the old noise-simulation inference proved the live format.
32-bit PCM is deliberately not implemented here.

The saved state proves what this client requested and uses to read the queue;
it does not independently query AudioFlinger or prove a successful FMQ creation.
An on-device check of effective session format and decoded LC3 is still required.
Do not install into a running Bluetooth process. Restart Bluetooth for any test,
and retain the old companion inode/mount for rollback. No deployment is performed
by the build scripts.

At both audited call sites, x23 has been reused for a log string. The client
pointer comes from the original function's saved stack slot (original sp+8),
not from the entry-register value. A first device test exposed this incorrect
assumption and crashed; the regression test now models the real call-site x23
and executes the donor's save instruction.

The profile generator checks the register/object ABI of ten functions. It
compares function and import names, diagnostic strings and static references
across relocations, and preserves the exact PCM field accesses and call-site
instructions. The ROM build requires both the interval and session PCM profiles.
At runtime, guards bind the Build ID and all ten actual function bodies. Unknown
builds leave stock instructions unchanged. Both call-site branches are installed
in the companion constructor before JNI_OnLoad, with 4K/16K page protection and
rollback handling. Existing ISO and LHDC hooks are not changed by this hook.

Offline tests (Unicorn is a test-only dependency):

```sh
STOCK_LIBBLUETOOTH_JNI=... LE_PCM_STUB_OBJECT=... LE_PCM_HELPER_OBJECT=... \
  python3 -m unittest discover -s tools/bluetooth_audio_aidl_bridge/lhdcv5_patch \
  -p test_le_pcm.py -v
```

Compile the helper object with the Android NDK, `-O2 -fno-stack-protector`
and without `-ffreestanding` for the emulator fixture (no unresolved memcpy).
Compile the adapter normally. Tests execute both the compiled C++ helper and
adapter, and donor format/getter instructions,
including refusal paths, non-LC3 passthrough, callee-saved registers and original
argument immutability. They do not prove audible playback or 24-bit HAL packing.
