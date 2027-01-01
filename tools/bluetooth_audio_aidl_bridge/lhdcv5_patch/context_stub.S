/* SPDX-License-Identifier: Apache-2.0 */
/*
 * One relocatable template for every mid-function hook whose logic lives in
 * C++. It saves the complete register state into a hook::Context, calls the
 * handler with a pointer to it, restores whatever the handler left there, and
 * resumes at the continuation the handler selected.
 *
 * The installer copies this template to a nearby page and fixes up the helper
 * literal plus the three terminal B instructions. Everything else is
 * PC-relative and relocates unchanged.
 *
 * Safe at any point inside a normal function body: the donor's prologue has
 * already spilled x30 and set up a 16-byte aligned frame, and the handler
 * balances its own shadow-call-stack push, so x18 comes back untouched.
 */

#define CTX_SIZE   0x300
#define FRAME_SIZE 0x310
#define SELECTOR   0x300

.text
.p2align 3
.global context_stub
.hidden context_stub
context_stub:
    sub sp, sp, #FRAME_SIZE
    stp x0, x1, [sp, #0x00]
    stp x2, x3, [sp, #0x10]
    stp x4, x5, [sp, #0x20]
    stp x6, x7, [sp, #0x30]
    stp x8, x9, [sp, #0x40]
    stp x10, x11, [sp, #0x50]
    stp x12, x13, [sp, #0x60]
    stp x14, x15, [sp, #0x70]
    stp x16, x17, [sp, #0x80]
    stp x18, x19, [sp, #0x90]
    stp x20, x21, [sp, #0xa0]
    stp x22, x23, [sp, #0xb0]
    stp x24, x25, [sp, #0xc0]
    stp x26, x27, [sp, #0xd0]
    stp x28, x29, [sp, #0xe0]
    str x30, [sp, #0xf0]
    mrs x0, nzcv
    str x0, [sp, #0xf8]
    stp q0, q1, [sp, #0x100]
    stp q2, q3, [sp, #0x120]
    stp q4, q5, [sp, #0x140]
    stp q6, q7, [sp, #0x160]
    stp q8, q9, [sp, #0x180]
    stp q10, q11, [sp, #0x1a0]
    stp q12, q13, [sp, #0x1c0]
    stp q14, q15, [sp, #0x1e0]
    stp q16, q17, [sp, #0x200]
    stp q18, q19, [sp, #0x220]
    stp q20, q21, [sp, #0x240]
    stp q22, q23, [sp, #0x260]
    stp q24, q25, [sp, #0x280]
    stp q26, q27, [sp, #0x2a0]
    stp q28, q29, [sp, #0x2c0]
    stp q30, q31, [sp, #0x2e0]

    mov x0, sp
    ldr x16, .Lcontext_helper
    blr x16
    str x0, [sp, #SELECTOR]

    ldp q0, q1, [sp, #0x100]
    ldp q2, q3, [sp, #0x120]
    ldp q4, q5, [sp, #0x140]
    ldp q6, q7, [sp, #0x160]
    ldp q8, q9, [sp, #0x180]
    ldp q10, q11, [sp, #0x1a0]
    ldp q12, q13, [sp, #0x1c0]
    ldp q14, q15, [sp, #0x1e0]
    ldp q16, q17, [sp, #0x200]
    ldp q18, q19, [sp, #0x220]
    ldp q20, q21, [sp, #0x240]
    ldp q22, q23, [sp, #0x260]
    ldp q24, q25, [sp, #0x280]
    ldp q26, q27, [sp, #0x2a0]
    ldp q28, q29, [sp, #0x2c0]
    ldp q30, q31, [sp, #0x2e0]
    ldr x0, [sp, #0xf8]
    msr nzcv, x0
    ldr x30, [sp, #0xf0]
    ldp x28, x29, [sp, #0xe0]
    ldp x26, x27, [sp, #0xd0]
    ldp x24, x25, [sp, #0xc0]
    ldp x22, x23, [sp, #0xb0]
    ldp x20, x21, [sp, #0xa0]
    ldp x18, x19, [sp, #0x90]
    ldp x16, x17, [sp, #0x80]
    ldp x14, x15, [sp, #0x70]
    ldp x12, x13, [sp, #0x60]
    ldp x10, x11, [sp, #0x50]
    ldp x8, x9, [sp, #0x40]
    ldp x6, x7, [sp, #0x30]
    ldp x4, x5, [sp, #0x20]
    ldp x2, x3, [sp, #0x10]
    ldr x1, [sp, #0x08]

    /* x0 is the last register still holding stub state, so the selector is
     * counted down in it and every path reloads x0 immediately before
     * branching. The flags are already restored, so the dispatch uses SUB and
     * CBZ rather than CMP, which would overwrite them. */
    ldr x0, [sp, #SELECTOR]
    cbz x0, .Lcontext_take0
    sub x0, x0, #1
    cbz x0, .Lcontext_take1

.Lcontext_take2:
    ldr x0, [sp, #0x00]
    add sp, sp, #FRAME_SIZE
.global context_slot2
.hidden context_slot2
context_slot2:
    b .

.Lcontext_take1:
    ldr x0, [sp, #0x00]
    add sp, sp, #FRAME_SIZE
.global context_slot1
.hidden context_slot1
context_slot1:
    b .

.Lcontext_take0:
    ldr x0, [sp, #0x00]
    add sp, sp, #FRAME_SIZE
.global context_slot0
.hidden context_slot0
context_slot0:
    b .

/* Written by the installer before the page becomes executable. */
.p2align 3
.global context_helper
.hidden context_helper
context_helper:
.Lcontext_helper:
    .quad 0

.global context_end
.hidden context_end
context_end:
.section .note.GNU-stack,"",%progbits
