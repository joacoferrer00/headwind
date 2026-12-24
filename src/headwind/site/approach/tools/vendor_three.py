"""Vendor three.js for the approach page.

three 0.188 ships its ES module build unminified and split in two files
(three.module.js imports ./three.core.js), 2.2 MB together. This script copies both
into vendor/ with comments and insignificant whitespace removed, which brings them
under the page budget. No identifier is renamed and no statement is reordered, so
the output stays readable and diffable against upstream. The licence header of each
file is kept and LICENSE is copied beside them.

Usage:
    python tools/vendor_three.py <path to node_modules/three>

Standard library only. Line breaks are preserved wherever the source had one, so
automatic semicolon insertion behaves exactly as upstream.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

BUILD_FILES = ("three.core.js", "three.module.js")
WORD = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_$")
# A slash after one of these starts a regular expression, anything else divides.
REGEX_AFTER_CHAR = set("(,=:[!&|?{};+-*%<>~^}")
REGEX_AFTER_WORD = {
    "return",
    "typeof",
    "instanceof",
    "in",
    "of",
    "new",
    "delete",
    "void",
    "throw",
    "case",
    "do",
    "else",
    "yield",
    "await",
}


def _needs_space(prev: str, nxt: str) -> bool:
    """True when dropping the blank between two code characters changes meaning."""
    if prev in WORD and nxt in WORD:
        return True
    if prev in "+-" and nxt == prev:  # a + +b, a - -b
        return True
    if prev == "/" and nxt == "/":  # a / /re/
        return True
    return prev.isdigit() and nxt == "."  # 1 .toFixed()


def _last_word(out: list[str]) -> str:
    chars: list[str] = []
    for piece in reversed(out):
        if len(piece) == 1 and piece in WORD:
            chars.append(piece)
        else:
            break
    return "".join(reversed(chars))


def strip(source: str) -> str:
    """Return `source` without comments and without insignificant whitespace."""
    out: list[str] = []  # code is appended one character at a time
    n = len(source)
    i = 0
    # Each open template literal pushes the brace depth of its current ${ } hole,
    # or -1 while the scanner is in the literal text itself.
    templates: list[int] = []
    pending = ""  # "", " " or "\n": whitespace seen since the last code character
    first_comment = True

    def emit(text: str) -> None:
        nonlocal pending
        if pending and out:
            prev = out[-1][-1]
            if pending == "\n":
                out.append("\n")
            elif _needs_space(prev, text[0]):
                out.append(" ")
        pending = ""
        out.append(text)

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        if templates and templates[-1] == -1:  # inside template literal text
            if ch == "\\":
                out.append(source[i : i + 2])
                i += 2
            elif ch == "`":
                out.append(ch)
                templates.pop()
                i += 1
            elif ch == "$" and nxt == "{":
                out.append("${")
                templates[-1] = 0
                i += 2
            else:
                out.append(ch)
                i += 1
            continue

        if ch in " \t\r\n":
            if ch == "\n":
                pending = "\n"
            elif not pending:
                pending = " "
            i += 1
        elif ch == "/" and nxt == "/":
            end = source.find("\n", i)
            i = n if end == -1 else end
        elif ch == "/" and nxt == "*":
            end = source.find("*/", i + 2)
            end = n if end == -1 else end + 2
            comment = source[i:end]
            if first_comment and "@license" in comment:
                emit(comment)
                pending = "\n"
            elif "\n" in comment:
                pending = "\n"
            elif not pending:
                pending = " "
            first_comment = False
            i = end
        elif ch in "'\"":
            j = i + 1
            while source[j] != ch:
                j += 2 if source[j] == "\\" else 1
            emit(source[i : j + 1])
            i = j + 1
        elif ch == "`":
            emit(ch)
            templates.append(-1)
            i += 1
        elif ch == "/":
            prev = out[-1][-1] if out else "("
            is_regex = prev in REGEX_AFTER_CHAR or (
                prev in WORD and _last_word(out) in REGEX_AFTER_WORD
            )
            if not is_regex:
                emit(ch)
                i += 1
                continue
            j = i + 1
            in_class = False
            while source[j] != "/" or in_class:
                if source[j] == "\\":
                    j += 1
                elif source[j] == "[":
                    in_class = True
                elif source[j] == "]":
                    in_class = False
                j += 1
            j += 1
            while source[j] in WORD:  # flags
                j += 1
            emit(source[i:j])
            i = j
        else:
            if templates:
                if ch == "{":
                    templates[-1] += 1
                elif ch == "}":
                    if templates[-1] == 0:
                        templates[-1] = -1
                    else:
                        templates[-1] -= 1
            emit(ch)
            i += 1

    return "".join(out) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    package = Path(argv[1])
    vendor = Path(__file__).resolve().parent.parent / "vendor"
    vendor.mkdir(exist_ok=True)
    version = json.loads((package / "package.json").read_text(encoding="utf-8"))[
        "version"
    ]
    for name in BUILD_FILES:
        source = (package / "build" / name).read_text(encoding="utf-8")
        stripped = strip(source)
        (vendor / name).write_text(stripped, encoding="utf-8", newline="\n")
        print(f"{name}: {len(source.encode())} -> {len(stripped.encode())} bytes")
    shutil.copyfile(package / "LICENSE", vendor / "LICENSE")
    (vendor / "VERSION").write_text(f"three@{version}\n", encoding="utf-8")
    print(f"three@{version} vendored into {vendor}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
