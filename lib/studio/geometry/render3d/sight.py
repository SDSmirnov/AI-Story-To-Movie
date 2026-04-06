"""Whom a drawn sketch really shows: rays from its lens to each mannequin's parts, through the meshes it draws."""
import math
from collections import Counter

SEEN_MIN = 0.15  # of a body's parts in frame: a head over a rock is about a third
CUT = 'the section cut'
_NEAR_M = 1e-3  # depth under which a point has no place on screen


def covered(scene: dict, keys) -> dict[str, str]:
    """Mannequin key → what covers it most (an object's id, another key, CUT), for each with parts in frame and under
    SEEN_MIN of them in sight. scene: Scene.to_dict, the .scene.json beside a sketch."""
    import numpy as np  # comes with the engine, which is optional

    view, by_length = scene['view'], sorted(keys, key=len, reverse=True)
    lens, cut = np.array(view['position']), view.get('clip_start') or 0.0
    ahead = np.array(view['target']) - lens
    right = np.cross(ahead, (0.0, 0.0, 1.0))
    axes = np.column_stack([v / (np.linalg.norm(v) or 1.0) for v in (right, np.cross(right, ahead), ahead)])
    half = math.tan(math.radians(view['hfov']) / 2) * np.array([1.0, view['height_px'] / view['width_px']])
    parts: dict[str, list] = {}
    drawn = []  # (owner, vertices from the lens: right, up, ahead; faces; screen box)
    for mesh in scene['meshes']:
        key = None if mesh['group'] else next((k for k in by_length if mesh['name'].startswith(f'{k}-')), None)
        verts = (np.array(mesh['verts']) - lens) @ axes
        if key:
            parts.setdefault(key, []).append(verts.mean(axis=0))
        depth = verts[:, 2]
        if mesh.get('opacity', 1.0) >= 1 and depth.max() > _NEAR_M:  # sidecars before glass have none
            screen = verts[:, :2] / np.maximum(depth, _NEAR_M)[:, None]
            box = (screen.min(axis=0), screen.max(axis=0)) if depth.min() > _NEAR_M else (-math.inf, math.inf)
            drawn.append((key or mesh['group'] or mesh['name'], verts, mesh['faces'], box))
    out = {}
    for key, points in parts.items():
        rays = np.array([p for p in points if p[2] > _NEAR_M and (abs(p[:2]) <= p[2] * half).all()])
        if not len(rays):
            continue
        low, high = (rays[:, :2] / rays[:, 2:]).min(axis=0), (rays[:, :2] / rays[:, 2:]).max(axis=0)
        owners, corners = [], [np.empty((0, 3, 3))]
        for owner, verts, faces, box in drawn:
            if owner != key and verts[:, 2].min() < rays[:, 2].max() and (box[0] <= high).all() and (box[1] >= low).all():
                fans = [(f[0], f[i], f[i + 1]) for f in faces for i in range(1, len(f) - 1)]
                owners += [owner] * len(fans)
                corners.append(verts[np.array(fans, int).reshape(-1, 3)])
        a, b, c = np.moveaxis(np.concatenate(corners), 1, 0)
        e1, e2, normal = b - a, c - a, np.cross(b - a, c - a)
        seen, by = 0, Counter()
        for ray in rays:  # Möller–Trumbore from the lens; t: share of the way to the part
            if ray[2] < cut:
                by[CUT] += 1
                continue
            det = normal @ -ray
            inv = 1 / np.where(abs(det) < 1e-12, math.inf, det)
            side = np.cross(a, ray)
            u, v, t = -(e2 * side).sum(axis=1) * inv, (e1 * side).sum(axis=1) * inv, -(a * normal).sum(axis=1) * inv
            hit = np.flatnonzero((inv != 0) & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > cut / ray[2]) & (t < 0.999))
            if len(hit):
                by[owners[hit[t[hit].argmin()]]] += 1
            else:
                seen += 1
        if by and seen < SEEN_MIN * (seen + by.total()):
            out[key] = by.most_common(1)[0][0]
    return out
