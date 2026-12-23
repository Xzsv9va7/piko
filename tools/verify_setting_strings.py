#!/usr/bin/env python3
"""Verify that every string resource referenced by patch settings exists.

Born from the 2026-12-23 dev.4 startup crash: the explore-tabs patch still
used the old prefix form settingStrings("piko_newx_explore_tabs") after
upstream changed settingStrings to take the title resource name directly.
The name piko_newx_explore_tabs does not exist as a resource, so
SettingsRegistry validation crashed X at startup. Compilation cannot catch
this; this script can.

Checks, for every patch source under patches/src/main:
  - settingStrings("TITLE"[, summary = "SUMMARY"]) resource names
  - choice("key", "RESOURCE") resource names
against the default (English) string resources in
patches/src/main/resources/addresources/values/**/strings.xml.
A referenced name missing from the default resources fails the check.
Names missing only from values-ja-rJP are reported as warnings (Android
falls back to the default resources; no crash).

Usage:
  python3 tools/verify_setting_strings.py
  python3 tools/verify_setting_strings.py --report REPORT.md \
      --bundle path/to/patches.mpp --range OLD..NEW

The report mode additionally records the bundle SHA-256, the current git
HEAD, the synced upstream range, and one upstream usage example for each
app.crimera.* API the explore-tabs patch imports, so a delivered bundle
can be tied to the verification that was actually run.
"""

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATCH_SRC = ROOT / "patches" / "src" / "main"
ADDRESOURCES = PATCH_SRC / "resources" / "addresources"
EXPLORE_PATCH = (
    PATCH_SRC
    / "kotlin/app/crimera/patches/newx/timeline/explore/CustomizeExploreTabsPatch.kt"
)

SETTING_STRINGS_RE = re.compile(
    r'settingStrings\(\s*"([^"]+)"(?:\s*,\s*summary\s*=\s*"([^"]+)")?'
)
CHOICE_RE = re.compile(r'\bchoice\(\s*"[^"]+"\s*,\s*"([^"]+)"')
STRING_NAME_RE = re.compile(r'<string\s+name="([^"]+)"')
IMPORT_RE = re.compile(r"^import\s+(app\.crimera\.[\w.]+)", re.MULTILINE)


def resource_names(values_dir: Path) -> set[str]:
    names: set[str] = set()
    for xml in values_dir.rglob("strings.xml"):
        names.update(STRING_NAME_RE.findall(xml.read_text(encoding="utf-8")))
    return names


def referenced_names() -> list[tuple[Path, int, str, str]]:
    """(file, line, kind, resource name) for every settings reference."""
    refs = []
    for kt in sorted(PATCH_SRC.rglob("*.kt")):
        text = kt.read_text(encoding="utf-8")
        for match in SETTING_STRINGS_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            refs.append((kt, line, "settingStrings title", match.group(1)))
            if match.group(2):
                refs.append((kt, line, "settingStrings summary", match.group(2)))
        for match in CHOICE_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            refs.append((kt, line, "choice", match.group(1)))
    return refs


def check() -> tuple[list[str], list[str], int]:
    english = resource_names(ADDRESOURCES / "values")
    japanese = resource_names(ADDRESOURCES / "values-ja-rJP")
    refs = referenced_names()
    failures, warnings = [], []
    for path, line, kind, name in refs:
        rel = path.relative_to(ROOT)
        if name not in english:
            failures.append(f"{rel}:{line}: {kind} references missing resource '{name}'")
        elif name not in japanese:
            warnings.append(f"{rel}:{line}: {kind} '{name}' has no Japanese translation")
    return failures, warnings, len(refs)


def api_usage_examples() -> list[tuple[str, str]]:
    """One upstream usage example per app.crimera.* import of the explore patch."""
    imports = IMPORT_RE.findall(EXPLORE_PATCH.read_text(encoding="utf-8"))
    examples = []
    sources = [
        kt for kt in sorted(PATCH_SRC.rglob("*.kt")) if kt != EXPLORE_PATCH
    ]
    texts = {kt: kt.read_text(encoding="utf-8") for kt in sources}
    for imp in imports:
        symbol = imp.rsplit(".", 1)[-1]
        example = "no other usage found"
        for kt, text in texts.items():
            if f"import {imp}" in text:
                example = str(kt.relative_to(ROOT))
                break
        examples.append((f"{imp} ({symbol})", example))
    return examples


def git_head() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="write a verification report")
    parser.add_argument("--bundle", type=Path, help="bundle the report is tied to")
    parser.add_argument("--range", default="", help="upstream commit range synced")
    args = parser.parse_args()

    failures, warnings, ref_count = check()
    for warning in warnings:
        print(f"warning: {warning}")
    if failures:
        print(f"FAIL: {len(failures)} missing string resource(s):", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        return 1
    print(
        f"OK: {ref_count} settings string references resolve "
        f"({len(warnings)} without Japanese translation)"
    )

    if args.report:
        bundle_sha = ""
        if args.bundle and args.bundle.exists():
            bundle_sha = hashlib.sha256(args.bundle.read_bytes()).hexdigest()
        lines = [
            "# Verification report",
            "",
            f"- git HEAD: {git_head()}",
            f"- upstream range synced: {args.range or '(not recorded)'}",
            f"- bundle: {args.bundle.name if args.bundle else '(none)'}",
            f"- bundle SHA-256: {bundle_sha or '(none)'}",
            f"- setting string references checked: {ref_count}, "
            f"missing: 0, without Japanese translation: {len(warnings)}",
            "",
            "## Explore patch API usage vs upstream examples",
            "",
        ]
        for api, example in api_usage_examples():
            lines.append(f"- {api} — upstream example: {example}")
        lines += [
            "",
            "Unverified by this report: on-device launch and patch application.",
            "",
        ]
        args.report.write_text("\n".join(lines), encoding="utf-8")
        print(f"report written: {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
