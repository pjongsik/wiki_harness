---
description: wiki/ 를 raw/ 만으로 다시 만들어 기존 위키와 비교한다 (SSOT.md §6.4)
---

SSOT.md §6.4 Rebuild 를 실행한다. 시작 전에 사람에게 진행 여부를 확인한다.

1. 기존 위키를 보관한다: `wiki/` 를 `.rebuild/wiki.prev/` 로 복사한다 (`.rebuild/` 는 git 에 넣지 않는다).
2. `wiki/` 를 비우고 `index.md`(next_ids 1 부터), `log.md`, `glossary.md` 초기 상태로 되돌린다.
   단, 기존 `log.md` 는 추가 전용이므로 지우지 말고 보관본에서 그대로 가져온다.
3. `raw/meetings/` 와 `raw/notes/` 의 모든 원본을 **파일명(날짜) 순으로** `/ingest` 절차대로 하나씩 반영한다.
   충돌 질문이 나오면 이전 위키에서 사람이 내린 판단(log.md 기록)을 참고하되, 확실하지 않으면 멈추고 묻는다.
4. `python scripts/validate.py` 통과.
5. `python scripts/compare_wiki.py .rebuild/wiki.prev wiki` 로 비교한다.
6. `wiki/log.md` 에 `## [<오늘>] rebuild | 전체` 와 차이 요약을 추가한다.
7. 차이를 사람에게 보고한다. 차이가 있으면 어느 쪽이 맞는지 원문 인용과 함께 설명한다.
   사람이 새 위키를 받아들이면 커밋 `rebuild: 전체`, 아니면 `.rebuild/wiki.prev` 로 되돌린다.
