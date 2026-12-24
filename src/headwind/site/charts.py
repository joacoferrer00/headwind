"""The six charts of the page, plus the compact one in the opening block.

Every chart comes in a wide and a narrow drawing, and CSS shows one of them, so
labels stay readable on a phone. Chart 3 is a grid of small panels and needs one
drawing only. Colour and fill keep one meaning throughout: blue for minutes in
the air, ochre for minutes on the ground, grey for descriptive rows, filled for
busy months, hollow for quiet months.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from typing import Any, Final

from headwind.site.svg import (
    MINUS,
    Box,
    Canvas,
    LayoutError,
    Linear,
    Months,
    fit,
    linear,
    text_width,
    wrap,
)

WIDE: Final = 740.0
NARROW: Final = 342.0
HERO_WIDE: Final = (600.0, 450.0)
HERO_NARROW: Final = (342.0, 342.0)
PANEL: Final = (160.0, 134.0)

TOO_FEW: Final = "too few flights"
AIR_AXIS: Final = "extra minutes in the air, against clear weather"

Row = dict[str, Any]


def minutes(value: float | None, signed: bool = True) -> str:
    if value is None:
        return "n/a"
    text = f"{abs(value):.1f}"
    if text == "0.0":
        return text
    return (MINUS if value < 0 else "+" if signed else "") + text


def interval(row: Row, prefix: str = "") -> str:
    lo, hi = row[f"{prefix}ci_lo"], row[f"{prefix}ci_hi"]
    if lo is None or hi is None:
        return "n/a"
    return f"{minutes(lo, False)} to {minutes(hi, False)}"


def percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def count(value: int | None) -> str:
    return "n/a" if value is None else f"{value:,}"


def known(row: Row | None) -> bool:
    return row is not None and row.get("estimate") is not None


def _too_few(c: Canvas, x: Linear, y: float, right: float) -> None:
    """Say why a row has no mark, on the side of the zero line that has room."""
    if x(0) + 8 + text_width(TOO_FEW) <= right:
        c.text(x(0) + 8, y, TOO_FEW, soft=True)
    else:
        c.text(x(0) - 8, y, TOO_FEW, anchor="end", soft=True)


@dataclass(frozen=True)
class GapRow:
    """One kind of weather (or the pooled estimate) across the load bands."""

    label: str
    pooled: bool
    descriptive: bool
    busy: Row | None
    quiet: Row | None
    mid: Row | None

    def bands(self) -> list[tuple[str, Row | None, bool]]:
        return [("busy", self.busy, True), ("quiet", self.quiet, False)]

    def levels(self) -> list[tuple[str, Row | None, float]]:
        """The three traffic levels with the size of their mark."""
        size = 6.5 if self.pooled else 5.0
        return [
            ("busy", self.busy, size),
            ("between", self.mid, 3.0),
            ("quiet", self.quiet, size),
        ]


def _gap_scale(rows: Sequence[GapRow], r0: float, r1: float) -> Linear:
    values = [
        float(reading[key])
        for row in rows
        for reading in (row.busy, row.quiet, row.mid)
        if reading is not None and known(reading)
        for key in ("ci_lo", "ci_hi")
    ]
    return linear(values, r0, r1)


def _both(wide: Canvas, narrow: Canvas, name: str, title: str, desc: str) -> str:
    return wide.render(f"{name}-w", title, desc, "wide") + narrow.render(
        f"{name}-n", title, desc, "narrow"
    )


# --- opening block -----------------------------------------------------------


def hero(
    rows: Sequence[GapRow], title: str, desc: str, difference: str | None = None
) -> str:
    """Compact form of chart 1: value labels in place of counts.

    ``difference`` is busy minus quiet of the pooled row, printed beside its name.
    """
    drawings = []
    for (width, height), narrow in ((HERO_WIDE, False), (HERO_NARROW, True)):
        c = Canvas(width, height)
        size = 12.0 if narrow else 15.0
        left = 40.0 if narrow else 192.0
        top, bottom = 8.0 if narrow else 14.0, height - (36.0 if narrow else 44.0)
        value_room = 44.0 if narrow else 66.0
        x = _gap_scale(rows, left + 6, width - value_room)
        pitch = (bottom - top) / max(len(rows), 1)
        ticks = 4 if narrow else 6
        if narrow:
            c.tick_labels(x, bottom + 16, ticks)
        else:
            c.axis_x(x, top, bottom, count=ticks)
        c.text(width, height - 3, AIR_AXIS, anchor="end", soft=True, size=min(size, 13))
        for i, row in enumerate(rows):
            y = top + i * pitch
            c.open(f'class="{"grey" if row.descriptive else "air"}"')
            if narrow:
                # The grid is drawn per row so that it never crosses the row's name.
                for tick in x.ticks(ticks):
                    kind = "z" if tick == 0 else "g"
                    c.line(x(tick), y + 16, x(tick), y + 49, kind)
                c.text(0, y + 11, row.label, bold=True)
                if row.pooled and difference:
                    c.text(width, y + 11, f"difference {difference}", anchor="end")
                centres = (y + 24, y + 41)
            else:
                lines = wrap(row.label, left - 62, 16, True)
                for k, line in enumerate(lines[:2]):
                    c.text(0, y + 31 + k * 19, line, size=16, bold=True)
                if row.pooled and difference:
                    below = y + 31 + min(len(lines), 2) * 19
                    c.text(0, below, f"difference {difference}", size=14)
                centres = (y + 26, y + 54)
            for (band, reading, filled), centre in zip(
                row.bands(), centres, strict=True
            ):
                c.text(
                    left - 8,
                    centre + 4,
                    band,
                    anchor="end",
                    soft=True,
                    size=12 if narrow else 14,
                )
                if reading is None or not known(reading):
                    _too_few(c, x, centre + 4, width)
                    continue
                estimate = float(reading["estimate"])
                radius = (5 if narrow else 8) + (1 if row.pooled else 0)
                c.dot_and_whisker(
                    x,
                    centre,
                    estimate,
                    reading["ci_lo"],
                    reading["ci_hi"],
                    filled=filled,
                    r=radius,
                )
                c.text(
                    width,
                    centre + size * 0.33,
                    minutes(estimate),
                    anchor="end",
                    size=size + (3 if row.pooled else 0),
                    bold=filled,
                )
            c.close()
        drawings.append(c)
    return _both(drawings[0], drawings[1], "hero", title, desc)


# --- chart 1 -----------------------------------------------------------------


def gap_chart(rows: Sequence[GapRow], title: str, desc: str) -> str:
    """Gap by kind of weather at the three traffic levels, with flights and weeks."""
    head, pitch = 34.0, 74.0
    height = head + pitch * len(rows) + 42
    wide = Canvas(WIDE, height)
    x = _gap_scale(rows, 206, 520)
    foot = head + pitch * len(rows)
    zero_x = min(max(x(0), 206 + 40), 520 - 40)
    wide.text(zero_x, 14, "clear weather", anchor="middle", soft=True)
    for right, label in ((574, "minutes"), (660, "flights"), (WIDE, "weeks")):
        wide.text(right, 14, label, anchor="end", soft=True)
    wide.axis_x(x, head - 12, foot, count=8)
    wide.text((206 + 520) / 2, foot + 36, AIR_AXIS, anchor="middle", soft=True)
    for i, row in enumerate(rows):
        y = head + i * pitch
        if i:
            wide.line(0, y - 7, WIDE, y - 7, "g")
        wide.open(f'class="{"grey" if row.descriptive else "air"}"')
        for k, line in enumerate(wrap(row.label, 140, 15, True)[:2]):
            wide.text(0, y + 17 + k * 18, line, size=15, bold=True)
        for k, (band, reading, size) in enumerate(row.levels()):
            centre = y + 12 + 19 * k
            wide.text(196, centre + 4, band, anchor="end", soft=True)
            if reading is None or not known(reading):
                _too_few(wide, x, centre + 4, 610)
            else:
                _gap_mark(wide, x, centre, reading, band, size)
                value = minutes(reading["estimate"])
                wide.text(574, centre + 4, value, anchor="end", bold=band == "busy")
            if reading is None:
                continue
            wide.text(660, centre + 4, count(reading["n_treated"]), anchor="end")
            wide.text(WIDE, centre + 4, count(reading["treated_weeks"]), anchor="end")
        wide.close()

    head, pitch = 34.0, 106.0
    foot = head + pitch * len(rows)
    narrow = Canvas(NARROW, foot + 44)
    x = _gap_scale(rows, 60, 296)
    zero_x = min(max(x(0), 60 + 40), 296 - 54)
    narrow.text(zero_x, 14, "clear weather", anchor="middle", soft=True)
    narrow.text(NARROW, 14, "minutes", anchor="end", soft=True)
    for i, row in enumerate(rows):
        y = head + i * pitch
        # The grid is drawn per row so that it never runs behind the row's text.
        for tick in x.ticks(5):
            narrow.line(x(tick), y + 18, x(tick), y + 78, "z" if tick == 0 else "g")
        narrow.open(f'class="{"grey" if row.descriptive else "air"}"')
        narrow.text(0, y + 10, fit(row.label, NARROW, 14, True), size=14, bold=True)
        counted = [reading for _, reading, _ in row.levels() if reading is not None]
        for k, (band, reading, size) in enumerate(row.levels()):
            centre = y + 28 + 20 * k
            narrow.text(0, centre + 4, band, soft=True)
            if reading is None or not known(reading):
                _too_few(narrow, x, centre + 4, NARROW)
                continue
            _gap_mark(narrow, x, centre, reading, band, size)
            value = minutes(reading["estimate"])
            narrow.text(NARROW, centre + 4, value, anchor="end", bold=band == "busy")
        if counted:
            flights = " / ".join(count(r["n_treated"]) for r in counted)
            weeks = " / ".join(count(r["treated_weeks"]) for r in counted)
            line = f"flights {flights}; weeks {weeks}"
            narrow.text(0, y + 91, fit(line, NARROW), soft=True)
        narrow.close()
    narrow.tick_labels(x, foot + 14, 5)
    narrow.text(NARROW / 2, foot + 34, AIR_AXIS, anchor="middle", soft=True)
    return _both(wide, narrow, "c1", title, desc)


def _gap_mark(
    c: Canvas, x: Linear, y: float, reading: Row, band: str, size: float
) -> None:
    c.dot_and_whisker(
        x,
        y,
        reading["estimate"],
        reading["ci_lo"],
        reading["ci_hi"],
        filled=band != "quiet",
        r=size,
    )


# --- chart 2 -----------------------------------------------------------------


@dataclass(frozen=True)
class LedgerRow:
    """One airport: extra minutes in the air and on the ground on adverse days."""

    icao: str | None
    label: str
    air: Row | None
    ground: Row | None


def ledger(rows: Sequence[LedgerRow], title: str, desc: str) -> str:
    def scale(side: str, r0: float, r1: float) -> Linear:
        values = [
            float(reading[key])
            for row in rows
            if (reading := getattr(row, side)) is not None and known(reading)
            for key in ("ci_lo", "ci_hi")
        ]
        return linear(values, r0, r1)

    head, pitch = 32.0, 26.0
    foot = head + pitch * len(rows)
    wide = Canvas(WIDE, foot + 24)
    columns = (
        ("air", scale("air", 160, 396), 444.0),
        ("ground", scale("ground", 470, 692), WIDE),
    )
    wide.text(160, 14, "minutes in the air", bold=True)
    wide.text(470, 14, "minutes on the ground", bold=True)
    for _, x, _ in columns:
        wide.axis_x(x, head - 6, foot, count=5)
    for i, row in enumerate(rows):
        y = head + i * pitch + pitch / 2
        _open_hub(wide, row.icao, 0, y - pitch / 2, WIDE, pitch)
        label = fit(row.label, 150, 13, row.icao is None)
        wide.text(0, y + 4, label, size=13, bold=row.icao is None)
        for side, x, right in columns:
            _ledger_mark(wide, row, side, x, y, right)
        wide.close()

    head, pitch = 30.0, 44.0
    foot = head + pitch * len(rows)
    narrow = Canvas(NARROW, foot + 24)
    columns = (
        ("air", scale("air", 4, 120), 160.0),
        ("ground", scale("ground", 186, 298), NARROW),
    )
    narrow.text(0, 14, "minutes in the air", bold=True)
    narrow.text(182, 14, "minutes on the ground", bold=True)
    for i, row in enumerate(rows):
        y = head + i * pitch
        _open_hub(narrow, row.icao, 0, y, NARROW, pitch)
        label = fit(row.label, NARROW, 13, True)
        narrow.text(0, y + 13, label, size=13, bold=row.icao is None)
        for side, x, right in columns:
            for tick in x.ticks(3):
                kind = "z" if tick == 0 else "g"
                narrow.line(x(tick), y + 18, x(tick), y + pitch - 2, kind)
            _ledger_mark(narrow, row, side, x, y + 30, right)
        narrow.close()
    for _, x, _ in columns:
        narrow.tick_labels(x, foot + 14, 3)
    return _both(wide, narrow, "c2", title, desc)


def _open_hub(
    c: Canvas, icao: str | None, x: float, y: float, width: float, height: float
) -> None:
    hub = f'data-hub="{escape(icao)}"' if icao else 'class="all"'
    c.open(hub)
    c.raw(
        f'<rect class="hit" x="{x:g}" y="{y:g}" width="{width:g}" height="{height:g}"/>'
    )


def _ledger_mark(
    c: Canvas, row: LedgerRow, side: str, x: Linear, y: float, right: float
) -> None:
    reading: Row | None = getattr(row, side)
    if reading is None or not known(reading):
        c.text(right, y + 4, TOO_FEW, anchor="end", soft=True)
        return
    c.open(f'class="{side}"')
    c.dot_and_whisker(
        x, y, reading["estimate"], reading["ci_lo"], reading["ci_hi"], r=4.5
    )
    c.close()
    c.text(right, y + 4, minutes(reading["estimate"]), anchor="end")


# --- chart 6, printed after chart 2 -------------------------------------------


@dataclass(frozen=True)
class SpreadRow:
    """One airport: its own gap by hour of weather and the shrunk value."""

    icao: str
    label: str
    gap: Row
    shrunk: float | None


def spread_chart(rows: Sequence[SpreadRow], title: str, desc: str) -> str:
    """Gap per airport with its interval, and the shrunk value as a tick."""
    values = [
        float(value)
        for row in rows
        for value in (row.gap["ci_lo"], row.gap["ci_hi"], row.shrunk)
        if value is not None
    ]
    drawings = []
    for narrow in (False, True):
        width = NARROW if narrow else WIDE
        head, pitch = (30.0, 42.0) if narrow else (32.0, 24.0)
        x = linear(values, 4, 248) if narrow else linear(values, 160, 610)
        columns = (298.0, width) if narrow else (676.0, width)
        foot = head + pitch * len(rows)
        c = Canvas(width, foot + 24)
        for right, name in zip(columns, ("measured", "shrunk"), strict=True):
            c.text(right, 14, name, anchor="end", soft=True)
        if not narrow:
            c.axis_x(x, head - 6, foot, count=8)
        for i, row in enumerate(rows):
            y = head + i * pitch
            _open_hub(c, row.icao, 0, y, width, pitch)
            centre = y + (29 if narrow else pitch / 2)
            if narrow:
                c.text(0, y + 13, fit(row.label, width, 13), size=13)
                for tick in x.ticks(5):
                    kind = "z" if tick == 0 else "g"
                    c.line(x(tick), y + 18, x(tick), y + pitch - 2, kind)
            else:
                c.text(0, centre + 4, fit(row.label, 150, 13), size=13)
            c.open('class="air"')
            if known(row.gap):
                gap = row.gap
                ends = (gap["estimate"], gap["ci_lo"], gap["ci_hi"])
                c.dot_and_whisker(x, centre, *ends, r=4.5)
            if row.shrunk is not None:
                at = x(row.shrunk)
                c.line(at, centre - 7, at, centre + 7, "m")
            c.close()
            if known(row.gap):
                value = minutes(row.gap["estimate"])
                c.text(columns[0], centre + 4, value, anchor="end")
            else:
                # Two columns wide: neither value exists without an estimate.
                c.text(width, centre + 4, TOO_FEW, anchor="end", soft=True)
            if known(row.gap) and row.shrunk is not None:
                c.text(columns[1], centre + 4, minutes(row.shrunk), anchor="end")
            c.close()
        if narrow:
            c.tick_labels(x, foot + 14, 5)
        drawings.append(c)
    return _both(drawings[0], drawings[1], "c6", title, desc)


# --- chart 3 -----------------------------------------------------------------


@dataclass(frozen=True)
class RecoveryPanel:
    icao: str
    city: str
    iata: str
    months: list[str]
    official: list[float | None]
    raw: list[float | None]
    level_2022: float | None
    trough_month: str | None
    trough: float | None


def recovery_top(panels: Sequence[RecoveryPanel]) -> float:
    """Top of the shared ratio axis: the official level sets it.

    A raw count above it is cut at the top and marked there, so that a few months
    of odd coverage do not flatten the official line in every panel.
    """
    values = [v for p in panels for v in p.official if v is not None]
    return max([1.0, *values]) * 1.05


def recovery_panel(panel: RecoveryPanel, top: float, name: str, desc: str) -> str:
    width, height = PANEL
    c = Canvas(width, height)
    level = percent(panel.level_2022)
    c.text(width, 12, level, anchor="end", size=13, bold=True)
    room = width - 40 - 30
    c.text(0, 12, f"{fit(panel.city, room)} {panel.iata}")
    x = Months(panel.months[0], panel.months[-1], 2, width - 2)
    y = Linear(0, top, 100, 22)
    c.line(0, y(0), width, y(0), "g")
    c.line(0, y(1), width, y(1), "z")
    for values, kind in ((panel.raw, "ghost"), (panel.official, "ink")):
        points = [
            None if value is None else (x(month), y(min(value, top)))
            for month, value in zip(panel.months, values, strict=True)
        ]
        c.polyline(points, kind)
    for start, end in _runs([v is not None and v > top for v in panel.raw]):
        at = (x(panel.months[start]) + x(panel.months[end])) / 2
        c.polyline([(at - 3.5, 21), (at, 16.5), (at + 3.5, 21)], "ghost")
    if panel.trough_month is not None and panel.trough is not None:
        at = x(panel.trough_month)
        c.dot(at, y(panel.trough), r=2.5)
        # The low sits on its own line under the zero rule, so no curve crosses it.
        low = percent(panel.trough)
        c.text(min(max(at, 14), width - 14), 113, low, anchor="middle")
    for january in x.years():
        c.text(x(january), 130, january[:4], soft=True)
    title = f"{panel.city} {panel.iata}"
    return c.render(name, title, desc, "panel")


def _runs(flags: Sequence[bool]) -> list[tuple[int, int]]:
    """First and last position of every unbroken run of true flags."""
    runs: list[tuple[int, int]] = []
    for i, flag in enumerate(flags):
        if flag and i and flags[i - 1]:
            runs[-1] = (runs[-1][0], i)
        elif flag:
            runs.append((i, i))
    return runs


# --- chart 4 -----------------------------------------------------------------


@dataclass(frozen=True)
class QuestionPoint:
    icao: str
    label: str
    iata: str
    x: float
    x_lo: float
    x_hi: float
    y: float


def _fitted(points: Sequence[QuestionPoint]) -> list[tuple[float, float]]:
    """Both ends of the least-squares line through the points."""
    mean_x = sum(p.x for p in points) / len(points)
    mean_y = sum(p.y for p in points) / len(points)
    slope = sum((p.x - mean_x) * (p.y - mean_y) for p in points) / sum(
        (p.x - mean_x) ** 2 for p in points
    )
    ends = (min(p.x for p in points), max(p.x for p in points))
    return [(at, mean_y + slope * (at - mean_x)) for at in ends]


def question_chart(
    points: Sequence[QuestionPoint],
    title: str,
    desc: str,
    *,
    window: str = "",
    fitted: bool = False,
) -> str:
    """Gap against recovery. ``window`` names the months the gap is measured on."""
    drawings = []
    for width, height, narrow in ((WIDE, 560.0, False), (NARROW, 440.0, True)):
        c = Canvas(width, height)
        left, foot = 42.0, height - 50
        spread = [v for p in points for v in (p.x_lo, p.x_hi)] or [-1.0, 1.0]
        x = linear(spread, left + 8, width - 12, include=(0.0,))
        levels = [p.y for p in points]
        y = linear(levels, foot, 34, include=(1.0,))
        for tick in y.ticks(5):
            c.line(left, y(tick), width, y(tick), "z" if tick == 1 else "g")
            c.text(left - 6, y(tick) + 4, percent(tick), anchor="end", soft=True)
        # X is the gap with its sign flipped, so the axis prints the gap itself
        # and runs from large gaps to small ones.
        c.tick_labels(x, foot + 16, 8, flip=True)
        c.text(0, 14, "official flights in 2022, share of baseline", soft=True)
        c.text(width, height - 6, "smaller gap \u2192", anchor="end")
        where = window if narrow else f"in bad weather, {window} only"
        c.text(left, height - 6, f"extra minutes {where}")
        if fitted:
            c.polyline([(x(a), y(b)) for a, b in _fitted(points)], "ref")
        dots = [Box(x(p.x) - 7, y(p.y) - 7, x(p.x) + 7, y(p.y) + 7) for p in points]
        whiskers = [Box(x(p.x_lo), y(p.y) - 2, x(p.x_hi), y(p.y) + 2) for p in points]
        ordered = sorted(points, key=lambda p: (-p.y, p.icao))
        for p in ordered:
            c.open(f'data-hub="{escape(p.icao)}" class="air"')
            c.dot_and_whisker(x, y(p.y), p.x, p.x_lo, p.x_hi, r=5)
            c.close()
        # Labels come last, clear of every interval if there is room, else clear of
        # its own and at some distance from the other dots, else only clear of them.
        for p in ordered:
            c.open(f'data-hub="{escape(p.icao)}"')
            name = p.iata if narrow else p.label
            at = (x(p.x), y(p.y))
            wider = [
                Box(d.x0 - 18, d.y0, d.x1 + 18, d.y1)
                for q, d in zip(points, dots, strict=True)
                if q is not p
            ]
            own = whiskers[points.index(p)]
            for obstacles in (
                [*dots, *whiskers],
                [*dots, *wider, own],
                [*dots, *wider],
                dots,
            ):
                if c.place_label(*at, name, obstacles, dots=dots):
                    break
            c.close()
        drawings.append(c)
    return _both(drawings[0], drawings[1], "c4", title, desc)


# --- chart 5 -----------------------------------------------------------------


@dataclass(frozen=True)
class ForestRow:
    label: str
    decides: bool
    estimate: float | None
    lo: float | None
    hi: float | None
    is_range: bool = False
    fails: bool = False


@dataclass(frozen=True)
class ForestGroup:
    title: str
    rows: list[ForestRow]
    threshold: float | None = None
    both_sides: bool = False

    def rules(self) -> list[float]:
        """The dashed rules: a floor for a test, or both ends of a check's bound."""
        if self.threshold is None:
            return []
        return [self.threshold, *([-self.threshold] if self.both_sides else [])]


def forest(groups: Sequence[ForestGroup], title: str, desc: str) -> str:
    values = [
        value
        for group in groups
        for row in group.rows
        if row.lo is not None and row.hi is not None
        for value in (row.lo, row.hi)
    ]
    # The threshold belongs to the scale: it lies outside the data when every
    # estimate is below zero.
    values += [rule for group in groups for rule in group.rules()]
    return _both(
        _forest(groups, values, WIDE, 268.0, 590.0, False),
        _forest(groups, values, NARROW, 4.0, 210.0, True),
        "c5",
        title,
        desc,
    )


def _forest(
    groups: Sequence[ForestGroup],
    values: list[float],
    width: float,
    r0: float,
    r1: float,
    narrow: bool,
) -> Canvas:
    label_width = width if narrow else r0 - 16
    x = linear(values, r0, r1)
    layout = []
    y = 0.0
    for group in groups:
        heading = wrap(group.title, width, 14, True)
        rows = []
        cursor = y + 20 * len(heading) + 8
        for row in group.rows:
            lines = wrap(row.label, label_width)
            if len(lines) > 3:
                raise LayoutError(f"{row.label!r} needs more than three lines")
            text_height = 15 * len(lines)
            height = text_height + (28 if narrow else 11)
            rows.append((row, lines, cursor, height))
            cursor += height
        layout.append((group, heading, y, rows, cursor))
        y = cursor + (38 if rows else 6)
    c = Canvas(width, y)
    for group, heading, top, rows, foot in layout:
        for k, line in enumerate(heading):
            c.text(0, top + 14 + 20 * k, line, size=14, bold=True)
        if not rows:
            continue
        start = rows[0][2]
        if not narrow:
            c.axis_x(x, start - 2, foot, count=8)
            for at in map(x, group.rules()):
                c.line(at, start - 2, at, foot, "ref")
        for row, lines, row_top, height in rows:
            centre = row_top + (15 * len(lines) + 12 if narrow else height / 2)
            first = row_top + 13 if narrow else centre + 4 - 7.5 * (len(lines) - 1)
            for k, line in enumerate(lines):
                c.text(0, first + 15 * k, line, bold=row.decides)
            if narrow:
                for tick in x.ticks(4):
                    kind = "z" if tick == 0 else "g"
                    c.line(x(tick), centre - 8, x(tick), centre + 8, kind)
                for at in map(x, group.rules()):
                    c.line(at, centre - 8, at, centre + 8, "ref")
            c.open(f'class="{"air" if row.decides else "grey"}"')
            if row.lo is None or row.hi is None or row.estimate is None:
                c.text(width, centre + 4, "not estimable", anchor="end", soft=True)
            elif row.is_range:
                c.line(x(row.lo), centre, x(row.hi), centre, "t")
                span = f"{minutes(row.lo, False)} to {minutes(row.hi, False)}"
                c.text(width, centre + 4, f"range {span}", anchor="end")
            else:
                c.dot_and_whisker(x, centre, row.estimate, row.lo, row.hi, r=4.5)
                span = f"{minutes(row.lo, False)} to {minutes(row.hi, False)}"
                label = f"{minutes(row.estimate)} ({span})"
                if row.fails:
                    label = f"fails: {label}"
                c.text(width, centre + 4, label, anchor="end", bold=row.fails)
            c.close()
        if narrow:
            c.axis_x(x, foot - 2, foot - 2, count=4)
    return c
