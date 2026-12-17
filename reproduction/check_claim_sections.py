"""Optional section-placement check for the 33 reviewed v0.2 claim blocks."""
import argparse
from pathlib import Path
import re
import sys

from .verify_research_registry import ROOT, load, validate

PAPER = "docs/LogiStream_Paper_v02_ja.md"
# These exact number/title pairs were reviewed against the public v0.2 paper.
# Number prefixes provide the ancestry; no line numbers are pinned.
TITLES = {
    "1": "序論",
    "1.3": "ロジバンの選定根拠と研究上の位置付け",
    "3": "アーキテクチャと設計契約",
    "3.1": "受入済み経路と研究候補",
    "8": "P軸：永続記憶、認識論的状態、計算制御",
    "8.5": "認識論的信頼・生成的知識・適応的整理（研究提案）",
    "8.6": "異種記憶と候補の選択（研究提案）",
    "10": "予備数値実験（実施済み）",
    "10.19": "強い直接探索との比較・等容量の役割比較",
    "10.20": "反復推論の探索的・確証的評価",
    "10.21": "外部入力と継続知識",
    "11": "本格評価計画（全規模の評価は未実施）",
    "11.2": "データとタスク",
    "11.2.1": "共通言語としての効果の要因分離（未実施の追加評価計画）",
}
CLAIMS_BY_SECTION = {
    "1": ("LS-POLICY", "LS-CENTRAL"),
    "1.3": ("LS-LOJBAN-SELECTION", "LS-INPUT-EQUIVALENCE"),
    "3.1": ("LS-DIRECT",),
    "8.5": ("LS-PGEM", "LS-GKR", "LS-AMC"),
    "8.6": ("LS-HME", "LS-HME-E", "LS-HME-ROUTER", "LS-HME-R", "LS-HME-A", "LS-HME-W"),
    "10.19": ("LS-FRONTIER", "LS-ROLE"),
    "10.20": ("LS-STAGEA", "LS-CD", "LS-DEPTH", "LS-DEEPEN"),
    "10.21": ("LS-TRANSFER", "LS-REVISION", "LS-POINT", "LS-CUTS", "LS-ENVO", "LS-ROWS",
              "LS-VROWS", "LS-ADMIT", "LS-DELTA", "LS-BINDING", "LS-ORDER", "LS-ORDER-REP"),
    "11.2.1": ("LS-LOJBAN-EFFECT",),
}
ANCHOR = re.compile(r'<a id="(LS-[A-Z0-9-]+)"></a>')
HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*))?")
NUMBERED = re.compile(r"([1-9][0-9]*(?:\.[1-9][0-9]*)*\.?)[ \t]+(.+)")

def ancestry(number):
    nums = number.split(".")
    return tuple(".".join(nums[:i]) for i in range(1, len(nums) + 1))


def check_sections(paper, ids):
    expected = {claim: sec for sec, claims in CLAIMS_BY_SECTION.items() for claim in claims}
    if len(expected) != 33 or set(expected) != set(ids):
        raise ValueError("CLAIM_SCOPE: expected the 33 reviewed v0.2 claim IDs")
    sections, found, current = {}, {}, ()
    fence, comment, claim_heading_line = None, False, -1
    lines = paper.splitlines()
    for i, line in enumerate(lines):
        if fence:
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + r"{%s,}[ \t]*" % len(fence), line):
                fence = None
            continue
        if comment or line.lstrip().startswith("<!--"):
            comment = "-->" not in line
            continue
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if opening:
            fence = opening[1]
            continue
        anchor = ANCHOR.fullmatch(line)
        if anchor:
            claim = anchor[1]
            if claim not in expected or claim in found:
                raise ValueError(f"CLAIM_ANCHOR: {claim}")
            if i+1 >= len(lines) or not re.fullmatch(r"### " + re.escape(claim) + r" — [A-Z]+", lines[i+1]):
                raise ValueError(f"CLAIM_HEADING: {claim}")
            found[claim] = current
            claim_heading_line = i + 1
            continue
        h = HEADING.fullmatch(line)
        if not h:
            continue
        if i == claim_heading_line:
            continue
        heading_text = (h[2] or "").rstrip(" \t")
        n = NUMBERED.fullmatch(heading_text)
        if not n:
            if re.match(r"^[0-9]", heading_text):
                raise ValueError(f"SECTION_SYNTAX: line {i+1}")
            # An ordinary ATX boundary also closes the numbered section,
            # even when its title is empty or starts with LS-.
            current = current[:len(h[1])-1]
            continue
        number = n[1].removesuffix(".")
        parts = ancestry(number)
        if (len(parts) > 1 and n[1].endswith(".")) or (number in TITLES and len(h[1]) != len(parts)):
            raise ValueError(f"SECTION_LEVEL: {n[1]}")
        if number in sections or current[:len(parts)-1] != parts[:-1]:
            raise ValueError(f"SECTION_DUPLICATE_OR_ANCESTOR: {number}")
        sections[number] = n[2]
        current = parts
    if fence or comment:
        raise ValueError("SECTION_UNCLOSED_LITERAL")
    for number, title in TITLES.items():
        if sections.get(number) != title:
            raise ValueError(f"SECTION_NAME: {number}")
    for claim, number in expected.items():
        want = ancestry(number)
        if claim not in found:
            raise ValueError(f"CLAIM_ANCHOR: missing {claim}")
        if found[claim] != want:
            actual = found[claim][-1] if found[claim] else "none"
            raise ValueError(f"CLAIM_SECTION: {claim}: expected {number}, found {actual}")
    return len(found)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        data = load(args.root)
        validate(args.root, data)
        mapping = data["paper_mapping"]
        if any(r["path"] != PAPER for r in mapping):
            raise ValueError("CLAIM_SCOPE: expected the public v0.2 manuscript")
        count = check_sections((args.root / PAPER).read_text(encoding="utf-8"),
                               [r["claim"] for r in mapping])
    except (ValueError, TypeError, KeyError, OSError, RecursionError) as exc:
        print(f"claim sections FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"claim sections PASS: {count} reviewed v0.2 claim placements")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
