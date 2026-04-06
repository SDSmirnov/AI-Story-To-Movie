"""Builders of what stands outside: cars, trees, pools, fences, kerbs."""
import math
import re

from lib.studio.geometry.render3d.mesh_prims import CREATED, _box, _chamfer_box, _cone, _cyl, _frame_box, _local, _prism, _sphere, _tube
from lib.studio.geometry.rooms.room_models import BIKES_M, open_bed


def _open_truck(obj, mats, floor, length):
    """A glass cab in front, at -Y, and behind it a bed: a floor, two sides and a tailgate, open on top."""
    (sx, sy, sz), rail = obj['size_m'], 0.45
    cab, low, wheel_r = sy - length, floor - 0.35, floor * 0.42
    _box(obj, 'body', mats, 'base', 0, 0, (low + floor) / 2 - sz / 2, sx * 0.94, sy, floor - low)
    _box(obj, 'cab', mats, 'base', 0, (cab - sy) / 2, floor + rail / 2 - sz / 2, sx * 0.94, cab, rail)
    _prism(obj, 'cabin', mats, 'glass', 0, (cab - sy) / 2 + cab * 0.15, (floor + rail) / 2, sx * 0.9, cab * 0.7, sx * 0.8, cab * 0.5,
           sz - floor - rail, shift_top_y=cab * 0.06)
    mid, back = sy / 2 - length / 2, sy / 2 - 0.03
    for dx in (-1, 1):
        _box(obj, f'bed-side-{dx}', mats, 'base', dx * (sx / 2 - 0.05), mid, floor + rail / 2 - sz / 2, 0.06, length, rail)
        _box(obj, f'headlight-{dx}', mats, 'light', dx * sx * 0.34, -sy / 2, floor - sz / 2, sx * 0.14, 0.04, 0.14)
        for name, y in (('f', -sy / 2 + cab * 0.45), ('r', mid)):
            _cyl(obj, f'wheel-{dx}-{name}', mats, 'dark', dx * (sx / 2 - 0.12), y, wheel_r - sz / 2, wheel_r, 0.24, axis='X')
    _box(obj, 'tailgate', mats, 'base', 0, back, floor + rail / 2 - sz / 2, sx * 0.94, 0.06, rail)


def _vehicle(obj, mats):
    if bed := open_bed(str(obj.get('label') or '')):
        return _open_truck(obj, mats, *bed)
    sx, sy, sz = obj['size_m']
    wheel_r = max(0.05, min(sz * 0.21, sy * 0.11))
    clearance = wheel_r * 0.42
    body_h = max(0.08, (sz - clearance) * 0.52)
    cabin_h = max(0.06, sz - clearance - body_h)
    body_z = -sz / 2 + clearance + body_h / 2

    # Tapered lower chassis (slightly narrower at the front nose -Y)
    _prism(obj, 'body', mats, 'base', 0, 0, body_z,
           sx * 0.94, sy * 0.94, sx * 0.90, sy * 0.92, body_h)

    # Front & rear bumpers + headlights
    bumper_h = max(0.03, body_h * 0.24)
    bumper_z = -sz / 2 + clearance + bumper_h * 0.6
    _chamfer_box(obj, 'bumper-f', mats, 'dark', 0, -sy / 2 + sy * 0.03, bumper_z,
                 sx * 0.95, max(0.03, sy * 0.06), bumper_h, bevel=0.008)
    _chamfer_box(obj, 'bumper-r', mats, 'dark', 0, sy / 2 - sy * 0.03, bumper_z,
                 sx * 0.95, max(0.03, sy * 0.06), bumper_h, bevel=0.008)
    for dx in (-1, 1):
        _box(obj, f'headlight-{dx}', mats, 'light',
             dx * (sx * 0.32), -sy * 0.47, body_z + body_h * 0.12,
             sx * 0.16, max(0.015, sy * 0.02), body_h * 0.20)

    # Sloped trapezoidal cabin greenhouse (windshield at -Y, roof, rear window at +Y)
    cabin_z = -sz / 2 + clearance + body_h + cabin_h / 2
    _prism(obj, 'cabin', mats, 'glass', 0, sy * 0.06, cabin_z,  # glass: riders show through it (street_cars.riders)
           sx * 0.86, sy * 0.58, sx * 0.74, sy * 0.34, cabin_h, shift_top_y=sy * 0.05)

    # 4 Wheels with hubcaps
    tire_w = max(0.035, sx * 0.11)
    for dx in (-1, 1):
        for dy in (-1, 1):
            wx = dx * (sx / 2 - tire_w / 2)
            wy = dy * (sy * 0.31)
            wz = -sz / 2 + wheel_r
            _cyl(obj, f'wheel-{dx}-{dy}', mats, 'dark', wx, wy, wz, wheel_r, tire_w, axis='X')
            _cyl(obj, f'rim-{dx}-{dy}', mats, 'light',
                 wx + dx * (tire_w * 0.52), wy, wz, wheel_r * 0.55, 0.01, axis='X')


_MAST_M, _MAST_AT = 5.0, -0.06  # its height over the hull's bottom; its place, a share of the length ahead of the middle


def _boat(obj, mats):
    """A hull, the bow at -Y, its gunwales round a low deck, and what its label has on it: a mast, a cabin, a motor. One
    under power or with a cabin ends in a flat transom, an older one in a stern post."""
    sx, sy, sz = obj['size_m']
    label = str(obj.get('label') or '').lower()
    modern = 'motor' in label or 'cabin' in label
    deck_z, wall = -sz / 2 + 0.36, 0.09
    waist = sy * 0.6
    aft = sy * 0.49 if modern else waist / 2
    long, mid = aft + waist / 2, (aft - waist / 2) / 2
    _box(obj, 'deck', mats, 'base', 0, mid, deck_z, sx * 0.86, long, 0.08)
    _prism(obj, 'keel', mats, 'dark', 0, mid, (deck_z - sz / 2) / 2, sx * 0.5, long * 0.75, sx * 0.86, long, deck_z + sz / 2)
    ends = (('bow', -1, sz * 0.75, 0.6 if modern else 1.3), *(() if modern else (('stern', 1, sz * 0.5, 0.8),)))
    for side in (-1, 1):
        _box(obj, f'gunwale-{side}', mats, 'accent', side * (sx - wall) / 2, mid, -sz * 0.05, wall, long, sz * 0.9)
        for tag, end, post, _ in ends:  # each side runs in to the post
            _tube(obj, f'{tag}-{side}', mats, 'accent', (side * (sx - wall) / 2, end * waist / 2, 0), (0, end * sy * 0.49, post * 0.4), sz * 0.36, 0.1)
    for tag, end, _, top in ends:
        _tube(obj, f'{tag}-post', mats, 'dark', (0, end * sy * 0.485, -sz * 0.05), (0, end * sy * 0.5, sz * top), 0.09, 0.07)
    if modern:
        _box(obj, 'transom', mats, 'accent', 0, aft, -sz * 0.05, sx, wall, sz * 0.9)
    if 'cabin' in label:
        _cabin(obj, mats, deck_z, 0.6 if 'sailing' in label else 2.05)
    elif 'motor' in label:
        _box(obj, 'console', mats, 'dark', 0, -sy * 0.06, deck_z + 0.5, sx * 0.4, 0.45, 1.0)
        _box(obj, 'windscreen', mats, 'light', 0, -sy * 0.06 - 0.2, deck_z + 1.2, sx * 0.5, 0.04, 0.4)
    if 'motor' in label:
        _box(obj, 'outboard', mats, 'dark', 0, aft + 0.2, 0.1, 0.4, 0.4, sz)
    if 'sailing' in label:
        _rig(obj, mats, deck_z, label)


def _cabin(obj, mats, deck_z, height):
    """Ahead of the middle: a wheelhouse people stand in, its windows open so that they are seen, or a yacht's low roof."""
    sx, sy, _ = obj['size_m']
    wide, long, y = sx * 0.62, sy * 0.3, -sy * 0.1
    sill = height if height < 1 else 1.0
    for side in (-1, 1):
        _box(obj, f'cabin-side-{side}', mats, 'light', side * wide / 2, y, deck_z + sill / 2, 0.06, long, sill)
        _box(obj, f'cabin-end-{side}', mats, 'light', 0, y + side * long / 2, deck_z + sill / 2, wide, 0.06, sill)
        for end in (-1, 1) if height > sill else ():
            _box(obj, f'cabin-post-{side}-{end}', mats, 'light', side * wide / 2, y + end * long / 2, deck_z + height / 2, 0.08, 0.08, height)
    _box(obj, 'cabin-roof', mats, 'accent', 0, y, deck_z + height, wide + 0.15, long + 0.25, 0.08)


def _rig(obj, mats, deck_z, label):
    """Mast and sail, its canvas up or a roll when furled: square on a yard across the boat; on one with a cabin a
    triangle behind the mast, along a boom."""
    sx, sy, sz = obj['size_m']
    yacht = 'cabin' in label
    y, foot, head = sy * _MAST_AT, -sz / 2, (sy if yacht else _MAST_M) - sz / 2
    low = deck_z + 1.9  # its foot clears the heads on deck
    _tube(obj, 'mast', mats, 'dark', (0, y, foot), (0, y, head), 0.09, 0.06)
    if yacht:
        boom = sy * 0.38
        _tube(obj, 'boom', mats, 'dark', (0, y, low), (0, y + boom, low), 0.05, 0.05)
        if 'furled' in label:
            _tube(obj, 'sail-roll', mats, 'light', (0, y + 0.1, low + 0.14), (0, y + boom * 0.95, low + 0.14), 0.13, 0.11)
        elif 'canvas up' in label:
            _prism(obj, 'sail', mats, 'light', 0, y + boom / 2, (low + head) / 2, 0.05, boom, 0.05, 0.1, head - low, shift_top_y=-boom / 2)
        return
    yard_z, half = head - 0.4, sx * 0.8
    _tube(obj, 'yard', mats, 'dark', (-half, y - 0.1, yard_z), (half, y - 0.1, yard_z), 0.05, 0.05)
    if 'furled' in label:
        _tube(obj, 'sail-roll', mats, 'light', (-half * 0.95, y - 0.1, yard_z - 0.14), (half * 0.95, y - 0.1, yard_z - 0.14), 0.13, 0.13)
    elif 'canvas up' in label:
        _prism(obj, 'sail', mats, 'light', 0, y - 0.25, (yard_z + low) / 2, half * 1.9, 0.05, half * 1.9, 0.05, yard_z - low, shift_top_y=0.12)


def _bike(obj, mats):
    """A two-wheeler by its category: wheels in line, fork, handlebars; a motorcycle's engine and tank, a bicycle's
    frame, a kick scooter's deck; front at -Y. Wider than high, it lies on its side; longer across, it stands side-on."""
    sx, sy, sz = obj['size_m']
    low = sz < sx < sy
    if low or sx > sy:
        _bike({**obj, 'size_m': [sz, sy, sx] if low else [sy, sx, sz], 'center_m': [0.0, 0.0, 0.0], 'yaw_degrees': 0.0}, mats)
        for mesh in CREATED[obj['id']]:
            mesh.verts = [_local(obj['center_m'], obj['yaw_degrees'], *((z, y, -x) if low else (-y, x, z)))
                          for x, y, z in mesh.verts]
        return
    kind = obj['category']
    z0 = -sz / 2
    wheel_r = sy * {'motorcycle': 0.155, 'bicycle': 0.19}.get(kind, 0.09)
    axle_y, tyre = sy / 2 - wheel_r, 0.11 if kind == 'motorcycle' else 0.04
    bar_y, bar_z = -axle_y + sz * 0.2, z0 + sz * 0.97
    for tag, y in (('f', -axle_y), ('r', axle_y)):
        _cyl(obj, f'wheel-{tag}', mats, 'accent', 0, y, z0 + wheel_r, wheel_r, tyre, axis='X')
        _cyl(obj, f'rim-{tag}', mats, 'light', 0, y, z0 + wheel_r, wheel_r * 0.68, tyre * 1.1, axis='X')
    _tube(obj, 'fork', mats, 'light', (0, -axle_y, z0 + wheel_r), (0, bar_y, bar_z), 0.025, 0.025)
    _cyl(obj, 'handlebar', mats, 'dark', 0, bar_y, bar_z, 0.018, sx, axis='X')
    if kind == 'kick_scooter':
        _box(obj, 'deck', mats, 'base', 0, 0, z0 + 0.13, 0.15, sy * 0.75, 0.04)
        return
    seat_z = z0 + min(BIKES_M[kind], sz * 0.9)
    _chamfer_box(obj, 'saddle', mats, 'dark', 0, sy * 0.17, seat_z - 0.04, sx * 0.28,
                 sy * (0.32 if kind == 'motorcycle' else 0.14), 0.08)
    if kind == 'motorcycle':
        _chamfer_box(obj, 'engine', mats, 'dark', 0, 0, z0 + sz * 0.38, sx * 0.3, sy * 0.36, sz * 0.28)
        _chamfer_box(obj, 'tank', mats, 'base', 0, -sy * 0.08, z0 + sz * 0.68, sx * 0.24, sy * 0.24, sz * 0.18)
        return
    crank, seat, head = (0, 0, z0 + 0.3), (0, sy * 0.17, seat_z - 0.06), (0, bar_y, z0 + sz * 0.78)
    for n, (a, b) in enumerate(((crank, seat), (crank, head), (seat, head), (crank, (0, axle_y, z0 + wheel_r)),
                                (seat, (0, axle_y, z0 + wheel_r)))):
        _tube(obj, f'frame-{n}', mats, 'base', a, b, 0.02, 0.02)


def _crate(obj, mats):
    sx, sy, sz = obj['size_m']
    batten = max(0.022, min(sx, sy, sz) * 0.08)
    relief = max(0.008, min(sx, sy) * 0.02)

    # Recessed core box
    _box(obj, 'core', mats, 'base', 0, 0, 0,
         max(0.02, sx - 2 * relief), max(0.02, sy - 2 * relief), max(0.02, sz - 2 * relief))

    # Top, bottom, and corner framing battens
    _frame_box(obj, 'face-f', mats, 'dark', 0, -sy / 2 + batten / 2, 0, sx, batten, sz, batten, batten)
    _frame_box(obj, 'face-b', mats, 'dark', 0, sy / 2 - batten / 2, 0, sx, batten, sz, batten, batten)
    for dx in (-1, 1):
        _box(obj, f'side-top-{dx}', mats, 'dark', dx * (sx / 2 - batten / 2), 0, sz / 2 - batten / 2,
             batten, sy, batten)
        _box(obj, f'side-bot-{dx}', mats, 'dark', dx * (sx / 2 - batten / 2), 0, -sz / 2 + batten / 2,
             batten, sy, batten)

    # Diagonal cross-brace slat on front & back faces
    diag_len = math.hypot(max(0.02, sx - 2 * batten), max(0.02, sz - 2 * batten)) * 0.92
    diag_ang = math.degrees(math.atan2(max(0.02, sx - 2 * batten), max(0.02, sz - 2 * batten)))
    for dy in (-1, 1):
        _box(obj, f'diag-{dy}', mats, 'dark',
             0, dy * (sy / 2 - batten * 0.45), 0,
             batten * 0.9, batten * 0.85, diag_len, roll_y=diag_ang)


TRUNK_MAX_R_M = 0.25


_PALM = re.compile(r'palm', re.I)
_CONIFER = re.compile(r'conifer|pine|fir\b|spruce|cypress|cedar|thuja|larch', re.I)
CROWN_FROM, CROWN_SPREAD = 0.28, 0.16  # a crown's foot and half-width, shares of the tree's height
# lobes of a broadleaf crown: (x, y) in half-widths, height up the crown, radius in half-widths, tone
_LOBES = ((0.0, 0.0, 0.30, 0.85, 'base'), (0.45, 0.20, 0.22, 0.60, 'light'), (-0.48, 0.10, 0.36, 0.62, 'base'),
          (0.10, -0.45, 0.44, 0.62, 'light'), (0.35, 0.05, 0.58, 0.58, 'base'), (-0.25, -0.15, 0.68, 0.55, 'light'),
          (0.05, 0.10, 0.84, 0.46, 'base'))


def trunk_r_m(foot: float) -> float:
    return min(TRUNK_MAX_R_M, max(0.03, foot * 0.06))  # a grove's footprint is no trunk


def _tree(obj, mats):
    """A trunk and its crown by the tree's kind, sized by the anchor's height and spread: a palm's on top of its trunk
    (its anchor is the trunk), a conifer's tiers, a broadleaf's lobes from a low foot up. One ball high on a bare pole
    was rendered as a clipped topiary."""
    sx, sy, sz = obj['size_m']
    z0, foot = -sz / 2, min(sx, sy)
    trunk_r = trunk_r_m(foot)
    kind = f"{obj['id']} {obj.get('label') or ''}"
    if _PALM.search(kind):
        crown_r = min(sz / 3, max(0.12, foot * 0.30, sz * 0.12))
        trunk_h = sz - crown_r
        _sphere(obj, 'canopy', mats, 'base', 0, 0, sz / 2 - crown_r, crown_r, subdivisions=1)
    else:
        half, crown_z, crown_h = max(foot / 2, sz * CROWN_SPREAD), z0 + sz * CROWN_FROM, sz * (1 - CROWN_FROM)
        if _CONIFER.search(kind):
            trunk_h = sz * CROWN_FROM + 0.1
            tier_h = crown_h * 0.5
            for i, (up, wide, mat) in enumerate(((0.0, 1.0, 'base'), (0.25, 0.75, 'light'), (0.5, 0.5, 'base'))):
                _cone(obj, f'canopy-{i}', mats, mat, 0, 0, crown_z + crown_h * up + tier_h / 2, half * wide,
                      0.02 if up == 0.5 else half * wide * 0.35, tier_h)
        else:
            trunk_h = sz * CROWN_FROM + crown_h * 0.3
            for i, (ox, oy, up, spread, mat) in enumerate(_LOBES):
                r = min(half * spread, crown_h / 2)
                z = min(sz / 2 - r, max(crown_z + r * 0.8, crown_z + crown_h * up))
                _sphere(obj, f'canopy-{i}', mats, mat, half * ox, half * oy, z, r, subdivisions=1)
    _cyl(obj, 'trunk', mats, 'dark', 0, 0, z0 + trunk_h / 2, trunk_r, trunk_h)
    flare_h = min(0.18, sz * 0.12)
    _cone(obj, 'root-flare', mats, 'dark', 0, 0, z0 + flare_h / 2, trunk_r * 1.8, trunk_r, flare_h)


POOL_DEPTH_SHOWN_M = 0.06  # water a little below its coping: a pool is read from above, never as a block
COPING_M = 0.3


def _pool(obj, mats):
    """A pool at ground level whatever height its anchor states: coping round a sunken water sheet."""
    sx, sy, sz = obj['size_m']
    z0, c = -sz / 2, min(COPING_M, sx / 4, sy / 4)
    _box(obj, 'water', mats, 'base', 0, 0, z0 + 0.01, sx - 2 * c, sy - 2 * c, 0.02)
    for name, x, y, w, d in (('coping-n', 0, sy / 2 - c / 2, sx, c), ('coping-s', 0, -sy / 2 + c / 2, sx, c),
                             ('coping-e', sx / 2 - c / 2, 0, c, sy - 2 * c), ('coping-w', -sx / 2 + c / 2, 0, c, sy - 2 * c)):
        _box(obj, name, mats, 'light', x, y, z0 + POOL_DEPTH_SHOWN_M / 2, w, d, POOL_DEPTH_SHOWN_M)


def _parasol(obj, mats):
    """A parasol: weighted base, pole, and a shallow canopy at the anchor's height; open beneath."""
    sx, sy, sz = obj['size_m']
    z0, r = -sz / 2, max(0.5, min(sx, sy, 3.0) / 2)
    canopy_h = min(0.5, sz * 0.2)
    _cyl(obj, 'base', mats, 'dark', 0, 0, z0 + 0.04, 0.22, 0.08)
    _cyl(obj, 'pole', mats, 'dark', 0, 0, z0 + (sz - canopy_h) / 2, 0.025, sz - canopy_h)
    _cone(obj, 'canopy', mats, 'base', 0, 0, sz / 2 - canopy_h / 2, r, 0.05, canopy_h)


def _hedge(obj, mats):
    """A clipped hedge: a solid base with rounded foliage tufts along its top."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    body_h = sz * 0.78
    _chamfer_box(obj, 'body', mats, 'base', 0, 0, z0 + body_h / 2,
                 sx * 0.98, sy, body_h, bevel=min(0.08, sy * 0.2))
    n_tufts = max(2, min(14, round(sx / 0.5)))
    r = max(0.06, min(sy * 0.55, sz * 0.22, sx / n_tufts * 0.6))
    for i in range(n_tufts):
        x = -sx / 2 + (i + 0.5) * sx / n_tufts
        _sphere(obj, f'tuft-{i}', mats, 'light', x, 0, z0 + body_h, r, subdivisions=1)


def _lamppost(obj, mats):
    """A street lamp: stepped base, slim pole, lantern head and a glowing globe."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    radius = min(sx, sy) / 2
    base_h = max(0.05, sz * 0.08)
    head_h = max(0.12, sz * 0.18)
    head_z = sz / 2 - head_h / 2
    pole_top = head_z - head_h / 2
    pole_h = max(0.1, pole_top - (z0 + base_h))

    _cyl(obj, 'base', mats, 'dark', 0, 0, z0 + base_h / 2, radius * 0.95, base_h)
    _cyl(obj, 'pole', mats, 'base', 0, 0, z0 + base_h + pole_h / 2,
         max(0.018, radius * 0.12), pole_h)
    _cone(obj, 'lantern', mats, 'light', 0, 0, head_z, radius * 0.50, radius * 0.32, head_h)
    _cyl(obj, 'cap', mats, 'dark', 0, 0, sz / 2 - max(0.01, sz * 0.01),
         radius * 0.36, max(0.02, sz * 0.02))
    _sphere(obj, 'glow', mats, 'light', 0, 0, head_z, radius * 0.22, subdivisions=1)


def _bench(obj, mats):
    """A slatted seat and back on end frames."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    seat_h = sz * 0.50
    seat_t = max(0.04, sz * 0.08)
    leg_w = max(0.05, min(0.12, sx * 0.05))
    depth = max(0.1, sy)

    for side in (-1, 1):
        x = side * (sx / 2 - leg_w / 2)
        _chamfer_box(obj, f'leg-{side}', mats, 'dark', x, 0, z0 + (seat_h - seat_t) / 2,
                     leg_w, depth * 0.82, seat_h - seat_t, bevel=0.008)
        _chamfer_box(obj, f'arm-{side}', mats, 'dark', x, -depth * 0.02,
                     z0 + seat_h + (sz - seat_h) * 0.32,
                     leg_w, depth * 0.9, max(0.04, sz * 0.05), bevel=0.008)

    n_slats = max(3, min(6, round(depth / 0.12)))
    for i in range(n_slats):
        y = -depth / 2 + (i + 0.5) * depth / n_slats
        _chamfer_box(obj, f'seat-slat-{i}', mats, 'base', 0, y,
                     z0 + seat_h - seat_t / 2, sx * 0.98, depth / n_slats * 0.85,
                     seat_t, bevel=0.006)

    back_h = max(0.08, sz - seat_h)
    n_back = max(2, min(4, round(back_h / 0.16)))
    for i in range(n_back):
        z = z0 + seat_h + (i + 0.5) * back_h / n_back
        _box(obj, f'back-slat-{i}', mats, 'base', 0, depth / 2 - 0.04, z,
             sx * 0.98, max(0.03, depth * 0.08), back_h / n_back * 0.8)


def _fence(obj, mats):
    """Posts and rails with pickets, or an iron gate with vertical bars and a brace."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    thick = max(0.05, min(0.14, sy))
    post_w = max(0.06, min(0.14, sx * 0.04))
    n_posts = max(2, min(12, round(sx / 1.6) + 1))
    gate = obj.get('category') == 'gate'

    for i in range(n_posts):
        x = -sx / 2 + post_w / 2 + i * (sx - post_w) / (n_posts - 1)
        _chamfer_box(obj, f'post-{i}', mats, 'dark', x, 0, z0 + sz / 2,
                     post_w, thick, sz, bevel=0.008)
        cap_h = post_w * 0.8
        _cone(obj, f'post-cap-{i}', mats, 'dark', x, 0, sz / 2 - cap_h / 2,
              post_w * 0.72, 0.004, cap_h)

    rail_h = max(0.03, min(0.08, sz * 0.07))
    for frac in (0.22, 0.55, 0.90):
        _box(obj, f'rail-{int(frac * 100)}', mats, 'base', 0, 0, z0 + sz * frac,
             sx, thick * 0.7, rail_h)

    inner = max(0.05, sx - 2 * post_w)
    if gate:
        n_bars = max(3, min(12, round(inner / 0.22)))
        bar_w = max(0.02, min(0.05, inner / (n_bars * 4)))
        for i in range(n_bars):
            x = -inner / 2 + (i + 0.5) * inner / n_bars
            _box(obj, f'bar-{i}', mats, 'base', x, 0, z0 + sz * 0.55,
                 bar_w, thick * 0.45, sz * 0.86)
        diag = math.hypot(inner, sz * 0.8)
        _box(obj, 'brace', mats, 'dark', 0, 0, z0 + sz * 0.55,
             max(0.03, thick * 0.5), thick * 0.5, diag * 0.9,
             roll_y=math.degrees(math.atan2(sz * 0.8, inner)))
    else:
        n_pickets = max(4, min(40, round(inner / 0.18)))
        pick_w = max(0.02, min(0.06, inner / (n_pickets * 3)))
        for i in range(n_pickets):
            x = -inner / 2 + (i + 0.5) * inner / n_pickets
            _prism(obj, f'picket-{i}', mats, 'base', x, 0, z0 + sz * 0.55,
                   pick_w, thick * 0.4, pick_w * 0.55, thick * 0.4, sz * 0.88)


def _curb(obj, mats):
    """A raised kerb edge along the front of a paved strip, with expansion joints."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    lip = max(0.06, min(0.25, sy * 0.3))
    _chamfer_box(obj, 'slab', mats, 'base', 0, 0, z0 + sz / 2,
                 sx, sy, sz, bevel=min(0.015, sz * 0.15))
    _chamfer_box(obj, 'lip', mats, 'light', 0, -sy / 2 + lip / 2, z0 + sz * 0.85,
                 sx, lip, sz * 0.3, bevel=min(0.01, sz * 0.1))
    n_joints = max(2, min(14, round(sx / 1.2)))
    for i in range(1, n_joints):
        x = -sx / 2 + i * sx / n_joints
        _box(obj, f'joint-{i}', mats, 'dark', x, 0, sz / 2 + 0.002,
             max(0.01, sx / n_joints * 0.03), sy * 0.9, 0.008)


def _sidewalk(obj, mats):
    """A paved sidewalk: the kerb slab plus a paving grid."""
    _curb(obj, mats)
    sx, sy, sz = obj['size_m']
    _box(obj, 'seam-long', mats, 'dark', 0, 0, sz / 2 + 0.003, sx, 0.02, 0.008)
    n_rows = max(2, min(8, round(sy / 1.2)))
    for i in range(1, n_rows):
        y = -sy / 2 + i * sy / n_rows
        _box(obj, f'seam-row-{i}', mats, 'dark', 0, y, sz / 2 + 0.003, sx * 0.9, 0.02, 0.008)
