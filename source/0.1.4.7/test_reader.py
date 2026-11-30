"""Exercise all exact-path embedded sources through the game's native reader.

Run with --game GAME.EXE --assets ASSETS.JSON. ASSETS.JSON contains entries
{"assetPath":"models/map/quarry/no17.glb","assetFile":"Quarry_No_17.glb"}.
With --fixtures DIR, test the actual installed PE detour and symbols.json;
otherwise link train_reader.S with a standalone table for the same assets.
"""
import argparse
import ctypes as C
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--game',type=Path)
parser.add_argument('--assets',type=Path,required=True)
parser.add_argument('--fixtures',type=Path)
parser.add_argument('--native-snapshots',action='store_true',help='Use archived previously verified 0.1.4.7 native method bytes; does not verify a fresh game executable')
args=parser.parse_args()
if not args.game and not args.native_snapshots:
    parser.error('--game is required unless --native-snapshots is selected')
if args.fixtures and not args.game:
    parser.error('--fixtures requires --game')
BASE=0x140000000
CODE=0x14d100000
DATA=CODE+0x4000
MODEL=CODE+0x10000
NATIVE_MARKERS=(0x1234567812345678,0x8765432187654321)

def run(cmd):
    return subprocess.check_output([str(x) for x in cmd],text=True)

def absolute_jump(address):
    return b'\x48\xb8'+struct.pack('<Q',address)+b'\xff\xe0'

libc=C.CDLL(None,use_errno=True)
libc.mmap.argtypes=[C.c_void_p,C.c_size_t,C.c_int,C.c_int,C.c_int,C.c_long]
libc.mmap.restype=C.c_void_p
libc.munmap.argtypes=[C.c_void_p,C.c_size_t]
libc.free.argtypes=[C.c_void_p]
assets=json.loads(args.assets.read_text())
if isinstance(assets,dict):
    assets=assets['assets'] if 'assets' in assets else [{'path':k,'file':v} for k,v in assets.items()]
for asset in assets:
    asset['path']=asset.get('path',asset.get('assetPath'))
    asset['file']=asset.get('file',asset.get('assetFile'))
assert assets and len({a['path'] for a in assets})==len(assets)
for asset in assets:
    path=Path(asset['file'])
    if not path.is_absolute():path=args.assets.parent/path
    asset['bytes']=path.read_bytes()
    if asset.get('assetSha256'):
        assert hashlib.sha256(asset['bytes']).hexdigest()==asset['assetSha256']
    asset['path_bytes']=asset['path'].encode('utf-8')
    assert asset['path_bytes'] and asset['bytes']
image=args.game.read_bytes() if args.game else None
mapping=json.loads((ROOT/'train_reader.json').read_text())

# These exact native method snippets were disassembled and executed in the
# prior 0.1.4.7 validation session. They are an explicitly labelled ABI fixture,
# not evidence of the identity or contents of a currently unavailable EXE.
NATIVE_SNAPSHOTS={
    0x1493dffc0: 'ff253a234000',
    0x14038bf30: '5657534883ec20488b4110488b79184829f8761f4c89ce488b51084801fa4c39c8480f42f04883fe01750c0fb602418800eb1531f6eb184889cb4c89c14989f0e84b4005094889d94801f74889791831c04889f24883c4205b5f5ec3',
    0x14037e010: '4889c80f1042084883c2184889110f1141084c894118c6412000488d0d1f5af9ff48894850488d0de4fcd1ff48894858c3',
    0x140313a50: '55415741565657534883ec38488d6c243048c74500feffffff0fb6412085c00f85960000004989cf488b01488b7110488b184829de7642498b7f1849035f08488b074c8b77104c29f04839c67741488b4f084c01f14889da4989f0e810c50c094901f64c897710498b07498b4f104889ca482b10488908eb0231d241c647200131c04883c4385b5f5e415e415f5dc3',
    0x14038bf90: '4883ec284d85c0740c4983f801750f488b5110eb124d85c9781d31d2eb09488b51184885d278104c01ca780b4889511831c04883c428c3',
}

with tempfile.TemporaryDirectory(prefix='quarry-reader-') as tmp:
    tmp=Path(tmp)
    if args.fixtures:
        syms=json.loads((args.fixtures/'symbols.json').read_text())
        entry=mapping['hooks'][0]['address']
    else:
        source=['.section .quarry_model,"a",@progbits','.p2align 3','.global quarry_asset_table,quarry_asset_table_end','quarry_asset_table:']
        for i,asset in enumerate(assets):
            source += [f'.Lrecord{i}:',f'.quad .Lpath{i}-.Lrecord{i}, {len(asset["path_bytes"])}',f'.quad .Lglb{i}-.Lrecord{i}, {len(asset["bytes"])}']
        source += ['quarry_asset_table_end:']
        for i,asset in enumerate(assets):
            glb=tmp/f'model{i}.glb';glb.write_bytes(asset['bytes'])
            source += [f'.Lpath{i}:','.byte '+','.join(str(b) for b in asset['path_bytes']),'.p2align 3',f'.Lglb{i}:',f'.incbin "{glb}"']
        source += ['.section .note.GNU-stack,"",@progbits']
        (tmp/'models.S').write_text('\n'.join(source)+'\n')
        (tmp/'payload.ld').write_text('SECTIONS { .train_code '+hex(CODE)+' : { *(.train_code) } .train_data '+hex(DATA)+' : { *(.train_data) } .quarry_model '+hex(MODEL)+' : { *(.quarry_model) } /DISCARD/ : { *(.note.GNU-stack) } }')
        run(['gcc','-c',ROOT/'train_reader.S','-o',tmp/'reader.o'])
        run(['gcc','-c',tmp/'models.S','-o',tmp/'models.o'])
        defs=['--defsym='+k+'='+hex(v) for k,v in mapping['symbols'].items()]
        run(['ld','-T',tmp/'payload.ld',*defs,tmp/'reader.o',tmp/'models.o','-o',tmp/'reader.elf'])
        syms={line.split()[2]:int(line.split()[0],16) for line in run(['nm','-n',tmp/'reader.elf']).splitlines() if len(line.split())==3}
        sections={}
        for name in ['.train_code','.train_data','.quarry_model']:
            run(['objcopy','--dump-section',name+'='+str(tmp/(name+'.bin')),tmp/'reader.elf'])
            sections[name]=(tmp/(name+'.bin')).read_bytes()
        entry=syms['train_reader']
    run(['gcc','-shared','-fPIC',ROOT/'reader_bridge.S',ROOT/'reader_bridge.c','-o',tmp/'bridge.so'])
    bridge=C.CDLL(str(tmp/'bridge.so'))
    for name,n in [('reader_construct',4),('reader_poll',3),('reader_read',5),('reader_read_to_end',4)]:
        getattr(bridge,name).argtypes=[C.c_uint64]*n
        getattr(bridge,name).restype=C.c_uint64
    if image:
        pe=struct.unpack_from('<I',image,0x3c)[0]
        opt=pe+24
        section_base=opt+struct.unpack_from('<H',image,pe+20)[0]
        size_image=struct.unpack_from('<I',image,opt+56)[0]
        def image_at(va,size):
            for i in range(struct.unpack_from('<H',image,pe+6)[0]):
                _,_,rva,raw_size,offset=struct.unpack_from('<8sIIII',image,section_base+40*i)
                delta=va-BASE-rva
                if 0<=delta and delta+size<=raw_size:
                    return image[offset+delta:offset+delta+size]
            raise AssertionError(f'No image bytes at {va:#x}')
        hook=mapping['hooks'][0]
        before=bytes.fromhex(hook['original'])
        site=image_at(hook['address'],len(before))
        if args.fixtures:
            assert site[0]==0xe9 and hook['address']+5+struct.unpack_from('<i',site,1)[0]==syms['train_reader'],site.hex()
            assert site[5:]==b'\x90'*(len(before)-5),site.hex()
        else:
            assert site==before,('Native constructor prologue differs',site.hex(),before.hex())
    else:
        size_image=0x9800000
    if args.native_snapshots:
        print('Evidence mode: archived verified 0.1.4.7 native byte snippets and synthetic stock continuation; no fresh EXE validation.',flush=True)
    for bias in [0,0x20000000]:
        allocations=[]
        def mapped(address,length):
            count=(length+4095)&-4096
            assert libc.mmap(address,count,7,0x100022,-1,0)==address,(hex(address),C.get_errno())
            allocations.append((address,count))
        mapped(BASE+bias,size_image)
        if image:
            for i in range(struct.unpack_from('<H',image,pe+6)[0]):
                _,_,rva,size,off=struct.unpack_from('<8sIIII',image,section_base+40*i)
                if size:C.memmove(BASE+bias+rva,image[off:off+size],size)
        if not args.fixtures:
            for name,address in [('.train_code',CODE),('.train_data',DATA),('.quarry_model',MODEL)]:
                data=sections[name];mapped(address+bias,len(data));C.memmove(address+bias,data,len(data))
        def patch(address,data):C.memmove(address+bias,data,len(data))
        if args.native_snapshots:
            for address,code in NATIVE_SNAPSHOTS.items():patch(address,bytes.fromhex(code))
        patch(mapping['symbols']['train_reader_alloc'],absolute_jump(C.cast(bridge.mock_reader_alloc,C.c_void_p).value))
        patch(0x1497e2300,struct.pack('<Q',C.cast(bridge.mock_reader_memcpy,C.c_void_p).value))
        if args.native_snapshots:
            # Archived ABI mode has only method snippets; use a labelled miss
            # continuation. Fresh --game mode executes the entire real native
            # constructor, which does not access the asset package until poll.
            miss=bytes.fromhex('4883c4205b5f5e48894b10488953184c894320')
            miss+=b'\x48\xb8'+struct.pack('<Q',NATIVE_MARKERS[0])+b'\x48\xba'+struct.pack('<Q',NATIVE_MARKERS[1])+b'\xc3'
            patch(mapping['symbols']['train_reader_return'],miss)
        def construct(path,expect_native=False):
            buf=C.create_string_buffer(path);out=(C.c_uint64*5)()
            bridge.reader_construct(entry+bias,C.addressof(buf),len(path),C.addressof(out))
            if expect_native:
                if args.native_snapshots:
                    assert tuple(out[:2])==NATIVE_MARKERS,path
                    assert tuple(out[2:])==(0x12345678,C.addressof(buf),len(path)),(path,tuple(out))
                else:
                    assert out[1]==0x14a1207f8+bias,(path,hex(out[1]))
                    assert tuple((C.c_uint64*3).from_address(out[0]))==(0x12345678,C.addressof(buf),len(path)),path
                    assert C.c_uint8.from_address(out[0]+0x190).value==0,path
                    libc.free(out[0])
            return tuple(out[:2])
        controls={b'',b'models/map/megacity/megacity-vehicles-train-01.glb'}
        for asset in assets:
            path=asset['path_bytes']
            controls.update([path+b'.meta',path[:-1]+b'X',path[:1].upper()+path[1:],path+b'/extra'])
        for path in controls:construct(path,True)
        # Interleave different outstanding requests before any polling happens.
        requests=[i%len(assets) for i in range(20*len(assets))]
        with ThreadPoolExecutor(max_workers=12) as pool:
            futures=list(pool.map(lambda i:construct(assets[i]['path_bytes']),requests))
        assert len({p for p,v in futures})==len(futures)
        assert C.c_uint32.from_address(syms['train_reader_initialized']+bias).value==2
        table=syms['quarry_asset_table']+bias
        assert syms['quarry_asset_table_end']-syms['quarry_asset_table']==32*len(assets)
        for i,asset in enumerate(assets):
            rel_path,path_len,rel_glb,glb_len=struct.unpack('<qQqQ',C.string_at(table+32*i,32))
            record=table+32*i
            assert C.string_at(record+rel_path,path_len)==asset['path_bytes']
            assert glb_len==len(asset['bytes']) and C.string_at(record+rel_glb,glb_len)==asset['bytes']
        for index in reversed(range(len(requests))):
            i=requests[index];asset=assets[i];model=asset['bytes']
            future,vtable=futures[index]
            assert tuple((C.c_uint64*4).from_address(vtable))[:3]==(0,8,8)
            assert C.c_uint64.from_address(future).value==table+32*i
            out=(C.c_uint64*4)()
            bridge.reader_poll(C.addressof(out),future,vtable)
            assert out[0]==0x8000000000000002
            cursor,reader_vtable=out[1],out[2]
            fields=tuple((C.c_uint64*4).from_address(cursor))
            assert fields[0]==fields[2]==len(model) and fields[3]==0
            methods=tuple((C.c_uint64*7).from_address(reader_vtable))
            assert methods[:3]==(0,32,8)
            for n,k in enumerate(['train_reader_native_read','train_reader_native_vectored','train_reader_native_read_to_end','train_reader_native_last'],3):
                assert methods[n]==mapping['symbols'][k]+bias
            # Fully exercise each model once; remaining interleaved requests
            # verify the selected first bytes and independent cursor lifetime.
            result=(C.c_uint64*2)()
            size=min(64,len(model));buf=C.create_string_buffer(size)
            bridge.reader_read(methods[3],cursor,C.addressof(buf),size,C.addressof(result))
            assert tuple(result)==(0,size) and buf.raw==model[:size]
            if index<len(assets):
                C.c_uint64.from_address(cursor+24).value=0
                actual=bytearray()
                while True:
                    buf=C.create_string_buffer(65536)
                    bridge.reader_read(methods[3],cursor,C.addressof(buf),65536,C.addressof(result))
                    assert result[0]==0
                    actual.extend(buf.raw[:result[1]])
                    if not result[1]:break
                assert bytes(actual)==model
                C.c_uint64.from_address(cursor+24).value=0
                full=C.create_string_buffer(len(model))
                destination=(C.c_uint64*3)(len(model),C.addressof(full),0)
                native_future=C.create_string_buffer(96)
                bridge.reader_read_to_end(methods[5],C.addressof(native_future),cursor,C.addressof(destination))
                poll_address=struct.unpack_from('<Q',native_future.raw,0x50)[0]
                bridge.reader_read(poll_address,C.addressof(native_future),0,0,C.addressof(result))
                assert tuple(result)==(0,len(model)) and destination[2]==len(model) and full.raw==model
                bridge.reader_read(0x14038bf90+bias,cursor,0,17,C.addressof(result))
                assert tuple(result)==(0,17) and C.c_uint64.from_address(cursor+24).value==17
            libc.free(cursor)
            libc.free(future)
        assert C.c_uint64.from_address(syms['train_reader_matches']+bias).value==len(requests)
        assert C.c_uint64.from_address(syms['train_reader_polls']+bias).value==len(requests)
        for address,length in reversed(allocations):assert libc.munmap(address,length)==0
        print(f'PASS: {len(assets)} sources, {len(controls)} stock-route controls, {len(requests)} concurrent interleaved requests, native read/EOF/read_to_end/seek at bias {bias:#x}',flush=True)
    for asset in assets:
        print(asset['path'],len(asset['bytes']),'bytes SHA256',hashlib.sha256(asset['bytes']).hexdigest())
