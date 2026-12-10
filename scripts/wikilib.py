"""SSOT.md 하네스 공통 모듈 — raw/와 wiki/를 읽어 들이는 파서.

validate.py, lint.py, compare_wiki.py 가 함께 쓴다. 이 모듈은 파일을 읽기만 한다.
"""
from __future__ import annotations

import datetime as _dt
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.stderr.write("PyYAML 이 필요합니다: python -m pip install pyyaml\n")
    sys.exit(2)

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass

FM_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID_RE = re.compile(r"^([DAQ])-(\d{4})$")
CITE_RE = re.compile(r"^(raw/(?:meetings|notes)/[^#\s]+\.md)#L(\d+)(?:-L(\d+))?$")
FOOTNOTE_DEF_RE = re.compile(r"^\[\^([^\]]+)\]:\s*(.*?)\s*$", re.M)
FOOTNOTE_REF_RE = re.compile(r"\[\^([^\]]+)\](?!:)")
WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
RAW_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(.+?)(?:_(\d+))?\.md$")

ENTITY_PREFIX = {"D": "decision", "A": "action", "Q": "question"}


def normalize(v):
    """YAML 이 날짜를 date 객체로 읽는 것을 문자열로 되돌린다."""
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.isoformat()[:10]
    if isinstance(v, list):
        return [normalize(x) for x in v]
    if isinstance(v, dict):
        return {str(k): normalize(x) for k, x in v.items()}
    return v


def as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


@dataclass
class Page:
    path: Path
    rel: str                     # 루트 기준 경로, '/' 구분
    fm: dict | None
    body: str
    body_line: int               # 본문이 시작하는 줄 번호(1부터)
    error: str | None = None

    @property
    def type(self):
        return (self.fm or {}).get("type")

    @property
    def stem(self):
        return self.path.stem


def parse_page(path: Path, root: Path) -> Page:
    rel = path.relative_to(root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return Page(path, rel, None, "", 1, "UTF-8 로 읽을 수 없음")
    text = text.lstrip("﻿")
    m = FM_RE.match(text)
    if not m:
        return Page(path, rel, None, text, 1, "frontmatter 없음")
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        return Page(path, rel, None, text[m.end():], 1, f"frontmatter YAML 오류: {e}".splitlines()[0])
    if not isinstance(fm, dict):
        return Page(path, rel, None, text[m.end():], 1, "frontmatter 가 매핑이 아님")
    body_line = text[: m.end()].count("\n") + 1
    return Page(path, rel, normalize(fm), text[m.end():], body_line)


@dataclass
class RawFile:
    page: Page
    kind: str                    # meetings | notes
    nlines: int

    @property
    def stem(self):
        return self.page.stem

    @property
    def rel(self):
        return self.page.rel


RAW_REQUIRED_A = {"meetings": ["date", "title", "attendees"], "notes": ["date", "title", "author"]}
H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
ROLE_RE = re.compile(r"\s*[(（][^)）]*[)）]\s*$")


def raw_format(rf: "RawFile") -> str:
    """SSOT §3: 머리말에 '회의일'이 있으면 형식 B(Notion 가져오기), 아니면 A."""
    fm = rf.page.fm or {}
    return "B" if rf.kind == "meetings" and "회의일" in fm else "A"


def raw_meta(rf: "RawFile"):
    """원본을 형식에 상관없이 {date, title, attendees, format} 으로 읽는다.

    반환: (meta, problems). problems 는 템플릿 위반 설명 목록.
    """
    fm = rf.page.fm
    if fm is None:
        return {"format": None}, [rf.page.error or "frontmatter 없음"]
    fmt = raw_format(rf)
    problems = []
    if fmt == "A":
        meta = {"date": fm.get("date"), "title": fm.get("title"),
                "attendees": fm.get("attendees"), "author": fm.get("author")}
        for k in RAW_REQUIRED_A[rf.kind]:
            if fm.get(k) in (None, "", []):
                problems.append(f"필수 머리말 '{k}' 없음")
        if rf.kind == "meetings" and "attendees" in fm and not isinstance(fm["attendees"], list):
            problems.append("attendees 는 목록이어야 함")
    else:
        h1 = H1_RE.search(rf.page.body)
        att = fm.get("참석")
        names = None
        if isinstance(att, list):
            names = [ROLE_RE.sub("", str(x)).strip() for x in att]
        elif isinstance(att, str):
            names = [ROLE_RE.sub("", x).strip() for x in att.split(",")]
        if names is not None:
            names = [n for n in names if n]
        meta = {"date": fm.get("회의일"), "title": h1.group(1) if h1 else None, "attendees": names}
        if fm.get("회의일") in (None, ""):
            problems.append("필수 머리말 '회의일' 없음")
        if not names:
            problems.append("필수 머리말 '참석' 없음")
        if not h1:
            problems.append("본문 첫 '# ' 제목 없음")
    meta["format"] = fmt
    d = meta.get("date")
    if d is not None and not (isinstance(d, str) and DATE_RE.match(d)):
        problems.append(f"날짜 형식 오류: {d!r}")
    elif d and not rf.page.path.name.startswith(str(d)):
        problems.append(f"파일명 날짜와 회의 날짜({d})가 다름")
    return meta, problems


@dataclass
class Repo:
    root: Path
    raw: dict[str, RawFile] = field(default_factory=dict)      # rel 경로 → RawFile
    raw_by_stem: dict[str, list[RawFile]] = field(default_factory=dict)
    pages: list[Page] = field(default_factory=list)            # wiki/ 아래 모든 페이지
    entities: dict[str, Page] = field(default_factory=dict)    # D-/A-/Q- id → Page
    dup_ids: dict[str, list[Page]] = field(default_factory=dict)
    by_dir: dict[str, list[Page]] = field(default_factory=dict)

    @classmethod
    def load(cls, root: Path) -> "Repo":
        r = cls(root=root)
        for kind in ("meetings", "notes"):
            d = root / "raw" / kind
            if not d.is_dir():
                continue
            for p in sorted(d.rglob("*.md")):
                pg = parse_page(p, root)
                try:
                    n = len(p.read_text(encoding="utf-8").splitlines())
                except UnicodeDecodeError:
                    n = 0
                rf = RawFile(pg, kind, n)
                r.raw[pg.rel] = rf
                r.raw_by_stem.setdefault(pg.stem, []).append(rf)
        wiki = root / "wiki"
        if wiki.is_dir():
            for p in sorted(wiki.rglob("*.md")):
                pg = parse_page(p, root)
                r.pages.append(pg)
                parts = Path(pg.rel).parts
                sub = parts[1] if len(parts) > 2 else ""
                r.by_dir.setdefault(sub, []).append(pg)
                eid = (pg.fm or {}).get("id")
                if isinstance(eid, str) and ID_RE.match(eid):
                    if eid in r.entities:
                        r.dup_ids.setdefault(eid, [r.entities[eid]]).append(pg)
                    else:
                        r.entities[eid] = pg
        return r

    # --- 조회 도우미 -------------------------------------------------
    def of_type(self, t: str):
        return [p for p in self.pages if p.type == t]

    def page(self, rel: str):
        for p in self.pages:
            if p.rel == rel:
                return p
        return None

    def topic_slugs(self):
        return {p.stem for p in self.by_dir.get("topics", [])}

    def meeting_pages(self):
        return {p.stem: p for p in self.by_dir.get("meetings", [])}

    def link_targets(self):
        """[[...]] 가 가리킬 수 있는 이름들."""
        names = set(self.entities)
        for p in self.pages:
            names.add(p.stem)
        return names

    def check_citation(self, cite: str):
        """인용 문자열을 검사한다. 문제가 없으면 None, 있으면 이유."""
        if not isinstance(cite, str):
            return "인용이 문자열이 아님"
        m = CITE_RE.match(cite.strip())
        if not m:
            return "형식은 raw/meetings|notes/<파일>.md#L<시작>[-L<끝>] 이어야 함"
        rel, a, b = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
        rf = self.raw.get(rel)
        if rf is None:
            return f"없는 원본 파일: {rel}"
        if a < 1 or b < a:
            return f"줄 범위가 잘못됨: L{a}-L{b}"
        if b > rf.nlines:
            return f"줄 범위가 파일 끝({rf.nlines}줄)을 넘음: L{a}-L{b}"
        return None


CODE_FENCE_RE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.S | re.M)
CODE_SPAN_RE = re.compile(r"`[^`\n]*`")


def strip_code(body: str) -> str:
    """코드 블록·인라인 코드 안의 [^n], [[x]] 는 예시이므로 검사에서 뺀다."""
    return CODE_SPAN_RE.sub("", CODE_FENCE_RE.sub("", body))


def footnotes(body: str):
    """(정의 {라벨: 대상}, 참조 라벨 집합)."""
    body = strip_code(body)
    defs = {m.group(1): m.group(2) for m in FOOTNOTE_DEF_RE.finditer(body)}
    body_wo_defs = FOOTNOTE_DEF_RE.sub("", body)
    refs = set(FOOTNOTE_REF_RE.findall(body_wo_defs))
    return defs, refs


def sections(body: str):
    """'## 제목' 단위로 본문을 나눈다. {제목: 내용}."""
    out, cur, buf = {}, None, []
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur is not None:
                out[cur] = "\n".join(buf)
            cur, buf = m.group(1), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf)
    return out


def id_of_link(name: str):
    """[[D-0042]] 또는 [[D-0042_슬러그]] → 'D-0042'."""
    m = re.match(r"^([DAQ]-\d{4})(?:_.*)?$", name.strip())
    return m.group(1) if m else None


def raw_date(stem: str):
    m = RAW_NAME_RE.match(stem + ".md")
    return m.group(1) if m else None


def find_root(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / "SSOT.md").exists():
            return p
    return start
