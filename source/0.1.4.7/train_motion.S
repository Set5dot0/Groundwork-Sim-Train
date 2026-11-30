.intel_syntax noprefix
#include "train_marker.h"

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

    # Scale Z remains an exact marker, including for expanding steam.
    mov eax, dword ptr [r13 + 0x24]
    cmp eax, FREIGHT_PART_FIRST
    jae .Lfreight_part
    cmp eax, LOOP_SCALE_FIRST
    jae .Lloop
    sub eax, TRAIN_SCALE_FIRST
    test eax, eax
    jne .Lcar
    mov dword ptr [rip + train_route_requested], 0
    mov dword ptr [rip + train_freight_requested], 0
    call train_clock
    mov qword ptr [rip + train_last_active], rax
    mov rcx, rax
    call train_camera_motion_phase
    lea r11, [rip + train_samples]
    jmp .Lphase
.Lcar:
    shr eax, 12
    imul eax, TRAIN_POSE_COUNT * TRAIN_POSE_BYTES
    lea r11, [rip + train_samples]
    add r11, rax
    mov eax, dword ptr [rip + train_published_phase]
.Lphase:
    test eax, TRAIN_ROUTE_MASK
    jnz .Lrestore
    xor edx, edx
    mov ecx, 2500000
    div ecx
    cmp eax, 128
    jb .Linterpolate
    mov eax, 127
    mov edx, 2500000
.Linterpolate:
    shl rax, 4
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
    jmp .Lrestore

.Lloop:
    cmp eax, FREIGHT_BODY_FIRST
    jae .Lfreight_body
    cmp eax, PERIMETER_SCALE_FIRST
    jae .Lperimeter
    cmp eax, MOUNTAIN_SCALE_FIRST
    jae .Lmountain
    sub eax, LOOP_SCALE_FIRST
    mov ecx, TRAIN_ROUTE_CIRCLE
    jmp .Lloop_index
.Lmountain:
    sub eax, MOUNTAIN_SCALE_FIRST
    mov ecx, TRAIN_ROUTE_MOUNTAIN
    jmp .Lloop_index
.Lperimeter:
    sub eax, PERIMETER_SCALE_FIRST
    mov ecx, TRAIN_ROUTE_PERIMETER
    jmp .Lloop_index
.Lfreight_body:
    sub eax, FREIGHT_BODY_FIRST
    mov ecx, TRAIN_ROUTE_PERIMETER
.Lloop_index:
    shr eax, 12
    test eax, eax
    jne .Lloop_car
    mov dword ptr [rip + train_route_requested], ecx
    xor edx, edx
    cmp dword ptr [r13 + 0x24], FREIGHT_BODY_FIRST
    sete dl
    mov dword ptr [rip + train_freight_requested], edx
    call train_clock
    mov qword ptr [rip + train_last_active], rax
    mov rcx, rax
    call train_camera_motion_phase
    mov rdx, rax
    xor r8d, r8d
    jmp .Lloop_apply
.Lloop_car:
    mov r8d, eax
    mov edx, dword ptr [rip + train_published_phase]
.Lloop_apply:
    # A car encountered before its locomotive during a map transition
    # retains its authored pose until the matching route publishes a phase.
    mov eax, edx
    and eax, TRAIN_ROUTE_MASK
    cmp dword ptr [r13 + 0x1c], PERIMETER_SCALE_FIRST
    jae .Lcheck_perimeter_tag
    cmp dword ptr [r13 + 0x1c], MOUNTAIN_SCALE_FIRST
    jae .Lcheck_mountain_tag
    cmp eax, TRAIN_LOOP_BIT
    jne .Lrestore
    jmp .Lapply_closed_pose
.Lcheck_mountain_tag:
    cmp eax, TRAIN_MOUNTAIN_BITS
    jne .Lrestore
    jmp .Lapply_closed_pose
.Lcheck_perimeter_tag:
    cmp eax, TRAIN_PERIMETER_BITS
    jne .Lrestore
.Lapply_closed_pose:
    mov rcx, r13
    call train_apply_loop_pose
    jmp .Lrestore

.Lfreight_part:
    mov rcx, r13
    sub eax, TRAIN_SCALE_FIRST
    shr eax, 12
    mov edx, eax
    call train_apply_freight_part

.Lrestore:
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
