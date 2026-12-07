# tools/make_media.py
"""Generates the README media: 3 animated demo GIFs (Pillow) + 2 animated
SVGs (hand-written, written separately). Re-run after changing the script:

    python tools/make_media.py

Everything lands in docs/assets/. Frames are drawn on GitHub-dark panels so
they look intentional on both themes.
"""
import os
from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "assets")
os.makedirs(OUT, exist_ok=True)

W, H = 800, 420
BG = "#0d1117"
PANEL = "#161b22"
PANEL_EDGE = "#30363d"
TEXT = "#e6edf3"
MUTED = "#8b949e"
BLUE = "#58a6ff"
GREEN = "#3fb950"
RED = "#f85149"
AMBER = "#d29922"
PURPLE = "#bc8cff"
ORANGE = "#f0883e"

_FONT_DIRS = [
    "C:/Windows/Fonts/",
    "/mnt/c/Windows/Fonts/",
    "/usr/share/fonts/truetype/dejavu/",
]
_FALLBACKS = {
    "arialbd.ttf": "DejaVuSans-Bold.ttf",
    "segoeui.ttf": "DejaVuSans.ttf",
    "consolab.ttf": "DejaVuSansMono-Bold.ttf",
}


def font(name, size):
    for root in _FONT_DIRS:
        for cand in (name, _FALLBACKS.get(name, name)):
            path = os.path.join(root, cand)
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def ease(t):
    """ease-out cubic"""
    t = min(max(t, 0.0), 1.0)
    return 1 - (1 - t) ** 3


def text_c(d, xy, s, f, fill):
    l, t, r, b = d.textbbox((0, 0), s, font=f)
    d.text((xy[0] - (r - l) / 2, xy[1] - (b - t) / 2), s, font=f, fill=fill)


def laptop(d, x, y, w=200, h=124, screen=PANEL, edge=PANEL_EDGE, tint=None):
    """Laptop glyph, top-left at (x, y). Returns screen rect."""
    d.rounded_rectangle([x, y, x + w, y + h], radius=8, fill=screen, outline=tint or edge, width=2)
    d.rounded_rectangle([x - 12, y + h, x + w + 12, y + h + 14], radius=5, fill="#21262d", outline=edge)
    return [x, y, x + w, y + h]


def phone(d, x, y, w=108, h=186, tint=None):
    """Phone glyph. Returns screen rect."""
    d.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=PANEL, outline=tint or PANEL_EDGE, width=2)
    d.rounded_rectangle([x + w / 2 - 14, y + 6, x + w / 2 + 14, y + 12], radius=3, fill="#21262d")
    return [x, y, x + w, y + h]


def cloud(d, cx, cy, tint=None, label="relay"):
    """Cloudflare-ish cloud glyph centered at cx, cy."""
    col = tint or ORANGE
    d.ellipse([cx - 62, cy - 22, cx - 14, cy + 14], fill=col)
    d.ellipse([cx - 34, cy - 34, cx + 30, cy + 16], fill=col)
    d.ellipse([cx + 12, cy - 24, cx + 60, cy + 14], fill=col)
    d.rounded_rectangle([cx - 58, cy - 2, cx + 58, cy + 14], radius=8, fill=col)
    if label:
        text_c(d, (cx, cy - 2), label, font("arialbd.ttf", 14), "#0d1117")


def waves(im, cx, cy, t, color, max_r=48, n=3):
    """Alpha-blended expanding siren arcs above (cx, cy); t in [0,1)."""
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for i in range(n):
        phase = (t * n + i / n) % 1.0
        r = 12 + phase * max_r
        alpha = int(235 * (1 - phase))
        col = color + f"{alpha:02x}"
        od.arc([cx - r, cy - r, cx + r, cy + r], 205, 335, fill=col, width=4)
    return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")


def chip_c(d, cx, y, s, f, fg, bg, pad=10):
    """Draw a pill chip horizontally centered at cx."""
    l, t, r, b = d.textbbox((0, 0), s, font=f)
    w = r - l + pad * 2
    h = b - t + pad
    x = cx - w / 2
    d.rounded_rectangle([x, y, x + w, y + h], radius=9, fill=bg)
    text_c(d, (cx, y + h / 2 - 1), s, f, fg)
    return [x, y, x + w, y + h]


def base():
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.text((20, H - 26), "battery-music-notifier", font=font("consolab.ttf", 14), fill="#30363d")
    return im, d


def title(d, s, sub=None):
    text_c(d, (W / 2, 30), s, font("arialbd.ttf", 26), TEXT)
    if sub:
        text_c(d, (W / 2, 60), sub, font("segoeui.ttf", 15), MUTED)


def _global_palette(frames):
    """Build a shared 256-color palette from evenly spaced frames + theme swatches.

    Quantizing solely from frames[0] drops colors (RED, BLUE, PURPLE) that appear
    later in the animation and maps them to orange/grey.
    """
    n = len(frames)
    picks = [frames[min(n - 1, (n * k) // 5)] for k in range(5)]
    swatch = Image.new("RGB", (W, 40), BG)
    sd = ImageDraw.Draw(swatch)
    colors = [BG, PANEL, PANEL_EDGE, "#21262d", TEXT, MUTED, BLUE, GREEN, RED, AMBER, PURPLE, ORANGE]
    sw = W // len(colors)
    for idx, col in enumerate(colors):
        sd.rectangle([idx * sw, 0, (idx + 1) * sw, 40], fill=col)

    strip = Image.new("RGB", (W, H * len(picks) + 40), BG)
    strip.paste(swatch, (0, 0))
    for idx, fr in enumerate(picks):
        strip.paste(fr, (0, 40 + idx * H))
    return strip.quantize(colors=256, method=Image.Quantize.MEDIANCUT)


def save_gif(frames, name, duration=100):
    pal = _global_palette(frames)
    out = [f.quantize(palette=pal, dither=Image.NONE) for f in frames]
    out[0].save(
        os.path.join(OUT, name),
        save_all=True,
        append_images=out[1:],
        duration=duration,
        loop=0,
        optimize=True,
        disposal=2,
    )
    print("wrote", name, f"({len(frames)} frames)")


# ---------------------------------------------------------------------------
# GIF 1 - phone theft: arm -> unplug -> both scream -> stop everywhere
# ---------------------------------------------------------------------------

def gif_thief():
    N = 30
    frames = []
    for i in range(N):
        im, d = base()
        title(d, "Thief Catcher", "charger pull -> both devices scream")

        unplug_t = ease((i - 7) / 3) if i >= 7 else 0
        laptop_ringing = 15 <= i < 26
        phone_ringing = 10 <= i < 26

        lscr = laptop(d, 60, 152, w=200, h=122, tint=RED if laptop_ringing else None)
        pscr = phone(d, 624, 122, w=112, h=188, tint=RED if phone_ringing else None)
        cloud(d, W / 2, 120, tint=BLUE if 12 <= i < 24 else ORANGE)

        # charger cable from laptop right edge to phone left edge
        y1, y2 = 212, 232
        x1, x2 = 272, 620
        if unplug_t == 0:
            d.line([x1, y1, x2, y2], fill="#6e7681", width=5)
            d.ellipse([x2 - 7, y2 - 7, x2 + 7, y2 + 7], fill="#6e7681")
        elif i < 12:
            # unplugged cable drops cleanly toward bottom
            d.line([x1, y1, x1 + 48, y1 + 36 * unplug_t], fill="#6e7681", width=5)
            px = x2 - 18 - unplug_t * 14
            py = y2 + unplug_t * 36
            d.ellipse([px - 6, py - 6, px + 6, py + 6], fill="#6e7681")
            d.line([px + 6, py, px + 22, py], fill="#8b949e", width=4)

        # phone screen content (centered at x=680)
        f_sm = font("segoeui.ttf", 14)
        text_c(d, (680, 154), "Battery 87%", f_sm, TEXT)
        if i < 7:
            text_c(d, (680, 180), "charging", f_sm, GREEN)
        elif i < 26:
            text_c(d, (680, 180), "ON BATTERY", f_sm, RED)
        else:
            text_c(d, (680, 180), "cleared", f_sm, GREEN)

        # laptop screen content (centered at x=160)
        text_c(d, (160, 182), "Battery Music", font("segoeui.ttf", 15), TEXT)
        if laptop_ringing:
            text_c(d, (160, 214), "ALERT: THIEF_ALERT", font("consolab.ttf", 13), RED)
        elif i >= 26:
            text_c(d, (160, 214), "alert cleared", font("segoeui.ttf", 14), GREEN)
        else:
            text_c(d, (160, 214), "relay listener ready", font("segoeui.ttf", 13), MUTED)

        # status chips cleanly below devices (y=326, well above watermark at y=394)
        f_chip = font("arialbd.ttf", 17)
        if i < 7:
            chip_c(d, 680, 324, "ARMED", f_chip, "#0d1117", GREEN)
            chip_c(d, 160, 324, "watching", font("segoeui.ttf", 15), MUTED, PANEL)
        elif i < 10:
            chip_c(d, 680, 324, "UNPLUGGED!", f_chip, "#0d1117", AMBER)
            chip_c(d, 160, 324, "watching", font("segoeui.ttf", 15), MUTED, PANEL)
        elif i < 26:
            chip_c(d, 680, 324, "THIEF_ALERT", font("consolab.ttf", 16), "#0d1117", RED)
            if laptop_ringing:
                chip_c(d, 160, 324, "SIREN", f_chip, "#0d1117", RED)
            else:
                chip_c(d, 160, 324, "relayed...", font("segoeui.ttf", 15), MUTED, PANEL)

            # alert dot traveling phone -> cloud -> laptop (i=10..15)
            if 10 <= i <= 15:
                tt = ease((i - 10) / 5)
                if tt < 0.5:
                    k = tt * 2
                    dot_x = 624 + k * (W / 2 - 624)
                    dot_y = 190 + k * (142 - 190)
                else:
                    k = (tt - 0.5) * 2
                    dot_x = W / 2 + k * (264 - W / 2)
                    dot_y = 142 + k * (205 - 142)
                d.ellipse([dot_x - 8, dot_y - 8, dot_x + 8, dot_y + 8], fill=RED)

            # siren waves above devices (never overlapping screen text or edges)
            if phone_ringing:
                im = waves(im, 680, 114, (i - 10) / 16, RED, max_r=42)
            if laptop_ringing:
                im = waves(im, 160, 144, (i - 15) / 11, RED, max_r=46)
        else:
            chip_c(d, 680, 324, "STOP EVERYWHERE", font("arialbd.ttf", 15), "#0d1117", GREEN)
            chip_c(d, 160, 324, "cleared", f_chip, "#0d1117", GREEN)

        frames.append(im)
    save_gif(frames, "demo_thief.gif")


# ---------------------------------------------------------------------------
# GIF 2 - intruder guard: failed logon -> face -> lock+siren -> photo to phone
# ---------------------------------------------------------------------------

def gif_intruder():
    N = 34
    frames = []
    for i in range(N):
        im, d = base()
        title(d, "Intruder Guard", "failed logon -> face verdict -> lock, siren, photo")

        lscr = laptop(d, 80, 144, w=220, h=134, tint=RED if 14 <= i < 28 else None)
        pscr = phone(d, 626, 122, w=112, h=188, tint=BLUE if 22 <= i < 30 else None)
        cloud(d, W / 2, 116, tint=PURPLE if 20 <= i < 28 else ORANGE, label="photo" if 20 <= i < 28 else "relay")

        f_sm = font("segoeui.ttf", 14)
        fc = font("consolab.ttf", 13)
        lx, ly = 190, 211  # laptop center

        if i < 6:
            text_c(d, (lx, 184), "Locked", font("arialbd.ttf", 18), TEXT)
            dots = "." * (2 + (i % 4))
            text_c(d, (lx, 222), "password " + dots, fc, MUTED)
            chip_c(d, lx, 322, "guard armed", f_sm, MUTED, PANEL)
        elif i < 10:
            off = 0 if i % 2 == 0 else 5
            text_c(d, (lx + off, 184), "Locked", font("arialbd.ttf", 18), RED)
            text_c(d, (lx, 222), "Event 4625 - FAILED", fc, RED)
            chip_c(d, lx, 322, "failed logon detected", font("arialbd.ttf", 15), "#0d1117", AMBER)
        elif i < 17:
            # camera flash on first frame of capture
            if i == 10:
                ov = Image.new("RGBA", im.size, (255, 255, 255, 65))
                im = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
                d = ImageDraw.Draw(im)
            text_c(d, (lx, 162), "Face check", font("arialbd.ttf", 16), TEXT)
            # face oval + brackets cleanly below "Face check" (cy=224, top=194)
            cx, cy = lx, 224
            d.ellipse([cx - 20, cy - 22, cx + 20, cy + 22], outline=BLUE, width=3)
            for bx, by, sx, sy in [(-30, -30, 1, 1), (30, -30, -1, 1), (-30, 30, 1, -1), (30, 30, -1, -1)]:
                d.line([cx + bx, cy + by, cx + bx + 11 * sx, cy + by], fill=BLUE, width=3)
                d.line([cx + bx, cy + by, cx + bx, cy + by + 11 * sy], fill=BLUE, width=3)
            if i >= 14:
                chip_c(d, lx, 322, "verdict: UNKNOWN", font("arialbd.ttf", 15), "#0d1117", RED)
            else:
                chip_c(d, lx, 322, "scanning...", font("arialbd.ttf", 15), "#0d1117", BLUE)
        elif i < 28:
            text_c(d, (lx, 208), "LOCKED", font("arialbd.ttf", 24), RED)
            chip_c(d, lx, 322, "LOCKED + SIREN", font("arialbd.ttf", 15), "#0d1117", RED)
            # snapshot icon flies laptop -> cloud -> phone
            if 20 <= i <= 26:
                tt = ease((i - 20) / 6)
                if tt < 0.5:
                    k = tt * 2
                    px = 304 + k * (W / 2 - 304)
                    py = 200 + k * (150 - 200)
                else:
                    k = (tt - 0.5) * 2
                    px = W / 2 + k * (624 - W / 2)
                    py = 150 + k * (190 - 150)
                d.rounded_rectangle([px - 22, py - 15, px + 22, py + 15], radius=4, fill=TEXT, outline=BLUE, width=2)
                d.polygon([px - 18, py + 12, px - 2, py - 4, px + 10, py + 12], fill=BLUE)
                d.ellipse([px + 6, py - 10, px + 14, py - 2], fill=AMBER)
            im = waves(im, lx, 136, (i - 17) / 11, RED, max_r=46)
        else:
            text_c(d, (lx, 208), "LOCKED", font("arialbd.ttf", 22), MUTED)
            chip_c(d, lx, 322, "standing down / capped", font("segoeui.ttf", 14), TEXT, PANEL)

        # phone side (centered at x=682)
        if i < 20:
            text_c(d, (682, 166), "watching", f_sm, MUTED)
        else:
            text_c(d, (682, 150), "THIEF_ALERT", font("consolab.ttf", 13), RED)
            d.rounded_rectangle([644, 170, 720, 218], radius=6, fill=TEXT)
            d.polygon([648, 214, 672, 186, 694, 214], fill=BLUE)
            d.ellipse([700, 176, 712, 188], fill=AMBER)
            text_c(d, (682, 236), "from laptop", font("segoeui.ttf", 12), MUTED)

        frames.append(im)
    save_gif(frames, "demo_intruder.gif")


# ---------------------------------------------------------------------------
# GIF 3 - pairing + test alert
# ---------------------------------------------------------------------------

def gif_pair():
    N = 30
    frames = []
    code = "4 8 2 9 1 3"
    for i in range(N):
        im, d = base()
        title(d, "Pair in 30 seconds", "one code, one account, every device")

        lscr = laptop(d, 80, 148, w=220, h=130, tint=GREEN if 15 <= i < 21 else None)
        pscr = phone(d, 622, 124, w=116, h=184, tint=GREEN if 15 <= i < 21 else None)
        cloud(d, W / 2, 116)

        lx = 190
        px_c = 680  # phone center

        if i < 15:
            text_c(d, (lx, 182), "Pairing Code", font("segoeui.ttf", 15), MUTED)
            text_c(d, (lx, 218), code, font("consolab.ttf", 28), GREEN)
            chip_c(d, lx, 322, "battery-music pair", font("consolab.ttf", 14), TEXT, PANEL)
        else:
            text_c(d, (lx, 188), "Paired", font("arialbd.ttf", 20), GREEN)
            text_c(d, (lx, 224), "account linked", font("segoeui.ttf", 14), MUTED)
            chip_c(d, lx, 322, "same account = same alarm", font("segoeui.ttf", 14), TEXT, PANEL)

        # phone digits fill in
        typed = min(6, max(0, (i - 4)))
        digits = code.split()
        shown = " ".join(digits[:typed])
        text_c(d, (px_c, 152), "Enter code", font("segoeui.ttf", 14), MUTED)
        d.rounded_rectangle([634, 174, 726, 206], radius=8, fill="#0d1117", outline=PANEL_EDGE)
        text_c(d, (px_c, 190), shown, font("consolab.ttf", 13), BLUE)
        if i >= 15:
            text_c(d, (px_c, 232), "PAIRED", font("arialbd.ttf", 16), GREEN)
        if i >= 20:
            chip_c(d, px_c, 322, "SEND TEST ALERT", font("arialbd.ttf", 13), "#0d1117", GREEN)
            if i <= 25:
                tt = ease((i - 20) / 5)
                if tt < 0.5:
                    k = tt * 2
                    dx = 620 + k * (W / 2 - 620)
                    dy = 200 + k * (142 - 200)
                else:
                    k = (tt - 0.5) * 2
                    dx = W / 2 + k * (302 - W / 2)
                    dy = 142 + k * (205 - 142)
                d.ellipse([dx - 7, dy - 7, dx + 7, dy + 7], fill=GREEN)
        if i >= 24:
            text_c(d, (lx, 252), "rings!", font("arialbd.ttf", 15), GREEN)
            im = waves(im, lx, 140, (i - 24) / 6, GREEN, max_r=44)

        frames.append(im)
    save_gif(frames, "demo_pair.gif")


if __name__ == "__main__":
    gif_thief()
    gif_intruder()
    gif_pair()
    print("done ->", os.path.abspath(OUT))
