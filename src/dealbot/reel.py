"""Turns a deal card into a 7-second 1080x1920 Reel: slow zoom on the illustration,
the discount badge popping in, and the same text block and #ad / illustration footer
as the card. Silent audio track (API-published Reels can't use Instagram's music).
Rendered frame by frame with Pillow and encoded with ffmpeg (from the imageio-ffmpeg package)."""
from __future__ import annotations

import contextlib
import subprocess
from pathlib import Path

from . import design

RW, RH = 1080, 1920
FPS = 30
SECONDS = 7
ZOOM = 0.12          # background grows 12% over the clip
TOP_SAFE = 170       # keep clear of Instagram's top bar
BOTTOM_SAFE = 300    # and of the caption / buttons at the bottom


@contextlib.contextmanager
def _canvas(w: int, h: int):
    old = design.W, design.H
    design.W, design.H = w, h
    try:
        yield
    finally:
        design.W, design.H = old


def _background(deal: dict, photo):
    from PIL import Image, ImageOps
    if photo is not None:
        return photo.convert("RGB")
    with _canvas(RW, RH):
        c1, c2 = design.GRADIENTS.get((deal.get("category") or "").lower(), design.DEFAULT_GRADIENT)
        img = design._gradient(c1, c2)
        design._overlay(img, lambda o: (o.ellipse([RW - 520, -200, RW + 200, 520], fill=(255, 255, 255, 40)),
                                        o.ellipse([-260, 700, 380, 1340], fill=(255, 255, 255, 28))))
    return ImageOps.fit(img.convert("RGB"), (RW, RH))


def _layers(deal: dict, illustrated: bool):
    """Static text layer (full frame, with shade) and the badge layer."""
    from PIL import Image
    text = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    with _canvas(RW, RH):
        design._vertical_shade(text, start=0.55, max_alpha=200)
    block = Image.new("RGBA", (RW, RH - BOTTOM_SAFE), (0, 0, 0, 0))
    with _canvas(RW, RH - BOTTOM_SAFE):
        design._bottom_block(block, deal, design.YELLOW if illustrated else design.WHITE, illustrated=illustrated)
    text.alpha_composite(block, (0, 0))
    badge = None
    if deal.get("percent_off"):
        badge = Image.new("RGBA", (RW, 420), (0, 0, 0, 0))
        with _canvas(RW, 420):
            design._badge(badge, int(deal["percent_off"]))
        badge = badge.crop(badge.getbbox())
    return text, badge


def _badge_scale(t: float) -> float:
    """0 until 0.4s, overshoots to 1.15, settles at 1.0 by 1.0s."""
    if t < 0.4:
        return 0.0
    if t < 0.75:
        return 1.15 * (t - 0.4) / 0.35
    if t < 1.0:
        return 1.15 - 0.15 * (t - 0.75) / 0.25
    return 1.0


FG_Y = 140           # top of the square illustration


def _fade_mask(size: int, fade: int, top_fade: int = 140):
    """Soft top and bottom edges so the illustration blends into the blurred background."""
    from PIL import Image
    mask = Image.new("L", (1, size), 255)
    for y in range(top_fade):
        mask.putpixel((0, y), int(255 * y / top_fade))
    for y in range(size - fade, size):
        mask.putpixel((0, y), int(255 * (size - y) / fade))
    return mask.resize((size, size))


def frames(deal: dict, photo=None):
    """With a photo: blurred, darkened copy fills the 9:16 frame; the square illustration sits
    on top and slowly zooms. Without one: the gradient card background zooms."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    text, badge = _layers(deal, photo is not None)
    total = FPS * SECONDS
    if photo is not None:
        src = photo.convert("RGB")
        base = ImageOps.fit(src, (RW, RH)).filter(ImageFilter.GaussianBlur(40))
        base = ImageEnhance.Brightness(base).enhance(0.55)
        mask = _fade_mask(RW, 260)
        sw, sh = src.size
        side = min(sw, sh)
    else:
        src = _background(deal, None)
    for i in range(total):
        t = i / FPS
        z = 1 + ZOOM * (i / (total - 1))
        if photo is not None:
            frame = base.copy()
            w = side / z
            cx, cy = sw / 2, sh / 2
            fg = src.resize((RW, RW), Image.BICUBIC, box=(cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2))
            frame.paste(fg, (0, FG_Y), mask)
        else:
            w, h = RW / z, RH / z
            frame = src.resize((RW, RH), Image.BICUBIC, box=((RW - w) / 2, (RH - h) / 2, (RW + w) / 2, (RH + h) / 2))
        frame = frame.convert("RGBA")
        frame.alpha_composite(text)
        s = _badge_scale(t)
        if badge is not None and s > 0:
            b = badge.resize((max(1, int(badge.width * s)), max(1, int(badge.height * s))), Image.BICUBIC)
            x = RW - design.MARGIN - badge.width // 2 - b.width // 2
            y = TOP_SAFE + badge.height // 2 - b.height // 2
            frame.alpha_composite(b, (x, y))
        yield frame.convert("RGB")


def ffmpeg_exe() -> str:
    """ffmpeg from the imageio-ffmpeg wheel (GitHub runners no longer ship it), else the system one."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def make_reel(deal: dict, out_path: Path, photo=None) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{RW}x{RH}", "-r", str(FPS), "-i", "-",
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
           "-shortest", "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
           "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "128k",
           "-movflags", "+faststart", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for f in frames(deal, photo):
            proc.stdin.write(f.tobytes())
    finally:
        proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed to encode the Reel")
    return out_path
