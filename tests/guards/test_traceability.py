"""Every number on the page can be traced to a file, a key and its producer.

Contract: ``headwind.export.TRACE`` maps a placeholder name to
``(file, key, producer)``. It covers every placeholder of the registered
headlines and every variable a site template reads. A variable that carries no
number is listed in ``headwind.site.build.STRUCTURAL`` instead.
"""

from __future__ import annotations

import json
import string
import tomllib
from pathlib import Path
from typing import Any

import jinja2
from jinja2 import meta

from headwind.checks.export_guard import data_dir, objects
from headwind.export import TRACE
from headwind.site import build

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "src" / "headwind" / "site" / "templates"


def _headline_placeholders() -> set[str]:
    text = (ROOT / "analysis" / "prereg.toml").read_text(encoding="utf-8")
    fields: set[str] = set()
    for table in objects(tomllib.loads(text)["headlines"]):
        for value in table.values():
            if isinstance(value, str):
                parsed = string.Formatter().parse(value)
                fields |= {field for _, field, _, _ in parsed if field}
    return fields


def test_every_headline_placeholder_is_traced() -> None:
    assert _headline_placeholders() - set(TRACE) == set()


def test_every_entry_names_a_file_a_key_and_a_producer() -> None:
    for name, (file, key, producer) in TRACE.items():
        assert file.endswith(".json"), name
        assert key and producer, name
        payload: Any = json.loads((data_dir() / file).read_text(encoding="utf-8"))
        last = key.split(".")[-1]
        assert any(last in row for row in objects(payload)), f"{name}: {key}"


def test_every_template_variable_is_traced() -> None:
    templates = sorted(path for path in TEMPLATES.rglob("*") if path.is_file())
    assert templates
    known = set(TRACE) | set(build.STRUCTURAL)
    environment = jinja2.Environment()
    unknown: dict[str, list[str]] = {}
    for path in templates:
        parsed = environment.parse(path.read_text(encoding="utf-8"))
        names = meta.find_undeclared_variables(parsed) - set(environment.globals)
        if names - known:
            unknown[path.name] = sorted(names - known)
    assert unknown == {}
