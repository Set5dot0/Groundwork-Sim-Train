"""Render the surveyed railway plan and its vertical profile on one sheet."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

import matplotlib
matplotlib.use('Agg')
import matplotlib.patheffects as effects
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource, LinearSegmentedColormap, ListedColormap
from matplotlib.ticker import MaxNLocator
import numpy as np


BACKGROUND = '#101c19'
INK = '#f0eee0'
MUTED = '#9fb2a4'
RAIL = '#ffe1a0'
GIRDER = '#72e2e7'
STATION = '#ff936e'


def load_map(stock):
    with ZipFile(stock) as archive:
        project = json.loads(archive.read('project.json'))
        size = project['dimensions']
        shape = size['pointsZ'], size['pointsX']
        cell = size['cellSizeM']
        extent = [size['originX'] - cell / 2, size['originX'] + (shape[1] - .5) * cell,
                  size['originZ'] - cell / 2, size['originZ'] + (shape[0] - .5) * cell]
        height = np.frombuffer(archive.read('terrain/runtime-height.f32'), '<f4').reshape(shape)
        water = np.frombuffer(archive.read('terrain/water-depth.f32'), '<f4').reshape(shape)
        surfaces = np.frombuffer(archive.read('terrain/runtime-surface.u8'), 'u1').reshape(shape)
    return extent, height, water, surfaces


def add_label(axis, name, x, z, offset=(8, 8), color=INK):
    label = axis.annotate(name, (x, z), xytext=offset, textcoords='offset points',
                          fontsize=9, color=color, fontweight='medium')
    label.set_path_effects([effects.withStroke(linewidth=3, foreground=BACKGROUND)])


def draw(stock, route, output):
    extent, height, water, surfaces = load_map(stock)
    xyz = np.asarray(route['points'])
    closed = np.vstack((xyz, xyz[:1]))
    projected = closed[:, [0, 2]]
    station = np.r_[0, np.cumsum(np.linalg.norm(np.diff(closed, axis=0), axis=1))]
    planned_stations = route.get('stations_m')
    if planned_stations is not None and len(planned_stations) + 1 == len(station):
        planned_stations = np.r_[planned_stations, route['length_m']]
    else:
        planned_stations = station
    start = np.array([np.interp(route['startM'], station, axis) for axis in closed.T])
    landmarks = route.get('preview_landmarks', [])

    fig = plt.figure(figsize=(12, 9), facecolor=BACKGROUND)
    grid = fig.add_gridspec(2, 1, left=.075, right=.95, top=.865, bottom=.085,
                            hspace=.26, height_ratios=[4.25, 1])
    plan, profile = fig.add_subplot(grid[0]), fig.add_subplot(grid[1])
    plan.set_anchor('W')
    fig.text(.075, .949, 'Quarry Mountain Railway', fontsize=29, color=INK,
             fontweight='semibold', va='top')
    length = station[-1]
    fig.text(.076, .899, f'MAIN MAP v2   /   {length:,.0f} m LOOP   /   {len(route["bridges"])} RAIL BRIDGES',
             fontsize=11, color=MUTED, fontweight='medium', va='top')

    palette = LinearSegmentedColormap.from_list('terrain', ['#43544b', '#55704f', '#68785b', '#9c9b7b'])
    shade = LightSource(azdeg=300, altdeg=39).shade(height, palette, vmin=-4, vmax=38,
                                                     blend_mode='soft', vert_exag=1.1)
    plan.imshow(shade, extent=extent, origin='lower', interpolation='bilinear')
    plan.imshow(np.ma.masked_where(water < .24, water), extent=extent, origin='lower',
                cmap=ListedColormap(['#3b6771']), alpha=.89, interpolation='nearest')
    plan.imshow(np.ma.masked_where(surfaces != 3, surfaces), extent=extent, origin='lower',
                cmap=ListedColormap(['#c1bb9b']), alpha=.72, interpolation='nearest')
    plan.plot(*projected.T, color='#26352d', linewidth=5.3, zorder=4, solid_joinstyle='round')
    plan.plot(*projected.T, color=RAIL, linewidth=2.35, zorder=5, label='Railway')

    for idx, bridge in enumerate(route['bridges']):
        source, end = np.interp([bridge['start_m'], bridge['end_m']], planned_stations, station)
        lower, upper = source % station[-1], end % station[-1]
        sections = [(lower, upper)] if upper > lower else [(lower, station[-1]), (0, upper)]
        for lo, hi in sections:
            points = np.linspace(lo, hi, max(2, int((hi - lo) * 2)))
            plan.plot(*(np.interp(points, station, column) for column in projected.T),
                      color=GIRDER, linewidth=2.9, solid_capstyle='round', zorder=6,
                      label='Bridge' if idx == 0 and lo == lower else None)
            profile.axvspan(lo, hi, facecolor=GIRDER, alpha=.20)

    plan.scatter(start[0], start[2], color=STATION, s=54, linewidths=.9,
                 edgecolor=BACKGROUND, zorder=7, label='No. 17 spawn')
    plan.legend(loc='lower right', frameon=True, framealpha=.93, facecolor=BACKGROUND,
                edgecolor='#71877b', labelcolor=INK, fontsize=9)
    for landmark in landmarks:
        add_label(plan, landmark['name'], *landmark['xz'], tuple(landmark.get('offset', [8, 8])))

    world = np.vstack((projected, [landmark['xz'] for landmark in landmarks])) if landmarks else projected
    bounds_min, bounds_max = world.min(axis=0) - 42, world.max(axis=0) + 42
    # North is decreasing game Z, as in the official map project coordinates.
    plan.set(xlim=[bounds_min[0], bounds_max[0]], ylim=[bounds_max[1], bounds_min[1]],
             xlabel='World X (m)', ylabel='World Z (m)')
    plan.grid(color='#d5dccc', alpha=.19, lw=.65)
    x, z = bounds_min + np.array([17, 20])
    plan.annotate('N', (x, z), (x, z + 34), color=INK, fontsize=10, ha='center',
                  arrowprops={'arrowstyle': '-|>', 'color': INK, 'lw': 1.15})

    fig.canvas.draw()
    panel_left = plan.get_position().x1 + .055
    if panel_left < .77:
        grade = 100 * float(route['max_grade'])
        straights = [piece['length_m'] for piece in route.get('segments', ()) if piece['kind'] == 'straight']
        first = ('Longest straightaway', f'{max(straights):.0f} m') if straights else ('Loop length', f'{length:,.0f} m')
        stats = (first, ('Maximum grade', f'{grade:.1f}%'),
                 ('No. 17 spawn', f'X {start[0]:.1f}  /  Z {start[2]:.1f}'))
        for index, (title, value) in enumerate(stats):
            top = .82 - index * .136
            fig.text(panel_left, top, title, fontsize=9, color=MUTED, va='top')
            fig.text(panel_left, top - .037, value, fontsize=15, color=INK,
                     fontweight='semibold', va='top')

    ground = np.r_[route['ground_y'], route['ground_y'][0]]
    profile.set_facecolor('#192723')
    profile.fill_between(station, ground, min(ground) - 1.7, color='#455345')
    profile.plot(station, ground, color='#829680', linewidth=.85, label='Stock ground')
    profile.plot(station, closed[:, 1], color=RAIL, linewidth=2, label='Railhead')
    profile.axvline(route['startM'], color=STATION, linewidth=1.25, alpha=.95)
    profile.legend(loc='upper right', frameon=False, labelcolor=INK, ncol=2, fontsize=8)
    profile.set(xlim=(0, station[-1]), xlabel='Distance around the route (m)', ylabel='Height (m)')
    profile.yaxis.set_major_locator(MaxNLocator(4))
    profile.grid(color='#d5dccc', alpha=.14, lw=.65)

    for axis in (plan, profile):
        axis.tick_params(axis='both', colors=MUTED, labelsize=8)
        axis.xaxis.label.set_color(MUTED)
        axis.yaxis.label.set_color(MUTED)
        for spine in axis.spines.values():
            spine.set_color('#738578')

    fig.savefig(output, dpi=168, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('route', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    draw(args.stock, json.loads(args.route.read_text()), args.output)
