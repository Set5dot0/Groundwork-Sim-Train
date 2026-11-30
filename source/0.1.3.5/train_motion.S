.intel_syntax noprefix

.section .train_code,"ax",@progbits
.global train_clock, train_apply_pose

# Windows publishes InterruptTime in 100 ns units. Read the upper word twice.
# This SysV entry preserves the only other register touched by the sequence.
train_clock:
    push rdx
.Lclock_retry:
    mov edx, dword ptr [0x7ffe000c]
    mov eax, dword ptr [0x7ffe0008]
    cmp edx, dword ptr [0x7ffe0010]
    jne .Lclock_retry
    shl rdx, 32
    or rax, rdx
    pop rdx
    ret

# RCX is the already validated Transform. Trampolines may be entered with
# caller-live registers, so preserve them across the normal Win64 callback.
train_apply_pose:
    pushfq
    push rax
    push rcx
    push rdx
    push r8
    push r9
    push r10
    push r11
    push r12
    push r13
    mov r13, rcx
    mov r12, rsp
    and rsp, -16
    sub rsp, 128
    movdqu xmmword ptr [rsp + 32], xmm0
    movdqu xmmword ptr [rsp + 48], xmm1
    movdqu xmmword ptr [rsp + 64], xmm2
    movdqu xmmword ptr [rsp + 80], xmm3
    movdqu xmmword ptr [rsp + 96], xmm4
    movdqu xmmword ptr [rsp + 112], xmm5

    call train_clock
    mov qword ptr [rip + train_last_active], rax
    mov rcx, rax
    call train_drive_tick
    xor edx, edx
    mov r11d, 2500000
    div r11d
    cmp eax, 128
    jb .Linterpolate
    mov eax, 127
    mov edx, 2500000
.Linterpolate:
    shl rax, 4
    lea r11, [rip + train_samples]
    movups xmm0, xmmword ptr [r11 + rax]
    movups xmm1, xmmword ptr [r11 + rax + 16]
    subps xmm1, xmm0
    cvtsi2ss xmm2, edx
    mulss xmm2, dword ptr [rip + .Lsample_fraction]
    shufps xmm2, xmm2, 0
    mulps xmm1, xmm2
    addps xmm0, xmm1
    movss dword ptr [r13 + 0x10], xmm0
    shufps xmm0, xmm0, 0x39
    movss dword ptr [r13 + 0x18], xmm0
    shufps xmm0, xmm0, 0x39
    movaps xmm1, xmm0
    mulps xmm1, xmm1
    movshdup xmm2, xmm1
    addss xmm1, xmm2
    sqrtss xmm1, xmm1
    shufps xmm1, xmm1, 0
    divps xmm0, xmm1
    movss dword ptr [r13 + 4], xmm0
    shufps xmm0, xmm0, 0x39
    movss dword ptr [r13 + 0xc], xmm0

    movdqu xmm0, xmmword ptr [rsp + 32]
    movdqu xmm1, xmmword ptr [rsp + 48]
    movdqu xmm2, xmmword ptr [rsp + 64]
    movdqu xmm3, xmmword ptr [rsp + 80]
    movdqu xmm4, xmmword ptr [rsp + 96]
    movdqu xmm5, xmmword ptr [rsp + 112]
    mov rsp, r12
    pop r13
    pop r12
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdx
    pop rcx
    pop rax
    popfq
    ret

.p2align 2
.Lsample_fraction:
    .float 0.0000004

.section .note.GNU-stack,"",@progbits
