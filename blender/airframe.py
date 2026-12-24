"""Shape of the airliner in real metres, as plain numpy, shared by mesh and textures.

x runs from the nose (0) to the tail, y to the left, z up from the fuselage centre line.
"""

import numpy as np

LENGTH = 37.57

_P = np.array(
    [
        # x, top, bottom, half width
        (0.00, -0.55, -0.55, 0.00),
        (0.10, -0.18, -0.92, 0.37),
        (0.30, 0.08, -1.20, 0.66),
        (0.70, 0.36, -1.47, 1.00),
        (1.20, 0.62, -1.66, 1.27),
        (1.70, 0.88, -1.78, 1.47),
        (2.30, 1.32, -1.88, 1.64),
        (2.90, 1.70, -1.95, 1.77),
        (3.60, 1.94, -2.01, 1.87),
        (4.50, 2.05, -2.05, 1.94),
        (6.00, 2.07, -2.07, 1.975),
        (12.0, 2.07, -2.07, 1.975),
        (18.0, 2.07, -2.07, 1.975),
        (23.0, 2.07, -2.05, 1.975),
        (25.5, 2.07, -1.90, 1.95),
        (28.0, 2.06, -1.48, 1.85),
        (30.5, 2.03, -0.86, 1.62),
        (33.0, 1.95, -0.12, 1.22),
        (35.0, 1.83, 0.52, 0.80),
        (36.6, 1.66, 0.98, 0.42),
        (37.57, 1.50, 1.20, 0.17),
    ]
)


def _pchip(x, xp, yp):
    h, d = np.diff(xp), np.diff(yp) / np.diff(xp)
    m = np.zeros_like(yp)
    same = d[:-1] * d[1:] > 0
    w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
    m[1:-1][same] = ((w1 + w2)[same]) / (
        w1[same] / d[:-1][same] + w2[same] / d[1:][same]
    )
    m[0], m[-1] = d[0], d[-1]
    i = np.clip(np.searchsorted(xp, x) - 1, 0, len(h) - 1)
    t = (x - xp[i]) / h[i]
    return (
        (1 + 2 * t) * (1 - t) ** 2 * yp[i]
        + t * (1 - t) ** 2 * h[i] * m[i]
        + t * t * (3 - 2 * t) * yp[i + 1]
        + t * t * (t - 1) * h[i] * m[i + 1]
    )


_S = np.linspace(0, np.sqrt(LENGTH), 3000)  # sqrt spacing keeps the nose tip round


def _smooth(v, sigma=45):
    k = np.exp(-0.5 * (np.arange(-4 * sigma, 4 * sigma + 1) / sigma) ** 2)
    pad = 4 * sigma
    left, right = 2 * v[0] - v[pad:0:-1], 2 * v[-1] - v[-2 : -pad - 2 : -1]
    return np.convolve(np.concatenate([left, v, right]), k / k.sum(), "valid")


_TOP, _BOT, _WID = (_smooth(_pchip(_S, np.sqrt(_P[:, 0]), _P[:, c])) for c in (1, 2, 3))


def fuselage(x):
    """Top, bottom, half width and height of the widest point at station x."""
    s = np.sqrt(np.clip(x, 0, LENGTH))
    top, bot, wid = (np.interp(s, _S, v) for v in (_TOP, _BOT, _WID))
    return top, bot, np.maximum(wid, 0), 0.5 * top + 0.5 * bot


def fuselage_point(x, phi):
    """Point on the skin. phi is measured from the top, positive to the left."""
    top, bot, wid, mid = fuselage(x)
    c = np.cos(phi)
    return wid * np.sin(phi), mid + np.where(c > 0, top - mid, mid - bot) * c


# u of the fuselage texture gives the nose twice the resolution of the cabin.
_X = np.linspace(0, LENGTH, 4000)
_U = _X + 3.0 * (1 - np.exp(-_X / 3.0))
_U /= _U[-1]


def u_of_x(x):
    return np.interp(x, _X, _U)


def x_of_u(u):
    return np.interp(u, _U, _X)


# Lifting surfaces: list of stations (leading edge x, y, z, chord, thickness, twist, cant).
WING_KINK, WING_TIP = 6.4, 16.6


def wing_stations(n=40, tip=16):
    out = []
    for y in np.concatenate(
        [np.linspace(1.0, WING_KINK, 13)[:-1], np.linspace(WING_KINK, WING_TIP, n - 12)]
    ):
        le = 12.2 + (y - 1.975) * np.tan(np.radians(27.3))
        # trailing edge: straight inboard, swept outboard, short blend at the kink
        te = 18.55 + 0.5 * 0.285 * (
            (y - WING_KINK) + np.sqrt((y - WING_KINK) ** 2 + 0.25)
        )
        f = y / WING_TIP
        z = -1.32 + 0.088 * y + 0.55 * f**2
        out.append(
            (
                le,
                y,
                z,
                te - le,
                0.15 - 0.045 * min(1, f * 1.3),
                4.0 - 4.5 * f,
                np.arctan(0.088 + 1.1 * f / WING_TIP),
            )
        )
    le, y, z, chord, thick, twist, cant = out[-1]
    # sharklet: an arc that turns up, then a straight blade
    length, end = 3.3, np.radians(82)
    ds = length / tip
    cant0 = cant
    for i in range(1, tip + 1):
        s = i / tip
        cant = np.interp(s, [0, 0.42, 1], [cant0, end, end]) if i > 1 else cant0
        y, z = y + ds * np.cos(cant), z + ds * np.sin(cant)
        le_s = le + 2.35 * s**1.15
        out.append(
            (le_s, y, z, chord * (1 - s) + 0.62 * s, 0.10 - 0.02 * s, -0.5, cant)
        )
    return _round_tip(out)


def stab_stations(n=16):
    out = []
    for y in np.linspace(0.3, 6.0, n):
        f = (y - 0.9) / 5.32
        out.append(
            (
                31.5 + 3.35 * f,
                y,
                0.92 + 0.105 * (y - 0.9),
                4.0 - 2.6 * f,
                0.10,
                -1.0,
                0.105,
            )
        )
    return _round_tip(out)


def fin_stations(n=22):
    """The fin uses y as height above its root and is turned upright by the mesh script."""
    out = []
    for h in np.linspace(-0.7, 5.75, n):
        f = max(h, 0) / 5.87
        le = 29.7 + 4.75 * f - 2.3 * np.exp(-max(h, 0) / 0.55)
        te = 35.7 + 0.62 * f
        out.append((le, h, 0.0, te - le, 0.10 + 0.0 * f, 0.0, 0.0))
    return _round_tip(out)


def _round_tip(st):
    le, y, z, chord, thick, twist, cant = st[-1]
    r = 0.16
    for a in np.radians([25, 50, 70, 84]):
        d, shrink = r * np.sin(a), np.cos(a)
        cut = 0.10 * chord * (1 - shrink)
        st.append(
            (
                le + cut,
                y + d * np.cos(cant),
                z + d * np.sin(cant),
                chord - 1.4 * cut,
                thick * max(shrink, 0.08),
                twist,
                cant,
            )
        )
    return st


def airfoil(n=22, camber=0.018):
    """Loop from the upper trailing edge to the nose and back below: (chord fraction, height per unit thickness, camber)."""
    t = 0.5 * (1 - np.cos(np.linspace(0, np.pi, n)))
    y = 5 * (
        0.2969 * np.sqrt(t) - 0.1260 * t - 0.3516 * t**2 + 0.2843 * t**3 - 0.0980 * t**4
    )
    c = np.where(
        t < 0.45,
        camber / 0.45**2 * (0.9 * t - t**2),
        camber / 0.55**2 * (0.1 + 0.9 * t - t**2),
    )
    return t, y, c


def path_length(st):
    p = np.array(st)[:, 1:3]
    return np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])


ENGINE = dict(x=10.9, y=5.75, z=-2.12, tilt=0.0)

# Atlas of the wings, tail, engines and fairings: x, y, width, height in pixels of a 2048 x 1024 image.
ATLAS = (2048, 1024)
REGIONS = {
    "wing_top": (0, 0, 1280, 384),
    "wing_bottom": (0, 384, 1280, 384),
    "stab_top": (1280, 0, 768, 192),
    "stab_bottom": (1280, 192, 768, 192),
    "fin": (1280, 384, 768, 384),
    "plain": (0, 768, 512, 256),
    "nacelle": (512, 768, 1536, 256),
}


def atlas_uv(region, u, v):
    """u, v in 0..1 from the top left of a region, with a 4 pixel gutter, to image UV (origin bottom left)."""
    x, y, w, h = REGIONS[region]
    g = 4
    return (x + g + u * (w - 2 * g)) / ATLAS[0], 1 - (y + g + v * (h - 2 * g)) / ATLAS[
        1
    ]
