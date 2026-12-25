"""Write the text version of the approach page into index.html from data.json.

The 3D scene reads data.json in the browser. Readers without JavaScript or WebGL
get the same figures as plain HTML, and those figures must come from the same file,
so the block between the two `approach:static` markers in index.html is generated
here and never typed by hand.

Usage:
    python tools/render_static.py            rewrite the block in index.html
    python tools/render_static.py --check    exit 1 if the block is out of date

Standard library only. The main site build can import `render` and `splice`.
"""

from __future__ import annotations

import json
import sys
from html import escape
from pathlib import Path
from typing import Any

START = "<!-- approach:static:start (generated from data.json by tools/render_static.py, do not edit by hand) -->"
END = "<!-- approach:static:end -->"
NOTICE = "Illustrative numbers. The measured results are on the main page."
MINUS = "\u2212"

Reading = dict[str, Any]


def minutes(value: float, signed: bool = False) -> str:
    if abs(value) < 0.05:  # prints as 0.0: no sign, no direction
        return "0.0"
    sign = MINUS if value < 0 else ("+" if signed else "")
    return f"{sign}{abs(value):.1f}"


def zero_line(reading: Reading) -> str:
    """Plain words for an interval that touches zero."""
    if reading["ci_lo"] <= 0 <= reading["ci_hi"]:
        return " The interval includes zero."
    return ""


def cell(reading: Reading | None, level: int) -> str:
    if reading is None or reading.get("estimate") is None:
        return "<td>too few flights</td>"
    return (
        f"<td><b>{minutes(reading['estimate'], signed=True)} min</b> "
        f"<small>{level}% interval {minutes(reading['ci_lo'])} to "
        f"{minutes(reading['ci_hi'])}, {reading['n_flights']:,} flights."
        f"{zero_line(reading)}</small></td>"
    )


def render(data: dict[str, Any]) -> str:
    """Return the HTML of the text version for one data.json payload."""
    level = int(data["interval_level"])
    url = escape(data.get("finding_url") or "../", quote=True)
    bands = data["bands"]
    lines = [f"<h1>{escape(data['headline'])}</h1>"]
    if data["data_kind"] != "full":
        text = escape(NOTICE).replace("main page", f'<a href="{url}">main page</a>')
        lines.append(f'<p class="notice">{text}</p>')
    lines.append(f'<p class="question">{escape(data["question"], quote=False)}</p>')
    scope = data["scope"]
    lines.append(
        f"<p>Airports: {escape(scope['airports'], quote=False)}. "
        f"Period: {escape(scope['period'])}.</p>"
    )
    lines.append(
        "<p>Each figure is how many more minutes flights spent in the air when they "
        "landed in that weather than the same route in clear weather that month.</p>"
    )
    lines.append("<table>")
    lines.append(
        "<thead><tr><td></td>"
        f'<th scope="col">{escape(bands["busy"]["label"])}</th>'
        f'<th scope="col">{escape(bands["quiet"]["label"])}</th></tr></thead>'
    )
    lines.append("<tbody>")
    for entry in [*data["classes"], data["pooled"]]:
        tone = "descriptive" if entry.get("role") == "descriptive" else "air"
        lines.append(
            f'<tr class="tone--{tone}"><th scope="row">{escape(entry["label"])}</th>'
            f"{cell(entry.get('busy'), level)}{cell(entry.get('quiet'), level)}</tr>"
        )
    lines.append("</tbody>")
    lines.append("</table>")
    difference = data["pooled"].get("difference")
    if difference:
        lines.append(
            f"<p>{escape(data['pooled']['label'])}, "
            f"{escape(bands['busy']['label'].lower())} minus "
            f"{escape(bands['quiet']['label'].lower())}: "
            f"{minutes(difference['estimate'])} min ({level}% interval "
            f"{minutes(difference['ci_lo'])} to {minutes(difference['ci_hi'])})."
            f"{zero_line(difference)}</p>"
        )
    lines.append("<ul>")
    for band in ("busy", "quiet"):
        lines.append(
            f"<li>{escape(bands[band]['label'])}, {escape(bands[band]['definition'])}.</li>"
        )
    for entry in [*data["classes"], data["pooled"]]:
        if entry.get("note"):
            lines.append(f"<li>{escape(entry['label'])}. {escape(entry['note'])}</li>")
    if bands["quiet"].get("limit"):
        lines.append(f"<li>Limit: {escape(bands['quiet']['limit'])}</li>")
    for limit in data.get("limits", []):
        lines.append(f"<li>Limit: {escape(limit)}</li>")
    lines.append("</ul>")
    lines.append(f'<p><a class="button" href="{url}">See the evidence</a></p>')
    return "\n".join(lines)


def splice(page: str, block: str) -> str:
    """Return `page` with the generated block replaced by `block`."""
    head, rest = page.split(START)
    _, tail = rest.split(END)
    return f"{head}{START}\n{block}\n{END}{tail}"


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent
    index = root / "index.html"
    data = json.loads((root / "data.json").read_text(encoding="utf-8"))
    current = index.read_text(encoding="utf-8")
    wanted = splice(current, render(data))
    if "--check" in argv:
        if current != wanted:
            print("index.html: text version is out of date, run tools/render_static.py")
            return 1
        print("index.html: text version matches data.json")
        return 0
    index.write_text(wanted, encoding="utf-8", newline="\n")
    print("index.html: text version written from data.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
