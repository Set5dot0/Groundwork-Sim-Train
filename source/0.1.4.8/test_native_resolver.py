"""Execute fresh 0.1.4.8 resolver and installed multi-model hook at two bases.

Windows heap/CRT imports are bridged to Linux. No native resolver instructions
or material/scene classification calls are substituted.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parent
game=Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(prefix='quarry-resolver-') as temp:
    temp=Path(temp)
    table=(root/'test_asset_stock.S').read_text().split('.section .train_models',1)[1]
    (temp/'table.S').write_text('.section .train_models'+table)
    (temp/'payload.ld').write_text('SECTIONS { .train_code 0x14d100000 : { *(.train_code) } .train_data 0x14d101000 : { *(.train_data) } .train_models 0x14d102000 : { *(.train_models) } /DISCARD/ : { *(.note.GNU-stack) } }')
    commands=[['gcc','-c',root/'train_asset.S','-o',temp/'asset.o'],['gcc','-c',temp/'table.S','-o',temp/'table.o'],['ld','-T',temp/'payload.ld','--defsym=train_asset_return=0x1444f8cc8',temp/'asset.o',temp/'table.o','-o',temp/'asset.elf'],['objcopy','-O','binary',temp/'asset.elf',temp/'asset.bin'],['gcc','-O2',root/'test_native_resolver.c','-o',temp/'test']]
    for command in commands:subprocess.run(command,check=True)
    for bias in (0,0x20000000):subprocess.run([temp/'test',game,temp/'asset.bin',hex(bias)],check=True)
