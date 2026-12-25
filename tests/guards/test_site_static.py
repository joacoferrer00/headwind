"""Static checks of the built site.

``HEADWIND_SITE_DIR`` points the checks at an existing output. Without it the
page is built from the invented results in ``tests/fixtures``.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from collections.abc import Callable, Iterator
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pytest

from headwind import export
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
    assert len(figures) == 7  # the opening block and the six charts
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
    assert len(drawings) >= 13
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
        elif address.endswith(".csv"):
            assert (site / address).is_file(), address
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


def assert_reads_well(page: Node) -> None:
    """No null, code name or empty sentence reaches the reader."""
    for node in page.walk():
        if node.tag in ("script", "style") or any(
            up.tag in ("script", "style") for up in node.ancestors()
        ):
            continue
        own = [part for part in node.content if isinstance(part, str)]
        # The receipt of the planted defects names the tests that catch them.
        in_receipt = any(
            "planted" in up.attrs.get("aria-label", "") for up in node.ancestors()
        )
        for text in [*own, *(node.attrs.get(k, "") for k in ("aria-label", "content"))]:
            assert not re.search(
                r"\b(?:None|nan|NaN|null|undefined|True|False)\b", text
            ), text
            if not in_receipt:
                assert not re.search(r"\b[a-z]+(?:_[a-z0-9]+)+\b", text), text
            assert not re.search(r"n/a(?:%| to | minutes| of )", text), text
    for claim in (n for n in page.all("p") if "claim" in n.classes()):
        text = " ".join(claim.text().split())
        assert text and text[-1] in ".?!" and not re.search(r"\.\.|\s[.,]", text), text


def test_nothing_unreadable_on_the_page(page: Node) -> None:
    assert_reads_well(page)
    names = ("selected", "below_reserve", "out_of_scope", "fails_continuity")
    assert set(names) < set(view.SELECTION_REASONS)


def test_complete_without_scripts(html: str) -> None:
    bare = Tree(re.sub(r"<script.*?</script>", "", html, flags=re.S)).root
    names = {svg.attrs["aria-labelledby"].split("-")[0] for svg in bare.all("svg")}
    assert names == {"hero", "c1", "c2", "c3", "c4", "c5", "c6"}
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
    rest = [node.text() for node in page.all("p") if "data-headline" in node.attrs]
    assert len(rest) <= 1
    title = " ".join(" ".join([page.all("h1")[0].text(), *rest]).split())
    description = next(
        n.attrs["content"]
        for n in page.all("meta")
        if n.attrs.get("name") == "description"
    )
    assert title == description


def opening_table(page: Node) -> list[list[str]]:
    box = next(n for n in page.all("details") if "stage-data" in n.classes())
    return [
        [cell.text().strip() for cell in row.children]
        for row in box.all("tbody")[0].all("tr")
    ]


def headline_pair(page: Node) -> re.Match[str] | None:
    sentence = " ".join(n.text() for n in page.all("p") if "data-headline" in n.attrs)
    return re.search(
        r"was ([\d.]+) minutes in busy months and ([\d.]+) .*"
        r"difference ([\d.]+), 95% CI ([\d.]+) to ([\d.]+)",
        sentence,
    )


def assert_opening_agrees(page: Node) -> list[list[str]]:
    """The drawings, their descriptions and the table hold the same rows."""
    rows = opening_table(page)
    assert rows
    slot = next(n for n in page.walk() if "data-approach-hero" in n.attrs)
    for svg in slot.all("svg"):
        words = {"quiet": "quiet months", "busy": "busy months"}
        told = []
        for group, months, value, between, flights, *_ in rows:
            name = f"{group}, {words.get(months, months)}: "
            told.append(
                name + value
                if value == "too few flights"
                else f"{name}{value} minutes, 95% interval {between}, {flights} arrivals"
            )
        assert svg.all("desc")[0].text() == "; ".join(told)
        lines = [
            [text.text() for text in mark.all("text")]
            for mark in svg.all("g")
            if {"air", "grey", "ink-mark"} & set(mark.classes())
        ]
        expected = []
        for _, months, value, _, flights, *_ in rows:
            band = "difference" if months == "busy minus quiet" else months
            drawn = [band, value]
            expected.append(drawn if value == "too few flights" else [*drawn, flights])
        assert lines == expected
        labels = " ".join(text.text() for text in svg.all("text"))
        assert all(row[0] in labels for row in rows)
        # One interval is drawn for every estimate.
        marks = [n for n in svg.all("path") if "w" in n.classes()]
        assert len(marks) == sum(row[2] != "too few flights" for row in rows)
    return rows


def test_opening_chart_text_and_table_are_one_list(page: Node) -> None:
    assert_opening_agrees(page)


def test_opening_rows_carry_the_figures_of_the_headline(page: Node, html: str) -> None:
    """Every route first, then the pair and the difference of the second sentence."""
    said = headline_pair(page)
    if said is None:
        pytest.skip("this headline states no pair of figures")
    rows = opening_table(page)
    assert [row[:2] for row in rows[:4]] == [
        ["Pooled, every route", "busy"],
        ["Pooled, same routes", "busy"],
        ["Pooled, same routes", "quiet"],
        ["Pooled, same routes", "busy minus quiet"],
    ]
    lead = " ".join(page.all("h1")[0].text().split())
    first = re.search(r"spent ([\d.]+) more .*CI ([\d.]+) to ([\d.]+)", lead)
    assert first

    def rounds(shown: str, printed: str) -> bool:
        return abs(float(shown) - float(printed)) < 0.0551

    assert rounds(rows[0][2], first[1])
    for shown, printed in zip(
        rows[0][3].split(" to "), first.groups()[1:], strict=True
    ):
        assert rounds(shown, printed)
    for row, printed in zip(rows[1:4], said.groups()[:3], strict=True):
        assert rounds(row[2], printed)
    for shown, printed in zip(rows[3][3].split(" to "), said.groups()[3:], strict=True):
        assert rounds(shown, printed)
    # The same readings, unrounded, drive the 3D scene.
    block = re.search(r'id="approach-data">(.*?)</script>', html, flags=re.S)
    assert block
    pooled = json.loads(block[1])["pooled"]
    for row, key in zip(rows[1:4], ("busy", "quiet", "difference"), strict=True):
        assert row[2] == f"+{pooled[key]['estimate']:.2f}"


def test_all_airport_rows_name_the_days_they_count(page: Node) -> None:
    """The air and the ground figure over all airports count different days."""
    ledger = next(n for n in page.all("article") if n.attrs.get("id") == "ground")
    for svg in ledger.all("svg"):
        top = [n for n in svg.all("g") if "all" in n.classes()]
        assert [[t.text() for t in row.all("text")][0] for row in top] == [
            "All, pooled kinds",
            "All, four kinds",
        ]
        assert all("not computed" in row.text() for row in top)
    names = [row.children[0].text() for row in ledger.all("tbody")[0].all("tr")]
    assert names[:2] == ["All, pooled kinds", "All, four kinds"]


def test_the_pandemic_is_named_before_the_evidence(page: Node) -> None:
    opening = next(n for n in page.all("section") if n.attrs.get("id") == "finding")
    assert "pandemic" in opening.text()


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
    note = payload["pooled"]["note"]
    assert (note is None) == ("On routes flown in both" not in payload["headline"])
    assert note is None or note in text
    for private in ("tools", "README.md", "hero-test.html"):
        assert not (site / "approach" / private).exists(), private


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
    gone = {"run": "Run of ", "mutations": "planted defects, each paired"}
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


# --- every verdict and every awkward value -----------------------------------

PLAN = tomllib.loads((ROOT / "analysis/prereg.toml").read_text("utf-8"))
BLANK = {"estimate": None, "ci_lo": None, "ci_hi": None}
Files = dict[str, Any]


def fixture_files() -> Files:
    return {
        path.stem: json.loads(path.read_text("utf-8"))
        for path in (FIXTURES / "site_data").glob("*.json")
    }


def reads(row: dict[str, Any], estimate: float, lo: float, hi: float) -> None:
    row |= {"estimate": estimate, "ci_lo": lo, "ci_hi": hi}


def rewrite_meta(files: Files) -> None:
    """The sentences of the exporter for the results in ``files``."""
    meta = files["meta"]
    values = export.placeholder_values(
        files["penalty"],
        files["sensitivity"],
        files["hubs"]["airports"],
        files["ground"],
        files["recovery"]["summary"],
        meta["counts"],
        PLAN,
    )
    template = export.headline_template(PLAN, meta["verdicts"])
    meta["headline"] = export.fill(template, values)
    meta["second_line"] = export.fill(PLAN["headlines"]["second_line"], values)


def page_of(files: Files, tmp_path: Path) -> str:
    data = tmp_path / "data"
    data.mkdir()
    for name, content in files.items():
        (data / f"{name}.json").write_text(json.dumps(content), "utf-8")
    assert build_into(tmp_path / "out", data, FIXTURES / "site_receipts") == 0
    html = (tmp_path / "out/index.html").read_text("utf-8")
    page = Tree(html).root
    assert_reads_well(page)
    test_every_figure_is_complete(page)
    assert_opening_agrees(page)
    test_every_finding_has_a_limit(page)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def set_p(files: Files, estimate: float, lo: float, hi: float) -> None:
    for row in files["penalty"]:
        if (row["scope"], row["band"], row["role"]) == ("pooled", "high", "arrival"):
            reads(row, estimate, lo, hi)
    for row in files["sensitivity"]:
        if (row["test"], row["variant"]) == ("P", "primary"):
            reads(row, estimate, lo, hi)


def set_l(files: Files, estimate: float, lo: float, hi: float) -> None:
    for row in files["penalty"]:
        if (row["scope"], row["band"]) == ("l_standardised", "difference"):
            reads(row, estimate, lo, hi)
    for row in files["sensitivity"]:
        if (row["test"], row["variant"]) == ("L", "primary"):
            reads(row, estimate, lo, hi)


def drop_l(files: Files) -> None:
    """Fewer than two kinds of weather take part: the export writes no pooled row."""
    files["penalty"] = [r for r in files["penalty"] if r["scope"] != "l_standardised"]
    for row in files["sensitivity"]:
        if row["test"] == "L":
            row |= {**BLANK, "estimable": False, "holds": False}


def few_hold(files: Files, test: str) -> None:
    alternatives = [
        row
        for row in files["sensitivity"]
        if row["test"] == test
        and row["role"] == "decision"
        and row["variant"] != "primary"
    ]
    for i, row in enumerate(alternatives):
        row["holds"] = i < 2


def no_class(files: Files) -> None:
    drop_l(files)
    for row in files["penalty"]:
        if row["eligible"] is not None:
            row["eligible"] = False
        if row["scope"] == "pooled" or row["scope"].startswith("ZZ"):
            row |= BLANK
    for row in files["sensitivity"]:
        row |= {**BLANK, "estimable": False, "holds": False}
    for hub in files["hubs"]["airports"]:
        hub |= {f"penalty_{key}": None for key in ("estimate", "ci_lo", "ci_hi")}
        hub |= {"penalty_shrunk": None}
        hub |= {f"air_day_{key}": None for key in ("estimate", "ci_lo", "ci_hi")}
        hub["reason"] = (
            "no route, month and time of day holds both bad and clear weather"
        )
    files["hubs"]["reliability"] = None
    for point in files["original_question"]["points"]:
        point |= {"x": None, "x_se": None, "x_shrunk": None, "n_treated": 0}
    for row in files["original_question"]["stats"]:
        row |= {key: None for key in row if key not in ("variant", "verdict")}
        row["n_airports"] = 0


def failed_placebo(files: Files) -> None:
    for row in files["penalty"]:
        if row["role"] == "placebo":
            reads(row, 0.9, 0.4, 1.4)


def all_negative(files: Files) -> None:
    """Every gap below zero, with one that has too few flights beside them."""
    set_p(files, -1.4, -2.2, -0.6)
    for row in files["penalty"]:
        if (row["scope"], row["band"]) == ("strong_wind", "low"):
            row |= BLANK
        if row["estimate"] is not None and row["estimate"] > 0:
            size = row["estimate"]
            reads(row, -size, -size - 0.4, -size + 0.4 if size > 0.4 else -0.01)
    for row in files["sensitivity"]:
        if row["estimate"] is not None and row["estimate"] > 0:
            reads(row, -row["estimate"], -row["ci_hi"], -row["ci_lo"] - 0.3)
            row["holds"] = False


def nothing(files: Files) -> None:
    pass


NOT_READ = "This comparison was to be read only if"
# verdict of P, its reason, verdict of L, change to the results, words the page says,
# words it must not say
VERDICTS: dict[str, tuple[str, str | None, str, Callable[[Files], None], str, str]] = {
    "p_yes_l_yes": (
        "yes", None, "yes", nothing,
        "The gap was smaller in quiet months, and that held in 3 of 4", NOT_READ,
    ),
    "p_yes_l_no": (
        "yes", None, "no", lambda f: set_l(f, 0.1, -0.2, 0.4),
        "so the gap was about the same in both periods", "smaller in quiet months, and",
    ),
    "p_yes_l_open": (
        "yes", None, "inconclusive", lambda f: set_l(f, 0.6, -0.7, 1.9),
        "does not settle whether the gap changed", "smaller in quiet months, and",
    ),
    "p_yes_l_open_few_hold": (
        "yes", None, "inconclusive", lambda f: few_hold(f, "L"),
        "It held in 2 of 4 alternative definitions, and the analysis plan asks for 3, so",
        "smaller in quiet months, and",
    ),
    "p_yes_l_not_assessable": (
        "yes", None, "not_assessable", drop_l,
        "The busy-minus-quiet difference could not be estimated", NOT_READ,
    ),
    "p_negligible": (
        "negligible", None, "not_read", lambda f: set_p(f, 0.1, -0.2, 0.4),
        "which the analysis plan calls negligible", "smaller in quiet months, and",
    ),
    "p_no_class": (
        "inconclusive", "no_eligible_class", "not_read", no_class,
        "No kind of weather passed the checks required before pooling",
        "the pooled gap is",
    ),
    "p_placebo": (
        "inconclusive", "placebo", "not_read", failed_placebo,
        "so this figure is not read as an effect of weather", "stays inside the",
    ),
    "p_alternatives": (
        "inconclusive", "alternatives", "not_read", lambda f: few_hold(f, "P"),
        "It held in 2 of 4 alternative definitions, and the analysis plan asks for 3.",
        "smaller in quiet months, and",
    ),
    "p_negative": (
        "inconclusive", "negative", "not_read", all_negative,
        "most likely upper winds, so no cost is claimed", "smaller in quiet months, and",
    ),
    "p_open": (
        "inconclusive", "straddles_threshold", "not_read",
        lambda f: set_p(f, 0.7, -0.3, 1.7),
        "does not settle whether the gap reaches 0.5 minutes",
        "smaller in quiet months, and",
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", VERDICTS)
def test_page_under_every_verdict(tmp_path: Path, name: str) -> None:
    p, reason, l_verdict, change, said, unsaid = VERDICTS[name]
    files = fixture_files()
    change(files)
    files["meta"]["verdicts"] |= {"p": p, "p_reason": reason, "l": l_verdict}
    rewrite_meta(files)
    text = page_of(files, tmp_path)
    assert files["meta"]["headline"].split(". ")[0] in text
    assert said in text
    assert unsaid not in text
    assert (NOT_READ in text) == (l_verdict == "not_read")
    if reason is not None:
        assert f"Inconclusive, because {view.P_REASONS[reason]}" in text
    payload = json.loads((tmp_path / "out/approach/data.json").read_text("utf-8"))
    has_difference = payload["pooled"]["difference"] is not None
    assert has_difference == (l_verdict not in ("not_read", "not_assessable"))


def test_every_registered_headline_is_covered() -> None:
    lines = PLAN["headlines"]
    covered = {
        (p, reason if reason else l_verdict if p == "yes" else None)
        for p, reason, l_verdict, *_ in VERDICTS.values()
    }
    wanted = {("yes", key.removeprefix("l_")) for key in lines["p_yes"]}
    wanted |= {("inconclusive", key) for key in lines["p_inconclusive"]}
    assert covered == wanted | {("negligible", None)}
    assert set(view.P_REASONS) == set(lines["p_inconclusive"])


@pytest.mark.parametrize(
    ("verdict", "change", "said"),
    [
        (
            "yes",
            {"n_airports": 20, "r": 0.6},
            "yes: those with a smaller gap stood higher in 2022",
        ),
        ("yes", {"n_airports": 20, "r": -0.6}, "the correlation points the other way"),
        ("no", {"n_airports": 20, "r": 0.02}, "any relation between the two is weak"),
        ("inconclusive", {"n_airports": 19}, "The 19 airports with enough flights do"),
        ("not_assessable", {"n_airports": 12}, "12 airports have enough flights, and"),
        (
            "not_assessable",
            {"n_airports": 20, "reliability": 0.2},
            "sampling noise (reliability 0.20)",
        ),
        (
            "not_assessable",
            {"n_airports": 2}
            | dict.fromkeys(("r", "ci95_lo", "ci95_hi", "loo_min", "loo_max")),
            "Across 2 airports there is no correlation to report.",
        ),
    ],
)
def test_first_question_under_every_verdict(
    tmp_path: Path, verdict: str, change: dict[str, Any], said: str
) -> None:
    files = fixture_files()
    files["meta"]["verdicts"]["q"] = verdict
    files["original_question"]["stats"][0] |= {"verdict": verdict, **change}
    text = page_of(files, tmp_path)
    assert said in text
    opposite = "The correlation points in the opposite direction." in text
    assert opposite == (verdict == "yes" and change["r"] < 0)
    assert ("other versions in the plan read the same" in text) == (
        verdict != "not_assessable"
    )


def test_page_with_a_null_in_every_nullable_place(tmp_path: Path) -> None:
    files = fixture_files()
    for row in files["validation"]["classes"]:
        row |= {key: None for key in row if key.startswith("delay_") or key == "lift"}
    for row in files["penalty"]:
        if row["band"] == "low":
            row |= BLANK
    lost = files["recovery"]["summary"][0]
    lost |= {key: None for key in lost if key != "icao"}
    for row in files["recovery"]["monthly"]:
        if row["icao"] == lost["icao"]:
            row["ratio"] = None
    for row in files["capture"]:
        row["ratio_opensky_raw"] = None
    for hub in files["hubs"]["airports"]:
        hub["ratio_opensky_raw_2022"] = None
    for point in files["original_question"]["points"][:2]:
        point |= {"x": None, "x_se": None, "x_shrunk": None}
    for row in files["ground"]:
        row |= {**BLANK, "delay_per_arrival_all_days": None}
        row |= {"share_days_with_delay": None}
    text = page_of(files, tmp_path)
    assert "too few flights" in text
    assert (
        "no official level for 2022, no level by a raw count of tracked aircraft"
        in text
    )
    assert "Too few days allow the same comparison on the ground" in text


def test_airports_that_share_a_city_are_told_apart(tmp_path: Path) -> None:
    files = fixture_files()
    for hub in files["hubs"]["airports"]:
        hub["city"] = "Aldermoor"
    text = page_of(files, tmp_path)
    assert re.search(r"The lowest level is \d+% \(Aldermoor Z\w\w\)", text)


def test_a_narrow_pass_is_named_with_what_remains_without_it(tmp_path: Path) -> None:
    files = fixture_files()
    for row in files["penalty"]:
        if row["scope"] == "snow_ice" and row["eligible"] is not None:
            row["eligible"] = False
        if (row["scope"], row["band"], row["role"]) == (
            "thunderstorm",
            "high",
            "departure",
        ):
            reads(row, 0.47, 0.2, 0.7)
    text = page_of(files, tmp_path)
    assert (
        "Thunderstorm passes narrowly: departing flights show +0.47, just under the "
        "limit of 0.5, and the interval crosses it. Without it the busy-month figure "
        "would hold low visibility alone: +2.6 minutes (95% interval 2.1 to 3.1), "
        "still above the 0.5" in text
    )
    assert "+0.47 (0.20 to 0.70)" in text  # the check is legible in the chart


def test_descriptions_state_the_figures_the_drawing_prints(page: Node) -> None:
    """A signed figure in the text of a chart is printed by the chart too."""
    signed = re.compile(rf"[+{view.MINUS}]\d+\.\d+")
    checked = 0
    for svg in page.all("svg"):
        if svg.attrs["aria-labelledby"].split("-")[0] not in ("hero", "c2", "c5", "c6"):
            continue
        told = signed.findall(svg.all("desc")[0].text())
        drawn = signed.findall(" ".join(node.text() for node in svg.all("text")))
        if svg.attrs["aria-labelledby"].startswith("c5"):
            # A range row prints its two ends, its description the middle.
            assert len(set(told) - set(drawn)) <= 2, svg.attrs["aria-labelledby"]
        else:
            assert set(told) <= set(drawn), svg.attrs["aria-labelledby"]
        checked += 1
    assert checked >= 6


def test_the_readme_picture_is_the_opening_chart(page: Node, site: Path) -> None:
    picture = Tree((site / "finding.svg").read_text("utf-8")).root
    ElementTree.parse(site / "finding.svg")  # an image file has to be valid XML
    slot = next(n for n in page.walk() if "data-approach-hero" in n.attrs)
    assert picture.all("desc")[0].text() == slot.all("desc")[0].text()


def test_ground_figures_name_their_months(page: Node, html: str) -> None:
    ground = next(n for n in page.all("article") if n.attrs.get("id") == "ground")
    claim = next(n for n in ground.all("p") if "claim" in n.classes())
    assert claim.text().strip().startswith("In busy months, on ")
    block = re.search(r'id="picker-data">(.*?)</script>', html, flags=re.S)
    assert block
    picker = json.loads(block[1])
    for entry in [picker["all"], *picker["airports"].values()]:
        text = entry["text"]
        assert "Busy months, bad weather of any kind" in text or "Too few" in text


def test_an_uneven_airport_and_year_is_stated(tmp_path: Path) -> None:
    files = fixture_files()
    icao = next(h["icao"] for h in files["hubs"]["airports"] if h["role"] == "study")
    for row in files["funnel"]:
        kept = row["group"] == "benign" or row["step"] == "scoped_arrivals"
        row["n"] = 1000 if kept else 990
        if (row["icao"], row["year"], row["group"]) == (icao, 2021, "adverse"):
            row["n"] = 1000 if kept else 800
    text = page_of(files, tmp_path)
    assert "differ by more than 5 points at some step" in text
    assert "kept less often in 1 of them and more often in 0" in text
    assert "in 2021: 20.0 points fewer." in text


def test_the_calendar_of_the_traffic_levels_is_stated(tmp_path: Path) -> None:
    files = fixture_files()
    for row in files["recovery"]["monthly"]:
        month = row["month"]
        quiet = "2020-04" <= month <= "2021-06"
        row["load_band"] = "low" if quiet else "high" if month < "2020-03" else "mid"
    text = page_of(files, tmp_path)
    assert "quiet ones Apr 2020 to Jun 2021. No month holds a busy and a quiet" in text
    assert "mostly Apr 2020 to Jun 2021, in the pandemic." in text


def test_the_later_weather_check_in_quiet_months_is_shown(tmp_path: Path) -> None:
    """Printed when the export has it. The page needs no change on that day."""
    files = fixture_files()
    row = next(r for r in files["penalty"] if r["role"] == "placebo")
    low = {**row, "band": "low"}
    reads(low, -0.42, -0.85, -0.01)
    files["penalty"].append(low)
    text = page_of(files, tmp_path)
    assert f"In quiet months it reads {view.MINUS}0.42" in text
    assert "some variation unrelated to the weather of the hour" in text
    # The figure lies inside the bound and its interval does not.
    assert f"{view.MINUS}0.01). The interval reaches beyond the {view.MINUS}0.5" in text
    assert "outside the" not in text.split("In quiet months it reads")[1][:80]


def test_a_version_added_after_the_plan_is_listed(tmp_path: Path) -> None:
    """A reported row the page has no name for is shown under its own label."""
    files = fixture_files()
    source = next(r for r in files["sensitivity"] if r["test"] == "P")
    extra = {"variant": "later_row", "role": "reported", "label": "A later version"}
    files["sensitivity"].append({**source, **extra})
    assert page_of(files, tmp_path).count("A later version") >= 3


def added_row(files: Files, test: str, variant: str, *ends: float) -> None:
    source = next(r for r in files["sensitivity"] if r["test"] == test)
    late = {"variant": variant, "role": "reported", "registered": False}
    row = {**source, **late, "label": f"Late row {variant.replace('_', ' ')}"}
    reads(row, *ends)
    files["sensitivity"].append(row)


def test_the_weak_points_of_busy_against_quiet_stand_beside_it(tmp_path: Path) -> None:
    """The later-weather check, the split of the busy months and the wider clusters."""
    files = fixture_files()
    placebo = next(r for r in files["penalty"] if r["role"] == "placebo")
    low = {**placebo, "band": "low"}
    reads(low, -0.42, -0.85, -0.01)
    files["penalty"].append(low)
    added_row(files, "P", "high_band_before_shock", 3.1, 2.6, 3.6)
    added_row(files, "P", "high_band_after_shock", 2.2, 1.6, 2.9)
    added_row(files, "L", "high_band_before_minus_after", 0.8, 0.1, 1.5)
    added_row(files, "L", "cluster_month", 1.5, 0.7, 2.3)
    added_row(files, "L", "high_after_shock_minus_low", 0.76, 0.07, 1.42)
    added_row(files, "L", "high_after_shock_minus_low_low_visibility", 0.5, -0.4, 1.3)
    for band, *ends in (("low", -0.54, -1.04, -0.04), ("difference", 0.62, 0.05, 1.2)):
        own = {**placebo, "scope": "l_standardised", "band": band}
        reads(own, *ends)
        files["penalty"].append(own)
    added_row(files, "L", "difference_net_of_placebo", 1.1, 0.4, 1.8)
    added_row(files, "L", "difference_net_of_placebo_thunderstorm", 1.8, 1.0, 2.7)
    added_row(files, "L", "difference_net_of_placebo_low_visibility", 0.6, -0.4, 1.7)
    added_row(files, "L", view.SAME_ERA_NET, -0.09, -1.13, 0.96)
    page_of(files, tmp_path)
    page = Tree((tmp_path / "out/index.html").read_text("utf-8")).root
    load = next(n for n in page.all("article") if n.attrs.get("id") == "load")
    text = " ".join(load.text().split())
    assert f"In quiet months it reads {view.MINUS}0.42" in text
    assert "was +3.1 (2.6 to 3.6) before and +2.2 (1.6 to 2.9) after" in text
    assert "the two busy periods differ by +0.8 (0.1 to 1.5)" in text
    assert "the interval of the difference becomes 0.7 to 2.3" in text
    assert "start of the pandemic, busy minus quiet is +0.8 (0.1 to 1.4)" in text
    assert f"+0.5 ({view.MINUS}0.4 to 1.3) for low visibility alone" in text
    assert "of this comparison it reads" in text
    assert "in quiet months and +0.62 (0.05 to 1.20) as busy minus quiet" in text
    assert "on its own routes and weights, leaves +1.1 (0.4 to 1.8)" in text
    assert "so what remains rests on thunderstorms." in text
    assert "the two sides still differ in calendar time" in text
    assert f"it leaves {view.MINUS}0.1 ({view.MINUS}1.1 to 1.0)" in text
    assert "cannot separate a traffic effect from the pandemic period" in text
    assert text.count("Added check: ") == 3
    # The same limit stands where the claim is first made and where it is repeated.
    opening = next(n for n in page.all("section") if n.attrs.get("id") == "finding")
    first = " ".join(opening.text().split())
    assert "added checks cannot separate a traffic effect from that period" in first
    assert (
        "in quiet months on the routes flown in both periods it reads "
        f"{view.MINUS}0.54 ({view.MINUS}1.04 to"
    ) in first
    assert f"the difference is {view.MINUS}0.1 ({view.MINUS}1.1 to 1.0)" in first
    design = next(n for n in page.all("article") if n.attrs.get("id") == "design")
    assert "Yes by the rule of the plan; the added checks cannot" in design.text()
    # The split tests another pair of periods, so it claims no "holds".
    chart = next(n for n in page.all("article") if n.attrs.get("id") == "sensitivity")
    rows = [[c.text() for c in tr.children] for tr in chart.all("tr")]
    split = next(row for row in rows if row[0] == "Busy, before minus after")
    assert split[1].startswith("Added check: ") and split[-1] == "n/a"
    months = next(row for row in rows if "cluster month" in row[1])
    assert months[6].endswith(" calendar months")


def test_the_joint_reading_needs_an_interval_with_zero(tmp_path: Path) -> None:
    files = fixture_files()
    added_row(files, "L", view.SAME_ERA_NET, 0.9, 0.2, 1.6)
    text = page_of(files, tmp_path)
    assert "cannot separate a traffic effect" not in text
    assert "Is the gap smaller in quiet months? Yes." in text


def test_dependent_weeks_are_stated_with_what_they_do(tmp_path: Path) -> None:
    files = fixture_files()
    assert "would make the intervals too narrow" in page_of(files, tmp_path)
    files["meta"]["clustering"] = {"week_lag1_r": 0.31}
    for test in ("P", "L"):
        week = next(r for r in files["sensitivity"] if r["test"] == test)
        middle, half = week["estimate"], week["ci_hi"] - week["ci_lo"]
        added_row(files, test, "cluster_month", middle, middle - half, middle + half)
    (tmp_path / "again").mkdir()
    text = page_of(files, tmp_path / "again")
    assert (
        "Neighbouring weeks go together (correlation 0.31 for the busy-month gap)"
        in text
    )
    assert "the busy-month gap is 100% wider and that of the busy against quiet" in text


def test_days_of_the_pooled_kinds_get_a_table_once_exported(tmp_path: Path) -> None:
    files = fixture_files()
    files["hubs"]["pooled_days"] = {"registered": False}
    for hub in files["hubs"]["airports"]:
        hub["n_pooled_days"] = 31
        for side, value in (("air", 2.4), ("ground", None)):
            for key in ("estimate", "ci_lo", "ci_hi"):
                hub[f"{side}_day_pooled_{key}"] = value
    text = page_of(files, tmp_path)
    assert "Added check: busy months, the same two gaps on days of" in text
    assert "+2.4 2.4 to 2.4 too few flights n/a 31" in text


def test_a_warning_of_the_data_build_is_counted(tmp_path: Path) -> None:
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    run = json.loads((FIXTURES / "site_receipts/run.json").read_text("utf-8"))
    run["dbt"]["warn"] = 1
    (receipts / "run.json").write_text(json.dumps(run), "utf-8")
    assert build_into(tmp_path / "out", FIXTURES / "site_data", receipts) == 0
    html = (tmp_path / "out/index.html").read_text("utf-8")
    assert "data build steps and tests passed, 1 warning</span>" in html


def test_a_version_of_the_first_question_needs_a_name(tmp_path: Path) -> None:
    files = fixture_files()
    stats = files["original_question"]["stats"]
    stats.append({**stats[0], "variant": "class_standardised"})
    text = page_of(files, tmp_path)
    assert view.late(view.QUESTION_LABELS["class_standardised"]) in text
    stats[-1]["variant"] = "unnamed_version"
    (tmp_path / "again").mkdir()
    with pytest.raises(KeyError, match="unnamed_version"):
        page_of(files, tmp_path / "again")


def test_a_clear_pass_gets_no_comment(tmp_path: Path) -> None:
    assert "passes narrowly" not in page_of(fixture_files(), tmp_path)


def test_every_month_is_in_the_file(site: Path) -> None:
    lines = (site / "monthly-levels.csv").read_text("utf-8").splitlines()
    assert lines[0].startswith("month,airport,")
    airports = {line.split(",")[1] for line in lines[1:]}
    assert len(lines) - 1 == 36 * len(airports)
