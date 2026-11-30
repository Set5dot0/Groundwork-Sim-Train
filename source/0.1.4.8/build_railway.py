"""Compose the existing menu selector and the railway patch for one game build."""
import argparse
import hashlib
import json
import mmap
from pathlib import Path
import struct
from zipfile import ZipFile

from link_freight import link, strip_models


ORIGINAL_SHA256 = "c16d7b048c2492c731de1aa2f9dfa5c05ec05dbfb58a4da1aab1987f1b050d7c"
SELECTOR_SHA256 = "ed4c446a5f5f693cf8eee1de0b8922fa73d0b1a2a235ea565a9927bbffc7f9d7"
RELEASE = "0.1.4.8"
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


def make_variant(kind, source, output, spans, insert_offset, model_offsets, models):
    changes = []
    end = 0
    for start, size in sorted(set(spans)):
        assert start >= end and start + size <= len(source), (hex(start), size, hex(end))
        old = source[start:start + size]
        new = output[start:start + size]
        if old != new:
            changes.append({"offset": start, "before": old.hex(), "after": new.hex()})
        end = start + size
    payload_end = insert_offset + len(output) - len(source)
    output_view = memoryview(output)
    payload = output_view[insert_offset:payload_end]
    model_parts = [
        {"assetIndex": index, "offsetInPayload": offset - insert_offset}
        for index, offset in enumerate(model_offsets)
    ]
    patch_bytes = strip_models(payload, model_parts, models)
    patched = apply_changes(source, changes)
    patched_view = memoryview(patched)
    assert patched_view[:insert_offset] == output_view[:insert_offset]
    assert patched_view[insert_offset:] == output_view[payload_end:]
    for change in changes:
        start = change["offset"]
        before = bytes.fromhex(change["before"])
        after = bytes.fromhex(change["after"])
        assert patched[start:start + len(after)] == after
        patched[start:start + len(after)] = before
    assert patched == source
    return {
        "kind": kind, "inputSha256": sha256(source), "inputSize": len(source),
        "outputSha256": sha256(output), "outputSize": len(output), "changes": changes,
        "insertOffset": insert_offset, "append": patch_bytes.hex(),
        "modelParts": model_parts,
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


def pe_checksum(data, offset):
    previous = struct.unpack_from("<I", data, offset)[0]
    words = memoryview(data).cast("H")
    total = sum(words) - (previous & 0xffff) - (previous >> 16)
    total = (total & 0xffff) + (total >> 16)
    total = (total & 0xffff) + (total >> 16)
    return (total & 0xffff) + len(data)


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


def map_spec(path):
    with ZipFile(path) as archive:
        title = json.loads(archive.read("manifest.json"))["name"]
    return {"mapTitle": title, "mapFile": path.name, "mapSha256": sha256(path.read_bytes())}


def asset_manifest(directory, explicit, name):
    discovered = directory / name
    return explicit if explicit is not None else discovered if discovered.exists() else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--selector", type=Path, required=True)
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--companion-map", type=Path, required=True)
    parser.add_argument("--asset-directory", type=Path, required=True)
    parser.add_argument("--mountain-assets", type=Path)
    parser.add_argument("--perimeter-assets", type=Path)
    parser.add_argument("--freight-assets", type=Path)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--mapping", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, required=True)
    args = parser.parse_args()
    with args.game.open('rb') as source:
        original = mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ)
    if sha256(original) != ORIGINAL_SHA256:
        raise SystemExit(f"Expected the supported original {RELEASE} game.exe")
    args.fixtures.mkdir(parents=True, exist_ok=True)

    with ZipFile(args.selector) as selector:
        names = [name for name in selector.namelist()
                 if name.endswith(f"/builds/{RELEASE}/menu-patch-data.json")]
        if len(names) != 1:
            raise SystemExit(f"Expected one Menu Map Selector {RELEASE} manifest")
        name = names[0]
        menu = json.loads(selector.read(name))
        menu_append = selector.read(name.removesuffix("menu-patch-data.json") + "menu-payload.bin")
    assert menu["original_sha256"] == ORIGINAL_SHA256 and menu["patched_sha256"] == SELECTOR_SHA256
    assert sha256(menu_append) == menu["payload_sha256"]
    menu_changes = [{"offset": x["offset"], "before": x["original"], "after": x["patched"]} for x in menu["patches"]]
    menu_offset = menu["payload_offset"]
    composed = apply_changes(original, menu_changes)
    composed[menu_offset:menu_offset] = menu_append
    menu_source = composed
    del composed
    assert sha256(menu_source) == SELECTOR_SHA256
    pe = PE(menu_source)
    assert pe.n_sections == 8 and pe.base == 0x140000000 and pe.raw_align == 0x200 and pe.section_align == 0x1000

    mapping = json.loads(args.mapping.read_text())
    code_va = pe.base + pe.image_size
    mountain_manifest = asset_manifest(args.asset_directory, args.mountain_assets, "mountain_asset_roles.json")
    perimeter_manifest = asset_manifest(args.asset_directory, args.perimeter_assets, "perimeter_asset_roles.json")
    freight_manifest = asset_manifest(args.asset_directory, args.freight_assets, "freight_asset_roles.json")
    addresses, sections, assets = link(ROOT, mapping, args.asset_directory, code_va, args.fixtures,
                                       mountain_manifest, perimeter_manifest, freight_manifest)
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
    code, model, data = (sections[name] for name in (".rail", ".railro", ".railrw"))
    model_va = align(code_va + len(code), pe.section_align)
    data_va = align(model_va + len(model), pe.section_align)
    code_size = align(len(code), pe.raw_align)
    model_raw_size = align(len(model), pe.raw_align)
    data_raw_size = align(len(data), pe.raw_align)
    security_directory = pe.optional + 112 + 4 * 8
    raw_code, certificate_size = struct.unpack_from("<II", menu_source, security_directory)
    assert raw_code == max(offset + size for _, _, size, offset in pe.sections.values())
    assert raw_code + certificate_size == len(menu_source)
    assert raw_code == menu_offset + len(menu_append)
    raw_model = raw_code + code_size
    raw_data = raw_model + model_raw_size
    assert raw_code % pe.raw_align == 0
    models = []
    model_offsets = []
    model_view = memoryview(model)
    for index, asset in enumerate(assets):
        data_bytes = (args.asset_directory / asset["assetFile"]).read_bytes()
        begin = addresses[f"quarry_glb{index}_start"] - model_va
        end = addresses[f"quarry_glb{index}_end"] - model_va
        assert 0 <= begin <= end <= len(model) and model_view[begin:end] == data_bytes
        models.append(model_view[begin:end])
        model_offsets.append(raw_model + begin)
    assert data_va == addresses["train_data"]

    headers_offset = pe.table + pe.n_sections * 40
    headers = pe.section(".rail", len(code), code_va, code_size, raw_code, 0x60000020)
    headers += pe.section(".railro", len(model), model_va, model_raw_size, raw_model, 0x40000040)
    headers += pe.section(".railrw", len(data), data_va, data_raw_size, raw_data, 0xc0000040)
    assert headers_offset+len(headers) <= pe.header_size
    assert not any(menu_source[headers_offset:headers_offset+len(headers)])
    write(headers_offset, headers)
    write(pe.header+6, struct.pack("<H", pe.n_sections + 3))
    u32(pe.optional+4, exe_code_size + code_size)
    u32(pe.optional+8, data_size + model_raw_size + data_raw_size)
    u32(pe.optional+56, align(data_va - pe.base + len(data), pe.section_align))
    payload_size = code_size + model_raw_size + data_raw_size
    u32(security_directory, raw_code + payload_size)
    native_image = args.fixtures / 'game-railway-test.exe'
    pending_image = args.fixtures / 'game-railway-test.tmp'
    with pending_image.open('w+b') as destination:
        destination.truncate(len(result) + payload_size)
        expanded = mmap.mmap(destination.fileno(), 0, access=mmap.ACCESS_WRITE)
    view = memoryview(result)
    expanded[:raw_code] = view[:raw_code]
    expanded[raw_code:raw_code + len(code)] = code
    expanded[raw_model:raw_model + len(model)] = model
    expanded[raw_data:raw_data + len(data)] = data
    expanded[raw_code + payload_size:] = view[raw_code:]
    del view
    result = expanded
    checksum_offset = pe.optional + 64
    u32(checksum_offset, pe_checksum(result, checksum_offset))
    assert result[raw_code + payload_size:] == menu_source[raw_code:]
    assert_no_relocations(PE(original), rail_spans)

    diag_symbols = {
        "detections": "train_detections", "frames": "train_frames", "generic": "train_generic_detections",
        "childFrames": "train_child_frames", "stream": "train_stream_detections",
        "simpleFrames": "train_simple_frames", "batch": "train_batch_skips",
        "collisions": "train_collision_hits",
        "assetRedirects": "train_asset_redirects",
        "trackRedirects": "train_track_redirects",
        "modelReads": "train_reader_polls",
        "boardingRequests": "train_boarding_requests",
        "boardings": "train_boarding_count",
        "nativeInputFrames": "train_native_input_frames",
        "cameraFrames": "train_camera_frames",
        "soundTelemetry": "train_sound_telemetry",
    }
    diagnostics = {key+"Rva": addresses[symbol]-pe.base for key, symbol in diag_symbols.items() if symbol in addresses}
    menu_spans = [(m["offset"], len(bytes.fromhex(m["before"]))) for m in menu_changes]
    previous = json.loads(args.previous.read_text())
    previous_hashes = {variant["outputSha256"] for variant in previous["variants"]}
    assert previous["gameVersion"] in (RELEASE, "0.1.4.7") and len(previous_hashes) == 1
    quarry_map = map_spec(args.map)
    original_map = map_spec(args.companion_map)
    assert all(previous[key] == value for key, value in quarry_map.items())
    assert previous['companionMap'] == original_map
    prior = previous.get("previousRailwaySha256", [])
    if previous["gameVersion"] == RELEASE:
        previous_hashes.update([prior] if isinstance(prior, str) else prior)
    else:
        previous_hashes.clear()
    manifest = {
        "gameVersion": RELEASE,
        "previousRailwaySha256": sorted(previous_hashes),
        "assets": assets,
        **quarry_map,
        "companionMap": original_map,
        "diagnostics": diagnostics,
        "variants": [
            make_variant("original", original, result, merge_spans(menu_spans + rail_spans), menu_offset, model_offsets, models),
            make_variant("menu-selector", menu_source, result, rail_spans, raw_code, model_offsets, models),
        ],
    }
    args.output.write_text(json.dumps(manifest, indent=2) + "\n")
    final_hash = sha256(result)
    result.flush()
    result.close()
    pending_image.replace(native_image)
    (args.fixtures/"symbols.json").write_text(json.dumps(addresses, indent=2))
    print(f"{len(mapping['hooks'])} native trampolines. Both install paths reproduce {final_hash} and restore byte-for-byte.")


if __name__ == "__main__":
    main()
