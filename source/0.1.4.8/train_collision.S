.intel_syntax noprefix
.section .train_code,"ax",@progbits
.global train_collision_begin, train_collision_end
.hidden train_contact_begin, train_contact_end

# The game obeys Win64 and the freestanding C helper obeys SysV x86-64.
# Preserve the union of both volatile GPR sets, every XMM register, and flags.
# The walking function has already aligned RSP to 16 bytes at both hooks.
.macro contact_call helper, simulation
    pushfq
    push rax
    push rcx
    push rdx
    push rdi
    push rsi
    push r8
    push r9
    push r10
    push r11
    sub rsp, 256
    .irp i,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    movdqu [rsp + \i * 16], xmm\i
    .endr
    mov rdi, \simulation
    call \helper
    .irp i,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    movdqu xmm\i, [rsp + \i * 16]
    .endr
    add rsp, 256
    pop r11
    pop r10
    pop r9
    pop r8
    pop rsi
    pop rdi
    pop rdx
    pop rcx
    pop rax
    popfq
.endm

train_collision_begin:
    call train_input_capture_gate
    contact_call train_contact_begin, rcx
    mov r14, [rdx + 0x1098]
    jmp train_collision_begin_return

train_collision_end:
    contact_call train_contact_end, rsi
    movss xmm0, [rsi + 0x64b0]
    jmp train_collision_end_return

.section .note.GNU-stack,"",@progbits
