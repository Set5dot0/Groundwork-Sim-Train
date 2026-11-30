"""Exercise the five native profile argument paths against exact PE bytes."""

import ctypes as ct
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import uuid


ROOT = Path(__file__).resolve().parent
BASE = 0x140000000
RUNTIME_VA = 0x14D100000
STOCK_ID = b"map-9a76a3b4-af3c-4f3b-aaa3-0c1105a91093"
RAILWAY_ID = ('map-' + str(uuid.uuid5(uuid.NAMESPACE_URL,
    'setaname:groundwork:main-map-v2-quarry-railway'))).encode()
MOUNTAIN_ID = b'map-0e745cd1-cf28-5c8c-a325-39fe39fa1911'
PERIMETER_ID = b'map-25202eef-3791-5824-8838-af755979fe64'
GRADED_PERIMETER_ID = b'map-9e4b74f0-3b31-5eb5-ad9a-5c017936758c'
LOADING_PERIMETER_ID = b'map-7cde0c7b-fd83-5c39-b647-661e97abc8a8'
STOCK_HASH = 'c16d7b048c2492c731de1aa2f9dfa5c05ec05dbfb58a4da1aab1987f1b050d7c'


def load_sections(image):
    pe = struct.unpack_from('<I', image, 60)[0]
    optional = pe + 24
    count = struct.unpack_from('<H', image, pe + 6)[0]
    table = optional + struct.unpack_from('<H', image, pe + 20)[0]
    memory_size = struct.unpack_from('<I', image, optional + 56)[0]
    assert struct.unpack_from('<Q', image, optional + 24)[0] == BASE
    return memory_size, [struct.unpack_from('<8s4I', image, table + 40 * i) for i in range(count)]


def map_memory(libc, size, address=0):
    libc.mmap.argtypes = [ct.c_void_p, ct.c_size_t, ct.c_int, ct.c_int, ct.c_int, ct.c_long]
    libc.mmap.restype = ct.c_void_p
    flags = 0x22 if not address else 0x100022
    result = libc.mmap(address, size, 7, flags, -1, 0)
    assert result != ct.c_void_p(-1).value
    if address:
        assert result == address
    return result


def assemble_payload(mapping, destination):
    payload = destination / 'payload.o'
    script = destination / 'payload.ld'
    elf = destination / 'payload.elf'
    binary = destination / 'payload.bin'
    assignments = '\n'.join(f'{k} = {v:#x};' for k, v in mapping['symbols'].items())
    script.write_text(assignments + '\n' + f'SECTIONS {{ . = {RUNTIME_VA:#x}; .rail : {{ *(.train_code) }} }}\n')
    subprocess.run(['gcc', '-c', ROOT / 'main_map_identity.S', '-o', payload], check=True)
    subprocess.run(['ld', '-T', script, '--entry=main_map_water_profile', '-o', elf, payload], check=True)
    subprocess.run(['objcopy', '-O', 'binary', '--only-section=.rail', elf, binary], check=True)
    symbols = {}
    for line in subprocess.check_output(['nm', '--defined-only', elf], text=True).splitlines():
        address, _, name = line.split()
        symbols[name] = int(address, 16)
    return binary.read_bytes(), symbols


def jmp(address, destination):
    return b'\xe9' + struct.pack('<i', destination - address - 5)


def mov_rax_immediate(value):
    return b'\x48\xb8' + struct.pack('<Q', value)


def main(binary):
    image = Path(binary).read_bytes()
    assert hashlib.sha256(image).hexdigest() == STOCK_HASH
    mapping = json.loads((ROOT / 'main_map_identity_hooks.json').read_text())
    image_size, segments = load_sections(image)
    libc = ct.CDLL(None)
    map_memory(libc, image_size, BASE)
    map_memory(libc, 4096, RUNTIME_VA)
    bridge = map_memory(libc, 4096)
    for _, _, rva, size, file_offset in segments:
        ct.memmove(BASE + rva, image[file_offset:file_offset + size], size)
    with TemporaryDirectory() as tmp:
        code, symbols = assemble_payload(mapping, Path(tmp))
    ct.memmove(RUNTIME_VA, code, len(code))
    assert ct.string_at(symbols['main_map_railway_id'], len(RAILWAY_ID)) == RAILWAY_ID
    assert ct.string_at(symbols['main_map_mountain_id'], len(MOUNTAIN_ID)) == MOUNTAIN_ID
    assert ct.string_at(symbols['main_map_perimeter_id'], len(PERIMETER_ID)) == PERIMETER_ID
    assert ct.string_at(symbols['main_map_graded_perimeter_id'], len(GRADED_PERIMETER_ID)) == GRADED_PERIMETER_ID
    assert ct.string_at(symbols['main_map_loading_perimeter_id'], len(LOADING_PERIMETER_ID)) == LOADING_PERIMETER_ID
    assert ct.string_at(0x14B28AF4E, len(STOCK_ID)) == STOCK_ID
    assert ct.string_at(0x14A122BF8, len(STOCK_ID)) == STOCK_ID
    memcmp = b'\x48\x89\xcf\x48\x89\xd6\x4c\x89\xc2' + mov_rax_immediate(ct.cast(libc.memcmp, ct.c_void_p).value) + b'\xff\xe0'
    ct.memmove(bridge, memcmp, len(memcmp))
    ct.c_uint64.from_address(0x1497F9310).value = bridge
    test_call = ct.CFUNCTYPE(ct.c_int, ct.c_char_p, ct.c_void_p, ct.c_size_t)
    for index, hook in enumerate(mapping['hooks']):
        site = hook['address']
        original = bytes.fromhex(hook['original'])
        assert len(original) == 5 and ct.string_at(site, 5) == original
        arguments = ct.string_at(site - 13, 13)
        lea = arguments.index(b'\x48\x8d\x15')
        stock_id_va = site - 13 + lea + 7 + struct.unpack_from('<i', arguments, lea + 3)[0]
        assert ct.string_at(stock_id_va, len(STOCK_ID)) == STOCK_ID
        assert site + 5 == mapping['symbols'][hook['symbol'] + '_return']
        # Linux call entry -> Win64 RCX/RDX/R8 -> jump to exact original CALL site.
        # At the site's continuation, restore the original test shim's return stack.
        caller = b'\x49\x89\xd0\x48\x89\xf2\x48\x89\xf9\x48\x83\xec\x28' + mov_rax_immediate(site) + b'\xff\xe0'
        call_va = bridge + 64 * (index + 1)
        ct.memmove(call_va, caller, len(caller))
        ct.memmove(site + 5, b'\x48\x83\xc4\x28\xc3', 5)
        call = test_call(call_va)
        railway_ids = (RAILWAY_ID, MOUNTAIN_ID, PERIMETER_ID, GRADED_PERIMETER_ID, LOADING_PERIMETER_ID)
        unrelated = [b'z' * 40, RAILWAY_ID[:27] + b'x' + RAILWAY_ID[28:]]
        unrelated.extend(value[:-1] + b'0' for value in railway_ids)
        probes = [(STOCK_ID, 40)] + [(value, 40) for value in unrelated]
        probes.extend((value, size) for size in (39, 40) for value in railway_ids)
        prior = [call(value, stock_id_va, size) for value, size in probes]
        assert prior[0] == 0 and all(prior[1:])
        patched = jmp(site, symbols[hook['symbol']])
        ct.memmove(site, patched, len(patched))
        now = [call(value, stock_id_va, size) for value, size in probes]
        count = len(railway_ids)
        assert now[:-count] == prior[:-count] and now[-count:] == [0] * count
        print(f"PASS {hook['symbol']} at {site:#x}: stock and five exact railway map IDs; unrelated map IDs retain native result")


if __name__ == '__main__':
    assert len(sys.argv) == 2, 'Provide the original Groundwork 0.1.4.8 executable path'
    main(sys.argv[1])
