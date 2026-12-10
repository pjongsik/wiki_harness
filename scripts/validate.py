#!/usr/bin/env python3
"""SSOT.md §7 강제 장치 — 상태층(wiki/)과 근거층(raw/)을 검사한다.

사용:  python scripts/validate.py [--root DIR] [--no-git] [--quiet]
종료 코드: 0 = 통과, 1 = 오류 있음.  경고(warn)는 통과를 막지 않는다.

이 스크립트는 아무 파일도 바꾸지 않는다.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wikilib import (  # noqa: E402
    DATE_RE, ID_RE, RAW_NAME_RE, WIKILINK_RE, Repo, as_list, find_root,
    footnotes, id_of_link, sections, strip_code,
)

NULLABLE = object()

SCHEMAS = {
    "decision": {
        "dir": "decisions", "prefix": "D",
        "required": ["id", "type", "title", "status", "decided_in", "supersedes",
                     "superseded_by", "topics", "sources"],
        "optional": ["decided_by", "project"],
        "status": {"proposed", "decided", "superseded", "reverted"},
    },
    "action": {
        "dir": "actions", "prefix": "A",
        "required": ["id", "type", "title", "status", "owner", "due", "created_in",
                     "closed_in", "related_decisions", "topics", "sources"],
        "optional": ["project"],
        "status": {"open", "done", "dropped"},
    },
    "question": {
        "dir": "questions", "prefix": "Q",
        "required": ["id", "type", "title", "status", "raised_in", "discussed_in",
                     "resolved_by", "topics", "sources"],
        "optional": ["project"],
        "status": {"open", "resolved", "dropped"},
    },
    "topic": {
        "dir": "topics",
        "required": ["type", "title", "status", "updated_by"],
        "optional": ["project"],
        "status": {"active", "closed"},
    },
    "meeting": {
        "dir": "meetings",
        "required": ["type", "raw", "date", "attendees", "created", "updated", "ingested_at"],
        "optional": ["title", "project"],
    },
    "person": {"dir": "people", "required": ["type", "name"], "optional": []},
    "synthesis": {"dir": "syntheses", "required": ["type", "title", "as_of"],
                  "optional": ["question", "project"]},
    "index": {"file": "wiki/index.md", "required": ["type", "next_ids"], "optional": []},
    "log": {"file": "wiki/log.md", "required": ["type"], "optional": []},
    "glossary": {"file": "wiki/glossary.md", "required": ["type"], "optional": []},
}
DIR_TO_TYPE = {s["dir"]: t for t, s in SCHEMAS.items() if "dir" in s}
FILE_TO_TYPE = {s["file"]: t for t, s in SCHEMAS.items() if "file" in s}

TOPIC_HEADINGS = ["현재 상태", "유효한 결정", "진행 중인 액션", "미결 안건", "타임라인"]

RAW_REQUIRED = {"meetings": ["date", "title", "attendees"], "notes": ["date", "title", "author"]}


class Validator:
    def __init__(self, root: Path):
        self.root = root
        self.repo = Repo.load(root)
        self.errors: list[str] = []
        self.warns: list[str] = []

    def err(self, where, msg):
        self.errors.append(f"{where}: {msg}")

    def warn(self, where, msg):
        self.warns.append(f"{where}: {msg}")

    # ------------------------------------------------------------------
    def run(self, git=True):
        self.check_layout()
        self.check_raw()
        for p in self.repo.pages:
            self.check_page(p)
        self.check_ids()
        self.check_decision_chain()
        self.check_topics_consistency()
        self.check_index_ids()
        if git:
            self.check_git()

    # ------------------------------------------------------------------
    def check_layout(self):
        for d in ("raw/meetings", "raw/notes", "wiki"):
            if not (self.root / d).is_dir():
                self.warn(d, "폴더가 없음")
        for f in ("wiki/index.md", "wiki/log.md"):
            if not (self.root / f).exists():
                self.err(f, "필수 파일이 없음")

    def check_raw(self):
        ingested = set(self.repo.meeting_pages())
        for stem, rfs in self.repo.raw_by_stem.items():
            if len(rfs) > 1:
                self.err(stem, "raw/meetings 와 raw/notes 에 같은 파일명이 있음 — 회의 요약 페이지가 1:1 로 대응할 수 없음")
        for rf in self.repo.raw.values():
            problems = []
            if not RAW_NAME_RE.match(rf.page.path.name):
                problems.append("파일명이 YYYY-MM-DD_<이름>.md 형식이 아님")
            fm = rf.page.fm
            if fm is None:
                problems.append(rf.page.error or "frontmatter 없음")
            else:
                for k in RAW_REQUIRED[rf.kind]:
                    if fm.get(k) in (None, "", []):
                        problems.append(f"필수 머리말 '{k}' 없음")
                d = fm.get("date")
                if d is not None and not (isinstance(d, str) and DATE_RE.match(d)):
                    problems.append(f"date 형식 오류: {d!r}")
                elif d and not rf.page.path.name.startswith(str(d)):
                    problems.append(f"파일명 날짜와 date({d})가 다름")
                if rf.kind == "meetings" and "attendees" in fm and not isinstance(fm["attendees"], list):
                    problems.append("attendees 는 목록이어야 함")
            for msg in problems:
                # 원본은 고칠 수 없으므로, 아직 ingest 전이면 경고(ingest 불가)로만 알린다.
                if rf.stem in ingested:
                    self.err(rf.rel, f"템플릿 위반인데 ingest 됨 — {msg}")
                else:
                    self.warn(rf.rel, f"템플릿 위반, ingest 불가 — {msg}")

    # ------------------------------------------------------------------
    def check_page(self, p):
        if p.error:
            self.err(p.rel, p.error)
            return
        fm = p.fm
        t = fm.get("type")
        parts = Path(p.rel).parts
        expected = FILE_TO_TYPE.get(p.rel) or (DIR_TO_TYPE.get(parts[1]) if len(parts) > 2 else None)
        if expected is None:
            self.err(p.rel, "SSOT §2 에 없는 위치의 페이지")
            return
        if t != expected:
            self.err(p.rel, f"type 은 '{expected}' 이어야 함 (현재 {t!r})")
            return
        schema = SCHEMAS[t]
        for k in schema["required"]:
            if k not in fm:
                self.err(p.rel, f"필수 필드 '{k}' 없음")
        extra = set(fm) - set(schema["required"]) - set(schema["optional"])
        if extra:
            self.warn(p.rel, f"스키마에 없는 필드: {', '.join(sorted(extra))}")
        if "status" in schema and fm.get("status") not in schema["status"]:
            self.err(p.rel, f"status 값 {fm.get('status')!r} 는 허용 값 {sorted(schema['status'])} 이 아님")
        if "prefix" in schema:
            eid = fm.get("id")
            m = ID_RE.match(str(eid)) if eid else None
            if not m or m.group(1) != schema["prefix"]:
                self.err(p.rel, f"id {eid!r} 형식 오류 ({schema['prefix']}-NNNN)")
            elif not p.stem.startswith(f"{eid}_"):
                self.err(p.rel, f"파일명은 '{eid}_<슬러그>.md' 이어야 함")
            self.check_sources(p)
            self.check_topics_field(p)
        getattr(self, f"check_{t}", lambda _p: None)(p)
        self.check_footnotes(p)
        self.check_links(p)

    def check_sources(self, p):
        src = p.fm.get("sources")
        if not isinstance(src, list) or not src:
            self.err(p.rel, "sources 는 비어 있지 않은 목록이어야 함 (인용 없는 주장은 진실이 아님)")
            return
        for c in src:
            why = self.repo.check_citation(c)
            if why:
                self.err(p.rel, f"sources 인용 오류 '{c}': {why}")

    def check_topics_field(self, p):
        topics = p.fm.get("topics")
        if not isinstance(topics, list):
            self.err(p.rel, "topics 는 목록이어야 함")
            return
        known = self.repo.topic_slugs()
        for t in topics:
            if t not in known:
                self.err(p.rel, f"없는 주제 '{t}' (wiki/topics/{t}.md 필요)")

    def check_meeting_ref(self, p, field, value):
        """decided_in 등 회의 참조: raw 원본과 회의 요약 페이지가 모두 있어야 한다."""
        if value is None:
            return
        if value not in self.repo.raw_by_stem:
            self.err(p.rel, f"{field}: 원본 raw 파일이 없는 회의 '{value}'")
        elif value not in self.repo.meeting_pages():
            self.err(p.rel, f"{field}: 회의 요약 wiki/meetings/{value}.md 가 없음")

    def check_entity_ref(self, p, field, value, prefix):
        if value is None:
            return
        m = ID_RE.match(str(value))
        if not m or m.group(1) != prefix:
            self.err(p.rel, f"{field}: '{value}' 는 {prefix}-NNNN 이어야 함")
        elif value not in self.repo.entities:
            self.err(p.rel, f"{field}: 없는 엔티티 '{value}'")

    def check_decision(self, p):
        fm = p.fm
        if "decided_in" in fm:
            if fm["decided_in"] is None:
                self.err(p.rel, "decided_in 이 비어 있음")
            self.check_meeting_ref(p, "decided_in", fm.get("decided_in"))
        if fm.get("decided_by") is not None and not isinstance(fm.get("decided_by"), list):
            self.err(p.rel, "decided_by 는 목록 또는 null 이어야 함")
        if not isinstance(fm.get("supersedes", []), list):
            self.err(p.rel, "supersedes 는 목록이어야 함")
        for x in as_list(fm.get("supersedes")):
            self.check_entity_ref(p, "supersedes", x, "D")
        self.check_entity_ref(p, "superseded_by", fm.get("superseded_by"), "D")
        st, sb = fm.get("status"), fm.get("superseded_by")
        if st == "superseded" and not sb:
            self.err(p.rel, "status 가 superseded 인데 superseded_by 가 비어 있음")
        if st != "superseded" and sb:
            self.err(p.rel, f"superseded_by={sb} 인데 status 가 {st}")

    def check_action(self, p):
        fm = p.fm
        self.check_meeting_ref(p, "created_in", fm.get("created_in"))
        if fm.get("created_in") is None:
            self.err(p.rel, "created_in 이 비어 있음")
        self.check_meeting_ref(p, "closed_in", fm.get("closed_in"))
        st = fm.get("status")
        if st in ("done", "dropped") and not fm.get("closed_in"):
            self.err(p.rel, f"status 가 {st} 인데 closed_in 이 비어 있음")
        if st == "open" and fm.get("closed_in"):
            self.err(p.rel, "status 가 open 인데 closed_in 이 있음")
        due = fm.get("due")
        if due is not None and not (isinstance(due, str) and DATE_RE.match(due)):
            self.err(p.rel, f"due 형식 오류: {due!r} (YYYY-MM-DD 또는 null)")
        owner = fm.get("owner")
        if owner is not None and not isinstance(owner, str):
            self.err(p.rel, "owner 는 이름 하나 또는 null 이어야 함")
        if not isinstance(fm.get("related_decisions", []), list):
            self.err(p.rel, "related_decisions 는 목록이어야 함")
        for d in as_list(fm.get("related_decisions")):
            self.check_entity_ref(p, "related_decisions", d, "D")

    def check_question(self, p):
        fm = p.fm
        if fm.get("raised_in") is None:
            self.err(p.rel, "raised_in 이 비어 있음")
        self.check_meeting_ref(p, "raised_in", fm.get("raised_in"))
        disc = fm.get("discussed_in")
        if not isinstance(disc, list):
            self.err(p.rel, "discussed_in 은 목록이어야 함")
            disc = []
        for m in disc:
            self.check_meeting_ref(p, "discussed_in", m)
        if fm.get("raised_in") and fm.get("raised_in") not in disc:
            self.err(p.rel, "discussed_in 에 raised_in 회의가 빠짐")
        st, rb = fm.get("status"), fm.get("resolved_by")
        self.check_entity_ref(p, "resolved_by", rb, "D")
        if st == "resolved" and not rb:
            self.err(p.rel, "status 가 resolved 인데 resolved_by 가 비어 있음")
        if st != "resolved" and rb:
            self.err(p.rel, f"resolved_by={rb} 인데 status 가 {st}")

    def check_topic(self, p):
        secs = sections(p.body)
        for h in TOPIC_HEADINGS:
            if h not in secs:
                self.err(p.rel, f"주제 페이지 필수 섹션 '## {h}' 없음")
        if list(k for k in secs if k in TOPIC_HEADINGS) != [h for h in TOPIC_HEADINGS if h in secs]:
            self.warn(p.rel, f"섹션 순서가 {TOPIC_HEADINGS} 와 다름")
        self.check_meeting_ref(p, "updated_by", p.fm.get("updated_by"))
        cur = secs.get("현재 상태", "")
        for line in cur.splitlines():
            s = line.strip()
            if s and not s.startswith(("[^", "<!--")) and "[^" not in s:
                self.err(p.rel, f"'현재 상태'의 문장에 인용이 없음: {s[:40]}")

    def check_meeting(self, p):
        fm = p.fm
        raw_rel = fm.get("raw")
        rf = self.repo.raw.get(raw_rel) if isinstance(raw_rel, str) else None
        if rf is None:
            self.err(p.rel, f"raw '{raw_rel}' 원본이 없음")
        else:
            if rf.stem != p.stem:
                self.err(p.rel, f"파일명이 원본({rf.stem})과 같아야 함 (1:1)")
            rfm = rf.page.fm or {}
            if str(fm.get("date")) != str(rfm.get("date")):
                self.err(p.rel, f"date({fm.get('date')})가 원본 date({rfm.get('date')})와 다름")
            if rf.kind == "meetings" and fm.get("attendees") != rfm.get("attendees"):
                self.err(p.rel, "attendees 가 원본과 다름")
        for k in ("created", "updated"):
            v = fm.get(k)
            if not isinstance(v, list):
                self.err(p.rel, f"{k} 는 목록이어야 함")
                continue
            for eid in v:
                if eid not in self.repo.entities:
                    self.err(p.rel, f"{k}: 없는 엔티티 '{eid}'")
        if fm.get("ingested_at") and not DATE_RE.match(str(fm["ingested_at"])):
            self.err(p.rel, "ingested_at 형식 오류")

    def check_synthesis(self, p):
        if not DATE_RE.match(str(p.fm.get("as_of", ""))):
            self.err(p.rel, "as_of 는 YYYY-MM-DD 날짜여야 함")

    def check_person(self, p):
        if p.fm.get("name") != p.stem:
            self.warn(p.rel, f"name({p.fm.get('name')})이 파일명과 다름")

    # ------------------------------------------------------------------
    def check_footnotes(self, p):
        defs, refs = footnotes(p.body)
        for label, target in defs.items():
            why = self.repo.check_citation(target)
            if why:
                self.err(p.rel, f"각주 [^{label}] 인용 오류 '{target}': {why}")
        for label in refs - set(defs):
            self.err(p.rel, f"각주 [^{label}] 의 정의가 없음")
        for label in set(defs) - refs:
            self.warn(p.rel, f"쓰이지 않는 각주 [^{label}]")

    def check_links(self, p):
        targets = self.repo.link_targets()
        for name in set(WIKILINK_RE.findall(strip_code(p.body))):
            name = name.strip()
            if name in targets or (id_of_link(name) in self.repo.entities):
                continue
            self.err(p.rel, f"깨진 링크 [[{name}]]")

    # ------------------------------------------------------------------
    def check_ids(self):
        for eid, pages in self.repo.dup_ids.items():
            self.err(eid, "ID 중복: " + ", ".join(x.rel for x in pages))

    def check_decision_chain(self):
        ent = self.repo.entities
        decisions = {k: v for k, v in ent.items() if k.startswith("D-") and v.fm}
        for did, p in decisions.items():
            for old in as_list(p.fm.get("supersedes")):
                op = decisions.get(old)
                if op and op.fm.get("superseded_by") != did:
                    self.err(p.rel, f"{did} supersedes {old} 인데 {old}.superseded_by 가 {op.fm.get('superseded_by')!r}")
                if old == did:
                    self.err(p.rel, "자기 자신을 supersedes 함")
            new = p.fm.get("superseded_by")
            np_ = decisions.get(new) if new else None
            if np_ and did not in as_list(np_.fm.get("supersedes")):
                self.err(p.rel, f"{did}.superseded_by={new} 인데 {new}.supersedes 에 {did} 가 없음")
        # 순환 검사: superseded_by 사슬을 따라간다.
        for start in decisions:
            seen, cur = [], start
            while cur and cur in decisions:
                if cur in seen:
                    self.err(start, "supersedes 체인에 순환: " + " → ".join(seen + [cur]))
                    break
                seen.append(cur)
                cur = decisions[cur].fm.get("superseded_by")

    def check_topics_consistency(self):
        """주제 페이지의 목록이 엔티티 frontmatter 와 같은지 (frontmatter 가 진실)."""
        want = {
            "유효한 결정": lambda fm: fm.get("type") == "decision" and fm.get("status") == "decided",
            "진행 중인 액션": lambda fm: fm.get("type") == "action" and fm.get("status") == "open",
            "미결 안건": lambda fm: fm.get("type") == "question" and fm.get("status") == "open",
        }
        for tp in self.repo.by_dir.get("topics", []):
            if not tp.fm or tp.fm.get("type") != "topic":
                continue
            secs = sections(tp.body)
            for heading, pred in want.items():
                if heading not in secs:
                    continue
                listed = {id_of_link(n) for n in WIKILINK_RE.findall(secs[heading])} - {None}
                expected = {eid for eid, pg in self.repo.entities.items()
                            if pg.fm and pred(pg.fm) and tp.stem in as_list(pg.fm.get("topics"))}
                for missing in sorted(expected - listed):
                    self.err(tp.rel, f"'## {heading}'에 {missing} 이 빠짐 (재생성 필요)")
                for extra in sorted(listed - expected):
                    self.err(tp.rel, f"'## {heading}'에 해당하지 않는 {extra} 가 있음 (재생성 필요)")

    def check_index_ids(self):
        idx = self.repo.page("wiki/index.md")
        if not idx or not idx.fm:
            return
        nxt = idx.fm.get("next_ids")
        if not isinstance(nxt, dict):
            self.err(idx.rel, "next_ids 는 {D: n, A: n, Q: n} 매핑이어야 함")
            return
        for prefix in ("D", "A", "Q"):
            n = nxt.get(prefix)
            if not isinstance(n, int) or n < 1:
                self.err(idx.rel, f"next_ids.{prefix} 는 1 이상의 정수여야 함")
                continue
            used = [int(e[2:]) for e in self.repo.entities if e.startswith(prefix + "-")]
            if used and n <= max(used):
                self.err(idx.rel, f"next_ids.{prefix}={n} 가 이미 쓴 번호({prefix}-{max(used):04d}) 이하 — ID 재사용 위험")
        # 모든 엔티티가 index 에 실려 있는지
        linked = {id_of_link(n) for n in WIKILINK_RE.findall(idx.body)} - {None}
        for eid in sorted(set(self.repo.entities) - linked):
            self.warn(idx.rel, f"index 에 {eid} 가 없음")

    # ------------------------------------------------------------------
    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        return r.returncode, r.stdout

    def check_git(self):
        code, top = self.git("rev-parse", "--show-toplevel")
        if code != 0:
            self.warn("git", "git 저장소가 아님 — raw 불변·log 추가 전용 검사를 건너뜀 (SSOT §7 은 git 을 전제로 함)")
            return
        has_head = self.git("rev-parse", "--verify", "-q", "HEAD")[0] == 0
        # 1) 커밋된 raw 파일이 작업 트리/스테이징에서 바뀌거나 지워짐
        _, st = self.git("status", "--porcelain", "-uno", "--", "raw")
        for line in st.splitlines():
            xy, path = line[:2], line[3:]
            if xy.strip() in ("A",):
                continue  # 새 파일 추가는 허용
            if set(xy) & set("MDRT"):
                self.err(path, f"커밋된 raw 파일이 변경됨 (git status '{xy}') — 근거층은 불변")
        # 2) 이력에서 raw 파일을 수정·삭제·이름변경한 커밋
        if has_head:
            _, log = self.git("log", "--format=@@%h %s", "--diff-filter=MDRT", "--name-status", "--", "raw")
            commit = None
            for line in log.splitlines():
                if line.startswith("@@"):
                    commit = line[2:]
                elif line.strip():
                    self.err("git", f"커밋 {commit} 이 raw 파일을 바꿈: {line.strip()}")
            # 3) log.md 는 추가 전용
            _, diff = self.git("diff", "HEAD", "--unified=0", "--", "wiki/log.md")
            for line in diff.splitlines():
                if line.startswith("-") and not line.startswith("---"):
                    self.err("wiki/log.md", f"추가 전용 파일에서 줄이 지워짐: {line[1:][:60]}")
            _, hist = self.git("log", "-p", "--format=@@%h", "--unified=0", "--", "wiki/log.md")
            commit = None
            for line in hist.splitlines():
                if line.startswith("@@") and not line.startswith("@@ "):
                    commit = line[2:]
                elif line.startswith("-") and not line.startswith("---"):
                    self.err("wiki/log.md", f"커밋 {commit} 에서 줄이 지워짐: {line[1:][:60]}")

    # ------------------------------------------------------------------
    def report(self, quiet=False):
        for w in ([] if quiet else self.warns):
            print(f"WARN  {w}")
        for e in self.errors:
            print(f"ERROR {e}")
        n_ent = len(self.repo.entities)
        print(f"\n검증 {'실패' if self.errors else '통과'} — 오류 {len(self.errors)}, 경고 {len(self.warns)}"
              f" (원본 {len(self.repo.raw)}개, 위키 페이지 {len(self.repo.pages)}개, 엔티티 {n_ent}개)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--no-git", action="store_true", help="git 기반 검사를 건너뜀")
    ap.add_argument("--quiet", action="store_true", help="경고를 출력하지 않음")
    a = ap.parse_args()
    root = (a.root or find_root(Path(__file__).resolve().parent)).resolve()
    v = Validator(root)
    v.run(git=not a.no_git)
    v.report(quiet=a.quiet)
    sys.exit(1 if v.errors else 0)


if __name__ == "__main__":
    main()
