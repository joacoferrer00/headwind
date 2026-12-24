"""WCAG contrast of the colour tokens against the paper colour.

Tokens are CSS custom properties with a hex value. Their name says how they are
used: ``--ink*`` and ``--text*`` carry text (4.5:1 or more), ``--blue*``,
``--ochre*``, ``--grey*`` and ``--gray*`` draw marks (3:1 or more).
"""

from __future__ import annotations

import re

TEXT_PREFIXES = ("ink", "text")
MARK_PREFIXES = ("blue", "ochre", "grey", "gray")
TEXT_MINIMUM = 4.5
MARK_MINIMUM = 3.0

TOKEN = re.compile(r"--([\w-]+)\s*:\s*#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\s*;")


def tokens(css: str) -> dict[str, str]:
    """Token name (without ``--``) to six hex digits."""
    found: dict[str, str] = {}
    for name, value in TOKEN.findall(css):
        if len(value) == 3:
            value = "".join(digit * 2 for digit in value)
        found[name] = value.lower()
    return found


def luminance(colour: str) -> float:
    channels = [int(colour[start : start + 2], 16) / 255 for start in (0, 2, 4)]
    red, green, blue = (
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def ratio(first: str, second: str) -> float:
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def problems(css: str, background: str = "paper") -> list[str]:
    """Every text or mark token under its minimum against ``--<background>``."""
    found = tokens(css)
    if background not in found:
        return [f"no --{background} token"]
    failures: list[str] = []
    for name, colour in found.items():
        if name.startswith(TEXT_PREFIXES):
            minimum = TEXT_MINIMUM
        elif name.startswith(MARK_PREFIXES):
            minimum = MARK_MINIMUM
        else:
            continue
        value = ratio(colour, found[background])
        if value < minimum:
            failures.append(f"--{name} is {value:.2f}:1, under {minimum}:1")
    return failures
