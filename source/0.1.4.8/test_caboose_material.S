.intel_syntax noprefix
.text
.global probe_caboose_material
.type probe_caboose_material,@function
# SysV RDI=material, RSI=name, RDX=length, RCX=result[5].
probe_caboose_material:
    push r12
    push r13
    push r14
    mov r12, rcx
    mov r13, rdi
    mov r14, rsi
    mov r9, rdx
    movabs rax, 0x123456789abcdef0
    cmp rax, rax
    stc
    pushfq
    pop qword ptr [r12]
    call train_caboose_material
    mov qword ptr [r12 + 16], rax
    mov qword ptr [r12 + 24], r9
    mov qword ptr [r12 + 32], r14
    pushfq
    pop qword ptr [r12 + 8]
    pop r14
    pop r13
    pop r12
    ret
.global train_caboose_material_return
train_caboose_material_return:
    ret
.section .note.GNU-stack,"",@progbits
