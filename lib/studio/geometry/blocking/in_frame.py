"""Who the frame shows: seen, cut by its edge, hidden behind another."""
from lib.studio.geometry.blocking.blocking import Camera, project, projector
from lib.studio.geometry.blocking.formation import GROUP_MAX
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, _parts, _segment_hits
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.positions.positions import Pose


def _through(camera: Camera, pose: Pose, point, inset: float = 0.0) -> bool:
    """The line to the point passes the window a person outside the room is seen through, `inset` metres inside its
    jambs; true of anyone inside."""
    if not pose.past:
        return True
    along = [inset * (o == 0) for o in pose.past.out] + [0.0]
    return _segment_hits(camera.position, point, [v + i for v, i in zip(pose.past.lo, along)],
                         [v - i for v, i in zip(pose.past.hi, along)], 0.0)


def _hidden(camera: Camera, poses: dict[str, Pose], names: list[str], room_m, ots: str | None = None) -> int:
    """How many of these people have their head covered by another of them (the over-the-shoulder partner is
    meant to be in front and covers nobody, and is not counted)."""
    framed = {n: poses[n] for n in names if n != ots}
    return sum(_covered(camera, n, framed, room_m) for n in framed)


def _covered(camera: Camera, name: str, poses: dict[str, Pose], room_m) -> bool:
    """Someone's head is behind another body; a group's when each of its people's is."""
    return all(_blocked_by(camera.position, _head(p, room_m), poses, room_m, name) for p in poses[name].members)


def _shown(shot: tuple, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """People a panel_camera shot shows at all: head or chest on frame, or a body at its edge (a shoulder)."""
    cam = shot[0]
    return sum(n == shot[3] or bool(_seen(cam, poses, [n], room_m) or _edge_of_frame(cam, poses[n], room_m))
               for n in names)


def _visible(shot: tuple, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """People a shot shows (_shown) whose head nobody covers: the over-the-shoulder partner counts as shown."""
    return sum(n == shot[3] or bool(_shown(shot, poses, [n], room_m)
                                    and not _covered(shot[0], n, poses, room_m))
               for n in names)


_PEEK_MIN_AREA = 0.015  # share of the frame someone whose head is covered shows past whoever covers it, else a sliver
_CELLS = 40  # the frame's grid, each way, their bodies are told apart on


def _peeks(camera: Camera, name: str, poses: dict[str, Pose], room_m) -> bool:
    """Someone whose head another covers, yet whose body shows past them (CRAB S2P3: Guo's back past Chen's head)."""
    nearest, at = {}, projector(camera)  # frame cell → (depth, who)

    def draw(who: str, a, b, c) -> None:
        us, vs, zs = zip(a, b, c)
        if min(zs) <= 0.05 or max(us) < 0 or min(us) > 1 or max(vs) < 0 or min(vs) > 1:
            return
        if max(max(us) - min(us), max(vs) - min(vs)) > 1 / _CELLS:
            ab, bc, ca = (tuple((p + q) / 2 for p, q in zip(*side)) for side in ((a, b), (b, c), (c, a)))
            for part in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)):
                draw(who, *part)
            return
        u, v, z = sum(us) / 3, sum(vs) / 3, sum(zs) / 3
        if 0 <= u < 1 and 0 <= v < 1:
            cell = int(u * _CELLS), int(v * _CELLS)
            nearest[cell] = min(nearest.get(cell, (z, who)), (z, who))

    for who, pose in poses.items():
        if who == name or not pose.surrounds:  # a ring opens for the lens
            for _, _, tris in _parts(pose, tuple(room_m), proxy=False):
                for tri in tris:
                    draw(who, *map(at, tri))
    return sum(who == name for _, who in nearest.values()) >= _PEEK_MIN_AREA * _CELLS ** 2


def _seen(camera: Camera, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """How many of these people have their head or chest on the frame; a group, any of its people."""
    def on_frame(pose: Pose) -> bool:
        x, y = pose.metres(room_m)
        return any(z > 0 and 0 <= u <= 1 and 0 <= v <= 1 and _through(camera, pose, point)
                   for point in ((x, y, pose.head_z - drop) for drop in (0.0, 0.45))
                   for u, v, z in [project(camera, point)])
    return sum(any(map(on_frame, poses[n].members)) for n in names)


def in_shot(b: RoomBlocking, name: str) -> int:
    """How many of a group the frame shows, of a bigger one than is drawn in proportion; at least one of whoever is framed."""
    members = b.poses[name].members if name in b.poses else ()
    if len(members) < 2:
        return b.heads(name)
    seen = sum(_seen(b.camera, {name: p}, [name], b.room_m) for p in members)
    return max(1, round(b.heads(name) * seen / max(len(members), min(b.heads(name), GROUP_MAX))))  # one of a ring stood aside


def _heads(camera: Camera, poses: dict[str, Pose], names, room_m) -> int:
    """How many of these people have their head on the frame: _seen takes a chest under the frame's edge too."""
    return sum(z > 0 and 0 <= u <= 1 and 0 <= v <= 1 for n in names for u, v, z in [project(camera, _head(poses[n], room_m))])


_EDGE_MIN_AREA = 0.04  # share of the frame a partly visible mannequin covers to read as a shoulder, not a sliver


def _edge_of_frame(cam: Camera, pose: Pose, room_m) -> str | None:
    """Frame side where the sketch shows part of this mannequin (head and chest may both be off frame), else None.
    A box face can cross the frame with every corner outside it, so each triangle counts by its part inside the
    frame, not by its vertices."""
    share, side = _edge_share(cam, pose, room_m)
    return side if share >= _EDGE_MIN_AREA else None


def _edge_share(cam: Camera, pose: Pose, room_m) -> tuple[float, str]:
    """(share of the frame this mannequin covers, the frame side it is on). By the clipped triangles, not their
    boxes: a partner wholly outside a 9:16 frame was 'a shoulder and arm in frame' (Sevens.07 S2P2, S5P6)."""
    if not any(_through(cam, pose, _head(pose, room_m, drop)) for drop in (0.0, 0.45)):
        return 0.0, ''
    area, moment, at = 0.0, 0.0, projector(cam)
    for _, _, tris in _parts(pose, tuple(room_m), proxy=False):
        on_screen = {v: at(v) for v in {v for tri in tris for v in tri}}  # triangles share their corners
        for tri in tris:
            pts = [on_screen[v] for v in tri]
            if any(z <= 0.05 for _, _, z in pts):
                continue
            if inside := _clipped([p[:2] for p in pts]):
                a = _area(inside) / 2  # a closed body covers each point twice, by its front and its back
                area, moment = area + a, moment + a * sum(u for u, _ in inside) / len(inside)
    return area, ('frame-left' if moment < 0.5 * area else 'frame-right') if area else ''


def _clipped(polygon: list) -> list:
    """The part of a convex polygon inside the unit frame (Sutherland–Hodgman)."""
    for axis, bound, sign in ((0, 0.0, 1), (0, 1.0, -1), (1, 0.0, 1), (1, 1.0, -1)):
        inside = [sign * (p[axis] - bound) for p in polygon]
        if min(inside) >= 0:
            continue
        if max(inside) < 0:
            return []
        out = []
        for p, q, dp, dq in zip(polygon, polygon[1:] + polygon[:1], inside, inside[1:] + inside[:1]):
            if dp >= 0:
                out.append(p)
            if dp * dq < 0:
                t = dp / (dp - dq)
                out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
        polygon = out
    return polygon


def _area(polygon: list) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(polygon, polygon[1:] + polygon[:1]))) / 2
