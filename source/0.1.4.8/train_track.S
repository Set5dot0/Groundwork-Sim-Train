.intel_syntax noprefix
.section .train_code,"ax",@progbits
.global train_native_collect_track_parts
.hidden train_native_collect_track_parts
train_native_collect_track_parts:
    push rbp
    push r15
    push r14
    jmp train_native_collect_track_parts_resume

.section .note.GNU-stack,"",@progbits
