.intel_syntax noprefix
.text
.global test_begin, test_end
.global train_collision_begin_return, train_collision_end_return

test_begin:
    push rbx
    push r14
    sub rsp, 8
    mov rcx, rdi
    mov rdx, rsi
    jmp train_collision_begin

train_collision_begin_return:
    mov rax, r14
    add rsp, 8
    pop r14
    pop rbx
    ret

test_end:
    push rdi
    mov rsi, rdi
    jmp train_collision_end

train_collision_end_return:
    pop rdi
    ret

.section .note.GNU-stack,"",@progbits
