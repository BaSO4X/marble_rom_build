# LE Audio connected GATT hold

The audited donor's successful LE Audio OPEN callback calls
`BTA_GATTC_CancelOpen(..., false)`. The asynchronous cancellation removes both
background registration and the app's live GATT hold. When the last temporary
client closes, L2CAP's one-second idle timer can disconnect an established CIS.

This patch replaces one BL instruction in the successful OPEN path. A
16-byte range-extension veneer calls a normal C++ helper with the original ABI:
`uint8_t client, const RawAddress& peer, bool direct`. The helper synchronously
removes BTA background tracking and connection-manager background registration,
on the callback's existing Bluetooth main thread. It does **not** call
`gatt_auto_connect_dev_remove` and does not remove the live hold. No interface ID
or peer address is hardcoded. Real disconnect and other CancelOpen sites remain
unchanged; no additional hold or global state is created.

Profile derivation verifies a shared ABI signature for the callback and six
supporting functions. It resolves relocated branches, static data, tables
and diagnostic line numbers. Register operands, object accesses, branch flow
and the switch entries retain their exact meaning. The ROM build requires
this profile. Runtime installation verifies the generated Build ID, exact
function and switch-table bytes and the original BL instruction. Executable
memory and text-protection failures use the companion's rollback policy.

Offline validation:

```sh
STOCK_LIBBLUETOOTH_JNI=/path/to/stock/libbluetooth_jni.so \
  python3 -m unittest -v test_le_gatt_hold
```

The tests compile and execute the C++ policy with fake tracking functions,
check repeated cancellation and explicit release, exercise supported and
modified donor layouts, and execute the BL, veneer and return in Unicorn. They do
not prove live GATT teardown or radio stability. Device validation must check
both-ear playback, removal of the temporary client, real disconnect/reconnect,
and Bluetooth OFF/ON. Do not combine it with unrelated cap or pairing changes.
