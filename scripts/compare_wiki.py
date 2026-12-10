#!/usr/bin/env python3
"""SSOT.md §6.4 Rebuild — 두 위키의 frontmatter(기계가 읽는 진실)를 비교한다.

사용:  python scripts/compare_wiki.py <이전 wiki 폴더> <새 wiki 폴더>
엔티티는 id, 나머지 페이지는 wiki/ 기준 경로로 짝짓는다.
ingested_at 처럼 작업 시점에 따라 달라지는 필드는 비교하지 않는다.
종료 코드: 0 = 의미 차이 없음, 1 = 차이 있음.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wikilib import parse_page  # noqa: E402

IGNORE = {"ingested_at"}


def load(wiki: Path):
    out = {}
    for p in sorted(wiki.rglob("*.md")):
        pg = parse_page(p, wiki)
        if pg.rel in ("log.md",):
            continue
        fm = {k: v for k, v in (pg.fm or {}).items() if k not in IGNORE}
        key = fm.get("id") or pg.rel
        out[key] = (pg.rel, fm)
    return out


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    old, new = load(Path(sys.argv[1])), load(Path(sys.argv[2]))
    diffs = []
    for k in sorted(set(old) - set(new)):
        diffs.append(f"- 사라짐: {k} ({old[k][0]})")
    for k in sorted(set(new) - set(old)):
        diffs.append(f"+ 새로 생김: {k} ({new[k][0]})")
    for k in sorted(set(old) & set(new)):
        (orel, ofm), (nrel, nfm) = old[k], new[k]
        if orel != nrel:
            diffs.append(f"~ {k}: 파일명 {orel} → {nrel}")
        for f in sorted(set(ofm) | set(nfm)):
            if ofm.get(f) != nfm.get(f):
                diffs.append(f"~ {k}.{f}: {ofm.get(f)!r} → {nfm.get(f)!r}")
    if diffs:
        print("\n".join(diffs))
        print(f"\nrebuild 차이 {len(diffs)}건 — 사람에게 보고하세요.")
        sys.exit(1)
    print("rebuild 결과가 기존 위키와 의미상 같습니다 (frontmatter 기준).")


if __name__ == "__main__":
    main()
