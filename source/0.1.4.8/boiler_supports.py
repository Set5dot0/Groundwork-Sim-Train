"""Add frame-bearing supports to the v0.1.5 Quarry No. 17 locomotive."""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
from zipfile import ZipFile

import numpy as np

HELPERS = Path(__file__).resolve().with_name('build_assets.py')
sys.path.insert(0, str(HELPERS.parent))
from build_assets import read_glb, read_accessor, write_glb, append_attribute, scene_geometry


class MeshParts:
    def __init__(self):
        self.triangles = []

    def triangle(self, a, b, c):
        self.triangles.append([a, b, c])

    def quad(self, a, b, c, d):
        self.triangle(a, b, c)
        self.triangle(a, c, d)

    def box(self, minimum, maximum):
        x0, y0, z0 = minimum
        x1, y1, z1 = maximum
        points = [(x0,y0,z0), (x1,y0,z0), (x1,y1,z0), (x0,y1,z0),
                  (x0,y0,z1), (x1,y0,z1), (x1,y1,z1), (x0,y1,z1)]
        for a,b,c,d in [(0,3,2,1), (4,5,6,7), (0,1,5,4),
                        (3,7,6,2), (0,4,7,3), (1,2,6,5)]:
            self.quad(points[a], points[b], points[c], points[d])

    def cylinder_x(self, x0, x1, y, z, radius, segments=12):
        for index in range(segments):
            theta = 2 * math.pi * index / segments
            next_theta = 2 * math.pi * (index + 1) / segments
            a = (x0, y + radius*math.cos(theta), z + radius*math.sin(theta))
            b = (x0, y + radius*math.cos(next_theta), z + radius*math.sin(next_theta))
            c = (x1, b[1], b[2])
            d = (x1, a[1], a[2])
            self.quad(a, b, c, d)
            self.triangle((x0,y,z), b, a)
            self.triangle((x1,y,z), d, c)

    def saddle(self):
        # Source units are metres, +X forward, +Y up. The running plate top is
        # Y=1.530 and the smokebox lower surface is Y=1.604 on the centreline.
        # The cradle penetrates each by 30-45 mm, avoiding an open seam.
        x0, x1, bottom = 1.76, 2.62, 1.485
        center_y, radius = 2.320, 0.716
        sides = np.linspace(-0.575, 0.575, 17)
        top = center_y - np.sqrt(radius*radius - sides*sides) + 0.030
        for index in range(len(sides)-1):
            zl, zr = sides[index:index+2]
            yl, yr = top[index:index+2]
            self.quad((x0,bottom,zl),(x0,bottom,zr),(x0,yr,zr),(x0,yl,zl))
            self.quad((x1,bottom,zl),(x1,yl,zl),(x1,yr,zr),(x1,bottom,zr))
            self.quad((x0,bottom,zl),(x1,bottom,zl),(x1,bottom,zr),(x0,bottom,zr))
            self.quad((x0,yl,zl),(x0,yr,zr),(x1,yr,zr),(x1,yl,zl))
        zl, zr = sides[0], sides[-1]
        yl, yr = top[0], top[-1]
        self.quad((x0,bottom,zl),(x0,yl,zl),(x1,yl,zl),(x1,bottom,zl))
        self.quad((x0,bottom,zr),(x1,bottom,zr),(x1,yr,zr),(x0,yr,zr))


def material_index(document, name):
    return next(index for index, material in enumerate(document['materials']) if material['name'] == name)


def material_color(document, binary, index):
    for mesh in document['meshes']:
        for primitive in mesh['primitives']:
            if primitive['material'] == index:
                colors = read_accessor(document, binary, primitive['attributes']['COLOR_0'])
                return colors[0]
    raise ValueError(index)


def emit_mesh(document, binary, name, parts, material, color):
    triangles = np.asarray(parts.triangles, dtype=np.float64)
    normals = np.cross(triangles[:,1] - triangles[:,0], triangles[:,2] - triangles[:,0])
    lengths = np.linalg.norm(normals, axis=1)
    assert np.all(lengths > 1e-12)
    normals /= lengths[:, None]
    positions = triangles.reshape(-1,3)
    normal_values = np.repeat(normals,3,axis=0)
    colors = np.tile(color,(len(positions),1))
    attributes = {
        'POSITION': append_attribute(document,binary,positions,'VEC3'),
        'NORMAL': append_attribute(document,binary,normal_values,'VEC3'),
        'COLOR_0': append_attribute(document,binary,colors,'VEC4'),
    }
    binary.extend(b'\0' * (-len(binary) % 4))
    offset = len(binary)
    indices = np.arange(len(positions),dtype='<u4').tobytes()
    binary.extend(indices)
    view = len(document['bufferViews'])
    document['bufferViews'].append({'buffer':0,'byteOffset':offset,'byteLength':len(indices),'target':34963})
    accessor = len(document['accessors'])
    document['accessors'].append({'bufferView':view,'componentType':5125,'count':len(positions),'type':'SCALAR'})
    mesh_index = len(document['meshes'])
    document['meshes'].append({'name':name,'primitives':[{'attributes':attributes,'indices':accessor,'material':material,'mode':4}]})
    node_index = len(document['nodes'])
    document['nodes'].append({'name':name,'mesh':mesh_index})
    # Add beneath the original locomotive root, inside its existing orientation
    # wrapper. The cab, source animations and published model pivot stay intact.
    root = next(node for node in document['nodes'] if node.get('name') == 'No. 17 - locomotive')
    root['children'].append(node_index)
    return {'node':name,'triangles':len(triangles),'minimum':positions.min(axis=0).tolist(),
            'maximum':positions.max(axis=0).tolist()}


def build(source):
    assert hashlib.sha256(source).hexdigest() == '5e2ad11ce3ee6f6c04b9b4c563be8b13ac20abcdd62ccda67f3e265829f9797c'
    original, original_binary = read_glb(source)
    document = copy.deepcopy(original)
    binary = bytearray(original_binary[:original['buffers'][0]['byteLength']])
    frame = MeshParts()
    frame.saddle()
    # A cast plinth seats the curved smokebox support on the running plate.
    frame.box((1.66,1.465,-0.635),(2.72,1.555,0.635))
    # The lower firebox casing reaches the frame behind the rear boiler band.
    # Its rear face remains ahead of the measured cab standing position.
    frame.box((-1.76,1.480,-0.570),(-1.16,2.190,0.570))
    frame.box((-1.80,1.475,-0.625),(-1.12,1.625,0.625))
    # Three steel bearers span beneath both side tanks and meet the boiler.
    # Tank bottoms are Y=1.640, leaving 110 mm above the original deck.
    for x in [-1.26,-0.10,1.12]:
        frame.box((x-.115,1.490,-1.035),(x+.115,1.675,1.035))
        for side in [-1,1]:
            z = side*.82
            frame.box((x-.160,1.495,z-.205),(x+.160,1.555,z+.205))
    hardware = MeshParts()
    for z in [-.43,.43]:
        hardware.cylinder_x(2.620,2.650,1.635,z,.043)
        hardware.cylinder_x(-1.790,-1.760,1.750,z,.032)
        hardware.cylinder_x(-1.790,-1.760,2.015,z,.032)
    gunmetal = material_index(original,'gunmetal')
    steel = material_index(original,'steel')
    additions = [emit_mesh(document,binary,'Smokebox saddle, firebox and tank bearers',frame,gunmetal,
                           material_color(original,original_binary,gunmetal)),
                 emit_mesh(document,binary,'Support mounting bolts',hardware,steel,
                           material_color(original,original_binary,steel))]
    document['buffers'][0]['byteLength'] = len(binary)
    result = write_glb(document,binary)
    final, final_binary = read_glb(result)
    before = scene_geometry(original,original_binary)
    after = scene_geometry(final,final_binary)
    assert np.allclose(before['minimum'],after['minimum'],atol=1e-6)
    assert np.allclose(before['maximum'],after['maximum'],atol=1e-6)
    assert original.get('animations') == final.get('animations')
    assert original['materials'] == final['materials']
    assert original['meshes'] == final['meshes'][:len(original['meshes'])]
    assert original_binary[:original['buffers'][0]['byteLength']] == final_binary[:original['buffers'][0]['byteLength']]
    assert before['axles'] == after['axles']
    for index,node in enumerate(original['nodes']):
        if node.get('name') == 'No. 17 - locomotive':
            expected = copy.deepcopy(node)
            expected['children'] += [len(original['nodes']),len(original['nodes'])+1]
            assert final['nodes'][index] == expected
        else:
            assert final['nodes'][index] == node
    return result, {'sourceSha256':hashlib.sha256(source).hexdigest(),
                    'outputSha256':hashlib.sha256(result).hexdigest(),'outputBytes':len(result),
                    'sourceBounds':before,'finalBounds':after,'additions':additions,
                    'measuredDeckTopY':1.530,'measuredSmokeboxBottomY':1.604,
                    'measuredTankBottomY':1.640,'saddleOverlapM':0.030,
                    'cabAnchorSource':[-2.3,1.5845,-.65]}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    if args.source.suffix.lower()=='.zip':
        with ZipFile(args.source) as archive:source=archive.read('Quarry_No_17.glb')
    else:source=args.source.read_bytes()
    result,qa=build(source)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_bytes(result)
    args.output.with_suffix('.qa.json').write_text(json.dumps(qa,indent=2)+'\n')
    print(args.output,len(result),qa['outputSha256'])


if __name__=='__main__':
    main()
