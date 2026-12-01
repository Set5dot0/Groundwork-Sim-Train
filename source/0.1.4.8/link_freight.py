"""Link the model assets and railway runtime at their PE section addresses."""

import hashlib
import json
import mmap
from pathlib import PurePosixPath
import struct
import subprocess


ROLES = (
    ("Quarry_No_17.glb", "models/map/quarry/no17.glb"),
    ("Quarry_Coal_Tender.glb", "models/map/quarry/no17-tender.glb"),
    ("Flatbed.glb", "models/map/quarry/no17-flatbed.glb"),
    ("Hopper.glb", "models/map/quarry/no17-hopper.glb"),
    ("Caboose.glb", "models/map/quarry/no17-caboose.glb"),
    ("Quarry_Freight_Track.glb", "models/map/quarry/track.glb"),
    ("Quarry_Main_Loop_Track.glb", "models/map/quarry/main-loop.glb"),
    ("Quarry_Main_Loop_Bridges.glb", "models/map/quarry/main-bridges.glb"),
)
MARKER_COUNT = 128


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def model_roles(mountain_manifest, perimeter_manifest, freight_manifest):
    roles = list(ROLES)
    markers = {ordinal: ordinal for ordinal in range(len(roles))}
    markers.update({base + car: car for base in (8, 15, 32) for car in range(5)})
    known_files, known_paths = map(set, zip(*roles))
    shared_roles = {}
    for manifest, bounds in ((mountain_manifest, (13, 32)),
                             (perimeter_manifest, (37, 73)),
                             (freight_manifest, (73, MARKER_COUNT))):
        if manifest is None:
            continue
        additions = json.loads(manifest.read_text())
        for asset in sorted(additions, key=lambda asset: asset["ordinal"]):
            ordinal, name, path = (asset[key] for key in ("ordinal", "assetFile", "assetPath"))
            if type(ordinal) != int or not bounds[0] <= ordinal < bounds[1] or ordinal in markers:
                raise ValueError(f"Unexpected or duplicate railway marker ordinal {ordinal!r}.")
            if manifest == freight_manifest and (name, path) in shared_roles:
                markers[ordinal] = shared_roles[name, path]
                continue
            if (PurePosixPath(name).name != name or "\\" in name or not name.endswith(".glb") or
                    not path.startswith("models/map/quarry/") or '/' + '..' + '/' in path or
                    "\\" in path or not path.endswith(".glb") or not path.isascii() or len(path) > 80 or
                    name in known_files or path in known_paths):
                raise ValueError(f"Unexpected or duplicate railway asset path {name!r}, {path!r}.")
            markers[ordinal] = len(roles)
            if manifest == freight_manifest:
                shared_roles[name, path] = len(roles)
            roles.append((name, path))
            known_files.add(name)
            known_paths.add(path)
    return roles, markers


def write_model_assembly(directory, target, mountain_manifest=None, perimeter_manifest=None, freight_manifest=None):
    roles, markers = model_roles(mountain_manifest, perimeter_manifest, freight_manifest)
    mask = sum(1 << ordinal for ordinal in markers)
    lines = ['.section .train_models,"a",@progbits', '.p2align 3',
             '.global train_marker_models, train_marker_mask', 'train_marker_mask:',
             *(f' .quad {(mask >> bit) & ((1 << 64) - 1):#x}' for bit in range(0, MARKER_COUNT, 64)),
             'train_marker_models:',
             ' .byte ' + ', '.join(str(markers.get(ordinal, 255)) for ordinal in range(MARKER_COUNT)),
             '.global quarry_asset_table, quarry_asset_table_end', 'quarry_asset_table:']
    assets = []
    for index, (name, path) in enumerate(roles):
        source = (directory / name).resolve()
        data = source.read_bytes()
        assert data[:4] == b"glTF" and struct.unpack_from('<I', data, 8)[0] == len(data)
        assets.append({"assetFile": name, "assetPath": path, "assetSha256": sha256(data)})
        lines.extend([f'.Lrecord{index}:',
                      f' .quad .Lpath{index}-.Lrecord{index}, {len(path)}',
                      f' .quad quarry_glb{index}_start-.Lrecord{index}',
                      f' .quad quarry_glb{index}_end-quarry_glb{index}_start'])
    lines.append('quarry_asset_table_end:')
    # Keep path lookups together so loading a stock asset does not page in a
    # different model section for every replacement path it compares against.
    for index, (_, path) in enumerate(roles):
        lines.extend([f'.Lpath{index}:', ' .ascii ' + json.dumps(path)])
    for index, (name, path) in enumerate(roles):
        lines.extend(['.p2align 4',
                      f'.global quarry_glb{index}_start, quarry_glb{index}_end',
                      f'quarry_glb{index}_start:',
                      ' .incbin ' + json.dumps(str((directory / name).resolve())),
                      f'quarry_glb{index}_end:'])
    lines.append('.section .note.GNU-stack,"",@progbits')
    target.write_text('\n'.join(lines)+'\n')
    return assets


def link(source, mapping, models, code_va, fixtures, mountain_manifest=None, perimeter_manifest=None,
         freight_manifest=None):
    cflags = ['-std=c11', '-O2', '-ffreestanding', '-fno-builtin', '-fno-plt', '-fPIC',
              '-fno-asynchronous-unwind-tables', '-fno-unwind-tables', '-fno-stack-protector',
              '-fno-reorder-blocks-and-partition', '-mno-red-zone',
              '-maccumulate-outgoing-args', '-ffp-contract=off']
    script = fixtures / 'payload.ld'
    assignments = '\n'.join(f'{name} = {address:#x};' for name, address in mapping['symbols'].items())
    script.write_text(assignments + f'''
SECTIONS {{
 . = {code_va:#x};
 .rail : {{ *(.train_code) *(.text*) *(.rodata*) }}
 . = ALIGN(0x1000);
 .railro : {{ *(.train_models) *(.quarry_model) }}
 . = ALIGN(0x1000);
 .railrw : {{ *(.train_data) *(.data*) *(.bss*) *(COMMON) }}
 /DISCARD/ : {{ *(.note*) *(.comment*) *(.eh_frame*) *(.gnu*) }}
}}
''')
    names = ['train_live_hook.S','train_samples.S','train_motion.S','train_drive.c',
             'train_loop.c','train_loop_samples.S','train_mountain_samples.S','train_perimeter_samples.S',
             'main_map_identity.S', 'train_caboose_material.S',
             'train_freight.c',
             'train_input.c','train_input.S','train_camera.c','train_camera.S','train_sound.c',
             'train_collision.c','train_collision.S','train_track.c','train_track.S','train_caboose.c','train_ride.c','train_asset.S','train_reader.S']
    objects = []
    for name in names:
        path = source / name
        if not path.is_file():
            raise FileNotFoundError(path)
        obj = fixtures / (name+'.o')
        subprocess.run(['gcc', *(cflags if path.suffix=='.c' else []), '-I', str(source),
                        '-c', str(path), '-o', str(obj)], check=True)
        objects.append(obj)
    model_source = fixtures / 'models.S'
    assets = write_model_assembly(models, model_source, mountain_manifest, perimeter_manifest,
                                  freight_manifest)
    obj = fixtures / 'models.o'
    subprocess.run(['gcc','-c',str(model_source),'-o',str(obj)],check=True)
    objects.append(obj)
    elf = fixtures / 'railway.elf'
    subprocess.run(['ld','-T',str(script),'--entry=train_capture','--no-undefined',
                    '-o',str(elf),*[str(obj) for obj in objects]],check=True)
    symbols = {}
    for line in subprocess.check_output(['nm','--defined-only',str(elf)],text=True).splitlines():
        fields = line.split()
        if len(fields)==3:
            symbols[fields[2]] = int(fields[0],16)
    sections = {}
    for name in ('.rail','.railro','.railrw'):
        path = fixtures / (name+'.bin')
        subprocess.run(['objcopy','-O','binary','--only-section='+name,str(elf),str(path)],check=True)
        if name == '.railro':
            with path.open('rb') as data:
                sections[name] = mmap.mmap(data.fileno(), 0, access=mmap.ACCESS_READ)
        else:
            sections[name] = path.read_bytes()
    return symbols,sections,assets


def strip_models(payload, parts, models):
    packed = bytearray()
    cursor = 0
    for part in sorted(parts,key=lambda part:part['offsetInPayload']):
        data = models[part['assetIndex']]
        position = part['offsetInPayload']
        assert cursor <= position <= len(payload)-len(data)
        assert payload[position:position+len(data)] == data
        packed.extend(payload[cursor:position])
        cursor = position+len(data)
    packed.extend(payload[cursor:])
    return bytes(packed)


