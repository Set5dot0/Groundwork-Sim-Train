.intel_syntax noprefix
.text
.global test_begin, test_end
.global train_collision_begin_return, train_collision_end_return

test_begin:
    push rbx
    push r13
    sub rsp, 8
    mov rbx, rdi
    mov rdx, rsi
    jmp train_collision_begin

train_collision_begin_return:
    mov rax, r13
    add rsp, 8
    pop r13
    pop rbx
    ret

test_end:
    push rdi
    jmp train_collision_end

train_collision_end_return:
    pop rdi
    ret

.section .note.GNU-stack,"",@progbits
