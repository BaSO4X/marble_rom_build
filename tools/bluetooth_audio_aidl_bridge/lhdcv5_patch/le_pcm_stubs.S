/* SPDX-License-Identifier: Apache-2.0 */
.text
.p2align 3
.global le_pcm_stub, le_pcm_end, le_pcm_return, le_pcm_helper
.hidden le_pcm_stub, le_pcm_end, le_pcm_return, le_pcm_helper
// ABI adapter only. Original sp+8 holds client; x23 is a log-string pointer.
// x0/x1/x2 are the stock arguments, x8 is the original virtual function.
le_pcm_stub:
  bti j
  sub sp, sp, #16
  stp x29, x30, [sp]
  ldr x3, [sp, #24]
  mov x4, x8
  ldr x16, .Lhelper
  blr x16
  ldp x29, x30, [sp]
  add sp, sp, #16
le_pcm_return:
  b .
.p2align 3
le_pcm_helper:
.Lhelper:
  .quad 0
le_pcm_end:
.section .note.GNU-stack,"",%progbits
