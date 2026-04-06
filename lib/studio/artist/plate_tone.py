"""A plate's rock, ground and walls as vivid as in its place's truth picture: renders of one place drift to orange, and a cut
shows it."""
import io

from PIL import Image

_LUMA = (0.299, 0.587, 0.114)
_WARM_SHARE = 0.05  # of the picture: with less there is nothing to match
_VIVID = (0.5, 1.2)  # how far a saturation may be taken down or up


def _warm(np, img: Image.Image):
    """(pixels 0-1, their luma, how warm each is 0-1, the mean saturation of the warm ones); sky, water and green stay out."""
    px = np.asarray(img.convert('RGB'), float) / 255
    luma = np.maximum(px @ np.array(_LUMA), 1e-3)
    vivid = (px[..., 0] - px[..., 2]) / luma
    warm = np.clip(vivid / 0.2, 0, 1) * (px[..., 0] >= px[..., 1]) * (luma > 0.08)
    return px, luma[..., None], warm, (vivid * warm).sum() / max(warm.sum(), 1e-6)


def toned(data: bytes, truth: Image.Image) -> bytes:
    """The picture with its warm tones at the truth picture's saturation: their hue and light stay."""
    import numpy as np  # comes with the 3D engine, which is optional

    px, luma, warm, mine = _warm(np, Image.open(io.BytesIO(data)))
    _, _, of_truth, theirs = _warm(np, truth)
    if min(warm.mean(), of_truth.mean()) < _WARM_SHARE:
        return data
    out = luma + (px - luma) * (1 + warm[..., None] * (np.clip(theirs / mine, *_VIVID) - 1))
    buffer = io.BytesIO()
    Image.fromarray((np.clip(out, 0, 1) * 255).round().astype(np.uint8)).save(buffer, 'PNG')
    return buffer.getvalue()
