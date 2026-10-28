# HTTP 저장 무결성 — Task Master 수행 기록

2026-10-28. [실행 계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md)의 U01–U09 전체 수행 승인을 받아 순차 진행한다. 등록 시점 계획과 현재 Task Master 상태를 구분한다.

## 1.1 — 온도 fact 닫기 오류 뒤 중복 저장 방지

- 기준 commit: `9b2568d8` (계획 등록). 변경 파일은 `backend/FacilityData/spot_observation_fact.py`, `backend/tests/test_spot_observation_fact.py`다.
- RED: 실제 파일 쓰기 후 닫기 오류를 발생시키면 키가 `audit:1, audit:1, audit:2`로 남았다. 명명한 회귀 시험 exit 1.
- 수정: 쓰기 전에 ID·원래 파일 식별자·위치·길이·CSV bytes의 hash를 고정한다. 닫기가 확인된 실패의 재시도는 해당 범위의 실제 bytes를 대조하고 이미 쓰인 행을 다시 append하지 않는다. 미확정 append는 정상 manifest로 게시하지 않는다.
- 큰 본문 사본을 유지하는 초기 구현은 기존 spool 예산 시험에 실패했다. 추가 StringIO 사본을 없애고 CSV를 해시 계산기에 순차 렌더링한 뒤 기존 writer로 쓰도록 변경했다. 실패 로그도 보존했다.
- 최종 관련 회귀: fact + queue **104개 통과, 0 skip**, 24.587초, exit 0. 확보된 F01 자료의 SHA256을 검사하고 해당 실행에 포함했다.
- ruff 대상 2파일과 프로젝트 mypy 13파일: 각각 exit 0. `git diff --check`: exit 0.
- 증거: `C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/1.1-verification.json`. 명령·전체 로그·source 파일 해시를 포함한다.
- 한계: 1.1의 닫기 오류 후 중복 저장 행동만 완료다. 1.2 부분 write/flush와 읽기 close 경계, 1.3 동일 ID 충돌, 1.4 재시작/실제 owner/종료 연결은 이어서 검증한다. 전체 health·새 설치본·운영 적용 완료가 아니다.

## 1.2 진행 — 복구 reader의 닫기 불확실성

- `test_fact_retry_reader_close_failure_stays_unconfirmed`: 실제 복구 reader를 닫지 못한 뒤 다음 시도가 정상 처리되는 RED(exit 1)를 확인했다. 원래 기록 bytes와 spool을 유지하고 수동 복구 상태를 보존하도록 수정한 뒤 GREEN(exit 0).
- fact/queue 관련 105개 통과·0 skip, 24.388초, exit 0. ruff·mypy·diff 검사 exit 0. 전체 로그는 위 증거 폴더의 `1.2-reader-*.log`다.
- 이 결과는 읽기 close 경계의 완료이며, 1.2의 부분 write/flush 행 보존 대조를 이어서 진행한다.

## 현재 상태

U01 진행 중. 나머지 U02–U09는 대기 상태다. 실제 상태는 `.taskmaster/tasks/tasks.json`을 따른다. 서버·장비·운영 설정·기존 자료를 변경하지 않았다.
