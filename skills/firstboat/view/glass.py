"""The look of blurred glass, computed: the user's own wallpaper, blurred and darkened, as the window's background.
WezTerm's own blur comes out solid grey on some Windows laptops (measured 2026-12-16)."""

import os

BASE = (20, 18, 30)   # text.BACKGROUND: calm and dark
TINT = 0.93           # how much of it lies over the wallpaper: no light patch is left behind the text


def wallpaper():
    """Windows' copy of the current wallpaper; None elsewhere."""
    path = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Themes", "TranscodedWallpaper")
    return path if os.name == "nt" and os.path.isfile(path) else None


def make(source, out):
    """Write the background to `out`. Raises when Pillow is missing or the picture cannot be read."""
    from PIL import Image, ImageFilter, ImageOps
    with Image.open(source) as picture:
        small = ImageOps.fit(picture.convert("RGB"), (480, 300)).filter(ImageFilter.GaussianBlur(14))
    Image.blend(small, Image.new("RGB", small.size, BASE), TINT).resize((1920, 1200), Image.BICUBIC).save(out, "PNG")
