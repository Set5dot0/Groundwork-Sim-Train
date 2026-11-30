"""Execute railway hook sites and pose helper from the patched PE on Linux.

Windows clock memory and the drive phase are fixtures. Native continuation
addresses return to the bridge so test data never enters unrelated systems.
"""
import ctypes as C
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
BUILD = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT
FIXTURES = BUILD / 'fixtures'
BASE = 0x140000000
PAGE = 4096
PHASE = 251250000
MODEL = b'megacity-vehicles-train-01'

image = (FIXTURES / 'game-railway-test.exe').read_bytes()
symbols = json.loads((FIXTURES / 'symbols.json').read_text())
mapping = json.loads((BUILD / 'railway_hooks.json').read_text())
entries = {hook['symbol']: hook['address'] for hook in mapping['hooks']}
pe = struct.unpack_from('<I', image, 0x3c)[0]
size_optional = struct.unpack_from('<H', image, pe + 20)[0]
section_base = pe + 24 + size_optional
sections = {}
for i in range(struct.unpack_from('<H', image, pe + 6)[0]):
    name, virtual, rva, size, offset = struct.unpack_from('<8sIIII', image, section_base + i * 40)
    sections[name.rstrip(b'\0').decode()] = (virtual, BASE + rva, size, offset)

libc = C.CDLL(None, use_errno=True)
libc.mmap.argtypes = [C.c_void_p, C.c_size_t, C.c_int, C.c_int, C.c_int, C.c_long]
libc.mmap.restype = C.c_void_p
libc.munmap.argtypes = [C.c_void_p, C.c_size_t]
libc.munmap.restype = C.c_int


def test(bridge, bias):
    mapped = set()

    def page(address, copy=True):
        pos = address & -PAGE
        if pos in mapped:
            return
        assert libc.mmap(pos, PAGE, 7, 0x100022, -1, 0) == pos, (hex(pos), C.get_errno())
        mapped.add(pos)
        if copy:
            for _, va, raw_size, raw in sections.values():
                delta = pos - bias - va
                if 0 <= delta < raw_size:
                    C.memmove(pos, image[raw + delta:raw + min(raw_size, delta + PAGE)], min(PAGE, raw_size - delta))
                    return
            raise AssertionError(hex(address))

    def patch(address, data):
        pos = address + bias
        for base in range(pos & -PAGE, ((pos + len(data) - 1) & -PAGE) + PAGE, PAGE):
            page(base)
        C.memmove(pos, data, len(data))

    def mock(label, code):
        patch(mapping['symbols'][label], bytes.fromhex(code))

    def call(name, *args):
        return getattr(bridge, 'drive_' + name)(entries['train_' + name] + bias, *args)

    def quiet(name):
        return C.c_uint64.from_address(symbols['train_' + name] + bias).value

    def transform(marker=True):
        return struct.pack('<10f', 0, 0, 0, 1, 3.125, 0.3, 0, *((1.0009765625,) * 3 if marker else (1.0,) * 3)) + bytes(8)

    def assert_pose(buffer, offset=0):
        data = struct.unpack_from('<10f', buffer, offset)
        assert abs(data[4] - expected_x) < 2e-5, data
        assert abs(data[6] - expected_z) < 2e-5, data
        assert abs(data[1] - expected_yaw[0]) < 2e-5 and abs(data[3] - expected_yaw[1]) < 2e-5, data
        assert abs(data[5] - 0.3) < 2e-7 and data[7:10] == (1.0009765625,) * 3, data

    try:
        for name in ('.rail', '.railrw'):
            _, address, size, _ = sections[name]
            for pos in range(address, address + size, PAGE):
                page(pos + bias)
        for path in entries.values():
            page(path + bias)
            page(path + bias + 16)
        page(0x7ffe0000, False)
        struct.pack_into('<III', (C.c_char * 12).from_address(0x7ffe0008), 0, 100_000_000, 0, 0)
        driver = symbols['train_drive_tick']
        original_driver = C.string_at(driver + bias, 6)
        patch(driver, b'\xb8' + struct.pack('<I', PHASE) + b'\xc3')
        samples = C.string_at(symbols['train_samples'] + bias + 100 * 16, 32)
        lo, hi = struct.unpack_from('<4f', samples), struct.unpack_from('<4f', samples, 16)
        expected_x, expected_z, qy, qw = ((a + b) / 2 for a, b in zip(lo, hi))
        magnitude = math.hypot(qy, qw)
        expected_yaw = (qy / magnitude, qw / magnitude)

        mock('train_capture_return', '488B8588060000483B85D00400007501C3CC')
        mock('train_traversal_return', '488B442468C3')
        mock('train_child_return', '0F94C00FB6C0C3')
        mock('train_child_apply', '4939F2750531C0B0C1C3CC')
        mock('train_root_return', 'B861000000C3')
        mock('train_root_apply', '0FB6C00560000000C3')
        mock('train_simple0_return', '89F0C3')
        mock('train_simple0_skip', 'B840000000C3')
        mock('train_simple0_apply', 'B841000000C3')
        mock('train_simple1_return', '4489C0C3')
        mock('train_simple1_skip', 'B842000000C3')
        mock('train_simple1_apply', 'B843000000C3')
        mock('train_simple2_return', '89F8C3')
        mock('train_simple2_apply', 'B845000000C3')
        mock('train_stream_return', '4889D0C3')
        mock('train_batch_return', 'B870000000C3')
        mock('train_batch_miss', 'B871000000C3')
        mock('train_batch_skip', 'B872000000C3')

        train_id = 0x889911
        model = C.create_string_buffer(MODEL)
        wrong_model = C.create_string_buffer(b'megacity-vehicles-train-03')
        authored = C.create_string_buffer(0x180)
        struct.pack_into('<3f', authored, 0x130, 3.125, 0.3, 0.0)
        struct.pack_into('<f', authored, 0x14c, 1.0009765625)
        authored_ptr = C.addressof(authored)
        assert call('traversal', 0x12345678) == 0x12345678
        assert call('capture', authored_ptr, C.addressof(wrong_model), train_id, len(MODEL)) == train_id
        assert quiet('detections') == 0
        assert call('capture', authored_ptr, C.addressof(model), train_id, len(MODEL)) == train_id
        assert quiet('detections') == 1 and quiet('generic_detections') == 1
        assert call('capture', authored_ptr, C.addressof(model), train_id, len(MODEL)) == train_id
        assert quiet('detections') == 1 and quiet('generic_detections') == 2
        traversal_override = call('traversal', 0x12345678)
        assert C.c_uint8.from_address(traversal_override).value == 1
        assert call('batch', authored_ptr, C.addressof(model), len(MODEL)) == 0x72
        assert call('batch', authored_ptr, C.addressof(wrong_model), len(MODEL)) == 0x71
        assert call('batch', authored_ptr, C.addressof(model), 0x12) == 0x70
        assert quiet('batch_skips') == 1

        root = C.create_string_buffer(0x190)
        local = C.create_string_buffer(transform(False))
        opt = C.c_uint8(0x13)
        struct.pack_into('<Q', root, 0x98, C.addressof(opt))
        struct.pack_into('<Q', root, 0x120, C.addressof(local))
        assert call('root', C.addressof(root), train_id) == 0x61
        assert local.raw.startswith(transform(False))
        C.memmove(local, transform(), 48)
        assert call('root', C.addressof(root), train_id) == 0x73
        assert_pose(local)
        assert quiet('frames') == 1

        def table(marked):
            return C.create_string_buffer(transform(False) + transform(marked))

        for i, _, passthrough, forced in ((0, 'simple0', 0x40, 0x41), (1, 'simple1', 0x42, 0x43)):
            name = 'simple' + str(i)
            fixture = table(False)
            assert call(name, C.addressof(fixture) + 48, 0, 88) == passthrough
            assert call(name, C.addressof(fixture) + 48, 1, 88) == 88
            assert fixture.raw.startswith(transform(False) * 2)
            fixture = table(True)
            assert call(name, C.addressof(fixture) + 48, 0, 88) == forced
            assert_pose(fixture, 48)
            assert fixture.raw[:48] == transform(False)
        index = C.c_uint32(0xfffffffe)
        fixture = table(False)
        assert call('simple2', C.addressof(fixture), C.addressof(index)) == 1
        assert fixture.raw.startswith(transform(False) * 2)
        fixture = table(True)
        assert call('simple2', C.addressof(fixture), C.addressof(index)) == 0x45
        assert_pose(fixture, 48)
        assert fixture.raw[:48] == transform(False)
        assert quiet('simple_frames') == 3

        fixture = table(False)
        for check in (0, 1):
            assert call('child', C.addressof(fixture), 1, train_id, check) == (not check)
        assert fixture.raw.startswith(transform(False) * 2)
        fixture = table(True)
        assert call('child', C.addressof(fixture), 1, train_id, 0) == 0xc1
        assert_pose(fixture, 48)
        assert fixture.raw[:48] == transform(False)
        assert quiet('child_frames') == 1

        stream = C.create_string_buffer(0x100)
        struct.pack_into('<I', stream, 0x80 - 0x70, 11)
        struct.pack_into('<f', stream, 0x80 - 0x44, 0.3)
        ptr = C.addressof(stream) + 0x80
        assert call('stream', ptr, 19, 0xcafe) == 0xcafe
        assert quiet('stream_detections') == 0
        struct.pack_into('<3f', stream, 0x80 - 0x3c, *([1.0009765625] * 3))
        assert call('stream', ptr, 19, 0xcafe) == 0xcafe
        assert quiet('stream_detections') == 1 and quiet('detections') == 2
        assert quiet('frames') == 5 and quiet('last_active') == 100_000_000

        # Execute the real Win64 drive callback by providing the only four
        # Windows import responses it needs. Keyboard and focus are mutable.
        patch(driver, original_driver)
        win_api = 0x7ffe0180
        for index, (name, machine_code) in enumerate((
            ('rail_foreground', 'B801000000C3'),
            ('rail_window_pid', 'C7027B000000B801000000C3'),
            ('rail_own_pid', 'B87B000000C3'),
            ('rail_async_key', '83F957B800000000BA008000000F44C2C3'),
        )):
            callback = win_api + 0x20 * index
            data = bytes.fromhex(machine_code)
            C.memmove(callback, data, len(data))
            patch(mapping['symbols'][name], struct.pack('<Q', callback))

        phase = C.c_uint32.from_address(symbols['train_published_phase'] + bias)
        has_rider = C.c_uint32.from_address(symbols['train_has_rider'] + bias)
        clock = C.c_uint32.from_address(0x7ffe0008)
        fixture = table(True)
        assert call('simple2', C.addressof(fixture), C.addressof(C.c_uint32(0xfffffffe))) == 0x45
        assert phase.value == 100_000_000
        clock.value += 1_000_000
        assert call('simple1', C.addressof(fixture) + 48, 0, 88) == 0x43
        assert phase.value == 100_000_000  # W while on foot
        has_rider.value = 1
        clock.value += 1_000_000
        if 'train_rider_last_active' in symbols:
            C.c_uint64.from_address(symbols['train_rider_last_active'] + bias).value = clock.value
        assert call('simple0', C.addressof(fixture) + 48, 0, 88) == 0x41
        assert phase.value > 100_000_000  # W while riding
        moving = phase.value
        clock.value += 1_000_000
        C.c_uint8.from_address(win_api + 1).value = 0  # no foreground window
        assert call('simple1', C.addressof(fixture) + 48, 0, 88) == 0x43
        assert phase.value == moving
        mock('train_collision_begin_return', '4C89F0C3')
        mock('train_collision_end_return', 'C3')
        native_sim = C.create_string_buffer(0x5390)
        extra = C.create_string_buffer(0x630)
        struct.pack_into('<Q', extra, 0x620, 0x538074608)
        struct.pack_into('<3f', native_sim, 0x608, 3.125, 64, -4)
        struct.pack_into('<B', native_sim, 0x624, 1)
        struct.pack_into('<f', native_sim, 0x5380, 1.125)
        phase.value = 100_000_000
        assert call('collision_begin', C.addressof(native_sim), C.addressof(extra)) == 0x538074608
        struct.pack_into('<f', native_sim, 0x610, 0.0)
        assert call('collision_end', C.addressof(native_sim)) == 1.125
        px, py, pz = struct.unpack_from('<3f', native_sim, 0x608)
        assert px == 3.125 and py == 64 and -1.83 < pz < -1.8
        assert quiet('collision_hits') == 1
        print('PASS', hex(bias), 'eleven native PE trampolines, pose interpolation, mounted controls, focus loss, and walking collision')
    finally:
        for pos in mapped:
            assert libc.munmap(pos, PAGE) == 0


with tempfile.TemporaryDirectory() as folder:
    so = Path(folder) / 'bridge.so'
    subprocess.run(['gcc', '-shared', '-fPIC', str(ROOT / 'bridge.S'), '-o', str(so)], check=True)
    bridge = C.CDLL(str(so))
    for name, argc in [('root', 3), ('simple0', 4), ('simple1', 4), ('simple2', 3), ('child', 5), ('traversal', 2), ('capture', 5), ('batch', 4), ('stream', 4), ('collision_begin', 3), ('collision_end', 2)]:
        fun = getattr(bridge, 'drive_' + name)
        fun.argtypes = [C.c_uint64] * argc
        fun.restype = C.c_float if name == 'collision_end' else C.c_uint64
    for bias in (0, 0x20000000):
        test(bridge, bias)
