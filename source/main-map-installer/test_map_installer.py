"""Test the native map writer against the supplied stock file without exporting it.

Optional Wine mode verifies the same native Windows x64 helper using paths with spaces.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zipfile

from build_map_delta import VARIANTS

STOCK_MAP = "main-map.groundwork-simulator-map"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_delta(stock, variant):
    source = stock.read_bytes()
    with zipfile.ZipFile(stock) as archive:
        original_project = archive.read("project.json")
        identity = variant.identity
        changes = []
        for key, value in identity.items():
            original = json.loads(original_project)[key]
            key_token = f'"{key}":'.encode()
            before = key_token + json.dumps(original).encode()
            after = key_token + json.dumps(value).encode()
            offset = original_project.index(before)
            changes.append((offset, len(before), after))
        changes.sort()
        patched = bytearray(original_project)
        for offset, length, after in reversed(changes):
            patched[offset:offset+length] = after
        digest = hashlib.sha256()
        for name in archive.namelist():
            if name != "manifest.json":
                digest.update(patched if name == "project.json" else archive.read(name))
        manifest = json.loads(archive.read("manifest.json"))
        manifest.update(identity, contentHash=digest.hexdigest())
    return {
        "source_archive_sha256": sha(source),
        "project_member": "project.json",
        "project_sha256": sha(original_project),
        "replacements": [
            {"offset": offset, "remove": length, "utf8_base64": base64.b64encode(after).decode()}
            for offset, length, after in changes
        ],
        "manifest_utf8_base64": base64.b64encode(json.dumps(manifest).encode()).decode(),
        "destination_file": variant.destination,
        "result_content_sha256": digest.hexdigest(),
    }


def read_modified(path, stock, delta):
    height_edits = {edit['member']: edit for edit in delta.get('terrain_replacements', [])}
    with zipfile.ZipFile(path) as result, zipfile.ZipFile(stock) as source:
        assert result.testzip() is None
        assert result.namelist() == source.namelist()
        digest = hashlib.sha256()
        for name in result.namelist():
            if name != "manifest.json":
                digest.update(result.read(name))
            if name in height_edits:
                edit = height_edits[name]
                original, changed = source.read(name), result.read(name)
                assert len(original) == len(changed) == edit['byte_length']
                assert sha(original) == edit['source_sha256']
                assert sha(changed) == edit['result_sha256']
            elif name not in ("manifest.json", "project.json"):
                assert result.read(name) == source.read(name), name
                compressed_result = compressed_member(path, result.getinfo(name))
                compressed_source = compressed_member(stock, source.getinfo(name))
                assert compressed_result == compressed_source, name
        assert json.loads(result.read("manifest.json"))["contentHash"] == digest.hexdigest()
        return path.read_bytes()


def compressed_member(path, info):
    with path.open("rb") as handle:
        handle.seek(info.header_offset)
        signature, filename_size, extra_size = struct.unpack("<4s22xHH", handle.read(30))
        assert signature == b"PK\x03\x04", info.filename
        handle.seek(filename_size + extra_size, 1)
        return handle.read(info.compress_size)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stock", type=Path)
    parser.add_argument("installer", type=Path)
    parser.add_argument("--wine", type=Path)
    parser.add_argument("--delta", type=Path, help="Test a built delta instead of the identity-only fixture")
    parser.add_argument("--route", choices=VARIANTS, default='perimeter')
    parser.add_argument("--alongside", type=Path, action='append', default=[],
                        help="Verify an older route installs and reopens independently, repeat for both")
    args = parser.parse_args()
    if args.route == 'graded' and args.delta is None:
        parser.error('Supply --delta for the graded route')
    delta = json.loads(args.delta.read_text()) if args.delta else make_delta(args.stock, VARIANTS[args.route])

    with tempfile.TemporaryDirectory(prefix="rail install ") as folder:
        root = Path(folder)
        maps = root / "Groundwork Simulator with spaces" / "assets" / "maps"
        maps.mkdir(parents=True)
        stock = maps / STOCK_MAP
        destination = maps / delta["destination_file"]
        patch = root / "Main Railway Map delta.json"
        shutil.copyfile(args.stock, stock)

        def windows_path(path):
            return "Z:" + str(path.resolve()).replace("/", "\\")

        def run(expected_ok):
            if args.wine:
                command = [str(args.wine), windows_path(args.installer),
                           "-assets-maps", windows_path(maps), "-delta", windows_path(patch)]
            else:
                command = [str(args.installer.resolve()),
                           "-assets-maps", str(maps), "-delta", str(patch)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=90)
            assert (result.returncode == 0) == expected_ok, (command, result.stdout, result.stderr)
            return result.stdout + result.stderr

        patch.write_text(json.dumps(delta))
        assert "Installed at" in run(True)
        rebuilt = read_modified(destination, stock, delta)
        other_archives = {}
        for other_path in args.alongside:
            other = json.loads(other_path.read_text())
            second = maps / other["destination_file"]
            assert destination != second and second not in other_archives
            patch.write_text(json.dumps(other))
            assert "Installed at" in run(True)
            other_archives[second] = read_modified(second, stock, other)
            assert "Already installed" in run(True)
        for archive, original_bytes in other_archives.items():
            assert archive.read_bytes() == original_bytes
            archive.unlink()
        assert destination.read_bytes() == rebuilt
        patch.write_text(json.dumps(delta))
        assert sha(stock.read_bytes()) == delta["source_archive_sha256"]
        assert "Already installed" in run(True)
        assert destination.read_bytes() == rebuilt
        destination.write_bytes(b"someone else's file")
        assert "already occupies" in run(False)
        assert destination.read_bytes() == b"someone else's file"
        destination.unlink()
        wrong_delta = json.loads(json.dumps(delta))
        wrong_delta["replacements"][1]["offset"] = wrong_delta["replacements"][0]["offset"]
        patch.write_text(json.dumps(wrong_delta))
        assert "overlapping or out-of-bounds" in run(False)
        assert not destination.exists()
        if delta.get('terrain_replacements'):
            wrong_delta = json.loads(json.dumps(delta))
            wrong_delta['terrain_replacements'][0]['spans'][0]['offset'] += 1
            patch.write_text(json.dumps(wrong_delta))
            assert 'overlapping or out-of-bounds terrain edits' in run(False)
            assert not destination.exists()
            wrong_delta = json.loads(json.dumps(delta))
            wrong_delta['terrain_replacements'][0]['result_sha256'] = '0' * 64
            patch.write_text(json.dumps(wrong_delta))
            assert 'edited terrain does not match the expected height hash' in run(False)
            assert not destination.exists()
        patch.write_text(json.dumps(delta))
        stock.write_bytes(b"mismatched map")
        assert "does not match this route survey" in run(False)
        assert not destination.exists()
        assert list(maps.iterdir()) == [stock]

    print("PASS: stock checksum, exact untouched ZIP member data, ordering, terrain and content hashes, reuse and conflict handling")


if __name__ == "__main__":
    main()
