.intel_syntax noprefix
.text
.global drive_camera_anchor,drive_camera_output,drive_native_camera
drive_camera_anchor:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp,0x200
    movq xmm15,[rdx]
    movss xmm14,[rdx+8]
    mov dword ptr [rsp+0x1a8],0x422a0000
    call rdi
    movaps xmm0,xmm6
    add rsp,0x200
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
drive_camera_output:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp,0x200
    mov rax,rdi
    mov rdi,rsi
    mov r14,rdx
    mov r13d,[rcx+8]
    mov [rsp+0x108],rcx
    add rcx,4
    mov [rsp+0x78],rcx
    mov dword ptr [rsp+0x80],123
    call rax
    add rsp,0x200
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    ret
drive_native_camera:
    push r13
    mov r13,rsi
    call rdi
    pop r13
    ret
.section .note.GNU-stack,"",@progbits
