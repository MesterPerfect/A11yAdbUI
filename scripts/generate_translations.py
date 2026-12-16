#!/usr/bin/env python3
"""Lightweight gettext extraction and PO catalog synchronization script for A11yAdbUI.

Follows standard GNU gettext workflow:
1. Extracts all translatable strings (_("..."), gettext("...")) from src/ and installer.
2. Generates/updates languages/a11yadbui.pot (template).
3. Merges new strings into existing languages/<lang>/a11yadbui.po catalogs without
   overwriting existing translations.
4. Validates placeholder consistency (e.g. {serial}, %s) for all translated strings.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
LANG_DIR = REPO_ROOT / "languages"

# Ensure src is on sys.path to import project translation utilities
sys.path.insert(0, str(SRC_DIR))
from a11yadbui.localization.translator import (  # noqa: E402
    CONTEXT_SEPARATOR,
    load_po_catalog,
)

PLACEHOLDER_REGEX = re.compile(r"\{([a-zA-Z0-9_]+(?::[0-9a-zA-Z_.]+)?)\}|(%[sd])")

# Plural-Forms headers per language (must match rules known to the translator).
PLURAL_FORMS = {
    "en": "nplurals=2; plural=(n != 1);",
    "ar": (
        "nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : "
        "n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);"
    ),
}
DEFAULT_PLURAL_FORMS = "nplurals=2; plural=(n != 1);"


def nplurals_for(lang_code: str) -> int:
    header = PLURAL_FORMS.get(lang_code, DEFAULT_PLURAL_FORMS)
    match = re.search(r"nplurals\s*=\s*(\d+)", header)
    return int(match.group(1)) if match else 2


def _split_key(key: str) -> tuple[str | None, str]:
    """Split a catalog key into (msgctxt, msgid)."""
    if CONTEXT_SEPARATOR in key:
        context, msgid = key.split(CONTEXT_SEPARATOR, 1)
        return context, msgid
    return None, key


INSTALLER_MESSAGES = [
    "Create a desktop shortcut",
    "Create a Start Menu folder",
    "Open Application Directory",
    "Launch A11yAdbUI",
    "Visit A11yAdbUI website",
    "Remove A11yAdbUI settings and user data",
    "Are you sure you want to completely remove A11yAdbUI and all of its components?",
]


def extract_placeholders(text: str) -> set[str]:
    """Extract formatting placeholders (e.g. {count}, {time:.2f}, %s) from a string."""
    matches = PLACEHOLDER_REGEX.findall(text)
    placeholders: set[str] = set()
    for m in matches:
        if m[0]:
            base_key = m[0].split(":")[0]
            placeholders.add(base_key)
        elif m[1]:
            placeholders.add(m[1])
    return placeholders


def escape_str(s: str) -> str:
    """Escape string content for PO/POT file formatting."""
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format_field(keyword: str, value: str) -> list[str]:
    """Format one PO keyword/value pair, splitting multi-line values."""
    if "\n" not in value:
        return [f'{keyword} "{escape_str(value)}"']
    lines = [f'{keyword} ""']
    parts = value.split("\n")
    for i, part in enumerate(parts):
        suffix = "\\n" if i < len(parts) - 1 else ""
        lines.append(f'"{escape_str(part)}{suffix}"')
    return lines


def format_po_entry(
    msgid: str,
    msgstr: str = "",
    references: list[str] | None = None,
    comments: list[str] | None = None,
    *,
    context: str | None = None,
    msgid_plural: str | None = None,
    plural_msgstrs: list[str] | None = None,
) -> str:
    """Format a single gettext PO/POT entry (optionally with context and plural forms)."""
    lines: list[str] = []

    if comments:
        for c in comments:
            lines.append(f"# {c}")

    if references:
        lines.append("#: " + " ".join(references))

    if context is not None:
        lines.extend(_format_field("msgctxt", context))
    lines.extend(_format_field("msgid", msgid))

    if msgid_plural is not None:
        lines.extend(_format_field("msgid_plural", msgid_plural))
        for index, form in enumerate(plural_msgstrs or ["", ""]):
            lines.extend(_format_field(f"msgstr[{index}]", form))
    else:
        lines.extend(_format_field("msgstr", msgstr))

    return "\n".join(lines)


def _str_arg(node: ast.Call, index: int) -> str | None:
    if len(node.args) > index:
        arg = node.args[index]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value
    return None


def _func_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def extract_strings_from_code() -> tuple[dict[str, list[str]], dict[str, tuple[str, list[str]]]]:
    """Scan src/ with the AST and extract translatable strings.

    Returns:
        (strings, plurals): ``strings`` maps catalog keys (msgid, or
        ``context + CONTEXT_SEPARATOR + msgid`` for pgettext) to source references;
        ``plurals`` maps a singular msgid to ``(msgid_plural, references)``.
    """
    all_strings: dict[str, list[str]] = {}
    plurals: dict[str, tuple[str, list[str]]] = {}

    for py_file in sorted(SRC_DIR.rglob("*.py")):
        try:
            content = py_file.read_text(encoding="utf-8")
            tree = ast.parse(content, filename=str(py_file))
        except (SyntaxError, UnicodeDecodeError) as err:
            print(f"[WARNING] Failed to parse {py_file}: {err}")
            continue

        rel_path = py_file.relative_to(REPO_ROOT).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _func_name(node)
            ref = f"{rel_path}:{node.lineno}"
            if name in ("_", "gettext"):
                val = _str_arg(node, 0)
                if val is not None:
                    all_strings.setdefault(val, []).append(ref)
            elif name == "pgettext":
                context, val = _str_arg(node, 0), _str_arg(node, 1)
                if context is not None and val is not None:
                    key = f"{context}{CONTEXT_SEPARATOR}{val}"
                    all_strings.setdefault(key, []).append(ref)
            elif name == "ngettext":
                singular, plural = _str_arg(node, 0), _str_arg(node, 1)
                if singular is not None and plural is not None:
                    _, refs = plurals.setdefault(singular, (plural, []))
                    refs.append(ref)

    # Include installer strings
    for s in INSTALLER_MESSAGES:
        all_strings.setdefault(s, ["installer/A11yAdbUI.iss:1"])

    return all_strings, plurals


def update_pot_file(
    pot_path: Path,
    strings: dict[str, list[str]],
    plurals: dict[str, tuple[str, list[str]]],
) -> None:
    """Generate the template languages/a11yadbui.pot file."""
    lines: list[str] = [
        "# A11yAdbUI Translation Template",
        "# Copyright (C) 2026 tecwindow & A11yAdbUI Contributors",
        "# This file is distributed under the GNU GPLv3 license.",
        'msgid ""',
        'msgstr ""',
        '"Project-Id-Version: A11yAdbUI 1.0.0\\n"',
        '"Report-Msgid-Bugs-To: https://github.com/tecwindow/A11yAdbUI/issues\\n"',
        '"MIME-Version: 1.0\\n"',
        '"Content-Type: text/plain; charset=UTF-8\\n"',
        '"Content-Transfer-Encoding: 8bit\\n"',
        "",
    ]

    for key, refs in sorted(strings.items()):
        context, msgid = _split_key(key)
        lines.append(format_po_entry(msgid=msgid, msgstr="", references=refs, context=context))
        lines.append("")

    for singular, (plural, refs) in sorted(plurals.items()):
        lines.append(
            format_po_entry(
                msgid=singular,
                references=refs,
                msgid_plural=plural,
                plural_msgstrs=["", ""],
            )
        )
        lines.append("")

    pot_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Updated POT template: {pot_path.name} ({len(strings) + len(plurals)} entries)")


def sync_po_file(
    po_path: Path,
    lang_code: str,
    lang_name: str,
    strings: dict[str, list[str]],
    plurals: dict[str, tuple[str, list[str]]] | None = None,
) -> None:
    """Merge newly extracted strings into an existing PO file, preserving translations."""
    plurals = plurals or {}
    existing_translations: dict[str, str] = {}
    existing_plurals: dict[str, list[str]] = {}
    if po_path.is_file():
        catalog = load_po_catalog(po_path)
        existing_translations = catalog.messages
        existing_plurals = catalog.plurals

    translated_count = 0
    untranslated_count = 0

    lines: list[str] = [
        f"# A11yAdbUI {lang_name} Translation Catalog",
        "# Copyright (C) 2026 tecwindow & A11yAdbUI Contributors",
        "# This file is distributed under the GNU GPLv3 license.",
        'msgid ""',
        'msgstr ""',
        '"Project-Id-Version: A11yAdbUI 1.0.0\\n"',
        '"Report-Msgid-Bugs-To: https://github.com/tecwindow/A11yAdbUI/issues\\n"',
        f'"Language: {lang_code}\\n"',
        f'"Plural-Forms: {PLURAL_FORMS.get(lang_code, DEFAULT_PLURAL_FORMS)}\\n"',
        '"MIME-Version: 1.0\\n"',
        '"Content-Type: text/plain; charset=UTF-8\\n"',
        '"Content-Transfer-Encoding: 8bit\\n"',
        "",
    ]

    for key, refs in sorted(strings.items()):
        context, msgid = _split_key(key)
        if lang_code == "en":
            msgstr = msgid
            translated_count += 1
        else:
            msgstr = existing_translations.get(key, "")
            if msgstr:
                translated_count += 1
                # Validate placeholder consistency
                id_ph = extract_placeholders(msgid)
                str_ph = extract_placeholders(msgstr)
                if id_ph != str_ph:
                    print(
                        f"[ERROR] [{lang_code}] Placeholder mismatch for {msgid!r}:\n"
                        f"  Expected: {id_ph}\n"
                        f"  Got:      {str_ph}"
                    )
                    sys.exit(1)
            else:
                untranslated_count += 1

        lines.append(
            format_po_entry(msgid=msgid, msgstr=msgstr, references=refs, context=context)
        )
        lines.append("")

    count = nplurals_for(lang_code)
    for singular, (plural, refs) in sorted(plurals.items()):
        if lang_code == "en":
            forms = [singular, plural]
        else:
            forms = list(existing_plurals.get(singular, []))
            forms = (forms + [""] * count)[:count]
        if all(form.strip() for form in forms):
            translated_count += 1
            expected = extract_placeholders(singular) | extract_placeholders(plural)
            for form in forms:
                if extract_placeholders(form) - expected:
                    print(f"[ERROR] [{lang_code}] Unknown placeholder in plural of {singular!r}")
                    sys.exit(1)
        else:
            untranslated_count += 1
        lines.append(
            format_po_entry(
                msgid=singular, references=refs, msgid_plural=plural, plural_msgstrs=forms
            )
        )
        lines.append("")

    total = len(strings) + len(plurals)
    po_path.parent.mkdir(parents=True, exist_ok=True)
    po_path.write_text("\n".join(lines), encoding="utf-8")

    pct = (translated_count / total * 100) if total else 100.0
    status = f"{translated_count}/{total} ({pct:.1f}%)"
    if untranslated_count > 0:
        status += f" - {untranslated_count} untranslated"
    print(f"Synced [{lang_code}] catalog: {po_path.relative_to(REPO_ROOT)} [{status}]")


def main() -> None:
    """Extract code strings and synchronize all language catalogs."""
    print("Extracting strings from source files...")
    strings, plurals = extract_strings_from_code()
    print(f"Total unique strings extracted: {len(strings)} (+{len(plurals)} plural entries)")

    pot_path = LANG_DIR / "a11yadbui.pot"
    update_pot_file(pot_path, strings, plurals)

    # Sync English catalog
    sync_po_file(LANG_DIR / "en" / "a11yadbui.po", "en", "English", strings, plurals)

    # Sync all other language catalogs found in languages/
    for lang_subdir in sorted(LANG_DIR.iterdir()):
        if lang_subdir.is_dir() and lang_subdir.name != "en":
            lang_code = lang_subdir.name
            po_file = lang_subdir / "a11yadbui.po"
            lang_name = "Arabic" if lang_code == "ar" else lang_code.capitalize()
            sync_po_file(po_file, lang_code, lang_name, strings, plurals)


if __name__ == "__main__":
    main()
