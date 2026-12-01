"""Build the same road-safe structure for the visual and native collision models."""
from argparse import ArgumentParser
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import struct
import sys


def read_plans():
    plan_path = Path(__file__).with_name('bridge_road_clearance.json')
    return json.loads(plan_path.read_text())


def portal(mesh, recipe, z, legs, deck_bottom, timber):
    first, last = legs
    left, right = first[0], last[0]
    color = recipe.mix(recipe.TIMBER, recipe.STEEL, .15) if timber else recipe.STEEL
    height = (.66 if timber else .55) if right-left >= 8 else (.40 if timber else .32)
    width = .58 if timber else .78
    top = deck_bottom + .035
    underside = top - height
    # Wide transverse bearing beam with all vertical supports outside the road.
    mesh.box(((left+right)*.5, top-height*.5, z),
             (right-left+width*.90, height, width+.18), color)
    for offset, depth in legs:
        foot = min(-depth-.22, underside-.90)
        mesh.box((offset, (foot+underside)*.5, z),
                 (width, underside-foot+.03, width), color)
        mesh.box((offset, foot+.20, z), (1.02, .58, 1.41), recipe.STONE)
        mesh.box((offset, underside-.08, z), (width+.16, .24, width+.14), recipe.CAP)
        # Upper haunches stabilize the beam while clearing the traffic envelope.
        if right-left >= 6:
            toward_center = 1 if offset == left else -1
            mesh.beam((offset, underside-.48, z),
                      (offset+toward_center*.68, underside+.06, z),
                      .18 if timber else .23, .26, color)


def build_structure(mesh, recipe, layout, plan, length, *, collider_wall=None):
    drawing = collider_wall is None
    profile = layout['profile']
    timber = profile == 'trestle'
    supports = plan['supports']
    if timber:
        bottom = recipe.build_trestle_deck(mesh, length)
    elif profile == 'lattice':
        bottom = recipe.build_lattice(mesh, length)
    else:
        bottom = recipe.build_steel(mesh, length, len(supports)+1, profile)
    if drawing:
        recipe.build_timbers(mesh, length, profile)

    def wall(x, z, width, depth, bed, cap):
        if drawing:
            recipe.masonry(mesh, x, z, width, depth, bed, cap)
        else:
            collider_wall(mesh, x, z, width, depth, bed, cap)

    support_width = 5.80 if profile in ('pony', 'road', 'lattice') else 4.82
    cap = bottom - (.09 if profile == 'road' else .147)
    for index, (side, depth) in enumerate(zip((-1, 1), layout['abutment_depth'])):
        if depth is None:
            continue
        center = side*(length*.5+.27)
        foundation = min(-depth, cap-.85)-.26
        wall_cap = min(cap, -.98) if index in layout.get('trestle_bearings', []) else cap
        wall(0, center, support_width, 1.45, foundation, wall_cap)
        if wall_cap < cap:
            for wing in (-1, 1):
                mesh.box((wing*2.64, (wall_cap+cap)*.5, center),
                         (.74, cap-wall_cap, 1.49), recipe.CAP)
        for wing in (-1, 1):
            wall(wing*(support_width*.5-.31), center+side*.45,
                 .58, 2.05, foundation, cap+.41)

    # Keep the normal bracing within each continuous run of bents. A run
    # stops at a drive-through bay, where low diagonals would cross a lane.
    run_stations, run_depths = [], []
    for piece in supports:
        position = piece['station']-length*.5
        if timber and (piece.get('break_braces') or 'legs' in piece):
            recipe.build_trestle_bents(mesh, run_stations, run_depths, bottom)
            run_stations.clear()
            run_depths.clear()
        if 'legs' in piece:
            portal(mesh, recipe, position, piece['legs'], bottom, timber)
        elif timber:
            run_stations.append(position)
            run_depths.append(piece['depth'])
        else:
            pier_width = support_width if profile in ('pony', 'road', 'lattice') else 3.86
            thickness = min(2.45,1.15+layout['rail_to_bed']/15)
            wall(0, position, pier_width, thickness, -piece['depth']-.32, bottom-.06)
    if timber:
        recipe.build_trestle_bents(mesh, run_stations, run_depths, bottom)
    return bottom


def load_source(path, module_name):
    spec = importlib.util.spec_from_file_location(module_name,path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_road_models(source, output):
    """Preserve the placement and marker of each tile in installed maps."""
    plans = read_plans()
    for line in ('mountain','perimeter'):
        folder = source/f'main-{line}'
        layouts = {row['name']: row for row in json.loads((folder/'bridge_layout.json').read_text())}
        tiles = json.loads((folder/'bridge_tiles.json').read_text())
        recipe = load_source(folder/'build_bridge.py', f'{line}_bridge_mesh')
        # The original route placement tool imports that route's mesh recipe.
        sys.path.insert(0,str(folder))
        try:
            layout_module=load_source(folder/'place_bridges.py',f'{line}_placement')
        finally:
            sys.path.pop(0)
            sys.modules.pop('build_bridge', None)
        for tile in tiles:
            name=tile['name']
            if name not in plans:
                continue
            layout=layouts[name]
            route=layout_module.RouteSection(layout['centerline'])
            mesh=recipe.Mesh(17)
            bottom=build_structure(mesh,recipe,layout,plans[name],route.length)
            scale, = struct.unpack('<f',struct.pack('<I',0x3f804000+0x1000*tile['markerOrdinal']))
            layout_module.transform_span(mesh,route,tile['position'],scale)
            model=recipe.GLB()
            report={
                'bridge': name,
                'rail_to_pavement_m':layout.get('minimum_rail_height_over_pavement_m'),
                'visible_girder_bottom_m':bottom,
                'vehicle_crossings':[road['name'] for road in plans[name]['roads']],
            }
            _,_,index=model.mesh(mesh,report)
            model.document['nodes'].append({'name':name,'mesh':index})
            model.document['scenes'][0]['nodes'].append(0)
            path=output/tile['file']
            model.write(path)
            with path.open('rb') as file:
                print(path.name,hashlib_digest(file),flush=True)


def hashlib_digest(file):
    digest=sha256()
    while chunk := file.read(1048576):
        digest.update(chunk)
    return digest.hexdigest()


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    options=parser.parse_args()
    options.output.mkdir(parents=True,exist_ok=True)
    make_road_models(options.source,options.output)
