"""The PyVista passes a textured sketch is composed of (render3d.textures): depth, object ids, lit colours, line work."""
import contextlib

from lib.studio.geometry.render3d.engines.pyvista import CONTOUR, CREASE, FAR_M, PyVistaEngine, aim, headless, light
from lib.studio.geometry.render3d.scene import Mesh, View

try:
    import numpy as np  # comes with the engine, which is optional
except ImportError:
    np = None


@contextlib.contextmanager
def _plotter(view: View, background='white'):
    headless()
    import pyvista as pv

    plotter = pv.Plotter(off_screen=True, lighting='none', window_size=(view.width_px, view.height_px))
    try:
        plotter.set_background(background)
        yield pv, plotter
    finally:
        plotter.close()


def _opaque(meshes: list[Mesh]) -> list[Mesh]:
    return [m for m in meshes if m.opacity >= 1]


def depth(meshes: list[Mesh], view: View):
    """Metres along the lens axis to the nearest opaque surface, inf where there is none."""
    if not (meshes := _opaque(meshes)):
        return np.full((view.height_px, view.width_px), np.inf, np.float32)
    with _plotter(view) as (_, plotter):
        plotter.add_mesh(PyVistaEngine._polydata(meshes), show_scalar_bar=False)
        plotter.show(auto_close=False)  # opens the window the depth is read from, and moves the near plane: aim after it
        aim(plotter, view)
        plotter.render()
        # by default the read resets the near plane too, and with it the section cut
        z = -np.asarray(plotter.get_image_depth(fill_value=np.nan, reset_camera_clipping_range=False))
    return np.where(np.isnan(z) | (z > FAR_M * 0.98), np.inf, z).astype(np.float32)


def owners(meshes: list[Mesh], view: View) -> tuple[list[str], 'np.ndarray']:
    """(names, index of the object drawn at each pixel, -1: none)."""
    meshes = _opaque(meshes)
    names = list(dict.fromkeys(m.group or m.name for m in meshes))
    if not meshes:
        return names, np.full((view.height_px, view.width_px), -1)
    ids = np.repeat([names.index(m.group or m.name) + 1 for m in meshes], [len(m.faces) for m in meshes])
    mesh = PyVistaEngine._polydata(meshes)
    mesh.cell_data['rgb'] = np.stack([ids * 0, ids // 256, ids % 256], -1).astype(np.uint8)
    with _plotter(view, 'black') as (_, plotter):
        plotter.disable_anti_aliasing()
        plotter.add_mesh(mesh, scalars='rgb', rgb=True, ambient=1.0, diffuse=0.0, specular=0.0)
        aim(plotter, view)
        img = np.asarray(plotter.screenshot(return_img=True)).astype(int)
    return names, img[..., 1] * 256 + img[..., 2] - 1


def lit(meshes: list[Mesh], view: View, outdoor: bool):
    """The sketch's own flat colours under its suns, without lines (0-1)."""
    with _plotter(view) as (pv, plotter):
        ambient = light(pv, plotter, outdoor)
        plotter.add_mesh(PyVistaEngine._polydata(_opaque(meshes)), scalars='rgb', rgb=True, ambient=ambient, diffuse=1.0,
                         specular=0.0)
        aim(plotter, view)
        return _unit(plotter.screenshot(return_img=True))


def line_work(place: list[Mesh], staged: list[Mesh], view: View, outdoor: bool):
    """A multiply layer (0-1): `staged` as the sketch draws it, `place` white with the sketch's lines."""
    with _plotter(view) as (pv, plotter):
        plotter.enable_anti_aliasing('msaa', multi_samples=8)
        ambient = light(pv, plotter, outdoor)
        if place := _opaque(place):
            plotter.add_mesh(PyVistaEngine._polydata(place), color='white', ambient=1.0, diffuse=0.0, specular=0.0,
                             show_scalar_bar=False)
        if staged := _opaque(staged):
            plotter.add_mesh(PyVistaEngine._polydata(staged), scalars='rgb', rgb=True, ambient=ambient, diffuse=1.0,
                             specular=0.0)
        mesh = PyVistaEngine._polydata(place + staged)
        colour, width, angle = CREASE
        PyVistaEngine._lines(plotter, mesh.extract_feature_edges(angle, boundary_edges=False, manifold_edges=False,
                                                                 non_manifold_edges=False), colour, width)
        PyVistaEngine._lines(plotter, PyVistaEngine._silhouette(mesh, aim(plotter, view), pv), *CONTOUR)
        return _unit(plotter.screenshot(return_img=True))


def _unit(img):
    """A plain array: pyvista's own keeps its VTK object alive."""
    return np.asarray(img)[..., :3].astype(np.float32) / 255
