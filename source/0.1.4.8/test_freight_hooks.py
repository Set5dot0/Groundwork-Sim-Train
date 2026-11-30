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
FIXTURES = Path(sys.argv[2]) if len(sys.argv) > 2 else BUILD / 'fixtures'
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

    def marker_scale(variant):
        return struct.unpack('<f', struct.pack('<I', 0x3f804000 + variant * 0x1000))[0]

    def transform(marker=True, variant=0):
        scale = marker_scale(variant) if marker else 1.0
        return struct.pack('<10f', 0, 0, 0, 1, 3.125, 0.3, 0, scale, scale, scale) + bytes(8)

    def assert_pose(buffer, offset=0):
        data = struct.unpack_from('<10f', buffer, offset)
        assert abs(data[4] - expected_x) < 2e-5, data
        assert abs(data[6] - expected_z) < 2e-5, data
        assert abs(data[1] - expected_yaw[0]) < 2e-5 and abs(data[3] - expected_yaw[1]) < 2e-5, data
        assert abs(data[5] - 0.3) < 2e-7 and data[7:10] == (1.001953125,) * 3, data

    try:
        for name in ('.rail', '.railrw'):
            _, address, size, _ = sections[name]
            for pos in range(address, address + size, PAGE):
                page(pos + bias)
        page(symbols['train_marker_mask'] + bias)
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
        mock('train_stream_return', '4181F87856341275044889D0C3CC')
        mock('train_batch_return', 'B870000000C3')
        mock('train_batch_miss', 'B871000000C3')
        mock('train_batch_skip', 'B872000000C3')

        train_id = 0x889911
        model = C.create_string_buffer(MODEL)
        wrong_model = C.create_string_buffer(b'megacity-vehicles-train-03')
        authored = C.create_string_buffer(0x180)
        struct.pack_into('<3f', authored, 0x130, 3.125, 0.3, 0.0)
        struct.pack_into('<f', authored, 0x14c, 1.001953125)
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
        struct.pack_into('<3f', stream, 0x80 - 0x3c, *([1.001953125] * 3))
        assert call('stream', ptr, 19, 0xcafe) == 0xcafe
        assert quiet('stream_detections') == 1 and quiet('detections') == 2
        assert quiet('frames') == 5 and quiet('last_active') == 100_000_000

        # Every freight car follows the same phase on its own sample table.
        phase = C.c_uint32.from_address(symbols['train_published_phase'] + bias)
        phase.value = PHASE
        for variant in range(1, 5):
            scale = marker_scale(variant)
            struct.pack_into('<f', authored, 0x14c, scale)
            assert call('capture', authored_ptr, C.addressof(model), 1234 + variant, len(MODEL)) == 1234 + variant
            assert quiet('detections') == 2
            assert call('batch', authored_ptr, C.addressof(model), len(MODEL)) == 0x72
            fixture = C.create_string_buffer(transform(False) + transform(variant=variant))
            assert call('simple0', C.addressof(fixture) + 48, 0, 88) == 0x41
            rows = C.string_at(symbols['train_samples'] + bias + (variant * 129 + 100) * 16, 32)
            a, b = struct.unpack_from('<4f', rows), struct.unpack_from('<4f', rows, 16)
            px, pz, qy, qw = ((x + y) * .5 for x, y in zip(a, b))
            magnitude = math.hypot(qy, qw)
            actual = struct.unpack_from('<10f', fixture, 48)
            assert math.isclose(actual[4], px, abs_tol=2e-5) and math.isclose(actual[6], pz, abs_tol=2e-5)
            assert math.isclose(actual[1], qy / magnitude, abs_tol=2e-5) and math.isclose(actual[3], qw / magnitude, abs_tol=2e-5)
            assert actual[7:10] == (scale,) * 3 and fixture.raw[:48] == transform(False)
        assert quiet('frames') == 9 and quiet('batch_skips') == 5
        assert quiet('last_active') == 100_000_000
        # The sixth asset takes the scene path, but no movement, capture or
        # stream hook treats its marker as a locomotive or trailing car.
        struct.pack_into('<f', authored, 0x14c, marker_scale(5))
        assert call('batch', authored_ptr, C.addressof(model), len(MODEL)) == 0x72
        assert call('batch', authored_ptr, C.addressof(wrong_model), len(MODEL)) == 0x71
        assert call('capture', authored_ptr, C.addressof(model), 6000, len(MODEL)) == 6000
        assert quiet('detections') == 2 and quiet('batch_skips') == 6
        struct.pack_into('<3f', stream, 0x80 - 0x3c, *([marker_scale(5)] * 3))
        assert call('stream', ptr, 19, 0xcafe) == 0xcafe
        assert quiet('stream_detections') == 1
        for variant in (5, 6, 7, 13, 14, 20, 27, 37, 63, 64, 127):
            fixture = C.create_string_buffer(transform(False) + transform(variant=variant))
            assert call('simple0', C.addressof(fixture) + 48, 0, 88) == 0x40
            assert fixture.raw[48:96] == transform(variant=variant)
        for variant in (6, 7):
            struct.pack_into('<f', authored, 0x14c, marker_scale(variant))
            assert call('batch', authored_ptr, C.addressof(model), len(MODEL)) == 0x72
        struct.pack_into('<f', authored, 0x14c, marker_scale(128))
        assert call('batch', authored_ptr, C.addressof(model), len(MODEL)) == 0x71
        assert quiet('frames') == 9 and quiet('batch_skips') == 8
        registry = int.from_bytes(C.string_at(symbols['train_marker_mask'] + bias, 16), 'little')
        for variant in range(13, 128):
            struct.pack_into('<f', authored, 0x14c, marker_scale(variant))
            expected_batch = 0x72 if registry & (1 << variant) else 0x71
            assert call('batch', authored_ptr, C.addressof(model), len(MODEL)) == expected_batch

        # Execute the real Win64 drive callback by providing the
        # keyboard, process focus, and high-resolution clock responses it needs. Keyboard and focus are mutable.
        patch(driver, original_driver)
        win_api = 0x7ffe0180
        for index, (name, machine_code) in enumerate((
            ('rail_foreground', 'B801000000C3'),
            ('rail_window_pid', 'C7027B000000B801000000C3'),
            ('rail_own_pid', 'B87B000000C3'),
            ('rail_async_key', '83F957B800000000BA008000000F44C2C3'),
            ('rail_counter', '488B04250800FE7F488901B801000000C3'),
            ('rail_frequency', '48C70180969800B801000000C3'),
        )):
            callback = win_api + 0x20 * index
            data = bytes.fromhex(machine_code)
            C.memmove(callback, data, len(data))
            patch(mapping['symbols'][name], struct.pack('<Q', callback))

        phase.value = 100_000_000
        has_rider = C.c_uint32.from_address(symbols['train_has_rider'] + bias)
        clock = C.c_uint32.from_address(0x7ffe0008)
        fixture = table(True)
        assert call('simple2', C.addressof(fixture), C.addressof(C.c_uint32(0xfffffffe))) == 0x45
        assert phase.value == 100_000_000
        clock.value += 1_000_000
        assert call('simple1', C.addressof(fixture) + 48, 0, 88) == 0x43
        assert phase.value == 100_000_000  # W while on foot
        # A physical key held outside the game's resolved driving action
        # cannot drive the train while the player is walking.
        clock.value += 1_000_000
        assert call('simple0', C.addressof(fixture) + 48, 0, 88) == 0x41
        assert phase.value == 100_000_000
        mock('train_collision_begin_return', '4C89F0C3')
        mock('train_collision_end_return', 'C3')
        native_sim = C.create_string_buffer(0x64c0)
        extra = C.create_string_buffer(0x1200)
        held_node, pressed_node, axis_node = [C.create_string_buffer(0x100) for _ in range(3)]
        frame_tick = 0

        def input_frame(held=(), pressed=(), axes=None):
            nonlocal frame_tick
            frame_tick += 1
            axes = axes or {}
            struct.pack_into('<Q', extra, 0x1078, frame_tick)
            for offset, node, keys in ((0x1080, held_node, held), (0x1098, pressed_node, pressed)):
                struct.pack_into('<QQQ', extra, offset, C.addressof(node), 0, len(keys))
                struct.pack_into('<H', node, 0x0a, len(keys))
                for index, key in enumerate(sorted(keys)):
                    struct.pack_into('<B', node, 0x0c + index, key)
            struct.pack_into('<QQQ', extra, 0x10c8, C.addressof(axis_node), 0, len(axes))
            struct.pack_into('<H', axis_node, 0x36, len(axes))
            for index, (key, value) in enumerate(sorted(axes.items())):
                struct.pack_into('<B', axis_node, 0x38 + index, key)
                struct.pack_into('<f', axis_node, 0x08 + 4 * index, value)

        mock('train_input_context_return', 'C3')
        producer_locals = C.create_string_buffer(0x2700)

        def input_context(owner, mounted):
            producer_locals[0x26df] = 0
            producer_locals[0x26e0] = 23
            producer_locals[0x26e5] = 1
            call('input_context', owner, C.addressof(producer_locals), 1)
            actual = tuple(producer_locals.raw[i] for i in (0x26df, 0x26e0, 0x26e5))
            assert actual == ((0, 11, 0) if mounted else (1, 23, 1)), actual

        input_context(C.addressof(native_sim), False)
        input_frame()
        struct.pack_into('<3f', native_sim, 0xff0, 4.5, 64, -4)
        struct.pack_into('<B', native_sim, 0x100c, 1)
        struct.pack_into('<f', native_sim, 0x64b0, 1.125)
        phase.value = 100_000_000
        assert call('collision_begin', C.addressof(native_sim), C.addressof(extra)) == C.addressof(pressed_node)
        struct.pack_into('<f', native_sim, 0xff8, 0.0)
        assert call('collision_end', C.addressof(native_sim)) == 1.125
        px, py, pz = struct.unpack_from('<3f', native_sim, 0xff0)
        assert px == 4.5 and py == 64 and -1.71 < pz < -1.70
        assert quiet('collision_hits') == 1

        # Cross each car's side at the route ends and on the curve. Compare
        # contact to the scaled GLB width plus the walking radius and skin.
        widths = (1.3355, 1.1415, 1.386, 1.1765, 1.256)
        for sample in (0, 40, 110, 128):
            phase.value = sample * 2_500_000
            for car, half_width in enumerate(widths):
                address = symbols['train_samples'] + bias + (car * 129 + sample) * 16
                x, z, qy, qw = struct.unpack('<4f', C.string_at(address, 16))
                norm = qy * qy + qw * qw
                side_x = (qw * qw - qy * qy) / norm
                side_z = -2 * qy * qw / norm
                for sign in (-1, 1):
                    struct.pack_into('<3f', native_sim, 0xff0,
                                     x + sign * 4 * side_x, 64, z + sign * 4 * side_z)
                    before = quiet('collision_hits')
                    call('collision_begin', C.addressof(native_sim), C.addressof(extra))
                    struct.pack_into('<3f', native_sim, 0xff0, x, 64, z)
                    call('collision_end', C.addressof(native_sim))
                    px, py, pz = struct.unpack_from('<3f', native_sim, 0xff0)
                    distance = (px - x) * side_x + (pz - z) * side_z
                    clearance = ((1.1925 + .220 + .008) * marker_scale(car) if car == 4 else
                                 half_width * marker_scale(car) + 0.365)
                    assert math.isclose(distance, sign * clearance, abs_tol=5e-5), (car, sample, distance)
                    assert py == 64 and quiet('collision_hits') == before + 1
        phase.value = 100_000_000

        # Drive the resolved enter/exit action through the installed walking hooks and the
        # real ride and focus helpers, starting from the freight map spawn.
        C.c_uint8.from_address(win_api + 1).value = 1
        struct.pack_into('<3f', native_sim, 0xff0, .95, 64, -2.8)
        struct.pack_into('<B', native_sim, 0x100e, 1)
        simulation = C.addressof(native_sim)
        extra_ptr = C.addressof(extra)
        assert call('collision_begin', simulation, extra_ptr) == C.addressof(pressed_node)
        assert call('collision_end', simulation) == 1.125
        input_frame(held=(75,), pressed=(75,))
        assert call('collision_begin', simulation, extra_ptr) == C.addressof(pressed_node)
        assert call('collision_end', simulation) == 1.125
        px, py, pz = struct.unpack_from('<3f', native_sim, 0xff0)
        assert .98 < px < 1.0 and 65.9 < py < 65.92 and -.66 < pz < -.64
        assert struct.unpack_from('<B', native_sim, 0x100d)[0] == 1
        assert quiet('boarding_requests') == 1 and quiet('boarding_count') == 1
        input_context(simulation, True)
        input_context(simulation + 16, False)
        assert native_sim.raw[0x100c] == 1
        clock.value += 100_000
        input_frame(axes={15: 0.5})
        call('collision_begin', simulation, extra_ptr)
        call('collision_end', simulation)
        call('simple1', C.addressof(fixture) + 48, 0, 88)
        assert phase.value > 100_000_000
        # Publish a neutral rendered pose at the station before testing exit.
        phase.value = 100_000_000
        clock.value += 100_000
        input_frame(held=(75,), pressed=(75,))
        call('collision_begin', simulation, extra_ptr)
        call('collision_end', simulation)
        _, py, pz = struct.unpack_from('<3f', native_sim, 0xff0)
        assert py == 64 and -2.1 < pz < -2.08
        assert has_rider.value == 0 and struct.unpack_from('<B', native_sim, 0x100d)[0] == 0
        input_context(simulation, False)
        print('PASS', hex(bias), 'five-car transforms and walking collision at both ends and on the curve, native input, and cab entry and exit')
        def actual_pose(variant):
            item = C.create_string_buffer(transform(False) + transform(variant=variant))
            assert call('simple0', C.addressof(item) + 48, 0, 88) == 0x41
            return struct.unpack_from('<10f', item, 48)

        # Distinct map markers must never share a pose table. Present a
        # trailing car before its locomotive, as can happen during loading.
        state = symbols['train_drive_state'] + bias
        get_pose = C.CFUNCTYPE(None, C.c_uint32, C.c_uint32, C.c_void_p)(
            symbols['train_get_car_pose'] + bias)
        for route_id, (name, tag, marker, units) in enumerate((
                ('loop', 0x80000000, 8, 1000000), ('mountain', 0xc0000000, 15, 100000),
                ('perimeter', 0x40000000, 32, 100000)), 1):
            previous_phase = phase.value
            early = actual_pose(marker + 1)
            assert early[4:7] == (3.125, C.c_float(.3).value, 0.0)
            assert phase.value == previous_phase
            loop_id = 0x8899aa + route_id
            struct.pack_into('<3f', authored, 0x130, 740.0, 36.0, -140.0)
            struct.pack_into('<f', authored, 0x14c, marker_scale(marker))
            assert call('capture', authored_ptr, C.addressof(model), loop_id, len(MODEL)) == loop_id
            C.c_ubyte.from_address(win_api + 3*0x20 + 2).value = 0x57
            actual_pose(marker)
            start = C.c_uint32.from_address(symbols[f'train_{name}_start'] + bias).value
            length = C.c_uint32.from_address(symbols[f'train_{name}_length'] + bias).value
            count = C.c_uint32.from_address(symbols[f'train_{name}_sample_count'] + bias).value
            loop_samples = symbols[f'train_{name}_samples'] + bias
            assert phase.value == tag | start
            assert C.c_uint8.from_address(state + 29).value == route_id
            assert C.c_uint32.from_address(symbols['train_route_requested'] + bias).value == route_id

            index, remainder = divmod(start * count, length)
            for car in range(5):
                visible = actual_pose(marker + car)
                rows = C.string_at(loop_samples + (car * (count+1) + index) * 32, 64)
                lo, hi = struct.unpack('<8f', rows[:32]), struct.unpack('<8f', rows[32:])
                position = tuple(a + (b-a) * remainder / length for a, b in zip(lo[:3], hi[:3]))
                assert max(abs(a-b) for a, b in zip(visible[4:7], position)) < 1e-4
                assert abs(sum(a*b for a,b in zip(visible[:4], lo[3:7]))) > .9999
                assert visible[7:10] == (marker_scale(marker + car),) * 3

            # The mock foreground API presses only the supplied key.
            tenth = units // 10
            for virtual_key, starting_phase, speed in ((0x68, length-tenth, 6), (0x62, tenth, -4)):
                C.c_ubyte.from_address(win_api + 3*0x20 + 2).value = virtual_key
                C.c_double.from_address(state).value = starting_phase
                C.c_float.from_address(state + 8).value = speed
                clock.value += 1_000_000
                pose = actual_pose(marker)
                assert phase.value & 0xc0000000 == tag
                wrapped = phase.value & 0x3fffffff
                assert wrapped < 6*tenth if speed > 0 else wrapped > length-5*tenth
                assert C.c_float.from_address(state + 8).value == speed
                initial = struct.unpack('<8f', C.string_at(loop_samples, 32))
                assert math.dist(pose[4:7], initial[:3]) < .65

            # Each car's walking collision uses its own absolute rail Y.
            for car_index in range(5):
                car = (C.c_float * 5)()
                get_pose(phase.value, car_index, C.addressof(car))
                x, y, z, fx, fz = car
                input_frame()
                for offset_y, expect_hit in ((-.25, True), (-3, False), (6, False)):
                    struct.pack_into('<3f', native_sim, 0xff0, x + 4*fz, y + offset_y, z - 4*fx)
                    before = quiet('collision_hits')
                    call('collision_begin', simulation, extra_ptr)
                    struct.pack_into('<3f', native_sim, 0xff0, x, y + offset_y, z)
                    call('collision_end', simulation)
                    assert quiet('collision_hits') == before + int(expect_hit), (name, car_index, offset_y)
                    px, py, pz = struct.unpack_from('<3f', native_sim, 0xff0)
                    if expect_hit:
                        assert math.hypot(px - x, pz - z) > .5
                    else:
                        assert px == x and pz == z
                    assert math.isclose(py, y + offset_y, abs_tol=1e-5), (name, car_index, py, y + offset_y)
            print('PASS', hex(bias), name, 'all five graded transforms and collisions, forward/reverse seam')

        # A perimeter lap lasts long enough to cross the 32-bit low word
        # of the native clock. Keep the Windows-style duplicated high word.
        full_clock = C.c_uint64.from_address(0x7ffe0008)
        upper_clock = C.c_uint32.from_address(0x7ffe0010)
        for key, speed in ((0x68, 6), (0x62, -4)):
            previous = length // 3
            C.c_double.from_address(state).value = previous
            C.c_float.from_address(state + 8).value = speed
            C.c_ubyte.from_address(win_api + 3*0x20 + 2).value = key
            travelled = crossings = 0
            expected_step = abs(speed) * units // 10
            for tick in range(length // expected_step + 2):
                full_clock.value += 1_000_000
                upper_clock.value = full_clock.value >> 32
                actual_pose(marker)
                assert phase.value & 0xc0000000 == tag
                next_phase = phase.value & 0x3fffffff
                progress = (next_phase - previous) * (1 if speed > 0 else -1)
                crossings += progress < 0
                travelled += progress % length
                assert abs(progress % length - expected_step) <= 1
                previous = next_phase
                if travelled >= length:
                    break
            assert crossings == 1 and travelled >= length
        print('PASS', hex(bias), 'complete perimeter laps in both directions through native clock rollover')

        # Freight actors share the perimeter geometry, with separate authored
        # body and articulated prop markers. Drive them through the actual
        # renderer lane as well as the shared sound packet producer.
        item = C.create_string_buffer(transform(False) + transform(variant=85))
        assert call('simple0', C.addressof(item) + 48, 0, 88) == 0x40
        assert item.raw[48:96] == transform(variant=85)
        struct.pack_into('<f', authored, 0x14c, marker_scale(80))
        assert call('capture', authored_ptr, C.addressof(model), 0x9988aa, len(MODEL)) == 0x9988aa
        actual_pose(80)
        assert C.c_uint32.from_address(symbols['train_freight_requested'] + bias).value == 1
        assert phase.value == tag | start
        before_body = [actual_pose(marker) for marker in range(80, 85)]
        before_parts = [actual_pose(marker) for marker in range(85, 102)]
        axle_car = (0,0,0,0,0,0,0,0,0,1,1,2,2,3,3,4,4)
        for owner, part in zip(axle_car, before_parts, strict=True):
            assert .1 < math.dist(part[4:7], before_body[owner][4:7]) < 5

        C.c_float.from_address(state + 8).value = 6
        C.c_ubyte.from_address(win_api + 3*0x20 + 2).value = 0x68
        full_clock.value += 1_000_000
        upper_clock.value = full_clock.value >> 32
        body = actual_pose(80)
        after_parts = [actual_pose(marker) for marker in range(85, 102)]
        for before, after in zip(before_parts, after_parts, strict=True):
            assert tuple(before[:7]) != tuple(after[:7])
            assert abs(sum(value * value for value in after[:4]) - 1) < 1e-5
        axle_dot = abs(sum(a * b for a, b in zip(body[:4], after_parts[0][:4])))
        assert math.isclose(axle_dot, math.cos(math.pi * .6 / 4.667351), abs_tol=1e-4)

        puff = C.create_string_buffer(transform(False) + transform(variant=114))
        assert call('simple0', C.addressof(puff) + 48, 0, 88) == 0x41
        steam = struct.unpack_from('<10f', puff, 48)
        assert steam[9] == marker_scale(114) and .1 < steam[7] < .3
        view = (C.c_float * 16)(1,0,0,0,0,1,0,0,0,0,1,0,*body[4:7],0)
        sound_camera = C.CFUNCTYPE(None, C.c_void_p, C.c_float, C.c_int)(symbols['train_sound_camera'] + bias)
        sound_camera(C.addressof(view), body[5], 1)
        packet = C.string_at(symbols['train_sound_telemetry'] + bias, 72)
        assert struct.unpack_from('<II', packet, 8) == (2, 1 | 2 | 4 | 16 | 32)
        assert struct.unpack_from('<II', packet, 64) == (1, 0)
        assert math.dist(struct.unpack_from('<3f', packet, 32), steam[4:7]) < 1e-4
        full_clock.value += 3_800_000
        upper_clock.value = full_clock.value >> 32
        assert call('simple0', C.addressof(puff) + 48, 0, 88) == 0x41
        ageing = struct.unpack_from('<10f', puff, 48)
        assert ageing[5] > steam[5] + .75 and ageing[7] > steam[7]
        assert ageing[9] == marker_scale(114)
        C.c_ubyte.from_address(win_api + 3*0x20 + 2).value = 0x57
        actual_pose(32)
        assert C.c_uint32.from_address(symbols['train_freight_requested'] + bias).value == 0
        assert phase.value == tag | start
        print('PASS', hex(bias), 'five stock-size freight bodies, 17 animated parts, persistent steam markers and shared emitted-chuff telemetry')

        # Exercise the real walking detours and input accessor using the
        # exact caboose's graded, curved pose, including its original scale.
        loop_pose=C.CFUNCTYPE(None, C.c_uint32, C.c_uint, C.c_void_p)(symbols['train_loop_pose'] + bias)
        published_clock = C.c_uint64.from_address(symbols['train_last_active'] + bias)

        def caboose_frame():
            values=(C.c_float*8)()
            loop_pose(phase.value, 4, C.addressof(values))
            cx, cy, cz, x, y, z, w, _=values
            return ((cx,cy,cz), (1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)),
                    (2*(x*y-w*z), 1-2*(x*x+z*z), 2*(y*z+w*x)),
                    (2*(x*z+w*y), 2*(y*z-w*x), 1-2*(x*x+y*y)))

        scale=marker_scale(36)

        def cabin_world(frame, local):
            return tuple(frame[0][i] + scale*sum(local[j]*frame[j+1][i] for j in range(3))
                         for i in range(3))

        def cabin_local(frame, world):
            delta=tuple(world[i]-frame[0][i] for i in range(3))
            return tuple(sum(v*w for v,w in zip(delta, axis))/scale for axis in frame[1:])

        def walking_tick(before, after, interact=False):
            published_clock.value=full_clock.value
            input_frame(held=(75,) if interact else (), pressed=(75,) if interact else ())
            struct.pack_into('<3f',native_sim,0xff0,*before)
            call('collision_begin',simulation,extra_ptr)
            struct.pack_into('<3f',native_sim,0xff0,*after)
            call('collision_end',simulation)
            return struct.unpack_from('<3f',native_sim,0xff0)

        frame=caboose_frame()
        ground=cabin_world(frame,(2.5,-.74,-2.60))
        native_sim[0x100c]=b'\0'
        native_sim[0x100e]=b'\1'
        assert math.dist(walking_tick(ground,ground,True),ground)<.0001
        native_sim[0x100c]=b'\1'
        native_sim[0x100d]=b'\1'
        native_sim[0x31ab]=b'\1'
        assert math.dist(walking_tick(ground,ground),ground)<.0001
        deck=walking_tick(ground,ground,True)
        assert math.dist(cabin_local(frame,deck),(0,1.25,-2.60))<.0001
        assert native_sim.raw[0x100c:0x100f]==bytes((1,1,1))
        assert native_sim.raw[0x31ab]==1
        interior=walking_tick(deck,cabin_world(frame,(0,1.19,-1.75)))
        assert math.dist(cabin_local(frame,interior),(0,1.25,-1.75))<.0001
        other_end=walking_tick(interior,cabin_world(frame,(0,1.18,1.85)))
        assert math.dist(cabin_local(frame,other_end),(0,1.25,1.85))<.0001
        wall=walking_tick(other_end,cabin_world(frame,(1.5,1.19,1.85)))
        assert .55 < cabin_local(frame,wall)[0] < .82
        deck=walking_tick(other_end,cabin_world(frame,(0,1.18,-2.60)))
        assert math.dist(walking_tick(deck,deck,True),ground)<.0001

        walking_tick(ground,ground)
        deck=walking_tick(ground,ground,True)
        inside=walking_tick(deck,cabin_world(frame,(0,1.19,-1.75)))
        C.c_float.from_address(state+8).value=6
        C.c_ubyte.from_address(win_api+3*0x20+2).value=0x68
        full_clock.value+=1_000_000
        upper_clock.value=full_clock.value>>32
        actual_pose(32)
        carried=walking_tick(inside,inside)
        assert math.dist(cabin_local(caboose_frame(),carried),(0,1.25,-1.75))<.0001
        assert math.dist(carried,inside)>.45
        C.c_ubyte.from_address(win_api+3*0x20+2).value=0x57
        print('PASS', hex(bias), 'caboose boarding, open-door walk, glass-side wall barriers, supported moving walk, same-berth exit and native vehicle exclusion')

        early_freight = actual_pose(1)
        assert early_freight[4:7] == (3.125, C.c_float(.3).value, 0.0)
        # The old marker resets to the straight layout without sharing the
        # previous loop position or letting automatic drive remain engaged.
        C.c_ubyte.from_address(win_api + 3*0x20 + 2).value = 0x57
        actual_pose(0)
        assert phase.value == 100_000_000
        print('PASS', hex(bias), 'closed profiles preserve independent starts and reset to freight')
    finally:
        for pos in mapped:
            assert libc.munmap(pos, PAGE) == 0


with tempfile.TemporaryDirectory() as folder:
    so = Path(folder) / 'bridge.so'
    subprocess.run(['gcc', '-shared', '-fPIC', str(ROOT / 'bridge.S'), '-o', str(so)], check=True)
    bridge = C.CDLL(str(so))
    for name, argc in [('root', 3), ('simple0', 4), ('simple1', 4), ('simple2', 3), ('child', 5), ('traversal', 2), ('capture', 5), ('batch', 4), ('stream', 4), ('collision_begin', 3), ('collision_end', 2), ('input_context', 4)]:
        fun = getattr(bridge, 'drive_' + name)
        fun.argtypes = [C.c_uint64] * argc
        fun.restype = C.c_float if name == 'collision_end' else C.c_uint64
    for bias in (0, 0x20000000):
        test(bridge, bias)
