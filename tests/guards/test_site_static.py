"""Static checks of the built site.

``HEADWIND_SITE_DIR`` points the checks at an existing output. Without it the
page is built from the invented results in ``tests/fixtures``.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

from headwind.site import build, view

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
TEMPLATES = ROOT / "src/headwind/site/templates"
PAGE_BUDGET = 300_000
SCRIPT_BUDGET = 15_000
# Width of the text column on a 390 px phone, and of one of two panels in it.
COLUMN_390 = 350
PANEL_390 = (COLUMN_390 - 12) / 2
# The wide drawings appear at 780 px. Beside the headline the slot is 602 px.
COLUMN_780 = 740
HERO_SLOT = 602

VOID = {"meta", "link", "br", "hr", "img", "input", "path", "circle", "rect", "line"}


class Node:
    def __init__(self, tag: str, attrs: dict[str, str], parent: Node | None) -> None:
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children: list[Node] = []
        self.content: list[Node | str] = []

    def walk(self) -> Iterator[Node]:
        yield self
        for child in self.children:
            yield from child.walk()

    def all(self, tag: str) -> list[Node]:
        return [node for node in self.walk() if node.tag == tag]

    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()

    def text(self) -> str:
        return " ".join(p if isinstance(p, str) else p.text() for p in self.content)

    def ancestors(self) -> Iterator[Node]:
        node = self.parent
        while node is not None:
            yield node
            node = node.parent


class Tree(HTMLParser):
    """A small tree builder that also reports unbalanced markup."""

    def __init__(self, markup: str) -> None:
        super().__init__()
        self.root = Node("root", {}, None)
        self.at = self.root
        self.feed(markup)
        assert self.at is self.root, f"<{self.at.tag}> is never closed"

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {key: value or "" for key, value in attrs}, self.at)
        self.at.children.append(node)
        self.at.content.append(node)
        if tag not in VOID:
            self.at = node

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {key: value or "" for key, value in attrs}, self.at)
        self.at.children.append(node)
        self.at.content.append(node)

    def handle_endtag(self, tag: str) -> None:
        assert self.at.tag == tag, f"</{tag}> closes <{self.at.tag}>"
        assert self.at.parent is not None
        self.at = self.at.parent

    def handle_data(self, data: str) -> None:
        self.at.content.append(data)


def build_into(out: Path, data: Path, receipts: Path) -> int:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HEADWIND_SITE_DATA", str(data))
        patch.setenv("HEADWIND_SITE_RECEIPTS", str(receipts))
        patch.setenv("HEADWIND_SITE_OUT", str(out))
        return build.run("demo")


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    override = os.environ.get("HEADWIND_SITE_DIR")
    if override:
        return Path(override)
    out = tmp_path_factory.mktemp("site")
    assert build_into(out, FIXTURES / "site_data", FIXTURES / "site_receipts") == 0
    return out


@pytest.fixture(scope="module")
def html(site: Path) -> str:
    return (site / "index.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def page(html: str) -> Node:
    return Tree(html).root


def own_files(site: Path) -> list[Path]:
    """The page without the 3D folder and the generated data-model docs."""
    skip = {"approach", "dbt-docs"}
    return [
        path
        for path in site.rglob("*")
        if path.is_file() and path.relative_to(site).parts[0] not in skip
    ]


# --- figures -----------------------------------------------------------------


def test_every_figure_is_complete(page: Node) -> None:
    figures = page.all("figure")
    assert len(figures) == 6  # the opening block and the five charts
    for figure in figures:
        assert figure.all("figcaption")[0].text().strip()
        assert figure.all("svg")
        assert figure.all("details") and figure.all("table")
        limits = [node for node in figure.all("p") if "limit" in node.classes()]
        assert limits and limits[0].text().strip().startswith("Limit:")


def test_every_finding_has_a_limit(page: Node) -> None:
    evidence = next(n for n in page.all("section") if n.attrs.get("id") == "evidence")
    findings = evidence.all("article")
    assert len(findings) == 6
    for finding in findings:
        assert "Limit:" in finding.text(), finding.attrs["id"]
        assert [n for n in finding.all("p") if "claim" in n.classes()]


def test_every_svg_scales_and_is_described(page: Node) -> None:
    drawings = page.all("svg")
    assert len(drawings) >= 11
    ids = [node.attrs["id"] for node in page.walk() if "id" in node.attrs]
    assert len(ids) == len(set(ids)), "duplicate id"
    for svg in drawings:
        assert re.fullmatch(r"0 0 [\d.]+ [\d.]+", svg.attrs["viewbox"])
        assert "width" not in svg.attrs and "height" not in svg.attrs
        assert svg.all("title")[0].text().strip()
        assert svg.all("desc")[0].text().strip()
        for name in svg.attrs["aria-labelledby"].split():
            assert name in ids


def test_svg_text_is_12px_or_more_where_it_shows(page: Node) -> None:
    for svg in page.all("svg"):
        width = float(svg.attrs["viewbox"].split()[2])
        in_slot = any("slot" in node.classes() for node in svg.ancestors())
        if "narrow" in svg.classes():
            shown = float(COLUMN_390)
        elif "panel" in svg.classes():
            shown = PANEL_390
        else:
            assert "wide" in svg.classes()
            shown = HERO_SLOT if in_slot else COLUMN_780
        sizes = [
            float(n.attrs["font-size"]) for n in svg.walk() if "font-size" in n.attrs
        ]
        assert min(sizes) * shown / width >= 12, svg.attrs["aria-labelledby"]


# --- layout ------------------------------------------------------------------


def test_viewport_meta(page: Node, site: Path) -> None:
    for root in [
        page,
        *(
            Tree((site / f / "index.html").read_text(encoding="utf-8")).root
            for f in build.STUBS
        ),
    ]:
        names = [node.attrs.get("name") for node in root.all("meta")]
        assert "viewport" in names


def test_no_fixed_width_above_360px(page: Node, site: Path) -> None:
    for name in ("page.css", "tokens.css"):
        css = (site / name).read_text(encoding="utf-8")
        css = re.sub(r"@media[^{]*", "", css)
        for value, unit in re.findall(
            r"(?<![\w-])(?:min-)?width:\s*([\d.]+)(px|rem|em)", css
        ):
            assert float(value) * (1 if unit == "px" else 16) <= 360
        for value in re.findall(r"minmax\((\d+)px", css):
            assert int(value) <= PANEL_390
    for node in page.walk():
        assert "style" not in node.attrs


def test_every_table_scrolls_in_its_own_box(page: Node) -> None:
    tables = page.all("table")
    assert tables
    for table in tables:
        assert table.parent is not None and "scroll" in table.parent.classes()
        assert table.parent.attrs.get("tabindex") == "0"
        assert table.parent.attrs.get("aria-label")


def test_headings_descend_one_level_at_a_time(page: Node) -> None:
    levels = [int(n.tag[1]) for n in page.walk() if re.fullmatch(r"h[1-6]", n.tag)]
    assert levels[0] == 1 and levels.count(1) == 1
    assert all(b - a <= 1 for a, b in zip(levels, levels[1:], strict=False))


# --- budgets and requests ----------------------------------------------------


def test_budgets(site: Path) -> None:
    assert sum(path.stat().st_size for path in own_files(site)) <= PAGE_BUDGET
    assert (site / "app.js").stat().st_size <= SCRIPT_BUDGET
    names = {path.relative_to(site).as_posix() for path in own_files(site)}
    assert {name for name in names if name.endswith(".js")} == {"app.js"}


def test_budget_holds_at_full_size(tmp_path: Path) -> None:
    """The fixture airports copied up to 20 in the study and 5 in reserve."""
    data = tmp_path / "data"
    data.mkdir()
    copies = {"study": "ABCD", "reserve": "ABC"}
    role = {
        hub["icao"]: hub["role"]
        for hub in json.loads((FIXTURES / "site_data/hubs.json").read_text("utf-8"))[
            "airports"
        ]
    }
    study = [icao for icao, r in role.items() if r == "study"]
    kept = {f"{icao}{c}" for icao in study for c in copies["study"]}
    kept -= set(sorted(kept)[20:])

    def grow(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: grow(item) for key, item in value.items()}
        if not isinstance(value, list):
            return value
        out = []
        for row in value:
            key = "icao" if "icao" in row else "scope" if "scope" in row else None
            icao = row[key] if key else None
            if icao not in role:
                out.append(row)
                continue
            for letter in copies[role[icao]]:
                name = f"{icao}{letter}"
                if role[icao] == "reserve" or name in kept:
                    out.append({**row, key: name})
        return out

    for path in (FIXTURES / "site_data").glob("*.json"):
        grown = grow(json.loads(path.read_text("utf-8")))
        (data / path.name).write_text(json.dumps(grown), "utf-8")
    out = tmp_path / "out"
    assert build_into(out, data, FIXTURES / "site_receipts") == 0
    markup = (out / "index.html").read_text("utf-8")
    assert markup.count('class="chart panel"') == 20
    assert sum(path.stat().st_size for path in own_files(out)) <= PAGE_BUDGET


def test_no_third_party_request(page: Node, site: Path) -> None:
    for node in page.walk():
        loads = [node.attrs.get("src"), node.attrs.get("srcset")]
        if node.tag == "link":
            loads.append(node.attrs.get("href"))
        for address in filter(None, loads):
            assert not re.match(r"(?:https?:)?/", address), address
    for name in ("page.css", "tokens.css"):
        css = (site / name).read_text(encoding="utf-8")
        assert "url(" not in css and "@import" not in css and "@font-face" not in css
    assert "http" not in (site / "app.js").read_text(encoding="utf-8")


def test_links_resolve(page: Node, site: Path) -> None:
    ids = {node.attrs["id"] for node in page.walk() if "id" in node.attrs}
    for link in page.all("a"):
        address = link.attrs["href"]
        if address.startswith("#"):
            assert address[1:] in ids, address
        elif address.startswith("https://") or address == "dbt-docs/":
            continue  # the data-model docs join the site at deploy time
        else:
            assert not address.startswith("/"), address
            assert (site / address / "index.html").is_file(), address


def test_legacy_addresses_forward(page: Node, site: Path) -> None:
    ids = {node.attrs["id"] for node in page.walk() if "id" in node.attrs}
    for folder in ("cross-stress", "covid-recovery", "weather-resilience"):
        stub = (site / folder / "index.html").read_text(encoding="utf-8")
        target = re.search(
            r'http-equiv="refresh" content="0; url=\.\./#([\w-]+)"', stub
        )
        assert target and target.group(1) in ids


# --- content -----------------------------------------------------------------


def test_complete_without_scripts(html: str) -> None:
    bare = Tree(re.sub(r"<script.*?</script>", "", html, flags=re.S)).root
    names = {svg.attrs["aria-labelledby"].split("-")[0] for svg in bare.all("svg")}
    assert names == {"hero", "c1", "c2", "c3", "c4", "c5"}
    text = next(n for n in bare.walk() if n.attrs.get("id") == "picker-text")
    assert text.text().strip()


def test_scene_slot_starts_with_the_drawing(page: Node, site: Path) -> None:
    slots = [node for node in page.walk() if "data-approach-hero" in node.attrs]
    assert len(slots) == 1 and len(slots[0].all("svg")) == 2
    hidden = [n for n in page.walk() if "data-scene" in n.attrs]
    assert len(hidden) == 1 and "hidden" in hidden[0].attrs
    script = (site / "app.js").read_text(encoding="utf-8")
    assert "import('./approach/js/hero.js')" in script
    assert (site / "approach/js/hero.js").is_file()
    assert "prefers-reduced-motion" in script


def test_headline_is_on_the_page(page: Node, html: str) -> None:
    kind = re.search(r'data-kind="(\w+)"', html)
    assert kind
    assert ("Synthetic data. This page is a demo build." in html) == (kind[1] != "full")
    title = " ".join(page.all("h1")[0].text().split())
    description = next(
        n.attrs["content"]
        for n in page.all("meta")
        if n.attrs.get("name") == "description"
    )
    assert title == description


def test_sources_are_named(html: str) -> None:
    for name in ("opensky-network.org", "EUROCONTROL", "Iowa Environmental Mesonet"):
        assert name in html


def test_picker_covers_the_study_airports(page: Node, html: str) -> None:
    block = re.search(r'id="picker-data">(.*?)</script>', html, flags=re.S)
    assert block
    airports = json.loads(block[1])["airports"]
    marks = {n.attrs["data-hub"] for n in page.walk() if "data-hub" in n.attrs}
    options = {n.attrs["value"] for n in page.all("option")} - {""}
    assert marks == options == set(airports)


def test_approach_page_gets_the_same_numbers(html: str, site: Path) -> None:
    block = re.search(r'id="approach-data">(.*?)</script>', html, flags=re.S)
    assert block
    payload = json.loads(block[1])
    assert payload == json.loads((site / "approach/data.json").read_text("utf-8"))
    template = json.loads(
        (ROOT / "src/headwind/site/approach/data.json").read_text("utf-8")
    )
    assert payload.keys() == template.keys()
    assert payload["bands"].keys() == template["bands"].keys()
    assert payload["classes"][0].keys() == template["classes"][0].keys()
    assert payload["pooled"].keys() == template["pooled"].keys()
    assert payload["scope"].keys() == template["scope"].keys()
    text = (site / "approach/index.html").read_text("utf-8")
    assert payload["headline"] in text
    assert not (site / "approach/tools").exists()


def test_templates_hold_no_typed_figure() -> None:
    """Digits come from the results. Only the source citations may carry their own."""
    for path in TEMPLATES.iterdir():
        text = path.read_text(encoding="utf-8")
        text = re.sub(
            r'<article class="finding" id="sources">.*?</article>', "", text, flags=re.S
        )
        text = re.sub(r"\{\{.*?\}\}|\{%.*?%\}|<[^>]*>", " ", text, flags=re.S)
        assert not re.findall(r"\d", text), path.name


def test_view_keys_name_their_sources() -> None:
    used = set()
    for path in TEMPLATES.iterdir():
        used |= set(re.findall(r"\bview\.(\w+)", path.read_text(encoding="utf-8")))
    allowed = {*build.RESULTS, "plan", "run", "mutations"}
    assert used <= set(view.SOURCES)
    for key, files in view.SOURCES.items():
        assert files and set(files) <= allowed, key


# --- behaviour of the build --------------------------------------------------


@pytest.mark.parametrize("name", ["run", "mutations"])
def test_missing_receipt_drops_its_line(tmp_path: Path, name: str) -> None:
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    for other in {"run", "mutations"} - {name}:
        source = FIXTURES / "site_receipts" / f"{other}.json"
        (receipts / source.name).write_bytes(source.read_bytes())
    assert build_into(tmp_path / "out", FIXTURES / "site_data", receipts) == 0
    html = (tmp_path / "out/index.html").read_text("utf-8")
    gone = {"run": "Run of ", "mutations": "planted defects caught"}
    assert gone[name] not in html
    assert gone[({"run", "mutations"} - {name}).pop()] in html


def test_missing_result_fails(tmp_path: Path) -> None:
    assert build_into(tmp_path / "out", tmp_path, tmp_path) == 1


def test_same_input_same_bytes(tmp_path: Path) -> None:
    for name in ("a", "b"):
        build_into(tmp_path / name, FIXTURES / "site_data", FIXTURES / "site_receipts")
    first = sorted(p for p in (tmp_path / "a").rglob("*") if p.is_file())
    for path in first:
        twin = tmp_path / "b" / path.relative_to(tmp_path / "a")
        assert path.read_bytes() == twin.read_bytes()


def test_page_survives_an_empty_result(tmp_path: Path) -> None:
    """No eligible class, nothing pooled, no quiet-month estimate, no correlation read."""
    data = tmp_path / "data"
    data.mkdir()
    for path in (FIXTURES / "site_data").glob("*.json"):
        content = json.loads(path.read_text("utf-8"))
        if path.stem == "penalty":
            blank = {"estimate": None, "ci_lo": None, "ci_hi": None}
            content = [
                {**row, "eligible": False if row["eligible"] else row["eligible"]}
                | (blank if row["band"] == "low" else {})
                for row in content
                if not row["scope"].startswith("l_")
                and (row["scope"], row["role"]) != ("pooled", "arrival")
            ]
        if path.stem == "sensitivity":
            for row in content:
                row |= {"estimate": None, "ci_lo": None, "ci_hi": None}
                row |= {"estimable": False, "holds": False}
        (data / path.name).write_text(json.dumps(content), "utf-8")
    assert build_into(tmp_path / "out", data, FIXTURES / "site_receipts") == 0
    html = (tmp_path / "out/index.html").read_text("utf-8")
    assert "No kind of weather passed the checks" in html
    assert "Too few kinds of bad weather occurred" in html
    assert "too few flights" in html
