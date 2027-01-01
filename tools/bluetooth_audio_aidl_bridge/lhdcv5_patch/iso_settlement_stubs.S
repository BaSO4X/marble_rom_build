/* SPDX-License-Identifier: Apache-2.0 */
.text
.balign 8
.global iso_complete_stub, iso_complete_end, iso_complete_return, iso_complete_helper
.hidden iso_complete_stub, iso_complete_end, iso_complete_return, iso_complete_helper
iso_complete_stub:
  stp x29, x30, [sp, #-16]!
  ldr x0, [x12, #0x18]
  add x0, x0, #0x10
  add x1, x20, #0x28
  // w2 already holds the reported packet count. Original tail has no live
  // caller-saved values after settlement; x19/x20 must remain preserved.
  ldr x16, .Lcomplete_helper
  blr x16
  ldp x29, x30, [sp], #16
iso_complete_return:
  b .
.balign 8
iso_complete_helper:
.Lcomplete_helper:
  .quad 0
iso_complete_end:

.balign 8
.global iso_disconnect_stub, iso_disconnect_end, iso_disconnect_return, iso_disconnect_helper
.hidden iso_disconnect_stub, iso_disconnect_end, iso_disconnect_return, iso_disconnect_helper
iso_disconnect_stub:
  stp x29, x30, [sp, #-16]!
  mov x0, x24
  add x1, x19, #0x28
  ldr x16, .Ldisconnect_helper
  blr x16
  ldp x29, x30, [sp], #16
iso_disconnect_return:
  b .
.balign 8
iso_disconnect_helper:
.Ldisconnect_helper:
  .quad 0
iso_disconnect_end:
.section .note.GNU-stack,"",%progbits
