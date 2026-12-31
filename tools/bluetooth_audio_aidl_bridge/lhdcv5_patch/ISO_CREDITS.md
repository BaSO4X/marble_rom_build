# ISO packet credit repair

The marble donor's `IsoManager::SendIsoData()` subtracts one credit per SDU,
but the controller's Number Of Completed Packets event returns one per HCI
packet. Its packet builder adds a 4-byte ISO SDU header. With ISO MTU 155,
a 155-byte SDU therefore uses two packets and must reserve two credits.

The existing `liblhdcv5_native_patch.so` companion now installs a constructor
hook that reserves `ceil((SDU + 4) / MTU)` credits, atomically, before sending.
It increments the stream's used credits by the same count and skips both old
one-credit updates. Insufficient credits use the existing dropped-SDU path.
The original `SDU <= MTU` limit, sequence numbering and fragmenter still apply.
Completion returns at most the outstanding count for the reported stream.
Disconnect claims any remaining count for that stream once, so the shared pool
receives each claimed credit once. This packet builder has no timestamp.

## Experimental in-flight cap

With more controller buffers the stack no longer drops frames, but the queue
it builds at stream start never drains: send and completion rates are equal,
so every frame waits in the controller for the whole stream. The hook can cap
each stream's packets in flight; a frame that would exceed the cap takes the
existing dropped-SDU path without touching any credit. The cap counts HCI
packets, so a 155-byte frame counts as two.

Set `bluetooth.marble.iso_max_inflight` (1-255, unset or 0 for no cap) and
start a new Bluetooth process; the constructor reads it once and logs
`ISO packets in flight capped at N per stream`. The value is not persistent.

## Compatibility and rollback

The October donor (`d78ef8dcd0010268951b405fc8b40074`) and the November
APEX donor (`e2911fd00d152b418728edd5b3742931`) share the audited ISO ABI.
The profile verifies the full send, completion, disconnect, fragmenter,
fragmenter initialization and outlined atomic helper functions. It resolves
linked calls, tables and static references while checking the register,
object, packet and branch operands. The numeric LTO labels of the verified
function-table entries may vary. An ambiguous alias, changed instructions or
an unrecognized ABI causes the ROM profile build to stop.
The companion checks the running Build ID, six original instruction ranges
and the three exact patch-site words before installing the hooks together.

Installation happens before `JNI_OnLoad`, in a new Bluetooth process. Do not
hot-patch a process with old outstanding credits. The hook requires a nearby
executable trampoline and temporary writable text. The transaction installs
reservation, completion and disconnect together and rolls back on protection
failure.
Rollback is to restore the previously used companion and start a new Bluetooth
process. The existing patched JNI dependency and other companion patches are
needed by the test setup; keep them when reverting just this repair.

On the current phone these files are temporary bind mounts. Back up the active
companion, use a new staging inode for the replacement, confirm it is visible
in the Bluetooth process's mount namespace, and preserve the LE Audio config
and active HCI test mounts. The earlier `marble_hci11_test` directory is now
absent; the current HCI library bind source is `marble_hci_aidl_test`. Recheck
the live setup before deployment instead of restoring the earlier module name.
A full phone reboot would lose the other temporary mounts.
Deployment/restart requires the user's confirmation for this test environment.

## Offline verification

Build the companion with the existing `build.sh` (NDK r27d); then run `audit.sh`
with the original JNI, its patched JNI and the companion. The installer fills
in the helper targets and encodes continuation branches within the signed
AArch64 B range.

`test_iso_credits.py` needs an optional Unicorn installation for machine tests,
the original donor and an object compiled from `iso_credit_reserve.cpp` with
`-mno-outline-atomics`:

```sh
STOCK_LIBBLUETOOTH_JNI=/path/to/original.so \
ISO_CREDIT_RESERVE_OBJECT=/path/to/iso_credit_reserve.o \
python3 -m unittest discover -s tools/bluetooth_audio_aidl_bridge/lhdcv5_patch \
  -p test_iso_credits.py -v
```

These tests execute the compiled reservation, the donor's actual fragmenter and its
actual NOCP atomic-update tail. They cover the 151/152-byte boundary, insufficient
credits, multiple handles sharing credits, arithmetic width, exclusive-store
retry races, preserved live registers, and rejecting changed donor instructions.
Run `test_le_audio_interval.py` as well to check the companion's existing hooks.
Offline tests do not prove that SELinux allows installation on the phone.

## Device acceptance

After a confirmed deployment, require the log message
`ISO credits reserved per HCI packet (including SDU header)` in the new process.
Keep 155-byte LC3 frames and the chosen QoS unchanged for comparison. A complete
HCI trace from initialization must still report ISO 155 x 3. Sum TX minus NOCP
across all ISO handles: outstanding packets must stay between 0 and 3 during
an active stream (account for disconnect reclamation when a handle ends).
Verify the 155+4-byte fragments, sequence gaps, playback and classic A2DP/LHDC.
Then repeat a disconnect/reconnect cycle. This repairs over-submission; the
remaining three-buffer capacity may still cause audible drops.
