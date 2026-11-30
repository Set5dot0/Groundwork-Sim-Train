.intel_syntax noprefix
#include "train_marker.h"

.section .train_code,"ax",@progbits
.global train_capture, train_root, train_child, train_traversal, train_stream
.global train_simple0, train_simple1, train_simple2, train_batch

.equ TRAIN_SCALE, TRAIN_SCALE_FIRST
.equ TRAIN_START_X, 0x40480000
.equ TRAIN_Y_LOW_MIN, 0x3e9460aa
.equ TRAIN_Y_LOW_MAX, 0x3e9e9e1b
.equ TRAIN_Y_HIGH_MIN, 0x4280947b
.equ TRAIN_Y_HIGH_MAX, 0x42809eb8
.equ ACTIVE_WINDOW_TICKS, 40000000

# At this point the game has reserved an ECS entity and is about to enqueue
# its initial bundle. Only the designated locomotive on the test map matches.
train_capture:
    pushfq
    push rax
    push rdx
    cmp r13, 26
    jne .Lcapture_done
    cmp dword ptr [rbx + 0x14c], LOOP_SCALE_FIRST
    je .Lcapture_model
    cmp dword ptr [rbx + 0x14c], MOUNTAIN_SCALE_FIRST
    je .Lcapture_model
    cmp dword ptr [rbx + 0x14c], PERIMETER_SCALE_FIRST
    je .Lcapture_model
    cmp dword ptr [rbx + 0x14c], FREIGHT_BODY_FIRST
    je .Lcapture_model
    cmp dword ptr [rbx + 0x130], TRAIN_START_X
    jne .Lcapture_done
    cmp dword ptr [rbx + 0x138], 0
    jne .Lcapture_done
    cmp dword ptr [rbx + 0x14c], TRAIN_SCALE
    jne .Lcapture_done
.Lcapture_model:
    movabs rax, 0x797469636167656d
    cmp qword ptr [r12], rax
    jne .Lcapture_done
    movabs rax, 0x656c63696865762d
    cmp qword ptr [r12 + 8], rax
    jne .Lcapture_done
    movabs rax, 0x2d6e696172742d73
    cmp qword ptr [r12 + 16], rax
    jne .Lcapture_done
    cmp word ptr [r12 + 24], 0x3130
    jne .Lcapture_done
    lock inc qword ptr [rip + train_generic_detections]
    cmp rcx, qword ptr [rip + train_entity]
    je .Lcapture_done
    call .Lread_interrupt_time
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

.macro require_quarry_scale reg, last, miss
    cmp \reg, TRAIN_SCALE_FIRST
    jb \miss
    cmp \reg, \last
    ja \miss
    test \reg, TRAIN_SCALE_STEP - 1
    jnz \miss
.endm

# Detect only the fixture's distinctive authored transform. The tracked ECS
# entity can change when the game streams or reparents its visual.
.macro train_update local, entity, lane, apply, skip
    pushfq
    test \local, \local
    je .Lmiss\@
    push rax
    mov eax, dword ptr [\local + 0x24]
    require_quarry_scale eax, FREIGHT_STEAM_LAST, .Lscale_miss\@
    cmp eax, FREIGHT_BODY_FIRST
    jae .Lfreight_marker\@
    cmp eax, PERIMETER_SCALE_LAST
    ja .Lscale_miss\@
    cmp eax, TRAIN_SCALE_LAST
    jbe .Ltrain_scale\@
    cmp eax, LOOP_SCALE_FIRST
    jb .Lscale_miss\@
    cmp eax, LOOP_SCALE_LAST
    jbe .Ltrain_scale\@
    cmp eax, MOUNTAIN_SCALE_FIRST
    jb .Lscale_miss\@
    cmp eax, MOUNTAIN_SCALE_LAST
    jbe .Ltrain_scale\@
    cmp eax, PERIMETER_SCALE_FIRST
    jb .Lscale_miss\@
    jmp .Ltrain_scale\@
.Lfreight_marker\@:
    cmp eax, FREIGHT_BODY_FIRST
    je .Ltrain_scale\@
    cmp dword ptr [rip + train_freight_requested], 1
    jne .Lscale_miss\@
    cmp eax, FREIGHT_STEAM_FIRST
    jae .Lloop_car\@
    cmp eax, FREIGHT_PART_LAST
    ja .Lscale_miss\@
.Ltrain_scale\@:
    cmp dword ptr [\local + 0x20], eax
    jne .Lscale_miss\@
    cmp dword ptr [\local + 0x1c], eax
    jne .Lscale_miss\@
    cmp eax, LOOP_SCALE_FIRST
    je .Lloop_locomotive\@
    jb .Lstraight\@
    cmp eax, MOUNTAIN_SCALE_FIRST
    je .Lloop_locomotive\@
    cmp eax, PERIMETER_SCALE_FIRST
    je .Lloop_locomotive\@
    cmp eax, FREIGHT_BODY_FIRST
    je .Lloop_locomotive\@
    jmp .Lloop_car\@
.Lstraight\@:
    cmp eax, TRAIN_SCALE_FIRST
    pop rax
    jne .Lcars\@
    .if \lane != 1
        test \entity, \entity
        je .Lmiss\@
        cmp \entity, qword ptr [rip + train_entity]
        je .Lmove\@
        cmp dword ptr [\local + 0x10], TRAIN_START_X
        jne .Lmiss\@
        cmp dword ptr [\local + 0x18], 0
        jne .Lmiss\@
    .endif
    cmp dword ptr [\local + 0x14], TRAIN_Y_LOW_MIN
    jb .Lmiss\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_LOW_MAX
    jbe .Lmatched\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_HIGH_MIN
    jb .Lmiss\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_HIGH_MAX
    ja .Lmiss\@
.Lmatched\@:
    .if \lane != 1
        mov qword ptr [rip + train_entity], \entity
        lock inc qword ptr [rip + train_detections]
    .else
        push rax
        push rdx
        call .Lread_interrupt_time
        sub rax, qword ptr [rip + train_last_active]
        cmp rax, ACTIVE_WINDOW_TICKS
        jbe .Lsimple_active\@
        lock inc qword ptr [rip + train_detections]
.Lsimple_active\@:
        pop rdx
        pop rax
    .endif
.Lmove\@:
    push rcx
    mov rcx, \local
    call train_apply_pose
    pop rcx
    lock inc qword ptr [rip + train_frames]
    .if \lane == 1
        lock inc qword ptr [rip + train_simple_frames]
    .elseif \lane == 2
        lock inc qword ptr [rip + train_child_frames]
    .endif
    popfq
    jmp \apply
.Lloop_locomotive\@:
    pop rax
    .if \lane != 1
        test \entity, \entity
        je .Lmiss\@
        mov qword ptr [rip + train_entity], \entity
    .endif
    jmp .Lmove\@
.Lloop_car\@:
    pop rax
    cmp qword ptr [rip + train_entity], 0
    je .Lmiss\@
    jmp .Lmove\@
.Lcars\@:
    # Cars consume the locomotive's published phase and never claim its
    # entity slot or refresh the contact and boarding timer.
    cmp qword ptr [rip + train_entity], 0
    je .Lmiss\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_LOW_MIN
    jb .Lmiss\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_LOW_MAX
    jbe .Lmove\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_HIGH_MIN
    jb .Lmiss\@
    cmp dword ptr [\local + 0x14], TRAIN_Y_HIGH_MAX
    jbe .Lmove\@
    jmp .Lmiss\@
.Lscale_miss\@:
    pop rax
.Lmiss\@:
    popfq
    jmp \skip
.endm

# The current Bevy root traversal shares this loop across storage paths.
# When a train pose was written, run the existing matrix and change-tick path.
train_root:
    push rsi
    mov rsi, qword ptr [rbx + 0x120]
    train_update rsi, r10, 0, .Lroot_apply, .Lroot_stock
.Lroot_apply:
    pop rsi
    mov rax, qword ptr [rbx + 0x98]
    movzx eax, byte ptr [rax]
    jmp train_root_apply
.Lroot_stock:
    pop rsi
    mov rax, qword ptr [rbx + 0x98]
    jmp train_root_return

# The child iterator selects a record in a 48-byte Transform array. Restore
# the table base before letting the stock code index it and compose its matrix.
train_child:
    test r10, r10
    je .Lchild_stock
    push r10
    push rax
    lea rax, [r11 + r11*2]
    lea rax, [rax*8]
    lea r10, [r10 + rax*2]
    pop rax
    train_update r10, rbx, 2, .Lchild_apply, .Lchild_restore
.Lchild_apply:
    pop r10
    jmp train_child_apply
.Lchild_restore:
    pop r10
.Lchild_stock:
    cmp byte ptr [rsp + 0x1f0], 0
    jmp train_child_return

# Simpler GlobalTransform queries omit Entity IDs. In these lanes, identify
# the fixture from scale and height and move it before the stock matrix load.
train_simple0:
    push rsi
    lea rsi, [r14 - 0x20]
    train_update rsi, rcx, 1, .Lsimple0_apply, .Lsimple0_stock
.Lsimple0_apply:
    pop rsi
    jmp train_simple0_apply
.Lsimple0_stock:
    pop rsi
    test r12b, r12b
    je train_simple0_skip
    mov esi, ebp
    jmp train_simple0_return

train_simple1:
    push rsi
    lea rsi, [r11 - 0x20]
    train_update rsi, rcx, 1, .Lsimple1_apply, .Lsimple1_stock
.Lsimple1_apply:
    pop rsi
    jmp train_simple1_apply
.Lsimple1_stock:
    pop rsi
    test r14b, r14b
    je train_simple1_skip
    mov r8d, ebp
    jmp train_simple1_return

train_simple2:
    mov edi, dword ptr [r13]
    not edi
    push rsi
    lea rsi, [rdi + rdi*2]
    lea rsi, [rsi*8]
    lea rsi, [r11 + rsi*2]
    train_update rsi, rcx, 1, .Lsimple2_apply, .Lsimple2_stock
.Lsimple2_apply:
    pop rsi
    jmp train_simple2_apply
.Lsimple2_stock:
    pop rsi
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
    lea rax, [rdi + r14]
    mov edx, dword ptr [rax - 0x3c]
    cmp edx, LOOP_SCALE_FIRST
    je .Lstream_loop_marker
    cmp edx, MOUNTAIN_SCALE_FIRST
    je .Lstream_loop_marker
    cmp edx, PERIMETER_SCALE_FIRST
    je .Lstream_loop_marker
    cmp edx, FREIGHT_BODY_FIRST
    je .Lstream_loop_marker
    cmp edx, TRAIN_SCALE
    jne .Lstream_done
.Lstream_loop_marker:
    cmp dword ptr [rax - 0x38], edx
    jne .Lstream_done
    cmp dword ptr [rax - 0x34], edx
    jne .Lstream_done
    cmp edx, TRAIN_SCALE
    jne .Lstream_seen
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
    mov qword ptr [rip + train_last_active], rax
    mov rax, qword ptr [rbp + 0x220]
    cmp rax, qword ptr [rip + train_entity]
    je .Lstream_done
    mov qword ptr [rip + train_entity], rax
    lock inc qword ptr [rip + train_detections]
.Lstream_done:
    pop rdx
    pop rax
    cmp dword ptr [rdi + r14 - 0x70], 0xb
    mov r8, qword ptr [rbp + 0x2d8]
    mov rdx, qword ptr [rbp + 0x2c0]
    jmp train_stream_return

# The cell batcher uses the stock model identifier. Spawn marked assets
# separately so the scene resolver can load the replacement model.
train_batch:
    push rdx
    cmp rsi, 26
    jne .Lbatch_stock
    mov edx, dword ptr [rax + 0x14c]
    require_quarry_scale edx, TRAIN_MARKER_LAST, .Lbatch_stock
    sub edx, TRAIN_SCALE_FIRST
    shr edx, 12
    bt qword ptr [rip + train_marker_mask], rdx
    jnc .Lbatch_stock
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

train_optimization_disabled:
    .byte 1

.section .train_data,"aw",@progbits
.p2align 3
.global train_data, train_detections, train_frames, train_generic_detections, train_child_frames, train_stream_detections
.global train_simple_frames, train_batch_skips
train_data:
train_entity:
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

.global train_last_active, train_drive_lock, train_published_phase, train_drive_state
.p2align 2
train_drive_lock:
    .long 0
train_published_phase:
    .long 100000000
.p2align 3
train_drive_state:
    .zero 32
