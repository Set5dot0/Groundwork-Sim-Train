.intel_syntax noprefix
.section .train_code,"ax",@progbits

# At these sites the game compares a map ID against MAIN MAP v2 to choose a
# landscape behavior. The five calls shared the same original memcmp target.
# Leave the railway map's ID distinct everywhere saves and map files are chosen.
.macro main_map_compare entry, continuation
.global \entry
\entry:
    lea rax, [rip + \continuation]
    push rax
    jmp .Lcompare
.endm

main_map_compare main_map_water_profile, main_map_water_profile_return
main_map_compare main_map_tree_render_profile, main_map_tree_render_profile_return
main_map_compare main_map_tree_simulation_profile, main_map_tree_simulation_profile_return
main_map_compare main_map_tree_physics_profile, main_map_tree_physics_profile_return
main_map_compare main_map_tree_reconcile_profile, main_map_tree_reconcile_profile_return

.macro compare_railway id, miss
    mov rax, qword ptr [rip + \id]
    cmp qword ptr [rcx], rax
    jne \miss
    mov rax, qword ptr [rip + \id + 8]
    cmp qword ptr [rcx + 8], rax
    jne \miss
    mov rax, qword ptr [rip + \id + 16]
    cmp qword ptr [rcx + 16], rax
    jne \miss
    mov rax, qword ptr [rip + \id + 24]
    cmp qword ptr [rcx + 24], rax
    jne \miss
    mov rax, qword ptr [rip + \id + 32]
    cmp qword ptr [rcx + 32], rax
    jne \miss
    xor eax, eax
    ret
.endm

.Lcompare:
    cmp r8, 40
    jne .Lstock_compare
    compare_railway main_map_railway_id, .Lcheck_mountain
.Lcheck_mountain:
    compare_railway main_map_mountain_id, .Lcheck_perimeter
.Lcheck_perimeter:
    compare_railway main_map_perimeter_id, .Lcheck_graded_perimeter
.Lcheck_graded_perimeter:
    compare_railway main_map_graded_perimeter_id, .Lcheck_loading_perimeter
.Lcheck_loading_perimeter:
    compare_railway main_map_loading_perimeter_id, .Lstock_compare

.Lstock_compare:
    jmp main_map_native_memcmp

.global main_map_railway_id
main_map_railway_id:
    .ascii "map-cdaee8a9-a4c2-55f5-9636-d5b4b947c4ae"
.global main_map_mountain_id
main_map_mountain_id:
    .ascii "map-0e745cd1-cf28-5c8c-a325-39fe39fa1911"
.global main_map_perimeter_id
main_map_perimeter_id:
    .ascii "map-25202eef-3791-5824-8838-af755979fe64"
.global main_map_graded_perimeter_id
main_map_graded_perimeter_id:
    .ascii "map-9e4b74f0-3b31-5eb5-ad9a-5c017936758c"
.global main_map_loading_perimeter_id
main_map_loading_perimeter_id:
    .ascii "map-7cde0c7b-fd83-5c39-b647-661e97abc8a8"

.section .note.GNU-stack,"",@progbits
