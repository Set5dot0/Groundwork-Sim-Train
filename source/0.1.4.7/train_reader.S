.intel_syntax noprefix

.section .train_code,"ax",@progbits
.global train_reader, train_reader_poll

# Additional sources are the exact paths in quarry_asset_table. Each 32-byte
# record stores signed relative offsets from itself and two unsigned lengths:
# [path_offset, path_length, glb_offset, glb_length]. Other assets retain the
# complete native package reader, aliases and authentication path.
train_reader:
    lea r10, [rip + quarry_asset_table]
.Lreader_next:
    lea rax, [rip + quarry_asset_table_end]
    cmp r10, rax
    jae .Lreader_native
    cmp r8, qword ptr [r10 + 8]
    jne .Lreader_advance
    mov r11, qword ptr [r10]
    add r11, r10
    xor r9d, r9d
    test r8, r8
    je .Lreader_match
.Lreader_compare:
    movzx eax, byte ptr [rdx + r9]
    cmp al, byte ptr [r11 + r9]
    jne .Lreader_advance
    inc r9
    cmp r9, r8
    jb .Lreader_compare
.Lreader_match:
    push rbx
    sub rsp, 32
    mov rbx, r10
    call .Lreader_initialize
    xor edx, edx
    mov r8d, 8
    call train_reader_alloc
    test rax, rax
    je .Lreader_future_oom
    mov qword ptr [rax], rbx
    lock inc qword ptr [rip + train_reader_matches]
    lea rdx, [rip + train_reader_future_vtable]
    add rsp, 32
    pop rbx
    ret
.Lreader_advance:
    add r10, 32
    jmp .Lreader_next
.Lreader_native:
    push rsi
    push rdi
    push rbx
    sub rsp, 0x20
    jmp train_reader_return
.Lreader_future_oom:
    mov ecx, 8
    mov edx, 8
    call train_reader_native_oom
    ud2

# Publish vtables after every function pointer has been computed relative to
# the mapped image. No additional PE base relocations are required.
.Lreader_initialize:
    xor eax, eax
    mov r9d, 1
    lock cmpxchg dword ptr [rip + train_reader_initialized], r9d
    je .Lreader_initialize_owner
.Lreader_initialize_wait:
    cmp dword ptr [rip + train_reader_initialized], 2
    je .Lreader_initialized
    pause
    jmp .Lreader_initialize_wait
.Lreader_initialize_owner:
    lea rax, [rip + train_reader_poll]
    mov qword ptr [rip + train_reader_future_vtable + 24], rax
    lea rax, [rip + train_reader_native_read]
    mov qword ptr [rip + train_reader_cursor_vtable + 24], rax
    lea rax, [rip + train_reader_native_vectored]
    mov qword ptr [rip + train_reader_cursor_vtable + 32], rax
    lea rax, [rip + train_reader_native_read_to_end]
    mov qword ptr [rip + train_reader_cursor_vtable + 40], rax
    lea rax, [rip + train_reader_native_last]
    mov qword ptr [rip + train_reader_cursor_vtable + 48], rax
    mov dword ptr [rip + train_reader_initialized], 2
.Lreader_initialized:
    ret

# Native Future::poll ABI: RCX output, RDX self, R8 task context. Each future
# owns its selected record, so interleaved model requests cannot swap sources.
train_reader_poll:
    push rbx
    sub rsp, 48
    mov rbx, rcx
    mov rax, qword ptr [rdx]
    mov qword ptr [rsp + 32], rax
    xor edx, edx
    mov r8d, 32
    call train_reader_alloc
    test rax, rax
    je .Lreader_cursor_oom
    mov r11, qword ptr [rsp + 32]
    mov r10, qword ptr [r11 + 16]
    add r10, r11
    mov r9, qword ptr [r11 + 24]
    mov qword ptr [rax], r9
    mov qword ptr [rax + 8], r10
    mov qword ptr [rax + 16], r9
    mov qword ptr [rax + 24], 0
    mov r10, 0x8000000000000002
    mov qword ptr [rbx], r10
    mov qword ptr [rbx + 8], rax
    lea r10, [rip + train_reader_cursor_vtable]
    mov qword ptr [rbx + 16], r10
    mov qword ptr [rbx + 24], 0
    lock inc qword ptr [rip + train_reader_polls]
    mov rax, rbx
    add rsp, 48
    pop rbx
    ret
.Lreader_cursor_oom:
    mov ecx, 8
    mov edx, 32
    call train_reader_native_oom
    ud2

.section .train_data,"aw",@progbits
.p2align 3
.global train_reader_initialized, train_reader_matches, train_reader_polls
.global train_reader_future_vtable, train_reader_cursor_vtable
train_reader_initialized: .quad 0
train_reader_matches: .quad 0
train_reader_polls: .quad 0
# The future owns its eight-byte allocation. The cursor owns its allocation
# while its no-op drop leaves the immutable embedded model bytes untouched.
train_reader_future_vtable: .quad 0, 8, 8, 0
train_reader_cursor_vtable: .quad 0, 32, 8, 0, 0, 0, 0

.section .note.GNU-stack,"",@progbits
