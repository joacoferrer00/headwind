"""Draw every generated texture into the work folder. Needs numpy and Pillow.

usage: python make_textures.py <path to Inter.woff2, shipped with Blender>
"""

import sys

import airframe as af
import numpy as np
import paths as P
from paths import WORK
from PIL import Image, ImageDraw, ImageFont

Image.MAX_IMAGE_PIXELS = None
FONT = sys.argv[1]
INK = np.array([0.020, 0.064, 0.200])  # linear
INK_LIGHT = np.array([0.20, 0.36, 0.58])


# ---------------------------------------------------------------- helpers
def srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


def save(name, a, linear=False, quality=90):
    """Write WebP, except the maps that still get occlusion baked in Blender, which stay PNG until then."""
    a = a if linear else srgb(a)
    im = Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))
    if name.endswith(".webp"):
        im.save(WORK / name, quality=quality, method=6, use_sharp_yuv=True)
    else:
        im.save(WORK / name)


def font(size, weight=500):
    f = ImageFont.truetype(FONT, size)
    f.set_variation_by_axes([14, weight])
    return f


def noise(shape, cell, seed, octaves=4):
    """Tileable value noise around 0, about -1..1."""
    rng = np.random.default_rng(seed)
    out, amp, total = np.zeros(shape, np.float32), 1.0, 0.0
    for o in range(octaves):
        n = [max(2, int(round(s / cell * 2**o))) for s in shape]
        if min(n) > min(shape):
            break
        g = rng.uniform(-1, 1, n).astype(np.float32)
        g = np.pad(g, 2, mode="wrap")
        # crop in grid units so the tile stays exact
        im = Image.fromarray(g).resize(
            (shape[1], shape[0]), Image.BICUBIC, box=(1.5, 1.5, n[1] + 1.5, n[0] + 1.5)
        )
        out += amp * np.asarray(im)
        total += amp**2
        amp *= 0.5
    return out / np.sqrt(total)


def down(a, k=2):
    h, w = a.shape[:2]
    return a.reshape(h // k, k, w // k, k, *a.shape[2:]).mean((1, 3))


def step(d, width):
    """1 inside (d < 0), 0 outside, soft over `width`."""
    return np.clip(0.5 - d / width, 0, 1)


def rrect(x, y, cx, cy, hw, hh, r):
    qx, qy = np.abs(x - cx) - hw + r, np.abs(y - cy) - hh + r
    return (
        np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
        + np.minimum(np.maximum(qx, qy), 0)
        - r
    )


def polygon(x, y, pts, r=0.0):
    """Signed distance to a convex polygon."""
    pts = np.array(pts, float)
    c, d = pts.mean(0), None
    for a, b in zip(pts, np.roll(pts, -1, 0)):
        n = np.array([b[1] - a[1], a[0] - b[0]])
        n /= np.hypot(*n)
        if n @ (c - a) > 0:
            n = -n
        e = (x - a[0]) * n[0] + (y - a[1]) * n[1] + r
        d = e if d is None else np.maximum(d, e)
    return d - r


def normal(height, px_u, px_v, strength=1.0, wrap=(False, False)):
    """OpenGL normal map from a height field. px_u and px_v are the pixel sizes in the unit of height."""

    def grad(h, axis, w):
        if w:
            return (np.roll(h, -1, axis) - np.roll(h, 1, axis)) / 2
        return np.gradient(h, axis=axis)

    dx, dy = (
        grad(height, 1, wrap[1]) / px_u * strength,
        -grad(height, 0, wrap[0]) / px_v * strength,
    )
    n = np.stack([-dx, -dy, np.ones_like(dx)], -1)
    return n / np.linalg.norm(n, axis=-1, keepdims=True) * 0.5 + 0.5


def orm(rough, metal):
    return np.stack(
        [np.ones_like(rough), rough, np.broadcast_to(metal, rough.shape)], -1
    )


def mix(base, colour, mask):
    return base + (np.asarray(colour) - base) * mask[..., None]


# ---------------------------------------------------------------- airliner
def fuselage():
    W, H, k = 2048, 1024, 2
    u = (np.arange(W * k) + 0.5) / (W * k)
    v = 1 - (np.arange(H * k) + 0.5) / (H * k)
    x = af.x_of_u(u)[None, :].astype(np.float32)
    phi = ((v - 0.5) * 2 * np.pi)[:, None].astype(np.float32)  # v = 0.5 is the crown
    y, z = af.fuselage_point(x, phi)
    top, bot, wid, mid = af.fuselage(x)
    rad = np.maximum(wid, 0.05)
    arc = phi * rad
    left, side = y > 0, np.abs(phi) < 2.6
    X = np.broadcast_to(x, y.shape)

    rough = np.full(y.shape, 0.30, np.float32)
    height = np.zeros(y.shape, np.float32)
    col = np.ones(y.shape + (3,), np.float32) * np.array([0.80, 0.805, 0.80])
    aa = 0.012

    # two-colour cheatline that climbs towards the fin
    rise = 0.012 * np.maximum(x - 22.5, 0) ** 2.0
    grow = 1 - np.exp(
        -np.maximum(x - 1.05, 0) / 0.8
    )  # the bands start as a point on the nose

    def band(mid, half, x0):
        return step(np.abs(z - rise - mid) - half * grow, aa) * step(-(x - x0), 0.03)

    col = mix(col, INK, band(-0.22, 0.20, 1.1))
    col = mix(col, INK_LIGHT, band(-0.545, 0.055, 1.6))
    # grey belly
    col = mix(
        col,
        [0.52, 0.54, 0.56],
        step(z + 1.28 - 0.9 * rise, aa) * step(-(x - 2.2), 0.05) * step(x - 30, 0.05),
    )

    # panel lines
    def groove(d, w=0.020, depth=0.010, tint=0.10):
        nonlocal height, col
        m = np.exp(-((d / w) ** 2))
        height -= depth * m
        col *= (1 - tint * m)[..., None]

    for f in (
        1.15,
        3.95,
        6.2,
        9.6,
        12.4,
        16.0,
        19.4,
        22.8,
        26.0,
        28.8,
        31.6,
        34.2,
        36.4,
    ):
        groove(X - f)
    length = step(-(X - 3.95), 0.1) * step(X - 34, 0.1)
    for ang in (0.42, 1.18, 2.02):
        m = np.exp(-((((np.abs(phi) - ang) * rad) / 0.018) ** 2)) * length
        height -= 0.008 * m
        col *= (1 - 0.07 * m)[..., None]
    # rivet rows beside the frames, felt more than seen
    riv = np.zeros_like(height)
    for f in np.arange(4.4, 34, 1.6):
        riv += np.exp(-(((X - f) / 0.02) ** 2)) * (
            0.5 + 0.5 * np.cos(arc * 2 * np.pi / 0.12)
        )
    height -= 0.0025 * riv

    # doors
    for cx, hw, zc, hh in ((5.0, 0.42, 0.27, 0.96), (30.3, 0.42, 0.33, 0.93)):
        d = rrect(X, z, cx, zc, hw, hh, 0.14)
        groove(np.where(side, d, 9), 0.022, 0.016, 0.45)
        col = mix(
            col,
            [0.02, 0.022, 0.026],
            step(rrect(X, z, cx, 0.62, 0.09, 0.12, 0.06), aa) * side,
        )
    for cx in (14.55, 15.55):
        groove(
            np.where(side, rrect(X, z, cx, 0.42, 0.29, 0.52, 0.10), 9),
            0.02,
            0.012,
            0.40,
        )
    for cx, hw in ((8.9, 0.93), (24.4, 0.93)):
        groove(
            np.where(~left, rrect(X, z, cx, -1.05, hw, 0.62, 0.10), 9),
            0.02,
            0.012,
            0.30,
        )

    # cabin windows: dark acrylic in a slightly raised frame
    skip = [(5.0, 0.7), (30.3, 0.7)]
    glass = np.zeros_like(height)
    frame = np.zeros_like(height)
    for cx in np.arange(6.35, 29.4, 0.533):
        if any(abs(cx - c) < r for c, r in skip):
            continue
        sel = np.abs(x[0] - cx) < 0.4
        d = rrect(X[:, sel], z[:, sel], cx, 0.50, 0.125, 0.18, 0.115)
        glass[:, sel] = np.maximum(glass[:, sel], step(d, aa))
        frame[:, sel] = np.maximum(frame[:, sel], np.exp(-(((d - 0.02) / 0.022) ** 2)))
    glass *= side
    frame *= side
    height += 0.004 * frame - 0.012 * glass
    col = mix(col, [0.50, 0.51, 0.52], 0.55 * frame * (1 - glass))
    col = mix(col, [0.013, 0.015, 0.020], glass)
    rough += (0.10 - rough) * glass

    # flight deck glazing, drawn in (x, arc from the crown) so that both sides match
    a = np.abs(phi)
    panes = [
        [(1.80, 0.035), (2.02, 0.80), (2.60, 0.70), (2.50, 0.035)],
        [(2.09, 0.86), (2.66, 1.23), (3.02, 0.95), (2.68, 0.72)],
        [(2.75, 1.27), (3.34, 1.32), (3.42, 1.05), (3.10, 0.97)],
    ]
    cock, rim = np.zeros_like(height), np.zeros_like(height)
    for pts in panes:
        s = 1.5  # radius used to turn angle into metres
        d = polygon(X, a * s, [(px, pa * s) for px, pa in pts], 0.05)
        cock = np.maximum(cock, step(d, aa))
        rim = np.maximum(rim, np.exp(-(((d - 0.028) / 0.022) ** 2)))
    height += 0.006 * rim - 0.012 * cock
    col = mix(col, [0.10, 0.105, 0.11], 0.8 * rim * (1 - cock))
    col = mix(col, [0.010, 0.012, 0.016], cock)
    rough += (0.06 - rough) * cock

    # radome edge, dust and handling marks
    n = noise(height.shape, 700, 3, 5)
    col *= (1 - 0.018 * np.clip(n, 0, 1))[..., None]
    rough = np.clip(
        rough
        + (0.05 * n + 0.03 * noise(height.shape, 90, 4, 3)) * (1 - glass) * (1 - cock),
        0.05,
        1,
    )
    height += 0.0006 * noise(height.shape, 260, 5, 2)

    col, rough, height = down(col), down(rough), down(height)
    save("fuselage_base.webp", col)
    save("fuselage_orm.png", orm(rough, 0.0), True)
    save("fuselage_normal.webp", normal(height, 0.0198, 0.0121, 1.6), True, 96)


def wings():
    k = 2
    W, H = af.ATLAS[0] * k, af.ATLAS[1] * k
    col = np.ones((H, W, 3), np.float32) * 0.66
    rough, metal = np.full((H, W), 0.36, np.float32), np.zeros((H, W), np.float32)
    height = np.zeros((H, W), np.float32)
    light, dark = np.array([0.62, 0.635, 0.65]), np.array([0.40, 0.415, 0.43])

    def region(name):
        x, y, w, h = (c * k for c in af.REGIONS[name])
        g = 4 * k
        u = (np.arange(w) + 0.5 - g) / (w - 2 * g)
        v = (np.arange(h) + 0.5 - g) / (h - 2 * g)
        return (
            (slice(y, y + h), slice(x, x + w)),
            np.clip(u, 0, 1)[None, :],
            np.clip(v, 0, 1)[:, None],
        )

    def lift(name, stations, mirror, root, slat, flap, cuts, dark_box=False, tip=None):
        sl, u, v = region(name)
        st = np.array(stations)
        s = af.path_length(stations)
        chord = np.interp(u, s / s[-1], st[:, 3])
        span, frac = u * s[-1] + root + 0 * v, (1 - v if mirror else v) + 0 * u
        c = np.ones(span.shape + (3,), np.float32) * light
        r, m, hg = (
            np.full(span.shape, 0.36, np.float32),
            np.zeros(span.shape, np.float32),
            np.zeros(span.shape, np.float32),
        )

        def line(d, w=0.022, depth=0.012, tint=0.40, where=1.0):
            nonlocal c, hg
            g = np.exp(-((d / w) ** 2)) * where
            hg -= depth * g
            c *= (1 - tint * g)[..., None]

        if dark_box:
            box = (
                step(-(frac - slat) * chord, 0.02)
                * step((frac - 0.62) * chord, 0.02)
                * step(span - 15.6, 0.02)
            )
            c = mix(c, dark, box)
        edge = step((frac - 0.045) * chord, 0.02) * step(span - (tip or 99), 0.02)
        c = mix(c, [0.78, 0.79, 0.80], edge)
        m, r = m + 0.9 * edge, r - 0.10 * edge
        lim = step(span - (tip or 99), 0.02)
        line((frac - slat) * chord, where=lim)
        line((frac - flap) * chord, 0.03, 0.02, 0.55, where=lim)
        line((frac - 0.40) * chord, 0.015, 0.006, 0.12, where=lim)
        for y0, lo, hi in cuts:
            line(
                span - y0,
                where=step(-(frac - lo) * chord, 0.02)
                * step((frac - hi) * chord, 0.02),
            )
        # fastener rows
        for fr in (slat + 0.03, 0.40, flap - 0.03):
            hg -= (
                0.002
                * np.exp(-(((frac - fr) * chord / 0.018) ** 2))
                * (0.5 + 0.5 * np.cos(span * 2 * np.pi / 0.11))
            )
        if tip:
            c = mix(c, INK, step(-(span - tip), 0.02))
        n = noise(span.shape, 500, len(name) * 7, 5)
        c *= (1 - 0.035 * np.clip(n, -0.3, 1))[..., None]
        r = r + 0.05 * n + 0.03 * noise(span.shape, 80, 11, 3)
        col[sl], rough[sl], metal[sl], height[sl] = c, r, m, hg

    wing = af.wing_stations()
    slats = [(y, 0.0, 0.14) for y in (2.6, 5.75, 8.4, 11.1, 13.8, 16.2)]
    flaps = [(y, 0.74, 1.0) for y in (2.2, 6.4, 13.0, 16.1)]
    spoil = [(y, 0.62, 0.74) for y in (4.0, 6.4, 8.0, 9.6, 11.2, 12.8)]
    ribs = [(y, 0.14, 0.62) for y in (3.4, 6.4, 9.8, 13.2)]
    lift(
        "wing_top",
        wing,
        True,
        1.0,
        0.14,
        0.74,
        slats + flaps + spoil + ribs,
        True,
        16.75,
    )
    lift(
        "wing_bottom", wing, False, 1.0, 0.12, 0.72, slats + flaps + ribs, False, 16.75
    )
    stab = af.stab_stations()
    cuts = [(1.2, 0.68, 1.0), (5.6, 0.68, 1.0)]
    lift("stab_top", stab, True, 0.3, 0.10, 0.68, cuts)
    lift("stab_bottom", stab, False, 0.3, 0.10, 0.68, cuts)

    # fin: ink blue, one light band that continues the cheatline
    sl, u, v = region("fin")
    st = np.array(af.fin_stations())
    s = af.path_length(st)
    chord, h = np.interp(u, s / s[-1], st[:, 3]), u * s[-1] - 0.7 + 0 * v
    le = np.interp(u, s / s[-1], st[:, 0])
    xx = le + (1 - v) * chord
    slant = (xx - 31.2) * 0.62 - (h - 0.4) * 0.52
    c = np.ones(h.shape + (3,), np.float32) * INK
    c = mix(c, INK_LIGHT, step(np.abs(slant - 0.15) - 0.13, 0.015))
    c = mix(c, [0.80, 0.805, 0.80], step(-(slant - 0.42), 0.015))
    d = (1 - v - 0.70) * chord
    g = np.exp(-((d / 0.03) ** 2)) + np.exp(-(((h - 3.1) / 0.02) ** 2)) * (1 - v > 0.70)
    edge = step((1 - v - 0.035) * chord, 0.02)
    c = mix(c * (1 - 0.4 * np.clip(g, 0, 1))[..., None], [0.78, 0.79, 0.80], edge)
    n = noise(h.shape, 420, 31, 5)
    col[sl], height[sl], metal[sl] = c, -0.016 * g, 0.9 * edge
    rough[sl] = 0.30 + 0.05 * n

    # nacelle: u round the engine, v from the lip to the nozzle
    sl, u, v = region("nacelle")
    c = np.ones((v.size, u.size, 3), np.float32) * np.array([0.80, 0.805, 0.80])
    c = mix(c, INK, step(np.abs(v - 0.60) - 0.05, 0.01) + 0 * u)
    c = mix(c, INK_LIGHT, step(np.abs(v - 0.68) - 0.012, 0.01) + 0 * u)
    g = sum(np.exp(-(((v - f) / 0.008) ** 2)) for f in (0.14, 0.52, 0.80)) + 0 * u
    seam = np.exp(-(((np.abs(u - 0.5) - 0.5) * 7.4 / 0.02) ** 2)) + np.exp(
        -(((u - 0.5) * 7.4 / 0.02) ** 2)
    )
    g = np.clip(g + seam * (v > 0.14), 0, 1)
    col[sl], height[sl] = c * (1 - 0.35 * g)[..., None], -0.012 * g
    rough[sl] = 0.28 + 0.05 * noise(g.shape, 300, 41, 4)

    sl, u, v = region("plain")
    col[sl] = np.array([0.66, 0.67, 0.68])
    rough[sl] = 0.36 + 0.05 * noise(rough[sl].shape, 200, 43, 4)

    save("wings_base.webp", down(col))
    save("wings_orm.png", orm(down(rough), down(metal)), True)
    save("wings_normal.webp", normal(down(height), 0.015, 0.012, 1.5), True, 96)


# ---------------------------------------------------------------- ruler
def ruler():
    """Both graduated strips of a face side by side: two strips wide, 300 mm tall."""
    k, W, H = 2, 512, 4096
    w, h = W * k, H * k
    sx, sy = w / (2 * P.STRIP), h / P.RULER_HEIGHT
    ink = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(ink)

    def Y(mm):
        return h - mm * sy

    def text(cx, mm, s, size, weight, anchor="mm"):
        # drawn large and squeezed, since the pixels are not square
        f = font(200, weight)
        left, t, r, b = f.getbbox(s, anchor="ls")
        im = Image.new("L", (r - left + 8, b - t + 8), 0)
        ImageDraw.Draw(im).text((4 - left, 4 - t), s, fill=255, font=f, anchor="ls")
        cap = -f.getbbox("0", anchor="ls")[1]
        tw, th = int(im.width * size / cap * sx), int(im.height * size / cap * sy)
        im = im.resize((tw, th), Image.LANCZOS)
        ink.paste(im, (int(cx * sx - tw / 2), int(Y(mm) - th / 2)), im)

    def tick(edge, sign, mm, length, width):
        x0, x1 = sorted((edge * sx, (edge + sign * length) * sx))
        d.rectangle([x0, Y(mm) - width / 2 * sy, x1, Y(mm) + width / 2 * sy], fill=255)

    S = P.STRIP
    for i in range(P.MINUTES * 6 + 1):  # one tick per 10 seconds
        mm = P.ZERO_AT + i * P.PER_MINUTE / 6
        minute, half = i % 6 == 0, i % 6 == 3
        # the line of a whole minute runs under its numeral, up to the flute
        length, width = (11.0, 0.50) if minute else (3.4, 0.36) if half else (2.2, 0.28)
        tick(0.0, 1, mm, length, width)
        tick(2 * S, -1, mm, length, width)
    for m in range(P.MINUTES + 1):
        # The numeral stands on its line, clear of the thread of ink that lies along it.
        size = 6.2 if m < 10 else 4.9
        mm = P.ZERO_AT + m * P.PER_MINUTE + 1.75 + size / 2
        text(7.6, mm, str(m), size, 720)
        text(2 * S - 7.6, mm, str(m), size, 720)
    top = P.ZERO_AT + P.MINUTES * P.PER_MINUTE + 14
    for cx in (S / 2 + 0.6, 1.5 * S - 0.6):
        text(cx, top, "MIN", 2.5, 600)
        text(cx, 14, "1 LAP = 1 MIN", 1.15, 500)

    a = np.asarray(ink, np.float32) / 255
    # hand-rubbed paint: tiny gaps in the fill
    a = a * np.clip(
        1.02 - 0.16 * np.clip(noise(a.shape, 40, 6, 3) - 0.55, 0, 1) * 2, 0, 1
    )
    n = noise(a.shape, 900, 8, 5)
    x = (np.arange(w) + 0.5)[None, :] / sx
    edge = np.minimum(x, 2 * S - x)
    grime = np.clip(0.5 * n + 0.6 * np.exp(-edge / 1.2) - 0.25, 0, 1)
    col = np.ones(a.shape + (3,), np.float32) * np.array([0.77, 0.765, 0.735])
    col *= 1 - 0.10 * grime[..., None] * np.array([0.8, 1.0, 1.35])
    col = mix(col, [0.012, 0.013, 0.016], np.clip(a, 0, 1))
    # long hairline scratches from years of pencils
    rng = np.random.default_rng(12)
    sc = Image.new("L", (w // 2, h // 2), 0)
    sd = ImageDraw.Draw(sc)
    for _ in range(170):
        x0, y0 = rng.uniform(0, w / 2), rng.uniform(0, h / 2)
        L, ang = rng.exponential(120), rng.normal(np.pi / 2, 0.35)
        sd.line(
            [x0, y0, x0 + L * np.cos(ang) * 0.5, y0 + L * np.sin(ang)],
            fill=int(rng.uniform(40, 150)),
        )
    sc = np.asarray(sc.resize((w, h), Image.BILINEAR), np.float32) / 255
    rough = 0.40 + 0.06 * n + 0.10 * a + 0.12 * sc
    soft = np.asarray(ink.resize((W, H), Image.LANCZOS), np.float32) / 255
    height = -0.10 * soft - 0.011 * down(sc) + 0.0012 * noise((H, W), 10, 14, 2)
    save("ruler_base.webp", down(col))
    save("ruler_orm.webp", orm(down(rough), 0.0), True)
    save("ruler_normal.webp", normal(height, k / sx, k / sy, 0.9), True, 96)


def brushed():
    """Fine lines along v for the aluminium, tileable."""
    n = 512
    rng = np.random.default_rng(21)
    lines = np.zeros((n, n), np.float32)
    for sigma, amp in ((60, 1.0), (20, 0.5)):
        r = rng.normal(size=(n, n))
        f = np.fft.fftfreq(n) * n
        filt = np.exp(-0.5 * (f / (n / (2 * np.pi * sigma))) ** 2)
        r = np.real(np.fft.ifft(np.fft.fft(r, axis=0) * filt[:, None], axis=0))
        lines += amp * r / r.std()
    lines /= lines.std()
    save("brushed_normal.webp", normal(lines * 0.05, 1, 1, 1.0, (True, True)), True, 96)
    save("brushed_orm.webp", orm(np.clip(0.34 + 0.05 * lines, 0.1, 1), 1.0), True)


# ---------------------------------------------------------------- paper
def paper_fibre():
    """Tile of 60 mm: cold-pressed tooth plus loose fibres."""
    n, mm = 1024, 60 / 1024
    rng = np.random.default_rng(33)
    big = Image.new("L", (n * 3, n * 3), 0)
    d = ImageDraw.Draw(big)
    for _ in range(2600):
        x, y, a, L = (
            rng.uniform(0, n),
            rng.uniform(0, n),
            rng.uniform(0, np.pi),
            rng.uniform(15, 70),
        )
        bend = rng.normal(0, 0.5)
        pts = [
            (x + L * t * np.cos(a + bend * t), y + L * t * np.sin(a + bend * t))
            for t in np.linspace(0, 1, 6)
        ]
        for ox in range(3):
            for oy in range(3):
                d.line(
                    [(p + ox * n, q + oy * n) for p, q in pts],
                    fill=int(rng.uniform(60, 200)),
                    width=1,
                )
    fib = np.asarray(big, np.float32)[n : 2 * n, n : 2 * n] / 255
    tooth = (
        noise((n, n), 14, 34, 3)
        + 0.6 * noise((n, n), 5, 35, 2)
        + 0.5 * noise((n, n), 70, 36, 2)
    )
    save(
        "paper_normal.webp",
        normal(0.034 * tooth + 0.040 * fib, mm, mm, 1.0, (True, True)),
        True,
        96,
    )


def paper():
    x0, x1, y0, y1 = *P.PAPER_X, *P.PAPER_Y
    W = 4096
    s = W / (x1 - x0)
    H = int(round((y1 - y0) * s / 4)) * 4
    k = 2
    mask = np.zeros((H, W), np.float32)
    rng = np.random.default_rng(5)
    q = s * k

    def pt(x, y):
        return ((x - x0) * q, (y1 - y) * q)

    def layer(strength, draw):
        im = Image.new("L", (W * k, H * k), 0)
        draw(ImageDraw.Draw(im))
        a = np.asarray(im.resize((W, H), Image.BOX), np.float32) / 255
        np.maximum(mask, strength * a, out=mask)

    def stroke(d, pts, width=0.30, over=0.0):
        """A pencil line: pressure swells and fades along it. `over` runs past both ends."""
        width *= 2.2
        p = np.array(pts, float)
        if over and len(p) == 2:
            t = (p[1] - p[0]) / np.hypot(*(p[1] - p[0]))
            p = np.array(
                [
                    p[0] - t * over * rng.uniform(0.6, 1.4),
                    p[1] + t * over * rng.uniform(0.6, 1.4),
                ]
            )
        seg = np.hypot(*np.diff(p, axis=0).T)
        L = np.concatenate([[0], np.cumsum(seg)])
        t = np.linspace(0, L[-1], max(2, int(L[-1] / 1.5)))
        xs, ys = np.interp(t, L, p[:, 0]), np.interp(t, L, p[:, 1])
        ph = rng.uniform(0, 9, 3)
        pr = 0.80 + 0.13 * np.sin(t / 23 + ph[0]) + 0.07 * np.sin(t / 7 + ph[1])
        for i in range(len(t) - 1):
            wpx = max(1, int(round(width * q * (0.85 + 0.25 * pr[i]))))
            d.line(
                [pt(xs[i], ys[i]), pt(xs[i + 1], ys[i + 1])],
                fill=int(255 * min(1, pr[i])),
                width=wpx,
            )

    def circle(d, cx, cy, r, a0=0, a1=360, width=0.30):
        a = np.radians(np.linspace(a0, a1, max(12, int(r * abs(a1 - a0) / 60))))
        stroke(d, np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], 1), width)

    def text(d, x, y, t, size, weight=400, anchor="ls"):
        d.text(
            pt(x, y),
            t,
            fill=235,
            font=font(int(size * q / 0.727), weight),
            anchor=anchor,
        )

    R = P.LAP_RADIUS

    def faint(d):  # construction lines
        for y in (0, -R, R):
            stroke(d, [(x0 + 24, y), (x1 - 24, y)], 0.22)
        for x in (0, -R, R):
            stroke(d, [(x, -188), (x, 160)], 0.22)
        for a in (45, 135):
            c, n = np.cos(np.radians(a)), np.sin(np.radians(a))
            stroke(d, [(-105 * c, -105 * n), (105 * c, 105 * n)], 0.20)
        for r in (R - 12, R + 12):
            circle(d, 0, 0, r, 0, 360, 0.20)
        for i in range(8):  # projection lines from the side view
            y = -96 + 24 * i
            stroke(d, [(-300, y), (-118, y)], 0.18)
        for x in np.arange(96, 236, 5.0):  # hatching beside the runway
            stroke(d, [(x, -R - 17), (x + 8, -R - 25)], 0.16)

    def firm(d):  # the drawing itself
        circle(d, 0, 0, R, -12, 366, 0.42)
        for i in range(72):  # degree ring
            a = np.radians(5 * i)
            r0, r1 = R + 12, R + 12 + (5 if i % 9 == 0 else 3 if i % 3 == 0 else 1.8)
            stroke(
                d,
                [(r0 * np.cos(a), r0 * np.sin(a)), (r1 * np.cos(a), r1 * np.sin(a))],
                0.24,
            )
        rx0, rx1, hw = 88, 244, 17
        for a, b in (
            ((rx0, -R - hw), (rx1, -R - hw)),
            ((rx0, -R + hw), (rx1, -R + hw)),
            ((rx0, -R - hw), (rx0, -R + hw)),
            ((rx1, -R - hw), (rx1, -R + hw)),
        ):
            stroke(d, [a, b], 0.40, 3)
        for i in range(8):
            y = -R - hw + 3.2 + i * 3.95
            for off in (0, 0.7, 1.4):
                stroke(d, [(rx0 + 4, y + off), (rx0 + 20, y + off)], 0.45)
        for x in np.arange(rx0 + 30, rx1 - 8, 16):
            stroke(d, [(x, -R), (x + 9, -R)], 0.5)
        # ruler foot
        c = P.FACE / np.sqrt(3)
        tri = [
            (c * np.cos(np.radians(t)), c * np.sin(np.radians(t)))
            for t in (90, 210, 330, 90)
        ]
        for a, b in zip(tri, tri[1:]):
            stroke(d, [a, b], 0.3, 4)
        # side view: the coil seen from the side is a sine wave
        cx, yb = -215, -96
        for x in (cx - 9, cx + 9):
            stroke(d, [(x, yb), (x, yb + 192)], 0.36, 3)
        t = np.linspace(0, 7, 700)
        stroke(d, np.stack([cx + 62 * np.cos(2 * np.pi * t), yb + 24 * t], 1), 0.36)
        for i in range(8):
            stroke(d, [(cx - 9, yb + 24 * i), (cx - 3, yb + 24 * i)], 0.34)
        stroke(d, [(x0 + 34, yb), (cx + 78, yb)], 0.42, 2)
        # dimension line under the plan
        stroke(d, [(0, -128), (R, -128)], 0.24)
        for x, sgn in ((0, 1), (R, -1)):
            stroke(d, [(x + sgn * 4, -127), (x, -128), (x + sgn * 4, -129)], 0.28)
        text(d, R / 2, -126.4, "R", 3.0, 400, "ms")
        # border and title block
        for a, b in (
            ((x0 + 12, y0 + 12), (x1 - 12, y0 + 12)),
            ((x1 - 12, y0 + 12), (x1 - 12, y1 - 12)),
            ((x1 - 12, y1 - 12), (x0 + 12, y1 - 12)),
            ((x0 + 12, y1 - 12), (x0 + 12, y0 + 12)),
        ):
            stroke(d, [a, b], 0.5, 1.5)
        bx, by = x1 - 12 - 128, y0 + 12
        for a, b in (
            ((bx, by), (bx, by + 40)),
            ((bx, by + 40), (x1 - 12, by + 40)),
            ((bx, by + 24), (x1 - 12, by + 24)),
            ((bx, by + 12), (x1 - 12, by + 12)),
            ((bx + 70, by), (bx + 70, by + 24)),
        ):
            stroke(d, [a, b], 0.36, 1)

    def lettering(d):
        bx, by = x1 - 12 - 128, y0 + 12
        text(d, bx + 5, by + 29.5, "HOLDING PATTERN", 5.0, 500)
        text(d, bx + 5, by + 16.2, "PLAN AND SIDE VIEW", 2.8)
        text(d, bx + 5, by + 4.2, "ONE LAP = ONE MINUTE", 2.8)
        text(d, bx + 75, by + 16.2, "SCALE 1:350", 2.8)
        text(d, bx + 75, by + 4.2, "SHEET 1", 2.8)

    layer(0.80, faint)
    layer(1.0, firm)
    layer(0.88, lettering)

    tooth = noise((H, W), 5, 51, 3)
    grain = np.clip(0.86 + 0.40 * tooth, 0.12, 1)  # graphite sits on the high fibres
    g = mask * grain
    smear = np.clip(noise((H, W), 900, 52, 4), 0, 1) ** 1.5
    soft = np.asarray(
        Image.fromarray(mask)
        .resize((W // 16, H // 16), Image.BOX)
        .resize((W, H), Image.BICUBIC)
    )
    mottle = noise((H, W), 1300, 53, 4)
    col = np.ones((H, W, 3), np.float32) * np.array([0.800, 0.775, 0.705])
    col *= (1 + 0.012 * mottle + 0.006 * tooth)[..., None]
    col *= (1 - 0.020 * smear - 0.35 * soft * (0.3 + smear))[..., None]
    col = mix(col, [0.055, 0.056, 0.062], np.clip(g, 0, 1))
    save("paper_base.webp", col)


def wood():
    """The desk needs its detail maps at half the size of the colour."""
    for name, size, quality in (
        ("wood_diff", 2048, 84),
        ("wood_nor", 1024, 92),
        ("wood_arm", 1024, 84),
    ):
        im = Image.open(WORK / f"{name}.jpg").resize((size, size), Image.LANCZOS)
        im.save(WORK / f"{name}.webp", quality=quality, method=6, use_sharp_yuv=True)


if __name__ == "__main__":
    only = sys.argv[2:] or [
        "fuselage",
        "wings",
        "ruler",
        "brushed",
        "paper_fibre",
        "paper",
        "wood",
    ]
    for name in only:
        globals()[name]()
        print("texture", name)
