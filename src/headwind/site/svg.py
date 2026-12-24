"""Scales, marks and label placement for build-time SVG.

A ``Canvas`` records the box of every text it draws. A text that leaves the
canvas or overlaps an earlier one raises ``LayoutError``, so a chart with
colliding labels fails the build. Widths are estimated on the generous side,
because the reader's system font is unknown at build time.

Colour comes from the classes in ``static/tokens.css``. Nothing here holds a
colour value.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from typing import Final

MIN_FONT: Final = 12.0
MINUS: Final = "\u2212"

_NARROW: Final = set("iljtfrI.,:;'|!()[]/ ")
_WIDE: Final = set("mwMW%@")


class LayoutError(ValueError):
    """A label does not fit where the chart puts it."""


def num(value: float) -> str:
    """A coordinate with one decimal and no trailing zero."""
    text = f"{value:.1f}"
    text = text[:-2] if text.endswith(".0") else text
    return "0" if text == "-0" else text


def text_width(text: str, size: float = MIN_FONT, bold: bool = False) -> float:
    """Estimated width of a text in a system sans face, rounded up."""
    units = 0.0
    for char in text:
        if char in _NARROW:
            units += 0.34
        elif char in _WIDE:
            units += 0.92
        elif char.isupper():
            units += 0.70
        else:
            units += 0.575
    return units * size * (1.06 if bold else 1.0)


def fit(text: str, width: float, size: float = MIN_FONT, bold: bool = False) -> str:
    """The text, shortened with an ellipsis when it is wider than ``width``."""
    if text_width(text, size, bold) <= width:
        return text
    while text and text_width(text + "\u2026", size, bold) > width:
        text = text[:-1]
    return text.rstrip() + "\u2026"


def wrap(
    text: str, width: float, size: float = MIN_FONT, bold: bool = False
) -> list[str]:
    """Break a text into lines no wider than ``width``."""
    lines: list[str] = []
    for word in text.split():
        joined = f"{lines[-1]} {word}" if lines else word
        if lines and text_width(joined, size, bold) <= width:
            lines[-1] = joined
        else:
            lines.append(fit(word, width, size, bold))
    return lines


@dataclass(frozen=True)
class Linear:
    """A linear scale from data to canvas units. The range may run backwards."""

    d0: float
    d1: float
    r0: float
    r1: float

    def __post_init__(self) -> None:
        if self.d1 <= self.d0:
            raise ValueError("a scale needs a domain with a positive length")

    def __call__(self, value: float) -> float:
        share = (value - self.d0) / (self.d1 - self.d0)
        return self.r0 + share * (self.r1 - self.r0)

    def ticks(self, count: int = 5) -> list[float]:
        """Round values inside the domain, at most ``count`` steps apart."""
        step = nice_step((self.d1 - self.d0) / count)
        first = math.ceil(self.d0 / step - 1e-9)
        last = math.floor(self.d1 / step + 1e-9)
        return [round(i * step, 10) for i in range(first, last + 1)]


def nice_step(raw: float) -> float:
    """The smallest of 1, 2, 5 times a power of ten that is ``raw`` or more."""
    power = 10.0 ** math.floor(math.log10(raw))
    for factor in (1, 2, 5, 10):
        if factor * power >= raw - 1e-12:
            return factor * power
    raise AssertionError("unreachable")


def linear(
    values: Sequence[float], r0: float, r1: float, *, include: Sequence[float] = (0.0,)
) -> Linear:
    """A scale that covers the values and ``include``, with a small margin."""
    low, high = min([*values, *include]), max([*values, *include])
    pad = (high - low) * 0.04 or 1.0
    return Linear(
        low if low in include else low - pad,
        high if high in include and high != low else high + pad,
        r0,
        r1,
    )


def month_index(month: str) -> int:
    """Months since year 0 of a ``YYYY-MM`` string."""
    year, number = month.split("-")
    return int(year) * 12 + int(number) - 1


@dataclass(frozen=True)
class Months:
    """A time scale over calendar months."""

    first: str
    last: str
    r0: float
    r1: float

    def __call__(self, month: str) -> float:
        start = month_index(self.first)
        return Linear(start, month_index(self.last), self.r0, self.r1)(
            month_index(month)
        )

    def years(self) -> list[str]:
        """The January of every year inside the scale."""
        return [
            f"{year}-01"
            for year in range(int(self.first[:4]), int(self.last[:4]) + 1)
            if month_index(self.first) <= year * 12 <= month_index(self.last)
        ]


@dataclass(frozen=True)
class Box:
    x0: float
    y0: float
    x1: float
    y1: float

    def overlaps(self, other: Box) -> bool:
        return (
            self.x0 < other.x1 - 0.01
            and other.x0 < self.x1 - 0.01
            and self.y0 < other.y1 - 0.01
            and other.y0 < self.y1 - 0.01
        )


def text_box(
    x: float, y: float, text: str, size: float, anchor: str, bold: bool
) -> Box:
    width = text_width(text, size, bold)
    left = {"start": x, "middle": x - width / 2, "end": x - width}[anchor]
    return Box(left, y - 0.78 * size, left + width, y + 0.22 * size)


class Canvas:
    """One SVG under construction, in user units."""

    def __init__(self, width: float, height: float) -> None:
        self.width = width
        self.height = height
        self.parts: list[str] = []
        self.texts: list[tuple[Box, str]] = []
        self.leaders: list[Box] = []

    def raw(self, markup: str) -> None:
        self.parts.append(markup)

    def open(self, attributes: str) -> None:
        self.raw(f"<g {attributes}>")

    def close(self) -> None:
        self.raw("</g>")

    def fits(self, box: Box) -> bool:
        return (
            box.x0 >= -0.5
            and box.y0 >= -0.5
            and box.x1 <= self.width + 0.5
            and box.y1 <= self.height + 0.5
        )

    def text(
        self,
        x: float,
        y: float,
        text: str,
        *,
        anchor: str = "start",
        size: float = MIN_FONT,
        bold: bool = False,
        soft: bool = False,
    ) -> Box:
        if size < MIN_FONT:
            raise LayoutError(f"{text!r} is set at {size}, under {MIN_FONT}")
        box = text_box(x, y, text, size, anchor, bold)
        if not self.fits(box):
            raise LayoutError(f"{text!r} leaves the canvas: {box}")
        for other, name in self.texts:
            if box.overlaps(other):
                raise LayoutError(f"{text!r} overlaps {name!r}")
        self.texts.append((box, text))
        classes = " ".join(name for name, on in (("b", bold), ("s", soft)) if on)
        self.raw(
            f'<text x="{num(x)}" y="{num(y)}"'
            + (f' class="{classes}"' if classes else "")
            + (f' text-anchor="{anchor}"' if anchor != "start" else "")
            + (f' font-size="{num(size)}"' if size != MIN_FONT else "")
            + f">{escape(text, quote=False)}</text>"
        )
        return box

    def line(self, x0: float, y0: float, x1: float, y1: float, kind: str) -> None:
        self.raw(f'<path class="{kind}" d="M{num(x0)} {num(y0)}L{num(x1)} {num(y1)}"/>')

    def polyline(self, points: Sequence[tuple[float, float] | None], kind: str) -> None:
        """A line that breaks at every ``None``."""
        path = ""
        pen = "M"
        for point in points:
            if point is None:
                pen = "M"
                continue
            path += f"{pen}{num(point[0])} {num(point[1])}"
            pen = "L"
        if path:
            self.raw(f'<path class="{kind}" d="{path}"/>')

    def dot(self, x: float, y: float, *, filled: bool = True, r: float = 5) -> None:
        kind = "f" if filled else "h"
        self.raw(f'<circle class="{kind}" cx="{num(x)}" cy="{num(y)}" r="{num(r)}"/>')

    def diamond(self, x: float, y: float, *, r: float = 6) -> None:
        """The mark of a difference between two dots."""
        corners = ((x, y - r), (x + r, y), (x, y + r), (x - r, y))
        path = "L".join(f"{num(a)} {num(b)}" for a, b in corners)
        self.raw(f'<path class="d" d="M{path}Z"/>')

    def dot_and_whisker(
        self,
        scale: Linear,
        y: float,
        estimate: float,
        lo: float,
        hi: float,
        *,
        filled: bool = True,
        r: float = 5,
    ) -> None:
        """A horizontal interval with its estimate on top."""
        self.line(scale(lo), y, scale(hi), y, "w")
        self.dot(scale(estimate), y, filled=filled, r=r)

    def axis_x(
        self,
        scale: Linear,
        top: float,
        bottom: float,
        *,
        count: int = 5,
        zero: bool = True,
    ) -> None:
        """Hairline grid with tick labels under it and a stronger zero line."""
        for tick in scale.ticks(count):
            kind = "z" if zero and tick == 0 else "g"
            self.line(scale(tick), top, scale(tick), bottom, kind)
        self.tick_labels(scale, bottom + 16, count)

    def tick_labels(
        self, scale: Linear, y: float, count: int, *, flip: bool = False
    ) -> None:
        """Tick labels centred under their ticks, leaving out what has no room.

        ``flip`` prints the value with its sign turned, for a reversed axis.
        """
        last = -math.inf
        for tick in scale.ticks(count):
            label = tick_label(-tick if flip and tick else tick)
            box = text_box(scale(tick), y, label, MIN_FONT, "middle", False)
            if box.x0 > last + 4 and self.fits(box):
                self.text(scale(tick), y, label, anchor="middle", soft=True)
                last = box.x1

    def place_label(
        self,
        x: float,
        y: float,
        text: str,
        obstacles: Sequence[Box],
        *,
        dots: Sequence[Box] = (),
        bold: bool = False,
    ) -> bool:
        """Put a label beside a point, clear of every obstacle and text.

        Tries the corners of the point first, so a label clears the point's own
        horizontal interval, then the sides, then wider rings joined to the point
        by a leader line. A leader keeps clear of every text and of the other
        ``dots``, and later labels keep clear of it. Returns False when no free
        place exists: the point then stays unlabelled and the reader finds it in
        the data table.
        """
        half = 0.28 * MIN_FONT
        for distance in (10.5, 18.0, 30.0, 44.0, 60.0):
            for degrees in (315, 225, 45, 135, 0, 180, 270, 90):
                angle = math.radians(degrees)
                dx, dy = math.cos(angle), math.sin(angle)
                anchor = "start" if dx > 0.1 else "end" if dx < -0.1 else "middle"
                tx, ty = x + dx * distance, y + dy * (distance + half) + half
                box = text_box(tx, ty, text, MIN_FONT, anchor, bold)
                texts = [other for other, _ in self.texts]
                taken = [*obstacles, *texts, *self.leaders]
                if not self.fits(box) or any(box.overlaps(o) for o in taken):
                    continue
                if distance > 12:
                    ends = (7.0, distance - 2)
                    leader = [
                        Box(px - 1, py - 1, px + 1, py + 1)
                        for step in range(13)
                        for reach in (ends[0] + (ends[1] - ends[0]) * step / 12,)
                        for px, py in ((x + dx * reach, y + dy * reach),)
                    ]
                    others = [
                        d for d in dots if not (d.x0 < x < d.x1 and d.y0 < y < d.y1)
                    ]
                    if any(b.overlaps(o) for b in leader for o in [*texts, *others]):
                        continue
                    self.leaders += leader
                    self.line(
                        x + dx * ends[0],
                        y + dy * ends[0],
                        x + dx * ends[1],
                        y + dy * ends[1],
                        "l",
                    )
                self.text(tx, ty, text, anchor=anchor, bold=bold)
                return True
        return False

    def render(self, name: str, title: str, desc: str, kind: str) -> str:
        """The finished element. ``kind`` is the CSS class that shows or hides it."""
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" class="chart {kind}" '
            f'viewBox="0 0 {num(self.width)} {num(self.height)}" '
            f'font-size="{num(MIN_FONT)}" role="img" '
            f'aria-labelledby="{name}-t {name}-d">'
            f'<title id="{name}-t">{escape(title, quote=False)}</title>'
            f'<desc id="{name}-d">{escape(desc, quote=False)}</desc>'
            + "".join(self.parts)
            + "</svg>"
        )


def tick_label(value: float) -> str:
    return f"{MINUS if value < 0 else ''}{abs(value):g}"
