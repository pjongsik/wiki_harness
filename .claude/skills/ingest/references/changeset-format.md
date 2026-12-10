# changeset 형식 — `wiki_apply.py` 입력

원본 회의록 **하나**의 판정 결과를 YAML 하나에 적는다. 파일 위치: `.ingest/<원본 파일명>.yaml`.

## 목차
1. 최상위 필드
2. 문장 항목 `{text, cite}`
3. `create` — 새 엔티티
4. `update` — 기존 엔티티
5. 키(`@키`) 참조
6. 스크립트가 자동으로 하는 것 / 거부하는 것
7. 예시 A — 결정 대체·안건 해결 (2026-05-14)
8. 예시 B — 사람 확인을 거친 대체·주제 종료 (2026-07-23)

## 1. 최상위 필드

| 필드 | 필수 | 내용 |
|---|---|---|
| `raw` | ✔ | 원본 경로. `raw/meetings/<파일>.md` 또는 `raw/notes/<파일>.md` |
| `today` |  | ingest 날짜(`ingested_at`, log). 생략하면 오늘 |
| `summary` | ✔ | 회의 요약 문장 목록 `[{text, cite}]` — 회의 요약 페이지 `## 요약` |
| `topics` |  | 이번에 **새로 만드는** 주제 `{슬러그: 제목}`. 슬러그는 소문자·숫자·한글·하이픈 |
| `topic_status` |  | 주제 상태 변경 `{슬러그: active 또는 closed}` |
| `create` |  | 새 엔티티 목록 (3절) |
| `update` |  | 기존 엔티티 갱신 목록 (4절) |
| `glossary` |  | `[{term, text, cite}]` — 처음 등장한 용어 |
| `note` |  | log.md 에 `- note:` 로 남길 말. 사람 확인을 받은 판정은 반드시 적는다 |

## 2. 문장 항목 `{text, cite}`

```yaml
- {text: "PG사로 A사를 선정한다.", cite: L23}
- {text: "…", cite: L26-L31}                                  # 범위
- {text: "…", cite: "raw/meetings/2026-04-16_TEAM1_제품주간회의.md#L30"}   # 다른 원본
- {text: "…", cites: [L17, L19]}                               # 인용 여럿
```
- `cite` 없는 문장은 거부된다 (SSOT §5: 인용 없는 문장은 진실이 아니다).
- 줄 번호는 `cat -n` 으로 센다. 머리말 `---` 줄도 센다.
- 텍스트에 `: ` 나 `"` 가 있으면 큰따옴표로 감싸고 안의 `"` 는 `\"`.

## 3. `create` — 새 엔티티

공통 필드:

| 필드 | 필수 | 내용 |
|---|---|---|
| `type` | ✔ | `decision` / `action` / `question` |
| `slug` | ✔ | 파일명 `<ID>_<slug>.md` 의 뒷부분. 영문·숫자·한글·하이픈 |
| `title` | ✔ | 제목. 원문 표현을 살린다 |
| `topics` | ✔ | 주제 슬러그 목록. 이미 있거나 이번 `topics:` 에 있는 것 |
| `content` | ✔ | `## 내용` 문장. **첫 문장이 주제 페이지 '현재 상태'에 그대로 쓰인다** |
| `background` |  | `## 배경` 문장 (`## 논의`·발언에서 온 맥락) |
| `key` |  | 같은 changeset 안에서 이 엔티티를 가리킬 이름 (5절) |

종류별 필드:

| type | 필드 | 내용 |
|---|---|---|
| decision | `status` | `decided`(기본) 또는 `proposed` |
| decision | `supersedes` | 대체하는 기존 결정 ID 목록. 그 결정은 `decided`/`proposed` 여야 함 |
| decision | `decided_by` | 결정권자가 **원문에 명시된** 경우만 이름 목록 |
| action | `owner` | 담당자 이름 또는 `null` |
| action | `due` | `YYYY-MM-DD` 또는 `null` (형식 B `~M/D` 는 연도를 채운다) |
| action | `related_decisions` | 관련 결정 ID 또는 `"@키"` 목록 |
| question | — | 추가 필드 없음 (`raised_in`, `discussed_in` 은 자동) |

## 4. `update` — 기존 엔티티

| 필드 | 대상 | 내용 |
|---|---|---|
| `id` | 모두 | 기존 엔티티 ID (이번에 만드는 것은 update 하지 않는다) |
| `history` | 모두 **필수** | `{text, cite}` — `## 이력` 에 한 줄로 추가. 날짜로 시작하지 않으면 회의 날짜를 앞에 붙인다 |
| `status` | action | `done` / `dropped` → `closed_in` 자동 |
| `status` | decision | `reverted`(대체 없는 철회), `decided`(proposed → decided) |
| `status` | question | `dropped` |
| `resolved_by` | question | 해결한 결정 ID 또는 `"@키"` → `status: resolved` 자동 |
| `discussed` | question | `true` → `discussed_in` 에 이번 회의 추가 |

`superseded` 는 update 로 지정할 수 없다. 새 결정의 `supersedes` 로만 만든다.

## 5. 키(`@키`) 참조

새 엔티티의 ID 는 스크립트가 `wiki/index.md` 의 `next_ids` 에서 순서대로 발급한다. 미리 짐작해 적지 않는다.
- `create` 항목에 `key: pg_a` → 다른 필드에서 `"@pg_a"` (따옴표 필수 — YAML 에서 `@` 로 시작하는 값은 따옴표가 필요)
- 문장 안 링크는 `[[@pg_a]]` → `[[D-0003]]` 로 바뀐다. 정의되지 않은 키는 거부된다.

## 6. 스크립트가 자동으로 하는 것 / 거부하는 것

자동:
- `supersedes` 쌍: 대체되는 결정을 `superseded` + `superseded_by` 로 바꾸고, `update` 에 이력이 없으면 기본 문장("… 회의에서 [[새 ID]]로 대체되었다.")을 넣는다.
- 질문이 해결되거나 dropped 되면 `discussed_in` 에 이번 회의 추가.
- 갱신된 엔티티의 `sources` 에 이력 인용 추가.
- 주제·사람·목차 페이지 재생성, 회의 요약·glossary·log 작성, validate 실행.

거부 (종료 코드 2, 아무것도 쓰지 않음):
- 원본 템플릿 위반, 이미 ingest 된 원본, 더 늦은 회의가 이미 ingest 됨(→ /rebuild)
- 없는 줄·없는 파일 인용, 인용 없는 문장
- 없는 주제·엔티티 참조, 이미 대체된 결정의 재대체, 허용되지 않는 status 전이
- 연도 없는 기한, 이력 없는 update, 정의되지 않은 `[[@키]]`, 잘못된 슬러그

## 7. 예시 A — 결정 대체·안건 해결 (2026-05-14, 형식 B)

원문: L23 `**PG사: A사 선정**`, L31 `**연동 완료 목표: 5월 말 → 6월 중순으로 연기**`, L39-41 액션.

```yaml
raw: raw/meetings/2026-05-14_TEAM1_제품주간회의.md
today: 2026-12-10
topics:
  온보딩-개선: 온보딩 개선
summary:
  - {text: "PG사로 A사를 선정했다.", cite: L23}
  - {text: "연동 완료 목표를 5월 말에서 6월 중순으로 연기했다.", cite: L31}
  - {text: "온보딩 이탈 문제가 신규 안건으로 올라왔다.", cite: L14}
create:
  - type: decision
    key: pg_a
    slug: PG사-A사-선정
    title: "PG사: A사 선정"
    topics: [결제-연동]
    content: [{text: "PG사로 A사를 선정한다.", cite: L23}]
    background: [{text: "비교표상 수수료는 A사 2.2%, B사 2.8%, C사 2.5%였다.", cite: L17}]
  - type: decision
    key: t2
    slug: 연동완료목표-6월중순
    title: "결제 연동 완료 목표: 6월 중순"
    topics: [결제-연동]
    supersedes: [D-0001]                # '5월 말 → 6월 중순으로 연기' = 명시적 변경
    content: [{text: "연동 완료 목표를 5월 말에서 6월 중순으로 연기한다.", cite: L31}]
    background: [{text: "스펙 문서를 아직 받지 못해 5월 말 목표는 무리라고 판단했다.", cite: L26-L27}]
  - type: action
    slug: A사-연동스펙-확보
    title: A사 연동 스펙 문서 확보
    owner: 박준서
    due: 2026-05-21                     # 원문 (~5/21)
    topics: [결제-연동]
    related_decisions: ["@pg_a"]
    content: [{text: "박준서가 A사 연동 스펙 문서를 확보한다. 기한 5/21.", cite: L39}]
  - type: action
    slug: 온보딩-이탈률-분석
    title: 온보딩 구간별 이탈률 분석
    owner: 최민아
    due: 2026-05-28
    topics: [온보딩-개선]
    content: [{text: "최민아가 온보딩 구간별 이탈률을 분석한다. 기한 5/28.", cite: L40}]
update:
  - id: Q-0001
    resolved_by: "@pg_a"
    history: {text: "회의에서 A사로 선정되어 해결되었다 ([[@pg_a]]).", cite: L23}
  - id: A-0001                          # 원문 '- [x] 박준서 — PG사 비교표 (완료)'
    status: done
    history: {text: "회의에서 완료로 기록되었다.", cite: L41}
  - id: D-0001                          # 생략해도 자동 처리. 이력 문장을 직접 쓰고 싶을 때만
    history: {text: "회의에서 6월 중순으로 연기되어 [[@t2]]로 대체되었다.", cite: L31}
```

## 8. 예시 B — 사람 확인을 거친 대체·주제 종료 (2026-07-23, 형식 B)

원문 L31 `**연동 완료 목표: 8월 중순**` 에는 변경 표시가 없어 사람에게 물었고, "대체"로 답을 받았다.

```yaml
raw: raw/meetings/2026-07-23_TEAM1_제품주간회의.md
today: 2026-12-10
topics:
  백엔드-충원: 백엔드 충원
topic_status:
  온보딩-개선: closed        # L22 "온보딩 개선 건 종료"
summary:
  - {text: "온보딩 A/B 결과 3단계 이탈률이 42% → 27%로 줄었다.", cite: L17}
  - {text: "B안을 전면 적용하고 온보딩 개선 건을 종료했다.", cite: L22}
  - {text: "에스컬레이션으로 A사 테스트 계정이 발급되어 개발에 착수했고, 연동 완료 목표를 8월 중순으로 잡았다.", cite: L26-L31}
  - {text: "A사 커뮤니케이션은 영업 라인을 경유하기로 했다.", cite: L32}
create:
  - type: decision
    slug: 온보딩-B안-전면적용
    title: 온보딩 B안 전면 적용, 온보딩 개선 건 종료
    topics: [온보딩-개선]
    content: [{text: "B안을 전면 적용하고 온보딩 개선 건을 종료한다.", cite: L22}]
    background: [{text: "A/B 결과 3단계 이탈률이 42% → 27%로 줄고, 전체 가입 완료율은 18% 상승했으며, 결제 미등록 유저 증가는 없었다.", cite: L17-L19}]
  - type: decision
    slug: 카드스캔-Q4
    title: 카드 스캔(2차)은 Q4로
    topics: [온보딩-개선]
    content: [{text: "카드 스캔(2차)은 Q4로 한다.", cite: L23}]
  - type: decision
    key: t6
    slug: 연동완료목표-8월중순
    title: "결제 연동 완료 목표: 8월 중순"
    topics: [결제-연동]
    supersedes: [D-0005]          # 원문에 변경 표시 없음 → 사람에게 확인받음 (note 참고)
    content: [{text: "연동 완료 목표는 8월 중순이다.", cite: L31}]
    background:
      - {text: "에스컬레이션으로 A사 테스트 계정이 이틀 만에 발급되어 개발에 착수했고, 3주 정도 예상된다.", cite: L26-L27}
      - {text: "같은 회의에서 박준서의 결제 연동 개발 완료 기한을 8/13으로 잡았다.", cite: L39}
      - {text: "원문에는 변경 표시(→, 연기)가 없다. [[D-0005]] 를 대체하는 것으로 사람이 확인했다 (wiki/log.md 2026-12-10).", cite: L31}
  - type: decision
    slug: A사-소통-영업라인
    title: A사 커뮤니케이션은 영업 라인 경유
    topics: [결제-연동]
    content: [{text: "A사 커뮤니케이션은 영업 라인을 경유한다.", cite: L32}]
    background: [{text: "이지혜는 앞으로 A사 관련 요청은 실무 창구 말고 영업 라인으로 바로 가자고 했다.", cite: L28}]
  - type: action
    slug: 결제연동-개발완료
    title: 결제 연동 개발 완료
    owner: 박준서
    due: 2026-08-13
    topics: [결제-연동]
    related_decisions: ["@t6"]
    content: [{text: "박준서가 결제 연동 개발을 완료한다. 기한 8/13.", cite: L39}]
  - type: action
    slug: 백엔드-채용공고
    title: 백엔드 채용 공고
    owner: 이지혜
    due: 2026-07-30
    topics: [백엔드-충원]
    content: [{text: "이지혜가 백엔드 채용 공고를 올린다. 기한 7/30.", cite: L40}]
    background: [{text: "결제 연동 후 정산 자동화까지 해야 하는데 인력이 부족하다는 의견이 나왔다.", cite: L35}]
update:
  - id: D-0005
    history: {text: "회의에서 8월 중순 목표로 대체되었다 ([[@t6]]). 원문에 변경 표시가 없어 사람이 대체로 확인했다.", cite: L31}
  - id: A-0010
    status: done
    history: {text: "회의에서 완료로 기록되었다.", cite: L41}
  - id: A-0011
    status: done
    history: {text: "회의에서 완료로 기록되었다.", cite: L42}
note: "D-0005 → D-0012 대체는 원문(L31)에 변경 표시가 없어 사람에게 확인받아 처리함. 근거: 같은 항목명 '연동 완료 목표', 7월 초 경과, 같은 회의 L39 개발 완료 기한 8/13."
```

이 두 예시를 포함한 6개 changeset 으로 빈 위키에서 다시 만든 결과는 기존 위키와 frontmatter 가 같다 (2026-12-10 rebuild 시험).
