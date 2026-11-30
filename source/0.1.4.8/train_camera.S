.intel_syntax noprefix
.section .train_code,"ax",@progbits
.global train_camera_anchor,train_camera_output
.hidden train_camera_begin,train_camera_finish

.macro camera_save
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
    sub rsp,288
    .irp i,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    movdqu [rsp+\i*16],xmm\i
    .endr
.endm
.macro camera_restore
    .irp i,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    movdqu xmm\i,[rsp+\i*16]
    .endr
    add rsp,288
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

# Native interpolated walking/machine target, before view offset is added.
train_camera_anchor:
    camera_save
    movq [rsp+256],xmm15
    movss [rsp+264],xmm14
    mov rdi,rsi
    lea rsi,[rsp+256]
    call train_camera_begin
    camera_restore
    movss xmm6,[rsp+0x1b0]
    jmp train_camera_anchor_return

# Both Transform and GlobalTransform remain borrowed by this camera query.
train_camera_output:
    camera_save
    mov rsi,r14
    mov rdx,[rsp+368+0x110]
    mov rcx,[rsp+368+0x80]
    mov r8d,r13d
    call train_camera_finish
    camera_restore
    mov eax,[rsp+0x88]
    inc eax
    jmp train_camera_output_return
.section .note.GNU-stack,"",@progbits
