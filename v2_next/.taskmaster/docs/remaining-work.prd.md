<context>

# Overview

SmartFactoryLogger의 현재 미완료를 한 번에 한 행동씩 수행할 수 있는 Task Master 실행 계획으로 관리한다. 이번 목표는 계획 등록·분해·검증이며 제품 구현, 서버 적용, master 병합 자체를 지금 수행하는 것이 아니다.

기준 소스는 `896727c2220f44b557a44917a8f633739144ec58`, 브랜치는 `codex/production-release-risk-validation-20261010`이다. 요구사항 원본은 `docs/04-report/http-persistence-integrity-remaining-20261028.report.md`의 U01–U09, 상세 계약은 `docs/01-plan/features/http-persistence-integrity.plan.md`의 r4 7단계·17개 시험 명세다. 두 문서의 범위를 축소하지 않는다.

# Core Features

1. **U01**: 온도 원시 fact의 쓰기/flush/close 불확실성을 같은 ID·고정 내용으로 복구한다. 임시 실제 writer에서 닫기 오류 뒤 `audit:1, audit:1, audit:2` 중복 저장이 재현됐다. 이것을 첫 작업의 실패 재현으로 고정한다.
2. **U02**: 설정 변경 전 접수는 이전 목적지, 변경 후 접수는 새 목적지·세대로 연결한다. owner별 상태는 분리하고 예산은 합산한다.
3. **U03**: 필수 CSV sidecar의 실패·복구를 CSV/trace와 함께 현재 가용성·종료 판정에 연결한다.
4. **U04**: CSV·온도 fact·이미지 취득의 생산/제외/거절/접수와 required 출력별 상태, 실제 파일과 종료 증거를 독립 대조한다.
5. **U05**: 남은 임시 사본·초기 읽기·sidecar 비용, 별도 객체/이력 인덱스 비용, 접수 전 지연을 측정하고 필요한 상한을 완성한다.
6. **U06**: freshness와 저장 상태를 화면에서 구분하고, 공개 API·manifest·validator의 설정/버전/운영 budget 계약을 일치시킨다.
7. **U07**: 이미지 초기 reader/owner 교체, spool append/unlink 경쟁, 시작 취소 및 비-poll producer 잔여 상태를 먼저 재현·검증한 뒤 실패한 부분만 수정한다.
8. **U08**: 17개 명세의 기존 증거를 재사용해 빠진 경계만 보완하고 최종 전체 검사·새 빌드·격리 설치 검증을 완료한다.
9. **U09**: 검증된 최종 소스를 master에 통합하고 원격 반영을 검증한다.

# User Experience

개발 담당자는 MCP `next_task`로 실행 가능한 다음 작업을 선택하고 `get_task`로 상세/완료 조건을 읽는다. 작업자는 최신 온도·이미지가 표시돼도 저장 문제를 알아볼 수 있어야 한다. 저장 억제를 센서 오류와 혼동하지 않는다. 운영 승인된 화면 관찰과 이번 개발 시험은 구분한다.

</context>
<PRD>

# Technical Architecture

기존 구성요소를 확장한다. 새로운 저장 계층을 별도 제품처럼 다시 만들지 않는다.

- `SpotObservationFactWriter` / `SpotObservationQueue`: 원시 fact, spool, 접수 ID, 예약 및 owner 수명.
- `CSVLoggerService`: 고정 write config, required sink, admission ledger, 부분 쓰기 복구와 sidecar.
- `SpotImageCaptureWriter` / `spot_api` capture worker: JPEG/fact, 세대별 목적지, 초기화·복구·자원 해제.
- `StoragePressureMonitor`와 목적지별 sample provider: UI와 무관한 감시, 현재/이전 세대 상태, 단계 예정 시각.
- `persistence_validation.py`, `validate_csv_v2_shadow.py`, `validate_spot_image_files.py`: 기존 CSV/선택 이미지 검사를 전체 생산 범위 대조로 연결.
- `service.py`, 프런트 DTO/mapper, `SpotWidget`, `useSpotViewModelEffects`: 공개 상태와 화면 소비.
- `package.json`의 실제 health 명령, `scripts/deploy.ps1`의 프런트/PyInstaller, `npm run dist`: 검사와 산출물 생성. portable/ZIP 생성과 NSIS 설치본을 구분.

# Development Roadmap

기능적 범위와 완료 조건을 기준으로 12개 상위 작업으로 분해한다. 일수/완료 시각을 임의로 약속하지 않는다.

| Task | U 항목 | 결과 | 실제 선행 작업 |
|---|---|---|---|
| 1 | U01 | 온도 fact 불확실 쓰기의 동일 ID 복구 | 없음 |
| 2 | U02 | 온도 fact 목적지/세대 전환 | 1 |
| 3 | U03 | required sidecar 상태 연결 | 없음 |
| 4 | U07 | 이미지 reader/owner 교체 불확실성 검증·보완 | 없음 |
| 5 | U07 | spool append/unlink 파일 식별 경쟁 검증·보완 | 1 |
| 6 | U07 | 시작 취소/비-poll 잔여 producer 수명 검증·보완 | 2, 4 |
| 7 | U05 | 최종 owner 구성의 예산·지연 계측 | 2, 3, 4, 5 |
| 8 | U04 | 세 저장 경로의 생산/접수/파일/종료 대조 | 1, 2, 3, 4, 5, 6, 7 |
| 9 | U06 | 공개 계약과 화면·관측 참조 의미 연결 | 8 |
| 10 | U08 | 17개 명세의 누락 없는 증거 대응 | 6, 7, 8, 9 |
| 11 | U08 | 최종 health·검증 도구·새 설치본 검증 | 10 |
| 12 | U09 | 최종 master 통합과 원격 확인 | 11 |

# Logical Dependency Chain

권장 수행 순서는 1→2→3→4→5→6→7→8→9→10→11→12다. DAG에는 실제 선행 조건만 넣는다. 1/3/4가 동시에 ready여도 같은 파일·owner 상태에 영향을 주므로 한 담당자가 하나씩 실행한다. 의존관계가 없다는 이유로 병렬 에이전트를 시작하지 않는다.

각 하위 작업은 하나의 관찰 가능한 행동 또는 검증 결과를 다룬다. 구현 시 기존 시험에 실패 재현 → 최소 수정 → 관련 회귀 순서로 수행한다. U07은 아직 모두 결함으로 확정된 것이 아니므로 먼저 실제 구성요소로 확인한다. 정상임을 확인한 경우 불필요한 코드 변경 없이 근거로 닫는다.

# Completion and Verification

- 모든 구현 작업은 현재 `pending`으로 등록한다. 계획 생성 성공을 제품 완료로 표시하지 않는다.
- parent를 done으로 바꾸면 하위 상태도 전파될 수 있으므로, 모든 하위 완료 근거를 먼저 확인한다. cancelled는 도구에서 의존성 충족으로 취급될 수 있으나 이 프로젝트의 필수 요구사항을 면제하지 않는다.
- 완료 기록에는 source commit, 실제 명령, 종료 코드, 전체 로그 경로, expected/actual, 제한과 대응 명세 ID가 포함돼야 한다.
- 기존 backend 1,226개 통과·0 skip(F01 포함)는 재사용 가능한 기준일 뿐 신규 계약 전체 PASS가 아니다. F01 자료는 이미 있으며 사용자에게 다시 요청하지 않는다.
- U08의 17개 명세는 RV01–RV09, RR-T01–RR-T04, FR-T01–FR-T04다. R01–R06/RR01–RR04/FR01–FR03/IC01–IC04를 해당 명세에 연결한다. FR-T04와 RR-T04의 같은 fixture를 독립 성공으로 중복 계산하지 않는다.
- actual dispatch 이전 억제와 이전에 발송된 요청 완료, NORMAL 주기 대기와 저장 압력, 현재 가용성과 과거 무결성을 분리한다.
- 같은 값의 서로 다른 poll 10개=관측 10개, 동일 poll 참조 행 10개=관측 1개+참조 10개를 검증한다.
- 최종 검사와 빌드의 source tree를 결합한다. 병합으로 코드가 달라지면 영향받는 검사/산출물 검증을 다시 한다.

# Risks and Mitigations

- 불필요한 전체 백업·중복 백업을 만들지 않는다. 기존 원본·검증 기록·보호 stash·승인 설치본은 보존한다.
- 미서명 내부 운영 방침을 유지한다. 서명 인증서, 비사용 Low Signal 물리 시험, 과거 손상 자료의 전면 복구를 이번 개발 계획의 새 차단 조건으로 만들지 않는다.
- 장비 통신과 운영 서버 적용은 이 계획 작성 작업에 포함하지 않는다. 코드 시험은 임시 파일·loopback·기존 격리 VM 범위에서 설계한다. 별도 승인 없이 실제 장비/운영 설정을 변경하지 않는다.
- 새 계획이 기존 현장 예외 승인과 원시 FAIL/INCOMPLETE를 다시 쓰지 않는다. 기존 120분 현장 시험을 자동 반복하지 않는다.
- payload 상한과 RSS/과거 키 인덱스 비용을 구분한다. 상세 추적 한도 초과를 성공 값으로 채우지 않는다.

# Appendix — 공식 자료와 이번 적용 방식

공식 저장소가 연결하는 문서를 2026-10-28 확인했다:

- [공식 저장소](https://github.com/eyaltoledano/claude-task-master)
- [PRD 작성](https://tryhamster.com/docs/taskmaster/getting-started/quick-start/prd-quick): 목적·기존 맥락·제약을 명시하고 `.taskmaster/docs`에 저장.
- [Task Structure](https://tryhamster.com/docs/taskmaster/capabilities/task-structure): title/description/details/testStrategy/priority/dependencies/subtasks 필드 사용.
- [Dependencies](https://tryhamster.com/docs/taskmaster/task-workflow/dependencies): 필요한 선행 조건만 연결하고 참조 누락/순환을 검증.
- [MCP Tools](https://tryhamster.com/docs/taskmaster/capabilities/mcp): add_task/add_subtask/get_tasks/get_task/next_task로 등록·조회.
- [공식 add_task 구현](https://github.com/eyaltoledano/claude-task-master/blob/main/mcp-server/src/tools/add-task.js): prompt를 통한 자동 생성 외에 title/description/details/testStrategy를 직접 지정하는 경로 지원.

이미 코드 감사로 요구사항이 확정돼 있으므로 이 PRD와 정확한 완료 조건을 **MCP의 명시 필드로 등록**한다. `parse_prd`/AI complexity/AI expand 실행 결과를 사용했다고 주장하지 않는다. 고위험 복합 항목은 아래 작업의 실제 경계별 하위 단계로 직접 분해하며, 도구가 저장한 task 목록을 다시 읽고 검증한다.

</PRD>
