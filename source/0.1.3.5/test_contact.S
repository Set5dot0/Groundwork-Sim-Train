.intel_syntax noprefix
.text
.global test_begin, test_end
.global train_collision_begin_return, train_collision_end_return

test_begin:
    push r13
    push r14
    sub rsp, 8
    mov r13, rdi
    mov rdx, rsi
    jmp train_collision_begin

train_collision_begin_return:
    mov rax, r14
    add rsp, 8
    pop r14
    pop r13
    ret

test_end:
    push r13
    mov r13, rdi
    jmp train_collision_end

train_collision_end_return:
    pop r13
    ret

.section .note.GNU-stack,"",@progbits
