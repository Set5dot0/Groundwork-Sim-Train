.intel_syntax noprefix
.text
.global drive_root, drive_simple0, drive_simple1, drive_simple2, drive_child, drive_traversal
.global drive_capture, drive_batch, drive_stream
# Trampoline entries jump to mocked stock continuations, which return here.
drive_root:
    push rbx
    mov rbx, rsi
    mov r10, rdx
    call rdi
    pop rbx
    ret

drive_simple0:
    push r14
    push r12
    push rbp
    lea r14, [rsi + 0x20]
    mov r12d, edx
    mov ebp, ecx
    call rdi
    pop rbp
    pop r12
    pop r14
    ret

drive_simple1:
    push r14
    push rbp
    lea r11, [rsi + 0x20]
    mov r14d, edx
    mov ebp, ecx
    call rdi
    pop rbp
    pop r14
    ret

drive_simple2:
    push r13
    mov r13, rdx
    mov r11, rsi
    mov rax, rdi
    call rax
    pop r13
    ret

drive_child:
    push rbx
    sub rsp, 0x200
    mov r10, rsi
    mov r11, rdx
    mov rbx, rcx
    mov byte ptr [rsp + 0x1e8], r8b
    call rdi
    add rsp, 0x200
    pop rbx
    ret

drive_traversal:
    sub rsp, 0x88
    mov rax, rsi
    call rdi
    add rsp, 0x88
    ret

drive_capture:
    push rbp
    push rbx
    push r12
    push r13
    sub rsp, 0x708
    mov rbp, rsp
    mov rbx, rsi
    mov r13, rdx
    mov r12, r8
    call rdi
    add rsp, 0x708
    pop r13
    pop r12
    pop rbx
    pop rbp
    ret

drive_batch:
    push r14
    mov rax, rsi
    mov r14, rdx
    mov rsi, rcx
    call rdi
    pop r14
    ret

drive_stream:
    push rbp
    sub rsp, 0x300
    mov rbp, rsp
    mov rax, rdi
    mov rdi, rsi
    xor esi, esi
    mov qword ptr [rbp + 0x1e0], rdx
    mov qword ptr [rbp + 0x2b8], rcx
    call rax
    add rsp, 0x300
    pop rbp
    ret

.global drive_collision_begin, drive_collision_end
drive_collision_begin:
    push r13
    push r14
    mov r13, rsi
    call rdi
    pop r14
    pop r13
    ret
drive_collision_end:
    push r13
    sub rsp, 8
    mov r13, rsi
    call rdi
    add rsp, 8
    pop r13
    ret

.section .note.GNU-stack,"",@progbits
