#!/usr/bin/env python3
"""PR evidence check: "done means shown working", enforced by CI.

Fails a pull request when its body (see .github/pull_request_template.md):
  1. has no Door line ("Door: two-way" or "Door: one-way (<which>)"),
  2. has an empty or placeholder "Evidence" section, or
  3. touches a screen or component under frontend/ but shows no image,
     Playwright run, or an explicit "Screens: no visible change - <reason>".

Bot PRs (Dependabot, github-actions) are skipped: nobody writes them a body.
Docs-only and .github-only PRs still need a Door line and a short Evidence
section (name the check you ran) but never need a screenshot.

Usage (CI passes the body through a file, never through the shell):
    python scripts/check_pr_evidence.py --body-file body.txt \
        --files-file files.txt --author NAME [--author-type Bot]
Exit 0 = pass or skipped, 1 = fail (reasons printed).

Stdlib only.
"""
from __future__ import annotations

import argparse
import re
import sys

COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
# A heading line. Group 1 = hashes, group 2 = title.
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$", re.M)
# **Door:** two-way / Door: one-way (CI checks in .github) / - Door - two-way
DOOR_RE = re.compile(
    r"^[ \t>*_\-]*door[ \t*_]*:?[ \t*_]*:?[ \t*_]*"
    r"(?P<kind>two-way|one-way)(?P<rest>[^\n]*)$",
    re.I | re.M,
)
PLACEHOLDER_RES = [
    re.compile(r"<fill in[^>]*>", re.I),
    re.compile(r"\b(TODO|TBD|FIXME|XXX)\b"),
    # Pocock's /pr template placeholders, left as shipped.
    re.compile(r"<(screenshot/output/[a-z ]+|diagram, diff-sketch, or tree|"
               r"one-way or two-way)>", re.I),
]
# Words that carry no evidence by themselves.
EMPTY_ANSWERS = {"", "n/a", "na", "none", "-", "tbd", "todo", "tests pass",
                 "tests passed", "see ci", "ci", "n.a."}
MIN_EVIDENCE_CHARS = 40

IMAGE_RES = [
    re.compile(r"!\[[^\]]*\]\([^)\s]+"),                       # ![alt](url)
    re.compile(r"<img\b[^>]*\bsrc=", re.I),                      # <img src=
    re.compile(r"https://github\.com/user-attachments/\S+", re.I),
    re.compile(r"https://\S+\.(?:png|jpe?g|gif|webp)\b", re.I),
    re.compile(r"\bplaywright\b", re.I),
]
SCREENS_OPTOUT_RE = re.compile(
    r"^[ \t>*_\-]*screens[ \t*_]*:[ \t*_]*no visible change[ \t]*[-:–—]"
    r"[ \t]*(?P<why>\S[^\n]*)$",
    re.I | re.M,
)

SCREEN_PREFIXES = ("frontend/app/", "frontend/components/")
SCREEN_EXTS = (".tsx", ".jsx", ".css", ".scss", ".mdx")
NOT_SCREEN_MARKERS = ("/__tests__/", "/__mocks__/", "/e2e/", ".test.", ".spec.",
                      ".stories.")


def strip_comments(text: str) -> str:
    return COMMENT_RE.sub("", text or "")


def is_screen_file(path: str) -> bool:
    p = path.replace("\\", "/")
    if not p.startswith(SCREEN_PREFIXES) or not p.endswith(SCREEN_EXTS):
        return False
    return not any(m in "/" + p for m in NOT_SCREEN_MARKERS)


def evidence_section(body: str) -> str | None:
    """Text under the first 'Evidence' heading, up to the next heading of the
    same or higher level. None when there is no such heading."""
    heads = list(HEADING_RE.finditer(body))
    for i, h in enumerate(heads):
        if h.group(2).strip().strip("*_: ").lower() == "evidence":
            level = len(h.group(1))
            end = len(body)
            for nxt in heads[i + 1:]:
                if len(nxt.group(1)) <= level:
                    end = nxt.start()
                    break
            return body[h.end():end]
    return None


def has_placeholder(text: str) -> bool:
    return any(r.search(text) for r in PLACEHOLDER_RES)


def check(body: str, files: list[str], author: str = "",
          author_type: str = "", head_ref: str = "") -> tuple[bool, list[str]]:
    """Return (ok, messages). ok=True with a 'skipped' message for bots."""
    login = (author or "").lower()
    if (author_type or "").lower() == "bot" or login.endswith("[bot]") \
            or (head_ref or "").startswith("dependabot/"):
        return True, ["Skipped: bot or dependency PR."]

    text = strip_comments(body)
    errors: list[str] = []

    # 1. Door line
    door = DOOR_RE.search(text)
    if not door or has_placeholder(door.group(0)):
        errors.append(
            "No Door line. Add 'Door: two-way' or 'Door: one-way (<which>)'.")
    else:
        rest = door.group("rest")
        if door.group("kind").lower() == "one-way":
            m = re.match(r"\s*\(([^)]*)\)", rest)
            if not m or len(m.group(1).strip()) < 3:
                errors.append(
                    "Door is one-way but does not say which: "
                    "'Door: one-way (<which>)'.")
        elif re.match(r"\s+or\b", rest, re.I):
            errors.append("Door line lists both options; pick one.")

    # 2. Evidence section
    ev = evidence_section(text)
    if ev is None:
        errors.append("No '## Evidence' section.")
    elif has_placeholder(ev):
        errors.append("The Evidence section still has a placeholder "
                      "(<fill in: ...>, TODO, TBD).")
    else:
        # Label-only text (bold lead-ins) and bullets do not count as evidence.
        plain = re.sub(r"\*\*[^*\n]*\*\*", "", ev)
        plain = re.sub(r"[\s\-*>_`:]+", " ", plain).strip()
        if plain.lower() in EMPTY_ANSWERS or len(plain) < MIN_EVIDENCE_CHARS:
            errors.append(
                f"The Evidence section is empty or too short "
                f"(under {MIN_EVIDENCE_CHARS} characters of real text).")

    # 3. Screens
    screen_files = [f for f in files if is_screen_file(f)]
    if screen_files and not (ev is not None and any(r.search(ev) for r in IMAGE_RES)) \
            and not _has_optout(ev):
        shown = ", ".join(screen_files[:3]) + (" ..." if len(screen_files) > 3 else "")
        errors.append(
            f"Screen or component files changed ({shown}) but the Evidence "
            "section has no image, screenshot URL or Playwright run. Add one, "
            "or write 'Screens: no visible change - <reason>'.")

    return (not errors), errors


def _has_optout(ev: str | None) -> bool:
    if not ev:
        return False
    m = SCREENS_OPTOUT_RE.search(ev)
    return bool(m and len(m.group("why").strip()) >= 10)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--body-file", required=True)
    ap.add_argument("--files-file", required=True,
                    help="one changed file path per line")
    ap.add_argument("--author", default="")
    ap.add_argument("--author-type", default="")
    ap.add_argument("--head-ref", default="")
    a = ap.parse_args(argv)
    with open(a.body_file, encoding="utf-8") as f:
        body = f.read()
    with open(a.files_file, encoding="utf-8") as f:
        files = [ln.strip() for ln in f if ln.strip()]
    ok, msgs = check(body, files, a.author, a.author_type, a.head_ref)
    if ok:
        print("PR evidence check passed." if msgs == [] else msgs[0])
        return 0
    print("PR evidence check FAILED:")
    for m in msgs:
        print(f"  - {m}")
    print("\nFix the PR description (it re-checks when you edit it). "
          "Template: .github/pull_request_template.md")
    return 1


if __name__ == "__main__":
    sys.exit(main())
