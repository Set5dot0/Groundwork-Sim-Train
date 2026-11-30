.intel_syntax noprefix

.section .train_code,"ax",@progbits
.global train_caboose_material

# Groundwork 0.1.4.7, exact source SHA-256:
# 2651a16bac519ed5c8d9838aec82a4d8dc225f092bdadbe17349aa9702e9975d
# Entry: VA 0x143d85c86, replacing only the 11-byte Opaque store.
# R13 = mutable StandardMaterial; R14/R9 = lowercased name bytes/length.
# The marked GLB material is authored BLEND with white baseColorFactor and
# COLOR_0 RGBA. Preserve its imported AlphaMode rather than relying on a
# hand-written Rust enum discriminant. Every other material replays stock.
# The following stock change-tick and base-alpha-one stores still execute;
# vertex alpha is multiplied into base alpha by the stock PBR shader.
train_caboose_material:
    pushfq
    push rax
    cmp r9, 26
    jne .Lstock_opaque
    movabs rax, 0x635f797272617571
    cmp qword ptr [r14], rax
    jne .Lstock_opaque
    movabs rax, 0x635f65736f6f6261
    cmp qword ptr [r14 + 8], rax
    jne .Lstock_opaque
    movabs rax, 0x616c675f7261656c
    cmp qword ptr [r14 + 16], rax
    jne .Lstock_opaque
    cmp word ptr [r14 + 24], 0x7373
    je .Lmaterial_done
.Lstock_opaque:
    mov dword ptr [r13 + 0xc0], 0
.Lmaterial_done:
    pop rax
    popfq
    jmp train_caboose_material_return

.section .note.GNU-stack,"",@progbits
