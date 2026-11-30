.intel_syntax noprefix
#include "train_marker.h"

.section .train_code,"ax",@progbits
.global train_asset

# Groundwork 0.1.4.7 authored-model resolver:
# RCX=output Option<String> [capacity,pointer,length], RDX=authored record,
# R8B/R9B=native scene-selection flags. Keep native allocation ownership.
#
# Model variants are encoded only by exact scalar-scale markers:
#   0–4 existing consist, 5 existing static track, 6–7 loop track/bridge.
#   Closed-route train markers alias the five consist models. Registered
#   static markers resolve to their own paths, with no model for other scales.
# All variants retain the ordinary stock train ID for native categorization;
# no authored position, orientation or Y restriction applies.
train_asset:
    push rbx
    push rsi
    sub rsp, 40
    mov rbx, rcx
    mov rsi, rdx
    call .Lasset_stock

    pushfq
    push rax
    push rcx
    push rdx
    push r8
    push r9
    push r10
    push r11

    cmp qword ptr [rsi + 0x38], 26
    jne .Lasset_done
    mov r10, qword ptr [rsi + 0x30]
    movabs rax, 0x797469636167656d
    cmp qword ptr [r10], rax
    jne .Lasset_done
    movabs rax, 0x656c63696865762d
    cmp qword ptr [r10 + 8], rax
    jne .Lasset_done
    movabs rax, 0x2d6e696172742d73
    cmp qword ptr [r10 + 16], rax
    jne .Lasset_done
    cmp word ptr [r10 + 24], 0x3130
    jne .Lasset_done

    mov eax, dword ptr [rsi + 0x14c]
    sub eax, TRAIN_SCALE_FIRST
    cmp eax, TRAIN_MARKER_LAST - TRAIN_SCALE_FIRST
    ja .Lasset_done
    test eax, TRAIN_SCALE_STEP - 1
    jne .Lasset_done
    shr eax, 12
    lea r10, [rip + train_marker_models]
    movzx eax, byte ptr [r10 + rax]
    cmp eax, 0xff
    je .Lasset_done
    shl rax, 5
    lea r10, [rip + quarry_asset_table]
    add r10, rax
    lea r11, [rip + quarry_asset_table_end]
    cmp r10, r11
    jae .Lasset_done

    # The stock resolver's None niche is negative; a too-small allocation
    # also remains untouched. Current native train paths have capacity96.
    mov rax, qword ptr [rbx]
    test rax, rax
    js .Lasset_done
    mov rcx, qword ptr [r10 + 8]
    cmp rax, rcx
    jb .Lasset_done
    mov r11, qword ptr [rbx + 8]
    test r11, r11
    je .Lasset_done
    mov rdx, qword ptr [r10]
    add rdx, r10
    mov qword ptr [rbx + 16], rcx
.Lasset_copy:
    test rcx, rcx
    je .Lasset_count
    mov al, byte ptr [rdx]
    mov byte ptr [r11], al
    inc rdx
    inc r11
    dec rcx
    jmp .Lasset_copy
.Lasset_count:
    lock inc qword ptr [rip + train_asset_redirects]
    cmp dword ptr [rsi + 0x14c], QUARRY_TRACK_SCALE
    jb .Lasset_done
    cmp dword ptr [rsi + 0x14c], LOOP_TRACK_SCALE
    jbe .Lasset_track
    cmp dword ptr [rsi + 0x14c], MOUNTAIN_TRACK_SCALE
    je .Lasset_track
    cmp dword ptr [rsi + 0x14c], MOUNTAIN_SCALE_LAST
    jbe .Lasset_done
    cmp dword ptr [rsi + 0x14c], MOUNTAIN_LAST_TRACK_TILE
    jbe .Lasset_track
    cmp dword ptr [rsi + 0x14c], PERIMETER_TRACK_FIRST
    jb .Lasset_done
    cmp dword ptr [rsi + 0x14c], PERIMETER_TRACK_LAST
    ja .Lasset_done
.Lasset_track:
    lock inc qword ptr [rip + train_track_redirects]
.Lasset_done:
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdx
    pop rcx
    pop rax
    popfq
    lea rsp, [rsp + 40]
    pop rsi
    pop rbx
    ret

.Lasset_stock:
    # Original first8bytes at VA0x1444f8bf0.
    push r15
    push r14
    push r13
    push r12
    jmp train_asset_return

.section .train_data,"aw",@progbits
.p2align 3
.global train_asset_redirects, train_track_redirects
train_asset_redirects:
    .quad 0
train_track_redirects:
    .quad 0

.section .note.GNU-stack,"",@progbits
