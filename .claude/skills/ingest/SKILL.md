---
name: ingest
description: "Use when the user wants to ingest meeting notes into this project's SSOT meeting wiki - reflect new raw/meetings or raw/notes files into wiki/ decisions, actions, open questions, topics and people pages with line citations. WHENEVER the user says ingest, /ingest, wiki ingest, update the wiki from the meeting notes, hoeuirok ingest, wiki saengseong, wiki banyeong, or says a new meeting file was added to raw. Examples - ingest the new meeting, reflect the 07-30 meeting into the wiki, build the wiki from raw, process the pending meeting notes. Do not use for answering questions from the wiki, lint, rebuild, or for adding or editing files in raw."
---

# ingest — 회의록을 위키에 반영한다 (SSOT.md §6.1)

> **Version 1.0.0** · Pattern: Sequential Workflow · Type: Business Process Automation

최상위 규칙은 `SSOT.md` 다. 이 스킬과 다르면 SSOT.md 가 이긴다.
일은 둘로 나뉜다. **판정**(무엇이 결정·액션·안건이고 무엇을 대체하는가)은 LLM 이 회의록을 읽고 **changeset YAML** 에 적는다.
**쓰기**(ID 발급, 페이지, 각주, 주제·목차·사람 페이지 재생성, log, 검증)는 `scripts/wiki_apply.py` 가 한다. 위키 페이지를 손으로 쓰지 않는다.

## 0. 대상 확인

1. `python scripts/lint.py` 의 "ingest 대기 원본" 목록을 본다.
   대상이 없으면 "raw/meetings/ 에 회의록을 넣어 주세요"라고 알리고 끝낸다. LLM 은 회의록을 받아 raw/ 에 저장하지 않는다.
2. 대기 원본 중 이미 ingest 된 최신 회의보다 **이른 날짜**가 있으면 ingest 하지 말고 `/rebuild` 를 제안한 뒤 멈춘다
   (lint 가 "rebuild 제안"으로 표시한다. wiki_apply.py 도 거부한다).
3. 여러 개면 **파일명(날짜) 순으로 하나씩** 1~7 을 반복한다. 한 파일의 커밋이 끝나야 다음 파일로 간다.
   사람에게 물을 것이 생긴 파일에서 멈추면, 그 앞 파일들은 커밋까지 끝낸 상태로 둔다.

## 1. 형식 판정과 검사 (SSOT.md §3)

- 원본 **전체**를 줄 번호와 함께 읽는다 (`cat -n <파일>`). 인용 줄 번호는 반드시 이 출력에서 센다.
- 머리말에 `회의일`이 있으면 **형식 B(Notion 가져오기)**, 아니면 **형식 A(표준 템플릿)**.

| 형식 | 필수 |
|---|---|
| A 회의록 (`raw/meetings/`) | 머리말 `date`, `title`, `attendees` |
| A 정정 메모 (`raw/notes/`) | 머리말 `date`, `title`, `author` |
| B Notion | 머리말 `회의일`, `참석`, 본문 첫 `# ` 제목 |

- 파일명 날짜 = 회의 날짜인지 확인한다. `python scripts/validate.py` 의 "템플릿 위반, ingest 불가" 경고도 본다.
- 어기면 위키를 건드리지 않는다. 어느 줄이 어떻게 틀렸는지 보고하고 멈춘다. 원본을 고치지 않는다(고칠 수도 없다 — hook 이 막는다).

## 2. 추출

각 항목의 **줄 번호**를 적어 둔다. 용어·약어는 glossary 후보로 모은다.

**형식 A** — `## 결정`, `## 액션 아이템`, `## 미결 안건` 의 항목만 엔티티 후보다. `## 논의` 는 맥락(배경 문장)으로만 쓴다.

**형식 B** — SSOT.md §3 "형식 B" 표를 따른다:
- 회의 요약의 `date` = `회의일`, `attendees` = `참석`에서 괄호 속 역할을 뗀 이름 목록, `title` = `# ` 제목. (wiki_apply.py 가 원본에서 직접 읽는다.)
- 결정 = 모든 `### 결정` 아래 항목(항목 하나 = 결정 하나) + 목록 안의 굵은 글씨 `**결정: …**` 문장.
- 결정 위치의 항목 중 "보류", "재논의", "다음 회의에서 ~" 는 **결정이 아니라 미결 안건**이다. 안건 제목은 그 항목의 `## ` 소제목에서 가져온다. 이미 같은 안건이 open 이면 새로 만들지 않고 `discussed` 로 갱신한다.
- 액션 = `## 액션 아이템`의 `- [ ] 담당 — 내용 (~M/D)`. 기한 연도는 회의일 연도(기한 월 < 회의 월이면 다음 해). `(~…)` 가 없으면 `due: null`. `- [x] … (완료)`/`(취소)` 는 같은 담당자의 open 액션을 닫는다.
- `## 안건`, 소제목 아래 발언, `## 기타` 에서는 아무 엔티티도 만들지 않는다. 예: `## 기타`의 "담당자 미정" 일은 액션이 아니다.
- 결정 항목이 `이전값 → 새값`이거나 "변경/연기/재연기/철회"이고 대상이 기존 결정 하나로 특정되면 명시적 변경이다. 새 값만 적혀 있으면(예: `연동 완료 목표: 8월 중순`) 명시가 없는 것이므로 3단계에서 사람에게 묻는다.
- 형식 B 에는 `project` 가 없다. 주제 슬러그는 안건 소제목을 보고 정한다(예: `결제-연동`, `정산-주기`). 이 분류는 LLM 판단이므로 인용하지 않는다.

## 3. 기존 엔티티와 대조 — 판정

`wiki/index.md`, 관련 주제 페이지, 엔티티 frontmatter 를 읽고 항목마다 판정한다. 오른쪽 열은 changeset 에 적는 방법이다.

| 항목 | 처리 | changeset |
|---|---|---|
| 새 결정 | `status: decided`. 원문이 "검토", "제안" 수준이면 `proposed` | `create: - type: decision` (`status: proposed` 선택) |
| "(○○ 결정을 변경)" 명시 / 형식 B 의 명시적 변경 | 새 결정 `decided` + 기존 결정 `superseded` (쌍으로) | 새 결정에 `supersedes: [D-…]`. 기존 쪽은 스크립트가 자동으로 맞춘다. 이력 문장을 직접 쓰려면 `update: - id: D-…` 에 `history` 만 |
| 명시 없이 기존 결정과 달라 보임 | **처리하지 말고 멈춰서 사람에게 묻는다.** 어느 결정과 어떻게 다른지 인용과 함께 보여 준다 | 답을 받은 뒤 `supersedes` 로 적고 `note:` 와 새 결정 `background` 에 "사람이 확인함"과 근거를 남긴다 |
| 대체 없는 철회 명시 | 기존 결정 `reverted` | `update: - {id: D-…, status: reverted, history: …}` |
| 새 액션 | `status: open`. 담당·기한이 원문에 없으면 `null` | `create: - type: action` (`owner`, `due`) |
| `- [x] ... (완료)` / `(취소)` | 해당 액션 `done` / `dropped`, `closed_in` = 이번 회의 | `update: - {id: A-…, status: done 또는 dropped, history: …}` |
| 새 미결 안건 | `discussed_in: [이번 회의]` | `create: - type: question` |
| 기존 안건 재등장 | `discussed_in` 에 이번 회의 추가 | `update: - {id: Q-…, discussed: true, history: …}` |
| 결정이 안건을 해결 (원문에 드러남) | 안건 `resolved`, `resolved_by: D-…` | `update: - {id: Q-…, resolved_by: "@키" 또는 D-…, history: …}` |
| 같은 회의 안에서 의견이 뒤집힘 | 마지막 합의만 결정으로 기록 | 마지막 합의만 `create` |

- 어느 기존 항목인지 애매하면 새로 만들지 말고 사람에게 묻는다.
- 주제가 끝났다고 원문에 있으면("○○ 건 종료") `topic_status: {슬러그: closed}`.

## 4. changeset 작성

`.ingest/<원본 파일명에서 .md 를 뺀 것>.yaml` 에 Write 도구로 쓴다 (`.ingest/` 는 git 에 넣지 않는다).
**스키마·필드·전체 예시는 `references/changeset-format.md` 를 읽고 따른다** — 처음 쓰거나 필드가 기억나지 않으면 반드시 읽는다.

핵심만:
- 모든 사실 문장은 `{text, cite}`. `cite` 는 이 원본의 `L23`, `L26-L31`, 다른 원본이면 `raw/...md#L5`.
- 숫자·날짜·금액·고유명사·발언은 원문 그대로(SSOT §5-3). 요약하거나 반올림하지 않는다.
- 새 엔티티의 ID 는 적지 않는다(스크립트가 `next_ids` 에서 발급). 같은 changeset 안에서 가리키려면 `key:` 를 달고 `"@키"` / 본문에서는 `[[@키]]`.

## 5. 적용 (페이지 쓰기·log)

```bash
python .claude/skills/ingest/scripts/wiki_apply.py .ingest/<파일>.yaml --check   # 검사만
python .claude/skills/ingest/scripts/wiki_apply.py .ingest/<파일>.yaml           # 반영
```

스크립트가 하는 일 (SSOT §4·§8 그대로):
- 엔티티 페이지: SSOT.md §4 스키마, 본문은 사실 문장마다 각주 인용. 기존 엔티티는 `## 이력` 줄·각주·`sources` 추가.
- 주제 페이지: 없으면 만든다. `## 현재 상태` 는 유효 결정·진행 중 액션만으로 쓰고 문장마다 인용. 세 목록은 frontmatter 기준으로 다시 만든다. `## 타임라인` 에 변화 추가. `updated_by` 갱신.
- 회의 요약 `wiki/meetings/<원본 파일명>.md`: `created`, `updated`, `ingested_at: <오늘>`.
- 사람 페이지: 참석자·담당자마다 갱신 또는 생성.
- glossary: 새 용어 추가 (첫 등장 인용).
- `wiki/index.md`: 표 갱신, `next_ids` 를 발급한 만큼 올린다.
- `wiki/log.md` 맨 끝에 추가 (`note:` 가 있으면 함께):
  ```
  ## [<오늘>] ingest | <원본 파일명>
  - created: D-…, A-…, Q-…
  - updated: D-…(superseded), A-…(done)
  ```

종료 코드: `0` 반영·검증 통과 / `1` 반영했으나 validate 오류 / `2` 검사 실패로 **아무것도 쓰지 않음**.

## 6. 검증

스크립트가 마지막에 `scripts/validate.py` 를 돌린다. 오류가 0 이 될 때까지 changeset 을 고쳐 다시 적용한다
(종료 코드 1 이면 `git checkout -- wiki` 로 되돌린 뒤 다시). 원본(raw)은 고치지 않는다.
원본 쪽 문제로 통과할 수 없으면 멈추고 보고한다.

## 7. 커밋

git 저장소면 원본 하나에 커밋 하나: `git add wiki && git commit -m "ingest: <원본 파일명>"`. raw 는 사람이 넣은 그대로 둔다.

## 보고

마지막에 사람에게: (1) 만든·바꾼 엔티티 목록, (2) 물어볼 것(명시 없는 변경, 애매한 대응 등), (3) validate 결과.
lint 의 기한 초과 액션 중 논의 내용상 끝난 듯한 것은 "완료 표시가 없어 열어 둠"이라고 따로 알린다.

## Gotchas (실제 ingest 에서 겪은 것)

1. **"### 결정" 아래라도 결정이 아닌 것이 있다.** "PG사 비교 후 다음 회의에서 선정", "결론 보류. 다음 회의에서 재논의" 는 미결 안건이다. 결정으로 만들면 유효 결정 목록이 거짓이 된다.
2. **변경 표시 없는 새 값은 반드시 묻는다.** 07-23 `연동 완료 목표: 8월 중순` 처럼 같은 항목명이고 맥락상 거의 확실해도 규칙상 사람 확인이 필요하다. 같은 회의의 액션 기한(`~8/13`)은 근거일 뿐 변경 표시가 아니다. 답을 받으면 `note:` 와 새 결정 배경에 근거를 남긴다.
3. **논의에 "받았음", "배포 완료"가 있어도 액션을 닫지 않는다.** `[x] (완료)` 가 있을 때만 닫는다. 닫힌 듯한 액션은 보고만 하고, 정정은 사람이 `raw/notes/` 메모로 한다.
4. **형식 B 기한에는 연도가 없다.** `(~4/23)` → 회의일 연도로 `2026-04-23`. 기한 월이 회의 월보다 작으면 다음 해. 스크립트는 `5/21` 같은 값을 거부한다.
5. **같은 안건이 다시 보류되면 새 Q 를 만들지 않는다.** 소제목이 "정산 주기 재논의" → "정산 주기"처럼 달라도 같은 안건이면 `discussed: true`. 3회 이상 보류되면 lint 가 보고한다.
6. **raw 를 언급하는 셸 명령은 hook 이 막는다.** `sed -i`, 리다이렉트, `python -c` 안에 `raw/` 와 쓰기가 같이 있으면 대상이 wiki 여도 차단된다. 파일은 Write/Edit 도구로 쓰고, changeset 은 `.ingest/` 에 둔다. 우회하지 않는다.
7. **파생 페이지(주제·목차·사람)를 손으로 고치지 않는다.** 다음 ingest 때 스크립트가 frontmatter 로 다시 만들어 손으로 고친 내용은 사라진다. 바꾸고 싶으면 엔티티나 changeset 을 고친다.
8. **"○○ 건 종료"로 주제를 닫아도 그 주제의 open 액션은 그대로다.** 완료 기록이 없기 때문이다. 보고에 "종료된 주제에 열린 액션 N건"을 적는다.
9. **참석자 이름에서 역할 괄호를 뗀다.** `이지혜(PM)` → `이지혜`. 사람 페이지와 validate 대조가 이름 기준이다(스크립트가 원본에서 직접 읽으므로 changeset 에 적지 않는다).
10. **인용 줄 번호는 `cat -n` 출력에서 센다.** 머리말 `---` 도 줄에 포함된다. 범위를 넘으면 스크립트가 거부한다.

## 테스트 (활성화)

- 활성화: "raw에 새 회의록 넣었어, ingest 해줘" / "07-30 회의를 위키에 반영해" / "대기 중인 회의록 다 처리해"
- 비활성화: "다음 회의 때 확인할 게 뭐야?"(→ /query) / "위키 점검해줘"(→ /lint) / "raw 회의록 오타 고쳐줘"(→ 거절, 사람이 정정 메모)
