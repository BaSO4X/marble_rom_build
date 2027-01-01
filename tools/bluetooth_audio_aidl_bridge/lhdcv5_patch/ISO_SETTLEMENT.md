# ISO disconnect and completion settlement

The audited donor returns a stream's `used_credits` on CIS disconnect and
clears it. It still accepts later NOCP events for a known stream, subtracting
the reported count from zero and adding it to the global pool. A real trace
contains three NOCP packets after one CIS disconnect and two after the other;
the subsequent stack reports available credits above the controller's capacity.

`iso_credit_settlement.cpp` changes only these two settlement tails:

- Completion atomically claims `min(reported, used)` through CAS.
- Disconnect atomically claims the remaining `used` through exchange with zero.
- Each path atomically adds only its successfully claimed amount to the shared
  available counter. No global clamp, extra controller capacity or packet queue
  is introduced.

The adapters in `iso_settlement_stubs.S` use the audited donor registers and
return beyond the replaced tails. They preserve callee-saved registers, FP/LR,
SP and x18. The installer checks whole completion/disconnect function hashes and
BuildID, installs both hooks before JNI_OnLoad, and rolls both back if final
text protection fails. It runs only after the existing send credit repair
installs successfully. Allocation/protection failure leaves settlement stock;
require the settlement-specific installation log before device acceptance.

## Limits

This is not arbitrary duplicate-event detection. NOCP has no connection
instance identifier. A delayed old event after reuse of the same handle with
new packets outstanding cannot be distinguished using only `used`. Likewise,
a duplicate while sufficient active packets remain can claim legitimate
outstanding credits. The patch prevents over-claiming the current counter,
not these identity ambiguities.

The helper does not serialize sender lifecycle against disconnect. A sender
that passed the original connected-state check before disconnect may race with
cleanup; existing send code separately updates global and per-stream counters.
Atomic settlement prevents the two settlement paths claiming the same counter,
but does not prove the whole send/disconnect lifecycle is race-free. No new
process may be hot-patched while old accounting is corrupt.

## Offline verification

Compile the helper fixture using NDK r27d `-O2 -mno-outline-atomics
-fno-stack-protector` and the adapter normally. Set
`ISO_SETTLEMENT_HELPER_OBJECT`, `ISO_SETTLEMENT_STUB_OBJECT`, and
`STOCK_LIBBLUETOOTH_JNI`; run `test_iso_settlement.py` with Unicorn installed.
It executes real compiled C++ atomics and adapters, checks the donor hook and
continuation bytes, preserves live callee registers, covers both event orders,
partial/excess completions, multiple streams, CAS contention, and an observed
post-disconnect NOCP ordering. The reuse test explicitly records the limitation,
not a successful generation-detection claim. The fixture uses inline atomics;
production uses the NDK's normal atomics and is additionally built/link-audited.
These tests are not full execution of donor lookup/cleanup or device acceptance.

## Device acceptance and rollback

Deployment needs separate approval. Use a new companion staging inode and a
new Bluetooth process, preserving existing PCM/GATT/interval/HCI mounts,
count6 and cap3. Require `ISO completion and disconnect settle only outstanding
stream credits`. Repeat both-ear disconnect/reconnect several times and inspect
NOCP after disconnect. At quiescence the available pool should equal six;
during playback available plus live outstanding must not exceed six (sample
atomics carefully; one dumpsys is not a synchronized snapshot).

Preserve the previously loaded companion and restore only the new top bind
mount on failure, then start a new Bluetooth process. Do not reboot the phone
or blindly unmount lower temporary patches. Continued playback quality,
classic Bluetooth regression and same-handle reuse remain device checks.
