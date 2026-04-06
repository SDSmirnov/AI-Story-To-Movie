"""A sketch painted with its place's view pictures (blocking.sketch_textures): each picture is projected through its own
view's camera onto the anchors' geometry, where that camera sees it, and the panel's camera looks at the result."""
import dataclasses
import math
from typing import NamedTuple

from PIL import Image

from lib.studio.geometry.blocking.blocking import basis
from lib.studio.geometry.render3d.engines import layers
from lib.studio.geometry.render3d.scene import Mesh, Scene, View

try:
    import numpy as np  # comes with the engine, which is optional
except ImportError:
    np = None

PICTURE_PX = 1344  # the longer side a picture is read at
OWN_VIEW = 3.0  # weight of the panel's own view over the place's others
BLEND = 6  # power of the weights: high, so the best view wins and two misaligned ones do not ghost
SMEAR = (1 / 8, 1 / 4)  # a sample's narrow over its wide side: under the first dropped, over the second kept whole
COARSE = (0.07, 0.2)  # picture pixels per sketch pixel, likewise
FEATHER = 0.12  # of the picture: it fades out towards its own edges
SPILL_PX = 16  # a picture's object may stand this far off its anchor: what is behind it there is not sampled
_LOW_M = 0.3  # what rises no higher is ground
_PLY_M = 0.005  # between two ground patches laid over one another
NEARBY_PX = 70  # how far an unseen patch looks for its object's painted colour
_FAR = 1e4  # metres to the backdrop
_ELEVATION = 60  # degrees the backdrop panorama reaches up and down
_LUMA = (0.299, 0.587, 0.114)

ANCHORED_SHARE = 0.01  # a frame with less of the place's objects says nothing of where they are
BURIED_SHARE, BURIED_M = 0.5, 1.2  # more of the frame nearer than this: the camera is inside something
SAME_PICTURE = 0.035  # mean luminance difference of two thumbnails under which they are one picture
APART_DEG = 30  # views whose headings differ more cannot share a picture


@dataclasses.dataclass(eq=False)
class Picture:
    """A location view: its picture and what its camera sees of the geometry."""
    name: str
    image: 'np.ndarray'
    view: View
    names: list[str]
    owner: 'np.ndarray'
    depth: 'np.ndarray'
    near: 'np.ndarray'
    sky: 'np.ndarray'
    low: frozenset[str]  # its ground: what rises no higher than _LOW_M
    anchored: float  # share of the frame the place's objects take; a room's walls count

    @classmethod
    def load(cls, name: str, png, scene: Scene) -> 'Picture':
        with Image.open(png) as src:
            k = PICTURE_PX / max(src.size)
            img = src.convert('RGB').resize((round(src.width * k), round(src.height * k)), Image.Resampling.LANCZOS)
        view = dataclasses.replace(scene.view, width_px=img.width, height_px=img.height)
        image = np.asarray(img, np.float32) / 255
        meshes = _stacked(scene.meshes)
        tall = [m for m in meshes if max(v[2] for v in m.verts) > _LOW_M]
        names, owner = layers.owners(meshes, view)
        low = frozenset(_low(meshes))
        sea = np.isin(owner, [i for i, n in enumerate(names) if n in low])  # blue up to the horizon, and no sky
        known = [i for i, n in enumerate(names) if not scene.outdoor or any(m.group == n for m in meshes)]
        return cls(name, image, view, names, owner, layers.depth(meshes, view),
                   _lowest(layers.depth(tall, view), SPILL_PX), _sky(image) & ~sea, low,
                   float(np.isin(owner, known).mean()))

    def unusable(self) -> str:
        """Why the picture cannot be laid on its geometry, else ''."""
        if self.anchored < ANCHORED_SHARE:
            return 'no anchored object is in its frame'
        if (self.depth < BURIED_M).mean() > BURIED_SHARE:
            return 'its camera stands inside an object'
        return ''

    def same_picture(self, other: 'Picture') -> bool:
        """It repeats the picture of a view that looks another way: one of the two is not the place's."""
        if _axes(self.view)[2] @ _axes(other.view)[2] > math.cos(math.radians(APART_DEG)):
            return False

        def thumb(p):
            grey = Image.fromarray((p.image @ np.array(_LUMA) * 255).astype(np.uint8))
            return np.asarray(grey.resize((32, 18), Image.Resampling.BOX), float) / 255
        return abs(thumb(self) - thumb(other)).mean() < SAME_PICTURE

    def rays(self, step: int):
        """(rows, columns, unnormalised directions) of every step-th pixel that sees past the geometry."""
        y, x = (a * step for a in np.nonzero(np.isinf(self.depth[::step, ::step])))
        r, u, f = _axes(self.view)
        h, w = self.depth.shape
        k = _focal(self.view)
        return y, x, f + ((x - w / 2) / k)[:, None] * r + ((h / 2 - y) / k)[:, None] * u

    def sample(self, points, rays, far, own: bool):
        """(colours, trust 0-1, blending weight) of world points seen along `rays`; far: points of the backdrop."""
        h, w = self.depth.shape
        d = points - np.array(self.view.position)
        r, u, f = _axes(self.view)
        z = d @ f
        safe = np.where(z > 0.05, z, 1)
        x, y = w / 2 + d @ r / safe * _focal(self.view), h / 2 - d @ u / safe * _focal(self.view)
        seen = (z > 0.05) & (x >= 0) & (x < w - 1) & (y >= 0) & (y < h - 1)
        xc, yc = np.clip(x, 0, w - 2), np.clip(y, 0, h - 2)
        col, row = xc.astype(int), yc.astype(int)
        fx, fy = (xc - col)[..., None], (yc - row)[..., None]
        img = self.image
        colour = ((img[row, col] * (1 - fx) + img[row, col + 1] * fx) * (1 - fy)
                  + (img[row + 1, col] * (1 - fx) + img[row + 1, col + 1] * fx) * fy)
        there = self.depth[row, col]
        seen &= np.where(far, np.isinf(there), abs(there - z) < 0.15 + 0.03 * z)
        seen &= far | (self.near[row, col] > np.minimum(0.95 * z, z - 0.5))
        if not own:
            seen &= far | ~self.sky[row, col]
        dist = np.linalg.norm(d, axis=-1)
        along = np.clip((d * rays).sum(-1) / np.maximum(dist, 1e-6), 0, 1)
        edge = np.minimum(np.minimum(x, w - x) / w, np.minimum(y, h - y) / h)
        trust = seen * _smooth(edge, 0, FEATHER) * np.where(far, 1, _crisp(x, y))
        return colour, trust, trust * np.exp(6 * (along - 1)) / np.where(far, 1, np.maximum(dist, 1))


def _inside(arch, z):
    """What is seen through an arch: between its sides, row by row, and behind it."""
    if not arch.any():
        return arch
    x = np.arange(arch.shape[1])
    left, right = arch.argmax(axis=1)[:, None], arch.shape[1] - 1 - arch[:, ::-1].argmax(axis=1)[:, None]
    return arch.any(axis=1)[:, None] & (x > left) & (x < right) & ~arch & (z > z[arch].min())


def _borders(owner):
    """A multiply layer: a soft line where one object ends and another begins."""
    edge = np.zeros(owner.shape, bool)
    edge[:, 1:] |= owner[:, 1:] != owner[:, :-1]
    edge[1:] |= owner[1:] != owner[:-1]
    return 1 - 0.5 * edge


def _crisp(x, y):
    """0-1 by how a picture stretches over the sketch, from the singular values of its pixel map: an eye-level picture
    smears over ground seen from above."""
    (xv, xu), (yv, yu) = np.gradient(x), np.gradient(y)
    mean, det = (xv ** 2 + xu ** 2 + yv ** 2 + yu ** 2) / 2, xu * yv - xv * yu
    root = np.sqrt(np.maximum(mean ** 2 - det ** 2, 0))
    wide, narrow = np.sqrt(mean + root), np.sqrt(np.maximum(mean - root, 0))
    return _smooth(narrow / np.maximum(wide, 1e-6), *SMEAR) * _smooth(narrow, *COARSE)


class Pictures:
    """A place's usable pictures, with each object's mean colour and the distance past the geometry they share."""

    def __init__(self, pictures: list[Picture], water: frozenset[str] = frozenset()):
        """water: names of the sheets of open water. Foam and a shore drawn elsewhere average to grey, a slab of stone."""
        self.pictures = pictures
        seen: dict[str, list] = {}
        for p in pictures:
            for i, name in enumerate(p.names):
                on = (p.owner == i) & ~p.sky
                if (n := on.sum()) > 400:
                    seen.setdefault(name, []).append((n, p.image[on].mean(axis=0)))
        self.tones = {k: np.average([c for _, c in v], axis=0, weights=[n for n, _ in v]) for k, v in seen.items()}
        low = set().union(*(p.low for p in pictures))
        ground = [t for k, t in self.tones.items() if k in low]
        self.tones = {**{k: np.mean(ground, axis=0) for k in low if ground}, **self.tones, **dict.fromkeys(water, np.array(_WATER_TONE))}
        self.panorama = self._panorama()

    def _panorama(self):
        """A 1° panorama of what the pictures show past the geometry, its gaps filled from their edges; None: nothing."""
        total, count = np.zeros((2 * _ELEVATION, 360, 3)), np.zeros((2 * _ELEVATION, 360))
        for p in self.pictures:
            y, x, d = p.rays(3)
            e, a = _angles(d)
            at = np.clip(e + _ELEVATION, 0, 2 * _ELEVATION - 1).astype(int), a.astype(int) % 360
            np.add.at(total, at, p.image[y, x])
            np.add.at(count, at, 1)
        known = np.flatnonzero(count.any(axis=0))
        if not len(known):
            return None
        out, rows = total / np.maximum(count, 1)[..., None], np.arange(2 * _ELEVATION)
        for a in known:
            has = count[:, a] > 0
            for c in range(3):
                out[:, a, c] = np.interp(rows, rows[has], out[has, a, c])
        around = np.concatenate([known - 360, known, known + 360])
        for e in rows:
            for c in range(3):
                out[e, :, c] = np.interp(np.arange(360), around, np.tile(out[e, known, c], 3))
        return np.mean([np.roll(out, k, axis=1) for k in range(-5, 6)], axis=0)

    def backdrop(self, rays):
        if self.panorama is None:
            return np.full((*rays.shape[:-1], 3), 0.75)
        e, a = _angles(rays)
        e, a = np.clip(e + _ELEVATION - 0.5, 0, 2 * _ELEVATION - 1.001), (a - 0.5) % 360
        row, col = e.astype(int), a.astype(int) % 360
        fe, fa, right = (e - row)[..., None], (a - np.floor(a))[..., None], (col + 1) % 360
        pan = self.panorama
        return ((pan[row, col] * (1 - fa) + pan[row, right] * fa) * (1 - fe)
                + (pan[row + 1, col] * (1 - fa) + pan[row + 1, right] * fa) * fe)

    def paint(self, scene: Scene, is_place, own: str, colour: float, keep: float) -> Image.Image:
        """The scene's place in the pictures' colours, its people and staged things as the sketch draws them.
        own: the panel's own view; colour: share of the pictures' saturation kept; keep: of their contrast to white."""
        place, staged = _stacked([m for m in scene.meshes if is_place(m)]), [m for m in scene.meshes if not is_place(m)]
        view = scene.view
        z = layers.depth(place, view)
        far = np.isinf(z)
        front = layers.depth(staged, view) < z
        h, w = z.shape
        rays = _rays(view)
        points = np.array(view.position) + rays * np.where(far, _FAR, z)[..., None]
        rays /= np.linalg.norm(rays, axis=-1, keepdims=True)

        colours, trusts, weights = zip(*(p.sample(points, rays, far, p.name == own) for p in self.pictures))
        weight = np.stack([k * (OWN_VIEW if p.name == own else 1) for p, k in zip(self.pictures, weights)])
        weight = (weight / np.maximum(weight.max(axis=0), 1e-12)) ** BLEND
        tex = (np.stack(colours) * weight[..., None]).sum(axis=0) / np.maximum(weight.sum(axis=0), 1e-12)[..., None]
        trust = np.stack(trusts).max(axis=0)[..., None]
        tex = tex * trust + self._unseen(place, scene, tex, trust[..., 0], rays, far) * (1 - trust)

        grey = (tex @ np.array(_LUMA))[..., None]
        tex = 1 - (1 - (grey + (tex - grey) * colour)) * keep
        lines = layers.line_work(place, staged, view, scene.outdoor)
        out = np.where(front[..., None], lines, tex * lines)
        return Image.fromarray((np.clip(out, 0, 1) * 255).astype(np.uint8))

    def plain(self, scene: Scene, holes: frozenset[str] = frozenset()) -> Image.Image:
        """The guide of an empty place: each object in its one tone, shaded, a line where the next begins, its open arches
        (`holes`) dark. Photographs projected on rough blocks land beside them: a render took a scrap for a second cave."""
        place, view = _stacked(scene.meshes), scene.view
        z, (names, owner) = layers.depth(place, view), layers.owners(place, view)
        flat = layers.lit(place, view, scene.outdoor)
        shade = flat @ np.array(_LUMA)
        out = self._sky_by_height(_rays(view))
        for i, name in enumerate(names):
            on = (owner == i) & np.isfinite(z)
            if on.any() and (tone := self.tones.get(name)) is not None:
                out[on] = tone * np.sqrt(shade[on] / max(shade[on].mean(), 1e-3))[:, None]
            else:
                out[on] = flat[on]
        for i in [i for i, n in enumerate(names) if n in holes]:
            out[_inside(owner == i, z)] = _HOLE
        return Image.fromarray((np.clip(out * _borders(owner)[..., None], 0, 1) * 255).astype(np.uint8))

    def _sky_by_height(self, rays):
        """The backdrop from the horizon up, averaged all round and evened out: no skyline of another heading, no cloud."""
        if self.panorama is None:
            return np.full((*rays.shape[:-1], 3), 0.75)
        above = self.panorama.mean(axis=1)[_ELEVATION:]
        slope, foot = np.polyfit(np.arange(len(above)), above, 1)
        return foot + np.clip(_angles(rays)[0], 0, len(above))[..., None] * slope

    def _unseen(self, place: list[Mesh], scene: Scene, tex, trust, rays, far):
        """What no picture shows: the object's colour nearby, else its mean, else the sketch's own; past the geometry
        the panorama."""
        fill = self.backdrop(rays)
        flat = layers.lit(place, scene.view, scene.outdoor)
        names, owner = layers.owners(place, scene.view)
        shade = flat @ np.array(_LUMA)
        for i, name in enumerate(names):
            on = (owner == i) & ~far
            if not on.any():
                continue
            tone = self.tones.get(name)
            fill[on] = flat[on] if tone is None else tone * np.sqrt(shade[on] / max(shade[on].mean(), 1e-3))[:, None]
            if on.mean() > 0.02:
                mask = trust * on
                near = _blur(mask, NEARBY_PX)
                local = _blur(tex * mask[..., None], NEARBY_PX)[on] / np.maximum(near[on], 1e-6)[:, None]
                k = _smooth(near[on], 0.01, 0.1)[:, None]
                fill[on] = local * k + fill[on] * (1 - k)
        return fill


def usable(pictures: list[Picture]) -> tuple[list[Picture], dict[str, str]]:
    """(the pictures that fit their geometry, view → why it was left out). Of two views with one picture the earlier
    stays: list the truth view first."""
    kept, dropped = [], {}
    for p in pictures:
        why = p.unusable() or next((f'it is the picture of {k.name}' for k in kept if p.same_picture(k)), '')
        if why:
            dropped[p.name] = why
        else:
            kept.append(p)
    return kept, dropped


_HOLE = 0.25
_WATER_TONE = (0.25, 0.52, 0.62)
_SEEN_SHARE = 0.005  # of the frame: less is not told


class Seen(NamedTuple):
    """Where in a frame an object shows: its box, 0-1, and that in words."""
    box: tuple[float, float, float, float]
    words: str


def frame_layout(scene: Scene, ids: set[str], holes: frozenset[str] = frozenset()) -> dict[str, Seen]:
    """layout_of a scene; an open arch (`holes`) by its dark inside, what a picture of it shows as the opening."""
    meshes, view = _stacked(scene.meshes), scene.view
    names, owner = layers.owners(meshes, view)
    z = layers.depth(meshes, view) if holes & set(names) else None
    for i in [i for i, n in enumerate(names) if n in holes]:
        if (inside := _inside(owner == i, z)).mean() >= _SEEN_SHARE:
            owner = np.where(inside, i, np.where(owner == i, -1, owner))
    return layout_of(names, owner, ids)


def layout_of(names: list[str], owner, ids: set[str]) -> dict[str, Seen]:
    """Where in the frame each object shows, the largest first: 'bottom left, x 0-69%, y 45-100%, at the bottom edge x 0-55%'."""
    h, w = owner.shape
    parts = []
    for i, name in enumerate(names):
        y, x = np.nonzero(owner == i)
        if name not in ids or (share := len(x) / owner.size) < _SEEN_SHARE:
            continue
        (x0, x1), (y0, y1) = (np.percentile(a, (1, 99)) / size for a, size in ((x, w), (y, h)))
        foot = np.flatnonzero(owner[-1] == i) * 100 / w
        words = (f"{('top', 'middle', 'bottom')[int(3 * y.mean() / h)]} {('left', 'centre', 'right')[int(3 * x.mean() / w)]}, "
                 f'x {x0:.0%}-{x1:.0%}, y {y0:.0%}-{y1:.0%}'.replace('%-', '-')
                 + (f', at the bottom edge x {foot[0]:.0f}-{foot[-1]:.0f}%' if len(foot) > 0.03 * w else ''))
        parts.append((share, name, Seen((x0, y0, x1, y1), words)))
    return {name: seen for _, name, seen in sorted(parts, reverse=True)}


def _low(meshes: list[Mesh]) -> dict[str, list[Mesh]]:
    """The ground's objects by name, with their meshes."""
    objects: dict[str, list[Mesh]] = {}
    for m in meshes:
        objects.setdefault(m.group or m.name, []).append(m)
    return {k: ms for k, ms in objects.items() if max(v[2] for m in ms for v in m.verts) <= _LOW_M}


def _stacked(meshes: list[Mesh]) -> list[Mesh]:
    """The ground's patches laid over one another, the smaller on top: a path level with the grass round it flickered
    between the two, pixel by pixel."""
    low = _low(meshes)

    def area(ms):
        xs, ys, _ = zip(*(v for m in ms for v in m.verts))
        return (max(xs) - min(xs)) * (max(ys) - min(ys))
    lift = {k: i * _PLY_M for i, k in enumerate(sorted(low, key=lambda k: -area(low[k])))}
    return [dataclasses.replace(m, verts=[(x, y, z + up) for x, y, z in m.verts])
            if (up := lift.get(m.group or m.name)) else m for m in meshes]


def _axes(view: View):
    """(right, up, forward) of the camera, rolled clockwise in the image."""
    (f, r, u), a = map(np.array, basis(view)), math.radians(view.roll)
    return r * math.cos(a) + u * math.sin(a), u * math.cos(a) - r * math.sin(a), f


def _rays(view: View):
    """The unnormalised direction of every pixel."""
    r, u, f = _axes(view)
    w, h = view.width_px, view.height_px
    across, up = np.meshgrid(np.arange(w) + 0.5 - w / 2, h / 2 - np.arange(h) - 0.5)
    return f + across[..., None] / _focal(view) * r + up[..., None] / _focal(view) * u


def _focal(view: View) -> float:
    return view.width_px / 2 / math.tan(math.radians(view.hfov) / 2)


def _angles(d):
    """(elevation, azimuth) of directions, degrees."""
    return (np.degrees(np.arctan2(d[..., 2], np.hypot(d[..., 0], d[..., 1]))),
            np.degrees(np.arctan2(d[..., 1], d[..., 0])) % 360)


def _sky(image):
    """Bluish pixels in one run down from the top edge."""
    return np.logical_and.accumulate((image[..., 2] > image[..., 0] * 1.02) & (image.mean(axis=-1) > 0.3), axis=0)


def _smooth(x, low: float, high: float):
    t = np.clip((x - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def _lowest(a, r: int):
    """The minimum within r pixels, along each axis in turn."""
    for axis in (0, 1):
        pad = np.pad(a, [(r, r) if i == axis else (0, 0) for i in (0, 1)], constant_values=np.inf)
        a = np.lib.stride_tricks.sliding_window_view(pad, 2 * r + 1, axis=axis).min(axis=-1)
    return a


def _blur(a, r: int):
    """Two box blurs of radius r over the first two axes."""
    for axis in (0, 1, 0, 1):
        n = a.shape[axis]
        total = np.concatenate([np.zeros_like(np.take(a, [0], axis)), np.cumsum(a, axis)], axis)
        i = np.arange(n)
        a = (np.take(total, np.minimum(i + r + 1, n), axis) - np.take(total, np.maximum(i - r, 0), axis)) / (2 * r + 1)
    return a
