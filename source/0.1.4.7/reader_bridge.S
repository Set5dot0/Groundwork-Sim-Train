.intel_syntax noprefix
.text
.global reader_construct, reader_poll, reader_read, reader_read_to_end
reader_construct:
    push rbx
    sub rsp, 32
    mov rbx, rcx
    mov rax, rdi
    mov r8, rdx
    mov rdx, rsi
    mov ecx, 0x12345678
    call rax
    mov [rbx], rax
    mov [rbx+8], rdx
    add rsp, 32
    pop rbx
    ret
reader_poll:
    sub rsp, 40
    mov rcx, rdi
    mov rax, [rdx+24]
    mov rdx, rsi
    xor r8d, r8d
    call rax
    add rsp, 40
    ret
reader_read:
    push rbx
    sub rsp, 32
    mov rbx, r8
    mov rax, rdi
    mov r9, rcx
    mov r8, rdx
    xor edx, edx
    mov rcx, rsi
    call rax
    mov [rbx], rax
    mov [rbx+8], rdx
    add rsp, 32
    pop rbx
    ret
reader_read_to_end:
    sub rsp, 40
    mov rax, rdi
    mov r8, rcx
    mov rcx, rsi
    call rax
    add rsp, 40
    ret
.section .note.GNU-stack,"",@progbits
