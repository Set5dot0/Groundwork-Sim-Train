"""Execute final installed camera detours and real native C-toggle branch at two bases.

Only Windows clocks, input callbacks, boarding key, and native continuation
returns are fixtures. Camera, ride and sound payload instructions are from
the installed PE. The angle matrix sweep sets known drive samples explicitly.
"""
import ctypes as C
import json,math,struct,subprocess,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
BUILD=Path(sys.argv[1]).resolve()
F=Path(sys.argv[2]).resolve() if len(sys.argv) == 3 else BUILD/'fixtures'
image=(F/'game-railway-test.exe').read_bytes()
symbols=json.loads((F/'symbols.json').read_text())
mapping=json.loads((BUILD/'railway_hooks.json').read_text())
entries={h['symbol']:h['address'] for h in mapping['hooks']}
BASE=0x140000000;PAGE=4096
ACTIVE, RIDER, FOCUS, BRAKE, LOOP = 1, 2, 4, 8, 16
TELEMETRY=struct.Struct('<IIIIQIf8fII')
assert TELEMETRY.size == 72
pe=struct.unpack_from('<I',image,0x3c)[0]
sh=pe+24+struct.unpack_from('<H',image,pe+20)[0]
sections=[]
for i in range(struct.unpack_from('<H',image,pe+6)[0]):
    n,v,r,size,raw=struct.unpack_from('<8sIIII',image,sh+40*i)
    sections.append((n.rstrip(b'\0').decode(),BASE+r,size,raw))
libc=C.CDLL(None,use_errno=True)
libc.mmap.argtypes=[C.c_void_p,C.c_size_t,C.c_int,C.c_int,C.c_int,C.c_long]
libc.mmap.restype=C.c_void_p

def test(bridge,bias):
    mapped=set()
    def page(pos,copy=True):
        pos &= -PAGE
        if pos in mapped:return
        assert libc.mmap(pos,PAGE,7,0x100022,-1,0)==pos,(hex(pos),C.get_errno())
        mapped.add(pos)
        if copy:
            for _,va,size,raw in sections:
                d=pos-bias-va
                if 0<=d<size:
                    C.memmove(pos,image[raw+d:raw+min(size,d+PAGE)],min(PAGE,size-d));return
            raise AssertionError(hex(pos))
    def patch(va,data):
        va+=bias
        for p in range(va&-PAGE,((va+len(data)-1)&-PAGE)+PAGE,PAGE):page(p)
        C.memmove(va,data,len(data))
    def ptr(name):return symbols[name]+bias
    def scalar(name,typ=C.c_uint32):return typ.from_address(ptr(name))
    def mock(name,data):patch(symbols[name],bytes.fromhex(data))
    def sample(phase):
        i,f=divmod(phase,2500000)
        if i>=128:i,f=127,2500000
        a=struct.unpack('<4f',C.string_at(ptr('train_samples')+i*16,16))
        b=struct.unpack('<4f',C.string_at(ptr('train_samples')+(i+1)*16,16))
        x,z,y,w=(a[k]+(b[k]-a[k])*f/2500000 for k in range(4))
        n=math.hypot(y,w);return x,z,y/n,w/n
    last_sequence=0

    def assert_audio(flags, phase, speed, height, glob):
        nonlocal last_sequence
        values=TELEMETRY.unpack(C.string_at(ptr('train_sound_telemetry'), TELEMETRY.size))
        sequence, magic, version, actual_flags, stamp, actual_phase, actual_speed=values[:7]
        engine, listener, right=values[7:10], values[10:13], values[13:15]
        assert sequence==last_sequence+2 and sequence%2==0
        last_sequence=sequence
        assert (magic,version)==(0x31534e54,2)
        assert values[15:] == (0, 0)
        assert (actual_flags,actual_phase,stamp)==(flags,phase,clock.value)
        assert abs(actual_speed-speed)<.000001,(actual_speed,speed)
        x,z,y,w=sample(phase)
        rise=64 if height>=32 else 0
        chimney=2.31*1.001953125
        expected=(x+2*y*w*chimney,rise+.2998+4.04*1.001953125,z+(1-2*y*y)*chimney)
        assert max(abs(a-b) for a,b in zip(engine,expected))<.000025,(engine,expected)
        assert listener==tuple(glob[12:15])
        length=math.hypot(glob[0],glob[2])
        expected_right=(glob[0]/length,glob[2]/length) if .0001<length*length<2 else (0,0)
        assert max(abs(a-b) for a,b in zip(right,expected_right))<.000001

    def callback(index, name, code):
        address=0x7ffe0180+index*0x20
        C.memmove(address,bytes.fromhex(code),len(code)//2)
        patch(mapping['symbols'][name],struct.pack('<Q',address))

    try:
        for n,va,size,_ in sections:
            if n in ('.rail','.railrw'):
                for p in range(va,va+size,PAGE):page(p+bias)
        for name in ('train_camera_anchor','train_camera_output'):
            page(entries[name]+bias);page(entries[name]+bias+16)
        page(0x7ffe0000,False)
        clock=C.c_uint64.from_address(0x7ffe0008)
        clock.value=100000000
        mock('train_ride_button','B801000000C3')
        mock('train_camera_anchor_return','C3')
        mock('train_camera_output_return','C3')
        player=C.create_string_buffer(0x64c0)
        struct.pack_into('<3f',player,0xff0,.95,64,-2.8)
        player[0x100c]=1;player[0x100e]=1;player[0x31ab]=1
        pose=(C.c_float*5)(3.125,64.2998,0,1,0)
        phase_variable=scalar('train_published_phase')
        active_variable=scalar('train_last_active',C.c_uint64)
        phase_variable.value=100000000
        original_tick=C.string_at(ptr('train_drive_tick'),6)
        telemetry_drive=C.CFUNCTYPE(None,C.c_uint32,C.c_float,C.c_int,C.c_int)(ptr('train_sound_drive'))
        # Absent train, then a passing observer. The stock camera bytes stay
        # untouched and the horizontal right vector survives non-unit scale.
        local=(C.c_float*12)(0,0,0,1,-12.3,4,27,1,1,1,0,0)
        glob=(C.c_float*16)(.8,.3,.6,0,0,1,0,0,0,0,1,0,-20,8,31,0)
        anchor=(C.c_float*3)(-12.3,1.6,27)
        ticks=(C.c_uint32*3)(11,12,456)
        unchanged=bytes(local)+bytes(glob)
        telemetry_drive(100000000,2.0,1,0)
        for seen,flags in ((0,0),(clock.value-3000001,0),(clock.value+1,0),(clock.value,ACTIVE|FOCUS)):
            active_variable.value=seen
            bridge.drive_camera_anchor(entries['train_camera_anchor']+bias,C.addressof(player),C.addressof(anchor))
            assert bridge.drive_camera_output(entries['train_camera_output']+bias,C.addressof(local),C.addressof(glob),C.addressof(ticks))==124
            assert bytes(local)+bytes(glob)==unchanged and tuple(ticks[:2])==(11,12)
            assert_audio(flags,100000000,2,anchor[1],glob)
        ride=C.CFUNCTYPE(C.c_int,C.c_void_p,C.c_void_p,C.c_int)(ptr('train_ride_player'))
        assert ride(C.addressof(player),C.addressof(pose),1)==1
        assert player.raw[0x100d]==1 and player.raw[0x31ab]==4
        ry,rw=sample(100000000)[2:]
        maximum=0
        for phase,speed,focus,brake in ((0,0,0,0),(100000000,3.25,1,0),
                                      (251250000,5.5,1,0),(320000000,0,1,1),
                                      (200000000,-2.75,1,0),(100000000,0,1,1)):
            phase_variable.value=phase
            telemetry_drive(phase,speed,focus,brake)
            mock('train_drive_tick','B8'+struct.pack('<I',phase).hex()+'C3')
            anchor=(C.c_float*3)(-17.3,65.9,29.2)
            assert bridge.drive_camera_anchor(entries['train_camera_anchor']+bias,C.addressof(player),C.addressof(anchor))==42.5
            for mouse in (0,.2,-.7):
                sy,sw=math.sin(mouse/2),math.cos(mouse/2)
                ny,nw=ry*sw+rw*sy,rw*sw-ry*sy
                s,c=2*ny*nw,1-2*ny*ny
                local=(C.c_float*12)(0,ny,0,nw,anchor[0],anchor[1]+1.55,anchor[2],1,1,1,0,0)
                glob=(C.c_float*16)(c,0,-s,0,0,1,0,0,s,0,c,0,local[4],local[5],local[6],0)
                ticks=(C.c_uint32*3)(0,0,456)
                assert bridge.drive_camera_output(entries['train_camera_output']+bias,C.addressof(local),C.addressof(glob),C.addressof(ticks))==124
                x,z,qy,qw=sample(phase);s,c=2*qy*qw,1-2*qy*qy
                scale=1.001953125
                want=(x-2.13*scale*s+.65*scale*c,64.2998+1.6045*scale+1.55,z-2.13*scale*c-.65*scale*s)
                err=max(abs(local[4+i]-want[i]) for i in range(3));maximum=max(maximum,err)
                assert err<.00002,(phase,tuple(local),want)
                assert ticks[0]==456 and ticks[1]==456
                assert tuple(glob[12:15])==tuple(local[4:7])
                assert abs(local[1]-(qy*sw+qw*sy))<.000001
                assert abs(local[3]-(qw*sw-qy*sy))<.000001
                flags=ACTIVE|RIDER|(FOCUS if focus else 0)|(BRAKE if brake else 0)
                assert_audio(flags,phase,speed,anchor[1],glob)

        # Use the unmodified Win64 train driver with only OS callbacks
        # replaced. Real keyboard throttle and brake must reach the packet.
        patch(symbols['train_drive_tick'],original_tick)
        callback(0,'rail_foreground','B801000000C3')
        callback(1,'rail_window_pid','C7027B000000B801000000C3')
        callback(2,'rail_own_pid','B87B000000C3')
        callback(4,'rail_counter','488B04250800FE7F488901B801000000C3')
        callback(5,'rail_frequency','48C70180969800B801000000C3')
        scalar('train_rider_last_active',C.c_uint64).value=0
        previous=phase_variable.value
        for key,speed,flags in ((0x68,0,ACTIVE|RIDER|FOCUS),
                                (0x68,.25,ACTIVE|RIDER|FOCUS),
                                (0x68,.50,ACTIVE|RIDER|FOCUS),
                                (0x65,0,ACTIVE|RIDER|FOCUS|BRAKE),
                                (None,0,ACTIVE|RIDER)):
            clock.value+=1000000
            active_variable.value=clock.value
            if key is None:
                callback(0,'rail_foreground','31C0C3')
                key=0x65
            callback(3,'rail_async_key',f'83F9{key:02X}B800000000BA008000000F44C2C3')
            local=(C.c_float*12)(0,ry,0,rw,anchor[0],anchor[1]+1.55,anchor[2],1,1,1,0,0)
            sin_yaw,cos_yaw=2*ry*rw,1-2*ry*ry
            glob=(C.c_float*16)(cos_yaw,0,-sin_yaw,0,0,1,0,0,sin_yaw,0,cos_yaw,0,*local[4:7],0)
            ticks=(C.c_uint32*3)(0,0,456)
            bridge.drive_camera_anchor(entries['train_camera_anchor']+bias,C.addressof(player),C.addressof(anchor))
            bridge.drive_camera_output(entries['train_camera_output']+bias,C.addressof(local),C.addressof(glob),C.addressof(ticks))
            actual=phase_variable.value
            assert (actual>previous) if speed>0 else (actual==previous),(key,actual,previous)
            previous=actual
            assert_audio(flags,actual,speed,anchor[1],glob)
        # Actual native found-action117 branch. Stock vehicle branch gets its own
        # return fixture so this check cannot invoke unrelated machine systems.
        native=BASE+0x750d344
        for off in (0x750d344,0x750d491,0x750d37a):page(BASE+off+bias)
        patch(BASE+0x750d491,b'\xc3');patch(BASE+0x750d37a,b'\xc3')
        bridge.drive_native_camera(native+bias,C.addressof(player))
        assert player.raw[0x100d]==0 and player.raw[0x31ab]==1
        # Another walking attachment tick must preserve C-selected third person.
        mock('train_ride_button','31C0C3');assert ride(C.addressof(player),C.addressof(pose),1)==1
        assert player.raw[0x100d]==0 and player.raw[0x31ab]==1
        bridge.drive_native_camera(native+bias,C.addressof(player))
        assert player.raw[0x100d]==1 and player.raw[0x31ab]==4
        player[0x100c]=0;player[0x31ab]=2
        bridge.drive_native_camera(native+bias,C.addressof(player))
        assert player.raw[0x100d]==1 and player.raw[0x31ab]==2
        assert ride(C.addressof(player),C.addressof(pose),1)==0
        assert player.raw[0x31ab]==2
        # Cleared/world-switched rider leaves both queried component bytes alone.
        before=bytes(local)+bytes(glob);ticks[:]=(11,12,456)
        bridge.drive_camera_anchor(entries['train_camera_anchor']+bias,C.addressof(player),C.addressof(anchor))
        bridge.drive_camera_output(entries['train_camera_output']+bias,C.addressof(local),C.addressof(glob),C.addressof(ticks))
        assert bytes(local)+bytes(glob)==before and tuple(ticks[:2])==(11,12)
        assert_audio(ACTIVE,phase_variable.value,0,anchor[1],glob)
        active_variable.value=0
        bridge.drive_camera_anchor(entries['train_camera_anchor']+bias,C.addressof(player),C.addressof(anchor))
        bridge.drive_camera_output(entries['train_camera_output']+bias,C.addressof(local),C.addressof(glob),C.addressof(ticks))
        assert bytes(local)+bytes(glob)==before and tuple(ticks[:2])==(11,12)
        assert_audio(0,phase_variable.value,0,anchor[1],glob)
        print(f'PASS installed camera detours bias={bias:#x}: phase anchors <={maximum:.8f}m; quaternion/mouse/global/ticks; real native C117 mode1/4; stock camera passthrough; sound telemetry, real speed, brakes, cleared rider and idle/absent scope')

        get_pose=C.CFUNCTYPE(None,C.c_uint32,C.c_uint32,C.c_void_p)(ptr('train_get_car_pose'))
        profiles=(('loop',0x80000000,1,1000000),('mountain',0xc0000000,2,100000),
                  ('perimeter',0x40000000,3,100000))
        for table,tag,route,units in profiles:
            phase_variable.value=tag|scalar(f'train_{table}_start').value
            scalar('train_route_requested').value=route
            active_variable.value=clock.value
            get_pose(phase_variable.value,0,C.addressof(pose))
            x,y,z,fx,fz=pose
            player=C.create_string_buffer(0x64c0)
            struct.pack_into('<3f',player,0xff0,x+2*fz-2*fx,y-1,z-2*fx-2*fz)
            player[0x100c]=1;player[0x100e]=1;player[0x31ab]=1
            mock('train_ride_button','B801000000C3')
            assert ride(C.addressof(player),C.addressof(pose),1)==1
            assert player.raw[0x100d]==1 and player.raw[0x31ab]==4
            length=scalar(f'train_{table}_length').value
            frames=[]
            odometer=[]
            for phase in (tag|(length-units//50),tag|(units//50)):
                phase_variable.value=phase
                telemetry_drive(phase,3.75,1,0)
                mock('train_drive_tick','B8'+struct.pack('<I',phase).hex()+'C3')
                anchor=(C.c_float*3)(x,y+1,z)
                local=(C.c_float*12)(0,0,0,1,x,y+2.55,z,1,1,1,0,0)
                glob=(C.c_float*16)(1,0,0,0,0,1,0,0,0,0,1,0,*local[4:7],0)
                ticks=(C.c_uint32*3)(0,0,456)
                bridge.drive_camera_anchor(entries['train_camera_anchor']+bias,C.addressof(player),C.addressof(anchor))
                bridge.drive_camera_output(entries['train_camera_output']+bias,C.addressof(local),C.addressof(glob),C.addressof(ticks))
                assert tuple(ticks[:2])==(456,456) and tuple(glob[12:15])==tuple(local[4:7])
                values=TELEMETRY.unpack(C.string_at(ptr('train_sound_telemetry'), TELEMETRY.size))
                assert values[3] == ACTIVE|RIDER|FOCUS|LOOP
                assert values[6] == 3.75 and values[10:13] == tuple(local[4:7])
                odometer.append(values[5])
                get_pose(phase,0,C.addressof(pose))
                assert pose[1]+4 < values[8] < pose[1]+4.2
                frames.append(tuple(local[:7]))
            assert odometer[1]-odometer[0] == 40000
            assert .02 < math.dist(frames[0][4:7],frames[1][4:7]) < .07
            assert abs(sum(a*b for a,b in zip(frames[0][:4],frames[1][:4]))) > .999
            assert ride(C.addressof(player),None,0)==0
            print(f'PASS {table} camera and wheel audio at bias={bias:#x}: boarded cab, continuous height and rotation across the seam, 40 mm sound travel')
    finally:
        for p in mapped:libc.munmap(C.c_void_p(p),PAGE)

with tempfile.TemporaryDirectory(prefix='rail-camera-') as temp:
    so=Path(temp)/'bridge.so'
    subprocess.run(['gcc','-shared','-fPIC',HERE/'camera_bridge.S','-o',so],check=True)
    bridge=C.CDLL(str(so))
    bridge.drive_camera_anchor.argtypes=[C.c_void_p]*3;bridge.drive_camera_anchor.restype=C.c_float
    bridge.drive_camera_output.argtypes=[C.c_void_p]*4;bridge.drive_camera_output.restype=C.c_uint32
    bridge.drive_native_camera.argtypes=[C.c_void_p]*2
    for bias in (0,0x20000000):test(bridge,bias)
