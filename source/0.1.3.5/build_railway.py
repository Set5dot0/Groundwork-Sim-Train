"""Compose the existing menu selector and the railway patch for one game build."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
from zipfile import ZipFile


ORIGINAL_SHA256 = "d6022a93ed5a5c9577e72962e335917e7699a6c00a0695e53c31c25bfc73dc2b"
SELECTOR_SHA256 = "ef8674cc8f713c3107973ee7520ddd8cd2602c807cd831fc7f2bbfd605fb46fb"
MENU_FOLDER = "Groundwork_Menu_Map_Selector_v0.3.1/builds/0.1.3.5/"
RELEASE = "0.1.3.5"
ROOT = Path(__file__).resolve().parent


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def align(value, boundary):
    return (value + boundary - 1) & -boundary


class PE:
    def __init__(self, data):
        self.data = data
        self.header = struct.unpack_from("<I", data, 0x3C)[0]
        self.optional = self.header + 24
        self.table = self.optional + struct.unpack_from("<H", data, self.header + 20)[0]
        self.n_sections = struct.unpack_from("<H", data, self.header + 6)[0]
        self.base = struct.unpack_from("<Q", data, self.optional + 24)[0]
        self.section_align, self.raw_align = struct.unpack_from("<II", data, self.optional + 32)
        self.image_size, self.header_size = struct.unpack_from("<II", data, self.optional + 56)
        self.sections = {}
        for i in range(self.n_sections):
            header = self.table + 40*i
            name, virtual, rva, size, offset = struct.unpack_from("<8sIIII", data, header)
            self.sections[name.rstrip(b"\0").decode()] = (virtual, rva, size, offset)

    def offset(self, va):
        for virtual, rva, size, offset in self.sections.values():
            displacement = va - self.base - rva
            if 0 <= displacement < min(virtual, size):
                return offset + displacement
        raise ValueError(f"Address {va:#x} is outside the supported image")

    def section(self, name, size, va, raw_size, offset, characteristics):
        return struct.pack(
            "<8sIIIIIIHHI", name.encode().ljust(8, b"\0"), size, va - self.base, raw_size,
            offset, 0, 0, 0, 0, characteristics,
        )


def apply_changes(source, changes):
    result = bytearray(source)
    for change in changes:
        start = change["offset"]
        before = bytes.fromhex(change["before"])
        after = bytes.fromhex(change["after"])
        assert 0 <= start <= len(source) - len(before) and len(before) == len(after)
        assert result[start:start + len(before)] == before
        result[start:start + len(before)] = after
    return result


def make_variant(kind, source, output, spans):
    changes = []
    end = 0
    for start, size in sorted(set(spans)):
        assert start >= end and start + size <= len(source), (hex(start), size, hex(end))
        old = source[start:start + size]
        new = output[start:start + size]
        if old != new:
            changes.append({"offset": start, "before": old.hex(), "after": new.hex()})
        end = start + size
    payload = output[len(source):]
    restored = apply_changes(source, changes) + payload
    assert restored == output
    inverse = [
        {"offset": ch["offset"], "before": ch["after"], "after": ch["before"]}
        for ch in changes
    ]
    assert apply_changes(output[:len(source)], inverse) == source
    return {
        "kind": kind, "inputSha256": sha256(source), "inputSize": len(source),
        "outputSha256": sha256(output), "outputSize": len(output), "changes": changes,
        "append": payload.hex(),
    }


def merge_spans(spans):
    merged = []
    for start, size in sorted(spans):
        end = start + size
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(end, merged[-1][1])
        else:
            merged.append((start, end))
    return [(start, end-start) for start, end in merged]


def link_payload(pe, mapping, workdir):
    code_va = pe.base + pe.image_size
    symbols = mapping["symbols"]
    assignments = "\n".join(f"{name} = {va:#x};" for name, va in symbols.items())
    script = workdir / "payload.ld"
    script.write_text(f"""{assignments}
SECTIONS {{
  . = {code_va:#x};
  .rail : {{ *(.train_code) *(.text*) *(.rodata*) }}
  . = ALIGN({pe.section_align:#x});
  .railrw : {{ *(.train_data) *(.data*) *(.bss*) *(COMMON) }}
  /DISCARD/ : {{ *(.note*) *(.comment*) *(.eh_frame*) *(.gnu*) }}
}}
""")
    sources = [("train_live_hook.S", []), ("train_samples.S", []), ("train_motion.S", []), ("train_drive.c", [
        "-std=c11", "-O2", "-ffreestanding", "-fno-builtin", "-fno-plt", "-fPIC",
        "-fno-asynchronous-unwind-tables", "-fno-unwind-tables", "-fno-stack-protector",
        "-fno-reorder-blocks-and-partition", "-mno-red-zone", "-maccumulate-outgoing-args",
        "-ffp-contract=off",
    ])]
    for src in ("train_collision.c", "train_collision.S", "train_ride.c"):
        if (ROOT / src).is_file():
            sources.append((src, sources[3][1]))
    objects = []
    for src, extra in sources:
        obj = workdir / (src + ".o")
        subprocess.run(["gcc", *extra, "-c", ROOT/src, "-o", obj], check=True)
        objects.append(obj)
    elf = workdir / "railway.elf"
    subprocess.run(["ld", "-T", script, "--entry=train_capture", "--no-undefined", "-o", elf, *objects], check=True)
    addresses = {
        line.split()[-1]: int(line.split()[0], 16)
        for line in subprocess.check_output(["nm", "--defined-only", elf], text=True).splitlines()
        if line.strip()
    }
    sections = {}
    for name in (".rail", ".railrw"):
        output = workdir / (name + ".bin")
        subprocess.run(["objcopy", "-O", "binary", "--only-section="+name, elf, output], check=True)
        sections[name] = output.read_bytes()
    return addresses, sections


def assert_no_relocations(pe, spans):
    virtual, _, _, raw = pe.sections[".reloc"]
    end = raw + virtual
    while raw < end:
        page, size = struct.unpack_from("<II", pe.data, raw)
        assert size >= 8 and size % 2 == 0 and raw + size <= end
        for offset in range(raw+8, raw+size, 2):
            entry = struct.unpack_from("<H", pe.data, offset)[0]
            kind, delta = entry >> 12, entry & 4095
            if kind == 0:
                continue
            assert kind == 10
            pos = pe.offset(pe.base + page + delta)
            assert all(pos+8 <= start or pos >= start+width for start, width in spans)
        raw += size
    assert raw == end


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--selector", type=Path, required=True)
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--mapping", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, required=True)
    args = parser.parse_args()
    original = args.game.read_bytes()
    if sha256(original) != ORIGINAL_SHA256:
        raise SystemExit("Expected the supported original 0.1.3.5 game.exe")
    args.fixtures.mkdir(parents=True, exist_ok=True)

    with ZipFile(args.selector) as selector:
        menu = json.loads(selector.read(MENU_FOLDER + "menu-patch-data.json"))
        menu_append = selector.read(MENU_FOLDER + "menu-payload.bin")
    assert menu["original_sha256"] == ORIGINAL_SHA256 and menu["patched_sha256"] == SELECTOR_SHA256
    assert sha256(menu_append) == menu["payload_sha256"]
    menu_changes = [{"offset": x["offset"], "before": x["original"], "after": x["patched"]} for x in menu["patches"]]
    menu_source = bytes(apply_changes(original, menu_changes) + menu_append)
    assert sha256(menu_source) == SELECTOR_SHA256
    pe = PE(menu_source)
    assert pe.n_sections == 8 and pe.base == 0x140000000 and pe.raw_align == 0x200 and pe.section_align == 0x1000

    mapping = json.loads(args.mapping.read_text())
    addresses, sections = link_payload(pe, mapping, args.fixtures)
    result = bytearray(menu_source)
    rail_spans = []

    def write(offset, value):
        assert 0 <= offset <= len(menu_source) - len(value)
        assert all(offset + len(value) <= p or offset >= p + n for p, n in rail_spans)
        rail_spans.append((offset, len(value)))
        result[offset:offset + len(value)] = value

    def u32(offset, value):
        write(offset, struct.pack("<I", value))

    for hook in mapping["hooks"]:
        start = hook["address"]
        entry = addresses[hook["symbol"]]
        before = bytes.fromhex(hook["original"])
        raw = pe.offset(start)
        assert len(before) >= 5 and menu_source[raw:raw + len(before)] == before, hook
        block = b"\xe9" + struct.pack("<i", entry - (start + 5))
        write(raw, block.ljust(len(before), b"\x90"))

    exe_code_size = struct.unpack_from("<I", menu_source, pe.optional+4)[0]
    data_size = struct.unpack_from("<I", menu_source, pe.optional+8)[0]
    code, data = sections[".rail"], sections[".railrw"]
    code_va = pe.base + pe.image_size
    data_va = align(code_va + len(code), pe.section_align)
    code_size = align(len(code), pe.raw_align)
    data_raw_size = align(len(data), pe.raw_align)
    raw_code = len(menu_source)
    raw_data = raw_code + code_size
    assert raw_code % pe.raw_align == 0
    assert data_va == addresses["train_data"]

    headers_offset = pe.table + pe.n_sections * 40
    headers = pe.section(".rail", len(code), code_va, code_size, raw_code, 0x60000020)
    headers += pe.section(".railrw", len(data), data_va, data_raw_size, raw_data, 0xc0000040)
    assert headers_offset+len(headers) <= pe.header_size
    assert not any(menu_source[headers_offset:headers_offset+len(headers)])
    write(headers_offset, headers)
    write(pe.header+6, struct.pack("<H", pe.n_sections + 2))
    u32(pe.optional+4, exe_code_size + code_size)
    u32(pe.optional+8, data_size + data_raw_size)
    u32(pe.optional+56, align(data_va - pe.base + len(data), pe.section_align))
    result.extend(code.ljust(code_size, b"\0"))
    result.extend(data.ljust(data_raw_size, b"\0"))
    assert_no_relocations(PE(original), rail_spans)

    diag_symbols = {
        "detections": "train_detections", "frames": "train_frames", "generic": "train_generic_detections",
        "childFrames": "train_child_frames", "stream": "train_stream_detections",
        "simpleFrames": "train_simple_frames", "batch": "train_batch_skips",
        "collisions": "train_collision_hits",
    }
    diagnostics = {key+"Rva": addresses[symbol]-pe.base for key, symbol in diag_symbols.items()}
    menu_spans = [(m["offset"], len(bytes.fromhex(m["before"]))) for m in menu_changes]
    with ZipFile(args.map) as map_archive:
        map_title = json.loads(map_archive.read("manifest.json"))["name"]
    manifest = {
        "gameVersion": RELEASE,
        "mapTitle": map_title,
        "mapFile": args.map.name,
        "mapSha256": sha256(args.map.read_bytes()),
        "diagnostics": diagnostics,
        "variants": [
            make_variant("original", original, result, merge_spans(menu_spans + rail_spans)),
            make_variant("menu-selector", menu_source, result, rail_spans),
        ],
    }
    args.output.write_text(json.dumps(manifest, indent=2) + "\n")
    (args.fixtures/"game-railway-test.exe").write_bytes(result)
    (args.fixtures/"symbols.json").write_text(json.dumps(addresses, indent=2))
    print(f"{len(mapping['hooks'])} native trampolines. Both install paths reproduce {sha256(result)} and restore byte-for-byte.")


if __name__ == "__main__":
    main()
