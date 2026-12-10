#!/usr/bin/env python3
"""SSOT.md §6.3 Lint 중 기계적으로 판정할 수 있는 항목을 보고한다.

사용:  python scripts/lint.py [--root DIR] [--today YYYY-MM-DD]
보고만 하고 아무 파일도 바꾸지 않는다. 종료 코드는 항상 0 (보고 전용).
의미 판단이 필요한 항목(같은 주제의 모순되는 결정, '현재 상태' 문장의 정확성)은
'검토 후보'로만 내놓고, 판단은 /lint 를 실행하는 LLM 과 사람이 한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wikilib import Repo, as_list, find_root, raw_date  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--today", default=dt.date.today().isoformat())
    a = ap.parse_args()
    root = (a.root or find_root(Path(__file__).resolve().parent)).resolve()
    repo = Repo.load(root)
    today = a.today

    ent = {k: p.fm for k, p in repo.entities.items() if p.fm}
    out: dict[str, list[str]] = {}

    def add(sec, line):
        out.setdefault(sec, []).append(line)

    for eid, fm in sorted(ent.items()):
        t = fm.get("type")
        if t == "action" and fm.get("status") == "open":
            due = fm.get("due")
            if due and str(due) < today:
                add("기한이 지난 open 액션", f"{eid} {fm.get('title')} — 담당 {fm.get('owner') or '없음'}, 기한 {due}")
            if not fm.get("owner"):
                add("담당자 없는 액션", f"{eid} {fm.get('title')}")
        if t == "question" and fm.get("status") == "open":
            n = len(as_list(fm.get("discussed_in")))
            if n >= 3:
                add("3회 이상 논의됐는데 open 인 안건", f"{eid} {fm.get('title')} — {n}회")
        if t in ("decision", "action", "question") and not as_list(fm.get("topics")):
            add("어느 주제에도 속하지 않는 엔티티", f"{eid} {fm.get('title')}")

    # 같은 주제에 decided 결정이 여럿 → 모순 여부 검토 후보
    by_topic: dict[str, list[str]] = {}
    for eid, fm in ent.items():
        if fm.get("type") == "decision" and fm.get("status") == "decided":
            for t in as_list(fm.get("topics")):
                by_topic.setdefault(t, []).append(eid)
    for t, ids in sorted(by_topic.items()):
        if len(ids) > 1:
            add("검토 후보: 같은 주제의 decided 결정 (모순 여부는 사람·LLM 판단)",
                f"{t}: " + ", ".join(f"{i} {ent[i].get('title')}" for i in sorted(ids)))

    # ingest 대기 원본과 날짜 순서
    ingested = repo.meeting_pages()
    last = max((str(p.fm.get("date")) for p in ingested.values() if p.fm and p.fm.get("date")), default=None)
    pending = sorted((rf for rf in repo.raw.values() if rf.stem not in ingested),
                     key=lambda rf: rf.stem)
    for rf in pending:
        d = raw_date(rf.stem) or "?"
        tag = ""
        if last and d != "?" and d < last:
            tag = f"  ← 이미 ingest 된 최신 회의({last})보다 이름 → rebuild 제안"
        add("ingest 대기 원본 (날짜순)", f"{rf.rel}{tag}")

    if not out:
        print(f"lint: 보고할 항목 없음 (기준일 {today})")
        return
    print(f"lint 보고 (기준일 {today})")
    for sec, lines in out.items():
        print(f"\n## {sec} ({len(lines)})")
        for line in lines:
            print(f"- {line}")


if __name__ == "__main__":
    main()
