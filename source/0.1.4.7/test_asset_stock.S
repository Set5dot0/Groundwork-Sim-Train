.intel_syntax noprefix
.text
.global train_asset_return
train_asset_return:
    pop r12
    pop r13
    pop r14
    pop r15
    jmp mock_stock

.section .train_models,"a",@progbits
.p2align 3
.global train_marker_models
train_marker_models:
 .byte 0,1,2,3,4,5,6,7,0,1,2,3,4,8,9,0,1,2,3,4,10
 .fill 8,1,255
 .byte 11,255,255
 .byte 0,1,2,3,4,12
 .fill 25,1,255
 .byte 13,14
 .fill 62,1,255
 .byte 15
.p2align 3
.global quarry_asset_table, quarry_asset_table_end
quarry_asset_table:
.Lr0: .quad .Lp0-.Lr0, .Le0-.Lp0, .Lb-.Lr0, 8
.Lr1: .quad .Lp1-.Lr1, .Le1-.Lp1, .Lb-.Lr1, 8
.Lr2: .quad .Lp2-.Lr2, .Le2-.Lp2, .Lb-.Lr2, 8
.Lr3: .quad .Lp3-.Lr3, .Le3-.Lp3, .Lb-.Lr3, 8
.Lr4: .quad .Lp4-.Lr4, .Le4-.Lp4, .Lb-.Lr4, 8
.Lr5: .quad .Lp5-.Lr5, .Le5-.Lp5, .Lb-.Lr5, 8
.Lr6: .quad .Lp6-.Lr6, .Le6-.Lp6, .Lb-.Lr6, 8
.Lr7: .quad .Lp7-.Lr7, .Le7-.Lp7, .Lb-.Lr7, 8
.Lr8: .quad .Lp8-.Lr8, .Le8-.Lp8, .Lb-.Lr8, 8
.Lr9: .quad .Lp9-.Lr9, .Le9-.Lp9, .Lb-.Lr9, 8
.Lr10: .quad .Lp10-.Lr10, .Le10-.Lp10, .Lb-.Lr10, 8
.Lr11: .quad .Lp11-.Lr11, .Le11-.Lp11, .Lb-.Lr11, 8
.Lr12: .quad .Lp12-.Lr12, .Le12-.Lp12, .Lb-.Lr12, 8
.Lr13: .quad .Lp13-.Lr13, .Le13-.Lp13, .Lb-.Lr13, 8
.Lr14: .quad .Lp14-.Lr14, .Le14-.Lp14, .Lb-.Lr14, 8
.Lr15: .quad .Lp15-.Lr15, .Le15-.Lp15, .Lb-.Lr15, 8
quarry_asset_table_end:
.Lp0: .ascii "models/map/quarry/no17.glb"
.Le0:
.Lp1: .ascii "models/map/quarry/no17-tender.glb"
.Le1:
.Lp2: .ascii "models/map/quarry/no17-flatbed.glb"
.Le2:
.Lp3: .ascii "models/map/quarry/no17-hopper.glb"
.Le3:
.Lp4: .ascii "models/map/quarry/no17-caboose.glb"
.Le4:
.Lp5: .ascii "models/map/quarry/track.glb"
.Le5:
.Lp6: .ascii "models/map/quarry/main-loop.glb"
.Le6:
.Lp7: .ascii "models/map/quarry/main-bridges.glb"
.Le7:
.Lp8: .ascii "models/map/quarry/mountain_track_01.glb"
.Le8:
.Lp9: .ascii "models/map/quarry/mountain_bridge_01.glb"
.Le9:
.Lp10: .ascii "models/map/quarry/mountain_track_02.glb"
.Le10:
.Lp11: .ascii "models/map/quarry/mountain_bridge_37.glb"
.Le11:
.Lp12: .ascii "models/map/quarry/perimeter_track_01.glb"
.Le12:
.Lp13: .ascii "models/map/quarry/perimeter_track_27.glb"
.Le13:
.Lp14: .ascii "models/map/quarry/perimeter_bridge_01.glb"
.Le14:
.Lp15: .ascii "models/map/quarry/perimeter_bridge_64.glb"
.Le15:
.Lb: .quad 0
.section .note.GNU-stack,"",@progbits
