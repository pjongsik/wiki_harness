#!/usr/bin/env python3
"""ingest 스킬의 실행기 — changeset YAML 하나(원본 회의록 하나의 판정 결과)를 wiki/ 에 반영한다.

사용:
  python .claude/skills/ingest/scripts/wiki_apply.py <changeset.yaml> [--check] [--today YYYY-MM-DD]

  --check  검사만 하고 아무 파일도 쓰지 않는다.

판정(무엇이 결정이고 무엇이 대체되는가)은 LLM 이 changeset 에 적는다.
이 스크립트는 판정을 바꾸지 않고, SSOT.md §4·§8 형식으로 페이지를 쓰는 기계적인 일만 한다.
  - 검사: 원본 형식(§3 A/B), 이미 ingest 됨, 날짜 순서(§6.1-1), 인용 줄 범위, 엔티티 참조
  - 쓰기: 새 엔티티(ID 는 index.md next_ids 에서 발급), 기존 엔티티 갱신(이력 줄·각주·sources 추가)
  - supersedes 쌍 자동 맞춤, 질문 해결 시 discussed_in 자동 추가
  - 재생성: 주제 페이지, 사람 페이지, index.md / 추가: 회의 요약, glossary, log.md
  - 마지막에 scripts/validate.py 로 검증. 오류가 있으면 종료 코드 1.
raw/ 는 읽기만 한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _find_root(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / "SSOT.md").exists() and (p / "scripts" / "wikilib.py").exists():
            return p
    sys.exit("SSOT.md 와 scripts/wikilib.py 가 있는 프로젝트 루트를 찾지 못했습니다.")


ROOT = _find_root(Path(__file__).resolve().parent)
sys.path.insert(0, str(ROOT / "scripts"))
import yaml  # noqa: E402
from wikilib import (  # noqa: E402
    DATE_RE, FOOTNOTE_DEF_RE, ID_RE, WIKILINK_RE, Repo, as_list, footnotes,
    id_of_link, normalize, parse_page, raw_meta, sections,
)
import validate as V  # noqa: E402

WIKI = ROOT / "wiki"
DIRS = {"decision": "decisions", "action": "actions", "question": "questions"}
PREFIX = {"decision": "D", "action": "A", "question": "Q"}
FM_ORDER = {
    "decision": ["id", "type", "title", "status", "decided_in", "decided_by", "supersedes",
                 "superseded_by", "topics", "sources"],
    "action": ["id", "type", "title", "status", "owner", "due", "created_in", "closed_in",
               "related_decisions", "topics", "sources"],
    "question": ["id", "type", "title", "status", "raised_in", "discussed_in", "resolved_by",
                 "topics", "sources"],
}
SLUG_RE = re.compile(r"^[0-9a-z가-힣][0-9a-z가-힣\-]*$")          # 주제 슬러그 (CLAUDE.md)
ENTITY_SLUG_RE = re.compile(r"^[0-9A-Za-z가-힣][0-9A-Za-z가-힣\-]*$")  # 엔티티 파일명 슬러그
CITE_SHORT = re.compile(r"^L(\d+)(?:-L(\d+))?$")
REF_RE = re.compile(r"\[\^([^\]]+)\]")


class Fail(Exception):
    pass


# ---------------------------------------------------------------- 출력 형식
def yscalar(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    s = str(v)
    if DATE_RE.match(s) or re.match(r"^[0-9A-Za-z가-힣_./(][0-9A-Za-z가-힣_.\-/() ]*$", s) and not s.endswith(" "):
        return s
    return json.dumps(s, ensure_ascii=False)


def dump_fm(fm: dict, order: list[str]) -> str:
    keys = [k for k in order if k in fm] + [k for k in fm if k not in order]
    out = []
    for k in keys:
        v = fm[k]
        if k == "sources":
            out.append("sources:")
            out += [f"  - {c}" for c in v]
        elif k == "title" and fm.get("type") in DIRS:  # 엔티티 제목은 늘 따옴표 (':' 가 잦음)
            out.append(f"title: {json.dumps(str(v), ensure_ascii=False)}")
        elif isinstance(v, list):
            out.append(f"{k}: [" + ", ".join(yscalar(x) for x in v) + "]")
        else:
            out.append(f"{k}: {yscalar(v)}")
    return "---\n" + "\n".join(out) + "\n---\n"


class Notes:
    def __init__(self):
        self.ids = OrderedDict()

    def ref(self, cites):
        out = ""
        for c in cites:
            if c not in self.ids:
                self.ids[c] = len(self.ids) + 1
            out += f"[^{self.ids[c]}]"
        return out

    def defs(self):
        return "\n".join(f"[^{n}]: {c}" for c, n in self.ids.items())


def write(rel: str, text: str):
    p = WIKI / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- 엔티티 페이지 읽기
def entity_view(page):
    """주제·목차 재생성에 쓰는 요약: 첫 '내용' 문장과 인용, 이력 줄."""
    defs, _ = footnotes(page.body)
    secs = sections(page.body)

    def split_line(line):
        cites = [defs[l] for l in REF_RE.findall(line) if l in defs]
        text = REF_RE.sub("", line).strip()
        return text, cites

    first = ("", [])
    for line in secs.get("내용", "").splitlines():
        if line.strip():
            first = split_line(line.strip())
            break
    hist = []
    for line in secs.get("이력", "").splitlines():
        s = line.strip()
        if s.startswith("- ") and not s.startswith("- 처음 기록된 회의"):
            text, cites = split_line(s[2:])
            m = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
            hist.append((m.group(1) if m else None, text, cites))
    return {"first": first, "history": hist}


# ---------------------------------------------------------------- 본체
class Apply:
    def __init__(self, cs_path: Path, today: str | None):
        self.cs_path = cs_path
        try:
            self.cs = normalize(yaml.safe_load(cs_path.read_text(encoding="utf-8")) or {})
        except yaml.YAMLError as e:
            raise Fail(f"changeset YAML 오류: {e}")
        self.today = str(self.cs.get("today") or today or dt.date.today().isoformat())
        self.repo = Repo.load(ROOT)
        self.errors: list[str] = []

    def err(self, msg):
        self.errors.append(msg)

    # --- 인용 -----------------------------------------------------------
    def cite(self, c, where):
        if c is None:
            self.err(f"{where}: 인용(cite)이 없음 — 사실 문장에는 인용이 필수 (SSOT §5)")
            return None
        c = str(c).strip()
        m = CITE_SHORT.match(c)
        if m:
            c = f"{self.raw_rel}#L{m.group(1)}" + (f"-L{m.group(2)}" if m.group(2) else "")
        why = self.repo.check_citation(c)
        if why:
            self.err(f"{where}: 인용 '{c}' — {why}")
        return c

    def items(self, lst, where, required=False):
        """[{text, cite|cites}] → [(text, [cite...])]"""
        out = []
        if required and not lst:
            self.err(f"{where}: 비어 있으면 안 됨")
        for i, it in enumerate(as_list(lst)):
            w = f"{where}[{i}]"
            if not isinstance(it, dict) or not it.get("text"):
                self.err(f"{w}: {{text, cite}} 형식이어야 함")
                continue
            cs = as_list(it.get("cites")) or [it.get("cite")]
            cites = [self.cite(c, w) for c in cs]
            text = re.sub(r"\[\[@([^\]]+)\]\]",
                          lambda m: f"[[{self.keys.get('@' + m.group(1), '@' + m.group(1))}]]",
                          str(it["text"]).strip())
            if "[[@" in text:
                self.err(f"{w}: 정의되지 않은 키 링크 {re.findall(r'\[\[@[^\]]+\]\]', text)}")
            out.append((text, [c for c in cites if c]))
        return out

    # --- 검사 -----------------------------------------------------------
    def prepare(self):
        cs = self.cs
        raw = str(cs.get("raw") or "")
        rf = self.repo.raw.get(raw)
        if rf is None:
            raise Fail(f"raw '{raw}' 가 없습니다. 사람이 raw/meetings 또는 raw/notes 에 넣은 파일 경로를 적으세요.")
        self.rf, self.raw_rel, self.stem = rf, raw, rf.stem
        self.meta, problems = raw_meta(rf)
        for p in problems:
            self.err(f"원본 템플릿 위반 (SSOT §3, 형식 {self.meta.get('format')}): {p} — ingest 하지 않고 사람에게 보고")
        self.date = str(self.meta.get("date") or self.stem[:10])
        meetings = self.repo.meeting_pages()
        if self.stem in meetings:
            raise Fail(f"{self.stem} 은 이미 ingest 됨 (wiki/meetings/{self.stem}.md). 다시 하려면 /rebuild")
        later = [s for s, p in meetings.items() if p.fm and str(p.fm.get("date")) > self.date]
        if later:
            raise Fail(f"이미 ingest 된 더 늦은 회의가 있음 ({', '.join(sorted(later))}). 날짜순 원칙(SSOT §6.1-1) — /rebuild 를 제안하세요.")
        idx = self.repo.page("wiki/index.md")
        self.next_ids = dict((idx.fm or {}).get("next_ids") or {}) if idx else {}
        for p in "DAQ":
            used = [int(e[2:]) for e in self.repo.entities if e.startswith(p + "-")]
            self.next_ids[p] = max([int(self.next_ids.get(p, 1))] + [u + 1 for u in used])

        # 주제
        self.topics_existing = {p.stem: p for p in self.repo.by_dir.get("topics", [])}
        self.new_topics = {}
        for slug, title in (cs.get("topics") or {}).items():
            if not SLUG_RE.match(slug):
                self.err(f"topics: 슬러그 '{slug}' 는 소문자·숫자·한글·하이픈만")
            if slug in self.topics_existing:
                self.err(f"topics: '{slug}' 는 이미 있는 주제")
            self.new_topics[slug] = str(title)
        self.topic_status = {}
        for slug, st in (cs.get("topic_status") or {}).items():
            if st not in ("active", "closed"):
                self.err(f"topic_status.{slug}: active|closed")
            if slug not in self.topics_existing and slug not in self.new_topics:
                self.err(f"topic_status: 없는 주제 '{slug}'")
            self.topic_status[slug] = st
        known_topics = set(self.topics_existing) | set(self.new_topics)

        # 새 엔티티 — ID 발급
        self.keys = {}
        self.creates = []
        for i, c in enumerate(as_list(cs.get("create"))):
            w = f"create[{i}]"
            t = c.get("type")
            if t not in DIRS:
                self.err(f"{w}: type 은 decision|action|question")
                continue
            p = PREFIX[t]
            eid = f"{p}-{self.next_ids[p]:04d}"
            self.next_ids[p] += 1
            if c.get("key"):
                self.keys["@" + str(c["key"])] = eid
            self.creates.append((eid, c, w))
        resolve = lambda v: self.keys.get(v, v) if isinstance(v, str) else v  # noqa: E731
        self.resolve = resolve

        self.new = OrderedDict()
        for eid, c, w in self.creates:
            t = c["type"]
            slug = str(c.get("slug") or "")
            if not ENTITY_SLUG_RE.match(slug):
                self.err(f"{w} {eid}: slug '{slug}' 는 영문·숫자·한글·하이픈만 (공백·기호 금지)")
            if not c.get("title"):
                self.err(f"{w} {eid}: title 없음")
            topics = as_list(c.get("topics"))
            if not topics:
                self.err(f"{w} {eid}: topics 가 비어 있음 — 주제 없는 엔티티 금지")
            for tp in topics:
                if tp not in known_topics:
                    self.err(f"{w} {eid}: 없는 주제 '{tp}' — changeset 의 topics: 에 새 주제로 추가")
            e = {"id": eid, "type": t, "slug": slug, "title": str(c.get("title") or ""), "topics": topics,
                 "content": self.items(c.get("content"), f"{w}.content", required=True),
                 "background": self.items(c.get("background"), f"{w}.background")}
            if t == "decision":
                st = c.get("status", "decided")
                if st not in ("decided", "proposed"):
                    self.err(f"{w}: 새 결정의 status 는 decided|proposed")
                e.update(status=st, decided_by=as_list(c.get("decided_by")) or None,
                         supersedes=[resolve(x) for x in as_list(c.get("supersedes"))])
                for x in e["supersedes"]:
                    xp = self.repo.entities.get(x)
                    if not xp or not x.startswith("D-"):
                        self.err(f"{w}: supersedes 의 '{x}' 는 있는 결정이어야 함")
                    elif xp.fm.get("status") not in ("decided", "proposed"):
                        self.err(f"{w}: {x} 는 이미 {xp.fm.get('status')} — 유효한 결정만 대체할 수 있음")
            elif t == "action":
                due = c.get("due")
                if due is not None and not DATE_RE.match(str(due)):
                    self.err(f"{w}: due 는 YYYY-MM-DD 또는 null (형식 B 의 ~M/D 는 연도를 채워 적는다)")
                e.update(status="open", owner=c.get("owner"), due=due,
                         related=[resolve(x) for x in as_list(c.get("related_decisions"))])
            else:
                e.update(status="open")
            self.new[eid] = e
        all_ids = set(self.repo.entities) | set(self.new)
        for e in self.new.values():
            for x in e.get("related", []):
                if x not in all_ids:
                    self.err(f"{e['id']}: related_decisions 의 '{x}' 가 없음")

        # 기존 엔티티 갱신
        self.updates = OrderedDict()
        for i, u in enumerate(as_list(cs.get("update"))):
            w = f"update[{i}]"
            uid = u.get("id")
            pg = self.repo.entities.get(uid)
            if pg is None:
                self.err(f"{w}: 없는 엔티티 '{uid}' (이번에 만드는 엔티티는 update 하지 않는다)")
                continue
            if uid in self.updates:
                self.err(f"{w}: {uid} 가 update 에 두 번 나옴 — 하나로 합치세요")
            fm, t = pg.fm, pg.fm.get("type")
            hist = self.items([u.get("history")] if u.get("history") else [], f"{w}.history")
            ch = {}
            st = u.get("status")
            if st:
                allowed = {"action": {"done", "dropped"}, "decision": {"decided", "reverted"},
                           "question": {"dropped"}}[t]
                if st not in allowed:
                    self.err(f"{w} {uid}: status '{st}' 불가. {t} 는 {sorted(allowed)} 만 (superseded 는 create.supersedes, resolved 는 resolved_by 로)")
                if t == "action" and fm.get("status") != "open":
                    self.err(f"{w} {uid}: 이미 {fm.get('status')} 인 액션")
                if t == "decision" and st == "decided" and fm.get("status") != "proposed":
                    self.err(f"{w} {uid}: proposed 결정만 decided 로 바꿀 수 있음")
                if t == "decision" and st == "reverted" and fm.get("status") not in ("decided", "proposed"):
                    self.err(f"{w} {uid}: 이미 {fm.get('status')} 인 결정은 철회할 수 없음")
                ch["status"] = st
            if u.get("resolved_by"):
                rb = resolve(u["resolved_by"])
                if t != "question":
                    self.err(f"{w} {uid}: resolved_by 는 질문에만")
                elif fm.get("status") != "open":
                    self.err(f"{w} {uid}: 이미 {fm.get('status')} 인 질문")
                if not (isinstance(rb, str) and rb.startswith("D-") and rb in all_ids):
                    self.err(f"{w} {uid}: resolved_by '{rb}' 는 있는 결정이어야 함")
                ch["resolved_by"] = rb
            if u.get("discussed"):
                if t != "question":
                    self.err(f"{w} {uid}: discussed 는 질문에만")
                ch["discussed"] = True
            if not ch and not hist:
                self.err(f"{w} {uid}: 바꿀 것이 없음")
            if not hist:
                self.err(f"{w} {uid}: history {{text, cite}} 가 필요 — 무엇이 왜 바뀌었는지 인용과 함께 남긴다")
            self.updates[uid] = {"page": pg, "ch": ch, "hist": hist}
        # supersedes 자동 짝: 대체되는 결정에 이력이 없으면 기본 문장을 만든다
        for e in self.new.values():
            for x in e.get("supersedes", []):
                if x not in self.repo.entities:
                    continue
                u = self.updates.setdefault(x, {"page": self.repo.entities[x], "ch": {}, "hist": []})
                if u["ch"].get("status") and u["ch"]["status"] != "superseded":
                    self.err(f"{x}: create 에서 대체되는데 update 에서 status={u['ch']['status']}")
                u["ch"]["status"] = "superseded"
                u["ch"]["superseded_by"] = e["id"]
                if not u["hist"]:
                    u["hist"] = [(f"{self.date} 회의에서 [[{e['id']}]]로 대체되었다.", e["content"][0][1] if e["content"] else [])]
        self.summary = self.items(cs.get("summary"), "summary", required=True)
        self.glossary = []
        for i, g in enumerate(as_list(cs.get("glossary"))):
            its = self.items([{"text": g.get("text"), "cite": g.get("cite")}], f"glossary[{i}]")
            if not g.get("term"):
                self.err(f"glossary[{i}]: term 없음")
            elif its:
                self.glossary.append((str(g["term"]), its[0][0], its[0][1]))
        self.note = cs.get("note")

    # --- 쓰기 -----------------------------------------------------------
    def entity_page(self, e) -> str:
        t = e["type"]
        fm = {"id": e["id"], "type": t, "title": e["title"], "status": e["status"]}
        if t == "decision":
            fm.update(decided_in=self.stem, decided_by=e["decided_by"], supersedes=e["supersedes"], superseded_by=None)
        elif t == "action":
            fm.update(owner=e["owner"], due=e["due"], created_in=self.stem, closed_in=None,
                      related_decisions=e["related"])
        else:
            fm.update(raised_in=self.stem, discussed_in=[self.stem], resolved_by=None)
        srcs = []
        for _, cs in e["content"] + e["background"]:
            srcs += [c for c in cs if c not in srcs]
        fm.update(topics=e["topics"], sources=srcs)
        nt = Notes()
        b = [f"# {e['id']} {e['title']}", ""]
        for name, key in (("내용", "content"), ("배경", "background")):
            if e[key]:
                b += [f"## {name}", ""] + [f"{tx}{nt.ref(cs)}" for tx, cs in e[key]] + [""]
        if t == "decision" and e["supersedes"]:
            b += ["## 대체한 결정", ""] + [f"- [[{x}]]" for x in e["supersedes"]] + [""]
        if t == "action" and e["related"]:
            b += ["## 관련 결정", ""] + [f"- [[{x}]]" for x in e["related"]] + [""]
        b += [f"- 처음 기록된 회의: [[{self.stem}]]", "", nt.defs(), ""]
        return dump_fm(fm, FM_ORDER[t]) + "\n".join(b)

    def update_page(self, uid, u):
        pg = u["page"]
        fm = dict(pg.fm)
        ch = u["ch"]
        t = fm["type"]
        for k in ("status", "superseded_by", "resolved_by"):
            if k in ch:
                fm[k] = ch[k]
        if "resolved_by" in ch:
            fm["status"] = "resolved"
        if t == "action" and ch.get("status") in ("done", "dropped"):
            fm["closed_in"] = self.stem
        if t == "question" and (ch.get("discussed") or "resolved_by" in ch or ch.get("status") == "dropped"):
            d = as_list(fm.get("discussed_in"))
            if self.stem not in d:
                fm["discussed_in"] = d + [self.stem]
        srcs = as_list(fm.get("sources"))
        for _, cs in u["hist"]:
            srcs += [c for c in cs if c not in srcs]
        fm["sources"] = srcs
        # 본문: '## 이력' 에 줄 추가, 각주 이어 붙이기
        body = pg.body
        defs, _ = footnotes(body)
        by_cite = {v: k for k, v in defs.items()}
        nums = [int(k) for k in defs if k.isdigit()]
        nxt = max(nums, default=0) + 1
        new_defs = []
        lines = []
        for text, cs in u["hist"]:
            if not re.match(r"^\d{4}-\d{2}-\d{2}", text):
                text = f"{self.date} {text}"
            refs = ""
            for c in cs:
                if c not in by_cite:
                    by_cite[c] = str(nxt)
                    new_defs.append(f"[^{nxt}]: {c}")
                    nxt += 1
                refs += f"[^{by_cite[c]}]"
            lines.append(f"- {text}{refs}")
        bl = body.rstrip("\n").split("\n")
        if any(l.strip() == "## 이력" for l in bl):
            i = next(k for k, l in enumerate(bl) if l.strip() == "## 이력") + 1
            while i < len(bl) and (bl[i].strip() == "" or bl[i].startswith("- ")) and not bl[i].startswith("- 처음 기록된 회의"):
                i += 1
            while i > 0 and bl[i - 1].strip() == "":
                i -= 1
            bl[i:i] = lines
        else:
            i = next((k for k, l in enumerate(bl) if l.startswith("- 처음 기록된 회의")), None)
            if i is None:
                i = next((k for k, l in enumerate(bl) if FOOTNOTE_DEF_RE.match(l)), len(bl))
            bl[i:i] = ["## 이력", ""] + lines + [""]
        body = "\n".join(bl) + ("\n" + "\n".join(new_defs) if new_defs else "") + "\n"
        return dump_fm(fm, FM_ORDER[t]) + body

    def run(self, check=False):
        self.prepare()
        if self.errors:
            raise Fail("\n".join(self.errors))
        created = list(self.new)
        updated = list(self.updates)
        if check:
            print(f"[check] {self.stem}: 문제 없음. 만들 것 {created}, 바꿀 것 {updated}")
            return 0
        for e in self.new.values():
            write(f"{DIRS[e['type']]}/{e['id']}_{e['slug']}.md", self.entity_page(e))
        for uid, u in self.updates.items():
            write(u["page"].rel[len("wiki/"):], self.update_page(uid, u))
        self.write_meeting(created, updated)
        # 쓴 결과를 다시 읽어 파생 페이지를 만든다
        self.repo = Repo.load(ROOT)
        touched = {tp for eid in created + updated for tp in as_list(self.repo.entities[eid].fm.get("topics"))}
        touched |= set(self.topic_status)
        self.write_topics(touched)
        self.repo = Repo.load(ROOT)  # 새 주제 페이지까지 읽어야 목차에 실린다
        self.write_people()
        self.write_index()
        self.write_glossary()
        self.write_log(created, updated)
        v = V.Validator(ROOT)
        v.run(git=True)
        v.report(quiet=True)
        print(f"\n{self.stem}: created {created} / updated {updated}")
        return 1 if v.errors else 0

    def write_meeting(self, created, updated):
        nt = Notes()
        att = self.meta.get("attendees") or []
        fm = {"type": "meeting", "raw": self.raw_rel, "title": self.meta.get("title") or self.stem,
              "date": self.date, "attendees": att, "created": created, "updated": updated,
              "ingested_at": self.today}
        title = lambda i: self.new[i]["title"] if i in self.new else self.repo.entities[i].fm.get("title")  # noqa: E731
        L = [f"# {fm['title']}", "", "## 요약", ""] + [f"{t}{nt.ref(c)}" for t, c in self.summary]
        L += ["", "## 생긴 엔티티", ""] + ([f"- [[{i}]] {title(i)}" for i in created] or ["(없음)"])
        L += ["", "## 바뀐 엔티티", ""] + ([f"- [[{i}]] {title(i)}" for i in updated] or ["(없음)"])
        if att:
            L += ["", "참석: " + ", ".join(f"[[{a}]]" for a in att)]
        L += ["", nt.defs(), ""]
        write(f"meetings/{self.stem}.md",
              dump_fm(fm, ["type", "raw", "title", "date", "attendees", "created", "updated", "ingested_at"]) + "\n".join(L))

    def write_topics(self, touched):
        ents = {i: p for i, p in self.repo.entities.items() if p.fm}
        slugs = sorted(set(self.topics_existing) | set(self.new_topics))
        for slug in slugs:
            old = self.topics_existing.get(slug)
            ofm = (old.fm if old else None) or {}
            title = self.new_topics.get(slug) or ofm.get("title") or slug
            status = self.topic_status.get(slug) or ofm.get("status") or "active"
            updated_by = self.stem if slug in touched or not ofm.get("updated_by") else ofm["updated_by"]
            mine = OrderedDict((i, p) for i, p in sorted(ents.items()) if slug in as_list(p.fm.get("topics")))
            view = {i: entity_view(p) for i, p in mine.items()}
            f = lambda kind, st: [i for i, p in mine.items() if p.fm.get("type") == kind and p.fm.get("status") == st]  # noqa: E731
            dec, act, qs = f("decision", "decided"), f("action", "open"), f("question", "open")
            nt = Notes()
            cur = [f"{view[i]['first'][0]}{nt.ref(view[i]['first'][1])}" for i in dec if view[i]["first"][1]]
            if act:
                parts, refs = [], ""
                for i in act:
                    a = mine[i].fm
                    parts.append(f"{a.get('title')}({a.get('owner') or '담당 없음'}, ~{a.get('due') or '기한 없음'})")
                    refs += nt.ref(view[i]["first"][1])
                cur.append("진행 중인 액션: " + ", ".join(parts) + "." + refs)
            if not cur:
                # 근거가 있는 문장만 쓴다. 미결 안건만 있으면 그 사실을 인용과 함께 쓴다.
                if qs:
                    cur.append(f"유효한 결정과 진행 중인 액션 없이 미결 안건 {len(qs)}건이 남아 있다."
                               + nt.ref([c for i in qs for c in view[i]["first"][1]][:3]))
            tl = []
            for i, p in mine.items():
                born = str(p.fm.get("decided_in") or p.fm.get("created_in") or p.fm.get("raised_in") or "")[:10]
                tl.append((born, 0, i, f"{born} {p.fm.get('title')} — 생김 ([[{i}]])", view[i]["first"][1]))
                for d, text, cs in view[i]["history"]:
                    tl.append((d or born, 1, i, f"[[{i}]] {p.fm.get('title')}: {text}", cs))
            tl.sort(key=lambda x: (x[0], x[1], x[2]))
            L = [dump_fm({"type": "topic", "title": title, "status": status, "updated_by": updated_by},
                         ["type", "title", "status", "updated_by"]).rstrip("\n"), "## 현재 상태"]
            L += cur or ["(근거가 있는 현재 상태 문장이 없다 — 이 주제의 엔티티를 확인하세요)"]
            L += ["", "## 유효한 결정"] + ([f"- [[{i}]] {mine[i].fm.get('title')}" for i in dec] or ["(없음)"])
            L += ["", "## 진행 중인 액션"] + ([f"- [[{i}]] {mine[i].fm.get('title')} — {mine[i].fm.get('owner') or '담당 없음'}, ~{mine[i].fm.get('due') or '기한 없음'}" for i in act] or ["(없음)"])
            L += ["", "## 미결 안건"] + ([f"- [[{i}]] {mine[i].fm.get('title')}" for i in qs] or ["(없음)"])
            L += ["", "## 타임라인"] + [f"- {t}{nt.ref(cs)}" for _, _, _, t, cs in tl]
            L += ["", "> 주제 분류는 LLM 판단이며 인용 대상이 아니다 (SSOT.md §5-4).", "", nt.defs(), ""]
            write(f"topics/{slug}.md", "\n".join(L))

    def write_people(self):
        meetings = sorted(self.repo.meeting_pages().items())
        acts = [(i, p.fm) for i, p in sorted(self.repo.entities.items()) if p.fm and p.fm.get("type") == "action"]
        names = {a for _, p in meetings for a in as_list((p.fm or {}).get("attendees"))}
        names |= {fm.get("owner") for _, fm in acts if fm.get("owner")}
        for name in sorted(names):
            mine = [(i, fm) for i, fm in acts if fm.get("owner") == name]
            L = ["---", "type: person", f"name: {name}", "---", f"# {name}", "",
                 "> 집계 페이지. 고유 정보를 두지 않는다 (SSOT.md §4.6).", "", "## 담당 액션", ""]
            L += [f"- [[{i}]] {fm.get('title')} — {fm.get('status')}, ~{fm.get('due')}" for i, fm in mine] or ["(없음)"]
            L += ["", "## 참석한 회의", ""]
            L += [f"- [[{s}]]" for s, p in meetings if name in as_list((p.fm or {}).get("attendees"))] or ["(없음)"]
            write(f"people/{name}.md", "\n".join(L) + "\n")

    def write_index(self):
        ents = [(i, p.fm) for i, p in sorted(self.repo.entities.items()) if p.fm]
        meetings = sorted(self.repo.meeting_pages().items())
        topics = sorted((p.stem, p.fm or {}) for p in self.repo.by_dir.get("topics", []))
        synth = sorted(self.repo.by_dir.get("syntheses", []), key=lambda p: p.stem)
        n = self.next_ids
        L = ["---", "type: index", f"next_ids: {{D: {n['D']}, A: {n['A']}, Q: {n['Q']}}}", "---", "# 위키 목차", "",
             "> 질의할 때 가장 먼저 읽는 페이지. ingest 할 때마다 LLM 이 갱신한다. 사람은 직접 고치지 않는다 (SSOT.md §1-5).",
             "> `next_ids` 는 다음에 발급할 번호다. 한 번 쓴 번호는 다시 쓰지 않는다 (SSOT.md §8).", "", "## 주제", ""]
        L += [f"- [[{s}]] {fm.get('title')}" + (" (종료)" if fm.get("status") == "closed" else "") for s, fm in topics] or ["(아직 없음)"]
        L += ["", "## 결정", "", "| ID | 제목 | 상태 | 결정 회의 |", "|---|---|---|---|"]
        L += [f"| [[{i}]] | {fm.get('title')} | {fm.get('status')}{' → ' + fm['superseded_by'] if fm.get('superseded_by') else ''} | {str(fm.get('decided_in'))[:10]} |"
              for i, fm in ents if fm.get("type") == "decision"]
        L += ["", "## 액션 아이템", "", "| ID | 제목 | 상태 | 담당 | 기한 |", "|---|---|---|---|---|"]
        L += [f"| [[{i}]] | {fm.get('title')} | {fm.get('status')} | {fm.get('owner') or '-'} | {fm.get('due') or '-'} |"
              for i, fm in ents if fm.get("type") == "action"]
        L += ["", "## 미결 안건", "", "| ID | 제목 | 상태 | 제기 회의 |", "|---|---|---|---|"]
        L += [f"| [[{i}]] | {fm.get('title')} | {fm.get('status')}{' (' + fm['resolved_by'] + ')' if fm.get('resolved_by') else ''} | {str(fm.get('raised_in'))[:10]} |"
              for i, fm in ents if fm.get("type") == "question"]
        L += ["", "## 회의", ""] + ([f"- [[{s}]] {(p.fm or {}).get('title', s)}" for s, p in meetings] or ["(아직 없음)"])
        L += ["", "## 종합", ""] + ([f"- [[{p.stem}]] {(p.fm or {}).get('title')} (as_of {(p.fm or {}).get('as_of')})" for p in synth] or ["(아직 없음)"])
        write("index.md", "\n".join(L) + "\n")

    def write_glossary(self):
        if not self.glossary:
            return
        p = WIKI / "glossary.md"
        text = p.read_text(encoding="utf-8").rstrip("\n")
        defs, _ = footnotes(text)
        by_cite = {v: k for k, v in defs.items()}
        nxt = max([int(k) for k in defs if k.isdigit()], default=0) + 1
        lines = text.split("\n")
        def_start = next((k for k, l in enumerate(lines) if FOOTNOTE_DEF_RE.match(l)), len(lines))
        body, tail = lines[:def_start], lines[def_start:]
        while body and body[-1].strip() == "":
            body.pop()
        if body and body[-1].strip() == "(아직 없음)":
            body.pop()
            while body and body[-1].strip() == "":
                body.pop()
            body.append("")
        for term, desc, cs in self.glossary:
            if any(l.startswith(f"- **{term}**") for l in body):
                continue
            refs = ""
            for c in cs:
                if c not in by_cite:
                    by_cite[c] = str(nxt)
                    tail.append(f"[^{nxt}]: {c}")
                    nxt += 1
                refs += f"[^{by_cite[c]}]"
            body.append(f"- **{term}** — {desc}{refs}")
        p.write_text("\n".join(body + [""] + tail) + "\n", encoding="utf-8", newline="\n")

    def write_log(self, created, updated):
        st = {i: self.repo.entities[i].fm.get("status") for i in updated}
        entry = (f"\n## [{self.today}] ingest | {self.stem}\n- created: {', '.join(created) or '-'}\n"
                 f"- updated: {', '.join(f'{i}({st[i]})' for i in updated) or '-'}\n")
        if self.note:
            entry += f"- note: {self.note}\n"
        p = WIKI / "log.md"
        p.write_text(p.read_text(encoding="utf-8").rstrip("\n") + "\n" + entry, encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser(description="changeset YAML 하나를 wiki/ 에 반영한다 (SSOT.md §6.1).")
    ap.add_argument("changeset", type=Path)
    ap.add_argument("--check", action="store_true", help="검사만 하고 쓰지 않음")
    ap.add_argument("--today", default=None)
    a = ap.parse_args()
    try:
        code = Apply(a.changeset, a.today).run(check=a.check)
    except Fail as e:
        print("ingest 중단 — 아무 파일도 쓰지 않았습니다.\n" + str(e))
        sys.exit(2)
    sys.exit(code)


if __name__ == "__main__":
    main()
