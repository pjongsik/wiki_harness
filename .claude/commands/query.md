---
description: 위키에서 질문에 답한다. 답에는 raw 인용을 단다 (SSOT.md §6.2)
argument-hint: "<질문>"
---

SSOT.md §6.2 Query 를 실행한다. 질문: $ARGUMENTS

1. `wiki/index.md` 를 먼저 읽고, 관련 주제 → 엔티티 → 회의 요약 순으로 읽는다.
2. **지금 유효한 것**을 물으면 `decided` / `open` 만으로 답한다. 바뀐 이력이 중요하면 `supersedes` 체인과 타임라인을 함께 보여 준다.
3. 숫자·날짜·금액·정확한 발언이 들어가는 답은 인용된 `raw/` 원문 줄을 **다시 읽어** 확인하고 원문 그대로 쓴다.
4. 문장마다 인용(`raw/...#L..`)을 단다. 위키에 근거가 없으면 "회의록에 기록이 없다"고 답한다. 추측으로 채우지 않는다.
5. 다시 쓸 만한 답(여러 회의를 엮은 정리, 비교표 등)이면 사람에게 물어본 뒤
   `wiki/syntheses/<슬러그>.md` (`type: synthesis`, `title`, `as_of: <오늘>`, `question`)에 저장하고,
   `wiki/log.md` 에 `## [<오늘>] query | <슬러그>` 를 추가하고 `python scripts/validate.py` 를 통과시킨다.
