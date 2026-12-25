"""Render the site of one tier: result JSON and receipts in, static files out.

    headwind site --tier demo

Directories come from ``headwind.config``. ``HEADWIND_SITE_DATA``,
``HEADWIND_SITE_RECEIPTS`` and ``HEADWIND_SITE_OUT`` replace them one by one,
which is how the page is built from the fixtures in ``tests/fixtures``.
The output holds no clock, so the same inputs give the same bytes.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any, Final

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

from headwind import config
from headwind.site import view
from headwind.site.approach.tools import render_static

HERE: Final = Path(__file__).resolve().parent
REPO_URL: Final = "https://github.com/joacoferrer00/headwind"
SITE_URL: Final = "https://joacoferrer00.github.io/headwind/"
RESULTS: Final = (
    "meta",
    "selection",
    "recovery",
    "validation",
    "ground",
    "capture",
    "penalty",
    "sensitivity",
    "hubs",
    "original_question",
    "funnel",
)
# Template variables that are containers or carry no figure. ``meta`` is a result
# file and ``plan`` is analysis/prereg.toml. Every key of ``view`` names its
# result files in ``view.SOURCES``.
STRUCTURAL: Final = frozenset(
    {
        "meta",
        "plan",
        "view",
        "repo",
        "site_url",
        "approach_json",
        "picker_json",
        "anchor",
    }
)
# Addresses of the first version of the site and the section that replaced each.
STUBS: Final = {
    "cross-stress": "question",
    "covid-recovery": "recovery",
    "weather-resilience": "weather",
}


def _directory(variable: str, default: Path) -> Path:
    override = os.environ.get(variable)
    return Path(override).resolve() if override else default


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _script_json(payload: Any) -> Markup:
    """JSON that is safe inside a script element."""
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return Markup(text.replace("<", "\\u003c"))


def standalone_svg(markup: str, css: str) -> str:
    """The first drawing of a chart as a file of its own, with its colours inside.

    The chart rules of ``tokens.css`` are copied into the file and their variables
    replaced by values, because an image outside the page sees no style sheet.
    """
    text = str(markup)  # plain text: the page marks it as safe HTML
    svg = text[: text.index("</svg>") + len("</svg>")]
    tokens = dict(re.findall(r"(--[\w-]+):\s*([^;]+);", css))
    rules = css.split("/* charts:start */")[1].split("/* charts:end */")[0]
    rules = re.sub(r"var\((--[\w-]+)\)", lambda m: tokens[m.group(1)], rules)
    rules = re.sub(r"\s+", " ", rules).strip().replace("<", "")
    end = svg.index(">") + 1
    # The drawing runs to its edges, so the file gets a margin of paper around it.
    box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg[:end])
    assert box
    width, height = float(box[1]) + 32, float(box[2]) + 24
    head = svg[:end].replace(box[0], f'viewBox="-16 -12 {width:g} {height:g}"')
    paper = (
        f'<rect x="-16" y="-12" width="{width:g}" height="{height:g}" '
        f'fill="{tokens["--paper"]}"/>'
    )
    return f"{head}<style>{rules}</style>{paper}{svg[end:]}\n"


def _approach(out: Path, payload: dict[str, Any]) -> None:
    """Copy the 3D page beside the finding page and give it this build's numbers."""
    target = out / "approach"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(
        HERE / "approach",
        target,
        ignore=shutil.ignore_patterns(
            "tools", "README.md", "hero-test.html", "__pycache__"
        ),
    )
    _write(
        target / "data.json", json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    )
    index = target / "index.html"
    page = index.read_text(encoding="utf-8")
    _write(index, render_static.splice(page, render_static.render(payload)))


def run(tier: str) -> int:
    """Build the site of a tier. Returns an exit code."""
    layout = config.paths(tier)
    data_dir = _directory("HEADWIND_SITE_DATA", layout.site_data)
    receipts = _directory("HEADWIND_SITE_RECEIPTS", layout.site_receipts)
    out = _directory("HEADWIND_SITE_OUT", layout.site_out)

    missing = [name for name in RESULTS if not (data_dir / f"{name}.json").exists()]
    if missing:
        print(f"site: missing in {data_dir}: {', '.join(missing)}", file=sys.stderr)
        return 1
    data: dict[str, Any] = {name: _read(data_dir / f"{name}.json") for name in RESULTS}
    for name in ("run", "mutations"):
        path = receipts / f"{name}.json"
        data[name] = _read(path) if path.exists() else None
    plan = tomllib.loads(
        (config.root() / "analysis" / "prereg.toml").read_text(encoding="utf-8")
    )

    page = view.build(data, plan)
    payload = view.approach_data(data, plan)
    environment = Environment(
        loader=FileSystemLoader(HERE / "templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    html = environment.get_template("index.html.j2").render(
        **data,
        plan=plan,
        view=page,
        repo=REPO_URL,
        site_url=SITE_URL,
        approach_json=_script_json(payload),
        picker_json=_script_json(page["picker"]),
    )
    _write(out / "index.html", html)
    for name in ("tokens.css", "page.css", "app.js"):
        _write(out / name, (HERE / "static" / name).read_text(encoding="utf-8"))
    css = (HERE / "static" / "tokens.css").read_text(encoding="utf-8")
    _write(out / "finding.svg", standalone_svg(page["hero"]["svg"], css))
    _write(out / "monthly-levels.csv", page["monthly_csv"])
    stub = environment.get_template("stub.html.j2")
    for folder, anchor in STUBS.items():
        _write(out / folder / "index.html", stub.render(anchor=anchor))
    _approach(out, payload)
    print(f"site: {out}")
    return 0
