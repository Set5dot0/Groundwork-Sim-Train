.intel_syntax noprefix

.section .train_code,"ax",@progbits
.global train_capture, train_root0, train_root1, train_root2, train_child, train_traversal, train_stream
.global train_simple0, train_simple1, train_simple2, train_batch

.equ TRAIN_SCALE, 0x3f802000
.equ TRAIN_START_X, 0x40480000
.equ TRAIN_Y_LOW_MIN, 0x3e9460aa
.equ TRAIN_Y_LOW_MAX, 0x3e9e9e1b
.equ TRAIN_Y_HIGH_MIN, 0x4280947b
.equ TRAIN_Y_HIGH_MAX, 0x42809eb8
.equ HALF_PERIOD_TICKS, 320000000
.equ PERIOD_TICKS, 640000000
.equ START_PHASE_TICKS, 100000000
.equ SAMPLE_TICKS, 2500000
.equ FINAL_SAMPLE, 128
.equ ACTIVE_WINDOW_TICKS, 40000000

# At this point the game has reserved an ECS entity and is about to enqueue
# its initial bundle. Only the designated locomotive on the test map matches.
train_capture:
    pushfq
    push rax
    push rdx
    cmp r12, 26
    jne .Lcapture_done
    cmp dword ptr [rbx + 0x130], TRAIN_START_X
    jne .Lcapture_done
    cmp dword ptr [rbx + 0x138], 0
    jne .Lcapture_done
    cmp dword ptr [rbx + 0x14c], TRAIN_SCALE
    jne .Lcapture_done
    movabs rax, 0x797469636167656d
    cmp qword ptr [r13], rax
    jne .Lcapture_done
    movabs rax, 0x656c63696865762d
    cmp qword ptr [r13 + 8], rax
    jne .Lcapture_done
    movabs rax, 0x2d6e696172742d73
    cmp qword ptr [r13 + 16], rax
    jne .Lcapture_done
    cmp word ptr [r13 + 24], 0x3130
    jne .Lcapture_done
    lock inc qword ptr [rip + train_generic_detections]
    cmp rcx, qword ptr [rip + train_entity]
    je .Lcapture_done
    call .Lread_interrupt_time
    mov qword ptr [rip + train_epoch], rax
    mov qword ptr [rip + train_last_active], rax
    mov qword ptr [rip + train_entity], rcx
    lock inc qword ptr [rip + train_detections]
.Lcapture_done:
    pop rdx
    pop rax
    popfq
    mov qword ptr [rbp + 0x688], rcx
    mov qword ptr [rbp + 0x4d0], rcx
    jmp train_capture_return

# Root propagation has three equivalent paths for the game's query storage.
# The tree's current tick lets the stock propagation update child meshes,
# render transforms and culling data in the same frame.
.macro train_update local, tree_tick, entity, child=0, simple=-1
    pushfq
    cmp dword ptr [\local + 0x1c], TRAIN_SCALE
    jne .Lroot_done\@
    cmp dword ptr [\local + 0x20], TRAIN_SCALE
    jne .Lroot_done\@
    cmp dword ptr [\local + 0x24], TRAIN_SCALE
    jne .Lroot_done\@
    .if \simple < 0
        test \entity, \entity
        je .Lroot_done\@
        cmp \entity, qword ptr [rip + train_entity]
        je .Lupdate\@
    .endif
    # Resolve the designated map transform directly if the scene uses a
    # different ECS entity from the ordinary authored prop spawn.
    .if \simple < 0
        cmp dword ptr [\local + 0x10], TRAIN_START_X
        jne .Lroot_done\@
        cmp dword ptr [\local + 0x18], 0
        jne .Lroot_done\@
    .endif
    cmp dword ptr [\local + 0x14], TRAIN_Y_LOW_MIN
    jb .Lroot_done\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_LOW_MAX
    jbe .Lupdate\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_HIGH_MIN
    jb .Lroot_done\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_HIGH_MAX
    ja .Lroot_done\@
.Lupdate\@:
    push rax
    push rdx
    push r11
    sub rsp, 48
    movdqu xmmword ptr [rsp], xmm0
    movdqu xmmword ptr [rsp + 16], xmm1
    movdqu xmmword ptr [rsp + 32], xmm2
    call .Lread_interrupt_time
    .if \simple >= 0
        mov rdx, rax
        sub rdx, qword ptr [rip + train_last_active]
        cmp rdx, ACTIVE_WINDOW_TICKS
        jbe .Lmove\@
        mov qword ptr [rip + train_epoch], rax
        lock inc qword ptr [rip + train_detections]
    .else
        cmp \entity, qword ptr [rip + train_entity]
        je .Lmove\@
        mov qword ptr [rip + train_epoch], rax
        mov qword ptr [rip + train_entity], \entity
        lock inc qword ptr [rip + train_detections]
    .endif
.Lmove\@:
    mov qword ptr [rip + train_last_active], rax
    sub rax, qword ptr [rip + train_epoch]
    add rax, START_PHASE_TICKS
    xor edx, edx
    # Keep RAX's full elapsed time for sessions longer than seven minutes.
    # The divisor is kept in memory so the live game registers stay intact.
    div qword ptr [rip + train_period]
    cmp edx, HALF_PERIOD_TICKS
    jbe .Loutbound\@
    mov eax, PERIOD_TICKS
    sub eax, edx
    mov edx, eax
.Loutbound\@:
    mov eax, edx
    xor edx, edx
    mov r11d, SAMPLE_TICKS
    div r11d
    cmp eax, FINAL_SAMPLE
    jb .Linterpolate\@
    # The far endpoint is the last sample. Use the prior interval's endpoint.
    dec eax
    mov edx, SAMPLE_TICKS
.Linterpolate\@:
    shl eax, 4
    lea r11, [rip + train_samples]
    movups xmm0, xmmword ptr [r11 + rax]
    movups xmm1, xmmword ptr [r11 + rax + 16]
    subps xmm1, xmm0
    cvtsi2ss xmm2, edx
    mulss xmm2, dword ptr [rip + train_tick_fraction]
    shufps xmm2, xmm2, 0
    mulps xmm1, xmm2
    addps xmm0, xmm1
    movss dword ptr [\local + 0x10], xmm0
    shufps xmm0, xmm0, 0x39
    movss dword ptr [\local + 0x18], xmm0
    shufps xmm0, xmm0, 0x39
    # Normalize the interpolated yaw quaternion to avoid changing scale.
    movaps xmm1, xmm0
    mulps xmm1, xmm1
    movshdup xmm2, xmm1
    addss xmm1, xmm2
    sqrtss xmm1, xmm1
    shufps xmm1, xmm1, 0
    divps xmm0, xmm1
    movss dword ptr [\local + 4], xmm0
    shufps xmm0, xmm0, 0x39
    movss dword ptr [\local + 0xc], xmm0
    .if \simple >= 0
        lock inc qword ptr [rip + train_simple_frames]
    .elseif \child
        lock inc qword ptr [rip + train_child_frames]
    .else
        mov eax, dword ptr [rbp + 0xa4]
        mov dword ptr [\tree_tick], eax
    .endif
    lock inc qword ptr [rip + train_frames]
    movdqu xmm0, xmmword ptr [rsp]
    movdqu xmm1, xmmword ptr [rsp + 16]
    movdqu xmm2, xmmword ptr [rsp + 32]
    add rsp, 48
    pop r11
    pop rdx
    pop rax
    .if \child
        popfq
        pop r10
        jmp train_child_apply
    .endif
    .if \simple >= 0
        popfq
        pop \local
        jmp train_simple\simple\()_apply
    .endif
.Lroot_done\@:
    popfq
.endm

train_root0:
    train_update r14, r9, rcx
    mov r10, qword ptr [rbp + 0x68]
    mov r10, qword ptr [r10]
    mov r10, qword ptr [r10]
    jmp train_root0_return

train_root1:
    train_update r14, r9, rcx
    mov r10, qword ptr [rbp + 0x68]
    mov r10, qword ptr [r10]
    mov r10, qword ptr [r10]
    jmp train_root1_return

train_root2:
    train_update r10, r15, rcx
    mov rsi, qword ptr [rbp + 0x68]
    mov r14, qword ptr [rsi]
    mov r14, qword ptr [r14]
    jmp train_root2_return

# The child iterator has selected an entity and has its local transform table.
# Restore the table base before stock code indexes it and composes the matrix.
train_child:
    test r10, r10
    je .Lchild_continue
    push r10
    push rax
    lea rax, [r11 + r11*2]
    shl rax, 4
    add r10, rax
    pop rax
    train_update r10, r15, rbx, 1
    pop r10
.Lchild_continue:
    cmp byte ptr [rsp + 0x1f0], 0
    jmp train_child_return

# Roots without children use Bevy's simpler GlobalTransform update.
# These lanes identify the same unique scale and height directly because
# this particular query does not fetch Entity IDs.
train_simple0:
    push r15
    lea r15, [r15 - 0x20]
    train_update r15, r9, rcx, 0, 0
    pop r15
    test dl, dl
    je train_simple0_skip
    mov r13d, r10d
    jmp train_simple0_return

train_simple1:
    push rdi
    lea rdi, [rdi - 0x20]
    train_update rdi, r9, rcx, 0, 1
    pop rdi
    test r9b, r9b
    je train_simple1_skip
    mov r13d, esi
    jmp train_simple1_return

train_simple2:
    mov r10d, dword ptr [r13]
    not r10d
    push r8
    push rax
    lea rax, [r10 + r10*2]
    shl rax, 4
    add r8, rax
    pop rax
    train_update r8, r9, rcx, 0, 2
    pop r8
    jmp train_simple2_return

# A scene can sit below an unchanged parent. Scan the hierarchy while a
# marked scene is active and resume the game's normal skip rules afterwards.
train_traversal:
    pushfq
    push rax
    push rdx
    cmp qword ptr [rip + train_entity], 0
    je .Ltraversal_stock
    call .Lread_interrupt_time
    sub rax, qword ptr [rip + train_last_active]
    cmp rax, ACTIVE_WINDOW_TICKS
    ja .Ltraversal_stock
    lea rax, [rip + train_optimization_disabled]
    mov qword ptr [rsp + 0x80], rax
    jmp .Ltraversal_done
.Ltraversal_stock:
    mov rax, qword ptr [rsp + 8]
    mov qword ptr [rsp + 0x80], rax
.Ltraversal_done:
    pop rdx
    pop rax
    popfq
    jmp train_traversal_return

# This command may replace the authored entity with a separate streamed
# visual. Its raw Transform still carries the three authored scale markers.
train_stream:
    push rax
    push rdx
    lea rax, [rdi + rsi]
    cmp dword ptr [rax - 0x3c], TRAIN_SCALE
    jne .Lstream_done
    cmp dword ptr [rax - 0x38], TRAIN_SCALE
    jne .Lstream_done
    cmp dword ptr [rax - 0x34], TRAIN_SCALE
    jne .Lstream_done
    cmp dword ptr [rax - 0x44], TRAIN_Y_LOW_MIN
    jb .Lstream_done
    cmp dword ptr [rax - 0x44], TRAIN_Y_LOW_MAX
    jbe .Lstream_seen
    cmp dword ptr [rax - 0x44], TRAIN_Y_HIGH_MIN
    jb .Lstream_done
    cmp dword ptr [rax - 0x44], TRAIN_Y_HIGH_MAX
    ja .Lstream_done
.Lstream_seen:
    lock inc qword ptr [rip + train_stream_detections]
    call .Lread_interrupt_time
    mov rdx, rax
    sub rdx, qword ptr [rip + train_last_active]
    cmp rdx, ACTIVE_WINDOW_TICKS
    jbe .Lstream_keep_epoch
    mov qword ptr [rip + train_epoch], rax
.Lstream_keep_epoch:
    mov qword ptr [rip + train_last_active], rax
    mov rax, qword ptr [rbp + 0x1e0]
    cmp rax, qword ptr [rip + train_entity]
    je .Lstream_done
    mov qword ptr [rip + train_entity], rax
    lock inc qword ptr [rip + train_detections]
.Lstream_done:
    pop rdx
    pop rax
    cmp dword ptr [rdi + rsi - 0x70], 0xb
    mov rdx, qword ptr [rbp + 0x2b8]
    jmp train_stream_return

# The static mesh batcher otherwise combines the locomotive's vertices into
# a cell mesh with a different origin. Leave the marked prop for scene spawn.
train_batch:
    push rdx
    cmp rsi, 26
    jne .Lbatch_stock
    cmp dword ptr [rax + 0x130], TRAIN_START_X
    jne .Lbatch_stock
    cmp dword ptr [rax + 0x138], 0
    jne .Lbatch_stock
    cmp dword ptr [rax + 0x14c], TRAIN_SCALE
    jne .Lbatch_stock
    movabs rdx, 0x797469636167656d
    cmp qword ptr [r14], rdx
    jne .Lbatch_stock
    movabs rdx, 0x656c63696865762d
    cmp qword ptr [r14 + 8], rdx
    jne .Lbatch_stock
    movabs rdx, 0x2d6e696172742d73
    cmp qword ptr [r14 + 16], rdx
    jne .Lbatch_stock
    cmp word ptr [r14 + 24], 0x3130
    jne .Lbatch_stock
    lock inc qword ptr [rip + train_batch_skips]
    pop rdx
    jmp train_batch_skip
.Lbatch_stock:
    pop rdx
    cmp rsi, 0x12
    jne train_batch_miss
    jmp train_batch_return

# Windows KUSER_SHARED_DATA.InterruptTime is a split 64-bit 100 ns clock.
# Reading both high words avoids an inconsistent read on a low-word wrap.
.Lread_interrupt_time:
    mov edx, dword ptr [0x7ffe000c]
    mov eax, dword ptr [0x7ffe0008]
    cmp edx, dword ptr [0x7ffe0010]
    jne .Lread_interrupt_time
    shl rdx, 32
    or rax, rdx
    ret

.p2align 3
train_period:
    .quad PERIOD_TICKS
train_tick_fraction:
    .float 0.0000004
train_optimization_disabled:
    .byte 1

.section .train_data,"aw",@progbits
.p2align 3
.global train_data, train_detections, train_frames, train_generic_detections, train_child_frames, train_stream_detections
.global train_simple_frames, train_batch_skips
train_data:
train_entity:
    .quad 0
train_epoch:
    .quad 0
train_detections:
    .quad 0
train_frames:
    .quad 0
train_generic_detections:
    .quad 0
train_child_frames:
    .quad 0
train_stream_detections:
    .quad 0
train_last_active:
    .quad 0
train_simple_frames:
    .quad 0
train_batch_skips:
    .quad 0
