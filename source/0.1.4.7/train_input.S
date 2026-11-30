.intel_syntax noprefix
.section .train_code,"ax",@progbits
.global train_input_context, train_input_capture_gate
.hidden train_input_use_vehicle_context, train_native_input_capture

.macro save_input extra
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
    sub rsp, \extra
    .irp i,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    movdqu [rsp + \i * 16], xmm\i
    .endr
.endm
.macro restore_input extra
    .irp i,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    movdqu xmm\i, [rsp + \i * 16]
    .endr
    add rsp, \extra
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

# Native input producer: RSI=simulation; original AL=conveyor-control flag.
# Change producer-local classification only for this exact active rider owner.
# Native world on-foot, selected vehicle and mode fields are never written.
train_input_context:
    save_input 256
    mov rdi, rsi
    call train_input_use_vehicle_context
    test eax, eax
    je .Lcontext_native
    mov byte ptr [rbp + 0x26e5], 0  # local onFoot=false
    mov byte ptr [rbp + 0x26e0], 11 # generic road vehicle/OldPickup bindings
    mov byte ptr [rsp + 320], 0     # saved AL: local conveyor=false
.Lcontext_native:
    restore_input 256
    mov byte ptr [rbp + 0x26df], al
    jmp train_input_context_return

# Call this from train_collision_begin BEFORE train_contact_begin.
# The existing native entry has RBX=simulation and RDX=InputFrame. This helper
# preserves all caller-live state; its own entry stack is 8 bytes off alignment.
train_input_capture_gate:
    save_input 264
    mov rdi, rbx
    mov rsi, rdx
    call train_native_input_capture
    restore_input 264
    ret

.section .note.GNU-stack,"",@progbits
