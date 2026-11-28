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

### 1.2 추가 대조 완료

`test_failed_fact_write_preserves_fixed_row_or_uncertain_tail`에서 부분 write 후 예외·짧은 write·완료 후 flush 오류·쓰기 전 오류·닫히지 않은 writer의 5가지 경계를 실제 파일로 대조했다. 첫 실행부터 통과했으므로 새로운 RED라고 부르지 않는다. 손상/닫기 불확실 원본과 spool을 보존하고 정상 manifest를 차단하며, 완전 행/미기록 행만 동일 내용으로 재사용·복구했다. multiline·한글·비BMP 문자를 포함한다. 단일 시험 exit 0, ruff exit 0; 직전 구현 상태의 105개 회귀와 mypy 결과를 함께 사용한다. 1.2 완료, 1.3/1.4는 미완료다.

## 1.3 진행 — 동일 ID 내용 충돌

- `test_same_fact_key_with_different_content_is_rejected`에서 같은 ID에 다른 온도를 전달해도 실패로 기록하지 않는 RED를 확인했다(exit 1). 현재 실행과 재시작 후 실행 모두를 대조했다.
- ID별 CSV 내용 해시를 기억하고 충돌하면 `fact_content_conflict`와 수동 복구 상태를 남긴다. 원래 CSV는 변경하지 않고 충돌 입력은 스풀에 보존한다. 같은 ID·같은 내용은 다시 쓰지 않는다.
- GREEN와 관련 fact/queue 107개 통과·0 skip, 25.183초, exit 0. F01 포함. ruff·mypy·diff 검사 exit 0. 전체 로그는 증거 폴더의 `1.3-conflict-*.log`다.
- 스풀 재생에도 내용 대조를 연결했으나 해당 경로의 충돌 원본·복구 위치 보존 검증은 아직 남아 있다. 1.3을 완료 처리하지 않았으며 1.4도 대기다.

### 1.3 스풀 경로 대조 완료

`test_spool_replay_compares_existing_fact_content`는 실제 CSV와 재시작 후 읽는 JSONL 스풀을 사용한다. 같은 내용은 원문을 바꾸지 않고 잔량 0, 다른 내용은 원문·스풀·잔량 1을 보존하고 충돌 및 수동 복구 상태를 유지했다. 예상대로 첫 실행 GREEN(exit 0), ruff exit 0. 기존 107개 회귀에 더한 이 검사로 1.3 완료; 소스 변경 없이 스풀 경계만 보완했다. 로그: `1.3-spool-content.log`.

## 1.4 진행 — 재시작 시 불완전 행 보존

- `test_restart_rejects_incomplete_fact_rows`: 끝 개행 누락·열 부족·열 초과·닫히지 않은 인용문을 정상 초기화로 받아들이는 4개 RED를 실제 파일로 확인했다(exit 1). 유효한 multiline/한글/비BMP 행은 별도로 정상 초기화를 확인했다.
- 현재 스키마 행의 종결·열 수·엄격 CSV 파싱을 검사하고, 초기 이력이 미확정이면 스풀 소비도 금지했다. 원본과 스풀을 그대로 보존하며 자동 schema 변경으로 우회하지 않는다.
- GREEN 및 fact/queue 109개 통과·0 skip, 25.117초, exit 0. ruff·mypy exit 0. 증거: `1.4-restart-framing-*.log`.
- 1.4의 실제 owner 무유입 복구·종료 연결 검증은 이어서 진행한다.

### 1.4 실제 큐의 닫기 오류 후 무유입 복구

`test_close_failed_append_recovers_on_idle_owner`에서 닫기 오류 후 스풀 잔량이 0으로 게시되어 복구 예약도 없어지는 RED(exit 1)를 확인했다. manifest 실패보다 먼저 실제 스풀 상태를 게시하도록 수정했다. 이어진 검사에서는 자신의 append로 늘어난 파일을 외부 변경으로 오인해 복구가 막혔다. 고정한 파일 식별자·원래 위치·길이·행 해시를 재검산한 경우에만 새 파일 범위를 받아들이도록 연결했다. 크기·파일 교체 검사를 생략하지 않는다.

GREEN에서 새 유입 없이 잔량 1→0, 실제 행 1개·내용 불변·append 추가 0회·이전 실패 이력 유지·실패 실행의 clean 종료 거부를 확인했다. 관련 fact/queue 110개 통과·0 skip, 24.235초, exit 0; ruff·mypy·diff 검사 exit 0. `1.4-idle-close-*.log`에 최초/중간 실패와 최종 결과를 모두 보존한다. 복구 확인 중 파일 교체·수정·미종료 writer의 차단 검증을 추가로 마친 뒤 1.4 완료 여부를 판단한다.

### 1.4 파일 변경 차단과 연결 검사 완료

실제 owner의 복구 시 파일 교체·끝부분 변경·앞부분 변경·부분 쓰기·미종료 writer를 대조했다. 앞부분이 변경됐는데도 행의 해시만 맞으면 복구하는 RED를 확인했고, 원래 확인한 파일 범위 전체의 해시도 비교하도록 보완했다. 변경/미종료 파일과 spool은 그대로 보존하고 정상 마감을 거부한다. `1.4-owner-preservation-red.log`와 `1.4-owner-preservation-green.log`에 실패와 5조건 통과를 보존한다.

확대 검사 첫 실행의 실패 4건은 덮지 않고 원인을 분리했다. 기존 stat 오류 시험의 세 번째 호출은 새 코드에서 쓰기 전 identity 확인이었다. 실제 데이터가 생긴 뒤의 일반 stat에 오류를 주도록 시험 경계를 바로잡고, 원래 중복·실패·spool·manifest 검사는 유지했다. CSV 3건은 개발 PC 설정이 시험 모듈보다 먼저 import되어 `2.5.2`/추가 fact를 활성화한 결과였다. `scripts/run_backend_unittest.cjs`와 같은 시험 APPDATA/config를 프로세스 시작 전에 지정하자 제품 코드·기대값 변경 없이 통과했다. 설정 flag 대조는 `1.4-test-environment-diagnosis.json`에 있다.

최종 fact/queue/종료/terminal/CSV 5개 모듈 **277개 통과·0 skip, 216.612초, exit 0**. F01 포함. 변경 관련 ruff와 프로젝트 mypy 13개 설정 소스 검사도 exit 0이며 `git diff --check`를 확인했다. 명령·환경·소스 해시·로그 해시와 1.1–1.4의 증거 대응은 [U01 완료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/u01-completion-verification.json)에 있다. 기존 실패 로그를 보존했다. 이 범위에서 1.4와 U01을 완료하며, 전체 health·새 설치본·운영 적용은 아직 완료하지 않았다.

U01 최종 commit: `f4e34e20d04236b395fc543b518e8a87a4339141`.

## 2.1 진행 — 저장 ON의 A→B 경로 변경 재현

`test_runtime_fact_path_change_routes_new_admissions`는 실제 runtime queue와 임시 파일로 관측 1을 A에 접수한 뒤 저장을 켠 상태에서 경로를 B로 바꾸고 관측 2를 접수한다. A에는 `1`만 있어야 하지만 실제로 `1,2`가 남는 RED(exit 1)를 확인했다. 기존 off 전환 시험과 다른 경계다. 로그: `C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.1-path-change-red.log`. 제품 코드 수정과 GREEN은 아직 미완료다.

Task Master의 `next_task`는 독립 작업 3을 추천했지만, 승인된 명시 순서 1→2→3을 따라 선행 1이 완료된 2.1에 착수했다. 기존 owner의 pending/실패/종료 근거를 버리지 않고 새 접수의 목적지·세대를 분리해야 한다. poll에서 동기 close/join으로 기다리거나 이전 스풀 복구를 끊는 전환은 피한다. 2.2–2.4의 off→on·이전 실패·합산 예산·owner 수 제한·전체 마감은 그대로 필수로 남는다.

### 2.1 경로 전환 수정과 연결 검사 완료

새 경로의 큐가 자기 경로·세대에 고정된 writer를 생성하도록 바꿨다. 늦게 초기화된 이전 세대가 현재 writer를 덮어쓰지 않으며, 설정이 같으면 poll에서 경로 resolve/probe를 반복하지 않는다. 이전 owner 참조는 유지하고 종료 요청도 전달하므로 전환 자체가 이전 복구를 중단하거나 자료를 버리지 않는다.

첫 GREEN에서 A에는 관측 1, B에는 관측 2만 남고 세대가 증가했다. 최종 소스의 `test_temperature_fact_queue`·`test_spot_api` **259개 통과·0 skip, 95.623초, exit 0**, ruff·mypy·diff 검사 exit 0. 초기 mypy 반환형 오류와 수정 전 로그도 보존했다. 명령·환경·소스/로그 해시: [2.1 완료 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.1-completion-verification.json).

2.1만 완료다. 이전 owner를 잇는 현재 구현은 중간 단계이며, 이전 실패의 공개 상태·합산 예산·owner 수 제한·이전 경로 재사용·전체 세대 manifest는 2.2–2.4에서 계속 보완한다. 이 상태를 최종 운영 산출물로 취급하지 않는다.

2.1 commit: `54b9a566`.

### 2.2 이전 실패 보존과 off→on 복구 검사 완료

`test_runtime_path_reactivation_preserves_previous_failure`에서 A의 append 실패·스풀 1건을 만든 뒤 저장 off→B로 변경→on을 수행했다. B가 정상 저장되자 전체 health가 A의 실패 1건을 0건으로 보고하는 RED(exit 1)를 확인했다. 이전 owner를 포함해 실패·스풀·미저장 건수와 drain 판정을 집계하고, 현재 큐 상태에는 이전 세대 snapshot을 별도로 연결했다.

GREEN에서 A의 세대/ID가 유지되고, 비활성 중 관측 2는 접수되지 않으며, A에는 1·B에는 3만 남았다. A는 신규 유입 없이 스풀을 복구하고, 잔량 0 이후에도 실패 이력과 정상 마감 거부가 유지됐다. 최종 큐·SPOT 호출부 **260개 통과·0 skip, 95.624초, exit 0**. ruff·mypy도 exit 0. [2.2 완료 근거](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.2-completion-verification.json)에 소스·명령·환경·원래 RED와 최종 로그 hash를 기록했다.

이전 owner의 저장 압력 상태를 monitor에 연결하고 전체 예산/owner 수를 제한하는 2.3, 세대별 manifest 및 종료 경쟁 2.4는 아직 미완료다.

2.2 commit: `dfd0a87d`.

### 2.3 진행 — 세대 전체의 접수 건수 한도

`test_path_generations_share_pending_admission_limit`는 실제 capacity 1 큐의 A append를 보류한 동안 B로 전환한다. 기존 코드는 B에 새 한도를 부여해 1건을 더 접수하는 RED(exit 1)였다. 세대들이 같은 접수 건수 예산과 잠금을 공유하고, writer의 실제 처리 완료 때만 한도를 반환하도록 수정했다.

GREEN에서 관측 2는 `pending_item_limit`로 거절하고 A 완료 후 관측 3은 B에 저장했다. 실제 A에는 1, B에는 3만 남는다. 최종 큐 회귀 **61개 통과·0 skip, 24.719초, exit 0**와 ruff·mypy exit 0을 확인했다. 초기 타입 추론 오류와 수정 전 로그는 보존했다. [부분 검증 근거](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-shared-count-verification.json).

2.3은 계속 진행 중이다. 다음은 세대 전체의 payload/scratch·spool bytes, 이전 세대를 포함한 압력 snapshot, owner 수 제한과 이전 경로 재사용이다. 현재 owner 연결은 이 경계까지 완료한 구조가 아니므로 최종 빌드·운영 적용으로 넘어가지 않는다.

### 2.3 공유 메모리 예약 검증

공유 접수 건수 변경은 `8f8c74d4`에 커밋했다. 다음 `test_path_generations_share_serialization_payload_budget`에서 A가 10MiB 넘는 payload/처리 공간을 보유한 동안 B가 별도 5MiB 입력을 접수하는 RED(exit 1)를 확인했다. 세대 전체의 payload 예약·반환을 한 잠금과 합계로 연결해 직렬화·디코딩·기존 writer workspace가 같은 상한을 사용하게 했다.

GREEN에서 B의 초과 접수를 `pending_byte_limit`로 거절하고, A 완료 후 같은 크기의 B 입력을 접수·저장했다. 실제 A에는 ID 1, B에는 ID 3만 남고 최종 메모리 잔량은 0이다. 최종 fact/queue **115개 통과·0 skip·26.329초·exit 0**, ruff와 mypy(13개 소스) exit 0. [공유 메모리 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-shared-bytes-verification.json)에 RED/GREEN·로그/소스 해시·명령·환경을 보존했다.

이 변경은 기존에 예약하던 메모리를 세대 전체로 합산한다. 디스크 스풀 한도·모든 세대의 압력 집계·owner 수 제한/경로 재사용과 U05의 미예약 scratch·이력 비용은 미완료다. 2.3은 계속 진행 중이다.

### 2.3 이전 세대의 압력 상태 연결

공유 메모리 변경은 `aaaae128`에 커밋했다. `test_pressure_samples_preserve_previous_destination_until_recovery`에서 A의 실제 쓰기 실패/스풀 대기 후 B로 전환하면 A가 압력 표본에서 사라지는 RED를 확인했다. 모든 이전 owner의 표본을 연결하고, 이미 접수한 자료가 남으면 설정 OFF 후에도 원래 fact/spool 목적지를 필수로 확인한다.

첫 GREEN 시도는 live probe가 진행 중인데 시험의 제어기 시각만 앞당겨 `stage_overdue`가 되는 오류였다. 128-byte probe와 각 판정 사유를 확인하고, 실제 1초 대기·실제 시각으로 시험을 수정했다. 제품 임계값이나 필수 조건은 바꾸지 않았고 원래 실패 로그도 보존했다. 최종 GREEN은 A blocked/B available, OFF 중 차단 유지, 무유입 복구 후 3회 정상 확인, 과거 실패 이력 보존과 A ID 1/B ID 2 실제 파일 대조를 충족했다.

최종 큐/SPOT 호출부 **263개 통과·0 skip·103.962초·exit 0**, ruff 및 mypy exit 0. [압력 연결 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-previous-pressure-verification.json). 공유 예산 점유 전달·디스크 스풀 bytes 합산·owner 수 제한/이전 경로 재사용은 남아 있으며 2.3은 진행 중이다.

### 2.3 공유 예산 점유의 압력 전달

이전 세대 압력 연결은 `377599d6`에 커밋했다. 이어서 `test_pressure_uses_shared_generation_budget_occupancy`의 첫 준비 실패를 실제 전역 파일 잠금과 대조했다. A append를 보류한 채 B append 진입을 기다리는 대신, B가 실제 payload/workspace를 보유하며 잠금을 기다리는 상태를 확인했다. 수정한 준비에서 공유 한도 2건이 모두 접수돼도 점유율이 50%인 RED를 재현했다.

snapshot에 같은 잠금 아래 공유 capacity·pending 건수·bytes를 게시하고, 압력 표본이 이를 사용하도록 연결했다. 비활성·마감된 이전 목적지를 공유 예산만으로 재활성화하지 않는다. 첫 GREEN 시도의 추가 실패는 B append를 보류하면 A의 manifest 갱신도 같은 파일 잠금을 기다리는 시험 순서 문제였다. 두 건을 마감한 뒤 B 한 건을 다시 보류하도록 고쳤으며 제품 잠금이나 판정 기준은 완화하지 않았다.

최종 GREEN에서 100% 차단 → 저장 후 예산 반환 → 새 한 건 50%를 확인했다. 실제 A ID 1/B ID 2·3은 각각 한 번 저장되고 두 owner가 종료됐다. 큐·압력 제어기·SPOT 호출부 **275개 통과·0 skip·117.646초·exit 0**, ruff와 mypy(13개 소스) exit 0. 명령·환경·소스/로그 해시와 준비 오류 두 건을 포함한 원래 실패 기록은 [공유 점유 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-shared-occupancy-verification.json)에 보존했다.

디스크 스풀은 r4의 **저장 경로별 64MiB** 계약을 유지한다. 다음은 같은 경로를 사용하는 세대들의 스풀 소유권/예산 일관성, owner 수 제한/이전 경로 재사용, 2.4 전체 마감이다. 2.3 전체나 최종 health·설치본을 완료 처리하지 않았다.

### 2.3 정상 경로 복귀의 파일 소유권 인계

공유 점유 전달은 `851d3efd`에 커밋했다. `test_runtime_return_to_previous_path_releases_old_owner`에서 A→B→A가 이전 A writer를 살려 두는 RED를 확인했다. 각 큐에 실제 결합 경로를 보존하고, 동일 경로의 이전 담당자에게 접수 종료를 요청한 뒤 새 큐의 작업 스레드에서 이전 스레드 종료·해제 가능 상태를 확인하게 했다. 수집/health 호출에서 join하지 않는다. 이전 큐·세대·실패 기록은 남긴다.

정상 복귀 GREEN은 이전 A 종료, B와 새 A 유지, 세대 증가, A ID 1·3/B ID 2 및 전체 정상 종료를 확인했다. 큐·압력 제어기·SPOT 호출부 **276개 통과·0 skip·117.712초·exit 0**, ruff·mypy exit 0. [경로 복귀 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-path-return-verification.json)에 명령·환경·소스/로그 해시와 RED를 보존한다.

복구가 남은 이전 담당자에는 강제 stop을 보내지 않고, 인계를 기다리는 새 세대의 접수를 명시적으로 거절하도록 연결했다. 이 예외 동작의 실제 파일 검증, 종료와 인계의 경쟁, 전체 담당자 수/보관 메모리 제한, 같은 경로 스풀 예산은 아직 남아 있다. 정상 경로 복귀 검사만으로 2.3을 완료 처리하지 않는다.

### 2.3 복구 대기 중 경로 인계 검증

정상 경로 복귀는 `3e99111b`에 커밋했다. `test_runtime_return_waits_for_recovery_without_spending_shared_budget`는 처음부터 GREEN인 추가 경계 검증이며 새 결함 수정으로 집계하지 않는다. A ID 1의 쓰기 실패·스풀 1건 상태에서 B ID 2를 저장하고 A로 돌아왔다. 새 ID 3은 `REJECTED_UNAVAILABLE/destination_handoff`로 거절하고 payload를 접수하지 않았다. 쓰기 오류를 해제하자 신규 유입 없이 원래 A 스풀이 복구·종료되고 새 A owner가 시작했다. 이후 ID 4를 저장해 A 1·4/B 2만 남음을 확인했다. 이전 실패·새 거절 이력은 유지되므로 clean 종료는 false이며 실제 스레드는 모두 종료됐다.

제품 코드 변경 없이 단일 경계 시험 **1개 통과·1.281초·exit 0**, ruff exit 0. 직전 제품 소스의 276개 회귀를 재사용한다. [복구 인계 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-path-recovery-verification.json). 미확정 파일·종료 경쟁·전체 owner 수와 보관 상태 제한·스풀 예산·2.4는 계속 남는다.

### 2.3 이전 경로의 idle 스레드 종료

`test_runtime_path_changes_retire_idle_previous_workers`에서 서로 다른 8개 경로의 저장을 마친 뒤에도 스레드 8개가 남는 RED를 확인했다. 경로 전환 때 이전 큐의 접수를 닫고, 이미 접수한 저장·복구가 끝난 뒤 해당 스레드가 종료되도록 연결했다. 실제 8개 CSV에는 각각 자기 관측 1건만 남으며, 마지막 경로의 스레드 하나만 살아 있는지 검사한다. 정상 A→B→A와 스풀 복구 인계 검사도 유지한다.

최초 확대 회귀는 278개 `OK`였지만 종료된 도구 세션의 종료 코드를 회수하지 못했다. 검증을 재실행해 **278개 통과·0 skip·119.807초·exit 0**과 별도 종료 코드 파일을 확인했다. ruff·mypy도 exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-idle-retirement-verification.json)에 명령·원래 RED·최종 로그/소스 hash·환경을 보존했다. 이전 owner 객체/이력과 미해결 복구 스레드의 총수 제한은 아직 완료하지 않았으므로 2.3은 진행 중이다.

### 2.3 쓰기 불가 경로의 동시 스레드 예산

이전 idle 스레드 종료는 `04f50b46`에 커밋했다. `test_unavailable_path_changes_bound_workers_and_resume`에서 9번째 쓰기 불가 경로가 9번째 스레드를 생성하는 RED를 확인했다. 실행계획에 초기 동시 예산 8개와 초과 접수·재개 의미를 기록하고, 새 경로 생성 전에 실행 수를 검사하도록 연결했다. 초과 접수는 원래 세대의 접수가 아닌 별도 전환 거절로 합산하며, 요청 목적지가 준비되지 않았다는 압력 상태를 게시한다.

GREEN에서 8건의 원래 스풀을 유지하고 4건을 명시적으로 거절했다. 쓰기 제한을 해제하면 원래 8건이 각 원래 파일에 복구되며, 다음 관측 13은 마지막으로 요청한 경로에 저장된다. 거절 4건과 이전 실패는 복구 후에도 남아 정상 마감을 허용하지 않는다. 큐·압력·SPOT 회귀 **279개 통과·0 skip·120.542초·exit 0**, ruff·mypy exit 0. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-owner-limit-verification.json).

현재 제한은 실행 중인 스레드 수에 적용된다. 종료한 owner 객체/이력 및 중단된 미확정 owner의 보관까지 제한한 것은 아니다. 다음 단계에서 원래 종료·실패 정보를 유지한 채 실행 객체를 분리해야 하며, 2.3 전체는 계속 진행 중이다.

### 2.3 종료한 실행 객체와 세대 증거 분리

실행 스레드 예산은 `24352320`에 커밋했다. `test_retired_generations_release_runtime_owners_preserving_history`에서 12개 경로를 순서대로 저장해도 종료 큐 12개가 모두 보관되는 RED를 확인했다. 이전 큐를 직접 잇는 구조를 세대 등록부로 바꾸고, 실제 스레드 종료와 저장·복구 마감이 확인된 세대만 상태/manifest/파일 시각 증거로 전환했다. 원래 큐·writer·큰 키 인덱스는 회수되며 세대 번호와 접수·완료·실패 정보는 보존한다. 미확정 owner는 등록부에 남겨 8개 자원 예산에 포함한다. 전체 종료는 재귀 호출 대신 현재와 이전 실행 객체를 순회한다.

GREEN에서 12개 실제 파일과 각 관측이 유지되고, weak reference/GC 대조상 현재 큐·writer 각각 1개만 남았다. 세대 12개의 접수·완료 합계와 정상 종료도 일치했다. 원래 스풀 복구·전환 거절 이력 검사와 함께 확대해 **499개 통과·0 skip·317.297초·exit 0**, ruff·mypy exit 0을 확인했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-owner-retention-verification.json).

종료 정보 자체의 메모리와 조회 비용은 U05에서 별도 계측한다. 중단된 미확정 owner의 상한 경계, 같은 실제 경로의 별칭/스풀 인계·종료 경쟁, 2.4의 모든 세대 파일/ID 대조는 아직 남아 있다. 이 결과를 전체 무결성·전체 health·설치본 완료로 확대하지 않는다.

### 2.3 같은 실제 경로의 별칭 인계

종료 객체 분리는 `e04a003a`에 커밋했다. `test_same_destination_alias_waits_for_original_recovery`에서 Windows 확장 경로 별칭으로 같은 디렉터리를 다시 선택하면 이전 복구가 남아 있는데 새 writer가 쓰기를 시작하는 RED를 확인했다. 실제 실패는 예상한 대기 상태 대신 초기화 실패였으며, 새 스레드의 파일 쓰기 시도를 먼저 확인한 후 제품 코드를 수정했다.

경로 문자열 동등 비교를 기존 실제 목적지 비교 함수로 바꿨다. GREEN에서는 이전 스풀 복구가 끝날 때까지 별칭 세대가 기다리고, 그동안의 새 접수는 명시적으로 거절한다. 복구 후 실제 CSV에는 관측 1과 3이 각각 한 번 남으며, 실패·거절 이력 때문에 정상 마감은 허용하지 않는다. 최종 큐·압력·SPOT 회귀 **281개 통과·0 skip·122.656초·exit 0**, ruff·mypy exit 0. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-destination-alias-verification.json)에 소스·원래 실패·진단·회귀 근거를 보존했다.

이 결과는 같은 실제 경로의 복구 인계에 한정된다. 미확정 담당자 한도·경로별 스풀 예산·종료 경쟁과 2.4의 전체 세대 마감은 계속 남는다. 사용자 요청에 따른 [미완료 문서 재점검](http-persistence-integrity-remaining-20261028.report.md)도 반영했으며, Task Master 상태를 완료로 바꾸지 않았다.

### 2.3 중단된 미확정 담당자 한도 검증

별칭 인계 수정은 `ed936473`에 커밋했다. `test_stopped_unconfirmed_destinations_remain_in_owner_limit`는 처음부터 GREEN인 경계 검사였다. 실제 불완전 CSV 12개를 준비하고, 첫 8개 경로에서 초기화가 중단된 큐·writer도 자원 한도에 계속 포함되는지 확인했다. 추가 4개 목적지는 명시적으로 거절되고 요청 경로는 unknown, 종료는 비정상으로 유지됐다. 원본 12개 바이트와 파일 목록은 그대로이며 이전 세대의 실패·거절 근거도 남았다.

제품 코드 변경 없이 **1개 통과·0.239초·exit 0**, 시험 파일 ruff exit 0. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-stopped-owner-boundary-verification.json)에 최초 GREEN과 범위를 명시했다. 제품 코드의 직전 281개 회귀는 재사용하며, 같은 경로 스풀 예산·인계와 종료 경쟁 및 2.4는 계속 진행해야 한다.

### 2.3 경로별 스풀 예산과 복구 인계 검증

중단 담당자 한도 검사는 `4a3f0a4a`에 커밋했다. `test_returning_destination_preserves_per_path_spool_budget`는 A·B 실제 파일의 쓰기를 실패시킨 뒤 각 스풀의 한도, A 복귀 중 인계, 복구 후 새 세대의 예산 재사용을 확인했다. 기존 파일 바이트를 보존하며 초과 행은 저장 실패로 남고, 두 경로는 독립 예산을 사용한다. 인계 중 압력의 spool bytes는 실제 파일 합계와 같아 중복 청구되지 않으며, 마감 후 0이다. 실제 A에는 ID 1·5, B에는 3이 각각 한 번 저장되고 segment 잔량은 0이다.

최초 GREEN 경계 검사이며 제품 수정은 없다. 최종 **1개 통과·2.268초·exit 0**, ruff exit 0. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-spool-handoff-verification.json). 한 행이 들어가는 작은 시험 한도로 실제 경계 산술을 검사했으며, 물리 64MiB 부하 시험이라고 표현하지 않는다. 2.3의 인계·종료 겹침과 2.4 전체 세대 마감은 남는다.

### 2.3 인계 중 종료 검증 및 단계 완료

경로별 스풀 검사는 `d58d849b`에 커밋했다. `test_shutdown_during_recovery_handoff_preserves_unresolved_spool`는 기존 A의 미복구 스풀이 남은 채 B→A 인계와 종료가 겹치는 경계다. 모든 스레드가 종료돼도 이전 스풀 1건·바이트·원본은 그대로 남고 새 A writer는 생성되지 않았다. B의 관측 2는 정확히 저장되며 반복 종료도 정상 완료로 승격하지 않는다. 이 검사는 최초 GREEN이며 제품 변경은 없다.

큐·fact·저장 압력·SPOT 호출부 최종 회귀 **337개 통과·0 skip·126.612초·exit 0**, ruff exit 0. 세대별 가용성, 공유 건수/bytes/압력, 실행 객체 제한·회수, 실제 경로 인계, 스풀 예산, 미확정 종료의 6개 조건을 14개 행동 검사에 대응했다. [2.3 완료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-completion-verification.json)에 현재 소스·전체 로그·종료 코드와 대응표를 보존했다. 제품 소스는 별칭 수정 이후 동일하며 그 소스의 mypy exit 0을 재사용한다.

Task Master 2.3만 done으로 변경했다. 부모 U02는 진행 중이고 **2.4를 착수 상태로 전환**했다. 모든 세대의 manifest/실제 파일·ID 대조와 U05의 추가 메모리·이력 비용, U03–U09의 최종 구현·검사는 아직 완료하지 않았다.

### 2.4 이전 경로의 최종 요약 조회 연결

`test_retired_destination_manifest_preserves_file_and_link_evidence`의 RED는 A에 1건, B에 2건 저장 후 A의 요약을 요청하면 현재 경로와 다르다는 오류가 나는 것이다. 이전 세대의 보관된 manifest와 실제 파일을 대조하고, 기존 임시 SQLite 집계로 CSV 참조를 연결했다. 현재 경로와 이전 경로 모두 조회 중 root/접수 건수가 바뀌면 확정을 거절한다. 삭제한 runtime owner·writer·이력 인덱스는 다시 생성하지 않는다.

첫 구현의 타입 검사에서 현재 큐 변수에 이전 세대 자료를 대입하는 오류가 나왔다. 조회 분기를 분리한 최종 소스로 온도 큐·fact·CSV logger **227개 통과·0 skip·167.549초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인했다. A 원문/해시/1행과 CSV 참조 2건 중 일치 1·누락 1이 유지됐으며, 반환 세대 토큰은 현재 B의 접수 건수다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-retired-manifest-verification.json)에 원래 RED·GREEN·최종 소스/로그 hash를 보존했다.

이는 2.4의 첫 조회 연결만 검증한 결과다. 파일 식별자/동일 경로 재사용·이전 경로 초기화 확인·CSV 전환 마감 유예와 전체 최종 마감은 남아 있다. U05에서는 종료 시 재조회 비용도 함께 계측한다. Task Master 2.4는 계속 in-progress다.

### 2.4 종료 파일의 식별자 검증

이전 경로 요약 연결은 `3bf6014d`에 커밋했다. `test_closed_generation_manifest_rejects_identical_replacement`에서 정상 종료 후 내용·크기·mtime가 같은 다른 파일로 교체하면 현재 큐와 보관된 세대 모두 교체를 놓치는 RED 2건을 확인했다. 기존 worker가 확인한 파일 device/inode/size/mtime를 보관·최종 조회에 재사용하고, 중복된 size/mtime 전용 상태는 제거했다.

정상 조회는 통과하고 두 교체 경우는 모두 거절한다. 교체된 파일의 바이트도 변경하지 않는다. 최종 온도 큐·fact **128개 통과·0 skip·38.580초·exit 0**, ruff·mypy(13개 소스) exit 0. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-manifest-identity-verification.json)에 실제 파일 교체 RED/GREEN과 소스·로그 hash를 남겼다. 동일 파일의 여러 세대 범위 및 CSV 전환·마감 연결은 계속 미완료다.

### 2.4 CSV 경로 전환과 이전 설명 파일 마감 연결

파일 식별 검증은 `c48de659`에 커밋했다. `test_logger_path_change_finalizes_previous_destination_metadata`에서 실제 CSV logger가 A→B로 전환하면 A의 마감이 유예되지 않고 실패 이력으로 남는 RED를 확인했다. 현재 producer가 계속 동작하는 동안에는 알려진 정상 이전 경로도 마감을 유예하고, 최종 초기화 확인도 해당 이전 세대를 조회하도록 연결했다. 다른 임의 경로는 계속 거절한다.

첫 GREEN 시도의 참조 키 실패는 시험 입력에서 poll 완료 시각을 누락한 원인이었다. 키 생성 규칙을 바꾸지 않고 실제 필수 입력을 제공한 뒤 두 CSV의 관측 참조·fact 해시·1행·실패 0·최종 마감과 빈 유예 목록을 확인했다. 최종 큐·fact·CSV logger·SPOT 호출부 **429개 통과·0 skip·244.948초·exit 0**, ruff·mypy exit 0. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-csv-destination-closeout-verification.json)에 원래 실패와 시험 준비 오류도 보존했다.

다음 2.4 경계는 종료한 현재 파일의 실제 바이트 대조, 같은 파일의 여러 세대 범위 보존, manifest 공개 중 세대 변경 및 미확정 이전 세대의 전체 마감이다. A→B 정상 흐름만으로 2.4를 완료 처리하지 않는다.

### 2.4 종료한 현재 파일의 실제 바이트 대조

CSV 경로 전환 연결은 `338ee7bb`에 커밋했다. `test_closed_generation_manifest_rechecks_actual_bytes`에서 파일 식별자·크기·mtime를 그대로 두고 내용만 바꾸면 현재 큐의 캐시된 요약은 변경을 놓치는 RED를 확인했다. 보관된 이전 세대는 기존 검사로 거절했다. 종료한 현재 큐도 같은 실제 파일/보관 요약 대조를 사용하도록 연결했고, 실행 중 요약은 기존 메모리 조회를 유지했다.

정상 조회와 변경 거절, 바이트 불변을 확인했으며 큐·fact **130개 통과·0 skip·40.687초·exit 0**, ruff·mypy(13개 소스) exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-manifest-bytes-verification.json)에 소스·환경·원래 RED/GREEN·전체 회귀 로그와 종료 코드를 보존했다. 앞선 429개 결과는 직전 소스의 더 넓은 회귀이며 두 수를 합산하지 않는다.

남은 2.4 순서: (1) A→B→A 재사용 전에 이전 파일 범위/내용을 확인하고 변경된 파일을 새 기준으로 채택하지 않음 (2) 현재 CSV에 나타나지 않은 이전 목적지도 전체 마감에서 검산 (3) 요약 반환과 metadata 공개 사이 root/설정 세대가 바뀌면 접수 건수가 같아도 거절 (4) 미확정 이전 세대의 실제 CSV 최종 마감 거절 대조. 각 행동을 RED→수정→회귀→커밋 순서로 진행한다. 종료 시 파일 재조회 메모리/비용은 U05에서도 계측한다.

### 2.4 A→B→A 재진입 전 이전 파일 검증

종료 파일의 바이트 대조는 `3a4d4d76`에 커밋했다. 후속 `test_returning_destination_rejects_changed_retired_history`는 A를 종료·보관한 뒤 동일 파일 식별자·크기·mtime를 유지하며 내용을 바꾸고 A로 돌아오는 경우다. 새 writer가 변경된 파일을 정상 이력으로 받아들여 `ready`가 되는 [RED](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-destination-history-red.log)를 확인했다. 현재 미커밋 보완은 보관된 이전 세대도 인계 대상으로 찾고, worker에서 실제 바이트를 확인한 뒤에만 새 writer를 생성한다. 변조 파일은 그대로 보존하고 초기화 실패·수동 복구 상태를 유지한다. 과거 실패 이력을 지우지 않는다.

정상 A→B→A·복구 대기·별칭 인계와 함께 단일 행동 검사 4개가 통과했다. 최종 온도 큐·fact·압력·SPOT API 회귀는 **342개 통과·0 skip·130.422초·exit 0**이다. [전체 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-destination-history-regression.log)와 [종료 코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-destination-history-regression-exit.json)를 문서 재점검에서 회수했다. 이 실행은 CSV logger 전체 모듈·프런트·최종 빌드를 포함하지 않으며, 현재 변경은 아직 커밋 전이다. 소스와 근거 hash는 [재점검 R3](../../.taskmaster/reports/remaining-code-audit-20261028-r3.json)에 고정한다.

남은 2.4는 모든 목적지의 최종 검산, 동일 파일의 여러 세대 범위 대조, 요약 반환 이후 설정 세대 변경, 미확정 이전 세대의 실제 CSV 마감 거절이다. 단계 상태는 계속 in-progress이며 이번 문서 작업에서 제품 코드·Task Master 상태를 추가 변경하지 않았다.

### 2.4 요청하지 않은 이전 목적지의 최종 검산

A 재진입 전 검사는 `37222b30`에 커밋했다. `test_final_manifest_rejects_changed_unrequested_destination`에서 A·B 저장 후 B 마감만 요청하면 A의 동일 크기·mtime 내용 변경을 놓치는 RED를 확인했다. 최종 마감에서 모든 세대의 종료 상태를 확인하고 각 실제 목적지의 최신 완료 세대를 검산하도록 연결했다. 실행 중 요약에는 전체 파일 재조회를 추가하지 않았다.

변조 전 정상 요약, A 변조 후 B 마감 거절, 원본 보존, 이전 CSV 마감을 확인했다. 최종 큐·fact·CSV logger·SPOT API 회귀 **432개 통과·0 skip·244.072초·exit 0**, ruff·mypy(13개 소스) exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-all-destinations-verification.json)에 원래 실패·명령·소스/로그 hash를 남겼다. 같은 파일을 재사용한 여러 세대는 현재 최신 세대의 파일만 검산하므로 이전 바이트 범위 대조는 다음 작업이다. Task Master 2.4는 계속 진행 중이다.

### 2.4 같은 파일의 이전 세대 바이트 범위 보존

모든 목적지 검산은 `971f33e7`에 커밋했다. `test_final_manifest_preserves_history_across_destination_reuse`는 A→B→A 인계의 사전 검산 뒤·새 writer 초기 읽기 전에 A의 옛 내용을 변경한다. 최신 writer의 실제 요약은 변경된 파일과 일치해도, 이전 세대가 보관한 원문과는 달랐다. 기존 최종 검사가 이를 거절하지 않는 RED를 확인했다.

최종 마감에서 같은 파일의 이전 세대는 당시 길이까지 읽어 보관 SHA256과 대조한다. 파일 device/inode와 열기·읽기·닫기 후 전체 identity도 확인하며, 제한된 재사용 버퍼로 읽고 원문을 수정하지 않는다. 정상 추가 저장과 변조 거절, 실제 ID 1·3의 중복 없음, B 원문 보존을 확인했다. 큐·fact·CSV logger **233개 통과·0 skip·174.191초·exit 0**, ruff·mypy(13개 소스) exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-history-prefix-verification.json)에 실제 파일의 RED/GREEN과 최종 소스·로그를 결합했다.

2.4의 요약 반환→metadata 게시 사이 세대 변경과 미확정 이전 세대의 통합 CSV 마감 검증은 남는다. 최종 검산의 버퍼·조회 비용은 U05 계측 대상이며, 전체 목표 완료를 뜻하지 않는다.

### 2.4 같은 접수 건수의 담당자 교체 검출

이전 범위 검산은 `39b6034d`에 커밋했다. `test_csv_closeout_rejects_replaced_root_with_equal_admission_count`는 요약 생성 뒤 CSV reader를 닫을 때 담당자가 바뀌는 경우를 실제 파일로 재현한다. 두 담당자의 설정 번호·접수 건수가 같으면 기존 비교가 이전 요약을 정상 마감으로 게시하는 RED였다.

담당자별 고유 ID를 상태와 내부 요약에 연결하고 CSV 마감 직전 설정 세대·접수 건수와 함께 비교한다. 새 담당자가 같아 보이는 건수를 가졌더라도 이전 요약은 무효화되며 데이터 원문은 보존된다. 정상 마감과 교체 거절을 확인했고, 큐·fact·CSV logger·SPOT API **434개 통과·0 skip·243.928초·exit 0**, ruff·mypy exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-root-token-verification.json).

이 검사는 마지막 상태 비교 전의 교체를 다룬다. 임시 metadata 쓰기 뒤·최종 이름 교체 직전의 경쟁까지 막았다는 뜻은 아니며 해당 경계와 미확정 이전 세대 통합 마감 검증은 남는다.

### 2.4 metadata 최종 게시와 담당자 전환의 경계

담당자 토큰은 `e8dbfd9a`에 커밋했다. `test_csv_closeout_rejects_root_change_after_metadata_temp_write`는 마지막 상태 확인 뒤 임시 metadata 파일을 닫는 시점에 담당자를 바꾼다. 이전 구현은 이 오래된 요약을 최종 파일로 교체하는 RED였다. 검산·JSON 생성·임시 쓰기 이후, 기존 큐 전환 잠금 안에서 담당자/설정/접수와 모든 세대의 종료 상태를 확인하고 최종 이름 교체만 수행하도록 보완했다. 시작 시 이전 큐를 초기화하는 경로도 같은 전환 잠금을 사용한다. 검산·JSON 쓰기·추적 기록은 잠금 밖에 둔다.

두 교체 시점의 거절과 정상 CSV 마감이 통과했다. 최종 큐·fact·CSV logger·SPOT API **435개 통과·0 skip·243.424초·exit 0**, ruff·mypy exit 0. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-publication-verification.json). 실제 동시 전환의 대기·재개와 미확정 이전 세대의 유예 CSV 마감 경계 검증은 다음 확인이다. 파일 이름 교체 지연과 등록부 조회 비용도 U05에서 계측하며 전체 목표 완료를 선언하지 않는다.

### 2.4 게시 중 실제 경로 전환의 대기·재개 검증

게시 보호는 `1abe13d5`에 커밋했다. `test_closeout_guard_waits_for_then_resumes_destination_transition`은 실제 큐 전환을 별도 스레드로 요청한다. 게시 보호 구간에서는 기존 A 담당자가 유지되고 전환은 완료되지 않으며, 구간을 벗어나면 B 담당자가 만들어져 ID 2를 저장한다. A ID 1의 원문은 보존되고 옛 A 요약은 다시 게시할 수 없다.

최초 GREEN인 추가 경계 확인이며 제품 코드 수정은 없다. **1개 통과·0.310초·exit 0**, ruff exit 0. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-publication-concurrency-verification.json). 제품 소스가 같은 직전 435개 회귀와 mypy 결과를 재사용한다. 다음은 미확정 이전 세대가 실제 CSV 마감을 차단하는지 확인하는 단계다.

### 미완료 문서 재점검 R4 — 현재 코드와 남은 작업 구분

HEAD `27488a797dd8c3e4659f6b1fae4c5fc4b7bb1e52` 및 기존 미커밋 시험 81행을 기준으로 사용자 요청의 문서 점검을 수행했다. 제품 코드와 기존 시험은 변경하지 않았다. 앞선 문서에 남아 있던 “최종 게시 보호 구현”과 “미복구 이전 CSV 마감 시험”을 새 구현 과제에서 제외하고, 2.4의 완료 조건 대조·통합 근거 기록·미커밋 시험 정리를 남겼다. U03–U09는 구현 부족, 경계 검증 부족, 최종 검사·빌드·통합으로 구분했다.

기존 미복구 CSV 시험 로그는 2개 통과였지만 실행 종료 코드가 별도 보존되지 않아, 이번 문서 점검에서 해당 시험과 정상 마감·실제 동시 전환·F01을 묶어 다시 확인했다. **4개 통과·0 skip·8.951초·exit 0**이며 원래 로그는 보존했다. [전체 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/remaining-audit-r4-targeted.log)와 [종료 코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/remaining-audit-r4-targeted-exit.json)에 실제 결과를 남겼다. 실패 주입 로그와 정상 대조군을 구분하며, 이 작은 묶음을 최종 전체 health로 표현하지 않는다.

직전 435개 회귀의 전체 로그·종료 코드·SHA256 및 제품 코드 3파일의 동일성을 확인했다. 이후 시험 추가는 별도 범위이므로 시험 수를 합산하지 않는다. F01은 개발 PC에 존재하며 지정 환경을 준 이번 실행에서 통과했다. 사용자 자료 제공·장비 조작이 필요한 대기 항목이 아니다.

[미완료 문서](http-persistence-integrity-remaining-20261028.report.md)와 [재점검 기록 R4](../../.taskmaster/reports/remaining-code-audit-20261028-r4.json)에 현재 코드 위치·hash·Task Master 단계·실제 원격 ref를 연결했다. Task Master의 완료 상태는 바꾸지 않았으며 다음은 2.4 완료 근거 대조, 이후 3.1 sidecar 실패 상태 연결이다. 서버·설치본·원격 ref는 변경하지 않았다.

### 2.4 및 U02 완료 — 다음 단계 3.1 착수

미복구 CSV 시험과 R4 문서 점검은 `16cb6172`에 커밋했다. 현재 코드에서 2.4의 6개 완료 조건을 15개 실제 행동 시험에 대응했다. 이전 목적지·동일 파일 재사용·파일 교체/내용 변경·게시 경쟁·미복구 인계·날짜 전환/종료 제한을 포함한다. [완료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-completion-verification.json)에 소스 hash와 근거 대응을 보존했다.

제품 소스는 435개 회귀 이후 동일하며, 그때 있던 시험/도우미의 AST도 그대로임을 확인했다. 추가된 두 시험은 별도 실제 실행에서 통과했다. 마지막 미복구/정상 마감·동시 전환·F01 묶음 4개 통과·0 skip·exit 0과 현재 시험 파일 ruff exit 0을 대조했다. 435와 4를 합산하지 않으며 전체 health·17개 명세·설치본 통과로 확대하지 않는다.

Task Master 2.4 및 부모 U02를 done으로 확인했다. U03/3.1을 in-progress로 전환하고, 필수 sidecar 쓰기 실패를 현재 저장 상태에 연결하는 다음 행동을 착수한다. 메모리·종료 시 전수 읽기/잠금 비용은 U05, 전체 독립 무결성 대조는 U04에 남는다.

### 미완료 문서 재점검 R5 — 최초 sidecar 실패 수정과 남은 범위 분리

HEAD `7f00d2373db5e974f9b5e999389c4975ff5e259a`와 기존 미커밋 U03 코드·시험 2파일을 대조했다. 현재 `_write_v2_sidecar`는 최초 쓰기 실패를 원래 파일·설정 세대에 기록하고 `csv_v2_metadata` 저장 불가 상태와 종료 실패로 연결한다. 실제 CSV 1행 성공/필수 설명 파일 실패를 놓치던 RED와 수정 후 정상·비활성·v1 대조군 통과를 확인했다. 이 처리를 미구현으로 남겨 둔 문구를 고쳤다.

진행 중이던 회귀의 종료를 회수했고 전체 로그와 종료 코드를 확인했다. CSV logger·온도 큐·온도 fact·저장 압력·SPOT API **449개 통과·0 skip·267.799초·exit 0**이다. [전체 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.1-sidecar-regression.log), [종료 코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.1-sidecar-regression-exit.json). 이전 435개 근거와 달리 `repository.py`가 바뀌었으므로 두 소스를 동일하다고 표현하지 않는다. F01 파일 hash와 환경 지정에 따른 0 skip도 확인했다. 전체 health·최종 빌드 결과로 확대하지 않는다.

갱신·마감 실패를 원래 파일의 미해결 상태에 연결하는 나머지 3.1, 새 유입 없는 복구 3.2, 파일 교체·내용·계약·종료 검증의 일치 3.3은 남아 있다. U07은 먼저 실제 경계를 시험할 대상이며 모두 확정 결함으로 분류하지 않았다. U05에 새 metadata 미해결 상태의 메모리 비용도 포함하고, U04·U06·U08·U09의 기존 필수 범위를 유지했다.

[미완료 문서](http-persistence-integrity-remaining-20261028.report.md)와 [재점검 기록 R5](../../.taskmaster/reports/remaining-code-audit-20261028-r5.json)에 현재 근거·37개 단계·다음 행동을 연결했다. 원격 ref를 읽기 조회했으며 로컬 변경의 미반영을 확인했다. 이번 문서 점검에서는 제품·시험 코드, Task Master 상태, 기존 R1–R4, 서버·설치본·원격 ref를 변경하지 않았다. 기존 U03 코드·시험은 커밋 전 상태다.

### 3.1 이전 경로 설명 파일 갱신 실패의 현재 상태 연결

최초 쓰기 실패 연결은 `1362e82c`에 커밋했다. `test_required_sidecar_refresh_failure_blocks_original_destination`은 실제 A CSV 1행을 저장한 뒤 B로 바꾸고 A metadata의 이름 교체만 실패시킨다. A 갱신·미완료 표시가 실패해도 현재 가용성이 available인 RED를 확인했다. 설명 파일이 처음 열린 설정 세대를 보관하고 초기·갱신·미완료 표시의 쓰기 실패를 같은 미해결 상태로 연결했다. 정상 마감은 보관된 세대를 정리하며, 유예·실패한 파일은 유지한다.

A 원본 metadata 바이트 보존, A·B CSV 각각 정확히 1행, B metadata 생성, A의 원래 세대/파일 해시와 비활성 상태, 전체 blocked 및 종료 실패를 확인했다. 정상 대조군은 available·정상 종료였다. 초기 쓰기와 함께 단일 행동 2개 통과, 최종 회귀 **450개 통과·0 skip·285.299초·exit 0**, ruff·mypy(13개 소스) exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.1-sidecar-refresh-verification.json)에 RED/GREEN·명령·소스·로그 hash를 보존했다.

이는 config 변경 시 즉시 마감하는 경계다. 실제 fact writer 때문에 A의 마감을 B 처리 후 종료 시점까지 미루는 경우와 미완료 표시만 실패하는 경계는 다음 확인이다. 3.1은 진행 중이며, 무유입 복구·교체/내용 검증 3.2–3.3 및 U04–U09는 완료하지 않았다.

### 3.1 완료 — 유예 마감의 실제 세대·파일 대조

즉시 갱신 실패 연결은 `b344c44c`에 커밋했다. `test_deferred_sidecar_failure_keeps_original_generation`에서 실제 온도 fact writer·CSV logger로 A→B를 전환했다. A의 미완료 표시만 실패하거나 A의 최종 갱신이 B 마감 이후 실패해도, 미해결 상태의 파일 해시·설정 세대는 A로 유지되고 두 경로의 실제 fact/CSV ID와 원문은 보존됐다. 정상 대조군은 두 metadata를 마감하고 파일별 임시 상태를 정리했다.

첫 실행은 시험이 B의 마감을 성공으로 기대해 `KeyError: csv_closeout`이 났다. 실제 `_loop`는 앞선 A 실패가 있으면 전체 종료 마감을 보류한다. 이 기존 보호 동작을 확인하고 시험에 B의 `closeout-not-finalized`와 원문 보존을 명시했다. 제품 코드는 변경하지 않았으며 첫 실패 로그도 보존했다. 최종 묶음 **4개 통과·0 skip·19.960초·exit 0**, 현재 시험 파일 ruff exit 0이다. 기존 시험 AST·제품 소스 동일성을 확인해 직전 450개 회귀와 mypy 결과를 재사용한다.

[3.1 완료 근거](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.1-completion-verification.json)에 5개 완료 조건과 실제 시험·소스·로그 hash를 연결했다. Task Master 3.1만 done, 3.2를 in-progress로 전환했다. 현재 실패 게시 완료와 자동 복구 완료를 구분하며, 3.2–3.3 및 U04–U09의 전체 목표는 계속 진행한다.

### 3.2 무유입 복구 실패 재현

3.1 완료 시험·상태는 `6cbb0f01`에 커밋했다. 다음 `test_required_sidecar_recovers_without_arrivals`는 최초 metadata 쓰기 권한 실패 후 CSV 1행이 실제 저장됐음을 확인하고, 설정을 다른 경로·sidecar OFF로 바꾼 뒤 원래 경로의 권한만 회복한다. 새 데이터나 상태 조회 요청을 보내지 않은 구간에서 metadata가 복구되지 않는 예상 RED를 확인했다. **1개 실행·1개 예상 실패·6.242초·exit 1**이며 [원래 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-idle-red.log)를 보존했다.

이 시험은 아직 미커밋이며 제품 코드의 복구 구현은 착수 전이다. 다음 구현은 기존 CSV worker에서 원래 내용·경로·설정 세대를 보존한 재시도, 실제 파일 확인 뒤 현재 상태 복구, 과거 실패 보존을 다룬다. 임시 파일/대상 파일 교체와 부분 쓰기를 무조건 덮어쓰지 않으며, 복구 내용의 메모리 예약·원래 파일 신원·재시도 간격·종료 시 잔량을 함께 확인한다. 기존 450개 회귀 통과를 이 새 복구 시험까지 통과한 것으로 표현하지 않는다.

### 3.2 최초 쓰기 실패의 무유입 복구 — 첫 구현과 회귀

기존 시험의 복구 callback을 실제 파일 내용 관찰로 바꾸고 같은 예상 실패를 다시 확인했다(1개·6.249초·exit 1). 원래 CSV handle의 신원과 설명 파일 내용을 보관하고 기존 CSV worker가 재시도하도록 했다. 새 파일을 독점 생성하며, 실제 파일 내용·신원 확인 후에만 미해결 상태와 예약을 해제한다. 현재 설정이 다른 경로·sidecar OFF로 바뀌어도 원래 자료를 복구하고, 과거 실패와 종료 실패 판단은 지우지 않는다. 보관한 내용과 재시도 사본은 CSV 공통 예산에 포함한다. 상태 조회는 파일 I/O 없이 메모리만 읽는다.

첫 실행에서 새 코드의 비재진입 잠금을 중복 획득하는 문제를 발견해 제가 시작한 시험 프로세스만 중단했다(exit -1). 예약 해제를 잠금 밖으로 옮겼다. 다음 검사에서는 기존 시험이 실패 횟수를 항상 1로 기대해 실패했다. 쓰기 거부 주입을 모든 쓰기 모드에 적용하고 재시도에 따른 누적 실패를 보존하도록 기대를 정비했다. 452개 회귀의 두 오류는 `_write_v2_sidecar`를 파일 handle 없이 호출하던 기존 경로를 놓친 호환성 문제였다. 선택 인자를 유지하고 실제 접수 파일 신원이 있는 경로에만 자동 복구를 허용했다. 모든 중간 로그를 보존했다.

최종 소스로 관련 7개 모듈 **539개 통과·0 skip·296.209초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인했다. 별도 90개 호환성 검사는 위 집합과 겹치므로 합산하지 않는다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-idle-verification.json)에 로그·실제 종료 코드·소스 hash·오류 원인·남은 범위를 연결했다. 파일 교체/읽기/닫기/예산/종료 경계, 갱신·마감 실패 복구, 계속적인 필수 파일 검사와 3.3은 남아 있다. Task Master 3.2는 계속 in-progress이며 전체 health·빌드·배포·master 통합 완료가 아니다.

### 3.2 파일 교체 후 종료 보호

최초 외부 파일 시험은 `open("xb")` 준비가 자동 복구와 경합해 오류로 끝났다. 파일 열기 경계에서 다른 행위자의 파일 생성을 재현하도록 정비한 뒤, 정상 종료가 그 외부 metadata 원문을 바꾸는 예상 실패를 확인했다(1개·1.249초·exit 1). 수동 확인이 필요한 원래 metadata 경로는 갱신·미완료 표시 함수에서도 파일 I/O 전에 중단하도록 했다. 정상 종료와 명시적 refresh 후 외부 파일·CSV 바이트가 같고, 미해결 상태와 과거 실패는 유지된다.

첫 관련 묶음에서는 기존 무유입 복구 시험이 새 목적지 probe 게시 전에 available을 기대해 실패했다. 파일 복구와 목적지 검사가 순서대로 게시되는 코드에 맞춰 제한 시간 안에 둘 다 확인하고, 상태 조회 I/O 감시는 호출 스레드에만 적용해 실제 worker 검사를 방해하지 않게 했다. 제품의 성공 조건은 약화하지 않았다. 이후 5개 통과·20.809초·exit 0을 확인했다.

최종 관련 3개 모듈(CSV logger·온도 fact queue·저장 압력)은 **200개 통과·0 skip·212.270초·exit 0**이다. ruff 및 mypy(13개 소스)도 exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-foreign-verification.json)에 모든 실패·성공 로그/종료 코드/hash를 연결했다. 이전 539개와 합산하거나 변경된 최종 소스의 전체 health 통과로 표현하지 않는다.

읽기·닫기·부분 쓰기·예산·재시도 경계, 갱신/마감 복구, 계속적인 필수 파일 확인과 3.3은 남아 있다. 3.2 상태는 계속 in-progress이며 서버·배포·원격 ref는 변경하지 않았다.

### 3.2 복구 파일 읽기·닫기 경계 검증

파일 보존 수정은 `7d5a4abb`에 커밋했다. `test_sidecar_recovery_readback_failures_preserve_pending`에서 실제 복구 파일의 일시 읽기 거부, handle을 남긴 닫기 오류, 실제 닫힌 뒤 발생한 오류를 확인했다. 일시 읽기 오류는 원래 파일을 재생성하지 않고 재검산하며 최소 재시도 대기와 예약 해제를 확인했다. 닫기 불확실성은 원문·예약·미해결 상태·실제 열린 handle을 보존하고 정상 종료/재시작을 허용하지 않았다. 시험 cleanup에서만 해당 실제 handle을 닫았다.

**처음 실행부터 1개 시험/3개 경우 통과·6.023초·exit 0**이며 제품 코드 변경은 없다. 기존 제품 hash와 기존 시험 전체 AST가 같음을 확인해 직전 200개 회귀·mypy 근거를 재사용하고, 현재 시험 파일 ruff exit 0을 확인했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-readback-verification.json)에 범위와 소스를 연결했다. 생성/쓰기·flush·쓰기 handle 닫기, 예산 포화·재시도 상한, 갱신/마감 복구·계속적인 파일 검사는 남아 있다. 3.2는 계속 in-progress다.

### 3.2 갱신 복구의 다음 RED 확인

읽기 경계 시험은 `62cbbed3`에 커밋했다. 다음 `test_sidecar_update_recovers_last_intent_without_arrivals`는 실제 A CSV를 닫고 B CSV를 기록하는 동안 A metadata 교체만 거부한다. 마지막 요청은 정상 마감 실패 뒤의 미완료 표시이며, 권한 회복 후에는 새 입력이나 상태 조회 없이 실제 파일 내용만 확인한다. 마지막 요청 내용으로 회복되지 않는 예상 실패를 확인했다. **1개·8.294초·exit 1**이며 [로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-red.log)와 [실행 소스/종료 코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-red-exit.json)를 보존했다. 현재 시험 파일 ruff는 exit 0이다.

새 시험은 미커밋이며 제품 코드는 아직 변경하지 않았다. 다음 구현은 원래 CSV/metadata 신원과 설정 세대, 마지막 요청 내용, 예약·재시도·실제 readback을 결합해야 한다. 오래된 최초 생성/정상 마감 내용을 최신 미완료 표시의 복구로 대신하거나 과거 실패를 지우면 안 된다. 현재 3.2 진행 중이며 기존 200개/읽기 경계 통과를 이 새 시험까지 통과한 것으로 표현하지 않는다.

### 3.2 마지막 갱신 내용의 무유입 복구 — 2026-10-29

기존 RED의 원인은 최초 생성 실패만 복구 대상으로 보관하고 이후 갱신·미완료 표시 교체 실패는 같은 경로로 복구하지 않는 것이었다. 갱신 내용을 원래 경로·세대·CSV 신원·기존 metadata hash와 결합하고, 실제 임시 파일과 게시된 파일을 검산한 뒤 미해결 상태를 해제하도록 연결했다. 더 최신의 미완료 표시가 실패하면 이전 정상 마감 요청을 대체하며, 보관 예약은 CSV 공통 예산에 포함한다. 과거 실패와 종료 실패는 유지한다. 최종 마감 게시에는 기존 owner 세대 guard를 그대로 적용한다.

첫 GREEN은 1개·4.457초·exit 0이었다. 검토 중 복구의 중복 metadata commit 기록을 제거하고 원본 읽기 handle의 닫기 불확실성이 복구 소유자에 남도록 정비했다. 최종 소스로 CSV logger·온도 fact queue·저장 압력 **202개 통과·0 skip·223.860초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-verification.json)에 이전 RED·첫 GREEN·최종 검사 로그와 실제 소스 hash를 결합했다. 이전 검사 수와 합산하지 않는다.

임시 파일 쓰기/flush/close와 파일 교체/마지막 rename 경쟁, 예산 포화·재시도 상한·종료 경쟁, 계속적인 필수 파일 확인과 3.3은 남아 있다. 특히 사전 stat/hash 검사만으로 최종 rename 경쟁이 해결된 것으로 기록하지 않는다. U05의 JSON 생성·원본 읽기·summary 객체 비용도 별도 남겨 둔다. 3.2는 계속 in-progress이며 서버·배포·master·원격 ref는 변경하지 않았다.

### 3.2 갱신 재시도 전 파일 교체 확인

갱신 복구는 `550b1e5f`에 커밋했다. 실제 갱신을 거부해 대기 상태를 만든 뒤 대상 metadata 또는 staging 파일을 외부 JSON으로 교체했다. 두 경우 모두 원래 세대의 수동 복구 상태로 남고 외부 파일·A/B CSV·예약·실패 이력을 보존했다. 정상 종료도 실패를 유지했다. 처음부터 **1개 시험/2개 경우 통과·8.969초·exit 0**으로 제품 수정은 없다. ruff exit 0이며, 새 시험을 제외한 전체 AST와 제품 바이트가 직전 검사와 같아 202개 회귀를 다시 실행하지 않았다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-replacement-verification.json)을 남겼다. 마지막 rename 직전 교체 경쟁은 이 시험의 범위가 아니며 3.2는 계속 진행 중이다.

### 3.2 정상 metadata의 지속 접근 검사 RED

재시도 전 교체 경계 시험은 `23c5ce6e`에 커밋했다. 다음 `test_existing_sidecar_access_recovers_without_arrivals`는 정상 작성한 실제 CSV/metadata에서 읽기 장애를 주입하고, 새 입력·상태/UI 조회 없이 실제 worker 읽기를 기다린다. 계속 검사하는 경로가 없어 예상한 `Healthy CSV metadata was never checked without arrivals`로 실패했다. **1개·5.308초·exit 1**이며 [로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-existing-access-red.log)와 [소스/종료 코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-existing-access-red-exit.json)를 보존했다. 시험은 미커밋이다.

다음 구현은 정상 metadata의 내용 hash·파일 신원·원래 CSV/세대를 보관하고 기존 worker가 주기적으로 검사하도록 연결한다. 일시 읽기 장애는 required blocked로 게시하고 복구 후 현재 pending만 해제하며, 과거 실패와 원문은 보존해야 한다. 상태 조회가 파일 I/O를 실행하거나 새 입력을 받아야만 회복하는 방식으로 시험을 우회하지 않는다. 부분 갱신/생성 복구와의 소유권·예약·종료 경계를 함께 보존해야 한다. 제품 소스는 직전 202개 검사 이후 같지만 새 실패 시험까지 통과한 것은 아니다.

### 3.2 정상 metadata의 지속 접근 검사·회복 수정

기존 CSV owner가 새로 작성하거나 복구한 metadata의 경로·원래 CSV/파일 신원·내용 hash·설정 세대를 보관하고, 새 입력 없이 주기적으로 실제 파일을 읽도록 연결했다. 읽기 거부는 required blocked로 게시하고 동일 파일의 실제 검산 후 현재 pending만 해제한다. 과거 실패와 종료 실패는 보존하며 상태/API 조회는 파일 I/O를 하지 않는다. 읽기 workspace는 CSV 공통 예산을 쓰고, 열린 handle의 닫기 불확실성은 자원·예약과 함께 보존한다. 마감한 세대는 정리하며 아직 갱신 복구 중인 파일의 예전 receipt를 성공으로 차용하지 않는다.

RED 1개·5.308초·exit 1 후 GREEN 1개·4.447초·exit 0, 최종 관련 **204개·0 skip·232.871초·exit 0**, ruff·mypy(13개 소스) exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-existing-access-verification.json)에 소스·전체 로그·종료 코드를 연결했다. 기존 파일 건너뛰기 경로, 새 검사에서의 파일 변경/닫기, 초기·임시 쓰기/닫기와 rename 경쟁, 예산/재시도/종료 경계 및 3.3은 남아 있다. 3.2는 계속 in-progress이며 서버·설정·배포·원격 ref는 변경하지 않았다.


### 3.2 주기 검사에서 실제 파일의 불확실성 보존

지속 접근 검사는 `440ee646`에 커밋했다. `test_existing_sidecar_uncertainty_preserves_manual_recovery`에서 실제 metadata 누락·같은 파일 손상·동일 내용의 다른 파일 교체·읽기 닫기 전후 오류 5가지를 확인했다. 원래 CSV와 변경된 metadata를 보존하며 원래 세대의 수동 복구 상태, 정상 종료 실패, 재시작 거절을 유지했다. 닫히지 않은 reader는 실제 handle과 예약을 보존했다.

처음부터 **1개 시험/5개 경우·10.569초·exit 0**, ruff exit 0으로 제품 수정은 없다. 제품 바이트와 기존 시험 전체 AST를 대조해 직전 204개 회귀 근거를 재사용했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-continuous-uncertainty-verification.json)을 남겼다. 최초/임시 쓰기·닫기, 기존 metadata 건너뛰기, 최종 rename 경쟁, 예산·재시도·종료 경계와 3.3은 남으며 3.2는 in-progress다.


### 3.2 최초 metadata 쓰기 닫기 불확실성 수정

주기 검사 경계는 `4471f3ab`에 커밋했다. 다음 실제 writer 닫기 전/후 오류 시험은 **1개/2개 경우·2.587초·exit 1**로 실패했다. 닫기 실패 후 열린 handle과 실제 생성 파일 신원을 보관하지 않는 결함이었다. 최초 쓰기에도 실제 파일 handle의 신원·고정 내용·예약을 연결하고 기존 복구의 쓰기/닫기 경로를 재사용했다. 불확실한 writer를 다시 닫거나 파일을 덮어쓰지 않으며 수동 복구 상태와 재시작 거절을 유지한다.

첫 GREEN 1개·2.392초·exit 0, 관련 **206개·0 skip·246.763초·exit 0**을 확인했다. 기존 무유입 복구 시험의 `Path.write_text` 캡처는 더 이상 호출되지 않아 IndexError가 났으므로, 실제 JSON 직렬화 캡처와 파일 열기 거부로 옮겨 원래 내용 대조·무유입 조건을 그대로 검사했다. mypy의 파일 모드 타입 오류는 `Literal["w", "x"]`로 정정했다. 실행 AST 동등성을 확인하고 최종 3개·9.729초·exit 0, ruff·mypy(13개 소스) exit 0을 확인했다. 타입 변경 전후 소스와 로그는 [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-initial-close-verification.json)에 구분했다.

초기 부분 쓰기/flush·파일 생성 경쟁, 갱신 임시 파일의 쓰기/닫기와 최종 rename 경쟁, 기존 metadata 처리·갱신 읽기 실패, 예산·재시도·종료 경계 및 3.3은 남아 있다. 파일/권한/네트워크 범위의 변경 검토에서 서버·인증·ACL·자동 삭제 변경은 없음을 확인했다. 3.2는 계속 진행 중이다.


### 3.2 최초 부분 쓰기·flush 오류 경계

최초 쓰기 닫기 수정은 `d283b49d`에 커밋했다. 실제 부분 쓰기 반환·부분 쓰기 뒤 예외·flush 오류 3개 경우는 처음부터 **1개 시험·3.479초·exit 0**이었다. 원래 요청 내용과 예약, 실제 부분/full 파일, 정상 종료 실패와 재시작 거절을 보존하고 자동 재쓰기가 없음을 확인했다. 제품 수정은 없으며 기존 시험 AST/제품 바이트가 같아 앞선 회귀 근거를 재사용했다. ruff exit 0이고 [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-initial-write-verification.json)에 연결했다. 최초 생성 경쟁·갱신 임시 쓰기/닫기 등은 남아 있다.

### 3.2 갱신 임시 writer 닫기 불확실성 수정

최초 부분 쓰기 검증은 `2bae341c`에 커밋했다. `test_staged_sidecar_close_preserves_owner_and_original`에서 임시 metadata writer의 실제 닫기 전/후 오류를 주입했다. 복구 목록이 비어 실제 writer·원래 내용·예약의 소유권을 잃는 RED **1개 시험/2개 경우·2.386초·exit 1**을 확인했다. 임시 파일 쓰기도 실제 handle을 보관하는 함수로 연결하고, 임시 파일 신원과 게시 완료 신원을 구분했다. 닫기 불확실성은 원문·실제 handle·예약과 함께 수동 복구 상태로 보존하며 정상 종료와 재시작을 성공으로 처리하지 않는다.

첫 GREEN은 1개·2.394초·exit 0이었다. 첫 관련 208개 검사는 기존 `SwitchOnClose` 시험 wrapper에 `fileno`·`close`·`closed`가 없어 errors=1·exit 1로 끝났다. 실제 파일로 속성/닫기를 위임하도록 시험 wrapper를 맞추고, 실제 닫기 직후 목적지가 바뀌는 원래 주입 시점과 데이터 보존 조건은 유지했다. 해당 목적지 변경 시험 2개는 0.408초·exit 0, ruff·mypy(13개 소스) exit 0이었다.

최종 소스로 CSV logger·온도 fact queue·저장 압력 **208개·0 skip·253.951초·exit 0**을 확인했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-staged-close-verification.json)에 RED·GREEN·실패한 첫 회귀·최종 회귀의 전체 로그와 소스/종료 코드를 구분했다. 기존 FAIL을 지우거나 이전 검사 수를 합산하지 않았다. 파일 신원·예약·원문 보존 경로를 검토했으며 서버·인증·ACL·자동 삭제 변경은 없다.

임시 부분 쓰기/flush·생성/마지막 교체 경쟁, 기존 metadata 검사 편입·일반 갱신 읽기 실패, 예산·재시도·종료 경쟁과 3.3은 남았다. 이번 통과를 이 범위나 전체 health·최종 설치본 통과로 확대하지 않는다. 3.2는 계속 in-progress다.

### 실제 코드 기준 미완료 목록 재점검 — 2026-10-29 01:32 KST

[미완료 문서](http-persistence-integrity-remaining-20261028.report.md)를 실제 코드·Task Master 파일·최신 검사 소스 hash와 다시 대조했다. 임시 쓰기 닫기를 여전히 `write_text` 미수정으로 설명하던 문구와 오래된 검사 수/코드 줄 번호를 정정했다. 완료한 경계의 상세 이력은 이 수행 기록으로 모으고, 미완료 문서에는 남은 행동·근거·완료 조건을 남겼다. 36개는 결함 개수가 아닌 단계 수이며, A01의 기존 설정 주기 결함은 별도라는 구분을 유지한다. F01 파일은 보유 중이고 208개 검사에 포함돼 사용자 준비가 필요 없다.

원격 ref는 읽기만 했으며 작업 브랜치 `896727c2`, master `eb9af6f1`임을 확인했다. 현재 소스의 전체 health·패키징·격리 설치·master 통합은 아직 미완료다. 문서 정리만으로 작업 상태를 완료 처리하지 않았다.

### 3.2 갱신 임시 부분 쓰기·flush 경계

임시 writer 닫기 수정은 `f33bddd9`에 커밋했다. 실제 임시 파일의 짧은 쓰기·부분 쓰기 뒤 예외·flush 오류 3개 경우는 처음부터 **1개 시험·3.333초·exit 0**이었다. 원래 CSV/metadata, 실제 부분 파일, 마지막 요청 내용·예약·수동 복구 상태와 재시작 거절을 보존한다. 제품 수정은 없고 기존 시험 AST·제품/온도 queue 시험 바이트가 그대로여서 직전 208개 회귀 근거를 재사용했다. ruff exit 0이며 [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-staged-write-verification.json)에 연결했다. 생성/게시 경쟁·기존 파일 검사 편입 등 3.2의 나머지 조건은 계속 진행한다.

### 3.2 런타임 최초 metadata 생성 경쟁 수정

임시 부분 쓰기 경계는 `3e5b3d71`에 커밋했다. 실제 파일 열기 직전에 다른 행위자의 metadata를 만드는 시험에서 원문이 덮어써지는 RED **1개·1.286초·exit 1**을 확인했다. 실제 CSV owner가 있는 최초 생성만 `open("x")`로 바꿨다. 원래 CSV 1행은 보존하고 외부 metadata를 차용하거나 덮어쓰지 않으며, 기존 복구 경로가 수동 확인 상태·예약·과거 실패와 재시작 거절을 유지한다. CSV handle 없는 호환 호출과 임시 파일/최종 교체 경로는 바꾸지 않았다.

GREEN 1개·1.238초·exit 0 후, 기존 복구 시험 두 개의 초기 거부 조건을 `w` 모드 대신 첫 생성 시도로 맞췄다. 원래 복구 시점의 읽기/닫기·외부 파일 오류 주입과 보존 조건은 유지했다. 두 시험 7.379초·exit 0, 최종 관련 **210개·0 skip·254.625초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-create-race-verification.json)에 원래 실패·성공·최종 소스와 명령을 연결했다. 수동 변경 경로 검토에서 인증·ACL·네트워크·삭제 변경은 없다.

임시 파일 생성/최종 replace 경쟁, 기존 metadata 검사 편입·갱신 읽기 실패, 예산·재시도·종료 경계와 3.3은 남는다. 3.2는 계속 in-progress이며 전체 health·빌드·서버·master 완료가 아니다.

### 3.2 주기 검사 예산 포화·회복 경계

최초 생성 경쟁 수정은 `76fab99e`에 커밋했다. 공통 64MiB 예산을 실제 예약·메모리로 채우면 metadata 읽기가 실행되지 않고 required 상태가 blocked가 되는지 확인했다. 예약 해제 뒤에는 새 유입·상태 조회 없이 첫 실제 읽기가 재개되고, 미해결 목록·예산이 해제되며 가용성이 available로 돌아온다. 원래 CSV/metadata와 과거 실패는 보존하고 종료 성공으로 바꾸지 않는다.

첫 시험은 정상 해제 중인 128바이트 row receipt를 초기 기준으로 잡아 `0 != 128`로 실패했다(1개·4.448초·exit 1). 제품 결함으로 처리하지 않고 event와 예약 모두 정리된 시점부터 시작하도록 시험 준비를 정정했다. 최종 **1개·4.454초·exit 0**, ruff exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-budget-verification.json)에 첫 실패와 최종 결과를 보존했다. 제품·기존 시험 AST·queue 시험 바이트 불변을 확인해 직전 210개 회귀와 mypy 근거를 재사용했다. 생성/갱신 복구의 예산 포화, 재시도 상한·종료 경쟁 등은 남으며 3.2는 진행 중이다.

### 3.2 기존 CSV 재열기 후 설명 파일 검사 편입

문서 재점검은 `1f36b3b2`에 커밋했다. `test_reopened_sidecar_is_checked_without_arrivals`는 실제 CSV·metadata를 저장·정상 종료한 뒤 같은 CSV를 다시 열어 두 번째 행을 기록한다. 추가 입력 없이 metadata를 검사해야 하지만 기존 존재/캐시 분기에서 검사 등록을 생략해 `Reopened metadata was never checked without arrivals`로 실패했다(**1개·5.368초·exit 1**).

실제 열린 CSV의 신원과 현재 설정 세대, 기존 metadata의 신원·크기·내용 해시·현재 스키마 호환성을 확인해 기존 owner 주기 검사에 등록하도록 수정했다. 등록은 metadata를 다시 쓰지 않는다. 읽기 작업 공간을 먼저 예약하고 확인된 크기+1로 읽기를 제한하며, 읽기·닫기가 불확실하면 원문과 실제 handle/예약을 보존한다. Python 객체 비용의 전체 계측은 U05에 남긴다.

첫 GREEN은 **1개·4.517초·exit 0**, 첫 관련 회귀는 **212개·265.935초·exit 0**이었다. 변경 경로 검토에서 등록용 읽기도 확인된 크기로 제한하도록 보완한 뒤, 최종 소스로 **212개·0 skip·266.965초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인했다. 실제 CSV 2행과 metadata 원문은 보존되고, 등록 후 일시 읽기 장애·회복은 새 입력/상태 조회 I/O 없이 동작하며 과거 실패와 정상 종료 실패를 유지한다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-reopen-verification.json)에 원래 RED·각 GREEN/회귀와 최종 소스/로그 해시를 구분했다.

등록 자체의 최초 읽기·예산 실패는 현재 수동 복구로 남는다. 이 일시 실패의 독립 재시도, 등록 중 파일/내용 교체·닫기 경계, 일반 갱신 읽기 실패·임시/최종 교체 경쟁과 3.3은 미완료다. 다음 시험은 최초 등록 읽기 실패의 무유입 재시도다. 변경 경로를 수동 검토했으며 새 인증·ACL·네트워크·삭제·서버 변경은 없다. 전체 health나 최종 설치본 통과로 확대하지 않고 3.2는 계속 진행한다.

### 3.2 기존 설명 파일 최초 읽기 일시 오류의 독립 재시도

재열기 감시 수정은 `bea3571e`에 커밋했다. `test_reopened_sidecar_registration_retries_transient_read_failure`에서 실제 CSV를 다시 열 때 metadata 최초 이진 읽기에 PermissionError를 주입했다. 수동 복구로 영구 분류돼 **1개·1.343초·exit 1**로 예상한 RED를 확인했다. 제품 수정 전에 metadata 원문 바이트 비교를 보강했고 같은 RED가 **1개·1.320초·exit 1**로 유지됐다.

등록 전 확인한 파일 stamp·CSV 신원·설정 계약과 이미 알고 있는 내용 해시를 보관하고, 일시 읽기 실패는 기존 CSV owner에서 재시도하도록 연결했다. 원래 계약을 다시 검증한 뒤 주기 검사로 전환하며 새 입력이나 상태 조회의 파일 I/O를 요구하지 않는다. 검토 중 `_CSVRecordUncertain`이 OSError의 하위 클래스임을 확인해 재시도에서 명시적으로 제외했다. 파일 없음·내용/신원 변경·닫힘 불확실성은 수동 복구를 유지한다.

첫 GREEN은 **1개·3.506초·exit 0**이고, 최종 소스의 CSV logger·온도 fact queue·저장 압력 **213개·0 skip·268.296초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인했다. 실제 CSV 두 행과 metadata 원문은 유지되며 과거 실패와 종료 실패도 지워지지 않는다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-enroll-retry-verification.json)에 두 RED·GREEN·최종 회귀와 바이트 식별값을 보존했다.

등록 중 파일 교체·닫기 불확실성·예산 포화, 최초 신원 확보 전 오류, 일반 갱신 읽기 실패·임시/최종 교체 경쟁 및 3.3은 남는다. 새 인증·ACL·네트워크·삭제·서버 변경은 없으며, 3.2 전체 완료나 전체 health/설치본 통과로 확대하지 않는다.

### 3.2 기존 설명 파일 등록 reader 닫기 불확실성

문서 감사는 `34492685`에 커밋했다. 실제 CSV·metadata를 정상 저장한 뒤 같은 CSV를 다시 열어 두 번째 행을 기록하면서, 등록 reader가 닫히기 전 오류와 닫힌 직후 오류를 각각 주입했다. 첫 실행은 이미 닫힌 경우에도 선택 필드 `recovery_payload_bytes`가 있다고 가정한 시험 오류로 **1개·5.601초·exit 1**이었다. 실제 상태 생성 코드를 확인하고 이 경우 필드 없음·예약 총량 0을 대조하도록 시험만 정정했다.

최종 **1개(닫기 전/후 2개 경우)·5.722초·exit 0**, ruff exit 0이다. 열린 reader는 실제 handle과 예약을 보존하고, 이미 닫힌 reader의 예약은 반환한다. 두 경우 모두 같은 파일·설정 세대, CSV 두 행과 metadata 원문, 미해결 상태·실패 이력·종료 실패·재시작 거절을 유지하며 자동 재읽기나 상태 조회 I/O는 없다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-enroll-close-verification.json)에 첫 시험 오류와 정정 후 결과를 함께 보존했다.

제품은 변경하지 않았고 기존 시험 전체 AST 불변을 확인해 이전 213개 회귀 근거를 재사용했다. 214개 합산 회귀를 새로 실행한 것은 아니다. 다음은 등록 중 파일/내용 교체와 예산 포화 경계다. 최초 신원 확보 전 오류·일반 갱신 읽기 실패·임시/최종 게시 경쟁·3.3은 남으며 3.2 전체 완료로 올리지 않는다.

### 3.2 기존 설명 파일 등록 중 파일·내용 변경 거절

등록 reader 닫기 경계는 `4d747025`에 커밋했다. 실제 등록 시 읽기 직전 동일 바이트의 다른 파일로 교체, 읽은 뒤 같은 파일 내용 변경, 닫기 직후 동일 바이트의 다른 파일로 교체를 주입했다. 첫 실행부터 **1개(3개 경우)·8.569초·exit 0**, ruff exit 0이다. 바뀐 파일을 정상 등록하거나 재시도에서 차용하지 않고, 원래 신원·세대·미해결 상태·실패 기록·종료 실패·재시작 거절을 유지했다. CSV 두 행, 교체 파일 및 별도 보존한 원본 바이트는 유지되며 닫힌 reader의 예약은 남지 않는다.

[검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-enroll-change-verification.json)에 실제 로그·소스 hash를 연결했다. 제품·기존 시험 AST는 그대로여서 기존 213개 회귀와 별도 닫기 경계 근거를 재사용한다. 전체 215개 재실행이나 결함 수정 실적으로 세지 않는다. 다음은 등록 예산 포화다. 최초 신원 확보 전 오류·일반 갱신 읽기 실패·임시/최종 게시 경쟁·3.3은 계속 남는다.

### 3.2 기존 설명 파일 등록 예산 포화·회복과 전체 관련 회귀

등록 파일/내용 변경 경계는 `8d8a5065`에 커밋했다. 실제 파일 신원 조회 경계에서 기존 CSV 접수를 유지한 채 공통 예산을 실제 예약·메모리로 점유했다. 등록 읽기는 예산 부족으로 실행되지 않고 원래 파일·세대·등록 문맥과 일시 미해결 상태를 보존했다. 점유 해제 후 새 유입/상태 조회 I/O 없이 실제 읽기를 재시도하고, 원문·CSV 두 행·과거 실패를 유지하며 pending·예약·가용성은 회복했다.

첫 실행은 **1개·1.409초·exit 0**, ruff exit 0이다. 추가한 세 시험이 함께 실행돼도 자원 정리가 유지되는지 최종 CSV logger·온도 fact queue·저장 압력 회귀 **216개·0 skip·286.255초·exit 0**으로 확인했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-enroll-budget-verification.json)에 명령·전체 로그·종료 코드·소스 hash를 보존했다. 제품 코드와 기존 시험 AST는 바뀌지 않았다.

3.2는 계속 진행 중이다. 다음 우선순위는 일반 갱신 읽기 실패의 미해결 상태·갱신 요청 복구 연결이다. 최초 신원 확보 전 오류의 실제 보존 검증, 임시/최종 게시 경쟁, 생성/갱신 복구 예산·재시도 상한·종료 경쟁 및 3.3도 남는다. 최종 전체 health·새 설치본·서버 적용·master 통합은 수행하지 않았다.

### 3.2 미완료 표시 요청의 읽기 오류 복구

`test_sidecar_update_read_failure_recovers_latest_intent_without_arrivals`에서 실제 metadata의 호출자 읽기만 거부했다. 두 요청이 실패했지만 pending이 비어 있는 RED **1개·1.283초·exit 1**을 확인했다. 등록된 원래 CSV/metadata 신원·내용과 마지막 미완료 표시 요청을 보관하고 기존 CSV owner가 새 유입 없이 재시도하도록 수정했다. 단순 읽기 성공이 아니라 실제 요청 내용의 게시가 pending 해제 조건이다. CSV 원문과 과거 실패·종료 실패는 유지한다.

첫 GREEN은 **1개·2.380초·exit 0**이었다. 이후 문서 감사에서 확인한 세대 키의 optional 타입 오류를 명시적인 세대 존재 분기로 정정해 mypy 13개 소스 검사를 통과했다. 확장한 8개 모듈 **475개·354.734초**에서는 기존 runtime 시험 하나가 실패했다. 그 시험은 등록 후 metadata를 직접 덮어썼으며 새 신원 검사가 이를 외부 변경으로 거절했다. 제품의 파일 보존 검사를 약화하지 않고 해당 시험을 실제 마감 읽기에 한 번 PermissionError를 주입하도록 정정했다. 오래된 manifest 제거·원문 CSV 보존·실패 종료라는 원래 목적은 유지한다.

최종 관련 **4개·18.887초·exit 0**, runtime 모듈 **24개·1.639초·exit 0**, ruff exit 0을 확인했다. 첫 475개 이후 제품은 바뀌지 않았고 runtime 시험 AST는 해당 메서드 외에 동일하다. 따라서 최초 회귀와 보완 검사 근거를 연결하며 475개를 새로 전부 재실행했다고 표현하지 않는다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-read-verification.json)에 원래 실패·타입 오류·각 성공·소스/로그 hash와 변경 경로 검토를 보존했다.

일반 마감 갱신의 읽기 실패 복구, 새 요청 경로의 파일/내용 변경·reader 닫힘·예산·세대 경계, 임시/최종 게시 경쟁과 3.3은 남는다. 3.2는 계속 in-progress이며 전체 health·새 설치본·서버 적용·master 통합은 하지 않았다. 재현 시험은 내부 함수 대체보다 실제 파일 오류를 우선하고, 등록된 원본을 시험 준비에서 임의 변경하지 않는 점을 후속 시험에도 적용한다.

### 3.2 일반 마감 갱신 요청의 읽기 오류 복구

미완료 표시 읽기 복구는 `f7bbf26a`에 커밋했다. `test_sidecar_refresh_read_failure_retries_bound_closeout_without_arrivals`는 실제 등록된 CSV와 초기화된 온도 fact writer를 사용하고, 일반 마감 갱신의 호출자 읽기를 두 번 거부했다. 요청 실패 뒤 pending이 비어 있어 예상한 `Refresh read failure was not published`로 **1개·1.287초·exit 1**이었다.

일반 마감과 미완료 표시를 같은 typed 요청 슬롯에 연결했다. 원래 CSV/metadata 신원·내용·설정 세대에 묶인 일시 읽기 실패를 기존 CSV owner가 새 입력 없이 재시도한다. 시험은 실제 마감의 최신 사유·마지막 저장 순번·logger ID·fact hash를 대조하고, CSV/fact 원문과 과거 실패·실패 종료가 유지되는지 확인한다. 등록 receipt 없는 호환 호출과 닫힌 파일의 전환 문맥까지 완료한 것은 아니다.

첫 GREEN **1개·2.345초·exit 0**, 최종 관련 8개 모듈 **476개·0 skip·361.112초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인했다. 기존 CSV 시험 AST는 그대로이며 새 행동 시험 1개만 추가됐다. F01 자료도 이번 회귀에 포함했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-refresh-read-verification.json)에 RED/GREEN·명령·전체 로그·소스 식별값·변경 경로 검토를 보존했다. 이전 475개 실패와 시험 정정 기록은 재작성하지 않았다.

요청 경로의 파일 없음/내용 변경·reader 닫힘·예산 부족·등록 없음·다른 종류의 연속 요청, 종료/세대 전환 뒤 마감 순번·시각 보존은 남는다. 임시/최종 게시 경쟁과 재시도·종료 경계, 3.3도 미완료다. 실제 코드 기준 미완료 문서는 이 상태와 대조해 갱신했다. 수동 변경 경로 검토에서 인증·권한·네트워크·삭제·서버 변경은 없으며, 전체 health·설치본·master 완료로 확대하지 않는다. 3.2는 계속 in-progress다.

### 3.2 실패한 이전 파일의 마감 범위 보존과 성공 후 정리

`test_closed_csv_refresh_preserves_its_original_persisted_range`는 실제 CSV·초기화된 온도 fact writer를 사용해 날짜 전환과 설정 전환을 각각 실행한다. 첫 실행은 시험의 datetime import 누락으로 **1개·2.557초·exit 1**이었다. 제품을 수정하지 않고 시험 준비만 고친 뒤, 이전 파일의 마감 순번·시각이 사라져 `Closed CSV lost its original persisted range`로 두 경우 모두 실패했다(**1개·8.960초·exit 1**).

실패한 마감의 파일별 순번·시각·세대를 보존하도록 수정했다. 미완료 표시가 복구된 뒤 명시적으로 다시 마감을 요청하면 이전 파일의 순번 1·원래 시각으로 게시되고 현재 파일은 순번 2를 유지한다. 원래 CSV/fact 바이트와 실패 이력도 유지된다. GREEN **1개·9.157초·exit 0**, 관련 8개 모듈 **477개·0 skip·365.342초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인해 `a4771e95`에 커밋했다. 첫 시험 준비 오류를 포함한 [보존 검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-closed-range-verification.json)은 그대로 보존한다.

이어 같은 시험에 성공 후 추적 상태 정리를 추가했다. 검산된 닫힌 파일의 범위가 남아 `Verified closed CSV retained its completed range`로 두 경우 모두 실패했다(**1개·8.884초·exit 1**). 기존 복구 완료 함수에서 전체 마감의 실제 게시·검산이 끝났고 파일이 현재 기록 대상이 아니며 불확실한 CSV가 아니고 원래 세대가 일치할 때만 범위·세대를 정리하도록 보완했다. 미완료 표시·현재 기록 파일·다른 세대는 이 정리 대상이 아니다. GREEN **1개·9.063초·exit 0**에서 이전 파일 정리와 현재 파일 보존, 원본·과거 실패 유지를 함께 확인했다.

최종 관련 8개 모듈 **477개·0 skip·368.684초·exit 0**, ruff·mypy(13개 소스) exit 0을 확인했다. 마지막 시험 변경은 같은 메서드의 정리 확인뿐이며 나머지 시험 AST는 그대로다. [최종 검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-range-retire-verification.json)에 원래 보존 수정과 정리 수정의 RED/GREEN, 명령·로그·최종 소스 hash를 연결했다. 변경 경로를 수동 검토했고 새 정리 블록은 잠금 안에서 사전만 갱신하며 예약 반환은 기존처럼 잠금 밖에서 수행한다.

이 시험은 실제 수집 중인 관측 queue의 전체 종료를 대신하지 않으며, 재마감은 시험의 명시 요청으로 수행했다. 과거 실패를 자동 성공으로 바꾸지 않는다. 남은 요청 오류·자원·예산·파일 교체·재시도/종료 경쟁과 3.3을 계속 검증한다. 서버·설치·설정·권한·삭제 변경은 없다.

### 3.2 임시 설명 파일의 생성 충돌 보존

범위 정리는 `586740fb`에 커밋했다. 실제 임시 파일 열기 직전에 다른 파일을 만드는 시험에서 원문이 덮어써지고 게시되는 RED **1개·1.296초·exit 1**을 확인했다. 새 파일만 생성하는 첫 수정은 해당 시험 **1개·1.274초·exit 0**을 통과했지만, 관련 8개 모듈 **478개·360.156초·exit 1**에서 기존 경계 5건이 실패했다. 보류 중인 소유 임시 파일 갱신을 막은 회귀와, 기존 온도 시험의 `w` 모드 한정 오류 주입을 구분해 보존했다.

소유 기록이 없는 임시 파일은 독점 생성하고, 보류 중인 같은 파일은 자르지 않고 열어 신원·크기·시각·내용 해시를 확인한 핸들로만 갱신한다. 실제 온도 owner가 바뀌면 기존 마감 거절·미완료 표시를 같은 살아 있는 임시 파일 문맥에서 수행한다. 시험의 쓰기 경계 주입은 `w/x/r+`에 적용하도록 정정했으며 원래 거절·원문 보존 조건은 유지했다. 신규 충돌과 기존 실패 관련 **5개·14.982초·exit 0**, 최초 생성/소유 파일 재열기 직전 교체를 다룬 추가 경계 **1개(2경우)·2.255초·exit 0**을 확인했다.

최종 관련 8개 모듈 **478개·0 skip·370.352초·exit 0**, ruff·mypy(13개 소스) exit 0이다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-staging-collision-verification.json)에 첫 RED·첫 회귀 실패·보완 검사·최종 회귀와 정확한 명령·로그·소스 hash를 연결했다. CSV 시험은 새 충돌 시험 하나만 추가했고, 온도 시험은 실제 쓰기 모드를 구분하는 helper 외의 AST가 그대로다. 변경 경로 수동 검토에서 파일 삭제·권한·네트워크·서버 변경은 없었다.

최종 `replace` 경쟁, 갱신 요청·기존 임시 파일 재사용의 I/O 불확실성과 예산·재시도·종료 경계, 3.3은 미완료다. 이 결과로 3.2 전체 또는 전체 health·설치본·master 완료를 주장하지 않는다.

### 3.2 갱신 원문 읽기의 불확실성과 예산 부족 중 최신 요청 — 검증 완료

임시 파일 충돌 보호는 `39da7923`에 커밋했다. 실제 등록된 CSV/metadata에서 일반 마감·미완료 표시 각각에 파일 없음, 동일 바이트의 다른 파일, 잘못된 JSON, 내용 변경, reader 닫기 전/후 오류를 주입했다. **1개 시험·12경우·13.781초·exit 0**이다. 원래 파일 식별값·설정 세대·실패 이력·미해결 상태·종료 실패·재시작 거절을 유지하며, 실제 열린 handle만 자원과 예약을 보존한다. 불확실한 파일을 자동 재읽기하거나 정상으로 승격하지 않는다.

별도 시험은 실제 공유 예산을 예약하고 같은 크기의 메모리를 점유한 동안 서로 다른 갱신 요청을 연속 제출한다. 예산 부족 상태에서 원문을 읽지 않으며, 해제 후 새 유입 없이 CSV owner가 최신 요청을 실제 게시한다. 일반 마감과 미완료 표시가 각각 마지막인 **1개 시험·2경우·4.533초·exit 0**을 확인했다. 원래 CSV/fact 바이트와 과거 실패·종료 실패는 보존한다.

제품 수정 없이 처음부터 통과했다. 최종 파일에서 두 시험을 함께 실행해 **2개·14경우·17.886초·exit 0**, ruff exit 0을 확인했다. 기존 시험 AST와 제품 코드는 그대로라 직전 관련 8개 모듈 478개·0 skip 및 mypy 13개 소스 근거를 재사용한다. 480개 전체 재실행으로 표현하지 않는다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-boundaries-verification.json)에 정확한 명령·전체 로그·종료 코드·최종 소스 hash와 재사용 근거를 연결했다.

이 결과를 반영해 미완료 문서에서 해당 14경우를 제외했다. 원래 등록 기록 없는 호환 호출, 최초 신원 확보 전 등록 실패, 기존 소유 임시 파일의 `r+` I/O 불확실성, 최종 `replace` 경쟁, 생성/게시 예산·재시도 상한·종료 경쟁과 3.3은 남는다. 작업 목록은 9완료·1진행·35대기를 유지한다. 서버·운영 설정·배포·master를 변경하지 않았다.

### 3.2 최종 게시 직전 대상 교체 — 결함 재현, 수정 미반영

앞선 갱신 경계 시험과 미완료 문서는 `3a3c63d4`에 커밋했다. 새 시험은 실제 CSV·metadata를 저장한 뒤 최종 `os.replace` 호출 직전에 원래 metadata를 보존하고 다른 파일을 그 경로에 생성한다. 현재 제품이 이 다른 파일을 덮어써 **1개·1.266초·exit 1**로 실패했다. 마지막 경로 검사와 실제 교체 사이의 경쟁이며, 기존 임시 파일 독점 생성/소유 확인만으로는 막지 못한다. 제품 수정 없이 실패 재현을 고정했고 기존 시험 AST는 동일하다. ruff는 exit 0이며 기능 시험의 실패와 구분한다.

Windows의 파일 핸들 기반 연산을 임시 폴더에서 분리 조사했다. 대상 파일을 교체 불가 상태로 연 채 기존 교체를 수행하는 시도는 공유 충돌(32)로 실패했다. 열린 원래 파일을 이름이 겹치지 않는 보존 위치로 옮기고 새 파일을 덮어쓰기 없이 게시하는 연산은 정상 게시·외부 이름 변경 차단·게시 위치 충돌 보존·원본 복원의 네 경우를 확인했다. 별도 hard-link 대안은 새 별칭의 이름 변경도 막힐 것으로 예상했지만 실제로 허용돼 실험이 실패했다. 이 가정을 보호 근거로 사용하지 않는다.

이는 제품 구현이나 중단/자원/플랫폼 검증이 아니다. 다음 구현은 원본을 보호한 게시, 게시 실패 시 복원, 보존 위치가 남은 중단 상태의 새 초기화 차단, 열린 자원과 예약·세대·과거 실패 보존을 함께 다뤄야 한다. Windows 이외의 동작과 지원되지 않는 파일시스템을 약한 fallback으로 숨기지 않는다. 실제 게시 연산을 바꾸면 오류 주입도 해당 OS 연산 경계로 옮기되 원래 다른 파일 덮어쓰기 금지 조건을 유지한다.

[조사 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-final-replace-investigation.json)에 RED·정적 검사·소스 hash·각 분리 시험의 결과와 한계를 보존했다. API 검토에는 Microsoft의 [SetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle), [FILE_RENAME_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_rename_info), [rename 정보와 공유 규칙](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/ns-ntifs-_file_rename_information)을 사용했다. 단순 재검사만 추가하거나 정상 게시를 영구 거절하는 방식으로 시험을 통과시키지 않는다. 현재 신규 회귀 시험은 실패 상태이며 3.2는 계속 in-progress다. 서버·장비·운영 데이터는 변경하지 않았다.

### 3.2 최종 게시 파일 보호 — 구현·개별 검증, 최종 회귀 오류 1개

08:17 문서 재점검 이후 승인된 구현을 이어갔다. Windows의 `MetadataFile`은 실제 원본·임시 파일을 READ/DELETE handle로 열고 쓰기·이름 변경 공유를 거부한다. CSV owner는 그 handle의 신원·크기·mtime·전체 hash를 검산하고 원본을 고유 `.previous-*` 위치로 옮긴 뒤 새 metadata를 **기존 대상을 덮어쓰지 않고** 게시한다. 일시 실패는 같은 원본 handle로 복원해 기존 owner의 재시도를 유지한다. 다른 대상이 들어와 게시/복원이 거절되면 그 대상·원본·임시 파일과 원래 세대·실패 기록을 보존하고 수동 확인 상태로 남긴다.

이 절차는 이름 변경 두 번이며 단일 원자적 교체가 아니다. 중간에 프로세스가 종료돼 원본 보존 파일이 남으면 같은 폴더에서 새 sidecar를 생성·채택하는 것을 막는다. 정상 완료 시 보존 파일은 해당 handle로만 정리한다. 지원되지 않는 OS에서 기존 덮어쓰기 방식으로 조용히 되돌아가지 않는다. 검증 범위는 개발 PC의 Windows 파일시스템이며 다른 OS·파일시스템의 동일 보장을 주장하지 않는다.

기존 최종 교체 RED **1개·1.266초·exit 1**은 보존했다. 같은 다른 파일 보존 조건을 새 최종 OS 연산 경계에 주입해 **1개·1.292초·exit 0**을 확인했다. 기존 충돌·최신 요청/복원·최종 판정 시험 **4개·19.412초·exit 0**, 원본/임시 이름의 외부 덮어쓰기·삭제·쓰기 거절과 정상 게시 **1개·1.284초·exit 0**, 두 handle의 실제 닫기 전/후 오류와 자원·예산/종료 실패 보존 **1개·2경우·2.351초·exit 0**을 확인했다. 실제 별도 프로세스를 원본 이동 직후 종료 코드 23으로 끝내고 새 logger가 원본·CSV·임시 파일을 보존하며 미완료로 판정하는 시험은 **1개·4.754초·exit 0**이다. OS 연산 시제품의 결과를 제품 통과로 대신하지 않았다.

첫 관련 8개 모듈 회귀는 **484개·395.758초·failures=2·exit 1**이었다. 두 실패는 `test_deferred_sidecar_failure_keeps_original_generation`의 suppression/finalization 경우로, 기존 `os.replace` 주입이 새 파일 연산에 도달하지 않은 것이다. 실제 `MetadataFile.rename_to`에서 원래 실패를 주입하도록 수정하고 복원 연산은 허용했다. 기존 판정 조건은 유지했으며 **1개·3경우·8.155초·exit 0**이다. 전체 변경에서 신규 시험 4개, 기존 6개 시험의 파일 연산 주입 지점 변경이며 삭제한 시험은 없다. ruff와 mypy(14개 소스)는 exit 0이다.

08:48 완료된 최종 재실행은 **484개·0 skip·387.887초·errors=1·exit 1**이다. `test_sidecar_update_recovers_last_intent_without_arrivals`의 2054행에서 원래 metadata를 읽다가 `FileNotFoundError`가 발생했다. 현재 게시 구현은 원본 이동과 후속 게시/복원 사이에 이름이 비어 있는 구간이 있고 시험의 해당 읽기는 게시 잠금과 동기화되지 않는다. 이는 원인 후보이며, 시험 동기화 문제인지 실제 원본 소실인지 아직 확정하지 않았다. [로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-handle-publication-regression-r2.log)와 [종료 코드·소스 hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-handle-publication-regression-r2-exit.json)를 보존한다. 원본/최신 요청 보존 조건을 유지한 재현·분류와 영향 회귀가 다음 우선 작업이며, 이번 문서 점검에서는 코드를 수정하거나 시험을 다시 실행하지 않았다.

최초 파일 신원 확보 전 등록 실패·호환 호출·소유 임시 파일 `r+`의 나머지 I/O 실패·생성/게시 예산·재시도/세대/종료 경계와 3.3이 남는다. 3.2를 완료로 표시하지 않으며, 이 수정은 전체 health·설치본·master 통합·서버 적용 완료가 아니다. 원래 실패 로그와 08:17의 문서 점검 자료는 수정하지 않았다.

### 3.2 게시 중 읽기 경쟁·등록 전 신원·소유 임시 파일 재사용 검증

최신 회귀 오류를 시험 순서로 재현했다. 실제 owner의 재시도를 새 파일 게시 직전에 멈추면 원본은 `.previous-*`에 있고 공개 metadata 이름은 비어 있다. CSV 행 처리 완료만 기다린 기존 시험의 직접 읽기는 **1개·4.485초·errors=1·exit 1**로 같은 `FileNotFoundError`를 냈다. 시험을 게시 잠금과 동기화해 복원 완료 뒤 원래 바이트를 읽도록 수정했다. 공개 이름의 일시 부재도 명시적으로 확인하며, 복원된 원본·최신 요청의 무유입 복구·CSV 바이트·원래 세대·과거 실패 보존 조건을 유지했다. **1개·8.486초·exit 0**이다. 이 재현 범위에서는 파일 유실이 아니라 시험의 읽기 시점 경쟁이었다. 외부 독자에게 원자적인 이름 교체를 보장한다는 뜻은 아니다.

이어 남은 두 경계를 실제 파일로 검사했다. 기존 코드에서 처음부터 통과하여 추가 제품 수정은 하지 않았다.

| 경계 | 실제 확인 | 결과 |
|---|---|---|
| 기존 CSV/metadata 등록의 최초 신원 확인 전 실패 | CSV handle의 `fstat` 또는 metadata `lstat` 실패 뒤 원문·추가 CSV 행·원래 세대·수동 확인 상태 보존, 자동 재등록 없음, 중복 예약 없음, 실제 CSV handle 닫힘·종료 실패·재시작 거절 | 1개·2경우·5.149초·exit 0 |
| 소유 임시 파일의 `r+` 재사용 | 읽기, short write, 부분 쓰기 후 예외, truncate, flush, close 전/후 실패. 원래 CSV/metadata 불변, 부분 임시 바이트·새/이전 복구 문맥·실제 열린 handle·예약·실패 이력 보존, 자동 덮어쓰기와 정상 종료 거절 | 1개·7경우·8.185초·exit 0 |

현재 변경 전체에서 신규 CSV 시험 6개, 기존 CSV 시험 5개와 fact 시험 1개가 변경됐고 삭제한 시험은 없다. 최종 관련 8개 모듈 회귀는 **486개·0 skip·411.003초·exit 0**이다. F01도 실제 포함했다. 이번 변경 이후 ruff는 exit 0이며, 제품·mypy 설정이 기존 검사와 같아 mypy 14개 소스 exit 0 근거를 재사용한다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-handle-publication-verification.json)에 14개 실행 시점의 원래 실패·개별 성공·최종 소스와 명령을 연결했다. 등록 기록 없는 호환 호출과 생성/게시 예산·재시도/세대/종료 경계, 3.3은 남는다.

### 3.2 등록 기록 없는 metadata reader의 닫기 실패 보존

실제 CSV와 설명 파일을 만든 뒤 별도 서비스의 호환 호출에서 reader 닫기 실패를 주입했다. 파일이 실제로 열린 상태인데도 `stop()`이 성공을 반환한 RED **1개·2경우·0.439초·exit 1**을 확인했다. 갱신과 미완료 표시 두 경로 모두 같았다.

등록된 출력 세대가 없는 이 호출은 별도의 미확정 읽기 정리 기록으로 보존한다. 실제로 열린 handle만 유지하고, 같은 파일의 재읽기·재시작을 차단하며 최초/반복 종료 확인에서 실패를 반환한다. 신규 생산 세대·필수 저장 출력·CSV 쓰기 실패를 만들지 않는다. 일반 열기/읽기/JSON 문법 오류에서 닫기가 확인된 경우는 재시도할 수 있다. 정상 호환 갱신은 계속 가능하다.

| 경계 | 실제 대조 | 결과 |
|---|---|---|
| 닫기 전/후 오류 | 갱신/미완료 표시 × 닫기 전/후 × 미시작/실행 중 서비스. 실제 열린 자원, 원문, 반복 종료·재시작 거절과 세대·쓰기 실패 미생성 | 8경우 |
| 정상 정리가 가능한 읽기 오류 | 갱신/미완료 표시 × 열기 오류/읽기 오류/잘못된 JSON. handle 1회 닫힘, 원문 보존, 미확정 정리 없음, 실제 정상 갱신 재시도 성공 | 6경우 |

최초 GREEN은 **1개·0.437초·exit 0**, 확대 경계는 **2개·14경우·3.628초·exit 0**이다. 최종 관련 8개 모듈은 **488개·0 skip·412.591초·exit 0**이며 F01을 포함했다. ruff exit 0, mypy 14개 소스 exit 0도 새로 실행했다. 기존 CSV 시험 132개 AST는 그대로이며 새 시험 2개만 추가했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-unregistered-metadata-read-verification.json)에 RED·GREEN·14경우·최종 회귀의 명령·로그·종료 코드·소스 hash를 연결했다.

이 결과는 source-reader의 I/O·닫기 경계에 한정한다. 모든 오프라인 게시·스키마 오류, U05의 미확정 자원 비용 산정, 3.2의 게시 핸들 생성·예산·재시도/세대/종료 경쟁, 3.3은 완료 근거가 아니다. 다음은 Windows 게시 핸들 생성·변환 실패와 정리 경계이며 3.2 상태는 유지한다. 서버·설치·설정·백업·원격 쓰기는 수행하지 않았다.

### 3.2 Windows 게시 자원의 생성·변환·정리 실패 보존

실제 metadata 파일의 Windows handle을 연 뒤 `open_osfhandle` 변환과 `CloseHandle`을 함께 실패시키면 열린 자원의 소유 객체가 사라지고 자동 재시도 대상으로 남았다. 최초 RED는 **1개·1.277초·exit 1**이었다. `MetadataFile` 소유 객체를 먼저 등록한 뒤 `open()`에서 native handle→descriptor→stream 순서로 획득하게 수정했다. 각 단계가 끝날 때 소유 자원을 보관하고, 정리 실패는 기존 수동 복구 상태에 연결한다. 단일 GREEN은 **1개·1.121초·exit 0**이다.

원본/임시 파일 각각에 대해 생성 실패, descriptor/stream 변환 실패와 정리 성공·실제 닫기 전/후 오류를 대조했다. **1개·14경우·22.679초·exit 0**이다. 실제 열린 handle, 원문·임시 파일 hash, 원래 세대·예약·실패 기록, 무유입 자동 복구, 미확정 자원의 재획득/재닫기 금지, 종료 실패·재시작 거절을 확인했다. 닫기 뒤 오류가 발생한 raw handle/descriptor는 실제 열림이 아니라 **닫힘 미확정**으로 보존하며 숫자만으로 다시 닫지 않는다.

확대 시험 첫 실행은 의도적으로 잠근 파일을 시험 코드가 일반 `Path.read_bytes()`로 읽어 4건의 PermissionError가 났다(**1개·22.563초·exit 1**). 실제 열린 자원을 먼저 확인하고 시험 소유 자원을 명시적으로 해제한 뒤 원문을 대조하도록 시험을 정정했다. 제품의 보호·복구 조건을 약화하지 않았다.

관련 8개 모듈은 **489개·439.699초·errors=1·exit 1**이었다. 기존 `test_sidecar_update_recovery_preserves_replaced_files`가 실제 복구 중 잠긴 임시 파일을 읽었다. 실제 게시를 그 지점에서 멈춰 두 경계 모두 같은 PermissionError를 재현했다(**1개·6.609초·errors=2·exit 1**). 게시 잠금으로 원문 읽기·외부 교체 시점을 동기화한 뒤, 교체 파일 보존과 위 14경우를 함께 **2개·39.667초·exit 0**, 인접 게시 시험은 **3개·6.608초·exit 0**으로 확인했다. 원래 CSV·외부 교체 바이트·설정 세대·실패 이력·종료 실패 검사는 유지했다.

전체 실행 뒤 제품 소스는 변하지 않았고 CSV 시험은 실패한 메서드 하나만 바뀌었다. 해당 메서드를 원래 내용으로 되돌린 메모리 내 소스의 SHA256이 전체 실행 당시와 일치한다. 따라서 전체 실행과 영향 검사 근거를 연결하며, **489개 전체를 새로 통과했다고 표현하지 않는다**. HEAD의 기존 CSV 시험 134개 중 133개 AST는 그대로이고, 기존 시험 1개 정정·새 시험 1개 추가다. 최종 ruff·mypy(14개 소스)는 각각 exit 0이다. F01은 전체 실행에 포함돼 건너뜀이 없었다.

[검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-native-acquisition-verification.json)에 최초 RED, 시험 준비 오류, 14경우, 전체 회귀 오류와 재현·정정·영향 검사, 소스·명령·로그·종료 코드를 보존했다. 3.2의 다음 항목은 생성/게시 예산·재시도 상한·세대/종료 경쟁이며 3.3도 남는다. Task Master 상태는 바꾸지 않았다. 전체 health·설치본·master 통합·서버 적용은 수행하지 않았다.

### 3.2 갱신 임시 파일의 예산 부족과 최신 요청 복구

설명 파일의 정상 읽기 후 공유 예산을 실제로 예약·점유해 갱신 임시 파일의 예약을 실패시켰다. 원본은 정상인데 `manual_recovery_required=True`가 되어 자동 복구가 차단되는 RED **1개·1.126초·exit 1**을 확인했다. 최초 시험 준비는 읽기 작업 공간만 남기는 방식이었으나 실제 갱신 내용이 그 공간 안에 들어가 실패 경계에 도달하지 않았다(**1개·1.323초·exit 1**). 제품 수정 전에 직렬화 완료 시점에서 실제 예약과 같은 크기의 bytearray를 점유하도록 시험을 정정했다. 예산 예외나 복구 결과를 가짜 성공/실패로 대체하지 않는다.

등록된 원본의 확인 기록과 작은 갱신 요청만 남기고 기존 CSV owner가 새 유입 없이 다시 시도하게 수정했다. 최초 GREEN은 **1개·2.333초·exit 0**이다. 이전 갱신의 소유 임시 파일이 이미 있을 때는 별도 RED **1개·3.302초·exit 1**을 확인했다. 이전 파일·예약을 유지하고 더 최신 요청이 대기하는 동안 오래된 내용을 게시하지 않도록 보완해 관련 **3개·17.578초·exit 0**을 확인했다.

그 뒤 예산이 계속 부족한 상태에서 더 최신 요청의 원문 읽기까지 실패하면 수동 복구로 바뀌는 RED **1개·5.683초·exit 1**을 확인했다. 이 경우에도 최신 요청을 같은 원본 확인 기록에 연결하고 오래된 게시를 막는다. 파일 신원·내용·닫힘이 불확실한 경우의 수동 복구는 유지했다. 관련 **3개·25.056초·exit 0**이다.

최종 경계는 일반 마감/미완료 표시 각각에 대해 ① 이전 임시 파일 없음 ② 이전 소유 임시 파일 있음 ③ 이전 임시 파일과 더 최신 요청의 읽기 예산 부족을 대조한 **1개·6경우·13.568초·exit 0**이다. 실제 게시된 사유는 최신 요청 하나뿐이며, 원래 CSV/fact 바이트·설정 세대·실패 이력은 유지된다. 복구 전 실제 예약 총량과 필수 출력 blocked, 복구 후 예약 반환, 일반 마감의 logger ID·저장 순번·fact hash, 미완료 표시의 오래된 마감 제거, 실패 이력이 남은 종료 결과를 확인했다.

최종 관련 8개 모듈은 **490개·0 skip·456.841초·exit 0**이며 F01을 포함했다. ruff exit 0, mypy 14개 소스 exit 0이다. 기존 CSV 시험 135개의 AST는 그대로이며 새 시험 1개·준비 helper만 추가했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-staging-budget-verification.json)에 시험 준비 정정, 세 번의 결함 재현과 수정, 6경우·전체 회귀·정적 검사·소스/로그 hash를 연결했다.

이는 이미 등록된 설명 파일의 갱신 경계다. 최초 생성 예산, 재시도 상한, 세대/종료 경쟁과 3.3은 남는다. JSON 직렬화 전 할당과 전체 작업 공간 비용은 U05/7.2에서 처리한다. 3.2는 in-progress를 유지하며 전체 health·설치본·master 통합·서버 적용을 완료한 것으로 표시하지 않는다. 서버·백업·운영 설정·원격 쓰기는 수행하지 않았다.

### 3.2 최초 생성 예산·재시도 상한 검증과 단계 완료

제품 소스 `9dba78b30563bab72a7108ec94fb5fbf2bd9392a`에서 검증만 추가했다. 최초 설명 파일의 JSON이 만들어진 직후 공유 CSV 예산을 실제 예약하고 같은 크기의 bytearray를 점유해 최초 생성 예약을 실패시켰다. 설정 유지와 이후 목적지·설명 파일 설정 변경의 **2경우**에서 원래 CSV 한 행·접수 ID·내용 hash·원래 설정 세대가 보존됐다. 설명 파일은 만들어지지 않았고 미예약 원문을 복구 객체로 남기지 않았다. 메모리 해소 뒤에도 과거 설명 파일을 새 설정으로 재구성하지 않으며, 정상 종료 실패·재시작 거절·최종 검증기의 metadata 누락/CSV 및 종료 INCOMPLETE가 유지됐다. 이 시험은 **1개·2.723초·exit 0**으로 처음부터 통과했다.

승인된 R02는 최소 공간 예약 실패 때 사유 있는 실패 종결과 원래 접수·실패 근거 보존을 허용한다. 따라서 최초 생성의 수동 확인 상태 자체를 결함으로 선언하거나 새 설정으로 자동 복구하는 코드를 추가하지 않았다. JSON 생성 전 할당 비용은 U05/7.2의 미완료로 유지한다.

최초 생성 복구·등록 파일의 주기 검사·갱신 요청의 **3경우**에서는 실제 CSV owner와 실제 파일 접근 실패로 재시도를 관찰했다. 예약 시각 전 접근은 없고 실패 후 간격은 2→4→8→16→30→30초로 제한됐다. 종료가 실제 owner를 join한 뒤 시계를 진행시키고 재시도 진입점을 호출해도 추가 파일 접근이 없었다. 실패 이력·원래 세대·미해결 상태·재시작 거절과 최초 복구 payload의 예약도 보존됐다. 이는 가상 시계의 스케줄 검증이며 실제 지연 성능 수치가 아니다.

이 재시도 시험의 첫 두 실행은 각각 **1개·13.186초·failures=2·exit 1**, **1개·13.621초·failures=2·exit 1**이었다. periodic/update의 정상 준비 단계에서 CSV 시계만 진행시키고 실제 trace writer의 import 시점 기본 시계는 그대로 둔 시험 구성 오류였다. 실제 trace writer를 가짜로 바꾸지 않고 공개 `clock` 인자로 같은 제어 시계를 전달해 **1개·9.286초·exit 0**을 확인했다. 두 실패 로그는 그대로 보존하고 제품 결함 RED로 세지 않는다.

최종 소스에서 새 시험 2개와 기존 무유입 복구·최신 요청·등록/갱신 예산·읽기 복구·이전 설정 세대의 마감 실패·날짜 전환을 함께 실행해 **11개·0 skip·56.941초·exit 0**을 확인했다. 기존 CSV 시험 136개의 AST는 변경하지 않았다. ruff exit 0, mypy 14개 소스 exit 0이다. 이전 제품 수정의 490개 전체 관련 모듈 근거와 이번 영향 검사를 연결하며, 새 시험이 포함된 492개 전체를 실행했다고 주장하지 않는다.

[검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-initial-cap-verification.json)은 모든 실행 명령·로그·종료 코드·소스 hash, 시험 구성 정정, 완료 조건별 근거를 묶는다. Task Master가 요구한 새 유입/UI 없는 복구, 원래 파일·세대 연결, 과거 실패 보존을 대조해 **3.2를 done으로 갱신**했다. 3.3의 설정/날짜 전환 전후 runtime과 최종 validator 통합, U05의 전체 작업 공간, U04의 전체 무결성은 별도 미완료다. 서버·설치·전체 백업·원격 쓰기는 수행하지 않았다.

### 3.3 설정·날짜 전환의 runtime과 최종 metadata 대조 완료

기준 HEAD `e09c05130f0b887404a30b0cc3cdfdf10f537e15`에 시험 2개를 추가했다. 제품 소스는 변경하지 않았다. 실제 CSV owner에 두 행을 접수하고 설정 경로 변경 또는 자정 전환으로 파일이 나뉜 뒤, 현재 설명 파일을 정상/누락/손상/같은 바이트의 다른 파일로 교체한 **8경우**를 대조했다. 실제 원문·접수 ID·hash·설정 세대와 서로 다른 두 파일이 최종 검증에 연결됐다. 이상이 있으면 새 유입 없이 runtime이 필수 출력 blocked와 수동 확인 상태를 게시했고, 정상 종료와 최종 CSV/metadata 검증도 INCOMPLETE였다. 원래 CSV와 외부 교체 파일은 덮어쓰지 않았으며 독립 검증기도 입력을 바꾸지 않았다. 단일 실행 **1개·21.977초·exit 0**으로 처음부터 통과했다.

비필수 조건은 별도 **2경우**로 확인했다. 설명 파일을 끈 v1/v2 모두 runtime available·정상 종료 성공·sidecar 실패 0이었다. v1의 metadata 검증은 NOT_EVALUATED, 현재 엄격한 v2 검증은 설명 파일 누락으로 INCOMPLETE였다. 이는 runtime 쓰기 실패가 아니라 검증 근거 부족이다. 설명 파일을 새로 만들거나 비활성 설정을 소급 변경하지 않았다. 단일 실행 **1개·2.641초·exit 0**이다. 전체 `data_integrity_status`는 두 경우 모두 NOT_EVALUATED를 유지하며, 더 넓은 계약/공개 판정의 연결은 U04/U06 범위다.

최종 관련 회귀에는 위 두 시험과 기존 무유입 복구·원래 세대·최신 요청·마감 실패·날짜 전환·최종 누락/바이트 변경/오래된 마감/실제 읽기 검증을 포함했다. **12개·0 skip·58.459초·exit 0**, ruff exit 0, mypy 14개 소스 exit 0이다. 기존 CSV 시험 138개 AST는 그대로다. 이전 490개 관련 모듈 실행과 3.2의 11개 영향 검사 근거는 재사용하며, 신규 시험을 포함한 494개 전체를 실행했다고 표현하지 않는다.

판정 범위도 구분했다. 이미 마감한 파일이 나중에 변한 경우 최종 검증은 거절하지만 과거 runtime 정상 종료 사실을 새로 실패로 바꾸지 않는다. 최종 metadata commitment는 내용·크기·hash·경로와 CSV 파일 신원에 결합하며, 마감 뒤 바이트가 같은 metadata의 파일 신원만 바꾼 경우까지 검출한다는 주장은 하지 않는다. 이번 동일 바이트 교체 시험은 runtime이 소유·감시 중인 설명 파일의 경계다.

[검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.3-sidecar-validator-verification.json)에 명령·전체 로그·종료 코드·소스 hash·기존 시험 불변과 범위 제한을 연결했다. 3.3 및 부모 U03을 done으로 갱신했다. 생성 전 메모리 비용(7.2), 세 저장 경로 전체 무결성(U04), 전체 health·설치본·master 통합·서버 적용은 완료되지 않았다. 서버·전체 백업·원격 쓰기는 수행하지 않았다.

## 4.1 — 이미지 초기 reader의 파일 교체 검증과 수정

기준 HEAD `b86c1ef3808777295c9ba48cca5fdcf404fe9fd7`에서 실제 이미지 fact 파일을 다른 파일로 바꿔 연 뒤, reader를 닫을 때 원래 경로를 돌려놓았다. 초기 hash 읽기와 CSV 행 읽기 모두 다른 파일을 읽었는데도 정상 초기화로 채택하는 RED **1개·2경우·0.057초·failures=2·exit 1**을 확인했다. 단순한 경로 전후 비교는 이 교체를 놓쳤다.

초기화에 한해 실제 열린 handle의 device·파일 ID·크기·수정 시각과 현재 경로를 원래 신원에 대조한다. hash/행 reader 각각 읽기 전후에 확인하고, 불일치는 기존 수동 복구 상태로 보존한다. 원래 경로가 돌아와도 반복 probe나 새 writer 생성으로 불확실성을 지우지 않는다. GREEN은 **1개·2경우·0.068초·exit 0**이다.

실제 열린 파일의 이름 변경 시도는 binary/text × 읽기 직전/직후의 **4경우**를 확인했다. OS가 열린 파일 이름 변경을 거부하면 원래 파일의 정상 hash·행 수를 유지해야 하며, 실제 교체가 가능한 경우에는 정상 채택을 거절하도록 시험했다. 이는 Windows 실행 결과이며 다른 OS의 파일 교체 동작을 검증했다는 뜻이 아니다. 기존 일시 open 오류와 재시도 사이 교체/누락을 함께 실행한 **4개 시험·0.238초·exit 0**으로 원래 파일과 외부 파일이 변경되지 않음을 확인했다.

새로 추가한 `fstat`의 읽기 전/후 일시 오류도 binary/text **4경우**로 검사했다. 오류 중 blocked이며, 신원 불일치로 확정되지 않은 단순 접근 오류는 같은 원래 파일에서 다시 검사해 정상으로 회복했다. 실제 handle 닫힘·실패 횟수·원문 보존을 확인했으며 **1개·0.114초·exit 0**이다.

최종 7개 관련 모듈(초기화·보존·이미지 연결·파일 검증·API·이미지 종료·종료 회귀)은 **387개·0 skip·145.988초·exit 0**이다. ruff exit 0, mypy 14개 소스 exit 0이다. 기존 초기화 시험 36개 AST는 그대로이고 신규 시험 3개만 추가했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/4.1-image-initial-reader-verification.json)에 RED/GREEN·경계 검사·최종 회귀의 실제 명령, 전체 로그, 소스 hash와 종료 코드를 연결했다.

Task Master의 4.1은 done이다. reader 닫기 실패의 자원 보존(4.2), 이전 retention scan 정리 실패(4.3)는 별도로 남는다. 전체 health·새 설치본·운영 적용을 완료한 것은 아니며 서버·전체 백업·원격 쓰기는 수행하지 않았다.

## 4.2 진행 — 이미지 reader 닫기 오류 수정의 통합 검증 필요

HEAD `9f0757667639ae186951e44da59db2fb8ecd799e` 이후 작업 트리에 reader 닫기 처리와 시험이 추가됐다. 실제 바이너리/텍스트 reader 각각에서 열린 채 닫기 실패·실제 닫힌 뒤 오류를 발생시킨 4경우 모두, 처음에는 닫기 불확실성이 일반적인 읽기 오류로 처리됐다. [RED 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/4.2-image-reader-close-red-r1.log)는 1개 시험·4개 실패·exit 1이다.

현재 `_owned_fact_reader`는 미확정 상태와 열린 handle/context/reservation을 보존하도록 작성돼 있다. 직접 writer를 생성하는 단일 시험은 원문 보존·반복 열기 차단·같은 경로의 새 writer 초기화 차단을 확인하며 **1개·4경우·0.046초·exit 0**이다. [GREEN 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/4.2-image-reader-close-green-r1.log)와 [실행 소스 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/4.2-image-reader-close-green-r1-exit.json)을 확인했고 기록된 소스 8개는 현재 바이트와 일치한다.

**4.2는 미완료다.** 이 시험에는 서비스의 실제 메모리 예약 callback이 없다. 실제 worker의 미확정 owner 보존·예약 유지/반환·설정 세대 변경·정상 종료 차단·상태 응답, 읽기/닫기 동시 오류와 관련 회귀·정적 검사가 남았다. `bind_destination_probe_generation`은 미확정 상태 검사 전에 세대를 대입하므로 호출부 차단과 함께 보존 조건을 확인해야 한다. 4.1의 387개 회귀 결과는 변경 전 근거이며 현재 수정본의 전체 통과를 뜻하지 않는다.

이번 재점검은 코드를 읽고 문서·증거를 대조했으며 제품/시험 코드를 추가 수정하거나 시험을 재실행하지 않았다. [문서 점검 r8](../../.taskmaster/reports/remaining-code-audit-20261029-r8.json)에 현재 소스·상태·링크 검산을 기록한다.

### 4.2 실제 worker·예약·세대·종료 검증과 단계 완료

실제 worker가 기존 이미지 fact를 바이너리/텍스트로 읽는 동안, 파일을 닫기 전 실패하거나 실제 닫힌 뒤 오류를 보고하는 **4경우**를 확인했다. 미확정 writer가 전역 owner로 남고, 실제 열린 파일에 대해서만 원래 작업 공간 예약을 유지했다. 파일이 닫힌 경우 예약은 반환하지만 수동 확인 상태는 보존했다. 경로 변경·초기화 요청·강제 worker 재시작은 새 owner로 우회하지 않았다. 압력 상태는 blocked, 정상 종료는 false, 종료 후 worker는 정지, capture 접수/실패 수는 각각 0이며 최종 manifest는 거부됐다. 보관 예약의 경로·설정 세대와 원문 hash도 유지했다. 첫 실행 **1개·4경우·0.090초·exit 0**이므로 새로운 RED로 표시하지 않는다.

별도로 `bind_destination_probe_generation(18)` 호출 시 미확정 reader의 원래 세대 17이 18로 바뀌는 **4개 실패·exit 1**을 재현했다. 미확정 상태를 먼저 확인한 뒤 세대를 대입하도록 순서를 바꿨으며 직접 writer/실제 worker 검사는 **2개·0.137초·exit 0**이다. 호출부의 사전 차단에만 의존하지 않고 writer의 실패 세대도 보존한다.

읽기 오류와 닫기 오류의 동시 발생을 포함해 직접 writer 시험을 **8경우**로 확장했다. 닫기가 정상 완료된 읽기 오류 **2경우**는 수동 복구로 고정되지 않고 같은 원본에 재시도해 행 수·hash가 일치했다. 실제 worker 4경우와 함께 **3개 시험·14경우·0.222초·exit 0**을 확인했다.

최종 7개 관련 모듈은 **390개·0 skip·148.237초·exit 0**이다. ruff exit 0, mypy 14개 소스 exit 0이며 기존 초기화 시험 39개 AST는 그대로다. 새 시험 3개를 추가했다. [4.2 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/4.2-image-reader-close-verification.json)에 최초 RED, 세대 RED, 각 GREEN, 최종 회귀의 명령·전체 로그·종료 코드·소스 hash를 연결했다. 오류 경로 시험의 로그 메시지는 보존하며 unittest 최종 결과는 OK다.

Task Master의 **4.2를 done으로 갱신**했다. 초기 reader 닫기 불확실성의 원본/자원·예약 보존과 자동 정상 전환 차단을 완료했으며, 이전 retention scan 정리 실패(4.3)는 이 근거로 완료 처리하지 않는다. 전체 health·새 설치본·서버 적용·전체 목표는 미완료다.

## 4.3 — 이전 이미지 retention 정리 실패와 writer 교체 완료

기준 HEAD `d360382fc39c723ca31ebf78205b271aab860aac`에서 실제 디렉터리 열거 자원과 실제 이미지 worker를 사용했다. 최초 시험은 최근 정리 시각 때문에 scan을 시작하지 못한 준비 오류였다(**1개·0.639초·exit 1**). 이를 정정한 뒤 닫기 실패가 수동 확인 상태로 남지 않고 실제 디렉터리 자원의 소유권이 사라지는 RED를 확인했다(**1개·0.627초·exit 1**). 실패한 디렉터리 context를 writer가 별도로 보유하고 정리 미확정·원래 세대를 유지하도록 수정해 **1개·1.176초·exit 0**을 확인했다.

그다음 목적지를 바꾸면 이전 자원 닫기 전에 새 writer가 전역 owner를 대체하는 RED(**1개·0.028초·exit 1**)를 확인했다. 이전 정리가 성공한 뒤 새 writer를 생성·등록하도록 수정했다(**2개·1.074초·exit 0**). 이어 실제 public manifest 호출이 다른 스레드에서 활성 scan을 닫으려는 RED(**1개·0.026초·errors=1·exit 1**)를 확인했고, 현재 owner의 정리를 기다리는 FactPersistencePending으로 처리했다(**2개·1.160초·exit 0**).

최종 경계는 **3개·1.332초·exit 0**이다. 실제 중첩 디렉터리 자원 4개 모두 닫기 실패 후 소유권이 유지되고, 600개 원본 이미지는 변하지 않았다. 반복 정리·probe·세대 변경으로 오류를 지우거나 다시 닫지 않는다. 실제 worker의 초기화 변경과 이미 접수된 새 목적지 이미지 두 경로에서 이전 owner·세대·실패 근거, 접수 이미지의 원래 ID·바이트·목적지·queue task·예약이 보존됐다. 새 writer 생성·중복 owner·잘못된 available·정상 종료·최종 manifest 발급은 차단되고, 기존 fact/JPEG 바이트와 접수/쓰기/잔량 집계는 일치했다. 접수 이미지 보존 시험은 추가 수정 없이 처음부터 통과했다.

최종 관련 7개 모듈은 **393개·0 skip·148.406초·exit 0**, ruff exit 0, mypy 14개 소스 exit 0이다. 기존 초기화 시험 42개·retention 시험 13개의 AST는 그대로이고 새 시험 3개·준비 helper 1개만 추가했다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/4.3-retention-verification.json)에 준비 오류와 세 번의 제품 RED, GREEN, 최종 회귀의 명령·전체 로그·소스 hash·종료 코드를 연결했다. 기존 Starlette 경고와 오류 주입 시험의 ERROR 출력은 보존했으며 unittest 결과는 OK다.

Task Master **4.3과 부모 4가 done**임을 재조회했다. U07 전체가 끝난 것은 아니며 spool 교체/삭제(5.1–5.3), 시작 취소/잔여 task(6.1–6.3)는 남는다. 미확정 디렉터리 자원의 보존은 안전한 자동 복구 완료를 뜻하지 않는다. 메모리 총비용(U05), 세 저장 경로 전체 무결성(U04), 전체 health·새 설치본·서버 적용은 이번 완료 범위에 포함하지 않는다.

## 5.1 — spool 쓰기 전후 파일 교체 검증과 수정 완료

기준 HEAD `af0f93cb31c0b1aa472b3a82b6163013f0b05c58`에서 마지막 경로 검사 뒤 실제 append open 직전에 파일을 교체했다. 교체된 다른 파일에 온도 행이 추가되는 RED(**1개·0.031초·exit 1**)를 확인했다. 열린 handle의 device·inode·크기·수정 시각과 경로를 이전 stamp에 대조하도록 보완했고 **1개·0.019초·exit 0**을 확인했다. 내용·크기·수정 시각까지 같은 다른 파일도 별도 회귀에 포함했다.

실제 쓰기/닫기를 마친 직후 파일을 교체하면 새 파일이 정상 복구 원본으로 등록되는 RED를 기존 segment(**1개·0.028초·exit 1**)와 새 segment(**1개·0.011초·exit 1**)에서 각각 확인했다. 닫기 후에도 원래 device·inode와 예상 최종 크기를 확인한 뒤 segment/stamp를 등록한다. 새 파일 생성은 이미 디스크를 변경한 단계로 기록하므로 이후 오류도 미확정 상태에 남긴다. 서로 다른 원본/교체 파일의 바이트와 관측 ID는 그대로 보존한다.

보강 후 기존 partial-write 시험의 proxy가 fileno를 제공하지 않아 실제 write에 도달하지 못했다(**4개·0.046초·failures=1·exit 1**). proxy가 실제 handle의 fileno만 전달하도록 정정했다. 원래 부분 쓰기 바이트·반복 쓰기 차단·원문 보존 검사는 유지했고, 새로운 교체 경계와 기존 short-write/close 실패를 함께 **5개·0.050초·exit 0**으로 확인했다. 이 proxy 오류를 별도 제품 결함으로 세지 않는다.

실제 온도 queue에서는 파일 교체를 확인한 뒤에도 spool_manual_recovery가 false인 RED(**1개·0.123초·exit 1**)를 확인했다. 기존 owner가 읽은 writer의 확정 미해결 상태를 즉시 게시하고 접수·자동 복구 예약을 차단하도록 수정했다(**1개·0.142초·exit 0**). 원래 pending 관측 synthetic-A:1과 이전 바이트/건수·설정 세대 17, 실패한 새 관측 synthetic-A:2의 식별자를 보존한다. 파일 사용량은 unknown, 압력은 blocked/manual이며 기존 fact·이동된 원본·교체 파일은 변경하지 않는다. 시계를 진행해도 자동 복구하지 않고 정상 종료는 false다.

관련 경계 **7개·0.202초·exit 0** 후 동일 바이트 교체에 수정 시각 일치 조건을 추가했다. 최종 관련 6개 모듈은 **602개·0 skip·543.177초·exit 0**이며 F01을 포함한다. ruff exit 0, mypy 14개 소스 exit 0이다. 기존 시험 중 위 partial-write proxy의 fileno 추가만 변경했고 나머지 기존 시험 AST는 보존했다. 새 시험은 5개다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/5.1-spool-append-verification.json)에 네 번의 제품 RED·각 GREEN·proxy 준비 정정·최종 회귀의 명령·전체 로그·소스 hash·종료 코드를 연결했다.

Task Master 5.1은 done이며 5.2·5.3은 pending이다. 이번 결과는 Windows 실제 파일의 쓰기 경계에 한정하며, 임의로 이동된 spool의 자동 복구나 모든 OS의 동작을 보장하지 않는다. 삭제 직전 교체·삭제 실패 재시도, 전체 무결성·메모리 비용·전체 health·설치본·통합은 남는다. 서버·운영 설정·전체 백업·원격 쓰기는 수행하지 않았다.

## 5.2 — spool 삭제 직전 교체와 열린 원본의 삭제 검증 완료

기준 HEAD `738b3140d33915613e6d617df0c9c57add9625ba`에서 복구 CSV 행을 저장한 뒤 실제 삭제 직전에 spool을 같은 내용·크기·수정 시각의 다른 파일로 교체했다. 기존 path unlink가 다른 파일을 삭제하는 RED **1개·0.040초·exit 1**을 확인했다. 원래 파일은 별도 경로에 보존해 실제로 어떤 파일이 삭제됐는지 대조했다.

기존 MetadataFile을 재사용해 삭제 owner를 open 이전에 등록한다. 실제 열린 원본의 device·inode·크기·수정 시각과 경로를 확인하고, Windows handle에 삭제를 지정한 뒤 닫힘을 확인한다. 경로 unlink 대체 처리는 없다. 교체된 다른 파일과 원래 파일을 보존하고, 이미 저장한 관측 svc-1:1은 한 번만 기록됐다. 원래 stamp·복구 offset과 미확정 상태를 유지하고 새 segment/재복구로 우회하지 않는다. 기존 segment 회전·legacy 원본 보존도 포함한 GREEN은 **2개·0.567초·exit 0**이다.

원본 신원 확인 뒤 실제 native 삭제 직전에는 replace·rename·unlink·write의 **4개 실제 파일 조작**을 시도했다. Windows가 모두 거절했고 원래 열린 바이트만 삭제 후 닫혔다. 외부 파일은 보존되고 반복 복구에서 중복 기록이 없었다(**1개·0.026초·exit 0**). 삭제 핸들 닫기 전 오류와 실제 닫힌 뒤 오류 **2경우**도 검사했다. 열린 자원은 owner에 남고, 실제로 닫혔더라도 미확정 상태·원래 stamp/offset은 유지하며 자동 재시도를 막았다(**1개·0.026초·exit 0**).

실제 queue owner에서는 synthetic-A:1이 CSV에 한 번 저장된 뒤 파일 교체를 확인했다. 원래 spool과 외부 파일, 세대 17, 저장된 관측 ID와 복구 offset을 보존했다. owner의 마지막 측정 건수/바이트는 unknown 표시와 함께 유지하고 압력은 blocked/manual, 새 접수와 자동 복구는 중단됐다. 시간이 진행돼도 파일을 다시 쓰지 않고 정상 종료는 false다(**1개·0.210초·exit 0**). 마지막 측정 건수 1은 현재 미저장 행이 1개라는 확정치가 아니며 실제 CSV 저장 사실과 구분한다.

최종 관련 6개 모듈은 **606개·0 skip·544.663초·exit 0**이고 F01을 포함한다. ruff exit 0, mypy 14개 소스 exit 0이다. 기존 fact 57개·queue 86개 시험 AST는 유지했고 새 시험 4개만 추가했다. MetadataFile와 queue 제품 코드는 변경하지 않았다. [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/5.2-spool-delete-verification.json)에 실제 명령·전체 로그·RED/GREEN·경계 시험·소스 hash·종료 코드를 연결했다.

5.2는 done이며 5.3은 pending이다. 이번 검증은 Windows의 열린 파일 보호/삭제에 한정한다. 삭제 실패의 재시도·보존 바이트와 종료 판정의 일치(5.3), 전체 무결성·메모리 비용·전체 health·새 설치본·통합은 남는다. 서버·운영 설정·전체 백업·원격 쓰기는 수행하지 않았다.

## 5.3 — spool 삭제 실패 재시도·잔량·정상 종료 검증 완료

기준 HEAD `cbe474ae171fdededac14338dd73f83c39948cd2`에서, CSV 저장 뒤 삭제만 실패한 spool을 다음 복구가 건너뛰는 RED **1개·0.024초·exit 1**을 확인했다. 완독 segment도 원래 stamp와 열린 파일 신원을 확인해 다시 삭제하도록 수정했고, 기존 legacy 보존과 함께 **2개·0.504초·exit 0**을 확인했다.

실제 queue owner에서는 미저장 행이 0이라는 이유로 삭제 대기 파일이 disabled/drained로 취급되는 RED **1개·0.184초·exit 1**을 확인했다. 미저장 행/바이트와 삭제 대기 파일/바이트를 구분하고 복구 예약·원래 접수 시각·압력 필수 여부·목적지 해제·정상 종료에 연결했다. 새 유입 없이 같은 원본을 재시도하는 GREEN은 **1개·0.326초·exit 0**이다. 과거 실제 쓰기 실패가 있으면 물리 복구 뒤에도 이력을 지우거나 clean으로 바꾸지 않는다.

재시작 직후 닫힘이 확인된 삭제 오류가 발생하면 초기화 실패로 worker가 끝나는 RED를 두 모드에서 확인했다(**1개·failures=3·0.055초·exit 1**, 마지막 하나는 전체 시도 수 대조). 원본·저장된 CSV가 검증된 삭제 대기는 같은 owner의 예약 재시도로 이어지고, 닫기 불확실성은 기존 수동 확인 경로에 남는다. 실제 종료 전/후와 새 owner에서의 재복구는 **1개·0.274초·exit 0**이다.

새 접수가 삭제 재시도를 예정 시각보다 앞당기는 RED **1개·0.316초·exit 1**을 확인했다. 삭제가 끝날 때까지 새 접수는 기존 한도의 큐에 원래 ID·payload·예약을 보유하며, 복구 완료 파일을 다시 쓰거나 새 segment로 우회하지 않는다. 원본 삭제 후 새 행은 한 번만 저장한다. 삭제 대기 중 종료를 요청하면 worker는 멈추되 큐의 실제 payload·예약·미저장 건수와 원본은 보존하고 close는 false다. 반복 삭제 실패의 backoff와 실제 예약까지 포함한 5개 경계는 **1.252초·exit 0**이다.

관련 6개 모듈 **611개·0 skip·541.397초·exit 0**을 실행하는 동안 별도 임시 파일로 추가 검토했다. 완독 파일의 삭제만 재시도해도 8KB 읽기 예약을 요구하는 실패를 확인했다. 독립 재현기는 가져온 TestCase까지 자동 발견해 **62개·errors=1**을 실행했으며 이를 62개 신규 시험으로 세지 않는다. 기존 시험에 옮긴 첫 실행은 예외 class import 누락으로 발생한 준비 오류(**1개·0.024초·exit 1**)였고 제품 RED와 구분한다. import를 고친 뒤 실제 예산 거절 RED **1개·0.017초·exit 1**을 확인했다. 완독 위치가 검증된 경우 원문을 다시 읽지 않고 기존 handle 기반 삭제를 수행하도록 수정했다. 최종 6개 경계는 **1.287초·exit 0**이다.

마지막 수정 이후 영향 범위인 fact/queue 2개 모듈을 **153개·0 skip·60.601초·exit 0**으로 다시 실행했고, ruff exit 0·mypy 14개 소스 exit 0을 확인했다. 611개 실행은 마지막 수정 전 6개 모듈 근거이고, 153개는 마지막 소스의 영향 검사다. 둘을 같은 시점의 전체 실행이나 합산 시험 수로 표현하지 않는다. 두 실행 모두 F01을 포함했다. 기존 fact 60개·queue 87개 시험 AST는 유지했고 새 시험 6개만 추가했다.

[5.3 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/5.3-spool-delete-verification.json)에 실제 명령·소스 hash·전체 로그·종료 코드·준비 오류·최종 영향 범위를 연결했다. Task Master의 **5.3과 부모 5가 done**임을 재조회했다. 다음은 6.1 시작 취소 경계이며, U07 전체·메모리 총비용·세 저장 경로 전체 무결성·전체 health·설치본·master 통합은 아직 미완료다. 서버·운영 설정·백업·원격 쓰기는 수행하지 않았다.

## 6.1 — 시작 취소 중 journal 초기화·종료·재시작 검증 완료

기준 HEAD `64a30f5294b0e66cc68cb1a0f0b01c41141c3ae5`에서 실제 journal 생성과 fact owner를 사용해 시작 취소를 재현했다. 시작 호출은 취소됐지만 `to_thread` 초기화가 계속되는 동안 종료 상태에 그 작업이 없었다(**1개·0.533초·exit 1**). 초기화를 소유 task로 보존하고 caller 취소로 함께 취소되지 않도록 보호했다. 다음 시작은 이 task를 정리하기 전에는 journal 잠금이나 owner 상태를 바꾸지 않고 거절한다.

초기 GREEN은 **1개·3.565초·exit 0**이다. 종료는 기존 제한 시간 안에서 초기화를 기다리고, 시간이 지나면 `timeout_pending`으로 남긴다. 늦은 완료·실패도 기존 종료 근거에 연결하며, 실제 완료 뒤 명시적 stop과 journal close를 거치면 이전 writer를 남기지 않고 새 owner로 시작한다. 취소된 시작에서는 시험 센서 요청이 0건이다. 실제 journal 복구 오류가 늦게 발생하는 경우와 기존 동시 시작·monitor/producer 종료·lifespan 마감 경계는 **11개·15.389초·exit 0**이다. 늦은 실패는 정상 완료로 올리지 않는다.

첫 관련 5개 모듈 실행은 **456개·198.080초·errors=1·exit 1**이었다. CSV 이미지 시작 시험이 남긴 통신 종료 상태를 다음 온도 수신 시험이 초기화하지 않아 `SPOT transport shutdown has started`가 발생했다. 해당 두 시험만 같은 순서로 실행해 **2개·0.050초·errors=1·exit 1**로 재현한 뒤, 기존 시험의 통신 상태 패치에 `_spot_http_transport_shutdown_started=False` 한 항목만 추가했다. 제품의 종료 보호와 기존 검증 조건은 변경하지 않았다. 동일 두 시험은 **2개·0.050초·exit 0**이다.

마지막 소스에서 같은 5개 모듈·같은 순서로 **456개·0 skip·196.389초·exit 0**을 확인했고, ruff exit 0·mypy 14개 소스 exit 0이다. F01을 포함했다. 기존 SPOT API 시험 200개의 AST는 유지했고 새 취소 시험 2개를 추가했다. 온도 시험은 위 상태 패치 외 기존 메서드·검증 조건이 그대로다. [6.1 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/6.1-journal-cancel-verification.json)에 명령·소스 hash·전체 로그·RED/GREEN·시험 격리 오류를 보존했다.

Task Master 6.1은 done이고 부모 6은 in-progress다. 다음은 6.2이며 6.3·전체 무결성·전체 health·설치본·master 통합은 남아 있다. 파일 I/O 자체를 강제 중단한 것이 아니며, 끝나지 않은 초기화는 미완료로 보존한다. 서버·운영 설정·백업·원격 쓰기는 수행하지 않았다.

## 6.2 — 비-poll producer의 잔여 소유권과 재시작 검증 완료

기준 HEAD `d7dfeb1af75767ea8b3cd3ffdf5133f9fc6f9334`에서 실제 fact owner·journal·monitor·localhost HTTP 수집을 시작한 뒤 diagnostics, internal-temperature, 두 작업 모두의 취소 완료를 지연시켰다. poll과 writer가 종료됐어도 남은 task를 재사용하고 이전 종료 근거를 초기화하는 RED **1개·3경우 실패·4.291초·exit 1**을 확인했다. 이 경계는 개발 PC의 결정적 오류 주입 재현이며 운영 서버에서 관측한 사고를 뜻하지 않는다.

새 시작 전에 두 task의 참조가 남아 있으면 거절하는 4줄 검사를 추가했다. timeout_pending과 cancelled_late, 기존 owner·journal·task 신원은 보존하고 새로운 HTTP 수신을 시작하지 않는다. 이미 실행 중인 poll에 대한 중복 start는 기존대로 반환한다. 늦게 완료됐더라도 명시적 stop으로 참조를 정리하기 전에는 재시작하지 않으며, 정리 후 새 owner와 실제 수신이 정상 시작됨을 확인했다. 초기 GREEN은 **1개·3경우·4.089초·exit 0**이다.

최종 소스의 관련 5개 모듈은 **457개·0 skip·208.206초·exit 0**, ruff exit 0·mypy 14개 소스 exit 0이다. F01을 포함했고 기존 시험 메서드 202개의 AST는 그대로이며 새 시험 1개를 추가했다. 오류 주입 로그와 기존 Starlette/httpx 경고는 보존했다. [6.2 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/6.2-producer-restart-verification.json)에 명령·소스 19개 hash·전체 로그·종료 코드·변경 diff를 연결했다.

### 위험 평가와 제한된 모델 검사

다시 읽은 AGENTS.md에는 **Risk-Based Formal Verification 43줄**이 추가돼 있었다. 이 변경은 이전 세대 task의 소유권·종료 근거·재시작 순서에 영향을 주므로 고위험으로 평가했다. 기존 회귀에 더해 두 작업의 완료/timeout/재시작 순서 조합을 제한된 상태 모델로 검사했다. 기존 WSL의 JDK 21·SHA256 고정 TLC 1.7.4를 재사용했으며 새 도구 설치는 하지 않았다.

| 대상·소스 대응 | 속성·범위 | 실제 검사 결과 |
|---|---|---|
| [SpotProducerRestart](../../tla/SpotProducerRestart.tla), `_start_spot_poll_loop`·`_stop_spot_poll_loop`·늦은 완료 callback | 잔여 작업 0/1/2개, 최대 2세대. 세대 사이 잔여 참조 이전 금지·거절한 시작의 종료 근거 보존·조건부 stop 반환 | [matrix](../../tla/SpotProducerRestart.matrix) 4/4·도달성 4/4·총 258상태, [의도적 오류](../../tla/SpotProducerRestart.mutations) 5/5 탐지. 주 담당자가 최종 두 명령을 다시 실행해 모두 exit 0 |

원래 가드 누락의 4상태 반례는 위 실제 asyncio 시험에서도 재현돼 `reproduced`로 분류했다. 완료됐으나 정리되지 않은 참조를 허용하는 잘못된 가드도 탐지했다. 최초 mutation 실행의 문자열 치환 공백 오류는 수정 전 로그에 남겼으며 통과로 세지 않았다. 최종 소스 5,355줄의 검토로 모델 대응을 확인했다.

**가정과 한계:** start/stop의 기존 lock, 다른 자원 검사 통과·보조 정리 성공, 제한 시간 진행을 가정한다. producer 자체가 반드시 끝난다고 가정하지 않는다. task 완료와 등록된 callback 처리는 한 단계로 추상화했으므로 임의 callback 지연은 **NOT VERIFIED**다. CSV/JPEG 내용, 메모리 순서, 부분 시작 오류(6.3), 실제 장비·서버는 이 모델에 포함하지 않는다. 제한된 모델 통과는 Python 구현 전체의 정확성 증명이 아니다. Count·공정 상태·sentinel·캐시/TTL·이력/접근 규칙·저장 형식·권한은 바꾸지 않았다.

재현 명령(설치된 formal-verify 스킬 경로를 `<skill-dir>`, 저장소 경로를 `<repo>`로 지정):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SpotProducerRestart.matrix
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SpotProducerRestart.mutations
```

실제 실행 경로·도구 버전·시간 예산·모델 hash·한계는 [6.2 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/6.2-producer-restart-verification.json)과 [검토 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/6.2-formal-findings.md)에 보존했다. Task Master 6.2는 done이며 부모 6은 in-progress다. 다음은 6.3이다. 강제 종료·서버 적용·전체 health·새 설치본·전체 목표 완료는 이번 결과에 포함하지 않는다.

## 6.3 — 실제 owner의 부분 시작 실패 마감 검증 완료

기준 HEAD `e42ba9decc27d8bee234d05a271631f8c05890ea`에서 실제 CSV·온도 fact·이미지·journal owner가 생성된 뒤 monitor 시작 지점에 오류를 주입했다. 첫 경계는 **1개·0.540초·exit 0**으로 통과했다. 추가한 이미지 입력의 ID 형식 오류로 두 조건이 실패한 실행(**1개·failures=2·1.566초·exit 1**)은 시험 준비 오류로 보존했다. 입력 ID를 관리 형식에 맞게 정정했으며 제품 RED로 표시하거나 제품 코드를 변경하지 않았다.

최종 경계는 **1개 시험·3조건·1.567초·exit 0**이다. monitor 실제 시작 전, 시작 후, 시작 후 실제 stop이 마감된 다음 예외를 보고하는 경우를 확인했다. 종료 전 실제로 살아 있던 CSV·온도·이미지·journal·monitor 스레드는 마감 후 정지했고 instance lock이 제거됐다. 접수한 온도 fact는 `partial-start:1`·원문 `450.0` 한 행, 이미지는 한 JPEG와 대응 fact 한 행이며 원래 바이트·ID·hash가 일치했다. 접수/완료 수, 미저장 잔량·payload 예약·추적 잔량도 일치했다. 센서 요청은 0건이며 PLC·설정 감시 등 관련 없는 서비스는 시작/종료 경계에서 격리했다.

원래 시작 OSError는 보존됐다. 실제 정리 후 stop이 예외를 낸 경우, poll 상태가 complete여도 `failed_stages`에 `spot_poll`이 남고 최종 기록은 `stage_exit_code=2`다. 추가 종료 예외가 없을 때도 시작 오류 때문에 code 2를 유지한다. 실제 lifespan·저장 owner·종료 파일은 대체하지 않았다.

최종 관련 5개 모듈은 **458개·0 skip·200.850초·exit 0**, ruff exit 0·mypy 14개 소스 exit 0이다. F01을 포함했고 기존 시험 메서드 203개의 AST는 보존했으며 새 시험 1개만 추가했다. [6.3 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/6.3-partial-start-verification.json)에 각 실행의 명령·전체 로그·종료 코드·최종 소스 19개 hash와 시험 diff를 기록했다. 제품 수정은 없다.

### 부분 시작·정리 순서의 제한된 모델 검사

| 대상·소스 대응 | 속성·범위 | 실제 검사 결과 |
|---|---|---|
| [SpotPartialStartup](../../tla/SpotPartialStartup.tla), app lifespan·최종 poll/producer probe·SPOT 시작/정리 | 한 번의 시작, 자원 획득 6단계, 시작 실패 위치 0–6 또는 정상 시작, 종료 결과 4종. 정리 호출·원래 오류 보존·종료 예외 유지·남은 자원 실패 판정·lock 해제 호출 | [matrix](../../tla/SpotPartialStartup.matrix) 2/2·도달성 5/5·422상태 통과, [의도적 오류](../../tla/SpotPartialStartup.mutations) 7/7 탐지. 주 담당자의 최종 재실행 모두 exit 0 |

주 담당자 검토에서 초안 모델의 journal 종료 조건이 실제 코드와 다른 점을 발견했다. 실제 코드는 stop 예외와 `tasks_settled`를 별도로 확인하므로 이를 모델에 반영했고 기존 불변식은 유지했다. 수정 전 모델 결과와 잘못된 mutation 호출(exit 2)은 보존하되 최종 근거로 사용하지 않는다. 원래 프로그램 결함을 발견한 것으로 표현하지 않는다.

**가정과 한계:** 한 lifespan 호출과 각 helper가 반환하는 조건의 검사다. 독립적인 fact/image drain·journal close 성공을 가정하며, helper 자체의 추가 예외·정지, 중첩 control 종료, 반복 취소·BaseException, OS의 lock 삭제 성공, 무조건적인 앱 종료 시간은 포함하지 않는다. 이전 complete 상태가 실제 소유권과 모순되는 입력은 **model-only 가상 조건**이며 현재 코드에서의 도달성을 확인하지 않았다. 이 경우의 journal 안전성을 증명한 것도 아니다. 실제 세 시험은 monitor 소유 단계에 대응하며 다른 모델 단계의 실제 재현을 뜻하지 않는다. 의도적 오류 7개 역시 제품 결함이 아닌 model-only 변이다.

재현은 앞 절의 같은 `tlc-matrix.sh`·`mutate.py` 명령에 `SpotPartialStartup.matrix`·`.mutations`를 사용한다. 기존 WSL 도구를 재사용했고, 명령별 60초·모델 작업 10분·검토 정정 5분의 범위를 정했다. [모델 검토 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/6.3-formal-findings.md)에 app.py 전체 읽기와 소스 대응·최종 hash·제외 범위를 남겼다. 형식 검증 결과를 Python 전체 증명이나 실제 서버 검증으로 확대하지 않는다.

Task Master **6.3과 부모 6이 done**임을 재조회했다. U07의 등록 경계 검증을 마쳤고 다음은 **7.1 온도 fact 읽기 작업 공간 예약**이다. 전체 무결성·메모리 총비용·전체 health·설치본·통합과 별도 A01은 남는다. 서버·장비·운영 설정·백업·원격 쓰기는 수행하지 않았다.

## 7.1 진행 — 초기·추가 해시 읽기 버퍼 예약

기준 HEAD `4826e87b505a356d95f161977e2d89c91f1aacbd`에서 실제 1MiB 초과 CSV를 읽는 경계를 확인했다. 새 `test_manifest_hash_reads_reserve_bounded_scratch`의 RED는 **예약 0바이트로 1,048,576바이트 읽기를 요청**해 `hash read exceeded its live scratch reservation`으로 실패했다(**1개·0.311초·exit 1**). 이는 callback을 제공한 기존 코드에서 재현한 결과이며 운영 서버의 메모리 장애를 재현했다는 뜻은 아니다.

초기 hash와 추가 hash에 같은 `_read_manifest_digest`를 연결했다. 파일의 고정 범위를 `readinto`와 예약된 최대 **4KiB 버퍼 하나**로 읽고, 부분 view·전체 view를 정리한 뒤 예약을 반환한다. 파일은 unbuffered로 열어 별도 읽기 버퍼를 만들지 않으며, 마지막 바이트는 정수로만 보관한다. 데이터 크기/행 제한·수집 주기·스키마를 바꾸지 않았다. 이 크기는 임시 hash 작업 공간이며 전체 CSV 인덱스·Python 객체·RSS 상한이 아니다.

같은 시험의 GREEN은 **1개·0.300초·exit 0**이다. 기존 CSV 앞부분·21개 원래 ID·온도 원문 `455.0`·전체 파일 SHA256을 확인했고 예약 잔량은 0이다. 기존 시험 메서드 **62개 AST 불변**, 새 시험 1개 추가다. 관련 fact/queue/shutdown 모듈 **219개·0 skip·99.844초·exit 0**, ruff exit 0·mypy 14개 소스 exit 0을 확인했다. F01도 포함했다. 이전 6.3의 458개와 중복 집계하지 않는다. 명령·소스 hash·전체 로그·보존 검사는 [7.1 읽기 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-fact-hash-scratch-verification.json)에 둔다.

### 읽기 예약·반환 순서의 위험 평가

| 대상 | 검사 범위와 제외 | 근거 |
|---|---|---|
| [FactDigestScratch](../../tla/FactDigestScratch.tla) | callback이 연결된 hash 호출 1개·공유 락을 쓰는 경쟁 접수 1개·기존 예약 유지. 예약 전 할당 금지, 합산 한도, short read의 진행, view/버퍼 해제 후 예약 반환. 생성자 연결·상위 예외 처리·파일 신원·전체 RSS는 제외 | [matrix](../../tla/FactDigestScratch.matrix), [의도적 오류](../../tla/FactDigestScratch.mutations), [실행·가정 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-formal-findings.md) |

주 담당자의 최종 재실행은 **matrix 6/6·도달성 6/6·1,927개 상태 통과, 의도적 오류 7/7 탐지**, 두 명령 모두 exit 0이다. 할당 횟수 변이는 실제 두 번째 버퍼를 생성하지 않고 카운터 범위를 깨는 검사임을 명칭과 기록에서 바로잡았다.

TLA+/TLC는 작은 상태 공간의 실행 순서를 검사하는 도구다. 입력/예산 0–5의 대표 구성 6개이며 모든 정수 크기의 Python 구현을 증명하지 않는다. 새 복잡한 산술 함수는 없고 `min`, 덧셈·뺄셈은 범위와 함께 모델에 포함했다. I/O가 반환하고 hash가 view를 보관하지 않으며 callback 잠금 내부의 bookkeeping이 charge 뒤 실패하지 않는다는 가정을 둔다. 의도적 오류는 모델 복사본의 음성 검사이며 실제 새 제품 결함으로 세지 않는다. 기존 WSL TLC setup은 READY/exit 0이고 도구 설치는 없었다. 모델 시간 예산은 10분, 각 검사 명령은 60초다.

재현 명령:

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactDigestScratch.matrix
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/FactDigestScratch.mutations
```

**7.1은 아직 in-progress다.** 실제 queue의 `factory()`는 `payload_reservation` 연결보다 먼저 실행하므로 최초 hash가 아직 합산 예산에 연결되지 않는다. 초기 읽기 예산 거절은 `RuntimeError` 분기에 들어가 수동 복구로 취급될 수 있다. append 후 거절 시에는 이미 기록한 행·ID·미확정 hash 상태를 분리해 검증해야 한다. 다음 RED는 이 예산 거절·복구 경계부터 진행한다. 작아진 버퍼와 부분 시험 통과로 이 남은 조건을 완료 처리하지 않는다.

CHECK: 변경은 읽기 helper와 기존 시험 파일에 한정했고 원본 내용·ID·저장 형식 및 권한 경계는 보존한다. 전용 `/security-review` 도구는 없으며 직접 diff/소유권 경로를 검토했다. 전체 health·새 설치본·서버 적용은 미실행이다. ACT: constructor의 최초 I/O가 owner callback보다 앞서는 순서를 다음 회귀에서 고정하며, 순수 helper 검사만으로 실제 owner 예산 연결을 완료했다고 보고하지 않는다.

## 7.1 진행 — 초기 hash 예산 거절의 재시도 분류

기준 HEAD `5fc69b5525d1ddb28fbacde0be46fdc354f88f21`에서 `FactPayloadBudgetExceeded`가 `RuntimeError`의 하위 형식이어서, 초기 hash의 일시적 예산 부족도 `initialization_manual_recovery=True`로 고정되는 것을 재현했다. callback을 연결한 실제 writer 시험 `test_initial_hash_budget_denial_recovers_without_changing_history`가 **1개·0.019초·exit 1**로 예상 문구 `temporary hash budget denial must remain retryable`에 실패했다.

초기 읽기의 기존 `OSError` 재시도 분기에 `FactPayloadBudgetExceeded`만 추가했다. reader가 확실히 닫힌 예산 거절은 같은 원본을 다시 읽을 수 있고, 파일 신원 변경·불확실한 close·잘못된 내용의 수동 복구 경로는 유지한다. 예외가 발생한 read는 post-read 신원 검사를 거치지 않으므로, 거절 중 파일 교체는 다음 시도 진입의 신원 대조에서 차단된다. 즉시 교체를 검출한다고 확대하지 않는다.

GREEN **1개·0.024초·exit 0**. 세 번 거절 중 원본·예약 잔량 0 유지, 이후 초기화 회복·같은 ID 중복 억제·새 ID 저장·전체 hash를 확인했다. 기존 시험 **63개 AST 불변**, 신규 1개다. 최종 관련 fact/queue/shutdown **220개·0 skip·102.204초·exit 0**, ruff exit 0·mypy 14개 소스 exit 0을 직접 확인했다. F01을 포함했고 앞선 219개 결과와 합산하지 않는다. 명령·19개 소스 hash·전체 로그는 [초기 예산 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-initial-budget-verification.json)에 둔다.

### 예산 거절·원본 변경·close 실패의 분류 검증

| 대상 | 검사한 속성과 판정 | 범위 |
|---|---|---|
| [InitialFactBudgetRetry](../../tla/InitialFactBudgetRetry.tla) | 닫힌 예산 거절은 재시도, 불확실한 파일은 수동 복구, 유효한 원본과 예산이 있는 시도가 실제 시작되면 초기화 완료. 주 담당자 matrix **11/11·도달성 9/9·189상태**, 오류 주입 **9/9 탐지**, 각각 exit 0 | 호출자 1개·추가 시도 0–3의 대표 11구성. [matrix](../../tla/InitialFactBudgetRetry.matrix)·[변이](../../tla/InitialFactBudgetRetry.mutations)·[상세 가정](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-initial-budget-formal-agent-findings.md) |

이는 TLA+/TLC가 작은 모델의 실행 순서를 검사한 결과다. 영구 예산 부족이 저절로 해결되거나 호출자가 반드시 재시도한다고 가정하지 않는다. 내부 단계의 실행 기회와 I/O 반환, 신원 비교·CSV 파서·hash의 정확성을 가정하며, 실제 bytes와 parser/hash 증명·모든 정수 크기·운영 I/O 시간은 제외한다. 원래 분류 오류는 실제 시험으로 `reproduced`; 다른 변이는 `model-only` 음성 검사이며, 진행 가정 제거 변이는 코드 결함이 아닌 모델 가정 검사다. 변이 문자열 매칭 오류 두 실행은 보존했고 수정 후 최종 주 담당자 검사에서 모두 탐지했다. 속성·실패 사례는 약화하지 않았다.

기존 `FactDigestScratch`는 source 행 번호 주석만 갱신했으며 모델 전이·속성과 대응 helper 함수는 동일하다. 첫 경계의 검사 근거를 보존하고 변경 없는 모델 검사를 다시 실행한 것처럼 보고하지 않는다. 이번 모델의 예외 분류 통과가 실제 queue 생성자 예산 연결이나 append 이후 상태까지 확인한 것은 아니다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/InitialFactBudgetRetry.matrix
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/InitialFactBudgetRetry.mutations
```

CHECK: 제품 수정은 초기 읽기 예외 분류 한 곳이다. 직접 diff·원본 보존·예외 우선순위를 검토했고, 전용 `/security-review` 도구는 제공되지 않았다. 전체 health·새 설치본·서버·운영 설정·백업·원격 쓰기는 수행하지 않았다. ACT: **실제 큐 생성 전에 예산 연결**, 접수 대기 자료와 예산을 공유할 때의 초기화 재시도/종료, append 이후 예산 거절의 행/ID·미확정 hash 검증을 다음 단위로 남긴다. **7.1 상태는 in-progress이며 전체 목표도 미완료**다.

## 7.1 진행 — 실제 큐의 최초 읽기 전 예산 연결

기준 HEAD `cd1120a6e30a84a24af104d0eb05e66f55ca12ab`에서 실제 운영 factory를 호출하고 최초 파일 읽기를 잠시 멈췄다. 2,024바이트를 읽는 동안 실제 owner의 예약은 0이었으며 새 시험은 `initial hash read must be charged to its real owner`로 실패했다. 최초 RED는 **1개·0.036초·exit 1**, 첫 읽기의 닫힌 PermissionError와 같은 owner의 재시도를 추가한 RED는 **1개·0.023초·exit 1**이다. 실제 장비·서버 장애를 재현한 것은 아니다.

운영 factory는 writer의 최초 이력 읽기를 연기하고, queue가 공유 예산 callback을 연결한 뒤 `ensure_initialized`에서 읽도록 수정했다. 연기된 상태에서는 append·spool 복구·정상 manifest를 허용하지 않는다. 첫 ensure에서 발생한 재시도 가능 오류도 기존 backoff로 연결했다. standalone 기본 생성 동작과 `load_existing_keys=False`는 유지한다. 기존 호환성/오프라인 helper 전체를 이 검증에 포함했다는 뜻은 아니다.

초기 GREEN 시도는 새 시험이 과거 초기화 오류가 있는데도 `close=True`를 기대해 실패했다(**1개·1.072초·exit 1**). 실제 snapshot 계약과 기존 재시도 시험을 확인한 뒤 **새 시험의 기대만** 정정했다. 오류 이력을 지우거나 기존 통과 기준을 완화하지 않았다. 최종 경계는 **1개·1.055초·exit 0**이다. 실제 예약과 반환, 같은 owner의 재시도, 기존 ID 중복 억제·새 ID 저장, 원본 prefix·전체 hash, worker 종료·미저장/예약 잔량 0을 확인한다. 초기 오류 1건은 보존돼 close/writes_drained는 false이며 public manifest는 `FactPersistencePending`이다.

최종 관련 fact/queue/shutdown/spot_api/CSV 시작의 5개 모듈은 **469개·0 skip·189.318초·exit 0**이다. ruff exit 0·mypy 14개 소스 exit 0, F01 포함을 확인했다. 기존 queue 시험 **91개 AST 불변**, 새 시험 1개다. 이전 모듈 실행 수와 합산하지 않는다. [실제 큐 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-owner-initial-budget-verification.json)에 RED 두 건·기대 정정·최종 GREEN/회귀·소스 19개 hash·전체 로그·명령을 보존한다.

### 최초 예약·접수·재시도·종료 순서의 위험 평가

| 대상·소스 대응 | 확인한 속성 | 주 담당자의 최종 재실행 |
|---|---|---|
| [QueueFactInitialization](../../tla/QueueFactInitialization.tla), spot_api factory·fact pending/ensure·queue callback/초기화/접수/종료 | 읽기 전 callback·예약, 합산 한도·정확한 반환, 거절 시 무할당, 접수 자료 소유권 보존, 초기화 전 처리 금지, 오류 이력의 clean 판정 차단, 조건부 stop 종료 | [matrix](../../tla/QueueFactInitialization.matrix) **6/6·도달성 8/8·1,814상태**, [의도적 오류](../../tla/QueueFactInitialization.mutations) **10/10 탐지**, 두 명령 exit 0 |

한 owner/worker·producer 하나·접수 최대 2건·추가 재시도 0–2회의 대표 6구성이다. 예산은 scratch보다 작음/같음/큼과 대기 자료 점유를 포함한다. 재시도 상한은 모델 탐색 경계이며 제품의 재시도 제한이 아니다. I/O·정리가 반환하고 활성 worker/잠금 보유 producer가 실행 기회를 얻는다는 가정을 둔다. 첫 ensure는 stop 뒤에도 실행될 수 있고, 재시도 직전 검사와 read 사이에도 stop이 올 수 있다. 모든 stop 뒤 I/O가 없다고 주장하지 않는다.

**영구 대기 자료 압력에서 반드시 READY가 되는 속성은 검증하지 않았다.** 모델은 첫 예약 전 접수와, 첫 읽기 오류 뒤 예약 반환부터 accepting=False 게시 사이의 추가 접수로 다음 예약이 막히는 순서를 모두 도달 확인했다. 이 경계의 실제 재현·복구 정책은 `unresolved`로 남긴다. stop 시 접수 자료·예약을 유지하고 scratch를 반환하는 조건과 정상 판정 거절만 확인했다. 원래 callback 누락은 실제 시험의 `reproduced`, 다른 의도적 오류는 `model-only`다.

초기 모델은 종료 후 새 거절을 clean 상태에 반영하지 않아 실패했다. 실제 snapshot의 거절 집계에 맞춰 모델을 수정했고 불변식은 유지했다. 실패 로그를 보존하며 제품 오류로 세지 않는다. 원본은 유효한 비어 있지 않은 현재 스키마로 가정한다. 누락/빈 파일 header 쓰기·parser/hash·파일 신원·실제 시간 제한·모든 정수 크기·RSS·다중 owner·append 이후 예산 처리의 증명은 제외한다. 상세 소스 읽기 범위·가정·hash·실패 분류는 [검토 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-owner-budget-formal-agent-findings.md)에 둔다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/QueueFactInitialization.matrix
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/QueueFactInitialization.mutations
```

기존 WSL 도구 준비는 READY/exit 0이고 새 설치는 없었다. 모델 준비·검사 예산 15분 안에 약 13분 2초를 사용했으며 각 명령 제한은 60초다. 주 담당자가 모델·실제 변경 경로·전체 최종 출력과 exit를 직접 대조했다. 기존 FactDigestScratch·InitialFactBudgetRetry는 소스 대응/범위 주석만 갱신했고 전이·속성은 이전 바이트와 같다. 이를 새 실행으로 세지 않고 이전 검사 근거를 재사용한다.

CHECK: 변경은 runtime 최초 읽기 순서와 해당 오류 재시도 연결이다. 직접 diff·원본/ID 보존·오류 이력·자원 반환·입력 경계를 검토했다. 전용 `/security-review` 도구는 제공되지 않았다. Count·공정 상태·sentinel·캐시/TTL·권한·저장 형식·수집 주기는 변경하지 않았다. ACT: **대기 자료가 공유 예산을 점유하는 초기화 경계**, **append 뒤 해시 예약 거절의 이미 저장한 행/ID·미확정 상태**를 다음 시험으로 남긴다. 7.1과 전체 목표는 미완료이며 전체 health·새 설치본·서버·백업·원격 쓰기는 수행하지 않았다.

## 7.1 진행 — 대기 자료가 점유한 예산에서 초기 hash 진행

기준 HEAD `0ff6f7f6d193cfaf5a932a3156e914b86637830c`에서 실제 16MiB 한도를 유지하고 큐에 직렬화한 자료를 접수했다. 최초 factory를 잠시 대기시켜 남은 공간이 양수이면서 4KiB 미만인 순서를 만들었다. 기존 코드는 요청 크기 전체를 요구해 읽기를 시작하지 못했고, 같은 큐의 자료는 초기화 전에 처리할 수 없었다. `pending payloads must not starve a hash that fits in remaining space`의 RED는 **1개·3.445초·exit 1**이다. 이는 무한 시간을 관찰한 결과가 아니라, 실제 상수/접수로 고정한 상태에서 초기화 기한을 넘긴 재현이다.

기존 공유 lock 안에서 **해시 읽기에만** `min(요청량, 양수 여유 공간)`을 예약하고 그 크기를 반환한다. helper는 반환된 크기로 버퍼와 read 범위를 정한다. 최대 4KiB·전체 16MiB·접수 건수 한도는 그대로다. CSV 출력·spool 복구는 요청 크기를 모두 확보해야 하며, 기존 None 반환 callback은 전체 요청 예약으로 취급한다. 여유 공간 0에서 양수 요청은 할당/읽기 전에 거절된다.

같은 경계의 GREEN은 **1개·2.899초·exit 0**이다. 추가 경계는 여유 공간 **0/1/4095/4096/4097바이트와 1바이트 예약 후 첫 읽기 PermissionError**의 6조건이다. 이 조건은 실제 owner의 예약을 점유하는 시험이고, 앞의 실제 직렬화 큐 포화 시험과 구분한다. 0일 때 읽기 0회·예약 반환 뒤 재시도, 1일 때 실제 작은 읽기·hash, 원본/기존 ID·원문 보존과 모든 반환, 다른 예약 사유의 크기 축소 금지를 확인했다. 두 시험 합계 **3.728초·exit 0**이다.

초기화가 진행됐다고 모든 접수의 저장 성공으로 처리하지 않았다. 포화 시험에서는 뒤이은 decode/CSV에 필요한 공간이 부족한 건을 원래 ID의 명시적 실패로 종결한다. 실제 저장 ID와 실패 ID의 합집합이 전체 접수·기존 ID와 일치하고, 중복 행이 없으며 기존 prefix·전체 SHA256도 일치한다. 완료 집계·미저장 큐/예약 잔량 0을 확인하되 실패 이력 때문에 close와 public manifest 정상 판정은 거절된다. 이 동작은 R02의 최소 처리 공간 부족 시 명시적 종결 계약에 따른다.

최종 소스의 관련 5개 모듈은 **471개·0 skip·191.916초·exit 0**, ruff exit 0·mypy 14개 소스 exit 0이다. F01 포함, 기존 queue 시험 **92개 AST 불변**, 새 시험 2개다. 이전 469개와 합산하지 않는다. [초기 압력 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-initial-pressure-verification.json)에 최초 실패·GREEN·경계·회귀·소스 hash와 실제 명령/전체 로그를 연결한다.

### 부분 예약과 초기화 진행의 모델 대조

| 대상 | 속성과 범위 | 주 담당자 최종 검사 |
|---|---|---|
| [FactDigestScratch](../../tla/FactDigestScratch.tla) | 읽기 1개·경쟁 charge/release 1개·기존 점유, 공간/입력 0–5의 대표 10구성. 실제 허용 크기로 할당/읽기, 짧은 읽기/오류/빈 입력, view/버퍼 해제 후 반환 | [matrix](../../tla/FactDigestScratch.matrix) **10/10·도달성 10/10·5,936상태**, [변이](../../tla/FactDigestScratch.mutations) **13/13 탐지**, exit 0 |
| [QueueFactInitialization](../../tla/QueueFactInitialization.tla) | owner/worker·producer 각 1개, 접수 최대 2건, 재시도 0–2, 고정 외부 점유. 양수 공간에서 조건부 초기화 진행, 실제 grant·소유권/실패 이력·stop 종료 | [matrix](../../tla/QueueFactInitialization.matrix) **8/8·도달성 11/11·2,588상태**, [변이](../../tla/QueueFactInitialization.mutations) **13/13 탐지**, exit 0 |

원래 고정 요청을 되돌린 의도적 오류는 helper의 GrantPolicy와 queue의 PositiveSpaceProgress에서 탐지했다. 두 모델의 별도 전체 반례(exit 1)는 예상 실패로 보존했다. 해당 순서는 위 실제 16MiB 시험에서도 확인돼 `reproduced`로 분류한다. 다른 의도적 오류는 제품에서 발견한 추가 결함이 아닌 `model-only` 검사다. helper의 첫 종료 변이는 deadlock으로 탐지됐으며, 정체 단계를 stutter로 바꾼 최종 변이에서는 실제 temporal violation도 확인했다. 정상 모델의 속성을 약화한 변경이 아니다.

**진행 보장의 조건:** queue 모델에서 외부 고정 점유가 한도보다 작고, 설정한 최초 1회 읽기 오류 뒤 재시도가 허용되며, I/O가 반환하고 활성 내부 작업이 실행 기회를 얻으면 초기화 또는 요청된 stop의 종결에 도달한다. stop이 온 경우 실패 상태와 접수 자료를 유지한 종료도 포함한다. 외부 점유가 한도와 같은 0공간은 무할당·거절·종료만 검사한다. 실제 다른 owner가 언제 공간을 반환할지, 무한 장애에서도 READY가 되는지 증명하지 않는다.

helper의 경쟁자는 한 번의 예산 charge/release 추상화이며 실제 직렬화 peak→보관 payload 수명 전체는 queue 모델에서 따로 다룬다. 두 모델 모두 작은 상태 공간의 검사로, 모든 정수 크기·Python RSS·parser/파일 신원·SHA256·OS 시간 보장을 증명하지 않는다. lock 내부 bookkeeping은 charge 뒤 실패하지 않는다고 가정한다. queue의 초기화 뒤 저장은 성공하는 추상화여서 실제 포화 시험의 이후 CSV/decode 결과 전체를 대신하지 않는다. 작은 버퍼의 대용량 처리 성능도 이번 PASS 범위가 아니며 7.3/7.4의 작업 공간·지연 계측에 남는다.

두 대상 모두 기존 WSL TLC를 재사용하고 준비 확인 READY/exit 0을 확인했다. 대상별 모델 예산 15분·각 명령 60초를 적용했다. 구체적인 소스 읽기 범위·해시·재현·제외 조건은 [queue 검토](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-initial-pressure-formal-agent-findings.md)와 [helper 검토](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-adaptive-digest-formal-agent-findings.md)에 둔다. 주 담당자가 두 모델·matrix·변이 전체와 최종 네 명령의 출력/exit를 직접 대조했다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactDigestScratch.matrix
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/FactDigestScratch.mutations
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/QueueFactInitialization.matrix
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/QueueFactInitialization.mutations
```

InitialFactBudgetRetry는 변경 없는 예외 분류 모델이다. 새 grant는 양수 공간을 활용하지만 0공간/다른 callback 거절은 여전히 재시도 분기에 들어간다. 소스/범위 주석만 갱신하고 전이·속성 동일성을 확인했으며 이전 검사 근거를 재사용한다. 이 절 이전의 수치·미완료 기록은 당시 소스의 이력이다.

CHECK: 실제 전체 변경 diff와 callback 소비부·원본 보존·배정/반환 경로를 검토했다. 별도 `/security-review` 도구는 제공되지 않았다. 수집 주기·저장 형식·권한·Count·공정 상태·sentinel·캐시/TTL은 변경하지 않았다. ACT: **append 뒤 여유 공간 0 또는 callback 거절에서 이미 저장한 행·ID/미확정 hash의 처리**를 다음 RED로 검증한다. 7.1은 in-progress이며 전체 health·새 설치본·서버·백업·원격 쓰기는 실행하지 않았다.

## 7.1 진행 — 저장된 행과 해시 예약 거절의 분리

기준 HEAD `fa6f2d214cfeb98ab8a06b96d04571eb7fed0e44`에서 실제 CSV append를 끝낸 뒤 해시 예약만 거절했다. 기존 `_extend_manifest_digest`는 OSError만 처리해 `FactPayloadBudgetExceeded`가 호출자까지 전달됐고, 이미 저장한 행의 ID 등록과 pending 정리가 실행되지 않았다. `test_post_append_hash_budget_denial_keeps_confirmed_row`는 예상한 예외로 **1개·0.027초·exit 1**이었다. 이는 실제 파일을 쓴 callback 거절 재현이며 현장 서버에서 이 장애를 관찰했다는 뜻은 아니다.

제품 수정은 [append 후 해시 오류 처리](../../backend/FacilityData/spot_observation_fact.py#L1231)의 예외 종류 한 곳이다. 이미 쓰기·닫기·파일 신원/길이 확인이 끝난 행은 ID 등록을 마치고, 해시 상태는 unavailable로 유지한다. 압력이 풀려도 같은 writer의 해시를 자동 정상으로 바꾸지 않는다. 저장 전 작업 공간 거절이나 불확실한 close를 성공으로 처리하는 변경이 아니다.

동일 시험은 **1개·0.024초·exit 0**이다. 실제 원본 prefix·ID 1/2/3의 단일 행, 동일 ID 재호출의 파일 불변, 다음 행 저장, spool 잔량 0, 현재 manifest 거절을 확인한다. 새 writer가 전체 원문을 읽어 검산하면 hash가 실제 파일과 일치하며 재호출도 파일을 바꾸지 않는다. 새 검증 성공으로 이전 실행의 미확정 결과를 다시 쓰지 않는다.

`test_post_append_hash_denial_at_full_shared_budget`는 실제 owner의 CSV 작업 공간 예약 뒤 남은 공유 예산을 별도 시험 예약으로 채워 **16MiB 여유 0**을 만든다. 이는 다른 producer의 인코딩 동작 전체를 재현한 것이 아니라 그 점유 상태를 실제 예약 API로 고정한 경계다. 그 상태에서 hash readinto 0회·접수 3/완료 3·파일 ID 1/2/3만 존재·중복 접수 2의 재쓰기 0·예산/processing/spool 잔량 0을 확인했다. worker는 끝나지만 manifest 확인 실패 이력과 `writer_state_unavailable` 때문에 `writes_drained`·close는 false이고 public manifest도 거절된다. 저장 성공과 최종 검산 성공을 구분한다. 두 경계 시험 합계 **0.071초·exit 0**이다.

최종 관련 5개 모듈은 **473개·0 skip·194.382초·exit 0**, ruff exit 0·mypy 14개 소스 exit 0이다. 기존 fact 시험 **64개**, queue 시험 **94개**의 AST는 그대로이며 각 파일에 새 시험 1개씩 추가했다. F01도 포함됐다. 이전 471개와 합산하지 않는다. [저장 후 해시 거절 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-postappend-budget-verification.json)에 RED/GREEN·전체 로그·명령·소스와 모델의 최종 식별자를 연결한다.

### 저장 완료와 검증 미완료 사이의 위험 평가

단일 writer라도 append → hash 예약 → ID 등록 → pending 해제 → 같은/새 ID 요청 → 최종 manifest 순서가 분리돼 있다. 이 순서에서 예외가 어느 단계에 전달되는지에 따라 이미 저장한 ID가 사라지거나 잘못된 정상 판정을 할 위험이 있다. 실제 두 시험의 순서 외에 저장 전 거절·저장 후 거절·해시 읽기 오류·동일 ID 재시도·다음 ID·종료 조합을 작은 FactAppendDigest 모델로 대조한다. 주 담당자가 최종 모델·행렬·변이·원래 예외의 6상태 반례와 실제 소스를 대조하고 두 명령을 다시 실행했다.

| 모델과 소스 대응 | 속성·범위 | 주 담당자 최종 검사 |
|---|---|---|
| [FactAppendDigest](../../tla/FactAppendDigest.tla): fact write/finish/digest·queue refresh/완료/close | 확인된 행의 ID 등록·중복 억제, 저장 전 거절 시 파일 불변, 미확정 hash의 정상 게시 금지, 반환/종료 시 자원 정리 | [matrix](../../tla/FactAppendDigest.matrix) **7/7·도달성 8/8·1,084상태**, [변이](../../tla/FactAppendDigest.mutations) **10/10 탐지**, 두 명령 exit 0 |

호출 수 0/1/3/5·ID 순서 1,1,2,1,1·정규화한 여유 공간 0/1/2의 작은 검사다. 이 공간 수는 실제 16MiB를 모든 바이트 크기로 검사했다는 뜻이 아니다. 단일 writer의 파일 쓰기·닫기·신원/길이는 이미 확인됐다고 가정하고, 작업과 정리가 반환하며 실행 가능한 worker가 실행 기회를 얻는다는 조건을 둔다. stop은 임의 시점에 올 수 있지만 실제 종료 시간 제한과 앱 전체 종료를 증명하지 않는다. no-op은 일반 잘못된 입력이 아니라, 직렬화·접수가 성공한 startup_pending의 빈 key 반환 경로에 한정한다.

원래 예외를 복원한 변이는 `ConfirmedRegistered`에서 실패했다(expected exit 1). 실제 RED와 대응해 `reproduced`로 분류하되, **기존 pending append 검증이 있으므로 원래 코드에서 반드시 중복 행이 생긴다고 주장하지 않는다.** 다른 의도적 오류는 `model-only` 대조다. 불확실한 append·spool·파일 교체·재시작·복구 확인 읽기·전체 큐와 바이트/RSS 계산은 모델 범위 밖이다. 이후 모든 접수가 반드시 저장된다고 주장하지 않으며, 실제 큐가 중단되거나 수동 복구가 필요한 다른 경계도 포함하지 않는다.

첫 모델은 최종 closed 상태의 stutter를 빠뜨려 deadlock을 보고했다. 모델 인코딩 오류를 고치고 원래 불변식을 유지했다. 변이 실행 중 두 번의 텍스트 매칭 오류도 로그에 보존했다. 최종 호출/stop 정체 변이는 deadlock만이 아니라 실제 시간 속성 위반으로 탐지한다. 기존 도구 READY/exit 0을 확인했고 설치는 없었다. 모델 준비·검사는 15분 내 종료됐으나 보고 정리까지 15분 24초로 예정 시간을 24초 넘겼다. 주 담당자 재검사는 별도로 각 명령 60초 제한에서 완료했다. 세부 소스 읽기·해시·가정·실패 이력은 [검토 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-postappend-formal-agent-findings.md)에 보존한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactAppendDigest.matrix
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/FactAppendDigest.mutations
```

기존 hash scratch·초기화 모델의 대상 helper와 초기 이력 읽기/큐 코드에는 이번 변경이 없다. 그 모델의 과거 결과는 그대로 보존하고 새 검사로 세지 않는다. 이번 새 모델도 Python 구현 전체의 증명이나 7.1 전체 완료 근거가 아니다.

CHECK: 제품 diff는 예외 분류 한 곳이고 실제 파일의 prefix·ID·SHA256·예약 반환을 검토했다. 별도 `/security-review` 명령은 현재 도구 목록에 없었으며 직접 데이터 보존·오류 경로를 검토했다. Count·공정 상태·sentinel·캐시/TTL·권한·저장 형식·수집 주기는 변경하지 않았다. ACT: [verify_recovery_file_identity](../../backend/FacilityData/spot_observation_fact.py#L523)에서 호출하는 prefix/행 확인 읽기의 별도 예약·수명·반복 회복을 다음 경계로 남긴다. append 중 CSV 작업 공간과 주기적 접근 확인 경로를 구분해야 한다. 아직 그 경계의 실제 재현 전이므로 확정 결함으로 세지 않는다. **7.1과 전체 목표는 미완료**이며 전체 health·새 설치본·서버·백업·원격 쓰기는 실행하지 않았다.


## 7.1 진행 — idle 복구 읽기의 예약과 재시도

기준 HEAD `c1494f7a1221ce71cd84f35d03aa32818185d943`에서, 닫기 오류가 난 append를 idle owner가 확인하는 경로는 CSV 작업 공간 밖에서 prefix/행을 최대 8KiB씩 읽었다. 실제 16MiB 예산을 모두 점유한 시험에서 예약 없이 8,192/8,192/2,241/875바이트 읽기가 관찰됐다. `test_idle_recovery_reserves_read_budget_and_retries_denial`의 RED는 **1개·0.353초·exit 1**, 예상한 “recovery probe read bytes without scratch reservation” 실패다. 실제 공유 예약 API와 임시 파일을 사용한 재현이며 운영 서버 장애를 관찰했다는 뜻은 아니다.

[읽기 예약](../../backend/FacilityData/spot_observation_fact.py#L477)을 파일 열기 전에 확보하고, 실제 배정량 이내에서 최대 4KiB씩 읽는다. [block 정리](../../backend/FacilityData/spot_observation_fact.py#L531)는 오류 traceback이 남아도 예약 반환 전에 실행된다. [주기적 probe](../../backend/FacilityData/spot_observation_queue.py#L657)는 예산 부족을 파일 변조의 RuntimeError와 구분해 재시도한다. 원본 신원·prefix/tail·불완전 extent·확실하지 않은 close의 기존 차단을 유지했다.

동일 시험의 GREEN은 **1개·0.441초·exit 0**이다. 0공간에서 읽기 0회, 101→102→104의 backoff, 공간 반환 뒤 새 입력 없는 복구, spool 원문/기존 prefix 보존, 중복 append 0, 다음 ID 저장, 예약 잔량 0과 종료를 확인했다. 복구 후에도 과거 쓰기 실패 때문에 close/writes_drained는 false다. 정상 복구를 과거 실행의 무오류로 바꾸지 않는다.

추가 경계 시험은 **1/4095/4096바이트 배정과 1바이트 읽기 중 PermissionError**다. 실제 prefix/행 검산·예약 반환·재시도와 원문/hash 보존을 확인했으며 두 새 시험 합계 **0.619초·exit 0**이다. 이 추가 시험은 예산 callback의 작은 배정을 확인하는 경계이며 앞의 실제 owner 전체 예산 시험과 구분한다. 첫 시도는 시험 입력에 `spot_last_poll_completed_at`을 빠뜨려 원본 파일이 생성되지 않은 **시험 구성 오류 4건(exit 1)**이었다. 제품 코드 변경 없이 fixture를 보완했고, 실패 로그도 보존했다.

최종 관련 5개 모듈은 **475개·0 skip·199.471초·exit 0**, ruff exit 0·mypy 14개 소스 exit 0이다. F01을 포함했고 기존 fact 시험 65개·queue 시험 95개의 AST는 변경하지 않았다. 새 시험 전 474개 실행과 이전 473개 결과를 합산하지 않는다. [최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-recovery-scratch-verification.json)에 실제 명령·전체 로그·exit·소스 식별자와 시험 구성 오류를 연결한다.

### 복구 확인의 위험 평가와 제한된 모델 검사

단일 복구 owner의 예약/읽기/해시/닫기/반환/재시도와 다른 owner의 예산 반환, 종료 요청 순서가 대상이다. 실제 테스트에서 고정한 순서 외의 작은 순서를 탐색하는 데 형식 검증의 가치가 있다. 항상 지켜야 할 조건과, 조건이 충족되면 결국 복구 확인이 끝나는 조건을 나눴다.

| 대상·실제 소스 | 확인한 내용 | 주 담당자의 최종 재실행 |
|---|---|---|
| [FactRecoveryScratch](../../tla/FactRecoveryScratch.tla), fact 477–552·queue 예약/probe/idle recovery | 읽기량≤예약량·합산 한도, 실제 부분 배정, 입력 순서, block 해제 후 반환, 0공간의 재시도 가능성, 원문 불변, 불확실 파일의 자동 정상 전환 차단, 조건부 종결·stop 응답 | [matrix](../../tla/FactRecoveryScratch.matrix) **14/14·도달성 12/12·3,011상태**, [의도적 오류](../../tla/FactRecoveryScratch.mutations) **13/13 탐지**, 두 명령 exit 0 |

TLC는 명시한 작은 크기에서 모델이 허용하는 순서를 탐색했고 위 조건 위반을 발견하지 않았다. 3,011은 실제 서버 실행 수가 아닌 모델의 상태 수다. 의도적인 잘못된 변경 13개를 사본에 넣어 모두 탐지했으므로 검사기가 실패를 감지할 수 있음도 확인했다. 원래 무예약 읽기를 복원한 변경은 `BudgetCovered`에서 실패하며 실제 RED와 같은 결함 범주로 **reproduced**다. 다른 오류 주입은 제품의 추가 결함 발견을 뜻하지 않는 **model-only 검사**다.

범위는 복구 owner 1개·예산 반환 경쟁자 1개·0–5바이트로 축소한 입력/공간의 14구성·한 번의 선택적 오류다. 닫히지 않은 handle는 해제된 것으로 가정하지 않는다. 실제 close OSError는 writer의 수동 복구 플래그를 먼저 세우고, 바깥 probe는 다음 호출에서 RuntimeError를 받아 queue의 수동 복구 상태를 게시하는 두 단계를 반영했다. stop은 이미 진행 중인 읽기를 취소하는 보장이 아니다.

진행 보장은 I/O/해시가 반환하고 계속 실행 가능한 owner·timer가 기회를 얻으며, 경쟁자가 공간을 반환해 양수 공간이 생기는 조건에 따른다. 무한 I/O 장애·영구 0공간·OS/파일시스템 보장·모든 정수 크기·SHA256 정확성·Python RSS·임의 MemoryError·전체 큐/spool 성공을 증명하지 않는다. **CSV 바깥 예약을 Base로만 추상화하므로 실제 CSV 작업 공간과의 이중 계산·불필요한 거절은 범위 밖**이다. 종료 시 독립적인 전체 파일 요약/보존 세대 prefix 검산의 비용도 이 모델의 runtime 복구 scratch와 구분하며 7.3 계측 대상에 남긴다.

모델의 첫 오류 탐지 실행은 부분 공간 거절 변이를 놓쳤다(12/13, exit 1). denial 분기에서 실제 남은 용량 대신 0을 기록해 위반 조건을 숨기던 모델 오류를 수정했다. 속성을 약화하지 않고 실제 남은 용량을 보존한 뒤 전체 matrix와 오류 탐지를 다시 실행했다. 이는 제품 결함과 구분한다. 기존 WSL 도구의 READY/exit 0을 확인했으며 설치는 하지 않았다. 모델 작성·검사는 15분 예산 중 12분 2초, 주 담당자의 최종 재검사는 별도로 명령별 60초 제한을 적용했다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactRecoveryScratch.matrix
# SUMMARY 14 of 14 runs passed, 12 of 12 reach checks passed, 3011 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/FactRecoveryScratch.mutations
# SUMMARY 13 of 13 mutations detected
```

CHECK: 제품/시험 diff·호출부·원본/ID 보존·오류 분류·예약 반환을 직접 검토했다. Count·공정 상태·sentinel·캐시/TTL·권한·저장 형식·수집 주기는 변경하지 않았다. 별도 security-review 도구 대신 데이터 보존과 오류/공개 경로를 직접 확인했다. ACT: **append 재시도에서 기존 CSV 공간과 추가 scratch가 겹치는 경계**를 다음 검증으로 남긴다. 정적 검토 사항이며 아직 실제 실패로 확정하지 않았다. 7.1은 in-progress다. 전체 health·새 설치본·서버·백업·원격 쓰기는 실행하지 않았다.

## 7.1 완료 — CSV 작업 공간의 중복 예약 제거

기준 HEAD `d6b10268a1df8c8ef273095e356c62973223e9fa`에서 CSV 작업 공간에는 이미 8KiB I/O 여유가 포함돼 있었다. 그러나 저장 후 해시와 pending append 확인은 별도 읽기 예약을 요청했다. 실제 owner가 CSV 공간을 확보한 뒤 나머지 공유 예산을 채우면 저장한 행은 존재하지만 해시 확인이 거절돼 정상 마감을 막았다. `test_post_append_hash_reuses_csv_workspace_at_full_budget`의 RED는 **1개·0.052초·exit 1**이며, 예상한 `pre-reserved CSV read workspace should prevent avoidable hash denial` 실패다. 실제 파일과 예약 API로 재현했으므로 **reproduced**이며, 운영 서버에서 이 장애를 관찰했다는 뜻은 아니다.

[append 재시도](../../backend/FacilityData/spot_observation_fact.py#L434)와 [저장 후 해시](../../backend/FacilityData/spot_observation_fact.py#L556)는 기존 CSV 예약의 I/O 공간을 최대 4KiB만 빌려 쓴다. 앞선 encoder·append handle의 버퍼가 먼저 해제되고, 읽기 블록/뷰를 정리한 뒤 CSV 예약이 반환되는 호출 순서를 확인했다. [해시 helper](../../backend/FacilityData/spot_observation_fact.py#L1211)는 호출자가 빌려 준 공간을 다시 청구하거나 반환하지 않는다. 최초 파일 읽기·idle probe는 바깥 CSV 예약이 없어 기존 독립 예약을 유지한다. 공유 예산 16MiB·저장 형식·수집 주기는 그대로다.

동일 시험의 GREEN은 **1개·0.035초·exit 0**이다. 실제 공유 예산 16MiB가 가득 찬 시점에도 readinto≤4KiB·ID 1/2/3 각각 한 행·중복 재쓰기 0·접수/완료 3·예산/processing/spool 잔량 0·실제 SHA256과 public manifest 일치·정상 close를 확인했다. 새 pending 복구 시험은 실제 close 오류로 spool을 만든 뒤 CSV 예약 시점에 나머지 예산을 채운다. 기존 7개 ID와 원문을 바꾸지 않고 복구 읽기·후속 해시·spool 제거가 끝나며 과거 실패 횟수 1은 보존된다. 이 추가 시험의 예산은 callback으로 경계를 고정했으며 앞의 실제 owner 시험과 구분한다. 부분 배정·idle 재시도까지 포함한 경계 **4개·0.720초·exit 0**이다.

이전 ‘저장 후 hash 예약 거절’ 시험은 이제 정상 호출에서 불필요한 거절을 기대하면 안 된다. 실제 파일 읽기에 PermissionError를 주입하는 `test_post_append_hash_read_error_keeps_confirmed_row`로 바꾸어, 확인된 행/ID는 유지하지만 manifest는 unavailable이라는 계약을 계속 검사했다. 단순히 실패 검사를 없애지 않았으며 이전 시험·FAIL 로그는 원래 커밋과 증거에 남겼다. 전체 읽기량 검사는 독립 hash 예약뿐 아니라 바깥 CSV 예약도 함께 집계하도록 변경했다.

최종 관련 5개 모듈은 **476개·0 skip·200.930초·exit 0**, Ruff exit 0·Mypy 14개 소스 exit 0이다. F01도 포함됐다. 기존 475개 결과와 합산하지 않는다. [최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-csv-read-workspace-verification-r2.json)에 RED/GREEN·경계·실제 명령·전체 로그·소스 hash·변경된 시험 목록·Task Master 상태를 연결한다. 로그의 의도적인 500/502와 종료 실패 메시지는 예외 경로 시험의 출력이며 unittest 실패는 0건이다. 기존 Starlette deprecation warning은 별도로 남아 있다.

### 새 AGENTS 위험 평가 적용

추가된 `Risk-Based Formal Verification`에 따라 자원 소유권·동시 점유·저장/ID/완료 순서를 고위험으로 평가했다. 런타임 시험이 고정한 순서 외에 예약 확보 뒤 다른 owner가 남은 공간을 쓰는 순서, read 오류, 같은/새 ID, stop을 작은 모델에서 탐색하는 가치가 있다. 기존 설치 도구의 READY/exit 0을 확인했으며 새 도구 설치는 하지 않았다. 대상별 모델 준비·검사 예산은 15분, 명령별 제한은 60초다. 주 담당자가 최종 모델·행렬·의도적 오류·반례를 소스와 대조하고 아래 검사를 직접 재실행했다.

TLC 결과는 **명시한 작은 크기의 모델에서 허용된 순서를 탐색한 결과**다. 상태 수는 실제 서버 실행 횟수가 아니며 Python 전체 구현의 증명이 아니다. 의도적 오류를 사본에 넣어 탐지하는 검사는 해당 속성이 실제로 실패할 수 있음을 확인한다.

| 모델·소스 대응 | 항상 지켜야 할 조건과 진행 조건 | 최종 결과 |
|---|---|---|
| [FactDigestScratch](../../tla/FactDigestScratch.tla): hash helper·공유 예약 | 독립/차용 모드의 실제 배정, 읽기≤버퍼≤소유 공간, 기존 예약 중복 청구/오반환 0, 오류·부분 읽기의 정리와 반환 | [matrix](../../tla/FactDigestScratch.matrix) **15/15·도달성 14/14·7,816상태**, [변이](../../tla/FactDigestScratch.mutations) **20/20 탐지**, 각각 exit 0 |
| [FactAppendDigest](../../tla/FactAppendDigest.tla): CSV 예약→버퍼 해제→hash→ID 등록→queue 마감 | 차용 중 CSV 예약 유지·이전 버퍼와 배타적 사용, 용량만으로 hash 무효화 금지, 실제 읽기 오류의 정직한 판정, ID 단일 저장·조건부 종료 | [matrix](../../tla/FactAppendDigest.matrix) **8/8·도달성 10/10·3,307상태**, [변이](../../tla/FactAppendDigest.mutations) **15/15 탐지**, 각각 exit 0 |

독립 예약을 복원한 helper의 4상태 반례는 `GrantPolicy`, append의 7상태 반례는 `NoCapacityOnlyDigestFailure`를 위반했다. 실제 RED와 같은 중복 예약 결함이므로 **reproduced**로 연결한다. 버퍼 해제 누락·다른 owner의 예약 반환 같은 나머지 의도적 오류는 **model-only 검사**이며 추가 제품 결함으로 세지 않는다. 기존 `PostDenied` 도달성은 제품이 더 이상 이 추가 예약을 요청하지 않으므로 `BorrowedAtFull`로 바꾸고, 옛 동작은 오류 탐지 사례에 남겼다. `ResourceSafety`는 차용 공간을 별도 사용량으로 더하지 않는 대신 살아 있는 CSV 소유권·버퍼 배타성·추가 charge 0을 함께 검사한다.

helper 범위는 reader/경쟁자 각 1개·축소 크기 0–5·독립 10/차용 5구성이다. 양수 credit은 이미 바깥에서 예약됐고 반환 전까지 독점 사용한다는 호출자 계약을 가정한다. append 모델은 호출 수 0/1/3/5, CSV 작업 공간 단위로 정규화한 용량 0–3, 같은/새 ID와 no-op을 검사한다. 단일 writer·확인된 append/close/파일 신원을 전제로 하며 불확실 append·spool 전체·파일 교체·재시작은 범위 밖이다. 이 중 실제 pending 복구는 위 Python 시험과 기존 회귀로 대조했다. I/O/해시가 반환하고 실행 가능한 작업이 실행 기회를 얻는다는 진행 가정이 있으며 무한 I/O 장애·종료 시간 제한·모든 정수 크기·Python 객체/RSS를 증명하지 않는다.

append 모델의 첫 실행은 IF/record 괄호 해석 오류로 실패했다. 모델 인코딩을 고쳤고 최초 실패 로그도 보존했다. 별도 idle 복구 모델과 해당 제품 경로는 변경하지 않아 이전 [FactRecoveryScratch 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.1-recovery-scratch-verification.json)을 재사용하며 새 실행으로 세지 않는다. 각 모델의 가정·최신 소스 대응은 모델 머리말을 기준으로 한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactDigestScratch.matrix
# SUMMARY 15 of 15 runs passed, 14 of 14 reach checks passed, 7816 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/FactDigestScratch.mutations
# SUMMARY 20 of 20 mutations detected
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactAppendDigest.matrix
# SUMMARY 8 of 8 runs passed, 10 of 10 reach checks passed, 3307 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/FactAppendDigest.mutations
# SUMMARY 15 of 15 mutations detected
```

CHECK: 최종 제품/시험 diff·호출부·실제 원문/ID/hash·자원 수명을 직접 검토했다. 권한·Count·공정 상태·sentinel·캐시/TTL은 영향이 없고, 별도 security-review 도구 대신 영속성/오류/공개 경로를 직접 검토했다. 7.1의 초기화·증분 hash·idle/append 복구 읽기 예약 조건을 완료했다. 초기 CSV 파싱·Python 객체/이력 인덱스·마감 전체 파일 요약 비용은 계획의 7.3 별도 계측 대상이다. ACT: 미완료 목록에서 7.1을 내리고 7.2의 metadata 직렬화 전 예약과 반환 payload 수명을 다음 RED 대상으로 대조한다. 전체 health·설치본·서버·백업·원격 쓰기는 이번 단위에서 실행하지 않았다.

## 7.2 진행 — 최초 metadata JSON 생성 전에 작업 공간 예약

기준 HEAD `1665a9b3e6b44b09c8006cab9ead3b2906571303`에서 최초 CSV metadata는 큰 JSON 문자열을 생성한 뒤 공간을 예약했다. `test_initial_sidecar_reserves_before_json_render`는 실제 공유 예산 64MiB를 모두 점유한 상태에서도 aggregate JSON render가 한 번 호출됨을 확인했다. RED **1개·0.098초·exit 1**의 실패 문구는 `metadata JSON rendered before workspace was reserved`다. 실제 임시 파일과 예약 API의 재현이며 운영 서버 장애를 관찰했다는 뜻은 아니다.

[prepare_json_payload](../../backend/FacilityData/persistence_payload.py#L94)에 들여쓰기 크기 사전 계산을 추가하고, [최초 metadata](../../backend/FacilityData/repository.py#L2505)는 이 결과로 기존 CSV 작업 공간을 확보한 뒤 aggregate JSON을 생성한다. 공유 한도 64MiB와 기존 text/write/readback/I/O 여유 산식은 유지했다. 원본 immutable 문자열을 복제하지 않고 컨테이너만 분리한다. 기존 호출의 `allow_nan=False`는 유지하며 이 경로만 이전 `json.dumps`의 NaN 허용 동작을 명시적으로 보존한다. 저장 형식·수집 주기·실패 이력·복구 소유권은 변경하지 않았다.

동일 시험 GREEN **1개·0.261초·exit 0**에서 예산 거절 시 aggregate render 0회, 원본 CSV 불변·실패/수동 복구 기록 보존을 확인했다. 공간이 생긴 다음 다른 파일의 정상 생성·예약 반환도 확인해 no-op이 통과하지 못하게 했다. 기존 초기 metadata 예산 부족 시험은 render 후 예산을 채우던 주입 시점이 새 동작에 맞지 않아, metadata 존재 확인 시점에 실제 남은 공유 예산을 점유하도록 바꿨다. 원래 admission·설정 세대·종료 차단·원문 보존 검사는 유지하고 `Budget denial must precede JSON rendering`을 추가했다. 이전 시험과 실패 로그는 보존한다.

관련 8개 모듈 회귀는 **696개·0 skip·565.534초·exit 0**, F01 포함이다. 이후 Lean 대조 시험 한 개만 추가했고, 추가/영향 시험 **4개·3.081초·exit 0**을 실행했다. 새 시험을 제외한 파일 바이트가 696개 실행 때의 hash와 정확히 같고 나머지 제품·시험 소스도 불변임을 검산했다. 두 실행을 합쳐 700개 독립 시험 또는 최종 파일로 한 번에 실행한 전체 QA라고 부르지 않는다. 최종 Ruff exit 0·Mypy 14개 소스 exit 0이다. 로그의 의도적 실패 주입 메시지는 unittest 실패가 아니며 기존 Starlette deprecation warning은 남아 있다.

[최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-initial-metadata-verification.json)에 실제 명령·전체 로그·exit·소스 hash·보호 파일/자료·Task Master 상태를 연결했다. 초기 RED/GREEN 기록은 repository와 시험 파일을 포함하지만 helper hash는 포함하지 않는다. 이후 경계·회귀·최종 대조 기록에는 helper도 포함한다. 이 차이를 숨기거나 초기 실행이 최종 소스를 검사했다고 표현하지 않는다.

### 위험 평가와 형식 검증

추가된 `Risk-Based Formal Verification`에 따라 예약 순서·동시 입장·writer/recovery로 넘기는 소유권은 고위험 상태 전이, 들여쓰기 크기는 별도 산술 대상으로 정했다. 기존 PDCA의 실제 RED/GREEN과 함께 `formal-verify` 스킬을 적용했다. 기존 설치 도구의 READY/exit 0을 확인했으며 새 설치는 없었다. 모델별 준비·검사·기록은 15분 이내(TLA 13분 4초, Lean 13분 8초), 주 담당자 재검사는 명령별 60초 한도였다. 각 모델은 별도 파일에서 작성했고 최종 소스 대조·재실행·통합은 주 담당자가 수행했다.

| 대상 | 확인한 내용과 증거의 의미 | 주 담당자 결과 |
|---|---|---|
| [MetadataRenderReservation](../../tla/MetadataRenderReservation.tla) | 최초 aggregate JSON은 예약 후 생성되고, 거절 시 생성하지 않으며, 정리/인계가 기존·다른 owner의 비용을 잃지 않는지 작은 상태의 모든 허용 순서를 탐색 | [matrix](../../tla/MetadataRenderReservation.matrix) **10/10·도달성 10/10·104상태**, [의도적 오류](../../tla/MetadataRenderReservation.mutations) **9/9 탐지**, 각각 exit 0 |
| [MetadataJsonPadding](../../lean/Model/MetadataJsonPadding.lean) | 각 자식/닫는 줄의 공백과 기존 구분 공백의 차이가 계산식과 같음을 가정된 JSON layout에서 모든 비음수 정수에 증명 | 전체 Lean 프로젝트 **45개 선언·미완성 증명(sorry) 0·추가 공리 0**, 7개 정리·392개 유한 입력·[의도적 오류](../../lean/Model/MetadataJsonPadding.mutations) **9/9 탐지**, 각각 exit 0 |

104는 실제 실행 횟수가 아니라 모델 상태 수다. 의도적으로 오류를 사본에 넣은 검사는 검증기가 해당 오류를 탐지할 수 있는지 확인한다. TLA의 옛 render-first 순서를 복원한 2상태 반례는 실제 64MiB RED와 연결해 **reproduced**다. 나머지 변이는 **model-only 검사**로, 현재 제품에서 추가 결함을 발견했다는 의미가 아니다. 모든 반례의 소스 대응은 [TLA 검토 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-initial-metadata-tla-agent-findings.md)에 있다.

TLA는 synchronous 초기 호출 1개·예산을 공유하는 경쟁자 1개, 정규화 용량 0–5와 정상/사전 계산 오류/render 오류/신원 오류/복구 보관을 다룬다. 실제 잠금은 `threading.Lock`이고 check+charge/release를 원자적 단계로 본다. I/O와 예외 정리가 반환하고 실행 가능한 owner에게 실행 기회가 주어진다고 가정한다. writer의 파일 안전성·후속 복구 완료·무한 I/O 장애·프로세스 강제 종료·임의 MemoryError·전체 메모리와 RSS는 증명하지 않는다. 사전 계산의 scalar JSON 호출과 큰 aggregate render는 구분한다.

Lean은 비음수 indent/depth/count와 자식 내용 크기가 정확하다는 가정이다. 공백/줄바꿈은 각각 1문자·1 UTF-8 바이트이고 Python int와 Lean Nat는 고정 폭 정수의 overflow가 없다. `depth` 비음수는 기본 0·재귀 +1인 내부 호출 계약이며 임의 음수 입력을 검증했다고 주장하지 않는다. 전체 JSON 인코더·escaping·scalar·Unicode 폭·예산 집행은 정리의 범위 밖이다. 이 한계를 보완해 빈 값·중첩 구조·제어문자·한글·이모지 등 **52개 조합**을 실제 `json.dumps` 출력과 대조했다. 별도로 Lean이 출력한 **41개 벡터를 배열·객체에 적용한 82개 비교**가 실제 함수와 일치했다. 매우 큰 indent/depth는 수치만 계산해 수 TB 문자열을 생성하지 않는다.

Lean 초기 출력부의 타입 추론 오류 2회는 모델 구성 실패로 보존했고, 수정 뒤 고정한 정의·정리로 검사를 통과했다. 속성을 약화하거나 실패 사례를 제거하지 않았다. `if_neg` deprecation 경고는 남아 있으나 미완성 증명은 아니다. [Lean 검토 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-initial-metadata-lean-agent-findings.md)에 실패 이력·가정·최종 hash를 보존한다.

재검사 명령(`<skill-dir>`는 설치된 formal-verify 스킬, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataRenderReservation.matrix
# SUMMARY 10 of 10 runs passed, 10 of 10 reach checks passed, 104 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataRenderReservation.mutations
# SUMMARY 9 of 9 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 45 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/MetadataJsonPadding.mutations
# SUMMARY 9 of 9 mutations detected
```

CHECK: 최종 diff·호출부·기존 실패/복구 기록·원본 CSV 보존·예약 반환을 직접 확인했다. 별도 security-review 도구 대신 영속성·오류/공개 경로를 검토했고 권한·비밀 공개·Count·공정 상태·sentinel·캐시/TTL에 영향은 없다. 사용자 수정 AGENTS.md, 별도 audit 문서와 보호 stash는 보존했다. 전체 health·설치본·서버·백업·원격 쓰기는 실행하지 않았다.

ACT: **7.2는 아직 미완료다.** 갱신 staging의 render 전 예약, 반환 metadata payload가 호출자에 살아 있는 기간, 등록되지 않은 읽기/불확실 자원, 원본 payload·고정 문자열과 공유 참조 비용을 다음 단위로 남긴다. 이번 aggregate 선예약만으로 해당 비용이나 7.3의 객체/RSS까지 완료 처리하지 않는다.

## 7.2 진행 — 갱신 metadata JSON의 선예약과 거절 분류

기준 HEAD `0cb08d1353900c9fd6bad077024c07b9a851ae46`의 갱신 staging은 aggregate JSON을 먼저 생성하고 공간을 예약했다. [실제 경계 시험](../../backend/tests/test_csv_logger_service.py#L713)은 실제 CSV/metadata를 만들고 공유 예산 64MiB를 모두 점유한 상태에서 JSON 생성 여부를 기록했다. RED **1개·0.118초·exit 1**은 `staged metadata JSON rendered before workspace was reserved`, 기록값 `[67108864]`였다. 실제 예약 API로 재현했으며 운영 장애를 관찰했다는 뜻은 아니다.

[갱신 함수](../../backend/FacilityData/repository.py#L1887)는 기존 `prepare_json_payload`로 크기를 먼저 계산하고 공유 공간을 확보한 뒤 JSON을 만든다. 예약량은 `characters * (width + 8) + 2 * io.DEFAULT_BUFFER_SIZE`이며 기존 한도·들여쓰기·키 정렬·NaN 허용·readback 여유를 유지했다. 사전 예산 부족은 기존 `CSVOutputBudgetExceeded`로 연결한다. 이번 제품 변경은 이 함수 하나다. helper와 기존 Lean 소스 7개는 이전 검산의 hash와 같다.

GREEN **1개·0.149초·exit 0**에서 거절 시 aggregate render 0회·원본 CSV/metadata 불변·tmp 파일 없음·수동 복구로 오분류하지 않음을 확인했다. 공간을 돌려준 뒤 실제 staging과 보호된 게시를 실행해 최신 payload·예약 반환·과거 실패 횟수 보존도 확인했다.

기존 예산 압력 시험은 `json.dumps` 안에서 남은 공간을 채웠으므로 새 순서에서는 예약 이후 오류를 주입했다. 수정 전 그대로 실행한 결과 **1개·7.389초·하위 사례 실패 6개·exit 1**을 원시 로그로 보존한다. 실제 사전 계산의 반환 직후, 예약 직전에 실제 공유 공간을 점유하도록 계측 위치만 옮겼다. 계산값·파일 결과는 가짜로 대체하지 않았다. 기존 stage가 없음/있음/그 뒤 더 최신 요청이 있음, refresh/suppress, 새 입력 없이 재시도, 실패 이력과 최신 요청 보존 검사는 유지하고 거절 전 render 0회를 추가했다. 이는 제품 실패를 삭제한 것이 아니라 예약 경계에 맞춘 시험 스케줄 정비다.

새 경계·기존 6개 staging 사례·혼합 최신 요청 사례를 포함한 집중 검사 **3개·18.845초·exit 0**이다. 최종 관련 8개 모듈 회귀는 **698개·0 skip·561.487초·exit 0**, Ruff exit 0·Mypy **14개 소스·exit 0**이다. 기존 F01을 실제 포함했고 이전 696개 결과와 합산하지 않는다. 로그의 의도적 예외 메시지는 시험 실패가 아니며 기존 Starlette deprecation warning은 남아 있다. [최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-staged-metadata-verification.json)에 명령·전체 로그·exit·실행 전후 source hash·AST 변경 범위·보호 자료와 Task Master 상태를 연결한다.

### 위험 평가와 제한된 상태 검사

공유 공간 경쟁, 기존 임시 파일 소유권, 예산 거절과 예약 후 오류의 분류는 고위험이다. 실제 시험에서 고정한 경쟁자 순서 외의 교차를 탐색하고, 거절 시 최신 요청과 기존 stage 비용이 함께 보존되는지 검사하는 가치가 있다. 기존 TLC 도구 READY를 확인했고 설치는 하지 않았다. 모델 준비·검사·보고는 약 14분으로 15분 예산 이내였고, 주 담당자 재검사는 명령별 60초 제한을 적용했다.

[MetadataStageAdmission](../../tla/MetadataStageAdmission.tla)의 최종 소스 대응·행렬·변이·반례를 직접 검토하고 재실행했다. [matrix](../../tla/MetadataStageAdmission.matrix)는 **15/15 설정·13/13 도달 검사·256상태**, [의도적 오류](../../tla/MetadataStageAdmission.mutations)는 **11/11 탐지**, 각각 exit 0이다. 256은 실제 실행 횟수가 아니라 제한된 모델의 상태 수다. 검사는 예약량 한도/합계 보존, 예약 전 render 금지, 거절/최신 요청/기존 stage 보존, manual/offline 분류, writer 직전 인계와 조건부 진행이다.

범위는 staging 1회·공유 경쟁자 1개, 기존 stage 0/1개, 정규화 Capacity 0–5·Base/Peer 0/1·Request 1/2의 명시한 설정이다. 실제 runtime Lock 획득과 보호된 check+charge 및 예외 분류를 모델링한다. update RLock과 captured generation/receipt/기존 stage가 해당 시도 외에는 안정적이라고 가정하며 동시 retirement는 제외한다. 유한 local 연산, Python 잠금 해제, 이미 잠금을 얻은 경쟁자의 실행 기회를 가정한다. 임의 OOM·logging 실패·무한 I/O·실제 시간 상한은 증명하지 않는다.

**모델은 파일 writer 직전 또는 catch 분류에서 끝나며, `finally` 이후의 참조 수명이나 파일 복구 완료를 뜻하지 않는다.** Request는 작업 공간을 정규화한 값으로 Python 바이트 산식을 증명하지 않는다. 변경 없는 들여쓰기 helper/Lean 증명은 이전 근거를 재사용하고, 52개 JSON 조합과 Lean 벡터 82개 비교는 이번 Python 회귀에도 포함했다. 새 Lean 실행으로 세지 않는다.

render를 예약 앞으로 옮긴 반례는 실제 64MiB RED의 메커니즘과 연결한 **reproduced**다. 다른 10개 변이는 **model-only** 검사로 추가 제품 결함이 아니다. 각각의 전체 반례와 실제 소스 대응·가정은 [모델 검토 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-staged-metadata-tla-agent-findings.md)에 있다. 모델의 경쟁자 순서를 실제 스케줄로 모두 재현했다고 주장하지 않는다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataStageAdmission.matrix
# SUMMARY 15 of 15 runs passed, 13 of 13 reach checks passed, 256 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataStageAdmission.mutations
# SUMMARY 11 of 11 mutations detected
```

CHECK: 제품/시험 diff·실제 파일과 hash·수동 복구/재시도 분류·공유 예산·기존 실패 기록을 직접 검토했다. 권한·비밀 공개·Count·공정 상태·sentinel·캐시/TTL은 영향이 없으며 별도 security-review 도구 대신 영속성·오류 경로를 검토했다. ACT: [코드 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r1.json)의 **갱신 finally의 마지막 참조, 반환된 읽기 payload, 원본/fixed 문자열, 최종 증거 읽기**를 이어서 검증한다. 정적 검토와 실제 실패 재현은 구분하며 **7.2는 in-progress**다. 전체 health·설치본·서버·백업·원격 쓰기는 실행하지 않았다.

## 7.2 진행 — 갱신 문자열 정리 후 예약 반환

기준 HEAD `85bfe692bd5c406a655c52f0ea9f43f6b78d3289`에서 `_stage_csv_sidecar_update`의 `finally`는 지역 `content`와 보관하지 않는 `update.content`가 살아 있는 동안 예약을 반환했다. [파일 열기 실패 시험](../../backend/tests/test_csv_logger_service.py#L609)의 RED **1개·0.137초·exit 1**은 `staged text remained live when its reservation was released`, `[True] != [False]`다. 이는 출력을 위한 예약을 다른 작업이 재사용할 수 있는 시점과 실제 참조 수명이 달라지는 **reproduced** 경계이며 운영 서버 장애 보고가 아니다.

[같은 함수](../../backend/FacilityData/repository.py#L1887)에 6줄을 추가했다. 지역 `content`/`raw`를 초기화하고 `finally`에서 먼저 비우며, 복구 보관 대상이 아닌 `update.content`도 비운 뒤 예약을 반환한다. 복구에 보관한 `update.content`와 예약은 유지한다. 저장 형식·한도·신원 검산·실패 분류·기존 실패 기록은 바꾸지 않았다.

동일 시험 GREEN **1개·0.120초·exit 0**이다. 수명 계측은 실제 `json.dumps` 결과를 내용이 같은 weak-reference 가능한 `str` 하위형으로 감싸고, 실제 예약의 반환 직전에 살아 있는지 확인한다. 이 계측용 사본을 포함한 CPython peak/RSS를 측정했다는 뜻은 아니다. 파일 열기와 rename에만 오류를 주입하며 실제 serializer·예약·쓰기·게시 결과는 유지한다.

[정상 게시/복구 시험](../../backend/tests/test_csv_logger_service.py#L612)은 게시 중 문자열과 예약이 살아 있고, 정상 완료 때 함께 정리되는지 확인한다. staged rename 실패에서는 원본을 복원하고 복구용 문자열·예약을 보존한다. 이후 실제 `_retry_csv_sidecar_once`를 동기 호출해 최신 payload 게시·tmp 제거·예약 0·과거 실패 1을 확인한다. 이 좁은 fixture는 `running` gate만 켰으며 background loop 전체를 검증했다고 부르지 않는다. 새 유입 없는 실제 owner 복구는 함께 실행한 기존 시험의 범위다.

수명 3경계와 이전 선예약·기존 staging 압력 경계를 포함한 집중 검사는 **4개·14.852초·exit 0**이다. 최종 관련 8개 모듈은 **700개·0 skip·566.286초·exit 0**, Ruff exit 0·Mypy **14개 소스·exit 0**이다. F01을 포함했고 이전 698개와 합산하지 않는다. 전체 로그의 의도적인 저장/종료 예외는 시험 실패가 아니며 Starlette deprecation warning은 남아 있다. [최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-staged-lifetime-verification.json)은 실행 전후 소스 hash·AST 변경 범위·명령/exit/log·보호 파일/stash·Task Master 상태를 연결한다.

### 위험 평가와 제한된 수명 모델

예약 반환은 다른 작업의 접수 허용과 연결되므로 소유권·예외/복구 순서를 고위험으로 평가했다. 실제 시험의 특정 순서에 더해 경쟁자가 예약 반환 직전/직후 들어오는 순서와 기존 보관 자료 교체를 작은 모델에서 검사한다. 기존 TLC READY/exit 0을 확인했고 새 설치는 하지 않았다. 모델 준비부터 보고의 최종 hash 확인까지 **13분 19초**로 15분 한도 내, 주 담당자 재검사는 명령별 60초 한도다.

| 대상 | 검증 의미와 한계 | 주 담당자 결과 |
|---|---|---|
| [MetadataStageLifetime](../../tla/MetadataStageLifetime.tla) | local text/raw/update가 살아 있으면 해당 예약 유지, 보관 자료 보존, 정상 반환 전 정리, 다른 작업 비용/이전 보관 비용 보존, 중복 반환 금지, 선택한 정상 완료의 진행 | [matrix](../../tla/MetadataStageLifetime.matrix) **11/11·도달성 11/11·311상태**, [의도적 오류](../../tla/MetadataStageLifetime.mutations) **9/9 탐지**, 각각 exit 0 |

TLC는 명시한 작은 상태에서 허용된 순서를 탐색한 것이며 311은 실제 실행 횟수가 아니다. 대상은 stage 호출 1개·경쟁자 1개, 정규화 용량 0/1/3/5·기존 비용 0/1·새 예약 1/2·이전 보관 자료 0/1개다. 별칭마다 중복 청구하지 않고 같은 문자열을 하나의 예약으로 보호한다. 정상 게시, 파일 확보 전 실패, raw 생성 후 실패, 복구 보관과 선택한 후속 성공, 수동 복구 보류를 다룬다. runtime Lock의 예약/반환 경쟁을 명시하고 실행 가능한 유한 동작에 기회가 주어진다고 가정한다. 수동 복구나 끝나지 않는 실제 I/O가 결국 완료된다고 주장하지 않는다.

이전 보관 자료는 그 호출의 `finally`가 끝난 상태라고 가정한다. 진행 중인 외부 호출의 임의 별칭, 타 writer/publication 프레임의 추가 사본, 원본/prepared·읽은 payload, Python 실제 바이트 산식, 임의 OOM·비동기 중단·OS/RSS·파일 복구 전체는 제외한다. 중첩 suppression이 outer 예약을 먼저 반환한다는 의심도 실제 등록부를 대조했다. outer의 새 update는 yield 전에 등록되지 않고 complete는 등록부의 이전 항목만 꺼내므로 제기한 경로는 확인되지 않았다. 이를 새 결함으로 세지 않으며 중첩 수명 전체의 형식 증명도 주장하지 않는다.

local 정리 누락을 복원한 `LiveHasCredit` 반례는 위 실제 RED 메커니즘과 연결한 **reproduced**다. 나머지 8개 의도적 오류는 **model-only 검사**다. 원래 변이 중 하나는 치환 대상이 두 곳이라 실행기 검사에서 실패했으며 해당 로그를 보존했다. 치환 위치를 주석으로 특정한 뒤 같은 속성과 전이로 재검사했다. 각 전체 반례·소스 대응·고정 hash는 [모델 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-staged-lifetime-tla-agent-findings.md)에 있다. 주 담당자가 최종 소스·모델·반례 9개를 읽고 matrix/변이를 직접 재실행했다.

재현 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소; 실제 WSL 실행 명령은 검산 JSON):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataStageLifetime.matrix
# SUMMARY 11 of 11 runs passed, 11 of 11 reach checks passed, 311 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataStageLifetime.mutations
# SUMMARY 9 of 9 mutations detected
```

CHECK: 최종 diff·호출부·실제 원문 보존·재시도 결과·오류 분류·예산 반환을 직접 검토했다. 권한·Count·공정 상태·sentinel·캐시/TTL·비밀 공개는 영향이 없으며 별도 security-review 도구 대신 영속성/오류 경로를 검토했다. helper/Lean 소스는 불변으로 이전 증명을 재사용했고 실제 Python 대조는 이번 회귀에 포함했다. ACT: **7.2는 아직 in-progress**다. [갱신한 코드 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r2.json)의 읽은 payload 보관 수명, 등록되지 않은 읽기, 원본/고정 문자열, 최종 증거 읽기의 중첩 비용을 다음 대상으로 둔다. 전체 health·설치본·서버·백업·원격 쓰기는 실행하지 않았다.

## 7.2 진행 — 등록 metadata의 호출자 수명까지 예약 유지

기준 HEAD `f5e2d15f9d768a2befa8c49cc4eddb645430997c`의 등록 metadata 읽기는 payload를 반환하면서 예약을 먼저 돌려줬다. 호출자는 그 문자열을 manifest 구성·staging에 계속 사용했다. [실제 파일 시험](../../backend/tests/test_csv_logger_service.py#L73)은 정상 schema의 metadata에 Unicode 문자열을 추가하고 실제 등록·신원/hash 검사를 거친 뒤 소비 경계에서 살아 있는 문자열과 예약을 비교했다. RED **1개·0.149초·exit 1**, `0 not greater than or equal to 173961: metadata source strings outlived their read reservation`이다. 운영 서버 장애를 관찰했다는 뜻은 아니다.

[읽기 함수](../../backend/FacilityData/repository.py#L1811)는 성공한 등록 읽기의 예약을 호출자의 `ExitStack`에 넘긴다. [refresh](../../backend/FacilityData/repository.py#L1637)와 [suppression](../../backend/FacilityData/repository.py#L1780)은 마지막 사용·정상 반환·잡힌 예외 뒤까지 그 범위를 유지한다. 예약 반환 callback을 먼저, `payload.clear`를 나중에 등록해 역순 실행으로 루트 사전을 비운 뒤 예약을 돌려준다. `transferred`가 helper의 중복 반환을 막는다. 원문 읽기용 보수적 예약량을 그대로 보유하며 사전·문자열을 새로 복사하지 않는다. 별도 staged aggregate의 예약은 유지하고, 읽기 잠금은 종전처럼 helper를 벗어날 때 풀린다. 두 호출자의 AST를 대조해 범위와 인자 외 업무 흐름이 같음을 확인했다.

최초 GREEN **1개·0.146초·exit 0** 뒤, 같은 시험에 정상 게시와 stage 파일 열기 실패 경계를 포함했다. 실제 예약/사전 계산의 결과는 바꾸지 않고 반환 직전 루트 내용과 남을 예약을 관찰한다. 사용 중 문자열 비용을 유지하고, 마지막 반환 전 루트가 비워지며, 정상 결과·실패 원본·CSV·실패 분류·최종 예약 0을 확인한다. 외부 코드가 중첩 문자열을 별도로 보관하는 상황이나 프로세스 RSS 시험은 아니다.

기존 staging 압력 시험은 원문 읽기 전에 계산한 남은 공간을 나중에 채웠다. 예약을 더 오래 유지한 수정본에서는 경쟁자 예약 자체가 거절됐다. 그대로 실행한 **6개·12.937초·하위 사례 실패 6개·exit 1**을 보존했다. 사전 계산 직후 실제 남은 공간을 구해 실제 bytearray와 예약으로 채우도록 정비했으며, 해당 순간 64MiB 한도 도달·render 0회·이전 stage/최신 요청/원본 보존·새 유입 없는 owner 재시도 검사를 유지했다. 소비가 끝나면 원문 예약만 반환되므로 남은 경쟁자/이전 stage 비용과 대조한다. staging만 검사하는 기존 fixture 두 곳은 실제 원문 reader를 직접 사용하고, 소비 경계 전체는 새 시험으로 분리했다.

최종 집중 검사 **6개·19.392초·exit 0**, 관련 8개 모듈 회귀 **701개·0 skip·559.167초·exit 0**, Ruff exit 0·Mypy **14개 소스·exit 0**이다. F01을 포함했고 앞선 결과와 합산하지 않는다. 전체 로그의 의도적 저장/종료 오류는 시험 실패가 아니며 기존 Starlette deprecation warning은 남아 있다. [최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-read-payload-verification.json)에 실행 전후 hash·명령·로그·exit·AST 범위·보호 자료와 Task Master 상태를 연결한다.

### 위험 평가와 제한된 소유권 모델

공유 공간의 반환 시점은 다른 작업의 접수에 영향을 주므로 자원 소유권·예외 순서를 고위험으로 평가했다. 정상 완료 외 조기 반환·잡힌 오류·경쟁자·한 단계 중첩 호출을 작은 상태에서 탐색하는 가치가 있다. 기존 TLC READY/exit 0을 확인하고, 모델 준비·검사·보고는 15분 예산 중 12분 38초, 각 명령은 60초로 제한했다. 새 도구 설치는 하지 않았다.

| 대상 | 코드에서 확인하는 성질 | 주 담당자 재실행 결과 |
|---|---|---|
| [MetadataReadOwnership](../../tla/MetadataReadOwnership.tla) | 살아 있는 원문은 예약 유지, 사용 전 내용 보존, 루트 정리 후 반환, 중복 반환 금지, 독립 경쟁자 비용·총합/한도 보존, 유한 호출의 정리 완료 | [matrix](../../tla/MetadataReadOwnership.matrix) **13/13·도달 검사 10/10·1,039상태**, [의도적 오류](../../tla/MetadataReadOwnership.mutations) **9/9 탐지**, 각각 exit 0 |

TLC는 명시한 작은 상태의 허용된 순서를 탐색했다. 1,039는 실제 앱 실행 횟수가 아니다. 호출자 0/1/2개·경쟁자 1개, 정규화 용량 0–5·기존 비용 0/1·원문 예약 1/2·경쟁자 예약 0/1의 명시한 13개 설정이다. 한 단계 중첩은 outer stage 잠금을 잡기 전 refresh→suppression에 한정한다. 유한 연산·정상 callback·실행 가능한 작업에 실행 기회가 주어짐을 가정한다. 서로 다른 JSON 읽기는 독립 예약이고 같은 사전의 별칭은 중복 예약하지 않는다.

성공한 등록 읽기 이후만 모델링한다. 읽기/JSON 예외의 traceback·미확정 핸들·미등록 읽기·callback 등록 중 OOM/비동기 중단·루트 밖 문자열의 임의 보관·무제한 재진입·실제 파일 게시 전체·실제 바이트 산식·컨테이너/RSS는 제외한다. 원문 크기 산식은 보수적 단위로 추상화했으며 새 산술 증명을 주장하지 않는다. 변경 없는 helper/Lean 근거는 hash로 재사용했고 관련 Python 비교는 이번 회귀에 포함했다.

읽기 반환과 동시에 예약을 돌려주는 `LiveOwned` 반례는 실제 RED와 연결한 **reproduced**다. 나머지 8개 변이는 **model-only 검사**이며 새 제품 결함 8개가 아니다. 중복 반환 변이는 모델의 반환 카운터를 바꾼 것으로, 실제 `__exit__` 두 번 호출을 재현한 시험은 아니다. 최초 모델의 빈 호출자 진행 표현에서 나온 실패는 도구 수준 원인이 **unresolved**인 관찰로 보존했다. 더 강한 경쟁자 완료 포함 속성이 같은 빈 경계에서 통과했으며 이를 Python 결함으로 해석하지 않는다. 도달 불가능한 peer-full 입력은 기존 경쟁 경계 설정을 유지하고 딱 맞게 공간을 채우는 설정을 추가해 보완했다. 제품 속성을 약화해 통과시킨 것이 아니다. 주 담당자는 최종 모델·9개 전체 반례를 읽고 matrix/변이를 직접 재실행했다. 실제 대응·가정·모델 수정 경위는 [모델 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-read-payload-tla-agent-findings.md)에 있다.

재검사 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소; 실제 실행 명령은 검산 JSON):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataReadOwnership.matrix
# SUMMARY 13 of 13 runs passed, 10 of 10 reach checks passed, 1039 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataReadOwnership.mutations
# SUMMARY 9 of 9 mutations detected
```

CHECK: 최종 코드·시험·반례·실제 파일 결과·공유 예산·기존 실패 분류를 검토했다. 권한·비밀 공개·Count·공정 상태·sentinel·캐시/TTL 변화는 없다. 별도 security-review 도구 대신 영속성/오류 경로를 검토했다. 사용자 수정 AGENTS.md·별도 audit 문서·보호 stash는 보존했다. ACT: **7.2는 in-progress**다. [다음 경계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r3.json)는 읽기 도중 예외 참조 수명, 미등록 읽기, 최초 원본/고정 문자열, 최종 증거 읽기다. 전체 health·설치본·서버·백업·원격 쓰기는 실행하지 않았다.

## 7.2 진행 — 등록 metadata 읽기 오류의 원문 수명까지 예약 유지

기준 HEAD `d9e0fd0e825e10bdd160c11a6aad062105fd7da8`에서는 성공한 읽기만 호출자에게 예약을 넘겼다. 읽기 오류 때는 helper가 예약을 반환한 뒤 호출자가 오류를 기록했으므로 `JSONDecodeError.doc`와 traceback이 원문을 보유하는 동안 예산이 먼저 반환될 수 있었다. 실제 등록·신원/hash 검사를 거친 Unicode metadata의 첫 바이트만 같은 길이로 손상시킨 [시험](../../backend/tests/test_csv_logger_service.py#L73)에서 **원문 문자열 304,636바이트·예약 0**, RED **1개·0.145초·exit 1**을 재현했다. 운영 서버의 자료 손상을 관찰한 결과가 아니라 격리된 실제 파일 시험이다.

[읽기 함수의 오류 분기](../../backend/FacilityData/repository.py#L1860)에 5줄을 추가했다. 예약을 실제로 획득했고 미종료 핸들 때문에 receipt에 남긴 상태가 아니라면, 반환 callback을 호출자의 `ExitStack`으로 넘긴다. 두 호출자의 일반적인 catch가 오류 처리를 마친 후 예약을 반환하며, 기존 실패 분류·재시도 요청·신원/hash·원본 파일은 유지한다. 미종료 핸들은 기존 receipt와 예약을 계속 보유하고, 예약 거절은 반환 callback을 등록하지 않는다. 오류 내용을 지우거나 다른 예외로 바꿔 통과시키지 않았다.

최초 GREEN은 **1개·0.186초·exit 0**이다. 이후 같은 시험을 refresh/suppression 두 경로로 확장했다. 실제 예외의 약한 참조가 실제 예약 반환 전에 소멸했는지 관찰하며, [앱의 QueueHandler](../../backend/app.py#L1214)와 같은 표준 handler가 큐에 넣은 기록에서 원래 args/exception 참조를 제거하는지도 확인했다. 원본 CSV·손상시킨 metadata·기존 receipt hash·수동 복구 판정·임시 파일 없음·최종 예약 0을 검사했다. 추가된 시험은 실제 JSON parser와 예약을 사용하며 결과를 성공으로 치환하지 않는다.

최종 집중 **5개·31.047초·exit 0**, 관련 **5개 모듈 335개·0 skip·417.969초·exit 0**, Ruff exit 0·Mypy **14개 소스·exit 0**이다. CSV service/runtime·shutdown closeout·image shutdown evidence·CSV/image startup을 실행했다. 로그에 있는 의도적 저장/종료 오류는 오류 주입 시험의 출력이며 실패 집계는 0이다. 이전 소스의 8개 모듈 701개 결과와 합산하지 않는다. 이번 5개 모듈에는 F01 시험이 없고, 보유 자료의 hash만 재확인했다. 해당 모듈과 전체 health의 최종 실행 책임은 U08에 유지한다. [최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-read-error-verification.json)에 명령·로그·exit·실행 전후 소스 hash·AST 변경 범위·보호 자료를 연결했다.

### 위험 평가와 모델 확장

원문을 보유하는 예외·예약 소유권·파일 닫기 실패·경쟁자의 접수 순서가 결합되므로 고위험으로 평가했다. 실제 시험은 한 실행 순서를 확인하고, 모델은 작은 입력 공간의 허용된 순서를 탐색하는 데 사용한다. 기존 도구의 TLC READY를 확인했으며 별도 설치는 없었다. 모델 준비·검사·보고는 15분 한도 안의 **13분 14초**, 각 명령은 60초로 제한했다. 주 담당자는 동결된 모델을 읽고 같은 matrix/변이를 직접 재실행했다.

| 모델 | 확인한 속성 | 주 담당자 재실행 |
|---|---|---|
| [MetadataReadOwnership](../../tla/MetadataReadOwnership.tla) | 기존 7개 안전 속성과 완료 속성을 유지. 오류 원문 예약, catch 정리 순서, 미종료 핸들 소유권, 실패 내용의 사용 금지, 이전 횟수, 실패 요청 기록을 추가 | [matrix](../../tla/MetadataReadOwnership.matrix) **21/21·도달 검사 17/17·1,946상태**, [변이](../../tla/MetadataReadOwnership.mutations) **15/15 탐지**, 각각 exit 0 |

범위는 호출자 0/1/2개, 경쟁자 1개, stage 이전 중첩 1단계, 정규화 용량 0–5·기존 비용 0/1·원문 예약 1/2·경쟁자 예약 0/1이다. 기존 13개 성공 설정·10개 도달 검사를 보존하고 JSON 오류·일반 OSError·미종료 핸들·등록 전 실패·예약 거절을 추가했다. 성공 경로는 계속 모든 호출자의 정상 정리를 요구한다. 미종료 핸들 경로는 예약을 보유하는 별도 복구 대기 terminal이며, 정리 완료나 후속 복구 성공을 뜻하지 않는다.

13개 불변식과 진행 속성 모두에 의도적 오류 검사가 있다. 전체 반례 15개의 초기 상태와 모든 변화(총 148개 표시 상태)를 원본 hash에 연결해 대조했다. #10의 예외 원문 조기 반환은 이번 실제 RED에 대응하는 **reproduced**, #4의 성공 반환 조기 해제는 이전 RED에 대응하는 **reproduced**다. 나머지 13개는 **model-only**이며 추가 제품 결함 13개가 아니다. #6·#14는 횟수 변이로 실제 callback을 두 번 호출한 재현은 아니다. 기존 빈 호출자 모델 표현의 **unresolved** 관찰은 이전 기록에 보존했다. 이번 r1도 통과했으며 r2는 예약 거절의 즉시 종료를 실제 요청 기록→catch 흐름으로 보완했다. 실패를 감추기 위해 기존 속성을 약화하지 않았다. [소스 대응·전체 반례 분류·한계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-read-error-tla-agent-findings.md)를 별도로 남겼다.

일반적인 catch가 외부에 예외를 넘기지 않고, 동기 로그 형식화·callback 등록/실행·잠금 해제가 끝나며, 유한 작업에 실행 기회가 주어진다는 가정이다. Python GC·실제 바이트 산식·임의 외부 traceback/로그 인자 보관·모든 종류의 읽기 오류·OOM/비동기 중단·미등록 읽기·후속 복구 전체·실제 파일 게시·RSS는 모델 검증 범위가 아니다. 초기 수동 복구 상태가 없는 한 번의 시도를 다루며, 기존 수동 복구 판정을 일반 OSError가 해제한다고 가정하지 않는다. 기존 helper/Lean 소스의 hash를 대조해 이전 산술 근거를 보존했으며 새 산술 증명으로 표현하지 않는다.

재현 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소; 실제 WSL 명령은 최종 검산 JSON):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataReadOwnership.matrix
# SUMMARY 21 of 21 runs passed, 17 of 17 reach checks passed, 1946 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataReadOwnership.mutations
# SUMMARY 15 of 15 mutations detected
```

CHECK: 변경은 제품 함수 1개·추가 시험 1개와 그 helper에 한정됨을 AST로 확인했다. 최종 로그·원본 보존·예외 소멸/예약 반환·미종료 핸들 소유권을 검토했다. 권한·네트워크·비밀 출력·Count·공정 상태·sentinel·캐시/TTL 변화는 없다. 사용자 수정 AGENTS.md·별도 audit 문서·보호 stash를 보존했다. ACT: **7.2는 in-progress**다. 다음은 [등록 기록 없는 읽기·최초 원본/고정 문자열·최종 증거 읽기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r4.json)다. 전체 health·설치본·서버·백업·원격 쓰기는 실행하지 않았다.

## 7.2 진행 — 등록 기록 없는 metadata 읽기의 작업 공간 소유권

기준 HEAD `52672f59761fe5bec7c32ce8dd4f9d4d84f63a37`의 호환용 읽기는 producer receipt가 없으면 예약 없이 원문을 읽었다. 실제 파일의 닫기만 실패시킨 [시험](../../backend/tests/test_csv_logger_service.py#L73)에서 열린 buffered handle이 보존됐지만 예약은 **0 < 8,192바이트**였다. RED **1개·0.126초·exit 1**, 최소 수정 후 GREEN **1개·0.118초·exit 0**으로 재현·대조했다. 운영 서버에서 발생했다고 판정한 것이 아니다.

[미등록 분기](../../backend/FacilityData/repository.py#L1825)는 기존 읽기 한도 1MiB에 맞춰 열기 전에 `9 * (TRACE_SEGMENT_BYTE_LIMIT + 1) + io.DEFAULT_BUFFER_SIZE`, 즉 **9,445,385바이트**를 기존 64MiB 합산 예산에서 예약한다. 실제 메모리를 그만큼 미리 할당하는 동작이나 RSS 상한은 아니다. 정상 dictionary는 호출자가 사용을 마친 뒤 root를 비우고 예약을 반환한다. 일반적인 잡힌 오류도 catch 정리 뒤 반환한다. 닫히지 않은 핸들은 별도 경로 map에 예약과 함께 보유하며, 실제 닫힌 뒤 오류만 난 경우에는 불확실 표시를 유지하고 예약은 반환한다. 어느 경우든 같은 경로 재읽기·재시작 차단은 유지한다. 새 producer 세대/receipt/필수 저장 실패를 꾸며내지 않는다.

최종 집중 **7개·19.224초·exit 0**, 관련 **5개 전체 모듈+10개 호출자 시험, 347개·0 skip·429.654초·exit 0**이다. CSV service/runtime·shutdown closeout·image shutdown evidence·CSV/image startup과 실제 호출 관계의 CSV contract·fixture 기반 real_plc·stage5·fact queue 시험을 실행했다. 예약 부족 시 파일을 열지 않음·원본 불변·다른 예약 해제 후 재시도 성공, 두 호출자의 오류 정리, close-before/after와 실행 상태 조합을 확인했다. Ruff exit 0·Mypy **14개 소스·exit 0**이다. F01은 이 실행의 선택 대상이 아니며 이미 확보한 파일의 hash는 유지됐다. [검산 JSON](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-offline-read-verification.json)에 명령·로그·exit·전후 소스 hash·AST 범위·보호 파일을 연결했다.

### 위험 평가와 제한된 모델 검사

AGENTS.md의 새 규칙에 따라 파일 열기·예약·호출자 이전·닫기 실패·동일 경로 재시도·경쟁 예약을 고위험 소유권 경계로 평가했다. 기존 도구의 READY를 확인했고 설치는 없었다. 모델 담당자의 전체 소스 5,399줄 검토·준비·검사·보고는 사전 15분 한도 내 **14분 47초**, 각 명령은 60초 제한이다. 주 담당자는 모델·가정·반례를 읽고 matrix와 변이를 직접 재실행했다.

| 모델 | 검증하는 동작 | 주 담당자 결과 |
|---|---|---|
| [MetadataOfflineReadOwnership](../../tla/MetadataOfflineReadOwnership.tla) | 살아 있는 원문/예외/핸들의 예약 유지, 합산 예산·다른 소유자 비용 보존, 사용 후 정리·한 번 반환, 불확실 경로 재읽기 차단, 유한 작업의 반환 또는 복구 대기 도달 | [matrix](../../tla/MetadataOfflineReadOwnership.matrix) **19/19 설정·12/12 도달 검사·2,370상태**, [의도적 오류](../../tla/MetadataOfflineReadOwnership.mutations) **13/13 탐지**, 각각 exit 0 |

TLC는 호출자 0/1/2개·경쟁 접수 1개·정규화 용량 0–5의 작은 상태 공간에서 모델에 허용된 순서를 탐색했다. 2,370은 실제 실행 횟수가 아니다. 읽기 부분의 update lock과 합산 runtime lock, 호출자 소비 단계의 중첩, 같은 경로/다른 경로와 선택한 성공·읽기 오류·decode 오류·close-before/after를 포함한다. 12개 안전 속성과 유한 단계 진행 속성 모두에 의도적 오류 검사가 있다. 이는 검사가 오류를 탐지할 수 있다는 근거이며 전체 Python 정확성의 증명은 아니다.

원래 예약 없는 열린 핸들 결함은 실제 시험으로 **reproduced**다. 모델에 심은 13개 반례는 모두 **model-only**로 분류한다. #4는 그 결함과 같은 소유권 위반 종류지만 원래 코드의 바이트 그대로를 복원한 것은 아니다. #6은 반환 횟수 계수 변이이며 실제 두 번 감소시킨 재현은 아니다. 주 담당자는 전체 13개 초기 상태·모든 변화·총 185개 표시 상태와 #13의 반복 상태를 대조했다. [전체 반례·소스 대응·제약](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-offline-read-tla-agent-findings.md)과 [손실 없이 정리한 상태 변화](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-offline-read-all-traces-delta.json)를 보존한다.

일반적인 context manager 정리와 유한 작업에 실행 기회가 주어진다고 가정한다. 임의 외부 traceback/로그 인자 보관, callback 등록/실행 실패·OOM/비동기 중단, 미지원 JSON scalar, 후속 수동 복구, 임의 동시 offline 사용과 전체 시작/종료 결합은 검증 범위 밖이다. 실제 bytes 산식·객체/container·GC/RSS도 이 모델로 증명하지 않는다. 기존 등록 읽기 모델과 산술 helper/Lean 소스는 hash가 같아 이전 근거를 재사용한다. 남은 최초 문자열 구성·최종 증거 읽기는 별도로 대조한다.

모델 개발 중 문법 공백과 0번 인덱스 접근 오류 2회는 **model-only 표현 오류**로 기록하고 보존했다. 속성 약화 없이 수정했다. 주 담당자의 첫 재실행은 helper 이름을 `matrix`로 잘못 지정해 exit 2였으며, 실행을 수행하지 못한 기록을 보존하고 올바른 `tlc-matrix`로 r2를 실행했다. 기존 다른 모델의 미해결 관찰은 수정하거나 삭제하지 않았다.

재현 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소; 실제 명령과 Python 선택 시험 목록은 검산 JSON):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataOfflineReadOwnership.matrix
# SUMMARY 19 of 19 runs passed, 12 of 12 reach checks passed, 2370 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataOfflineReadOwnership.mutations
# SUMMARY 13 of 13 mutations detected
```

CHECK: 제품 변경은 초기화와 미등록 읽기 분기만이며 등록 분기 AST는 그대로다. 최종 코드·테스트·보존 파일·오류 분류·예산·잠금 순서를 확인했다. 영속성/오류 경로의 보안 검토에서 권한·네트워크·비밀 공개·Count·공정 상태·sentinel·캐시/TTL 변화는 없다. 사용자 수정 AGENTS.md·별도 audit 문서·보호 stash는 보존했다. ACT: **7.2는 in-progress**이며 다음은 [최초 문자열 구성·최종 증거 읽기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r5.json)다. 전체 health·설치본·VM/서버·백업·원격 쓰기는 하지 않았다.

## 7.2 진행 — 최종 metadata 증거 읽기를 기존 예약에 연결

기준 HEAD `00e43c84df9393fecabda2a791fe62a5614c50b3`의 [최종 증거 읽기](../../backend/FacilityData/repository.py#L1751)는 작은 metadata에도 고정 1MiB+1바이트를 요청했다. 실제 CSV 한 행을 수집·정상 종료하는 시험에서 읽기 요청과 버퍼 합이 **1,056,769 > 기존 예약 525,381바이트**로 실패했다. RED 1개·0.198초·exit 1, 수정 후 GREEN 1개·0.411초·exit 0이다. 이는 실제 함수의 읽기 요청 범위 재현이며 RSS 실측이나 현장 사고 판정은 아니다.

이미 보유한 stage/retry owner를 전달해 [기존 검증 함수](../../backend/FacilityData/repository.py#L2776)의 `expected_bytes + 1` 읽기를 재사용한다. 원래 예약을 중복 청구하지 않고, 크기·hash·열기 전후 파일 신원·CSV 신원·닫기 완료를 확인한 뒤 그 owner의 검증된 크기/hash로 증거를 추가한다. 닫기 불확실 상태는 같은 owner와 예약으로 보존한다. 기존 1MiB 입력 한도·64MiB 합산 예산과 trace admission의 의미는 변경하지 않았다.

### 실제 시험과 실패 기록

최종 집중 검사 **6개·26.388초·exit 0**, 관련 **5개 전체 모듈+10개 호출자 시험 349개·0 skip·439.385초·exit 0**이다. 실제 파일 교체·내용 변경·짧은/초과 파일·읽기 오류·close-before/after·증거 추가 실패를 검사했다. 일시 오류는 새 유입 없이 복구하고, 신원이나 닫기 상태가 불확실하면 원본·예약·수동 복구 상태와 과거 실패를 유지한다. Ruff exit 0, Mypy 14개 소스 exit 0이다. F01은 이번 선택 대상이 아니며 기존 확보 파일과 hash는 보존됐다. [검산 JSON](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-evidence-read-verification-r2.json)에 실제 명령·전체 로그·exit·최종 소스·AST 변경 범위를 연결했다.

실패한 중간 결과도 보존했다.

- 추가 경계 시험 r1은 활성 CSV에서 수동 마감을 요청한 뒤 stop까지 이전 metadata가 불변일 것으로 잘못 기대한 2개 하위 사례가 실패했다. 제품을 바꾸지 않고, verify/retry 동안 원본 불변과 stop 후 기존 `finalized=false` 억제 동작을 구분했다.
- 첫 전체 회귀 r1은 `test_sidecar_update_recovers_last_intent_without_arrivals` 1개가 실패했다. 단독 3회와 같은 349개 순서의 진단 실행은 제품·시험 변경 없이 통과했으며 진단 실행은 429.154초였다. **첫 실패 원인은 당시 세부 오류가 없어 확정하지 않았다.**
- 별도의 실제 Windows 재현에서 시험의 일반 파일 읽기가 보호 게시자의 DELETE 접근을 공유 위반(32)으로 거절하게 만들고, 읽기가 닫히면 같은 게시자가 성공함을 확인했다. 해당 시험의 관찰 읽기만 기존 update lock으로 직렬화했다. 비교 내용·6초 제한·새 유입/상태 조회 없이 복구한다는 조건은 유지했다. 최초 실패가 이 간섭 때문이었다는 단정과 구분한다. 변경 후 집중 검사와 최종 349개 회귀가 통과했다.

### 위험 평가·상태 모델·산술 증명

AGENTS.md의 추가 규칙에 따라 최종 파일 읽기·닫기·증거 추가·예약 반환의 순서와 재시도 owner 보유를 고위험 경계로 평가했다. 실제 시험에 더해 실패 순서 조합과 예약 산식을 각각 확인했다. 기존 TLC/Lean READY 도구를 재사용했으며 설치는 없었다. 대상별 준비·검사·보고는 15분 이내, 각 명령은 60초 한도였다. 주 담당자가 모델과 모든 반례를 읽고 아래 검사를 직접 재실행했다.

| 대상 | 검사한 속성 | 결과와 의미 |
|---|---|---|
| [MetadataEvidenceRead](../../tla/MetadataEvidenceRead.tla) | 기존 owner 예약 안에서 읽기, 실패 시 보유, 검증·닫기 후 증거 추가, 정리 뒤 한 번 반환, 경쟁 owner 비용 보존 | [matrix](../../tla/MetadataEvidenceRead.matrix) 18/18 조건·8/8 도달 검사·559상태, [변이](../../tla/MetadataEvidenceRead.mutations) 11/11 탐지, exit 0. TLC가 작은 모델에서 허용된 순서를 탐색한 결과다. |
| [MetadataEvidenceReadBudget](../../lean/Model/MetadataEvidenceReadBudget.lean) | C≥1·E≤4C이면 보관 문자열 C×W + 읽기 E+1 + 버퍼 B가 기존 C×(W+8)+2B 이하이며 읽기는 정확히 E+1 | 4개 정리, 새 모델 38개 선언; 주 담당자의 전체 Lean 프로젝트 검사 83개 선언·미완성 증명/추가 공리 0, exit 0. 일반 Nat 산술 가정 아래의 증명이다. [변이](../../lean/Model/MetadataEvidenceReadBudget.mutations) 8/8 탐지, exit 0. |

TLC는 등록된 게시 stage 또는 앞선 첫 검증을 마친 retry owner 1개와 경쟁 예약 1개를 다룬다. 정상·경로 교체·open/read 실패·열린 신원/크기/hash/stat 불일치·close-before/after·닫기 후 교체·증거 추가 실패를 정규화 입력 0/1/4/5, 용량 3–8에서 검사했다. 0 및 입력 한도 초과는 방어 입력이며 정상 stage가 실제 생성하는 상태라고 주장하지 않는다. 유한 작업에 실행 기회가 주어지고 update lock이 다른 갱신을 배제한다고 가정한다. 전체 retry 반복·수동 복구·마지막 확인 뒤 외부 교체·OOM/강제 종료는 범위 밖이다. 증거 추가는 trace 접수이며 durable flush를 뜻하지 않는다.

전체 음성 대조 11개·115개 표시 상태를 읽었다. 고정 최대 읽기를 복원한 #4는 실제 RED와 같은 위반에 대응(`reproduced`)하며, 나머지 심은 오류는 `model-only`다. 실제 Python에 새로운 결함 11개를 발견했다는 뜻이 아니다. [상태별 원문 대응·전체 반례](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-evidence-read-tla-agent-findings.md), [모든 상태 변화](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-evidence-read-all-traces-delta.json)를 보존했다. 모델의 초기 문법 오류 두 번은 속성 약화 없이 고쳤고 실패 로그도 유지했다.

Lean은 Python의 비음수 임의 크기 정수에 대응한다. 정확한 문자 수 C, 저장 폭 W, UTF-8 길이 E와 해당 예약의 수명을 가정한다. 6,000개 입력의 유한 탐색 중 허용 5,670개에 반례가 없었고, 모든 Nat W/B에서 정리를 증명했다. 주 담당자가 실제 소스 AST 예약식·읽기식과 **16개 벡터+금지 입력 1개**, 실제 preflight/UTF-8 **28개 사례**를 대조해 전부 일치했다([native 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-evidence-read-differential-r1.json)). 2^64 이상 벡터는 산술 평가이며 실제 대용량 할당을 실행한 것이 아니다. B=0·W=9 등의 일반화 입력도 현장 도달성 주장과 구분한다. [증명 가정과 명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-evidence-read-lean-agent-findings.md)에 상세 범위를 둔다. 두 모델 모두 최초 원본 구성·전체 JSON/hash 할당·객체/index·GC/RSS·프로그램 전체의 정확성을 증명하지 않는다.

재현 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataEvidenceRead.matrix
# SUMMARY 18 of 18 runs passed, 8 of 8 reach checks passed, 559 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataEvidenceRead.mutations
# SUMMARY 11 of 11 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 83 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/MetadataEvidenceReadBudget.mutations
# SUMMARY 8 of 8 mutations detected
```

CHECK: 제품 변경은 최종 증거 읽기와 그 두 호출부뿐이다. 보안·영속성 검토에서 권한·네트워크·비밀 공개·Count·공정 상태·sentinel·캐시/TTL 변경은 없고 파일 신원·크기/hash·불확실 닫기의 보존을 유지했다. 사용자 AGENTS.md·별도 audit 문서·보호 stash는 보존했다. ACT: **7.2는 in-progress**이며 다음은 [최초 원본 구성·고정/공유 문자열과 보조 함수 비용](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r6.json)이다. 아직 재현하지 않은 정적 검토 항목을 확정 결함으로 올리지 않는다. 전체 health·설치본·VM/서버·백업·원격 쓰기는 실행하지 않았다.


## 7.2 진행 — 초기 공정 이력 해시의 통째 읽기 제거

기준 HEAD `ddc903e5a5d57ad5aa6835644c993a1776c6f30c`에서 최초 sidecar는 [공정 이력 해시 도우미](../../backend/FacilityData/changeover_candidate_resolution_fact.py#L129)를 통해 파일 전체를 예약 없이 읽었다. 실제 130,012바이트 이력 파일 2개로 초기 metadata를 구성하는 RED에서 읽기 당시 `pending_payload_bytes=0`을 확인했다(**1개·0.128초·exit 1**, `fact hash read started without CSV workspace`). 이는 개발 시험에서 재현한 누락이며 서버에서 같은 사고가 발생했다는 판정이 아니다.

두 manifest 호출에 기존 CSV 예약을 전달하고, 파일 해시는 **예약한 8KiB 버퍼 하나·unbuffered readinto·실제 읽은 길이만 hash**하는 방식으로 바꿨다. 전체 파일 크기에 비례하는 raw 사본과 매번 새 chunk 사본을 만들지 않는다. standalone 분석 도구에는 예약 콜백을 강제하지 않으며 동일 digest를 유지한다. [초기 payload 구성](../../backend/FacilityData/repository.py#L2181)을 기존 sidecar 예외 처리 안에 넣어 budget/open/read/hash/close 오류도 필수 metadata 미완료로 기록한다. 내용 구성식·이후 게시/복구/예외 처리 본문은 AST 대조에서 동일하며, 공정 판정 규칙은 바꾸지 않았다.

### 실제 검사

- GREEN: 원래 재현 시험 **1개·0.241초·exit 0**. 여유가 있으면 두 파일 행 수·hash가 일치하고, 64MiB 예산이 꽉 차면 hash 본문을 읽기 전에 거절하며 원본 CSV·fact와 기존 예약을 보존한다.
- 집중 회귀 **16개·0.996초·exit 0**. open/read/hash/close-after 오류 때 memoryview 해제·예약0·metadata manual pending·정상 종료 거절을 확인했고, 새로 접수한 CSV 2행은 저장됐다. standalone 두 manifest는 파일 크기0/1/8191/8192/8193/24593과 최대7바이트씩의 짧은 읽기에서도 독립 SHA256과 일치했다. 이 추가 검사는 수정 후 회귀이며 새 RED로 세지 않는다.
- 최종 관련 **6개 전체 모듈+10개 호출자 시험 365개·0 skip·428.876초·exit 0**. Ruff exit0, Mypy14개 소스 exit0. 기존 Starlette 사용중단 경고와 의도적으로 주입한 오류 로그는 보존했다. F01은 이번 선택 대상이 아니며 파일·hash는 재확인했다.

[최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-source-hash-verification-r2.json)에 실제 명령·전체 로그·exit·소스 hash·AST 비교·보호 파일을 연결했다. 전체 회귀 실행기의 기록용 target 문자열에는 마지막에 추가한 fact 시험 모듈이 빠져 있었으므로, 원래 receipt를 보존하고 실제 실행 명령과365개 결과를 별도 정정 기록으로 결합했다. 시험을 다시 실행한 것으로 표현하지 않는다.

### 위험 평가와 제한된 상태 검사

공유 작업 예산의 예약/반환·부분 읽기·오류 정리를 위험 대상으로 선정했다. 기존 예약의 mutex를 재사용하며 신규 큐·wait·재시도 프로토콜은 추가하지 않았다. 하나의 고정 버퍼라 별도 복합 산술 정리는 필요하지 않았고 실제8192바이트 경계를 native에서 대조했다. Count·공정 상태·sentinel·캐시/TTL·접근 권한·비밀 공개 변경은 없다. 기존 형식 검증 도구의 READY를 확인하고 설치 없이 사용했다.

| 모델 | 확인하는 동작 | 주 담당자 재실행 |
|---|---|---|
| [InitialFactHashWorkspace](../../tla/InitialFactHashWorkspace.tla) | 예약 전 읽기/할당 금지, 단일 버퍼·올바른 조각 순서, 살아 있는 view 동안 예약 유지, 한 번 반환·peer 비용 보존, 실패 때 성공 반환 금지·manual pending | [matrix](../../tla/InitialFactHashWorkspace.matrix) **13/13 설정·8/8 도달 검사·684상태**, [의도적 오류](../../tla/InitialFactHashWorkspace.mutations) **12/12 탐지**, 각각 exit0 |

TLC는 작은 모델의 허용 순서를 전수 탐색한 것이며684는 실제 실행 횟수가 아니다. reader1·peer1, buffer정규화1/2, 입력0/1/3/5, 용량1/2/3/5에서 quota/open/read/update/close/hexdigest 오류를 검사했다. 파일이 유한·불변이고 readinto가 유효한 길이/EOF를 돌려주며 hash가 view를 보관하지 않는다고 가정한다. 유한 단계에 실행 기회가 주어진다는 weak fairness를 사용한다. close 상태는 파일 context 종료 시도를 뜻하며 OS 핸들 복구 성공의 증명이 아니다. 반복·복합 오류 전체, 외부 파일 변경, OOM/강제 중단, CSV parser·반환 hex/초기 문자열·hash 내부 객체·RSS·서비스 전체는 범위 밖이다.

주 담당자가 모델과 **12개 반례의 모든 표시 상태 및 마지막 반복 상태**를 읽었다. 원래 무예약 읽기 속성 위반은 native에서 **reproduced**이며, 모델에 심은12개 반례의 정확한 상태는 모두 **model-only**다. #5/#6은 같은 종류의 예약 누락/통째 읽기를 표현하지만 원래 Python의 정확한 상태를 복원한 것은 아니다. [원문·소스 대응·범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-source-hash-tla-agent-findings.md), [전체 반례](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-source-hash-tla-agent-negative-all-r1.log)를 보존했다.

초기 모델의 구문 오류와 정상 종단 stutter 누락은 model-only 표현 오류였다. 실패 로그를 보존하고 정상 종단의 자기 전이만 추가했으며 속성을 약화하지 않았다. 최종 EOF 정규화 후 주 담당자가 다시 검사했다. 대상 분석 예산12분에서 검사 자체는 끝났고 보조 담당자의 보고 저장은 약5초 초과했음을 기록한다. 각 checker 호출은60초 이내였다.

재현 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/InitialFactHashWorkspace.matrix
# SUMMARY 13 of 13 runs passed, 8 of 8 reach checks passed, 684 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/InitialFactHashWorkspace.mutations
# SUMMARY 12 of 12 mutations detected
```

CHECK: 제품 변경은 helper5개와 서비스3개 함수 범위로 한정됐고 초기 payload 표현식은 그대로다. 보안·영속성·예외 처리·원본 보존을 재검토했으며 사용자 AGENTS.md·별도 감사 문서·보호 stash는 보존했다. ACT: **7.2 in-progress 유지**. [다음 코드 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r7.json)의 설정 fingerprint·최초 새 문자열/공유 문자열·런타임 provenance 비용을 확인한다. 7.3 parser/index/객체/RSS와7.4접수 전 지연은 별도다. 전체 health·설치본·VM/서버·백업·원격 쓰기는 수행하지 않았다.

## 7.2 진행 — 설정 지문 JSON 사본의 선예약

기준 HEAD `8daebcb03f85cb8df059e06d2b68eb0df649cd47`에서 설정 canonical hash와 runtime fingerprint는 JSON·UTF8를 기존 CSV 예약 전에 만들었다. 실제 sidecar의 64MiB 예산을 채운 RED에서 두 aggregate dumps를 확인했다(**1개·0.109초·exit1**, `settings fingerprint rendered before workspace admission`). 개발 시험 재현이며 서버 사고 판정은 아니다.

[설정 지문 생성](../../backend/FacilityData/spot_config_provenance.py#L159)에 선택적인 예약 콜백·한도를 연결하고, [CSV 호출부](../../backend/FacilityData/repository.py#L1482)에서 기존 공유 예산을 전달한다. [사전 계산](../../backend/FacilityData/persistence_payload.py#L94)은 `ensure_ascii=True`를 명시한 경우만 기존 canonical ASCII escape 길이를 센다. 기본값 false의 기존 호출 계약은 유지한다. default separator 길이는 compact canonical보다 작지 않으며 문자열과 UTF8 내용 두 사본을 예약한다. 성공/일반 오류에서 owned 지역 참조를 비운 뒤 반환한다. 원래 입력 문자열은 공유하며 새 사본으로 중복 청구하지 않는다. ConfigParser·정규화·민감 필드 제외·승인 판정식은 변경하지 않았다.

### 실제 검사와 남은 타입 검사

- GREEN: 원래 재현 **1개·0.213초·exit0**. 예산 거절은 render 이전, 원본 CSV/설정 보존·metadata manual pending 유지. 성공 시 독립 canonical SHA256과 일치한다.
- 경계 회귀 최초12개 중 DEL `U+007F`와 이를 포함한 중첩 payload에서6 subcase 실패: 사전 계산3, 실제8. 새 ASCII 분기의 `>0x7F`를 `>=0x7F`로 고쳤고 원래 실패 로그는 유지했다. 수정 뒤 **12개·0.264초·exit0**. 이는 같은 수정 단위의 회귀에서 발견한 구현 오류다.
- render/encode/hash 오류 시 본문·바이트 지역 참조를 예약 반환 전에 비우는 검사, 원문 공유, 한도-1 거절을 확인했다. 실제 CSV 연계 오류 검사 **1개·0.415초·exit0**는 접수2행 저장·예약0·필수 metadata 미완료·정상 종료 거절을 확인했다.
- 최종 관련 **7개 전체 모듈+10개 호출자 시험377개·0 skip·433.263초·exit0**. Ruff exit0, 프로젝트 Mypy14소스 exit0. 기존 Starlette 경고와 의도적 저장/종료 오류 로그는 전체 보존했다. 전체 health는 실행하지 않았다.
- 설정 지문 파일을 별도 직접 검사한 Mypy는 `parser.optionxform = str`의 method-assign/assignment **기존2오류·exit1**이다. 기준 커밋 원문도 동일2오류·exit1로 대조했다. 이번 함수 변경으로 추가된 오류라고 주장하지 않으며, 해당 추가 검사를 PASS로 처리하지 않는다. 기존14소스 검사와 구분하고 최종 영향 파일 검사에 남긴다.

[최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-config-hash-verification-r1.json)에 실제 명령·로그·종료 코드·전후 소스 hash·원래 실패·보호 파일을 연결했다. 제품 AST 변경은 prepare_json_payload, 설정 지문 관련3함수, 서비스 호출1함수뿐이다.

### 위험 평가·형식 검증

AGENTS.md에 추가된43줄의 Risk-Based Formal Verification을 재확인했다. 자원 예약·설정 지문 사본 수명을 고위험 대상으로 골랐다. Count·공정 상태·sentinel 의미·캐시/TTL·권한·네트워크·비밀 공개는 변경하지 않았다. 기존 도구 READY 확인 후 설치 없이 사용했고, 타깃별12분 예산 안에 완료했다(TLA10분49초, Lean11분29초). 각 checker에는60초 제한을 뒀다.

| 대상 | 의미와 주 담당자 최종 결과 |
|---|---|
| [ConfigFingerprintWorkspace](../../tla/ConfigFingerprintWorkspace.tla) | 작은 상태의 허용 순서에서 예약 전 render 금지, 살아 있는 두 사본의 예약 유지, 한 번 반환·peer 비용 보존·실패 후 성공 금지를 확인. **12/12 설정·8/8 도달·280상태**, [의도적 오류](../../tla/ConfigFingerprintWorkspace.mutations) **10/10 탐지**, exit0 |
| [ConfigFingerprintAsciiSize](../../lean/Model/ConfigFingerprintAsciiSize.lean) | 명시한 escape layout 아래 모든 유한 문자열 크기와 조건부 두 ASCII 사본 범위를 **6개 정리로 증명**. 최종 전체 Lean 프로젝트 **123선언·미완성 증명0·추가 공리0**, [의도적 오류](../../lean/Model/ConfigFingerprintAsciiSize.mutations) **10/10 탐지**, exit0 |

TLC의280은 실제 실행 수가 아닌 상태 탐색 수다. caller1/peer1, 정규화 measured1/3/5·actual1/2/5·용량0/1/2/3/5/6/12, quota/preflight/render/encode/hash 오류를 검사했다. 입력 불변·유한 연산·일반 Exception이 finally로 도달·mutex에 실행 기회가 주어짐을 가정한다. peer가 보유한 credit을 종단에서 유지하는 것은 누출 판정이 아니다. source 읽기/파싱·반환 hex·임의 callback·OOM/BaseException·라이브러리 내부 할당·전체 게시 프로토콜은 제외한다. 주 담당자가10개 반례의 모든 표시 상태를 읽었다. 예약 전 render는 native에서 **reproduced**이고 #5는 그 위반 종류의 작은 추상화다. 나머지 심은 반례는 **model-only**다. [전체 대응·가정](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/config-hash-tla-agent-findings.md).

Lean은 Python 비음수 임의 크기 정수와 Nat을 대응한다. source 순서의 control rebate 차감, quote/backslash, DEL/BMP/surrogate/nonBMP를 다루며142개 문자 경계·32개 문자열 유한 탐색도 보존했다. 주 담당자의 [native unittest 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/test_config_hash_differential.py)는 **32/32 벡터**, 실제 JSON·예약·SHA에 모두 일치했다(exit0). 최종 전체 검사 출력의 벡터도 native 입력과 같음을 확인했다. DEL 변이는 실제 중간 코드 오류와 대응(`reproduced`), 나머지는 model-only다. container/punctuation/scalar의 정확성과 compact≤preflight는 명시한 가정이며 전체 JSON encoder·SHA·GC/RSS 증명이 아니다. [정리·동결 기록·범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/config-hash-lean-agent-findings.md).

재현 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/ConfigFingerprintWorkspace.matrix
# SUMMARY 12 of 12 runs passed, 8 of 8 reach checks passed, 280 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/ConfigFingerprintWorkspace.mutations
# SUMMARY 10 of 10 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 123 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/ConfigFingerprintAsciiSize.mutations
# SUMMARY 10 of 10 mutations detected
```

CHECK: 본 단위의 제한된 경계 수정·회귀 검산을 마쳤으며 사용자 AGENTS.md·별도 감사 문서·보호 stash를 보존했다. ACT: **7.2 in-progress 유지**. 다음은 [설정 원문·decode·parser/정규화 문자열과 최초 source 수명](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r8.json)이다. 이번 JSON 사본 예약만으로 그 앞선 원문/파싱 비용을 완료 처리하지 않는다. 7.3 객체/RSS·7.4 지연, 전체 health·새 설치본·VM/서버·원격 반영은 별도 남은 단계다.

## 7.2 진행 — 설정 원문 읽기·decode 내용의 선예약 (2026-10-30)

기준 HEAD `f81cb3cec575f73e2cd256224c451aa3c58bc7f8`에서 JSON 예약 전에 CONFIG_PATH를 통째로 읽었다. 실제 CSV 서비스에 64MiB 기존 예약을 채운 RED는 **1개·0.152초·exit1**이며 `settings source read before workspace admission`과 읽기 당시67108864를 확인했다. 개발 시험에서 **reproduced**이며 운영 서버 사고 판정은 아니다.

[설정 해시 함수](../../backend/FacilityData/spot_config_provenance.py#L72)만 변경했다. callback이 있는 CSV 경로는 stat 크기n에 대해 **5×(n+1)**을 먼저 예약한다. unbuffered `read(n+1)`의 원문과 최대4바이트/문자의 decoded 내용을 포함하는 보수적 상한이다. 반환 길이가n과 다르면 decode 전에 거절하며, source와 기존 JSON 예약을 동시에 유지한다. finally에서 raw/text를 비운 뒤 ExitStack으로 source credit을 돌려준다. stat/open/read/close의 OSError·인코딩/파서 오류는 기존 blank-hash 계약을 유지한다. 크기 불일치·예산 거절·후속 hash 오류는 전파돼 필수 metadata를 미완료로 남긴다. callback이 없는 기존 분석 호출의 내용 처리·정규화·민감 필드 제외·승인 판정은 그대로다.

### 실제 검사

- GREEN **1개·0.097초·exit0**: 예산이 가득 차면 파일 열기 전 거절, CSV/설정 보존, metadata manual pending·예약 반환. 여유가 있으면 독립 SHA256과 일치한다.
- 경계 **13개·0.267초·exit0**, 추가 연계 **13개·0.248초·exit0**: 빈/잘못된 파일, UTF8/BOM/cp949/euc-kr, source 한도-1 거절 및 정확한 한도, open/read/close/hash 오류, grow/shrink 읽기 상한과 source 참조 정리를 확인했다. 실제 파일이 stat 후 늘어나는 연계 시험에서도 접수한 CSV2행 저장·미저장 이벤트0·예약0·필수 metadata 미완료·정상 종료 거절이었다. 추가 검사는 수정 후 회귀이며 별도 RED로 세지 않는다.
- 최종 **7개 전체 모듈+10개 호출자 시험381개·0 skip·440.930초·exit0**. Ruff exit0, 기본 Mypy14소스 exit0. 직접 설정 지문 Mypy는 기존 optionxform=str 오류2개·exit1이며 이전 검사 메시지와 일치한다. 의도적 저장/종료 오류 로그와 Starlette 경고도 보존했다. F01은 이번 선택 시험에 없으며 보유 파일/hash는 재확인했다.

[최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-source-verification-r1.json)에 명령·전후 소스 hash·전체 로그·exit·한계를 연결했다. AST 비교에서 제품 함수 변경은 compute_settings_file_sha256 하나다. 기존 예약 mutex, 장비 설정, Count·공정 상태·sentinel 의미·캐시/TTL·권한·네트워크·비밀 노출 경로는 바꾸지 않았다.

### 위험 평가와 독립 재검사

source와 nested JSON의 중첩 소유권·오류 정리, 읽기 상한 산식을 고위험으로 골랐다. 기존 TLC/Lean 도구 READY를 확인했으며 설치 없이 실행했다. 타깃당12분, checker당60초로 제한했다. TLA는10분17초 이내, Lean 모델·검사는 예산 안에 끝났으나 상세 보고서 작성은29초 초과했음을 기록한다.

| 대상 | 주 담당자가 최종 파일로 확인한 결과 |
|---|---|
| [SettingsSourceWorkspace](../../tla/SettingsSourceWorkspace.tla) | 예약 전 열기 금지·bounded read·크기 변경 후 decode 금지·중첩 사본 수명·peer 비용·정리 후 한 번 반환·실패 분류. **21/21 설정·15/15 도달·879상태**, [의도적 오류](../../tla/SettingsSourceWorkspace.mutations) **11/11 탐지**, 각각 exit0 |
| [SettingsSourceBudget](../../lean/Model/SettingsSourceBudget.lean) | 명시한 decoder/폭 가정 아래 read n+1·5(n+1) source 범위·정확한 크기 판정·독립 hash 합산의 **4개 정리**. 전체 Lean 프로젝트 **167선언·미완성 증명0·추가 공리0**, [의도적 오류](../../lean/Model/SettingsSourceBudget.mutations) **9/9 탐지**, 각각 exit0 |

TLC는 caller1/peer1, n0/1/3/5, 반환 길이0..n+1, 폭1/2/4, base-full·peer 경쟁·각 단계 오류의 작은 상태 순서를 탐색했다.879는 실제 앱 실행 횟수가 아니다. 원문≤n+1, 문자인자≤원문, 폭≤4 및 실행 기회가 있는 유한 작업(weak fairness)을 가정한다. 모델은 일반 예외가 finally에 도달한다고 가정하며 OS close 성공·임의 traceback 보관·OOM/BaseException·parser/정규화·내부 allocator·같은 크기의 파일 교체·전체 metadata 게시를 증명하지 않는다. [소스 대응·원래 반례](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/settings-source-tla-agent-findings.md)를 보존했다. 주 담당자는11개 반례의 모든 상태를 field delta로 읽었다. 최초 delta 추출r1은 scalar 줄을 빠뜨려 사용하지 않았고, 모든 할당 수를 대조한 [r2](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-source-negative-deltas-r2.txt)로 재확인했다. #5는 native 무예약 읽기의 위반 종류에 대응하며 나머지는 model-only다.

Lean은 비음수 Python 임의 크기 정수와 Nat을 대응하며, decoder 구현을 증명한 것은 아니다. 1,218개 유한 입력 검사와 증명 전에 동결한 정의/정리도 보존했다. [native unittest](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/test_settings_source_differential.py) **1개·0.006초·exit0**에서16개 예약량·read 인자가 일치했다. 그중14개는 실제 길이 판정과 생성 문자열 내용 비용도 대조했다.2^64 입력2개는 할당 없이 호출 인자만 관찰했으며 해당 크기의 OS 읽기·문자열·크기 검사를 실행했다고 주장하지 않는다. 최종 Lean 출력과 native 입력16개가 같음을 확인했다. [가정·동결·변이별 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/settings-source-lean-agent-findings.md)의 산술 변이9개는 모두 model-only다.

재현 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SettingsSourceWorkspace.matrix
# SUMMARY 21 of 21 runs passed, 15 of 15 reach checks passed, 879 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SettingsSourceWorkspace.mutations
# SUMMARY 11 of 11 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 167 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/SettingsSourceBudget.mutations
# SUMMARY 9 of 9 mutations detected
```

CHECK: 이번 source 두 사본 경계를 검증했고 사용자 AGENTS.md·별도 감사 문서·보호 stash를 보존했다. ACT: **7.2 in-progress 유지**. [다음 코드 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r9.json)의 parser/정규화 문자열, 최초 새/공유 문자열·provenance 보조 비용이 남았다. 7.3 객체/RSS·7.4지연과 전체 health·새 설치본·VM/서버·배포·백업·원격 쓰기는 이번 완료 범위가 아니다.

## 7.2 진행 — DEFAULT 공유 정규화와 별도 작업 공간 (2026-10-30)

기준 HEAD `a3ef5bc96ca5b900d6bc22870e6da5ddc1165c0a`에서 긴 DEFAULT 키를 100개 섹션이 상속하면 정규화된 문자열 내용211,705바이트가 source 예약17,645바이트를 넘었다. [실제 재현 시험](../../backend/tests/test_spot_config_provenance.py#L154)의 RED는1개·0.022초·exit1, 수정 후 GREEN은1개·0.019초·exit0이다. 개발 재현(`reproduced`)이며 운영 서버 사건으로 해석하지 않는다.

[설정 해시 함수](../../backend/FacilityData/spot_config_provenance.py#L73)는 정규화 전에 **28×decoded 본문 문자 수**를 별도 예약한다. 원래 입력이 같은 section/key의 sort-casefold·strip-casefold, value의 strip 결과를 캐시에 한 번 보관하고 DEFAULT 상속과 canonical 객체는 이를 공유한다. 기존 정렬·충돌 시 덮어쓰기·민감 항목 제외·해시 의미를 유지했다. 일반 후속 오류에서는 종료된 traceback frame의 분리된 참조를 비우고, 현재 frame의 캐시·canonical·loop 참조를 비운 뒤 역순으로 예약을 반환한다. 장비 설정/운영 파일은 변경하지 않았다.

**산식과 한계:** 고유 section/key 문자 합K와 고유 value 문자 합V가 decoded 원문M 이하이고, casefold는 문자당 최대3개·문자 폭은 최대4바이트라 가정한다. key의 두 fold 결과와 strip 임시 사본은28K, value는4V 이하이므로28M으로 덮는다. 이는 보수적인 예약 상한이며 실제 RSS가 아니다. 파서의 retained fields·StringIO·내부 임시 자료는 아직 별도 검토 대상이다. 캐시 컨테이너/allocator/RSS, 임의 exception args나 외부 보관, OOM/BaseException, 같은 크기 파일 교체와 전체 시작/종료 프로토콜까지 증명하지 않았다.

| 검사 | 최종 근거 |
|---|---|
| 실제 Python | 관련7개 전체 모듈+10개 호출자 **383개·0 skip·433.968초·exit0**. 별도 설정 경계14개·0.154초·exit0에서 Unicode/DEFAULT/여러 줄·이름 충돌·비밀 제외·예약 거절·저장한 hash 예외의 frame 정리를 확인했다. |
| 정적 검사 | Ruff·기본 Mypy14소스 exit0. 설정 지문 직접 Mypy는 기존 optionxform=str 오류2개·exit1로 남았으며 이전 메시지와 일치한다. |
| [SettingsNormalizationWorkspace](../../tla/SettingsNormalizationWorkspace.tla) | 주 담당자 재실행 **18/18 설정·15/15 도달·1,323상태**, [오류 변이](../../tla/SettingsNormalizationWorkspace.mutations) **12/12 탐지**, 각각 exit0. 단일 caller/peer, key0/1/3/5·반복1/3·한도 경계·일반 오류·약한 공정성 가정의 작은 상태 검사다. |
| [SettingsNormalizationBudget](../../lean/Model/SettingsNormalizationBudget.lean) | 위 가정 아래 모든 Nat 크기에 **5개 정리**. 전체 프로젝트 **221선언·미완성 증명0·추가 공리0**, [변이](../../lean/Model/SettingsNormalizationBudget.mutations) **9/9 탐지**, 각각 exit0. 유한 최대 확장 slice2,700개/유효875개도 검사했다. |

원래 실패와 독립 검사 로그는 [최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-normalization-verification-r1.json)에 소스 hash·명령·exit와 연결했다. AST상 제품 함수 변경은 compute_settings_file_sha256 하나다. 회귀 로그의 의도적 저장/종료 오류 및 기존 Starlette 경고를 보존한다. F01은 이번 선택 검사 대상이 아니며 보유 hash만 재확인했다.

실제 INI20개에서 parser 고유 문자 합과 공유 참조를 제외한 새 정규화 내용이 예약 이하임을 확인했다. 현재 Python3.12.6/Unicode15.0.0의1,114,112 codepoint를 순회해 casefold 최대3도 확인했다. [보조 검사 r2](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/test_settings_normalization_native_r2.py)는1개·0.513초·exit0이다. 최초 r1은 Windows write_text의 CRLF 변환을 기대 길이에서 빠뜨려 실패했으며, LF를 명시한 입력으로 고쳤다. 제품 변경 없이 이전 로그를 보존했다.

[벡터 검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/test_settings_normalization_vectors.py)1개·0.050초·exit0: 최종 Lean 출력 중 실제 입력10개의 예약 callback 값이 일치한다. 2^64 한 건과 합성 footprint13건은 Python 정수 산술 대조뿐이며 실제 거대 할당/파서 실행을 주장하지 않는다. 실제 새 문자열 계측20개와 별도 근거다. 자세한 가정·동결·변이 분류는 [Lean 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/settings-normalization-lean-agent-findings.md), [TLA 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/settings-normalization-tla-agent-findings.md)에 둔다. 주 담당자는 모든 음성 trace를 검산된 field delta로 읽었다. delta r1의 마지막 stutter 표기 문제는 r2로 정정하고 원문을 보존했다. 각 분리된 변이는 model-only이며 native RED 전체만 reproduced다. 각 모델 준비·검사·보고는12분 안에 끝났고, checker당60초 제한을 지켰다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SettingsNormalizationWorkspace.matrix
# SUMMARY 18 of 18 runs passed, 15 of 15 reach checks passed, 1323 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SettingsNormalizationWorkspace.mutations
# SUMMARY 12 of 12 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 221 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/SettingsNormalizationBudget.mutations
# SUMMARY 9 of 9 mutations detected
```

CHECK: 이 정규화 경계의 수정·회귀를 검산했으며 사용자 AGENTS.md·별도 감사 문서·보호 stash를 보존한다. ACT: **7.2 in-progress 유지**. [다음 코드 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r10.json)의 parser/StringIO와 최초 새/공유 문자열·runtime provenance가 남았다. 전체 health·새 설치본·VM/서버·배포·백업·원격 쓰기는 실행하지 않았다.

## 7.2 진행 — 파서 내용과 스트림의 명시적 정리 (2026-10-30)

[AGENTS.md](../../AGENTS.md)의 추가된 Risk-Based Formal Verification 절을 다시 읽었다. 위험 평가·도구 준비 확인·가정/범위/시간 제한·의도적 오류 검사·반례 분류·native 회귀 유지·한정된 완료 보고를 이번 변경에 적용했다. 사용자 지침 파일 자체는 수정하거나 이번 커밋에 넣지 않는다.

기준 HEAD `1cca0b284dc19cdf63ced51e8209d68c29166db3`에서 [실제 재현 시험](../../backend/tests/test_spot_config_provenance.py#L78)은 자동 순환 참조 수거를 끈 상태로 해시를 계산했다. 결과 해시는 맞았지만 source 예약 반환 뒤 ConfigParser가 설정 문자열 내용 **6,017바이트**를 계속 보관했다. RED는 1개·0.013초·exit1, 최소 수정 GREEN은 1개·0.008초·exit0이다. 개발 코드에서 재현한 `reproduced`이며 운영 서버에서 관측한 장애가 아니다. parser와 SectionProxy 사이 순환 참조 때문에 지역 변수 소멸만으로 내용 정리가 보장되지 않았다.

[수정 함수](../../backend/FacilityData/spot_config_provenance.py#L74)는 StringIO를 직접 소유해 `with` 종료 때 닫고, 잡힌 파싱 오류의 완료된 프레임을 비운다. 마지막에는 `parser.clear()`로 섹션을 제거하고 `parser[parser.default_section].clear()`로 DEFAULT를 별도 제거한 뒤 지역 참조를 해제한다. source 예약 반환보다 먼저 처리한다. Python의 전체 GC를 강제로 실행하지 않으며 해시 정규화·민감 항목 제외·빈 해시/오류 전파 의미는 유지한다. 기존 source/정규화/JSON 예약 산식은 변경하지 않았다.

### 실제 코드 검사

- 설정 모듈 경계 16개·0.230초·exit0. 추가 회귀는 예산 callback 유무, 빈 파일·DEFAULT-only·정상·부분 파싱 실패·중복 option/section·정규화 예약 거절·hash 오류의 **51회 조합**을 실제 ConfigParser로 실행한다. GC를 끈 채 실제 파서와 스트림을 관찰하며 정상 해시, 원본 불변, source 반환 전 정리, 일반 오류를 저장한 경우의 지역 참조 정리를 확인한다. 이 추가 검사는 GREEN 뒤 회귀이며 별도 RED로 세지 않는다.
- 첫 정적 검사에서 새 `defaults().clear()` 호출에 타입 오류 1개가 나왔다. 공개 mutable SectionProxy 경로로 수정했다. 당시 전체 회귀 r1은 중단해 **NOT VERIFIED**로 보존했다. 최종 제품으로 다시 실행한 r2는 **7개 전체 모듈+10개 호출자 385개·0 skip·433.493초·exit0**이다. 최종 385개에 위 16개가 포함되므로 성공 횟수를 합산하지 않는다.
- Ruff·프로젝트 기본 Mypy(14소스)는 exit0. 설정 지문 파일 직접 Mypy는 기존 `optionxform=str` 오류 2개·exit1로 남았으며 이전 정규화 검사와 메시지가 같다. 전체 health나 새 설치본 검증을 대신하지 않는다.

명령·전체 로그·실행 전후 소스 hash·기존 실패·F01 보유 hash·보호 상태는 [최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-parser-lifetime-verification-r1.json)에 연결했다. 회귀 로그의 의도적 저장/종료 오류와 기존 Starlette 경고는 보존한다. AST상 제품 함수 변경은 compute_settings_file_sha256 하나다. 큐/잠금·영속 파일·Count·공정 상태·sentinel·캐시/TTL·권한·네트워크를 변경하지 않았고 비밀을 새로 출력하지 않는다. F01은 이번 선택 시험에 없으며 최종 전체 검사 때 사용할 보유 자료를 재검산했다.

### 위험 평가와 상태 모델

위험 대상은 **일반 성공/실패 후 살아있는 자료의 소유권과 예약 반환 순서**다. callback을 반복하는 경로에서 GC를 기다리는 동안 내용이 예약 밖에 남을 수 있어 높은 위험으로 평가했다. [실행 전 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-parser-lifetime-plan-r1.md)를 정하고 기존 TLC READY·exit0를 확인했다. 새 산식을 도입하지 않아 이번에는 별도 Lean 증명을 추가하지 않았다. 전체 모델 작업 12분·checker당60초 한도이며 모델 최종 검사는 7분3초 안에 끝났다. 설치나 환경 변경은 하지 않았다.

| 모델 | 주 담당자가 최종 파일로 재실행한 결과 |
|---|---|
| [SettingsParserLifetime](../../tla/SettingsParserLifetime.tla) | DEFAULT/section·StringIO·완료된 오류 프레임·지역 참조 정리 후 source 반환, 자식부터 한 번씩 반환, 빈 결과/오류 전파 보존. **17/17 설정·18/18 도달·239상태**, [의도적 오류](../../tla/SettingsParserLifetime.mutations) **12/12 탐지**, 모두 exit0. |

TLC는 단일 동기 caller, DEFAULT/section 수 0·1·3·5, 입력 유무, 조기 실패·부분 파싱·정규화 거절·후속 오류를 작은 상태로 탐색했다.239는 실제 앱 실행 횟수가 아니다. source와 자식 예약은 소유권 표식이며 바이트 비용을 모델링하지 않는다. stock ConfigParser와 StringIO.close·공개 cleanup이 정상 완료되고 일반 Exception이 finally로 들어오며 실행 가능한 작업이 진행된다는 약한 공정성을 가정한다. 파서/StringIO **할당 전 예약은 아직 미완료**, 내부/객체 할당·RSS, 임의 외부 참조·예외 인수, OOM/BaseException, 전체 서비스 정확성은 범위 밖이다.

주 담당자는 [12개 반례의 전체 상태 변경](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-parser-negative-deltas-r1.txt)을 읽고 각 record의19개 필드가 누락되지 않았음을 검산했다. DEFAULT·section 정리 누락은 source 반환 뒤 상태20, 스트림 종료 누락도 상태20, 파싱 오류 프레임 누락은 상태15, 후속 오류 프레임 누락은 상태21, 조기 반환/중복 반환/정리 중단/오류 삼킴도 해당 속성이 탐지한다. 개별 변이는 모두 `model-only`; 실제 Python의 원래 RED를 별도 `reproduced`로 기록한다. 의도적 오류를 모델에 넣어 검사 실패를 확인한 것이며 실제 코드에 그 오류를 추가한 것은 아니다.

초기 모델의 토큰 공백 오류(matrix-r1), IF 괄호 누락에 따른 평가 오류 5경로(matrix-r2)와 첫 변이 미판정은 모델 표현 오류로 보존했다. 가정이나 속성을 약화하지 않고 표현을 고친 뒤 최종 검사를 독립 재실행했다. 모든 초기/최종 로그는 같은 증거 폴더의 `parser-lifetime-tla-agent-*` 파일에 둔다.

재검사 명령(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SettingsParserLifetime.matrix
# SUMMARY 17 of 17 runs passed, 18 of 18 reach checks passed, 239 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SettingsParserLifetime.mutations
# SUMMARY 12 of 12 mutations detected
```

CHECK: 이 내용 정리 경계는 수정·회귀·한정 모델 검산을 마쳤다. ACT: **7.2 in-progress 유지**. [다음 코드 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r11.json)의 parser/StringIO 할당 전 예약, 최초 새/공유 문자열, 런타임 provenance 비용이 남았다. U01·U02·U03·U07 및7.1 완료, 하위 단계21완료/1진행/23대기와 별도 A01 상태는 바꾸지 않는다. 사용자 AGENTS.md·별도 감사 문서·보호 stash와 기존 운영 자료를 보존했다. 서버·VM·배포·백업·원격 쓰기는 실행하지 않았다.

## 2026-10-30 — 7.2 설정 파서 내용의 생성 전 예약

PLAN: 기준 HEAD `c6b871c0308f42f17031b81ce81d54244f152f3f`에서 파서 생성이 source 예약만으로 진행되는 경계를 고쳤다. [실행 전 위험·범위·시간 계획](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-parser-budget-plan-r1.md)에 따라 소유권/거절/반환 순서는 TLA+/TLC, 분리 가능한 예약 산식은 Lean으로 확인했다. 새 AGENTS.md의 위험 기반 형식 검증을 적용했으며 도구 READY를 확인했다. 모델당12분·checker당60초 한도, 설치·환경 변경 없음. 일반 TDD 사전 설명에는 행동을 적었지만 정확한 시험명/assert 문구가 빠진 절차 편차를 원래 계획 기록에 보존했다.

DO: [compute_settings_file_sha256](../../backend/FacilityData/spot_config_provenance.py#L135)에서 파서·StringIO·진단 문자열 용량을 생성 전에 예약한다. 본문 문자 수 M, LF수+1=L, L의 십진 자리수 d에 대해 D=128+10M+(d+14)L, P=48M+16D다. source·정규화·JSON 예약과 독립적으로 중첩되며 파서/오류 프레임 정리까지 유지한다. P를 실제 RSS나 공유 참조별 정확한 사용량으로 표시하지 않는다. 일반 오류·해시 호환·원문 보존 계약을 유지했다.

| 실제 검사 | 결과 |
|---|---|
| `test_settings_parser_admission_precedes_parsing` | 이전 구현은 source280바이트만 예약한 상태에서 `_read` 시작, RED exit1. 수정 후 입장 거절 시 파싱0회, 충분한 예산에서는 독립 canonical hash 일치, GREEN exit0. |
| 설정 provenance 모듈 | 18개 exit0. 빈/DEFAULT·큰 ASCII/Unicode·여러 오류 줄·중복 옵션/섹션·부분 오류 뒤 중복 입력, P/P-1, 원문 불변과 예약 반환 검사. 최초8오류는 생성 중인 파서의 미생성 필드를 관찰한 시험 코드 오류이며 로그를 보존했다. |
| CSV 실제 callback 압력 시험 | source만 들어갈 여유에서 parser 생성0회, CSV 원문 보존·metadata 복구 대기·기존 점유 유지/해제 확인, exit0. 이미 접수된 전체 큐 행 검증이라는 확대 해석은 하지 않는다. |
| Lean→Python 대조 | 실제 본문19개 × P-1/P/P+1=57경계, 2^64 산술 전용1개, repr 전체 codepoint1,114,112개 검사, 2tests exit0. 최종 부모 Lean 출력과 입력 JSON20개 완전 일치. |
| 최종 관련 회귀 | 7개 전체 모듈+10개 선택 호출자 시험, **388개·0 skip·433.077초·exit0**. |
| 정적 검사 | Ruff exit0, 프로젝트 Mypy14소스 exit0. 추가 provenance 직접 Mypy는 기존 `optionxform=str` 오류2개·exit1 그대로이며 최종 영향 파일 점검에 남김. |

첫388개 회귀는 `test_csv_evidence_retry_preserves_written_rows(v2=True)`에서 34,456 != 0으로 실패했다. 별도 계측에서 CSV source0·decoded{}·pending event0 상태와 `_check_csv_sidecar_if_due`의 정상 예약34,456바이트가 겹친 동일 실패를 재현했다(3회 중2회). 종료 후3회 모두 전체 잔량0이었다. 최초 진입 시점 관찰은 통과했고 반환 직전 지연을 둔 두 번째 관찰이 경쟁을 드러냈으며 두 기록 모두 보존했다. 시험은 실행 중 행 소유 source/decoded 예약과 종료 후 전체 잔량0을 따로 확인하도록 고쳤다. 같은 지연 계측3회 통과(13.626초), 원본 CSV·증거 ID/행 hash·과거 실패 유지 검사는 삭제하지 않았다. 제품의 예약 반환 코드는 이 시험 수정 때문에 바꾸지 않았다.

| 형식 검증 | 최종 파일로 주 담당자가 직접 재실행한 결과 |
|---|---|
| [SettingsParserAdmission](../../tla/SettingsParserAdmission.tla) | **20/20설정·16/16도달·347상태**; [음성 대조](../../tla/SettingsParserAdmission.mutations)13/13탐지, 둘 다 exit0. source→parser→정규화→JSON의 생성 전 입장·일반 오류 정리·역순 반환·다른 소유자 점유 보존. |
| [SettingsParserBudget](../../lean/Model/SettingsParserBudget.lean) | 명시된 정상/진단 내용량 가정에서 상한·독립 예약·정확한 거절 경계 정리6개. 대상54선언, 전체 Lean 프로젝트275선언·미완성 증명/추가 공리0·exit0. [음성 대조](../../lean/Model/SettingsParserBudget.mutations)12/12탐지·exit0. 35개크기 조합의 끝점560건은 중복 포함 열거 수이며 고유 상태 수가 아님. |

TLA는 단일 동기 호출과 고정된 외부 점유량, 내용 경계0/1/3/5, 정상·거절·일반 오류/조기 반환을 정규화된 토큰으로 검사했다. mutex 내부 check/add/subtract만 원자 행동으로 추상화했고 동적 다른 호출자 경합은 증명하지 않는다. 정상 stock cleanup과 유한 작업·약한 공정성을 가정한다. [13개 전체 반례의 필드 변경](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-parser-budget-negative-deltas-r1.txt)을 검토하고 상태별21개 record필드와 charged 변경을 검산했다. 변이 자체는 모두 `model-only`; 실제 원래 admission RED와 CSV 시험 경쟁은 별도 `reproduced`다.

Lean은 Python 무제한 비음수 정수를 Nat로 대응한다. 정상 내용≤48M, repr≤10M+2L, message≤D, 진단 내용≤4(repr+3message)를 **가정**한다. 이 가정의 산술 함의는 증명했지만 CPython/C 파서 구현을 증명한 것은 아니다. 실제 Python 줄 경계의 frame/파서/예외 문자열 및 논리적 StringIO 내용 계측은 통과했으나 C 식 평가 중 임시 할당·객체·컨테이너·regex/codec/할당기·RSS는 포함하지 않는다. 일반 예외 외 BaseException/OOM, 임의 외부 별칭/예외 인수 보유, 전체 서비스 정확성은 범위 밖이다. Lean 미사용 매개변수 경고1개와 이전 모델의 deprecation 경고를 보존했다.

재현 명령은 증거 폴더의 `executed-settings-parser-budget-regression-r2.ps1`, `executed-settings-parser-budget-static-r2.ps1` 및 아래와 같다. 모든 최종 로그·exit·실행 전후 소스 hash·이전 실패·보호 상태는 [7.2 파서 예약 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-parser-budget-verification-r1.json)에 결합했다.

```bash
timeout 60s bash /home/user/.local/share/agent-formal-verify/run tlc-matrix <repo>/tla/SettingsParserAdmission.matrix
timeout 60s bash /home/user/.local/share/agent-formal-verify/run mutate <repo>/tla/SettingsParserAdmission.mutations
timeout 60s bash /home/user/.local/share/agent-formal-verify/run lean-check <repo>/lean
timeout 60s bash /home/user/.local/share/agent-formal-verify/run mutate <repo>/lean/Model/SettingsParserBudget.mutations
```

CHECK: 이 생성 전 예약 단위의 코드·native 회귀·한정 모델 검산 완료. ACT: **7.2 in-progress 유지**. [다음 코드 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r12.json)의 최초 새/공유 문자열·런타임 provenance 비용, 별도7.3 객체/RSS와7.4 접수 전 지연이 남았다. 하위21완료/1진행/23대기, 별도A01 상태 불변. AST상 제품 변경은 compute_settings_file_sha256 하나이며 큐/잠금·영속 파일·Count·공정 상태·sentinel 정책·TTL·권한/네트워크 변경 없음. F01은 이번 선택 시험 대상이 아니며 보유 hash를 재확인했다. 사용자 AGENTS.md·감사 문서·보호 stash·기존 운영 자료를 보존했다. 전체 health·설치본·서버/VM·배포·백업·원격 쓰기는 수행하지 않았다.

## 2026-10-30 — 7.2 고정 sentinel 해시의 반복 임시 사본 제거

PLAN: 기준 HEAD `d67dc4537a33533169202ec8cb8cca9fef70423e`에서 `AGENTS.md`를 다시 읽고 새 위험 기반 형식 검증 지침을 적용했다. [실행 전 계획](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-fixed-sentinel-plan-r1.md)은 고정 설명표의 순수 해시 재계산 제거에 한정한다. sentinel 해시의 신원은 중요하지만 새 상태·산술·대기·소유권 전이를 도입하지 않는다. 별도 TLA+/Lean 모델이 추상화할 실제 dictionary→SHA256 일치를 Python에서 직접 검사하는 편이 이 변경의 정확한 속성을 확인한다. 이에 따라 **새 형식 모델은 생략**했고 형식 검증 통과를 주장하지 않는다. 기존 모델 결과는 당시 범위의 기록으로 유지한다.

DO: [고정 상수](../../backend/FacilityData/repository.py#L91)를 사용해 `_spot_temperature_shadow_metadata`의 매 호출 JSON·UTF-8·새 hex 문자열 생성을 없앴다. canonical JSON 758바이트의 SHA256은 `9993c36a5595e2b4b992937d42871a760a602af95ae93585a350c72647b38d18`로 이전과 같다. 입력 설명표 AST와 출력 값·해석 규칙은 변경하지 않았으며 mutable dict/list는 호출마다 독립적이다. 이 상수도 설명표를 수정할 때 함께 갱신해야 하며 회귀 검사가 불일치를 검출한다. 모든 metadata가 할당 없이 만들어진다는 뜻은 아니다.

| 실제 검사 | 결과 |
|---|---|
| `test_fixed_sentinel_digest_reuses_verified_contract_without_rendering` | full-budget 상태의 실제 함수 3회 호출에서 JSON render 3회, 예상 assertion으로 RED exit1(`reproduced`). 수정 후 render0·기존 digest 일치·동일 문자열 참조 공유·다른 호출의 mutable 결과 변경 격리, GREEN exit0. |
| native 의도적 오류 | digest를 0 문자열로 바꾼 경우와 설명표 버전만 바꾼 경우 **2/2 탐지**, runner exit0. 각각 기대한 해시 불일치 assertion으로 실패했다. 실제 파일은 변경하지 않은 메모리 내 시험이며 형식 모델 변이가 아니다. |
| 관련 회귀 | CSV logger·runtime·SPOT observation 전체 3모듈과 계약/호출자 10개, **214개·0 skip·380.857초·exit0**. |
| 정적 검사 | 영향 파일 Ruff·프로젝트 Mypy14소스·`git diff --check` 모두 exit0. |

검사 전체 로그·실행 전후 소스 hash·원래 RED·의도적 오류 결과·보호 상태는 [7.2 고정 sentinel 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-fixed-sentinel-verification-r1.json)에 결합한다. 검사 명령은 증거 폴더의 `executed-fixed-sentinel-checks-r1.ps1 -Kind regression` 및 `-Kind static`, `verify-fixed-sentinel-controls.py`다. RED 실행은 콘솔의 `EXIT=1`과 전체 실패 로그를 보존했으며 별도 runner receipt는 만들지 않았다. 기존 Starlette 경고와 회귀 시험이 주입한 저장 오류 로그는 삭제하지 않았다. 설정 provenance의 기존 직접 Mypy 오류2개는 이 단위에서 재검사하지 않았고 11.2에 남긴다.

CHECK: 이 고정 해시 재사용 단위의 native 검사와 소스 검산을 마쳤다. ACT: **7.2 in-progress 유지**. [다음 코드 대응표 r13](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r13.json)에 최초 시각/경로·설정 스냅샷의 새 문자열과 반환 digest 수명, manifest 반환 문자열, 실행 버전 정보 읽기를 남겼다. 이 경계들은 이번 시험으로 확인된 결함이라고 일괄 단정하지 않는다. 공유 문자열/컨테이너 사본/새 내용은 구분한다. 하위21완료·1진행·23대기와 별도 A01은 유지한다. 사용자 AGENTS.md·별도 감사 문서·보호 stash·F01과 기존 자료를 보존했다. F01 시험, 전체 health, 빌드·설치·서버·VM·배포·백업·원격 쓰기는 수행하지 않았다.

## 2026-10-30 — 7.2 설치본 provenance 읽기와 반환 commit 예약

PLAN: 기준 HEAD `68d6c40490605c4b32ff9e9427a930e0bed7550c`에서 `AGENTS.md`를 다시 읽고 Git 기준과 비교했다. 추가된 위험 기반 형식 검증은 자원 소유권·영속성 등의 위험 평가, 실행 전 속성/가정/경계/시간 기록, 의도적 오류 탐지, 실제 시험과 모델 결과의 구분을 요구한다. 이 규칙 자체가 설치·커밋·배포 승인은 아니다. 기존 U01–U09 실행 승인 범위에서 진행하며 사용자 AGENTS.md는 수정하거나 이번 커밋에 포함하지 않는다. 이번 변경은 부모/자식 예약과 오류 정리 순서가 결합돼 고위험으로 평가했다. [사전 범위·시간 계획](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-bundled-provenance-plan-r1.md)에 따라 기존 TLC·Lean READY/exit0를 확인하고 모델별15분·checker당60초 timeout을 적용했다. 도구 설치는 하지 않았다.

DO: 이전 [read_bundled_git_commit](../../backend/version.py#L108)은 CSV 예산이 가득 찬 상태에서도 `build_provenance.json`을 읽었다. 실제 frozen 호출부에서 이를 재현했다(`reproduced`). 이제 stat 크기 n에 대해 r=n+1, W=13r+512를 열기 전에 예약하고 unbuffered read(r) 후 실제 크기가 n과 다르면 decode하지 않는다. UTF-8·JSON 오류/일반 오류의 완료된 프레임과 raw/text/payload를 정리한 뒤 W를 반환한다. [호출자](../../backend/FacilityData/repository.py#L2222)는 검증된 40자 ASCII commit의 예약을 별도로 보유하고 schema/config에서 공유하며, 사용·완료된 연결 예외 프레임·지역 참조 정리 후 반환한다. None이면 사용하지 않는40을 즉시 반환한다. 복구를 위해 보유하는 직렬화 내용의 기존 예약은 독립적으로 유지한다.

| 실제 검사 | 결과 |
|---|---|
| admission RED→GREEN | `test_bundled_provenance_admission_and_retained_commit`: 기존은 full64MiB에서 읽기1회, `[67108864] != []`·exit1. 수정 후 거절 시 읽기/parse0, 허용 시 기존 commit·CSV·원문 보존, 반환 commit40의 사용 중 예약과 종료 후0 확인. |
| 오류·경계·수명 | 새3시험 exit0. 빈/invalid UTF-8/JSON·잘못된 필드·ASCII/BMP/nonBMP·escape/반복문자열, W-1/W, 공유 예산 거절, 성장/축소·read/close 오류. GC를 끈 후 연결 오류 프레임의 commit 참조와 caller roots 정리를 반환 경계에서 확인했다. |
| Lean→Python | 실제 파일11개 × 한도4경계=44호출, 2^64 산술 전용1개, 2tests exit0. 실제 reader와 `_reserve_csv_output`을 사용했고 최종 부모 Lean 출력12개와 완전 일치. 거대한 파일은 만들지 않았다. |
| 최종 관련 회귀 | 7개 전체 모듈+10개 선택 호출자, **392개·0 skip·445.593초·exit0**. 기존 frozen/dev/build provenance 시험 포함. |
| 정적 검사 | Ruff3파일·프로젝트 Mypy14소스·version 직접 Mypy1소스·diff 검사 exit0. 최초 프로젝트 Mypy의 BaseException 타입1오류는 주석 보완 후 해결; 최초 실패 기록은 보존. |

| 형식 검증 대상 | 주 담당자가 최종 파일로 직접 재실행한 결과 |
|---|---|
| [BundledProvenanceLifetime](../../tla/BundledProvenanceLifetime.tla) | 파일 접근 전 예약, 내용/반환값 참조 정리 후 반환, None 조기 반환, 복구 직렬화 예약 보존: **22/22 설정·14/14 도달·377상태**, [의도적 오류](../../tla/BundledProvenanceLifetime.mutations) **15/15 탐지**, exit0. |
| [BundledProvenanceBudget](../../lean/Model/BundledProvenanceBudget.lean) | 명시한 내용량 가정에서 W·40·다른 소유자 예약의 합과 정확한 한도·크기 gate: **정리8개·대상61선언**, 전체 Lean336선언·미완성 증명/추가 공리0·exit0. [의도적 오류](../../lean/Model/BundledProvenanceBudget.mutations) **12/12 탐지**, exit0. |

TLC는 작은 상태의 모든 모델 전이를 검사했다.377은 실제 프로그램 실행 횟수가 아니다. 부모1·자식1/3/5·직렬화2의 정규화 용량, 단일 동기 caller와 고정된 다른 소유자 점유량, 정상 close/clear_frames/ExitStack 완료, 실행 가능한 동작이 진행된다는 약한 공정성을 가정한다. [전체 반례의 상태 변경](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-bundled-provenance-negative-deltas-r1.txt)을 읽고23개 record필드와 charged 변경을 검산했다. 인위적 변이 자체는 `model-only`이며 예약 없는 읽기는 별도의 실제 RED에서도 재현됐다. 나머지를 현재 제품 결함으로 주장하지 않는다.

Lean은 Python 비음수 무제한 정수를 Nat로 대응한다. raw≤r, decoded≤4r, parsed strings≤4r, parsing/diagnostic margin≤4r+512, 결과≤40이라는 **가정 아래 산술 함의**를 증명한다. n=0..5/128/1024/65536의 끝점432건은 중복 포함 열거 수다. 이 산식은 CPython의 C 파서·객체·컨테이너·codec/allocator·RSS에 대한 증명이 아니다. native 검사는 실제 제어 경계·오류·반환값을 확인했으며 C 내부 순간 최대량까지 측정하지 않았다. 동적인 다른 caller 경합, 임의 외부 별칭/예외 인수 보관, OOM/BaseException, 같은 크기 외부 교체, 전체 서비스 정확성은 이번 범위 밖이다.

초기 TLA IF 괄호 오류, reach 이름 부분 일치 오류, 한 차례 Naturals 조회 오류와 Lean decide 증명 스크립트 오류2회를 원로그로 보존했다. 모델 표현/증명 본문·설정 이름을 고친 뒤 최종 파일로 독립 재검사했고 속성을 완화하지 않았다. Naturals 조회 오류 원인은 미확정이며 이후 단독 실행은 통과했다. 모델 작업은 각각15분 이내였고 timeout은 없었다. 에이전트 Lean 변이의 WSL 포함 wall time62.045초는 timeout 대상 프로세스60초와 구분한다. native 벡터 추가 검사는 계획/행동을 설명했지만 새 시험명·assert를 실행 전에 나열하지 않은 절차 편차가 있었다. 이는 수정 후 대조이며 추가 RED로 세지 않는다.

최종 로그·exit·실행 전후 소스 hash·원래 RED·이전 실패·보호 상태는 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-bundled-provenance-verification-r1.json)에 결합했다. 실제 native 명령은 같은 폴더의 `executed-bundled-provenance-regression-r1.ps1`과 `verify-bundled-provenance-vectors.py`에 있다. 모델 재검사(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/BundledProvenanceLifetime.matrix
# SUMMARY 22 of 22 runs passed, 14 of 14 reach checks passed, 377 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/BundledProvenanceLifetime.mutations
# SUMMARY 15 of 15 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 336 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/BundledProvenanceBudget.mutations
# SUMMARY 12 of 12 mutations detected
```

CHECK: 이 budgeted frozen 읽기/반환값 단위의 코드·관련 회귀·한정 모델 대조 완료. ACT: **7.2 in-progress 유지**. [다음 코드 대응표r14](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r14.json)에 최초 시각/경로·설정 snapshot의 strip/lower·반환 digest·manifest 새 문자열, 개발 환경 Git stdout/stderr와 기본 import/offline 호출 범위를 남겼다. 기본 호출에는 bounded read와 정리 변경이 적용되지만 공유 CSV 총예산 보장을 주장하지 않는다. 7.3 객체/RSS와7.4 접수 전 지연은 별도다. 하위21완료/1진행/23대기 및 별도A01은 유지한다. F01은 보유 hash만 재확인했고 이번 선택 시험에 포함하지 않았다. 사용자 AGENTS.md·별도 감사 문서·보호 stash·원래 증거를 보존했다. 전체 health·빌드/설치·서버/VM·배포·백업·원격 쓰기는 수행하지 않았다.

## 2026-10-30 — 7.2 개발 환경 Git 출력의 제한 읽기와 예약

PLAN: 기준 HEAD `e7f0794636441d5115c61e16e9282668329b1bb3`에서 `AGENTS.md`와 변경 diff를 다시 읽었다. 추가된 위험 기반 형식 검증 정책에 따라 자원 예약·프로세스 종료·파일 정리 순서를 고위험으로 평가했다. [사전 계획](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-dev-provenance-plan-r1.md)에 속성·소스 대응·가정·입력 경계와 모델12분/checker60초 제한을 기록했다. 기존 TLC 준비 완료를 확인했고 도구 설치는 없었다. 고정 `3*(42+1)+512=641` 산식은 실제 한도 경계로 검사하며 이번에 새 Lean 증명은 추가하지 않았다.

DO: [개발 환경 분기](../../backend/version.py#L188)가 전달받은 CSV 예약 인수를 버려 [Git 조회](../../backend/version.py#L56)의 stdout/stderr를 제한 없이 Python 문자열로 모았다. full64MiB 상태에서도 실제 Git2회가 시작되는 것을 재현했다(`reproduced`). 이제641 내용 바이트를 임시 파일/프로세스보다 먼저 예약한다. status stdout은 unbuffered 임시 파일의 길이만 확인하고 읽지 않으며, HEAD는 최대43바이트를 읽어42초과·비ASCII·유효하지 않은40자 SHA를 거절한다. 미사용 stderr는 DEVNULL로 보낸다. 기존 명령별2초 timeout과 None 반환 계약을 유지하며, 핸들·완료된 오류 프레임·raw/text 정리 후 예약을 돌려준다. 반환된 SHA40은 기존 호출자 예약이 계속 소유한다.

| 실제 검사 | 결과 |
|---|---|
| `test_dev_provenance_admission_precedes_git_process` | RED 실제 Git2회로 `2 != 0`·exit1. GREEN 예산 거절 전 실행0, 실제 clean 임시 저장소 SHA·원문 보존, 호출자40 및 최종 잔량0·exit0. |
| `test_dev_provenance_bounded_output_and_cleanup` | HEAD0/39/40/41/42/43·dirty/nonzero/nonASCII/invalid 등11사례, 생성/seek/read/close-after-close/예상 밖 실행기 오류5사례,641/640 및 공유예산 경계. 읽기43·정리 후 반환·부모40 유지 확인. |
| `test_dev_provenance_real_child_timeout_cleanup` | 실제 격리 Python 자식으로2MiB status·stderr와 status/head timeout4조건. stdout 파이프 전체 읽기 없이 종료/닫힌 핸들/예약 반환 확인. 시험 timeout0.2초와 제품2초를 구분한다. |
| 최종 관련 회귀 | 7개 전체 모듈+10개 선택 호출자 **395개·0 skip·435.452초·exit0**. 기존 frozen/dev/build·CSV·정상 종료 검사를 포함하며 전체 health는 아니다. |
| 정적 검사 | 최종 Ruff2파일·프로젝트 Mypy14소스·version 직접 Mypy1소스 exit0. |

첫 회귀395개는 설정 파서 시험1개가 실패했다. 새 Git 예약에서 먼저 거절되어 기대한 설정 원문 읽기까지 도달하지 않은 시험 구성 문제다. 실제로 존재하지 않는 bundled provenance 파일을 사용하는 격리 환경으로 고정해 원래 파서 경계에 도달하도록 했다. 읽기1회·파싱0회·CSV 보존·필수 metadata 미완료 assertion을 유지했고 별도1시험과 최종 회귀로 확인했다. 원래 RED와 첫 회귀 실패 원로그는 보존한다.

두 번째 회귀는 실제 자식 시험의 종료/핸들/예약 assertion 이후 임시 작업 디렉터리 삭제에서 `WinError32`1건으로 실패했다. 잠금의 소유자는 원로그만으로 확정하지 않는다. 파일을 사용하지 않고 출력/대기만 하는 가짜 자식의 cwd를 지속되는 저장소 경로로 고정해 불필요한 디렉터리 삭제 경쟁을 시험에서 분리했다. 해당 경로에 파일 쓰기를 하지 않으며 실제 Git 시험은 여전히 격리 저장소를 사용한다. 종료·핸들·예약 검사는 유지했고 같은4조건을3회 반복해 모두 통과한 뒤 전체 관련 회귀를 다시 실행했다. 원래 실패는 보존하며 제품의 임의 디렉터리 삭제 안전성까지 검증했다고 주장하지 않는다.

| 형식 검증 대상 | 최종 파일을 주 담당자가 독립 재실행한 결과 |
|---|---|
| [DevProvenanceCapture](../../tla/DevProvenanceCapture.tla) | 예약 전 실행 금지, dirty status 뒤 HEAD 금지, 제한 읽기, 정상/오류/timeout 뒤 프로세스·핸들·내용 정리와 정확한 예약 반환: **24/24 설정·15/15 도달·309상태**, exit0. [의도적 오류](../../tla/DevProvenanceCapture.mutations) **14/14 탐지**, exit0. |

TLC는 명시한 작은 모델의 모든 전이를 확인했다.309는 실제 실행 횟수가 아니다. 단일 동기 caller, workspace641의1단위 정규화, 부모40을 포함한 고정 외부 점유량, 원자 예약, 유한한 stdlib kill/wait·close·clear_frames를 가정한다. 실행 가능한 단계가 결국 실행된다는 약한 공정성도 전제한다. HEAD 길이0/39/40/41/42/43/100, 일반 오류와 두 timeout을 포함했다. [14개 전체 반례의 상태 변경](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-dev-provenance-negative-deltas-r1.txt)을 읽고 각 단계를 실제 소스와 대조했다. 변이의 정확한 trace는 `model-only`이며 예약 우회라는 결함 종류만 별도 native RED에서도 재현했다. 다른 인위적 변이를 현재 제품 결함으로 주장하지 않는다.

임시 파일은 원본 백업이 아닌 출력 저장소이며 디스크 byte quota는 없다. Python 내용 예산과 자식 메모리·OS 캐시·경로/객체/할당기·RSS는 별개다. 실제 시험은 자식 종료·핸들 닫힘을 확인했고, 임시 경로 삭제는 Windows stdlib의 delete-on-close 구현을 확인했으며 별도 OS 삭제 assertion으로 검증하지 않았다. 동적 peer 경쟁·손자 프로세스·영구 정지한 kill/wait·close 전 오류의 OS 핸들 회수·BaseException/OOM·임의 callback/별칭·Git status/HEAD 사이 일관 스냅샷은 모델 범위 밖이다. 기본 import/build/offline 호출에도 제한 읽기는 적용되지만 CSV 합산 예약은 없는 호출이다. 전역 선택 SHA40 보유와 객체 비용은7.3 계측과 구분하고, 최초 metadata 경로/시각과 호출자 범위 결정은7.2에 남긴다.

소스 hash·명령·exit·전체 로그·이전 실패·보호 자료는 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-dev-provenance-verification-r1.json)에 결합했다. native 재현 명령은 같은 폴더의 `executed-dev-provenance-regression-r3.ps1`이다. 모델 재검사(`<skill-dir>`는 설치된 formal-verify, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/DevProvenanceCapture.matrix
# SUMMARY 24 of 24 runs passed, 15 of 15 reach checks passed, 309 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/DevProvenanceCapture.mutations
# SUMMARY 14 of 14 mutations detected
```

CHECK: 이 개발 환경 provenance 출력 단위의 회귀·제한 모델 검산 완료. ACT: **7.2 in-progress 유지**. [다음 코드 대응표r15](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-next-lifetime-code-map-r15.json)의 최초 경로/시각·설정 strip/lower·반환 digest·manifest 문자열·기본 호출 범위를 이어서 점검한다. 하위21완료·1진행·23대기, 별도A01 불변. 전체 health·F01 시험·빌드/설치·서버/VM·배포·백업·원격 쓰기는 수행하지 않았다. 사용자 AGENTS.md·별도 감사 문서·보호 stash·F01 원본을 보존했다.

## 7.2 추가 — 반환된 설정 스냅샷 내용의 예약 수명 (2026-10-30)

PLAN: 현재 HEAD `4e304f23ba9d351f632793160ff3a19e1e94fe7c`와 Task Master `get_task(7.2)`/`next_task`를 다시 확인했다. 사용자 변경 `AGENTS.md`의 Risk-Based Formal Verification 43줄을 읽고 자원 소유권을 고위험으로 평가했다. [사전 계획·범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-snapshot-lifetime-plan-r1.md)에 생성 전 예약, helper 반환 이후 수명, 공유 참조, 일반 오류 정리의 속성을 정했다. 기존 TLC READY를 확인했고 모델 작업 12분·각 checker 60초로 제한했다. 새 설치는 없다.

DO: [스냅샷 생성](../../backend/FacilityData/spot_config_provenance.py#L344)의 해시·strip/lower·UTC 시각 문자열이 반환된 뒤 [sidecar 직렬화](../../backend/FacilityData/repository.py#L2564)까지 남지만 별도 예약이 없었다. native RED에서 **새 내용 24,731바이트 대 예약 0**을 실제 재현했다(`reproduced`). 새 내용의 보수적 용량을 생성 전에 예약하고, 이미 존재하는 설정 문자열은 참조를 고정해 공유한다. [호출자](../../backend/FacilityData/repository.py#L2311)의 ExitStack이 metadata·완료된 오류 프레임 정리까지 예약을 보유한다. 원래 설정·attestation 해시 의미와 CSV 원본은 유지한다.

| 검사 | 실제 결과 |
|---|---|
| `test_configuration_snapshot_content_remains_reserved_until_sidecar_release` | RED exit1, 동일 시험 GREEN exit0. 성공한 sidecar의 값·원본 CSV/설정 보존 및 마지막 예약0 확인. |
| 집중 CHECK | 설정 전체 및 관련 호출 24시험 exit0. 큰 공유/공백/비BMP·Unicode lower 확장·잘못된 시각, 참조 교체, 내용 한도1바이트 부족/정확한 경계, 임의 객체 `__str__` 실행 전 거절, 서로 다른3번 저장 실패 후 프레임/참조 정리·예약 반환을 확인. |
| 최종 관련 회귀 | **400시험·0 skip·444.079초·exit0**. CSV·설정·provenance·저장/정상 종료 연결 검사. 전체 health나 F01 실행은 아니다. |
| 정적 검사 | Ruff 변경4파일 exit0, 프로젝트 Mypy14소스 exit0. 설정 모듈 단독 Mypy는 기존 `ConfigParser.optionxform = str`의 method-assign/assignment **2오류·exit1** 유지. 해당 미완료는11.2이며 전체 타입 검사 통과로 쓰지 않는다. |
| [ConfigurationSnapshotLifetime](../../tla/ConfigurationSnapshotLifetime.tla) | 주 담당자가 최종 바이트를 독립 실행: **16/16 설정·14/14 도달·260상태**, exit0. [변이](../../tla/ConfigurationSnapshotLifetime.mutations) **13/13 탐지**, exit0. |

TLC는 명시한 작은 모델의 상태 전이를 모두 확인한 결과다. 260은 실제 프로그램 실행 횟수가 아니다. 단일 동기 호출·고정 peer 점유량, 원자 예약, 내용/임시/직렬화 각1단위, 일반 정리의 유한 완료와 실행 가능한 단계가 결국 실행된다는 약한 공정성을 가정했다. [13개 반례의 모든 상태 변화](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-snapshot-negative-deltas-r1.txt)를 읽었다. 정확한 변이 trace는 모두 `model-only`; 예약 누락/조기 반환이 나타내는 결함 종류만 native RED에서 재현했다. 전역 원본 할당·동적 peer 경쟁·전체 설정 세대의 원자성·외부 별칭·OOM/BaseException·정리 실패·RSS를 증명하지 않는다.

모델 대응: Freeze/Admit는 `spot_config_provenance.py:78–121,344–369`와 `repository.py:967–983`, 두 Scratch/Build는 settings/fingerprint helper 호출 `369–378`, Return은 `455`, Consume/Serialize/Write는 `repository.py:2311–2312,2564–2595`, Frames/RootsClear/Release는 `2596–2628`이다. 입력 고정·한도·다른 소유자 예약 보존·공유 참조·helper 반환·중복 반환·오류 성공 오판·무한 정리의 각 반례를 이 사건 순서와 대조했다.

용량 산식은 CPython의 plain str·최대4바이트 코드포인트, lower 최대3문자 확장, datetime ISO 문자열 최대32자와 invalid ISO 진단 repr/message의 명시된 보수적 상한을 전제로 한다. 원본 설정 문자열과 고정 상수는 재청구하지 않으며 서로 다른 strip 결과는 별도 내용이다. 이는 실제 메모리/RSS 측정값이 아니다. 산식의 경계·실제 내용·정상 해시를 native로 검사했으며 새 Lean 보편 증명은 추가하지 않았다. 예산 적용 경로의 임의 객체 문자열화는 생성 전 거절한다. `content_resources` 없는 API/offline 호출은 기존 helper workspace 범위만 유지하며 반환 문자열의 CSV 합산 예산을 주장하지 않는다.

CHECK 실패 이력: 첫 추가 검사에서 (1) 비BMP 내용을 JSON으로 escape하는 별도 한도가 더 커 정확한 내용 한도 시험이 그 단계에서 거절됐고 (2) 같은 파일은 수동 복구 상태 때문에 자동 재시도하지 않았다. 내용 경계 시험은 ASCII로 분리하고 Unicode는 다른 검사에 유지했다. 반복 실패는 서로 다른3개 목적지에서 검사하여 기존 수동 복구 차단을 보존했다. 이후 집중24개와 최종400개 통과. 기존 provenance/파서 시험의 정확한 예약 수치에는 새 스냅샷 예약을 합산했으며 원래 보존·거절 assertion은 유지했다.

초기 모델의 튜플 공백 문법 실패와 부모 실행기의 잘못된 `matrix` 인수(exit2)는 검사 통과가 아니며 원로그를 보존했다. 모델 문법을 수정하고 실제 명령 `tlc-matrix`로 실행했다. 부모 matrix r2의 시작/끝 SHA256이 동결한 최종3파일과 모두 일치함을 독립 확인했으므로 그 결과를 사용한다. 모델 변이의 조기 반환은 ledger 차감·refund 기록까지 반영했으며 원래 전이의 의미나 속성은 약화하지 않았다.

재현 명령·원로그·소스/모델 hash·보호 자료 검산은 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-snapshot-lifetime-verification-r1.json)에 결합했다. native 명령은 같은 폴더 `executed-snapshot-lifetime-regression-r1.ps1`이다. 모델 재검사(`<skill-dir>`는 formal-verify 설치 위치):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/ConfigurationSnapshotLifetime.matrix
# SUMMARY 16 of 16 runs passed, 14 of 14 reach checks passed, 260 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/ConfigurationSnapshotLifetime.mutations
# SUMMARY 13 of 13 mutations detected
```

ACT: 이번 설정 반환 수명 단위는 검산했지만 **7.2 in-progress 유지**. 최초 metadata의 다른 경로·시각·manifest/오류 등록부 문자열·기본 호출 범위가 남았다. 사용자 AGENTS.md·별도 감사 문서·stash를 보존했고 서버/VM·설치·전체 백업·운영 설정·원격 쓰기는 하지 않았다.

## 7.2 추가 — 반복 실패에서 기존 파일 식별값 재사용 (2026-10-30)

PLAN: 기준 HEAD `db6be6c9e2c3b122324fac5ef1bee0e8c2d2ef55`에서 AGENTS.md와 Git diff를 다시 읽었다. 추가된 Risk-Based Formal Verification 43줄은 위험 평가·필요한 한정 모델·의도적 오류 검사·실제 코드 시험과의 구분을 요구한다. 이번 변경은 같은 `_runtime_lock` 안에서 이미 존재하는 dict를 조회하고, 처음 등록할 때만 동일한 dict를 만드는 저위험 변경이다. 큐 접수·drain·종료 순서·예약의 소유권·설정 세대 키·Count/TTL/커서 계약을 변경하지 않는다. 실패 횟수와 복구 상태는 영향을 받을 수 있으므로 실제 회귀로 대조한다. 상태 전이 모델이 추가로 확인할 새로운 전이는 없어 새 형식 검증을 생략한다. 기존 모델의 통과를 이번 변경의 형식 검증으로 쓰지 않는다.

DO: [오류 등록](../../backend/FacilityData/repository.py#L2630)의 `dict.setdefault` 인수는 기존 항목이 있어도 매번 평가됐다. 같은 실패를 두 번 기록할 때 경로 UTF-8와 SHA256을 4회 다시 생성해 버리는 것을 native RED로 재현했다(`reproduced`). 동일 잠금 안의 `get`과 최초 생성 분기로 바꾸었다. 기존 식별값·최초 실패 시각을 재사용하며 실패 횟수·마지막 오류·수동 복구 필요 상태는 계속 갱신한다.

| 검사 | 실제 결과 |
|---|---|
| `test_sidecar_repeated_failure_reuses_identity_hashes` | RED r2 `[True,True,True,True] != []`·exit1 → 동일 GREEN 해시 재계산0·exit0. 공유 예산을 이미 모두 예약한 조건에서 기존 상태/식별 참조·최초 시각 보존, 실패3회와 마지막 오류 갱신, CSV 원문 보존, 종료 후 예약0. r1 원로그도 보존. |
| `test_sidecar_failure_identity_is_scoped_to_generation_and_path` | CHECK: 세대 없는 offline 기록 무시, 등록된 세대 추론, 같은 파일의 새 세대·다른 파일 별도 상태3개, 기존 해시 형식·합계4회 유지. 위 두 시험 함께 exit0. |
| 최종 관련 회귀 | CSV 서비스·CSV runtime·정상 종료·이미지 종료 증거·CSV 이미지 시작의 전체 5모듈 **357시험·0 skip·425.177초·exit0**. |
| 정적 검사 | Ruff 변경2파일 exit0, 프로젝트 Mypy14소스 exit0. 기존 설정 모듈 단독 타입 오류2건은11.2에 남으며 이번 검사에서 재실행하지 않았다. |

한계: 최초 등록의 path/UTF-8/digest와 등록부 객체 비용, 매번 생성하는 `Path.with_suffix` 객체, 전역 메모리/RSS를 해결한 것은 아니다. 기존 pending dict를 그대로 재사용하므로 새 세대의 최초 등록·오프라인 제외·수동 복구 분기는 유지한다. 기존 실패 이력은 삭제하지 않는다. **7.2는 in-progress**이며 다른 최초 metadata 경로·시각·manifest/오류 등록 내용과 기본 호출의 범위는 계속 점검한다.

재현 명령은 [실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/run-failure-identity-tests.ps1)에 `-RunName '7.2-failure-identity-regression-r2' -Targets @('backend.tests.test_csv_logger_service','backend.tests.test_csv_logger_runtime','backend.tests.test_shutdown_closeout_regression','backend.tests.test_image_shutdown_evidence','backend.tests.test_csv_image_startup')`를 주는 방식이다. 저장소 v2_next에서 실행하며 RunName에는 미사용 이름을 쓴다. 원본 로그·소스 hash·종료 코드·보호 자료 대조는 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-failure-identity-verification-r1.json)에 결합했다.

ACT: 확인된 한 행동의 수정·회귀를 마쳤다. 사용자 AGENTS.md·별도 감사 문서·보호 stash를 보존했다. 서버/VM·설치·배포·전체 백업·원격 쓰기는 없었고 전체 health·F01 시험·빌드는 이번 단위의 검사 범위가 아니다. 하위21완료·1진행·23대기와 별도A01은 유지한다.

## 7.2 추가 — 공정 이력 manifest 반환 내용의 예약 수명 (2026-10-30)

PLAN: 기준 HEAD `bba3330c120ddd7a6aa16832923c77e133f5d065`. AGENTS.md의 추가된 Risk-Based Formal Verification을 다시 읽었다. 이번 변경은 helper가 반환한 내용과 호출자의 직렬화·실패 정리 사이에 예약 소유권을 연결하므로 고위험으로 평가했다. CSV 경로 전환·Count·TTL·커서·저장 형식은 바꾸지 않는다. [실행 전 범위·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-fact-content-plan-r1.md)에 수명/산술 두 대상을 분리하고, 기존 WSL의 TLC·Lean 준비 성공을 확인했다. 각 검사 60초 제한, 모델 준비·검사 예산은 각각 15분/12분이다. 두 담당자는 자기 모델 파일만 작성했고 주 담당자가 최종 바이트를 재검사했다.

DO: [공통 manifest 생성](../../backend/FacilityData/changeover_candidate_resolution_fact.py#L104)은 8KiB 해시 작업 공간을 반환한 후에도 새 경로·digest 문자열을 호출자에게 돌려준다. [초기 sidecar 호출부](../../backend/FacilityData/repository.py#L2319)에서는 이 내용이 직렬화까지 살아 있지만 예약이 없었다. `test_fact_manifest_content_remains_reserved_through_sidecar_serialization`이 실제 두 fact 파일과 CSV service를 사용해 **반환 내용 205바이트 대 예약0**으로 실패했다(RED exit1, `reproduced`). [용량 산식](../../backend/FacilityData/changeover_candidate_resolution_fact.py#L95)을 계산해 파일 접근·문자열 생성 전에 예약하고, 기존 caller ExitStack에 연결해 root·일반 오류 프레임을 지운 뒤 반환한다. 파일 내용·해시·행 수·필수 column 문자열의 공유 참조는 유지한다. 같은 시험 GREEN exit0.

CHECK: 두 builder×missing/empty/populated×optional source 12조건에서 내용 한도 1바이트 부족 시 파일 접근 전 거절, 정확한 내용+별도 8KiB 작업 공간 한도에서 성공, helper 반환 뒤 예약 보유, 최종 예약0을 확인했다. 실제 Windows/POSIX 경로20종×source유무 40조건, Unicode·비BMP·UNC·확장 경로·4096자 경계도 대조했다. 두 번째 파일 읽기 오류와 반복 직렬화 오류에서 원본 CSV/fact를 보존하고 수동 복구 상태·오류 프레임 정리 후 예약 반환을 확인했다. 집중18시험과 별도 helper 오류1시험 모두 exit0. 최종 r2는 CSV 서비스·runtime·종료·이미지 시작·fact·provenance의 전체7모듈과 선택된10시험을 합쳐 **406시험·0 skip·424.741초·exit0**이다. 실행 전후 대상 소스 hash가 일치한다. F01은 이 실행 대상에 없었다(아래 이미지 최종 JSON 단위의 검사 범위 정정 참조).

| 대상 | 검사한 속성과 결과 |
|---|---|
| [FactManifestLifetime](../../tla/FactManifestLifetime.tla) | 파일 접근 전 예약, 반환 내용·해시 작업 공간·직렬화 결과의 독립 보유, 일반 오류 참조 정리 후 정확한 반환. TLC **20/20 조건·21/21 도달성·388상태**, exit0. [의도적 오류](../../tla/FactManifestLifetime.mutations) **13/13 탐지**, exit0. |
| [FactManifestCapacity](../../lean/Model/FactManifestCapacity.lean) | 표준 경로 문자 수·문자 폭·digest 길이 가정 아래 산식이 반환 내용보다 작지 않음. 정리6개, 전체 Lean 프로젝트 **384선언 검사·미완성 증명/추가 공리 없음**, exit0. [의도적 오류](../../lean/Model/FactManifestCapacity.mutations) **9/9 탐지**, exit0. 실제 Python 산식과 native 경로 벡터 **16/16 일치**. |

TLC의 388은 작은 모델의 상태 수이며 실제 프로그램 실행 횟수가 아니다. manifest 1/2개, hash 호출 0/1/2회, 단일 동기 caller·고정 peer 점유량·원자 장부·정규화된 내용/작업 공간/출력 각1단위, 일반 정리의 유한 완료와 실행 가능한 단계가 결국 실행된다는 약한 공정성을 가정한다. `Begin`에서 fact Path 문자열 캐시가 살아 있다고 보수적으로 처리하고, 앞선 manifest 임시 참조는 실제 오류 unwind보다 오래 살아 있는 것으로 과대근사했다. 입력 source Path 내부 캐시·parser/컨테이너·동적 peer 경쟁·외부 alias·OOM/BaseException·정리 실패·전체 복구 진행은 제외했다.

Lean은 명시한 가정 아래 모든 비음수 정수 입력의 산식을 증명했다. Python의 임의 정밀도 정수를 Nat으로 대응하며 `rendered length ≤ max(1,sum(part length+1))`, 코드포인트 폭≤4, fact/source SHA 각각≤64, source ID≤71을 전제로 한다. bounded 탐색1008입력 중 가정을 만족한448입력에서 위반0이며, 이는 보편 증명과 별개다. 2^64 길이 벡터2개는 산술 전용으로 실제 문자열을 할당하지 않았다. pathlib 구현·Unicode/해시 구현·객체/allocator·RSS 자체의 증명은 아니다. 고정 column/schema 문자열은 공유하며 list 컨테이너 비용은 7.3에 남는다.

주 담당자는 [13개 반례의 전체 상태 변화](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-fact-content-negative-deltas-root-r1.txt)를 읽고 코드 사건과 대조했다. 예약 없는 접근(05)이 나타내는 결함 종류는 native RED에서 `reproduced`; 추상 전이 자체는 native 실행 로그가 아니다. 나머지는 `model-only`이며, 특히06은 소유권 토큰만 제거하는 음성 검사로 실제 장부 차감 재현을 주장하지 않는다. 반환 합계·다른 소유자 점유·공유 문자열·scratch·직렬화 복구·source 해시·중복 반환·오류 성공 오판·끝나지 않는 정리의 의도적 오류를 검사한다. Admit/Begin은 공통 helper118–121과 repository967–983, Hash/Return은 helper121–160, Consume/Serialize/Write는 repository2319–2324·2572–2614, Frames/RootsClear/Release는2618–2636에 대응한다.

첫 회귀 r1은405시험 중 기존 provenance 기대값1건 실패(exit1): 실제2148 대 기대924. 새 manifest 두 건의 예약1224가 누락된 기대값이었다. 정확한 합계 assertion에 두 예약을 포함했으며 기존 읽기/파싱 거절·원본 보존·예약0 검사는 유지했다. 집중 재검사1개 exit0 후 최종 r2를 실행했다. r1 도중 별도 helper 오류 시험을 추가하여 그 실행의 시험 파일 전후 hash가 다르므로, r1은 최종 파일의 통과 근거로 쓰지 않는다. 초기 모델 CRLF 경로 해석·잘못된 mutation 인수 실패도 보존했다. 모델 속성이나 운영 합격 기준은 약화하지 않았다.

Ruff 최종 변경4파일 exit0. 프로젝트 Mypy14소스 exit0 결과는 같은 제품 파일 hash에서 재사용한다. 기존 설정 모듈 단독 타입 오류2건은11.2에 남으며 이번에 재실행하지 않았다. 원로그·소스/모델 hash·명령·보호 자료 대조는 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-fact-content-verification-r1.json)에 결합한다. 실제 회귀 명령은 [실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-fact-content-regression-r2.ps1)를 따른다. 재실행 시 증거 RunName을 새 이름으로 지정한다.

모델 재검사(`<skill-dir>`는 준비된 formal-verify 설치 위치, `<repo>`는 저장소):

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactManifestLifetime.matrix
# SUMMARY 20 of 20 runs passed, 21 of 21 reach checks passed, 388 distinct states in total
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 384 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/FactManifestLifetime.mutations
# SUMMARY 13 of 13 mutations detected
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/FactManifestCapacity.mutations
# SUMMARY 9 of 9 mutations detected
```

ACT: 이 반환 내용 단위의 검산을 마쳤지만 **7.2 in-progress 유지**. runtime_info·created_at·런타임 manifest의 생성 내용·최초 오류 등록 비용과 기본 호출 범위가 남는다. 사용자 AGENTS.md·별도 감사 문서·stash를 보존하며 서버/VM·설치·배포·전체 백업·원격 쓰기는 수행하지 않는다. 현재 개발 브랜치 수정은 운영본 변경이 아니다.

## 7.2 추가 — 실행 정보와 생성 시각의 반환 내용 예약 (2026-10-30)

PLAN: 기준 HEAD `1fba6fced3777de1a42c30ec868dec06fbd6d425`. AGENTS.md의 Risk-Based Formal Verification 추가 규칙을 다시 읽었다. 이번 수정은 helper 반환부터 직렬화·일반 오류 정리까지 자원 소유권을 연결하므로 고위험으로 평가했다. CSV 형식·공정 상태·Count·TTL·커서는 변경하지 않는다. [사전 범위·예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-runtime-content-plan-r1.md)에 수명 모델 재사용과 native 경계를 지정했다. 기존 TLC 준비 성공을 확인했으며 모델 준비·검사 예산10분, 개별 명령60초 제한을 적용했다.

DO: [get_runtime_info](../../backend/version.py#L202)의 실제 반환 경로·수정 시각451바이트에 예약이0인 것을 임시 실제 파일과 CSV service에서 재현했다(RED exit1, `reproduced`). 반환 내용은 표준 경로의 보수적 문자 수×4+mtime19로 예약하고, [호출자](../../backend/FacilityData/repository.py#L2240)는 생성 시각42도 생성 전에 예약한다. 기존 ExitStack으로 caller의 직렬화·일반 오류 프레임과 root 참조 정리까지 보유한다. 버전·runtime_kind 등 공유 상수는 재청구하지 않고 API 기본 반환 형식은 유지한다.

CHECK: 동일 재현 GREEN exit0. 기존/없는 실행 파일에서 1바이트 부족 시 최종 문자열 변환·mtime stat 전 거절, 정확한 한도 성공·반환 뒤 보유·최종 예약0을 확인했다. 표준 Windows/POSIX 경로13종, datetime 최소/최대와 시간대 조합8종, helper 오류, 반복 직렬화 실패3회, 실제 CSV·파일 원문 보존을 대조했다. 이 경계 검사는 산식의 보편 형식 증명은 아니다.

| 대상 | 검증 결과·범위 |
|---|---|
| 실제 코드 회귀 | CSV service/runtime·종료·이미지 시작·fact·provenance 전체7모듈과 선택10시험: **409시험·0 skip·433.796초·exit0**. F01은 실행 대상에 없었으며 대상26파일 실행 전후 hash가 일치한다(아래 검사 범위 정정 참조). |
| [FactManifestLifetime](../../tla/FactManifestLifetime.tla) | 두 내용 예약의 반환 후 보유, 별도 직렬화 소유권, 거절·오류 정리·정확한 반환. TLC **28/28 설정·31/31 도달성·514상태**, exit0. [의도적 오류](../../tla/FactManifestLifetime.mutations) **19/19 탐지**, exit0. |
| 정적 검사 | 최종 변경3파일 Ruff exit0. 변경 없는 제품 hash의 프로젝트 Mypy14소스 및 version.py 단독1소스 결과 exit0을 재사용. |

TLC는 명시한 작은 크기에서 모델의 가능한 순서를 탐색한 결과이며514는 실제 프로그램 실행 횟수가 아니다. 기존 전이·속성과20설정·13변이는 보존하고, 해시 읽기 없는 내용2개 조건8개와 음성 검사6개를 추가했다. 단일 동기 caller, 고정 peer 점유, 원자 장부, 내용/출력 각1단위, 일반 정리가 유한하게 끝나며 실행 가능한 단계가 결국 실행된다는 가정을 둔다. timestamp는 실제보다 일찍 살아 있다고 보수적으로 모델링했다. 실행 Path 탐색은 두 번째 예약보다 먼저이므로 탐색 workspace·Path 캐시·OS/Python 객체·OOM/BaseException·임의 외부 참조·전체 복구 진행은 보장 대상이 아니다. 19/42 및 경로 산식의 새 Lean 증명은 수행하지 않았고, 이전 FactManifestCapacity 증명을 이번 산식의 증명으로 전용하지 않았다.

주 담당자가 최종 모델을 독립 실행하고 새 반례14–19를 읽어 source와 대조했다. 14는 두 번째 예약 누락→내용 생성으로, 실제 RED의 결함 종류가 `reproduced`이고 그 추상 순서 자체는 `model-only`다. 15는 반환 소유권 제거,16은 오류 프레임 잔존,17은 한도 거절을 성공으로 표시,18은 복구용 출력 예약 제거,19는 정리 무한 반복의 `model-only` 검사다. version217–223의 입장·반환, repository2242/2278–2279의 호출,2593–2618의 직렬화 복구,2622–2640의 참조 정리·반환에 대응한다. 모델 통과를 전체 서비스 정확성으로 해석하지 않는다.

실패 이력도 보존한다. 첫 GREEN은 시험의 datetime import 누락(exit1), 첫 CHECK는 기존 합계 기대값에서 추가 예약429가 빠진 실패1건(exit1)이었다. 첫409회귀는 파서 압박량이 새 runtime/시각 예약을 포함하지 않아 의도한 parser보다 먼저 거절된 실패1건(exit1)이었다. 정확한 예약 합계와 압박량만 보정했고 읽기 시 한도 정확히 충족·파서 진입0·CSV 보존·최종 예약0 조건은 유지했다. 파서 집중 재검사 exit0 후 최종 r2를 실행했다. 필수 조건·모델 속성·운영 기준은 약화하지 않았다.

재검사: [실제 회귀 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-runtime-content-regression-r2.ps1)의 RunName을 새 이름으로 지정한다. 모델은 준비된 `<skill-dir>`와 저장소 `<repo>`에서 다음과 같이 검사한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactManifestLifetime.matrix
# SUMMARY 28 of 28 runs passed, 31 of 31 reach checks passed, 514 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/FactManifestLifetime.mutations
# SUMMARY 19 of 19 mutations detected
```

ACT: [소스·로그·종료 코드 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-runtime-content-verification-r1.json)에 근거를 연결했다. 이 반환 내용 수정은 검증했지만 **7.2는 in-progress**다. 이미지 runtime manifest/최종 JSON·최초 오류 등록 내용의 추가 검증이 남는다. Path 탐색·객체/RSS는7.3, 접수 전 지연은7.4로 구분한다. 사용자 AGENTS.md·별도 감사 문서·stash를 보존했다. 서버/VM·설치·배포·백업·원격 쓰기는 수행하지 않았다. 전체 health·최종 빌드는 이번 부분 회귀와 별개로 U08에 남는다.

## 7.2 추가 — 이미지 최종 JSON 출력의 공유 예산 (2026-10-30)

PLAN: 기준 HEAD `f4f2e9a1db8d1393f4a42c00ffe40c86c18dde17`. AGENTS.md에 추가된 Risk-Based Formal Verification 규칙을 다시 읽었다. 이번 변경은 공유 예산의 수락·오류 후 소유권·반환 순서를 다루므로 고위험으로 평가했다. CSV 형식·Count·TTL·커서·장비 설정은 바꾸지 않는다. [사전 범위·예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-image-final-json-plan-r1.md)에 수명과 산술 대상을 분리하고 기존 TLC·Lean의 READY를 확인했다. 대상별 12분, 각 검사 60초 제한을 적용했다. 모델 담당자는 분리된 파일만 작성했고 주 담당자가 최종 모델·변이·전체 Lean 프로젝트를 독립 실행했다.

DO: [최종 이미지 manifest 저장](../../backend/FacilityData/repository.py#L1537)은 다른 CSV 작업이 공유 예산 64MiB를 모두 보유해도 JSON 전체를 생성하고 파일을 썼다. 실제 이미지/fact writer의 재현 시험에서 `CSVOutputBudgetExceeded not raised`로 실패했다(RED 1개·exit1, `reproduced`). 표준 JSON 사전 검사 뒤 `C×(3×W+8)+2×B`를 먼저 예약한다. C는 직렬화 문자 수 상한, W는 문자 저장 폭, B는 실제 I/O 버퍼 크기 8192다. [예약](../../backend/FacilityData/repository.py#L1551)은 렌더링·임시 파일 쓰기·교체까지 유지하고, 일반 오류의 완료 프레임과 지역 내용을 지운 뒤 반환한다. 기존 Windows CRLF 변환과 최종 파일 형식은 유지한다.

| 대상 | 확인한 내용과 결과 |
|---|---|
| 실제 코드 재현·경계 | 동일 RED 시험 GREEN exit0. 집중 4시험·0.127초·exit0: 한도 1바이트 부족/정확한 한도, ASCII·BMP·비BMP 경로 3종의 실제 JSON/CRLF 출력, 렌더·쓰기·교체 오류 각 2회와 보존/재시도, 잘못된 surrogate·크기 초과 사전 거절. |
| 관련 회귀 | 전체 7모듈+선택 10시험 **413개·0 skip·445.682초·exit0**. 대상 26파일 실행 전후 hash 일치. 전체 health를 뜻하지 않는다. |
| F01 별도 검사 | 실제 `test_f01_raw_inputs_poll_publish_csv_continue_during_fact_initialization` **1개·1.167초·exit0**. 413개 실행과 별개이며 보유 fixture hash도 재확인했다. |
| [ImageFinalJsonLifetime](../../tla/ImageFinalJsonLifetime.tla) | 예약 전 aggregate 생성 금지, 한도 보존, 오류 내용 정리 후 정확히 한 번 반환, 성공/거절/오류 구분. TLC **17/17 설정·18/18 도달성·458상태**, exit0. 의도적 오류 **12/12 탐지**, exit0. |
| [ImageFinalJsonBudget](../../lean/Model/ImageFinalJsonBudget.lean) | 명시한 렌더링·쓰기 내용 상한이 예약 산식을 넘지 않는 두 증명. 최종 대상 44선언 및 전체 프로젝트 **428선언**, exit0, 미완성 증명·추가 공리 없음. 끝점 조합 768건의 두 위반 목록 모두 비어 있음. 의도적 오류 **7/7 탐지**, exit0. |
| 실제 산식 대조·정적 검사 | 실제 제품 AST 식과 Lean 출력 **18/18 일치**(일반 16·큰 정수 산술 전용 2). 변경 2파일 Ruff exit0, 프로젝트 Mypy 14소스 exit0. |

TLC는 정해진 작은 크기에서 모델의 가능한 순서를 탐색한 것이며 458은 실제 실행 횟수가 아니다. 용량 0–5, 요청 1–3, peer 요청 0–2의 선택된 17설정에서 한 동기 caller·한 경쟁 예약·고정 기존 점유·원자 장부를 모델링했다. 실행 가능한 유한 단계는 결국 실행되고 정리는 실패하지 않는다고 가정한다. `published`는 replace가 성공 반환했다는 뜻이며 디스크 내구성이나 실패한 I/O의 무변경을 증명하지 않는다. native 쓰기 오류는 임시 쓰기 완료 후 주입, 교체 오류는 게시 전 주입이며 임의의 부분 쓰기·불확실 교체까지 검증한 것은 아니다.

Lean은 모든 음이 아닌 정수에 대해 **가정이 성립하면** 산식이 두 단계 상한을 덮음을 증명한다. 렌더 chunks와 aggregate는 각각 C×W 이하, 쓰기 때 original≤C×W·개행 확장≤2×C×W·UTF-8≤8×C, 버퍼 각각≤B를 가정한다. 렌더 성공 후 chunks가 전체 쓰기 사본과 함께 남지 않는 단계 분리도 가정이다. Python 정수는 임의 정밀도이며 큰 두 벡터는 문자열을 할당하지 않았다. 768건은 C=0..5/128/65536, W=1/2/4, B=0/1/3/8192와 내용량 끝점 조합이며 모든 중간값 열거가 아니다. 실제 writer의 문자 폭 3조건과 산식 18조건을 혼동하지 않는다.

두 모델은 source manifest 생성 내용, 사전 검사의 scalar/컨테이너 비용, Path·OS·Python 객체·할당기·RSS, 미닫힌 핸들, OOM/BaseException·정리 실패·임의 외부 참조를 증명하지 않는다. lone surrogate는 기존 사전 검사에서 aggregate 생성 전에 거절됨을 native 시험으로 확인했다. 임의 encoder나 예외 객체의 임의 속성에 payload를 저장하는 경우는 모델 밖이다.

주 담당자는 수명 변이 12개의 반례 순서를 source에 대응했다: 잘못된 예약량/기존 점유 무시/타인 예약 반환/잘못된 잠금 소유자, 예약 전 생성/거절 후 생성, 내용이 살아 있을 때 반환, 교체 실패를 성공으로 표시, 이중 반환, 오류 프레임 잔존, 거절 숨김, 무한 정리다. 원래 예약 누락은 native로 `reproduced`; 의도적으로 잘못 만든 추상 전이 자체는 `model-only`다. 용량 변이 7개도 `model-only`이며 내용량 누락·3W→2W·UTF-8 계수8→4·버퍼1개와 입력 끝점 누락을 탐지했다. 계수 축소 두 건에서 render theorem 실패는 고정 전개식 증명 스크립트의 실패이고 실제 렌더 상한 위반은 아니다. 해당 두 건은 `badWrite`, 내용 전체/버퍼 누락은 `badRender`와 `badWrite`의 실제 위반으로 대조했다.

실패 기록 보존: Lean의 최초 freeze 두 번은 Boolean 분기 타입 오류로 exit1이었다. 입력 생성기를 수정한 뒤 최초 성공 freeze를 한 번 수행했고 이후 증명만 완성했다. 원로그를 보존했다. 전체 Lean 재검사의 기존 두 모델 deprecation/unused-variable 경고와 native Starlette deprecation 경고는 남아 있으며 이번 모델의 미완성 증명이나 시험 실패로 해석하지 않는다.

**검사 범위 정정:** 앞선 406/409개 회귀에 F01을 포함했다는 문구는 잘못됐다. 실제 실행 대상에는 F01 시험이 없었고, 선택된 stage5 replay는 합성 자료를 사용한다. 환경변수 설정만으로 실행을 증명할 수 없다. 앞선 해당 항목의 문구를 정정하고 원래 로그·종료 코드·hash 기록은 보존했다. 이번 별도 F01 통과를 과거 실행의 증거로 소급하지 않는다.

재검사: [실제 회귀 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-image-final-json-regression-r1.ps1)의 RunName을 새 이름으로 지정한다. F01은 같은 격리 APPDATA/config와 `TEMPERATURE_GOAL_PACKAGE` 환경에서 다음의 정확한 시험을 별도로 실행한다. 형식 검증은 준비된 `<skill-dir>`와 저장소 `<repo>`에서 실행한다.

```powershell
.\backend\.venv\Scripts\python.exe -X utf8 -B -m unittest backend.tests.test_temperature_fact_queue.FactPollingTests.test_f01_raw_inputs_poll_publish_csv_continue_during_fact_initialization -v -b
# Ran 1 test in 1.167s / OK / exit 0
```

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/ImageFinalJsonLifetime.matrix
# SUMMARY 17 of 17 runs passed, 18 of 18 reach checks passed, 458 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/ImageFinalJsonLifetime.mutations
# SUMMARY 12 of 12 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 428 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/ImageFinalJsonBudget.mutations
# SUMMARY 7 of 7 mutations detected
```

ACT: [소스·로그·종료 코드 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-image-final-json-verification-r1.json)에 근거를 연결했다. **7.2는 in-progress**다. 이미지/온도 runtime manifest의 새 내용·공유 참조와 최초 오류 등록 내용이 남는다. Path 탐색·객체/RSS는7.3, 접수 전 지연은7.4로 구분한다. 사용자 AGENTS.md·별도 감사 문서·6개 stash를 보존했다. 서버/VM·설치·배포·백업·원격 쓰기는 없으며 전체 health·새 설치본 검증은 U08에 남는다.

## 7.2 추가 — 이미지 runtime manifest의 반환 내용 예약 (2026-10-30)

PLAN: 기준 HEAD `84ed7884b8192e555fc95e2666c7654c0bfd55c8`. AGENTS.md의 Risk-Based Formal Verification에 따라 자원 수락·반환 수명을 고위험으로 평가했다. [사전 범위·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-image-content-plan-r1.md)에 수명/산술 대상을 분리했다. 기존 도구 READY를 확인하고 대상별 12분·각 검사 60초로 제한했다. 모델별 분리 작업 뒤 주 담당자가 최종 모델·변이·전체 Lean 프로젝트를 직접 검사했다.

DO: 실제 이미지/fact writer와 초기 CSV sidecar에서 [이미지 helper](../../backend/FacilityData/repository.py#L1520)가 새 문자열 내용 187바이트를 반환했지만 caller에 남은 내용 예약은 0이었다(RED exit1, `reproduced`). 경로 trim·getter·builder보다 먼저 새 내용 상한을 예약하고, 초기 sidecar의 기존 ExitStack과 최종 writer의 별도 ExitStack이 helper 반환 뒤에도 이를 보유하도록 했다. 일반 예외의 완료 프레임·지역 내용을 정리한 뒤 source 예약을 반환한다. 기존 출력 예약과 구분하며, 초기 출력 복구가 text를 보관할 때는 출력 예약만 남는다. 초기 helper 실패는 기존 명시적 unfinalized 증거, 최종 helper 실패는 오류 전파 계약을 유지한다. ExitStack을 넘기지 않는 기존 직접 helper 호출도 호환된다.

내용 상한은 `4×(raw길이 + 2×(log상한+1) + max(raw길이,11) + 19) + 128 + 8`이다. log상한은 `max(1, sum(각 path part 길이+1))`,19는 실제 fact 파일명 길이다. 가능한 trim 사본, 두 경로, stats/health의 서로 다른 SHA 두 개와 정규화 mode를 보수적으로 포함한다. trim이 원래 문자열을 재사용하면 해당 여유분은 실제 할당과 다르다. 기존 config·긴 last_write_at 참조를 다시 내용 사본으로 계수하지 않는다.

| 대상 | 확인한 내용과 결과 |
|---|---|
| 실제 재현·경계 | RED 1개 exit1 → 동일 시험 GREEN exit0. 이미지 모듈 51시험·0 skip·7.995초·exit0. 경로 5종×wait 2종에서 1바이트 부족 시 getter 진입0, 정확한 한도·호출자 보유·최종0을 확인했다. 공유 시각160,000자의 같은 객체 참조와 health 오류3회의 보유 예외 프레임 정리도 확인했다. 기존 최종 출력의 렌더·쓰기·교체 오류6조건과 JSON/CRLF 보존 검사는 유지했다. |
| 관련 회귀 | 전체 7모듈+선택 11시험 **417개(F01 포함)·0 skip·437.594초·exit0**. 제품·시험26파일 실행 전후 hash 일치. 전체 health를 뜻하지 않는다. |
| [ImageManifestOwnership](../../tla/ImageManifestOwnership.tla) | 생성 전 내용 예약, helper 반환 뒤 보유, 출력과 별도 소유, 오류 정리 후 1회 반환, 초기 unfinalized/최종 오류 구분. TLC **20/20 설정·14/14 도달 조건·258상태**, exit0. 의도적 오류 **13/13 탐지**, exit0. |
| [ImageManifestContentBudget](../../lean/Model/ImageManifestContentBudget.lean) | path part 합계·내용 상한·전체 예약·빈 경로 fallback의 4정리 증명. 대상50선언/전체 프로젝트 **478선언**, exit0, 미완성 증명·추가 공리 없음. 1,152개 끝점 조합의 위반 목록3개가 비어 있음. 의도적 오류 **9/9 탐지**, exit0. |
| 실제 산식·정적 검사 | 실제 함수 AST와 Lean 벡터12개 일치: 실제 문자열 길이11개, 가상 길이 산술1개. Windows/POSIX PurePath 80조건의 실제 렌더 내용 상한도 충족했다. 변경3파일 Ruff exit0, 동일 제품 소스의 프로젝트 Mypy14소스 exit0. |

TLC는 용량0/1/2/3/5, 고정 peer점유0/2, 내용·출력 요청1/2의 선택된 20조건에서 모델의 가능한 단계를 탐색한 결과다. 258상태는 실제 실행 횟수가 아니다. 한 동기 caller, 원자적 장부, 유한한 일반 정리와 실행 가능한 단계가 결국 실행됨을 가정한다. 동적 peer 경쟁·복구 완료·디스크 내구성은 검증하지 않는다. 주 담당자는 반례13개의 전체 상태 변화와 코드를 대조했다. 예약 크기/기존 점유 무시/타인 반환, getter·render 선예약 누락, helper 반환 뒤 lease 소실, 복구 출력 lease 소실, 공유 시각 중복 청구, unfinalized 누락, 이중 반환, 예외 프레임 잔존, 실패를 성공으로 기록, 무한 정리를 각각 탐지했다. 이 의도적 변이는 모두 `model-only`이며 #4/#6의 예약 누락 문제 계열만 실제 RED로 `reproduced`됐다. 개별 추상 변이 순서를 실제 실행으로 재현했다는 뜻은 아니다.

Lean은 명시한 가정 아래 모든 음이 아닌 정수에 대한 산식 관계를 증명한다. 표준 Path 렌더 길이≤log상한, join separator≤1, trim길이≤raw, 내용 폭≤4, SHA각각≤64 ASCII, 새 정규화 mode≤8 ASCII를 가정한다. 1,152개 검색은 part길이4종·raw6종·폭3종·digest각2종·mode2종·내용길이0/상한이며 모든 중간값 열거가 아니다. Python 임의정밀도 정수를 Lean Nat에 대응했다. `2^64` 벡터는 가상 len을 넣은 **산술 전용** 검사다. 실제 Python len 또는 실제 큰 문자열 할당이 그 크기를 지원함을 검증하지 않는다. 9개 음성 대조는 separator·빈 경로 최소값·trim 사본·fallback·폭·SHA·mode·빈 입력 검색 누락을 탐지한 `model-only` 검사다.

두 모델은 Path 내부 정규화/캐시·config 파싱·getter 내부 작업·offline scan·Python 객체/할당기/RSS, 임의 외부 별칭·예외 속성, OOM/BaseException·정리 실패를 검증하지 않는다. 현재 모델이 다른 서비스 전체의 정확성이나 전체 메모리 상한을 보장하는 것은 아니다. 실제 운영 runtime 경로와 offline 재구성 경로는 분리해 남은 범위를 확인한다.

실패 이력: 첫416시험은 기존 provenance 시험의 합계 기대값에 추가된 이미지 예약1,124바이트가 없어 1건 실패했다(실제3701/기대2577,449.713초·exit1). 정확한 합계에 source 예약만 추가했고 입장 거절·CSV 보존·최종0 조건은 유지했다. 집중1시험·0.074초·exit0 후 F01의 정확한 대상도 추가한 최종417검사를 실행했다. 첫 실행/RED 원문은 보존한다. 기존 Lean2모델의 경고와 Starlette deprecation 경고도 남으며 성공 범위를 전체 health로 확대하지 않는다.

재검사: [실제 회귀 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-image-content-regression-r2.ps1)의 RunName을 새 이름으로 지정한다. 실행기에는 격리 APPDATA/config와 F01 환경 및 정확한 시험 대상이 명시돼 있다. 형식 검증은 준비된 `<skill-dir>`와 저장소 `<repo>`에서 실행한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/ImageManifestOwnership.matrix
# SUMMARY 20 of 20 runs passed, 14 of 14 reach checks passed, 258 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/ImageManifestOwnership.mutations
# SUMMARY 13 of 13 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 478 declarations checked, no unfinished proof (sorry), no added axiom
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/ImageManifestContentBudget.mutations
# SUMMARY 9 of 9 mutations detected
```

ACT: [소스·명령·전체 로그·종료 코드 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-image-content-verification-r2.json)에 연결했다. **7.2는 in-progress**이며 온도 manifest·최초 오류 등록·이미지 offline 범위 점검이 남는다. 사용자 AGENTS.md·별도 감사 문서·6개 stash를 보존했다. 서버/VM·설치·배포·전체 백업·원격 쓰기는 없었다. 전체 health·새 설치본 검증은 U08에 남는다.

## 7.2 추가 — 검산된 온도 manifest의 내용 재사용 (2026-10-30)

PLAN: 기준 HEAD `d18191e0630ac382fab07497968c9f98bb922815`. 다시 읽은 사용자 AGENTS.md에는 **Risk-Based Formal Verification** 43줄이 추가돼 있었다. 변경 전 위험 평가, 도구 준비 확인, 한정 모델·음성 대조, 원시 실패 보존과 미검증 구분을 적용했다. 해당 사용자 파일은 변경·커밋하지 않았다. 종료 증거의 검사 순서와 반환값 소유권을 고위험 대상으로 정하고 [범위·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-temperature-content-plan-r1.md)을 기록했다. 산술 변경이 없어 Lean 대상은 추가하지 않았다.

DO: 실제 writer/queue의 active·closed·retired를 비교했다. active는 기존 문자열을 공유했지만 closed/retired는 [재검산 반환](../../backend/FacilityData/spot_observation_queue.py#L104)에서 같은 문자열 내용 **1,256바이트**를 새로 반환했다(RED 1시험의 2조건 실패·exit1, `reproduced`). 파일 identity 전후 확인과 캡처한 manifest 전체 값 비교를 유지하고, **통과한 뒤에만** 비-link 필드의 컨테이너를 deepcopy하여 기존 immutable 문자열을 공유한다. 이번 호출의 `link_coverage`와 추가 scan 필드는 유지한다. 원래 파일을 바꾸거나 검산을 생략하지 않는다. 이것은 반환 내용 중복 보완이며 실제 CSV 손상이나 RSS 한도 초과를 재현했다는 뜻은 아니다.

| 검사 대상 | 실제 결과 |
|---|---|
| 실제 재현·반환 계약 | 같은 RED 시험 GREEN exit0. 최종 시험은 active/closed/retired × ASCII·12,000자 한글/이모지 service ID의 6조건으로 확장했다. 검증된 비-link 내용의 추가 문자열 0바이트, 새 CSV 연결률 50%→100%, caller의 header·중첩 poll 범위·연결률 수정 후 기존 증거 보존과 원본 bytes 보존을 확인했다. |
| 관련 회귀 | 온도 queue/fact 전체와 기존 CSV·종료·이미지 관련 대상 **578시험·0 skip·504.513초·exit0**. F01 시험이 포함된 queue 모듈을 실제 실행했다. 26개 기록된 제품/시험 소스의 실행 전후 hash 일치. 전체 health 통과는 아니다. |
| [TemperatureManifestReuse](../../tla/TemperatureManifestReuse.tla) | 첫 identity 확인 전 scan 금지, 두 identity/내용 검사 뒤 재사용, 최신 연결률·추가 필드 보존, 반환 컨테이너 수정의 증거 격리, 오류와 반환 구분. TLC **18/18 설정·14/14 도달 조건·183상태**, exit0. 의도적 오류 **11/11 탐지**, exit0. |
| 정적 검사 | 변경 2파일 Ruff exit0, 프로젝트 Mypy **14소스 exit0**. |

TLC는 선택한 작은 조건에서 모델 단계를 탐색한 것이며 183은 실제 실행 횟수가 아니다. 단일 동기 caller, 안정된 캡처 문자열, 표준 deepcopy 성공과 실행 가능한 단계가 결국 실행됨을 가정한다. active/closed/retired, 파일 identity/내용 0·1, 연결률/추가 필드 0·1, 여섯 변경 시점·선택된 I/O 실패를 18설정으로 검사했다. 모든 상수 조합을 검사한 것은 아니다. 실제 parser·SQLite·해시의 원자성, 검사 후 외부 파일 변경 방지, API 전체 owner/root 전환, OOM·예외가 붙잡은 내용, 객체/RSS·디스크 내구성은 보장하지 않는다. 마지막 stat 뒤 변경이나 동일 identity의 늦은 내용 변경이 검사에서 벗어날 수 있는 상태도 도달 확인하여 한계를 명시했다.

주 담당자는 11개 실제 반례 로그의 단계 변화를 읽고 소스에 대응했다. 잘못된 문자열 출처, 첫/둘째 identity·내용·outer 확인 생략, 새 scan 문자열 반환, 현재 link 덮어쓰기, 추가 필드 소실, mutable 별칭, 실패 후 성공 반환, 무한 정지의 음성 대조다. 이 변이들은 `model-only`; 원래 새 문자열 반환 문제는 별도로 native `reproduced`다. 실제 반환 컨테이너 분리는 native 시험으로 확인했다.

실패도 보존한다. agent 초안은 IF 괄호 오류로 2/18·도달2/14·exit1이라 NOT VERIFIED였으며 10분에서 종료했다. 주 담당자가 [추가 통합 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-temperature-content-root-review-r1.md) 안에서 괄호를 수정하고 첫 검사 속성을 강화한 뒤 직접 최종 검사했다. 음성 trace 수집 후 보조 파서가 마지막 `Stuttering` 표기를 거절해 exit1이었다. 11개 원로그는 이미 저장돼 있어 재실행하지 않고 파서만 보완해 모두 대조했다. 제품 코드와 합격 조건을 약화하지 않았다. 기존 Starlette 경고와 시험에서 의도한 실패 로그도 원문 보존했다.

재검사: [실제 native 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-temperature-content-regression-r1.ps1)의 RunName을 새 이름으로 지정한다. 격리 APPDATA/config, 정확한 대상과 F01 경로가 포함돼 있다. 형식 검증은 준비된 `<skill-dir>`·`<repo>`에서 실행한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/TemperatureManifestReuse.matrix
# SUMMARY 18 of 18 runs passed, 14 of 14 reach checks passed, 183 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/TemperatureManifestReuse.mutations
# SUMMARY 11 of 11 mutations detected
```

ACT: [소스·명령·전체 로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-temperature-content-verification-r1.json)에 연결했다. **7.2는 in-progress**다. 반환 내용을 공유해도 scan 중 임시 내용·해시 scratch까지 사라지지 않는다. 최초 오류 등록·직접 writer·offline 범위도 남는다. 이미지 offline scan의 운영 strict 차단은 소스와 이번 회귀에 포함된 `test_image_manifest_uses_runtime_stats_without_closeout_file_scan`, `test_image_closeout_rejects_unready_runtime_state_without_fact_scan`으로 대조했다. 사용자 AGENTS.md·별도 감사 문서·6개 stash·F01은 보존했다. 서버·VM·설치·배포·전체 백업 작업은 없었다.

## 7.2 추가 — 종료 온도 manifest의 해시 읽기 예약 (2026-10-30)

PLAN: 기준 HEAD `717357b5dfef730f86446dd8d4ebeab255a38d22`. AGENTS.md 추가 규칙을 다시 확인하고, 종료 증거와 메모리 소유권을 다루므로 고위험으로 평가했다. [사전 범위·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-closeout-hash-plan-r1.md)에 단일 해시 수명 대상, agent/주 담당자 각10분·도구별60초를 정했다. 기존 TLC 도구 READY를 확인했다. 고정4096바이트와 기존 exact 예약을 연결한 변경으로 새 산술 규칙이나 Lean 증명을 주장하지 않는다.

DO: 실제 API의 종료 current/retired 검산이 기존 [해시 helper](../../backend/FacilityData/spot_observation_fact.py#L1545)에서 1MiB read 요청을 사용함을 재현했다(RED 1시험·2조건 실패·exit1, `reproduced`). 예산 callback도 연결되지 않았음을 소스로 확인했다. 실제 반환량이나 RSS가 1MiB였다는 측정은 아니다. 고정4KiB를 할당·open 전에 예약하고, unbuffered readinto로 하나의 버퍼를 재사용한다. 모든 memoryview를 해제한 뒤 예약을 반환한다. [API](../../backend/FacilityData/drivers/spot_api.py#L3871)는 현재 root의 예약을 호출마다 전달하여 현재/이전 세대와 나머지 목적지 검산을 같은 장부에 연결한다. 이전 세대 기록에는 callback/queue 참조를 저장하지 않는다. 파일 identity 전후 검사와 전체 내용 비교는 유지한다.

| 검사 | 결과·범위 |
|---|---|
| 실제 재현·경계 | 동일 RED 시험 GREEN exit0. 추가 경계3시험·0.277초·exit0. current/retired × 기존점유17 + 여유4095/4096에서 부족 시 hash read0, 정확한 한도에서 읽는 동안4113, 종료 뒤0을 확인했다. 파일 SHA와 원본 bytes는 동일했다. |
| 버퍼·일반 오류 | 파일0/1/4095/4096/4097/16401바이트, 최대137바이트 short read에서 같은 버퍼1개·정확한 SHA를 확인했다. open/read/hash/close 오류4조건에서 예외 traceback을 보유해도 view가 해제된 뒤 예약을1회 반환하며 오류를 성공으로 바꾸지 않았다. 실제 OS의 모든 close 실패 정리를 보장하는 것은 아니다. |
| 관련 회귀 | **581시험·0 skip·503.375초·exit0**. 온도 queue/fact 전체와 CSV·이미지·종료 관련 대상이며 queue 모듈의 실제 F01 시험도 실행했다. 기록된 제품/시험26파일의 실행 전후 hash 일치. 전체 health 검사는 아니다. |
| [InitialFactHashWorkspace](../../tla/InitialFactHashWorkspace.tla) | 기존 초기 helper13설정/12속성을 유지하고 종료 helper9설정/2속성을 추가했다. 주 담당자 TLC **22/22설정·14/14도달·1103상태·exit0**, 의도적 오류 **16/16탐지·exit0**. |
| 정적 검사 | 변경5파일 Ruff exit0, 프로젝트 Mypy14소스 exit0. |

TLC는 명시한 작은 설정에서 모델 단계의 가능한 순서를 검사했다. 1103은 실제 실행 횟수가 아니다. Buffer1/2, Items0~5의 선택된22조건, 유한한 경쟁 예약1개와 고정 기존 점유를 다룬다. 실제4096/8192바이트를 작은 buffer로 추상화했으며 모든 정수 크기의 증명이 아니다. 원자적인 예약 장부, 성공하는 메모리 할당, 고정 입력, 순서를 보존하는 short read·EOF, 일반 정리 및 I/O가 결국 돌아온다는 가정이 있다. 실행 가능한 단계가 결국 실행된다고 가정하는 진행 속성은 응답 시간 제한을 보장하지 않는다. 종료 helper의 digest 반환은 예약 반환 뒤이며 hexdigest 문자열 생성은 별도이다. 기존 `manual` 모델 필드는 종료 경로에서는 전파된 오류를 뜻하며 실제 API의 manual-recovery 상태 설정을 뜻하지 않는다.

주 담당자는 원문에서 축약한16개 반례의 단계를 읽고 소스에 대응했다. 잠금 소유자 오류·기존점유 무시·타인 예약 반환·조기 반환·예약 없이 읽기·과대 버퍼·순서 변경·오류 후 성공·view 잔존·이중 반환·오류 소실·무한 정리와 종료 경로의 잘못된 hex 단계·조기 반환을 탐지했다. 개별 의도적 추상 변이는 `model-only`다. 원래 과대 read 요청은 별도의 native RED로 `reproduced`이며, 변이15/16의 추상 전이 전체를 실제 코드에서 재현했다는 주장은 아니다. 모델의 실패 표시는 의도한 음성 시험이며 최초 제품 RED도 보존했다.

범위 밖: CSV 파서·SQLite batch·임시 문자열, 반환 SHA 내용·Path/객체/RSS, 외부 파일 변경·해시 암호학·OOM/BaseException, 미종료 OS 핸들, API 전체 세대 전환이다. source와 native로 callback 전달을 확인했으며 모델이 이를 자동 검증하지는 않는다. `payload_reservation=None`인 목적지 인계·standalone/offline helper와 역사 prefix 검산은 예산 보완이 남는다. 4KiB로 작아졌다는 이유로 그 경로까지 완료로 표시하지 않는다. 기존 Starlette deprecation, 시험용 임시 Git CRLF 경고와 의도한 실패 주입 로그는 원문에 보존했다.

재검사: [실제 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-closeout-hash-regression-r1.ps1)의 RunName을 새 이름으로 지정한다. 형식 검증은 준비된 `<skill-dir>`와 저장소 `<repo>`에서 실행한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/InitialFactHashWorkspace.matrix
# SUMMARY 22 of 22 runs passed, 14 of 14 reach checks passed, 1103 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/InitialFactHashWorkspace.mutations
# SUMMARY 16 of 16 mutations detected
```

ACT: [소스·명령·로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-closeout-hash-verification-r1.json)에 연결했다. **7.2는 in-progress**다. 사용자 AGENTS.md·별도 감사 문서·6개 stash·F01을 보존했다. 서버·VM·설치·배포·전체 백업은 수행하지 않았다.

## 7.2 추가 — 이전 온도 파일 구간의 읽기 예약 (2026-10-30)

PLAN: 기준 HEAD `3fe3926972cfc613bef5bab790324b35c4577648`. 자원 소유권·종료 증거를 고위험으로 평가하고 [사전 범위·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-history-prefix-plan-r1.md)에 모델 대상과 agent/주 담당자 각10분, 도구별60초를 정했다. 준비된 TLC의 READY를 확인했다. 기존 adaptive/borrowed writer digest와 달리, 이번은 exact 예약과 파일 식별 검사 순서가 결합된 이전 구간 검산이다. 새 산술 규칙이나 Lean 증명을 주장하지 않는다.

DO: 실제 A→B→A 목적지 재사용 시험에서 [이전 구간 검산](../../backend/FacilityData/spot_observation_queue.py#L130)의 2,024바이트 읽기가 예약0으로 수행됨을 재현했다(RED1시험·2조건 실패·exit1, `reproduced`). 기존 `min(8192, 원래 파일 크기)` 버퍼를 할당·open 전에 예약하고, target/chunk도 명시적으로 해제한 뒤 예약을 반환한다. [API](../../backend/FacilityData/drivers/spot_api.py#L3889)는 현재 root의 callback을 호출마다 전달한다. queue wrapper는 callback이 없으면 자기 예산을 사용한다. retired 기록에는 bound callback을 저장하지 않는다. 이전 파일 식별자·크기, open 전후·읽기 뒤·마지막 path 검사와 캡처한 원래 SHA 비교를 유지한다. 나중에 붙은 데이터는 이전 구간 해시에 포함하지 않는다.

| 검사 | 결과·범위 |
|---|---|
| 실제 재현 | 동일 RED 시험 GREEN·0.487초·exit0. A→B→A에서 정상 원본과 같은 파일 식별값으로 바뀐 내용의 거절을 유지하고, 모든 읽기가 현재 root에 예약됨과 종료 뒤0을 확인했다. |
| 경계·일반 오류 | 별도3시험·0.628초·exit0. 원래 길이0/1/8191/8192/8193, 최대137바이트 short read, 기존 점유17 + 정확한 여유/1바이트 부족을 확인했다. 부족하면 open0·read0, 길이0은 추가 여유0에서도 성공한다. 원래 길이만 해시하고 나중에 추가한 bytes를 포함한 파일은 그대로 보존한다. open/read/truncated/hash/close의5조건에서 예외 traceback을 보유해도 view 해제 뒤 예약1회 반환을 확인했다. |
| 관련 회귀 | **584시험·0 skip·496.679초·exit0**. 추가 queue 직접 호출의 자기 예산·거절 시험도 포함한다. 실제 F01이 포함된 온도 queue/fact 전체와 CSV·이미지·종료 관련 대상이다. 기록된26제품/시험 파일의 실행 전후 hash 일치. 전체 health는 아니다. |
| [HistoricalFactPrefixScratch](../../tla/HistoricalFactPrefixScratch.tla) | 주 담당자 TLC **19/19설정·10/10도달·1255상태·exit0**, 의도적 오류 **13/13탐지·exit0**. |
| 정적 검사 | 변경3파일 Ruff exit0, 프로젝트 Mypy14소스 exit0. |

TLC는 고정8192바이트를 Buffer1/2로 추상화하고 원래 길이0/1/3/5, 기존 점유와 유한한 경쟁 예약1개, 선택된11오류 단계의19설정을 검사했다. 1255는 탐색 상태 수이며 실제 프로그램 실행 횟수가 아니다. 잠금 장부의 각 갱신은 원자적이고 실패하지 않으며, 할당 성공·고정 입력·정상적인 short read/EOF·일반 예외 정리·I/O가 결국 돌아옴을 가정한다. 실행 가능한 단계가 결국 실행된다는 진행 가정은 벽시계 시간 보장이 아니다. 모델은 파일 식별 검사의 관찰된 통과/거절을 다루며 모든 파일 변조 탐지나 SHA 암호학을 증명하지 않는다. 같은 식별값으로 감춘 변경·마지막 path stat 뒤 변경은 보장하지 않는다. 실제 핸들 close 성공 보장·OOM/BaseException·외부 별칭·Path/객체/RSS·API 전체 owner 전환은 범위 밖이다. current root 전달은 source/native로 별도 확인했다.

주 담당자는13개 원문 반례에서 단계별 변화를 읽고 소스에 대응했다. 잠금 소유자 오류·경쟁 점유 무시·타인 예약 반환·살아있는 view의 조기 반환·예약 누락·이전 구간을 넘는 요청·순서 오류·SHA 불일치의 성공 처리·미닫힌 파일·이중 반환·오류 삼킴·식별 검사 이전 할당·정리 정지를 탐지했다. 의도적 추상 변이는 `model-only`다. 원래 예약 누락은 별도 native RED로 `reproduced`됐으며 변이의 구체적 스케줄 모두가 실제 Python에서 재현됐다는 뜻은 아니다. 정리 정지 변이는 진행 속성 검사 중 deadlock으로 탐지됐다. 원래 RED, 모델 음성 실패, 경고와 의도한 오류 주입 로그를 보존했다. 음성5는 aggregate charge도 생략하도록 보완하여 원래 예약 누락에 맞췄고 최종13변이를 다시 검사했다. r1 상태 변화 파서가 negative03의 뒤쪽 PASS 문구를 scalar에 포함해 r2에서 경계를 수정했다. 모든 원문과 r1은 보존했고 검사 속성을 약화하지 않았다.

남은 범위: 이 수정은 이전 구간의 raw 읽기 버퍼다. 최종 SHA hex 등 임시 문자열, CSV/parser/SQLite 내용, callback이 없는 목적지 인계·standalone/offline 경로, 최초 오류 등록은7.2에 남는다. 이번 빈 구간 성공이나 원본 보존을 전체 메모리 비용·전체 출시 검증으로 확대하지 않는다.

재검사: [실제 회귀 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-history-prefix-regression-r1.ps1)의 RunName을 새 이름으로 지정한다. 형식 검증은 준비된 `<skill-dir>`와 `<repo>`에서 실행한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/HistoricalFactPrefixScratch.matrix
# SUMMARY 19 of 19 runs passed, 10 of 10 reach checks passed, 1255 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/HistoricalFactPrefixScratch.mutations
# SUMMARY 13 of 13 mutations detected
```

ACT: [소스·로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-history-prefix-verification-r1.json)에 연결했다. **7.2는 in-progress**다. 사용자 AGENTS.md·별도 감사 문서·6개 stash·F01을 보존했다. 서버·VM·설치·배포·전체 백업은 수행하지 않았다.

## 7.2 추가 — 목적지 인계 해시의 작은 예약·재시도 (2026-10-30)

PLAN: 기준 HEAD `f942c9d5dc886bee4b36d90fadfd131714740a81`. [사전 위험 평가·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-handoff-hash-plan-r1.md)에 해시 helper와 인계 controller를 별도 고위험 대상으로 분리했다. 기존 TLC READY를 확인하고 대상별 agent10분·주 담당자 통합10분, 명령별60초로 제한했다. 고정/작은 창 선택과 기존 최소값·재시도 지연 정책을 연결한 변경이며 새 Lean 산술 증명을 주장하지 않는다. 모든 형식 결과는 제한 모델의 결과다.

DO: 실제 A→B→A 인계에서 여유1바이트인데 [해시 helper](../../backend/FacilityData/spot_observation_fact.py#L1545)가 4,096바이트를 읽고 추가 예약은0인 문제를 재현했다(RED1시험·0.179초·exit1, `reproduced`). helper가 callback의 실제 양의 grant를 사용하고, 0/음수/상한 초과는 open·할당 전 거절하도록 했다. [인계 controller](../../backend/FacilityData/spot_observation_queue.py#L846)는 새 담당자의 기존 adaptive 해시 예약을 호출마다 전달한다. callback은 retired 기록에 저장하지 않는다. 일반 종료 summary의 고정4KiB callback과 None을 yield하는 기존 예약 callback은 호환된다. callback 자체가 없는 offline 경로와는 구분한다.

단순 연결 뒤 여유0 시험에서, 읽기 전 예산 거절을 수동 복구로 표시하고 thread가 끝나는 회귀도 재현했다(중간 소스의 zero-RED·0.180초·exit1). 최종 구현은 `FactPayloadBudgetExceeded`만 같은 predecessor로 1→2→4→8→16→30초 상한의 기존 방식으로 재시도한다. 예외 처리 블록을 떠난 뒤 대기해 실패 scan의 traceback을 대기 동안 붙잡지 않는다. 다른 검증 오류는 이전대로 manual 상태·오류 전파를 유지한다. 대기 중 stop을 관찰하면 다음 검증·factory를 시작하지 않고 접수 자료와 predecessor를 미완료로 보존한다. 성공한 검산 뒤에만 predecessor를 해제하고 새 writer를 만든다. 재시도 후 저장해도 실패 이력은 유지한다.

| 검사 | 결과·범위 |
|---|---|
| 실제 RED→GREEN | 여유1 시험은 읽기1/예약1로 GREEN r2·0.292초·exit0. 첫 GREEN 시도는 시험 클래스에 없는 read_rows 참조로 exit1이었으며 기존 csv.DictReader 방식으로 고쳤다. 중간 zero-RED 뒤 같은 시험 zero-GREEN·1.264초·exit0. 최초 실패 원문·중간 제품 hash를 보존한다. |
| 최종 경계 | 3시험·2.628초·exit0. 실제 API 인계의 여유0/1/4095/4096/4097, 여유0 대기 중 종료, 원본·추가 ID 보존·다른 목적지 bytes 불변·기존 변경 파일 거절을 확인했다. 양의 여유에서는 불필요한 실패0, 여유0 복구 뒤에는 실패1과 close false가 유지됐다. 종료 시 접수1/완료0·원래 payload 예약 유지·임시 processing0·factory0·retry 예정시각 해제를 확인했다. |
| helper 계약 | None/1/4095/4096 grant의 실제 같은 SHA와 0/-1/4097 거절(open0·반환1)을 확인했다. 실제 `_stop.wait`에서 `sys.exception() is None`을 확인했다. 임의 외부 traceback 참조나 전체 GC 해제를 증명하는 것은 아니다. |
| 관련 회귀 | **586시험·0 skip·514.846초·exit0**. F01을 포함하는 queue/fact 전체와 CSV·이미지·종료 관련 대상. 기록된 제품/시험26파일 실행 전후 hash 일치. 전체 health나 새 설치본 검사는 아니다. |
| [SummaryHashGrant](../../tla/SummaryHashGrant.tla) | 주 담당자 TLC **16/16설정·14/14도달·1516상태·exit0**, 의도적 오류 **15/15탐지·exit0**. |
| [DestinationHandoffBudget](../../tla/DestinationHandoffBudget.tla) | 최종 header 보완 후 주 담당자 TLC **8/8설정·9/9도달·2982상태·exit0**, 의도적 오류 **13/13탐지·exit0**. |
| 기존 exact 모델·정적 검사 | [InitialFactHashWorkspace](../../tla/InitialFactHashWorkspace.tla)의 exact callback 전제를 보존하고 source 대응 주석을 갱신했다. TLC22/22·도달14/14·1103상태, 변이16/16·exit0. 변경4파일 Ruff exit0, 프로젝트 Mypy14소스 exit0. |

TLC는 작은 설정에서 모델 단계의 순서를 탐색한 결과이며 상태 수는 실제 프로그램 실행 횟수가 아니다. helper는 Buffer1/2/3, 파일0/1/3/5, 한 reader·유한 peer·고정 기존 점유와 adaptive/exact/예약된 None/invalid0·상한초과 callback의 선택된16조건이다. 음수 grant는 native에서만 검사했다. read/hash 오류는 첫 해당 단계에 주입하며 모든 후속 chunk 오류 시점을 열거하지 않았다. 정상 readinto·고정 입력·반환하는 I/O·일반 context 정리를 가정한다. file=false는 close 시도이며 OS 핸들 종료 증명이 아니다. helper에는 stop 검사가 없으므로 이미 시작한 읽기의 취소 시간은 보장하지 않는다.

controller는 실제 matrix의 용량2·3, 초기 접수0·1·추가 접수0~2의 선택된8조건, worker1·유한 producer·peer1·선택적인 stop을 다룬다. 카운터를2에서 포화시킨 것은 유한 모델 표현이며 제품 retry 상한이 아니다. 모델의 Admit +1은 실제 직렬화 최대 사용량 검사보다 보수적인 과대근사다. 성공 done은 인계·유한 초기 drain의 논리 경계이며 실제 worker 종료·향후 접수·전체 close의 증명이 아니다. 후속 writer 초기화/append는 성공·유한하다고 추상화했다. 처음 약한 공정성만 사용한 모델에서 retry/admission/stop-any의 순수 잠금 기아 3반례가 나왔다. peer가 반복해 잠금 기회를 얻으면 결국 획득한다는 강한 공정성을 명시해 조건부 진행을 검사했다. **Python RLock이 이 공정성을 보장하거나 무조건 복구한다는 증명은 아니다.** 실제 대기 시간을 단일 timer 이벤트로 추상화하며 공간이 영원히 없으면 성공을 주장하지 않는다. stop이 관찰되기 전 경쟁이나 마지막 확인 직후의 stop은 별도 도달 상태로 허용한다.

주 담당자는 helper의15음성 대조(14상태 trace+Partial 도달 불가1)와 controller의13전체 trace, 최초 기아3개의 단계 변화를 읽고 소스에 대응했다. helper는 charge·grant·창 크기·읽기·순서·오류 후 성공·view·이중 반환·거절 전 생성·정리 정지와 원래 unbound 조합을, controller는 작업 폐기·검증 전 factory·predecessor 소실·수동 복구 오분류·오류 삼킴·예외 블록 안 대기·이력 초기화·거짓 clean·stop 무시·deadline 잔류·drain 정지를 탐지했다. 개별 추상 변이와 기아 일정은 `model-only`; 원래 unbound 읽기는 native `reproduced`, manual 오분류는 중간 연결 소스에서 native `reproduced`다. 구체적 작은 trace 전체를 실제 Python에서 재현했다는 뜻은 아니다.

실패 보존: helper 첫 matrix는 정수/문자열 None 비교의 모델 인코딩 오류(exit1), 첫 음성 trace 실행은 import 경로 오류(exit1)였다. callback 종류로 표현을 고치고 같은 설치 checker로 최종 검사를 수행했다. controller 최초 기아 반례와 공정성 변경은 위처럼 명시했다. 주 담당자가 producer 과대근사·논리 종료 한계를 최종 header에 보완한 바이트로 직접 재검사했다. 속성이나 원시 실패를 삭제해 PASS로 바꾸지 않았다. 새 모델은 Python 구현 전체·CSV/SQLite 임시 내용·SHAhex·Path/객체/RSS·암호학·파일 변조 전체·OOM/BaseException·디스크 내구성을 보장하지 않는다.

재검사: [실제 native 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-handoff-hash-regression-r1.ps1)의 RunName을 새 이름으로 지정한다. 형식 검증은 준비된 `<skill-dir>`·`<repo>`에서 다음 모델마다 수행한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SummaryHashGrant.matrix
# SUMMARY 16 of 16 runs passed, 14 of 14 reach checks passed, 1516 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SummaryHashGrant.mutations
# SUMMARY 15 of 15 mutations detected
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/DestinationHandoffBudget.matrix
# SUMMARY 8 of 8 runs passed, 9 of 9 reach checks passed, 2982 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/DestinationHandoffBudget.mutations
# SUMMARY 13 of 13 mutations detected
```

ACT: [소스·로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-handoff-hash-verification-r2.json)에 연결했다. **7.2는 in-progress**다. scan·SHAhex 등 임시 내용·직접 writer·최초 오류 등록·offline 범위가 남는다. 사용자 AGENTS.md·별도 감사 문서·6개 stash·F01을 보존했다. 서버·VM·설치·배포·전체 백업은 수행하지 않았다.

## 7.2 추가 — 운영 온도 요약의 실제 큐 소유권 확인 (2026-10-30)

PLAN: 기준 HEAD `2d88af226b389e4a7ffc253b788eeefe88d3615d`. 사용자 요청에 따라 AGENTS.md를 다시 읽고, 추가된 **Risk-Based Formal Verification**의 위험 평가·도구 READY·범위/예산·반례 분류·기존 회귀 유지 요구를 확인했다. 사용자 AGENTS.md의43줄 변경은 보존했다. 운영 summary의 세대 권한과 예약 없는 동기 writer 우회를 고위험으로 평가하고 [사전 범위·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-runtime-summary-gate-plan-r1.md)에 단일 상태 모델 대상, agent/주 담당자 각10분·검사별60초를 정했다. 새 산술 변경이 없어 Lean 대상은 추가하지 않았다.

DO: 큐가 없을 때 `allow_offline_rebuild=False`도 standalone writer의 요약을 반환하는 문제를 캐시 유무 두 조건에서 재현했다(RED1시험·2부분 실패·0.021초·exit1, `reproduced`). [엄격 조회](../../backend/FacilityData/drivers/spot_api.py#L3854)는 큐 부재 때 독립 getter 전에 `FactPersistencePending`을 발생시킨다. 조회가 큐를 임의 생성하지는 않는다. [엄격 초기화](../../backend/FacilityData/drivers/spot_api.py#L3935)는 캐시 유무와 무관하게 실제 큐를 사용하며, worker에서 예산 callback을 연결한 뒤 초기화한다. bootstrap 직후 정상 종료·전역 큐 제거를 강제한 중간 코드에서도 우회가 재현됐다(reset RED1시험·0.024초·exit1). 최종 fallback 앞의 strict 확인으로 차단했다. 명시적 offline=True의 같은/다른 경로 호환성은 유지한다. 기존 runtime 경로·이전 세대 선택·종료 토큰 검사 조건은 유지한다.

| 검사 | 실제 결과·범위 |
|---|---|
| 새로운 경계 시험 | 4시험·0.236초·exit0. 캐시 유무·호출자 밖 초기화·예약 callback의 실제 owner 결합·pending/ready/closed·원본 bytes/SHA/행1·최종 토큰·bootstrap 후 제거·명시적 offline 호환성을 확인했다. |
| 기존 CSV 시험 구성 | strict인 기존3시험이 standalone writer만 연결해 실패했다(15.723초·실패3/오류1·exit1). 실제 ready→정상 종료한 큐로 구성을 바꾸고 CSV 범위·해시·복구 판정은 유지했다. 같은3시험16.294초·exit0. |
| 종료 시험 구성·후속 경로 | 첫 관련 전체 회귀는590시험·486.940초·실패25/오류2·exit1이었다. 종료 시험의 cached writer 전용 구성이 실제 큐를 전역에 남겨 후속 종료·offline 검증에도 영향을 줬다. 해당4시험에 실제 ready 큐·정상 종료·전역 복원 fixture를 연결했다. 헤더 시험은 실제 큐 enqueue→close→strict summary를 대조한다. 변경4시험과 후속 종료/이미지/replay/validator10시험·1.201초·exit0. 원래 보존·범위·실패 판정을 낮추지 않았다. |
| 최종 관련 회귀 | **590시험·0 skip·575.569초·exit0**. F01 포함 queue/fact와 CSV·이미지·종료·선택한 schema/validator 대상. 제품/시험27파일 실행 전후 hash 일치. 이후 종료 시험의 불필요해진 local import와 빈 줄만 제거하고, 정확히 그 변경임을 바이트로 대조했다. 해당1시험0.071초·exit0과 최종4파일 Ruff exit0을 추가 확인했다. 전체 health나 설치본 검사는 아니다. |
| [RuntimeFactSummaryGate](../../tla/RuntimeFactSummaryGate.tla) | strict 호출의 독립 writer 우회 금지, lazy 큐 생성·예산 연결 순서와 선택한 경로·세대·종료 토큰 검사를 확인했다. 주 담당자 TLC17/17설정·13/13도달·218상태·exit0, 의도적 오류12/12탐지·exit0. |
| 정적 검사 | 최종 변경4파일 Ruff exit0. 제품 코드가 같은 시점의 프로젝트 Mypy14소스 exit0을 재사용했다. 이후 변경은 종료 시험 fixture뿐이며 Mypy를 불필요하게 반복하지 않았다. |

TLC는 아래17개 작은 설정에서 모델 단계의 순서를 모두 탐색한 결과이며218상태는 실제 실행 횟수가 아니다. 단일 동기 caller, 선택적인 초기화 worker1개, root 없음/현재1/교체2, 접수 수0/1, 경로 현재/과거/없음, pending/ready/failed, 잠금 사용자2개의 유한 경쟁을 다뤘다.13개 도달 조건으로 큐 부재·lazy ready/pending/failed·캐시 인수·offline·과거 경로·없는 경로·교체/접수 변경 거절·최종 토큰 거절·정상 종료·bootstrap 후 제거를 확인했다. 모델은 선택한 경쟁 지점과 반환하는 I/O·유한한 공정한 단계 실행을 가정한다. Python 잠금의 공정성을 증명하지 않는다. snapshot은 큐 잠금의 원자적 읽기로 추상화했다. root 제거가 worker 종료 전에도 가능한 일부 모델 스케줄은 실제 정상 종료 후 제거보다 넓은 추상화다. `ensure`에는 원래 post-snapshot root 검사가 없으며 **ensure와 summary의 원자성·모든 Python 전역 읽기 경쟁을 검증하지 않았다.** strict runtime query도 owner 예산으로 I/O를 할 수 있다. 이 검증은 모든 query의 무I/O를 주장하지 않는다.

주 담당자는 [전체 상태 변화](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/runtime-gate-agent-trace-deltas-r1.log)를 읽고 소스에 대조했다. 음성02(strict 우회)와12(bootstrap 후 제거 우회)는 위 native RED에 대응하는 `reproduced`이며 각 모델 스케줄 전체의 실구현 재현은 아니다. 나머지10개는 잠금 값 오류·조회 중 큐 생성·ensure bootstrap 생략·callback 전 읽기·없는 경로 수용·교체 후 게시·미종료 owner 수용·잘못된 토큰·최종 교체 무시·무한 pending의 `model-only` 대조다. [상세 소스 대응·명령·가정](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/runtime-gate-agent-audit-r1.log)을 보존했다. 초기 모델의 종료 stutter 누락과 IF 괄호 오류는 제품 결함이 아닌 모델 표현 오류로 분류하고 원문을 보존한 채 수정했다. 속성을 약화하거나 실패 기록을 삭제하지 않았다.

소스 읽기는 이전 전체 읽기의 commit/hash를 검산하고 현재까지 완전 diff와 변경 함수·호출부를 대조한 방식이다. 현재5354줄 전체를 새로 읽었다고 표현하지 않는다. 경로/CSV/hash 내용 자체·미반환 I/O·OOM/BaseException·전체 큐/drain/종료·allocator/RSS·영구 경쟁·offline 전체 예산은 이 모델의 범위 밖이다. 실제 native 시험은 모델과 별도의 근거다. 최초 실패와 기존 Starlette 경고·시험의 의도적 실패 주입 출력도 보존했다.

재검사: [실제 native 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-runtime-summary-gate-regression-r2.ps1)의 RunName을 새 이름으로 지정한다. 준비된 도구·저장소에서 다음을 실행한다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/RuntimeFactSummaryGate.matrix
# SUMMARY 17 of 17 runs passed, 13 of 13 reach checks passed, 218 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/RuntimeFactSummaryGate.mutations
# SUMMARY 12 of 12 mutations detected
```

ACT: [소스·명령·전체 로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-runtime-summary-gate-verification-r1.json)에 연결했다. **7.2는 in-progress**다. scan·SHA hex 등 임시 내용과 최초 오류 등록·offline 비용 점검은 남는다. Path·객체/RSS는7.3, 접수 전 지연은7.4로 구분하며 미검증을 완료로 옮기지 않는다. 사용자 AGENTS.md·별도 감사 문서·6개 stash·F01을 보존했다. 서버·VM·설치·배포·전체 백업은 수행하지 않았다.

## 7.2 추가 — 완료된 scan 참조 해제와 오류 등록부 비용 구분 (2026-10-30)

PLAN: 기준 HEAD `f16c5f25b2a3eb64b70c7c9972a8246dc98ed794`. 앞선 단위는 실제 큐 우회를 수정·검증해 진전이 있었다. [계측 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-cost-classification-plan-r1.md)와 [수정 위험 평가](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-scan-root-release-plan-r1.md)를 기록했다. 큐 수락·공유 예산·세대·잠금·OS close·카운터는 바꾸지 않고, 소비가 끝난 함수 지역 참조만 해제하는 독립적인 저위험 변경이다. 실제 Python frame이 직접 검증 대상이므로 새 TLA/Lean 모델을 선택하지 않았다. 기존 형식 결과를 이번 참조 해제의 증명으로 사용하지 않는다.

DO: [summary 함수](../../backend/FacilityData/spot_observation_fact.py#L1342)는 CSV 처리 후에도 reader·닫힌 handle·마지막 row/key/identity·evidence set·decoded provenance를 지역 변수에 보유하고 있었다. 넓은 Unicode 입력의 정상 해시 시점과 주입한 파싱 오류의 자기 frame에서1시험·2부분 실패·0.203초·exit1로 재현했다(`reproduced`). 파싱 종료 후 SQL 집계 전에 이7개 지역 참조를 None으로 만들고, 자신의 finally에서도 정리한다. 초기 None 선언을 포함한3대입 외의 제품 AST는 기준과 같음을 검산했다. 원본·row count·link coverage·provenance count·SHA 검사 후 GREEN1시험·0.190초·exit0. 파서의 자식/호출자 traceback을 모두 지우거나 RSS를 즉시 반환한다는 보장은 아니다.

| 실제 관찰 | 결과·해석 |
|---|---|
| 입력 크기별 scan | 수정 전 200/2000/6000행 Python traced peak104,775/550,245/1,082,747바이트. 실제 callback 예약은 hash4,096바이트뿐이었다. 입력 파싱/SQLite batch의 비용까지 예약됐다는 증거가 아니며 신규 합격 상한도 아니다. |
| 서로 다른 내용 | service2000개의 반환 문자열 내용24,766바이트, 상태 문자열2000종22,767바이트. wide20,000문자 셀10행의 입력802,154바이트·traced peak404,675바이트. 이들은 선택된 합성 입력이며 모든 현장 자료 크기를 대표하지 않는다. |
| batch 수명·공유 | 별도6000행 profile에서4096개 key/service batch의 고유 문자열 내용93,101바이트, 마지막1904개43,792바이트. 현재 행의 key/service와 마지막 batch 항목은 같은 문자열 참조였다. 두 소유자가 있다는 이유로 내용 사본2개로 세지 않는다. |
| 수정 후 수명 | 해시 시점에 batch3종은 모두 비어 있고, summary 자신의 마지막 row 참조는 없다. 헤더/카운터·범위 내용과 반환 summary1885바이트는 보존됐다. 새 native 시험은7개 지역 참조가 정상/오류 두 경우 모두 None임을 직접 확인한다. 전역 peak 감소 수치나 모든 GC 해제를 주장하지 않는다. |
| retired 반환 | 6조건 모두 원본·행·SHA를 실제 대조한 뒤 반환 문자열의 새 내용0바이트. 컨테이너는 별도다. 중간 scan의 파서·임시 문자열 비용은 남으며0바이트 결과로 이를 없다고 해석하지 않는다. |
| 최초 오류 등록 | CSV 논리 예산67,108,864바이트를 모두 예약한 상태에서도 generation/path별 첫 실패를 기록했다. entry1개 식별 SHA 내용128바이트.1000회 반복 뒤에도128바이트·실패 수1001, snapshot 문자열 동일 참조, 원본 bytes 보존. 첫 경로 hash input은 해당 임시 경로에서51/76바이트였으며 일반적인 경로 길이 상한이 아니다. |
| 등록부 증가 | entry1/10/200의 등록 traced peak2,587/16,503/320,145바이트, 해당 snapshot peak13,962/13,035/75,259바이트. 서비스 설정/경로 준비는 계측 전이고 SQLite/native/RSS·전체 프로세스는 측정하지 않았다.10건 snapshot이1건보다 작다는 관찰을 단조 증가 보장이나 보편적인 크기 산식으로 해석하지 않는다. |
| 관련 회귀·정적 검사 | **591시험·0 skip·532.107초·exit0**. F01 포함 기존 queue/fact·CSV·이미지·종료·선택 schema/validator. 제품/시험/설정의 고유26파일 실행 전후 hash 일치. 최종3파일 Ruff exit0, 프로젝트 Mypy14소스 exit0. 전체 health/빌드/설치본 시험은 아니다. |

분류: `_csv_sidecar_pending`은 실패를 설명하는 generation/path 등록부다. [등록](../../backend/FacilityData/repository.py#L2694)→[상태 snapshot](../../backend/FacilityData/repository.py#L4975)→[압력 표본](../../backend/FacilityData/repository.py#L4940)은 식별 문자열을 공유한다. 실패한 직렬화 내용은 별도의 `_csv_sidecar_recovery`와 기존 CSV reservation으로 보관하며, 그 bytes를 등록부의128바이트와 대체하지 않는다. 기존7.3에 이미 있던 등록부·Path·Python 객체 비용에 이 측정 근거를 연결한다. 새 고정 상한이나 오류 기록의 예산 의존성은 추가하지 않았다.7.3 자체는 아직 pending이다. 반면 scan 처리 중 파서·decoded JSON·SHA 임시 내용은7.2에 계속 남긴다.

관련 회귀의 최초 실행은591시험·539.440초·실패1·exit1이었다. 기존 [종료 지연 시험](../../backend/tests/test_image_shutdown_evidence.py#L1683)의 final 부분이50ms 안에 fsync 주입 지점까지 도달했다고 가정했으나 entered=false였다. 실제 receipt 준비에100ms를 주입한 동일 시험에서 같은 final 조건을 재현했다(RED0.658초·exit1). [검토안](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-scan-root-release-fixture-review-r1.md)에 따라 시험의 실제 `_start_io`를 사용하되 목표 fsync barrier 도달/다른 begin 완료를 준비 조건으로 확인한 뒤 원래50ms 대기를 시작하도록 구성했다. 운영 timeout은 변경하지 않았다. 같은100ms 주입 GREEN0.686초·exit0, 영향 module54시험14.640초·exit0, 최종3파일 Ruff exit0이다. 실제 worker 정리·exit2·미검증·늦은 I/O가 timeout을 뒤집지 못한다는 기존 판정은 유지한다. 이 재현이 최초 자연 발생 실패의 OS 지연 원인을 유일하게 확정한 것은 아니며, 확인된 시험 준비 경쟁을 제거했다는 범위다.

검산 항목 수 정정: 이전 운영 요약 단위와 이번 첫 회귀 실행기의27개 source 항목에는 shutdown 시험 경로가2번 들어 있어 실제 고유 파일은26개였다. 기존 로그/검산/당시 문구를 재작성하지 않고 여기에 정정한다. 최종 실행기는 중복을 제거했고26개 고유 경로와 각 실행 전후 bytes를 확인했다. 시험 수나 실행 결과를 바꾼 것은 아니다.

자료: [입력별 peak·내용·예약·원본 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-remaining-costs-probe-r3.json), [수정 전 별도 수명 profile](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-scan-lifetimes-r2.json), [수정 후 profile](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-scan-lifetimes-r4.json). peak 실행과 frame profile은 분리했다. profile 자체의 진단 객체 할당을 peak 수치에 혼합하지 않았다. 모든 tracemalloc 값은 Python에서 추적한 선택 실행의 관찰값이며 SQLite 내부 메모리·프로세스 RSS·OS cache·할당기 파편화를 포함한 상한이 아니다.

실패도 보존한다. 최초 probe는 외부 script 경로의 backend import 실패(exit1), 다음 probe는 hash 관찰 중 `_write_settings()`까지 포함한 도구 계측 범위 오류(exit1)였다. PYTHONPATH와 generation 취득 위치를 바로잡은 실행이6scan/4등록 조건을 완료했다(exit0). 수명 profile초안은 진단 사전의 label58바이트를 포함해 content 본문만 세는r2로 구분했고 원문은 보존했다. 수정 후 profile의 첫 관찰기가 row가 항상 dict라고 가정해 exit1이었으며 실제 None을 처리하도록 관찰기만 수정했다. 제품 첫 정적 검사에서는 None 대입에 대한 Mypy12오류(exit1)가 나왔고, 초기 None 선언으로 수명을 표현해 최종14소스 exit0을 확인했다. 합격 조건이나 원시 실패를 삭제하지 않았다.

재검사: [native 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-scan-root-release-regression-r2.ps1)의 RunName을 새 이름으로 정한다. 단일 재현은 다음과 같다.

```powershell
$env:APPDATA = Join-Path (Get-Location) '.tmp_test_appdata'
$env:SFL_CONFIG_PATH = Join-Path $env:APPDATA 'config.ini'
.\backend\.venv\Scripts\python.exe -X utf8 -B -m unittest backend.tests.test_spot_observation_fact.SpotObservationFactTests.test_summary_releases_finished_parse_roots_before_hash_and_on_failure -v -b
```

계측 재현은 `PYTHONPATH=<repo>`와 격리 APPDATA/config를 설정한다. `probe-remaining-costs-r2.py`는 기준HEAD `f16c5f25b2a3eb64b70c7c9972a8246dc98ed794`를 확인하는 수정 전 관찰이므로 그 commit의 격리 작업본·소스 hash로 재현한다. 현재 코드에서 새 관찰을 하려면 그 HEAD 확인과 결과의 기준을 명시적으로 갱신하고 별도 결과 파일명을 사용하며, 이를 옛 결과의 재현으로 표현하지 않는다. `probe-scan-lifetimes-r4.py`도 결과 파일명은 새 이름으로 지정한다. 원래 입력은 임시 폴더에서 만들고 정상 제거했으며 기존 자료는 삭제하지 않았다. probe의 assertion은 선택 입력의 원본/결과/참조 대조이며 제품 전체의 메모리 합격 판정이 아니다.

ACT: [소스·명령·로그·exit·AST/보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-scan-root-release-verification-r1.json)에 연결했다. **7.2는 in-progress**다. 처리 중 parser/JSON/SHA·offline 작업 공간이 아직 남는다. 사용자 AGENTS.md·별도 감사 문서·6개 stash·F01을 보존했다. 서버·VM·설치·배포·전체 백업은 수행하지 않았다.

## 7.2 추가 — 운영 summary CSV 파서 선예약 (2026-10-30)

PLAN: 기준 HEAD `be0756cf8c8470b0bed9c231a5c329d5afe956f4`. 사용자 요청에 따라
[AGENTS.md](../../AGENTS.md)를 전부 다시 읽고 Git diff의 **Risk-Based Formal Verification 43줄 추가**를 확인했다.
예약·읽기·오류·정리 순서와 크기 산술이 결합하므로 고위험으로 분류했다.
[사전 범위·가정·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-csv-plan-r1.md)을 먼저 정하고
`formal-verify` 스킬을 적용했다. TLC/Lean READY를 실제 확인했으며, 스킬이 요구하는 대상별 agent는
모델 파일만 수정했다. 각 agent10분·주 담당 검토10분, 명령별60초로 계획했다. Lean 담당자가 컨텍스트 복원 뒤
약2분 초과를 확인해 추가 모델 검사를 멈춘 사실도 기록한다. 이후 요청한 source 주석만 갱신했고 최종 바이트의
주 담당자 검사를 별도로 수행했다. 시간 예산을 지켰다고 표현하지 않는다. 이후 실제 성장 버퍼 p와 파일 전체 최대
용량 P를 연결하는 정리 누락을 검토하고 별도 보완 예산(agent5분·주 담당3분)을 먼저 정했다. 보완은 약4분 안에
마쳤으며 기존 예산 초과를 소급 변경하지 않는다.
최종 주 담당 변이 검사는60초 제한에 도달해 exit124/출력 미완료(`NOT VERIFIED`)였다. 추가3분 검토 예산 초과도
보존한다. 전체9개 변이·속성을 그대로 유지하고 사전 기록한150초 명령/5분 마무리 예산으로 다시 실행해 최종9/9를
확인했다. 시간초과를 통과로 세거나 느린 검사를 제거하지 않았다.

DO: [runtime summary](../../backend/FacilityData/spot_observation_fact.py#L1488)는 해시 외에는 CSV parser 공간을
예약하지 않았다. native RED1시험·3부분실패·0.045초·exit1로 재현했다(`reproduced`). 새 helper는 **같은 raw handle**을
작은 고정 창으로 훑어 가장 큰 논리 CSV 행의 UTF-8 원문 크기 N을 구하고, rewind 후 파서 작업 공간 전체 예약에 성공해야
텍스트를 읽는다. 사전 검사 예약은4,099바이트(4,096창+3바이트 BOM 확인), 파서 예약은 `8N+4P+262144`이며
`P=2**max(12,(max(1,N)-1).bit_length())`다. [CPython 3.12.6 CSV reader](https://github.com/python/cpython/blob/v3.12.6/Modules/_csv.c)의
UCS4 버퍼와 [TextIOWrapper](https://github.com/python/cpython/blob/v3.12.6/Modules/_io/textio.c)의 읽기 단계를 근거로 분리했다.
고정 codec/read 여유 및 단계별 내용량은 증명의 명시적 가정이며 CPython 내부 전체 할당의 증명이 아니다.
spool의1MiB 한도를 새 CSV 형식 제한으로 적용하지 않는다. 실제 N에 필요한 공간이 현재 예산에 없으면 읽기 전 거절한다.
N 이후 성장한 입력은 제한된 `remaining+1` **문자** probe 뒤 UTF-8 **바이트**를 검사해 거절한다.
변경된 파일의 모든 바이트를 읽기 전에 알아낸다거나 모든 probe가 N바이트 이내라고 주장하지 않는다.

검토 중 caller가 DictReader를 보유해 helper의 지역 참조 정리만으로 C field buffer가 해제되지 않는 문제를 발견했다.
native cleanup RED1시험·2부분실패·0.051초·exit1로 확인했다(`reproduced`). wrapper의 C reader·text handle 연결과
caller의 현재 row/key/identity/evidence/provenance를 예약 반환 전에 정리한다. 같은 시험 GREEN0.044초·exit0.
행 처리 후에도 매번 소비한 지역 참조를 정리하며, header·batch·counter의 공유/보관 내용은 별도 비용으로 유지한다.
현재 root의 인계 callback은 CSV의 두 예약 reason을 exact로 보존하고 hash만 기존 adaptive reason으로 전달한다.
거절 시 이전 ID·원본을 보존하는 retry/stop 계약은 유지한다. callback 없는 명시적 offline 경로는 기존 reader를 유지했다.

| 검사 | 결과·한계 |
|---|---|
| CSV 문법 대조 | 문자 a/쉼표/따옴표/CR/LF/공백/emoji의 길이0–4 조합과 BOM 유무 **5,602조건**. stdlib 기본 DictReader의 header/짧은·추가 열/빈 행/lenient quote 결과 및 논리 행 크기와 일치. 성장·정리와 함께3시험32.358초·exit0. 모든 길이의 CSV 문법 증명은 아니다. |
| 공간 경계 | 1MiB 실제 논리 행은12,845,056바이트를 예약해16MiB owner 한도 안에서 읽었다. preflight/parser 각각0·음수·한 바이트 부족·None·정확 grant의10조건과 원본 보존 확인. 큰 값은 할당하지 않는 Lean↔Python 산식28/28 대조와 함께2시험0.124초·exit0. |
| 세대 인계 | A→B→A의0/1/4095/4096/4097바이트 여유·stop 조건을 유지. 양수 hash 전용 압력은 실제 hash 단계에만 주입하고 CSV 검사를 우회하지 않았다.0여유는 실제 preflight 거절·자동 재시도·stop/원본 보존 검사.1시험6조건2.697초·exit0. |
| [SummaryCsvWorkspace](../../tla/SummaryCsvWorkspace.tla) | 주 담당 TLC **18/18구성·14/14도달·631상태**, 의도적 오류18/18탐지, 각 exit0. 작은 상태에서 모델 단계의 가능한 순서를 검사한 결과이며631은 실제 실행 횟수가 아니다. |
| [SummaryCsvBudget](../../lean/Model/SummaryCsvBudget.lean) | 크기 용량·단계별 공간·정확/부족 예약의 **10정리**, 유한 성장 조합54,925개·용량 입력8,194개. 모델의 비음수 임의 정수/명시한 단계 내용량 가정 아래 증명했다. 새 모델25선언을 포함해 기존 Lake 전체 **503선언·sorry0·추가 axiom0**, 의도적 오류9/9탐지, 각 exit0. Python 임의 정밀도 정수와28개 벡터 일치. |
| 최종 관련 회귀 | **596시험·0 skip·584.133초·exit0**. F01 포함 기존 온도 큐/fact·CSV·이미지·종료·선택 schema/validator 및 provenance. 고유26소스/시험/설정 파일 실행 전후 hash 일치. 전체 health/새 설치본 검사는 아니다. |
| 정적 검사 | 최종4파일 Ruff exit0. 제품 소스가 동일한 시점의 프로젝트 Mypy14소스 exit0을 사용했다. 이후 변경은 시험 fixture뿐이다. 첫 Mypy의 reader 타입3오류(exit1)는 Any로 lifecycle을 표현해 해소했으며 검증 실패를 PASS로 바꾸지 않았다. |

첫 관련 회귀는596시험·586.779초·오류2·exit1이었다. 두 조건 모두 기존 hash 전용 시험의 ObservedReader에 `seek`가 없었다.
실제 파일의 나머지 동작을 위임하고 작은 hash 예산을 해시 단계에 한정해 CSV 예약과 분리했다. 실제 hash 읽기의
4KiB 상한·4095거절·4096정확 승인·현재 root 청구·원본 SHA/bytes·종료 잔량 검사는 유지했다.
해당1시험0.246초·exit0 뒤 최종 관련 전체를 재실행했다. 이전 인계 hash fixture도 전체 scan에1바이트만 허용하던
조건이 새 CSV 예약을 막아 양수4조건이 실패했다(1시험14.340초·exit1). 이를 hash 단계로 한정하는 동안
callback이 CSV reason까지 hash reason으로 바꾸는 점도 native 오류2조건으로 확인해 제품의 reason 전달을 수정했다.
첫 실패·중간 실패·Starlette 경고·의도적 I/O 오류 출력은 모두 보존한다.

형식 범위: 동기 reader1개·고정 경쟁 점유·행0/1/2/3·N0/1/2/3, 정규화한 scratch2/workspace3,
정확/부족/예약된 legacy None, 선택한 행의 read/parse/consumer 오류와 이미 닫힌 handle의 close 오류를 검사했다.
계속 실행 가능한 단계가 결국 실행된다는 weak fairness와 반환하는 유한 I/O를 가정한다. 기존 CSV field-limit RLock의
협력 사용자도 결국 락을 반환한다고 가정하며, Python 락의 공정성·비협력 reader의 전역 limit 경쟁은 증명하지 않는다.
TLC는 문법/UTF-8/크기 산술을 직접 검증하지 않는다. Lean은 CPython 단계별 내용 상한을 가정해 산술을 증명한 것이며
실제 codec 구현·allocator/RSS·공유 index·중첩 JSON·외부 traceback alias·불확실한 close·OOM/BaseException·정지 syscall·
전체 owner 종료의 보장은 아니다. 관련 실제 동작은 위 native 시험의 범위로 별도 판단한다.

산술 보완은 실제 성장 capacity p와 global P를 구분한다. `p≤capacity(N)`와 기존 성장/고정 여유 가정에서
실제 성장 단계가 함수가 예약한 전체 Q 안에 든다는 연결을 추가 증명했다. p=P와 p<P를 모두 검사하며 기존 계수/성장
변이도 새 정리를 실패시킨다. 기존 frozen21항목은 동일하고 이전 record 원문을 보존했다. 새 freeze 기록에는 새 정리와
기존 미기록 선언/컴파일러 생성 항목3개도 추가돼, record가 정리1항목만 추가됐다고 표현하지 않는다.

주 담당자는 [18개 음성 추적의 전체 상태 변화](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-csv-trace-deltas-main-r1.log)를 읽어 소스에 대조했다.
04의 무예약 decode와10의 caller C reader 보유는 위 RED에 대응하는 `reproduced`이고, 나머지16개는 `model-only`다.
OpenRaw/ReserveScan/Scan/DropScratch/RefundScan은 helper의 open·선예약·raw scan·view 정리·환불,
Seek/ReserveParser/Decode는 rewind·전체 예약·reader 생성, Begin/Physical/Parse는 행 allowance·제한 probe·csv 읽기에 대응한다.
Consume/DropCaller/Restore/Detach는 caller finally·기존 field limit 복구·C reader 분리,
CloseText/RefundParser/CloseRaw는 text/raw 정리와 예약 반환·외부 idempotent close다.
13은 종료 불진행의 stuttering,16은 multiline 도달 제거라 상태 반례가 없다. Lean9개 음성도 모두 `model-only`다.
모델 최초 변이 실행의 토큰 공백 오류, Lean 최초 증명 전술 오류와 벡터 출력 CP949 해석 오류도 보존했다.
속성을 약화하거나 원시 실패를 삭제하지 않았다. 소스 읽기는 이전 전체 읽기 hash와 현재 전체 diff/변경 함수 대조를 포함하며
현재 모듈 전체를 다시 전부 읽은 것처럼 보고하지 않는다.

재검사: [최종 native 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-summary-csv-regression-r2.ps1)의 RunName을 새 이름으로 지정한다.
준비된 환경에서 형식 검사는 다음과 같다. 주 담당자는 같은 명령을 제한된 WSL wrapper로 재실행했다.

```bash
timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SummaryCsvWorkspace.matrix
# SUMMARY 18 of 18 runs passed, 14 of 14 reach checks passed, 631 distinct states in total
timeout 60s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SummaryCsvWorkspace.mutations
# SUMMARY 18 of 18 mutations detected
timeout 60s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS: 503 declarations checked, no unfinished proof (sorry), no added axiom
timeout 150s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/SummaryCsvBudget.mutations
# SUMMARY 9 of 9 mutations detected
```

최종 evidence 검산 초안은 실행 중인 자신의 stdout 로그를 빈 상태로 해시한 문제가 있었다. [차이 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-csv-manifest-review-r1.json)과 초안 r1을 보존하고, 실행 중인 감사 stdout를 제외한 r2에서 모든 기록 해시를 다시 대조한다. 처음 감사 helper의 Git 루트 prefix 처리 오류도 원본 script로 보존했다. 제품·시험·모델 바이트나596개 결과의 변경은 아니다.

ACT: [소스·명령·전체 로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-csv-verification-r2.json)에 연결한다.
**7.2는 in-progress**다. 이번 runtime summary CSV 공간을 예약했다고 JSON/hex·offline metadata의 임시 비용까지
완료한 것은 아니다. CSV 원문을 제공하는 realtime reader의 겹치는 내용도 확인 대상으로 남긴다.
초기 이력 reader/index·등록부·Path·객체/RSS는 기존7.3, 새 raw pass와 field-limit 락의 지연 영향은7.4에서 확인한다.
추가로 [잘못된 UTF-8의 예외 입력 probe](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-csv-error-input-r1.json)에서
helper가 quota를 반환한 뒤에도 caller가 받은 UnicodeDecodeError가 입력8,192바이트를 보유함을 확인했다(exit0·원본 hash 불변).
이것은 detached C buffer/자기 지역 참조와 별도의 **예외 진단 내용 수명**이며7.2의 바로 다음 보완으로 남긴다.
probe handler 종료 때 예외를 놓았으므로 영구 누출이나 실제 동시 예산 초과를 입증한 것은 아니다.
따라서 위 일반 오류 시험·모델을 모든 decoder 예외 내용의 해제/예산 증명으로 확대하지 않는다.
사용자 AGENTS.md·별도 감사 문서·6개 stash·F01을 보존했다. 서버·VM·설치·배포·전체 백업은 수행하지 않았다.


## 7.2 추가 — 디코딩 오류 입력의 예약 수명 (2026-10-30)

PLAN: 기준 HEAD `fa3af058c392b140ad3aeaf1808869de602a4f5d`. 이전 턴은 CSV 파서 선예약을 커밋하고596시험과 한정 모델을 검증한 진전이었다.
현재 소스/보호 파일을 다시 확인하고 [사전 위험·범위·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-decode-plan-r1.md)을 정했다.
오류 입력과 traceback 참조가 quota보다 오래 살 수 있으므로 고위험으로 평가해 `formal-verify`를 적용했다.
TLC READY를 다시 확인하고 target agent10분·주 담당10분, 명령90초로 제한했다.
새 산술식은 없으며 기존 `_summary_csv_workspace` 본문이 기준과 같은 AST임을 대조했다.
기존 Lean 산술 결과를 새 예외 정리의 증명으로 쓰거나, 새 Lean 검사를 했다고 보고하지 않는다.

DO: [physical reader](../../backend/FacilityData/spot_observation_fact.py#L1408)의 UTF-8 오류는 `.object` 외에
`.args`와 종료된 codec frame의 input/data/self.buffer가 입력을 붙잡을 수 있었다.
첫 [2시험 RED](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-decode-red-r1.log)는0.231초·13실패·exit1이었다.
12개 입력 조건의 예약 반환 시 도달 가능한 고유 bytes/bytearray 내용은1/16,381/16,384바이트였고,
반복된 encoding 문자열의 identity 검사도 실패했다(`reproduced`). 동일 object의 여러 참조는 중복 합산하지 않았다.
이 수치는 선택한 root에서 도달한 내용이며 프로세스 peak·새 할당량·RSS나 영구 누출의 측정이 아니다.

수정은 runtime reader의 `readline`에서 올라오는 `UnicodeDecodeError`에만 적용한다.
**같은 오류 객체**의 encoding/알려진 UTF-8 이유는 공유 상수로, object와 args 입력은 빈 bytes로 바꾼다.
chunk-relative start/end와 오류 분류·기존 context/cause를 유지하고, 원본 CSV 보존을 알리는 공유 note를 붙인다.
`traceback.clear_frames`로 종료된 decoder frame의 지역 참조를 제거한 뒤 원래 오류를 다시 올린다.
stack의 파일/행/함수 정보는 남지만, 오류 메시지의 원문 바이트 hex와 종료 프레임의 지역 데이터는 보유하지 않는다.
위치는 전체 파일 offset이 아니라 원래 decoder chunk 위치다. 알 수 없는 주입 이유는 명시적 고정 fallback으로 처리한다.
임의 사용자 codec의 모든 진단을 그대로 보존한다는 의미는 아니다. 명시적 offline reader와 caller body 오류는 건드리지 않는다.
파일 복구·원문 수정이나 오류의 성공 전환은 없으며, 기존 helper의 field limit 복구·reader/handle 정리 후에 quota를 반환한다.

| 검사 | 결과·범위 |
|---|---|
| UTF-8 재현·정리 | BOM 유무×첫/후속 chunk×invalid start/continuation/truncated의12조건. 같은 객체·encoding·위치·표준 이유·primary context/원인 chain·codec stack과 원본 bytes 보존. 반환 전 decoder 입력0, 반복 진단 상수 공유 확인. 최초 같은2시험 GREEN0.199초·exit0. |
| 호환성과 실제 caller | offline의 원래 입력·args, caller가 직접 만든 UnicodeDecodeError, 주입한 미지원 이유 fallback, 무관한 read OSError를 구분한다. 실제 closed runtime owner의 파일 bytes만 손상시키고 동일 inode/size/mtime 경계를 유지해도 잘못된 summary를 반환하지 않는다. 입력 사본0·quota0·접수/완료 수 보존·원본 불변. 최종 집중3시험0.315초·exit0. |
| Native 의도적 누락 | 제품 파일을 바꾸지 않고 메서드 source-copy만 치환했다. 이전 commit의 메서드 복원은 실제 closed caller1실패, object 정리/args 정리/clear_frames 각각 누락은 각12실패·오류0. 검출을 확인한 실행기 exit0이며 내부 unittest 결과는 의도한 실패다. 개별 변이를 별도 process exit1로 실행한 것은 아니다. 새 제품 결함이나 실제 자연 발생 오류 횟수로 세지 않는다. |
| [SummaryDecodeErrorInput](../../tla/SummaryDecodeErrorInput.tla) | 주 담당 TLC **5/5설정·11/11도달·122상태**, 의도적 오류17/17탐지, 각 exit0. 작은 모델의 단계 순서를 검사한 결과이며122는 실제 실행 횟수가 아니다. |
| 최종 관련 회귀 | **599시험·0 skip·610.573초·exit0**. F01 포함 기존 온도 큐/fact·CSV·이미지·종료·선택 schema/validator·provenance. 고유26소스/시험/설정 실행 전후 hash 일치. 전체 health·새 설치본·서버 검사는 아니다. |
| 정적 검사 | 최종3파일 Ruff exit0, 제품 소스가 같은 시점의 프로젝트 Mypy14소스 exit0. 이후 변경은 시험뿐이다. 새 수치 합격 기준이나 운영 설정 변경은 없다. |

native 대조와 원문은 [source-copy controls](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-decode-native-controls-r1.json)에 있다.
실행 전후 source SHA 일치·원래 메서드 복원을 확인했다. [실제 stdlib 근거](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-decode-stdlib-r1.json)는
CPython3.12.6 x64의 clear_frames/BufferedIncrementalDecoder/UTF-8-sig decoder 원문과 파일 hash를 기록한다.
clear_frames가 실행 중인 frame의 RuntimeError를 건너뛰는 동작을 확인했고, 현재 frame의 line 정리와 바깥 handle 정리는 별도로 유지한다.
catch를 reader leaf에 두어 종료된 decoder frame만 정리하며, 나중에 호출자 body에서 던진 오류나 기존 원인 traceback을 일괄 지우지 않는다.

주 담당자는 [17개 음성 추적 전체의 상태 변화](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-decode-trace-deltas-main-r1.log)를 읽어 source에 대조했다.
Start는 예약된 read 오류, Encoding/ReasonCache/Object/Args/Note/ClearFrames는 catch의 캐시/입력/프레임 정리,
Raise/LineFinally는 원래 오류 전파와 active frame 정리, Detach/Close/Refund는 기존 helper 정리/예약 반환,
Retain은 소비자가 오류를 보관하는 모델 단계다. 17번 close 정체는 stuttering 반례다.
03/04의 object/args 누락은 native source-copy 대조와 대응한다. clear_frames 전체 누락도 native로 재현했지만
05–07의 개별 input/data/self.buffer만 남기는 변이는 model-only다. 나머지도 단독 native 재현으로 표시하지 않는다.
전체 원래 결함은 RED와 실제 caller 대조에서 재현됐으며, 모든 의도적 변이를 현재 제품의 결함으로 표현하지 않는다.

모델 범위는 고정 설정별 반복1/2/3회·inactive frame0/1/2·공유/별도 입력 copy·이유0/1/2/fallback·위치0/1/2다.
프레임 참조는 union으로 추상화해 frame1/2의 개별 순회 자체를 증명하지 않는다.
Foreign은 context/cause 보유를 함께 추상화한 확장 경우다. stock decoder의 직접 cause는 native에서 None이며,
native는 primary context와 그 원인 chain 보존을 별도로 확인했다. 모델의 direct foreign cause를 실제 stock codec의 도달 사실로 세지 않는다.
원자적 필드 갱신, 정상적으로 반환하는 I/O/정리, 표준 built-in 오류와 clear_frames 동작을 가정한다.
계속 실행 가능한 단계가 결국 실행된다는 weak fairness 아래 유한 단계를 확인하며 취소 시간 상한의 증명이 아니다.
입력 크기를 quota가 덮는 산술·CPython 내부 전체·OOM/BaseException·custom codec·정지 I/O·불확실한 close·
외부가 복사해 보유한 traceback 내용·offline/caller body·전체 RSS는 범위 밖이다.
초기 모델의 EXCEPT 들여쓰기와 terminal self-loop 누락은 모델 표현 오류였으며 로그를 보존하고 수정했다.
속성을 약화하거나 원시 실패를 삭제하지 않았다. source는 이전 전체 읽기의 기준 hash와 현재 전체 diff/변경 함수를 대조한 근거를 포함한다.

재검사: [native 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-summary-decode-regression-r1.ps1)는 RunName을 새 이름으로 정한다.
준비된 도구에서는 다음을 사용한다.

```bash
timeout 90s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SummaryDecodeErrorInput.matrix
# SUMMARY 5 of 5 runs passed, 11 of 11 reach checks passed, 122 distinct states in total
timeout 90s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SummaryDecodeErrorInput.mutations
# SUMMARY 17 of 17 mutations detected
```

ACT: [소스·명령·전체 로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-decode-verification-r1.json)에 연결한다.
**7.2는 in-progress**다. 표준 runtime UTF-8 오류 입력의 보유는 이번 단위로 보완했고 JSON 해석·SHA hex·offline metadata와
realtime reader의 겹치는 내용은 남는다. 초기 reader/index·등록부/객체/RSS는 기존7.3, 접수 전 지연은7.4로 구분한다.
사용자 AGENTS.md·별도 감사 문서·6개 stash·F01을 보존했다. 서버·VM·설치·배포·전체 백업은 수행하지 않았다.



## 7.2 추가 — 운영 summary 진단 JSON의 작업 공간과 수명 (2026-10-30~11-03)

PLAN: 종료 온도 summary의 CSV 예약만으로 `diagnostics_missing_fields`, `spot_diagnostic_evidence_codes`,
`evidence_provenance_json`의 추가 문자열 해석을 설명할 수 없는 경계를 확인했다.
큰 escape/Unicode provenance를 읽는 실제 CSV 재현에서 `json.loads` 전에 추가 예약이 없었다.
이는 **reproduced**: 수정 전 실제 함수가 결정적 시험에서 실패한 경우다. 원래 RED는1시험·1실패·0.067초·exit1이며,
당시 예상치1,049,508은 초기 제안 산식이다. 최종16/12계수의 증거로 이 옛 숫자를 재사용하지 않는다.
실제 RSS 초과나 전체 메모리 손실을 관찰했다는 의미도 아니다.

추가 위험은 예약 거절 뒤 해석 시작, short grant 수용, 완료된 parser frame이나 반환값에 decoded 문자열이 남은 채
예약을 반환하는 순서다. 기존 unit test 외에 가능한 오류·반환 순서와 산술 경계를 검사할 가치가 있어 고위험으로 평가했다.
Count·공정 상태·sentinel·TTL·이력 커서·설정 세대 전환 로직은 이 변경에서 수정하지 않았다.
도구 준비의 READY를 확인한 뒤 protocol/산술을 다른 담당자에게 맡겼고, 주 담당자가 소스 대응·음성 추적·최종 검사를 통합했다.

DO: [summary leaf](../../backend/FacilityData/spot_observation_fact.py#L1363)는 원문의 길이만 세고,
기존 CSV 예약의 여유를 제외한 부족분을 해석 전에 추가 예약한다. `None` grant의 기존 전체 예약 계약·정확한 grant를 유지하고,
짧거나 음수인 grant·거절에서는 해석을 시작하지 않는다. 부족분0이면 callback을 부르지 않는다.
반환은 모듈에 이미 있는 canonical 필드 이름과 두 정수 count만 허용한다. 일반 해석 오류는 같은 객체로 다시 던지되
완료된 해석 frame과 현재 leaf의 decoded 참조를 정리한 뒤 추가 예약을 반환한다. 거절 경로의 빌린 row는 바깥 CSV 예약으로
보호되고 CSV 반환 전에 해제된다. 파일 내용·ID·온도/이미지 수집 주기·큐 한도·운영 설정은 바꾸지 않았다.
JSON 배열에서 non-string 값은 지원 진단 이름이 될 수 없어 임의 `repr`로 만들지 않는다.
[missing parser](../../backend/FacilityData/spot_diagnostics.py#L184)와 evidence parser의 명시적 iterable/custom-object 호출 계약은 유지한다.

내용량의 기호는 raw CSV logical record 최대 bytes `N`, C CSV field capacity `P`, 두 JSON 배열의 합산 문자 수 `M`,
provenance 문자 수 `V`다. 기존 `Q=8N+4P+262144`는 변경하지 않았고 추가분은 `max(0,16M+12V-4N)`이다.
CSV row4N·C field4P가 살아 있는 시점의 나머지4N을 한 번만 재사용한다.
[CPython3.12.6 JSON C 원문](https://raw.githubusercontent.com/python/cpython/v3.12.6/Modules/_json.c)과
[UnicodeWriter 원문](https://raw.githubusercontent.com/python/cpython/v3.12.6/Objects/unicodeobject.c)을 대조했다.
Windows의 old/new 문자 buffer capacity를 각각1.5J 이하·문자 폭4 이하로 가정해12J,
배열 strip 사본4M을 추가한16M+12V를 쓴다. 이미 완성된 문자열도 이 내용 envelope에 포함한다.
이 capacity·row·fixed 가정은 증명에 주어진 전제이며 C allocator/Unicode 구현 자체의 증명이 아니다.
container·scalar·terminator·allocator·객체/RSS 비용은 기존7.3으로 구분한다.
첫44M+8V안과 다음12M+8V안은 폐기된 제안으로 원문·로그를 보존한다. chunks/join 가정을 실제 UnicodeWriter에 맞춰 수정했으며
속성을 약화하지 않았다. 최초 freeze 미완료 상태에서 계산식 정정 후 새 statement freeze를 했고, freeze 자체는 증명 통과가 아니다.

CHECK: 형식 모델은 손으로 작성한 소스 대응이며 프로그램 전체의 정확성을 보장하지 않는다.
TLC는 아래 작은 크기에서 모델 단계의 가능한 순서를 검사했다. 상태 수는 실제 실행 횟수가 아니다.
Lean은 명시한 전제 아래 모든 자연수 입력에 대해 식을 증명했다. 유한 입력 전수 확인과 구분한다.
의도적 오류 검사는 모델 사본에 잘못된 처리를 넣어 검사가 실패하는지 확인한 것이다.

| 대상 | 확인한 속성·범위와 판정 |
|---|---|
| [SummaryJsonWorkspace](../../tla/SummaryJsonWorkspace.tla) | 추가 예약 전 해석 금지, 중복 청구 방지, decoded local/완료 frame 정리 후 반환, borrowed row의 바깥 CSV 예약 내 수명, canonical 출력, 같은 오류/context 전파, 한 번 반환, 다음 행의 깨끗한 시작. 주 담당 **11/11설정·11/11도달·339상태·exit0**, 의도적 오류18/18탐지·exit0. Rows1/2/3, E0/1/3/5, 고정 다른 점유량, exact/legacy-None/short/negative/enter/capacity denial, phase1~4 오류를 다룬다. 계속 실행 가능한 단계가 결국 실행된다는 weak fairness와 정상 반환하는 정리를 가정하며 시간 상한은 증명하지 않는다. |
| [SummaryJsonBudget](../../lean/Model/SummaryJsonBudget.lean) | signed max와 자연수 뺄셈의 일치, 여유 내0·부족시 양수, 추가분 상한, row≤4N·field≤4P·JSON≤16M+12V·fixed≤262144 아래 합산 내용 coverage, JSON없음0, 정확 quota 허용·1부족 거절의 **정리8개**. 주 담당 전체 프로젝트 **523선언·미완성 증명/허용되지 않은 공리0·exit0**, 의도적 오류10/10탐지·exit0. 유한 검색2,793입력과 native32벡터도 일치. Python arbitrary integer와 Lean Nat이며2³²/2⁶⁴ 초과는 산술 확인만 했다. 거대한 실제 할당/운영 quota 입장을 시험한 것이 아니다. |
| Native 검사 | 최종 집중5시험0.337초·exit0. real CSV·0/음수/short/denial/None/exact/일반 오류·동일 오류와 frame/local 정리·canonical 이름·offline 호환·JSON non-string33조건·명시적 iterable 계약을 대조했다. 실제 closed owner의 공유 예산 포화 때 JSON 해석 전 거절하고 공간 확보 후 같은 원본 검산에 성공했다. accepted/completed 보존·최종 예약0·원본 불변을 확인했다. |
| 최종 관련 회귀 | **617시험·0 skip·578.967초·exit0**(2026-10-30). F01 포함 기존 큐/fact·CSV·이미지·종료·schema/validator·provenance·진단 reason. 고유35소스/시험/설정의 전후/current hash를 대조했다. 최종 Ruff4파일·프로젝트 Mypy14소스 exit0. 전체 health·build·설치·서버 QA 결과는 아니다. |

주 담당자는 [18개 반례의 상태 변화 전체](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/summary-json-agent-counterexample-deltas-r2.log)를 읽고 source에 대조했다.
Start/Request/Enter/Check는 row 인계·추가 예약·grant 검사, Parse/Counts는 해석·canonical 결과,
Frames/Locals/Refund는 완료 frame·현재 leaf 정리와 추가 반환, OuterFinally/DropRow/BaseRefund는 바깥 CSV 정리/반환이다.
04 예약 누락은 실제 RED와 대응한다. 06 short 검사·07 local·08 frame 누락은 각각 native source-copy control에서도 실패를 확인했다.
나머지 개별 단계 변이는 **model-only**로 분류한다. 의도적으로 빠뜨린 소스 사본을 현재 제품 결함으로 세지 않는다.
같은 함수를 메모리에서 치환한 [native controls](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-json-native-controls-r2.json)는
예약/short/local/frame/non-string 렌더링2종의6개에서 예상 failure수1/3/3/1/1/1·errors0을 확인했다.
실행기 exit0은 예상 실패를 확인했다는 뜻이며 각 변이를 별도 process exit1로 실행한 것은 아니다.
custom non-string 객체 주입은 통제된 시험이며 stdlib JSON이 그런 객체를 생성한다는 뜻이 아니다.

[선택 입력의 native probe](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-json-probe-r2.json)는30조건에서 peak최대6,292,389B를 관찰했다.
모두16M+12V+262144 안에 있었지만 임의 JSON/전체 RSS 상한의 증거는 아니다. 이전 probe의 CSV/field 총계는 projection이며
실제로 동시에 할당해 상한 초과를 관찰한 것으로 표현하지 않는다. 32개 Lean 출력 벡터는 실제 `_summary_json_workspace`와
`_summary_csv_workspace`의 native 기대값 시험에 연결했고 큰 숫자의 실제 payload를 만들지 않았다.
프로토콜은 source capacity 산술·CPython·offline 경로를 증명하지 않고, 산술은 순서·alias·custom hook·OOM/BaseException·외부 traceback 사본·
무기한 I/O·전체 수집/종료를 증명하지 않는다. source 전체 읽기는 이전 전체 파일 hash와 최종 전체 diff·변경 함수 재읽기의 결합 근거이며,
최종 파일을 통째로 새로 읽었다고 주장하지 않는다. 최종 source hash·가정·대응 범위는 모델 header에 둔다.

환경 실패도 보존했다. 첫 TLC matrix는 도중 exit1, 첫 mutations는 WSL 재시작 관찰 후 중단됐고 이후 별도 실행을 통과했다.
정확한 WSL 재시작 원인은 미확정이다. Lean freeze의 초기 무출력/실행 경로 실패·Int 정규화 tactic 오류와 수정,
check-r2 무출력 exit1·check-r3 exit-1073741571을 통과로 표시하지 않는다. native fixture의 잘못된 private attribute와
첫 Mypy 새 typing 오류도 고친 뒤 최종 검사를 수행했다. 재개 후 주 담당이 형식 검사를 직렬 실행해 위 결과를 얻었다.
초기 대상별10분과 source 정정 후 추가10분의 작업 예산·TLC90초/Lean150초 명령 제한은 준비안에 기록했다.
10월30일 중단까지의 미완료와11월3일 재개 후 최종 감사를 구분하며 전체가10분 안에 끝났다고 표현하지 않는다.
최종 기록 감사r1은 첫 Lean VECTOR의 파일 위치 접두사를 누락한 정규식 때문에31개만 읽어 exit1이었다. r2는 해당 접두사를 허용하고32개의 출력/기대값을 대조한다. 원래 실패와 두 실행기 원문을 보존한다.
환경 재부팅·설정 변경·도구 추가 설치는 하지 않았다.

진단 파일 직접 Mypy는 기존 오류3개(130/158/209)로 exit1이다. baseline68d0의130/158/208에서도 같은 오류를 재현했다.
프로젝트 기본 검사 통과와 구분해 [11.2 미완료](http-persistence-integrity-remaining-20261028.report.md#u08--시험-정비명세-대응최종-검사설치본)에 남긴다.
이번 수정이 오류3개를 새로 만든 것은 아니며 이 단위에서 무관한 함수를 고치지 않았다.

재검사: [native 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-summary-json-regression-r1.ps1)의 runName을 새 이름으로 바꾼다.
도구가 준비된 환경에서 다음을 사용한다. `<repo>`는 저장소 절대경로, `<skill-dir>`는 formal-verify 스킬 경로다.

```bash
timeout 90s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SummaryJsonWorkspace.matrix
# SUMMARY 11 of 11 runs passed, 11 of 11 reach checks passed, 339 distinct states in total
timeout 90s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SummaryJsonWorkspace.mutations
# SUMMARY 18 of 18 mutations detected
timeout 150s bash <skill-dir>/scripts/lean-check.sh <repo>/lean
# PASS <repo>/lean: 523 declarations checked, no unfinished proof (sorry), no added axiom
timeout 150s python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/SummaryJsonBudget.mutations
# SUMMARY 10 of 10 mutations detected
```

TLC 실행의 일회성 JVM heap512MiB 조건과 정확한 명령·전체 로그·exit는
[최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-json-verification-r1.json)에 연결한다.
기존 CSV 산식·기존 형식 모델·사용자 AGENTS.md·별도 감사 문서·6개 stash·F01을 보존했다.
서버·VM·설치·배포·전체 백업은 수행하지 않았다. **7.2는 in-progress**이며 이 단위를 전체 완료로 올리지 않는다.



## 7.2 추가 — 종료 검산 SHA 문자열의 임시 예약 (2026-11-03)

PLAN: 기준 HEAD `da961ee47c5cb7c5614c69120811645727ebfd34`에서 실제 closed owner/API를 재현했다.
읽기 버퍼 예약이 반환된 뒤 새64자 SHA를 만드는 시점의 root processing/budget은 모두0이었다.
이는 **reproduced**: 현재 호출 경로의 누락을 결정적 native 시험으로 재현했다는 뜻이며 실제 RSS 초과·CSV 손상·관측 손실을 뜻하지 않는다.
사전 probe1시험·0.201초·exit1에 이어 기존 시험에 고정한 RED1시험·0.105초·exit1,
최소 수정 후 같은 시험 GREEN1시험·0.101초·exit0이다. 원문·소스·원본 CSV 보존을 대조했다.
[위험 평가·시간 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-hex-plan-r1.md)은
예약·오류 프레임·반환 내용의 수명을 고위험 protocol로 정했다. 도구 READY를 확인하고 모델 담당1명과 주 담당 통합으로 수행했다.

DO: [SHA 비교 leaf](../../backend/FacilityData/spot_observation_fact.py#L1771)는64 ASCII 문자 내용을 생성 전에 예약하고,
정확 grant와 기존 owned-None 계약을 수용한다. short/0/음수/거절은 hexdigest 전에 중단한다.
반환값은 bool뿐이며 임시 문자열 local과 오류를 낸 완료 frame을 정리한 뒤 예약을 반환한다. 원래 예외 객체·기존 cause는 유지한다.
64는 stdlib SHA256 digest_size32×2를 native로 확인한 고정 길이다. 새로운 변수 산술·Lean 정리 통과를 주장하지 않는다.
hash-state·객체·allocator·RSS는7.3 범위다. Count·공정 상태·sentinel·캐시/TTL·커서·설정 세대 로직은 변경하지 않았다.

[종료/retired 호출자](../../backend/FacilityData/spot_observation_queue.py#L107)는 이미 보유한 expected SHA를 전달한다.
파일을 다시 읽고 실제 digest와 비교한 후 그 canonical 문자열 자체를 반환한다. 기존 identity·모든 manifest 필드 대조와
가변 container 분리는 유지한다. 문자열 재사용 때문에 실제 해시 검사를 생략하지 않는다.
[과거 구간 검산](../../backend/FacilityData/spot_observation_queue.py#L131)도 원래 구간만 읽고 읽기 예약을 반환한 뒤 같은 leaf로 비교한다.
빈 prefix도64바이트의 비교 단계가 필요하다. 기존0바이트 read window는 유지하고 free0 성공 기대만 새 비용에 맞춰 수정했다.
읽기와 비교는 순차적이므로 요구 여유는 두 크기의 합이 아닌 각각의 단계에 달렸다.
실제 인계의1바이트 읽기 창·예산 거절 후 재시도·stop·기존 실패 이력은 그대로 확인했다.

기존 standalone/offline 함수는 expected SHA 없이 새 문자열을 돌려주는 호환 계약을 유지한다.
그 경로의 retained 출력에 공유 예산 보장을 새로 부여한 것으로 표현하지 않는다. callback이 있더라도 expected SHA 없는 직접 호출의
임시/반환 비용은 이번 strict runtime 검산의 보장 범위가 아니며 남은7.2에서 점검한다. 운영 수집 주기·한도·서버 설정은 변경하지 않았다.

| 검사 | 결과와 의미 |
|---|---|
| Native 집중 | 9시험·3.941초·exit0. 64/None/63/0/-1/denied/error/mismatch, 생성 이전 예약과 읽기 이후 비교, 같은 오류/cause, 완료 frame/local 정리·한 번 반환, canonical identity·legacy/missing 출력 호환, prefix0/1/8191/8192/8193과 원본 보존을 확인했다. 실제 root·closed/retired 검산·1바이트 인계/예산 재시도·원래 파일 변경 거절·기존 container 분리 시험을 포함했다. |
| [SummaryHexLifetime](../../tla/SummaryHexLifetime.tla) | 주 담당 TLC **12/12설정·13/13도달·361상태·exit0**, 의도적 오류18/18탐지·exit0. 작은 모델 크기에서 단계의 가능한 순서를 검사한 결과이며361은 실제 실행 횟수가 아니다. 예약 전 생성 금지, 내용 정리 후 반환, 읽기와 비교의 분리, 원래 오류 전파, 한 번 반환, mismatch 성공 금지와 canonical 반환을 확인했다. |
| 최종 관련 회귀 | **620시험·0 skip·552.282초·exit0**. F01 포함 기존35소스/시험/설정의 실행 전후/current hash를 대조했다. 최종 Ruff4파일과 제품 소스가 같은 시점의 프로젝트 Mypy14소스 exit0. 전체 health·새 build/설치·서버 QA 결과는 아니다. 기존 직접 Mypy 오류는11.2에 유지한다. |

모델은 Calls1/2/3, 읽기 창0/1/3, 실제64자를 추상화한 Hex1/2, 고정 다른 점유량을 다룬다.
exact/owned-None/short/negative/enter·capacity denial, 같은 값/불일치, read/render/compare 오류 세 지점을 선택했다.
계속 실행 가능한 단계가 결국 실행된다는 weak fairness와 정상 반환하는 I/O·정리를 가정한다. 시간 상한의 증명이 아니다.
render/compare 오류는 통제된 native 주입을 과대근사하며 stdlib SHA/str이 그 일반 Python 오류를 실제로 낸다는 뜻이 아니다.
암호학·파일 snapshot 일관성·SQL/index·전체 owner lifecycle·arbitrary foreign copy/hook·OOM/BaseException·RSS/allocator와
standalone/offline 비예약 출력은 범위 밖이다. 모델 header에 전체 소스 읽기·최종 hash·가정·소스 위치를 연결했다.

주 담당자는 [18개 반례 전체의 상태 변화](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/summary-hex-agent-counterexample-deltas-r2.log)를 읽고 소스에 대응했다.
ReadEnter/Build/Clean/Refund는 digest/prefix의 읽기와 정리, HexEnter/Check/Render/Compare는 leaf의 예약·grant·생성·비교,
Frames/Local/HexRefund는 완료 frame/active local 정리와 반환, Caller는 expected SHA 반환 또는 mismatch 처리다.
03 원래 예약 누락은 실제 RED에 대응한다. 07 short·08 local·09 frame·11 canonical·12 mismatch는
[native source-copy controls](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-hex-native-controls-r1.json)와 의미상 대응한다.
그 외 개별 변이는 **model-only**이며 현재 제품 결함으로 세지 않는다. 18은 Local 단계의 영구 정체다.
Native 사본6종은 failure8/3/3/1/3/1·errors0을 확인했다. 실행기 exit0은 예상 실패를 확인했다는 뜻이며 각 사본을 별도 process exit1로 실행한 것은 아니다.
원래 함수 복원·제품 hash 불변을 확인했다. custom Digest 주입과 원래 제품에서 자연 발생한 오류를 구분한다.

초기 trace delta 축약기r1은 substring으로 선택된 두 mismatch 실행 사이에서 이전 delta를 유지했다.
raw trace·r1을 보존하고 r2에서 각 초기 상태를 다시 출력했다. TLC 실패나 모델 속성 변경을 통과로 숨긴 것이 아니다.
모델 담당/주 담당의 matrix·mutations 검사는 모두 exit0이었고 범위를 약화하지 않았다.
대상별10분/통합10분의 형식 작업 예산과 명령별90초 제한을 정했다. Native 회귀 시간과 혼합하지 않는다.

재검사: [native 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-summary-hex-regression-r1.ps1)의 runName을 새 이름으로 정한다.
도구가 준비된 환경에서는 다음을 사용한다. 실제 TLC 실행의 일회성 JVM heap512MiB 조건과 정확한 명령은 최종 검산에 있다.

```bash
timeout 90s bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/SummaryHexLifetime.matrix
# SUMMARY 12 of 12 runs passed, 13 of 13 reach checks passed, 361 distinct states in total
timeout 90s python3 <skill-dir>/scripts/mutate.py <repo>/tla/SummaryHexLifetime.mutations
# SUMMARY 18 of 18 mutations detected
```

ACT: [소스·명령·전체 로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-summary-hex-verification-r1.json)에 연결한다.
사용자 AGENTS.md·별도 감사 문서·6개 stash·F01·이전 형식 모델을 보존했다. 서버·VM·설치·배포·전체 백업은 하지 않았다.
**7.2는 in-progress**다. standalone/offline SHA 출력·metadata·realtime reader의 중첩 내용은 남는다.



## 7.2 추가 — realtime CSV reader 예약·정리와 최신 요청 재시도 (2026-11-03)

기준 HEAD는 `c12a7ee94f001d1ecc5bc94a5b397b02ed5560ff`다. **7.2의 부분 구현·검증이며 전체 완료가 아니다.**
실제 strict CSV service에서 2MiB 제품번호가 접수·저장되고 등록된 metadata가 존재하는 경로를 재현했다.
반환된 제품번호 내용만2,097,152바이트인데 당시 CSV 총 예약은243,677바이트였다.
SPOT 예약0은 별도 owner의 값이며 CSV 여유가 아니다. 원본 CSV·fact는 변하지 않았다.
이는 입력이 큰 실제 접수 경로에서 **재현됨(`reproduced`)**이며 RSS 초과·데이터 손상을 확정한 결과가 아니다.

[CSV 서비스](../../backend/FacilityData/repository.py#L1707)는 기존 bounded CSV helper를 재사용하고
CSV64MiB 예산을 전체 소비자 범위 동안 유지한다. EOF만으로 C 파서 필드 버퍼의 예약을 돌려주지 않는다.
완료된 오류 프레임·헤더·C reader·마지막 행의 참조를 정리한 뒤 반환한다. 마지막 행의 sequence만 해석하는 기존 동작,
0·이전 행의 잘못된 sequence·빈 CSV·잘못된 마지막 행·Unicode/multiline·디코딩 오류의 호환성도 검사했다.
SPOT16MiB root는 별개이며 두 예산을 합쳐 여유로 쓰지 않는다. 기존 문자 크기 산식은 변경하지 않았다.

기존 staging-budget 회귀가 새 reader 거절 단계에서 최신 갱신 이유를 잃고 이전 이유를 게시하는 오류를 드러냈다.
generation·정확한 receipt 객체·파일 identity·예상 크기·SHA가 모두 같은 등록 원본일 때만 실패와 최신 요청을 함께 기록한다.
기존 due worker가 유입 없이 재시도하며, 요청이 남아 있으면 예전 staged snapshot으로 대신 복구하지 않는다.
이 과정의 첫 수정은 nonreentrant runtime Lock을 재획득해 로컬 시험을 멈추게 했다. 해당 시험 프로세스만 식별·중단한
[기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-reader-deadlock-r1.json)을 보존했다.
기존 잠금 내부 본문을 private locked helper로 그대로 분리했고 AST 동일성을 검사했다.
새 GuardedLock 시험은 같은 실수를 무한 대기 대신 assertion으로 탐지한다. 운영 프로세스를 중단한 것이 아니다.

### 실제 코드 검사

- native RED1개·1.453초·실패1·exit1 → 최소 예약 수정 후 GREEN1개·1.859초·exit0.
  당시 CSV 예약은34,064,109바이트였고 원본 CSV·fact가 같았다. 이 호출의 동기 처리 지연을 poll 성능 통과로 해석하지 않는다.
- 새 수명 시험과 최신 요청·5가지 source guard 시험, EOF/조기 반환/일반 오류/정확한 한도/1바이트 부족,
  반환 후 reader shell의 header/C reader 분리, 디코딩 오류, 마지막 행 해석을 확인했다.
- 실제 코드 사본의 보호를 제거한 native 음성 제어8개를 모두 탐지했다. 예약·완료 프레임·헤더·fallback 행·최신 이유·SHA guard·잠금 재획득·중첩 필드 제한을
  제거/변경한 사본에서 예상 assertion 실패를 확인했고 오류0, 원본 소스 hash 불변이었다. 제품 코드의 새로운 결함8개라는 뜻은 아니다.
- 최신 관련 native 회귀는 **625개·0 skip·553.214초·실패1·exit1**이다(624개 통과). F01 포함,35개 관련 소스의 실행 전후 hash 일치.
  대상은 이전620개 관련 실행에 실제 CSV/owner 재현1개와 CSV service 경계4개를 더한 범위이며 전체 health가 아니다.
- Ruff 제품/시험3파일 exit0, 프로젝트 기본 Mypy14소스 exit0. 최종 제품 소스에서 검사했다.
  변경하지 않은 diagnostics/config 직접 Mypy의 기존 오류3/2개는11.2에 유지하며 이번에 반복 실행하지 않았다.
- 최초 기존 집중 검사7개 중 실패2개는 바이너리 읽기로 바뀐 파일 교체 주입의 r/rb 대응과 최신 이유 손실이었다.
  전자는 주입 경로만 r/rb에 맞췄고 거절 assertion을 유지했다. 후자는 제품을 수정했다.
  중간 fixture mode 오류·활성 probe128바이트를 reader 누출로 오해한 assertion·native 음성 제어의 field-limit 부수 오류도
  로그에 보존했다. 마지막 검사는 probe의 독립 예약과 reader 예약을 구분하고 stop 뒤 총 예약0을 요구한다.

### 전체 회귀에서 확인한 추가 경계

첫 전체 관련 실행은624개·541.290초·실패1/오류1·exit1이었다. 큰200,000행 CSV의 안쪽 offline fact reader가
바깥의 작은 record field-limit를 상속받아 초기화되지 않았다. 바깥 bounded record 검사와 예약은 유지하면서,
소비자 범위에는 기존64MiB field-limit를 중첩해 복원했다. 실제 대용량 검산은1개·18.573초·exit0으로 다시 통과했고
작은 바깥 CSV 안에서 더 큰 offline 필드를 읽는 native 제어도 추가했다. 모델의 override는 이 같은 스레드의
두 중첩 RLock 범위를 한 구간으로 추상화한다. 수치 field-limit 호환성은 native 시험으로 확인하며 새 모델 정리로 주장하지 않는다.

다른 실패는 약4MiB 단일 필드가 저장된 뒤 읽기 workspace67,375,320바이트와 기존 점유244,568바이트가
CSV64MiB 예산에 들어오지 않은 경우다. 한도를 올리거나 정상 종료로 표시하지 않았다. 기존 joined metadata 시험은
원래 목적의 접수/조합 메모리 계측을 위해 sidecar를 명시적으로 끄고, 새 별도 시험은 동일한 큰 입력의 접수·저장 후
종료 실패·finalized=false·manifest-refresh-failed·실패 이력·producer/첫 sample 식별·원본 CSV 보존을 요구한다.
이는 큰 접수 입력이 항상 최종 읽기 예산에도 들어간다는 보장이 없다는 제한이다. 이 한계는7.2의 최종 범위 검토에 남긴다.
처음 추가 fixture에서 실제 receipt에 없는 sample_seq를 참조한 오류도 보존하고 producer_seq/instance와 저장 sample을 따로 대조하도록 수정했다.

재실행 r2는625개·560.721초·오류1·exit1이었다. 수정한 두 경계는 통과했지만 기존
`test_busy_image_file_does_not_hold_csv_startup`의 opening.result(timeout=.5)에서 TimeoutError가 났다.
제품·원래 시험·시간 제한을 변경하지 않은 집중5회는0.504초·exit0이었다. 직접 원인은 확정하지 않았으며
원래 실패 기록을 보존한다. 현재 source hash 그대로 전체 관련 검사를 다시 실행해 최종 결과를 아래에 연결한다.
세 번째 전체 실행은625개·553.214초·실패1·exit1이었다. 기존
`test_control_and_partial_lifespan_cleanup_overlap_without_mixing_receipts`가 기대_exit(0) 대신_exit(2)를 기록했다.
원래 제품/시험/시간 제한을 바꾸지 않은 진단 집중20회는4.997초·실패0·오류0이었고, 새 CSV reader 호출0도 확인했다.
직접 원인은 여전히 미확정이며 선택된 집중 통과로 전체 실패를 PASS로 바꾸지 않는다.
추가 전체 반복은 중단하고 아래 결과를 실제 실패로 유지한다. 최종 health/11.2에서 두 실패 이력을 확인해야 한다.

### 위험 평가와 형식 검증

자원 소유권·중첩 예산·정리 순서·실패/재시도/잠금은 높은 위험이다. 상태 모델은 테스트가 고정한 실행 외의 작은 순서 조합을 검사한다.
AGENTS.md의 새 지침과 `agent-formal-verify` 스킬에 따라 도구 READY를 확인하고 대상별 agent를 사용했다.
동일 파일·운영 상태 변경은 병렬로 하지 않았다. WSL 검사는512MiB heap·명령별90초로 직렬 실행했고 주 담당자가 최종 파일을 다시 검사했다.
reader의 초기10분이 전체 소스 읽기에 소요돼10분을 한 번 연장한 사실은 실행 계획 보완 기록에 남겼다.

TLC의 통과는 **명시된 작은 설정에서 모델에 표현한 순서를 전부 조사해 위반을 찾지 못했다**는 뜻이다.
상태 수는 실제 프로그램 시험 횟수가 아니다. mutation은 모델 사본에 의도한 오류를 심어 검사가 실패할 수 있음을 확인한다.

| 모델 | 코드에서 확인한 속성과 경계 | 최종 결과 |
|---|---|---|
| [RealtimeCsvReaderScope](../../tla/RealtimeCsvReaderScope.tla) | 선택된 Calls/Rows0–3, 고정 다른 CSV 점유, scan/parser 거절, 읽기·decode·소비자·변환 오류, 조기 반환·EOF·반복. 생성 전 예약, 전체 소비자 범위 과금, header/C buffer/행/완료 프레임 정리 뒤 한 번 반환, 같은 오류·문맥/순서 유지. 소비자가 결국 반환할 때 정리가 끝난다는 조건부 속성. | 16/16 설정·10/10 도달 조건·520상태, mutation14/14; root 재실행 각각 exit0 |
| [ManifestReaderBudgetRetry](../../tla/ManifestReaderBudgetRetry.tla) | 요청1–2개·실패0/1/5회·기존 stage 유무·5가지 원본 변경. U→R 잠금, 원본 검증, 실패/요청의 원자 게시, 최신 serial 이유, 예전 stage 제외, 이력 유지,30초 backoff 상한. 여유 회복 뒤 유입 없이 복구. | 9/9 설정·5/5 도달 조건·1,356상태, mutation13/13; root 재실행 각각 exit0 |

각 도달 조건의 선택 설정·최단 길이는 root matrix 로그, 전체 반례 상태는 보존된 negative 로그와 검산 manifest에 한 번 연결한다.
주 담당자가 모든 축약 상태를 읽고 source 이벤트와 대조했다. reader의14개·retry의13개 반례는 **의도한 model-only 제어**다.
실제 예약 누락·중간 코드의 잠금 재획득·최신 이유 손실은 native 재현/회귀 근거로 따로 구분한다.
5가지 receipt 변경은 native 주입이며, pending 접수 뒤 임의 재바인딩을 허용하는 실제 호출자가 있다는 주장은 하지 않는다.
처음 CRLF 때문에 spec/script 경로를 못 찾았던 negative 수집은 runner 오류로 보존하고, 실제 반례로 세지 않았다.
새 LF 수집의27개 로그에서 invariant 위반 또는 deadlock과 예상 checker exit1을 확인했다.

기존 CSV workspace 산식의 충분성은 별도 산술 증명의 **외부 가정**으로 재사용했다. 새 Lean 증명은 없다.
표준 정리의 반환·자원 해제, 실행 가능한 담당자가 결국 실행된다는 fairness와 한정 요청/여유 회복을 가정한다.
임의 외부 body/header 복사·보유, OOM/BaseException, custom codec, close 불확실성, 임의 동시 요청 순서,
SQLite/index/객체·RSS·전체 종료 프로토콜은 이번 모델로 증명하지 않는다. 자세한 가정·소스 hash는 모델 header에 있다.

재검사 명령에서 `<skill-dir>`은 설치된 formal-verify 스킬 경로, `<repo>`는 이 저장소의 절대경로다.

```bash
bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/RealtimeCsvReaderScope.matrix
# SUMMARY 16 of 16 runs passed, 10 of 10 reach checks passed, 520 distinct states in total
python3 <skill-dir>/scripts/mutate.py <repo>/tla/RealtimeCsvReaderScope.mutations
# SUMMARY 14 of 14 mutations detected
bash <skill-dir>/scripts/tlc-matrix.sh <repo>/tla/ManifestReaderBudgetRetry.matrix
# SUMMARY 9 of 9 runs passed, 5 of 5 reach checks passed, 1356 distinct states in total
python3 <skill-dir>/scripts/mutate.py <repo>/tla/ManifestReaderBudgetRetry.mutations
# SUMMARY 13 of 13 mutations detected
```

native 전체 명령과 격리 환경은 [실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-realtime-reader-regression-r3.ps1),
전체 로그·exit·소스·형식 모델·반례·기존 보호 파일은 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-reader-verification-r4.json)에 연결한다.
[호출 분류](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-reader-caller-scope-r2.md)에서 운영 strict 경로와 explicit offline 도구를 구분했다.
사용자 AGENTS.md·별도 감사 문서·6개 stash·F01·기존 형식 모델을 보존했다. 서버·VM·설치·배포·전체 백업은 하지 않았다.
**7.2는 in-progress**다. 다음 수정 대상은 접수는 되지만 최종 읽기 workspace가64MiB를 넘는 단일 필드 경계다. 원본 보존·실패 판정만으로 이 입력의 정상 마감까지 해결한 것으로 보지 않는다. 운영 metadata 중첩·반복 실패 근거의 최종 대조도 남으며 offline 도구를 운영 예산 약속으로 확대하지 않는다.


## 7.2 추가 — realtime CSV 내용 프로파일과 큰 입력 정상 마감 (2026-11-03)

기준 HEAD `84b07c75f77205e49c3c2f09984817d61105cde2`. 앞선 reader 단위는 커밋·검증으로 진전이 있었고,
이번 단위는 그때 확인한 **접수·저장된 약4MiB 항목의 정상 마감 실패**를 보완한다. **7.2 전체 완료는 아니다.**

### 실제 변경과 native 대조

- [_realtime_csv_workspace](../../backend/FacilityData/spot_observation_fact.py#L1363)는 소비자가 유지하는 헤더·이전 행을 포함한다.
  원문 최대 record N·첫 header H·ASCII/BOM을 작은 raw 창으로 확인한다. ASCII는 `3N+H+6P+262144`,
  일반 경로는 `12N+4H+4P+262144`이며 P는 기존4096부터의2배 capacity다. 기본 summary 산식과 offline API는 유지한다.
- [_SummaryAsciiRaw](../../backend/FacilityData/spot_observation_fact.py#L1480)는 매 raw 청크의 ASCII/기대 BOM을
  **TextIO 디코딩 전** 재검사한다. 사전 확인 값만 신뢰하지 않으며 첫 청크 이후의 변경도 거절한다.
  첫 record는 H, 이후는 N으로 제한해 헤더가 N 안에서 커지는 변경도 막는다. 원본 파일을 고치지 않는다.
- [_summary_fact_reader](../../backend/FacilityData/spot_observation_fact.py#L1578)는 retained 소비자만 이 프로파일을 사용한다.
  full grant 확인 뒤 parser/transport를 구성하고, 생성이 outer yield 전에 실패한 경우도 완료 프레임과 transport를
  정리한 뒤 예산을 반환한다. EOF 이후 소비자 범위·필드 제한 복원·기존 generation/retry 계약은 유지한다.
- [단일 입력 RED](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-profile-red-r1.log)는
  1시험·1.747초·실패1·exit1, 같은 입력 GREEN은1시험·2.031초·exit0이었다. 원문 전체·producer/sample ID·CSV
  bytes를 보존했고 finalized=true·실패 이력0·종료 후 잔량0이었다. 기존 한도·입력 필드·저장 형식·수집 주기는 바꾸지 않았다.
- [선택 입력 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-profile-boundary-observed-r1.log)은
  N=4,194,843/H=1,663, reader 예약63,179,984B, 다른 CSV 점유를 포함한 최대 예약63,424,561B였다.
  기존64MiB=67,108,864B 안이다. 이전 summary 산식67,375,320B와 구분하며 실제 RSS 측정값으로 표현하지 않는다.
- native differential은28개 CSV 원문·raw chunk1/2/3/7/8192 cap에서 stdlib 결과·N/H·ASCII/BOM을 대조했다.
  empty/BOM-only·blank header·CR/LF/CRLF·quoted multiline·lenient quote·Unicode/NUL을 포함한다.
  변경된 ASCII/Unicode·뒤쪽8193 offset·BOM·헤더/본문 증가를 거절하고 정상/조기/consumer·raw·constructor 오류,
  exact/short quota에서 **반환 직전** 닫힘·참조 해제·필드 제한 복원·원문 불변을 확인했다.
- [native source-copy controls](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-profile-native-controls-r2.json)
  9개와 [첫 청크만 검사하는 추가 제어](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-profile-late-chunk-native-control-r1.json)
  1개 모두 기대 assertion을 탐지했다(오류0). 초기 제어는 unittest가 catch 뒤 traceback을 지우는 탓에 생성자 프레임 보유를
  놓쳤다. 제품을 변경하지 않고 **예산 반환 직전 검사**로 보강한 뒤 원래 제어를 탐지했다. 초기 MISSED 로그도 보존한다.

### 위험 평가·형식 검증

AGENTS.md를 다시 읽고43줄의 Risk-Based Formal Verification 추가를 확인했다. 공유 예산·프로파일 확인 후 파일 변경·
헤더/이전 행 수명·생성 실패 정리를 **고위험**으로 평가했다. Count/sentinel/TTL/cursor·공정 상태는 변경하지 않았다.
[사전 계획](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-profile-plan-r1.md)의 예비10분은
시작 전 brief에서 agent/root 각20분으로 교정했고, TLA의 추가 경계/추적 검사에 한 번10분을 연장했다.
도구 READY(TLC1.7.4·Lean4.34.1), 대상별 agent, 직렬 WSL 슬롯, 명령별90초/512MiB(TLC)·150초(Lean)를 적용했다.
주 담당자는 최종 파일과 모든23개 음성 추적의 상태 변화·소스 대응을 읽고 독립 재검사했다.

| 형식 대상 | 주 담당자 최종 결과와 범위 |
|---|---|
| [RealtimeCsvAsciiProfile](../../tla/RealtimeCsvAsciiProfile.tla) | **30/30설정·21/21도달·1,283상태·exit0**, 의도적 오류**23/23탐지·exit0**. 전액 예약→청크/BOM 검사→decode→H/N 전달→완료 프레임/행/헤더/C buffer/transport 정리→한 번 반환, 원문·오류 identity/context·조건부 종료를 검사했다. |
| [RealtimeCsvProfileBudget](../../lean/Model/RealtimeCsvProfileBudget.lean) | statement를 증명 전에 동결하고 정리9개를 확인했다. 전체 Lean 프로젝트는**556선언·미완성 증명/추가 axiom 없음·exit0**, 의도적 오류**14/14탐지·exit0**. bounded search34,425 tuple에 반례0이며 가정 아래 산식 부등식은 임의의 Nat에 대한 증명이다. |
| [Python과 Lean 수치 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-profile-vector-provenance-r2.json) | 0/1,4096±1,8192±1,1MiB/4MiB/2³²/2⁶⁴±1의 **120회·114고유 입력**이 정확히 일치한다. 큰 수를 실제 행으로 할당한 시험은 아니다. |

TLA는 N≥3/H>0, Calls0/1/3·Rows0/1/3·Chunk1/2/3의 선택 설정이며 Rows0은 header-only다. 실제 empty/BOM-only와
복잡한 CSV 문법은 native가 담당한다. codec read-ahead와 H+1 probe는 H를 넘을 수 있으며 **전달된 헤더 H/본문 N**만
이 모델의 길이 속성이다. 정상 반환하는 I/O·close와 completed-frame clear, helper weak fairness·소비자 반환을 가정한다.
Lean의 문자열 폭·이전 행·C growth·고정 codec/probe allowance≤262144는 명시적 가정이다.
CPython3.12.6 C source를 대조했지만 이 내부 할당 동작이나 allocator/RSS 전체를 증명한 것은 아니다.
SQL/key/index·임의 외부 사본·OOM/BaseException·불확실 close·전체 owner pipeline·JSON 비용은 이 두 모델의 범위 밖이다.

[23개 음성 경로·596상태 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/realtime-profile-agent-20261103-143513-0374/negative-state-source-map-final-r2.tsv)를 보존했다.
모두 **model-only deliberate controls**이며 native source-copy 제어와의 의미상 대응을 별도 기록했다.
첫 청크의 read-ahead에만 변경 바이트가 있던 초기 matrix의 누락을 발견해 뒤쪽 청크 설정과23번째 제어를 추가했다.
초기 모델의 문법/초기화 오류와 Lean의 reserved binder freeze 실패도 제품 반례로 세지 않는다.
처음 native vector 생성의 JavaScript 정수 정밀도 문제와 감사 parser가 첫 Lean info-prefix 행을 놓친 실패도 보존했다.
최종 대조는 Python 정수로120행을 비교했으며 statement/속성을 약화하지 않았다.

재검사에 사용한 실제 인수·전체 로그·exit·전후 source hash는
[주 담당자 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/run-realtime-profile-formal-main-r2.ps1)에 있다.
재현 시 `tlc-matrix <repo>/tla/RealtimeCsvAsciiProfile.matrix`, `mutate <repo>/tla/RealtimeCsvAsciiProfile.mutations`,
`lean-check <repo>/lean`, `mutate <repo>/lean/Model/RealtimeCsvProfileBudget.mutations`를 준비된 formal wrapper에 전달한다.
배포된 스킬 파일은 수정하지 않았다. 모델 통과가 기존 회귀·코드 검토를 대신하지 않는다.

### 최종 관련 회귀와 남은 범위

[최종 native 명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-realtime-profile-regression-r1.ps1)은
**629시험·0 skip·542.413초·exit0**이다. F01을 포함하고35개 소스/시험/설정의 실행 전후/current hash를 대조했다.
최종 Ruff4파일·같은 제품 바이트의 프로젝트 Mypy14소스도 exit0이다. 전체 health·설치·현장 성능 검사는 아니다.
이전625개 회귀에서 발생한 startup0.5초 TimeoutError와 control/lifespan exit2는 원인 미확정이며11.1/11.2에 유지한다.
이번 통과를 그 두 오류의 수정 증거로 사용하지 않는다. 제품 timeout이나 기존 시험 기준을 완화하지 않았다.

ACT: [소스·명령·전체 로그·exit·보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-realtime-profile-verification-r1.json)에 연결한다.
사용자 AGENTS.md·별도 감사 문서·6개 stash·F01과 이전 FAIL/INCOMPLETE를 보존했다.
**7.2는 in-progress**다. 다른 입력 크기/Unicode의 접수·마감 비용 계약과 운영 metadata 중첩·반복 실패 근거의 최종 대조가
다음 작업이다. 초기 이력/index·객체/RSS는7.3, 접수 전/scan/field-limit 지연은7.4다. 서버·VM·설치·배포·전체 백업은 수행하지 않았다.


## 7.2 추가 — Unicode·혼합 CSV의 메모리 예약과 정상 마감 (2026-11-03)

기준 HEAD `a46a241d1c8def2718b9651a4dd410695b4d9b0f`. AGENTS.md의 새 **Risk-Based Formal Verification43줄**을
다시 읽고 적용했다. 이번 실제 수정은 이 단위에 한정되며 **7.2 전체 완료·서버 적용은 아니다.**

### 재현과 수정

- [초기 RED](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-red-r1.log)는
  raw약4MiB Latin1/비BMP 행이 접수·저장된 뒤 기존 reader 예약84,161,344B가 CSV64MiB를 넘는 정상 마감 실패다.
  기본64MiB 설정에서 **reproduced(실제 코드 재현)**이며1시험·2실패·3.617초·exit1이다.
  처음 Unicode 수정은 혼합 행의 무관한 최댓값을 결합하는 과다 예약이 남았다.
  [mixed RED](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-mixed-records-r1.json)와
  [mixed-large RED](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-mixed-large-records-r2.json)를 보존하고 산식을 재구성했다.
- [_realtime_utf8_csv_workspace](../../backend/FacilityData/spot_observation_fact.py#L1378)는
  `Q=M+max(2M+4P(L),G)+MH+262144`다. L은 최대 논리 record 문자 수, M은 각 record의 문자 수×그 record의
  Unicode 폭의 최댓값, MH는 헤더 내용, G는 record별 `2*storage+6*P(chars)`의 최댓값이다. P는4096부터2배 capacity다.
  이전 행·헤더·현재 내용·유지된 C buffer와 실제 buffer 성장 시 동시 보유 내용을 구분한다.
  전체 파일의 최대 문자 폭을 관계없는 가장 긴 행에 곱하지 않는다.
- [_SummaryUtf8Records](../../backend/FacilityData/spot_observation_fact.py#L1527)는 문자열을 보유하지 않는 scalar lexer다.
  64KiB scratch를 먼저 예약한 작은 UTF8 decode 창으로 사전 확인하며, 실제 raw guard도 동일 lexer로
  first-MH/later-M 및 prefix 성장비용≤G를 **TextIO에 raw bytes를 넘기기 전** 확인한다. 전체 폭·raw H/N·문자 HC/L
  검사도 유지한다. UTF8 바이트 수는8192문자씩 계산해 다른 전체 행 사본을 만들지 않는다.
- 프로파일 이후 width/밀도/헤더/본문/G가 바뀌면 명시적으로 거절하고 원본을 보존한다. BOM·분리 codepoint,
  quoted multiline·CR/LF/CRLF·lenient quote·NUL·무효 UTF8 fallback은 stdlib 대조에 포함한다.
  scratch/main exact·short·deny, 정상/조기/본문·raw·생성자 오류와 **예산 반환 직전** decoder/window/transport 참조
  해제를 검사했다. 기존 한도·필드·저장 형식·generation/retry·수집 주기는 변경하지 않았다.

### 실제 owner 입력과 오류 탐지

[최종12개 조합](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-envelope-matrix-r1.json)은
ASCII약4MiB와 wide raw4/5/6/6.5/6.75/7MiB를 양 순서로 접수·저장한다. 모두 ID1/2·전체 내용 보존,
정상 종료·pending0·실패0이었다. 최대 예약66,571,851B로 기존67,108,864B 안이다.
mixed6MiB의 Q는65,278,698B다. 이는 payload 내용 예약이며 RSS 측정값은 아니다.

[더 큰8개 조합](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-envelope-edge-matrix-r2.json)은
wide raw7.25/7.5/7.75/8MiB의 **데이터 저장 전 출력 예산 실패**다. pending0·기존 원문 불변·같은 ID의
`csv_output_byte_limit` 실패를 보존하며 정상 통과로 세지 않는다. 12개 정상과8개 실패를 합쳐20개 정상이라고 하지 않는다.

실제 소스 사본의 의도적 오류17개를 모두 assertion으로 탐지했다(최종 오류0).
처음 r1의 일곱 번째 제어는50 assertion과예상된csv.Error1이 함께 발생해 실행기의 무오류 조건을 충족하지 못했다.
제품·검증 속성을 바꾸지 않고 해당 제어를 사전 profile assertion이 있는 기존 cached-capacity 시험에 연결했다.
앞선6개 결과는 재사용하고 남은11개만 r2로 수행했다. 초기 실패 로그도 보존한다.
근거: [r1 부분 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-native-controls-run-r1.log),
[r2 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-native-controls-r2.json).

### 위험 평가와 형식 검증

공유 예산·decoder/행/헤더/버퍼 소유 수명·사전 확인 후 파일 변경·예외 정리를 **고위험**으로 평가했다.
TLA는 순서·자원 반환, Lean은 행별 동시 보유 산식과 scalar capacity를 검증하므로 서로 보완한다.
큐·CSV 전환·Count/sentinel/TTL·공정 상태·이력 cursor는 이번 단위에서 변경하지 않았다.
도구 READY(TLC jar pin1.7.4/실제 TLC2.19, Lean4.34.1), 대상별 모델 담당·주 담당자 독립 검사를 적용했다.
프로토타입은 native 반례 때문에 실제 제품이 바뀐 뒤 근거와 함께 다시 동결했고, 이전 모델/실패 로그를 보존했다.
WSL은 직렬, TLC90초·512MiB/명령, Lean150초/명령이다. 시간 예산과 연장은 사전 brief/r3에 기록했다.

| 대상 | 주 담당자 최종 검증 결과·의미 |
|---|---|
| [UnicodeCsvReaderScope](../../tla/UnicodeCsvReaderScope.tla) | **44/44설정·30/30도달·3,657상태·exit0**. 선택한 작은 설정에서 모델 단계의 가능한 순서를 검사했다. 예산 허가 전 할당 금지·prefix 검사 전 decode 금지·논리 record 한계·원문/ID/오류 보존·정리 후 한 번 반환·조건부 종료를 확인했다. 실제 실행3,657회의 뜻이 아니다. 의도적 모델 오류**38/38탐지·exit0**. |
| [UnicodeCsvBudget](../../lean/Model/UnicodeCsvBudget.lean) | 가정 아래 임의 Nat에 대한22개 정리를 검증했다. 전체 프로젝트 **629선언·미완성 증명/추가 axiom 없음·exit0**, 의도적 오류**21/21탐지·exit0**. bounded search는 envelope1,782/prefix2,916 tuple에 반례0이다. |
| [Python 대조·전체 반례 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-traces-vectors-main-r1.json) | 최종 root Lean 출력과 native fixture가 **541회/339고유 입력+scalar20단계** 일치한다. Python 무제한 정수/Lean Nat로2⁶⁴+1까지 포함하며 큰 행을 할당한 시험은 아니다. 음성38개·1,872상태를 원래 로그에서 복원해 source map과225고유 전이 사전에 대조했다. |

TLA의 경계는 Calls0/1/3, Rows0/1/2/3, 문자 폭1/2/4, L≤6, chunk1/2/4, 축소 capacity2/4다.
UTF8 표준·CSV 문법은 native oracle이며 codec prefix/논리 record 경계를 token으로 표현했다.
소비자와 I/O가 반환하고 실행 가능한 helper가 결국 실행된다는 fairness 가정 아래 종료한다.
Lean은 current/previous/header 내용, C의 유지/성장 크기, 고정 창≤262144 및 scratch≤65536을 가정한다.
CPython 내부 allocator·RSS, OOM/BaseException·불확실 close·임의 외부 사본·SQL/index·전체 owner pipeline은 범위 밖이다.
모델 오류는 모두 **model-only deliberate controls**이며 위 production RED와 구분한다.
산식/상태 모델 통과가 실제 메모리 상한이나 제품 전체 정확성을 보증하지 않는다.

최초 root matrix 경로 오류와 agent의 실행기/초기 상태 출력 오류, mutation34 최초 MISSED는 보존했다.
mutation34는 같은 모델에서 capacity 경계를 실제로 지나는 기존 mixed 설정으로 바꿔 탐지했다.
최종 root mutation은 시간 제한 내19개씩 나누었고 검사 속성의 합집합이 원래26개, 전체 mutation38개임을 검산했다.
정상 matrix44개는 모든 원래 속성을 유지한다. 설치된 스킬·기존 모델·증명 statement는 임의 완화하지 않았다.

재검사: 준비된 formal wrapper에 다음 인수를 전달한다.

```text
tlc-matrix <repo>/tla/UnicodeCsvReaderScope.matrix
mutate <repo>/tla/UnicodeCsvReaderScope.mutations
lean-check <repo>/lean
mutate <repo>/lean/Model/UnicodeCsvBudget.mutations
```

정확한 실행 인수·분할과 원본 대응·전후 소스hash·전체 로그·exit는
[root 실행기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/run-unicode-reader-formal-main-r2.ps1)와
[최종 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-verification-r1.json)에 있다.

### 관련 회귀와 남은 작업

[최종 native 실행](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/executed-unicode-reader-regression-r2.ps1)은
**636시험·0 skip·588.000초·exit0**이며 F01을 포함한다.35개 소스/시험/설정의 실행 전후/current hash를 대조한다.
최종 Ruff3파일·같은 제품 바이트의 Mypy14소스 exit0이다. 전체 health·빌드·격리 설치·현장 검사는 이번에 수행하지 않았다.
첫636개 회귀는559.684초·exit1, 기존 `test_manifest_csv_reader_owns_contents_through_consumer_and_cleanup`의
네 하위 조건에서 이전 일반 Unicode 산식5,566,576B를 기대해 실패했다. 실제 새 예약은4,243,520B였다.
그 시험의 기대 예약량만 새 Unicode profile/Q로 연결했고 EOF 이후 소비자 범위·정리 전 보유·exact/1바이트 부족
조건은 유지했다. 제품 바이트는 바꾸지 않았다. 해당 단일 시험1.506초·exit0 뒤 최종636개를 재실행했다.
초기 FAIL과 첫 실행의 전체 소스hash는 보존하며, finalRuff를 다시 확인했다. 기존 native 제어17개가 쓰는
제품·시험 본문은 동일하고 바뀐 소비자 기대식2줄만 제외한 전체 시험 파일의 hash도 원래 제어 기록과 대조했다.
이전625개 회귀의 startup0.5초 TimeoutError와 control/lifespan exit2는 원인 미확정으로11.1/11.2에 유지한다.
보호된 사용자 AGENTS.md·별도 감사 문서·6개 stash·F01·이전 FAIL/INCOMPLETE를 보존한다.
**7.2 운영 metadata 중첩·반복 실패 완료 조건의 최종 근거 대조는 계속 진행 중**이며 전체 done으로 바꾸지 않는다.
7.3 객체/RSS,7.4 접수 전/scan/field-limit 지연, U04/U06/U08/U09 및 별도A01도 남는다.
서버·VM·설치·배포·전체 백업은 수행하지 않았다.


## 7.2 완료 대조 — 실제 운영 owner의 큰 metadata·반복 복구 (2026-11-03)

기준 HEAD `c33236912c0662ac72f465536d9b6753e82e9b55`. 이전 단위는 큰 Unicode 마감 수정과636개 관련 회귀,
사용자가 요청한 읽기 전용 Task Master 대시보드로 진전이 있었다. 이번에는 부모7과7.2를 MCP로 다시 읽고
원래 완료 조건인 **JSON/고정계약/추적 metadata의 살아 있는 사본, 큰 metadata, 반복 실패, 공유 참조 중복 청구0,
정상 수집 유지**를 실제 소스·기존 근거에 연결했다. 부모U05·RV/RR17개 전체 완료가 아니다.

### 예약과 소유 수명의 최종 대응

| 내용/실제 호출 | 생성·보유·정리/공유와 예산 | 현재 근거 |
|---|---|---|
| 최초 `_write_v2_sidecar` | 설정/runtime/시각/이력 manifest 새 내용을 ExitStack에 먼저 예약. 불변 원본과 고정 schema 문자열은 참조 공유. aggregate는 `chars*(width+8)+16384` 선예약, payload/prepared와 완료 오류 frame 정리 뒤 반환. 실패 내용은 recovery로 인계. | 최초 render 선예약·snapshot/runtime/manifest 호출자 수명·반복 render 실패의 기존 CSV 시험. |
| 등록/미등록 metadata 읽기 | 등록 원문 R은 `9*(R+1)+8192`, 등록 없음은 기존 최대 readback 한도로 먼저 예약. raw/decode/JSON·오류 입력·반환 payload가 살아 있는 caller 범위까지 유지. 불확실 handle은 예약과 함께 보존. | source 수명·decode 오류·미등록 읽기·close 불확실·기존 identity/원문 보존 시험. |
| 갱신 source·이전 stage·새 stage | source lease와 이전 recovery가 유지된 상태에서 새 aggregate를 별도 예약한다. 새 내용이 없으면 최신 intent만 보존하고, 실제 stage가 있으면 원래 내용을 보존한다. 게시/정리 후 해당 소유자만 반환. | staging6조건·혼합 최신 intent·stage 내용/반환 직전 정리·예산 거절 전 render0 회귀. |
| 설정/provenance/runtime/반환 manifest | 원문·decode·parser·지문/경로/시각의 새 내용과 반환 후 caller 수명을 구분한다. 같은 SHA/기존 문자열 참조는 사본으로 다시 세지 않는다. image 최종 JSON의 별도 aggregate도 선예약한다. | `test_spot_config_provenance`와 CSV snapshot/runtime/fact/image manifest 시험; 현재 제품 바이트 동일. |
| runtime CSV·JSON·SHA 읽기 | retained CSV의 헤더/이전 행/C buffer/Unicode prefix는 CSV64MiB 안에서, SPOT summary는 캡처한 실제 root의16MiB 안에서 유지한다. 서로의 여유를 차용하지 않는다. 명시적 offline 도구는 호환 범위다. | 이전636회귀·고정/성장 한계·12개 정상/8개 저장 전 명시적 실패·한정 상태 모델/조건부 산술 증명. |
| trace metadata | `PersistenceTraceWriter.append/_prepare`가 별도2MiB 내에서 pending bytes와 최소 readback을 유지하며 aggregate/chunk/UTF8 비용을 검사한다. 고정계약/기존 ID의 불변 참조는 공유한다. | 현재 trace 모듈25시험·exit0; CSV 생산/설정/metadata-commit trace는 기존636범위. |
| 실패 등록·초기/장기 객체 | 최초 generation/path hash·등록부·Path 캐시·인덱스/컨테이너는 별도7.3의 기존 대상이다. 반복 실패는 기존 state/식별/최초 시각을 재사용한다. 실패 JSON recovery bytes와 등록부128B를 서로 대체하지 않는다. | 기존 등록부1/10/200 및1000회 관찰, 동일 identity 회귀. 이 객체/RSS 비용을7.2 완료로 숨기지 않는다. |

각 단위의 모델·native 상세는 위의 완료 이력을 재사용한다. 새 통합 관찰을 전체 owner 프로토콜의 형식 증명으로 부르지 않는다.
SQL/index/allocator·RSS, Path 및 기존 등록부 비용은7.3, 접수 전 직렬화/field-limit lock과 실제0.5/3초 poll은7.4다.

### 빠져 있던 strict 운영 경로의 실제 통합 확인

기존 staging 반복 복구의 일부는 standalone writer를 사용하는 offline 호환 경로였다. 이를 strict 운영 증거로
확대하지 않고 기존 `FactPollingTests`에 **실제 SPOT queue+strict CSV service** 시험1개를 추가했다.
제품·상한·재시도 프로토콜·수집 주기·저장 형식은 변경하지 않았다.

- 큰 Unicode 모델 정보로 최초 metadata의 UTF8가64KiB를 넘게 만들었다. 실제64MiB CSV 예약과16MiB SPOT
  예약을 그대로 사용하며 계산 결과나 파일 출력을 대체하지 않았다.
- metadata 독점 생성 직전 접근을3회 거절했다. 최초 JSON은1회만 생성되고, 동일 recovery/문자열 identity·고정 내용·
  최초 실패 시각·같은 generation/path 식별·예약이 유지됐다. 실제 owner가 재시도하며 테스트에서는 due 시각만 앞당겼다.
- 두 번째 fact의 실제 append를 barrier로 잠시 대기시켜 CSV와 SPOT 예약이 실제로 겹치는 경계를 확인했다.
  CSV 샘플 ID1/2/3과 producer instance, fact poll ID1/2/3, CSV observation key와500°C3행을 파일에서 대조했다.
  이는 synthetic 관측의 실제 저장 시험이며 실제 센서 HTTP/주기 성능 시험은 아니다.
- 접근 해제 뒤 원래 내용이 자동 게시됐고, 이후 정상 정리에서 두 logical budget 잔량은0이다. 과거 metadata
  실패는 유지돼 CSV stop은false이며 이를 clean shutdown PASS로 바꾸지 않았다. 이미지 수집은 off지만 실제
  빈 이미지 manifest worker의 초기화/종료를 허용하고, 종료를 확인한 뒤 격리 test state만 정리했다.
- [최종 선택 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-operational-reconciliation-focused-r5.log)은
  1시험·3.894초·exit0. 최초 aggregate chars51,447/width4/Q633,748B·그 시점 CSV741,394B,
  선택 경계 최대 CSV1,575,996B·동시 SPOT494B였다. peak는 관찰한 논리 예약이며 RSS 상한이 아니다.

초안r1은 구형 schema에 없는 열과 decode 후 서로 다른 문자열에도 identity 공유를 기대한 계측 오류였다.
r2는 poll 완료 시각 누락, r3는 오래된/불완전 freshness 자료 때문에 운영 CSV가 온도를 보류하는 정상 동작을 잘못 기대했다.
실제 schema·poll identity/완료 시각·freshness/origin을 갖춘 입력으로 정비했다. 실패 로그는 보존했고
제품을 바꾸거나 key/값 대조를 삭제하지 않았다. r4는초기 조합 통과, r5는실제 양 소유자 중첩까지 보완한 최종 관찰이다.

### 검사·완료 결정

- 현재 수정한 온도 큐 **전체111시험·0 skip·76.383초·exit0**. [전체 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-operational-reconciliation-regression-r1.log)와 전후6개 소스 hash를 보존했다.
- trace **25시험·0 skip·8.190초·exit0**, 변경 시험 Ruff exit0. 관련 제품 소스는 기존636개 실행 때와 같다.
  그때의 수정 없는34개 source hash와, 새 메서드1개/io import를 제외한 시험 AST가 같은지 대조했다.
  기존636과 이번111/25는 겹치는 범위가 있으므로 합산해 새 전체 실행 결과로 표시하지 않는다.
- 위험 평가: 실제 소유자/오류 정리 경계를 검증하지만 제품 전이는 변경하지 않은 시험 추가다. 새 상태 모델은 추가하지 않았다.
  기존 모델의 가정과 한계를 유지하며 통합 시험 전체가 형식 검증됐다고 주장하지 않는다. 전체 health/빌드/설치/서버는 실행하지 않았다.
- [최종 완료 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-operational-reconciliation-verification-r2.json)에
  요구7종·현재 소스·시험·전체 로그/exit·이전 근거·보호 파일/stash/F01 및 제외 범위를 연결했다.
  원문·FAIL/INCOMPLETE·이미 승인된 운영/롤백 근거는 재작성하지 않았다.

MCP에서 **7.2 done**을 갱신한 뒤 next_task가7.3을 선택했다. 실제 인덱스/객체 source 분류와
[계측 방법](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-object-memory-measurement-plan-r1.md)을 시작해
**7.3 in-progress**로 갱신했다. 새7.3 계측값은 아직 NOT MEASURED이며 임의의 메모리 상한을 추가하지 않았다.

재검사 명령(저장소 루트, 격리 APPDATA/config; F01은 기존 경로 사용):

```powershell
.\backend\.venv\Scripts\python.exe -X utf8 -B -m unittest backend.tests.test_temperature_fact_queue -b
# Ran111 / OK / exit0
.\backend\.venv\Scripts\python.exe -X utf8 -B -m unittest backend.tests.test_persistence_trace -b
# Ran25 / OK / exit0
```

## 7.3 첫 계측 — 초기 이력 인덱스와 실제 프로세스 메모리 (2026-11-03)

7.1·7.2 완료, 7.3 진행 중이다. 초기 이력11조건을 추적ON/OFF로 각각 실행해22회 관찰했고 입력hash·ID/행/서비스 수·선택 객체 graph·논리 예약 반환·worker 종료를 대조했다. 100,000행에서 선택 graph25.886MiB, 추적OFF native private 관찰 최대50.340MiB, 논리 payload 예약 최대4KiB로 구분했다. 첫 실행의 중계PID 메모리 값은 무효 기록으로 보존했다. spool/Path·CSV 실패·receipt 등록부·retired 세대 비용은7.3에, 실제 접수 전 지연과 poll 연속성은7.4에 남는다. U04/U06/U08/U09·별도A01, 이전 startup/control/lifespan 원인 미확정도 남는다. 제품 저장 로직·이력 상한·서버는 변경하지 않았다.

실제 queue가 정상 CSV를 다시 읽도록 구성했다. 0/1/1,000/10,000/100,000행,
서비스 cardinality·Unicode·큰 field·상태 Counter를 구분했다. 같은 입력11쌍의 선택 graph와 전체 type별 byte/count는 일치했다.
native 메모리는 실제 작업PID로 읽었고 독립 .NET 계수와 대조했다. graph 중복참조·cycle·Path slot,
제어 프로세스 종료·handle 정리와22회 child exit0를 검사했다. 이것은22개 unittest나 성능 합격 수가 아니다.
관찰 최대·traced 할당·선택 객체 크기의 제외 범위를 구분했고 새 RSS 상한을 만들지 않았다.

- [입력별 구분표·측정 방법·명령·한계](http-persistence-index-memory-20261103.report.md)
- [독립 검산과 배치 hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-index-memory-verification-r2.json)
- [잘못된 초기 native PID의 원래 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-index-memory-smoke-r1-native-target-review.json)

계측·문서만으로 제품 상태 프로토콜은 변경하지 않아 추가 형식 모델은 적용하지 않았다.
Task7.3을 done으로 올리지 않았으며 전체 U05/health/설치본 검증으로 확대하지 않는다.

## 7.3 완료 — 실제 owner·등록부·다세대 게시 보호 비용 (2026-11-03)

7.1·7.2·7.3 완료, 7.4 진행 중이다. 초기 이력11조건·22회에 더해 spool/CSV 등록부·실제 metadata 복구·retired 세대·driver 전체 파일 대조/게시 보호26조건·52회를 최종 검산했다. 논리 payload·고유 객체·Python traced/native 관찰값과 한계를 구분했고 새 RSS/이력 상한이나 자동 삭제는 추가하지 않았다. 원래60초 timeout·상세 map 기록 오류·중계PID 오류는 보존했다. 제품 저장 코드는 그대로다. 접수 전 직렬화·잠금 지연과 실제0.5초/기본3초 poll·1초flush의 연속성은7.4에서 검증하며 새 계측값은 아직 없다. U04/U06/U08/U09·별도A01과 기존 startup/control/lifespan 원인 미확정도 남는다.

최종 source는 `d5de61dab794cf2eea15e23bf932520b1e62da72` 기준이며 제품6파일 hash는 그대로다.
실제4MiB spool1/4/16segment와 부분/전체 복구, CSV 실패1/100/1000목적지·반복10000회,
receipt1/20/200개, 원래 metadata 복구1/20/50-large, retired1/10/100세대,
이전 파일1k/100k행·10k서비스와 driver1/10/100세대 전체 파일 대조·held guard를 측정했다.
최종52회 모두 원래 ID/본문/해당 파일hash·worker 종료·예약 반환을 확인했다.
예상한 metadata 실패50회의 이력과 `stop=false`는 보존했다. 하네스 종료를 제품 정상 종료 PASS로 표시하지 않았다.

원래 큰 대조60초 timeout은 NOT VERIFIED로 보존하고 같은 CSV로180초 예산에서 완료했다.
component map 기록 오류는 최종 근거로 쓰지 않았고 수정한 하네스에서46회를 전부 재실행했다.
추가 driver6회와 함께 최종52회의 구성요소 표와 의미상 ON/OFF26쌍을 독립 검산했다.
초기 이력22회와 합친74회는 관찰 실행 수이며 unittest 수·전체 health 점수가 아니다.

- [상태별 수치표·전체 방법·완료 조건·제한](http-persistence-owner-memory-20261103.report.md)
- [최종52회 검산·배치/소스/script hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-owner-memory-verification-r3.json)
- [7.4 착수 방법·실제 소스 경계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-admission-timing-plan-r1.md)

추가 형식 모델은 없다. 제품 상태 전이를 바꾸지 않은 계측·문서·읽기 전용 개발 표시 변경이다.
Task Master는7.3 done 뒤 next_task가7.4를 선택했고, 실제 경계 확인·방법 준비 후7.4 in-progress로 갱신했다.
U05 전체 완료나 실제 수집 성능 통과로 확대하지 않는다.

## 7.4 진행 — 거절 전 스캔 수정·저장 가능한 큰 이미지의 지연 미해결 (2026-11-03)

현재 판정은 **부분 수정 검증 / 7.4 in-progress 유지**다. 기준은 `ffd1eddf98047e525b6e9eec0a749f5a495dd4ef` 위 작업트리이며,
변경한 `persistence_payload.py`의 SHA256은 `9ca609d97c3643d899149bca2fd26d56f8a9241f95302c931ca8564dd198f19b`다.
아래 결과로 U05나 출시 전체를 PASS 처리하지 않는다.

### 실제 시간 계측과 수정한 원인

기존 fact/CSV의 접수 시각은 직렬화 후에 찍힌다. call 진입·원래 lock 획득·preflight/encode·queue.put 전후·실제 worker dequeue·writer 호출을 따로 관찰했다.
기존 `time.monotonic()`은 이 Windows Python3.12에서16ms급 GetTickCount64이므로0ms를 비용0으로 해석하지 않았다.
비용은 실제 `perf_counter_ns()`로 측정하고 기존 monotonic stamp/원래 tick은 그대로 보존했다.
queue 대기는 put 전후 사이에 실제 게시가 일어난다는 가정의 **상한**으로 계산했다. CSV flush의 `False`는 데이터/증거 조정 대기를 포함하므로 모두 I/O 실패로 세지 않았다.

거절돼야 할65MiB 문자열이 quote/control 문자를 반복 검사한 뒤 예산 초과로 판정돼,
실제0.5초 poll과 결합한 이미지 접수에서 최대980.8051ms·tick 재배치2회를 재현했다.
[str 분기](../../backend/FacilityData/persistence_payload.py#L111)에 `2*(len(value)+2)>limit` 하한 검사를 먼저 적용했다.
JSON bytes와 text는 각각 최소 원문 길이+따옴표2자이므로 이 하한을 넘는 입력은 본문을 스캔하지 않아도 반드시 거절된다.
예산·ID·허용할 입력 범위에 새 상한을 추가하지 않았으며 큐/소유권/마감 상태 전이는 변경하지 않았다.
같은65MiB 실행에서 최대 전체 접수 호출4.8953ms·tick 재배치0회가 확인됐다.
직접 호출 대조의 이미지65MiB 거절은699.444ms→0.1279ms, CSV35MiB 거절은366.630ms→0.5717ms였다.
이 수치는 해당 실행 관찰값이며 새 성능 SLO나 상한 보장이 아니다.

### 최종 소스의 제한된 정상·거절 대조

F01의 hash를 확인하고524.4/524.6의 원래 응답 본문만 합성 HTTP 응답으로 재사용했다.
실제 `_spot_poll_loop`와 clock/sleep을 실행했으며 센서·서버 접속은 금지했다.
실제 PLCService의 두 thread와0.2초 통합 수집을 사용하되 driver 입력은 합성 fixture다.
이미지는 각 poll 뒤 한 번씩 접수했다. 별도 실제 이미지 갱신 task의 결과는 아래 미해결 항목에 구분했다.

| 온도 poll / 입력 | 실제1초flush 시작 위상 | 저장 온도/CSV/이미지 | 최대 접수 호출 fact/CSV/이미지(ms) | tick 재배치 |
|---|---|---|---|---|
|0.5초 / 작은 입력|0초|8/19/8|1.909 / 5.235 / 2.325|0|
|0.5초 / model·CSV 각900,000자|0.25초|8/18/8|22.809 / 44.295 / 20.706|0|
|3초 / 작은 입력|0.75초|8/111/8|1.501 / 3.598 / 1.633|0|
|3초 / model·CSV 각900,000자|0.25초|8/106/8|15.117 / 30.527 / 15.759|0|

큰 입력 두 실행에서는 준비한 동일 설정6필드의 실제 lock 게시와 실제 closeout guard를20Hz로 경합시켰다.
활성 owner의 guard token은 모두false였다. 각각63/387회이며 실제 INI hot reload나 닫힌 owner의 atomic rename 시험을 뜻하지 않는다.
1초flush의 각 기존 due는 입장 당시 max(enqueue,next_flush)와 일치했다.
40개 poll 대조(위32개+65MiB 거절8개)의 원래ID·CSV 연속 sample_seq·JPEG 실제 bytes/hash·queue event/dequeue 대응,
생산 thread5개 종료·예약0·소스 hash 불변을 독립 검사했다.
거절 실행의 온도fact2개·이미지2개는 원래ID로 거절되고 이후 작은4개 관측은 다시 저장됐다.
이 실행은 온도/CSV close가false인 상태를 보존했다. thread 정리나 잔량0을 정상 저장/마감 PASS로 바꾸지 않았다.

### 아직 고칠 실제 경계

- 저장에 접수되는32MiB 이미지 metadata를 poll 뒤 처리하면561.9294ms·tick 재배치2회가 남는다. 이미지8개는 실제 저장됐지만 시간 조건은 실패다.
- `_refresh_spot_image_cache`를 **온도와 별도 실제 asyncio task**로 실행한50MiB metadata에서도870.1215ms·tick 재배치1회가 재현됐다.
  이미지 ID는 ACCEPTED였으나 worker에서 `snapshot_decode_byte_limit`로 실패해 이미지fact/JPEG는 생성되지 않았다.
  로그의 실패 ID와 접수 ID가 일치하고 예약은 반환됐다. `stop_spot_image_capture_writer=True`는 thread 종료일 뿐 저장 성공이 아니다.
- 위 두 실패는 출고 byte 한도에서 가능한 합성 metadata 경계의 native 재현이다. 현장 장비에서50MiB metadata가 발생했다는 뜻은 아니다.
- 다음은 이미지 **접수/처리 예산 일치**와 **shared loop를 막지 않는 준비/게시 경계**다. 단순히 `to_thread`로 보내면
  취소 후 남은 producer·설정/관측 binding·quota 소유권·종료 drain이 달라질 수 있으므로 기존 U07 보호와 형식 모델을 유지해 검증해야 한다.
  새 임의 payload 상한·주기 변경·실패 삭제로 우회하지 않는다.

### 검사·위험 평가·남은 범위

새 RED 시험은 수학적으로 불가능한 문자열에서 본문 scan이 실행되는10조건을 실패로 고정했다.
수정 뒤 JSON/설정 회귀와 하한 벡터 시험을 포함한 관련344개를 확인했다.
첫5분 실행은300초 timeout으로 NOT VERIFIED를 보존했다. 그중 종료가 확인된262개 ID와,
미실행·중단·처음 skip된F01·새 벡터 시험을 포함한 두 번째82개(exit0,197.653초,skip0)를 독립 대조했다.
두 집합의 교집합0·합집합344개이며, 단일344개 unittest 실행이라고 표현하지 않는다.
Ruff 변경2파일·Mypy 변경 제품1파일·`git diff --check`는 exit0이다. 전체 health는 U08에서 남는다.

변경 위험은 JSON 예약의 순차 하한 산술이다. 큐 수락/소유권·drain·CSV 파일/설정 세대·Count/sentinel/TTL·시퀀스/커서는 그대로다.
Lean은 JSON bytes/문자 수>=원문길이+2, 문자폭>=1을 명시적으로 가정해 가능한 입력의 잘못된 조기 거절이 없음을 증명했다.
제한 탐색17,947쌍, native21벡터 일치, 새 모델 변이5/5탐지, 주 담당자의 전체프로젝트645선언 검사 exit0을 확인했다.
Python/Lean 정수는 임의 정밀도다. 시간·allocator/RSS·임의 str 하위 클래스·큐 전체 정확성의 증명은 아니다.
설치된 Windows helper의 CRLF 실행 오류는 기존 WSL 복사본으로 전환했다. helper3개는 CRLF 정규화 후 설치본과 SHA256이 일치했고
setup은 `READY Lean leanprover/lean4:v4.34.1`이었다. 도구 설치·환경 완화는 하지 않았다.

원래 잘못된 이미지 ID(r1), CSV buffer 사본으로 인한 계측기 오류(r3), cleanup 변수 오류(r6), thread=None 관찰 오류(직접r1)는 보존·제외했다.
r8의 실패는 quota 실행에서 정상 close를 기대한 하네스 기대 오류였고 r9 이후에는false를 필수 확인했다.
이들을 제품 수정이나 정상 저장 통과로 세지 않았다. 원래65MiB 지연과32/50MiB 미해결 실패도 보존한다.

- [전체 검산·소스/로그/형식 근거 hash·남은 실패](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-regression-r2/verification.json)
- [실시간5조건의 독립 ID/파일/hash/queue 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-admission-timing-checked-r1.json)
- [344개 ID 집합 대조·timeout/skip 처리](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-regression-r2/coverage.json)
- [새 산술 모델](../../lean/Model/StringPreflightLowerBound.lean) · [고정 명제](../../lean/Model/StringPreflightLowerBound.statements) · [의도적 오류](../../lean/Model/StringPreflightLowerBound.mutations)

재검사: `python -m unittest backend.tests.test_spot_config_provenance -v`와 관련 저장 회귀 모듈은 검산 JSON의 실제 명령을 따른다.
형식 검사: `bash <skill-dir>/scripts/lean-check.sh <absolute-lean-project>` → `PASS ...645 declarations checked`;
`python3 <skill-dir>/scripts/mutate.py <absolute-lean-project>/Model/StringPreflightLowerBound.mutations` → `SUMMARY 5 of 5 mutations detected`.
독립 이미지 지연과 decode 예산 실패가 남아 **7.4/U05를 done으로 올리지 않았고 U04 착수도 아직 하지 않았다.**

## 7.4 진행 — decode 공간의 공유 예약 보완·큰 정상 입력의 CPU 지연 미해결 (2026-11-03)

이번 기준은 `a84bb6ab5fab9c27b24c9020a32335cf62687b16` 위 작업트리다.
`spot_api.py` SHA256은 `98537cd0b0dff0803217639a863fe5a67ed3985d764a156201a960560f6674ee`이며,
모든 변경 소스·시험·모델·실행 로그는 아래 검산 JSON과 결합했다. **7.4는 계속in-progress**다.

### 고친 원인과 소유권

앞선50MiB 사례는 접수의 JSON 생성 비용과 worker의 추가decode 비용을 따로 판단해,
같은128MiB 제한에서 ACCEPTED 뒤 `snapshot_decode_byte_limit`로 실패했다.
`prepare_json_payload`에 내부 `text_copies` 인자(기본1)를 추가하고, 이미지에는2를 전달한다.
bytes+두 text 사본의 한도를 재귀·Unicode·초기 하한 검사에 동일하게 적용한다. 반환 bytes/문자수/폭 계약과 기존 기본1은 유지한다.

새 등록부는 미완료 capture의 `2*text_bytes` 수요를 원래 event ID에 연결한다.
단일 writer이므로 **모든 수요의 합이 아니라 최댓값 하나**를 논리 용량으로 예약한다.
접수는 직렬화 credit을 실제 event bytes로 이관하고 새 최대값의 증가분까지 검사한 뒤 같은 lock 안에서 게시한다.
worker는 등록된 공간을 다시 청구하지 않는다. retry에는 원래ID·stage·최대 공간을 유지하고,
성공/최종실패에는 event 제거와 최대값 축소·환급·task_done을 함께 처리한다.
logical capacity lease이며 RSS/실제 할당량을 뜻하지 않는다. 원래128MiB·128항목 한도와 수집 주기는 바꾸지 않았다.

예약 공간은 원래 최대 수요 capture의 설정세대·목적지·접수시각에 한 번만 연결한다.
실제 writer의 nonescaping fact-append만 decoded 문자열이 사용하지 않는 공간을 빌리고 부족분을 새로 청구한다.
대여량은 context 종료까지 고정하며 전체 사본 정리 후 반납한다. 다른 thread·reader·probe는 빌리지 않으며
닫기 불확실 reader의 장기 lease는 기존처럼 독립 전액 예약으로 보존한다.
공간을 빌린 context가 capture 밖으로 나가면 정상 마감을 진행하지 않는다.
게시 성공 경로는 생산자 frame의 payload/event 별칭도 lock 해제 전에 없애 worker의 즉시 완료와 충돌하지 않게 했다.

이 변경은 큐 소유권·retry·환급·세대 binding을 다뤄 고위험으로 평가했다.
Count/sentinel/TTL·CSV 전환/시퀀스·저장 파일 형식·승인 장비 설정은 변경하지 않았다.
새 TLA 모델은 명시적 mutex·두 producer·한 writer·독립 workspace·종료를 다룬다.
산술 모델은 문자열 copies·최대 공유분 증가/축소를 다루며 상태 모델을 대신하지 않는다.

### 실제 재현·회귀와 남은 실패

| 실제 시간 조건 | 결과 | 판정 범위 |
|---|---|---|
| 별도 실제 이미지/온도 task,50MiB metadata | 이미지 접수0.3435ms, 온도8회, tick 밀림0, 이미지 접수전 한도거절1·worker 실패0 | 앞선 접수후 decode 실패를 사전 거절로 교정. 같은 취득ID 보존. 정상 이미지 저장 PASS가 아님 |
| 실제0.5초 poll+독립0.2초 PLCService,3/4번째32MiB metadata | 온도8회, 이미지8개 실제 저장, 이미지 접수최대664.2888ms, tick 밀림2회 | **FAIL_TICK_REPHASE 유지**. 저장 성공과 수집 일정 실패를 구분 |

두 실행은 F01 hash를 검사한 합성 HTTP 응답이며 현장 장비 접속 시험이 아니다.
두 번째 입력의 원래 CLI `model_characters=0`은 고정 초기값이다. 스크립트가3/4번째 응답에서32MiB로 바꾸므로
실제 시험 조건은 스크립트 hash와 `runtime-large32-r1`의 관측·ID/bytes 근거로 연결했다.
요청 시계나 sleep을 가속하지 않았다. 원래 fact 거절 이력과 false close는 보존했고 정리된 thread/잔량0으로 정상 저장 판정을 대체하지 않았다.
이전50MiB worker 실패,65MiB 지연,32MiB 실패 로그는 그대로 남긴다.

native 회귀295개(exit0,94.176초,skip0)에 새 벡터 시험2개(exit0,1.548초,skip0)를 추가했다.
두 새 메서드만 제외한 파일 bytes가 첫295개 실행 당시 hash와 같음을 재구성으로 확인해297개의 범위를 결합했다.
하나의297개 unittest 실행으로 표현하지 않는다. 기본copies1·재귀copies2·같은 ID 거절·공유max/축소·retry·가득 찬 예산에서 append·legacy 미등록 실패·게시 별칭 정리를 포함한다.
Ruff 변경4파일, 프로젝트 Mypy14파일, `git diff --check`는 exit0이다.

최대공유 시험의 첫 작은 quota fixture는 decode가 아니라 고정 fact-append workspace 때문에 실패했다.
원래 로그를 보존하고 실제 append 공간을 남기는17MiB fixture로 바꿔 max 공유와 per-event 합의 차이를 검사했다.
별도로 다른 작업이 남은 공간을 가득 채운 RED에서 append가 중복 청구되는 실제 실패를 재현한 뒤,
범위를 append lexical context로 한정한 대여를 적용해 GREEN을 확인했다. reader/probe 대여로 통과시키지 않았다.

### 형식 검증과 실제 코드 대조

| 근거 | 주 담당자 최종 결과 | 가정·제한 |
|---|---|---|
|ImageDecodeBudget + 전체 Lean|693개 선언, 미완성 증명·추가 공리 없음,exit0|새 모델48개 선언. bytes/문자>=길이+2·폭>=1·두 decode 사본 상한·임의 정밀도 정수. encoder 내부/RSS/시간 증명이 아님|
|ImageDecodeHeadroom TLC|15/15설정·12/12도달·93,268상태,exit0|두 항목,slot1/2/128·단일 writer·유한 지역 처리/한 번 retry. 실제 실행 횟수가 아님|
|의도적 오류|Lean10/10·TLA20/20탐지,exit0|복사 누락·합/최대 혼동·중복 청구·환급 누락·닫힌 접수·별칭·reader/미등록 대여 오류 등|
|실제 Python 대조|JSON18벡터·pool 증가분12벡터 일치|JSON은 실제 preflight. pool은 실제 회계 helper와 quota 경계 대조이며 임의 scalar 입력의 실제 enqueue 증거가 아님|

pool은 decode 공간을 보장한다. 임의 fact-write allocation 성공이나 미등록/no-snapshot capture가 다른 항목의 공간을 빌릴 수 있다는 보장은 아니다.
close 불확실 reader의 수명·임의 escaping context·MemoryError/인터프리터 중단·allocator/RSS·모든 실제 스케줄러 조건도 이 모델의 보장이 아니다.
`clean`은 모델의 용량/소유권 반환이며 제품 `writes_drained`·전체 QA PASS가 아니다.
초기 모델의 문법 입력 문제와 mixed zero/nonzero 대여 guard 누락은 모델 전용으로 분류·수정하고 해당 의도적 오류 검사를 추가했다.
이번 새 모델 두 묶음만 `.gitattributes`의 `-text`로 검증 당시 바이트를 고정했다. `git check-attr text`로6파일의 변환 금지를 확인하고 Linux helper가 읽는 matrix의 실제LF도 확인했다. Lean/고정 명제 파일에는 검증된CRLF가 있어 일괄LF 가정을 취소했으며, 모델·고정 증거의 바이트는 바꾸지 않았다.

- [검산 JSON·실제 명령·전체 로그·현재 실패·소스 hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-decode-headroom-r1/regression-r1/verification.json)
- [기존295개와 새2개 소스 결합](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-decode-headroom-r1/source-coverage-bridge.json)
- [공유 예약·소유권 상태 모델](../../tla/ImageDecodeHeadroom.tla) · [행렬](../../tla/ImageDecodeHeadroom.matrix) · [의도적 오류](../../tla/ImageDecodeHeadroom.mutations)
- [복사/증분 산술 모델](../../lean/Model/ImageDecodeBudget.lean) · [고정 명제](../../lean/Model/ImageDecodeBudget.statements) · [의도적 오류](../../lean/Model/ImageDecodeBudget.mutations)

재검사: `bash <skill-dir>/scripts/tlc-matrix.sh <absolute-model-matrix>` → `SUMMARY 15 of 15 runs passed,12 of 12 reach checks passed,93268 distinct states`;
`bash <skill-dir>/scripts/lean-check.sh <absolute-lean-project>` → `PASS ...693 declarations checked`;
각 `.mutations`에 `python3 <skill-dir>/scripts/mutate.py <absolute-model-mutations>` → Lean10/10,TLA20/20.

**다음은 큰 정상 입력의 CPU 준비/encode를 shared loop 밖으로 옮기는 경계다.**
현재 전체 접수가 PERSISTENCE_CONFIG_LOCK 안에 있어 단순 `to_thread`만으로는 poll의 같은 lock 대기를 없애지 못한다.
관측/설정 snapshot binding·bounded 준비 작업·취소 후 남은 producer·quota 소유권·종료 drain을 유지하는 변경이 필요하다.
32MiB 실패를 남긴 채7.4/U05를 완료 처리하거나 U04로 넘어가지 않았다. 서버/VM/설치·전체 백업·master 통합은 하지 않았다.

## 7.4 진행 — 설정·관측 결합과 준비 소유권 분리, CPU 지연 미해결 (2026-11-03)

큰 JSON의 준비·encode를 `PERSISTENCE_CONFIG_LOCK` 밖으로 분리했다. 취득 당시의 이미지·관측·writer signature·설정 세대를 먼저 결합하고,
준비 중 설정이 A→B로 바뀌어도 A 자료는 A로 저장하며 현재 B 활성화를 되돌리지 않는다.
이 단계는 **동기 호출 안의 잠금/소유권 분리**다. 실제 이미지 갱신 coroutine의 CPU 처리를 비동기화한 변경은 아니다.
검증한 `spot_api.py` SHA256은 `390cada78f8c0fefda0990119de5ddef00bdadef83cef44878cfa8e8a20cab61`이다.

준비 작업은 바이트 계산 전부터 기존128개 한도의 슬롯과 목적지별 stage를 보유한다. 직렬화 공간을 예약·반환하고 게시 시 큐로 원자적으로 이관한다.
종료 중인 접수·최소 간격·미완료 건수·실제 byte/decode 증가분을 게시 직전에 다시 확인한다.
준비 토큰이나 예약 byte가 남으면 writer stop과 `writes_drained`를 성공으로 표시하지 않는다.
새 실행 시작도 남은 준비가 있으면 거절하되, 정상 실행 중인 poll의 중복 start 요청은 기존처럼 무동작으로 처리한다.
새 입력 상한·수집 간격·CSV 형식·공정/Count/sentinel/TTL·장비 설정은 변경하지 않았다.

### 실제 코드 검사와 시간 계측

기존 코드에 preflight 장벽을 넣은 실제 thread 시험3개에서 설정 잠금 유지·준비 중 조기 drain·준비 직렬화를 RED로 확인했다.
이 강제 동시 호출 경계는 비동기 이동 전에 필요한 보호를 검사하며, 운영 서버에서 같은 종료 사고가 발생했다는 뜻은 아니다.
수정 후 A/B 목적지의 실제 JPEG·원래 관측·세대, 두 준비의 최소 간격 재검사, 기존 슬롯 보유·새 시작 차단,
encoding 예약 중 종료·환급을 검사했다. 정상 중복 start까지 막은 초기 보호 조건도 RED로 고정한 뒤 위치를 바로잡았다.
기존 별칭 해제 시험은 새 함수 이름에 연결했다.

최종 관련 회귀는 **한 번의302개 unittest 실행**,94.327초·exit0·skip0이며 실행 전후 소스 hash가 일치했다.
Ruff 변경2파일·프로젝트 Mypy14파일·`git diff --check`도 exit0이다. 전체 health·설치본 검증은 이번 범위가 아니다.

별도 실제 이미지/온도 task의32MiB 합성 metadata 시험에서는 이미지1개 저장·worker 실패0·예약 반환·thread 종료를 확인했다.
그러나 **동기 접수566.6494ms, 세 번째 온도 요청의 예정 시각 대비 지각 약172ms**로 CPU 지연이 남았다.
tick 재설정은0회였으므로, 원시 결과의 `OBSERVED_ACCEPTED_NO_REPHASE`를 시간 합격으로 해석하지 않는다.
실제 요청 간격과 예정/실제 요청 시각을 추가 대조했다. Windows monotonic 시계 해상도는15.625ms라 172ms를 그보다 정밀한 값으로 확대하지 않는다.
F01 hash를 확인한 합성 HTTP·실제 시계 시험이며 실제 센서 수신 보장이 아니다. 온도 fact의 큰 metadata 거절8회와 false close는 그대로 보존했다.

### 제한된 형식 검사

| 대상 | 주 담당자 최종 결과 | 범위와 가정 |
|---|---|---|
|ImageAdmissionBinding|TLC12/12설정·14/14도달·1,326,416상태,exit0|호출자2·writer1,시도0/1/3/5·슬롯1/2/128. 설정/관측 경쟁은3시도,5시도는 고정 설정/관측|
|같은 모델의 의도적 오류|17/17탐지,exit0|결합 덮어쓰기·닫힌 접수·슬롯/byte 초과·간격 누락·잘못된 clean·별칭·환급·오류 후 게시·종료 후 A 활성화 회귀|

이 상태 수는 실제 실행 횟수가 아니다. 모델은 조건이 허용되는 작업이 결국 실행되고 지역 준비가 끝난다고 가정한다.
간격 시계는0/1 임계값의 동등한 상태로 정규화했으며 절대 시간·GIL·RSS의 증명이 아니다.
일정한 추상 byte 비용을 사용하고 실제 JSON/decode 산술은 변경하지 않은 기존 별도 증명·벡터로 분리한다.
공개한 snapshot 내부를 외부에서 변경하지 않는다는 가정과 MemoryError·프로세스 중단·파일 저장/retention/probe·async 취소/재시작의 제외 범위를 모델 header에 명시했다.
새 비동기 수명은 이 모델로 검증하지 않았다. 이 전제 밖의 실제 파일·시간·원래 API 동작은 회귀와 후속 계측이 필요하다.
기존의 모든5시도 설정/관측 교차 조합은 완료하지 못해 `NOT VERIFIED`다. 3시도의 경쟁과5시도 경계를 구분해 보존했다.
탐색 중 구문·종료 stutter와 오류 주입의 `lateAccepted` 괄호 문제는 model-only였다. 원래 속성이나 실패 사례를 약화하지 않고 수정했다.
최종 모델3파일은 실제LF를 유지하고 `.gitattributes -text`로 검증 바이트를 보존한다.

### 검사 환경 오류와 자료 보존

초기 시스템 Python 호출은 자식 프로세스의 FastAPI 부재로65개 중1개가 실패했다.
이어 실행한 비격리302개 호출은 개발 PC의 실제 설정(`spot_observation_fact_enabled=True`)과 AppData가 섞여11실패·8오류를 보였다.
이를 제품 수정의 GREEN으로 바꾸지 않았다. 프로젝트 `.venv`·분리된 AppData/설정·MOCK·dotenv 차단·외부 PYTHONPATH 제거를 명시한 뒤302개를 통과했고,
정상 중복 start 보완 후 같은 범위를 다시 통과했다. 원래 실패 로그와 모든 실행 receipt를 보존한다.
비격리 실행 시간대의 개발 AppData 파일24개를 읽기 전용으로 목록·hash 확인했다(생성 시각이 해당 구간인22개 포함).
사전 hash가 없어 영향 바이트 전체나 과거 내용의 보존 여부를 확정하지 못한다. 기존 journal/manifest를 잘라내거나 삭제·덮어쓰기·이동하지 않았다.
이 자료를 실제 생산 관측 또는 출시 근거로 차용하지 않는다. 서버 데이터의 검사/변경을 수행한 기록이 아니다.

- [최종 소스·302개 로그·모델/의도적 오류·시간 한계 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-image-binding-r1/regression-r3/verification.json)
- [현재 시간 계측 해석](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-image-binding-r1/timing-analysis.json)
- [비격리 개발 시험 출력 영향 후보·제한](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-image-binding-r1/nonisolated-development-output-followup.json)
- [상태 모델](../../tla/ImageAdmissionBinding.tla) · [설정 행렬](../../tla/ImageAdmissionBinding.matrix) · [의도적 오류](../../tla/ImageAdmissionBinding.mutations)

재검사: `TLC_WORKERS=1 timeout 60s bash <skill-dir>/scripts/tlc-matrix.sh <absolute-matrix> <label>`를12개 label에 순차 적용해12/12·도달14/14·총1,326,416상태;
`TLC_WORKERS=1 timeout 120s python3 <skill-dir>/scripts/mutate.py <absolute-mutations>` → `SUMMARY 17 of 17 mutations detected`.
Windows/WSL의 실제 실행기·명령·label별 전체 로그·종료 코드는 위 검산 JSON에 연결했다.

**다음 작업은 분리한 결합 정보를 유지하는 bounded 비동기 준비와 취소·종료·재시작 소유권이다.**
그 후 실제0.5초/3초poll·1초flush의 예정 시각과 실제 발송·수신을 확인한다. 단순 no-rephase나 저장 성공으로7.4를 완료하지 않는다.
U04로 이동하거나 서버/VM/설치·전체 백업·master 통합을 실행하지 않았다.

## 7.4 진행 — 비동기 이미지 준비의 소유권 검증, 큰 문자열 시간 지연 미해결 (2026-11-03)

실제 이미지 갱신의 JSON 준비·encode를 `asyncio.to_thread`로 옮겼다. 이미지 취득 직후 원래 관측·설정 세대·목적지를 결합한 다음,
중간 await 없이 한 개의 준비 Task 참조를 게시한다. 기존 singleflight·cache와 준비 슬롯/byte 예약·게시 전 한도/간격 재검사를 유지한다.
검증한 `spot_api.py` SHA256은 `fcbc94b0fa9df75bafb55de1511ec6a91492a835939a65c53d0af80badcba61a`다.

실제 worker의 finally가 준비 token/workspace를 정리한다. 호출자·refresh·종료 controller의 취소가 thread 작업을 끝낸 것으로 취급하지 않는다.
종료는 제한 시간 동안 기다린 뒤 미완료 참조를 유지하고 false를 반환한다. 준비 없이 네트워크만 남았을 때는 취소 후 짧게 양보하며,
취소 확인을 무한히 기다리지 않는다. 완료한 성공은 정상 await 또는 명시적인 후속 stop으로 회수한다.
예상하지 못한 준비 오류와 완료 후 미회수 참조는 남기며, 새 실행이 이를 조용히 초기화하지 못하게 한다.
정상 poll이 이미 실행 중일 때 중복 start를 무동작으로 처리하는 기존 동작은 유지한다.

### 실제 코드 회귀와 남은 시간 지연

실제 thread 장벽으로 원래 A 관측·목적지와 A→B 변경, 호출자 취소, refresh/stop 취소, 종료 제한 시간 후 지연 완료,
추가 준비 차단·새 시작 차단·명시적 회수, 준비 Task 생성/실행기 제출/worker 오류를 검사했다.
네트워크 취소 확인이 늦어지는 경계와 기존20호출 singleflight도 대조했다.
최종 소스의 관련 **309개 unittest·93.870초·skip0·exit0**, 실행 전후5파일 hash 일치를 확인했다.
Ruff 변경2파일과 프로젝트 Mypy14소스도 exit0이다. 처음 RED·초기 시험 fixture 오류·이전306/309개 실행은 보존하고 최종 검사와 합산하지 않는다.
모든 이번 실행은 프로젝트 `.venv`·시험용 AppData/설정·MOCK·dotenv 차단·PYTHONPATH 제거를 적용했다.
기존 비격리 실행과 개발 출력 영향 후보의 한계는 앞 절의 기록을 유지한다.

별도 실제 이미지 task와 온도 poll, 합성 HTTP·F01 응답·실제 시계를 사용한 관찰은 다음과 같다.

| poll / 입력 / 이미지 시작 위상 | 예정 대비 최대 요청 지각 | 실제 최대 요청 간격 | 판정 범위 |
|---|---|---|---|
|0.5초 / 작은 입력 / 0.45초|약16ms|518.9086ms|비교 관찰|
|0.5초 / 32MiB / 0.45초|125ms|604.718ms|큰 입력 지연 미해결|
|0.5초 / 32MiB / 0.03초|약78ms|570.5392ms|다른 위상에서도 지연 남음|
|0.5초 / 50MiB / 0.45초|약16ms|506.5873ms|준비 전 한도 거절, 큰 정상 입력의 대체 성공이 아님|
|3초 / 32MiB / 2.95초|약16ms|3014.0661ms|한정 위상 관찰|

각 실행은 온도 요청8건·작은JPEG 취득1회다.32/50MiB metadata는 온도fact 한도를 넘어8회 거절·false close가 남았으므로 저장 무결성 합격이 아니다.
작은 입력은 fact8건을 접수했다.32MiB는 이미지1개 저장·worker 실패0·논리 예약 반환을 확인했지만 시간 합격으로 올리지 않는다.
모든 실행에서 tick 재설정0회였어도 실제 발송 지각은 남는다. Windows monotonic 해상도15.625ms이며8건에서 새p99/SLO를 정하지 않는다.
별도 profiling 실행은 큰 단일 `encode_basestring` 약108.7ms·UTF-8 `str.encode` 약85.9ms·전체 `json.loads` 약53.9ms를 관찰했다.
중첩된 C호출 시간은 합산하지 않으며 GIL 점유를 직접 측정한 결과도 아니다. 이 비용은 추가 개선 후보이며 원인 전체를 확정한 것은 아니다.

시간 관찰 소스는 `4973ba1b...`였고 최종 소스와 다른 부분은 진단 getter가 준비 Task 전역을 한 번만 읽도록 바꾼 것이다.
해당 getter를 호출하지 않는 관찰 경로의 바이트가 같음을 원래 파일 hash 재구성으로 대조했다. 최종 전체파일 hash로 시간 관찰을 다시 실행했다고 표현하지 않는다.
아직1초CSV증거flush를 포함한 최종 통합 위상 검증은 없다.

### 제한된 상태 검사와 의도적 오류

| 대상 | 주 담당자 최종 결과 | 보장 범위와 남는 가정 |
|---|---|---|
|ImageAsyncPreparation|TLC10/10설정·18/18도달·345,038상태,exit0|한 loop·준비 작업1개·취득0/1/3회·stop0/2회.1회에서 설정/관측을 함께 한 번 변경,3회는 고정 입력|
|같은 모델의 의도적 오류|16/16탐지,exit0|소유권 유실·조기 환급/완료·잘못된 clean/재시작·취소 전파·완료 알림 유실·종료 무한 대기 등11불변식/5시간 속성 모두 연결|

TLC는 나열한 작은 크기의 모델에서 단계 순서를 탐색했으며 상태 수는 실제 실행 횟수가 아니다.
worker 작업은 재사용되는 executor OS thread의 전체 수명이 아니다. 활성화된 loop/worker 단계가 결국 실행되고 worker가 끝난다는 공정성을 가정하며,
절대 지연·GIL·RSS를 증명하지 않는다. private 준비Task 임의 취소·전체loop 종료·OOM·임의 Task factory·취소를 삼킨 뒤JPEG를 반환하는 대체 transport는 제외한다.
실제 전송기는 CancelledError를 전파한다. 멈춘 네트워크·미확인 취소는 성공으로 회수하지 않는다.
실제 byte 산술·큐 게시·저장/복구와 독립적인 설정 변경은 기존 결합/decode 모델 및 native 회귀의 범위다.

최초3회 취득 구성은60초에 exit124여서 해당 시도는 `NOT VERIFIED`로 보존했다. 같은 상태 범위·속성을 유지하고 실행 전에 예산을180초로 늘려 통과했다.
나머지 label은60초·전체 의도적 오류 검사는120초 제한으로 실행했다. 도달 증인의 완료/미회수 조건과 Task 완료 상태의 대응을 강화한 최종 모델을 주 담당자가 재검사했다.
이 과정의 반례 수정은 model-only이며 새로운 운영 장애가 확인됐다는 의미가 아니다. 검증 바이트를 유지하도록 새 모델3파일의LF를 `.gitattributes -text`로 고정한다.

새 준비Task·보존된 예외 참조가 원래 metadata graph를 더 오래 유지할 수 있다. 한 개라는 제한과 논리 예약 반환만으로 전체RSS 상한이나 모든 객체 해제를 증명하지 않는다.
관찰에서 `asyncio.run` 종료 뒤 잔여 thread가 없었지만, 개별 stop 때 shared executor의 유휴 thread까지 사라져야 한다는 주장은 하지 않는다.
이 비용과 큰 문자열 지연 보완 후 실제0.5초/3초poll·1초CSV증거flush 검증을 이어간다. 입력을 생략하거나 수집 간격·한도를 임의 변경해 통과시키지 않는다.

- [최종309개 로그·소스·상태/의도적 오류·시간 해석 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-image-async-r1/regression-r3/verification.json)
- [비동기 소유권 상태 모델](../../tla/ImageAsyncPreparation.tla) · [설정 행렬](../../tla/ImageAsyncPreparation.matrix) · [의도적 오류](../../tla/ImageAsyncPreparation.mutations)

재검사: `TLC_WORKERS=1 timeout <60s;three180s> bash <skill-dir>/scripts/tlc-matrix.sh <absolute-matrix> <label>`를 label별 순차 적용 →10/10·18/18·345,038상태.
`expected-network` 선택은 substring 규칙상 `unexpected-network`도 실행하므로 중복 집계하지 않았다.
`TLC_WORKERS=1 timeout 120s python3 <skill-dir>/scripts/mutate.py <absolute-mutations>` →`SUMMARY 16 of 16 mutations detected`.
실제Windows/WSL 실행기·명령·label별 로그·종료 코드·예산 변경·소스 hash는 위 검산에 연결했다.

## 7.4 진행 — 이미지 snapshot 조각 인코딩·예약 검증, 최종 시간 조건 미완료 (2026-11-04)

이미지 연결 snapshot의 문자열·key를4096 codepoint씩 JSON 이스케이프·UTF-8 변환하고 마지막에 불변 bytes로 합친다.
전체 필드와 기존 `ensure_ascii=False/allow_nan=False/sort_keys=True/compact` 바이트를 유지한다. 거대한 aggregate text를 한 번에 UTF-8 변환하지 않는다.
조각 크기는 처리 단위이며 입력 상한이 아니다. 전체128MiB 예산·원래JPEG 한도·설정/관측 binding·한 개의 비동기 준비와 취소/종료 보호는 유지한다.
기존 공용 `encode_json_payload`와 CSV/온도 경로는 그대로이며, 이미지 전용 helper와 예약 계산만 연결했다.
최종 `persistence_payload.py` SHA256은 `70af0b84ca6af84d806869d8415f5a11e198e9300edaff3a0e239443908bfbd0`,
`spot_api.py`는 `8900bc08d5d016509de02a0e9802bb22710a59e620bda982e52a009ac4da5b38`다.

새 작업 공간은 기존 floor에 UTF-8 조각 합계와 최종 bytes의 공존, 두 source slice·두 escaped text·새 encoded fragment 및 변환 key text를 포함한다.
`image_snapshot_encoding_workspace`로 계산한 뒤 기존 account lock에서 먼저 예약한다. 공간이 부족하면 인코딩 전에 사유 있는 한도 거절을 반환한다.
접수 후에는 실제 bytes와 기존 공유 decode pool로 이관하며 취소·실패·종료 때의 기존 반환/보존 동작을 유지한다.
이 논리 payload 계산은 Python 컨테이너/header·전체RSS의 상한이 아니다.

### RED·회귀 및 정상 수집 경계

실제 이미지 접수의 문자열 encoder를 관찰한 RED에서 단일 호출이2,097,152자/196,608자를 받는 것을 확인했다.
처음 RED의 임의 capture ID는 정리 시 writer 오류도 만들었으므로 자동 생성 ID로 시험 fixture를 수정했다. 해당 오류를 제품 수정의 근거로 삼지 않았다.
수정 후 실제 접수의 bounded 문자열 호출과 전체 canonical bytes를 대조했다. 독립 helper 검사에서는 ASCII·Latin1·한글·비BMP·escape,
긴 key·4095/4096/4097 및 이전16384 경계·중첩/공유 구조·scalar key 등314개 사례의 바이트가 같았다.
잘못된 타입·숫자·surrogate·순환의 오류 분류도 유지했다. 예약 바로 아래/같음, 인코딩 전 예약과 한도 거절·반환을 실제 account에서 검사했다.

초기16384자 구현의314개 확대 회귀는1실패·2오류였다. 두 오류는 옛 encoder 이름을 patch하던 시험 연결이었다.
실패는7MiB에서 두 번째1.5MiBJPEG+768KiB연결 snapshot을 거절한 것으로, 거친 조각의 보수적 작업 공간 증가가 원인이었다.
시험 예산·입력·기대값을 늘리지 않고 처리 조각만4096으로 줄여 원래2capture접수/3번째거절/완료후재접수 경계를 복원했다.
과거 실패와16384자 시간 관찰은 보존하며 최종4096 결과로 덮지 않는다.

최종 현재 소스의 관련 **315개 unittest·94.367초·skip0·exit0**, 실행 전후6파일 hash 일치를 확인했다.
Ruff 변경5파일·프로젝트 Mypy14소스·`persistence_payload.py` 직접 Mypy1소스도 exit0이다.
모두 시험용 AppData/설정·MOCK·프로젝트 `.venv`·dotenv 차단·PYTHONPATH 제거를 적용했다. 전체health·설치본 검사는 이번 범위가 아니다.

### 예약 산술의 조건부 증명

| 대상 | 주 담당자 최종 결과 | 범위 |
|---|---|---|
|ImageSnapshotEncodingBudget|전체Lean프로젝트729선언 검사·새target36선언,exit0; 제한 입력147,492개·Python벡터37/37대조|Python 비음수 arbitrary-precision int와 Lean Nat. 실제4095/4096/4097 및 기존16384 경계를 유지|
|같은 모델의 의도적 오류|17/17탐지,exit0|누락한 UTF-8 prefix/key/사본·잘못된 min/max·경계 오차·부족한 예약의 승인 등을 복사한 모델에서 탐지|

Lean은 명시된 native live-size 전제 아래 조각 생성·최종 join·scalar token의 공간이 예약을 넘지 않음을 증명했다.
전체729선언은 과거 모델도 포함하며729개 제품 시험 또는729개의 독립 새 속성을 뜻하지 않는다.
문자열 조각의 source/escaped/UTF-8 크기와 prefix·key text 합계가 preflight bound 안에 든다는 가정을 header에 명시했다.
scalar 분기는 같은 `json.dumps` token의 text/bytes 합계를 별도로 다루고 문자열의6*C+2 한도를 강요하지 않는다.
정확한 UTF-8/JSON 내용·slicing 종료·stdlib 내부 추가 임시 할당·allocator·header·GIL·시간·이벤트 순서를 직접 증명한 결과는 아니다.
해당 내용과 예약 순서는 native 검사에 연결하며 숫자의 렌더링 시간 제한도 증명하지 않았다.

실제16384→4096 코드 변경을 근거로 다시 동결했고 안전 명제·기존147,492입력과25벡터는 유지하며12경계 벡터를 추가했다.
scalar peak 정리 한 개는 기존35개 동결 기록을 바꾸지 않고 추가했다. 기존T+B 항은 max(2T,2B)에 지배되므로 의미 없는 그 항의 삭제를 탐지했다고 주장하지 않는다.
17번째 심각한 workspace 축소는 선행 정리에서 탐지됐으며 새 scalar 정리 자체의 진단명이 출력됐다고 부르지 않는다.
탐색 중 Lean 예약어를 사용한 초안 parse 오류는 model-only였고 freeze 전에 고쳤다. 검증한 모델3개 raw bytes는 `.gitattributes -text`로 보존한다.
이 단계는 순차 예약 산술 변경이며 비동기 handover 상태 전이는 바꾸지 않았다. 기존TLA 결과를 새 수치·내용 검증의 대체 근거로 쓰지 않는다.

### 최종4096자 구현의 시간 관찰

| poll / metadata / 이미지 위상 | 예정 대비 최대 요청 지각 | 실제 최대 요청 간격 |
|---|---|---|
|0.5초 / 작은 입력 / 0.45초|약16ms|522.5391ms|
|0.5초 / 32MiB / 0.45초|약31ms|533.4431ms|
|0.5초 / 32MiB / 0.03초|약32ms|508.9099ms|
|0.5초 / 50MiB / 0.45초|약15ms|507.7479ms|
|3초 / 32MiB / 2.95초|약16ms|3013.9401ms|

앞선125/78ms보다 줄었지만 각 실행은8요청·작은JPEG1취득의 합성 HTTP/F01·실제시계 관찰이다. 최종 source2파일 hash와 실행 후 hash가 일치했다.
50MiB는 인코딩 전 한도 거절이며 큰 정상 입력의 대체 성공이 아니다.32/50MiB의 온도fact 거절8회와 false close는 유지한다.
작은 입력은8fact를 접수했다.32MiB에서는 이미지1개 저장·worker 실패0·논리 예약 반환·loop 종료 뒤 잔여 thread0을 확인했으나 전체 저장 QA나 시간 합격으로 올리지 않는다.
모든 실행의 tick 재설정은0회이며 이 값만으로 실제 발송이 제때였다고 판정하지 않는다. Windows monotonic 해상도15.625ms를 고려하고8건에서 새p99/SLO를 정하지 않는다.

별도 profiling에서는 문자열 encoder8,307호출의 최대 입력4096자를 확인했다. 그러나 해당 호출의 관찰된 wall span 최대56.5958ms도 남겼다.
입력 길이가 제한됐다는 사실은 호출 시간 상한의 증명이 아니다. 전체 `json.loads` 약32.1889ms와 preflight의32MiB `count` 약9.51ms도 남는다.
C/profile span은 스케줄링·중첩 영향을 포함하며 `bytes.join` span에는 Python 조각 generator 실행도 들어간다. 합산하거나 연속 GIL 점유 시간으로 해석하지 않는다.
1초CSV증거flush를 포함한 최종 위상과 새bytechunk/list/frame·기존Task/예외 참조 비용은 아직 미검증이다.

- [최종315개 로그·소스·산술/변이·현재 시간 관찰 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-chunked-encoding-r1/regression-r2/verification.json)
- [예약 산술 모델](../../lean/Model/ImageSnapshotEncodingBudget.lean) · [동결 명제](../../lean/Model/ImageSnapshotEncodingBudget.statements) · [의도적 오류](../../lean/Model/ImageSnapshotEncodingBudget.mutations)

재검사: `timeout 120s bash <skill-dir>/scripts/lean-check.sh <absolute-lean-project>` →`PASS ...729 declarations checked, no unfinished proof (sorry), no added axiom`;
`timeout 120s python3 <skill-dir>/scripts/mutate.py <absolute-mutations>` →`SUMMARY 17 of 17 mutations detected`.
실제Windows/WSL 실행기·전체 로그·종료 코드·source hash·37개 native 대조는 위 검산에 연결했다.

## 7.4 진행 — 문자열 범위 스캔·동등성 검증, Unicode 수집 지연 확인 (2026-11-04)

큰 문자열 전체에 적용하던 C `count/find/max` 처리를 보완했다. JSON escape와 CSV quote 검사는 원본을 자르지 않고 최대65,536자 범위를 순서대로 검사한다.
문자열 폭 계산은 Python 순회로 바꾸고 첫 비BMP 문자에서 폭4를 확정한다. JSON의 Unicode 폭·UTF8 크기는 한 번의 순회에서 계산한다.
처리 범위는 입력 상한이 아니다. 기존 JSON/CSV 바이트·폭·사본 수·공유 참조·한도와 접수 전 예약을 유지한다.
초기 ASCII 최소 예산 검사는 순회 전에 수행하며, 앞선 surrogate 뒤에 더 넓은 문자가 있는 경우에도 기존 예산 거절을 invalid 오류보다 먼저 반환한다.
큐·목적지 세대·취소/종료 소유권은 이번 변경에서 바꾸지 않았다. 범위가 제한됐다는 사실로 호출 시간 상한을 주장하지 않는다.

### 실제 회귀와 소스 대응

변경 전 RED는6개 시험·5개 실패·exit1이었다. JSON/CSV의2MiB 전체 범위 호출과 JSON/CSV/decoded 폭 계산의 전체 `max`를 실제 경로에서 탐지했다.
그 실패와 원시 로그를 보존하고 입력·quota·기대값은 유지한 채 공용 문자열 처리만 보완했다.

최종 제품 소스의8개 관련 모듈 **705개·602.253초·skip0·exit0**을 확인했다. 기존 F01도 보유 원본 hash를 확인해 실행 환경에 포함했다.
이후 동결된 모델 출력260개를 저장소의 JSON fixture와 실제 Python 단위 시험에 연결했다. 마지막 모듈 검사는 **11개·0.450초·skip0·exit0**이다.
705개 당시 시험 파일과 최종 파일의 차이는 `Path` import와 벡터 시험 한 개뿐이며, 이를 제거한 바이트의 SHA256이 당시 시험 소스와 정확히 일치한다.
705와11은 겹치는 별도 실행이므로 합산하지 않는다. 제품 소스는 두 실행 사이에 바뀌지 않았다.

`persistence_payload.py` SHA256은 `911d60032fab353f59eb90d7fe95453f97322c4acc27f965b8d32d3d5c4afd5f`,
`spot_api.py`는 앞선 `8900bc08d5d016509de02a0e9802bb22710a59e620bda982e52a009ac4da5b38`를 유지한다.
최종 변경2파일 Ruff, 프로젝트 Mypy14소스, payload 직접 Mypy1소스와 diff 검사는 모두 exit0이다.
시험은 분리된 AppData/config·프로젝트 `.venv`·MOCK·dotenv 차단·PYTHONPATH 제거를 적용했다. 운영 서버·VM·설치·백업 작업은 하지 않았다.

### 문자열 계산의 조건부 증명

| 대상 | 주 담당자 독립 검사 | 확인 범위와 제외 |
|---|---|---|
|BoundedStringScan|전체 Lean828선언 검사·새 대상99선언, exit0; 제한 상태67,860개 차이0; 실제 Python260/260대조|범위의 유일한 포함·분할 count/any, 폭·UTF8·escape, prefix 예산 및 오류 우선순위. Lean Nat와 Python 비음수 arbitrary-precision int, Unicode0..0x10ffff|
|같은 모델의 의도적 오류|11/11탐지, exit0|범위 누락·잘못된 any·폭 경계·같은 예산 거절·surrogate 우선순위·UTF8 및 escape 누락을 복사한 모델에서 탐지|

Lean은 가정 아래 모든 크기의 해당 순차 성질을 증명하며,828은 전체 과거 모델을 포함한 선언 수다. 제품828개 시험 또는 전체 구현의 정확성을 뜻하지 않는다.
67,860은 제한 입력 검사이며260개는 실제 구현과의 별도 대조다. 동결된 정의·명제를 유지했고 미완성 증명(`sorry`)이나 추가 가정(`axiom`)은 없었다.
원본 문자열이 불변이고 분할 범위가 빠짐없이 대응한다는 전제를 사용한다. Python str subclass·컨테이너 alias 전체·GIL·벽시계·RSS·할당기·파일 I/O와 큐 순서는 이 증명에 포함되지 않는다.
공용 순차 계산만 바뀌므로 추가 TLA 프로토콜 모델은 만들지 않았으며, 기존 종료·owner 회귀는 그대로 검사했다.

### 실제 시계 관찰과 남은 실패

| poll / 입력 / 이미지 위상 | 예정 대비 최대 요청 지각 | 실제 최대 요청 간격 | tick 재설정 |
|---|---|---|---|
|0.5초 / 작은 입력 / 0.45초|약16ms|509.1764ms|0회|
|0.5초 / ASCII32MiB / 0.45초|약47ms|546.9893ms|0회|
|0.5초 / ASCII32MiB / 0.03초|약15ms|516.4421ms|0회|
|0.5초 / ASCII50MiB / 0.45초|약16ms|505.1479ms|0회|
|3초 / ASCII32MiB / 2.95초|약15ms|3012.7645ms|0회|
|0.5초 / Latin1 209만자 / 0.45초|약0ms|1183.1474ms|1회|
|0.5초 / BMP 209만자 / 0.45초|약31ms|1183.8822ms|1회|
|0.5초 / 비BMP 209만자 / 0.45초|약31ms|1200.2210ms|1회|

Unicode 각 입력은2,097,152 codepoint이며 UTF8은 각각4/6/8MiB다. 같은2MiB 파일 입력이라고 부르지 않는다.
각 실행은 온도8요청·작은JPEG1취득의 합성 HTTP/F01 관찰이다. 실제 장비 성능 판정이나 새p99/SLO 근거가 아니다.
이미지는50MiB 한도 거절0저장을 제외하고1개씩 저장됐고 예약 반환·worker 실패0·루프 종료 뒤 잔여 thread0을 확인했다.
ASCII32/50MiB의 온도fact8회 한도 거절과 false close는 유지한다. Unicode Latin1은8접수/8완료/거절0/true close,
BMP는6접수/6완료/2거절/false close, 비BMP는0접수/8거절/false close였다. 이 차이를 정상 저장 QA로 바꾸지 않는다.

Latin1의 약0ms 지각만 보면 정상으로 오해할 수 있으나 실제 간격은1.18초이고 tick이 재설정됐다. 재설정된 예정값과 실제 간격을 함께 보존한다.
별도 같은 Latin1 입력의 가벼운 호출 관찰에서 실제 `_write_spot_observation_fact_async`8회가 모두 loop thread에 있었고,
각 호출이322.0718~578.0039ms를 썼다. 그 실행도 최대 요청 간격1199.5041ms와 tick 재설정1회를 보였다.
현재 함수는 내부에서 `enqueue_detailed`를 동기 호출하며, 해당 큐는 공유 lock 아래 preflight·인코딩을 수행한다.
따라서 온도 접수 CPU를 단순히 thread로 옮기는 것뿐 아니라 긴 공유 lock과 취소·종료·설정 세대의 소유권을 함께 보완해야 한다.

별도 이미지 profiling의 전체 JSON decode는35.3683ms였고, 기록된 producer C span에는65,536자를 넘는 count가 없었다.
span은 스케줄링·중첩 실행을 포함하며 실제 단일 요청 지각47ms의 원인을 모두 증명한 것은 아니다. 이전31/32ms 기록도 유지하고 이번 값을 평균내거나 통과로 재작성하지 않는다.
최종0.5초/3초poll·1초CSV증거flush 통합 위상과 새chunk/list/frame·Task/예외 참조의 메모리 비용은 계속 미완료다.

- [705개 로그·최종11개·260벡터·모델·10회 관찰 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-string-scan-r1/regression-wide-r1/verification.json)
- [문자열 모델](../../lean/Model/BoundedStringScan.lean) · [동결 명제](../../lean/Model/BoundedStringScan.statements) · [의도적 오류](../../lean/Model/BoundedStringScan.mutations) · [원래 모델 출력 fixture](../../backend/tests/string_scan_vectors.json)

재검사: `timeout 120s bash <skill-dir>/scripts/lean-check.sh <absolute-lean-project>` → `PASS ...828 declarations checked, no unfinished proof (sorry), no added axiom`;
`timeout 120s python3 <skill-dir>/scripts/mutate.py <absolute-mutations>` → `SUMMARY 11 of 11 mutations detected`.
native 명령과 분리 환경·소스 연결은 검산 JSON의 `native`, `final_native`, `test_source_bridge`를 따른다.
Git 저장 시 CRLF→LF 정규화만 발생하는 제품 소스·JSON은 [인덱스 대응 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-string-scan-r1/index-source-bridge.json)으로 실행 바이트와 연결한다. 모델3개는 검사한 raw bytes를 그대로 보존한다.

### 후속 온도 접수의 첫 실패 시험

위 문자열 수정은 `3f77678c65869ed5d2720205b9f73e2d6d074391`에 커밋했다. 이어 기존 [FactPollingTests](../../backend/tests/test_temperature_fact_queue.py)에 실제 writer/queue와2Mi codepoint Latin1 입력을 사용하는 시험 한 개를 추가했다.
입력1건의 접수/완료1·거절0·예약 반환0·정상 drain을 먼저 확인한 뒤, 실제 preflight가 수집 loop thread에서 실행됐다는 단정에서 실패했다.
결과는 **1개·0.534초·failure1·exit1**이며 harness 예외나 임의 시간 제한으로 실패한 것이 아니다. asyncio의0.422초 동기 실행 관찰도 원문에 보존한다.
현재는 이 RED 시험만 추가한 상태이며 온도 접수 제품 경로는 아직 수정하지 않았다. 앞선705개/11개 통과를 이 새 시험의 통과로 확대하지 않는다.
[첫 RED의 명령·소스·전체 로그 식별값](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-temperature-admission-r1/red-r1/receipt.json)과
[다음 수정의 범위·소유권 검토 조건](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-temperature-admission-r1/plan.md)을 남겼다.

## 7.4 진행 — 온도 접수 작업의 소유권과 참조 수명 보완 (2026-11-04)

온도 접수의 preflight·인코딩을 세대들이 공유하는 단일 FIFO 준비 worker로 옮기는 후보 코드를 작성했다.
원래 ID·설정 세대·목적지를 접수 시 고정하고, 준비 중인 입력도 기존 접수 건수에 포함한다. 문자열 내용은 공유하고 컨테이너 구조를 분리하며,
원문 참조의 최소 문자 수 예약과 기존 직렬화 bytes 예약은 별도로 관리한다. 이 예약을 전체 RSS 상한으로 표현하지 않는다.
수집 호출부는 준비 완료를 기다리지 않으며, 동기 호환 호출과 명시적 비동기 대기 호출은 같은 소유된 결과를 기다린다.

실제 큐의 오류 주입에서 예외 traceback, 게시 직후의 이벤트 지역 참조, 저장 완료 행의 지역 참조가 예산 반환 뒤에도 메모리를 붙잡는 문제를 재현했다.
원래 실패 로그를 보존하고, 해당 참조를 먼저 해제한 뒤 예약을 반환하도록 수정했다. 최종 후보의 이 세 회귀는 **3개·0.352초·skip0·exit0**이다.
실행 전후 소스 hash가 같으며, 큐 파일은 `2920d49442f278416ddbdc137d4eef26efeeba5ffb725ae320bcb35b5f78c804`다.
[세 참조 수명 회귀의 명령·소스·로그 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-temperature-admission-r1/aliases-green-r1/receipt.json)을 확인했다.

세 참조 수명 회귀를 마친 시점에는 최종 관련 회귀·형식 모델 대조·시간과 메모리 재계측이 남아 있었다.
앞선705개 통과는 이전 문자열 수정의 기록이다. 아래725개 실행이 현재 후보의 관련 회귀를 확인한다.

### 현재 후보의 회귀·모델 대조 완료

최종 후보의 관련8개 모듈 **725개·608.653초·skip0·exit0**을 확인했다. 실행 전후8개 소스 hash가 일치하며,
F01을 포함한 분리 AppData/config·MOCK·dotenv 차단·PYTHONPATH 제거 환경이다. 로그 전체226,749바이트에서725개 시험과 최종OK를 확인했다.
기존 Starlette 사용 중단 안내와 의도적 잘못된 CSV 입력의 Pydantic 경고도 보존한다. Ruff5파일·프로젝트Mypy14소스는 exit0이다.
별도 부분 실행의3개·2개 벡터 시험은725개와 겹치므로 더하지 않는다.

| 대상 | 주 담당자 독립 검사 | 확인 범위와 한계 |
|---|---|---|
|FactAdmissionSourceBound|전체Lean1,067선언·새모델20개 명제, exit0; 제한 입력279개·예약상태8,100개; native215개 source+16개 ledger 일치|최소 JSON 문자 수·기존 singleton 예산 보존·등록/반환 산술. Lean Nat/Python 비음수 arbitrary-precision int. 2^64 경계 ledger는 분리한 산술 상태이며 실제 입력 도달성을 주장하지 않음|
|같은 산술 모델의 의도적 오류|12/12탐지, exit0|동결 정의·명제와 변이 bytes는 유지했다. 소스 연결 주석을 갱신한 최종 모델을 전체 검사하고 동일231개 출력을 다시 대조함|
|FactAdmissionPipeline|23/23조건·24/24도달 검사·합산1,411,360상태, exit0|0–5입력·1/2세대·단일 공유 준비 worker·capacity1/2/256·유한 bytes/16MiB 조건. 등록·취소·seal·늦은 완료·실패·마감·재시작 소유권. writer 내부 I/O·임의 OOM·GIL·RSS·벽시계는 제외|
|같은 동시 실행 모델의 의도적 오류|27/27탐지, exit0|예약 누락·조기 반환·지역 참조 잔존·FIFO/ID/세대 변경·잘못된 drain/release/close·취소 전파·수명 정체를 복사한 모델에서 탐지|

TLC 상태 수는 명시한 크기의 모델 순서를 탐색한 수이며 실제 실행 횟수가 아니다. Lean 전체 선언 수도 제품 시험 수가 아니다.
파일 초기화·스풀 복구가 유한하게 동작하고 실행 가능한 스레드가 결국 실행된다는 가정을 사용한다. 실제 구현 전체의 정확성 증명으로 확대하지 않는다.
위험 평가에서 큐 수락·자원 소유권·drain/종료·설정 세대 전환을 고위험으로 분류해 위 두 모델과 실제 owner 회귀를 함께 적용했다.
CSV 파일 전환·영속 쓰기/복구 내부·Count/공정 상태/sentinel/TTL·이력 시퀀스/커서의 구현은 바꾸지 않았다.
관련 기존 저장·CSV·종료 회귀는725개 실행에 포함했으며, 그 영역 전체가 새 모델로 증명됐다고 해석하지 않는다.

예외 traceback과 게시/저장 지역 참조의 반례는 실제 큐에서 `reproduced`였다. 반면46상태의 종료 기록 실패는 `model-only` 전사 오류였다.
종료 후 live owner에 늦게 거절된 요청을 추가할 수 있지만 이미 보관한 `_RetiredFactGeneration` snapshot은 별개다.
실제 큐 대조에서 원본 불변·보관 거절0·live 거절1을 확인하고, 모델도 live 오류와 보관 공개 snapshot/호출 당시 근거를 분리했다.
원래FAIL을 보존했고, 보관 snapshot을 live counter로 되돌리는 변이는 계속 탐지한다.

### 실제 시계 관찰과 남은 예산 경쟁

무거운 회귀·모델 프로세스가 모두 종료된 뒤 같은8조건을 실제 시계로 다시 관찰했다. 각 실행은 합성HTTP/F01 온도8요청·작은JPEG1취득이며 현장 장비 시험이 아니다.

|poll / 입력 / 이미지 위상|최대 예정 대비 지각|실제 최대 요청 간격|tick 재설정|
|---|---|---|---|
|0.5초 / 작은 입력 / 0.45초|16ms|509.4601ms|0|
|0.5초 / ASCII32MiB / 0.45초|16ms|516.5551ms|0|
|0.5초 / ASCII32MiB / 0.03초|31ms|526.4822ms|0|
|0.5초 / ASCII50MiB / 0.45초|15ms|519.1965ms|0|
|3초 / ASCII32MiB / 2.95초|16ms|3016.6323ms|0|
|0.5초 / Latin1 209만자 / 0.45초|31ms|518.4399ms|0|
|0.5초 / BMP 209만자 / 0.45초|15ms|515.0608ms|0|
|0.5초 / 비BMP 209만자 / 0.45초|62ms|549.9696ms|0|

새 동기 제출 호출64회의 범위는0.1587–2.0528ms이고 실제 fact preflight는 모두 loop 밖에서 수행됐다.
앞선322–578ms 동기 접수와1.18–1.20초 Unicode 간격보다 줄었지만, 이 소수 관찰을 새p99/SLO나 호출 시간 상한으로 부르지 않는다.
Windows monotonic 해상도와 스케줄링 영향도 유지한다. ASCII 조기 위상의31ms와 비BMP의62ms 지각을 골라 빼지 않는다.

작은 입력은8접수·정상close였다. ASCII32/50MiB는기존16MiB fact 한도에8회 거절됐고 false close였다.
이번 Latin1은7접수/1거절, BMP5접수/3거절, 비BMP0접수/8거절로 모두 false close였다. 공유 payload 경쟁에 의한 `pending_byte_limit`를 기록했다.
특히 이전 Latin1 8접수/정상close와 같다고 처리하지 않는다. 수집 간격 개선과 저장 접수 성공은 별도이며 이 경쟁을 이어서 분석한다.
50MiB 이미지 한도 거절 외에는 이미지1개씩 저장됐고, 예약 반환·작업 종료 후 잔여thread0·입력/결과ID 연결을 확인했다.
전체 JSON decode와1초CSV증거flush 통합 위상, 새 source/container/Future/Task/frame/예외 참조 메모리 비용은 남는다.

- [725개 로그·231벡터·모델·8회 시간 관찰 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-temperature-admission-r1/regression-wide-r1/verification.json)
- [소스 예약 산술 모델](../../lean/Model/FactAdmissionSourceBound.lean) · [동결 명제](../../lean/Model/FactAdmissionSourceBound.statements) · [산술 변이](../../lean/Model/FactAdmissionSourceBound.mutations) · [native 벡터](../../backend/tests/fact_admission_source_vectors.json)
- [접수 프로토콜 모델](../../tla/FactAdmissionPipeline.tla) · [검사 조건](../../tla/FactAdmissionPipeline.matrix) · [프로토콜 변이](../../tla/FactAdmissionPipeline.mutations)

재검사: `timeout 120s bash <skill-dir>/scripts/lean-check.sh <absolute-lean-project>` → `PASS ...1067 declarations checked, no unfinished proof (sorry), no added axiom`;
`timeout 120s python3 <skill-dir>/scripts/mutate.py <absolute-Lean-mutations>` → `SUMMARY 12 of 12 mutations detected`.
TLC는 matrix의각 `run` 전체 label을 필터로 같은120초 실행기에 전달해23조건을 모두 검사했다. 합계23/23조건·24/24도달이며 각SUMMARY와 전체 로그는 검산 JSON을 따른다.
`timeout 120s python3 <skill-dir>/scripts/mutate.py <absolute-TLA-mutations>` → `SUMMARY 27 of 27 mutations detected`.

## 7.4 진행 — 오래된 여유 예산의 잘못된 거절 보완, 실제 예산 경쟁·CSV 마감 미완료 (2026-11-04)

기준 HEAD `50d29d47`에서 준비 작업이 시작될 때 읽은 여유 예산을 CPU 스캔 뒤에도 사용했다.
그동안 다른 writer가 실제12MiB 예약을 반환해도 이전4MiB 여유만으로 맞는 입력을 거절했다.
실제 큐의2Mi-codepoint Latin1 입력을 고정한 `red-r2`는 `pending_byte_limit`로 exit1이었다.
preflight는 기존 전체16MiB 크기 한도로 계산하고, 실제 공간 예약은 기존 잠금 안에서 **현재 점유량**과 대조하도록 보완했다.
한도를 늘리거나 대기 루프·입력 축소·poll 주기 변경을 추가하지 않았다. 실제 경쟁 예약이 남는 경우의 거절도 유지한다.
수정 뒤 `green-r3`는1개·0.430초·exit0이며 원래 문자열, 저장 키/온도1행, 종료 후 세 예약0을 확인했다.

최초 `red-r1`과 `green-r1/r2`도 보존한다. 첫 fixture의 큰 `instrument_info`는 별도 CSV 출력 예산까지 초과했다.
수정된 fixture는 기존 raw 입력 필드 `source_payload_for_budget`로 같은2Mi 문자열·스캔 비용을 유지하면서 CSV 출력 계약을 분리한다.
같은 수정 fixture와 실제 이전 제품 소스의 `red-r2`를 다시 확인했으므로 fixture 변경 자체를 제품 수정 효과로 계산하지 않는다.

| 검증 | 최종 결과 | 범위 |
|---|---|---|
|관련8개 모듈|**726개·611.352초·skip0·exit0**|F01 포함, AppData/config 분리·MOCK·dotenv 차단·PYTHONPATH 제거. 전체227,754바이트 로그와 실행 전후8소스 hash 일치|
|정적 검사|Ruff 변경2파일·프로젝트 Mypy14소스, 각각exit0|전체 health 완료가 아님|
|FactAdmissionPipeline|**23/23조건·26/26도달·합산1,638,698상태, exit0**|이전 불변식·활성 조건을 유지하고 `NoStalePreflightRejection`과 반환 후 접수 witness 추가|
|프로토콜 의도적 오류|**28/28탐지, exit0**|오래된 여유 한도를 복원한 변이 포함. 원래 모델 RED의39상태/38전이 반례는 실제 native RED와 대응하므로 `reproduced`|
|소스 예약 산술|전체Lean **1,067선언·20명제, exit0**, native231벡터 동일|소스 연결 주석만 변경. namespace 본문·동결 명제/변이 bytes 불변으로 기존12/12변이 근거 재사용|

형식 검증의 위험 범위는 큐 수락·동시 예약·자원 소유권·drain/종료·세대 전환이다.
상태 경계0–5입력·1/2세대·단일 준비 worker·capacity1/2/256·유한 bytes 조건과 유한/공정 실행 가정을 유지한다.
writer 내부 I/O·CSV 전환/복구 내부·GIL·RSS·벽시계 지연의 증명이 아니다. Count/sentinel/TTL·이력/커서 코드는 바꾸지 않았다.
새 검산 도우미의 첫 실행은 reach 항목이 없는 TLC SUMMARY를 읽지 못해 실패했다. parser만 보완하고 원래 출력·실패 기록을 보존했다.

### 최종 소스의 시간·CSV 위상 관찰

무거운 회귀·모델 실행이 종료된 뒤 실제 시계14조건을 관찰했다. 각 실행은 합성 HTTP/F01 온도8요청과 이미지 취득이다.
그중6조건은 실제 CSVLoggerService의1초 CSV/증거 flush를 사용했다. 별도 합성 생산 thread가 게시 snapshot을 실제 FactoryData로 매핑하므로,
전체 PLC/history monitor나 현장 앱 검증은 아니다. 최초 미실행 CSV probe 초안의 loop-thread 구성을 바로잡은 출처 기록도 보존한다.

|조건|최대 요청 간격|접수/거절·종료 결과|
|---|---|---|
|CSV 없는0.5초 작은 입력 / Latin1 / BMP / 비BMP|509.8686 / 606.6997 / 593.7607 / 592.2511ms|작은 입력8/0·정상close; Latin1 6/2·BMP3/5·비BMP0/8, 세 큰 입력 false close|
|CSV 동반0.5초 작은 입력, 늦은/이른 이미지 위상|507.0170 / 518.1606ms|각8/0·fact/CSV 정상 종료·CSV8행|
|CSV 동반0.5초 Latin1, 늦은/이른 이미지 위상|595.7198 / 541.6507ms|각5/3·write_failure_count1·fact_close false·csv_stop false·CSV8행|
|CSV 동반3초 작은 입력 / Latin1|3023.4892 / 3016.7549ms|각fact8/0·정상close·CSV8행; 작은 입력csv_stop true, Latin1 csv_stop false|

모든14조건의 tick 재설정0·작업 종료 후 잔여thread0·세 예약0을 확인했다. 예정 대비 지각 최대125ms도 보존한다.
ASCII32/50MiB의 기존16MiB fact 한도 거절과50MiB 이미지 거절은 정상 저장 성공으로 바꾸지 않는다.
이번 Latin1 6/2와 앞선7/1은 서로 다른 관찰이다. 이번0.607초 간격은 앞선0.550초보다 크며 골라 제외하지 않는다.
CSV8행과 온도 fact의 완료 집합·출력별 마감은 별개다. 특히0.5초 Latin1의 쓰기 실패와3초 Latin1의 CSV 종료 실패는 원인을 더 확인해야 한다.
관찰 실행기의 exit0은 기록 수집 완료를 뜻하며 제품 성능·저장·종료 PASS가 아니다.

### 준비 대기 객체의 부분 관찰

원래10회 계획 중 작은 입력1/16/256대기의 추적ON/OFF **6회·3쌍**만 완료했다.
선택한 준비 객체·Future/Condition·등록부·큐의 중복 제거 graph는 각각14,706 / 51,544 / 617,817바이트였다.
caller 원본·설정/관찰 overhead를 포함하는 tracemalloc/native peak와 이 graph는 서로 다른 범위이며 전체 메모리 상한이 아니다.
큰 공유 문자열7건의 첫 추적 실행은 거절·쓰기 실패 로그 뒤 엄격한 마감 대조 assertion에서 exit1이었다.
그 도우미는 실패 직전 전체 최종 counter를 쓰지 않았으므로 정확한 실패 건수를 추정하지 않는다.
실패 로그는 보존했고 나머지3회는 미실행이다. 큰 입력 비교·이미지 Task/frame/전체 decode 비용을 완료로 기록하지 않는다.

- [726개 회귀·형식 모델·14회 관찰·부분 메모리 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-fact-preflight-snapshot-r1/regression-wide-r1/verification.json)
- 검증 JSON SHA256: `42dc5c22db24b7561093eda61ccf1caed3256595d753ad88fdea241f3a05d1cd`.
- 제품 queue SHA256: `3b8940a81854eaf15a5c8c80b6990d025601de21f3cf178724edac7749c058b3`.
- [대시보드 실행·연동 방법](../../scripts/taskmaster-dashboard/README.md): Task Master와 이 수행 기록·최신 검증 로그를5초마다 읽는다. 조회 자체가 작업 상태나 제품 판정을 변경하지 않는다.

## 7.4 진행 — 대기열·이미지 전체 decode 메모리 관찰, CSV 크기 계약 불일치 확인 (2026-11-04)

제품 소스는 `b69cd7f0`에서 변경하지 않았다. 앞선726개 회귀·231벡터·조건부 모델의 소스 hash가 동일해 재사용하고,
메모리 관찰만 새로 **18회·추적ON/OFF 9쌍** 수행했다. 앞선6회와 중복 합산하지 않는다.

|선택한 객체/시점|중복 제거 graph 바이트|tracemalloc peak 바이트|관찰 결과|
|---|---:|---:|---|
|작은 준비 대기1건|14,706|175,758|ON/OFF 각1건 저장·정상close|
|작은 준비 대기16건|51,544|175,770|ON/OFF 각16건 저장·정상close|
|작은 준비 대기256건|617,817|696,097|ON/OFF 각256건 저장·정상close|
|2Mi Latin1 문자 원본1개를7건이 공유|2,127,464|2,159,769|ON5접수/2거절·false close, OFF7접수/정상close|
|서로 다른2Mi Latin1 문자 원본7개|14,710,718|18,932,924|ON/OFF 각7건 저장·정상close|
|작은 이미지 snapshot 인코딩 직후|8,891|2,382,109|실제async 준비·JPEG/fact1건 저장·정상종료|
|32MiB ASCII snapshot 인코딩 직후|67,117,755|103,585,317|원본/완성bytes·Task/Future/frame 포함, ON/OFF 각각저장·정상종료|
|작은 이미지 snapshot 전체JSON 해석 직후|7,027|2,382,109|ON/OFF 각각저장·정상종료|
|32MiB ASCII snapshot 전체JSON 해석 직후|100,670,364|136,142,726|원본/직렬화bytes/해석문자열 포함, ON/OFF 각각저장·정상종료|

graph는 명시한 container와 shallow 객체를 ID로 중복 제거한 값이고, caller의 원본·setup/관찰 overhead를 포함한
tracemalloc/native 표본과 범위가 다르다. 원본의 반복 참조를 실제 사본7개로 잘못 세지 않는다.
32MiB 인코딩의 문자열 조각은8,239개·최대4,096바이트·조각별 gross 객체 크기 합33,826,595바이트였다.
이 합은 조각별 크기의 누계이며 동시 점유 peak가 아니다. `bytes.join` 내부 목록은 직접 순회하지 않았고 Python 할당 peak에 포함된다.
이 CPython 실행의 인코딩 동결 시점에 선택된 Task는384바이트, Future288바이트, frame840바이트였다.
해석 시점에는 준비 Task가 이미 회수되어 선택된 Task192바이트·frame384바이트였으며, 일반 객체 크기 상한으로 확대하지 않는다.

별도 Windows 대상PID의5ms 명목 표본·추적ON/OFF·원래 입력 규모/graph·접수/거절/실제CSV행/실패ID·예약 반환·작업 종료를 독립 대조했다.
이미지8회는원래JPEG bytes/hash와취득ID·저장1건·실패0·잔여thread/예약0을 확인했다. 동결은 소유 작업의 두 경계를 관찰하기 위한 것으로 시간 시험이 아니다.
실행기 입력·임시 관찰 객체·Python/native allocator·누락 가능한 표본 사이 순간 peak가 있으므로 전체 앱/RSS/벽시계 보장은 아니다.
큰 공유 입력 ON/OFF의 저장 결과가 다르다는 사실도 보존한다. 추적기가 실행 비용·순서를 바꾸므로 성공 실적으로 합산하거나 동일 저장 결과로 해석하지 않는다.

### 앞선 관찰 실패의 분류

`measure-pending-r1.py`는 접수된 모든 항목이 반드시 저장된다고 가정했다. 그러나 기존
`test_decode_budget_failure_records_admitted_identity`와 `test_processing_and_disk_failures_are_counted_separately`는
합산 압력에서 명시적인 후속 decode 실패와 정상close 차단을 검사한다.
R2 관찰은 실제 저장ID와 실패ID가 겹치지 않고 합이 접수ID와 같으며, 거절ID까지 전체 입력과 대응하는지 대조한다.
실패/거절이 있으면 `product_storage_success=false`와 false close를 그대로 유지한다. 기존 strict 회귀·시간 제한·제품 정책은 변경하지 않았다.
R1의 실패 로그와 당시 최종counter 누락은 보존하며, 이번 관찰만으로 당시 실패 건수를 추정하지 않는다.

이미지 첫 R1 도우미는 writer가 허용하지 않는 취득ID를 사용해 저장에 실패했다. R2는 관리형 `spotimg_TIMESTAMP_UUID` ID로 고쳤다.
같은 크기·동결 지점·저장/종료 assertion을 유지했으며 이 fixture 수정을 제품 수정으로 부르지 않는다. 원래 실패도 보존한다.

### 별개인 CSV 설명 파일의 생성·마감 크기 계약

3초 Latin1 관찰은 온도fact8건 저장·정상close였지만 CSV 마감은 실패했다.
실제 metadata는 **4,217,878바이트**다. 초기 `_write_v2_sidecar`는64MiB 공유 작업 공간 안에서 이 파일을 생성했지만,
`_stage_csv_sidecar_update`·`_record_csv_metadata_commit`·기존 파일 등록과 독립 검증기는
`TRACE_SEGMENT_BYTE_LIMIT`를 사용한다. 이 상수는 **1,048,576바이트(1MiB)**다.
처음 만든 파일과 종료 갱신/검증에 허용하는 크기가 불일치하며, 실제 `metadata_update_exceeds_readback_limit`와 연결됐다.
이는0.5초 관찰의 fact 쓰기 실패1건의 원인을 대신 설명하지 않는다. 그 실패ID/구체 원인은 별도로 확인해야 한다.
설명 파일을 잘라내거나 새 임의 한도로 우회하지 않고 생성·갱신·검증 계약과 예약을 맞추는 재현/수정이 다음 단계다.

- [18회 관찰·대응ID·동일 소스/이전 회귀 재사용·CSV 크기 원인 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-fact-preflight-snapshot-r1/regression-wide-r1/verification-memory-r2.json)
- SHA256: `433075ec5f7d7df9b9029848dc2eae89c85d924cfed5472f875ff8e3b6d87cf0`.
- 위험 평가: 제품 큐/저장/종료/Count/sentinel/TTL/커서의 구현은 바꾸지 않았다. 새 형식 모델을 실행하지 않고 동일 소스의 기존 모델 근거를 재사용했다. 새 도우미는 기록된 원본·대상PID·실제파일/ID/마감 상태를 다시 읽어 검산했다. 전체health·설치본·현장 시험으로 확대하지 않는다.

## 7.4 진행 — 큰 설명 파일 크기 계약 수정·728개 회귀 확인, 등록 전 읽기와 압력 처리 미완료 (2026-11-04)

실제2Mi Latin1 문자 설정으로 CSV1행을 수집했을 때 초기 설명 파일은 생성됐지만 정상 종료가 실패하는 RED를 확인했다.
등록된 설명 파일의 stage·증거 commit·기존 파일 등록과 독립 검증에서 기존64MiB CSV 기준을 사용하도록 보완했다.
공유64MiB 예약·별도1MiB trace segment·파일ID/길이/hash·불확실 닫기 처리는 유지했다. 미등록/offline 읽기의 기존 별도 한도는 바꾸지 않았다.
같은 전체 설정값을 보존한 수집/종료/독립 검증, 큰 기존 설명 파일의 등록 및 이전 읽기 예약·손상 자료 검사는 **4개·4.915초·exit0**이었다.
[집중 검사 명령·소스·로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-metadata-size-contract-r1/focused-r1/receipt.json)를 보존했다.
최종 제품 소스의 관련8개 모듈 **728개·681.661초·0 skip·exit0**을 확인했다. F01을 포함하며,
전체 로그와 전후11개 소스 hash를 대조했다. Ruff 변경3파일·프로젝트 Mypy14소스·검증기 직접 Mypy1소스도 exit0이다.
위에서 연결한726개/18회 관찰은 변경 전 소스의 범위 기록으로 보존한다. 새 결과로 예전 실패나 메모리 관찰을 덮지 않는다.

### 크기·예약·마감의 조건부 형식 검사

|대상|확인한 속성과 범위|결과|
|---|---|---|
|`MetadataSizeContract`|한 설명 파일의 생성→예약된 갱신→원래 예약으로 commit 읽기→마감→재등록→독립 검증. 1개의 유한 경쟁 예약자, 크기/합산 한도 경계·파일 identity/닫기 오류·최대 한 번의 후속 재시도.|TLC41/41조건·13/13도달 검사·3,941상태·exit0; 의도적인 오류16/16검출·exit0.|
|`MetadataEvidenceReadBudget` 및 기존 Lean 프로젝트|원래 예약이 유지되고 JSON preflight의 문자 수/너비·UTF-8 크기 가정이 맞을 때 읽기 작업 공간 산술. CPython 정수/Lean 자연수에는 고정 폭 overflow가 없다.|전체1,067선언·미완성 증명/추가 공리0·exit0. 실제 소스17벡터·실제preflight32사례 일치. namespace·고정 명제·변이가 같아 기존8/8오류 검출을 재사용.|

TLC는 명시한 작은 상태/유한 실행 순서를 전수 탐색한 것이며 실제 실행3,941회라는 뜻이 아니다.
Lean의 산술 증명도 입력 가정이 성립하는 해당 계산의 결과이며 전체 JSON parser·파일시스템·RSS·시간 보장이 아니다.
큰 실제 설정에서 읽기/갱신 합산57,072,021바이트가 기존67,108,864바이트에 들어가는 조건을 포함했다.
64MiB 경계의 외부 기존 파일 검증은 별도 진입점으로 검사했으며, 그 크기의 새 파일을 모든 작업 공간 조건에서 생성할 수 있다는 주장이 아니다.
Count/sentinel/TTL·이력/커서 코드는 바꾸지 않았다. 예약·닫기·영속 상태는 고위험이므로 위 모델과 실제 회귀를 함께 사용했다.

이전1MiB guard를 복원한 모델의 `NoSpuriousCap` 위반은 실제 RED와 같은 stage 거절이므로 **reproduced**로 분류했다.
요구 계약과 기준 소스 읽기는 제품 수정 전이지만, 문자 그대로의 모델/속성 작성은 제품 수정 알림 후였다.
그 속성을 원래 cap의 모델 RED 전에 동결했으며 실패를 통과시키려고 완화하지 않았다.
첫 후보 모델은40/41조건·12/12도달 검사 후 경쟁 예약 조건에서 실패했다. 실제 코드와 달리 읽기 예약을 쥔 즉시 재시도를 모델링한
**model-only** 오류였다. 실제 `ExitStack` 반환→원래 읽기 예약 해제→나중의 새 예약/읽기로 바로잡고,
최대 한 번의 후속 재시도·두 번째 거절의 pending을 명시했다. 공정 실행 가정을 강화하지 않았고 원래 실패 로그도 보존했다.
등록 전 호환성 검사·무제한 재시도 완료·임의 수의 경쟁자·전체 RSS는 이번 모델 밖이다.

### 변경 후 CSV 동반 시간 관찰6회

무거운 검사들이 실제 종료된 뒤 동일한8요청/F01·이미지1건·1초 CSV/증거 flush를 다시 관찰했다.
실제 온도/이미지 coroutine과 CSV worker를 사용하지만 CSV 생산자는 별도 합성 thread이며 PLC/history monitor 전체 시험은 아니다.

|조건|최대 요청 간격 / 예정 대비 최대 지각|온도fact 접수/거절·실제 저장|fact/CSV 마감|
|---|---|---|---|
|0.5초 작은 입력·늦은/이른 이미지 위상|510.5853 / 522.0445ms, 각15 / 16ms|각8/0·8저장|각true/true|
|0.5초 Latin1·늦은 이미지 위상|585.8219ms / 109ms|4/4·4저장·실패0|false/false|
|0.5초 Latin1·이른 이미지 위상|518.3314ms / 16ms|4/4·3저장·`decode_byte_limit` 실패1|false/false|
|3초 작은 입력 / Latin1|3015.9408 / 3021.0651ms, 각15 / 16ms|각8/0·8저장|각true/true|

6회 모두 CSV8행·poll1–8·설명 파일 실패/잔량0·이미지1저장·잔여thread/예약0·tick재설정0이었다.
Latin1 설정 전체2Mi문자는 설명 파일에서 그대로 확인했으며, 온도fact의 빈 `instrument_info`는 HTTP fixture에 그 진단이 없기 때문이다.
0.5초 이른 위상의 실패ID `35229c71-607a-44a6-818f-630108928911:1`은 실제 저장ID와 겹치지 않으며,
저장ID+실패ID=접수ID, 거절ID까지 전체8입력에 대응했다. 실패 기록 직전 관찰 점유12,591,872바이트는
이미 거절 검사를 지난 시점의 동시 상태로, 거절 순간의 원자적인 합산 점유로 해석하지 않는다.
3초 큰 입력의 CSV 마감 오류는 이번에 해소됐지만, 0.5초 fact 압력·후속 decode 실패는 남는다.
이전최대0.607초·앞선5/3결과도 보존한다. 실행기 exit0은 관찰 완료이며 SLO/전체 저장/현장 PASS가 아니다.

검산 도우미의 첫 두 실행은 Windows 줄바꿈 해석과 설정 필드를 fact 진단 필드로 혼동한 검사에서 중단됐다.
도우미를 실제 원본/필드 위치에 맞췄고 제품 시험·기대값·시간 제한은 바꾸지 않았다.

- [728개 회귀·크기/예약 모델·6회 관찰·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-metadata-size-contract-r1/regression-wide-r1/verification.json)
- SHA256: `48e9066d095f26193890ec72bdc85c040938d153207e72bce4f645022e06717f`.
- 재검사: JSON의 native/static 명령을 사용한다. 모델은 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataSizeContract.matrix`, `python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataSizeContract.mutations`, `<skill-dir>/scripts/lean-check.sh <repo>/lean`이다. 이번 실행의 원래 명령/전체 출력/exit/hash는 JSON에 연결돼 있다.

## 7.4 진행 — 불확실한 읽기의 CSV 전환 차단·283개 회귀 확인, 미예약 읽기 RED 보존 (2026-11-04)

크기 계약 수정 commit은 `c66417ca`다. 다음 호환성 검사에서 정상 기존 CSV의 metadata 읽기 실패를
`False`로 반환해 새 schema/rule CSV를 만드는 RED를 확인했다. 파일 잠금·일반 OSError·손상JSON·잘못된UTF-8의4조건과,
중간 schema 전환 대상의 metadata 잠금 조건을 실제 파일로 재현했다. 원본 파일은 삭제/변경하지 않고도 잘못된 새 경로가 생성된다.
두 시험의5개 실패 조건·exit1·원래 로그는 [RED 명령/소스/로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-compatibility-read-budget-r1/red-r3/receipt.json)에 있다.
읽기 실패를 상위 open의 중단으로 전달하도록 최소 수정했다. 두 회귀 시험의5조건은 GREEN이며 원본과파일 목록을 보존하고 오류 해소 뒤 원래 경로를 다시 사용했다.
최종 소스의 `test_csv_logger_service`·`test_csv_v2_4_operational_contract`·`test_temperature_diagnostics_reason`
**283개·417.032초·0 skip·exit0**을 확인했다. 13개 소스의 전후hash와 전체 로그를 대조했다.
확인된 구형 schema/rule 전환·이전 전환 파일 재사용·충돌 대상 보존·CSV 저장/마감 회귀를 포함한다.
Ruff 변경3파일·프로젝트 Mypy14소스도 exit0이다. 직전728개 검산은 `c66417ca`의 크기 계약 근거로 보존하며
이번283개와 합산해 서로 다른 독립 시험 수로 부르지 않는다. 전체health·설치본 검사는 아직 아니다.

|형식 검사 대상|속성·가정·범위|결과|
|---|---|---|
|`CSVCompatibilityDecision`|읽기 불확실성이 다른 경로 선택/append 허가의 근거가 되지 않음(`NoUnknownAuthorization`), 확인한 mismatch/known 결과에서만 전환(`RolloverProof`), 기존 최종 대상은 실제current 확인 뒤에만 open 허가(`OpenProof`). 단일writer·고정된 파일 상태와 일시적읽기fault·최대2회명시호출.|TLC23/23구성·9/9도달 검사·163상태·exit0. 의도적오류9/9검출·exit0.|

이는 지정한 유한 판정 상태/순서를 탐색한 결과이며 실제파일 전체/파서/동시파일변경/append transaction/메모리/닫기 소유권 증명이 아니다.
속성은 제품 수정 전 UTC00:35:26.398321에 동결했다. 기본경로와중간schema후보에서 원래unknown→False를 복원한 모델 RED는
같은 실제파일 실패에 대응하므로 **reproduced**다. 운영옵션OFF/ON을 모두 별도네이티브 시험했다고 확대하지 않는다.
읽기에 성공한 old/missing legacy rule은 mismatch로 구분해 정상전환을 유지했다. model-only 실패는 없었다.
두 번째호출은 오류가해소된 뒤 사용자가명시적으로 다시open한 유한조건이며 자동재시도/무한I/O종료/공정실행 보장이 아니다.
CSV 경로 선택과 보존은 고위험이어서 일반회귀에 더해 이 판정모델을 적용했다. 큐/drain/예약 산술·Count/sentinel/TTL·이력/커서는 바꾸지 않았다.

### 다음 경계 — 예약 없는 호환성 읽기의 실제 RED

같은 최종소스에서 CSV 공유credit **67,108,864바이트 전부**를 다른 작업의 점유로 둔 격리재현을 수행했다.
기존CSV 첫행과 **4,194,478바이트** metadata를 실제로 읽고호환성True를 반환했다.
추가예약이 불가능할 때 `CSVOutputBudgetExceeded`를 기대한 시험은 **1개실패·0오류·exit1**이었다.
원래입력2파일의hash·최종credit0·제품소스불변을 확인했다. 실제RSS초과나전체재시작을측정한 것이 아니라,
해당읽기가합산예약을거치지않는다는재현이다. 새실패를기존283개통과에숨기거나이읽기경계를완료로표시하지않는다.
기존CSV전체를매번preflight하는퇴행을피하면서header/첫logical행과설명파일의작업공간·오류/close소유권을보완하는것이다음작업이다.

- [283개 회귀·판정 모델·다음 읽기 예약 RED 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-compatibility-read-budget-r1/regression-wide-r1/verification.json)
- SHA256: `bc5d614716b508774e725892394fb3d62a3d85c8e2d8ff956ed0867252293b50`.
- 재검사: JSON의native/static 명령과 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/CSVCompatibilityDecision.matrix`, `python3 <skill-dir>/scripts/mutate.py <repo>/tla/CSVCompatibilityDecision.mutations`를 사용한다. 실제명령/로그/exit/hash는JSON의root 재실행기록에있다.

## 7.4 진행 — 설명 파일 읽기 예약·소유권 수정과289개 회귀 확인, CSV prefix 미완료 (2026-11-04)

기준 `0f607fd2`의 미예약 읽기를 실제 회귀에 고정했다. 전체 공유 예산 점유에도 읽는 문제,
`read(-1)`·예약0으로 읽는 문제, 닫기 전/후 오류를 정상 종료로 보고하는 문제,
JSON 오류 문서가 예약 밖에 남는 경계, stat/open 사이 파일 교체를 채택하는 경계의 **5개 시험·6개 실패 조건**을 보존했다.
실제 크기 `9*(bytes+1)+buffer` 예약, 열린 파일의 기대 stamp·길이 검사, bool 판정만 외부 반환,
원래 오류 문맥/문자열 정리 후 예약 반환, 기존 미확정 handle/reservation map 재사용으로 보완했다.
최종 관련3개 CSV 모듈 **289개·414.243초·0 skip·exit0**을 확인했다. 전후13개 소스와 전체 로그의 hash가 일치했다.
Ruff 변경2파일도 exit0이며, 같은 제품 소스의 Mypy14소스 통과를 재사용했다. 실제 설정의14소스에는 이번에 바꾼 시험 파일이 포함되지 않는다.
초기 reader 정리의 Mypy 타입 오류와 수정 전후 로그도 보존한다. CSV 목록/판독기/닫힌 handle 참조는 설명 파일을 읽기 전에 정리했다.

### 실제 압력·등록 경계 검사의 구분

첫 확대 검사는 **288개 중7조건 실패·exit1**이었다. 기존4개 등록 시험의 `rb`/`lstat` 오류 주입이 새 호환성 읽기를 먼저 건드렸다.
실제 `_register_existing_csv_sidecar`/`_verify_existing_csv_sidecar_registration` 호출 범위에 주입하도록 한정했다.
원래 모든 assert/fail/wait/sleep의 AST가 동일함을 대조했고, 원본·counter·owner·미해결 마감·대기 시간 조건은 바꾸지 않았다.
이4개 시험은 집중 재검사18.534초·exit0이었으며 최종289개에도 포함된다. 첫 실패 로그는 그대로 보존한다.

새 사전 읽기의 실제 worker 압력 시험도 추가했다. 고정 peer 점유 때문에 설명 파일을 읽지 못하는 동안 동일 접수 행이 대기하고,
점유가 해제되면 새 유입 없이 같은 producer/sample ID로 원래 CSV에 저장된다. 처리 실패0·원래 설명 파일 보존·정상 종료를 확인했다.
첫 초안은 최초 점유 snapshot을 차감한 peer 크기를 사용했다. 이후 decode 예약이 반환되며 읽기가 허용됐고 CSV 출력 예산 실패가 발생했다.
이 결과를 보존하고, 사전 읽기만 계속 차단하는 `peer=capacity-workspace+1` 조건으로 재검사했다. 제품 코드는 이 두 실행 사이에 바꾸지 않았다.
모든 예산 경쟁에서 접수 자료가 자동 복구된다는 뜻은 아니며, 기존 출력 예산 실패의 명시적 실패 계수도 유지한다.

빈 파일·array/null 객체·schema 배열·누락/구형 schema의 **추가6개 실제 사례**도 검사했다.
내용은 `extent+1`까지 기존 `9*(extent+1)+buffer` 예약 안에서 읽었고, 잘못된 구조는 원래 오류 문서 없이 거절했다.
정상적으로 읽은 누락/구형 schema의 mismatch는 계속 False로 구분하며, 각 입력 바이트·최종 credit0을 확인했다.

### 설명 파일 읽기 소유권의 한정 모델

|대상|검사한 속성과 범위|결과|
|---|---|---|
|`MetadataCompatibilityRead`|한두 호출·update/runtime lock·선택적 유한 peer. stat→예약→열린 stamp/extent 확인→read/close/parse→원래 오류/문서와 payload 정리→환불 또는 미확정 map 보존. 같은 경로의 미확정 재읽기/clean 마감 차단.|TLC22/22구성·10/10도달 검사·1,624상태·exit0. 오류13/13검출·exit0. 빈 metadata 조건 포함.|

이는 명시한 작은 상태와 호출 순서를 전수 탐색한 결과이며 실제 실행1,624회나 프로그램 전체의 증명이 아니다.
JSON 파서 산술/RSS·모든 외부 traceback 별칭·임의 OOM·OS I/O 종료·전체 파일시스템은 범위 밖이다.
정상 잠금 해제와 callback/map 할당 성공, helper 소유 별칭이 모델에 나열한 root로 설명된다는 가정을 둔다.
원래 속성은 제품 수정 전 UTC00:58:10.761201에 동결했다. 후속 `ReadExtent`와 빈 파일 조건은 검사를 강화한 추가 항목이다.
미예약 읽기의6상태 반례는 실제 RED와 대응하므로 **reproduced**다. 외부 baseline projection의 추가 lock/stat 단계가 구 코드에 있었다고 주장하지 않는다.
첫 baseline의 잘못된 `Terminal(0)` 인덱스 실행은 **NOT VERIFIED**로 보존했다.
첫 후보는 `escaped=FALSE`를 가정해 NoEscape가 약했다. 그 통과 기록은 최종 근거에서 제외하고,
실제 `frame 정리→except/doc 삭제→finally payload 정리→환불→새 raise` 순서와 남은 root에서 escape를 계산하도록 바로잡았다.
원래 속성은 완화하지 않았고, except 종료 또는 payload 정리를 생략한 두 변이가 NoEscape를 실제로 깨는 것도 확인했다.
예약·닫기·영속 판정의 고위험 경계라 회귀와 모델을 함께 사용했다. Count/sentinel/TTL·이력/커서·온도fact 큐는 바꾸지 않았다.

CSV header/첫 행의 예약은 별도 미완료다. 같은 후보에서 실제 접수·저장·정상 종료한 2개 CSV를 대조했다.
1,050,722바이트 CSV의 첫 행은 기본 field limit131,072 때문에 다시 확인하지 못했고,
작은 CSV는 전체64MiB credit 점유 중에도 호환성True를 반환했다. 입력hash 불변·종료 후 credit0이었다.
이 두 결과는 다음 bounded prefix 작업의 원래 실패로 보존하며, 설명 파일 수정으로 숨기지 않는다.
- [집중 검사 원본](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-metadata-compatibility-budget-r1/green-r3/receipt.json)
- [남은 CSV prefix 재현](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-metadata-compatibility-budget-r1/csv-prefix-open-r1/result.json)
- [289개 회귀·최종 소유권 모델·원래 실패·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-metadata-compatibility-budget-r1/regression-wide-r2/verification.json)
- SHA256: `eef5dc462cf3a5e13263fca7a4863cf6f91bf4dbae1e84191e0194ec158b8509`.
- 재검사: JSON의 native/static 명령과 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/MetadataCompatibilityRead.matrix`, `python3 <skill-dir>/scripts/mutate.py <repo>/tla/MetadataCompatibilityRead.mutations`를 사용한다. 최종 root 명령·전체 로그·exit/hash는 JSON에 연결했다.

## 7.4 진행 — CSV 선두 판독 예약·496개 회귀 확인, fact decode 압력 미완료 (2026-11-04)

기준 `2b00d79e`에서 CSV 호환성·기존 schema·rollover의 세 사전 읽기를 기존64MiB 예약에 연결했다.
필요한 첫1~2개 논리 행만 고정 창으로 조사하고, 실제 판독기는 그 byte extent로 제한한다.
전체 이력 파일을 매번 읽지 않으며 새 임의 상한이나 필드 자르기를 추가하지 않았다.
빈 행·CR/LF/CRLF·따옴표 안 줄바꿈·doubled quote·BOM·EOF·Unicode를 표준 CSV 파서와 **195,324조건** 대조해 차이0이었다.
기존 전체 파일 profile도 **97,659조건**에서 이전 구현과 같았다. 작업공간/guard의10개 함수·클래스 AST는 그대로여서
기존 조건부 산술 근거를 재사용한다. 이 대조는 가능한 CSV 문법 전체나 실제 RSS의 증명이 아니다.

집중10개 시험과 관련6모듈 **496개·539.563초·0 skip·exit0**을 확인했다.
실제 접수·저장·정상 종료한 원래1MiB CSV를 그대로 다시 열었고, full64MiB 점유 때는 내용 읽기 전 거절했다.
격리 사본에 같은 파일로 새 producer/sample 행을 추가해2행·정상 종료·기존 byte prefix 보존도 대조했다.
새 집중 시험에는각1,048,576문자인 ASCII·Latin1·이모지 필드(UTF-8 내용은각1/2/4MiB)가 포함된다.
뒤쪽5MiB의 잘못된 UTF-8/큰 행이 선두 검사에 영향을 주지 않는 것도 확인했다.

### 예약과 오류 정리

고정 preflight4,099·선택 Unicode preflight64KiB·기존 파서 workspace 예약을 ExitStack이 소유한다.
원래 오류 문맥과 header/row/C-reader/line 참조를 정리하고, text/transport/view/raw의 닫기를 확인한 뒤에만 반환한다.
닫기 전 오류나 silent closed=False이면 전체 남은 chain과 예약을 map으로 옮기고 재읽기·clean stop·재시작을 차단한다.
닫은 뒤 오류도 미확정 marker로 남기되, 자원 정리가 확인되면 예약을 반환한다. 임의 producer 세대/receipt를 만들지 않았다.
source stamp·열린 identity·판독 후 stamp·닫은 뒤 경로를 확인하며, 읽기 불확실성을 schema mismatch나 rollover 근거로 쓰지 않는다.
새 runtime 두 항목은 미확정/열린 source 수를 드러낸다. API·화면의 최종 상태 통합은 U06에서 계속 확인해야 한다.
추가3개 실제 오류 조건(silent raw/text close, 파서 예약 거절+raw close-before)에서도 원문 불변과 소유권을 확인했다.
오류 주입용 handle을 시험에서 수동 정리한 뒤 credit0을 확인한 것이며, 앱의 자동 복구 성공을 뜻하지 않는다.

첫 확대496개 중1개는 기존 설명 파일 환불 관찰기가 새 CSV 예약2건까지 세어 `[True, True, True]`를 반환한 실패였다.
실제 설명 파일 helper 범위만 관찰하도록 수정했다. 기존209개 함수 및 이1개 시험의 모든 assert/fail/wait/sleep AST는 보존했다.
제품 수정 없이 집중 재검사1개를 통과했고, 최종496개에서도 통과했다. 원래 실패·Mypy 초안 오류·외부 감사 실행기의 encoding 오류는 보존한다.
Ruff 변경3파일 exit0, Mypy 설정14소스 exit0이며 Mypy 이후 제품 소스가 바뀌지 않은 것을 검산했다.

### CSV 선두 판독 소유권의 한정 모델

|대상|검사한 속성과 범위|결과|
|---|---|---|
|`CsvPrefixRead`|한두 호출·update/runtime/전역 field lock·유한 peer. 세 예약의 겹침, 원래 오류/내용 정리, borrowed raw의 마지막 close, 닫기 전/후·부분 구성·복합 오류, map 이전과 미확정 재읽기/clean 마감 차단.|TLC31/31구성·9/9도달·4,201상태·exit0. 의도적 오류17/17검출·exit0. Root가 최종 파일로 독립 실행.|

이는 작은 상태에서 나열한 순서를 전수 탐색한 결과이며, 실제 실행4,201회나 전체 프로그램의 증명이 아니다.
정상 잠금 해제·map/ExitStack 동작·OS 호출 완료와 모델에 적은 별칭을 가정한다.
CSV 문법/extent·산술·모든 외부 traceback 별칭·임의 OOM·실제 allocator/RSS·OS I/O 시간은 범위 밖이다.
속성은 제품 구현 이후 UTC01:58:01.798156에 동결했고 그 사실을 명시했다. 이후 literal 속성 SHA는 `a6d5f0319b74d484d74c69bd9f9127866f11776737502cf1f15ca4f6944610c6`로 동일하다.
초기 CRLF spec 조회 실패와 PeerReserve/Reserve IF 대입 오류는 **NOT VERIFIED**인 도구/모델 오류로 보존했다.
동작과 대응하지 않는 모델 action만 고쳤고 속성을 약화하지 않았다. 유효 baseline은 미예약 raw open의5상태 반례였다.
실제 읽기의 재현은 앞선 native full-budget CSV 결과가 뒷받침한다. baseline projection의 lock/stat 단계가 구 코드에도 있었다고 주장하지 않는다.

- [496개 회귀·최종 소유권 모델·원래 실패·원본과 보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-csv-prefix-budget-r1/regression-wide-r2/verification.json)
- SHA256: `28024ac998f0ff650cbc50e9a773e25b1946e34e2e7e95908dc248b308278aa7`.
- 재검사: JSON의 native/static 명령과 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/CsvPrefixRead.matrix`, `python3 <skill-dir>/scripts/mutate.py <repo>/tla/CsvPrefixRead.mutations`를 사용한다. 실제 root 명령·전체 로그·exit/hash는 JSON에 연결했다.

## 7.4 진행 — 접수한 온도 fact의 decode 공간 소유권

기준 `b08c2c05`에서 실제16MiB 예산과 잠시 보류한 초기화로 `[6,4,2]`·`[4,3,2]`MiB 입력을 각각 접수했다.
두 경우 모두3건을 ACCEPTED한 뒤 `synthetic-A:1`이 `decode_byte_limit`로 실패하고2·3만 저장되는 RED였다.
두 번째의4MiB 입력은 단독으로는 들어가므로 후속 접수가 먼저 약속한 decode 공간을 차지하는 실제 결함이다.
원래 RED와 당시 source hash를 보존했다. Git blob의 LF를 CRLF로 바꾸면 native 원본의 `3b8940a8…`와 byte 단위로 일치한다.

이제 접수 전에 payload와 **그 serial owner가 필요로 하는 최대 decode 공간**을 함께 확보한다.
한 owner 안에서는 순서대로 처리하므로 최대값을 공유하고, 동시에 실행 가능한 다른 owner의 최대값은 합산한다.
새 한도·입력 자르기·주기 변경은 없다. 인코딩은 잠금 밖에서 수행하고 publication 시 살아 있는 합산 점유를 다시 검사한다.
실제 자료를 버린 뒤 반환할 때까지 고유한 payload-free object token이 예약을 식별한다. `id(event)`의 주소 재사용에 의존하지 않는다.
등록된 decoder는 다시 공간 확보 경쟁을 하지 않는다. 성공 후에는 실제 남은 문자열과 뒤따르는 최대 요구를 보존한다.
같은 worker의 동기 callback만 자기 미사용 공간을 잠시 이용하며, 중첩 사용·다른 thread·decode 중 사용을 구분한다.
사용이 event보다 오래 남은 외부 오용은 바닥 예약과 실패로 드러내며 clean 종료로 바꾸지 않는다.

오류 추적을 `None`으로 만드는 것만으로는 부족했다. Python contextlib가 원래 traceback을 다시 붙여 완료된 helper frame의 내용을 유지하는 RED도 확인했다.
완료된 frame을 `traceback.clear_frames`로 먼저 정리한다. 실행 중인 호출자의 buffer는 해당 호출자의 명시적 정리가 필요하며, 임의 외부 별칭·error 인수 사본까지 해제한다고 주장하지 않는다.

### 실제 회귀와 판정 보존

핵심3개·동시 owner/정확한 full16MiB/중첩 사용/오류 frame/오용 바닥 예약 등 추가6개를 통과했다.
최종 관련7모듈 **719개·657.763초·0 skip·exit0**, Ruff 변경2파일·Mypy 설정14소스·diff 검사 exit0이다.
마지막 소스의14개 hash가 검사 전후 동일하다. source·fixture·명령·환경·전체 로그는 아래 검산 기록에 연결했다.

기존 두 오류 집계 시험은 들어갈 수 있는3/2/1MiB 입력과 명시적인 첫 decode 오류로 원래 ID·실패 수·저장 순서·종료 거부 검사를 유지했다.
두 시험의 모든 assert/fail과 기존 모든 wait/sleep/close 호출의 인수·개수는 AST로 같음을 확인했다. 예전 실제 압력 RED를 이 합성 오류 시험의 PASS로 재해석하지 않는다.
나머지 기존 변경은 새 예약을 포함한 ledger, 정확한 hash 여유 공간, 부분 arithmetic fixture, 들어갈 수 있는 인코더 입력에 대응한다.
한도에 촘촘히 채운206건은 decode 실패 없이 처리되지만 별도 `csv_output_byte_limit`3건과 비정상 마감이 남는 것을 그대로 검사한다.
기존 primary append 오류1건의 spool 행은 이제 같은 worker의 공간을 재사용해 실제 복구되며,155,000문자 원문·중복0·과거 I/O 실패를 대조했다.
테스트 판독기에도 실제 크기에 맞는 기존 CSV field guard를 사용했다.

첫 확대130개 실패12·오류9와 다음137개 실패1·오류1, 계측 fixture 오류, 처음의 완료-frame RED를 모두 보존했다.
719개 확대 전 잘못 지정한 두 모듈명이 있는 격리 실행은 중단·미검증 기록 후 실제 모듈명으로 다시 실행했다.
검산 도구의 AST 순회 순서 및 예상 validator `FAILURES` 제목 오인도 제품 결함·회귀 통과와 구분한다.
보호 AGENTS·감사 원본·Task Master JSON·stash6개·기록된 개발 자료24개의 hash는 그대로다.24개는 과거 사고 이전의 byte 기준을 증명하지 않는다.

### 한정 모델과 산술 증명

|대상|검사한 내용·가정|최종 결과|
|---|---|---|
|`FactDecodeCapacity`|owner1/2·event0~3·worker별 중첩2개와 남은 context. 접수한 peak 유지, owner 합산/격리, FIFO/한 번 완료, 내용/frame 정리 뒤 반환, 오류 ID·미해결 종료 표시. mutex·유한 callback 반환·공정한 실행을 가정한다.|root 독립 TLC11/11구성·14/14도달 확인·80,223상태·exit0. 의도적 오류16/16검출·exit0.|
|`FactDecodeCapacityBounds`|capacity/transfer/loan의 비음수 무제한 정수 산술. encoding≤pending, peak 교체 시 borrowed=0, retained≤peak 등 실제 호출 전제는 명시적 가정이다.|22개 명제 증명, 전체 Lean1,160선언 검사·exit0. 제한 입력55,909개 실패0. 실제 Python130벡터(25/80/25) 일치. 의도적 오류17/17검출·exit0.|

TLC는 나열한 작은 크기의 순서를 전수 탐색한 것이며80,223번의 실제 실행이 아니다.
Lean은 명시한 전제 아래 모든 Nat 입력에 대한 산술 증명이다. 두 방식 모두 JSON/CSV 문법·임의 callback/별칭·OS handle 정리·전체256항목/8owner 상태 공간·allocator/RSS·시간 성능을 증명하지 않는다.
byte 예산에 새 token/dict의 Python 객체 overhead가 포함된다고 주장하지 않는다. 기존 접수 건수 한도와 별도 객체 비용 계측을 구분한다.
TLA 속성15개는 UTC02:45:51, Lean 명제/정의는 UTC02:45:09에 제품 runtime 구현 전에 동결했고 동일 내용을 검산했다.
초기 parsing/미할당 변수/모델 terminal·scope 재사용 오류, mutation 사용 오류와 전체 matrix120초 timeout은 **NOT VERIFIED**로 보존한다.
실제 독립 context 수명과 대응하도록 모델 action을 고쳤고 속성을 약화하지 않았다. 최종은 같은 checks·상수·경계를 라벨별120초 이내로 실행해 전부 검산했다.
옛 코드의 두11상태 반례는 제한 projection이며, 실제 결함은 위 native RED가 재현한다.

### 수정 후 시간 관찰 — 합격 판정 아님

앞선6회와 byte가 같은 진단기로 독립 온도·이미지 coroutine, 별도 CSV source thread, 실제1초 data/trace flush를 다시6조건 관찰했다.
HTTP는 F01 고정 자료를 이용한 합성 응답이고 실제 장비·PLC/history monitor 전체나 현장 성능 시험은 아니다.
다른 native/formal 실행을 마친 뒤 순서대로 실행했다. 각 child exit0은 관찰기 실행 성공이며 아래 부적합을 PASS로 바꾸지 않는다.

|온도 주기·입력·이미지 위상|fact 접수/거절/실제 저장|CSV행|fact·CSV 정상 마감|최대 요청 간격|
|---|---|---|---|---|
|0.5초·작은 입력·늦은 위상|8/0/8|8|둘 다 true|513.8305ms|
|0.5초·작은 입력·이른 위상|8/0/8|8|둘 다 true|525.7025ms|
|0.5초·Latin1 2MiB·늦은 위상|4/4/4|8|둘 다 false|603.1163ms|
|0.5초·Latin1 2MiB·이른 위상|3/5/3|8|둘 다 false|625.4151ms|
|기본3초·작은 입력|8/0/8|8|둘 다 true|3013.8318ms|
|기본3초·Latin1 2MiB|8/0/8|8|둘 다 true|3025.4027ms|

모두 온도 요청8건·예정 tick 재설정0·접수 후 decode/쓰기 실패0·최종 예약0·남은 thread0이었다.
각 조건의 접수 ID 목록과 실제 fact 행의 순서를 대조하고 파일 hash를 남겼다. 거절 ID는 저장 성공으로 세지 않았으며, 전체 내용의 독립 대조는 U04에 남는다.
0.5초 큰 입력의 거절과 최대 예정시각 지연 약140ms는 여전히 남는다. 이전 최대0.607초도 보존하며, 이번 최대0.6254151초가 개선됐다고 주장하지 않는다.
마지막 outer exec handle은 continuation 뒤 사라졌지만6개 child exit0·최종 결과와 live process 부재를 확인했다. 재실행하지 않았다.

- [719개 회귀·최종 모델·시간 관찰·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-fact-decode-capacity-r1/regression-wide-r4/verification.json)
- SHA256: `a4dd40aac92e54b722839d391ec2f08ff847f98d25ca06bbd0fc62da56a24f5d`.
- 재검사: JSON의 실제 native/static 명령, `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/FactDecodeCapacity.matrix <label>`의 모든11라벨, `<skill-dir>/scripts/lean-check.sh <repo>/lean`, 각 모델의 `<skill-dir>/scripts/mutate.py` 명령을 사용한다. 실제 root 명령·exit·전체 로그·hash는 JSON/참조 receipt에 있다.

## 7.4 진행 — Unicode 사전 계측 루프의 CPU 비용

기준 `5e0a0299`의 별도 계측에서2,097,152문자 Latin1 JSON 사전 계산은298~302ms, decoded 문자열 폭 계산은약72ms였다.
이전 실제 coroutine 관찰의 준비289~650ms와 대응하며, 별도 cProfile은 `ord`2,097,152회와 Python 루프를 주요 비용으로 지목했다.
profile 자체의 오버헤드가 포함된 시간을 원래 성능 수치로 쓰지는 않는다.

인코딩이나 원본 복사 없이,65,536문자 이하 source 범위 안에서 서로 겹치지 않는 Unicode run의 offset 길이를 세도록 수정 중이다.
병합 capture regex 후보는 균일 문자열은 빨랐지만 `xé` 교대 입력에서 느려져 보존·비채택했다.
최종 후보는 다섯 별도 noncapturing run count로, 모든 Unicode1,114,112개 scalar의 크기·폭·surrogate·ASCII escape 증분이 원래 계산과 일치했다.
실제 제품 helper도 같은 전수 대조를 통과했다. 별도19개 focused 시험에는 기존260벡터·새237개 동결 벡터·source range/no-group-copy와 오류 순서 검사가 포함된다.
중간 후보833개 회귀는 통과했지만, 폭만으로 거절 가능한 큰 입력까지 전체 계산해210~247ms를 쓰는 퇴행을 별도로 확인했다.
ASCII 선행 하한 이후, 거절할 수 있는 폭2/4 조건만 bounded search해 전체 profile 전에 거절하도록 보완했고3조건 RED→GREEN과 같은 오류 우선순위를 확인했다.
이는 각 helper의 정확성과 선택한 비용 관찰이며, 최종 소스의 확대 회귀·추가 증명·최종 위상은 아직 검산 중이다.
기존719개는 앞선 decode 공간 수정의 결과이며 새 Unicode 수정 전체의 통과 근거로 확대하지 않는다.


## 7.4 완료 — Unicode 사전 계산 비용·잠금·수집 위상 최종 검산 (2026-11-04)

앞선 진행 기록의 미완료 조건을 최종 소스 SHA256 `0ecfbd2352d5111f76065b68356357696e425b1f8a7d929ed7bb1e10778f0974`로 대조했다.
모든 기존 시험 함수의 AST는 그대로이고 새 Unicode 경계 시험4개를 추가했다. 주기·한도·필드·출력 형식은 바꾸지 않았다.
최종 관련11모듈 **834개·634.268초·0 skip·exit0**, Ruff2파일·Mypy14소스·diff 검사 exit0이다.
14개 제품/시험 소스 hash는 회귀 전후와 최종 검산 때 같다. 기존833개 중간 후보 통과를 최종 결과로 쓰지 않는다.

### 실제 비용과 소유권 경계

2,097,152문자 Latin1 JSON 사전 계산은 별도3회에서81.3471~84.65ms, decoded 폭8.7652~9.7406ms, CSV61.1038~70.0785ms였다.
이전298~302ms·약72ms·249~251ms와 같은 규모의 개별 관찰이며 모든 입력/호스트의 시간 보장은 아니다.
원래 큰 폭 입력 거절2~18µs가 중간 후보210~247ms로 퇴행한 RED도 보존했다. 선택적 폭 하한 탐색 후 같은 거절은1.4~19.7µs였다.
bounded native 검색은65,536문자 범위·원문 offset만 사용하며 source/group 사본을 만들지 않는 실제 시험을 통과했다.
균일·교대 입력의 선택 Python traced peak2,517~6,094B와 token/등록부1·64·256건의 고유 선택 객체268·5,080·20,568B를 따로 기록했다.
입력 사전 할당·기타 객체·allocator·전체 RSS는 이 숫자 밖이며 새 RSS/이력 상한은 없다. 7.3의74회 owner/인덱스 관찰도 별도 근거로 보존한다.

### 최종 시간 관찰과 잠금

합성 F01 HTTP와 실제 온도/이미지 coroutine·독립 CSV source thread·실제 시계/1초 data/trace flush의6조건을 검산했다.
각 조건 모두 요청8·fact접수8·거절0·실제fact8·CSV8행·세 경로 정상 마감true·tick 재설정0·최종 예약0·남은 thread0이다.

|주기·입력·이미지 위상|최대 요청 간격|최대 예정시각 지각|
|---|---|---|
|0.5초·작은 입력·늦은 위상|507.9769ms|16ms|
|0.5초·작은 입력·이른 위상|513.1724ms|16ms|
|0.5초·Latin1 2MiB·늦은 위상|523.7059ms|16ms|
|0.5초·Latin1 2MiB·이른 위상|519.6647ms|16ms|
|기본3초·작은 입력|3012.8929ms|16ms|
|기본3초·Latin1 2MiB|3037.4974ms|31ms|

완료 검산에서 초기 방법에 적힌 설정·게시 보호 동시 부하를 추가 확인했다.
같은 설정값 게시와 실제 active-owner closeout guard를50ms마다 호출하며 잠금 안에 인위적 sleep은 넣지 않았다.
0.5초 이른/늦은 위상과3초 큰 입력에서 각각61·63·385회 실제 guard가 모두false로 거절됐다.
세 실행도 각각 요청/fact/CSV8건·정상 마감·예약/스레드0·tick 재설정0이며 최대 간격521.0298·523.1947·3017.3351ms였다.
관찰한 설정 잠금 최대 대기0.4854ms·보유0.5504ms, 전환 잠금 최대 대기0.014ms·보유6.4126ms였다.
CSV lifecycle/config 잠금은 자체 source thread에 있고 최대 보유30.3022ms였다. 이는 임의로 오래 잡힌 잠금의 시간 보장이 아니다.
실제 닫힌 세대의 게시 원자성·설정 전환·준비 중 drain/취소는 최종834개에 포함한 기존 경계 시험으로 구분해 확인했다.

CSV flush는 일부 중간 호출1~7회가false였고 그 기록을 보존한다. 데이터 쓰기 뒤 trace 증거 대기도false를 반환할 수 있으므로 이를 곧바로 쓰기 실패/성공으로 바꾸지 않았다.
각 실행의 마지막 flushtrue·쓰기/processing/trace 실패0·최종 증거/예약 잔량0과 실제8행을 확인했다. 출력별 상세 상태의 독립 대조는 U04/U06 범위다.
CSV는 기존 `now+1초` fixed-delay 방식이다. 절대1초 위상 고정을 새로 보장하지 않으며, 새 유입이 이미 대기한 deadline을 뒤로 미루지 않는 경계와 구분한다.
trace는 첫 segment 생성+1초 및 기존min due를 유지한다. 관찰기의 `OBSERVATION_ONLY_NOT_TIMING_PASS` 원문과 이전4/4·3/5거절·625.4151ms·false close/FAIL은 바꾸지 않았다.
최종9조건에서 관찰한 tick 누락/재설정0과 준비 비용 해소를 U05의 한정 완료 근거로 사용하며 새 운영 SLO·현장/장비 합격을 주장하지 않는다.

### 형식 증명과 실제 구현 대조

`UnicodeRunProfile`의7개 분리 Unicode분류·run/chunk 범위·UTF8/문자폭/ASCII escape·quota/오류 우선순위를 무제한 Nat 산술과 명시한 source partition 가정 아래 증명했다.
동결은 구현 전 UTC03:39:18이며 정의/명제 형식을 다시 약화하거나 동결하지 않았다. 선택적 조기 폭 거절은 추가 동등성 정리로 확인했다.
대상218선언·전체 Lean1,378선언 검사 exit0, 의도적 오류28/28검출과 주 담당자의 독립4/4표본 검사가 exit0이다.
실제 Python은 동결216벡터+21recipe와 기존260벡터를 대조했다. Unicode1,114,112개 codepoint 전수 helper 대조와 조기 거절 수정 뒤 helper AST/원본 byte 결합도 확인했다.
Nat-only `2^128+1` recipe는 실제 할당/실행한 입력으로 세지 않았다. CPython regex engine·GIL·identity·allocator/RSS·큐/I/O 전체·보편적 시간 성능의 증명은 아니다.
새 공유 상태/큐 프로토콜은 없어 기존 소유권 모델을 유지하고 추가 TLC 대신 이번 산술/분할 증명과 실제 경계 회귀를 적용했다.
pre-freeze 탐색·초기 proof-loop 오류·elan PATH누락 exit3은 NOT VERIFIED 기록으로 보존한다.

- [최종834개·전체 로그 hash·모델·9조건·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-unicode-preflight-cost-r1/regression-wide-r2/verification.json)
- SHA256: `6faaec9ce0a32ce3be5563f8e4dc3d45f929bbe677821b5d6f7072fdc080a847`.
- [7.1–7.4 완료 조건별 검산표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-unicode-preflight-cost-r1/u05-completion-audit-r1.json)
- 재검사는 JSON의 native/static 명령 및 cached `<run> lean-check <repo>/lean`, 공식 mutate helper의 동일28개 연속9batch를 사용한다. 실제 명령/로그/범위는 해당 기록에 연결했다.

## 8.1 착수 — 온도 생산 경계와 제외·거절 대조

U05의7.4 완료 후 모든7.x done을 재조회했고, Task Master next_task가8을 선택했다. 8.1과 부모8만in-progress다.
현재 코드에서 `_begin_spot_temperature_poll`의 생산 ID와 상세 접수 결과를 확인했다.
비활성 fact 호출은 결과 없이 반환하며, 거절 결과는 callback 로그로 남는다. CSV의 `AdmissionRejectionLedger`와 같은 생산 시작/끝·정책 제외의 영속 범위는 아직 온도 경로에 연결되지 않았다.
먼저 실제 poll의 첫·중간·마지막 제외/거절을 별도 입력 범위와 대조해 재현하고 기존 ledger/trace의 재사용 경계를 확정한다. 새 관측 ID를 만들어 실패를 숨기거나 저장된min/max로 기대 범위를 만들지 않는다.

실제3회poll 재현에서 첫 관측1은fact비활성, 둘째2는접수, 마지막3은닫힌queue 거절로 처리했다. 최신 화면 관측은3까지 갱신됐다.
저장된ID는2뿐이고 owner집계는접수1/거절1이며 생산수·정책제외 경계의 영속 근거는 없었다. 독립 입력범위1..3을 파일min/max2..2로 대신하면 이 부족을 놓친다.
예상 요구사항RED exit1·source불변·남은thread0을 확인했다. 아직 제품 수정이나 U04 GREEN은 아니다.
- [실제poll 경계 재현·명령·로그hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.1-temperature-producer-boundary-r1/baseline-check.json)
- [8.1 재사용 경로·완료 조건·위험 평가](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.1-temperature-producer-boundary-r1/plan.md)

## 8.1 진행 — 독립 생산 대조 구성요소와 토큰 복사 경계 (2026-11-04)

기존 `AdmissionRejectionLedger`를 감싼 `temperature_production.py`를 추가했다. 생산 번호를 먼저 고정하고 비동기 접수 결과를 역순으로 받아도 그 경계를 유지한다.
opaque ticket은 원문/ledger 전체를 보유하지 않으며 동일한 생산 건을 한 번만 확정한다. freeze는 새 생산만 막고 미해결 callback은 남긴다.
기존 거절/정책 제외 범위4,096개 한도·범위 압축·상세 누락 표시와 정확한 claimed 객체의 확인 방식을 재사용했다. 접수 성공을 파일/증거 성공으로 바꾸지 않는다.

처음14개·기존trace 포함39개가 통과했으나 source 대조에서 `copy.copy`와 `dataclasses.replace`가 별도 미해결 토큰을 만들어 생산1·집계2·pending-1이 되는 결함을 재현했다.
새 회귀2개는 복사/교체에서2실패·1오류였고 그 로그를 보존했다. 토큰을 일반 복사 시 같은 객체를 유지하는 slotted capability로 바꿨다.
이제 shallow/deepcopy가 같은 단발성 상태를 공유하고 dataclass 교체로 새 토큰을 만들 수 없다. 사적 필드 위조를 보장하는 보안 기능이라는 뜻은 아니다.
이 결함은 아직 실제 앱에 연결하지 않은 새 구성요소의 재현이며, 현재 운영 호출부가 토큰을 복사한다는 근거는 아니다.

최종 구성요소16개+기존trace25개 **41개·10.245초·0skip·exit0**, Ruff2파일·Mypy새소스1파일·diff 검사 exit0이다.
새source SHA256은 `8eb722b8b0975df6035e4ebd1feddfc14658400ec770cc916d4ffc765da4c514`이며10개 관련 소스/시험 hash가 최종 실행 전후와 검산 시 같다.
처음 API부재 import 오류·중간39개 통과·복제RED를 최종41개와 구분한다. 기존trace시험과 driver/queue/validator 코드는 변경하지 않았다.

|한정 모델|확인한 속성·범위|주 담당자 독립 결과|
|---|---|---|
|`TemperatureProductionLedger`|단일 생산자·두 callback 호출자·한 publisher,mutex 단위 API. 독립 생산 경계/생산=확정+미해결·중복/타인 토큰 거절·freeze·claimed 범위 소유·한도/누락·확인 집계·획득한 호출의 반환. Items0/1/3/4,range cap0/1/2/4096.|TLC8/8구성·19/19도달·423,619상태,exit0. 의도적 오류14/14검출,exit0.|

TLC는 명시한 작은 크기의 순서를 전수 탐색한 것이며423,619번의 실제 실행이 아니다. native는 실제4,097범위 입력도 대조했다.
속성은 제품 구현 전에 동결했고 `0f797e35b87e1020c07e771e0b6d8df6dfeb4b82cd2bf1fc24190de87f50e2f7` 그대로다.
확인 요청 전에 실제 대응 게시를 검증했다는 호출자 가정과 획득한 API가 실행된다는 약한 공정성만 사용한다. 유실된 ticket의 종결이나 파일 게시가 결국 성공한다고 가정하지 않는다.
실제 driver의 설정 세대 캡처·파일 내구성/trace담당의 진실성·모든 정수/RSS·할당 실패·사적 필드 위조는 이 모델의 검증 범위 밖이다.
모델14개 의도적 오류는model-only, 일반 토큰 복사는 실제 새 구성요소에서reproduced로 구분한다. 초기 모델 구문/index 오류도 NOT VERIFIED 기록으로 보존한다.

- [최종41개·명령/로그/소스·독립 모델·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.1-temperature-producer-boundary-r1/ledger-trace-regression-r3/verification.json)
- SHA256: `866e6474ac9a94b7f004f6647c899f2e4bc91aa2ebe5b85206b68b7e7f1f504b`.
- [실제 연결 전에 확인할 생산/요청번호·설정/trace 경계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.1-temperature-producer-boundary-r1/integration-boundaries-r1.md)
- 재검사는 JSON의 native/static 명령과 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/TemperatureProductionLedger.matrix`, `<skill-dir>/scripts/mutate.py <repo>/tla/TemperatureProductionLedger.mutations`를 사용한다. 각 공식 checker에는120초 제한을 적용했다.

**8.1은 계속in-progress다.** 새 구성요소는 실제poll/영속trace에 아직 연결하지 않았다. 원래3회poll RED는 여전히 미완료다.
다음은 실제 생산 경계·접수당시 설정/목적지 결합·callback·영속trace담당의 통합이다. 현재41개를 실제poll/전체U04·health·설치본 검증으로 확대하지 않는다.

## 8.1 진행 — 실제 생산 경계·접수·영속 추적 연결 (2026-11-04)

새 `temperature_production_trace.py`를 실제 시작·온도 HTTP 요청·응답 게시·접수 callback·종료 경로에 연결했다.
HTTP 전에 원래 `service_id:poll_seq`의 생산 경계를 고정한다. 응답 후 선택한 큐의 immutable owner/설정 세대/경로와
관측 번호·원문/설정 fingerprint를 작은 생산 기록으로 먼저 보존한 경우에만 같은 owner에 저장을 위임한다.
ContextVar와 단발성 plan으로 callback이 나중의 전역 owner를 차용하지 않게 했다. 비활성·초기화 실패·포화·종료 거절도
원래 생산 ID의 범위로 기록하며, 저장 거절 때문에 HTTP/cache 감시를 중단하지 않는다.

실행마다 고정된 trace anchor와 기존 `PersistenceTraceWriter` 하나를 사용한다. 기존2 segment/2MiB와 제외·거절 범위4,096개 한도,
flush/retry/probe 주기를 재사용하고 producer/state/gate 잠금 밖의 전용 스레드에서만 파일 I/O를 수행한다.
trace의 generation0은 고정 실행 anchor의 식별값이며, 각 event의 실제 fact 설정 세대와 구분한다.
시작/마지막 생산 경계와 집계 요약을 게시하고, 같은 writer가 해당 범위의 segment token을 실제 commit한 뒤에만 확인 처리한다.
증거 완료·자원 해제·데이터 무결성은 서로 다른 상태다. 접수 성공을 저장 성공이나 전체 PASS로 바꾸지 않았다.

새 연결 코드에서 세 경계를 native RED로 재현하고 수정했다.

- 요약 게시 뒤 worker의 마지막 종료를 막으면 `close(.02)`가 True였다. 이제 증거 완료와 실제 자원 해제를 모두 요구한다.
- 완료 Future의 callback closure가 종료한 recorder 전체를 계속 보유했다. 결과 확정 뒤 bounded callback 참조를 해제하고 weakref로 확인했다.
- 일반 trace 게시 뒤 worker가 오류로 끝나면 자원은 해제됐어도 종료 요약 없이 새 실행으로 대체할 수 있었다.
  별도 `terminal_evidence_committed`를 실제 요약 commit 때만 설정하고, 새 시작은 자원 해제와 그 영속 종료 근거를 모두 확인한다.

원래3회poll RED와 원문/hash는 보존했다. 새 별도 재현은 실제 시작·HTTP replay·fact writer·trace·정상 종료 경로에
독립 입력1..3을 주어 **생산3=제외1+접수1+거절1**, 실제 fact의 ID는2만 한 번임을 확인했다.
시작 경계0/마지막3·제외1/거절3 범위·요약과 실제 파일 hash를 보존했고 남은 thread는0이다.
이 실행은 거절 이력이 있어 앱 정상 종료 판정은False이며 `data_integrity_status=NOT_EVALUATED`다.
설명된 거절을 정상 저장으로 채우거나 파일 min/max2..2에서 생산 범위를 만들지 않았다.

최종 관련9모듈 **534개 고유 시험을3회로 분할(204+213+117), 모두0skip·exit0**으로 검사했다.
Ruff5파일·Mypy제품3파일 exit0, 실제 F01 hash·명령/환경/로그·최종 소스 전후 동일성을 주 담당자가 검산했다.
포화 재현 도우미의 인자 서명과 잘못 추정한 snapshot 키로 실패한 두 실행은 원래 로그를 보존하고, 실제 호출 서명/`pending_write_count`에 맞춰 도우미만 수정했다.
이는 제품 결함 수정이나 허용 시간 연장으로 처리하지 않았다. 서버·장비·수집/flush 주기는 변경하지 않았다.

- [534개·전체 명령/로그/소스·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.1-stream-integration-r1/final-core-queue-r2/verification-native-r1.json)
- SHA256: `c092da1ef7eba43477492c641d4bd332ea0d36bfc862ee24d5c936b0df00a0e5`.
- [보존한 실제3회poll의 입력/ID/파일/종료 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.1-stream-integration-r1/actual-three-poll-r2/result.json)

**8.1은 계속in-progress다.** 고위험 callback/범위 게시/종료/재시작 모델의 최종 전체 검사와 주 담당자 독립 재검산이 남는다.
속성 literal은 구현 전 동결한 `ff7774dd368f5586a994a3e0e958312529684b1542b9a924336448e8befc37dc`를 유지한다.
5개 접수의 비순서 callback 조건은120초에 끝나지 않아 NOT VERIFIED로 보존했고, 같은 조건/속성을 유지한 독립 재검사는
그 조건에만300초, 나머지 checker에는120초 예산으로 실행한다. 제품의 시간 기준·검증 속성·입력 크기를 완화하는 변경이 아니다.
이번 native534개를 형식 모델 전체 통과·U04 전체·health·설치본·현장 성능으로 확대하지 않는다.

## 8.1 완료 — 독립 모델·소스·실제 파일 최종 검산 (2026-11-04)

주 담당자가 최종 모델 전체와 의도적 오류 검사를 별도로 실행했다. 같은 속성/상태 공간에서5개 접수 조건만300초 계산 예산을 사용해,
이전120초 시간 초과로 끝나지 않았던 조건도2,093,336상태에서 끝까지 확인했다. 원래17/18·NOT VERIFIED 기록은 보존한다.

|대상|확인한 코드 속성과 한계|주 담당자 최종 결과|
|---|---|---|
|`TemperatureProductionStream`|단일 원래 생산자·비순서 callback·선택 owner의 불변 binding·생산 기록 없는 접수 차단·같은 writer의 claimed 범위 commit·원래 due 보존·cancel/close/재시작 소유권. Items0/1/3/5,trace slots1/2,range cap1/2/4096; HTTP/파일 I/O의 반환·기존 하위 trace/ledger 계약을 가정한 작은 모델이다.|TLC18/18구성·24/24도달,3,009,069상태,exit0. 의도적 오류17/17검출,exit0.|

상태 수는 실제 실행 횟수가 아니라 명시한 작은 모델의 순서를 탐색한 크기다. 의도적 오류는 모델 복사본에 심은 model-only 변형이며
검사기가 실패를 잡는지 확인한다. 무제한 크기의 증명·OS 메모리 순서·JSON/RSS 재증명·임의 영구 파일 손상·전체 앱 정확성은 보장하지 않는다.
코드에서 재현한 종료/미완료 Future 참조/종료 근거 없는 재시작 결함은 native reproduced로 구분한다.
별도3회poll·최종534개 로그/소스·동결 속성·모델/명령/한계·보호 자료를 독립 검산한 뒤8.1만done으로 갱신했다. 전체U04를 완료로 올리지 않았다.

- [8.1 최종 native/형식/소스 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.1-stream-integration-r1/final-core-queue-r2/verification-r2.json)
- SHA256: `64c8ffddeb527c7826f99ca738bcea651b9c5caf074d334a9ba6376b51ed7a55`.
- 재검사는 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/TemperatureProductionStream.matrix`와 `<skill-dir>/scripts/mutate.py <repo>/tla/TemperatureProductionStream.mutations`를 사용한다.
  실행별120초/accepted5만300초·8workers/10GiB의 정확한 외부 실행기는 JSON의명령과 `main-model-r1/execution-budget.md`에 있다.
  SUMMARY는각각`18 of 18 runs passed,24 of 24 reach checks passed,3009069 distinct states in total`, `17 of 17 mutations detected`이다.

## 8.2 착수 — 이미지 취득·정책 제외·거절의 실제 경계 (2026-11-04)

MCP가 다음8.2를 선택한 뒤 실제 이미지 취득·접수·복구/종료 코드를 읽고8.2만in-progress로 갱신했다.
새 capture ID는 실제 성공한 upstream 취득 후 생성되며 같은 bytes라도 다르고, cache 조회는 기존 ID를 재사용한다.
현재 off/mode/interval 제외와 거절 결과는 있지만, 저장된 행에서 그 결과의 전체 취득 ID를 독립 복원할 수는 없다.
다음은 같은 JPEG를 별도 취득하는 제어 재현으로 원래 ID·정책 제외·접수·재시도를 대조한다.
8.2 제품 수정이나 새 재현의 GREEN은 아직 없다. [착수 범위·첫 검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/plan.md)를 따른다.

## 8.2 제어 재현·구성요소 검증 — 실제 이미지 경로 연결은 미완료 (2026-11-04)

같은 유효 JPEG를 실제 `_refresh_spot_image_cache`→접수→image fact/JPEG writer 경로로7번 취득했다.
독립 입력은 **취득7=접수3+제외3+거절1**이며, 저장한3개 ID와 JPEG hash를 대조했다.
비활성1·간격정책4·이벤트정책5·종료중 거절7의 원래 취득 ID는 영속 trace에 없었고,
같은6번 ID의 저장 재시도2회는 새 취득으로 증가하지 않았다. 이 재현은 synthetic 입력이며 장비/서버에 접속하지 않았다.
원래1차 도우미는 shutdown baseline을 시작하지 않은 상태에서 `writes_drained`를 검사해 실패했다.
2차는 기존 `begin_spot_image_capture_shutdown()`만 호출해 그 도우미 전제조건을 바로잡았으며 제품/판정 조건을 바꾸지 않았다.
원래 로그와 실제 requirement RED(exit1), 입력7개·저장 CSV/JPEG·원문/hash·thread0을 모두 보존했다.

새 `ImageProductionRecorder` 구성요소는 모든 취득의 원래 UUID를 bounded trace에 기록하고,
선택한 실제 설정 세대와 fact/JPEG 목적지의 불변 binding이 같은 실행 trace에 확보된 뒤에만 접수를 허용한다.
UUID 기록을 확보하지 못하면 집계를 유지하고 상세 증거는 계속 `INCOMPLETE`다. 숫자 범위만으로 누락된 UUID를 복원했다고 처리하지 않는다.
원래 온도 publisher의 bounded append/claim/commit/close 동작은 재사용하며, 경로·kind·thread·pressure 이름의 구분만 추가했다.
전체 JPEG·URL·관측 snapshot의 새 사본이나 무제한 UUID map은 추가하지 않았다.

관련 **5모듈79개 고유 native 시험(38+41),0skip·exit0**을 확인했다. 경쟁하는 producer의 정상 잠금과 publisher 자신의 잠금을 혼동하지 않도록
I/O-gate 시험에 종료 barrier를 보완한 뒤 해당1개를 별도 재검해 exit0을 확인했다. Ruff3파일·Mypy제품2파일도 exit0이다.
이 결과는 구성요소와 기존 온도 실제 경로의 호환성 범위다. 새 이미지 구성요소를 실제 driver에 연결한 GREEN은 아직 없다.

- [7회 실제 취득의 보존된 requirement RED](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/baseline-r2/result.json)
- [native79개·실제 명령/로그/hash·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/component-green-r2/native-verification-r1.json)
- 위 native 검산 SHA256: `69d454050b34cf93a147ff3244d3d73784d0409c4e4f9cf761cd326bbdc9a557`.

동결 계약 SHA256은 `bdf946222a37715f03eb7ae5f2b774a9c5b49a01715880a85fd257fa8f13ae30`이다.
`ImageProductionEvidence` 모델의 구성요소 전체 검사·의도적 오류·주 담당자 독립 검산은 아직 미완료다.
초기 실행이 mixed5 조건 중 SUMMARY 없이 중단돼 `NOT VERIFIED`로 보존했고, 원인·실행기 제한을 확인하고 있다.
부분 통과를 전체 모델 PASS로 세지 않으며 bounds/속성을 낮추지 않는다.
**8.2는 계속 in-progress**다. 다음은 형식 검사 마감과 실제 이미지 취득/원래 native preparation/취소/cache/재시도/시작·종료의 연결,
같은7회 입력의 독립 CSV/JPEG/trace 대조다. 전체U04/health/설치본/운영 승격 완료로 확대하지 않는다.

## 8.2 실제 경로 연결·366개 회귀 — 형식 최종 검산은 진행 중 (2026-11-04)

구성요소를 실제 시작·이미지 HTTP 성공 취득·접수·native preparation·종료에 연결했다.
HTTP await 전에 원래 recorder를 고정하고, 실제 성공 횟수와 원래 UUID를 기록한다.
선택한 실제 stage의 generation/두 목적지와 원래 계획을 native binding에 보존하며, 취소된 waiter 대신 실제 native 작업이 최종 결과를 확정한다.
이미지 producer가 아직 종료하지 않았으면 raw 경계를 먼저 freeze하지 않고, 종료 요약 commit·자원 해제를 확인한 뒤에만 새 실행으로 교체한다.
정책 제외·거절·저장 재시도·cache 조회를 새 취득/저장 성공으로 섞지 않았다.

새 연결의 completed preparation Task가 상속한 ContextVar에 종료 recorder 전체를 계속 보유하는 문제를 weakref로 native RED 재현했다.
Task/callback 생성 중 image submission 문맥만 비우고 원래 명시적 binding을 유지하도록 고쳤으며, 같은 재현 GREEN과 최종 회귀를 확인했다.
이는 실제 코드의 수명 결함(`reproduced`)이며 TLA 모델의 GC/OS 메모리 순서 증명으로 대신하지 않는다.

최종 관련 **8모듈366개 고유 시험·0skip·exit0**, Ruff6파일·Mypy제품3파일 exit0을 확인했다.
실제 취소 후 native 완료, A→B 설정 변경의 원래 binding 보존, metadata 거절 시 live cache 유지,
cache/HTTP 실패의 취득 수 비증가, binding 뒤 native 거절, trace 시작 실패/재시작 차단을 포함한다.
cache 시험에서 존재하지 않는 HTTP 헤더를 가정한 도우미 오류는 실제 반환 metadata/cache identity 계약에 맞춰 고쳤고 원래 실패 로그를 보존했다.
제품 API를 시험 가정에 맞춰 바꾸지 않았다.

최종 소스의 별도7회 취득 재현도 exit0이다. **취득7=접수3+제외3+거절1**, 원래 UUID7개와 제외1/4/5·거절7이 trace에 남고,
실제 fact/JPEG에는2/3/6만 각1회다. retry6은 같은 ID2회이며 새 취득이 아니다. 실제 trace5파일과 CSV/JPEG/hash·thread0을 재검산했다.
이 실행의 admission evidence는 완료됐어도 알려진 거절이 있어 앱 완료는False, 전체 data integrity는 `NOT_EVALUATED`다.

- [366개·최종 소스/로그/실제 파일/보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/final-native-r1/verification-native-r1.json)
- SHA256: `98237dc629d7e70a1e89d7737cb5a872a833e91007c6028fddfa5f23f80c2269`.

**8.2는 계속in-progress다.** 주 담당자가 `ImageProductionEvidence` 최종17구성·17도달·18개 의도적 오류를 독립 검사 중이다.
원래120초와 이후600초 mixed5의 NOT VERIFIED를 보존했다. 최종 모델은 동일한 요청 후속 상태의 중복 생성만 제거했고,
작은 구성의 전후 상태 수/도달길이가 같음을 대조했다. 기존15속성/bounds를 줄이지 않았으며 terminal ID 게시 일치와 bind후 거절 경계를 추가했다.
600초는 해당5개 혼합 조건의 계산 예산이며 제품 timeout/요구사항 변경이 아니다.
형식 검사·최종 소스/커밋 대조·완료 조건 검산 전8.2를done으로 바꾸지 않는다. U04 8.3–8.6과U06/U08/U09는 남는다.

## 8.2 형식 검산 중간 결과 — 16/17구성·17/17도달·18/18변이 (2026-11-04)

주 담당자의 최종 동일 소스 전체 실행은15/17구성·17/17도달,exit1이었다.
`mixed5`는600초, `rejected-after-bind3`는120초에 끝나지 않아 둘 다 `NOT VERIFIED`로 보존했다. 반례가 발견된 결과가 아니다.
같은 모델/행동/15속성/bounds를 유지하고 **미완료 조건에만** 계산 예산을 늘려 재검한다.
`rejected-after-bind3`는600초 예산에서3,892,796상태로 완주해 exit0이다.
기존15조건과 합쳐 현재 **16/17구성·17/17도달**이며, 의도적 오류 전체18/18도 주 담당자 별도 실행에서 검출됐다(exit0).
상태 수는 실제 앱 실행 횟수가 아니라 명시한 작은 모델의 탐색 크기다. 변이는 모델 복사본의 `model-only` 오류다.

남은 것은 같은 `mixed5` 조건1개다. 3,600초 계산 예산으로 한 실행을 시작해 실제Java PID/원래cfg/3600초 watchdog을 확인했으며,
현재 동일 실행을 계속 관찰한다. 원래600초 결과와 전체 로그/exit1은 보존하고, 관찰 출력이 없다는 이유만으로 새 실행을 중복 시작하지 않는다.
제품 timeout·주기·허용 기준이나 검증 속성을 낮추지 않았다. 반복할 필요가 없는 기존15구성/17도달/18변이도 재실행하지 않는다.

- [native366개·형식16/17·원시 로그·남은 실행 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/final-native-r1/verification-r1.json)
- SHA256: `9d95f35f8a2fe0103154f2dfbeab62d46e0852b7955be92f3debafbd3db9d11d`.
- [정확한 계산 예산과 부분 결과 재사용 기준](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/execution-budget-r2.md)
- 재검은 기존 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/ImageProductionEvidence.matrix [label]`와
  `<skill-dir>/scripts/mutate.py <repo>/tla/ImageProductionEvidence.mutations`에 외부 per-Java watchdog을 적용한다.
  실제 실행기는 위예산기록과검산JSON에 연결돼 있으며 설치된 skill/helper는 변경하지 않았다.

전체17/17 SUMMARY가 있었다고 기록하지 않는다. 기존15조건·추가1조건·남은1조건의 실제 명령/종료/해시를 따로 확인한다.
**8.2는 계속in-progress이며 커밋·전체U04·health·설치본·목표 완료를 선언하지 않는다.**

## 8.2 마지막 형식 검사 R3 — 입력·속성 유지, 최종 전체 검사 진행 (2026-11-04)

기존 주 담당자 R2 실행은2026-11-04 17:54:39에 wrapper exit1로 종료됐다.
마지막 주기 출력은32,400,076 distinct states/대기1,160,209개였고, temporal 검사 도중 출력 뒤에 SUMMARY0/1이 남았다.
이는 완료한 상태 수나 PASS 수가 아니다. 보존 출력에는 반례가 없지만, 설치된 helper가 원래 Java 종료 코드와 전체 임시 로그를 남기지 않아
종료 원인은 **미확정**이다. 시간 초과·메모리 부족·실제 모델 위반 중 하나로 임의 확정하지 않는다.
R2 exit1과 원래120초/600초 NOT VERIFIED는 모두 보존했다.

공식 `-lncheck final` 옵션과 실제 pinned JAR의 파싱·최종 검사 호출을 확인했다.
이 옵션은 중간 상태 그래프의 반복 temporal 검사를 미루고 **완전한 그래프의 마지막 검사**를 수행한다.
모델·입력·공정성·9개 invariant/6개 action·liveness 속성과 BFS는 바꾸지 않았다.
[공식 옵션 설명](https://github.com/tlaplus/tlaplus/blob/master/general/docs/current-tools.md)의 `-lncheck`를 따른다.
완전 탐색과 마지막 temporal 검사 성공 전 timeout/오류/종료는 계속 `NOT VERIFIED`다.

R3 사전 대조는 같은 accepted1의2,592상태·4/4도달·exit0으로 기존과 일치했다.
별도 임시 복사본에서 Exit 단계를 막은 의도적 결함은 최종 temporal 검사에서 검출됐다(예상 checker exit13).
반례는 요약 commit 뒤 pc=exit/released=False에서 머무르는 `model-only` 사례이며 제품 코드 결함을 새로 발견했다는 뜻이 아니다.
원래 모델 파일3개와 제품/시험 소스는 바꾸지 않았다. 제품의 poll/flush/retry/timeout도 동일하다.

남은 정확한 mixed5(Items5/Slots2/Cap2/mixed/none/LostFalse)는 R3 한 실행으로 관찰한다.
같은 pin/8workers/10GiB heap, 외부 계산 예산7,200초이며 checkpoint recovery는 사용하지 않는다.
외부 실행기만 보완해 helper 정리 전에 전체 Java 출력·생성 cfg·argv·실제 종료 코드·경과 시간을 실행별로 보존한다.
원래 R2의 기본 중간 검사 일정을 계산 목적으로만 바꾸며, 설치된 skill/helper는 수정하지 않았다.

- [R2 종료·native366개·정확한 모듈/클래스 구분 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/final-native-r1/verification-terminal-r2.json)
  SHA256 `334030c930120af55502599ba4f90e3909c975a901d0b876ea9d2950dcede4bc`.
- [R3 실제 PID/설정·동일 그래프·결함 검출·남은 범위 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/final-native-r1/verification-r3.json)
  SHA256 `6f1837b5eed6dc9614006dfe8d0f0525db11b1fb8cd15d4166d7dbd9baa4cb36`.
- [실행 전 동결한 R3 계산 범위·예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/execution-budget-r3.md).

이전 검산 JSON의 native.modules에는 실제로9개 시험 클래스가 들어 있었다. 원래 바이트는 수정하지 않고 새 검산에
8개 모듈·9개 클래스·366개 고유 시험을 구분했다. 시험 수를 새로 늘리거나 기존 결과를 전체 health로 확대하지 않았다.
원래 전체 회귀 로그의366개 개별 결과·명령·hash와 현재 소스/보호 자료/stash6개도 재검산했다.
현재 형식 완료 범위는 여전히16/17구성·17/17도달·18/18변이다. **8.2는 in-progress,8.3은 pending**이며 최종 소스/커밋 대조도 남는다.

## 8.2 R3 상태 탐색 완료 — 마지막 종료 속성 검사 중 (2026-11-04)

R3 원시 로그에서18:44:30의 전체 상태 탐색 완료를 확인했다: **35,880,782 distinct states, 대기0**.
이후 완전한 상태 그래프의 두 temporal 분기를 검사하고 있으며, 실제 PID438/실행 handle28212와 증가하는 CPU 작업 시간을 확인했다.
로그의71,761,564는 두 분기의 그래프 수를 합친 값으로, 서로 다른 실제 앱 실행 수나 독립 상태 수로 집계하지 않는다.
최종 temporal 성공·Java exit0·helper PASS/SUMMARY는 아직 없으므로 mixed5는 계속 **NOT VERIFIED**, 전체 구성 통과 수는16/17이다.
준비한 마감 검산기는 이 실행의 성공 종료가 확인돼야 원시 로그·정확한17조건/17도달/18변이·native366개·실제 파일·소스/index를 대조한다.
검산기 구문 검사는 통과했으나 완료 검산은 아직 실행하지 않았다. 제품·모델·Task Master 상태를 변경하지 않았으며8.2는in-progress다.

## 8.2 최종 모델·실제 파일 검산 완료 — 커밋 결합 대기 (2026-11-04)

남은 mixed5가2026-11-04 18:53:58에 **35,880,782상태·최종 temporal 검사 성공·Java/helper exit0**으로 완료됐다.
전체 원시 로그에서 대기0·최종 temporal 검사9분26초·`No error has been found`를 읽었으며 실제 Java 경과는3,084초다.
기존 모델·matrix·mutations의 SHA256은 전후 동일하다. 중간 검사 시점만 바꿨고 입력·공정성·15속성·제품 주기/timeout은 동일하다.

| 실제 실행 | 완료한 구성/도달 | 상태 수 | exit |
|---|---|---:|---:|
| 원래 주 담당자 전체 matrix R1 |15/17구성·17/17도달; 미완료2조건 보존|1,050,972|1|
| 동일 소스 rejected-after-bind3 추가 검사 |1/1구성|3,892,796|0|
| 동일 소스 mixed5 R3 추가 검사 |1/1구성|35,880,782|0|

실제17개 구성 이름과17개 도달 조건 이름을 최종 matrix와 대조했고, 완료한 구성만 합쳐 **40,824,550상태**다.
accepted1 일정 대조의2,592상태는 중복 합산하지 않는다. 하나의 전체 명령이17/17·exit0이었다고 바꾸어 쓰지 않는다.
원래 전체 matrix의exit1과120초/600초/3,600초 예산 기록, R2 Java 종료 원인 미확정은 모두 보존했다.
별도 주 담당자 의도적 오류 검사는18/18검출·15속성 전부 대응·exit0이며 제품 결함이 아니라 `model-only` 복사본 검사다.

TLC는 명시한 작은 모델의 단계 순서를 탐색한다. Items0/1/3/5, traceSlots1/2, rangeCap1/2/4096의 구성요소 범위이며
실제 HTTP/cache/native preparation/GC와 파일 내용은 native 검사로 대조한다. 모델은 UUID 공급·잠금 아래 원자 단계·실행 가능한 소유 단계의
약한 공정성을 가정한다. 임의 OOM/프로세스 종료·파일시스템 전체·실제 장비 성능을 증명하지 않는다.
R3가 출력한 fingerprint 충돌에 따른 누락 확률 추정은 calculated3.2e-4/actual-fingerprints1.2e-4이며 절대적 완전 증명으로 표현하지 않는다.

준비한 마감 검산기를 실제 성공 종료 뒤 실행해 **exit0**을 확인했다.
366개 고유 시험의 개별ok·0skip·원래 전체 로그/소스 hash, Ruff6파일/Mypy3제품 소스,
7회 실제 취득의 원래UUID·취득7=접수3+제외3+거절1·CSV/JPEG/trace·같은ID 재시도·thread0을 재검산했다.
동결8조건과 시험 이름을 대응했고 index13파일의 실제 바이트/줄바꿈만 다른 경우의 동일AST,
사용자AGENTS·감사 원본·stash6개·기록된 개발 자료24개의 hash도 대조했다.

- [실제 완료 조건·17구성/17도달/18변이·소스/index 마감 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/final-native-r1/verification-precommit-completion-r1.json)
- SHA256 `25c9a06cbe9577a6ea9a8391d6159c6ac8c7ba07bd676b25c275ce4b897bdb6c`.
- 재검 명령은 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/ImageProductionEvidence.matrix [label]`와
  `<skill-dir>/scripts/mutate.py <repo>/tla/ImageProductionEvidence.mutations`이며 R3의 계산 일정/예산·실제argv/cfg/로그는 연결된 검산과 R3 예산 기록에 있다.

현재 검증된 제품 소스를 실제 커밋에 결합하는 대조만 남았다. **그 전까지8.2는in-progress,8.3은pending**이다.
접수 증거의 완료와 데이터 무결성의 성공을 구분하며, 알려진 거절이 있는7회 재현의 앱 완료False/dataNOT_EVALUATED도 그대로 유지한다.
전체U04·health·설치본·현장·master/원격 반영 완료가 아니다.

## 8.2 커밋 결합 완료 — 8.3 필수 출력별 상태에 착수 (2026-11-04)

실제 커밋 **86709cd7dd2fd7dc9a904eadb358427d43f79661**의13개 blob을 커밋 직전 index/작업 소스와 전수 대조했다(exit0).
제품/시험 소스의 줄바꿈만 다른 경우는 같은AST를 확인했고 모델3파일은 정확한 바이트가 일치한다.
부모 커밋311fd35b140cb167c82403f6e59d2d170c5c6a77, 변경13파일 목록, 사용자AGENTS·감사 원본·stash 보존도 재확인했다.

- [실제 커밋/소스·native366개·17구성/17도달/18변이 완료 결합](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.2-image-production-boundary-r1/final-native-r1/verification-commit-binding-r1.json)
- SHA256 `04fc271507fa36343d44fbc64291138e5115fd795dfe616475edd494108b360a`.

이 근거로 Task Master8.2를done으로 갱신하고, 선행 조건을 확인한8.3을in-progress로 바꿨다.
**완료26개·진행1개·대기18개**이며 U04는8.1·8.2만 완료했다. 이전 실패/미검증을 재작성하지 않는다.
8.3은 CSV의 기존 출력별 집계/증거 대기와 이미지의 같은ID 부분 복구를 먼저 재사용한다.
출력별 현재 상태가 상호배타적이며, 일부 데이터 성공이나 증거 대기가 전체 성공으로 보이지 않는 실제 한 행동부터 재현한다.
전체health·설치본·현장·master/원격 통합을 완료한 것은 아니다.

## 8.3 진행 — CSV 출력별 현재 상태와 산술 대조 (2026-11-04)

기존 실제 파일 시험에서 데이터가 기록됐지만 trace가 실패한 상태를 출력별로 조회할 수 없는 RED를 확인했다.
시험1개·v1/v1+v2 하위조건2개에서 `current_state_contract` 누락 오류·exit1이며 원래 실패 로그를 보존했다.
`persistence_outcomes.py`의 순수 분류/집계 함수와 CSV의 추가 조회 필드를 연결했다.
원래 `sinks` 집계·coverage·`data_integrity_status=NOT_EVALUATED`는 유지한다.

각 원래 필수 출력은 완료/데이터 기록·증거 대기/복구 대기/미확정/처리 대기/최종 실패 중 한 상태로 집계한다.
기존 행 binding에 원래 sink 참조만 추가하며 최신 설정이나 새 writer의 성공을 빌리지 않는다.
데이터 성공 뒤 증거 대기는 다시 데이터에 쓰지 않고, 최종 데이터 실패는 그 실패 증거가 대기해도 FAILED로 남는다.
미확정 파일은 이전 데이터 성공보다 우선하며, 행이 아직 만들어지지 않은 큐 입력도 원래 설정 세대의 출력에 남는다.
새 I/O·대기·복구 엔진·영구 이벤트 등록부는 추가하지 않았다.

- CSV service/runtime 전체 **227개·0skip·410.214초·exit0**. 이후 추가한 큐/설정 전환 assertion과 새 산술 대조는 **2개·0skip·0.250초·exit0**이다.
  두 실행은 기존 큐 시험1개가 겹치므로 고유228개이며 단일228개 실행이 아니다. 227개 실행 이후 제품 소스는 동일하고,
  바뀐 기존 시험은 큐/세대 함수의 assertion뿐임을 이전 파일의 실제 SHA256 복원과 마지막2개 실행으로 대조했다.
- 데이터/증거 재시도·v1성공/v2복구 대기·미확정 파일·최종 실패/실패 증거 대기·설정 전환의 실제 파일과 기존 보존 검사를 유지했다.
- 최종 Ruff4파일, Mypy2제품 파일은 exit0이다. Task Master8.3은in-progress, 전체 집계26/1/18은 바꾸지 않았다.

|모델|보장과 가정|실제 주 담당자 검사|
|---|---|---|
|`RequiredSinkCurrentStates`|불확실성이 확인된 데이터보다 우선하며, 유한한 원래 pending 출력마다 정확히 한 상태를 증가시킨다. Python 무제한 정수의 비음수 카운터를 Lean Nat로 대응한다. 원래 출력의 유일성·잠금·I/O·세대 소유권은 이 산술 증명의 결론이 아니다.|4개 명제 증명, 전체 Lean프로젝트1,490선언 검사·exit0. 의도적 오류11/11검출·exit0. 실제 모델 stdout의777벡터와 Python 일치. 제한 검색은 Bool8·단일 증가256·일반 fold4,095·helper34,125·길이10,001 반복4조건이며 무제한 크기의 증명과 구분한다.|

재검사는 `<skill-dir>/scripts/lean-check.sh <repo>/lean`과 `<skill-dir>/scripts/mutate.py <repo>/lean/Model/RequiredSinkCurrentStates.mutations`를 사용한다.
모델/동결 statements/실제 stdout을 보존했고 `.statements`를 다시 동결하지 않았다. native 대응은 `python -m unittest backend.tests.test_persistence_outcomes -v`다.

추가 메타데이터 관찰은 합성 pending0/1/2/100/5,000건에서 실제 조회 함수를 실행했다.
64비트 Python의 행 binding은 출력당8바이트 증가해 최대10,000출력에서80,000바이트 추가였다.
최대 조건의 tracemalloc peak는857,328바이트, 측정 시간은39.885–54.055ms였다. 이는 추적기를 켠 Python 할당/시간 관찰이며
RSS·전체 payload 상한·실제5,000건 접수 성능·운영 합격을 뜻하지 않는다. 조회 중 파일 I/O와 thread 시작은 없고 원래 binding은 유지됐다.

- [CSV 범위·원시 로그·777벡터·형식 검사·최종 소스·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/csv-regression-r1/verification-csv-state-r1.json)
- SHA256 `9535fd473ed3e31fde26c64bd6140d545f920f38594800ba4e365d88db275e6f`.

CSV 범위 구현·시험·모델9파일을 **98c1b3ef7e4025c1e5739d79352812b67e648433**에 커밋했다.
실제 커밋 blob9개와 검증한 index/작업 소스·원래 검산을 대조해exit0을 확인했다.
사용자AGENTS·감사 원본·Task Master·stash6개·기록된 개발 자료24개도 보존했다.
- [CSV 범위 실제 커밋 결합 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/csv-regression-r1/verification-csv-state-commit-binding-r1.json)
- SHA256 `54361b59ebcc699140a36bc17e8290b9f25444f1ff69dcafd8b59cae7d2276a4`.

**8.3 전체는 미완료다.** 다음은 온도 fact와 이미지 JPEG/fact의 원래 출력·증거 handover를 기존 owner/복구 경로에 연결하는 것이다.
새 순서/소유권 전이가 필요하면 별도 한정 상태 모델과 실제 재현을 적용한다. CSV 산술 증명은 이를 대신하지 않는다.
독립 validator·종료 전체 대조·전체health·설치본·master/원격 반영도 남아 있다.

## 8.3 진행 — 온도 단일 쓰기의 데이터 결과 구분 (2026-11-04)

실제 큐의 `completed_count`는 처리한 작업 수이며 파일에 기록한 성공 수가 아니다. 쓰기 실패로 스풀에 남은 자료도 포함하지만,
기존 `writes_drained`/종료는 별도의 실패·스풀 잔량으로 보호됐다. 이를 기존 전체 종료의 오판 결함으로 표현하지 않는다.
원래 관측 ID를 다음 증거 단계에 전달할 수 있도록 `FactWriteOutcome`과 `write_fact_detailed`를 추가했다.
기존 `write_fact`는 동일한 fact/None 반환을 유지하며 큐·스풀 한도와 파일 쓰기·재시도 순서를 바꾸지 않았다.

단일 호출의 데이터 결과는 `DATA_WRITTEN / ALREADY_COMMITTED / RECOVERY_PENDING / UNCERTAIN / FAILED / NO_OUTPUT`이다.
이는 CSV의6상태 전체 출력 계약과 다른 **데이터 쓰기 결과**다. `ALREADY_COMMITTED`는 같은 키/내용의 확인이며 새 관측이나
trace 확정을 뜻하지 않는다. 성공 결과는 기존 fact 객체와32-byte 내용 digest를 공유하며, 실제 CSV를 다시 읽어 독립적으로 렌더링한 행 hash도 대조했다.
닫기/부분 쓰기·spool 불확실은 성공으로 올리지 않는다. 결과는 일시적인 반환 객체이며 writer에 마지막 결과나 별도 ID 등록부를 보관하지 않는다.

- 최초 RED: 새 상세 반환이 없어 기존 실제 파일 시험2개 오류·exit1. 첫 보완 후2개 및 확대5개는exit0이었다.
- 첫2모듈 전체 회귀228개·0skip·117.331초·exit0 후, 초기 대기/완성되지 않은 관측의 기존 비오류 반환을 FAILED로 분류한 초안 오류를 추가 검토했다.
  새 시험1개·2하위조건에서exit1을 보존하고 `NO_OUTPUT`으로 수정했다. 데이터/스풀은 만들지 않고 기존 실패 counter도 늘리지 않는다.
  `NO_OUTPUT`을 접수된 필수 출력의 완료나PASS로 처리할 수는 없다.
- 최종 **3모듈245개·0skip·112.731초·exit0**, F01 포함. 앞선228개와 합산하지 않는다. 최종Ruff3파일/Mypy1제품 파일도exit0이다.
- 64비트 Python에서 반환 descriptor는64바이트였고 fact/digest는 같은 객체를 참조했다. 이는 객체 크기 관찰이며 RSS·전체 메모리 상한 검증이 아니다.
- 실제 커밋 **4158b986dda3593f7b4d4f120d4f1e44a5abb389**의3개 blob을 검사한 index/소스와 대조했다(exit0).

최종 native 명령은 격리 환경에서 `backend/.venv/Scripts/python.exe -X utf8 -B -m unittest backend.tests.test_spot_observation_fact backend.tests.test_temperature_fact_queue backend.tests.test_temperature_production_integration -v`였다.
프로세스 시작 전 APPDATA/LOCALAPPDATA/config 분리·MOCK·dotenv 비활성·PYTHONPATH 제거와 F01 hash를 확인했다.

- [온도 데이터 호출의 실제 커밋·245개 회귀·원래RED·소스 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-outcome-regression-r2/verification-temperature-outcome-commit-binding-r1.json)
- SHA256 `ecf790f98fd96eff015ea27028ff7fb338bd0b4e2a19f34e5a5faddbbb7ae000`.

위험 평가: 이 변경은 기존 동기 반환 지점의 보고를 추가하며 새 I/O·대기·자원 인계·등록부를 만들지 않아 별도 형식 모델을 실행하지 않았다.
실제 파일/부분 쓰기/스풀/예산/owner 회귀를 유지했다. **데이터→영속 trace의 동시 인계와 원래 필수 출력별 현재 집계는 아직 미구현·미검증**이다.
이 다음 고위험 순서/소유권 변경에는 source에 맞춘 작은 프로토콜 모델과 실제 재현이 필요하다. CSV 산술 증명을 온도 인계의 증명으로 재사용하지 않는다.
8.3 전체·이미지 출력·독립 validator·전체health·설치본·master/원격 반영은 미완료이며 Task Master26/1/18과8.3in-progress를 유지했다.

## 8.3 진행 — 정규 출력 내용 hash와 기존 CSV 작업 공간 대조 (2026-11-04)

R04의 출력 내용 hash를 CSV 바이트 hash와 구분해 연결했다. `fact_output_payload_digest`는
`{contract_version,columns,values}`의 정렬·compact UTF-8 JSON을 SHA256에 순서대로 입력한다.
열 순서와 최종 문자열을 사용하며 전체 JSON 행을 추가로 만들지 않는다. 실제 CSV를 독립 파싱한 값과
새 `FactWriteOutcome.output_payload_digest`, 같은 ID 재확인 결과가 일치했다. 기존 CSV digest·반환값·행 형식은 유지했다.
새 hash는 실제 파일 쓰기 전 기존 CSV 예약 안에서 계산하며 별도 장기 등록부나 새 payload 예산은 추가하지 않았다.

- 새 모듈 미구현 RED 1개·exit1, descriptor 필드 미구현 RED 1개·exit1을 보존했다.
- 첫 새 hash 초안의4096문자 작업 창은 혼합 NUL/emoji 입력에서 추적 peak312,801바이트로 시험 상한262,144를 초과했다(3개 중1개 실패·exit1).
  입력/상한을 유지한 채 **새 hash만2048문자 창**으로 바꿨다. 기존 이미지의4096문자 기본 창과 보수적인 workspace 공식은 유지했다.
  이는 새 초안의 부족한 scratch 계산이며 기존 이미지 예산의 결함을 입증한 결과가 아니다.
- 최종 **6모듈332개·0skip·135.004초·exit0**, F01 포함. Ruff5파일·Mypy3제품 파일도exit0이었다.
  이후 추가한 모델 대조 시험을 포함한 hash모듈4개·0skip·0.198초·exit0을 확인했다.
  두 명령의 고유 시험은333개이며 한 번에333개를 실행했다고 표현하지 않는다. 새 대조 함수만 제거하면332개 당시 시험 파일의 정확한 hash가 재현된다.
- 중간 Mypy의 list/tuple annotation 오류도 원문을 보존했다. 공개 인자를 실제 열 목록에 맞는 `Sequence[str]`로 수정한 최종 결과는exit0이다.
- 구현/시험/모델10파일을 **5bfa575b1df7f87eeff39c9763071a691c3eb3ca**에 커밋하고 실제 blob과 검증한 index/소스의 대응을 확인했다.

|형식 검사 대상|속성·가정·범위|결과|
|---|---|---|
|`FactOutputDigestScratch`|Python 비음수 무제한 정수를 Lean Nat로 대응한다. 창0–2048·문자 폭1–4에서 보수적인 scratch 공식이262,144 이하이며 실제2048/4는204,828이다. 기존 CSV 예약의 임의 비음수 입력에서 이 최소 공간과 원래 행/헤더 버퍼를 포함함을 확인한다. 제외된4096/4는376,860으로 상한보다 큼도 명시한다. CPython 할당기·객체 헤더/RSS·JSON/SHA 내부·I/O·동시 소유권은 증명 범위 밖이다.|6개 명제 증명, 전체 Lean프로젝트1,523선언·미완성 증명/추가 공리 없음·exit0. 의도적 오류9/9검출·exit0. 모델 stdout의58개 고유 입력(32scratch+26CSV profile)에 대해 실제 Python72회 호출(32scratch+40행 recipe)이 일치했다. 유한 검색16,392scratch 입력 중 전제 충족8,196개와602CSV조건은 무제한 크기의 증명과 구분한다.|

native 명령은 격리 환경에서 `backend/.venv/Scripts/python.exe -X utf8 -B -m unittest backend.tests.test_fact_output_content backend.tests.test_spot_observation_fact backend.tests.test_temperature_fact_queue backend.tests.test_image_snapshot_encoding backend.tests.test_image_shutdown_evidence backend.tests.test_temperature_production_integration -v`였다.
추가 대조는 같은 격리 원칙으로 `backend.tests.test_fact_output_content -v`를 실행했다.
형식 재검사는 `bash <skill-dir>/scripts/lean-check.sh <repo>/lean`(파일명 없이 전체),
`python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/FactOutputDigestScratch.mutations`와 native hash모듈을 사용한다.
이 산술 검사는 새 출력 식별과 임시 작업 공간의 위험을 다루며 다음 인계 프로토콜 검사를 대신하지 않는다.

- [출력 hash 실제 커밋·회귀·추가 대조·형식 모델·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/fact-output-content-regression-r1/verification-fact-output-content-commit-binding-r1.json)
- SHA256 `60130213154051853ef0cbecf62ff483a6ac1ef499694c8aa89e87ddf6338d37`.

다음은 원래 입력의 canonical source hash와 온도 데이터→원래 영속 trace 인계다.
실제 생산 fixture에서 data성공/trace실패를 분리하는 RED는 `temperature_persistence_outcomes` 미구현으로1개 오류·exit1이며 보존했다.
이미지 JPEG/fact 연결과 독립 validator·종료 전체 대조도 남는다. **8.3은in-progress, 전체26/1/18을 유지**하며 전체health·설치본·master/원격·서버 적용은 완료하지 않았다.
사용자AGENTS·감사 원본·Task Master·stash6개·사후 inventory의24개 자료는 커밋에 포함하거나 변경하지 않았다.

## 8.3 진행 — 원래 접수 JSON의 canonical source hash 준비 (2026-11-04)

`fact_source_payload_digest`는 큐가 접수한 바이트를 실제로 해석한 immutable JSON 전체의 canonical SHA256을 계산한다.
raw 장비 본문 hash·spaced envelope 바이트 hash·최종 출력 행 hash와 다르다. 기존 접수 인코딩을 정렬 방식으로 바꾸지 않아,
scalar key·동일 문자열로 변환되는 중복 key·tuple의 JSON 변환 동작을 유지한다. 재시도 상태는 원래 snapshot 외부에 둬야 한다.
이 함수는 아직 실제 큐/영속 trace에 연결하지 않았다. 실제 저장 담당자의 작업 공간 예약과 원래 관측 ID 결합이 다음 구현이다.

기존 이미지 인코더의 bounded chunk 순회를 `iter_canonical_json_payload`로 분리해 이미지와 원본 해시가 재사용한다.
기존 이미지 기본4096창·key 정렬·scalar/오류 처리·최종 join은 유지했다. 원본 해시는 출력 hash와 같은2048창/204,828바이트 작업 계약을 사용하며 전체 JSON 본문을 추가로 만들지 않는다.
기존 순회 함수 본체의 AST를 새 순회 본체와 대조했다. 문자열 함수의 새 window 인자를 제외하면 정확히 같고,
기존 접수 encoder·문자열 chunk·container 순회·workspace 함수 AST도 바뀌지 않았다.

- 미구현 RED: import 오류1개·exit1 보존. 첫 집중 검사27개·0skip·exit0, Ruff3/Mypy2도exit0이었다.
- 최종 **7모듈337개·0skip·129.645초·exit0**, F01 포함. 최종Ruff7파일/Mypy4제품 파일도exit0이다.
  직전332개/추가4개와 합산하지 않는다. 이337개에는 원본 해시4개와 기존 출력 hash·산술 벡터·실제 파일·큐·생산·이미지 종료 회귀가 포함된다.
- 독립 JSON encoder와 nested/scalar/긴 key·값/Unicode/control 문자·오류 종류를 대조했다.
  약100만 문자 NUL/emoji 필드의 추적 peak는262,144바이트 이하 조건을 충족했다.
  이는 그 입력의 임시 할당 검사이며 임의 container 형태·객체 header·RSS·실제 런타임 예약 상한을 입증하지 않는다.
- 구현/시험3파일을 **6394e6dbb60bf068128e2fbde8226cf2d00b992e**에 커밋하고 실제 blob과 검사한 index/소스를 대조했다.
- 위험 평가: 새 산술·대기·I/O·소유권 이전·장기 등록부는 없다. 변경하지 않은 산술의 기존 명제와 native AST/벡터 검사를 재사용하며,
  이번 순회 분리에 새 형식 모델을 추가하지 않았다. 다음 실제 예약/순서/소유권 인계에는 별도 한정 프로토콜 검사가 필요하다.

실제 native 명령은 격리 환경에서 `backend/.venv/Scripts/python.exe -X utf8 -B -m unittest backend.tests.test_fact_source_content backend.tests.test_fact_output_content backend.tests.test_spot_observation_fact backend.tests.test_temperature_fact_queue backend.tests.test_image_snapshot_encoding backend.tests.test_image_shutdown_evidence backend.tests.test_temperature_production_integration -v`였다.
APPDATA/LOCALAPPDATA/config 분리·MOCK·dotenv 비활성·PYTHONPATH 제거·F01 hash를 프로세스 시작 전에 확인했다.

- [원본 해시 준비 범위·337개 회귀·인코더 대응·실제 커밋·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/fact-source-content-regression-r1/verification-fact-source-content-commit-binding-r1.json)
- SHA256 `674aad3e36640d7c8e4c579a402e29fc7eae2e416a971c2b67e9a4feae037e72`.

[다음 온도 출력 인계 구현 계약](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-evidence-contract-r1.md)은
원래 ID/owner/run/세대·같은 trace token·상호배타 상태·spool·실제 source 수명·실패 이력·한도를 명시한다. 아직 구현/검증 완료 문서가 아니다.
기존 data성공/trace실패 RED는 미해결이고 이미지 JPEG/fact·독립 validator·종료 전체 대조도 남아 있다.
**8.3 in-progress와26/1/18은 유지**했다. 전체health·설치본·master/원격·서버 적용은 실행하지 않았다.
사용자AGENTS·감사 원본·Task Master·stash6개·사후 inventory의24개 자료도 그대로 보존했다.

## 8.3 진행 — 실제 온도 출력·영속 증거 인계, 422개 회귀 (2026-11-04)

온도 생산의 원래 intent를 선택한 큐/설정 세대/목적지에 결합하고, 실제 접수 경계에서 필수 출력 수를 증가시키도록 연결했다.
원래 capability의 일반 복사는 같은 객체이며 한 번만 접수할 수 있다. Future의 완료 순서와 별도로 원래 binding을 유지한다.
원본 해시는 실제 native 저장 담당자가 기존 payload 예약 안에서 계산한다. 기존 `completed_count`는 계속 처리한 작업 수이며 저장 성공 수로 바꾸지 않았다.

`temperature_output_evidence.py`의 source별6상태는 데이터 성공과 영속 증거 확정을 분리한다.
데이터를 확인한 직후에는 `DATA_WRITTEN_EVIDENCE_PENDING`이고, **동일 run의 원래 trace가 그 결과를 포함한 token을 확정한 뒤에만** COMMITTED로 전환한다.
여러 출력이 같은 segment token을 공유해도 각 capability는 한 번만 처리된다. 다른 run의 같은 숫자 token은 사용할 수 없다.
데이터 실패는 실패 증거가 대기 중이어도 FAILED이며, UNCERTAIN/RECOVERY_PENDING도 trace 게시만으로 성공이 되지 않는다.

- 원래 trace writer 한 개와2segment/segment당1,000record/합산2MiB 예산을 재사용했다. 별도 trace bytes 예산·장기 ID map·원본 본문 사본은 만들지 않았다.
  ACK 메타데이터는2,000개로 제한하며 넘치면 단일 native 저장 담당자가 원래 결과 한 개를 보유하고 metadata만 재시도한다.
- 새 결과는 원래 bounded spool에 scope/owner/세대/key/source hash를 보존한다. 복구 전에 원래 source를 검사하고,
  고정 행과 출력 hash를 확인한 뒤 그 결과의 게시 소유권이 이전돼야 cursor를 전진시킨다. 복구 이력 두 기록은 원래 출력 한 건으로 집계한다.
- freeze 뒤에도 이미 접수한 결과는 보고할 수 있다. native finally가 실제 source를 닫고 콜백/원래 증거를 정리해야 종료할 수 있다.
  source가 실패해 실제로 종료됐어도 미처리 출력이 있으면 명시적 불완전 종료로 남기며 정상 종료·저장 해제로 새 실행을 우회하지 않는다.
- 본문이 게시 재시도까지 남는 것을 방지하기 위해 실제 native frame에서 decoded/stored/outcome 참조가 해제됐음을 검사했다.
  완료 Future가 종료 recorder 전체를 보유하지 않는 기존 회귀도 유지했다.

실제 생산 경로에서 data성공/trace게시실패 RED를 통과하도록 수정했다. CSV bytes는 그대로이며 재게시 후 동일 관측 한 건만 COMMITTED가 됐다.
첫 data append 실패/spool 보존/같은 원본 context 복구도 실제 파일로 대조했고 CSV 행은 한 번만 남았다.
원래 데이터/trace 실패 이력은 회복 뒤에도 정상 종료와 재시작 허용 판단에서 유지한다.

추가 검토에서는 초안의 종료 요약이 확정 전 `false`를 기록한 채 runtime만 `true`가 되는 불일치를2개 실제 재현으로 확인했다.
확정된 출력 증거의 구조적 완료와 과거 실패에 따른 정상 종료 허용을 분리해 수정했다.
따라서 복구한 출력의 증거는 완료돼도 기록된 실패가 있으면 정상 종료·재시작은 허용되지 않는다.
이는 이번 미커밋 초안에서 발견한 문제이며 기존 설치 운영본의 결함으로 소급 표현하지 않는다.

- 첫 연결 회귀22개 중1개 실패는 옛 `write_fact`에 걸린 보류 hook가 새 상세 쓰기를 잡지 못한 시험 연결이었다. hook를 실제 호출로 옮기고 기존 접수2/거절1·실제 ID/파일 조건은 유지했다.
- 실제2,000receipt 상한 시험의 첫 초안은 `flush(force=True)` 한 번에 두 segment가 모두 게시된다고 가정해 실패했다.
  기존 실제 동작인 **호출당 앞segment 한 개**를 유지하고1,000→2,000→대기 중2,001번째 확정을 각각 검사했다. 원래 실패 로그도 보존했다.
- 최종 **13모듈422개·0skip·174.892초·exit0**, F01 포함. Ruff7파일·Mypy5제품 파일도exit0이다.
  검사 전후 소스27개는 같으며 실제 현재 소스와 재대조했다. 앞선344개·개별 보완 시험과 합산하지 않는다.
- 실제 native 명령/모듈·product 목록은 실행 폴더 `command.json`, 재실행기는 `run-temperature-output-regression-r2.ps1`에 보존했다.
  APPDATA/LOCALAPPDATA/config 분리·MOCK·dotenv 비활성·PYTHONPATH 제거·F01 hash 확인 후 실행했다.

새 메타데이터의 합성 관찰은 N=0/1/256/2,000에서 수행했다. 실제 trace 파일을 사용했으나 data file identity는 합성이다.
N2,000의 선택 메타데이터 고유 graph는2,327,322바이트, tracemalloc의 게시 전 증가량은3,538,296바이트였다.
후자는 기존 trace 인코딩도 포함하며 당시 trace pending은1,131,169바이트였다. ACK 뒤 receipt/trace pending은0이지만
tracemalloc 증가량10,354바이트와 선택 graph3,137바이트가 남았다. 이 관찰을 RSS·전체 메모리 상한·성능 합격으로 표현하지 않는다.

위험은 접수·동시성·원래 소유권·영속 증거·spool cursor·세대/종료 순서다. 현재 `TemperatureOutputHandover`의 모델 검사와 의도적 오류 검사가 진행 중이다.
주 담당자의 모델/실제 소스 대응·최종 독립 검사·실제 커밋 결합은 아직 끝나지 않았다. 형식 모델 자체의 scope/종료 handshake도 추가 검토하고 있으며 통과로 간주하지 않는다.

- [현재 native·소스 hash·원래 실패·메타데이터 관찰 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-evidence-regression-r2/verification-temperature-output-native-r1.json)
- SHA256 `3c8123df15da0998ef144e2bfebf20d0b38a2b72b1799d490579dd393493278f`.

**현재 변경은 미커밋이며8.3은in-progress, 전체26/1/18을 유지**한다. 다음은 필수 형식 검사·독립 소스/커밋 결합이다.
이미지 JPEG/fact 필수 출력·독립 validator·종료 전체 대조·전체health·설치본·master/원격·서버 적용도 남는다.
사용자AGENTS·감사 원본·Task Master·stash6개·사후 inventory의24개 자료는 보존했다.

### 남은 이미지 필수 출력의 실제 RED

온도 형식 검사를 기다리는 동안 기존 image lifecycle fixture를 재사용해 남은 동작을 재현했다.
한 번의 실제 취득·접수에서 JPEG632바이트의 파일/원래 capture ID/본문 SHA256이 일치했고,
fact append만 OSError로 실패해 기존 `pending_recovery=1`, `written_count=0`이 됐다.
이때 JPEG와 fact의 required 상태를 분리해 읽을 `image_persistence_outcomes`가 없어1개 오류·exit1이었다.
이 기록은 새 이미지 손실의 증거가 아니라 **두 필수 출력의 독립 상태·영속 증거 연결이 아직 미구현**임을 보이는 RED다.
제어된 장애를 해제한 뒤 기존 복구를 기다리고 fixture를 종료했으며 운영 서버·장비·제품 파일은 변경하지 않았다.

- [이미지 JPEG/fact 독립 상태 RED 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-required-output-red-r1/red.log)
- 실행기 `image-required-output-red-r1.py`는 실제 fixture에 이 시험 하나만 결합해 실행했다. 기존13모듈422개와 합산하거나 통과로 표시하지 않는다.

## 8.3 진행 — 저장 담당자 예외 재현과 남은 검증 (2026-11-04)

실제 온도 생산 fixture에서 관측 한 건의 데이터·trace 확정 후 idle 목적지 probe에 ValueError를 주입했다.
native 저장 스레드가 미처리 예외로 종료됐는데 실패 횟수는0, `writes_drained=true`, 실제 정상 종료 반환값도true였다.
CSV 바이트는 동일했다. 따라서 **새 초안의 예외 종료를 정상으로 오판하는 경계는 미해결**이다.
첫 재현은 미처리 예외 검사의1개 FAIL·exit1, 추가 관찰은 실제 정상 종료 반환값 검사의1개 FAIL·2.133초·exit1이었다.
기존422개 통과는 당시 시험 범위의 결과로 보존하며 이 새 RED를 포함한 통과 결과로 표현하지 않는다.
운영 서버에서 발생한 사고를 재현했다고 주장하지 않으며, 이 기록을 추가하면서 제품 코드는 변경하지 않았다.

- [실제 상태·종료 결과 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-idle-owner-failure-red-r2/observation.json)
- [실패 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-idle-owner-failure-red-r2/red.log)

형식 담당자의 동결r3 산출물은 matrix9/13설정·15/15도달성 통과, 총1,213,683개 상태, exit1이다.
`shipped-small3`, `direct5`, 원래 두 source distinct/recovery 설정은 각각120초 timeout이므로 **전체 NOT VERIFIED**다.
의도적 오류23/23검출·exit0과 이 미검증을 구분한다. 소스 실패 latch 누락을 별도 이력으로 검출하는 속성도 아직 보완해야 한다.
이 수치는 [보존된 담당자 산출물](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-formal-agent-r1/results-r3.json)을 읽어 확인한 것이며 주 담당자의 최종 독립 재실행 완료가 아니다.
다음은 예외 이력·추가 접수 차단 수정과 native 회귀, 모델 속성 보완·필수 설정 검사, 최종 소스/커밋 결합이다.
8.3 in-progress와26/1/18은 유지한다.

## 8.3 진행 — 저장 담당자 실패·접수·재시작 보완, 637개 회귀 (2026-11-04)

직전 idle 예외 재현을 실제 repository 회귀에 넣고 두 경계를 확인했다. 이미 확정된 관측 뒤 저장 스레드가 종료되면
정상 종료true였고, 별도 직렬화를 보류한 동안 그 스레드가 종료돼도 준비 중이던 자료를 ACCEPTED로 넣었다.
이2개 RED는4.409초·exit1이다. `native_owner_failed`를 잡힌 일반 예외에서 남기고 신규 접수를 닫으며,
직렬화 전/후와 최종 queue-publication lock에서도 실패를 검사하도록 수정했다. 종료·압력 상태는 차단하되
이미 저장한 관측의 상태·CSV 바이트는 유지하고, idle 실패를 직전 관측의 실패로 잘못 배정하지 않는다.

첫2개 GREEN 뒤 저장을OFF로 바꾸면 시작 조건을 우회하는1개 추가 RED·2.197초·exit1을 확인했다.
모든 원래 세대의 native 실패를 저장 활성 여부와 별도로 확인하게 했고, 같은 실행에서 실패가 사라지는 재시작을 막았다.
원래 파일/행은 재작성하지 않으며 새 payload 사본·ID map·큐/trace 한도·수집 주기도 추가하거나 변경하지 않았다.

- 첫 확대14모듈637시험은 기존 산술 projection fixture 하나에서 새 생성자 상태값이 빠져32개 subTest KeyError·exit1이었다.
  실제 thread/file을 만들지 않는 그 fixture에 실제 생성자와 같은 `native_owner_failed=False`만 추가했다.
  원래16개 산술 벡터·수용/거절 경계·기대 결과는 유지했으며 실패 원문도 보존했다.
- 해당 산술 검사와 실제 두 경계의 집중3시험은4.370초·exit0이다.
- 최종 **14모듈637개·0skip·258.662초·exit0**, F01 포함. 실제 시작/종료 호출부 변경 때문에 `test_spot_api`도 포함했다.
  Ruff8파일·Mypy5제품 파일은exit0이며 검사 전후28파일 hash가 같다. 기존422개·집중 시험과 합산하지 않는다.
- `run-temperature-output-regression-r4.ps1`와 실행 폴더 `command.json`에 정확한 명령/모듈을 보존했다.
  APPDATA/LOCALAPPDATA/config 분리·MOCK·dotenv 비활성·PYTHONPATH 제거·F01 검산 후 실행했다.
  전체 로그·명명된 회귀·현재 소스·보호자료24개·Task Master26/1/18·원래 실패 로그 hash를 검산했다.

위험은 실패 이력·실제 source 수명·최종 접수 lock·drain/재시작 순서다. 기존형식r3의4개 timeout·23개 변이 결과는 보존한다.
R4는 초기화 실패와 새 idle 예외를 분리하고 독립 실패 이력 속성을 보완하는 중이며 아직 통과 결과가 아니다.
원래13설정·모든 속성/도달성은 유지하고, 실행 전에 matrix총5,400초·개별900초·변이총900초 예산을 명시했다.
주 담당자의 최종 독립 모델 검사와 실제 커밋 결합까지 끝내기 전 이 변경을 완료로 보고하지 않는다.

|형식 검사 대상|확인할 속성·실제 소스 대응과 한계|현재 결과|
|---|---|---|
|`TemperatureOutputHandover`|원래 접수/세대/출력 식별·단일 owner의 데이터→metadata 이전·같은 trace token의ACK·FIFO/예약 수명·원래 spool 복구·종료 요약 확정·native 실패 이력·늦은 접수/저장ON·OFF 재시작 차단. R4는 native flag→실패 counter→source finally close의 실제 두 lock 순서와 초기화 실패를 구분한다. `request_retirement`는 준비/예약0에서만 owner stop을 걸며 실제close는 전역 stop/freeze 뒤이므로 남은 preparation의 초기화 실패 예외는 전역 drain으로 한정한다. 기존 admission·파일/closed identity·spool 고유 행·CSV/JSON/hash의 진실성은 별도 component 가정이다. 작은 유한 모델이며 OS/메모리 순서·allocation 실패·프로세스 crash·이미지/앱 재시작 전체를 증명하지 않는다.|R4 공식 검사 실행 중. 기본8설정 통과 후 `shipped-small3`가900초에 탐색 미완료로NOT VERIFIED였다(생성27,280,661·distinct5,256,497·남은queue1,173,732·깊이26). 다음 `direct5`는 같은 실제 outer session25031/PGID355에서 계속 실행 중으로 확인했다. 실패를PASS로 바꾸거나 live검사를 다시 시작하지 않았다.19도달성·28변이·주 담당자 독립 최종 검사는 아직 완료 결과가 아니다.|

- [637개 native·현재 소스·원래 실패·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-evidence-regression-r4/verification-temperature-output-native-r2.json)
- SHA256 `667166ca1c9f431c7e4c9be50f7aef17ea1b8989b41eaece324c5c383757efb7`.

**제품 변경은 미커밋이며8.3은in-progress**다. 이미지 JPEG/fact 필수 출력·독립 validator·8.5/8.6·U06/U08/U09도 미완료다.
운영 서버·VM·설치본·작업 주기는 변경하지 않았고 전체health·배포·전체 백업도 실행하지 않았다.

## 8.3 진행 — JPEG 짧은 쓰기의 성공 오판 수정, 이미지 324개 회귀 (2026-11-04)

온도 모델의 동결7개 소스를 유지한 채 다음 이미지 경계의 실제 동작을 확인했다.
JPEG632바이트의 임시파일 쓰기가631바이트를 반환했는데 `write_capture`는 최종 JPEG로 바꾸고
원본632바이트/hash를 담은 fact 한 행·`written_count=1`을 반환했다. 실제 파일 hash는 원본과 달랐다.
이는 로컬 합성 짧은 쓰기 주입으로 재현한 결과이며 현장 파일 손상 발생을 주장하는 기록이 아니다.

- 직접 writer RED:1개·0.078초·exit1. [실제 크기·파일/fact hash 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-short-write-red-r1/observation.json).
- 실제 단일 image worker/큐 RED도1개·0.152초·exit1이었다. 성공1/복구대기0으로 게시되는 것을 확인했다.
- 수정은 기존 임시파일 `write_bytes` 반환값과 원본 길이가 다르면 rename/fact append 전에 OSError를 내는 검사다.
  이미 있는 복구 경로가 같은 event·원본 JPEG·취득ID·예약을 보유하고 같은 임시 경로에 재시도한다.
  native GREEN1개·1.150초·exit0에서 짧은 임시파일/성공0/복구대기1을 확인한 뒤
  실제 JPEG632바이트·올바른 hash·fact 한 행·복구1·최종 예약0을 확인했다. 재시도 이력1도 유지됐다.
- 최종 **6모듈324개·0skip·113.638초·exit0**, Ruff2파일·Mypy1제품 파일도exit0이다.
  검사 전후16파일 hash가 같다. 별도 온도14모듈637개와 합산하거나 같은 최종 소스의 한 번 실행으로 표현하지 않는다.
  이324개는 이미지 관련 선택 검사이며 F01 온도 큐 시험은 포함하지 않는다. 이전637개 실행에는F01이 포함됐다.
- `run-image-short-write-regression-r1.ps1`와 실행 폴더 `command.json`에 모듈·명령·격리 환경을 보존했다.
  APPDATA/LOCALAPPDATA/config 분리·MOCK·dotenv 비활성·PYTHONPATH 제거 후 실행했다.

전체 이미지 모듈 AST에서 이 길이 검사 하나를 되돌리면 기준HEAD와 정확히 같다.
따라서 온도 큐가 가져오는 `_probe_storage_directory`를 포함한 나머지 함수는 바뀌지 않았다.
동결된 온도 형식 대상7파일과 이전637개에서 검사한5제품 파일도 모두 같은 hash다.
이전637개 이후 바뀐 시험 파일은 `test_image_shutdown_evidence.py` 하나이며, 새324개 실행에 포함했다.

위험 평가: 이번 검사는 정상 반환한 닫힌 임시 write의 길이를 비교해 이미 있는 OSError 복구로 보내는 동기 경계다.
새 대기·lock·예산·소유권/세대·수집 주기는 없으므로 이 guard에 추가 형식 모델은 적용하지 않았다.
실제 짧은 write와 원래 event 복구를 native로 대조했다. **이미지 두 필수 출력/영속 증거 인계 전체에는 별도 모델과 검증이 여전히 필요**하다.
온도 R4는 원래13설정·기존15도달성에 새4개·총18속성/28변이를 동결해 공식 matrix 검사 중이며 아직 전체 통과가 아니다.
새 예외/초기화 구분과 모든 원래 세대의 저장ON/OFF 재시작 차단을 검사한다. 다른 앱 재시작 조건까지 증명한다고 주장하지 않는다.

- [이미지324개·원래 RED·현재 소스·온도 동결 hash·보호 자료 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-short-write-regression-r1/verification-image-short-write-native-r1.json)
- SHA256 `e059b0802bbedd96aa879f8236aa240d8eb7e6d14c1fd372ef9d89efdd1279de`.

이 수정은 미커밋이다. `image_persistence_outcomes`와 JPEG/fact별 현재 상태·원래 trace 인계는 아직 미구현이다.
온도 필수 형식 검사·주 담당자 독립 검사·커밋 결합도 남아 **8.3 in-progress와26/1/18을 유지**했다.
기존RED/FAIL/NOT VERIFIED·사용자AGENTS·감사 원본·stash6개·사후 inventory24개를 보존했다.
운영 서버·VM·설치·배포·전체health·전체 백업은 실행하지 않았다.

[다음 이미지 구현 계약 초안](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-required-output-contract-r1.md)은
원래 event/capability와 실제 접수의 두 기대 수, JPEG/fact 부분 결과, 같은token/늦은ACK의 중복 전환 방지,
128MiB가 찬 경우의 실제 scratch 예약, 기존 복구/종료 및 최소 형식 모델의 완료 조건을 정리했다.
초안을 구현·검증 완료로 처리하지 않았으며 온도 R4 동결7개 소스도 그대로 유지했다.

## 8.3 진행 — 온도 인계 모델 표현 검증과 R5 상태 (2026-11-05)

Task Master와 HTML 대시보드의 원본을 다시 대조했다. U05 완료·U04 8.3 진행 중이며
45개 하위 작업 중26개 완료·1개 진행·18개 대기다. Task Master의 `master` 태그는 Git master 통합 완료를 뜻하지 않는다.
대시보드는 [개발 PC 로컬 주소](http://127.0.0.1:8766/)에서 원본 상태·작업 상세·완료 조건·검증 기록을5초마다 읽는다.

**온도 형식 검사 R4의 최종 상태는 NOT VERIFIED다.** 이전 ‘실행 중’ 관찰 뒤 공식 matrix는 exit1로 끝났다.
13설정 중11개·19도달성은 통과했지만 `shipped-small3`와 `direct5`는 각각900초 제한으로 미완료다.
성공한 실행의 상태 수는2,924,411이며, 변이28개 탐지(exit0)는 두 시간 초과를 대신하지 않는다.
시간 속성 변이2개는 deadlock 보고였으므로 마지막 LTL 속성의 별도 음성 검사가 남는다.
[R4 소스·로그·종료 상태의 주 담당자 검토](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-formal-r4-root-review.json)는 원문 읽기·hash 검토이며 독립 TLC 재실행 결과가 아니다.

R5는 제품7개 소스를 유지하고, ACK 전체 증명 이력 대신 독립 미처리 목록과 오류를 유지하는 값을 사용하는 표현을 검사한다.
`ReceiptHistoryProjection`의9개 정리는 유한 목록과 자연수 길이에 대한 초기화·게시·ACK 한 단계의 안전성 대응을 다룬다.
주 담당자의 전체 Lean 검사1,558선언·미완성 증명0·추가 공리0·exit0, 해당12개 변이 탐지·exit0을 확인했다.
실제 동결 R5 TLA 연산자에도12입력을 대조했다. 정상 대조 exit0, 첫/마지막 기대값을 고의로 틀린 두 대조는 각각 명명한 불변식 위반으로 exit1이었다.
이는 전체 온도 프로토콜·fairness·실제 Python 저장의 증명이 아니며, 잘못된 ACK가 발생한 뒤 모든 이력이 영구히 동등하다는 주장도 아니다.
이전120초 변이 timeout과 첫 입력 파일의 줄바꿈 오류를 보존했다. 별도 agent 실행 전체는 계획900초 대비920.989초였으므로 전체 시간 예산 준수로 기록하지 않는다.

- [목록 표현 증명·주 담당자 검사·실제 TLA 연산자 대응 근거](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/receipt-history-projection-root-r1/receipt-model-projection-r1.json)
- SHA256 `77bb7df16ac93d57f1a33b4c67b52cddcaecaba6aca46a75d0d4ba9cfdb97d94`.

R4/R5의 실제 도달 핵심 상태 대조 R2는 두 `direct1` 실행에서 각각5,916상태와 동일한 상태 집합 hash를 기록했으나,
`r4-shared2`가120초에 exit124여서 전체 대조는 NOT VERIFIED·exit1이다.
[부분 대조·시간 제한 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-formal-agent-r5/projection-result-r2.json)을 보존한다.
전체 상태 대응과 R5의13설정·18속성·19도달·29변이, 시간 속성 음성 검사, 주 담당자 독립 검사와 소스/커밋 결합은 아직 완료하지 않았다.
온도637개와 이미지324개는 서로 다른 범위의 기존 회귀이며 합산하지 않는다. 이미지 필수 출력 상태·8.4–8.6·U06/U08/U09도 남는다.
제품 코드·Task Master 상태·운영 서버는 이번 대시보드 상태 갱신으로 변경하지 않았다.

그 뒤 R3 수집기는 모델·입력·Java120초 한도를 유지하고 SQLite 임시 I/O 위치만 바꿨다.
`direct1`은 기존 완주 결과를 재사용했고 `shared2`는 R4의122,972상태와 R5의114,924상태를 완주했다.
증명용 이력2필드만 제외한 핵심 상태는 각각114,924개로, 양방향 집합 차이가0이다.
이전 수집 실패·시간 초과를 포함한 누적 실행253.229초는 명시한600초 안이다.
주 담당자는 단순 상태 수 비교에 의존하지 않고 실제 DB 무결성·전체 hash 집합·양방향 차이·원문 로그·모델/제품 소스를 독립 대조했다.
[R5 표현과 상태 집합의 주 담당자 검토](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-r5-representation-root-review-r2.json)
SHA256은 `e70bf47363123eaaef074441c2ed24f1ffd7f9f8f42a16a13e09fafe49e1819a`다.
첫 검토 helper의 SQLite URI 연결 오류도 보존했다. 이 검토는 두 작은 조건의 대응과 별도 시간 속성 음성 로그 확인이며 전체 프로토콜 재실행은 아니다.
공식 R5 전체 matrix는 원래13설정과 모든 속성·도달성을 유지해 실행 중이다.

이미지의 실제 JPEG 성공/fact 복구대기 재현을 `test_image_production_integration.py`에 정식 회귀로 추가했다.
격리된 실제 worker와 임시 파일에서 JPEG 원본 hash·원래 취득ID·접수1/완료0/복구1까지 확인한 뒤
`image_persistence_outcomes` 누락으로 **1개 ERROR·1.345초·exit1**이었다.
[새 회귀의 원래 RED](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-required-output-native-red-r2/red.log)를 보존한다.
시험 파일 Ruff·diff 검사는 exit0이다. 이 새 시험은 아직 GREEN이 아니며 기존637개·324개 통과에 포함하지 않는다.
새 Lean 증거3파일의 원래 줄바꿈을 checkout 후에도 보존하도록 `.gitattributes` 규칙을 추가하고 `git check-attr`로 `text: unset`을 확인했다.
온도7개 제품 소스와 동결 모델은 그대로이며 Task Master의8.3/26·1·18 집계도 유지한다.

## 8.3 진행 — 이미지 두 출력의 상태 구성요소, 10개 검사 (2026-11-05)

`image_output_evidence.py`에 JPEG·fact의 현재 상태와 원래 결과의 증거 인계를 다루는 구성요소를 추가했다.
기존 image trace writer·append lock·wake를 사용하며 새 파일 worker나 JPEG/snapshot 사본·per-ID 영구 map을 만들지 않는다.
실제 접수 한 건당 두 필수 출력의6상태 합계를 각각1로 유지하고, 같은 segment token의 부분 결과/복구 결과를 각 sink의 revision에 대응시킨다.
이전 성공 ACK가 더 늦은 UNCERTAIN을COMMITTED로 바꾸지 않으며, 같은 JPEG의 재확인도 완료 수를 두 번 늘리지 않는다.
증거 append 거절 때는 원래 결과를 보유하고, 이전 결과가 이전되기 전에 다음 attempt를 시작하지 않는다.

새 구성요소의 첫 실행은6개 시험을 통과했지만 Mypy의 annotation2개가 실패했다.
추가 경계 검사에서는 복사한 이전 attempt가 다음 attempt를 변경할 수 있는 문제와,
이미 존재하는 JPEG를 재확인해도 metadata가 새 쓰기로 남는 문제를 실제로 재현했다(**2FAIL·0.032초·exit1**).
일반 copy는 같은 일회성 attempt를 반환하도록 하고, 재확인의 실제 결과는 갱신하되 동일 출력의 revision/완료 수는 유지하도록 수정했다.
원래 import 미구현·타입 오류·두 실패 로그는 각각 보존했다.

최종 독립 구성요소 시험은 **10개·0skip·1.032초·exit0**, Ruff2파일·직접 Mypy1파일은 exit0이다.
실제 trace 파일로 부분 JPEG/fact 복구·같은token·늦은ACK·다른run/세대/원본hash 거절·6상태·한도/재시도를 검사했다.
이는 합성 출력 식별과 실제 trace를 쓰는 구성요소 검사다. **실제 JPEG/fact worker 연결은 아직 미구현이며 native 상태 회귀는 계속 RED**다.
새 코드는 온도7개 동결 소스에서 import하지 않으며 해당 소스/모델3파일·사용자AGENTS·감사 원문·stash6개·사후 inventory24개는 그대로다.

- [구성요소 검사·현재 소스·원래 실패·범위와 남은 검증](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-component-r3/component-scope.json)
- SHA256 `cdb81defc6a7743db78efcce0a9532fa34298cf5a648e007b211333050705e6a`.

위험은 두 sink의 상태/소유권·원래 접수·재시도·늦은ACK·native source/종료 순서이므로 고위험이다.
실제 worker 연결, source/envelope/JPEG/fact hash와 scratch 예약, native 종료/설정 전환/재시작, metadata 메모리 관찰과
별도 작은 이미지 프로토콜의 형식 검사·변이·주 담당자 독립 검사가 끝나기 전 완료로 표시하지 않는다.
[실제 종료 순서 검토와 추가 연결 조건](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-required-output-integration-r2.md)은
수집 중지→native image stop→영속 출력 증거 마감의 순서와, 늦은 preparation을 조기에 거절하지 않는 조건을 정리했다.
온도 R5의 큰 두 조건은900초 계산 제한에 도달해 미검증이며, 동일 동결 모델의 남은 공식 검사와 최종 독립 검사도 남아 있다.
온도637개·이전 이미지324개·이번 구성요소10개를 합산하거나 최종 전체 검사로 표현하지 않는다.
8.3과 U04/U06/U08/U09는 계속 미완료다.

이번 구성요소의 합성 metadata 관찰도 별도로 수행했다. 실제 trace와 합성 파일 식별을 사용한0/1/256/2,000개 입력에서,
2,000개일 때 선택 객체 graph는 **8,748,551바이트**, tracemalloc의 ACK 전 증가분은 **10,621,175바이트**였다.
당시 trace 본문 잔량은1,758,013바이트로 기존2MiB 한도 안이며, ACK 후 receipt/trace 잔량은0·선택 graph는3,358바이트였다.
tracemalloc에는 trace encoding·파일 I/O·계측 자체 비용도 들어간다. 선택 graph는 trace writer/lock/wake를 제외하며
이는 실제 native owner의 RSS·전체 메모리 상한 증명·운영 성능 합격이 아니다.
[원시 metadata 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-metadata-r1/observation.json)
SHA256 `e3a095a1848ac9d1db822e3ccf53b6dbcc1dacb6b2d175c99b8e19ec3deb5d7a`, 실행 exit0이다.

온도 R5 공식 검사는 최종 **11/13설정·19/19도달·2,801,915상태**, 별도 **29/29변이 탐지**로 끝났다.
`shipped-small3`·`direct5`의 실제900초 timeout(exit124) 때문에 전체는 NOT VERIFIED다.
[R5 원래 최종 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-formal-agent-r5/results-r5.json)의
SHA256은 `e13aa9a00d5c68b3d3fee926b8b72a415951fab31dff5781c7068836a8c3ec16`이다.
child checker가 모두 terminal인 것을 확인한 뒤 주 담당자의 독립 최종 matrix를 새 결과 폴더에서 시작했다.
원래 동결 모델·13입력·18속성·19도달을 그대로 사용하며 계산 한도만 총10,800초/Java3,600초·8worker·heap최대6GiB로 명시했다.
이는 검증 도구의 실행 옵션이며 제품 코드·운영 budget이나 기존 실패 판정을 바꾸지 않는다.
[재검사 결정·원래 timeout·원문 hash·범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-root-replay-decision-r1.json)
SHA256 `b1f075b2d916613c38b1aaffe43590c49b692ab3e2a5a103ef371eb253123b4a`에 근거를 남겼다.
현재 실제 실행 핸들은84804, 결과 폴더는 `temperature-output-formal-root-r5-extended-r1`이며 진행 중이다.
완료된 프로세스를 다시 live로 취급하거나 관찰 대기만료를 이유로 재시작하지 않는다. 최종 matrix·변이·별도 LTL 음성 검산·실제 소스/커밋 결합은 아직 남는다.

## 8.3 진행 — 실제 JPEG/fact 출력 확인·내용 hash, 18개 검사 (2026-11-05)

`SpotImageCaptureWriter.write_capture`에 일시적인 `on_output` 관찰 지점을 추가했다.
JPEG를 실제 닫고 최종 파일의 종류·크기·식별을 확인한 시점과, fact를 닫고 확인한 시점에 각각 작은 결과를 전달한다.
기존 파일을 같은 원래 ID/내용으로 재사용한 경우는 `ALREADY_COMMITTED` 데이터 결과로 구분한다.
이는 파일 데이터의 확인이며 자기 trace가 확정되기 전의 최종 `COMMITTED`를 뜻하지 않는다.
관찰자는 상태만 갱신하며 trace I/O나 새 worker를 실행하지 않는다. 관찰자를 전달하지 않은 기존 호출은 새 출력 hash를 계산하지 않는다.

`image_output_content.py`는 기존 bounded canonical JSON 인코더를 재사용한다.
원래 envelope는 원본 JPEG bytes SHA256와 원래 ID·취득시각·source/link 필드·전체 고정 snapshot을 canonical JSON으로 연결한다.
JPEG 원본 bytes hash와, `SPOT_IMAGE_FACT_ROW_CONTENT_V1`·열 순서·최종 문자열 값 목록의 출력 hash는 별개다.
전체 JSON/CSV 사본을 만들지 않으며 fact hash 전에 실제 scratch 예약을 얻는다.
이번 source/row wrapper의 큰 escape 입력에서도 추적된 임시 할당262,144바이트 이하와 독립 canonical hash 일치를 확인했다.
이 수치는 해당 helper 입력 검사이며 실제 native pool/RSS 상한 증명은 아니다.

처음 writer에는 출력별 관찰 인자가 없어 **5개 중3ERROR·0.046초·exit1**이었다.
연결 뒤 JPEG 성공/fact만 OSError·같은 ID 재확인·짧은 JPEG 임시 쓰기를 실제 파일로 검사했다.
추가한 hash 도중 fact 교체 시험은 이전 파일의 성공 확인을 그대로 내보내는 것을 재현했다(**1FAIL·0.058초·exit1**).
hash 이후 파일 식별을 다시 대조하고 달라지거나 확인 불가하면 기존 manual-recovery latch를 유지하며 fact 성공 확인을 막도록 수정했다.
시험은 교체 전 실제 fact를 별도 임시 파일로 보존한 것도 확인한다. 원래 실패 로그는 그대로 보존했다.

최종 관련 두 모듈은 **18개·0skip·1.630초·exit0**이다.
현재 제품3파일은 직전16개 실행 때 Mypy3파일·Ruff5파일 exit0으로 검사한 소스와 같으며,
그 뒤 추가한 시험 파일은 Ruff exit0으로 확인했다. 불변 검사를 이유 없이 반복하지 않았다.
넓은 이미지/수명8모듈은 앞선 소스에서 **340개·121.052초·exit1**, 알려진 native 상태 미연결 `image_persistence_outcomes`의 **ERROR1개**였다.
이를 전체 통과로 표시하지 않는다. 그 실행은 후속 callback hash 교체 guard 전 소스이며,
최신18개는 해당 guard와 source/row wrapper 및 metadata 구성요소의 현재 검증이다. 수치를 합산하지 않는다.

- [현재 소스·18개 검사·기존340개 실행·원래 실패·AST 대응·범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-data-receipt-r3/data-receipt-scope.json)
- SHA256 `79c22beb2566934f999435a2bf701e796cd6b7a28d84addb102547de03b1e1ba`.

공유 temperature storage probe의 AST는 그대로다. 전체 writer 모듈도 새 선택 관찰 지점·그 보조 함수/순수 hash import와
이미 검증한 JPEG short-write guard만 되돌리면 HEAD의 AST와 같음을 확인했다.
온도7개·동결 모델3개 소스는 그대로이며 root 온도 최종 matrix는 실제 handle84804에서 계속 실행 중이다.
**아직 실제 image queue/worker/recorder가 이 관찰 지점을 사용하지 않는다.** 따라서 상태 API 회귀는 여전히 미완료다.
다음에는 원래 event capability·두 sink의 상태·자기 trace ACK를 연결하고, source/fact hash scratch가
snapshot 없는 입력과 가득 찬128MiB pool에서도 원래 예약에 포함되는지 검증해야 한다.
정상 종료/늦은 preparation·native source 수명, 별도 이미지 형식 모델/변이/주 담당자 독립 검사와
실제 소스/커밋 결합 전까지8.3을 완료로 표시하지 않는다. 서버·VM·배포·전체health·전체 백업은 실행하지 않았다.

## 8.3 진행 — JPEG 교체 경계·20개 및 110개 검사 (2026-11-05)

새 출력 관찰 경계에서 두 가지 실제 파일 교체를 재현했다. 새 JPEG의 임시 파일을 닫고 이름 변경한 직후,
또는 기존 JPEG의 전체 내용 검증 직후에 같은 크기의 다른 파일이 놓이면 원래 내용의 성공 확인이 나갔다.
최초 두 시험은 **2FAIL·0.101초·exit1**이며 원래 JPEG와 실패 로그는 보존했다.
선택 관찰자를 사용하는 호출에서 원래 파일 식별을 유지하고 최종 닫힌 파일과 다시 대조하도록 수정했다.
교체된 파일은 원래 payload hash의 성공 확인을 받지 못하고, 새 fact도 추가하지 않는다.
관찰자를 쓰지 않는 기존 경로에는 추가 파일 확인이나 출력 hash를 넣지 않았다.

최종 두 관련 모듈은 **20개·0skip·1.600초·exit0**이다. 저장 파일 검증·보존·종료까지 포함한 별도 다섯 모듈은
**110개·0skip·28.119초·exit0**이다. 두 실행은 중첩되므로 합산하지 않는다. Ruff5파일·Mypy3제품 파일은 각각 exit0이며,
실행 전후 소스와 온도7개·동결 모델3개의 hash가 그대로임을 대조했다. 공유 storage probe의 AST도 HEAD와 같다.
이 결과는 현재 writer 관찰 지점과 독립 metadata 구성요소의 검사이며, 실제 driver의 두 출력 상태 미연결 회귀는 여전히 남는다.
이전340개 실행의 ERROR나 원래 JPEG/fact 교체 실패를 통과로 재작성하지 않는다.

- [현재 소스·20/110개 범위·명령/로그·원래 실패·남은 작업](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-data-writer-regression-r4/data-receipt-scope.json)
- SHA256 `02bc31906afc9356fb1b3d2a57ce2373442513ec42fa289a34b7eaba4ab90ec9`.

이번 파일 식별 guard는 동기적인 실제 파일 대조이며 새 큐·스레드·소유권 이전·종료 전이를 추가하지 않는다.
파일 교체는 native 재현으로 확인했고 형식 모델의 파일시스템 증명으로 표현하지 않는다.
전체 이미지 인계는 계속 고위험이며 실제 연결·scratch 예약·종료 순서·별도 형식 검증과 소스/커밋 결합 전까지 미완료다.

온도 독립 최종 검사에서 `shipped-small3`는 실제 **3,600초 timeout·exit124**로 끝났다.
마지막 출력은30,846,875개 distinct 상태와1,241,984개 미처리 queue이며, 전체 탐색·최종 LTL 완료를 뜻하지 않는다.
원래13조건 검사 handle84804는 다음 `direct5`를 계속 실행 중이다. 재시작하거나 계산 한도를 자동 연장하지 않았다.
이미 종료된 `shipped-small3`의 완료 checkpoint를 나중에 검증된 방식으로 이어갈 수 있는지 조사 중이다.
현재 Java가 이 디렉터리를 쓰지 않는 것을 확인한 뒤 필요한277파일·10,029,080,114바이트를 동일 WSL 파일시스템의
하드링크로 보존했다. 새 본문 사본은0개이며 운영 데이터 백업이 아니다. helper가 정리해도 계산 상태를 잃지 않도록 한 보존이다.
[보존 원본·파일 목록·식별·제한](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-checkpoint-preserved-r1.json)의
상태는 `RECOVERY NOT VERIFIED`다. pinned TLC의 liveness graph가 checkpoint 뒤의 tail을 읽을 수 있어,
독립 쓰기 작업본의 경계 정리와 양성/음성 복구 검사가 끝나기 전에는 재사용하지 않는다. 보존을 검증 통과로 처리하지 않는다.

## 8.3 진행 — 이미지 접수·실제 출력 인계 26개 검사 (2026-11-05)

선택 출력 관찰자를 실제 JPEG/fact writer와 bounded trace publisher에 함께 연결한 두 임시 파일 시험을 추가했다.
첫 시험은 JPEG 성공·fact만 OSError·metadata 게시 거절·같은 결과 재게시·같은 취득 ID의 데이터 복구를 순서대로 검사한다.
metadata만 재시도할 때 `write_capture`가 다시 호출되면 실패하도록 하고, 원래 JPEG의 inode/크기/mtime가 유지되는지 확인했다.
최종 JPEG1개·fact행1개와 trace의 원래 ID·세대·목적지·source hash·각 실제 내용 hash를 독립 대조했다.
두 번째는 실제 취득 ID2개의 JPEG/fact를 같은 trace 세그먼트로 게시한 뒤 한 번 ACK한다.
출력은 sink마다2개씩 COMMITTED이며 실제 JPEG2개·fact행2개가 각 원래 ID/hash와 대응한다.

첫 통합 실행의21개 중1ERROR는 시험 writer의 할당 전 세대값0을 사용한 구성 오류였다.
실제 세대 할당을 적용한 다음 실행의1FAIL은 세그먼트 헤더2개를 출력 결과 개수에 넣은 시험 오류였다.
양의 세대 guard는 유지했고, 실제 trace의 헤더2개와 출력 결과2개를 각각 확인하도록 고쳤다. 두 원래 로그는 보존했다.
이는 제품 결함 두 개를 고쳤다는 뜻이 아니다. 이후 한 인계 시험을 포함한21개 통과 뒤 두 ID의 동시 ACK 시험을 추가했다.

최종 관련 두 모듈은 **22개·0skip·1.795초·exit0**, 변경한 시험의 Ruff는 exit0이다.
제품3개는 직전 Mypy/Ruff 및110개 회귀의 소스와 같아 해당 불변 검사를 다시 실행하지 않았다.
검사 전후 source hash, 온도7개·모델3개, AGENTS/감사 원본/Task Master/stash6개/개발 자료24개를 대조했다.
22개와 이전110개는 중첩된 별도 실행이며 합산하지 않는다.

- [현재 소스·실제 인계 22개·명령/원시 로그·시험 오류·남은 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-real-handover-r4/handover-scope.json)
- SHA256 `20fcfbd411a013e057744345aa432b5dd41151f919011877c565f4cc5bde1322`.

추가로 실제 경로를 검토해 snapshot 없는 취득의 기존 decode demand는0이고, 현재 writer의 hash 예약 reason은
기존 decode 여유를 빌리지 못함을 확인했다. `image_output_decode_requirement(T)`를 **2*T+204,828**로 추가했다.
현재 decoder의 실제 guard는 retained<=2*T이므로 retained<=T라는 더 강한 가정을 사용하지 않는다.
최대 retained가 남아도 hash scratch204,828바이트가 별도로 남도록 한 순수 산식이며, 실제 큐 예약 연결은 아직 하지 않았다.
한 worker의 unfinished demand 중 최댓값을 한 번 예약하는 기존 pool 구조에 연결할 계획이지 각 queued JPEG마다 이 공간을 더하는 계약은 아니다.
추가 경계 입력은 T=0/1/H±1/1MiB/2^63과 retained0/T/2T이며 실제 큰 본문은 할당하지 않았다.
이후 최종 관련 검사는 **23개·0skip·1.681초·exit0**, 변경 helper1파일 Mypy·변경2파일 Ruff는 각각 exit0이다.
나머지 제품2파일과 기존 hash 함수의 원문은 이전 검사와 같음을 대조했다. 앞선22개·110개 실행과 합산하지 않는다.

- [현재23개·새 산식·원래 인계·소스 대조·미연결 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-hash-capacity-r1/hash-capacity-scope.json)
- SHA256 `4aa1567f987edd695a126a35e52febb5bdcfff806ab713015dcdeb607507927f`.

산식은 새 `ImageOutputHashCapacity` Lean target으로 준비 중이며 **NOT VERIFIED**다.
canonical 온도 matrix가 terminal이 된 뒤 readiness/freeze/proof/mutation·주 담당자 독립 검사와 실제 입력 대조를 수행한다.
기존 Lean 전체 검사 결과는 이 새 미완성 target을 포함한 결과로 확대하지 않는다.

이번에는 시험 연결을 보완했으며 실제 driver/queue/recorder/API 연결을 구현한 것은 아니다.
그 native 상태 회귀, 실제 hash scratch 예약·source 수명·늦은 preparation/정상 종료와 이미지 형식 검증은 계속 미완료다.
온도 canonical 최종 matrix도 같은 handle84804에서 계속 실행 중이며, 보존 checkpoint 복구는 NOT VERIFIED다.
읽기 조사에서 확인한 graph tail·실제8192-entry queue pool 경계를 다루는 유한 복구 시험 실행기는 별도 준비 중이다.
canonical 검사가 종료되기 전에 새 TLC/Lean 실행·실제 checkpoint 복구·cache 변경을 시작하지 않는다.
별도 제한 감시기 handle12593은 `direct5`의 PID1273·모델/cfg/FP116/원래seed를 확인하고 종료를 기다린다.
최대2,400초 관찰하며 실제 exit124·원래 Java 종료·old fd 부재·완료 checkpoint를 확인한 경우에만 필요한 파일을 하드링크로 보존한다.
성공이면 보존하지 않으며 원래 검사·설정·시간 한도는 바꾸지 않는다. 아직 WAITING이므로 보존 완료나 복구 통과로 보고하지 않는다.

이어서 `ImageOutputPublisher.accept`에 실제 큐 게시와 두 sink의 접수 의무를 같은 출력 lock 안에서 처리하는 선택 인자를 추가했다.
동기 callback은 Queue.put_nowait처럼 한 번 게시하거나 이전 전에 예외를 내야 하며 게시기를 다시 호출하지 않는다.
callback은 보유하지 않는다. 큐 거절 때 accepted/출력 수를 늘리지 않고, fail/seal이 성공한 게시와 count 갱신 사이에 끼지 못한다.
실제 queue.Full·실패 후 게시 금지·중복 게시 금지와 barrier를 둔 두 thread의 실패 경쟁을 검사했다.
처음 새 동작이 없을 때 **3개·2ERROR/1FAIL·1.022초·exit1**이었다. 이는 기존 native 경로의 경쟁을 재현했다는 주장이 아니라
새 원자 접수 동작의 미구현 RED다. 구현 뒤 관련 두 모듈은 **26개·0skip·1.644초·exit0**,
변경 publisher1파일 Mypy·변경2파일 Ruff는 각각 exit0이다. 원래 실패를 보존했다.
hash helper/writer·온도7개/모델3개는 그대로이며, 실제 driver가 새 접수 동작을 호출하도록 연결하는 일은 아직 남는다.

- [현재26개·큐 거절/동시성·원문 소스/로그·남은 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-atomic-admission-green-r1/admission-scope.json)
- SHA256 `9ef7a668ada17e494623c3b3c6b488802b1c7d6d08025895122169f98d0035cd`.

## 8.3 진행 — 공유 기록기 217개 검사·대시보드 최신 연동 (2026-11-05)

Task Master 원본은 **45개 중 완료26·진행1·대기18**, 현재 **U04 / 8.3**이다. U05는 완료 상태다.
개발 현황 대시보드는 `.taskmaster/tasks/tasks.json`과 이 수행 기록·미완료 목록·Git 상태를 5초마다 읽는다.
주소는 **http://127.0.0.1:8766/** 이며, 사용자 바탕화면의 `SmartFactory 개발 진행현황` 바로가기로 다시 열 수 있다.
작업별 선행 조건·완료 조건·검증 범위와 미검증 사항을 표시하며 대시보드가 Task Master의 상태를 변경하지는 않는다.

공유 기록기에 온도1출력과 이미지의 JPEG/fact2출력을 연결했다. 실제 이미지 기록기 시험에서 취득1건의 두 출력이
각각 확정돼야 종료가 완료되며, source가 열려 있거나 한 출력이 복구 대기이면 완료되지 않음을 확인했다.
최종 관련7모듈은 **217개·0skip·127.141초·exit0**이고 F01 원본 시험도 포함했다. Ruff3파일·Mypy2파일은 exit0이다.
원래 미구현 실패와 로그를 보존했다. 온도 기본 경로의 제어 AST 대응은 별도 대조했지만 구현 전체의 형식 증명으로 확대하지 않는다.
이217개는 실제 이미지 driver/API의 미구현 회귀나 전체health를 포함하지 않으며 이전 검사 수와 합산하지 않는다.

앞선 ‘온도 matrix 실행 중’ 서술은 당시 상태다. 주 담당자의 동일13조건 독립 검사는 종료됐으며 **11/13조건·19/19도달·29/29변이**를 확인했다.
별도 시간 속성 오류2개도 탐지했지만 큰 두 정상 조건은 각각3,600초 timeout으로 **NOT VERIFIED**다.
원래 실패와 두 checkpoint를 보존했으며 실제 복구 성공을 주장하지 않는다. 작은 복구 시험R1도 baseline 시간 초과로 미검증이고,
R2는 준비·컴파일만 완료한 **PREPARED_NOT_EXECUTED** 상태다. 이미지 hash 산식의 제한된 증명·입력 대조는 실제 pool 예약과 별개다.

- [온도 독립 검사 종료 결과와 미검증 두 조건](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-output-formal-root-r5-extended-r1/root-formal-scope-r4.json)
- [온도 기본 경로의 AST 대응 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/shared-output-recorder-temperature-projection-r1.json)
- [hash 산식과 실제 식의 조건부 입력 대조·미연결 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-hash-capacity-formal-root-r1/native-vectors.json)

다음은 이미지의 실제 source/event/queue/worker/정상 종료/늦은 preparation/API 연결과 hash scratch 예약 검증이다.
이미지 형식 프로토콜과 현재 소스·커밋 결합, U04의8.4–8.6·U06·U08·U09도 남는다. 8.3은 계속 진행 중이다.
최신 회귀의 소스·명령·전체 로그·hash·구체적 범위는 아래 기록으로 연결한다. 일부 통과가 전체 단계 완료를 뜻하지 않는다.

- [공유 기록기 최신217개·F01·정적 검사·남은 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-recorder-regression-r1/verification-image-output-recorder-native-r1.json)
- SHA256 `eb291a81f12cd62adf1b8fcaa746f75d48488d9578f6a56406fbaa99eae846c6`.

## 8.3 진행 — 이미지 실제 출력 경로 539개 검사 (2026-11-05)

실제 이미지 처리 경로가 원래 취득의 두 필수 출력인 JPEG와 이미지 fact를 추적하도록 연결했다.
큐 게시와 두 출력 접수 의무는 같은 원래 capability로 결합하며, source·설정 세대·목적지·내용 hash를 다음 실행에서 빌리지 않는다.
JPEG 저장 성공과 fact 복구 대기는 각각 표시된다. metadata 거절은 데이터 재쓰기 없이 같은 결과만 재시도하며,
이 구간에서 원래 본문 event의 참조와 payload 예약이 반환됐음을 약한 참조와 실제 native 상태로 확인했다.

정상 종료는 실제 파일 처리 owner의 중지·retention 정리를 거친 뒤 해당 기록기를 닫도록 연결했다.
부분 시작 실패 시 실제 owner가 생성되는 순서를 유지했고, 종료된 이전 publisher를 직접 legacy helper가 빌리지 않게 했다.
정상 재시작은 새 scope를 사용하며 이전 trace 원문은 바꾸지 않는다. writer 초기화 오류 뒤에는 한 취득이 두 실제 native source 구간을 지나
동일 ID의 JPEG/fact 한 개씩으로 복구된다. 과거 초기화 실패나 retry 이력은 정상 종료로 지우지 않는다.

독립 검토에서 두 추가 경계를 실제 실패로 재현·수정했다. metadata 게시 예외 또는 helper 진입 전 BaseException 때 미전달 결과가
사라지는 **2FAIL·0.199초·exit1**은, 데이터 본문 없는 원래 결과 한 건을 기존 native owner의 고정 슬롯에 보존하도록 고쳤다.
또한 접수 뒤 데이터 시도 전에 원래 trace thread가 실패하면 본문/예약/task가 버려지는 **1FAIL·0.185초·exit1**을 재현했다.
이 경우 원래 event와 예약·미완료 task를 기존 recovery 슬롯에 유지하고 수동 복구 상태로 남긴다. 자동 재시작이나 새 접수로 덮지 않는다.
Thread.start 실패 때도 이미 큐에 접수된 사실을 취소하지 않으며 원래 본문과 실패한 publisher를 보존한다.

hash 수요는 같은 단일 worker pool의 최대 미완료 수요로 예약한다. 실제128MiB가 점유된 hash 단계에서 snapshot 없는 입력의 scratch가
원래 예약을 빌리는 것을 확인했다. 별도 CSV 직렬화 공간을 줄인 시험이 아니며, 첫 시험 배치 오류 로그도 보존했다.
Unicode·NUL·확장 필드를 포함한 원래 envelope와 실제 닫힌 fact 행의 hash는 별도 stdlib canonical 계산과 대조했다.
이 결과는 실제 선택 구간의 예약 검사이며 전체 RSS 상한 증명이 아니다.

최종 관련12모듈은 **539개·0skip·251.835초·exit0**, F01 포함이다. Ruff2파일과 프로젝트 Mypy14소스는 각각 exit0이다.
실행 전후 및 현재 소스 hash, F01 원문, AGENTS·감사 원본·Task Master·stash6개·사후 inventory의 개발 자료24개를 대조했다.
사후 inventory는 비격리 시험 사고 이전 보존 증거로 확대하지 않는다. 첫 넓은 회귀532개의5FAIL/15ERROR,
원래 결함 재현과 중간535/538개 실행을 모두 보존한다. 중첩된 시험 수를 합산하지 않는다.

복구 도구의 작은R3 시험도 주 담당자가 실행·원시 로그/원본 hash로 검산했다. 정상65536상태는 재개 전후 exit0,
의도적 오류 두 사례32768상태는 각각 같은 시간 속성 위반(exit13)으로 끝났다.8개 worker·두 graph·실제8192-entry pool,
독립 prefix 사본·원본 불변과 손상 queue 검출을 확인했다. R1 timeout과 R2 임시 파일 관찰 오류는 보존한다.
이는 도구의 제한된 복구 동작 검증이며 원래 온도 대형 두 조건은 여전히 **NOT VERIFIED**다.
실제 보존 checkpoint의 prefix 작업 사본·용량/FD·원래 소스 결합을 확인하는 실행기는 준비 중이고 실제 복구는 아직 실행하지 않았다.

- [작은 복구 도구의 주 담당자 검산과 적용 한계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-checkpoint-toy-root-scope-r1.json)
- SHA256 `c21e737b08f1a4e47e6b3c94706a5c1ac438db10c95c8d1383ced5dd39269fad`.
- [hash 산식의 Lean 전체/변이·제한된 실제 식 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-hash-capacity-formal-root-r1/root-math-scope-r1.json)

**8.3은 계속 진행 중이다.** 이미지 별도 형식 모델은 현재 소스에 맞춰 준비 중이며 아직 검사하지 않았다.
온도 원래 큰 두 조건, 현재 소스의 모델 대응·최종 독립 검사·소스/커밋 결합이 남는다.
U04의8.4–8.6·U06·U08·U09도 미완료다. 서버·VM·전체health·설치본·배포·전체 백업은 이번 실행 범위에 포함하지 않았다.

- [최신539개·실제 경로·F01·정적 검사·원래 실패·소스 결합](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-native-integration-r4/verification-image-native-output-integration-r4.json)
- SHA256 `ee50c4a985090a7572f6f1e0f1ace60e426d9e4c524e4f7eb8aedaf9e1a8c924`.

## 8.3 진행 — 기존 이미지 초기화 경로 보완·540개 검사 (2026-11-05)

실제 시작 호출부를 다시 대조해 CSV 설명 파일의 준비가 이미지 초기화 스레드를 먼저 만들 수 있음을 확인했다.
이 초기화만 진행 중인 스레드를 이전 수집 실행의 미종료로 오인하면 공식 수집 시작이 거절됐다.
실제 호출과 초기화 대기를 둔 새 검사에서 **1ERROR·0.040초·exit1**로 재현했다.
초기화만 진행 중인 동일 owner에 새 실행의 원래 source를 연결하도록 고쳤다. 초기화 I/O를 기다리거나
두 번째 worker를 만들지 않으며, 이미 source가 있거나 종료·실패·미처리 자료가 있는 owner의 교체 금지는 유지한다.
원래 source는 해당 owner의 정리 후 닫는다. 수정 후 같은 검사는 **1개·2.083초·exit0**이었다.

최종 관련12모듈은 **540개·0skip·252.972초·exit0**, F01 포함이다. Ruff2파일·프로젝트 Mypy14소스도 exit0이다.
실행 전후와 현재 소스23개의 hash, F01 원문, AGENTS·감사 원본·Task Master·stash6개·사후 inventory의 개발 자료24개를 검산했다.
앞선539개 등은 변경 전 별도 실행으로 보존하며 합산하지 않는다. 새 실패 재현도 원문 그대로 보존했다.
이 결과는 관련 native 경로의 회귀 검사이며, **8.3 완료·전체health·설치본 검증은 아니다.**

개발 진행 현황 대시보드는 최신540개 검증 기록과 이 문서를 연결한다. U05 완료와 U04 8.3 진행 중,
전체45개 중 완료26·진행1·대기18이라는 Task Master 상태는 변경하지 않았다.
원래 온도 대형 두 조건의 복구 실행기는 준비·읽기 전용 사전 검사까지 통과했지만 실제 복구는 실행하지 않았다.
이미지 형식 모델은 이 초기화 경로를 반영하는 준비 단계이며 아직 검사하지 않았다.
형식 검사·현재 소스 대응·소스/커밋 결합과 U04의8.4–8.6·U06·U08·U09가 남는다.

- [최신540개·기존 초기화 경로·F01·원래 실패·소스 결합](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-native-integration-r5/verification-image-native-output-integration-r5.json)
- SHA256 `6b1f6dbad672b3bfbc38d6491876ab19680bc609fd0a526a7e91d3cd69ed843c`.

## 8.3 진행 — 온도 미완료 두 조건의 보존 상태 재개 (2026-11-05)

주 담당자가 실제 복구 실행기 전체, 읽기 전용 FD 관찰기, 동결 입력 묶음, 작은 복구 도구의 실제 결과와
분류·종료 처리15개 검사 원문/exit를 검토했다. 현재 메모리·WSL/실제 C: 여유 공간도 확인한 뒤
두 원래 조건을 순서대로 재개하는 실행을 시작했다. 입력·속성·원래 모델3개와 이전 소스7개는 바꾸지 않았다.
원래3600초/900초 timeout은 그대로 보존하며, 새 시도의 전체 예산은21600초다.
첫 조건은 복사600·복구/최종LTL7200·사후 검산600초, 두 번째는600·10800·600초로 제한한다.
첫 조건의 최종 검사와 사후 원본 검산이 통과해야만 두 번째를 시작한다. 자동 재시작·시간 연장은 없다.

첫 `shipped-small3` 조건은 독립 작업 사본273개/5,293,563,704bytes를 만들고 재독 해시를 대조했다.
보존 checkpoint에서16,327,498상태와 대기2052812건의 재구성을 확인했고, 같은 실행의 Java PID446이
원래 FP17·seed·worker8·최종LTL 설정으로 탐색 중임을 `/proc`의 실제 명령과 로그로 확인했다.
이는 중간 상태의 재구성·검사 진행 확인이다. **전체 탐색·최종LTL·사후 검산의 완료나 PASS가 아니다.**
상태 수는 모델이 다루는 조합 수이며 실제 센서 측정 건수와 다르다. 현재 제품 소스와의 동등성도 주장하지 않는다.

- [주 담당자 검토·새 실행 한도·원본 보호 결정](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-recovery-root-execution-decision-r1.json)
- [실제 검사 프로세스와 로그의 시점 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-recovery-root-live-observation-r1.json)

이미지 형식 모델은 주 담당자 검토에서 빠진 FIFO/복구 우선순위·오류 후 처리 순서와 접수 직후 source 등록 실패 반환을 보완했다.
기존29조건·27도달·18불변식·4시간 속성을 보존했고 현재 준비본은30조건·33도달·21불변식·4시간 속성·37의도적 오류다.
이전 속성 정의·입력 행·변이 원문 보존과 native-r5 소스23개의 현재 바이트 일치를 주 담당자가 별도 대조했다.
예산 실행기·모델·소스·도구의 최종 식별값도 동결했으나 **텍스트/소스 검토일 뿐 형식 검사 통과가 아니다.**
온도 검사와 무거운 모델 검사를 겹치지 않으며 실제 이미지 형식 검사는 아직 실행하지 않았다.
- [이미지 준비본의 주 담당자 범위·보존 검토](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r1/root-preparation-review.json)

CSV 범위는 기존 전용 근거를 현재 소스에 다시 대조했다. repository·상태 helper·시험·벡터·Lean3개를 포함한8파일의
현재 바이트와98c1b3ef 커밋 blob을 확인했고, 원래227개 실행의 전체 로그 hash/exit0·두 필수 동작의 실제 통과 로그를 읽었다.
v1 성공/v2 복구 대기는 전체 성공이 아니며, 이미 쓴 자료는 trace 증거 재시도 때 다시 쓰지 않는다.
이 점검은 새227개 재실행이 아니고, 원래227개와 후속2개는 중첩된 별도 실행이다. 최신540개와 합산하지 않는다.
현재 온도/이미지 driver 등 바뀐 의존성과 전체 앱의 검증까지 재사용으로 확장하지 않으며 최종 U08 검사는 그대로 남긴다.
- [CSV 기존 근거의 현재8파일·커밋·원문 로그 재사용 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/csv-current-state-reuse-review-r1.json)

첫 온도 조건의 탐색은06:19:05에36,202,260상태·남은queue0으로 끝났고, 같은 PID446에서
**두 분기의 최종 시간 속성 검사**가 진행 중임을 실제 프로세스와 로그로 확인했다. 도구의 메모리 여유 부족 경고도 보존한다.
이는 최종 검사의 성공이나 전체 조건 PASS가 아니다. 기존 예산·heap을 실행 중에 바꾸거나 검사를 재시작하지 않았다.
- [실제 queue0·최종 시간 속성 검사 시작/미완료를 파싱한 시점 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-recovery-root-ltl-live-observation-r2.json)

8.3과 전체 U04는 계속 진행 중이고, 관련 native 최신540개·0skip·exit0의 범위 근거는 직전 항목을 따른다.

## 8.3 진행 — 온도 동일13조건 중12조건 확인·이미지 문법 검사 (2026-11-05)

`shipped-small3`의 같은 원래 입력을 보존 checkpoint에서 재개한 실행이 **exit0**으로 끝났다.
36,202,260상태·남은queue0, 두 분기의 최종 시간 속성 검사 완료를 전체 원시 로그에서 확인했다.
복구 실행은33분58초이며 처음부터 전체 탐색한 시간으로 표현하지 않는다. 메모리 경고 뒤에도 최종 검사는03분41초에 완료됐고
시간 속성 위반·OOM·I/O 오류는 없었다. fingerprint 충돌 확률의 도구 추정값도 원문과 범위 영수증에 보존한다.

주 담당자가 명령·원래 cfg/model·전후 source 결합·기록된3회 FD 관찰을 대조했다. 원본의 필요한273파일/
5,293,563,704bytes를 별도로 다시 읽어 복사 영수증의 hash와 일치함을 확인했고 원본 identity도 그대로였다.
이 근거는 **이전 동결 소스7개와 작은 유한 모델의 해당 조건**에 한정된다. 현재 달라진2파일의 전체 동등성이나 실제 제품 전체의 증명이 아니다.

앞서 통과한11조건의 cfg·원시 로그·완료 수를 다시 읽고, 같은 원래13조건 중 **12조건의 완료 근거**를 확인했다.
조건별 상태 수의 합은39,004,175이며 전역 고유 상태 수나 실제 센서 실행 횟수가 아니다.
원래 matrix의exit1·900/3600초 timeout과 당시11/13 기록은 재작성하지 않았다. 새13조건 전체 성공 명령을 실행했다고 주장하지 않는다.
19도달·29변이의 기존 동일 모델 근거도 그대로 재사용한다. 남은 `direct5`는 첫 조건의 사후 검산 성공 뒤 같은 실행기에서 재개됐고
실제 Java PID961이 탐색 중임을 확인했다. 해당 조건은 아직 미검증이다.

- [첫 재개 조건의 원시 로그·최종 시간 속성·원본 prefix 재해시 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-recovered-shipped-root-scope-r1.json)
- SHA256 `dfb9915feb1db467623cbefb253004784867af3efad793cea52c9d4c816b565f`.
- [같은13조건의 선택된 완료 근거12개·기존 timeout 보존·남은 조건](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-positive-progress-root-r1.json)
- SHA256 `274d562b458d1a2bff0a5a7251aea81ff905d0c1a1a069b3a758ce7b47907477`.

이미지 모델은 별도 작은 SANY 문법/이름 검사만 수행했다. 원본은 semantic 오류 없이 통과했고,
별도 사본의 정의되지 않은 operator 오류1개는 출력에서 검출했다. 두 SANY 호출 모두 실제CLI exit0이므로
종료 코드만으로 판단하지 않고 `Unknown operator`/오류 개수와 정상 원문의 무오류 출력을 직접 대조했다.
실행기 전체는exit0·0.903초, 호출별 heap512MiB/한도30초였으며 임시 모듈 경로도 각각 격리했다.
원래 모델·현재 소스·도구 식별값은 그대로다. **TLC의30조건·33도달·21불변식/4시간 속성·37변이는 아직 실행하지 않았다.**

- [이미지 원본과 오류 사본의 실제 문법 검사 범위·원문 로그 hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r1/sany-r1/result.json)

현재 온도 소스와 이전 모델의 대응도 정리했다.7개 구성요소 중5개 파일은 같은 바이트이며, 공유 기록기의 온도1출력
특수화는 기존의 명시적 AST 대조 범위와 같은 소스다. driver는 기존 정의199개·기존 전역 binding이 그대로이고,
변경13개 정의·추가3개 정의/2개 전역·추가 import로 전체 module 차이를 빠짐없이 설명했다.
온도 모델의 기존 driver 핵심 범위는 그대로이며, 원래 온도 재시작 차단4조건·생성/시작과 poll의 순서,
온도 close까지의 stop prefix와 온도 evidence까지의 상태 prefix도 직접 대조했다. 추가된 이미지 종료 조건은 기존 완료 조건에 더해진다.
기존540개 실행 중 실제 동시 시작·부분 시작 정리·온도 종료/CSV 마감 성공과 timeout·이미지 초기화 인계의4개 원시 통과 기록을 재사용했다.
이는 해당 소스/행동 대응과 온도1 특수화의 검토이며 compiler 증명·전체 bisimulation·전체 앱 동등성 또는 새 검사 실행이 아니다.
이미지 전체 모델 검사와 최종 source/header/index/commit 결합은 계속 남긴다.
- [현재 온도 소스 대응·공통 수명 변경·기존 native4조건의 정확한 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/current-temperature-source-correspondence-r1.json)
- SHA256 `debb278dbe8aa3b6925efcdbbca6571eca04361c1eb65b1e85698b9d5557868c`.

8.3은 계속 진행 중이다. 남은 온도 조건, 이미지 전체 모델 검사, 현재 소스 대응·커밋 결합과
U04의8.4–8.6·U06·U08·U09를 완료한 것으로 올리지 않았다. 서버·VM·설치본·전체health·배포·전체 백업은 실행하지 않았다.

## 8.3 진행 — 이미지 오류 사본37개의 검사 입력 확인 (2026-11-05)

온도 `direct5`는 기존 실행기와 Java PID961에서 계속 탐색 중임을 실제 `/proc` 명령과 진행 로그로 확인했다.
관찰 시간이 끝났다는 이유로 재시작하지 않았고 모델·입력·기존 계산 한도는 그대로다. 이 조건의 최종 판정은 아직 미검증이다.

그동안 이미지 모델의 의도적 오류37개를 설치된 도구의 순수 변환 함수로 별도 사본에 적용하고,
각 사본에 SANY 문법·이름 검사를 순차 실행했다.37개 모두 실제 exit0·semantic 오류 없음이며 전체16.090초였다.
각 호출 heap512MiB·최대10초/정리5초, 전체180초 한도와 사본별 임시 모듈 폴더를 사용했다.
주 담당자가37개 원시 로그와 사본을 다시 읽어 기록 hash·정확한 변환 내용·`tla2sany.SANY` 실행을 대조했고,
모델·제품 소스·도구를 포함한 기존 동결32파일 등 식별값도 그대로였다.
**이는37개가 유효한 검사 입력이라는 결과다. 오류37개를 검출했다는 뜻이나 TLC 상태·시간 속성·도달 검사 통과가 아니다.**
원본/정의되지 않은 operator 사본의 이전 대조처럼 SANY의 exit0만으로 오류 없음을 판단하지 않았다.

- [37개 사본의 실제 문법 검사·명령·원시 로그 식별값](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r1/mutation-syntax-r1/result.json)
- SHA256 `7b80cf8bd2865cd04d2f5d021deee0fd53b001962defdc78bc31e472bcf54e59`.
- [주 담당자의 전체 사본·로그 재독 검산 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r1/mutation-syntax-r1/root-audit.json)

개발 현황 HTML은 Task Master·수행 기록·현재 Git·검산된 범위 근거와 연결했다.
기록 당시 미완료와 현재 다음 조치를 구분하도록 표시를 보완한 최종 상태에서
`npm run taskmaster:dashboard:test`9/9 및 `npm run taskmaster:dashboard:ui`를 exit0으로 확인했다.
실제1540px/390px 화면·5초 갱신·검색/필터·상세·연결 실패/복구를 확인했고 Task Master 원본 hash는 그대로다.
이는 개발용 읽기 전용 도구의 검증이며 제품540개 회귀 또는 U04 완료로 합산하지 않는다.
- [최종 대시보드 브라우저 결과·화면](C:/Users/user/Desktop/SmartFactory/TASKDASH_QA_8l4rGT/result.json)

8.3은 계속 진행 중이다. 남은 온도 조건과 이미지의 전체 모델 검사·현재 소스/커밋 결합 전에는 상태를 올리지 않는다.

## 8.3 진행 — 이미지 검사 실행기의 보호 절차 확인 (2026-11-05)

아직 실제 이미지 상태 검사는 시작하지 않았다. 먼저 동결된 실행기 원문을 그대로 불러와
가짜 자식 프로세스 기반12개 검사를 수행했고12/12·0skip·exit0을 확인했다.
정상/실패 종료 코드 보존, timeout의 terminate/reap와 kill 대안, 예상 밖 wait 오류의 정리,
전체 예산에서 정리5초 확보·소진 시 시작 금지, 최종 시간 속성 옵션과 cfg/모델/로그 원문 보존,
소스/도구/helper 변경·추가 모듈·환경 override 거절, 기존 실행 재시작 금지·다른 checker 실행 중 시작 금지를 검사했다.
실제 Java/TLC를 추가 실행하지 않았고 실행기 원문과 동결 입력은 변경하지 않았다.
이 결과는 제어 코드의 가짜 자식 분기 검사이며 OS의 실제 프로세스 수명 검증이나 이미지 모델 속성 통과가 아니다.

주 담당자가12개 전체 통과 로그·실제 exit0·시험/실행기 hash를 다시 대조하고 기존 동결 입력을 재확인했다.
온도 `direct5`는 같은 PID961/실행기에서 진행 중이며 결과 파일은 아직 없다.
이 검사가 끝나기 전 무거운 이미지 모델 검사는 겹치지 않는다.8.3 상태와26완료·1진행·18대기 집계는 그대로다.

- [실행기12개 검사 결과·정확한 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r1/controller-harness-r1/result.json)
- [주 담당자의 전체 로그·현재 식별값 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r1/controller-harness-r1/root-audit.json)

현재 이미지 모델의 수명/종료 가정과 원문 코드도 대조했다. 주석의 일부 행 범위가 publisher의 마지막 fail,
native의 retention 정리, 접수 후 source 등록 오류 반환까지 포함하지 않아 최종 소스 결합 시 갱신해야 함을 확인했다.
현재 함수/클래스의 실제 시작·끝과 hash를 별도 보존했고 모델이나 속성은 변경하지 않았다.
일반 조건은 이미 ready인 초기 상태에서 시작하며 별도 PreexistingWarm 조건만 공식 시작/인계 경계를 명시적으로 모델링한다.
따라서 전체 앱 시작 과정의 증명으로 확대하지 않는다. 최종 header/index/commit 결합은 계속 미완료다.
- [주 담당자의 현재 행 범위·모델 가정 대조 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r1/current-header-source-review-r1.json)

## 8.3 진행 — 온도 검사 도구의 계산 지연 관찰 (2026-11-05)

남은 `direct5`는 같은 Java PID961/실행기에서 계속 진행 중이다. 진행 속도가 낮아져
관찰용 반복 도구만 종료하고, 실제 검사에는 종료·재시작·설정 변경 없이 procfs와 JDK의 읽기 전용 `jstat`을 사용했다.
관찰 도구 종료를 실제 TLC 종료로 처리하지 않았으며, 동일한 원래 명령과 아직 없는 결과 파일을 다시 확인했다.

09:07의10개 GC 표본에서 old 영역은91.85–91.90%, 약9.22초의 관찰 사이 전체 GC 횟수는2회,
FGCT 카운터는10.403초 증가했다. 진행 중 수집과 표본 경계가 있으므로 이 값을 wall time의 백분율로 계산하지 않는다.
같은 시점 WSL의 사용 가능 메모리는 약8.6GiB, 해당 JVM의 swap은0이며 메모리/IO pressure의 avg10/60/300은0이었다.
별도 Windows 읽기에서는 총31.84GiB·FreePhysicalMemory 약1.06GiB·C: 여유545.01GiB를 관찰했다.
서로 다른 OS/캐시 지표를 같은 메모리 한도로 합산하지 않는다.

이는 **현재6GiB heap의 내부 GC 부담이 속도 저하와 관련될 수 있다는 추론**이다.
확정된 제품 결함·제품 RSS 상한·성능 합격 또는 모델 통과가 아니다. 진행 중인 계산 한도/heap/worker와 모델·입력을 바꾸지 않았다.
실제 종료 결과와 사후 검산을 확인한 뒤 필요한 다음 실행의 자원·시간 한도를 검토한다.
8.3과26완료·1진행·18대기 집계는 그대로다.

- [같은 JVM의 실제 명령·10개 GC 표본·전후 procfs 상태·정확한 관찰 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-live-gc-observation-r1.json)
- SHA256 `3f2f15f06e1c286eeb60bf5b029ad40b72b4a2b7ae043897e143af42b726ba95`.

## 8.3 진행 — 온도 시간 한도 종료·이미지 첫 전체 검사 오류 확인 (2026-11-05)

남은 온도 `direct5`는 원래10800초 계산 한도에서 실행기가 정상적으로 중단·회수했다.
Java exit143, 실행기 전체exit1이며 판정은 **TIMEOUT_NOT_VERIFIED**다. 마지막 진행 값은66,449,979상태·queue15,732,835로,
완료 상태 수가 아니며 최종 시간 속성 검사는 끝나지 않았다. 표시 시각과 process tick의 경과 시간 차이는
실제 monotonic 한도와 실행기 원문으로 대조했고, 표시 시각만으로 시간 초과를 추정해 별도 종료하지 않았다.
자동 재시작·시간 연장 없이 원래900/3600초 timeout과 기존 증거를 보존했다.

주 담당자가 실행기의 사후 검산 외에 원본408개/4,356,882,604bytes의 필요한 prefix를 다시 읽어
원래 복사 영수증의hash·identity와 일치함을 확인했다(exit0·4.925초).
원래 cfg/model·이전 소스7개 결합·저장된3회 root/all-UID FD gate·원래exit124도 대조했다.
이는 보존 검산이며 해당 조건의 모델 통과가 아니다. 원래13조건 중 완료 근거는 계속12조건이다.
최신 작업 checkpoint의 새로운 재개 검증도 아직 수행하지 않았다.
- [남은 온도 조건의 시간 한도·전체 로그·원본 독립 재검산 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-recovered-direct5-root-scope-r1.json)
- SHA256 `cc60dc40914fc661c605967fdaca869eca2e99d8c40efeb594f4ad5eea2a19cc`.

온도 실행과 검산이 끝난 뒤 다른 checker가 없음을 확인하고 이미지의 첫 전체 matrix를 실행했다.
원래 동결32파일/도구를 다시 검산했으며 전체900초·호출120초/heap4GiB/worker4·최종 시간 속성 검사의 계획을 적용했다.
실제matrix는103.661초·exit1로 끝났고 도구 출력은5/30조건·23/33도달·완료 조건별 상태 수 합19,142다.
이 합은 실제 수집 횟수나 제품 시험 수가 아니다. **37변이는 matrix 실패로 실행하지 않았다.**

실패 원문은 `Evaluating invariant TypeOK failed`와 `Attempted to check equality of integer 0 with non-integer: [key ...]`다.
`FinishAttemptRecord`에서 빈 슬롯의 모델 표현 `NoResult == 0`과 결과record를 비교하다 TLC 평가가 중단된다.
Python의 실제 `_pending_result is None`/결과 객체 구분과 연결해 검사 모델의 표현 오류로 분류하며,
제품 코드의 결함 재현이나 속성의 실제 반례로 판정하지 않는다. 원래 모델·명령·cfg·trace·exit76과 전체 실패 로그는 보존했다.
모든21불변식/4시간 속성·30조건/33도달·37변이를 유지한 표현 수정과 독립 재검사를 진행한다.
- [이미지 첫 전체 실행의 실제 stage/exit·원시 로그 hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r1/execution-result.json)

8.3은 계속 진행 중이며26완료·1진행·18대기 집계는 바꾸지 않았다. 최신native540개 통과의 범위는 그대로이며,
이번 모델 오류·온도 시간 한도와 전체health/설치본/운영 적용을 구분한다.

## 8.3 진행 — 이미지 모델의 값 표현·ACK 순서 보정과 동일 조건 대조 (2026-11-05)

첫 전체 검사의 빈 슬롯0/결과record 평가 오류는 서로 다른 필드를 가진 absent record로 표현을 바꿨다.
원래 같은 `normal-one` cfg·FP25·seed를 사용한 표현 수정 단독 검사는 시간 속성 반례(exit13)를 추가로 드러냈다.
trace가 저장을 마친 뒤 `TraceSleep`과 spurious wake만 반복하며 ACK를 무한히 건너뛰는 경로다.
이는 실제 `_turn()`이 먼저 ACK를 처리하는 순서와 다르며, 제품 결함 재현으로 기록하지 않는다.
원래 평가 오류와 이 반례의 모델·cfg·전체 로그·종료 코드는 보존했다.

실제 ImageProductionRecorder thread와 PersistenceTraceWriter로 실행을 닫지 않은 채 확인했다.
producer와 원래 source가 열린 상태의3개 관찰에서 필수 출력2개 모두COMMITTED·pending receipt0·writer alive였다.
수동 ACK/flush/freeze/close로 진행을 만들지 않았고23개native 소스 hash도 일치했다.
단, 성공한 데이터 관찰을 제어 입력으로 제공한 시험으로 실제 JPEG/fact 쓰기나 성능·전체8.3의 검증은 아니다.
- [실제 열린 실행의 ACK 관찰·범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-open-run-ack-source-probe-r1/result.json)
- SHA256 `3358d17cfd9b11958bd24c8d4bf88ba4ef8589c98d6d8a6bdc196f6d5bcf8202`.

모델의 다음 turn 진입에서 ACK가 준비됐으면 sleep으로 다시 우회하지 않도록 보정했다.
실제 late flush 뒤 유한 대기 한 번은 stutter로 투영한다. 실제 코드가 ACK 준비 상태에서 전혀 기다리지 않는다는 주장이 아니다.
기존 fairness·21불변식·4시간 속성·30조건·33도달·기존37변이를 유지했고, 새 sleep guard를 제거하는 회귀 변이1개만 추가했다.
주 담당자는 실행 본문 차이가 이 표현/순서 보정뿐임과 기존 변이37개·matrix 원문·나머지 소스 핀 불변을 독립 대조했다.
- [주 담당자의 실행 본문·조건·소스 대응 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r2/root-repair-review.json)

보정 모델의 같은 `normal-one` cfg·FP·seed 검사는13,556상태·queue0·최종 시간 속성4분기·Java/실행기exit0으로 끝났다(5.766초).
이는 단일 한정 모델 조건의 결과다. 제품 전체 정확성이나30조건 전체 통과가 아니다.
- [동일 조건 보정 후 원시 로그·실제 종료 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r2/ack-turn-probe-r1/result.json)

이후 새R2 전체 실행을 시작했다. 총900초·호출120초(회수 포함)·heap4GiB·worker4·최종 시간 속성 검사이며 자동 재시작/연장은 없다.
원래R1 실행기와 출력/작업 경로 외의 제어 AST가 같음을 대조했으며 이전 fake-child12개 검사는 해당 제어 로직 범위로 재사용한다.
실제 전체matrix/도달/38변이의 완료와 주 담당자 원시 로그 검산은 아직 남는다. native540개 통과 범위와Task Master 집계는 유지한다.
- [새 실행의 소스/도구 핀과 유한 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r2/owned-run.json)

## 8.3 진행 — 이미지R2 전체 결과와 재시작 worker 종료 분기 대조 (2026-11-05)

이미지R2 전체matrix는857.367초·exit1로 끝났다. 원시 cfg·모델·종료 기록·로그를 주 담당자가 독립 검산했다.
도구 요약과 직접 집계가 **25/30조건·33/33도달·완료 조건별 상태 수 합1,226,389**로 일치하며 미시도 조건은 없다.
`normal-three`, `normal-five`, `three-source-intervals`, `warm-adoption-three`는 각115초 계산 한도(호출120초의 회수 여유 제외)로
Java143/timeout124·TIMEOUT_NOT_VERIFIED다. invariant 반례나 OOM으로 분류하지 않는다.
`original-init-restart`는74,144상태·queue0에서 시간 속성 반례Java13이며, 평가 오류와 구분한다.
matrix가 통과하지 않아38변이는 실행하지 않았다. 기존R1·표현 단독 반례·시간 한도·새R2 전체 로그를 모두 보존했다.
- [전체 조건·도달별 원시 캡처 검산과 판정 구분](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r2/root-scope-r2-final.json)

새 반례는 원래 초기화 실패 자료를 보유한 worker가 다시 시작된 직후 STOP을 받고도 `idle`에 영구히 머무르는 경로다.
실제 worker의 recovery 우선 분기는 warm 요청·후속 큐와 관계없이 STOP이면 break하지만, 모델에는 그idle 종료 분기가 빠져 있었다.
이 실행에서는 `DrainTerminates`가 위반되며 나머지 시간 속성의 전제/반환과 구분했다. 제품 버그 재현으로 기록하지 않는다.
- [원문 반례·실제 분기·최소 보정안의 대응](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/original-init-restart-source-order-proposal-r1.json)

원래 실제 취득과 초기화 PermissionError로 동일 recovery를 만든 뒤 재시작 worker의 진입만 제어하여 대조했다.
실제1초 재시도 기한을 지킨 새 실행에서 worker가 종료되고 initializer 호출0·원본 recovery1·unfinished1·본문 예약 불변·source0이었다.
warm 요청은 계속 남고 `writes_drained=false`를 유지하므로 완료하지 않은 자료를 정상 저장으로 바꾸지 않았다.
native1개·0실패·0오류·1.125초·exit0이며 기존 소스/모델 핀도 일치했다. 전체 interleaving이나8.3 완료의 증거는 아니다.
첫 시험은 정상 재시도 기한 전에 재시작을 요청해 진입 gate에 도달하지 못했으며 그1FAIL도 보존했다. 제품 결함으로 잘못 분류하지 않는다.
- [보정한 제어 시험의 실제 결과·범위·로그 hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-restarted-recovery-stop-source-probe-r2/result.json)

이 근거에 맞춰 모델의 해당 종료 분기만 보완하며 전체 조건/속성은 유지한다. 필요한 재검사와 변이 검출 전에는 모델 전체를PASS로 표시하지 않는다.
최신native540개와 새1개 경계 시험은 별도 실행이며 합친541개 단일 회귀를 주장하지 않는다.8.3과Task Master 집계는 그대로다.

## 8.3 진행 — 종료 분기 보정 후 같은 반례 조건 통과·전체R3 시작 (2026-11-05)

모델의 기존 STOP 조건 아래 `idle`이면서 원래 recovery를 보유한 worker의 종료 분기 한 개를 추가했다.
기존38변이는 그대로이며, 이 분기를 제거해R2의 실행 본문을 정확히 복원하는 회귀 변이1개를 추가했다.
주 담당자가 해당 분기 외 실행 본문·25속성·공정성·가정·30조건·33도달 불변과 원래 소스 핀을 독립 대조했다.
- [분기 보정·원래 조건·원시 native 근거의 주 담당자 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/root-repair-review.json)

같은 `original-init-restart` cfg·FP·seed로 보정 모델을 검사해74,144상태·queue0·최종 시간 속성4분기·Java/실행기exit0을 확인했다(17.462초).
원래R2의 시간 속성 위반은 보존하며, 이 통과는 단일 조건의 보정 결과에 한정한다.
- [종료 반례 조건의 보정 후 결과·원시 로그 hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/recovery-stop-probe-r1/result.json)

큰4조건의 계산 한도를R2 종료 후 별도 계획으로 늘렸다. 전체R3는총18,000초·호출3,600초(회수 포함)·heap8GiB·worker8이다.
조건/속성/최종 시간 속성 검사는 유지하며, 큰 입력을 제외하거나 진행 중인 한도를 연장하지 않았다. 재시작도 자동으로 하지 않는다.
실행기는 출력 경로·이 자원/시간 상수 외 제어 AST가 같으며, 달라진 자원/timeout 정책의fake-child12개를 다시 검사해exit0을 확인했다.
이는 소유한 자식의 인수·보존·오류/timeout/kill/reap 경계 검사로 실제 OS 프로세스 수명이나 제품 검증을 대신하지 않는다.
- [실행기12개 검사의 실제 로그·범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/controller-harness-r1/result.json)

시작 직전 host available17,421,578,240bytes·WSL available15,955,988,480bytes·C: free585,591,390,208bytes를 확인했다.
호스트10GiB·WSL12GiB·양쪽 디스크200GiB의 시작 조건을 충족한 뒤 실행했다. 이 읽기 관찰은 OS hard quota나제품RSS 상한 보장이 아니다.
이전 시간 한도 조건 중 `normal-three`는R3에서389,798상태·queue0·최종 시간 속성4분기·Java0으로 끝났다(90.924초).
주 담당자가 동일 원래 cfg·25속성·원시 로그 hash·32개소스 핀을 독립 확인했다. 원래R2 timeout은 보존한다.
같은R3의 `normal-five`도6,576,350상태·queue0·최종 시간 속성4분기·Java0으로 끝났다.
실행기의 monotonic 경과는1792.022초이며TLC 원문은31min16s와 최종 시간 속성01min38s를 표시한다.
시각 표시만으로 한도나 종료를 추정하지 않고 실제 자기 프로세스의 wait/exit와 원문을 함께 보존한다.
주 담당자는 원래 cfg·25속성·소스32개와 전체 로그를 독립 대조했고, fingerprint 충돌 확률 추정치도 원문에 남겼다.
이 두 조건의 통과로 나머지 큰 조건·전체R3·39개 변이 검출을 완료로 바꾸지 않는다.
- [원래5항목 시간 한도 조건의 완료·전체 로그 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/completed-normal-five-root-r1.json)
현재 전체R3의 실제 결과와39개 변이 검출은 미완료다. 온도 남은 원래 조건의 재개는 별도 준비 중이며 다른checker와 동시에 실행하지 않는다.
- [원래 시간 한도 조건 한 개의 완료·전체 로그 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/normal-three-root-scope-r1.json)
- [실제 새 실행 식별값·유한 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/owned-run.json)
- [실행 전 자원 관찰과 시작 조건](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/launch-resource-observation.json)

## 8.3 진행 — 온도 마지막 조건의 후속 복구 준비 독립 검토 (2026-11-05)

이미지R3 실행21053을 유지하면서, 온도 `direct5`의 최신 완료 checkpoint를 재개할 별도 준비 묶음을 검토했다.
주 담당자가 준비39파일·외부 소스/모델/도구24파일의 SHA256, 원래두 cache와 최신 working의 보호2642개
metadata/inode를 대조했다. 새로운 원본 prefix 전체 hash·복사·Java 실행은 하지 않았다.
재개에 필요한1942파일의 prefix는10,374,013,392bytes다.8개 trace 길이로 계산한 기대 FP record는66,408,695이며,
실제 reader가 이 개수를 복구했다는 증거는 아직 없다. 현재 진행 상태나 마지막 partial distinct와 혼동하지 않는다.

Python AST7파일과 순수 로그/선택 모듈 거부 판정26개를 주 담당자가 다시 실행해exit0·준비 바이트 전후 불변을 확인했다.
검토 중 발견한 기존 optional `CommunityModules.jar` 부재 조건 누락은 준비 도우미에 보완했고 파일·dangling symlink 거부도 포함한다.
최초 static fixture의 namespace 오류는 보존했다. 이 검사들은 Java 컴파일·실제 메모리 배치·두 번의 복구·final LTL 결과가 아니다.
- [주 담당자의 준비 해시·metadata·순수 판정 실행 로그 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-recovery-root-review-r2/root-review.json)
- [동결 준비 묶음과 실제 미실행 항목](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-recovery-preparation-r2/preparation-report.json)

후속 후보는heap10GiB/FP메모리 비율0.05이며, 기존8worker·FP116·원래 cfg·16불변식/2시간 속성을 유지한다.
먼저 작은 정상/초기 위반/복구 뒤 늦게 생긴 위반의 세 조건에서 baseline 및 두 차례의 완료 복구를 대조한다.
그 결과와 실제 자원 설정을 검산한 뒤 최신 prefix 전체 hash를 읽기 전용으로 계산하고, 새 독립 파일 복사·실제 조건 재개를 진행한다.
각 단계는별도 확인하며 자동 재시도나 진행 중인 한도 연장은 없다. 구체적인 유한 예산·명령·범위는 준비 묶음의 검토안에 둔다.
이미지R3의 실제 terminal과 checker 부재가 확인되기 전에는 시작하지 않는다. 현재 온도13번째 조건은 계속NOT VERIFIED다.
이전 온도 소스7개 기준 모델을 현재 코드/설치본/전체8.3의 완료로 바로 승격하지 않고, 최종 소스 대응·커밋 결합을 별도로 확인한다.

## 8.3 진행 — 최종 Git 바이트 결합의 읽기 전용 사전 점검 (2026-11-05)

이미지R3 실행 중인 소스는 바꾸지 않고, 고정32파일의 현재 raw byte와Git clean-filter의 blob 식별값을 대조했다.
24파일은 raw 바이트가 유지되며8파일은CRLF→LF만 달라진다. Python 파일은 이 변환 전후 AST가 같은 것도 확인했다.
프로그램 파일 정규화·스테이징·커밋은 하지 않았고 작업 바이트와 staged path도 불변이다(exit0).
사용자AGENTS도 이8개에 포함되지만 최종 커밋 대상으로 지정한 것이 아니다. 사용자 변경·감사 원본·stash 보존 기준은 유지한다.

이는 최종 source/index/commit 결합의 사전 점검이다. 아직 커밋이 없으며 raw SHA256과blob 식별값을 같다고 주장하지 않는다.
형식 검사와 현재 소스 마감을 끝낸 뒤 실제 index/blob을 다시 읽고, 원래 시험 바이트·정확한 줄바꿈 대응·커밋을 연결한다.
- [32파일의 실제 Git filter·원본 해시·읽기 전용 점검 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/git-filter-boundary-preflight-r1.json)

## 8.3 진행 — 이미지R3 전체 조건 완료·변이 한 건 미탐지 (2026-11-05)

기존 실행21053의 실제 종료 코드1과 checker 부재를 확인했다. matrix는30/30조건·33/33도달·조건별 distinct 합계20,074,755로 exit0이며,
주 담당자가 모든 원래 cfg/25속성·각 실제 Java 종료·queue0·최종 시간 속성 검사·원시 로그 hash와32개 소스 핀을 대조했다.
이 합계는 조건 사이의 중복을 제거한 상태 수나 실제 제품 실행 횟수가 아니다. 이전R1/R2 실패·timeout·반례는 보존한다.
- [30조건·33도달의 원시 캡처 독립 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/root-scope-r3-matrix.json)

이어서 실행한39개 의도적 오류 중38개만 탐지돼 변이 단계는 exit1이다. 각 변이의 정확한 치환 모델 hash·선택 cfg·단일 대상 속성·실제 오류를 대조했다.
`stop an unstarted owner while original queued tasks still need draining`은 `CleanDataDrain` 단독 검사에서13,752상태·queue0·시간 속성 완료·Java0으로 끝나 탐지되지 않았다.
따라서 전체 이미지 모델은 **NOT VERIFIED**이며 이 변이의 의미와 원래 source의 STOP/재기동 순서를 검토한다. 기준이나 속성을 약화해 통과시키지 않는다.
- [38개 탐지와1개 미탐지의 named-target 원시 로그 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r3/root-scope-r3-partial-mutations-r1.json)

이미지 실행 종료를 확인한 뒤, 준비·독립 검토를 마친 온도 복구 도구의 작은 두-hop 검사를 새 유한 실행39720에서 시작했다.
자원 설정 probe는 실제 maxMemory 기준으로 이전6g/비율0.25의 aggregate FP table 상한67,108,864와 후보10g/0.05의33,554,432를 확인했다.
이는 configuration 산출 관찰이며 실제 대형 FP spill·메모리 상한·성능 통과가 아니다. 정상 baseline은98,304상태·최종 시간 속성2분기·Java0으로 끝났지만,
세 variant의 두 차례 완료 복구와 late 오류 탐지·필수 파일 손상 검사는 아직 진행 중이다. 원래 온도13번째 조건의 hash/copy/재개는 이 검산 뒤에만 진행한다.
- [이미지 실제 종료·실패 코드와 checker 부재 확인](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-recovery-root-review-r2/root-image-terminal.json)

## 8.3 진행 — 이미지 오류 탐지 마감·Lean 전체 검사·온도 도구 한도 종료 (2026-11-05)

미탐지 변이는 `normal-one` 무고장 경로에서 도달할 수 없는 `off + STOP + queued` 조건을 선택하고 있었다.
접수 정산은 원래 worker 시작 반환 뒤이고 STOP은 생산 종료 뒤이므로, 이 조건에서는 조기에 종료할 미처리 접수 작업이 없다.
변이의 치환 본문과 `CleanDataDrain`은 그대로 두고 selector만 기존 `shipped-tasks-full`로 바꿨다.
이 조건은 새1개 ID와 별도로 원래128개 작업 점유량을 opaque prefix로 표현하는 경계다. 실제128개 접수 ID 전체의 순서를 새로 증명하는 조건이 아니다.

새R4는 matrix를 반복하지 않고 같은 모델/25속성/30조건/33도달의R3 원시 근거를 재검산해 재사용했다.
39개 변이 전체를 실행해39/39탐지·85.197초·exit0을 확인하고, 각 정확한 변이 모델·cfg·단일 대상 속성·실제 Java 오류를 독립 대조했다.
수정한 selector에서는93,184상태·queue0 뒤 `CleanDataDrain` 단독 시간 속성 위반/Java13이 검출됐다. 이 planted bug는 model-only 경계 검사이며 새 제품 결함이 아니다.
R3의38/39·미탐지 원문은 보존한다. 실행기는 총1,800초·호출300초(회수 포함)·heap8GiB·worker8이고 fake-child12개 검사도exit0이었다.
- [39개 named-target 오류 탐지와 재사용63개 원시 근거의 독립 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r4/root-scope-r4.json)
- [selector 한 줄 변경·모델/조건 불변의 검토](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/image-output-formal-root-r4/root-reuse-review.json)

주 담당자가 개별 파일 지정 없이 Lean 프로젝트 전체 검사를 실제 실행했다.25개 `.lean`과 고정 statement 기록에서1,576선언·미완성 증명0·추가 공리0·28.053초·exit0이며 소스/도구 hash도 전후 불변이었다.
이는 각 수학 모델의 명시한 가정 아래 증명 검사다. 모든 과거 변이를 다시 실행하거나 native 대응·제품 전체·8.3 완료를 증명한 결과가 아니다.
기존 linter 제안은 원문에 보존했으며 build/audit 오류는 없었다.
- [Lean 전체 프로젝트 명령·소스/도구 결합·실제 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/whole-lean-root-r1/result.json)

온도 복구 도구의 작은 두-hop 실행39720은 **NOT VERIFIED/exit1**로 종료했고 실제 checker 부재를 확인했다.
정상 baseline과 첫 완료 복구는 각각98,304상태·두 final-LTL 분기·Java0이었지만, 두 번째 capture가 원래80초 계산 한도에서Java143으로 중단됐다.
지연 없는 첫 복구에서 X2까지374,423회 평가를 기록했다. 모든 평가에2ms 지연을 넣은 정책은 이상적8-way 분산만 가정해도약93.6초가 필요해80초 예산과 맞지 않는다.
이 계산은 느린 실행의 실제 총 호출 수를 확정한 값이 아니며, 실제 느린 로그에는 X2/checkpoint 요청 marker가 모두 없었다.
필수 두 번째 checkpoint·12개 prefix 증가·late 오류 탐지가 없어 큰 원본 hash/copy/recovery는 시작하지 않았다.
- [두-hop 도구의 한도 종료와 미완료 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-recovery-preparation-r2/toy-runs/20261105T024611Z-a3685283/summary.json)

이전 실행과 예산을 보존한 채, 새 준비에서는 두 번째 capture의 첫 X2 이전 인위 지연만0ms로 하고 이후2ms와 단일 checkpoint 요청을 유지하도록 검토한다.
모델 전이·identity 반환값·세 variant·두 완료 복구·실제8192 pool·12개 prefix 증가·90/180/2700초 한도는 유지한다.
새 준비와 실제 실행/검산 전에는 원래 온도13번째 조건을 완료로 바꾸지 않는다. Task Master는26완료·1진행·18대기/현재8.3을 유지한다.

## 8.3 진행 — 온도 복구 도구R3 독립 검토·두 번째 checkpoint 도달 (2026-11-05)

이전R2를 보존한 별도R3 준비를 검토했다. 실제 변경은capture2의지연/단일 요청 정책, 해당 log 판정과 정적 예제, 실제 image38687/exit0 추가 종료 영수증 gate뿐이다.
모델·세cfg·identity 반환값·hash/copy/recovery 실행 본문·원래 source identity는 그대로이며90/180/2700초·9개 완료 결과·12prefix·8192 pool 조건도 유지한다.
주 담당자가 동결22파일·외부40파일·보호2642 metadata를 대조하고 AST7파일/순수 판정37건을 직접 실행해exit0·전후 바이트 불변을 확인했다.
기존R2 동결39파일도 별도로 다시 hash 대조했다. 이는 실제 Java나 대형 원본 복구의 통과가 아니다.
- [R3 준비·원본 metadata·실제 정적 검사 독립 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-recovery-root-review-r3/root-review.json)

새 유한 실행92081을 시작했다. 정상 baseline/첫 완료 복구는 각각Java0이며, 이번capture2는 실제 두 번째 checkpoint를 완성한 뒤 계획된 자기 종료143으로 끝났다.
주 담당자가 두 snapshot의 header를 독립 읽어 trace8개·graph의nodes/ptrs4개가 모두 증가했음을 확인했다. 실제8192 pool 파일도 첫1개에서 둘째3개로 늘었다.
현재 정상 두 번째 완료 복구와 나머지 두 오류 variant를 진행한다. 완료9개·late 오류·손상 검출·소스 불변을 전부 검산하기 전에는 성공으로 표시하지 않는다.
- [R3 최소 변경·동결 묶음·유한 예산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-recovery-preparation-r3/preparation-report.json)

## 8.3 진행 — 복구 경로의 오류 미탐지 확인·원래 큰 두 조건을 fresh로 재검사 (2026-11-05)

작은 R3 도구 실행 92081은 정상 조건의 세 완료 결과 98,304/Java0과 필수 빈 queue의 255/EOF 검출까지 마쳤지만,
오류 조건 `early-y`의 두 번째 완료 복구에서 실제 오류를 놓쳤다. 모델/cfg/compiled bytes가 같은 baseline과 첫 복구는 49,152상태·queue0·시간 속성 위반/Java13이고,
둘째 복구는 같은 49,152상태·queue0·최종 두 분기 완료 뒤 Java0/No error였다. 12개 prefix가 모두 증가했는데도 잘못 정상 판정됐다.
주 담당자가 세 원시 로그·동일 입력·실제 종료·두 checkpoint header를 독립 대조했으며, 원인을 확정하기 전에 이 복구 경로를 **NOT VERIFIED**로 유지한다.
- [정상으로 오인된 planted error의 원시 로그 독립 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-recovery-preparation-r3/toy-runs/20261105T030733Z-c01adbd4/root-negative-scope-r1.json)

이후 주 담당자가 작은 toy의 실제 pointer 파일도 직접 읽었다. 두 번째 checkpoint와 최종 복구의 각 graph pointer는17,536개로 바이트 hash까지 같아,
새 탐색의 시간 속성 graph가 확장되지 않았음을 확인했다. 첫 복구의 반례도 baseline의 `n=0`에서 `n=336`으로 바뀌었고,
Y분기 pointer는49,152개 FP 탐색보다672개 적은48,480개였다. 큰 원래 checkpoint 본문은 읽지 않았다.
공식 v1.7.4의 [checkpoint/복구 구현](https://raw.githubusercontent.com/tlaplus/tlaplus/v1.7.4/tlatools/org.lamport.tlatools/src/tlc2/tool/liveness/AbstractDiskGraph.java)은 파일 위치를 저장하고 pointer 파일로 table을 복원한다.
[후속 graph 확장](https://raw.githubusercontent.com/tlaplus/tlaplus/v1.7.4/tlatools/org.lamport.tlatools/src/tlc2/tool/liveness/LiveCheck.java)은 그 table의 tableau 항목에 의존한다.
정적 소스의 미처리 메모리 항목 손실 설명이 관찰한 오류 미탐지와 일치한다. 모든 도구 버전/입력의 오류나 제품 저장 결함을 증명한 결과로 확대하지 않는다.
- [작은 graph 바이트·반례 위치·공식 소스의 주 담당자 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-recovery-preparation-r3/toy-runs/20261105T030733Z-c01adbd4/root-small-graph-source-review-r1.json)

첫 복구에서도 일부 시간 속성 경로가 빠졌다는 후속 근거가 있어, 이전 `shipped-small3`의 복구 LTL 통과를 현재 완료 근거로 더 이상 사용하지 않는다.
원래 Java0·36,202,260상태·queue0·prefix 보존 영수증 자체는 변경하지 않는다. FP/BFS 완료와 시간 속성 graph 보존은 다른 조건이다.
온도 모델에서 현재 신뢰하는 완전한 조건은 **13개 중 11개**이며 `shipped-small3`와 `direct5`를 원래 전체 입력/속성으로 처음부터 다시 확인한다.
- [이전12/13판정의 재평가와 원문 보존·현재11/13범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-positive-reassessment-root-r1.json)

새 실행은 checkpoint를 읽거나 복사·재개하지 않고, 같은 R5 모델·원래 cfg·16불변식/2시간 속성·각 기존 FP/seed·8worker로 초기 상태부터 전수 검색한다.
한 조건씩 실행하며, heap10GiB/FP비율0.05·계산/회수21,600초·전체22,800초·산출물96GiB·로그64MiB와 기존 메모리/디스크 여유·자기 종료 감시는 유지한다.
순수 판정과 정확한 원래 cfg·matrix 대조 20건을 직접 검사해 exit0을 확인했고, recovery marker가 있는 종료0은 새 PASS로 승격하지 않도록 거부했다.
실제 `shipped-small3` 초기 상태 실행 62503은 Java PID462로 시작했고 로그에 초기 상태1개·FP17/seed-4685286266038446160·heap9102MiB·8worker·시간 속성2분기가 표시됐다.
시작 직전 host available18,359,308,288bytes·WSL available15,930,429,440bytes로 기존13GiB 시작 조건을 충족했다. `direct5`는 준비만 했고 아직 시작하지 않았다.
- [fresh실행의소스/원래조건·자원/시간한도](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r1/owned-run.json)
- [순수판정20건·원래두cfg결합의실제검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-fresh-controller-static-root-r1.json)

복구 검사기 경로의 문제를 제품 저장 결함으로 바꾸어 표현하지 않으며, 실패한 도구 검증을 PASS로 바꾸지 않는다. 작은 조건으로 대체하지 않고 원래 큰 두 조건을 마감한다.
기존 회귀540개·이미지30/33/39·Lean25파일 검사와 8.3의 최종 소스/커밋 결합을 구분한다. Task Master8.3/26완료·1진행·18대기는 유지한다.

## 8.3 진행 — 온도 fresh 실행의 자원 하한 종료·대시보드 현재 상태 정정 (2026-11-05)

초기 상태 실행 62503은 Windows 여유 메모리 하한 위반으로 종료됐다. 실제 Java 종료 코드는143이며 결과는 `RESOURCE_NOT_VERIFIED`다.
최종 상태 수와 전체 시간 속성 검사가 완료되지 않았으므로 이 실행을 통과나 실행 중으로 표시하지 않는다.
당시 도우미는 하한 위반 값을 저장하기 전에 예외를 던져 정확한 위반 순간의 여유 메모리 수치가 남지 않았다. 특정 수치나 원인을 추정해 보충하지 않는다.
모델/원래 cfg/source 핀과 보호 원본 metadata는 불변이었으며 checkpoint 재개와 자동 재시도는 없었다.

- [실제 자원 하한 종료 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r1/execution-result.json)
- [실제 종료·원시 로그·입력의 독립 검산 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r1/root-scope-r1.json)

별도 R2는 JVM 상한을10GiB에서8GiB로, 프로세스 RSS 상한을11GiB에서9GiB로 낮추고 하한 위반 관찰을 먼저 저장하도록 준비했다.
원래 두 cfg·16불변식·2시간 속성·FP/seed·8worker와 host3GiB/WSL2GiB의 실행 중 여유 하한, 시작13GiB·시간·디스크 제한은 유지한다.
정적/판정/경계 검사39건과 실제 읽기 전용 메모리 사전 확인은 exit0이다. 이는 모델 검사 통과가 아니다.
R2와 `direct5`의 실제 모델 검사는 아직 시작하지 않았다. 온도11/13, Task Master8.3 진행 중·26완료/1진행/18대기는 그대로다.

- [R2 정적·판정·경계 검사 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-fresh-controller-static-root-r2.json)
- [R2 실제 시작 여유 메모리 확인](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r2/real-preflight-memory.json)

읽기 전용 Task Master 대시보드는 작업 원본과 이 미완료 목록/수행 기록을5초마다 읽는다. 위 종료 상태를 반영하되 Task Master의 작업 완료 상태는 변경하지 않는다.

## 8.3 진행 — 낮춘 JVM 상한으로 같은 온도 조건의 R2 시작 (2026-11-05)

준비·경계 검사한 R2의 `shipped-small3`를 초기 상태부터 실행했다. 실제 세션86635·Java449이고 작업 폴더는 `/home/user/.cache/sfl-temperature-shipped-small3-fresh-r2-af502883a399`다.
주 담당자가 `/proc/449/cmdline`과 executable/model/cfg SHA256을 실제 대조해 원래 FP17/seed·8worker·16불변식/2시간 속성·JAR 단독 classpath·checkpoint 재개 없음을 확인했다.
로그는 초기 상태1개·시간 속성2분기·실제 heap7282MiB를 표시했다. 이는 `-Xmx8g`의 이 JVM 실제 maxMemory이며 검색 입력 축소가 아니다.
시작 후49초 관찰에서 JVM RSS3,507,056,640bytes·swap0, WSL available12,530,630,656bytes였다. 직전 controller host 관찰은13,883,928,576bytes로 하한보다 높았다.
원래6시간 계산/회수·전체22,800초·host3GiB/WSL2GiB 여유 하한·RSS9GiB·swap0 제한을 유지한다. 전역 cache 제거·WSL 설정 변경·다른 앱 종료는 하지 않았다.
상태수 증가는 중간 진행 근거이며 최종 시간 속성/queue0/실제 종료/원본 검산 전에는 완료로 바꾸지 않는다. `direct5`는 아직 시작하지 않았다.

- [실제 R2 실행 소유·한도 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r2/owned-run.json)
- [원래 입력·소스·도구 결합](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r2/pins.json)

자원 하한 종료에 대비해 새 실행의 `states` 파일에만 `POSIX_FADV_DONTNEED`를 요청하는 선택적 도우미를 준비했다.
호출은 읽기 전용 FD·정규 파일·단일 link·동일 사용자/장치·새 전용 폴더로 제한하고 보호 원본 inode, symlink, hardlink, FIFO를 거절한다.
host3.5–4.5GiB/WSL2.5GiB 이상·RSS9GiB 이하·swap0일 때만 요청하며 기존 host3GiB/WSL2GiB 중단 하한을 바꾸지 않는다.
[Linux 설명](https://man7.org/linux/man-pages/man2/posix_fadvise.2.html)에 따른 비강제적 cache 조언이다. dirty page 해제는 보장하지 않으며 kernel writeback이 발생할 수 있다. 도우미가 data write/truncate/fsync/delete나 전역 cache·시스템 설정 변경을 요청하지 않는다. I/O 타이밍에는 영향을 줄 수 있다.
23개 경계/거절/FD 종료/메모리 조건 검사와 새 시험 파일2개의 실제 syscall 전후 내용·식별값 불변을 exit0으로 확인했다.
현재 실행에 연결한 첫 호출은 host available7,204,192,256bytes로 `NOT_NEEDED/applied=false`였고 모델 산출물에는 아직 조언을 적용하지 않았다.
이 결과는 모델 검사·제품 회귀 통과가 아니다. 준비 도우미는 제품 프로토콜을 바꾸지 않으므로 추가 형식 모델 대신 경계 검사로 범위를 확인했다.
- [새 전용 cache 도우미의 실제 검사·한계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/fresh-owned-cache-boundary-result-r1.json)

후속13:41:05 호출은 host available4,660,826,112bytes에서 새 `states` 파일226개(관찰 시2,952,689,055bytes)에만 조언을 적용했다.
13:41:04와13:41:27의 동일 PID 표본에서 WSL Cached는4,358,733,824→1,671,319,552bytes였다. 즉시 host 여유 증가는 약35MB뿐이었다.
이후에는 JVM 메모리 회수도 함께 관찰됐으므로 host 여유 변화 전체를 cache 조언의 효과로 단정하지 않는다.
주 담당자가 실제 호출 기록·23개 경계 검사·같은 Java 명령·원래 모델/cfg·현재32개 소스 핀을 다시 대조해 exit0을 확인했다.
계속 쓰이는 TLC 상태 파일 전체의 전후 바이트 불변을 검사했다는 뜻은 아니다. 도우미의 데이터 변경 요청이 없고 입력/속성/중단 하한을 유지한 범위만 확인했다.
- [실제 첫 적용·자원 표본·입력 불변 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r2/cache-advice-root-r1.json)

Task Master8.3 진행 중·26완료/1진행/18대기는 그대로다. 새 결과를 기다리는 동안에는 동결된 제품·모델 파일을 변경하지 않는다.

## 8.3 진행 — 원래 shipped-small3 전체 완료 독립 검산·마지막 direct5 시작 (2026-11-05)

R2 `shipped-small3`의 실제 TLC는208,479,495생성·36,202,260고유 상태·queue0 뒤 전체 시간 속성2분기를9분30초 동안 검사하고 Java0으로 종료했다. 전체 실행 로그는1시간26분을 기록했다.
반면 실행기는 프로세스 종료 직전에 `/proc`의 RSS/swap 필드가 없어졌고 당시 `poll()`이 아직 종료를 반환하지 않아 `FileNotFoundError`/exit1로 끝났다.
이 실행기 실패와 원래 `NOT VERIFIED` JSON은 해시까지 그대로 보존했다. 모델이나 전체 검사를 재실행하지 않았다.

주 담당자가 전체 원시 로그·실제 Java0·초기 상태1개·원래 cfg/FP/seed·16불변식/2시간 속성·복구 없음·전체 queue0을 독립 대조했다.
실행기가 하지 못한 소스/기존2642개 원본 metadata·FD·공간·현재 소스 핀 사후 검사를 실제로 수행해 별도postcheck/exit0 기록으로 남겼다.
자원 조언72회 기록·77개 메모리 표본도 독립 검산했다. 실제 적용은5회이며 이는 모델 검사 통과 횟수나 제품 회귀 수가 아니다.
TLC가 기록한 fingerprint 누락 확률 추정은 optimistic3.4E-4/actual1.4E-4다. 한정된 수동 모델 검사이며 구현 전체나8.3 전체를 증명하지 않는다.

- [실행기 실패 원문·Java0](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r2/execution-result.json)
- [전체 원래 조건·별도 실제 사후 검사·실패 바이트 보존 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r2/root-scope-postcheck-r1.json)
- [관찰된 자원/조언 기록의 종료 후 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-shipped-small3-fresh-root-r2/resource-scope-r1.json)
- [기존11조건 재사용과 새 초기 상태 조건을 구분한12/13 집계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-positive-fresh-reassessment-root-r2.json)

남은 `direct5`용 R3는 실행기의 종료 관찰만 수정했다. RSS 필드가 사라졌을 때 실제 종료를 최대1초 기다리며, 계속 살아 있으면 원래 관찰 오류를 다시 던진다.
원래 AST 분기로 실제 실패를 제어 재현했고 정상0·실패13/143·이미 종료·아직 살아 있음의7개 순수 검사를 exit0으로 확인했다.
분류/메모리 검사 함수와 모델/원래 cfg/속성/시간·자원 한도는 AST 및 실제 해시로 그대로임을 확인했다. cache 도우미도 새 R3 경로3곳만 바뀌었고 기존23개 경계 검사 근거를 재사용한다.
R3 자원 대조기의 첫 호출은 남은r2 폴더 선택 문구 때문에 중단됐으며, 실제r3 폴더로 수정한 뒤 기록 대조exit0을 확인했다. 모델 실행은 중단·재실행하지 않았다.

실제 `direct5` 세션72765·Java455·작업 폴더 `/home/user/.cache/sfl-temperature-direct5-fresh-r3-b20a9eb96ea7`를 확인했다.
로그의 FP116/seed-8572661684580612463·초기 상태1개·8worker·heap7282MiB·시간 속성2분기와 실제 `/proc` 명령/model/cfg 해시가 일치했다. 기존 checkpoint는 사용하지 않는다.
최근 실제 관찰(2026-11-05 17:47 KST): 같은 Java455/세션72765가 실행 중이며, 로그는343,720,813생성·49,280,708고유 상태·남은 queue12,244,581개를 기록했다. `ps` 경과 표시는02:37:29였고 아직 최종 시간 속성 검사 결과는 없다.
현재 자원 조언185회 기록·191개 메모리 표본을 읽기 전용으로 대조해exit0/오류0을 확인했다. 이 중 실제 조언 적용은6회다. 현재 모델의 종료·통과나 제품 시험 수로 합산하지 않는다.
원래17개 명세·알려진 poll 시험 구성 오류·F01·health/설치본 완료 조건도 다시 읽었으며 후속 상태는 대기로 유지했다. A01의 낡은 잔여 수치 문구는 승인된45개 집계 밖이라는 고정 표현으로 정리했다.
현재는 이 마지막 원래 조건의 전체 종료 결과를 기다린다. 제품 코드·모델·Task Master 상태는 변경하지 않았으며8.3/26완료·1진행·18대기를 유지한다.

- [R3 실제 종료 경계 재현·수정·원래 조건 동결](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r3/preparation-root-r1.json)
- [R3 실제 실행·한도·소스 결합](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r3/owned-run.json)

## 8.3 진행 — GC 압력 실측·동일 전체 조건의 R4 메모리 전환 (2026-11-05)

같은 R3의 진행 속도가 약3–5만 고유 상태/분으로 낮아져 실제 PID455의 JVM 카운터와 스레드 CPU를 읽기 전용으로 관찰했다.
5.423초 중 full GC4.715초·old 영역100%였고 CPU52.15초의 대부분이 GC 스레드에 있었다. 이는 관찰 구간의 메모리 압력 근거이며 모델 반례가 아니다.
`/proc/455/io`가 없어 첫 관찰기가 중단됐지만 status/stat/cmdline과 기존 세션으로 살아 있음을 재확인했다. 다음 관찰기의 미지원GC 열 `-` 해석 오류도 보존한 뒤 유효 카운터를 실제 읽었다.

원래 모델/cfg·16불변식·2시간 속성·FP116/seed·8worker·초기 상태 전체 탐색·무복구를 유지하고 R4의 JVM 힙만11GiB, RSS상한은11.5GiB로 별도 동결했다.
실제 maxMemory는10,498,867,200bytes이며 FP 비율0.05의 파생 table은33,554,432로 증가한다. 이 자원 변경도 명시했으며 논리 입력/속성 축소는 없다.
실행 중 host3GiB/WSL2GiB 여유·owned swap0·시간6시간/총22,800초·디스크/로그 제한은 유지한다. 시작 여유는 host15GiB/WSL14GiB로 강화했다. RSS상한의 자동 증가는 없다.
7개 메모리 경계 검사·5개 도우미 전체 정규화text/AST·현재32핀·실제 구성-only probe는 exit0이다. 초기 준비의 중복 경로치환 assertion 실패는 본 검사 시작 전 중단됐으며 원문과 같은3개 생성 파일의 재검산을 기록했다.

소유 명령·시작 tick·실행 파일·모델/cfg를 실제 대조한 pidfd에만 TERM을 보내 R3 종료를 확인했다. 원래 실행기/Java143·`INCOMPLETE_NOT_VERIFIED`와 원시 로그·새 상태 파일은 보존한다.
R3의 전체 모델 사후 대조도 실제 exit1/`NOT VERIFIED`이며, 자원201회 기록·208개 표본 검산은 별도exit0이다. 부분 탐색을 통과로 올리지 않는다.
종료 뒤 host 여유가 실제 회수되는 것을 다시 관찰한 후 새 사전 검사를 실행했다. R4 시작 전 host18,620,444,672bytes/WSL15,970,344,960bytes로 강화한 조건을 통과했다.
R4 실제 세션90133·Java469·`/home/user/.cache/sfl-temperature-direct5-fresh-r4-75910decc2ba`의 명령/model/cfg를 독립 대조했다. 로그는 원래 FP/seed·8worker·heap10012MiB·초기 상태1개를 기록한다.
전환 전체의 원문/해시/현재 소스/실제 종료·새 실행 결합 검산은 exit0이다. 새 검색은 실행 중이며 최종 queue0·두 시간 속성·Java0·사후 검산 전에는 온도12/13 및8.3 진행 상태를 유지한다.

18:53:14 KST에 host4,546,359,296bytes/RSS11,219,939,328bytes에서 새 R4 상태 파일264개(관찰 시2,526,431,647bytes)에만 기존 제한의 cache 조언을 적용했다.
도우미의 내용 변경 요청은 없지만 계속 쓰이는 TLC 파일 전체의 전후 바이트 불변을 검사했다는 뜻은 아니다. 이후 JVM RSS 감소도 함께 관찰돼 host 여유 변화 전체를 조언 효과로 단정하지 않는다.
18:59 KST의 같은 Java469/세션90133 관찰에서 로그는51,269,134생성·7,681,251고유 상태·queue2,398,659개, RSS6,649,487,360bytes·swap0을 기록했다. 자원17회 기록·18개 표본 대조는 오류0/exit0이며 실제 조언은1회다.
8.4 사전 읽기로 기존 CSV 범위/내용·파일 세대·sidecar/SQLite와 이미지 부분 대조를 확인했다. 생산 scope/ID/세대·두 출력/recovery/revision을 실제 행 내용에 연결하는 보완은8.3 이후에 구현한다.
미완료 목록의 이전 부분 탐색·재개 기록을 현재 진행 상태로 읽히지 않게 정리했다. 원시 실패/재개 결과는 수정하지 않았고 Task Master·제품·모델·보호 AGENTS/감사 자료·stash6개·빈 index를 유지했다.

[필수 출력 재검사 안내](../../tla/README.md)에 두 TLA 프로토콜과 두 Lean 산술/표현 모델을 각각 한 행으로 정리했다. 가정·범위·소스 대응과 현재 판정의 근거 위치를 분리하고, 기본 행렬 실행기가 주석 예산을 자동 적용하지 않는 점을 명시했다.
9개 로컬 링크·Bash 예시 문법(`bash -n`)·4개 대상 행·공백/EOF 검사는 exit0이다. 기본 재검사/smoke 명령을 이번 대형 실행·전체U04 완료로 읽히지 않게 설명했다. 실행 중 동결된 모델/제품 바이트를 바꾸거나 새 모델·전체Lean·제품 회귀를 중복 실행하지 않았다.

- [실제 메모리 회수 시간 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r3/runtime-cost-observation-r3.json)
- [R3 미완료 원문과 실제 종료](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r3/root-scope-r1.json)
- [R4 자원 변경·7경계 검사·5도우미 차이·실제 구성](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r4/preparation-root-r1.json)
- [소유 종료·강화한 실제 사전 검사·동일 조건 새 실행 독립 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r4/transition-root-r1.json)

## 8.3 진행 — R4 RSS 안전중단·JVM 전체 한도 재확인 (2026-11-05)

R4는19:14:01 KST에 RSS12,349,083,648bytes가 동결 상한12,348,030,976bytes(11.5GiB)를1,052,672bytes 넘은 것을 먼저 기록하고 소유 Java를 종료했다. 실제 Java143·실행기exit1·`RESOURCE_NOT_VERIFIED`다.
원시 로그의 마지막 중간 진행은83,724,129생성·12,380,792고유 상태·queue3,637,295개다. 최종 시간 속성·완료 상태 수는 없으며 부분 탐색을 완료로 올리지 않는다.
주 담당자가 원래 입력/현재32핀·실제 종료·원시 로그를 다시 대조해 모델 결과exit1/`NOT VERIFIED`를 보존했다. 기존2642개 원본 metadata와 소스 사후 검사는 실행기가 통과했다.
별도 cache24회 기록·28개 메모리 표본의 검산은exit0/오류0이며 실제 조언은4회다. 이는 도우미 관찰 기록의 검산이고, 실행기에서 관찰한 RSS 위반을 지우거나 전체 자원 조건 통과를 뜻하지 않는다.

같은 pinned Java로 검사기 없이 `PrintFlagsFinal -version`만 실행해exit0을 확인했다. 실제 `MaxHeapSize`는11,811,160,064bytes인 반면 기존 `Runtime.maxMemory()`는10,498,867,200bytes였다.
정지 시 RSS는 설정상 전체 heap보다도537,923,584bytes 컸다. 두 값의 차이는 native 구성별 최대 사용량 증명이 아니다. `Runtime.maxMemory()`에만 RSS 여유를 더해 예산을 잡는 것은 불충분했음을 실측으로 확인했다.
[OpenJDK21 참고 구현](https://raw.githubusercontent.com/openjdk/jdk21u/master/src/hotspot/share/gc/parallel/parallelScavengeHeap.cpp)의 `max_capacity`도 survivor 공간을 별도로 다룬다. 이 참고 소스를 로컬 바이너리의 정확한 tag라고 주장하지 않으며 실제 설정은 위 pinned 실행 파일의 출력으로 결합했다.
현재 R4는 종료 상태다. 자동 재시도나 상한 증가는 하지 않았고, 같은 heap/전체 원래 입력·속성 아래 실제 전체 메모리와 여유를 반영한 새 실행 경로를 별도 검토한다. 온도12/13·Task Master8.3 진행 중·26완료/1진행/18대기는 유지한다.

- [R4 실제 미완료·자원 중단 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r4/execution-result.json)
- [R4 모델 종료 후 독립 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r4/root-scope-r1.json)
- [캐시 도우미 관찰 기록만의 종료 후 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r4/resource-scope-r1.json)
- [동일 JVM의 실제 전체 heap 설정·기존 RSS 위반 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r4/jvm-memory-configuration-root-r1.json)

## 8.3 진행 — R5 시작 전 거부 확인·R6 시작 여유 강화 (2026-11-05)

R5는 같은 11GiB heap에 RSS 12GiB와 시작 여유 Windows 15.5GiB/WSL 14.5GiB를 적용했다. 현재 32핀·도우미 전체 정규화 text/AST·메모리 경계 7개는 실제 exit0이다. 실행 중 Windows 3GiB/WSL 2GiB·owned swap0·원래 시간/공간 제한은 유지했다.
첫 90초 준비 관찰의 33개 표본은 모두 Windows 시작 기준에 미달했다. 원본별 SHA256을 다시 대조해 exit0을 확인했으며, Windows 가용 범위 14,509,576,192–16,485,117,952bytes·WSL 최솟값 16,048,406,528bytes다. 이때 본 검사는 실행하지 않았다.

이후 현재 프로세스 재조회에서 실행 중인 Java·vmwp가 보이지 않았고 Windows 여유 증가를 확인했다. 관리자 `Get-VM` 조회는 하지 못했으므로 VM 상태나 메모리 회수 원인을 확정하지 않는다. 준비한 VM 상태 저장 도우미도 실행·승인 요청하지 않았다.
같은 WSL 부팅에서 새 결과 경로만 사용하는 readiness-r2를 만들고 전체 역치환 text/AST와 순수 제어 6개를 exit0으로 확인했다. 실제 두 표본의 Windows 가용 16,677,535,744/16,823,017,472bytes로 기존 기준을 충족해 R5 본체에 한 번 인계했다.
그러나 본체의 첫 메모리 재검사에서 16,631,967,744<16,642,998,272bytes로 거부됐다. 실제 실행기 exit1·`stage=preflight`·`actual_java_exit=null`·`NOT VERIFIED`다. 원래 작업 폴더에 command/owned-process/model/cfg가 없음을 다시 확인했다. 모델이 실행됐다가 실패한 결과로 읽지 않는다.

R6는 같은 전체 원래 조건의 별도 검토 실행이다. 본체/관찰기/cache/종료 대조기/자원 대조기는 실행 경로·pin·판정 stamp 외에 원래 분기와 한도를 유지한다. 전체 역치환 text/AST와 메모리 경계 7개·현재 32핀을 exit0으로 검산했다.
준비 관찰만 Windows 시작 기준에 1GiB의 추가 여유(총 16.5GiB=17,716,740,096bytes)와 연속 3개 적격 표본을 요구한다. 부적격이면 횟수를 0으로 되돌리고 최종 source/pin 재검산 뒤에도 90초를 재판정한다. 마지막 판정 후 결과 저장·출력 시간이 있으므로 실제 exec 시각까지 90초 이내라는 절대 보장은 아니다. 실제 본체의 두 시작 gate와 실행 중 중단 조건은 그대로다. 순수 제어 9개는 exit0이며 이 결과는 실제 메모리 충족이나 모델 통과가 아니다.
원래 model/cfg·16불변식·2시간 속성·FP/seed·8worker·초기 상태 전체 탐색·무복구·6시간/총 22,800초와 실패 원문을 유지한다. 준비 기록의 `checker_launched=false`는 그 기록 작성 시점의 뜻이며 실제 진행은 아래 후속 기록을 따른다. 자동 재시도·OS/VM 상태 변경·서버 작업은 없다.

- [R5 자원 검토·7경계 검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r5/preparation-root-r1.json)
- [첫33개 부적격 표본과 본 검사 미실행](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r5/stable-readiness-root-r1.json)
- [별도 readiness-r2의 실제 두 표본·한 번 인계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r5/stable-readiness-root-r2.json)
- [R5 본체 시작 전 거부 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r5/execution-result.json)
- [R6 전체 조건·차이·7경계/9제어 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r6/preparation-root-r1.json)

R6 준비 관찰은 실제 세션12055에서 91.298초 뒤 exit1/`STABLE_READINESS_NOT_VERIFIED_NO_CHECKER`로 종료했다. 45초 부팅 대기 뒤 읽은 18개 표본의 Windows 여유는 14,947,053,568–15,369,465,856bytes로, 원래 본체 기준과 강화한 시작 기준에 모두 미달했다. WSL 여유 최솟값은 16,076,845,056bytes다.
18개 모두 부적격·연속 횟수0이고 `owned-run.json`이 없음을 실제로 대조했다. 각 원본 SHA256·R6 pin·현재 소스32개를 다시 검사한 별도 검산은 exit0이다. 이는 시작 거부와 본체 미실행의 확인이며, 모델 통과가 아니다.
현재는 추가 메모리를 확보할 수 있는지 사용자에게 확인 중이다. 실행 중 검사기는 없으며 같은 관찰을 자동 반복하지 않는다. 제품·모델·Task Master 상태·운영 서버·VM 상태를 바꾸지 않았다. 이후에는 실제 자원 변화와 새 사전 검사 근거가 있어야 같은 전체 조건의 시작을 검토한다.

- [R6 실제 18개 표본·시작 거부 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r6/stable-readiness-root-r1.json)
- [R6 시작 거부·원본 해시·본체 미실행 독립 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/temperature-direct5-fresh-root-r6/startup-root-scope-r1.json)

## 8.3 진행 — Windows 직접 실행 경로 검증·같은 전체 조건 시작 관찰 (2026-11-05)

범위를 넓힌 파일 탐색에서 기존 Windows Java를 발견했다. 선택한 도구는 Antigravity 확장에 이미 있는 Temurin21.0.10+7이며 `java -version`은 exit0이다. 이전 Linux21.0.13+9와 같은 바이너리라고 취급하지 않는다. 새 설치·환경변수/OS 설정 변경·VM 조작·서버 작업은 없다.
원래 TLC JAR(`936a2620…`)·온도 모델(`a88b4334…`)·full direct5 cfg(`095fa364…`)를 해시로 대조해 별도 Windows 실행 경로에 복사했다. 기존2642개 원본 metadata/FD 사전 검사와 현재32핀도 확인했다. Native 환경 시험의 작은 조건은 누락된 full direct5를 대체하거나 기존12/13에 더하지 않는다.

| 확인한 범위 | 실제 결과 | 남은 조건 |
|---|---|---|
| Windows 실행 환경 | 원래 direct1의17,637생성/5,916고유 상태·queue0·전체2시간 속성·Java0 | 마지막 full direct5는 별도 완료 필요 |
| 의도적 오류 검출 | TypeOK 변이 Java12, DrainTerminates 변이의 명시적 시간 속성 위반 Java13 | 모델에 넣은 오류이며 제품 결함 수가 아님 |
| 프로세스 정리 | 정상/실패/시간초과/잔존 자식/제어기 종료5조건에서 소유 프로세스 잔량0 | 현재 full 실행의 실제 종료·파일·소스 사후 검사 |
| 관찰 및 시간 경계 | 기본26경계·UTC/종료coverage/시작 전 거부12조건·추가 deadline2조건 exit0 | 표본 관찰이며 전 구간 최대 RSS의 수학적 증명은 아님 |

기존 `SflOwnedRun`의 일시정지 생성→job 할당→재개·표준입출력 handle 제한·job 종료 정리를 재사용한다. 운영 실행 명령은 가져오지 않고 필요한4개 함수만 AST로 골랐다. Windows Java 전체 파일과 실제 가져온 Python/psutil 모듈·기존 bytecode/base DLL 등을558개 full pin으로 결합했다. 이는 신뢰하는 Windows OS 전체의 증명이 아니다.

Windows `PagefileUsage`는 commit이므로 Linux `VmSwap`으로 읽지 않는다. 대신 새 Java 생성 전부터 종료 뒤까지 신선한 두 전역 paging-output 원시 누계가 불변이어야 한다. 다른 앱의 출력 증가·reset·누락·시계/시간대 변경도 거부하는 보수적 조건이며, 직접적인 per-process swap 측정과 구분한다. [Microsoft commit 설명](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters), [페이지 출력 counter 설명](https://learn.microsoft.com/en-gb/troubleshoot/windows-client/performance/how-to-determine-the-appropriate-page-file-size-for-64-bit-versions-of-windows)
PDH 로컬 FILETIME을 UTC로 정규화하고 실제 수집 전후 시각·timezone/Bias/DST를 대조한다. 실제 소유 Java HANDLE의 종료 UTC보다 두 counter/query의 UTC가 뒤인지 정수100ns 단위로 확인했다. [PDH 시각 계약](https://learn.microsoft.com/en-us/windows/win32/api/pdh/ns-pdh-pdh_raw_counter)

Native R1의 실제16ms 관찰에서는 Windows의 거친 uptime/monotonic tick이 같아 도우미가 거부했다. 별도 R2에 최소25ms 관찰 간격을 추가해 실제 RED→12개 신선한 표본 GREEN과 진짜 고정 표본 거부를 확인했다. 원래 실패·모델·guard를 완화하지 않았다. R2 생성 중 CRLF 바이트 차이를 assertion이 거부한 기록도 남겼고, 아직 동결되지 않은 생성 파일만 정규화해 재검산했다.
R3는 작은 원래 조건과 TypeOK 변이를 확인했지만, 의도한 시간 속성 변이는 먼저 deadlock11로 종료해 원래 환경 판정을 미완료로 보존했다. R4의 `-deadlock`은 이 음성시험에서 시간 속성 위반13까지 확인하기 위한 조건에만 사용한다. full direct5에는 추가되지 않으며 원래16불변식·2시간 속성·FP/seed·8worker·무복구를 유지한다.

Full native 기준은 heap11GiB/RSS12GiB·Java 직전 Windows15.5GiB·실행 중3GiB·디스크50GiB/산출물96GiB/log64MiB·원래6시간/실행기22,800초다. WSL이 실행되지 않는 이 경로에서 Linux 메모리 관측을 수행했다고 주장하지 않는다. 첫 full 준비의 baseline17,593,319,424bytes와 실제 readiness 거부/exit1·job 잔량0을 보존했다. sizing/full Java는 시작하지 않았다.
별도 pre-child 실행기는 도구 컴파일·잠금 뒤 최대90초의 결정 예산 안에서17,783,848,960bytes(기존16.5GiB+64MiB)의 연속3개 표본을 요구한다. 부적격이면0으로 되돌리고 인계는한번뿐이다. 이90초는 전체 준비·CreateProcess 완료 시각의 절대 상한이 아니며 본체의6시간/22,800초와 구분한다. 본체의3회16.5GiB·매 Java 직전15.5GiB 검사는 그대로다.
세션84463·`TNATIVE_FULL_9104bd17f6f7`에서 시작 조건을 관찰했다. 상태 파일만으로 Java 실행을 선언하지 않고 실제 PID·생성 시각·명령·모델/cfg와 종료 결과를 확인한다. 이후 full을 완료하면 원래 Linux 보존 원본의 사후 대조도 필요하다. 온도12/13·8.3 진행 중·26완료/1진행/18대기를 유지한다.

- [Native 환경 시험 원시 결과](C:/Users/user/Desktop/SmartFactory/TNATIVE_SMOKE_278d6ea632d3/native-result.json)
- [같은 원래 조건·오류 검출·UTC coverage·로그/소스 독립 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r4/native-environment-root-scope-r4.json)
- [Full 조건과558개 도구 pin](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r4/full-pins.json)
- [UTC·종료/시작 거부12경계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r3/native-boundaries-root-r3.json)
- [시작 직전·coverage 시간 초과2경계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r4/deadline-boundaries-root-r4.json)
- [첫 full 시작 거부 원문](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_2a5e9f759c22/native-result.json)

최종 시작 관찰도90.788초 뒤 실제exit1/`STABLE_NATIVE_HEADROOM_NOT_VERIFIED_NO_CHILD`로 종료했다. 90개 표본의 Windows 여유는14,985,449,472–15,607,160,832bytes이고 전부17,783,848,960bytes 기준 미달·연속 횟수0이다. 실행 폴더에는 이 관찰 JSON 하나만 있으며 본체 stdout/환경/Java 결과가 생성되지 않았다. 원문SHA·558도구·32소스 불변·본체 미생성을 독립 대조한 별도 검산은exit0이다. 이 검산은 full direct5 통과가 아니다.
종료 뒤 Windows 가용14,956,482,560bytes를 다시 읽었다. 준비 프로세스가 끝난 뒤에도 여유가 회복되지 않았으므로 특정 실행기만 원인이라고 단정하지 않는다. 추가 앱 정리 가능 여부에 대한 사용자 응답을 기다리며 같은 관찰·본 검사를 자동 반복하지 않는다.
위험 평가: 제품의 queue/영속 저장/drain/Count/커서 구현은 변경하지 않았다. 프로세스 소유권/종료는 기존 job 코드와 실제5조건으로 확인하고, 새 순차 관찰·시간 변환/시작 gate는 위 경계 검사와 독립 코드 검토로 보완했다. 별도 실행기 모델을 추가하는 대신 이 좁은 변경의 실제 API/거부/정리 증거를 남겼다. 원래 필수 TLA 모델의 미완료 조건을 이 근거로 대체하지 않는다.

- [90개 native 시작 관찰·거부 원문](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_9104bd17f6f7/stable-startup-result.json)
- [Native 시작 거부·미생성·도구/소스 불변 독립 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r4/stable-startup-root-scope-r5.json)

## 8.3 진행 — Windows 전체 검사 중단 기록과 대시보드 현황 정정 (2026-11-05)

이전90개 시작 표본의 메모리 부족 기록 뒤 실제 자원 변화로 새 native full direct5가 시작됐다. `TNATIVE_FULL_45cc3e7973b7`의 실제 Java 종료 코드는1이고, 실행 기록의 경과 시간은279.438초다. 중단 이유는 `pages_output`과 `page_writes`의 전역 카운터가 바뀌거나 리셋됐다는 자원 관찰 오류다. 원래16불변식·2시간 속성의 전체 검사는 완료하지 못했고 `NATIVE_PATH_NOT_VERIFIED` / `model_result=NOT_EVALUATED`를 유지한다. 모델 반례가 확인된 결과로 바꾸지 않는다.

실패 순간의 원시 표본이 저장되지 않았으므로 카운터 증가·감소·리셋 중 어느 경우인지, 그 원인이 Java인지 다른 앱인지 확정할 수 없다. 소유 프로세스 정리 기록은 `idle_confirmed=true`, 정리 후 활성 프로세스0이다. 기존 실패 원문·부분 탐색·Task Master 상태는 보존했다.

별도 `native-windows-preparation-r5`에서는 resident·private commit·시스템 commit 여유를 제한하고 전역 paging 증가를 진단값으로 분리하는 자원 정책을 준비 중이다. 이는 앞 실행의 전역 카운터 불변 조건과 **다른 정책**이며, 직접적인 프로세스 swap0을 증명하지 않는다. 새 정책의 경계 검사·소스/도구 pin 고정·환경 검증·같은 전체 모델의 최종 검사는 아직 완료 근거가 아니다. 기존 NOT VERIFIED를 소급 PASS로 바꾸지 않는다.

Task Master 대시보드는 실제 `master` 태그와 문서를5초마다 읽고 U05완료·U04의8.3진행·전체26완료/1진행/18대기를 표시한다. ‘바로 다음 작업’의 이전 사용자 응답 대기 설명을 위 실제 실행 결과와 후속 검증 준비 상태로 정정했다. 완료된 U05도 함께 보이므로 단계 영역 제목을 ‘실행 단계별 진행 상황’으로 명확히 했다. 이번 대시보드 변경은 읽기 전용 화면·개발 기록에 한정하며 제품의 수집·저장·종료 코드와 운영 서버를 변경하지 않는다. 추가 형식 모델은 적용하지 않고 전용 HTTP·브라우저 검사를 사용한다.

- [Windows full 미검증 원문](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_45cc3e7973b7/native-result.json)
- [실제 Java 종료 코드·중단 이유·원시 로그 SHA256](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_45cc3e7973b7/direct5/execution-result.json)
- [소유 프로세스 종료·정리 기록](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_45cc3e7973b7/outer-owned-job-result.json)
- [새 자원 정책 준비 파일의 원본 대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/input-copy-map-root-r5.json)

## 8.3 진행 — Windows 자원 정책 검증·전체 시작 전 RAM 거부 (2026-11-05)

이전 N4 full 실행의 미검증 원문·553개 저장 표본·원시 로그 해시·소유 프로세스 정리와558도구/32소스를 root가 다시 대조해 exit0으로 기록했다. 저장된 표본의 최대 resident5,545,115,648bytes·최소 Windows 여유11,664,584,704bytes는 저장된 관찰 범위만 의미하며 실패 순간의 값이나 원인으로 확대하지 않는다. 원래 모델12/13·기존 NV는 유지한다.

별도 N5 정책은 실제 resident/peak resident와 private commit/peak commit을 각각12GiB로 제한하고, 물리 여유와 시스템 commit 여유를 따로 검사한다. 전역 paging 증가는 진단값으로 분리하므로 **기존 전역 불변 gate와 다른 정책**이다. 감소/reset·stale·누락·시각/시간대 오류는 계속 거부한다. 직접 per-process swap은 `UNAVAILABLE`이며 commit을 swap0으로 바꾸지 않는다. [정책·한도·체크리스트](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/README.md), [Microsoft commit/peak 정의](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters_ex), [시스템 commit 정의](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-performance_information)

실제 API를 읽는 도우미에서 실패 raw를 먼저 저장하도록 보완했다. 독립 코드 검토가 발견한 종료 시 최종 메모리 조회 뒤 deadline/storage 재검사 누락과 두 번째 API 실패 시 부분 raw 유실도 고쳤다. 늦은 최종 조회·마지막 공간 검사·두 번째 PDH raw/frequency/UTC 실패를 포함한40개 경계/제어 검사는 최종 바이트에서 exit0이다. 이40개 안에 기존28개 paging 경계가 포함되므로 합산하지 않는다. 첫 terminal-API 시험은 시험 fixture의 고정 시각 때문에 더 앞선 stale guard에 거부됐고, 시험 시각만 전진하도록 고쳐 이전 실패를 보존했다.

root의 실제 probe 검산에서 초기 PDH 준비가2초를 소비하면 baseline만 읽고도 freshness 상태가 남는 CLI 문제를 추가 발견했다. 관찰 timer를 baseline 뒤로 옮기고 후속 표본이 없으면 거부하도록 수정했다. 이전 probe 파일·root assertion 실패는 보존했다. 최종 probe는 초기화1.109초와 관찰2.0초를 구분한3개 신선한 표본·exit0이며, 이 helper 바이트에 대해40경계를 다시 실행했다. 이 준비는 full 모델이나3회 시작 기준 충족을 뜻하지 않는다.

새 native 환경 시험 `TNATIVE_SMOKE_b401cf85504a`는 실제 작은 원래 조건17,637생성/5,916고유 상태·queue0·전체2시간 속성·Java0, 의도적 TypeOK 오류 Java12와 시간 속성 오류 Java13 검출로 끝났다. actual HANDLE의 종료 뒤 OS resident/commit peak, 원시 로그, 실제 PID/생성 FILETIME, fresh UTC 종료 coverage, job 활성0과561도구/32소스를 root가 다시 읽어 exit0으로 검산했다. 작은 조건을13번째 성공으로 추가하지 않는다.

full 묶음은 root 환경 검산 코드·결과2개를 더한563파일과32소스로 고정했다. 독립 read-only reviewer도 실제563/32해시 불일치0, 원래 model/cfg·16불변식·2시간 속성·8worker·11GiB heap·각12GiB resident/commit·6시간/22,800초·무복구를 확인했다. stable 실행기는 이전 N4의 root/full SHA 두 치환 외에 전문이 같다. 순수 시작 경계4개와 실제 PowerShell parse는 exit0이다.

새 full 시작 준비는 세션17089·`TNATIVE_FULL_1908a968ed64`에서90.714초 뒤 실제exit1로 끝났다.90개 RAM 표본은16,036,446,208–16,407,785,472bytes로 전부17,783,848,960bytes 기준에 미달·연속 적격0이다. Python 본체·sizing·full Java는 생성되지 않았다. 원문·563도구·32소스와 미생성을 대조한 root 검산은 exit0이며 모델 결과는 `NOT_EVALUATED`다. 추가 RAM은 최소 관찰 기준으로1,376,063,488bytes(약1.28GiB) 더 필요했다. 디스크 공간 부족이나 모델 반례로 해석하지 않는다.

실제 프로세스 목록에서 실행 중인 Java/WSL/VM worker가 없음을 확인했고, 사용자 앱을 임의 종료하지 않았다. Codex 대화 앱을 유지한 채 미사용 앱/탭을 정리할 수 있는지 사용자에게 확인 중이다. 같은 준비 관찰을 자동 반복하지 않으며 자원 변화 뒤 새 사전 검사로 재개한다. 제품 소스·Task Master 상태·운영 서버·설치본은 이번 도구 보완으로 변경하지 않았다. 별도 실행기 모델 대신 실제 API/실패 경계/소유 정리와 독립 검토를 사용했으며, 원래 필수 TLA 모델·native 회귀를 대체하지 않는다.

- [이전 full 자원 중단 독립 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r4/native-full-resource-stop-root-r1.json)
- [최종40경계 검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/resource-boundaries-root-r3.json)
- [최종3표본 실제 probe](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/commit-resource-probe-r5-final-r3.json)
- [새 환경·오류 검출·로그·종료 peak root 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/native-environment-root-r5.json)
- [full 고정563파일·같은 원래 조건](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/full-pins.json)
- [새90개 시작 관찰 원문](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_1908a968ed64/stable-startup-result.json)
- [시작 거부·미생성·현재 바이트 root 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/startup-root-r1.json)
- [실제 실행 명령·식별값·재개 조건](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-windows-preparation-r5/RUN.md)

## 8.3 재개 — 고정 입력 불변·현재 RAM과 정리 후보 재확인 (2026-11-16)

사용자의 목표 재개 뒤 실제 작업 트리·Task Master·고정 실행 자료를 다시 확인했다. 브랜치와HEAD는 `codex/production-release-risk-validation-20261010` / `6814593a52de015229c46fc7559663f99a4042f7`이고, 하위45개 중26완료/1진행/18대기·8.3진행을 유지한다. Native R5의563도구와32소스는 전부 기존 SHA256과 같았다. OS 표기는 기존과 같은 `Windows-11-10.0.26300-SP0`이며 현재 부팅은11월16일 한국 시간08:01:55다. 소스·도구·OS 표기에 변경이 없으므로 이미 통과한 작은 모델/환경 시험·회귀를 단순 반복하지 않았다.

현재 RAM 여유는 관찰마다 변했고, 연속3표본은15,514,173,440 /15,528,374,272 /15,527,059,456bytes였다. 모두17,783,848,960bytes의 기존 시작 기준보다 작으며, 이3표본 중 가장 큰 값도2,255,474,688bytes(약2.10GiB) 부족했다. 새 full Java나 검사기를 시작하지 않았다. 기존90표본 거부·이전 부분 실행의 NV·온도12/13은 그대로다.

RAM 확보의 가능한 경로도 다시 확인했다. 11월6일 문서 변환 도구 정리 후보48개는 현재 PID/생성 시각/이름이 같은 프로세스로 남아 있지 않았다. 그중 한 PID는 다른 프로세스가 사용 중이므로 이전 목록을 종료 명령에 재사용하면 안 된다. 실제로 어떤 프로그램도 종료하지 않았다. 새로 큰 메모리를 쓰는 Python 프로세스는 별도 프로젝트의 문서 처리였고, 재관찰 중 CPU 증가와 열린 파일이 확인돼 정리 대상에서 제외했다. 이 기록에 해당 업무 자료의 내용이나 경로는 포함하지 않는다.

기존 모델·검증 속성·자원 기준을 바꾸거나 미완료를PASS로 처리하지 않았다. 현재 다음 의존 단계는8.3 완료 뒤8.4→8.5→8.6, U06→U08→U09다. RAM 여유 또는 사용자가 승인한 정리 조건이 확보되면 새 사전 검사로 같은 전체 조건을 재개한다. 이번 재개 점검은 모델의13번째 조건 완료 근거가 아니다.

- [현재 재개 입력·집계·RAM 표본 기록](C:/Users/user/Desktop/SmartFactory/RAM_PREP_20261116_43ef7474/resume-check.json)
- [이전 정리 후보의 현재 식별 대조·종료0 기록](C:/Users/user/Desktop/SmartFactory/RAM_PREP_20261116_43ef7474/proposal.json)

같은 날 후속 관찰에서 앞서 확인한 메모리 사용 Python 프로세스가 더 이상 존재하지 않음을 확인했다. 이는 해당 프로세스의 종료 관찰이며 다른 프로젝트 전체 작업의 완료 판정은 아니다. 이 실제 자원 상태 변화 뒤 기존 고정 실행기로 최대90초의 시작 관찰을 새 빈 폴더에서 한 번 실행했다. 사용자 프로그램을 종료하거나 이전 관찰 timeout을 이유로 재시작한 것이 아니다.

세션94641·`TNATIVE_FULL_4dc7355325bc`는90.748초 뒤 실제exit1로 종료했다.90개 표본은16,305,491,968–16,555,511,808bytes로 모두17,783,848,960bytes 기준 미달·연속 적격0이다. 최대 관찰에서도1,228,337,152bytes(약1.14GiB)가 부족했다. 폴더에는 시작 관찰 JSON 하나만 있으며 본체·sizing·full Java는 생성되지 않았다. 이 실행을 모델 실패나13번째 조건 통과로 계산하지 않는다.

종료 뒤 원시 SHA256·563도구·32소스와 stable 실행기 바이트를 root가 다시 대조해 exit0을 확인했다. 모델 결과는 `NOT_EVALUATED`이며 온도12/13·8.3진행·전체26완료/1진행/18대기를 유지한다. 이후 같은 시작 관찰을 자동 반복하지 않고 실제 RAM 여유 변화나 승인된 정리 조건을 기다린다.

- [후속90표본 시작 거부 원문](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_4dc7355325bc/stable-startup-result.json)
- [새 시작 거부·본체 미생성·현재 입력 root 대조](C:/Users/user/Desktop/SmartFactory/RAM_PREP_20261116_43ef7474/startup-recheck-root.json)

## 8.3 진행 — RAM 확보 후 원래 온도 전체 조건 실제 실행 (2026-11-16)

사용자 목표 재개 뒤 연속 표본의 Windows RAM 여유가 약18.9–19.0GB로 기존 시작 기준을 충족했다. 원래563도구·32소스와 full manifest(`157b2a5e…`)·stable 실행기(`4a353d6e…`)를 실제로 다시 해시 대조한 뒤, 새 빈 `TNATIVE_FULL_30d8528936de`에서 같은 실행 경로를 시작했다. 이전 거부/NV·원시 결과는 보존했고 자원 gate·모델 크기·속성을 낮추지 않았다.

세션66285의 stable 연속3표본과 본체의3회16.5GiB 검사를 통과했다. 본체 준비의 RAM 여유 최솟값은19,217,481,728bytes, 시스템 commit 여유 최솟값은117,730,758,656bytes다. 실제 sizing은 원래11GiB heap/ParallelGC의 Runtime.maxMemory10,498,867,200bytes·FP aggregate33,554,432로 확인됐다.

full Java는 한국 시간22:52:42에 생성됐으며 PID24364·생성FILETIME134393107624406012다. root는 상태 파일의 존재만으로 실행을 선언하지 않고, 실제 프로세스의 생성 시각·실행 파일·전체 명령과 held HANDLE의 생성/종료 시각·신호 상태를 대조했다. 살아 있는 해당 프로세스에서 원래 model/cfg·8worker·FP/seed·final LTL·무복구·full deadlock 검사 유지가 확인됐다. 초기 상태1개·시간 속성2branch의 fresh 탐색이 시작됐다.

현재 상태 탐색이 진행 중이다. 실행 시작·부분 탐색 수치를13번째 조건 완료로 더하지 않으며 원래12/13·8.3진행·전체26완료/1진행/18대기를 유지한다. 최종 queue0·전체 시간 속성 검사·actual Java0·컨트롤러/소유 job 정리·자원/로그/현재 소스와 원래 Linux 보존 자료/FD 사후 대조가 필요하다. source/commit 결합과8.4 이후도 남아 있다. 원래 모델6시간·실행기22,800초는 중단 예산이며 완료 예상 시각이 아니다.

- [실제 시작 조건·본체 인계 원문](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_30d8528936de/stable-startup-result.json)
- [전체 조건 실제 명령·프로세스 식별값](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_30d8528936de/direct5/owned-process.json)
- [root의 실제 생존·생성 시각·명령·held HANDLE 대조](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_30d8528936de/root-live-start-r1.json)
- [실제 heap/FP sizing](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_30d8528936de/resource-configuration.json)
- [진행 원시 로그](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_30d8528936de/direct5/stdout-stderr.log)

실제 종료 후 사용할 별도 사후 검산 도구도 준비했다. root가 원래 고정 실행기/자원 helper와 대조하면서 소유 job의 PID·실행 파일·잔류 프로세스·실제 수명, 시작 인계의 원래 pin/연속 표본, 자원 표본의 완전성·commit 산식과 최종 요약/원시 결과 대응을 보완했다. 최종 경계 검사30개·실패/오류/skip0·exit0, 세 Python 도구의 Ruff F 검사 exit0이다. 이전24개 결과도 보존했다. 검산기의 가상 전체 count와 실제 작은 환경 기록은 검산 도구 시험용이며 원래 모델13번째 실행 완료가 아니다. 이 준비에서 Java·WSL·Linux 자료 사후 검사를 새로 실행하지 않았다.

- [사후 검산 순서·실제 종료 뒤 실행할 명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-postcheck-preparation-20261116-r1/README.md)
- [최종30경계 검사와 실제 소스 해시](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-postcheck-preparation-20261116-r1/tests-result-r2.json)
- [후처리 준비 pin·미실행 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-postcheck-preparation-20261116-r1/preparation-manifest-r1.json)

## 8.3 진행 — 사후 검산기의 최종 정리 판정 수정 (2026-11-17)

전체 검사는 같은 세션66285/PID24364에서 계속 실행 중이다. 실행 중인 도구·모델·source pin·시험/자원 한도는 수정하지 않았다. 실제 종료 뒤 적용할 별도 검산기를 원래 고정 실행기와 다시 대조하면서 두 오류를 재현했다. 원래 실행기 `invoke-field-run.template.ps1`의300–322행은 여러 호출에 걸친 종료 직전 관찰을 진단 자료로 구분하고, 기존2초 한도 안의 실제 idle 관찰과 최종 job 수0으로 정리 성공을 판단한다. 기존 사후 검산기는 종료 직전 값도 모두0이어야 한다고 과도하게 요구했고, 반대로 idle 표시만 참이면 실제 마지막 drain 수가0인지 검사하지 않았다.

기존 준비본은6개 manifest SHA256 모두 그대로 보존했다. 별도 `native-full-postcheck-preparation-20261117-r2`에서 비원자적 이전 관찰/최종 정리의 구분과 실제2초 이내 first-zero 관찰을 검산하도록 수정했다. root held HANDLE의 PID·실행 파일·신호/exit0·생성/종료 시각, 강제 종료 없음·전체22,800초·최종 job 수0 조건은 유지한다. 이전 snapshot의 진단 실패를 최종 idle 근거로 차용하지 않으며 원문도 지우지 않는다. 실제 실행/정리 프로토콜이나 모델 속성을 변경한 것은 아니다.

추가한 두 fixture는 수정 전32개 실행에서fail1/error1·exit1로 위 두 문제를 드러냈다. 해당 RED의 세 소스는 기록된 SHA256과 정확히 같은 바이트로 별도 보존했다. 수정 후 최종35개·fail/error/skip0·exit0, 세 최종 Python 파일의 Ruff F 검사 exit0을 확인했다. 원래30개·이번35개와 가상 count fixture를 실제 모델/제품 시험 횟수로 합산하지 않는다. 새 Java나 WSL은 실행하지 않았다. 이 결과는 사후 검산 도구의 준비 검증이며 원래 모델13번째 조건, 실제 native/Linux 사후 검산이나8.3 완료가 아니다. 실제 종료 뒤에는 이 R2 준비본을 사용하며 현재 소스/커밋 결합도 계속 남는다.

- [원래 정책과 수정 범위·종료 뒤 사용할 R2 명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-postcheck-preparation-20261117-r2/README.md)
- [검산기 오류 재현32개·fail1/error1](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-postcheck-preparation-20261117-r2/tests-race-red-r1.json)
- [최종35경계 검사·소스 해시](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-postcheck-preparation-20261117-r2/tests-race-green-r1.json)
- [R2 준비 pin·기존6파일 보존·미실행 범위](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-postcheck-preparation-20261117-r2/preparation-manifest-r1.json)

## 8.3 진행 — 실행 중 속도 저하와 GC 관찰 (2026-11-17)

원래 세션66285/PID24364·생성FILETIME134393107624406012의 생존과 CPU 시간 증가를 반복 확인했다. 한국 시간03:40의 원시 로그는 generated543,662,245/distinct77,200,913/queue17,654,797을 기록했다. 이는 진행 관찰이며 최종 queue0·시간 속성·종료 결과가 아니다. 대기열은 탐색 중 새로 늘어날 수 있으므로 남은 전체 작업량이나 완료 예상 시각으로 환산하지 않는다.

원시 로그의03:32까지94,255bytes prefix를 SHA256으로 고정해278개 진행 행을 다시 읽었다. 첫 분석은 Windows CRLF 끝 처리 누락으로exit1·결과 미생성이었고, 줄 단위 처리 후 미해석 진행 행0으로 분석했다. 아래 값은 각 구간 첫/마지막 카운터 증분을 실제 경과 분으로 나눈 값의 반올림이며 별도 모델 성공 횟수가 아니다.

| 한국 시간 관찰 구간 | generated/분 | distinct/분 |
|---|---:|---:|
| 11월16일23:22:49–23:51:51 | 2,459,972 | 352,787 |
| 11월17일02:52:49–03:21:54 | 346,559 | 45,555 |
| 11월17일03:22:56–03:32:15 | 344,345 | 40,314 |

같은 Java 배포의 `jstat`으로 실제 프로세스 통계를 짧게 읽었다. `-gcutil`5표본, `-gccause`10표본, `-gccapacity`2표본은 모두exit0·stderr 없음·시간 제한 없음이며 전후 생성FILETIME이 원래 프로세스와 같았다. 원문10표본의Old 영역은100%였고, Full GC 집계는787→789, 누적 시간은3,448.081→3,457.190초(9.109초 증가), young GC 횟수는 불변이었다. Old current/max는 모두7,689,728KB로 표시됐다. [Java21의 필드 정의](https://docs.oracle.com/en/java/javase/21/docs/specs/man/jstat.html)에 따라 GC 압력이 속도 저하에 기여하는 관측 근거로 기록하며 유일한 원인으로 확정하지 않는다. 완료된 GC의 집계에는 관찰 창 이전에 시작된 작업이 포함될 수 있어9초 창의9.109초를 백분율로 해석하지 않는다.

현재 JAR은 릴리스tag `v1.7.4`, 내부TLC2.19·revision `5a47802b5c391f59ecdd44117981f4ff8c0656ba`다. 실제 SHA1 `bee4a54f3ee3d4afc347c3240ec2d9e93b075104`가 [공식 해당 릴리스](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4)의 배포 값과 일치한다. 그 페이지의 다중 worker 시간 속성 결함은 이 릴리스가 수정한 항목이므로 이 발견만으로 현재 실행을 무효화하거나 재시작하지 않는다. 모든 도구 결함이 없다는 보장은 아니다. 원래 sizing의FP aggregate33,554,432는 메모리 내 fingerprint 표의 산정값이며 전체 distinct 한도가 아니다. [같은 revision의 MSBDiskFPSet](https://raw.githubusercontent.com/tlaplus/tlaplus/5a47802b5c391f59ecdd44117981f4ff8c0656ba/tlatools/org.lamport.tlatools/src/tlc2/tool/fp/MSBDiskFPSet.java)은 메모리 표를 디스크 파일로 flush하는 경로를 가진다. 관측 없이 속도 저하를 디스크 또는FP 예산 하나로 귀속하지 않는다.

root는 세 진단 JSON의 SHA256·원래 로그 prefix·현재 JAR/통계 도구 hash와 실제 집계 차이를 재대조해exit0을 확인했다. 이번 관찰에서 모델·16불변식·2시간 속성·JVM 인수·6시간/22,800초·자원 한도·제품 소스를 변경하지 않았다. 읽기 통계와 기록 추가이며 실행/소유권 프로토콜 변경이 없어 새 형식 모델은 추가하지 않았다. 원래12/13·8.3진행·26완료/1진행/18대기를 유지한다. 실제 전체 모델 종료·native/Linux 사후 검산·소스/커밋 결합은 계속 남는다.

- [진행 로그 prefix·278행·구간별 속도·실제 JAR 식별](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-performance-readback-20261117-r1.json)
- [처음5표본 GC 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-gc-observation-20261117-r1.json)
- [추가10표본 GC 원인·2표본 실제 용량 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-gc-observation-20261117-r2.json)
- [진단 자료 hash·원래 로그 prefix·집계·공식 배포 hash root 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-live-diagnostic-root-20261117-r1.json)

## 8.3 진행 — 원래 온도 전체 실행의 시간 예산 중단·독립 검산 (2026-11-17)

세션66285의 실제 종료 코드1과 원래 Java PID24364의 종료를 확인했다. `native-result.json`은 `NATIVE_PATH_NOT_VERIFIED`/`model_result=NOT_EVALUATED`이며, 직접 단계의 사유는 `TimeoutError('Native checker stage time budget exhausted')`다. 고정 실행기의 `run_java`는 명목21,600초 중20초를 마지막 정리에 예약한다. 실제 단계 기록은21,580.984초, 전체 native 본체21,585.578초, 바깥 실행기21,586.365초다. 한도를 실행 중 늘리거나 현재 결과를 성공으로 변경하지 않았다.

마지막 원시 진행 수는 **generated566,184,787/distinct80,376,052/queue18,358,839**다. 초기 상태1개·시간 속성2branch의 fresh 탐색은 확인됐지만 탐색 잔량0과 최종 시간 속성 완료·Java exit0 근거가 없다. 이전 checkpoint 재개 결과를 대신 사용하지 않는다. 이번 실행은 온도13조건 중13번째 완료에 추가하지 않으며 기존12/13·8.3진행·26완료/1진행/18대기를 유지한다.

별도 실패 기록 전용 검산기를 사용해 다음을 독립 대조했다. 이 검산기의exit0은 중단 기록의 확인이며 모델 통과가 아니다.

- 원래563도구·32현재 소스의 SHA256, 실제 full 명령·모델/cfg·원시 로그 hash가 일치했다.
- direct5의 연속 자원 표본33,863개와 live 메모리 표본33,862개를 대조했다. 준비/sizing 등을 포함한 읽기 합계는 자원33,871개·live 메모리33,863개다. 각 원문·순서의 결합 hash를 결과에 보존했다.
- 저장된 표본 범위에서 RAM 여유 최솟값7,702,421,504bytes, 시스템 commit 여유 최솟값102,822,322,176bytes였다. 저장된 resident peak 최댓값12,356,595,712bytes, private commit peak 최댓값12,385,886,208bytes는 원래12GiB 상한 아래였다. private commit을 물리 RAM 또는 개별 swap으로 해석하지 않는다.
- 예산 중단으로 direct5의 `terminal-resource.json`과 `terminal-owned-memory.json`은 없다. 따라서 종료 순간까지의 최종 자원/peak 보장은 **NOT VERIFIED**이며, 저장 표본 대조로 이를 대신하지 않는다.
- 바깥 소유 job은 실제1종료·오류 없음·강제 job 종료 요청 없음, 기존2초 내 최종 idle과active0을 기록했다. 현재 OS에서도 원래 Java PID24364와 본체 PID30460이 존재하지 않음을 확인했다.
- 거짓 성공/사유 누락/미정리/잘못된 최종 idle/종료 미확인6개 변이 기록은 전부 거절했다. 새 검산기의 Ruff F는exit0이다. 이는 검산기 경계 검사이며 실제 모델 조건 수와 합산하지 않는다.

읽기 전용 실패 검산은 실행/소유권 프로토콜이나 제품의 큐·저장·종료 로직을 변경하지 않아 별도 형식 모델을 추가하지 않았다. 정상 전체 실행의 사후 검산기와 원래 실행 묶음은 수정하지 않았다. 원래 Linux 보존 metadata/FD 사후 대조·현재 소스/실제 커밋 결합과8.4 이후는 계속 남는다.

다음은 동일한 원래 전체 모델·16불변식·두 시간 속성·모든 크기와 종료 조건을 유지할 검증 실행 방법의 준비다. 독립 검토는 같은Spec의 두 순수 시간 속성을 각각 검사한 결과의 conjunction이 원래 의무를 보존할 수 있다고 판단했고, 상위Task8.3/계획에서 영구적인 단일JVM 조건을 찾지 못했다. 다만 기존 판정기는 원래cfg/argv·한 실행의2branch를 명시적으로 요구하므로 그대로 재사용하거나1branch를 몰래 허용할 수 없다. [별도 계약 초안](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/README.md)에 byte 단위 투영·두 속성의 정확한 합집합·각 전체 탐색/종료·새집계/자원 검산·원래Linux/source/commit gate를 준비 조건으로 기록했다. 논리 검토는 실행 또는 기계적 증명이 아니며 분리 실행·새판정기·새증명은 아직 구현·통과하지 않았다. 작은 모델 대체, 속성 누락, checkpoint 재개 또는 부분 결과의PASS 처리는 사용하지 않는다.

- [실제 native 미검증 요약](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_30d8528936de/native-result.json)
- [실제 단계의 종료 코드·예산 사유·원시 로그 hash](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_30d8528936de/direct5/execution-result.json)
- [바깥 소유 job의 실제 종료·정리 기록](C:/Users/user/Desktop/SmartFactory/TNATIVE_FULL_30d8528936de/outer-owned-job-result.json)
- [실패 전용 독립 검산 도구](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-budget-stop-readback-20261117-r1/audit.py)
- [고정 입력·저장 표본·정리·누락된 terminal 근거의 독립 검산 결과](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-budget-stop-readback-20261117-r1/result.json)

## 8.3 진행 — 동일 조건 분리 검증의 증명·작은 실행 경로 검산 (2026-11-17)

원래 전체 실행의 시간 제한 실패와12/13 상태를 유지한 채, 두 조건을 누락 없이 확인하는 별도 실행 경로를 준비했다. 원래 모델·전체 크기·16불변식·Spec/fairness·두 시간 속성은 줄이지 않는다. 기존2branch 판정기와 원문은 수정하지 않았다. 이번 제품 로직 변경은 없으며, 높은 위험은 새 검증 도구가 빠진 조건이나 불완전한 증거를 성공으로 수락하는 것이다. 전수 typed-list 증명은 유한 시험 바깥의 누락/중복 배제를 보완하지만 실제 실행 완료나 receipt 신뢰성을 대신하지 않는다.

| 범위 | 주 담당자가 확인한 실제 결과 | 이 결과로 완료되지 않는 것 |
|---|---|---|
| 원래 full cfg의 byte 투영·정규화된 두 결과 집계 | `projection_contract.py`의31경계 검사·exit0. 모델/cfg hash·원래 조건 이름·동일 입력 결합·서로 다른 결과·동일 상태수 조건 유지 | 임의 JSON의 self-reported 성공, 실제 로그/OS/전체 집계 판정 |
| `TemperaturePropertyCoverage` | 독립 길이/출현 수 명세·두 순서·중복/미지 이름 배제·같은Spec conjunction의4정리. 전체 Lean1597선언·exit0·미완성/추가axiom0, 기존 경고9개 유지.133개 native입력 일치, 의도적 의미 오류5/5검출·exit0 | 동적 Python 형식 거절의 증명, 실제 cfg 바이트·TLC 완료·소스/커밋 결합 |
| 작은 원래 모델의 두 singleton positive | 각각generated17,637/distinct5,916/queue0·branch1·최종temporal total5,916·실제Java0 | 원래Items5의 전체 상태 탐색·성능 또는 메모리 절감 보장 |
| 같은 작은 모델의 두 named negative | publisher 진행 제거와 caller 반환 제거가 각각 선택된시간속성의 실제counterexample·Java13으로 검출 | 실제 제품 결함 재현 또는 전체 모델 성공 |
| R4 종료·자원 독립 검산과 도구 검사 | 563도구/32소스 일치,4Java 신원·순차 수명·outer 범위·banner PID, 자원23표본/live메모리/실제terminal peak·파일hash·최종공간·job active0. 로그거절22개·readback23개·fail/error/skip0·exit0 | Linux2642보호inode/FD gate, full 집계, 현재소스/실제커밋 결합 |

초기 작은 도구R1은 singleton의 singular 출력 문법, R2는 고정 모델의LF mutation 선택 처리에서 중단됐다. 실패 원문과 실제 소스 바이트를 보존하고 회귀 검사를 추가했다. R3의 작은 실행은 끝났지만 독립 검토가 temporal 상태수 대조·live 관찰 누락/hash·outer/Java 대응·최종 공간 재검산의 부족을 찾았다. 수정 후 R4를 실제 실행하고 주 담당자가 검산했다. 최종 독립 읽기 검토에서도 이 작은 범위의 추가 수정 사항은 없었다. 검토자가 실행하지 않은 검사를 실행한 것으로 보고하지 않는다. 미기록 terminal race로 live 관찰이 비면 이 작은 검산 계약에서NOT VERIFIED이며 임의 누락을 허용하지 않는다.

현재 full runner·두 전체 결과를 검산할 집계 reader·원래Linux gate adapter는 아직 구현되지 않았다. 제안한각21,600초/부모44,400초 계약도 실행 전 검증·동결이 남는다. 이 작은 도구 wrapper의부모900초를 full 예산으로 차용하지 않는다. 새 전체 실행은 시작하지 않았고, 기존 전체 실행도 종료된 상태다. 원래12/13·8.3진행·26완료/1진행/18대기를 유지한다.

- [실행 범위·실제 명령/자료 위치·남은 full 준비 조건](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/README.md)
- [주 담당자의 전체 Lean 검사·1597선언](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/lean-root-r1/whole-result.json)
- [133개 실제 Python 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/lean-root-r1/native-vectors.json) · [5의미 변이 검출](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/lean-root-r1/mutations-result.json)
- [작은 R4 native 결과·모든 관찰 hash의 독립 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/probe-root-r4.json)
- [로그22경계 검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/probe-reader-tests-r4.json) · [독립 readback23검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/probe-readback-tests-r2.json)

## 8.3 진행 — full 실행기·판정기 동결과 실제 분리 탐색 시작 (2026-11-17)

동일한 원래 전체 조건의 두 속성을 실행할 `full_contract`·준비기·runner·소유 wrapper·native 판정기·Linux adapter를 구현했다. 모델/크기/16불변식/Spec/fairness·두 속성·deadlock·fresh 초기 상태·기존 JVM/FP/seed는 유지한다. 각 단계21,600초(기존20초 마감 예약), owned controller44,400초이며 wrapper의 전면 readiness는 별도최대90초다. native 사후 읽기600초, 기존Linux gate120초/내부FD30초는 별도다. 이전6시간 실패 예산을 소급 변경하지 않는다.

최종R6의62개 도구 검사는fail/error/skip0·실제exit0이다. 여기에는 fake-native runner9개, 실제 작은 기록의 가상 사본을 쓰는 full reader 연결10개, fake gate를 쓰는 adapter 연결5개가 포함된다. 이 수치는 실제full 탐색이나 실제Linux 보호/FD 검사를 의미하지 않는다. 추가branch를 무시하는 파서 오류를45개/fail1·exit1로 재현한 원문과 당시 소스7개를 보존했고, 모든branch가 정확히1개인지 검사하도록 수정했다. 최종 테스트 구현2개도 source closure와 qualification hash에 결합한다. 원래 resource/runtime와 C# 소유권 본문은 변경하지 않고 새부모의 고정 상한만9000→44400으로 늘렸다. 프로토콜 순서 변경이 없어 새로운 OS 소유권 형식 모델을 만들지 않았으며, 기존논리 증명과 실제native 종료/경계 검사로 이 변경 범위를 확인한다. 실제OS 전체 정확성 증명으로 확대하지 않는다.

첫full-r1 실제 실행은cfg 읽기에서Java255/controller1로 종료했다. Sizing은0이었고 초기 상태 탐색 전 `ConfigFileException / File not found`가 기록됐다. 파일은 존재했으나 모델과다른 폴더에 있었다. 실제원문·계약·입력과12개 정확한 source snapshot을 보존했다. 고정TLC resolver bytecode와 앞서 통과한 같은폴더 작은시험을 대조한 뒤, 원래모델을 byte그대로 새bundle에 포함하고 cfg와같은 폴더에서 읽도록 수정했다. 모델/hash/의무를 줄이거나 실패를PASS로 바꾸지 않았다.

현재full-r2 계약은 `030d5e12ffdc34c3f2a6212c1645a0b7f0f1d07524ea38c4ef7197fe2833a9b6`다. 원래563도구/32소스와 새12소스·세입력을 동결했다. Prepared는 child없이exit0, native Lifecycle은 정상0/비정상23/시간제한1/잔존자식17/제어프로세스종료23의5fixture와44401 거절을 확인했다. 주담당자는 실제파일과계약을 읽고6개 소유PID/FILETIME의 OS 잔류없음을 별도검산했다. 독립읽기검토도 최종도구/경로수정의 추가문제를 찾지 못했으며 검토자가 시험을 실행한 것으로 보고하지 않는다.

**실제R2 전체 탐색이 시작됐다.** 세션46696, 실행폴더 `TPAIR_FULL_120aa4ee41b0`, 첫속성 `DrainTerminates`의 Java PID37564/생성FILETIME134393396894541085다. 06:54:50한국시간 원시로그에서 같은폴더 모델/cfg 읽기·초기1상태·branch1과 실제진행을 확인했고, 동일OS신원의 CPU 증가도 확인했다. 06:54:53의첫진행은generated178,688/distinct42,069/queue22,429였다. 이는완료근거 또는남은시간계산이 아니다. 이실행의 파일·속성·한도를 수정하지않고 같은세션을 관찰한다. 두번째 `CallerReturns` 전체탐색과 두결과의 native/Linux 사후검산·현재소스/실제커밋 결합이 모두남는다. 원래12/13·8.3진행·26완료/1진행/18대기를 유지한다.

- [최종62개도구검사·정확한source/test hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-tool-tests-r6.json)
- [현재R2동결계약](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r2/contract.json) · [R2사전독립검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r2/prelaunch-root-r1.json)
- [실제R2첫Java신원·전체인수](C:/Users/user/Desktop/SmartFactory/TPAIR_FULL_120aa4ee41b0/DrainTerminates/owned-process.json) · [실제진행로그](C:/Users/user/Desktop/SmartFactory/TPAIR_FULL_120aa4ee41b0/DrainTerminates/stdout-stderr.log)
- [실패R1원문](C:/Users/user/Desktop/SmartFactory/TPAIR_FULL_717edb409307/DrainTerminates/stdout-stderr.log) · [실패R1소스대응표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r1/sources/source-map.json)
- [실행기·사후검산·범위/시간계약](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/README.md)
- [같은R2실행의 실제종료 뒤 사용할native/Linux 명령·최종소스결합 절차](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r2/AFTER.md) — 실행준비이며 사후검산은 아직 실행하지 않았다.

## 8.3 진행 — 같은 전체 탐색의 속도 저하 진단 (2026-11-17)

12:19:40 한국시간에도 세션46696의 첫 `DrainTerminates`가 같은 PID37564/생성FILETIME134393396894541085로 실행 중임을 확인했다. 직전 원시 로그12:19:20은 generated1,154,533,394/distinct161,417,914/queue31,716,516이다. 이는 탐색 진행만 확인하며 최종 temporal 검사·queue0·Java 종료를 뜻하지 않는다. 두 번째 `CallerReturns`는 아직 시작하지 않았다.

11:45 이후 탐색 속도가 낮아져, 실행 조건을 바꾸지 않고 설치된 JDK21의 `jstat`으로 짧게 읽었다. 첫 일반 PID 접속 실패, 잘못 결합된 진단 인수, 파일 URI 접속 실패를 각각 별도 원문으로 보존했다. 최종 진단은 관찰 프로세스의 TMP/TEMP만 대상의 분리된 임시 경로로 맞추고, 관찰기 자신의 shared perfdata 생성을 막는 `-J-XX:+PerfDisableSharedMem`을 사용했다. 대상 Java의 인수·환경·모델·정책·시간/메모리 한도는 변경하지 않았다. 실제 관찰 두 프로세스는 각각 exit0·timeout 없음·stderr 없음으로 끝났으며, 전후 대상 생성 시각도 일치했다.

| 진단 범위 | 실제 확인한 값 | 해석의 한계 |
|---|---|---|
| `gccause` 8표본 | 7.1초의 timestamp 간격에서 old space 모두100%, full GC 횟수205→207·누적 시간1129.165→1134.255초 | GC 압박이 속도 저하에 기여하는 정황이다. 유일한 원인이나 해당 구간의 정확한 GC 시간 비율을 확정하지 않는다. |
| 원래 진행 로그의 선언된 두 구간 | 11:34:09–11:43:10 약496,012 distinct/min, 11:45:16–12:18:19 약69,494 distinct/min | 실제 두 끝점의 상태수·시간 차이다. 남은 상태수나 완료 예정 시각을 추정하지 않는다. |
| 별도 독립 진단 readback | native Python 실제 exit0. 원래563도구/32소스·새12소스·입력3개·준비 근거9개·도구검사1개 hash를 streaming 재검산. 실제 Win32 handle의 생성FILETIME·생존·전체 JVM 인수·임시 환경 일치 | 진단 원문과 현재 입력/신원만 확인했다. 원래 full native collector와 Linux gate를 실행한 것이 아니며 모델 결과는 계속 `NOT_EVALUATED_BY_THIS_DIAGNOSTIC`이다. |

진단 수집 원문과 읽기 검산은 별도 `TPAIR_DIAG_20261117_cf4350003750`에 보존해 실행 폴더의 증거 목록을 바꾸지 않았다. 원문R4 SHA256은 `9290f3201bce7ea40abb4472affd5f308dfe69b2d44325ba79c6056c9e70f8fc`, 독립 readback은 `57b74afb035c20ccc5f07e82718d916a96ea676db5357e09241aae6f709ac8b6`이다. 도구 의미는 [Oracle jstat21 설명](https://docs.oracle.com/en/java/javase/21/docs/specs/man/jstat.html), 임시 경로를 찾는 원리는 [OpenJDK21u Windows 구현](https://raw.githubusercontent.com/openjdk/jdk21u/master/src/hotspot/os/windows/perfMemory_windows.cpp)과 대조했다. 후자는 설치 DLL과 동일 바이트라고 주장하지 않는다.

대시보드 연결과 API 응답을 다시 확인했으며, 현재 실행을 중단하거나 다시 시작하지 않는다. 같은 세션의 실제 종료까지 관찰하고, 시간 한도 종료를 포함한 최종 원문에 따라 다음 조치를 판단한다. 원래12/13·Task8.3 진행·26완료/1진행/18대기를 유지한다. 이 진단 때문에 신규 제품 검사나 형식 검증 통과를 추가하지 않는다.

- [최종 진단 원문](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/observation-r4.json) · [독립 진단 readback](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/root-r1.json)
- [진단 검산 소스](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/readback.py) · [현재 전체 탐색 원문](C:/Users/user/Desktop/SmartFactory/TPAIR_FULL_120aa4ee41b0/DrainTerminates/stdout-stderr.log)

## 8.3 진행 — 검증 도구의 OOM 복구 오류 재현과 즉시 종료 옵션 검증 (2026-11-17)

속도 저하 진단 중 고정된 TLC1.7.4 JAR의 `NodePtrTable.grow`를 실제 `javap` 출력과 공식 소스에 대조했다. 두 배열의 필드를 순서대로 교체하는 도중 두 번째 할당이 실패하면, OOM catch의 재귀 복구가 이미 교체된 첫 배열을 이전 키로 사용한다. 이 위험을 SmartFactory 제품 오류나 현재 full 실행에서 발생한 사실로 단정하지 않고, 원본 JAR의 공개 `put/get`만 사용하는 별도64MiB Java 프로세스에서 재현했다. JAR·원래 모델·제품 코드는 변경하지 않았다.

| 구분 | 실행한 조건과 실제 결과 | 의미 |
|---|---|---|
| 원본 도구의 대조 조건 | 표 capacity800,000·기존600,000키·padding0MiB. 추가1키와 이전600,000키를 모두 조회해600,001개 보존·exit0 | 작은 정상 조건의 대조이며 전체 TLC 통과가 아니다. |
| 원본 도구의 OOM 조건 | 같은 표·동일 key/value, padding22/24/26/28MiB의 네 조건. 공개 `put`이 반환했으나 이전600,000개 조회가 모두 달랐고 표 count는2였다. 각 실제exit23·timeout 없음. 원본 복구의 `System.gc()` 기록도 확인 | 원본 검증 라이브러리에서 `reproduced`다. 실제 SmartFactory 데이터60만건의 손실이나 현재 full의 해당 경로 진입을 뜻하지 않는다. |
| 즉시 종료 옵션 대조 | 같은 입력/클래스/원본 바이너리에 `-XX:+ExitOnOutOfMemoryError`만 추가. 정상 조건은 같은600,001개 보존·exit0. 네 OOM 조건은 모두 JVM의 명시적 OOM 종료 문구·exit3·결과 반환 없음·복구 `System.gc()` 없음 | JVM이 이 heap OOM을 catch 복구 전에 실패로 끝내는 native 자격 검사다. 라이브러리 자체를 수정한 것이 아니며 성능 개선·전체 도구 정확성 증명도 아니다. |

원래 재현 수집기·옵션 수집기·별도 readback은 각각 실제exit0으로 끝났다. 여기서 수집기0은 네 오류의 재현과 실제child23/3을 검산했다는 의미다. 모델 또는 제품이 통과했다는 의미가 아니다. 독립 readback은 source/컴파일된class/JRE·JAR hash, 모든 원시 stdout의 결과와 argv 차이, 실제child exit·시간/오류·현재32소스·동결R2 계약을 대조했다. Root SHA256은 `911fbdc09fa18d150d0e6221c24775b680b4f5ce5d731c8aaa27a3f8b580f9db`다.

공식 [TLC1.7.4 원본](https://raw.githubusercontent.com/tlaplus/tlaplus/v1.7.4/tlatools/org.lamport.tlatools/src/tlc2/tool/liveness/NodePtrTable.java)의 해당 할당/catch 순서를 설치 JAR의 바이트코드와 대조했다. [OpenJDK21u의 OOM 처리](https://raw.githubusercontent.com/openjdk/jdk21u/master/src/hotspot/share/utilities/debug.cpp)는 옵션이 활성화되면 종료 훅 없이 exit3을 수행한다. 이 종료에서는 TLC의 정상 마감/완료 근거를 기대하지 않으며, 소유 wrapper가 실패·정리를 기록해야 한다. 이 wrapper 경로의 옵션 포함 실검증과 새 계약 동결은 아직 남는다. OpenJDK 소스와 설치 DLL 전체의 동일성이나 JVM 전체 정확성을 증명한 것으로 확대하지 않는다.

**현재R2는 여전히 원래 인수로 실행 중이며 옵션을 추가하지 않았다.** 이 실행이 `NodePtrTable`을 사용하거나 해당 OOM catch에 들어갔는지는 위 재현만으로 확정되지 않는다. 앞선8표본의 GC cause는 Allocation Failure/Ergonomics였지만, 짧은 표본으로 전체 실행의 OOM 부재를 증명하지 않는다. R2가 실제로 끝나면 원문·종료·정리를 보존하고, 이 위험을 배제하지 못한 결과를 새로운 최종PASS로 채택하지 않는다. 다음 실행 전에 OOM 즉시 실패 처리와 현재 문제를 실제로 개선할 자원 설정을 각각 검증·동결해야 하며, 같은 조건을 자동으로 반복하지 않는다. 기존12조건 및 이미지의 완료 근거는 보존하며 적용 범위를 구분해 검토한다. Task8.3과 전체 목표는 계속 미완료다.

- [원본 도구의 실제 오류 재현](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/nodeptr-oom-result-r1.json) · [즉시 종료 옵션 실측](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/nodeptr-oom-guard-r1.json)
- [독립 readback·정확한 바이트/원시 결과 대응](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/nodeptr-root-r1.json) · [검산 소스](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/read_nodeptr_results.py)

## 8.3 진행 — R2 시간 한도 종료와 정리 검산 (2026-11-17)

세션46696은 실제exit1로 종료했다. `DrainTerminates`의 actual Java exit도1이며 종료 사유는 `Native checker stage time budget exhausted during final bounds`다. 단계의21,600초 중20초 마감 예약을 뺀21,580초가 유효 예산이며, 실제 단계 경과는21,582.453초, owned controller는21,587.659초였다. 정상 완료나 OOM 오류로 바꾸어 기록하지 않는다.

마지막12:54:11 원시 진행은 generated1,172,863,174/distinct164,003,809/queue32,078,011이다. 최종 temporal 완료와 queue0에 도달하지 못했고 두 번째 `CallerReturns`는 시작하지 않았다. paired 결과는 `NOT_VERIFIED / model_result=NOT_EVALUATED`다. 소유 wrapper의 held root는 실제exit1·signaled를 기록했고 job drain의 active0과 cleanup 뒤 active0을 남겼다. 독립 Win32 조회에서도 controller·sizing PID는 없었고 원래 Java37564는 같은 생성FILETIME의 signaled 상태임을 확인했다. signaled는 종료된 프로세스를 뜻하며 실행 중으로 다시 계산하지 않는다.

추후 도구 수정으로 이번 실행의 바이트가 없어지지 않도록, R2 실행/증명 source closure12개104,809바이트를 새 `full-r2/sources`에 그대로 보존했다. 원래563도구·32소스 및 R2 계약을 먼저 검산하고 원본/사본 hash를 대조했다. source map SHA256은 `b499bab6cfab8fbe9fae4f8eec4dca3e5a716220d3ba2c2ebef7216110d3bb52`다. 원래 실패 자료나 모델 입력은 덮어쓰지 않았다.

실패 전용 독립 검산R1은300초 읽기 예산을 소진해 실제exit1로 끝났고 성공 결과를 만들지 않았다. 실패 원문·소스는 그대로 보존했다. R2는 실패 수용/프로세스 판정 함수의 AST를 동일하게 유지하고, 실패 자료를 읽는 예산만900초로 선언했으며 진행 출력도 추가했다. 세션10628은 실제76.218초·exit0으로 끝났다. 이 시간 변경은 원래 full 단계·양성 native 판정기600초·Linux gate120초/내부FD30초의 변경이 아니다.

독립 검산은 원래563도구/32소스·새12소스·입력·준비 근거와 R2 source 사본을 대조했고, 저장된 자원33,376표본·메모리33,368표본의 신원·순서·범위 및 chain hash를 읽었다. 마지막full 단계의 자원33,368개·live메모리33,367개를 포함한다. 저장 prefix의 최소 가용RAM은3,384,168,448바이트, 최대 기록 peak resident는12,318,466,048바이트·private commit은12,361,236,480바이트였다. 이는 종료 순간까지의 자원 보장이 아니다. `terminal-resource.json`·`terminal-owned-memory.json` 두 근거가 없어 최종 자원/peak는 `NOT_VERIFIED`다. 실패-only 판정기에 심은 잘못된 성공/종료/정리 기록6개는 모두 거절했다. 최종 readback SHA256은 `f6e613e13307d21a3a1d23141d3d07a23e681c8f50efd981f988b394521635dd`이며 상태는 `R2_BUDGET_STOP_CONFIRMED_MODEL_NOT_VERIFIED`다. reader exit0을 모델PASS로 바꾸지 않는다.

다음은 OOM 즉시 실패 처리의 실제 소유wrapper 경로와 자원 배분을 검증·새 계약으로 동결하는 작업이다. 이번 시도는 자동 재실행하지 않는다. 원래12/13과 Task8.3 진행 상태를 유지하며 native 양성 판정기·Linux 사후 gate는 실행하지 않았다.

- [실제 단계 종료](C:/Users/user/Desktop/SmartFactory/TPAIR_FULL_120aa4ee41b0/DrainTerminates/execution-result.json) · [paired 미완료 결과](C:/Users/user/Desktop/SmartFactory/TPAIR_FULL_120aa4ee41b0/paired-result.json) · [소유 controller 종료/정리 기록](C:/Users/user/Desktop/SmartFactory/TPAIR_FULL_120aa4ee41b0/outer-owned-job-result.json)
- [보존한 정확한12소스](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r2/sources/source-map.json) · [300초R1 검산 실패 원문](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/paired-budget-stop-failure-r1.json)
- [독립 실패 검산R2·모델 미검증](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/paired-budget-stop-root-r2.json) · [실제 검산 소스](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/read_paired_budget_stop_r2.py)

## 8.3 진행 — OOM 가드 코드 반영과 서브3개 병렬 검토 (2026-11-17)

실제 OOM 오류 재현 뒤, full JVM 인수에서 보호 옵션이 빠진 것과 reader가 그 실행을 거절하지 못하는 것을2시험·4실패·실제exit1로 고정했다. 당시 바뀐 시험2개와 원문을 보존했다. `jvm_arguments`와 `sizing_arguments`를 한곳에서 구성해 sizing/full 두 속성에 `-XX:+ExitOnOutOfMemoryError`를 넣고, native reader도 같은 정확한 인수를 요구하도록 수정했다. 관련3시험은 실제exit0이다. 이는 fake-native/가상 reader를 포함한 해당 도구 계약의 좁은 결과이며 실제 소유wrapper의 OOM 종료·메모리 배분·새 전체 qualification/계약 동결은 아직 남는다. 새 full을 실행하지 않았다. 원래 모델/상수/속성·제품 코드·서버 상태는 이 변경으로 수정하지 않았다.

사용자의 병렬 활용 검토 요청에 따라 기존2개 에이전트를 재사용하고1개를 추가해, 주담당과 서브3개의 동시 읽기 전용 검토를 실제 수행했다. 실행기 결합, U04/U06의 계약·파일 경계, U08/U09의 검사/빌드/Git 의존을 나누어 읽었다. 주담당은 Task Master 선행 관계, 공통 recorder 상속, CSV-only 판정 범위, 공유 시험 AppData, 배포 스크립트의 공유 경로/venv 변경과 clean build provenance 조건을 직접 확인했다. 세 검토자는 파일 수정·시험·서버/VM/Git 쓰기를 실행하지 않았다.

[실행계획5.1](../01-plan/features/http-persistence-taskmaster-20261028.plan.md#51-서브에이전트-병렬-검토-운영-2026-11-17)에 최대3서브의 분석 분담과 주담당의 순차 통합/실행·동결 관문을 기록했다. 현재 지침의 독립 조회 병렬 범위를 유지하며 같은 파일의 병렬 수정, Task 선행 조건 생략, 다중 full/공유 빌드 실행으로 확대하지 않는다. 원래12/13·8.3진행·26완료/1진행/18대기는 그대로다.

- [OOM 가드 누락 RED 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/oom-guard-red-r1.log) · [당시 시험 소스](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/red-sources-r1/record.json)
- [관련3시험 GREEN 원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/oom-guard-green-r1.log)

## 8.3 진행 — 병렬 검토 재확인과 runtime 신원 보완 (2026-11-17)

현재 도구의 동시 슬롯은 주담당1+서브3이다. 세 서브에 실행기 신원/음성 fixture, U04 8.4의 독립 파일 대조, U06의 공개 계약/화면 소비를 각각 읽기 전용으로 맡겨 모두 반환받았다. 주담당은 CSV 전용 validator의 전체무결성 `NOT_EVALUATED`, service의 health 허용목록과 프런트 타입을 직접 대조했다. 온도/이미지 생산 trace와 실제 fact/JPEG의 결합, 저장 상태의 API/화면 전달은 후속 미완료이며 이번 사전 분석으로 완료 처리하지 않았다. 공통 파일 수정·검사·자원 사용·서버 상태 변경은 병렬로 분산하지 않는다.

실제 소유wrapper의 runtime R1은 compiler→flags→sizing→probe 순서로 normal0/OOM3을 수집하고 wrapper0으로 끝났지만, 독립 reader가 venv launcher와 실제 interpreter의 PID를 같다고 가정해 exit1을 반환했다. 양성 `runtime-root-r1.json`은 생성되지 않았다. 기존4소스 snapshot과 이 실패를 보존했다. PID 비교를 삭제하는 대신 Win32 HANDLE의 self/직접 parent PID·생성FILETIME·실제exe, 실제 parent와 C# held root의 일치, root→self→첫 compiler 수명, job 상속 및 고정된 두 exe hash를 결합했다. 최종 reader는 원래root와 interpreter의 종료를 각각 확인하며 normal0/OOM3·강제종료없음·first-zero drain/active0·네 단계 argv/resource/terminal/peak 검사를 유지한다.

새 runtime R2의 실제 compiler/flags는 각각0이다. 다음 sizing 실행 직전의 가용RAM16,597,938,176바이트가 기존15.5GiB 시작 하한16,642,998,272바이트에45,060,096바이트 미달해 Java를 만들기 전에 중단됐다. OOM case는 시작하지 않았고 실제outer1이다. 저장된 직접 부모 신원은 일치하며 원래root/interpreter 종료와 job active0을 별도로 확인했다. 이는 실패 정리 확인이며 runtime 자격 검증 완료가 아니다. 이후10개 읽기 표본도 기존 안정 시작 기준17,783,848,960바이트에 못 미쳐 새로운 실행을 시작하지 않았다. RAM 기준을 낮추거나 사용자 프로그램을 종료하지 않았다.

최종 도구 검사 `test_full_tools.py --output .../full-tool-tests-r7.json`은87개·0fail/error/skip·실제exit0이다. 현재13도구+3Lean 근거의16소스 hash에 결합했으며 log SHA256은 `b0cf8a4c31b52723e8c45250e4deaaf112e6192982c5e21c21efb2f4ef278e20`, 결과 record SHA256은 `50fae4719d878cb811f8c9f6326cc67c8c47910c1db43af1cfc9d7dc0c259c76`다. 추가22개는 lineage/log/가상4phase reader의 검증으로 실제 OS 실행·TLC 전체 결과를 대신하지 않는다. 중간 fixture의 가상manifest 누락에 따른1ERROR는 fixture를 보완한 뒤 최종 상태에서 재검사했다. 이 오류를 제품 결함의 RED로 주장하지 않는다.

최종 Python10파일을 명시해 Ruff의 실제 파일 목록을 먼저 확인한 뒤 `ruff check --no-cache --select F`를 실행해exit0을 확인했다. 디렉터리 단독 검사에서는 ignore 설정으로0파일이 검색돼 그 결과는 검사 근거로 쓰지 않았다. 같은10파일의 AST parse, 두 PowerShell wrapper의 parse errors0, 관련 문서/도구의 `git diff --check` exit0도 확인했다. R7의16소스 hash를 현재 파일과 다시 대조했으며 AGENTS·gitattributes·Task Master 원문·HEAD와stash6개는 그대로다. 진행 대시보드 API도HTTP200·45/26/1/18을 반환했다. 이 검사들은 최종 전체health나 새 설치본 검증이 아니다.

위 변경은 관찰·인수 구성·실행 결과 검산 코드다. 원래 소유job/C# 종료 프로토콜과 제품의 큐/영속 상태 전이는 바꾸지 않았다. OS HANDLE의 실제 부모 신원은 작은 순수 상태 모델로 입증할 수 없어 별도 새 모델 대신 실제 신원 관찰과 잘못된 부모/시각/exe/종료/근거를 거절하는 회귀 검사로 범위를 확인한다. 원래 모델/속성 검증은 그대로 필수이며 마지막 전체 조건은 계속 `NOT VERIFIED`다. 실제 runtime 양성 독립 판정·새 lifecycle/계약·두full·Linux 사후 gate·현재소스/커밋 결합을 마치기 전8.3은 완료하지 않는다. 전체health·빌드·설치·서버 조작·Git 쓰기는 실행하지 않았다.

- [R1 reader 실패와 정확한 명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-readback-failure-r1.json) · [원문](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-readback-failure-r1.log)
- [R2 RAM 중단·신원/정리 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-resource-stop-root-r2.json) · [후속10개 읽기 표본](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-readiness-r3.json)
- [최종87개 도구 검사 record](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-tool-tests-r7.json) · [전체 로그·실제 종료 코드와 명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/full-tool-tests-r7-execution.json)

## 8.3 진행 — 최종 실행기 자격 검증 완료·전체 시작 RAM 미달 (2026-11-17)

직전 턴은 신원 보완·87개 도구 검사로 실제 진전이 있었으며 이번 재개 시 RAM18,787,373,056바이트와 Java/Lean 실행0을 확인했다. 새 runtime R3에서 실제normal0/OOM3·독립 reader0을 확보했지만, 병렬 읽기 검토에서 최적화Python 차단·실제root 수명 한도·종료 관찰 형식/음수 시간 guard 누락을 발견했다. 당시16소스159,365바이트를 별도 보존했고 source-map SHA256은 `ec892c557fc9ac84d29f4fb7694654af2b37e2bff1d0fc5e501c559bf5d0b0f5`다. 누락6시험은8fail/2error·실제exit1로 재현했다. 실제 정상/OOM 원문이 잘못됐다고 바꾼 것이 아니라 판정기의 거절 조건을 보완한 것이다.

runtime의 준비/manifest 진입에서 원래assert 함수 호출보다 먼저 비최적화Python을 강제하고, 실제held root 수명180초와 snapshot schema·비원자적 관찰 표시·모든drain 시간0이상을 요구하도록 수정했다. 실제 `-O`와 `PYTHONOPTIMIZE=1` child도 결과 생성 전에 거절하는 것을 확인했다. 최종 도구R8은95개·0fail/error/skip·exit0이며 현재16소스뿐 아니라 실제 시험에 쓰인runtime fixture102개 hash도 결합한다. record SHA256은 `ce2bd24ccc73397806b326aaf289f129a0045e6908852610f4ea577033ffc612`다. Ruff F는 명시한Python10파일 exit0이다. 이 도구 검사를 제품/전체health/모델 완료로 확대하지 않는다.

최종 소스를 새 runtime R4로 동결해 실제소유 경로를 다시 실행했다. normal의 compiler/flags/sizing/probe는0/0/0/0, OOM은0/0/0/3이며 wrapper는0으로 끝났다. 독립 판정도실제exit0이다. self/직접parent/held root의PID·생성시각·실제exe·두exe hash, 네phase 순차 수명/argv/log/class, 실제자원/최종peak·두 원래 프로세스 및8child 종료·job active0을 확인했다. root SHA256은 `fa92741f740acd6ba64fdfc47a857f0e6d7d62c659524ab886aca728016f5997`다. 유효JVM은11GiB/ParallelGC/NewRatio7/ExitOnOOM이며 실제sizing의aggregate table은33,554,432로 유지된다. 명목MaxHeapSize와Runtime.maxMemory를 같은 값이라고 하지 않는다. 이 자격 결과는 `NOT_EVALUATED / original condition0 / whole_task_pass=false`로 모델 결과와 구분한다.

이어 새full-r3 계약과 원래소유 함수의 시간 상한87,600초를 적용한 lifecycle을 검사했다. 정상0·오류23·시간초과1·자손잔류17·제어기종료23의5조건과 정리/잔류0을 확인했고87,601초는 child 생성 전에 거절했다. 주담당의계약/최종R8/원래563도구·32소스/111개 lifecycle·runtime 근거 대조도 통과했다. 계약 SHA256은 `7371ba68d291f436b4341a5798b33c81dc681f576417007338fddc8056725633`, 원래16소스165,093바이트의새사본 map은 `b2bfd8519ad103c42d4ec50c7e0aa05f668e8e4e34cec1ca779153276ef34ac4`다. 동일모델/입력·16불변식·두시간속성은 유지하고, 각43,200초/부모87,600초의계산예산·NewRatio7·OOM즉시실패 옵션만 새계약으로 고정했다. 원래자원/디스크/로그 한도는 낮추지 않았다.

전체 시작 세션31131은90.742초·실제exit1로 끝났다. 90개 native 표본의 가용RAM은17,197,686,784–17,343,250,432바이트로, 안정 시작 기준17,783,848,960바이트를 충족한 연속 표본은0개다. 따라서 `HEADROOM_NOT_VERIFIED_NO_CHILD`이며 모델Java·owned body는 생성되지 않았다. `TPAIR_FULL_ad85f20d294a`에는 이 거절 결과1파일만 있다. 새 본체가 실행 중이라고 표시하거나 같은 비어 있지 않은 폴더를 재실행하지 않는다. 종료 뒤 잔류 검증 프로세스도 없었으며 Hyper-V/WSL이나 다른 사용자 프로그램을 종료하지 않았다. 사용하지 않는 앱 정리가 가능한지 사용자에게 확인했으며, 기존 기준을 충족하는 새 관찰이 있기 전 무조건 재시도하지 않는다.

이번 변경은 실행기/판정기의 guard이며 기존 큐·CSV·제품 상태 전이와 C# 소유/정리 프로토콜을 바꾸지 않았다. 원래 고정 native 취득 코드가 종료 확인 뒤 held handle로 Win32 peak를 다시 읽는 순서를 직접 대조했다. 이 코드와 OS 취득을 신뢰하는 범위의 검증이며, 여러 raw를 함께 다시 쓴 경우의 무변조 증명으로 주장하지 않는다. 같은 peak가 정상일 수 있으므로 같다는 이유로 거절하지 않는다. 새 상태 모델로 이 OS 사실을 증명했다고 하지 않으며 원래 형식 검증 조건은 그대로 유지한다.

현재 실행기/도구/새 lifecycle 준비는 완료했지만 두full·최종 native 판정·원래 Linux 보존/FD gate·현재 소스/실제 commit 결합은 미완료다. 원래12/13·Task8.3진행·26완료/1진행/18대기를 유지한다. U04 후속·U06·U08·U09도 남으며 서버 조작·설치·VM 변경·전체health·Git 쓰기는 실행하지 않았다.

- [추가guard RED6시험 원문·명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-guards-red-r1.json) · [최종95개 검사·실제종료코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/full-tool-tests-r8-execution.json)
- [최종runtime R4 독립판정](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-root-r4.json) · [실제명령·exit0](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-readback-r4-execution.json)
- [새계약·lifecycle준비판정](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/preparation-root-r1.json) · [정확한16소스사본](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/sources/source-map.json)
- [90표본·시작거절대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/startup-refusal-root-r1.json) · [실제세션종료코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/startup-session-r1.json) · [범위·후속절차](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/README-R3.md)

## 8.3 대기 — RAM 조건 재확인과 목표 차단 감사 (2026-11-17)

직전 턴은 최종 도구95개·실제 runtime R4·새 lifecycle5조건 완료로 진전이 있었다. 이번 재개에서는 새 실행을 시작하지 않고 현재 상태를 재확인했다. 준비된16소스/fixture102개와 계약·runtime root hash는 그대로다. Java/Lean 실행과 남아 있는 pair 검증 프로세스는 없으며, 앞선 전체 세션31131은 실제exit1로 끝난 상태다. 종료된 세션을 실행 중으로 보고 재관찰하지 않았다.

추가12개 읽기 전용 RAM 표본도17,447,051,264–17,470,070,784바이트로 기존 안정 시작 기준17,783,848,960바이트에 모두 미달했다. 현재 상태를 확인한 진단 세션36251은 실제exit0으로 종료했다. 원래 미달 표본·기준·모델Java 미생성 사실은 바뀌지 않아 이번 재개는 새로운 구현 진전으로 집계하지 않는다.

Task Master 원문에서8.4는8.3, U06은U04, U08은U04/U06, U09는최종U08에 의존함을 다시 확인했다. 같은 가용RAM 조건이 원래 사용자 턴과 두 연속 재개에서 반복됐으며, 남아 있는 소유 프로세스 정리로 회수할 자원도 없다. 사용 중인 문서/앱의 종료 가능 여부에 대한 사용자 답변 또는 실제RAM 여유 변화가 필요하다. 원래 기준·선행 관계를 낮추거나 사용자 앱·Hyper-V/WSL을 임의 종료하지 않는다.

전체U01–U09 목표는 완료가 아니라 `blocked`로 기록할 조건을 충족했다. Task Master는 완료26/진행1/대기18과8.3미완료를 유지한다. 재개 조건은 원래RAM 기준을 충족하는 상태이며, 같은 검증된 계약을 새 빈 폴더에서 사용한다. 이미 완료한95개 도구 검사·실행기·lifecycle을 자동 반복하거나 준비 자료를 재빌드할 필요는 없다. 두full·native/Linux/소스commit 관문과 U04 후속·U06·U08·U09는 계속 남는다.

- [세 연속 턴 차단 감사·현재 표본·실제 의존관계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/blocked-audit-20261117-r1.json)

## 현재 상태

**U05 및 U04의8.1·8.2 완료, 8.3 진행 중**이다. 하위26개 완료·1개 진행·18개 대기이며 U04/U06/U08/U09의19개 하위 단계가 남는다. 별도A01은 집계 밖이다.
U04의 온도와 이미지 생산/접수/영속 trace 연결은8.1·8.2의 실제 파일/ID·native·한정 모델·커밋 대조로 범위를 확인했다. 전체 필수 출력/validator/마감은8.3–8.6에 남는다.
전체health·설치본·master/원격 반영·서버 배포는 완료되지 않았다.
AGENTS·감사 원본·stash6개·기록된 개발 자료24개는 보존했고, Task Master는 승인된 상태/갱신 시각/완료 집계만 변경했다.
24개 사후 inventory는 비격리 시험 사고 이전 바이트 보존 증거가 아니다. 기존FAIL/INCOMPLETE와 원시 관찰도 모두 보존한다.


## 8.3 재개 — 시각 역행 원인 대조와 RAM 실행 조건 실측 (2026-11-17)

사용자의 미사용 앱 종료 응답으로 목표를 active로 재개했다. 이전 blocked 감사는 당시 기록으로 보존하며 새 재개의 차단 횟수로 이어 세지 않는다. ChatGPT.exe의 실제 경로는 현재 Codex 앱의 WindowsApps 패키지였으므로 별도 미사용 앱으로 종료하도록 안내한 것은 정정한다. Codex·MCP·사용 중 서비스는 종료하지 않았다.

새 시도2 `TPAIR_FULL_7442f58088d2`는 RAM 미달·실제 exit1·Java 미생성이다. 시도3 `TPAIR_FULL_77b721026591`는 안정 시작 3표본과 실제 sizing을 통과해 DrainTerminates Java가 시작됐으나, 26.969초에 기존 clock/resource guard가 중단했다(실제 Java/controller exit1). 표본47→48의 query UTC는 9.7135828초 역행했고 monotonic은 0.985초 증가했다. Windows Time-Service 이벤트6351의 SET_TIME은 06:33:11.750Z→06:33:00.381Z이며, TickCount750859가 표본47의749890과 표본48의750875 사이에 위치한다. 이벤트 변경량과 표본 역행량은 같다고 주장하지 않는다. 원래 guard를 우회하거나 역행 표본을 버리지 않았다. 최종 자원/peak 근거와 전체 모델 결과는 NOT VERIFIED다.

이후 원래 predicate를 사용한 60초 관찰은 117표본·59.515초·실제 exit0이었다. 이는 짧은 시각 안정성만 입증하며 향후 장시간 실행을 보장하지 않는다. 시도4 `TPAIR_FULL_d71cc2deac33`는 90개 RAM 표본이 원래 안정 시작 기준에 미달해 child 없이 exit1로 종료했다. 현재 살아 있는 전체 검증 프로세스는 없다. 관리자 읽기 전용 Hyper-V 조회도 실제 exit0이며 시험 VM은 Off·MemoryAssigned0·외부 네트워크0이다. VM을 정지/저장하거나 시스템 시각·서비스 설정을 바꾸지 않았다.

실행 메모리 후보는 heap9984MiB/NewRatio63, resident·private cap10.75GiB, runtime 여유3GiB, Java prelaunch14.25GiB, body15.25GiB, controller 시작 전15.3125GiB이다. 원래 추가 startup reserve1GiB와 handoff64MiB를 유지하며 기존 기준과 동일한 자원 계약이라고 표현하지 않는다. 기존563파일·모델·상수·16불변식·두 시간속성·8workers·시간/시각/종료/디스크 관문은 변경 대상이 아니다. 후보는 아직 채택·자격 검증하지 않았다.

후보 JVM의 실제 flags/sizing 두 프로세스는 각각 exit0·강제종료 없음이다. MaxHeapSize10,468,982,784·MaxNewSize163,577,856·NewRatio63·ParallelGC/OOM즉시실패를 확인했다. Runtime 최대10,414,456,832바이트에서 원래 FP aggregate33,554,432가 유지됐다. 이는 메타데이터 실측이며 실제 장시간 자원 사용·GC 성능·정상/OOM 소유 실행 자격이나 모델 완료를 입증하지 않는다. young 영역 축소의 GC 비용은 미확인이다. 채택하면 실행기·reader의 새 계약을 함께 검증해야 하며 기존 runtimeR4 성공을 새 소스에 전용하지 않는다.

- [시각 역행 분류·원래 guard 재현](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/clock-step-investigation-r1/failure-classification-r1.json) · [60초 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/clock-step-investigation-r1/stability-result-r1.json)
- [시도3 실제 종료 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/attempt3-session-terminal-r1.json) · [시도4 종료 관찰](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/attempt4-live-observation-r2.json)
- [시험 VM 실제 읽기 결과](C:/Users/user/Desktop/SmartFactory/MEMVM_20261117_03549dda30/result-r1.json) · [후보 flags/FP sizing 실측](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/result.json)

원래 온도 조건12/13·Task8.3 진행·전체26완료/1진행/18대기를 유지한다. U04 후속·U06·U08·U09는 남아 있으며 제품 코드·운영 서버·설치·백업·Git 쓰기는 이번 재개에서 변경하지 않았다.


## 8.3 진행 — 저메모리 실행 자원 경계 구현·106검사와 실제 시작 거절 (2026-11-17)

주담당이 순차 구현하고 서브3개가 읽기만으로 검토했다. `native_envelope.py`는 원래 full mode와12GiB 원본 pins를 확인한 뒤 실행용 사본에만 resident/private cap10.75GiB를 넣는다. frozen native의 명시적15.5GiB prelaunch 호출 한 번만14.25GiB로 전달하며 이후3GiB runtime floor·원래paging/UTC/reset predicate를 그대로 호출한다. 누락·중복·역순·다른floor·중첩은 거절하며 정상/예외 모두finally로 원래 함수를 복원한다. 동시에 호출하는 기능은 추가하지 않았다. 원래563파일은 바꾸지 않았다.

전체 실행 heap은9984MiB/NewRatio63이다. resident/private cap10.75GiB, runtime 여유3GiB+shock0.5GiB, 추가startup1GiB, handoff64MiB의 산술 관계를 유지한다. full 실행·runtime·독립 reader·PS의 기준을 함께 반영했으며 새 helper를 full17소스/runtime5소스 closure에 포함했다. 이것은 절대 RAM 시작 기준을 낮추는 새로운 계산 자원 계약이며, 기존 계약과 동일한 결과라고 표시하지 않는다. 15.3125GiB 시작 하한은 body의 후속 실측을 대체하지 않는다. 모델·상수·16불변식·두시간속성·8workers·전체graph/최종LTL·43,200/87,600초·시각/디스크/종료 관문은 바꾸지 않았다.

새GC에서 원래64MiB/padding24 시험은 public growth 뒤에도 exit0이었다. 이 기록은 OOM 주입 미성립으로 보존한다. 같은 Java source·class와 capacity800000/기존600000건·padding0/24를 유지하고, 별도 오류 주입 heap56MiB를 새 계약에 명시했다. 메타데이터 탐색에서 normal0·600001건 모두 보존, 오류사례는 공개 growth marker 뒤 OOM·actual3·RESULT없음을 확인했다. 작은 진단 결과는 정규owned qualification이 아니다. 실제 모델heap9984MiB나 합격조건을56MiB 시험으로 대신하지 않는다.

최종 tooling R10은106개·0fail/error/skip·실제exit0, record SHA256 `c0bdfd83515c05070cc4e361c9b282db364a8c8bc814f06d4d1d6f58c4b73b23`다. 현재17소스와109 fixture hash를 독립적으로 재대조했다. 새로운 경계에는 원래 guard의 예외 전파/복원, 누락·중복·unknown floor, 양쪽cap과OSpeak의1바이트 초과, 옛heap혼입 거부, 정상/오류heap의 분리와 두 reader의 엄격한cap 확인이 포함된다. runtime 합성fixture는 새argv/log와 과거프로세스 기록을 메모리 안에서 조합하며 실제새실행으로 주장하지 않는다. R9도104개·exit0으로 보존한다. Ruff F의 명시적8변경Python파일·전체Python AST·두PS parse·관련문서diff 검사는exit0/parse0이다.

정규runtimeR5 manifest SHA256은 `c26b5e88908fd6b2e4329fe22c1951cd1f8ff38f3222b0bfaf1d67e3327c32d4`다. 실제 실행은 첫 compiler의 prelaunch에서 RAM15,220,629,504바이트가 기준15,300,820,992바이트에80,191,488바이트 미달해 중단됐다. wrapper/root actual1·강제종료없음·원래root와interpreter 종료·owned active0·Java미생성을 독립 대조했다. OOM 사례는 시작하지 않았고 양성runtime-root-r5는 없다. 이는 정상 실패 정리 확인이며 새qualification 통과가 아니다. 후속8개 읽기 표본15,103,639,552–15,226,281,984바이트도prelaunch에 못 미쳤다. 새로운조건 없이 자동재실행하지 않았다.

위험평가: 새 helper는 순차 동기 호출의 guard 번역이며 큐·CSV·소유C#·Count/sentinel/TTL·이력/커서 상태 전이를 바꾸지 않는다. 상수 관계와 예외복원은 회귀로 확인하고, 실제OS취득 사실을 새 작은 형식모델로 증명했다고 하지 않는다. 추가 모델은 만들지 않았으며 원래전체 형식검증은 계속 필수다. GC/promotion 성능·장시간peak·새정규qualification은 NOT VERIFIED다.

현재 source17개를 검증 근거용 사본으로 고정했다. 이는 전체백업이 아니며 기존full-r3의16소스·원문·실패기록은 그대로 보존한다. 새 소스로 옛runtimeR4/full-r3 자격을 빌려 실행하지 않는다. 실제RAM 조건 충족 뒤 새manifest/빈폴더의정규runtime→독립판정→새full계약/lifecycle→두full→원래Linux/FD→현재소스/실제commit 결합 순서로 진행한다. Task8.3·12/13·26완료/1진행/18대기는 그대로이며 전체health·설치·서버변경·백업·Git쓰기는 하지 않았다.

- [106검사·실제명령/exit·범위·위험 평가](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/verification.json) · [전체106검사 원문](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/full-tool-tests-r10.log)
- [현재17소스 사본과hash](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/final-source-map.json) · [R5 실제RAM거절·정리대조](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/runtime-r5-refusal-root.json)
- [최신RAM8표본](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/readiness-r1.json) · [64MiB OOM주입 미성립](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/micro-result.json) · [새56MiB 진단](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/micro56-result.json)


## 8.3 차단 — 앱 종료 후 재개 세 턴의 RAM 미달 재확인 (2026-11-17)

사용자의 앱 종료 응답 이후를 새 차단 감사의 시작으로 삼았다. 첫 턴은 저메모리 실행기와106검사로 진전이 있었지만 실제R5는RAM 미달·Java 미생성·root1·잔류0으로 끝났다. 다음 두 연속 재개에서도 같은 실제RAM 미달이 유지됐고 기다릴 살아 있는 검증 프로세스는 없었다. 최신8표본은15,187,861,504–15,217,156,096바이트이며 runtime prelaunch15,300,820,992바이트와 full 안정시작16,441,671,680바이트에 모두 미달한다. 두 후속 턴은 새 구현 진전이나 verified wait가 아닌 NO_PROGRESS로 분류한다. 원래 재개 전의blocked 횟수는 합산하지 않았다.

현재17소스/109fixture와106검사 기록은 일치하며 TaskMaster 원문의8.4→8.3, U06→U04, U08→U04/U06, U09→최종U08 선행 관계도 그대로다. 미사용앱 종료·VMOff/배정0 확인·더 작은 실행 자원 후보의 구현/실측 경로를 검토했지만 실제전체 조건은 아직 충족하지 못했다. 사용자 앱·MCP·Windows 서비스나 시각을 임의 변경하거나 RAM/형식검증 관문을 생략하지 않는다. 새조건 없는 실행 재시도·같은도구검사 반복·무관한 준비물을 추가하지 않는다.

세 연속 재개 턴의 같은 차단과 현재 가능한 독립 작업 부재를 확인했으므로 전체U01–U09 목표를 완료가 아닌blocked로 기록한다. 재개에는 실제 RAM 여유 변화가 필요하며 현행 기준/후속 guard를 충족한 뒤 새정규runtime과두full을 이어간다. Task8.3·원래12/13·완료26/진행1/대기18과 U04후속·U06·U08·U09 미완료를 유지한다.

- [세 턴 감사·근거·재개 조건](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/blocked-audit-r2.json) · [최신8표본·현재 프로세스 부재](C:/Users/user/Desktop/SmartFactory/ENVELOPE_20261117_475d3ac8/continuation-observation-r2.json)


## 8.3 재개 — 추가 프로그램 정리·실행 자격 통과와 실제 full-r4 시작 (2026-11-17)

사용자가 개발PC의추가종료프로그램 확인·RAM확보·검증재개를 지시하고 Codex유지를 명시했다. 목표는active로 재개했다. Codex자손인도구는종료하지않았다. 클라이언트가없는MongoDB·Grafana와PC Manager 서비스를 정상중지하고 시작유형Auto는 유지했다. Grafana는기존mes_data.db의SQLite데이터소스1개/대시보드1개·알람규칙0·조회클라이언트0이었다. 실행모델/클라이언트0의Ollama app/server와문서편집상태가없는PC Manager도종료했다. Codex/ChatGPT의기존PID·생성시각은전후동일하며최종조회에서도유지됐다. 파일/DB삭제·설치제거·시작설정변경·핵심/보안/원격접속종료·서버조작은없다.

정리도우미는PS parse0·두차례Plan exit0 뒤 관리자실행했다. 실제result는OPTIONAL_PROGRAM_RELEASE_COMPLETE·errors0이며세서비스Stopped·선택앱종료를확인했다. 관리자프로세스의종료코드는종료후핸들을회수하지못해미기록으로두고0이라고주장하지않는다. 해당관찰RAM은15,419,719,680→16,357,031,936바이트로약0.94GB늘었다. CPU/IO유휴REA보조도구4개는종료대신EmptyWorkingSet을1회적용해PID/생성FILETIME·livewait258·min/max불변·Codex신원보존을확인했다. 해당관찰RAM은16,315,666,432→16,541,474,816바이트로약0.23GB늘었다. 페이지는필요시다시올라올수있으므로실제시작조건을별도확인했다. [Microsoft 설명](https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-emptyworkingset)

같은소스의새runtime manifestR6는764755c2ddb895ca719b1556fe4caf95665b69adceb99b8ed815868f013c38a8이다. 실제wrapper세션63589와독립reader는각각exit0이다. normal0/OOM3·네phase·실제부모/소유job·자원/UTC·terminal/peak·잔류0을검산했다. 계획된영수증runtime-root-r5.json은R6에결합하며SHA256은db0a3c6dcc254193b12bcde0d51c231b0e73c5de62daceaea5a7f2a3f9f44de1이다. 이전R5의RAM거절기록은보존한다.

새full-r4계약hash는b39016201a4d30efe4602a96ec799bd59a4598e1c982ffdb053e599df74e7849이다. 106검사·17소스/109fixture·원래563도구/32제품소스·모델/상수/16불변식/두시간속성은유지한다. Lifecycle세션85945는exit0이며정상0·비정상23·기한1·자손17·제어기종료23의5조건·87,601초사전거절/잔류0을검산했다. 주담당의계약/자격/lifecycle112근거대조도exit0이다. 새17소스사본을동결했고기존묶음은바꾸지않았다.

전체시작3표본16,576,643,072·16,591,597,568·16,594,649,088바이트가16,441,671,680바이트하한을충족했다. 새실행폴더TPAIR_FULL_5b47be35f1a2·exec session16613에서sizing실제0을확인하고DrainTerminates Java PID49676/생성FILETIME134393914017184079를실행했다. TLC 시작은2026-11-17 21:16:42 KST이다. 첫속성탐색중이며CallerReturns는미시작이다. 시작전RAM기준을실행중모델에다시적용하지않는다. 실행중3GiB여유·resident/private cap·clock/reset·시간/저장/terminalguard는유지한다. 새실행을겹치거나고정소스를바꾸지않는다.

두full의실제전체0·최종LTL·queue0 뒤에만native독립판정→원래Linux보존/source/FD→현재소스/실제commit결합을진행한다. 12/13·8.3미완료·26완료/1진행/18대기를유지하며 U04후속·U06·U08·U09와전체health/설치본은남는다.

- [정리·서비스복귀·현재실행과정확한사후명령](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/README.md) · [실제정리](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/result.json) · [프로세스유지/RAM반환](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/working-set-result.json)
- [새runtime독립판정](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-root-r5.json) · [계약/lifecycle준비검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r4/preparation-root-r1.json)
- [실제세션/명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r4/session-start-r1.json) · [실제생존관찰](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/full-observation-r3.json)

관찰시각: 2026-11-17 21:24:38 KST / Progress(22) at 2026-11-17 21:23:46: 29,580,136 states generated (4,233,791 s/min), 4,536,319 distinct states found (615,637 ds/min), 1,500,172 states left on queue. / Win32wait258·생성FILETIME·argv일치.

추가 verified wait: session16613을실제30초씩4회관찰했고모두동일세션이유지됐다. 2026-11-17 21:36:00 KST의held HANDLE/생성FILETIME/argv도일치한다. Progress(24) at 2026-11-17 21:35:47: 78,515,906 states generated (4,101,613 s/min), 11,620,461 distinct states found (629,042 ds/min), 3,450,628 states left on queue. 이는탐색진행관찰이며전체PASS가아니다. [관찰원문](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/full-observation-r6.json).

추가 verified wait: 같은session16613의30초관찰20회를완료했으며모든응답이같은살아있는세션이었다. 2026-11-17 21:47:35 KST의Win32wait258·PID/생성FILETIME·argv일치도확인했다. Progress(26) at 2026-11-17 21:46:48: 123,788,407 states generated (4,154,252 s/min), 18,134,916 distinct states found (615,884 ds/min), 5,117,881 states left on queue. 상태수는같은탐색의누계이며이전수치와합산하지않는다. [관찰원문](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/full-observation-r7.json). 전체PASS·8.3완료판정은아직없다.

추가 verified wait: 같은session16613의30초관찰20회를더완료했고모두같은살아있는세션이었다. 2026-11-17 22:01:25 KST의Win32wait258·PID/생성FILETIME·argv일치도확인했다. Progress(27) at 2026-11-17 22:00:49: 180,746,201 states generated (4,106,941 s/min), 26,263,496 distinct states found (558,329 ds/min), 7,113,120 states left on queue. 상태수는이동일실행의누계다. [관찰원문](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/full-observation-r8.json). CallerReturns는아직미시작이며native/Linux/실제소스commit관문도남는다.


## 후속 단계 사전 검토 — 독립 대조·최종 QA·Git 결합 경계 (2026-11-17)

full-r4가실제탐색중인동안 기존서브3개에독립읽기전용검토를맡겼다. 서브는코드/문서수정·시험·빌드·VM/서버/Git쓰기를하지않았다. 주담당은반환된핵심을실제파일/행과Git원문으로직접대조했다. 이는8.4/U08/U09의착수/완료나형식검증성공을뜻하지않으며선행조건은유지한다.

|대상|직접대조한범위와남은조치|
|---|---|
|8.4 ID/세대|`spot_api.py`의 `_persistence_generation`은accepted_count이고소비부도accepted_count와비교한다. `_persistence_config_generation`을별도로비교하므로현재오용이확정된결함이아니다. 새독립validator가이름만보고설정세대로해석하지않아야한다. image목적지는정규화절대경로의hash이며fact파일과날짜JPEG디렉터리의도메인도다르다.|
|8.4 재사용/범위|기존CSV validator는 `data_integrity_status=NOT_EVALUATED`를명시한다. `audit_image_files`의현재범위는복사한이미지subtree/fact이다. 생산/접수ID·binding·출력revision·종료집계를현재파일과연결하는교차대조가남는다. 온도key를여러CSV sample이참조할수있고동일JPEG bytes의다른UUID는별도취득이다.|
|U08 health|package.json의health는Electron/frontend/backend/QA자체검사를연결하지만새paired도구/형식모델을자동실행하지않는다. `run_qa_selftests.cjs`는QA도구에 `-SelfTest`를넘기므로실제설치/정상종료검사로확대하지않는다. 해당근거는11.2에서별도로결합해야한다.|
|U08 설치본QA|`measure_nsis_operational_ready.ps1`의기본cleanup은 `taskkill /T /F`이고exit0은functional Status만반영한다. `performance_status`/cleanup은별도로읽어야하며 `-KeepRunning` 후실제정상종료·잔량0·데이터보존을검산해야한다. 해당정상종료VM명령의재사용가능성은아직확정하지않았다.|
|U08 F01/서명|F01시험의환경변수조건과기대940행/hash를확인했다. 시험시간은합성Event/I-O관찰로명시돼있으며과거단조시각의재현이라고하지않는다. 기존전용서명Verify모드는signer SHA1을필수로요구하므로승인된미서명경로의실제NotSigned와payload/provenance를구분해야한다.|
|Git/빌드|주담당의원문HEAD는6814593a52de015229c46fc7559663f99a4042f7로변동없다. staged0이며full-r4의17파일은현재모두untracked·실제LF·text/eol attr미지정이다. `core.autocrlf`와working/index/blob차이를고려한사후실제commit결합이필요하다. clean tree를요구하는buildprovenance를위해보호입력을정리/삭제하는대신최종검증commit의격리checkout을검토한다.|

32개 `current_source_pins`에는제품/시험소스뿐아니라AGENTS.md·.gitattributes·별도사용자감사문서도포함돼있다. 기존의'32제품소스'표기는이32개현재소스/보호입력범위를가리키며이들전부를commit해도된다는뜻이아니다. 소유변경의commit결합과보호입력의원시bytes보존을구분한다. 현재17핀의checkout줄바꿈문제를맞추려고원래증거를재작성하거나고정소스를정규화하지않는다.

남은목록의F01시험링크를실제함수행3410으로수정했다. 그외코드·검증기·Git상태는변경하지않았다. 실제대조근거는 [공개종료token](C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/backend/FacilityData/drivers/spot_api.py:4490), [CSV범위](C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/backend/FacilityData/persistence_validation.py:909), [이미지범위](C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/scripts/validate_spot_image_files.py:119), [QA자체검사](C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/scripts/run_qa_selftests.cjs:19), [기동QA의exit](C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/scripts/measure_nsis_operational_ready.ps1:705), [F01](C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/backend/tests/test_temperature_fact_queue.py:3410), [build clean검사](C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/backend/version.py:79)다.

최신 verified wait: 2026-11-17 22:25:31 KST에원래session16613과Java49676/생성FILETIME134393914017184079의Win32wait258·argv일치를재확인했다. Progress(28) at 2026-11-17 22:24:52: 274,756,095 states generated (3,857,401 s/min), 39,530,789 distinct states found (572,273 ds/min), 10,148,884 states left on queue. [현재관찰](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/full-observation-r11.json). 첫전체검사는아직진행중이며새실행을시작하거나고정소스를바꾸지않았다.


## 8.3 진행 — 현재 32입력의 원시 바이트 보존 (2026-11-17)

후속Git줄바꿈처리/실제commit결합에서이번검증의원시바이트를직접대조할수있도록, full-r4의32개current_source_pins를새 `current-inputs-r1` 폴더에보존했다. 기존full-r4의17도구/Lean사본과이32입력의경로중복은0개였다. 총2,500,070바이트이며전체프로젝트·의존성·운영데이터백업을추가한것이아니다. 기존원본은읽기만했고원래manifest/contract를변경하지않았다.

복사전/후원본32개와새사본각각의SHA256을기존고정값과대조했고모두일치한다. bytes·CRLF/lone LF/lone CR개수와출처/저장경로,원래manifest/이번contract SHA를map에기록했다. 개별사본과map은exclusive생성·flush/fsync했다. map SHA256은 `acc0b0cd48e098ea9fc53b8c98a8b86c1ffefe2b7c8d36ebb68bd55343d9e4db`다.

AGENTS/.gitattributes/별도감사문서는보호입력으로분류했으며어떤사본도copy만으로commit허가를부여하지않는다. 새복사본을실제검증을다시실행한근거나모델PASS로취급하지않는다. 원본source·Git·서버·TaskMaster상태는변경하지않았고같은exec session16613이유지된다. [32입력의출처/원시바이트대조표](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r4/current-inputs-r1/copy-map.json).

최신 verified wait: 2026-11-17 22:56:09 KST에 같은 exec session16613과 Java49676의 생성FILETIME·Win32wait258·argv 일치를 재확인했다. Progress(30) at 2026-11-17 22:55:56: 393,595,354 states generated (3,788,101 s/min), 56,287,696 distinct states found (510,307 ds/min), 13,542,757 states left on queue. [관찰 원문](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/full-observation-r15.json). 이 누계로 전체 완료를 판정하지 않으며 원래 후속 검산과 Task 선행 관계를 유지한다.

## 8.3 verified wait와 현재 사후검산 절차 구분 (2026-11-18)

원래 session16613을60초 단위로30회 더 관찰했다. 종료 코드가 반환되지 않았으며 새 전체 실행을 시작하지 않았다. 이어00:09 KST의 held HANDLE에서 Java49676/생성FILETIME134393914017184079·Win32wait258·argv 일치를 확인했다. 원시 TLC 진행은 `Progress(32) at 2026-11-18 00:09:06: 662,910,655 states generated (3,321,692 s/min), 93,823,550 distinct states found (462,274 ds/min), 20,668,475 states left on queue.`다. 이 수치는 같은 첫 속성의 누계이며 상태 공간의 전체 크기나 완료율이 아니다. CallerReturns는 아직 미시작이고 paired/outer 최종 결과도 없다. [현재 관찰](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/continuation-observation-20261118-r1.json).

RAM 정리의 재확인에서 MongoDB·Grafana·PC Manager 서비스는 Stopped·Automatic을 유지했고 Ollama/PC Manager/Acrobat 프로세스는 없었다. Codex 기존 PID17개는 유지됐다. 정리 구간 두 번의 가용량 차이는 합계1,163,120,640바이트이며 현재 가용량이나 고정 회수량을 뜻하지 않는다. 현재 모델이 사용하는 RAM을 확보 대상으로 삼지 않았다. 서비스/앱 정리 helper의 자체 오류는0이나 상승 실행기의 실제 OS 종료 코드는 회수하지 못해 UNKNOWN이다. REA working-set 도우미·이번 읽기 전용 확인은 실제exit0이며 core Codex/MCP/보안/원격접속 프로세스를 종료하지 않았다. [정리 재확인](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/confirmed-state-20261117-r1.json).

현재 [실행 기록](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/README.md)에 paired native reader 성공 뒤 사용할 `postcheck_paired_sources.py --run` 명령을 구체화했다. 과거 단일 TNATIVE 세션/작업 경로를 현재 paired 판정에 사용하지 않도록 구분했으며 기존 문서·증거는 보존했다. PowerShell3개 코드 블록의 구문 검사와 현재17개 고정 source SHA256 대조는 각각exit0이다. 명령 본문은 실행하지 않았으며 Linux/FD gate와 실제 index/blob/commit 결합은 계속 미완료다. 모델/정책/제품 소스는 변경하지 않았다.

Task Master 원문 재확인의45개 leaf는26 done/1 in-progress/18 pending이다. 8.3진행·원래 온도12/13을 유지하며 U04 8.4–8.6·U06·U08·U09의 선행 조건을 충족한 것으로 처리하지 않는다. 남은 목록의 과거 R3 준비 기록에 붙은 ‘최신’ 표현만 현재 R4와 구분해 바로잡았다.

## 8.3 full-r4 실제 heap OOM 종료 (2026-11-18)

원래 session16613의 실제 wrapper exit1과 `ACTUAL_FULL_WRAPPER_EXIT=1`을 회수했다. 첫 DrainTerminates는23,885.672초 뒤 Java3으로 끝났고 원시 로그 마지막은 `Terminating due to java.lang.OutOfMemoryError: Java heap space`다. paired 상태는 NOT_VERIFIED이며 둘째 CallerReturns는 시작하지 않았다. 마지막 부분값은 generated1,445,299,313/distinct201,324,610/queue37,275,456·depth35다. queue0·최종 시간 속성 완료가 없으므로 원래 온도12/13과8.3진행을 유지한다.

[실패 종료 독립 대조R2](C:/Users/user/Desktop/SmartFactory/TPAIR_OOM_20261118_f1a80bcad2ce/oom-terminal-root-r2.json)는 실제exit0이며 SHA256은 `48524b238003bde93047d9611fc5d28f1669e2f119096f490519a4703904bec3`다. 당시 계약/17소스·원래563도구/32현재입력·실제Java argv·raw log hash·OOM 표식·Java3/원래 owned root1·UTC/수명·최종peak·강제 종료 없음·job active0을 확인했다. 최종peak resident10,937,044,992/private commit10,973,429,760바이트는 당시cap11,542,724,608바이트 이내다. 전체37,094개 자원 표본 체인의 독립 대조는 이 실패 전용 판정의 범위가 아니며 NOT_EVALUATED다. OOM은 도구의 자원 실패로 확인했지만 제품 로직의 반례나 정확한 실패 할당 클래스를 확정한 것은 아니다.

명시적 Win32wait258·생성FILETIME·argv 일치의 마지막 [실제 생존 관찰](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/goal-observation-1794941665467-35.json)에 결합한 종료 전 RAM 표본은11,326,226,432바이트 가용이다. R1은 종료 직전 provider 표본을 별도 liveness 근거 없이 live로 부른 필드가 있어 원본을 보존하고 R2에서 이 표본과 실제 생존 관찰을 구분했다. R2는 wait0·잘못된 신원·다른PID·종료 뒤 UTC의 네 변이도 거절했다. 이후 읽기 전용 프로세스 확인에서 Java/javac가 없었다. 종료 후 가용량 증가를 종료 전 RAM으로 해석하지 않는다.

새 전체 실행·모델/상수/속성 변경·native 양성 판정·Linux gate·commit 결합은 하지 않았다. 현재 작업은 원래 입력과 guard를 유지하는 자원 범위를 찾기 위한 JAR의 배열 증가/FP sizing와 실제 가용량 검토다. 독립 서브1개에는 최대8파일의 읽기 전용 산식 검토만 맡겼으며 Java/WSL/VM/시험/빌드/수정은 맡기지 않았다. 다음 자원 범위의 준비·실제 자격 검증 전에는 같은 실패 조건을 다시 시작하지 않는다.

### full-r4 종료 뒤 15g 구성 확인

독립 서브의7파일 읽기 검토를 받은 뒤 주담당도 기존javap의grow 본문과 실제 flags/sizing를 대조했다. 상태공간이나 source 정책을 바꾸지 않은 짧은 JVM2회는 모두 실제exit0이며, Runtime.maxMemory16,022,241,280바이트·FP aggregate33,554,432를 확인했다. [실제 구성 근거](C:/Users/user/Desktop/SmartFactory/TPAIR_OOM_20261118_f1a80bcad2ce/capacity15g-configuration-r1.json) SHA256은 `c5a425fa9e11c3e243439340c51dbb7ad0456ff830c66677444773ae24fa7fc5`다. 이는 normal/OOM 소유 qualification이나 큰 표 할당/전체 모델 검증이 아니다. 새 계약 후보·물리 여유·성공 조건·위험 평가는 [실행 기록의 다음 자원 범위](C:/Users/user/Desktop/SmartFactory/RAM_RELEASE_20261117_a39e2410/README.md)에 한 곳으로 정리했다. 아직 정책 코드·제품 코드·Git staging/commit·서버를 변경하지 않았으며 새 전체 실행도 시작하지 않았다. 다음 단계는 후보에 맞춘 좁은 정책/검산 변경과 필수 자격 검증이다.

## 8.3 15GiB 범위의 자격 검증과 full-r5 실제 시작 (2026-11-18)

현재 source를 heap15g·resident/private16GiB·pre19.5/body20.5/stable20.5625GiB로 갱신했다. 실행 중3GiB·시간/저장/UTC/terminal/소유권 조건과 원래 모델/16불변식/두속성/worker8/FP seed/fpmem0.05·FP aggregate33,554,432는 유지한다. 자원 계약과 실제 검산의 숫자 결합 변경이며 제품 큐/종료 프로토콜은 바꾸지 않았다. 기존 TLA+/Lean은 계속 필요하고 OS 실제 할당은 qualification/guard로 확인한다.

새 요구를 원래 reader에 적용한 집중8검사는2fail/2error·실제exit1이었다. R11 전체112검사도 stable 상수의32KiB 오차1fail·실제exit1로 보존했다. Python/PS를22,078,816,256으로 수정하고 R12·최종R13은112개·0fail/error/skip·actualexit0이다. R13 SHA256은 `f2794a9f25a82a71a116f329774d40ab35862ee290bc33af0790c42f42d93cfc`, 최종 source17/fixture115를 결합했다. 새 가상 headroom24GiB와 argv/log 조합은 in-memory 도구시험이며 실제 모델 실행이 아니다. Ruff F5파일과 변경 후full_contract F, Python AST, 두PS 구문 검사도exit0이다.

R7은 Get-FileHash 검색 실패·wrapper1·work비어있음/Java미생성으로 끝났다. [pre-child 실패](C:/Users/user/Desktop/SmartFactory/ENVELOPE15G_20261118_0b25f3a1/runtime-r7-prechild-failure.json)와 당시 source를 보존했다. 두PS wrapper가 native 대상/버전을 확인한 뒤 프로세스 안의 기본 Desktop 모듈 경로를 지정하도록 수정했다. 영구 환경/registry 변경이 아니다. 새 R8 manifest SHA `52f783c3b59710f787ed8e1dc38d1a7a85ada2c99c6e755df176bb54d1624952`의 실제 runtime wrapper0·정상0/의도한OOM3·독립reader0·잔류0을 확인했다. [R8 영수증](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-root-r8.json) SHA는 `b00ec49eee6509a853f3c9e91c0a74578e4a062aadb38c8ae8cd22db72ce4da4`다. 작은 fault heap은56MiB로 별도 고정했고 full15g 판정과 섞지 않는다.

full-r5 lifecycle은 실제wrapper0으로 정상0·비정상23·기한1·자손17·제어기종료23의5조건/잔류0과87,601초 사전거절을 확인했다. 독립 준비 검산은112개 lifecycle/runtime 근거와 원래563도구/32입력·새17source를 대조했다. source17개를 새 사본/map에 보존했고32개 원시 입력은 일치하는 full-r4 사본을 재사용했다. 독립 서브의8파일 읽기 검토는 추가 결함을 지적하지 않았으며, 주담당의 원문/실제검사와 구분한다.

RAM 여유가 시작 기준에 근접해, Java가 없는 상태에서 유휴REA PID49488의2초 CPU/IO 불변·정확한path/생성시각을 확인하고 working set만 회수했다. 실제exit0·Codex신원/min-max유지·프로세스종료요청없음이다. 이 관찰의 가용량 차이는25,432,064바이트며 고정 회수량이 아니다. 원래4개 유휴REA는 이미 작은 resident라 반복 정리하지 않았다.

새full 계약 SHA `b3235b7b3a372519b028cd1ce9a1b5d06b2172182750b83946e9a113299da3b4`, 실제work `TPAIR_FULL_8b368437a023`, exec session79086이다. 실제stable3표본22,412,537,856·22,429,769,728·22,427,516,928바이트가22,078,816,256기준을 충족했다. sizing 실제0 뒤 첫DrainTerminates Java66968/생성FILETIME134394180377029285를04:40:37 KST에 시작했고04:47 관찰의Win32wait258/argv 일치도 확인했다. CallerReturns는 미시작이다. 현재 원래온도12/13·8.3미완료이며 최종native/Linux/현재소스commit 결합·U04후속/U06/U08/U09가 남는다. [현재 실행·관찰·사후 명령](C:/Users/user/Desktop/SmartFactory/ENVELOPE15G_20261118_0b25f3a1/README.md). 서버·설치·전체백업·Git staging/commit은 실행하지 않았다.

## 8.3 full-r5 물리 RAM 하한 중단과 실패 독립 검산 (2026-11-18)

session79086은 실제wrapper1로 종료했다. DrainTerminates의 실제Java1·owned root1·job active0이며, 마지막 complete 자원 표본의 가용3,201,523,712바이트가3GiB보다19,701,760바이트 낮아 원래 resource guard가 중단했다. OOM 또는 모델 반례로 분류하지 않는다. CallerReturns는 미시작이며 첫 속성의 마지막 부분값은 generated800,714,670/distinct112,913,888/queue24,199,240이다. 최종 temporal 완료·queue0가 없어 원래12/13·8.3미완료를 유지한다.

[실패-only 독립 검산](C:/Users/user/Desktop/SmartFactory/R5STOP_20261118_b80e41d2/ram-floor-stop-root-r1.json)은 실제exit0, SHA256 `5780c9b655c6e42877761076fe6698e6d4ef2bc5740f818b777eab57e2945b03`이다. 원래guard에 같은 원시 입력을 적용해 같은 오류를 재현하고 분류 입력의 의도적 오류6개를 거부했다. 원래563도구·32입력·17source를 대조했다. 최종Java UTC/peak2파일은 없으며 전체resource chain은 감사하지 않았다. 마지막owned peak는 최종peak의 대체가 아니다. 기존원문·FAIL/NOT_VERIFIED와 source 사본은 보존한다.

[현재 처리·재개 조건](C:/Users/user/Desktop/SmartFactory/R5STOP_20261118_b80e41d2/README.md)에만 프로세스 표본·REA2개 working-set 조치/1개OpenProcess87 건너뜀·Codex유지·실제RAM감소 관찰과 다음실행 조건을 정리했다. source·GC·시작/실행 하한·16GiB cap·모델/속성/worker/FP/시간/저장/UTC/종료 조건은 변경하지 않았다. 사용자가 Chrome 작업을 저장한 뒤 직접 닫겠다고 답했지만 실제 종료·안정RAM을 먼저 확인하며, 아직 새full은 시작하지 않았다. U04후속·U06·U08·U09 및 원래native/Linux/현재소스·실제commit 결합은 계속미완료다.

## 8.3 종료 PID 독립 관찰 보완·R14와 runtime R9 준비 (2026-11-18)

새실행 준비는 기존runtime R8의 일부PID OpenProcess5로 중단됐고 새launch JSON/full은 만들지 않았다. query-only도실패했으며 Win32_Process와원래563도구에고정된psutil7.2.2의전체PID목록에서4개모두부재였다. 접근거부만으로부재를인정하지않고 별도전체열거에서대상부재·호출자존재·형식/범위/유일성을확인하도록 runtime_probe.process_done을보완했다. 대상존재·열거실패·불명확은계속NOT_VERIFIED이며, 기존held HANDLE의birth/wait/close는유지한다. full_contract는새R9receipt를요구하고 두시험파일은새분기를검사한다. 제품큐/저장/종료·GC·모델·시간·3GiB/16GiB조건은변경하지않았다.

집중RED11개는10failure/2error·exit1(하위시험포함), 수정뒤11개는exit0이다. 실제이전PID12개중4개를별도열거로부재확인한 [한정OS대조](C:/Users/user/Desktop/SmartFactory/R5STOP_20261118_b80e41d2/runtime-r8-observer-green-r1.json) SHA256은 `1ab64c2056d1de76ffe7bcb91a6db36764afa5c64e8f9156a7b7946f53865d87`이며 새JVMqualification이아니다. R14도구전체123개·0fail/error/skip·exit0,17source/115fixture를대조했다. 모든123개ok행·기록/fixture해시를주담당이읽고확인했으며 R14기록 SHA256은 `41a2c9e6f615909e7bb561d0eb19a1e4e9b675cdbf033655d9e4dff4cbfeb3c5`다. Ruff F4파일·diff검사는exit0이다. 독립서브는읽기만했고추가확정결함을지적하지않았다. 고정OS제공자의완전한스냅샷이라는가정·시점부재의한계·별도TLA를추가하지않은이유는 [현재처리](C:/Users/user/Desktop/SmartFactory/R5STOP_20261118_b80e41d2/README.md)에기록했다. 기존제품TLC/Lean·두full완료조건을대체하지않는다.

새runtime R9 manifest SHA256 `5672ae696a3a04b7de7a3b7d0afbc69351648e2fa21a87afb8250bcc7b502b33`, work `TPAIR_RUNTIME_d9bcf7ab7a9a`를준비했다. 5source의해시결합사본과원래입력만준비했으며Java는시작하지않았다. R8원문은이전source실행으로보존한다. 사용자Chrome종료와실제RAM조건확인 → R9실제normal0/OOM3·독립검산 → 새full-r6계약/lifecycle/17source결합 → 안정RAM/전체실행이남는다. 원래12/13·8.3미완료·45개중26완료/1진행/18대기를유지한다.

## 8.3 실제 OS 관찰 세 조건과 U08 기존 상위 절차 재사용 대조 (2026-11-18)

변경 없는 현재process_done에 작은 실제Windows검사3개를 추가해 exit0을 확인했다. 직접소유한 살아있는자식 거절·같은자식 정상종료뒤 확인·목록에존재하지만접근거부인PID4의부재판정거절이다. 사용자프로세스종료는없고 자식은stdin으로정상exit0이다. PID4의expected1은의도적인입력으로실제runtime신원이아니다. [원시결과](C:/Users/user/Desktop/SmartFactory/R5STOP_20261118_b80e41d2/native-process-observer-r1.json)의 SHA256은 `d6222d6d42a282eaf18705ed56fcb5358b9f92c080e569f73ffa90f5b00dd377`이다. R14 이후source변경이없어123검사를반복하지않았다. R9실제JVMqualification·전체모델검증은여전히미완료다.

RAM조건을기다리는동안 기존C32VM_R2의guest_install_qa·matrix_runner·vm_process_lifecycle·electron_controller.py/cjs·review_matrix_r2·vm_guest_guard·vm_payload_guard를읽어 U08의기존상위절차를확인했다. 실제NSIS/설치파일/설치전후보존·시험소유BrowserWindow.close·main과launcher를구분한nativeHANDLE·소유job정리·기존fact/JPEG종료검산의재사용기반이있다. [남은작업의11.4절](http-persistence-integrity-remaining-20261028.report.md)에구체적함수와원본링크를반영했다. 기존VM/경로/source/manifest/driver와이전설치자료에고정된원본은변경하지않고, 새묶음에최종후보및U04새validator/모든sink계약을연결해야한다. VM·설치·서버조작·시험실행·U08완료는주장하지않는다.

## RAM 선행조건의 세 goal turn 재확인 (2026-11-18)

full-r5 RAM중단후의도구보완/R14/R9준비turn, 실제OS3검사/U08기존절차대조turn, 이번재확인turn 모두같은RAM조건이미충족이다. [현재감사](C:/Users/user/Desktop/SmartFactory/R5STOP_20261118_b80e41d2/blocked-audit-r1.json)는09:06 KST 가용18,018,885,632바이트·실행기19.5GiB/전체안정20.5625GiB미달·Chrome창1개·Codex구성17개유지·Java0개·이전job active0·R9 work0파일을기록한다. 안전한정리·검증기수정/검사·독립QA자료대조외에현재선행조건을벗어나수행할필수독립작업이없으며, 나머지JVM/모델/통합은실제RAM변화가필요하다. 사용자Chrome작업저장/종료계획은실제종료나RAM확보로간주하지않고, 사용중인문서/앱을임의종료하거나자원/모델기준을낮추지않는다. 전체목표와남은작업범위는유지한다. 차단이풀리면같은R9manifest/source·실제RAM부터재확인하며이전완료검사를관행적으로반복하지않는다.


## 8.3 작은 실행기 자원 범위 분리·R15/R10 실제 검증과 full-r6 준비 (2026-11-18)

RAM 재확인 질문을 계기로 작은 JVM qualification에 전체 탐색용19.5GiB 시작 조건을 공유한 과도한 범위를 확인했다. 설치 RAM32GiB(16GiB×2), OS가용 총량31.844GiB를 독립 대조했다. 원래 R8의8개 terminal 원문에서 자식 최대상주96,645,120바이트·전용commit1,139,535,872바이트를 확인하고, 작은 시험에만 상주/전용 상한2GiB·시작 여유5.5GiB(상한2+기존운전중3+추가0.5)를 고정했다. 전체 POLICY는 수정 전 JSON과 값·자료형 전체가 같으며, 전체15g/16GiB상한·19.5GiB Java 시작·20.5625GiB 안정 시작·모델/속성/worker/FP/시간·원래563도구/32입력을 변경하지 않았다.

두 고정 진입점을 분리하고 작은 진입점에서 full 속성명·30초외 예산을 거부한다. manifest/root v3에 fixture profile을 결합하고 Python/실제PS5.1 경계에서 필드·값·자료형을 확인한다. 원래 prelaunch1회·guard순서·중첩금지·예외후복원·paging/UTC/terminal/소유job/argv/저장 검사는 유지한다. 새 제품 프로토콜 전이는 없어 별도 형식 모델을 추가하지 않은 이유와 목표 속성은 [사전 위험·성공조건](C:/Users/user/Desktop/SmartFactory/MICROQUAL_20261118_3b7fd1e0/review.md)에 기록했다. 기존 제품 TLC/Lean 필수 조건은 그대로 남는다.

RED6개는10error·exit1(하위시험포함, 기존 full guard 거부1개는 이미 통과)로 보존했다. 첫 GREEN 시도에서는 시험의 잘못된 음성 입력이 실제 정상3GiB와 같아1실패했고 입력만 정정했다. 최종 R15 전체131개·0fail/error/skip·exit0,17source/115fixture와모든ok행·기록 해시를 대조했다. R15 SHA256은82e7bcbd85a6b5976bb9b63535f9978916b2337e8b83c1998e0524b73db1d92c다. 실제PS 프로필17입력과 작은/full진입점 분리·누락/중복/순서/예외·메모리한계·미종료/부분근거 거부를 포함한다. Ruff F5파일과git diff --check도exit0이다.

실제 runtime R10 manifest SHA256은4403e4f559d42c510eea45f7831b5f1861eec9d9cf7043f0c21dd08b2c0bb7e2, work는TPAIR_RUNTIME_8b7b62fa56fe다. PS wrapper0, 정상root/probe0·의도OOM root/probe3·모든나머지phase0·각소유job잔류0을확인했다. 독립 reader0·106근거 대조를 마쳤고 receipt SHA256은e979d9919c74af921b658c2c21bf94dbedfcd8a64fa0362d8b90ea98715d2c5b다. 8자식 최대상주96,624,640바이트·전용commit1,139,576,832바이트이며, 15g flags와FP크기를읽는짧은실행이지15GiB전체사용/모델완료시험이아니다. original_conditions_completed=0·model NOT_EVALUATED를유지한다.

새 full-r6 계약 cabdf482fc82fd57875655915bdddde70fb114645b16fa65d8eaa37123839aaf에 현재17source·R15·R10·원래입력을결합했다. source17개는원시바이트로최소보존했고 map SHA256은40d09343afbad4a1f83c21bdf22d0f52ddaf299d480607ae8cb07c58fa74f312다. Prepared0·Lifecycle0, 정상0/비정상23/기한1/자손17/제어기종료23의5조건·잔류0·예산초과거부·독립112근거를확인했다. 다음 전체 경로TPAIR_FULL_027e0046aaf6는지정만했고폴더/Java를생성하지않았다.

09:34:48–50 KST 실제 가용RAM3표본18,880,352,256·18,902,691,840·18,903,076,864바이트는모두전체안정시작22,078,816,256에미달했다. Java/javac0·Codex구성17개유지·Chrome29프로세스를관찰했다. Chrome저장/종료약속만으로실제종료나RAM충족을추정하지않는다. [현재결과·근거·재개명령](C:/Users/user/Desktop/SmartFactory/MICROQUAL_20261118_3b7fd1e0/README.md)에준비상태를연결했다. 이전09:06차단감사는당시19.5GiB공유조건의역사기록으로보존하며, 더할독립작업이없다는판단은이후발견한작은시험범위분리로정정한다. 원래12/13·8.3미완료·후속U04/U06/U08/U09는그대로이며서버/VM/설치/백업/커밋은실행하지않았다.


## 19.5GiB의 실측 최소 여부 재검토 — 사용자 질문 반영 (2026-11-18)

사용자는 Chrome 종료 여부가 아니라19.5GiB가실제로필요한용량인지확인하라고정정했다. 따라서추가RAM확보요청/전체재시작보다예산의근거를먼저대조했다. [검토 결과](C:/Users/user/Desktop/SmartFactory/RAMREQ_20261118_0a756b14/README.md)·[27개원문/해시경계대조](C:/Users/user/Desktop/SmartFactory/RAMREQ_20261118_0a756b14/boundary-review-r1.json), SHA256 6178991213d10cdda0e6fcc68e094472ccc6ddc2babbb4ea235e02b4a815ffce를보존한다.

19.5GiB는 heap상한15+부가예산1+관찰기운전여유3+추가0.5의보수적정책이며실제완주최소요구량이아니다. 상위20.5625GiB조건도코드의추가시작예산이다. 동일15g짧은자식4개가약17.5GiB여유에서실제0이었던것은시작가능성근거이며전체완주근거가아니다. R4는9.75GiB heap의Java heap OOM·actual3, R5는원래3GiB여유guard의예외/소유Java중단·actual1이다. R5의마지막확인상주peak15.505GiB/전용commit15.675GiB는최종terminal누락으로최종peak를대신하지않는다. 실제남은전체모델의완주최소RAM은아직NOT VERIFIED다.

모든과거자원표본의통계재집계는300초예산초과·actual1·완료결과없음이며전수통계나자원chain통과로표시하지않았다. 핵심27개원문해시는다시대조했다. 이번필요성검토에서조건/코드변경·새Java·서버/VM/설치/앱종료/RAM증설은실행·요청하지않았다. full-r6와R15/R10준비근거는그대로보존하고원래전체수용기준및8.3미완료를유지한다.


## Rust 후보의 RAM 절감 가능성 검토 — 사용자 우선 요청 (2026-11-18)

사용자가 제공한Rust전환제안을현재소스로검토했다. [검토 결과·후보별조건](C:/Users/user/Desktop/SmartFactory/RUSTMEM_20261118_b2e51a90/README.md)·[12소스SHA256/범위](C:/Users/user/Desktop/SmartFactory/RUSTMEM_20261118_b2e51a90/review-evidence-r1.json)를보존한다. 메모리목표에는Python dict/set을대체해내부에보관하는fact인덱스가가장유력하고,이미4096B창을쓰는CSV검사는우선CPU/대기시간개선이다. JSON은현재문자열공유·chunk해시경로가있어Rust전체복사/역변환을추가하면늘수도있다. 서비스조회는주로임시참조목록, 이미지fact조회는요청행만보관하고차트는최대4000렌더점/원본과WASM복사비용을구분한다.

독립CPython3.12.6x64의UTF8캐시관찰은actual0이다. 같은10만문자에서ASCII추가0B, 한글300,001B, 이모지400,001B가원본객체에추가로유지됐다. 전체RSS·PyO3/Rust구현벤치마크가아니며실제Rust인터페이스마다반드시같은할당이발생한다고확정하지않는다. Python/Rust동시보관과변환전예약·Unicode폭/오류순서·최종bytes/hash의보호가필요하다.

기존10만행25.886MiB는당시선택객체graph이며전체앱/현재소스의새실측이나수GiB회수근거가아니다. 실제Rust절감률은미측정이다. 향후시제품은동일입력의정상/초기화peak·native private/working set/OS peak·시간·수집지연·정확성/예산범위를함께대조해야한다. tracemalloc만줄었다고전체RAM절감으로판정하지않는다. 제품코드·Rust모듈·설치본·Task순서는변경하지않았고현재Java/TLC배열메모리에는직접효과가없다. 큰Java검증의자원판단은별도문제로유지하며8.3/후속작업을완료로바꾸지않았다.


## 8.3 조건부 배열 비용·유휴 워킹셋 처리와 차단 재확인 (2026-11-18)

[고정JAR 정적읽기](C:/Users/user/Desktop/SmartFactory/RAMREQ_20261118_0a756b14/array-growth-r2/command.json)는actual0이다. 없는최상위LiveChecker를포함했던첫actual1은보존했다. NodePtrTable의기존/새두long배열이동시에남으며capacity134,217,727/268,435,455/536,870,911의다음grow는배열내용만약6/12/24GiB라는[조건부상수계산](C:/Users/user/Desktop/SmartFactory/RAMREQ_20261118_0a756b14/conditional-array-cost-r1.json), SHA25655da7c90cacdc49d13514bcc36772f1188d010d7b272bc8513c12c2642211b4e를남겼다. 실제table크기와OOM클래스는미확정이며BFS distinct를table count로대체하지않았다. 실측최소RAM이나모델통과·새형식증명으로표시하지않는다.

기존RAM정리승인범위에서새/재증가유휴보조15개와배경Chrome8개의working set만한번회수했다. CPU/IO2초·정확한역할·held HANDLE/birth·전후생존/min-max를대조했고활동Chrome2개는보존했다. 실제exit0이지만충분한RAM확보결과는아니다. [개별기록](C:/Users/user/Desktop/SmartFactory/RAMREQ_20261118_0a756b14/headroom-reclaim-r1/result.json)·[후속7표본](C:/Users/user/Desktop/SmartFactory/RAMREQ_20261118_0a756b14/headroom-reclaim-r1/after-settle-observation.json). Codex18개유지·프로세스종료/설정변경0이며RSS합계를실제회수량으로주장하지않았다.

최종감사시OS가용18,424,373,248B(17.159GiB)는현행안정시작22,078,816,256B에미달한다. 3연속goalturn의같은조건부족·현재Java/도구실행부재·R6현재17source/원래32입력/독립112근거·후속18개leaf선행관계를[차단감사](C:/Users/user/Desktop/SmartFactory/RAMREQ_20261118_0a756b14/goal-blocked-audit-r2.json), SHA2565af9b7c7565b935760e47d0c78b4bf182eb45e90236ef6d0f1aa05ea92e315d4로대조했다. 현재착수가능한필수미완료는8.3뿐이다. 서브작업은모두종료했다. 원래12/13·8.3미완료·45개중26완료/1진행/18대기를유지하며새전체Java는시작하지않았다. 현재선행조건차단과실측최소19.5GiB미확정은구분한다. [현재조건·재개순서](C:/Users/user/Desktop/SmartFactory/RAMREQ_20261118_0a756b14/README.md)를따르며추가모델/threshold변경·전체health·설치·커밋·서버변경은하지않았다.


## 8.3 실측 RAM 경계 측정 착수 (2026-11-18)

사용자가 반복된 blocked 대신 실측 최소 요구량을 요청했다. 기존19.5/20.5625GiB는 정책 예산이며 최소 실측값이 아님을 유지한다. 측정 전용 13GiB heap 경로를 Desktop의 [고정 계획](C:/Users/user/Desktop/SmartFactory/RAMMIN_20261118_13g_r2_5d8e9c14/plan-r1.json)에 동결했다. 시작조건만5.5GiB로 분리하고 원래 실행 중 여유3GiB·paging/UTC·저장·시간·소유 job 및 전체 자식14GiB 상한을 유지한다. 제품/원래 full-r6 POLICY는 변경하지 않았다. 원래 두 cfg/모델·16불변식·공정성·worker8·FP116/seed/fpmem0.05와 aggregate FP33,554,432는 동일하다.

첫 도구 실행은 격리 환경에 COMPUTERNAME이 없어서 Java 시작 전에 actual1로 끝났다. 해당 실패·root 정리0을 보존하고 Windows 직접 PC 이름 조회 및 원래 launcher의 TEMP 등 빈 접두 디렉터리 처리를 R2에 반영했다. 최종 도구11개·0fail/error/skip·exit0, Ruff F와 PowerShell parse exit0이다. 실제 작은 qualification5단계는 compiler/flags/sizing/normal0·의도OOM3, 소유 root0·job잔류0, 독립 검산0이다. 실제 MaxHeapSize13,958,643,712B·Runtime.maxMemory13,886,291,968B·MaxNewSize218,103,808B 및 기존 FP 용량을 확인했다. [독립 읽기](C:/Users/user/Desktop/SmartFactory/RAMMIN_20261118_13g_r2_5d8e9c14/qualification-readback-r1.json) SHA25630390317c218f13c7a8ebc67caaa986f2c9b6f46b2b66e129c5515ca60d2a109는 모델 완료 근거가 아니다.

11:22:33 KST 실제 전체 첫 속성 DrainTerminates의 Java PID95624/birth FILETIME134394421532450579와 -Xmx13312m argv·BFS 시작을 확인했다. 실행 폴더는 C:/Users/user/Desktop/SmartFactory/RAMMIN_FULL_137f158ab2f7, 시작 실제 가용RAM은 18152648704B다. 원래 두 전체 완료 및 OS lifetime 최고치·실패 분류/독립 읽기·더 낮은 heap 경계 시험이 필요하다. 현재 실측 최소/출시 PASS가 아니며 원래12/13·8.3 미완료·Task Master45개 중26완료/1진행/18대기를 유지한다.


## 13GiB R2 실측 중단 대조·footprint R3 착수 (2026-11-18)

R2 첫 전체 자식은1015.733초 뒤actual1로 끝났다. 소유 guard resource1966개를 원래 predicate로 독립 재검사해 마지막 표본1개만 host physical floor breach임을 확인했다. 시작가용18,152,648,704B·마지막3,117,740,032B이며 heap OOM marker는 없다. held birth와actual1·마지막 OS lifetime 최대상주12,607,995,904B/전용13,346,017,280B를 확인했다. 최초 resource 예외 뒤 stop_own의10초 wait Timeout이 겹쳐 원래 execution-result 파일은 없고, 이 때문에 일반 실패 reader는 actual1로 거부했다. 실패자료 전용 [독립 진단 읽기](C:/Users/user/Desktop/SmartFactory/RAMMIN_20261118_13g_r2_5d8e9c14/failure-diagnostic-readback-r1.json)는 actual0으로 raw guard/held peak·실제 outer1·최종 job잔류0을 확인했다. 13GiB heap 부족 경계/완주 최소/모델 PASS로 처리하지 않았다.

R3는 같은13GiB/ParallelGC/NewRatio63에 MaxHeapFreeRatio10·MinHeapFreeRatio5·ShrinkHeapInSteps=false·GCTimeRatio19만 명시한 별도 footprint 프로필이다. 원래 GC 기본값/프로필과 다르며 원래 설정의 최소값으로 보고하지 않는다. Java21 공식 java 명령 문서의 동적 footprint와GC 목표 조정을 근거로 하며 효과는 실제 완주/메모리로 확인한다. 원래 resource_guard 예외를 readonly wrapper로 별도 저장해 stop wait 예외에 덮여도 보존하고, 원래 stop 호출·실패 전달·job 정리는 변경하지 않는다. 도구13개·0fail/error/skip·exit0 및 Ruff F exit0, 실제PS5.1 qualification은 compiler/flags/sizing/normal0·의도OOM3·root0·잔류0·독립 reader0이다. flags9개와 원래FP aggregate33,554,432를 확인했다. R3 qualification SHA25644318fd4eab06cda8cc01e9046d52ac5b5a15290b0266fb7a341f506f91e4086는 모델 통과가 아니다.

현재 R3 전체 경로 C:/Users/user/Desktop/SmartFactory/RAMMIN_FULL_88023ae2d04c의 첫DrainTerminates 자식 PID76556/birth134394435808357412·실제argv를 확인했다. 시작가용RAM은19530305536B다. 이전과 시작RAM도 다르므로 향후 차이를 GC 설정만의 인과 효과로 단정하지 않는다. 두 전체 완료/최종 OS peak·독립 읽기·더 낮은 heap 경계가 남으며 제품·서버·VM·전체QA·Task상태·커밋을 변경하지 않았다.


## R3 전수 검산·근본 RAM 절감으로 방향 변경 (2026-11-18)

R3는9302.844초 후actualJava/root1·최종job잔류0으로 종료했다. Java heap OOM은 없고 마지막 여유3,211,751,424B가3GiB floor보다9,474,048B 낮았다. 최종held RSS peak14,296,412,160B/private14,604,390,400B이며, 마지막 partial progress는79,453,811distinct/queue18,157,378이다. [독립 전수 읽기](C:/Users/user/Desktop/SmartFactory/RAMMIN_20261118_13g_r3_3f4c9d21/failure-diagnostic-readback-r2.json)는actual0·30.203초이며 자원16,132개와소유메모리16,131개를원래guard/identity/cap으로대조해마지막physical floor1건만확인했다. SHA2560c2fb2e7aa140adb1b06da5a74bd1ca53a81aec612aaf313056056c15756004d. 전체 두 속성 완료·실측최소·QA PASS로 바꾸지 않는다.

사용자는 다른업무를멈추는방식대신RAM사용을줄이는근본해결을요청했다. 주담당은큰재실행을멈추고세읽기전용검토로 JVM정책·pinnedTLC메모리구조·모델표현을분리했다. OpenJDK21.0.10+7소스에서R3의free ratios는adaptive=true에서도적용되고, adaptive=false는Parallel세대resize경로를끄므로즉시채택하지않는다. 실제live heap은기존RSS/maxHeap만으로알수없다. statequeue8192→1024와stock ByteArrayQueue는구체적후보이며livenessindex를없애지는않는다. wake/observer/ForeignAttempt투영은별도fair-trace/변이증명전적용하지않는다. User다른Codex작업이활성인메타데이터는확인했으나메모리증가의원인으로특정하지않고공유보조프로세스를임의종료하지않았다. 보호3GiB/기존QA를낮추지않고, 제한된객체별진단과메모리절감후보비교를먼저진행한다.

## 검증기 메모리 원인·같은 진행량 절감 실측 (2026-11-18)

[상세 결과와 후속 실행 체크리스트](verification-ram-root-cause-20261118.report.md)를 작성했다. 실제 Java 진단은 최대5GiB process cap·runtime3GiB·원래 소유job/시간/자원 관찰 아래 순차 실행했고 Codex와 다른 업무는 종료하지 않았다. R1의 one-page peak/current 불일치는 자료 품질 실패로 보존했으며, 같은 held HANDLE/PID/birth에서 최대3read/50ms·모든raw보존·실제정상raw선택으로 한정한 새 도우미를32개 시험(0fail/error/skip·exit0)과 실제 selfcheck/원래 모델 prefix로 검사했다. 원래 고정 provider와 기존 증거는 변경하지 않았다.

120초 기존 설정은 heap used2,828,859,984B에서 진단GC 후234,677,824B로 줄어 그 시점의 상당량이 회수 가능한 객체임을 확인했다. 강제GC 후 수치를 자연 회수나 OS반환 성능으로 사용하지 않는다. stock BAQueue+buffer1024는77.156초에 private5GiB cap, G1+MaxNewSize512 후보는10.5초에 같은 cap으로 실패하여 미채택했다. G1기본·pause20·max512/time4는 초기 RSS 절감이 확인되지 않았다. 실패도 실제Java/root1·job잔류0으로 보존하며 OOM이나 모델FAIL로 오인하지 않는다.

이후 원래 model/cfg/16불변식/fairness/worker8/FP116/seed/queue8192를 유지하고 첫distinct≥1,000,000에서 비교했다. 기존1,000,209·queue398,803과 후보1,000,407–1,000,408·queue398,965–398,966, 같은level18·FP aggregate33,554,432/leaf2를 실제 JVM 내부에서 확인했다. NewRatio63 대신 NewSize/MaxNewSize512MiB를 쓰는 후보는 held OS RSS peak2.247→1.651GiB(26.51%), private peak2.965→2.069GiB(30.23%)였다. actual model child103.734→82.875초지만 반복 benchmark나 전체 runtime 개선율로 확대하지 않는다. 두 진단모두Java42/root0/job0, 독립reader0이며 Java42는 진단 완료일 뿐 모델PASS가 아니다.

[9개 실험·같은 진행량의 독립 비교](C:/Users/user/Desktop/SmartFactory/RAMMATCH_20261118_e4961f30/comparison-result-r1.json)는 actual0, SHA256a75cbd7dd117cbdc05bcfd409b1deca43a3ed0aa8fb6c22573d279685f8410d0이다. 새 명시적 progress observer는 compile0·128MiB selfcheck42·실제 원래 모델에서 threshold/overshoot/네 시점·FP 용량을 확인했다. 비교용 Python 검사32개·Ruff F·두 native실행 및 각 독립reader는 최종 바이트에서exit0이었다. 준비 중 reader 들여쓰기 오류/Ruff1은 실행 전 수정·검사 후 동결했고 실패 기록도 보존했다.

이번 수정은 진단/후보 프로필과 문서에 한정된다. 원래 full-r6·17소스·입력·프로토콜·TLA/Lean 속성·Task Master 완료 상태·제품/서버/VM/설치/커밋은 변경하지 않았다. 원래 두전체 완료/최소RAM은NOT VERIFIED이고8.3은 계속진행이다. 512MiB 후보를 검증기 전체 실행에 채택하려면 전체 자격과 장시간 인덱스 비용 확인이 남는다. 상태 수에 비례하는 NodePtrTable 보유량·배열 확장 peak는 별도 구조 문제이며 GC 조정만으로 해결됐다고 주장하지 않는다. 다른 앱을 닫으라는 반복 요청은 다음 작업으로 두지 않는다.


## 실제 Tableau 인덱스 구조 개선·RAM 재측정 (2026-11-18)

사용자 개선 지시에 따라 [검증기 인덱스 구현·결과](verification-bounded-index-20261118.report.md)를 추가했다. 처음 일반 NodePtrTable만 바꾼 대조는 실제 경로가 미사용이어서 채택 근거에서 제외했고, class origin/histogram/고정 소스로 TableauNodePtrTable/Graph를 확인했다. 실제 경로는 큰 directory/record를 run-local disk로 옮기고 공유64MiB page payload/8채널·강한 array캐시4096/계산1MiB·weak alias262144 한계를 적용했다. append의 detached alias, grow의 동일 객체·offset·slot 순서와 reverse predecessor idx를 보존했다. 첫 시제품의 tiny SCC마다4MiB zero-write 문제는 own Java81/controller1/job0 중단·보존 후 작은4095slot 이하 표의 메모리 경로로 보완했다.

R2 native 원본 binary 대조150068+53593 assertions exit0, 작은 direct1/shared2 최종LTL·BFS5916/114924·queue0·완전한 ten-variable 상태 집합/각2회 dump multiplicity가 일치했다. 잘못된ACK12·lostwake13·callertimeout13은 두 버전 모두 실제 해당 오류로 탐지했다. IO74/heapOOM3와 ownership·record길이·livealias ceiling78도 실패 폐쇄·실제 종료·job0을 검산했다. 새 Lean geometry/cache/alias 모델은 freeze 후 증명, whole1744 declarations/no sorry/no added axiom exit0,17/17 model-only 오류 변이 탐지다. Native geometry18/codec6/cache6/alias1벡터(4값)가 실제 모델 출력과 일치했다. 실제Java GC/IO/전체 TLC를 증명한 것은 아니다.

원래 전체 첫 cfg/16불변식/fairness·8workers·FP116/seed/fpmem0.05·DiskStateQueue8192·13GiB/young512를 유지한 새 paired prefix에서 held OS lifetime RSS1.658→0.995GiB(39.97%)·private2.071→1.416GiB(31.66%)였다. 약86→96초로 시간이 늘었으며 진단 GC 뒤 live heap도 후보가 더 컸다. 한 쌍의 초기 탐색·진단FullGC 포함 peak이며 전체 최소RAM·처리량으로 확대하지 않는다. metadata ceiling에선 dead alias만 회수했고, 살아 있는 alias 한계는78로 거부한다. 원문 중간 삽입된 완전한 고정 GC log만 별도 reader에서 분리해 JSON frame을 재조립하고 삽입 수/reader SHA를 보존했다. 메모리 값·원문·해시를 보정하지 않았다.

새 비교 JSON SHA2568ed2f05a8a3bcd07a4739284209b76dd276e0cf3596c366ede99a68469941b68, 실제Tableau 모델 대조8bf8ef8b266cdcad157578c1ea8fb45921a08a5ab592516224f2cdf57c794d96이다. 진단 도우미 각32시험/0skip·exit0와 native root0/job0, 각 독립 reader0을 확인했다. 제품/서버/VM/설치/커밋과 원래 full-r6/pinned17소스는 변경하지 않았다. U04/8.3·전체 두 속성·실측 최소RAM은 계속 미완료다. 다음은 새 checker의 나머지 필수 행렬/도달/변이·전체 프로필 자격과 큰 진행량/전체 완주 검증이다. Codex와 다른 업무 앱은 종료하지 않았다.


## RAM 개선 후보로 목표 재개·남은 기능 검증 실행 (2026-11-18)

사용자가 목표를 active로 재개했다. U04/8.3·Task Master26완료/1진행/18대기는 유지한다. 앞선 [RAM 개선 후보 기록](verification-bounded-index-20261118.report.md)의19개class와 원래 model/matrix/mutations 바이트가 같음을 다시 확인했다. 완료한 direct1/shared2 양성·이름이 확인된 ACK 오류와 정상/IO74/OOM3/metadata78 시험은 재사용한다. 새 후보에서는 원래 작은9양성·19reach·26safety가 남고, 앞선 두 속성을 함께 검사한 LTL 음성을 각 속성 단독으로 확인하는2조건을 추가했다. 같은 source인 mutant24/25도 각기 다른 target으로 유지했다.

실제 실행은 [R2 plan](C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/r2/plan-r1.json) SHA2561b951f5cdf277a918530d41e3f33c56dc5fadca5bff793426d878070506199cf, ownwork C:/Users/user/Desktop/SmartFactory/IDXSG_93cb5cd992e2이며 source/command/실제 child별 로그·신원·메모리·종료를 기록한다. 전체56조건/parent5400초, 양성900초·reach/mutation120초(원래 native20초 finalization 포함), Xmx1024m/Parallel/ExitOnOOM·RSS/private2GiB·launch5.5GiB/runtime3GiB·disk50GiB/artifact96GiB/log64MiB다. parent는 모든phase의최대시간합을 보장하지 않는 총상한이다. 도구27unit/0skip·exit0, 명시파일Ruff F와 PS5.1 parse exit0 뒤 시작했다. R1의 unused-import lint 오류는 Java 시작 전 보존하고 새R2에서 제거했다.

읽기 검토에서 미핀 class/추가TLA모듈을 매phase마다 거부하는 자동guard가 기존 실행기에는 없음을 찾았다. 실제 파일 추가·변조는 없었고19class/131input 정확집합·해시를 [실행 중 관찰](C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/closed-input-observation-r1.json)로 남겼다. 별도 closure 검사5개 음성시험도0skip·exit0이다. 이번 실제 결과는 관찰된 고정 입력의 기능 결과로만 검산하며 한 번의 관찰을 매단계guard로 부풀리거나 full_adoption으로 처리하지 않는다. 다음 전체 계약에는 이 guard를 소스·해시와 함께 연결한다. 현재reach는 기본deadlock검사를 유지했으므로 원래-deadlock 절차와 차이를 명시한다. 실제 named witness/exit12만 존재 근거이며 exit11/timeout/OOM은 미검증이다.

현재 [실행 상태](C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/resume-status-r1.json)는 중간기록이며, batch 마지막 실제exit·자원/clock/terminal·class origin·완전한로그를 독립reader로 검산하기 전에는 전체gate를 통과로 보고하지 않는다. 현재 검사로 큰 shipped-small3·direct5 두full을 완료하지 않는다. 이후 새full profile의flags/실제FP33554432·87600 lifecycle/계약 결합과 현재소스검증이 필요하다. 제품·서버·VM·설치·커밋은 변경하지 않고 Codex·업무앱도 종료하지 않았다.


## 후보 검증기 남은 작은56조건·독립 읽기 완료 (2026-11-18)

[정확한 범위·실행·후속 작업](verification-index-gates-20261118.report.md)을 정리했다. R2 batch56개(양성9/reach19/safety26/단독LTL2)는23.22분에 root0·job0으로 끝났다. 모든 정상 조건은 원래BFS상태수·queue0·finalLTL/exit0, reach/safety는지정명·실제counterexample/12, LTL은해당단독property/finalgraph/13을확인했다. 원래동일class의양성2·ACK1을재사용해작은양성11/13·reach19/19·mutants29/29다. 고정입력의기능근거이며새전체checker채택으로해석하지않는다.

R3reader실제exit0은56개argv·source/actualclassorigin·PID/birth·sameHANDLE lifetime peak·clock/paging/resource/terminal·원문과정리를전수대조했다. 입력은19class/131files가실제관찰과최종검산에서같지만매phaseguard는아니므로다음full계약에는그검사를결합한다. 첫derived reader의변수shadowing으로plan해시가잘못연결된오류는보존했고변수분리·최종plan강제재검사뒤R3로원문만다시읽었다. Java56개재실행이나원문변경은없다. 최종receipt SHA256bd55f5af5944890292c3398b21e59f2a68275249cbf191730752098ca77c8195, plan1b951f5cdf277a918530d41e3f33c56dc5fadca5bff793426d878070506199cf이다.

최대child RSS1,195,991,040B/private1,202,290,688B는Xmx1GiB의작은기능검사기록으로full최소값이아니다. 실제남은큰조건은shipped-small3와direct5두fresh singleton이며새fullprofile의flags·FP실측·lifecycle/closure/source결합도남았다. 기존13GiB/young512 prefix와다른소형profile임을구분한다. Task26done/1progress/18pending과U04/8.3진행을유지했고제품·서버·VM·설치·커밋·Codex/업무앱은변경/종료하지않았다.


## 목표 재진행·개선 후보 실제 설정 확인 (2026-11-18)

목표active와U04/8.3을확인하고 [후속 profile 실제 결과](verification-index-gates-20261118.report.md)의configuration-only 범위를수행했다. 원래full-r6/17소스/563도구/32제품소스·모델·두속성·보호판정은유지한다. 새계약의lifecycle5조건과flags→sizing 두Java,code5/input3/overlay19/sizing1의전후closed-tree,동일HANDLE의실제peak/terminal·clock/paging·source·cleanup을독립검산했다. 최종 R2 actualJava0/owner0/job0/reader0이며 단위17개0skip·증거변조14사례(별도1method)·Ruff F/PSparse도exit0이다.

실제flags는Xmx13312m/Parallel/young512/free10,5/Shrinkfalse/GCTime19/ExitOnOOM·NewRatio2,Runtime.maxMemory13779861504B/FPaggregate33554432다. FPSet실제할당이나전체RAM측정이아니다. cap8GiB/prelaunch11.5/body12.5/stable12.5625/runtime3GiB는정책이며실측최소·순간초과없는OS한도로표현하지않는다. 첫R1reader의self.pid자기대조누락은14음성중1실패로보존하고새R2의별도PID/argv결합·실제재실행·독립reader·14음성거부로보완했다. oldOOM3은VM fail-fast이며overlay중간할당OOM안전성으로확대하지않는다.

R2계약 SHA2acd5b8804d74daa500908b6b9519bcaa04c894313cb659bd8e2dc90bcc2e2b4, [최종확인](C:/Users/user/Desktop/SmartFactory/IDXPROFILE_20261118_98e4b56c_r2/verification.json) SHA2c47ef70b67280027acdcc76de0c5a4429db455225fe289ed4bf7d81d445a5a0이다. 원시실행은IDXPF_6eacda141e3f에보존했다. 다음은새full계약/실행기/reader자격·큰shipped3/두direct5이며full_adoptionfalse/minimumRAM미검증·Task26완료/1진행/18대기를유지한다. 제품/서버/VM/설치/커밋변경이나Codex·업무앱종료는없다.


## 후보 전체 실행기 자격 완료·shipped 실제 시작 (2026-11-18)

[정확한 새 계약·명령·현재 범위](verification-index-gates-20261118.report.md)에연결했다. scripts/temperature-pair-verification/candidate의새7소스와사본,원래full-r6·configuration R2·19class를결합했다. 원래리소스/clock/paging/ownedprotocol은유지하고3GiB floor/8GiB processcap·phase전후closedtree·모든메모리observation ledger/필수retry파일·최종held원문을검산한다. 도구38개0skip·Ruff F/PSparse0,새lifecycle5조건·실제flags/sizing/direct1의BFS5916/jointtemporal11832/최종LTL·owner0/job0·독립reader0,실제증거17음성사례3methods/0skip/exit0을확인했다. 원래작은56조건은반복하지않았다.

계약b795d1c4867337eb058c518b7572a45f975701dafde43d402a674580295ff77d와자격receipt315f07f407f582adff5b300caf3cab75d4c1bb797b0842fb98c7792051a15fb5를고정하고shipped-small3를별도owned run으로시작했다. work IDXSHIP_1767135954af/session44497/실제Java96212다. 21:34:16시작뒤첫liveHANDLE관찰은동일PID/birth·Wait258/exited0·distinct522411/queue172292를확인했다. 이는중간관찰이고전체완료나최소RAM이아니다. shipped는21600초/parent22800초·원래worker8/fp17/seed를유지하고고정BFS36202260/jointtemporal72404520/queue0·최종LTL과terminal검산을요구한다. direct5두singleton은아직미시작이며원래43200×2/parent87600을별도로유지한다.

Task26done/1progress/18pending·U04/8.3·전체목표active를유지했다. 다음은같은실제프로세스관찰·완료시독립reader이며,원시실패/불충분을보존하고source/Linux/commit연결을거쳐야한다. 제품/서버/VM/설치/커밋이나다른업무앱/Codex는변경/종료하지않았다.


## 같은 큰 실행 관찰·Linux 후처리 연결 준비 (2026-11-18)

직전turn은후보실행기/자격/큰탐색시작으로실제진전했다. 이번에도session44497와Java96212/생성FILETIME134394788557127642의실제liveHANDLE을읽었고재시작하지않았다. [관찰및별도후처리범위](verification-index-gates-20261118.report.md)에연결했다. live-r6는lastD2,189,521/queue569,754·현재RSS3,251,425,280B·peak3,262,406,656B/private3,625,136,128B·peak3,636,461,568B,Wait258/exited0이다. 전체완주나최소RAM은아니다. 속도변동과낮은구간을관찰했으나선형ETA/지속누수/IO단독원인은확정하지않는다. OS논리IO111.234초차이를읽고우선순위/affinity도조회만했으며GC/JVMattach/소스나우선순위를바꾸지않았다.

기존postcheck가후보의새schema/stages를소비못해동결candidate밖 scripts/temperature-candidate-postcheck에별도adapter와README를준비했다. 원래563/현재32·소스/입력/의존/snapshot/5closedtree·양쪽native모든rawhash,실제command/identity/exit/reason/log·held/terminal·completeBFS/temporal와보호정책을연결한다. 최종31tests0skip·Ruff F0,Windows/WSL prepared0이며실제큰gate는아직미실행이다. 실제flags/sizing2stage재사용확인과불일치거부를포함하되syntheticshape를full성공으로세지않는다. [검사기록](C:/Users/user/Desktop/SmartFactory/POSTCAND_20261118_6b79214e/verification.json) SHA016e38f9e6d9f1c2e609a16d482cd2b11a2c61c0901af263985f154c84a7f601과source사본·주담당준비검산을보존했다.

실제postgate는양쪽큰조건의성공/독립검산뒤원래보호identity→binding→rootFD→identity/120s만실행하며current binding pending/wholefalse를유지한다. 원래binding결과를현재source일치로확대하지않는다. 다음은동일shipped완주관찰·성공시native독립검산과direct5pair다. Task26/1/18·8.3과전체목표active를유지했고동결7소스·19class·old17과제품/서버/VM/설치/커밋/Codex/업무앱은변경/종료하지않았다.

## 목표 계속 수행·현재 소스와 기존 근거 재검산 (2026-11-18)

같은 Java96212/session44497의 실제 실행을 유지했다. live-r8의 마지막 진행은 distinct2,660,504/queue668,269이며 실제RSS는약3.03GiB였다. 진행 중 관찰이며 전체모델통과·최종peak·실측최소RAM은아니다. shipped는아직실행중이고direct5두singleton은미시작이다.

[읽기 전용 재검산](C:/Users/user/Desktop/SmartFactory/SOURCECORR_20261118_72c4a901/existing-evidence-readback-r1.json)은exit0, SHA256 `10ef50e926a451de6786816fbb5794824b99676a7540350b65660ecff2fc0e62`다. 현재32pin/native23개와기존native540·이미지bounded30/reach33/mutation39의영수증/로그연결을확인했다. driver AST는199정의동일·13변경·3추가·삭제0으로기존대응기록과일치했다. temperature1 projection가정·공유startup/cleanup차이·형식모델의범위한계를유지한다. 새회귀/모델실행으로중복집계하지않으며현재commit결합이나8.3완료로처리하지않는다.

AGENTS.md를다시읽고백업불필요·동일소스동시변경금지·기존증거보존·미검증완료표시금지를적용했다. 자세한범위는[검증기기록](verification-index-gates-20261118.report.md)을따른다. Task26완료/1진행/18대기·U04/8.3과전체목표active를유지하며,다음은같은실행완료시독립검산이다. 제품/동결실행기·서버/VM/설치/커밋과Codex/업무앱은변경/종료하지않았다.

## 후처리의 최종 시간 검사·증거 재봉인 보완 (2026-11-18)

실제같은Java96212/session44497을관찰하며root+3읽기검토를진행했다. 별도postcheck가최종helper/driver/FD해시시간초과를놓치던경계를RED6fail/exit1로보존한뒤수정했다. 검토계약b795전용입구와gate뒤native증거재봉인도연결했다. 원래4gate+최종해시는120초,큰증거의사전/재봉인은각1800초의협조적예산이며hard watchdog은아니다.

최종Windows42개·0skip·1.052초·exit0과Ubuntu42개·0skip·5.084초·exit0,명시2파일Ruff F와Windows/WSL prepared0을확인했다. 같은42조건을84개독립성공으로합산하지않는다. 추가11개는모의run/시간/변조/미검토계약거절이며실제Linux보호gate나large성공이아니다. [최종원문·소스](C:/Users/user/Desktop/SmartFactory/POSTCAND_R2_20261118_a3c64d90/verification.json) SHA256 `78c38e23874e0238f3c118eb11012bac6f27c2aedb2251e3a157d6837c617185`와[범위·남은조건](verification-index-gates-20261118.report.md)에연결했다. Windows전체resource/ledger검사는계속원래reader가담당한다.

live-r11의실제HANDLE은Wait258/exited0·마지막distinct2,823,121·RSS약3.09GiB이며session44497도실행중이다. 최종RAM/최소요구량/large완료는아직미검증이다. 동결candidate7/19class·5closed tree·현재32소스는그대로였다. Task26/1/18·8.3/목표active를유지하며같은실행이성공하면독립검산후direct5pair로이어간다. 제품·서버/VM/설치/커밋·Codex/업무앱은변경/종료하지않았다.

## 후처리 도구 근거를 대시보드에 반영 (2026-11-18)

대규모검증의실제실행을관찰하던중새후처리R2형식이대시보드에서unconfirmed로표시되는RED1/exit1을확인했다. 영수증·원래로그·시험한소스사본해시를대조하고Windows42/Linux42도구시험과실제large/Linux보호gate/8.3미완료를구분하도록parser를연결했다. counts·Task Master 상태는바꾸지않았다. 같은42개를84개독립성공으로합산하지않는다.

최종HTTP12개·0skip·exit0과실제브라우저exit0,데스크톱/모바일·자동갱신·오류복구·scope/제약·외부요청/콘솔오류0·원본불변을확인했다. [검사원문·소스·화면](C:/Users/user/Desktop/SmartFactory/DASH_POST_20261118_51a0e763/checks.json) SHA256 `ba922729f356e544bc2576a83cbd03a6c7c55101b7ee3dc8109193658cd451f3`와[정확한범위](verification-index-gates-20261118.report.md)에연결했다. 이12개는대시보드자체검사이며최근범위검증카드는기존후처리R2원문연결을유지한다. 로컬8766의소유Node26744만신원/포트확인후89784로재시작했고운영서버나Codex는종료하지않았다.

live-r21은동일Java96212/session44497의실제진행을확인했고마지막distinct3,144,624·RSS약3.23GiB였다. 32현재소스·동결7소스/19class·5closed tree는그대로였다. full/최소RAM·8.3과후속단계는미완료이며목표active·Task26완료/1진행/18대기를유지한다. 다음은같은shipped완료시독립검산이다. 제품코드/형식모델·운영서버/VM/설치/커밋은변경하지않았다.

## 진행 로그 정체의 읽기 전용 진단 (2026-11-19)

실제 같은 Java96212/정확한 생성FILETIME·session44497은 살아 있지만, stdout은11월18일23:39:44/마지막distinct3,144,624에서 갱신되지 않아 이후 BFS 진전은 미확인이다. [읽기 전용 진단](C:/Users/user/Desktop/SmartFactory/IDXSTALL_20261118_4c2a9e8f/diagnosis.json) SHA256 `6dfbd9bcd394ddd7ca0e0e9509f46d24c395bab353b42799e01e5779360de011`은52.297초 동안 CPU6.28125초·read12,535회/102,686,720B·write12,470회/102,154,240B의 실제 증가를 확인했다. 모두8KiB 페이지 단위이며 프로세스 전체 논리 I/O라 물리 디스크나 index만의 값으로 단정하지 않는다.

새134,217,712B directory 생성 시각과 grow/arena 재삽입 소스, 이전64MiB/새128MiB directory가 전역64MiB cache를 공유하는 구조는 긴 확장/재해시 I/O와 강하게 부합한다. 실제 stack/caller·단일 원인·완전 deadlock은 확인하지 않았다. 두 서브 검토와 주담당의 소스/원문 대조만 수행했고, 자세한 가정·첫 collector의개수 가정 오류와수정·미확인은[검증기 기록](verification-index-gates-20261118.report.md)을 따른다.

같은 실행과 원래 시간/자원 보호를 유지한다. JVM attach·GC·소스/프로필·우선순위 변경이나 프로세스 중단·재시작은 하지 않았다. 실제 종료 전 통과/최소 RAM을 확정하지 않으며, 실패하면 이번 근거에 따라 다른 수정본의 자격 검사를 준비한다. Task26완료/1진행/18대기·U04/8.3/전체목표active를 유지하고 후속 단계는 완료 처리하지 않았다.

## RAM·인덱스 지연 개선 후보의 격리 보완 (2026-11-19)

목표를 이어가며 같은 Arena에서 key/offset을 재배치하고 충돌 탐색 중 cold array 복원을 줄이는 후보를 별도 폴더에 준비했다. 실행 계획5.1의 읽기 전용 검토를 통합해 조회 writes0·cold target·교체/done/append·전체 mapped weak 수거 후 grow reads0/writes2 기대값을 추가했다. 초기 키 입력이 실제 충돌·wrap을 만들지 않는 빈틈도 찾아 산술 입력을 보완했다. **후보는 미컴파일·미실행·미채택**이며 원래 live checker·계약·Java 소스/19class를 유지한다.

[준비 절차](C:/Users/user/Desktop/SmartFactory/IDXREHASH_PREP_20261119_7a65d19c/README.md)와 [준비 바이트·Python 입력 산술 검산](C:/Users/user/Desktop/SmartFactory/IDXREHASH_PREP_20261119_7a65d19c/preparation-review-r1.json) SHA256 `bb1397aa71afe4724882e756649828e1f1e37b303ae0485784c043c542f61b92`을 보존했다. 주담당의 해당 검산은 exit0이다. 실제 Java/형식 증명·큰 성장·full/Linux/source/commit 검산은 실행하지 않았으며 기존42/12도구 검사에 합산하지 않는다. [위험·정확한 기대값·다음 자격 조건](verification-index-gates-20261118.report.md)에 한 번 정리했다.

live-r32의 동일 Java96212/정확한 생성FILETIME는 Wait258/exited0·RSS약3.23GiB다. 마지막BFS 로그는23:39:44/distinct3,144,624에서 정체돼 있어 이후 탐색 진전은 미확인이다. 같은 실행의 고정 예산과 보호 조건을 유지하고 실제 종료 결과를 독립 검산한다. 성공하면 같은 계약의 pair로 이어가며, 실패하면 이번 후보의 별도 자격 검사를 수행한다. 8.3과 전체 목표는 active·Task26/1/18이며 제품·서버/VM·설치·커밋은 변경하지 않았다.

## 큰 인덱스 확장·전수 재로드 시험 작성 (2026-11-19)

기존 live checker를 유지하면서 [별도 supplementary probe](C:/Users/user/Desktop/SmartFactory/IDXGROW_PREP_20261119_d47e82ba/README.md)를 작성했다. 약314만 key의64→128MiB directory 성장 반환, 독립 물리-slot fold·원래 값·live/detached·새 key 삽입과 실제 flush/clear 후 전수 재로드를 확인하는 코드다. stored key 오류를 live body가 가리지 않도록 body decode 전에 key-only 조회를 검사한다. **Java는 미컴파일·미실행**이며 현재 소스/19class와 봉인 후보 R1은 변경하지 않았다.

[Python 입력 산술·해시 점검](C:/Users/user/Desktop/SmartFactory/IDXGROW_PREP_20261119_d47e82ba/input-review-r1.json) SHA256 `7376b422e6a2bb477f9a56f97c0599f5e0bef7fe9185d1ed5f2f99fd5bb67969`은 실제 exit0이다. 작은6143입력 fold와 큰 조건의 산술·16개 예상 native 출력만 확인했으며, native 비교/새 owned runner·계약/형식 연결·큰 성장 성공/최소RAM은 미검증이다. [검증기 기록](verification-index-gates-20261118.report.md)에 고정 경계·예산·누락된 실제 실행 관문을 연결했다. live-r36은 같은 실제Java96212/생성FILETIME·Wait258/exited0·RSS약3.23GiB를 확인했으나 BFS는23:39:44에서 무갱신이다. Task26/1/18·8.3/목표active를 유지한다.

## 키 불변·소유권 소스 대조와 진행 로그 재개 (2026-11-19)

봉인 후보의 key-only 조회에 필요한 정상 호출 가정을 원래 stock/후보 및 JAR과 같은 전체commit의 상위 소스로 대조했다. 정상 유효 위치의 FP prefix·persist 연결과 init→worker 시작→join→finalCheck 순서, final SCC queue 소유권의 근거를 확인했다. 잘못된 helper 위치·강제/외부 호출·전체 bytecode 의미/형식 증명으로 확대하지 않는다. [입력 봉인 R2](C:/Users/user/Desktop/SmartFactory/IDXKEY_AUDIT_20261119_9194e7a2/source-inputs-r2.json) SHA256 `652b8bbf744c5313eee9f2bbad7b42cf6e9a13a1aca3e3a059afff5c62aa341a`와 [정적 결론·제약·정규화 수정 근거](verification-index-gates-20261118.report.md)에 연결했다. collector2회·명시Python2파일 Ruff F exit0이며 새 Java/형식 checker는 실행하지 않았다.

live-r39의 같은 실제 HANDLE은 살아 있고,01:43:33에 distinct3,145,743으로 로그가 다시 증가한 사실과 새 같은 크기 directory 생성도 확인했다. 이후 계속 탐색 중이라는 선형 추정이나 full/최소RAM PASS는 하지 않는다. 같은 실행·원래 시간/자원 보호를 유지하고 실제 종료를 검산한다. Task26완료/1진행/18대기·8.3/전체목표active를 유지하며 제품·서버/VM·설치·Git 작업은 하지 않았다.

## native 단계 판독 component 32개 회귀 확인 (2026-11-19)

단일 native 단계의 명령/PID·생성시각·held 종료·UTC/resource/ledger/peak를 검사하는 별도 component를 작성했다. 첫17개에 빠졌던 timestamp coverage의 정상 자료 거부 오류를 ERROR2/exit1로 재현한 뒤 수정했다. 중간 합성 clock/commit 자료 오류와 당시 로그/소스도 보존했다. [최종 R4](C:/Users/user/Desktop/SmartFactory/IDXPROBE_STAGE_20261119_61dc8a2e/reader-tests-r4.json) SHA256 `b83353f61408cfa5339e2da955ebc1d91d6d2db38b07ffa4ba9d2f893d878f03`은32개·0skip·0.729초·실제 child exit0이며 명시Python3파일 Ruff F exit0이다. 게시 fixture 영수증/175원문 hash와 전후4source/snapshot을 검산했다.

이는 판독기 도구의 한정 시험이다. 합성 nonzero/coverage를 실제 IO/OOM으로 계산하지 않는다. 전체 새 native controller/root·독립 plan·source/class·오류 로그 의미·완전한 evidence inventory와 형식/전체 모델 조건은 남는다. [구체 범위·실패 이력·caller 의무](verification-index-gates-20261118.report.md)를 따른다. frozen7source/기존19class와 실행 중 checker는 그대로다. live-r43은 같은 실제 HANDLE과02:26:45의distinct3,918,581·RSS약3.37GiB를 확인했다. 전체 peak/최소RAM/8.3완료가 아니며 Task26/1/18·전체목표active를 유지한다.

## 메모리 개선 후보의 실행·독립 검산 준비 (2026-11-19)

AGENTS/실행계획과 Task Master를 재조회해 현재8.3을 이어갔다. 격리된 controller·reader·native PS wrapper·회귀4파일을 준비하고, 이전 단계의 before-closure 재사용과 증거 폴더 링크 허용을 실제 RED2fail/exit1→수정 후 통과로 확인했다. 최종 Python41개·0skip·exit0, native PS5.1 x64 parser/helper14조건·exit0, 명시 Python5파일 Ruff F·Prepared 모드도 exit0이다. [준비 검산·소스·로그](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_7c09f4a2/verification.json) SHA256 `41350ee370840303068e0ec043349b68cc1ecdce32042d959d083bb785a6ea43`와 [정확한 범위·남은 실제 관문](verification-index-gates-20261118.report.md)을 연결했다.

새 plan/source 사본은 고정했지만 lifecycle/compile/qualify 폴더는 비어 있고 새 Java는 실행하지 않았다. 기존Java96212에 대한 중복 실행 거부만 읽기 확인했다. live-r48은 같은 실제 HANDLE·03:10:48의distinct4,789,776·RSS약3.37GiB를 확인했고 session44497은 계속 실행 중이다. 실제 종료 검산 전 현재 실행을 재시작하거나 새 후보를 채택하지 않는다. 전체 탐색·형식/native 대응·Linux/source/commit·최소RAM은 미검증이며8.3/목표active·Task26/1/18을 유지한다. 제품/서버/VM/설치/Git 작업은 하지 않았다.

## 인덱스 개선본의 실제 비교14단계 확인 (2026-11-19)

기존 full은 원래6시간 한도/실제Java·controller exit1로 종료했다. 원래 프로세스들의 실제 종료/부재와 job active0·입력/class 보존을 [실패 전용 판독](C:/Users/user/Desktop/SmartFactory/IDXSTOP_20261119_2b4d8c1e/budget-stop-readback.json)으로 확인했다. 마지막distinct5,086,418/queue1,110,035이며 최종 temporal 검사·전체 최소 RAM은 미완료다. 같은 실행을 반복하지 않았다.

새 `TableauKeyCoherence`의 선언을 동결한 뒤27개 명시 정리/141선언·9/9변이·native prefix4벡터를 확인했다. 전체 Lean도1885선언·exit0이고93개 최종 소스/설정/statement 전후 바이트를 결합했다. [증명 원문](C:/Users/user/Desktop/SmartFactory/KEYCOHER_20261119_69ed4a20/verification.json) SHA256 `4052bdfdfe44dc176a3c18cfe8b32167a574122a7e53888923b7fefa6d55513b`은 키/시작점/단일 binding의 한정 결과이며 전체 probe/grow나 TLC 완료가 아니다.

Q1의 실제 API 시험에서 launcher 입력 폴더 누락을 확인했다. 원래 실패와 실행 바이트를 보존하고 Q2에서 controller 흐름 RED42/1fail→최종45개·0skip·exit0으로 보완했다. 새 lifecycle5조건·compile을 거쳐 native14조건을 실제 실행·독립 판독했다. 큰 fixture는3,145,727 key의 확장/물리 슬롯/값·새 삽입·재로드를131.430초에 마쳤고 peak RSS약1.99GiB다. 전체 TLC의 최소 RAM이나 이전 실행과의 절감률은 아니다. [최종 Q2 근거](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_4d928b6f/verification.json) SHA256 `8f76f26123d321a60189051d57ebce3d1c3a9e11b3cf820546f56b929fc04dd6`, [실제 명령·범위·실패 이력·남은 관문](verification-index-gates-20261118.report.md)에 연결했다.

현재 후보는 미채택이며 first-empty/copy 형식 대응·새19class의 원래 작은 TLC 비교와 전체 shipped/direct5·Linux/source/commit이 남는다. 독립적인 flags/sizing 근거는 검토해 재사용하며 전체 검사를 자동 반복하지 않는다. Task26/1/18·8.3/전체 목표active를 유지하고 제품·서버·VM·설치·Git 상태는 변경하지 않았다.

## 인덱스 복사 순서의 한정 검증 완료·원래 TLC 비교 대기 (2026-11-19)

목표 재개 후 `TableauRelocation`에서 실제 publish-before-copy·오름차순 first-empty·key→offset·실패 후 정상 반환 금지와 성공 후 retire를 확인했다. 주담당의 native 소유 실행과 독립 raw 판독은 각각exit0이다. 정상8조건/181,409상태·도달6·고의 오류15/15를 확인했으며, 이는 작은 알고리즘 모델의 결과다. [독립 판독](C:/Users/user/Desktop/SmartFactory/TRCOPY_R2_20261119_a092b6d1/readback.json) SHA256 `18f09e083d912f516f7a000f68ebfb6d3ba3458f1fbd3bf0143a22f6ba35f282`와 [명령·원시 로그·소스 대응·가정·한계](verification-index-gates-20261118.report.md)를 연결했다. cold read·실제 IO/weak-GC·임의 크기와 전체 최소 RAM은 이 모델의 증명이 아니다.

다음은 개선 후보19class의 원래 작은 TLC 양성/음성 조건을 새 고정 입력에 연결하는 일이다. 기존 무관한 flags/sizing·runtime 근거는 의존성별로 재사용한다. 원래 full/shipped/direct5와 Linux/source/commit을 마치기 전 후보 채택·8.3 done으로 바꾸지 않는다. U04/8.3·전체 목표active·Task26완료/1진행/18대기를 유지하며 서버·VM·설치·Git 상태는 바꾸지 않았다.

## 개선19class의 작은 전체내용 비교 확인·원래56조건 실행 (2026-11-19)

새 고정 plan `89d773f0b99fde3e2b79fb5704cef30e2496b9e6817810157b9fcbdebf78a3e8`에서 parity5개를 실제 실행하고 변경되지 않은 stock5개의 원문276파일·부모3파일을 재사용했다. [강화 R2 판독](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/parity-readback-r2.json) SHA256 `414c5771f73b9d55937af5bb50772ee86d7dedbb33d85a8a585f878210dad09f`은 actual root/reader exit0·job0,정상5,916/114,924상태의 전체 내용/multiplicity2 일치와 세 실제 음성 검출을 확인한다. 새19class에 옛 paged 결과를 차용하지 않았다. [정확한 명령·소스·도구28회귀·조건부 flags/sizing 재사용과 한계](verification-index-gates-20261118.report.md)를 따른다.

원래56조건은 같은 owned 실행 `IDXRSG_881f0de7f5fa`에서 진행 중이며, 원래 입력/예산/worker·2GiB 작은 자원 정책을 유지한다. 종료와 강화 R2 raw 판독 전 완료로 표시하지 않는다. 다음은 기존 candidate7을 보존한 새 full revision과 원래 전체 조건·Linux/source/commit 결합이다. 전체 최소 RAM·U04/8.3은 미완료이며 전체 목표active와Task26완료/1진행/18대기를 유지한다.

## 개선19class의 원래 작은61실행 검산 완료·새 full revision 준비 (2026-11-19)

원래56조건의 actual root와 강화 R2 reader 모두exit0을 확인했다. 정상9·도달19·안전성 의도 오류26·시간 속성 의도 오류2의 raw/신원/종료/클래스·원래2GiB 자원/UTC/ledger를 검산했다. [gates R2](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/gates-readback-r2.json) SHA256 `b1e1d16f0eba6f15749c10f21d0aaccc606d9c83022772a784ca1dc2ab63d50f`, [작은 범위 최종 봉인](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/verification.json) SHA256 `9169be28e2a9c609584353c7d184d4c096d466116c77942914abff79b20524f0`을 연결했다. 선행 parity 새5회와 합쳐 새61회 actual 실행의 한정 근거다. stock5회는 원문 조건부 재사용이며 새 실행으로 세지 않는다. 비교용 SQLite 임시 중복 약1.06GiB를 정리했고 원래/새 상태 dump와 raw·소스는 보존했다. [세부 범위·수치·실패 이력·정리 기록](verification-index-gates-20261118.report.md)을 따른다.

다음은 실행된 candidate7을 보존하는 별도 full revision과 새 lifecycle/fixture다. overlay 자격은Q2/이 작은 결과, JVM/sizing은기존profile의 조건부 재사용으로 구분하며 충돌 없는 모듈명·원래87600초/8GiB 정책과 model/cfg/완료 조건을 유지한다. 실제 shipped36m/direct5 두 의무와 Linux/source/commit이 남았으므로 전체 최소 RAM·U04/8.3을 완료하지 않는다. 전체 목표active·Task26완료/1진행/18대기를 유지한다.

## 개선본 full R2 자격 검산 완료·첫 전체 조건 시작 (2026-11-19)

새7소스의52회귀·0skip·exit0, nativePS helper9개·parser·Ruff F와 실제 lifecycle5조건을 확인했다. 첫 fixture는 모델0이었으나 경로 구분자 표기 때문에 reader가 거부한 기록을 보존했다. 별도 `candidate_rehash_r2`에서 canonical CLI와 마지막 hash 시간 경계를 보완했고, 새 fixture의 actual native/독립 reader 모두exit0·job0이다. 모델5,916distinct/queue0·final temporal11,832상태를 확인했다. [최종 fixture 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_acaef9521076/fixture-readback.json) SHA256은 `ad01c83ffd892d6520ee5a862352731f7b486a281bd1ae6cd3a07a691b61769b`다. 원래 model/cfg/16불변식/2시간속성/공정성·8GiB/87600초 정책은 변경하지 않았다. [실제 명령·실패 보존·각 검증의 정확한 범위](verification-index-gates-20261118.report.md)를 따른다.

다음 전체 action `IDXSHIP_f81df6bebe9c`의 시작 guard를 충족하고 원래 owned controller가 실제 생성됐다. 아직 최종 결과가 없으므로 완료로 표시하지 않는다. shipped36,202,260distinct와final temporal72,404,520 전체, direct5 두 원래 의무, Linux 보호 자료와현재source/commit 결합이 남는다. 전체 최소 RAM·U04/8.3은 미완료이며 목표active·Task26완료/1진행/18대기다. Codex와업무 앱을 임의 종료하지 않았고 서버·VM·설치·Git 변경은 하지 않았다.

## 전체 검증 계속·후속 대조 도구64회귀 확인 (2026-11-19)

session38468/Java39688의 같은 실제PID/생성/미종료를 재확인했다. 06:39:04에는4,903,707distinct/queue1,089,506으로진행 중이며 전체 완료가 아니다. 중복실행·모델/기준 변경은 하지 않았다.

대기 중 별도`temperature-rehash-postcheck`를 준비해 최종Windows **64시험·0skip·exit0**과독립 읽기검토, 명시Ruff F를 확인했다. 새19class의자격·완전 inventory/lifecycle·실제fixture admission과 controller의원래 direct-parent를 연결한다. 기존 source/FD gate 순서·120초·별도1800초와옛adapter3파일은 보존했다. [봉인 근거](C:/Users/user/Desktop/SmartFactory/POSTREHASH_20261119_fee7bc3f/verification.json) SHA256은 `77da3bc7e6f77334b563ea91ce9bd318ab96c7fb42d354447446398aa008e463`이고, [실제 명령·범위·읽기 결합의 한계](verification-index-gates-20261118.report.md)를 따른다. 준비검사64개는 모델실행 수가아니며 실제Linux gate는0회다. 전체shipped/direct5·Linux환경/원래source/FD gate·현재source/commit 결합이 남아 U04/8.3·전체 목표active와Task26/1/18을 유지한다.

## 개선 소스 보존·기존 540/F01 재사용 대조 (2026-11-19)

실행 원본과 이전 검증본을 덮어쓰지 않고 `index-storage-rehash`에 Q2 최종 Java10개·NOTICE·실제 compile command3개를 동일 바이트로 보존했다. 소스10/10과 Git raw/filtered OID가 같으며, 컴파일·객체 저장·index/commit 쓰기는 하지 않았다. [소스 보존 근거](C:/Users/user/Desktop/SmartFactory/JAVASRC_20261119_31b7e736/verification.json) SHA256은 `380f9b2b2bf20bde575777814cb425d06bb72bb4a7b693c4704d1ed796de048f`다.

현재32/32와 기존 native23/23·540log/exit0·실제 F01 파일/command·보호 자료와 stash6을 재대조했다. [재사용 준비 근거](C:/Users/user/Desktop/SmartFactory/JAVASRC_20261119_31b7e736/source-reuse-preparation.json) SHA256은 `209b17105e40954cfbe159457b02bf71b2c2195544dfb8e67387bb138ac2fa52`다. 540시험을 새로 실행한 것은 아니며 기존 source/action projection과 원래 가정의 한계를 유지한다. [정확한 범위와 최종 관문](verification-index-gates-20261118.report.md)을 따른다. 전체 모델은 같은 session38468/Java39688로 계속 관찰하며 shipped/direct5·Linux/원래 source/FD gate·실제 commit 결합은 미완료다. U04/8.3·전체 목표active·Task26/1/18과 최소RAM 미검증을 유지한다.

## 현재 대시보드 화면 확인·전체 모델 검증 계속 (2026-11-19)

대시보드의 별도5파일을 자체 검증과 연결했다. 기존 HTTP12개는 source/snapshot/log/exit가 같은 범위에서 재사용하고 현재 HTML을 포함한5파일의 전후 SHA·캡처를 결합한 브라우저 검사를 한 번 실행해 exit0을 확인했다. desktop/mobile·자동 갱신·오류 복구·원본 불변·실제 localhost8766 연결을 확인했으며 UI 코드나 작업 상태를 변경하지 않았다. [원시 결과와 소스](C:/Users/user/Desktop/SmartFactory/DASH_CURRENT_20261119_2daf92b8/verification.json) SHA256은 `f693a99f70592515382d8470b7f59e032a0023ae9c1925f9e3038268fb8bd1af`다. 문서의 ‘다음 작업’은 읽기 쉽게 정리했다.

이는 화면 연결의 확인이며 제품/모델 합격이 아니다. 최신 소스 보존 기록의 일반 범위 검증 카드는 확인 필요를 유지한다. 같은 전체 모델 session38468/Java39688은 계속 실행 중이고, 최종 상태·독립 검산·Linux·실제 commit 결합을 마치기 전 U04/8.3·최소 RAM을 완료로 처리하지 않는다. 상세 조건과 한계는 [검증 기록](verification-index-gates-20261118.report.md)을 따른다. Task26완료/1진행/18대기·전체 목표active를 유지한다.

## 첫 전체 모델 탐색 완료·최종 검사 진행 (2026-11-19)

09:51:38 KST에 같은 shipped 실행이 generated208,479,495·distinct36,202,260·queue0에 도달했다. 원래 완료 기록과 탐색 수가 일치하며, 두 시간 속성의 전체 그래프72,404,520상태 최종 검사가 시작됐다. 09:52:38 KST의 실제 PID/생성/HANDLE과 session38468을 대조해 계속 실행 중임을 확인했다. [원시 로그와 정확한 범위](verification-index-gates-20261118.report.md)를 연결한다.

탐색 완료만으로 모델 PASS나8.3 done을 게시하지 않는다. 같은 실행의 최종 시간 속성 검사·정상 종료·독립 검산, direct5 두 전체 검사, Linux/원래 source/FD gate와 현재 소스/실제 commit 결합이 남는다. 모델·기준·한도는 유지했고 중복 실행하지 않았다. Task26완료/1진행/18대기·U04/8.3 진행·전체 목표active·전체 최소 RAM 미검증을 유지한다.

## PC 전원 종료로 검증 중단·동일 기준의 새 실행 준비 (2026-11-19)

System 로그의09:57:16 전원 끄기 요청·09:57:33 서비스 종료와 다음12:56:49 부팅, 원래 PID/세션 소실을 확인했다. 전체36,202,260개 탐색·queue0과 최종 검사 시작은 보존하지만, 검사 완료/정상 종료 영수증이 없어 전체 통과로 쓰지 않는다. [중단 원문 판독](C:/Users/user/Desktop/SmartFactory/IDXINT_20261119_2a20004f/interruption-readback.json) SHA256은 `438998c646e16d2c1f76db2b04ddd7204737e775a3543356979710d7885575e7`이며 reader exit0·별도 SHA 재확인으로 기록 범위를 확인했다. 실제 종료 코드·최종 OS peak·최소 RAM은 미검증이다.

원래 자료와 checkpoint는 보존하고 최종 검사 연속성을 추정해 재개하지 않는다. 같은 소스의 기존52회귀와 모델/속성/한도를 해시로 연결한 새 계약 `4d9b94203a4607c735b7daa6cc575c6b908efc2484b4bd1050f61adc5b1068df`을 준비했고, 새 lifecycle/fixture 검산 후 전체 검증을 진행한다. [새 실행 경로·실패 보존·후속 adapter 결합](verification-index-gates-20261118.report.md)을 따른다. 개발용 대시보드 서버를 복구했으며 Task26완료/1진행/18대기·U04/8.3 진행·전체 목표active를 유지한다.

## 새 전체 검증 재개·후속 도구66조건 검산 (2026-11-19)

새 계약의 lifecycle5조건/원시22파일과 fixture5,916고유상태·queue0·최종 시간 속성11,832상태를 실제 실행하고 독립 검산했다. 각 actual root/reader는exit0이며, 실행된7소스와 같은 기존52도구 근거는 재사용했다. **13:23:57 KST**에 새 전체 실행 `IDXSHIP_f81253c2285e`를 시작했고 session82296/Java31080·생성을 실제 HANDLE로 대조했다. 앞선 전원 종료 실행은 원문/중단 판정을 유지한다. [실제 준비·재개 명령·근거](C:/Users/user/Desktop/SmartFactory/IDXFULL_9c25a539a77c/restart-readiness.json) SHA256은 `a3cf92e90e42d08b432b95e45eb3e73541354f6dd1b1f37d80dfb22369098fc6`다.

기존 후속 adapter를 보존하고 새 계약/실제 fixture SHA 두 값에 고정한 R2에서 Windows66조건·0fail/error/skip·exit0, Ruff F·준비 CLI exit0을 확인했다. 이전 계약/fixture 혼입 거부2조건을 포함하며 원래 Linux 검사 순서와 예산은 유지한다. [새 도구의 소스·로그·한계](C:/Users/user/Desktop/SmartFactory/POSTREHASH_R2_20261119_a3d528b6/verification.json) SHA256은 `13deb4a88e74e208979f55df47b80f49ad4a167be527badff9a6b133ca9abb5b`다. 실제 큰 모델 완료나 Linux gate 통과는 아니다. 현재 shipped·새 pair 두 의무·Linux66회귀/원래 source·FD gate·현재 소스/실제 commit 결합이 남아 U04/8.3·최소 RAM 미완료, Task26완료/1진행/18대기·전체 목표active를 유지한다.

## PC 전체 RAM 보호선 중단·실패 자료와 후속 관찰 검산 (2026-11-19)

13:23:57 KST에 시작한 `IDXSHIP_f81253c2285e`의 원래 session82296/Java31080 실행이14:38:33 KST에 PC 전체 사용 가능 RAM 2,777,194,496B로3GiB 보호선에 걸려 종료됐다. 실제 Java/controller exit1·소유 잔류0이며 마지막 distinct15,499,522/queue2,013,111이다. 종료된 Java의 HANDLE에서 확인한 최대 실제 RAM은3,741,888,512B, 최대 private commit은4,110,753,792B다. 전체 모델의 완료나 최소 RAM은 아니다.

사용자는 같은 시각 VoiceStudio를 실행해 음성을 생성한 뒤 종료했다고 답했다. 원시 host RAM·system commit의 급변과 시점이 겹치지만, 당시 프로세스별 자료가 없어 원인으로 확정하지 않았다. 새 읽기 전용 도구로8,441자원 표본·8,440memory ledger·선택 근거16,896개와 전후 소스/class·실제 종료를 검산했고 reader exit0·Ruff F exit0을 확인했다. 후속300초/120표본 프로세스 관찰과 독립 reader도exit0이며, 그 기간 사용 가능 RAM 최솟값은18,647,969,792B다. 해당 기간의 자료를14:38의 소급 측정으로 쓰지 않는다.

[실패와 후속 관찰 봉인 기록](C:/Users/user/Desktop/SmartFactory/IDXFLOOR_20261119_36ab3c9e/verification.json) SHA256은 `91b777bdd0b07944270da409c66b7c3965ea38b306df20580f0e7cb89469c61c`이며 [정확한 범위·명령·사용자 보고](C:/Users/user/Desktop/SmartFactory/IDXFLOOR_20261119_36ab3c9e/README.md)를 따른다. 원래 실패·checkpoint·계약·검증기7소스는 보존했다. 프로세스별 관찰을 다음 전체 실행에 연결하는 절차를 준비한 뒤 같은 완료 조건으로 새 경로에서 진행한다. 자동 재시작이나 후속 단계 선행 완료는 하지 않았으며 Task26완료/1진행/18대기·U04/8.3 진행·전체 목표active·최소 RAM 미검증을 유지한다.

## 프로세스별 RAM 관찰 연결·모델 시작 전 준비 조건 거절 (2026-11-19)

읽기 전용 `host-memory-observation`을 준비했다. 첫12시험의 실행기/실제 Python PID 혼동1fail을 보존하고 생성 FILETIME·부모 관계를 구분한 R2에서12시험·0skip·exit0을 확인했다. 실제 Windows PowerShell 원래 명령 exit0/23도 관찰기 exit0과 별도로 보존했다. [관찰기 자격 기록](C:/Users/user/Desktop/SmartFactory/HMONQUAL_20261119_a61d3b40/verification.json) SHA256은 `9aa14a990710a988ee42e02fa1badfb4dfa8e1de1d39af4ac414dfd9791f7a80`다. 이 도구는 이름/PID/생성/메모리만 읽고 원래 모델·보호선·다른 앱 상태를 변경하지 않는다.

새 계약 `IDXFULL_71bfa583a3b6`의 lifecycle5조건/원시22파일과5,916상태 fixture·최종 시간 속성11,832상태를 실제 실행·독립 검산했다. 실제 각root/reader exit0이다. 같은7소스의 기존52회귀는 재사용했다. 후속 검산 R3는 새 계약/fixture의 두 SHA만 바꿨고 Windows66조건·Ruff F·준비 CLI exit0이며 실제 Linux gate는0회다. [후속 도구 봉인](C:/Users/user/Desktop/SmartFactory/POSTREHASH_R3_20261119_8f2475b3/verification.json) SHA256은 `ab9aa54f37e1e173bdaa09d6fd18ef22c567f312753ed94360f10d5c517da8ed`다.

관찰기를 연결한 shipped 시작은90개의 준비 표본이12.5625GiB 기준을 충족하지 못해 Java/원래 제어 프로세스 생성 전에exit1로 끝났다. 관찰기와 실행기는exit0으로 정리됐고17개 표본을 보존했다. [모델 미생성의 독립 판독](C:/Users/user/Desktop/SmartFactory/HMONRUN_20261119_117f348e/startup-readback.json) SHA256은 `2aa346121eb81f82de5736a0e2708a06594985b1cdc5fd277bf7cf6726757f49`다. 원래 실행 폴더나 실패 증거를 비우고 반복하지 않는다.

다음은 전체 모델·16불변식·2시간 속성·공정성·3GiB runtime 보호선을 유지하면서 Java 허용 상한을 더 낮춘 자원 후보를 검토하는 것이다. 모델 범위나 합격 조건을 줄이지 않으며, 후보 상한을 실측 최소 RAM으로 선언하지 않는다. Codex·업무 앱·서버·VM·Git index/commit을 종료·변경하지 않았다. 전체 조건0·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active를 유지한다.


## 5.5GiB 자원 후보 검산·프로세스별 관찰을 연결한 전체 실행 (2026-11-19)

기존8GiB보다 엄격한5.5GiB RSS/private 상한을 별도 R3에서 검산했다. 원래 전체 모델·모든 속성·공정성·JVM/FP/시간 예산과 runtime3GiB 보호선을 유지하고, 같은 준비 여유를 적용한 시작 조건은10.0625GiB다. 원래52+경계8의 실제60회귀·0skip·exit0과 새 lifecycle5조건/작은 모델5,916상태·최종 시간 속성11,832상태의 root/독립 reader exit0을 확인했다. 후속 검산 R4도 새 계약·상한을 연결한69회귀·Ruff F·준비 CLI exit0이며 원래 Linux 검사 순서와 예산은 동일하다. [실제 자격과 변경 범위](verification-index-gates-20261118.report.md)를 따른다.

**16:07:39 KST**에 프로세스별 관찰을 연결한 새 전체 shipped를 시작했다. session9946·Java48020·생성 FILETIME134395456590102258을 실제 HANDLE과 대조했다. 초기16:08:43의 고유 상태403,004/queue139,327은 진행 기록이며 완료가 아니다. [실제 시작과 연결 근거](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/start-readback.json) SHA256은 `44a85d08da5380132d04e4e7363f264f65e9df09c774bbe8532534a6787be939`다. 이전 실패와사용자의VoiceStudio 보고는 보존하며 당시 개별 프로세스 자료가 없어 원인을 확정하지 않는다.

현재 shipped의 최종 시간 속성/정상 종료와 독립 검산, direct5 두 의무의 순차 전체 검사, Java0 뒤 Linux69회귀·원래 source/FD gate, 현재 소스/모델/projection/실제 commit 결합이 남는다. 상한을 낮춘 것만으로 실제 사용량 감소·최소 RAM을 확정하지 않으며 Task26완료/1진행/18대기·U04/8.3 진행·전체 목표active·전체 완료 조건0을 유지한다. 다른 앱·서버·VM·Git index/commit을 변경하지 않았다.


같은 실행을 기다리는 동안 최종 결합에 필요한 입력102개를 읽기 전용으로 대조했다. 현재32소스가 검증 계약과 같고, 사용자 보호4파일은 커밋 후보에서 제외했다. 현재 Git 속성에서8개 파일의 CRLF→LF 바이트 차이를 확인했다. [실제 목록·원본 보존·최종 결합의 남은 조건](verification-index-gates-20261118.report.md)을 따른다. 실행 중인 소스와Git 객체/index/commit은 변경하지 않았다. 이 준비는 전체 모델 또는 최종커밋 통과가 아니다.


최종 커밋 입력의 줄바꿈 문제도 격리 Git fixture에서 실제로 대조했다. 기존98개+Lean6개 입력의 바이트 차이가 index8/추출63개에서, 준비한 경로별 정책4개로 index0/추출0이 됐다. fixture219명령·별도 읽기 검산·Ruff F는exit0이며 실제 프로젝트의 정책/소스/index/commit은 변경하지 않았다. [원본·범위·실제 적용의 남은 조건](verification-index-gates-20261118.report.md)을 따른다. 이는 커밋 준비만의 결과이며8.3·전체 목표 완료가 아니다. 같은 session9946/Java48020의16:45:49 기록은 distinct7,914,573/queue1,490,235로 실행 중이다.


## 첫 기준 모델 전체 탐색 완료·최종 시간 속성 검사 진행 (2026-11-19)

19:25:23 KST에 같은 shipped 실행이 generated208,479,495·distinct36,202,260·queue0에 도달했고, 두 시간 속성 분기의 합72,404,520상태 최종 검사가 시작됐다. session9946/Java48020·생성을 실제 HANDLE과 계속 대조한다. 탐색 완료를 최종 통과·정상 종료로 처리하지 않는다. 최종 검사에서 메모리가 증가했지만 허용 상한5.5GiB와 runtime3GiB 보호선은 유지했다.

짧은 추가 관찰에서 CPU시간·프로세스 I/O 증가를 실제로 확인했다. 고정 컴파일 입력과 같은3소스도 대조해 색인 본문 캐시64MiB/파일 채널8개·record hot 배열의 한도와 page miss/채널 교체 경로를 확인했다. 이는 기여 가능성의 코드 근거이며 지연 원인·실제 캐시 miss율·전체 성능은 미확정이다. [관찰·원시 값·소스 대조·해석 범위](verification-index-gates-20261118.report.md)를 따른다. 실행 중인 모델/소스/조건은 그대로다.

같은 실행의 최종 검사/정상 종료와 독립 검산, direct5 두 의무의 순차 전체 검사, Java0 뒤 Linux69회귀/원래 source·FD gate와 현재 소스/모델/projection/실제 commit 결합이 남는다. Task26완료/1진행/18대기·U04/8.3 진행·전체 목표active·최소 RAM 미검증을 유지한다.


## 6시간 한도 종료·실패 기록 독립 검산 진행 (2026-11-19)

동일한session9946/Java48020이 원래 시간 한도에서실제exit1로 끝났다. BFS36,202,260상태/queue0은 완료됐지만 두 시간 속성 검사는미완료다. 소유 job 정리0·종료 HANDLE peak RSS4,068,507,648B/private5,204,766,720B는 원시 기록이며, 성공 terminal 자원 파일2개는없다. 실패-only reader의 실제session65959가 모든 자원/메모리 ledger·소스/class·정리 기록을 대조 중이다. [원시 근거·범위·남은 순서](verification-index-gates-20261118.report.md)를 따른다. 이후에는 필수 모델·속성·예산을 보존하면서 검사기 비용을 개선한다. 같은 조건의 자동 재실행·checkpoint 재개는 하지 않았다. 전체 모델 완료0·최소 RAM 미검증·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active를 유지한다.


## 시간 한도 중단 검산 완료·검사기 비용 개선 준비 (2026-11-19)

실패-only 독립 검산은실제exit0으로 자원35,962개·ledger35,961개·근거71,938개의 일치, 원래3GiB/5.5GiB 자원 보호선, 시간 예산 종료 및 소유 job 정리0을 확인했다. 이번 중단 실행의 peak RSS3.789GiB/private4.847GiB는 전체 검증의 최소 RAM이 아니다. BFS36,202,260상태 이후 시간 속성 검사는미완료여서 전체 모델 완료0이며, 성공 terminal2파일 누락·성공 coverage미검증·전체 graph inventory미평가를 그대로 남겼다. [원시 검산·정확한 범위·다음 개선](verification-index-gates-20261118.report.md)을 따른다. 다음은 원래 모델·속성·범위·예산·보호선을 유지하는 검사기 비용 개선 후보와 작은 비교 시험이다. 후속 전체 모델/독립 검산·Linux/source/FD·현재 소스/실제commit 결합은여전히필수다. Task26완료/1진행/18대기·U04/8.3 진행·전체 목표active를 유지한다.


## 캐시 네 조합 컴파일·소유 정리 검산 완료, 비용 측정 진행 (2026-11-19)

비교 도구의 13회귀·명시 Ruff F와 다섯 실제 소유 수명 조건/독립 검산을 exit0으로 확인했다. 원래 실행기는 동일 바이트이며, 네 조합의 실제 컴파일·독립 검산과 기준 핵심19class의 기존 바이트 일치도 확인했다. 현재 session21736이64/256MiB×8/32채널 네 조합을 같은 입력으로 순차 측정한다. [범위·원시 결과·자원 경계](verification-index-gates-20261118.report.md)를 따른다. 성능 개선율과 후보 채택은미확정이며 전체 모델 완료0·최소 RAM 미검증·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active를 유지한다. 이전R3실패와 필수 전체 모델/독립 검산·후속Linux/source/FD/실제commit 결합은 보존한다.


## 캐시 비용 비교 검산 완료·후속 자격 검증 후보 선정 (2026-11-19)

네 조합의 실제 실행·독립 검산이 exit0으로 끝났다. 같은314만 key 시험에서64MiB/8채널의132.000초·peak RSS2.164GiB와 비교해256MiB/32채널은13.005초·0.792GiB였다. 페이지 읽기는1,836,270→59,394회였다. 후속 자격 검증의 후보를256MiB/32채널로 선정했으며 아직미채택이다. [수치·원시 근거·한계·다음 검증](verification-index-gates-20261118.report.md)을 따른다. 이 결과를 전체 SCC 개선율·전체 모델 통과·최소 RAM으로 확대하지 않는다. 원래14 native 조건과32채널 eviction 경계·두 음성 회귀 참조·작은 모델/형식 소스 대응·전체 모델·Linux/source/FD/실제commit 결합이 남는다. Task26완료/1진행/18대기·U04/8.3 진행·전체 목표active를 유지한다.

## 선정 캐시의14조건·용량 증명 검산 완료, 작은 모델 비교 진행 (2026-11-19)

새 Q3의 실제 컴파일·원래14 native 조건과 독립 검산이 exit0이다. 실제32768페이지·32채널 경계와48저장소의 동일 페이지 구분/저장·재읽기·정리를 확인했고, 두 음성 회귀는 이전 수정 전class를 그대로 사용했다. 실행기45회귀·PowerShell14보조 조건·엄격한 reader33조건도각exit0이며 합산해 제품 시험 수로세지 않는다. [새 묶음과 근거](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_584a1f1a/README.md)를 따른다.

새 캐시 용량13정리/66선언·의도적 오류6개와 기존 공유 Lean 전체1951선언 검사 및 주담당 원시 검산은exit0이다. 이는 명시된 직렬화·성공한 접수/제거 가정 아래 소유 항목 수의 증명이며 GC/JVM RAM·I/O·전체 모델 정확성 증명이 아니다. 개별 입력 벡터의 직접 Java 호출 비교는실행하지 않았고 native 경계 진단과구분한다. 최초 주담당 reader의 증명 전/후 본문 오비교 exit1과 수정 R2의 근거를 보존했다. 형식 모델이나 속성을 바꾸지 않았다.

현재 `IDXRSMALL_20261119_0efe6e9a`의 새19class로 원래5개 작은 모델 비교를 실행하고 다음56개 원래 양성/변이 조건을 대조한다. 작은 모델 도구28회귀·추가 관찰 모양4검사·명시 Ruff F는exit0이다. 실제 실행과독립 reader를마치기 전 작은 모델 통과로표시하지 않는다. 전체 모델 완료0·최소 RAM 미검증·후보미채택·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active를 유지한다. 원래 전체 모델·후속Linux/source/FD·실제commit 결합이필수이며, 서버·VM·기존 사용자 파일·Git index/commit을변경하지 않았다.

## 작은 모델 검산 완료·개선 검사기로 전체 모델 시작 (2026-11-20)

새19class의 원래5개 작은 모델 비교와56개 양성/도달/오류 변이 실행 및 독립 검산을 exit0으로 마쳤다. 정상 두 사례는 기존 stock과 상태의 전체 내용·중복 횟수가 같았고, 의도한 오류의 종료 코드/원인도 확인했다. [작은 범위 완료 근거](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_0efe6e9a/verification.json) SHA256은 `d16cc504239b999c30c4c587d29f3a112268fecc764bd8ef497d426e271acd60`이다. 원시 상태 자료와 파생 SQLite 두 개도 보존했다. 최초 정리 도우미는 성공한 시험 이름의 failed를 실패로 오인해 exit1이었으며, 실제 footer로 구분한 R2의 회귀2개·검산 exit0을 확인했다. 원래 모델·시험 결과나 실패 기준은 바꾸지 않았다.

선정한 실제 컴파일 소스10개와 NOTICE를 별도 저장소 폴더에 같은 바이트로 보존했다. 기존 검증에 묶인 과거 소스는 수정하지 않았다. 새 전체 실행기62회귀·실제 lifecycle5조건/독립 검산·5916상태 실행과 마지막11832상태 시간 속성/독립 검산은 exit0이다. R5 사후 검산기도 Windows71회귀·Ruff F·준비 CLI exit0이며 실제 Linux 관문은 아직0회다. [자격·원시 기록·예외 보존](C:/Users/user/Desktop/SmartFactory/CACHEFULL_20261120_f563da5a/README.md)을 따른다.

**00:40:22 KST**에 같은 전체 shipped를 새 폴더에서 시작했다. session81230·Java48252·생성 FILETIME134395764219654343과 실제 실행 파일을 OS에서 대조했다. 시작 여유10.0625GiB의 세 연속 표본을 충족했으며, 프로세스 상한5.5GiB·runtime 보호선3GiB와 원래 모델/속성/공정성/예산을 유지한다. 첫 진행 수치는 완료가 아니다. 최종 시간 속성·정상 종료/독립 reader, 원래 direct5 두 조건의 전체 검사/reader, Java0 뒤 Linux71회귀·원래 source/FD 관문, 현재 소스/모델/projection·실제commit 결합이 남는다. 전체 모델 완료0·최소 RAM 미검증·후보미채택·U04/8.3 진행·Task26/1/18·전체 목표active를 유지한다.

## 최종 반영 입력의 누락 대조 보완 (2026-11-20)

추가 증명·검증 도구를 포함한159개 입력의 읽기 전용 목록과 별도 원문/HEAD 검산을 exit0으로 마쳤다. 사용자 보호4파일은 제외하며 공유 Lean96입력은 HEAD 기준67개와 명시적 반영 후보29개로 구분했다. 목록에서 빠져 있던 미커밋 증명5파일도 포함했고, 이를 발견한 R2의 실제 실패 기록을 보존했다. [정확한 목록·근거·남은 바이트 정책 검증](verification-index-gates-20261118.report.md)을 따른다. 현재 속성에서 원시 바이트와 다른14경로는 최종 결합 전에 별도 검증이 필요하다. 실행 중 전체 모델·소스·실제 Git index/HEAD·Task 상태는 변경하지 않았으며 전체 모델 완료0·최소 RAM 미검증·U04/8.3 진행을 유지한다.

새 작업본의 바이트 대조는 반영 후보155개와 공통 증명67개를 합친222개를 대상으로 준비했다. 별도 폴더의 정확한 경로 규칙5개·입력 해시·범위의 독립 판독과 Ruff F는exit0이며 실제 저장소 정책은 변경하지 않았다. 새 Git 저장/추출 시험은NOT_RUN이고, 전체 모델과 Linux 관문 이후 실제 대조가 필요하다. [범위·준비 원문·독립 판독](verification-index-gates-20261118.report.md)을 따른다.

## 전체 모델 진행 중·후속 바이트 대조 실행기·판독기 준비 (2026-11-20)

고정222입력의 사후 Git 시험 실행기를 준비하고14개 제어 검사·Ruff F·CLI help를exit0으로 확인했다. 필수 인수 누락exit2와 실제 작은 모델 근거의 full 대체 거부exit1은의도한 부정 시험이며 fixture를만들지 않았다. [최종 도구·로그·실행 제한](verification-index-gates-20261118.report.md)을 따른다. 실제 full shipped/pair·후속Linux71회귀/source/FD 완료 이후 새 Git 저장/추출과 독립 판독이필요하다. 원래 전체 모델·소스·실제 Git index/commit을변경하지 않았고, 이번 도구 검사를 제품·모델·최소RAM·8.3 완료로세지 않는다. Task26/1/18과전체목표active를유지한다.

현재 속성의14개 바이트 차이는 실제 읽기 전용 Git31명령으로 다시 계산해 모두 정확한 CRLF→LF 변환임을 확인했다. 판독·Ruff F는exit0이며 실제 index/HEAD·보호4파일은 불변이다. [원시 변환 근거·적용 범위](verification-index-gates-20261118.report.md)를 따른다. 이 설명으로 새222입력의 Git 저장/추출이나 최종 커밋 결합을 완료 처리하지 않는다.

독립 판독기의11제어 검사·Ruff F·CLI help는exit0이며, 과거 시험의 실제 Git 객체1개/278218바이트와3개 거부 조건도확인했다. 과거 index/결과는불변이다. [소스·봉인·한계·실제 원시 벡터](verification-index-gates-20261118.report.md)를 따른다. 이는 객체 판독 경로의 자격 확인으로 새222개 Git 시험과 전체 독립 판독은아직NOT_RUN이다. 원래 전체 모델과 후속Linux 관문·실제Git대조/판독·최종source/commit 결합은계속필수이며Task26/1/18과8.3진행을유지한다.

## Java 메모리 상한 중단 검산 완료·확장 구간 진단 (2026-11-20)

같은 R4 shipped가02:07:47.671 KST에 실제Java/controller exit1로종료됐다. private commit5.738GiB가원래5.5GiB 상한을넘어 보호 장치가종료했으며 최대 working set은5.426GiB였다. 두 지표를같은 RAM 사용량으로표현하지 않는다. host 가용 RAM은모든 표본에서9.797GiB 이상이었다. 마지막distinct25,165,692/queue1,838,080으로 BFS/최종 temporal은미완료이며 모델 반례나6시간 한도 종료로분류하지 않는다.

실패-only reader의실제session75377·Ruff F는exit0이다. 자원9831·정상memory9830/실패1·ledger9831·근거19,683파일, 이전flags/sizing·source/class/argv, 종료 HANDLE peak와소유 잔류0을대조했다. [정확한 수치·원시 근거·진단 순서](verification-index-gates-20261118.report.md)를 따른다. 다음은 큰색인 확장 때페이지 교체의 실제할당/GC·heap/OS메모리를분리 측정하는진단이다. 특정함수의원인은미확정이며 상한·모델·속성·시간조건을바꾸거나 같은full을자동반복하지 않았다. 전체모델 완료0·최소RAM미검증·R4후보미채택·8.3진행·Task26/1/18·목표active를유지한다. 후속BYTE222 준비는해당R4범위로보존하며 새후보에는소스/계약 결합을갱신해야 한다.

## 페이지 버퍼 재사용 후보 실측·한정 모델 검산 (2026-11-20)

같은13GiB profile과 원래 보호 상한에서 페이지 교체만 실행한 원판은18/64회 뒤 private 상한으로중단됐고, 분리한 버퍼 재사용 후보는64/64회·native/독립 저장 바이트 판독exit0으로완료했다. 동일18회 구간의 메인 스레드 누적 할당 추정은약98.4% 감소했다. 새 한정 모델7/7조건·10/10도달·12/12변이와 원문 별도 판독도모두exit0이다. [정확한 비교·범위·실패 보존·명령·후속 조건](verification-index-gates-20261118.report.md)에 근거를한 번 정리했다. 이는구성요소 실측과 작은 모델의결과이며 전체모델 최소RAM·이전 full의특정원인·새후보의원래14 native자격이나전체8.3을확정하지 않는다. 다음은새후보의기존회귀/소스대응과새전체계약결합이다. 기존실패·R4 source/class·BYTE222출처와보호4파일/실제Git상태는보존하고 Task26/1/18·8.3진행·목표active를유지한다.

## 버퍼 재사용 R5 전체 상태 탐색 완료·최종 시간 속성 검사 중 (2026-11-20)

원래14 native 조건과 새5모델/기존5stock의 전체 상태 내용·중복 횟수 대조에 이어, 새 후보의56관문 실행과 독립 원문 판독도 실제 exit0으로 완료했다. 버퍼 관련3class 외16개와 보조/baseline은 같고 원판의 바이트와 증명 재사용 범위를 보존했다. 새 R5 전체 계약을 고정해 도구64개·Ruff F·Prepared·5 lifecycle·짧은 fixture의 실제 실행/독립 판독을 모두 exit0으로 확인했다. 현재 `IDXSHIP_1566bfb93831`에서 R5 shipped 전체 실행을 시작했다. [명령·SHA·범위·재사용 조건·전체 실행 상태](verification-index-gates-20261118.report.md)를 따른다. 같은 shipped의 실제 정상 종료/독립 판독과 원래 direct5 두 의무·Linux71/source/FD·최종 source/model/projection/Git 결합이 남는다. 전체 최소 RAM 미검증·8.3 진행·Task26/1/18·목표active를 유지한다. 서버·VM·Codex·업무 앱과 사용자 보호 파일은 조작하지 않았다.

대기 중에는 이전 R4 해시에 고정된 후속 검산기를 현재 R5 근거에 연결하는 별도 R6 소스를 준비했다. 기존20개 함수는 경로 문자열2곳 외 AST가 같고, 원래71개 시험과 이전 R4 자료 거부2개를 유지한다. 명시 Ruff F·구문/출처 대응은 exit0이나73개 회귀와 실제 Linux 검사는 아직 NOT_RUN이다. native 실행과 겹쳐 수행하지 않는다. 후속 Git 바이트 대조에도 새 R5/재사용 Java/버퍼 모델/R6 입력의 보완이 필요하며 기존222개 준비를 새 후보의 완료 근거로 사용하지 않는다. 구체적인 해시와 실행 전제는 위 단일 기록을 따른다.

후속 보존 목록은 새16경로를 추가한238개로 보완했다. 현재 원문과 계약/컴파일/모델/후속 출처의 해시를 대조했고 원본 복사·실제 Git 쓰기는 하지 않았다. 이는 입력 목록 준비이며 새 바이트 정책/checkout 시험·최종 commit 결합은 계속 미완료다.

이238개 범위의 바이트 규칙5개를 별도 묶음에 준비하고, 별도 읽기 명령으로 경로 누락/중복0과 원문 해시를 확인했다. 실제 저장소에는 적용하지 않았고 Git 쓰기도0회다. R5용 실제 Git 실행기/독립 판독기·index/checkout 시험과 최종 commit 결합은 계속 남는다. 정확한 경로·SHA·선행 조건은 위 단일 기록을 따른다.

이후 R5용 실행기·독립 판독기의 연결과29개 메타데이터 검사·명시 Ruff F를 exit0으로 마쳤다. CLI 도움말과 인수 누락/실제 짧은 fixture의 전체 결과 대입 거부도 기대한0/2/1이었다. 읽기 전용 Git 계산에서는 기존14개와 새 실행기1개, 총15개 초기 변환 경로를 확인해 정확한 baseline 조건을 유지했다. 실제 Git fixture/index는 아직 생성하지 않았다. 현재 남은 것은 원래 전체 탐색/판독, R6의73개 회귀/실제 source·FD, 새 Git index/checkout 실행과 독립 판독·최종 commit 결합이다. 새 도구 준비를 전체 통과로 처리하지 않는다.

같은 R5 전체 실행에서 이전 R4의 메모리 상한 중단 규모를 넘긴 중간 관측을 확인했다. 원래 두 계약의 모델/설정·검사 범위·시간/자원 경계를 대조하고 로그 prefix와 OS 관측을 별도로 읽어 확인했다. 수치·SHA·해석 범위는 위 단일 기록을 따른다. 아직 전체 검사나 최소 RAM을 확정한 결과는 아니며 Task26/1/18·U04/8.3 진행을 유지한다.

이후 같은 실행에서 원래 shipped의 전체 고유 상태 탐색·대기0을 확인하고 최종 시간 속성 검사로 넘어갔다. 실제 모델 종료·소유 정리·독립 판독 전이므로 전체 조건 완료는 여전히0이며, 정확한 수치·원시 로그·관측 범위는 위 단일 기록을 따른다. 다음은 같은 실행의 최종 결과 확인이고 direct5 두 의무와 R6·Git 후속 검산도 남는다.

## R5 최종 속성 검사 상한 중단·추가 메모리 원인 분리 (2026-11-20)

같은 R5 shipped는 전체 BFS를 마친 뒤 최종 시간 속성 단계에서 private commit 상한으로 실제 Java/controller exit1·outer FAIL로 끝났다. 실패 전용 독립 판독과 명시 Ruff F는 exit0이며 원래 소유 프로세스의 종료·정리 잔류0을 확인했다. PC 전체 가용 RAM 보호선은 충족했다. [정확한 표본·최대값·원문 SHA·판독 범위·다음 진단](verification-index-gates-20261118.report.md)에 근거를 모았다. 버퍼 재사용의 BFS 중간 효과를 전체 해결로 확대하지 않는다.

최종 검사에서 사용하는 스택의 큰 버퍼 할당 가능성을 실제 JAR 바이트코드에서 확인했다. 실패 당시의 실제 분기/배열 길이까지는 확인하지 못했으므로 제한된 native 할당 진단을 다음으로 진행한다. 같은 full 자동 반복이나 checkpoint 재개는 하지 않는다. 전체 조건 완료0·최소 RAM 미검증·U04/8.3 진행·Task26/1/18·목표active를 유지한다. direct5 두 의무·실제 후속 source/FD·새 Git/commit 결합은 계속 필수이며 기존 R6/BYTE238 준비는 R5 출처로 보존한다.

## 최종 검사 버퍼의 구성요소 실측·미채택 제한 후보 준비 (2026-11-20)

같은 pinned JAR의 스택 생성자를 최대/기본 매개변수로 분리 측정했고 두 조건과 작은 디스크 넘침의3단계 native 실행·독립 판독이 실제exit0이었다. 생성자 인수 변경으로 배열 본문과 관측 RAM이 줄었고, 작은 버퍼의 값 순서·reset·원시 저장 바이트도 대조했다. [정확한 수치·한정 범위·원문·SHA](verification-index-gates-20261118.report.md)에 한 번 정리했다. 이 진단은 실패 당시 실제 factory 분기의 재현이나 full 완료가 아니다.

실제 factory의 자동 버퍼 확대를 제한하는 별도 빌더/설명을 작성하고, 후보 class의 정확한1바이트 차이와 javap1행 차이·거부 제어를 확인했다. 후보 factory native 호출·산술 형식 검증과 기존 전체 자격은 미완료이며 미채택이다. 다음은 이 후보의 실제 경로/산술/내용 보존 확인이고, 원래 전체 모델과 후속 source/FD·Git/commit 결합까지 완료해야 한다. 전체 조건 완료0·최소 RAM 미검증·U04/8.3 진행·Task26/1/18·목표active를 유지한다.


## 실제 factory·산술 검증 완료·20class 작은 모델 자격 진행 (2026-11-20)

실제 private factory 호출과 산술 증명·의도적 오류 탐지·공유 Lean 검사·native 대응 독립 판독을 exit0으로 마쳤다. 입력/동시 checker 수의 전제와 IEEE754·IO·전체 RAM의 제외 범위를 구분했고 초기 실패 raw도 보존했다. [실제 수치·원문·SHA·명령·남은 조건](verification-index-gates-20261118.report.md)에 한 번 기록했다. core19의 native 자격은 같은 바이트 범위로 재사용하고 factory1개를 더한20class 결합을 별도로 검산했다. 원래 작은5모델의 실행·독립 전체 내용/중복 대조는 완료했고, 현재 새20class의 원래56관문을 순차 실행 중이다. 아직56관문의 종료/독립 판독과 전체 실행 자격 결합 전이다. 이전 R5 전체 실패는 보존하고 같은 full을 자동 반복하지 않는다. 전체 조건 완료0·최소 RAM 미검증·U04/8.3 진행·Task26/1/18·목표active를 유지하며, 원래 전체 의무와 후속 source/FD·최종 바이트/Git 결합은 계속 필수다.


## 스택 버퍼 제한 R6 자격 검산 완료·전체 탐색 시작 (2026-11-20)

새20class의 원래56관문·강화 독립 판독·작은 범위 최종 검산을 exit0으로 완료했다. 원래5모델 내용/중복 대조와 정상·도달·의도적 오류 범위를 구분했으며 원시·SQLite 자료를 보존했다. 새 R6의7소스·67개 제어/명시 Ruff F·Prepared·새5 lifecycle·짧은 실제 fixture/독립 판독도 모두 exit0이다. [명령·SHA·코드 차이·수치·한계](verification-index-gates-20261118.report.md)에 한 번 정리했다. 검산된 후보의 원래 shipped 전체 탐색을 새 소유 프로세스로 시작했고, 실제 OS 신원과 첫 진행을 확인했다. 전체 완료나 최소 RAM은 아직 미검증이다. 원래 shipped/direct5 두 의무의 전체 종료·독립 판독, Java0 뒤 새 출처의 실제 후속 source/FD·최종 바이트/Git 결합이 남는다. 기존R5 실패/후속R6·BYTE238 준비 출처와 보호 자료는 보존한다. U04/8.3 진행·Task26/1/18·목표active를 유지한다.


## 사후R7 준비·254개 바이트 계산/도구 제어 검산 완료 (2026-11-20)

실제 R6 전체 탐색을 유지하며 종료 뒤 사용할 사후R7을 새 계약/fixture·20class/core19/factory 근거에 연결했다. 이전73회귀를 보존하고5거부 조건을 더했으며, 소스/AST/명시 Ruff F는exit0이다. 실제78개와Linux source/FD는아직NOT_RUN이다. 새254개 입력의 현재 SHA·역할·공유Lean·보호4파일을 준비 도우미와 별도 PowerShell로 대조했고 정확한5바이트 규칙도 별도 판독exit0이었다. 이후254개 기본 blob의 읽기 전용 계산과 독립 내용/ledger 판독을exit0으로 마쳤다. 기존238개 결과는 같고 새PS wrapper의 CRLF 변환1개를 더한16개 차이를 고정했다. 새R6/사후R7용 Git 실행기·판독기와 제어3파일도 연결해 기존29개 메타데이터 제어·명시 Ruff F가exit0이며, 실제 짧은fixture의 전체 결과 대입 거부를 예상exit1로 확인했다. [원문·SHA·초기 실패 보존·검사 범위·후속 조건](verification-index-gates-20261118.report.md)에 한 번 정리했다. 실제 Git 쓰기·index 생성·사용자 정책 변경은0회이고 격리 저장·추출/실제commit 결합은 여전히 미완료다. 이29개는 사후R7의78개나 전체 모델 검증을 대신하지 않는다. Java의 모델·속성·자원·시간 경계는 바꾸지 않았다. 전체 조건 완료0·최소 RAM 미검증·U04/8.3 진행·Task26/1/18·목표active를 유지한다.

## R6 상태 탐색 완료·최종 시간 속성 검사 진행 (2026-11-20)

같은 실제 SDK18583/Java52020의 원문에서11:40:10 KST에36,202,260개 고유 상태·대기0과 두 시간 속성 분기의72,404,520개 검사 시작을 확인했다. 11:44:51의 실제 OS 조회에서도 같은 생성 시각의 프로세스가 살아 있었다. [원시 로그·시각·현재 메모리 표본·보조 관찰 오류 수정·남은 조건](verification-index-gates-20261118.report.md)에 범위를 구분했다. 상태 탐색 완료는 최종 시간 속성·정상 종료/소유 정리·독립 판독의 통과를 뜻하지 않는다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·전체 목표active를 유지한다. 원래 direct5 두 의무와 사후R7 실제 회귀/source·FD·바이트/Git 결합은 계속 미완료다.

## R6 최종 검사 확보 메모리 상한 중단·실패 자료 검산 완료 (2026-11-20)

같은 R6 실행이11:56:22 KST에 private/peak commit 상한 초과로 Java/controller 실제exit1·outer FAIL로 종료됐다. 전체 상태 탐색은 완료했지만 최종 시간 속성은 미완료다. 종료 HANDLE의 최대 실제 RAM은약3.01GiB, 최대 확보량은약7.94GiB였으며 이는 실패 실행의 관찰값이다. 실패 판독 session31818·exit0/명시 Ruff F exit0에서 자원16,488개·선택 근거32,997파일·전후 소스/class·원래 신원/종료·소유 잔류0을 대조했다. host 가용 RAM은 전 구간 최소약10.72GiB였다. [정확한 바이트·원시 근거·판독 SHA·새 원인 분리 범위](verification-index-gates-20261118.report.md)를 따른다. 원래 실패/계약/checkpoint는 보존하고 자동 반복하지 않는다. 다음은 동일한 최대 heap/실제FP 크기·기존 자원 보호선 아래 짧은 할당·큐/GC 진단이며, 설정이나 구현 채택 전 실측이 필요하다. U04/8.3 진행·Task26/1/18·전체 조건 완료0·최소 RAM NOT_VERIFIED·목표active를 유지한다.

## GC 설정·동일 큐 할당 비교 완료·전체 메모리 문제 미해결 (2026-11-20)

세 가지 GC 설정의 실제 적용값·크기 계산을 비교해 원래 최대 메모리 계산·FP 슬롯 수를 유지하는 조합을 확인했다.
동일한 합성 큐·보유/임시 할당을 두 설정에서 각1회 실측하고 native 실행·독립 판독·GC 원문 대조를exit0으로 완료했다.
실제 RAM 최대값은 거의 같고 확보량 감소도 작았으며 GC 횟수가 늘어 설정은 채택하지 않는다.
정확한 수치·한정 범위·20/22개 제어와 실제 명령·원문/판독 SHA는 [단일 실측 기록](verification-index-gates-20261118.report.md)에 모았다. VoiceStudio 보고는 과거 host 급증의 단서로만 보존하며 현재 검증기 자체 상한 중단과 구분한다. 다음은 더 큰 생존 자료량의 제한 진단이고 기존 상한과 원래 전체 의무는 유지한다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active이며, 서버·VM·다른 앱·사용자 보호 파일은 변경하지 않았다.

## 큰 입력 비교·4GiB heap 후보 설정/할당 실측 완료 (2026-11-20)

더 큰 자료를 유지한 비교에서도 자동 크기 조절 변경만으로 실제 RAM이 줄어들지 않아 해당 설정은 채택하지 않았다. 대신 프로세스 보호선은 유지하고 Java 내부 heap만 제한하는 후보를 별도 준비했다. 실제 flags/sizing에서4GiB heap·보정한 FP 비율로 기존 계산 슬롯 수가 유지됨을 확인했고, 같은 큰 native 할당의 정상 종료·원래 보호선·잔량0·동일 class/입력과 독립 판독까지exit0으로 마쳤다. [수치·세 묶음의 원문/명령·검산 SHA·위험과 다음 조건](verification-index-gates-20261118.report.md)에 한 번 기록했다.

후보는 미채택이며 FP set 실제 생성·기존 native/작은 모델 자격·새 계약의 원래 전체 의무가 남는다. heap 상한을 실제 최소 RAM이나 전체 모델 통과로 바꾸지 않는다. 이후 source/FD·바이트/Git/실제commit 결합도 계속 필수다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active를 유지하며 서버·VM·다른 앱과 사용자 보호 파일은 조작하지 않았다.

## 실제 FP 생성·4GiB 실행기 검산 완료·새 전체 검사 시작 (2026-11-20)

계산에 이어 실제 FP set의 최대 규모와 제한된 키 삽입/중복 조회를 확인했다. 이전 관문은 실제 수행한 원래 조건에서만 재사용하고 새4GiB 설정 근거와 구분해 결합했다. 새 연결부/실행기의 도구 검사와 새 계약의 소유·정리/짧은 모델·독립 판독을exit0으로 완료했다. 11월20일14:03 KST에 새 조건의 원래 전체 검사를 실제 시작했다. [실제 수치·원시 근거·새 source/계약·실행/판독 SHA와 재현 명령](verification-index-gates-20261118.report.md)에 한 번 기록했다.

전체 모델과 실측 최소 RAM은 계속 미완료다. 작은 검사의 통과로 기존 실패를 변경하지 않았으며, 모델/속성·예산·메모리 보호선은 유지한다. 새 전체 결과 이후 source/FD·바이트/Git/실제commit 결합도 남는다. U04/8.3 진행·Task26/1/18·전체 조건 완료0·최소 RAM NOT_VERIFIED·목표active이며, 제품/서버/VM·다른 앱·사용자 보호 파일은 변경하지 않았다.

## 4GiB 전체검사 관찰·후속 R8와 267개 입력 준비 (2026-11-20)

같은 실제 Java가 탐색을 이어가는 것을 확인했다. 병행한 일은 후속 도구/근거 목록의 가벼운 준비와 정적 대조뿐이다. 새4GiB 실행과 이전13GiB 결과가 섞이지 않게 독립 사후R8을 별도로 준비하고, 새 profile/실행기/사후 도구13파일을 더한267개 입력 목록을 재검산했다. 명시 Ruff F·AST/구문·별도 source/목록 판독은exit0이며, 사후86회귀·실제 Linux source/FD는 실행하지 않았다. [단일 기록의 범위·원문/판독 SHA·실행 조건과 남은 검증](verification-index-gates-20261118.report.md)을 따른다.

전체 검사의 실제 terminal과 독립 판독, 이어지는 원래 singleton·실제 후속 검사·바이트/Git/실제commit 결합은 계속 필수다. 이전 도구/실패는 보존하고 작은 준비를 전체PASS로 세지 않는다. U04/8.3 진행·Task26/1/18·전체 조건 완료0·최소 RAM NOT_VERIFIED·목표active를 유지했다. 현재 실행기 source·제품/서버/VM·다른 앱·보호 파일과 실제 index/HEAD는 변경하지 않았다.

## 267개 바이트 보존 준비·읽기 전용 계산·도구 제어 완료 (2026-11-20)

현재267개 입력의 정확한 바이트 보존 규칙을 준비하고 별도 판독했다. 실제 Git 읽기 계산과 별도 내용/ledger 판독에서 이전 입력의 결과를 보존하면서 새 범위를 연결했다. 후속 Git 실행기·독립 reader와 제어 검사도 새 계약/출처에 연결했고, 메타데이터29개·Ruff F·CLI의 예상 거부를 actual exit로 확인했다. [단일 기록의 실제 범위·계산/판독 SHA·재현 명령·남은 검사](verification-index-gates-20261118.report.md)를 따른다.

실제 Git 저장/추출은 아직 실행하지 않았다. 사후R8의 실제86회귀·Linux source/FD와 현재 전체 모델의 최종 시간 속성/정상 종료·독립 판독도 남는다. 같은 native Java가 계속 실행 중이며 제품/서버/VM·다른 앱·진행 중인 checker source·보호 파일과 실제 index/HEAD를 유지했다. U04/8.3 진행·Task26/1/18·전체 조건 완료0·최소 RAM NOT_VERIFIED·목표active다.

## 실제 프로그램별 RAM 보조 관찰 시작 (2026-11-20)

같은 Java의 정확한 생성 시각/읽기 HANDLE에 기존 검증된 읽기 전용 관찰기를 별도로 연결했다. 주 모델은 그대로 실행 중이며 앞으로의 host/앱별 메타데이터를 기록한다. 이전 자격과 source/raw를 재검산하고 실제 관찰기 신원·첫 표본의 별도 판독/Ruff F를exit0으로 확인했다. 원래12/2조건은 재실행한 것이 아니고, 중간 시작의 누락 구간·비원자성·관찰기 자체 비용을 명시했다. [연결 범위·hash·자가 종료/한도·남은 최종 검산](verification-index-gates-20261118.report.md)은 단일 기록을 따른다.

보조 관찰은 모델 PASS나 최소 RAM의 근거를 대체하지 않는다. 주 검사의 terminal과 독립 판독, 이후 원래 singleton·사후R8/Linux·실제 Git/source/commit 결합은 계속 필수다. 다른 앱·제품/서버/VM·267개 입력과 현재 checker source는 변경하지 않았다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active를 유지한다.

## 4GiB R7 전체 탐색 완료·최종 시간 속성 검사 시작 (2026-11-20)

같은 실행에서 전체 탐색과 빈 대기열을 확인하고 최종 시간 속성 검사에 진입했다. [단일 기록의 원시 로그·정확한 프로세스 신원·관찰 범위와 남은 검산](verification-index-gates-20261118.report.md)을 따른다. 현재는 실제 실행 중이며 최종 시간 속성 완료·정상 종료·독립 판독을 기다린다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active를 유지한다.

## 4GiB R7 시간 예산 종료 검산·12시간 후속 실행 준비 (2026-11-20)

같은 실행의 실제 시간 예산 종료와 소유 정리를 실패 전용 판독으로 확인했다. 원시 자원·메모리·소스/클래스·보조 관찰 전체를 대조했으며 실제 판독과 정적 검사는exit0이다. [단일 기록의 원인·최대 메모리·판독 SHA·남은 검증·후속 실행 조건](verification-index-gates-20261118.report.md)을 따른다. 모델 통과와 최소 RAM은 미검증이며, 같은 모델과 메모리 한도에서12시간 계산 예산을 사용할 새 실행기를 준비한다. 아직 새 전체 실행은 시작하지 않았다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active를 유지한다.

## 12시간 실행기 예산 불일치 수정·R9 전체 검증 시작 (2026-11-20)

R8은 실제 전체 시작에서 PowerShell 예산 확인값의 누락 때문에 Java 생성 전에 거부됐다. 기록과 소스를 보존하고 새 R9에서 실제 분기 대조로 실패를 재현한 뒤 수정했다. 기존 검사를 유지한81개·실패/오류/skip0·actual exit0과 새 계약의 소유 종료·짧은 모델·독립 판독을 확인했으며, 20:52 KST에 새 전체 Java가 실제 시작됐다. [단일 기록의 원인·RED/GREEN·원시/판독 SHA·실행 신원·남은 순서](verification-index-gates-20261118.report.md)를 따른다.

시간 허용량만 늘렸고 모델·속성과 메모리 보호선은 유지한다. 최종 시간 속성·정상 종료와 독립 판독, 원래 두 singleton 전체 검사, 새 후속90회귀/실제 Linux source·FD 및 현재 바이트/Git/source/model/실제commit 결합은 계속 남는다. 다른 앱과 제품/서버/VM·보호 파일·실제 index/HEAD는 변경하지 않았다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active다.

전체 검증이 실행되는 동안 추가 실행기·후속 도구까지 포함한 새 소스 목록을 준비하고 별도 판독했다. 실제 Git 쓰기는 없으며 최종 소스/커밋 검증의 준비 자료로만 사용한다. [단일 기록의 새285개 범위·실제 판독·남은 바이트/Git 조건](verification-index-gates-20261118.report.md)을 따른다. 현재 전체 검사와 종속 회귀/Linux는 겹쳐 실행하지 않았다.

새 범위의 바이트 보존 규칙을 준비·별도 판독하고 실제 Git 읽기 계산 및 내용/명령 기록의 독립 재계산을exit0으로 확인했다. 새 속성 파일로 인한 첫 참조 수 거부는 보존했으며 실제 범위에 맞춘 새 출력에서 계산을 마쳤다. [단일 기록의 원시/판독 SHA·대상 범위·실제 비쓰기 조건](verification-index-gates-20261118.report.md)을 따른다. 실제 정책 적용·Git 객체/checkout·최종 commit 결합은 아직 수행하지 않았고 전체 native 검증은 같은 실행을 계속한다. U04/8.3 진행·전체 조건 완료0·최소 RAM NOT_VERIFIED·목표active를 유지한다.

이후 새 범위의 Git 실행기·독립 판독기 소스를 준비하고 기존 메타데이터29개·Ruff F·CLI의 예상 거부를 actual exit로 확인했다. [단일 기록의 소스 결합·실제 검사·남은 조건](verification-index-gates-20261118.report.md)을 따른다. Git 객체 reader/parser·예산과 전체 native/Linux 수용 조건은 유지했으며 실제 Git fixture는 실행하지 않았다. 현재 전체 모델은 계속 실행 중이고, 후속90회귀/Linux·실제 Git/source/commit 결합은 미완료다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active를 유지한다.

## R9 전체 탐색 완료·최종 시간 속성 검사 시작 (2026-11-20)

같은 R9 실행에서 전체 탐색과 빈 대기열을 확인하고 두 시간 속성의 최종 검사에 진입했다. [단일 기록의 원시 로그·정확한 실행 신원·관찰 범위와 남은 검산](verification-index-gates-20261118.report.md)을 따른다. 실제 프로세스는 계속 실행 중이며 최종 검사 완료·정상 종료·독립 판독은 아직 미완료다. 현재 결과 이후 원래 두 singleton, 새 후속R9 회귀/Linux와285개 Git/source/실제commit 결합도 계속 필요하다. 코드·모델·설정과 검증 범위는 유지했고 새 검사를 시작하지 않았다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active를 유지한다.

## R9 Java 힙 부족 종료·원인 제한 진단으로 전환 (2026-11-20)

R9의 마지막 시간 속성 검사는 Java 내부 heap 부족으로 종료됐다. 실패 전용 독립 판독과 소유 정리 검산은actual exit0으로 완료했으며 모델 통과는 아니다. [단일 기록의 실제 종료·RAM 범위·reader 수정/검산 SHA·VoiceStudio 보고 구분·다음 제한 진단](verification-index-gates-20261118.report.md)을 따른다. PC 전체 여유 RAM과 내부 heap 오류를 구분하고 다른 앱 종료를 요청하지 않는다. 실패를 보존한 채 실제 할당 원인을 좁히며, 전체 검사를 자동 재시작하지 않았다. 현재 제품·서버·VM과 기존 모델/클래스는 변경하지 않았다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active다.

## 마지막 단계 진단의 작은 그래프 재사용 경로 확인 (2026-11-20)

작은 저장 그래프만 새 폴더에서 재사용하는 진단 경로를 확인했다. 원래 JAR와 선택 overlay의 같은 시간 속성 결과, 잘못된 개수/누락 파일 거부, 독립 포인터 계산·원본 SHA·실제 로그/exit·클래스 출처의 별도 판독을exit0으로 마쳤다. 초기 준비의 두 실패도 보존했다. [단일 기록의 실제 범위·원문/판독 SHA·큰 진단의 선행 조건과 한계](verification-index-gates-20261118.report.md)를 따른다. 원래 전체 검증이나 메모리 개선 완료가 아니며 큰 실패 그래프의 진단과 실제 OOM 할당 위치 확인은 남는다. 제품·서버·VM·기존 checker/model과 보호 파일은 변경하지 않았다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active를 유지한다.

## 큰 그래프의 제한 메모리 계산·할당 stack 준비 확인 (2026-11-21)

큰 원본 포인터의 실제 고유값을 메모리 전체 적재 없이 계산하고, 별도 parser/조각별 내용·개수·소유 자원/정리의 독립 판독을actual exit0으로 마쳤다. 작은 의도적 메모리 오류에서는 호출 stack 수집을 확인했고 잘못된 입력/상한 거부도 검산했다. [단일 기록의 정확한 수치·명령/원시/판독 SHA·범위·다음 실행 조건](verification-index-gates-20261118.report.md)을 따른다. 이번은 진단 선행 조건의 완료이며 원래 전체 모델·최소 RAM·메모리 개선 완료는 아니다. 큰 그래프의 마지막 단계 재현과 실제 R9 오류 위치 확인을 이어간다. 제품·서버·VM·기존 checker/model/원본 자료와 보호 파일은 유지했다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active다.

## 사본에서 마지막 단계 메모리 오류 진단 실제 실행 중 (2026-11-21)

원본을 보호하는 최소4파일 사본과 독립 해시 판독, Windows 파일 열기 제한, 작은 stack/덤프 시험·새 소유 실행기5조건 및 CLI 거부를 확인했다. 같은 모델/선택 클래스의 마지막 단계 진단 Java가 실제로 시작됐고, 정확한 PID/생성 시각의 미종료를 OS 핸들로 재확인했다. [단일 기록의 실제 경로·시작 신원·고정 예산/보호선·준비/원시 SHA·독립 terminal 판독 조건과 해석 한계](verification-index-gates-20261118.report.md)를 따른다. 아직 최종 결과나 원래 R9 할당 위치는 확인되지 않았다. 원래 전체 검증을 통과 처리하거나 자동 재시작하지 않으며 U04/8.3 진행·전체 조건 완료0·최소 RAM NOT_VERIFIED·Task26/1/18·목표active를 유지한다.

## 사본의 포인터 대조 완료·마지막 worker 단계 진행 (2026-11-21)

같은 진단에서 두 포인터 테이블 재구성값이 독립 계산값과 일치하는 출력과 원래 worker의 실제 클래스 출처를 확인했다. 정확한 소유 Java는 계속 실행 중이다. [단일 기록의 실제 단계 전환·관찰 신원/범위·남은 terminal 판독](verification-index-gates-20261118.report.md)을 따른다. 이는 최종 시간 속성 완료나 메모리 개선 완료가 아니며 U04/8.3 진행·전체 조건 완료0·최소 RAM NOT_VERIFIED·Task26/1/18·목표active를 유지한다.

## 사본 진단의 메모리 오류 위치·독립 종료 판독 확인 (2026-11-21)

사본의 마지막 단계 진단은 `BitVector.read`의 메모리 오류로 종료됐으며, 실제 Java exit31·wrapper exit0의 서로 다른 의미와 원시 stack/덤프·소유 정리·원본 불변을 독립 reader actual exit0으로 확인했다. [단일 기록의 정확한 신원·수치·전체 해시·해석 한계와 다음 분석](verification-index-gates-20261118.report.md)을 따른다. PC RAM 부족이나 큐 성장으로 단정하지 않고 덤프의 파일 위치/요청 길이를 대조한다. VoiceStudio 이력은 이전 host 급증의 미확정 단서로 분리했다. 전체 모델 통과·최소 RAM 확정·검증기 개선 완료가 아니며 U04/8.3 진행·전체 조건 완료0·최소 RAM NOT_VERIFIED·Task26/1/18·목표active다.

## 검증용 중간 그래프의 구조 불일치·raw 판독 확인 (2026-11-21)

덤프의 실패 길이가 약4.14GB 단일 배열 요청으로 이어지고 해당 위치가 원래 포인터 기록과 같음을 실제 raw 대조로 확인했다. 두 저장 그래프에서 처음 구조가 어긋나는 위치도 좁혔다. 진단 도구18시험과 최종 source/실제 입력·실패 witness의 별도 판독은exit0이며 서버 운영 자료의 손상 판정이 아니다. [단일 기록의 정확한 위치·수치·원문/SHA·독립 판독 한계와 다음 생성/쓰기 재현](verification-index-gates-20261118.report.md)을 따른다. 생성 원인 수정·원래 전체 모델과 최소 RAM 확정은 아직 남아 있다. VoiceStudio는11월19일 host 급증의 미확정 단서로 분리한다. U04/8.3 진행·전체 조건 완료0·최소 RAM NOT_VERIFIED·Task26/1/18·목표active를 유지한다.


## checkpoint 순서 결함 재현·수정 후보의 실제 작은 엔진 검산 (2026-11-21)

원래 고정 TLC는 worker 재개 뒤 liveness checkpoint 위치를 저장해, 포인터가 노드보다 앞서는 불일치를 만들 수 있었다. 실제 메서드의 결정적 반례와 원래 작은 모델의 실제 반복 checkpoint에서도 이를 재현했다. 원본/기존20은 Java가0으로 끝났어도 저장된 checkpoint 두 분기 모두 불일치였고, 별도 수정+기존20 조합은30회 checkpoint 완료·마지막 비어 있지 않은 두 prefix/최종 graph 모두 정상 경계였다. 같은 작은 모델의BFS5,916/queue0·두 temporal11,832·actual exit0이며 원래 큰 조건 통과는 아니다.

빌더7개, 실제 branch/StackMap 음성, TLA8정상/11도달/10변이·Lean32선언/12변이/공유전체2,093선언과 class25,412바이트 독립 대조를 마쳤다. 실제 원문 판독·해시/소유/자원·초기 실패와 가정은 [단일 검증 기록](verification-index-gates-20261118.report.md)에 보존했다. [기본 qualification](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/qualification-readback-r1.json) SHA256 `3dec5aacc07769c3dc710c3980f0ea3c8007aec572c1bb3573eaf7a3d1b8e75c`, [실제 엔진 독립 판독](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/periodic-readback-r3.json) SHA256 `860e7a91da12c49b23709f1566b5cf24cc8cee359684c31085db44755d1edc6f`다. 둘 다actual exit0이다.

다음은 원래20클래스 불변과 새1클래스를 별도21계약/회귀·소유 실행 자격에 연결하는 것이다. 원래R9 최종 graph 손상의 동일 원인 확정은NOT_VERIFIED이며 큰 실행/두singleton·Linux/source/model/실제commit 결합도 남는다. 기존 검증/실패·JAR/20클래스/제품·서버·VM·HEAD/index/Task Master는 유지했다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3진행·26완료/1진행/18대기·목표active**다.


추가로 실제 명령 전체와 필수 tableau/LiveWorker 출처까지 대조한 [강화 R4](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/periodic-readback-r4.json) 및 새21/이전20 불변·기존61조건의 조건부 재사용을 확인한 [조합 독립 결합](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/composition-independent-r1.json)을 마쳤다. 각각actual exit0이며 정확한 SHA·범위·재현은 위 단일 검증 기록에 있다. 전체 계약/큰 모델 완료를 대신하지 않으며 Task Master 수와8.3 상태는 유지한다.


## 새21 전용 전체 실행기 자격 완료·원래 shipped 실제 시작 (2026-11-21)

새7소스 실행기는 기존20 자격과 새 MC 하나/엄격한 실제checkpoint 근거를 별도로 요구한다. 원래 모델/속성/시간·RAM 보호와 controller/독립reader/memory collector 바이트를 유지했다. 최종98회귀·0skip/실패·Ruff F·PS5.1 parse, 새 계약에 결합한 소유 수명5조건·정리0, 실제flags/sizing/원래작은BFS5,916·두temporal11,832/독립215raw 판독은actual exit0이다. [고정 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/contract.json) SHA256 `a49c816059457d5193a66bc56c74a08e5841db75a9b5364215ee2063eddf5f4f`, [native 자격](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/fixture-readback.json) SHA256 `12ec7abcf6f51f4e4d076f3677e54b0a5ee07d4850cd08da1815136d87671b83`다.

03:11:50 KST에원래 shipped가 SDK79257/Java43848/생성FILETIME134396719100967174로 실제 시작됐다. [실제OS 핸들 관찰 R2](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r2.json)에서같은신원/미종료·03:19:54 distinct4,291,074/queue981,629와중간저장완료를확인했다. 이부분탐색/단일메모리표본을전체완료/최소RAM으로올리지않는다. 같은핸들을관찰하며재시작하지않는다.

새21 후속postcheck는소스/AST준비만했으며회귀/실제Linux gate는NOT_RUN이다. 원래 두singleton·원시종료판독·Linux/source/FD·현재source/model/실제commit결합도남는다. [단일상세기록·실제명령/소스/원시hash·변경범위](verification-index-gates-20261118.report.md)를따른다. **전체0·minimum_ram NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active**다.


## 같은 전체 실행 유지·현재306소스 결합 범위 준비 (2026-11-21)

같은 SDK79257/Java43848/생성FILETIME134396719100967174의 미종료를 OS핸들로 확인했다.03:48:57 distinct13,429,866/queue1,941,257·checkpoint완료는부분진행이며최종시간속성/종료/최소RAM은미완료다. [실제관찰R11](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r11.json)을보존하고재시작하지않았다.

기존285소스불변과추가21개를대조해현재306개결합준비목록·준비폴더의정확한바이트보존규칙을갱신했다. 별도PS읽기검산과정책문구/경로집합판독은exit0이다. [범위·SHA·실제명령/제약](verification-index-gates-20261118.report.md)과 [준비묶음](C:/Users/user/Desktop/SmartFactory/BINDCP_c41026e98e91/README.md)에있다. 이는소스/정책준비이며새postcheck회귀·Linux·실제Git/커밋결합은NOT_RUN이다. 원래native후선행순서·보호index/root속성/문서와전체0·minimum_ram NOT_VERIFIED·8.3진행·목표active를유지한다.


## 306소스 전용 바이트 도구 준비·읽기 전용 변환 대조 (2026-11-21)

기존 285개와 추가 21개를 새 계약에 연결한 306개용 runner/reader·원래 29개 검사 소스를 별도로 준비했다. 실제 읽기 전용 Git307명령과 별도 내용/OID 판독·전체 AST/현재 소스/보호 index/HEAD 판독은 exit0이다. 원래 정책에서 줄바꿈이 바뀔 수 있는 대상은 기존19개+새wrapper1개=20개이며 실제 정책/index에는 적용하지 않았다. [단일근거·정확한SHA/명령/제약](verification-index-gates-20261118.report.md)과 [준비묶음](C:/Users/user/Desktop/SmartFactory/BYTE306_20261121_2766b7f9/README.md)을따른다.

같은 실행 Java43848의 04:28:00 distinct23,294,693/queue1,967,156·checkpoint 완료는 진행 기록이다. **새 29회귀·실제 Git fixture/객체/checkout·새 후속/Linux·실제 commit 결합은 NOT_RUN/미완료**이며 원래 선행 순서와 전체0·minimum_ram NOT_VERIFIED·8.3 진행·Task26/1/18·목표active를 유지한다. 서버·VM·다른 앱·실행 중 모델/고정 소스·보호 파일은 변경하지 않았다.


현재 후속 판독기의 참조28개를 새 계약·실제 파일 SHA와 정적으로 대조했고exit0이었다. 이전 계약 경로는 과거20클래스 자격 대조용 한 곳뿐이며 현재306소스는 그대로다. [범위·원시 판독 SHA](verification-index-gates-20261118.report.md)를 따르고 새 회귀/Linux 통과로 세지 않는다. 같은 Java43848의04:36:01 distinct25,107,712/queue1,843,952·checkpoint완료를 OS핸들에서 확인했다. 전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active를 유지한다.


## 원래 전체 검사 계속 진행 (2026-11-21)

같은 SDK79257/Java43848을 OS핸들·같은SDK에서30회 연속 실제로 확인했다.05:07:03 distinct32,311,375/queue997,511·checkpoint완료이며 전체BFS와최종시간속성은미완료다. [실제관찰·부분메모리범위·두판독SHA](verification-index-gates-20261118.report.md)를 보존했다. 원래실행/속성/보호를유지하며재시작이나추가native/회귀는없다. **전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active**이고 후속단계의선행순서를유지한다.

## 전송 오류 뒤 중단 확인·실행 수명 분리 준비 (2026-11-21)

원래 Java는08:13:58에actual exit1로 종료됐다. BFS36,202,260개는 완료했지만 최종 시간 속성·종료/정리 증거가 없어 전체 조건은 미완료다. 사용자의 transport 오류 보고는 원인 대조의 단서이며 직접 종료 트리거로 확정하지 않았다. 중단 원문·OS 신원·부분 메모리 자료의 별도 판독은exit0이다. 후속 판독기의 실제 fixture 분기 오류와 검사 기대를 고쳐100회귀·0fail/error/skip·Ruff F exit0을 확인했다. 실제Linux 검증은 남는다.

대화 클라이언트와 독립된 기존 Explorer 진입은 준비/거부13조건만 확인했다. 작은 소유권 모델과 실제 caller-loss·owned cleanup을 먼저 검증하고 새 계약·작업 폴더를 준비한다. 현재 수정된 소스에는 옛306개 바이트 준비를 그대로 사용하지 않는다. [단일 사실 기록·해시·남은 순서](verification-index-gates-20261118.report.md)를 따른다. **전체 조건0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다.

## 독립 실행 자격 확인·새 전체 검사 시작 (2026-11-21)

Lifecycle 작업 폴더와 원래 계약의 equality guard를 보완했다. 새14조건·작은 소유권 모델8구성/9reach·의도적 오류15개 탐지·실제 caller-job 종료 뒤 독립owner/child 생존·원래5종료/정리 조건을 각각 exit0으로 확인하고 root가 원시 결과를 대조했다. 그 근거로 새 계약과 새 작업 폴더를 준비해 작은 native fixture5,916상태/두temporal11,832 및 독립 판독을 exit0으로 마쳤다.

10:04:37 새 shipped Java37912가 독립guard53368 아래 시작됐다. launcher가exit0으로 끝난 뒤에도 실제OS 핸들에서 같은Java·생성FILETIME134396966765926715의live를 확인했다. 이는 전체 검사의 시작/진행이며 통과가 아니다. [단일 사실·실제실행/판독SHA·가정/제약·실패보존](verification-index-gates-20261118.report.md)을 따른다. **전체 조건0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다. 같은 원래 실행을 관찰하고 후속 원래singleton·새계약용postcheck/Linux·현재바이트/Git/commit 결합을 이어간다. 서버·VM·Codex·업무 앱과 실제Git index/commit은 변경하지 않았다.

## 같은 전체 검사·현재311소스와 후속 결합안 준비 (2026-11-21)

같은Java37912를 관찰5–8의 실제OS에서 live로 확인했다.10:19:42 distinct6,770,389/queue1,343,673·checkpoint완료이며 최종 전체 통과가 아니다. 원래 실행·보호를 유지하고 다른Java/WSL은 시작하지 않았다.

현재311소스 목록/정책 준비와 nativePS5.1·별도literal/prefix 판독을 exit0으로 확인했다. 이전306 중304개불변·판독기/검사2개변경·새진입/모델5개이며 보호4파일·실제index/HEAD를 유지했다. 새 계약용postcheck patch는 해시2곳·시험경로12곳만 바꾸는 미적용 제안으로 준비했고 별도 AST판독exit0이다. 새회귀/Linux/실제Git객체·checkout·commit통과가 아니며 원래native완료 후 적용/검사와목록재갱신이 필요하다. [정확한 근거·해시·제약](verification-index-gates-20261118.report.md)을 따른다. **전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active**다.

## 같은 native의 검증된 대기 (2026-11-21)

관찰10–50의 실제OS HANDLE에서 같은Java37912·생성FILETIME134396966765926715·Wait258/미종료를 확인했다.11:07:47 distinct19,200,628/queue2,078,882·checkpoint완료이며 원래 BFS36,202,260과 최종 시간 속성 완료는 아직 남는다. C: 실제 가용 공간도 원래50GiB floor를 충족했다. 과거 cold state의 직속파일 크기만 읽었고, 미래 조건의 새 최소 공간으로 만들거나 원본을 이동/삭제하지 않았다. [실제 관찰SHA·범위·디스크 표본·제약](verification-index-gates-20261118.report.md)을 따른다. **전체0·minimum_ram NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active**를 유지하며 같은 native 종료를 기다린다.

관찰51–110의 실제OS/동일신원·계약·CPU시간과60원문SHA를별도로대조해exit0을확인했다.12:01:53 distinct30,161,416/queue1,340,035·checkpoint완료이며BFS36,202,260과최종시간속성은미완료다. 부분RAM표본을최종피크나최소요구량으로확대하지않는다. [원문·별도판독SHA·표본범위](verification-index-gates-20261118.report.md)를따르며원래실행/한도를유지하고재시작이나새런타임은없다. **전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active**다.

## 같은 실행 대기와 후속 요청 준비 (2026-11-21)

같은 Java37912의 실제 OS 관찰130은 exit0·Wait258/미종료이며12:24:55 distinct34,649,127/queue492,507이다. Task Master에서도8.3진행·8.4대기를 확인했다. 원래 두 singleton을 순서대로 실행할 pair 요청을 새 manifest로 준비했고 nativePS Prepared·별도 Python 필드/해시/미사용 폴더 판독은 각각 exit0이었다. 현재 shipped의 실제 종료·독립 판독·원래 자원 확인 전에는 dispatch하지 않는다. 요청만 준비했으며 두 번째 Java·8.4 구현·Git/서버/VM 변경은 없다. [정확한 경로·SHA·한도와 선행 조건](verification-index-gates-20261118.report.md)을 따른다. **전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active**다.

## 기본 탐색 완료·최종 시간 속성 검사 중 (2026-11-21)

12:32:04 같은 Java37912의 원래 BFS36,202,260개·queue0을 확인했고 두 시간 속성의 최종 그래프72,404,520 검사로 진입했다. 실제 OS 관찰138은 exit0·같은 생성FILETIME·Wait258/미종료다. 이는 기본 탐색 완료이며 최종 시간 속성·실제 종료/정리·독립 판독 완료가 아니다. 요청만 준비한 원래 pair와 후속 postcheck/Linux·현재 source/byte/Git/commit 결합은 계속 남는다. [원시 로그·관찰SHA·범위](verification-index-gates-20261118.report.md)를 따른다. **전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active**를 유지한다.

최종 검사 중14:33–14:35의 같은 OS 신원을 유지한 읽기 전용 I/O 표본2개와 별도 원문/증분 판독을 actual exit0으로 확인했다.114.530초에 프로세스 읽기 작업8,591,030회·쓰기19,645회가 증가했다. 물리 디스크 처리량·모델 상태 진행률·완료 시간은 이 카운터로 판단하지 않는다. [실제 원문·소스SHA·명령·제약](verification-index-gates-20261118.report.md)을 보존했으며 원래 실행/모델/한도는 유지한다. 최종 종료·정리·독립 판독과 후속 원래 순서는 계속 남는다.

## 관측 시간 초과 종료·측정 경로 수정 중 (2026-11-21)

14:45:23 Java37912와 원래 controller는 actual exit1·owned active0으로 종료됐다. 직접 사유는 cap/신원 검사를 통과한27924번째 원시 표본의 분류 뒤 clock94ms가 원래50ms를 넘은 것이다. 마지막 호스트 여유는11,748,196,352B다. BFS 완료는 보존하지만 최종 시간 속성은 NOT_VERIFIED다. 전체 ledger27,924행·원문/종료/정리·원래 snapshot의 실패 전용 판독은 exit0이며, source/input closure 형식에 대한 첫 reader의 exit1도 함께 기록했다. [직접 사유·판독SHA·범위·원인 미확정과 수정 목표](verification-index-gates-20261118.report.md)를 따른다.

## 측정 경로 수정 검증·새 전체 실행 중 (2026-11-21)

관측 caller를 정밀 clock과 취득 창 안의 자동 GC 억제/기록 전 원상 복구로 최소 수정했다. 원래50ms·3read·4KiB·5ms와 모델/CFG/21class/전체 예산·cap은 유지한다. 회귀108개·Ruff F actual exit0, 작은 모델9구성/17도달성/12결함 탐지, 짧은 실제 Windows 조회2,048개와 실제60.581ms 지연 거부를 독립 판독exit0으로 확인했다. 실제94ms 내부 원인은 여전히 미확정이며 짧은 검사는 장시간 성능 보장이 아니다. 새 계약 `326192e8…88fcc9`의 lifecycle5조건·native 작은 fixture·독립 audit도exit0이다. 15:43:06KST 새 Java57928의 원래 shipped 전체 검증이 시작됐고 OS HANDLE로 동일 실행을 확인했다. pair 미시작·원래 전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active를 유지한다. [최종 source/판독SHA·새 계약/작업 경로·실행 신원·남은 관문](verification-index-gates-20261118.report.md)에 모아 기록했다. 이전 중단과 C53 요청은 보존하고 재실행하지 않는다.

## 동일 전체 검증의 기본 탐색 진행 중 (2026-11-21)

같은 Java57928을 재시작 없이 추적했고, 17:19:23KST 로그에서 기본 탐색26,574,944개 고유 상태·남은 queue1,721,785를 확인했다. 후속 관찰82개의 별도 판독 두 건은 actual exit0이다. 7개 native source와 real index도 불변이며 결과/최종 종료 기록은 아직 없다. 이 중간 관찰은 전체 실행 완료나 최소 RAM 확정이 아니다. 원래 전체0·U04/8.3진행·Task26/1/18·목표active를 유지하고 현재 실행의 종료/최종 temporal 검사 뒤 독립 audit와 원래 후속 관문을 이어간다. [관찰/판독SHA·범위·중간 자원과 남은 순서](verification-index-gates-20261118.report.md)를 따른다.

## 기본 탐색 완료·최종 시간 속성 검사 중 (2026-11-21)

18:02:13KST 같은 Java57928의 기본 탐색36,202,260개 고유 상태·queue0과 두 temporal branch의72,404,520상태 최종 검사 진입을 확인했다. 고정된 live log prefix/OS 관찰/신원·계약/source/input 핀의 독립 판독R2는 actual exit0이며 CRLF 처리의 첫 reader exit1도 보존했다. 최종 시간 속성 완료/모델 완료와 실제 종료는 아직 확인되지 않았다. 기본 탐색 완료는 전체 통과가 아니며 원래 전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active를 유지한다. 같은 실행의 마지막 검사·종료/정리·독립 audit를 확인한 뒤 원래 후속 관문을 이어간다. [정확한 수치·판독SHA·실패 보존과 남은 범위](verification-index-gates-20261118.report.md)를 따른다.

추가42회 OS 관찰에서도 같은 실행의 생존과 CPU 누적 증가를 확인했고 중간 판독R6는 exit0이다. 최종 검사 구간의 로그 길이는 그대로이며 완료/종료 결과는 아직 없다. source7/index 불변·pair 미시작도 재확인했다. 이 구간은 검증된 실행 대기이며 별도 blocker나 전체 통과로 처리하지 않는다. [R6 근거·범위·남은 관문](verification-index-gates-20261118.report.md)을 따르며 Task 상태와 완료 수는 변경하지 않았다.

후속62개 관찰의 판독R7도 exit0이다. 같은 프로세스의 실제 I/O를 두 차례 읽고 source/관측 해시·OS 신원·시각 창·counter 증가를 별도 판독exit0으로 대조했다. 약93초 관측 사이 읽기7,809,601회 증가로 논리적 I/O 활동을 확인했으며 모델 진척률·남은 시간·물리 disk 속도로 해석하지 않는다. 최종 검사/종료는 계속 미완료이고 원래 전체0·최소RAM NOT_VERIFIED·Task26/1/18·8.3진행을 유지한다. [새 관찰/판독SHA·정확한 범위](verification-index-gates-20261118.report.md)에 기록했으며 실행과 원래 조건은 변경하지 않았다.

검증기 메모리 ledger의 완료29,222행을 bounded prefix로 두 번 읽어 신원/순서/원시 classifier·cap과 SELECTED를 검산했고 exit0이다. 현재 실행의27,924번째도 SELECTED여서 과거 중단 순번을 지났음을 확인했다. 다른 실행/OS 조건의 관측이며 과거94ms 원인 규명·전체 통과로 확대하지 않는다. 후속41개 OS 관찰R8도 exit0이고 최종 시간 속성 검사/종료는 계속 미완료다. [prefix/판독SHA·정확한 한도와 제외 범위](verification-index-gates-20261118.report.md)를 따르며 원래 전체0·최소RAM NOT_VERIFIED·8.3진행·Task26/1/18을 유지한다.

caller의 clock/GC 복구 경로 수정과 관련 회귀·작은 모델·native 실행 자격 확인은 마쳤다. 현재 계약 C43의 기본 탐색은 완료됐고 같은 Java57928의 최종 시간 속성 검사가 진행 중이다. 후속28개 OS 관찰의 독립 판독R9도 actual exit0이며, 이는 전체 검사 완료가 아니다. 기존 C53 pair 요청/postcheck patch는 보존하고 재사용하지 않는다. 현재 실행의 종료·정리·독립 full audit, 새 pair와 현재 source/byte·postcheck/Linux/Git/실제commit 결합은 남는다. **전체0·최소RAM NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active**다.

## 첫 전체 조건 검산 완료·종료 속성 두 조건 실행 (2026-11-21)

원래 shipped action의 전체 탐색·두 시간 속성·자원/종료/정리를 독립 판독actual exit0으로 완료했다. Java 단일 프로세스의 최대 실제 RAM은 약1.70GiB이며 PC 전체의 최소 요구량은 아직 NOT_VERIFIED다. 원래 full action1개 완료 후 남은 singleton을 순서대로 실행하는 pair를 새로 시작했고, DrainTerminates Java30096의 실제 생존·정확한 argv·시작 자격 판독도exit0이다. CallerReturns·pair 전체 판독·현재 postcheck/Linux·source/byte/Git/실제commit 결합과8.4이후는 남는다. [단일 사실 기록·원시 판독SHA·범위](verification-index-gates-20261118.report.md)를 따르며 U04/8.3진행·Task26/1/18·목표active를 유지한다.

[이번 완료 전체 조건의 native 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/shipped-readback.json) SHA256 `d5afccb047d8b14a3de32017747851d85fbc0b2b3ec8444955a547bdbca3377c`

로컬 대시보드가 옛 verification만 선택하던 연결도 보완했다. 도구16시험과 실제 데스크톱/모바일 브라우저는exit0이며, 현재 화면에서 완료한 shipped native 기록과 전체8.3·최소 RAM 미완료를 구분한다. [검사·소스 SHA·실제 화면](C:/Users/user/Desktop/SmartFactory/TASKDASH_NATIVE_20261121_4182b7be/dashboard-link-check.json)과 [현재 연결](C:/Users/user/Desktop/SmartFactory/TASKDASH_NATIVE_20261121_4182b7be/dashboard-live-check.json)에 근거를 보존했다. native 실행 소스/모델·Task 상태는 불변이고 같은 DrainTerminates 실행을 유지한다.

## 남은 종료 조건 검사 중 (2026-11-22)

같은 DrainTerminates Java30096의 실제 OS 관찰143개를 독립 대조해exit0을확인했다. 01:01:47KST 로그에서 기본 탐색66,847,541개 고유 상태·queue15,643,812이며 조건의 완료 기록은 아직 없다. 현재 실행을 교체하거나 기준을 바꾸지 않고 남은 원래 필수 검사와 마감만 수행한다. [단일 사실 기록·원문SHA·부분 범위](verification-index-gates-20261118.report.md)를 따르며 shipped action1개 완료·pair미완료·8.3진행·Task26/1/18·목표active를 유지한다.

## 종료 조건 중단·공간 회수 준비 (2026-11-22)

현재 DrainTerminates는 C: 여유 공간50GiB 보호선에서actual exit1로 중단됐고 원래 controller도exit1·소유 active0으로 정리됐다. 실패 전용 독립 판독은exit0이며 RAM ledger의 실패나 모델 통과로 처리하지 않는다. CallerReturns는 미시작이다. shipped 전체 판독1개는 보존하고, 중단 계산파일5폴더 약128GiB의 NAS 이관 검산·경로 대응/참조 검토와 정확한 회수 대상 준비를 진행한다. [직접 사유·실제 원문SHA·부분 조사·이관 범위](verification-index-gates-20261118.report.md)를 따른다. 현재 검사를 재시작하지 않았으며8.3진행·Task26/1/18·최소RAM NOT_VERIFIED·목표active를 유지한다.

## 8.3 시간 한도 종료와 개선본의 후처리 입력 확인 (2026-11-24)

후속 `DrainTerminates`는 11월 23일 07:38 KST에 12시간 한도에서 종료 코드 1로 정리됐다. 마지막 고유 상태는 234,300,541개, 대기 상태는 40,983,387개다. `CallerReturns`는 시작하지 않았다. 이번 종료 기록의 독립 판독은 exit 0이며, 원래 shipped 조건 한 건의 완료 증거는 유지된다. [실행과 종료 기록](../../artifacts/temperature-policy-binding/20261122/binding-26be159d/execution-start.md)

용량 조회 개선본의 작은 모델이 완료됐고, 그 계약을 받는 후처리 도구가 원래 shipped 계약과 개선본 계약, 두 작은 시험 및 완료된 shipped 판독을 읽었다. 스캐너 해시 변경과 디스크 보호선 변경은 거절했으며, 사전 확인과 Ruff F는 exit 0이었다. 후처리 도구 SHA256은 `9c39bb48464c0ac64086890309dfae0d193e807c74aabd4c86f41ffc2f336341`이다. 장시간 두 조건, 실제 Linux·소스·커밋의 최종 결합, 최소 RAM은 미확인이다. [후처리 도구](../../scripts/temperature-checkpoint-postcheck-r4/postcheck.py)

Task Master의 현재 항목은 8.3이다. 11월 24일 03:51 KST에 종료 작업의 파일 126,405개·63,547,730,709바이트를 NAS에 보관하고 SHA256과 31개 묶음의 구성을 대조했다. 보관과 독립 판독은 exit 0이었다. 이 시점의 C: 여유는 48.01GiB로 기존 50GiB 보호선 아래다. 후속 장시간 검증은 공간 확보를 기다린다. [계산 자료 독립 판독](Z:/SmartFactory_v2_next/verification/20261123/IDXDIRECT_49bfcae23cb3/full-output/independent-final-readback.json)

## 8.3 재실행 중 시스템 커밋 보호선 도달 (2026-11-24)

사용자가 승인한 계산 폴더 5개 정리로 C: 127.85GiB를 확보한 뒤 15:50 KST에 재개했다. `DrainTerminates`는 22:25 KST에 시스템 커밋 여유 2.69GiB에서 보호선 3GiB에 걸려 종료 코드 1로 끝났다. 마지막 고유 상태는 155,819,712개, C: 여유는 117.86GiB였다. `CallerReturns`는 시작하지 않았다. 중단 이후 TLC 없이 5분 관찰한 시스템 커밋 여유도 2.47~4.34GiB였으며 시작 조건 10GiB에 미달했다. 8.3과 실측 최소 RAM은 미완료다. [중단과 보관 기록](../../artifacts/temperature-policy-binding/20261122/binding-26be159d/execution-start.md)

11월 25일 00:45 KST에 중단 자료 94,888개·41,901,918,191바이트를 NAS에 보관했다. 파일별 SHA256 대조와 별도 복원 목록 검산은 모두 exit 0이었다. 이후 자원 표본 3개의 커밋 여유는 9.583~9.587GiB였고 C: 여유는 117.988GiB였다. 시작 기준에 미달해 재실행은 대기 중이다. [NAS 독립 판독](Z:/SmartFactory_v2_next/verification/20261124/IDXDIRECT_66c63f70fa1d/full-output/independent-final-readback.json)

## 8.3 직접 판정 완료·8.4 착수 (2026-11-27)

사용자 승인에 따라 8.3을 실제 코드의 완료 조건으로 판정했다. CSV v1 저장 성공·v2 실패, JPEG 저장 성공·fact 실패, 데이터 저장 성공·trace 게시 실패에서 전체 성공 처리가 없었고, JPEG·CSV의 재시도는 이미 저장한 내용을 중복으로 쓰지 않았다. 온도 출력 증거 시험은 실패·복구 대기·미확정 상태를 trace만으로 영속 완료하지 않는 조건을 확인했다. 현재 작업 소스 해시를 전후 대조한 직접 회귀 11개·건너뜀 0·6.807초·exit 0을 확인했다. 기준 HEAD와 실행 당시 소스 파일별 SHA256·원시 로그를 NAS에서 검산했다. [명령·소스·시험 증표](Z:/SmartFactory_v2_next/verification/20261127/U04_8_3_DIRECT_20261127/verified-records.json)

Task Master의 8.3을 완료 처리했고, 선행 작업 조회로 8.4를 확인해 진행 상태로 전환했다. 전체 모델의 원래 불변식 16개와 DrainTerminates·CallerReturns, Windows·Linux 독립 대조와 최종 소스·커밋 결합은 U08의 11.2 출시 필수 조건으로 옮겼다. 해당 조건은 미검증이며 과거 중단·원시 기록을 보존한다.

8.4의 첫 재현에 이전 NAS 이미지 저장 시험을 사용했다. 원본 이미지·fact 행·출력 trace의 SHA256을 보관 목록과 대조했다. 원본과 같은 ID·JPEG를 유지하며 연결 관측 키만 바꾼 사본은 기존 파일 검사가 둘 다 exit 0을 반환했다. 저장 시점의 출력 증거에 기록된 fact 행 해시를 독립 재계산한 결과 원본만 일치했다. 비교 후 원본 해시도 일치했다. 8.4의 실제 행과 원래 출력 증거 결합은 진행 중이다. [8.4 첫 재현·원문 로그](Z:/SmartFactory_v2_next/verification/20261127/U04_8_4_IMAGE_RED_20261127/verified-records.json)

대시보드에서 8.3의 직접 완료와 11.2의 전체 모델 기록을 분리했다. API 시험 19개와 Chromium 표시 시험, 포트 8766의 최종 상태 조회는 exit 0이었다. 실제 작업 목록은 27개 완료·1개 진행·17개 대기다.

## 8.4 이미지 행·JPEG 대조 (2026-11-27)

독립 이미지 검증기의 `--image-trace`에 저장 당시 이미지 trace 조각을 모두 제공하면, 취득 ID와 설정 세대·대상 일치, 최종 출력 결과, 실제 fact 행과 JPEG의 SHA256을 비교한다. fact 재시도에서 다시 확인한 같은 JPEG는 한 파일로 계산한다. 기존 파일 전용 사용 방식은 계속 지원한다. 원본 trace는 별도 검산한 보관 목록을 사용한다. 검증기의 범위는 제공한 사본과 기록이며, 누락된 마지막 trace 조각의 존재나 종료 시 전체 증거 수량은 이 검사만으로 확정할 수 없다. [검증 명령과 검사 결과](Z:/SmartFactory_v2_next/verification/20261127/U04_8_4_IMAGE_COMPARE_20261127/result.json)

NAS의 정상 저장·fact 복구 실행에서 기존 입력 9개를 대조했다. 두 실행은 각각 실제 fact 행 1개와 JPEG 1개가 원래 저장 결과와 일치해 exit 0이었다. 같은 ID와 JPEG를 보존하고 fact의 연결 온도 관측 키만 바꾼 사본은 `image_fact_output_hash_mismatch`로 exit 1이었다. 원본 SHA256 전후 일치, 회귀시험 11개·건너뜀 0·exit 0, Ruff 및 `git diff --check` exit 0이다. 새 결과·원시 출력·검사 스크립트 등 11개를 NAS에 보관하고 두 번째 읽기로 SHA256을 대조했다. [보관 목록](Z:/SmartFactory_v2_next/verification/20261127/U04_8_4_IMAGE_COMPARE_20261127/verified-records.json)

기존 NAS 온도 자료에서도 정상 종료 1행, 설정 세대 변경 2행, 복구 1행이 각 원래 소유자·세대·파일과 연결됐고 실제 행으로 다시 계산한 SHA256이 저장 결과와 일치했다. 복구의 앞선 대기 상태와 출력 성공은 같은 관측 키의 시도로 기록했다. 자료에서 행 변경·삭제·중복과 세대 간 파일 바꿔치기를 만들어 모두 검출했다. 격리 실행 3건의 자료를 읽었으며 원본 11개와 보관 목록의 SHA256이 전후 일치했다. 대조 명령은 exit 0이다. [온도 대조·재현 스크립트·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U04_8_4_TEMPERATURE_COMPARE_20261127/verified-records.json)

통합 CSV는 현행 소스의 기존 회귀에서 v1·v2의 출력 내용 해시, 기록된 내용 해시 불일치, 큰 행의 분할 판독, 실제 행 바이트 변경 검출을 재확인했다. `backend.tests.test_csv_logger_service.CSVLoggerServiceTests`의 관련 4개·건너뜀 0·5.495초·exit 0이다. 이 검사는 로컬 격리 시험이며, 보관 자료의 최종 운영 실행에 대한 판정은 포함하지 않는다.

### 8.4 온도·이미지·통합 CSV의 공통 실행 (2026-11-27)

[`validate_persistence_outputs.py`](../../scripts/validate_persistence_outputs.py)는 하나의 실행 결과에 세 저장 경로의 판정과 세부 실패 원인을 남긴다. `--csv-trace`와 `--csv-root`에는 생산자 추적과 원래 CSV 경로를 지정한다. 온도는 `--temperature-trace`와 `--temperature-fact ORIGINAL INPUT`을 반복 지정해 설정 세대별 원래 파일과 읽을 사본을 연결한다. 이미지에는 `--image-trace`, `--image-fact`, `--image-root`를 지정한다. `--output-dir`은 입력 폴더 밖의 새 경로를 사용한다. 전체 출시용 무결성 필드는 이 명령에서 `NOT_EVALUATED`다.

온도는 생산 범위와 접수·제외 수, 원래 소유자·세대·경로, 실제 행 내용, 재시도 이력을 SQLite로 대조한다. 실제 원본 경로를 읽을 때는 기록된 장치·파일 식별자도 비교하고 사본은 명시한 원래 경로와 행 내용으로 연결한다. 이미지 통합 판정은 원래 접수 건수 기록과 출력 ID 수가 일치해야 한다. 확정된 파일 충돌은 `FAIL`, 종료부 추적이나 접수 건수 기록의 부재는 `INCOMPLETE`로 남겼다. 저장 순서와 작업 소유권을 변경하지 않는 오프라인 판독기이므로 이번 변경은 실제 파일을 둔 경계 사례로 검사했다.

NAS의 고정 입력 22개와 격리 환경에서 실제 쓰기한 v1/v2 CSV를 사용해 12건을 검산했다. 정상·온도 저장 위치 전환·재시도 3건은 각 경로에서 `VERIFIED`와 exit 0이었다. 같은 온도 ID의 다른 행, 원래 경로를 바꿔 지정한 사본, JPEG만 있는 경우와 기록 행만 있는 경우, 중복 취득 ID, JPEG 바이트 변경, 통합 CSV 행의 바이트 변경 7건은 `FAIL`과 exit 1이었다. 온도 마지막 추적 조각·이미지 접수 요약이 빠진 2건은 `INCOMPLETE`와 exit 1이었다. 원시 로그·실행기·결과 38개의 NAS 사본을 SHA256으로 대조했다. 입력 파일과 판독기 소스 해시는 검사 전후 일치했고 이미지 회귀시험 11개 및 Ruff, `git diff --check`는 exit 0이었다. [실제 명령·소스·로그·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U04_8_4_COMBINED_20261127_R2/verified-records.json)

### 8.4 이미지 저장 위치 전환 대조 완료 (2026-11-27)

통합 검증기의 `--image-location ORIGINAL_FACT INPUT_FACT ORIGINAL_ROOT INPUT_ROOT`를 저장 위치마다 반복하여 사용한다. 생산자의 원래 fact 경로 키와 날짜별 JPEG 폴더 키로 저장 위치를 확인한다. 두 세대가 fact 파일을 함께 쓰고 JPEG가 서로 다른 폴더에 기록되는 경우에도 같은 JPEG 해시에 해당하는 두 취득 ID를 독립적으로 대조한다. 기존 단일 사본 입력 옵션은 같은 방식으로 사용할 수 있다.

실제 격리 저장 코드에서 첫 작업을 접수한 상태로 로그 경로를 바꿨다. 두 위치의 이미지 2건을 각 원래 위치와 연결했고, 한 위치를 생략하거나 사본·원래 경로를 바꿔 지정한 경우를 검출했다. 별도 실제 저장 시험에서는 fact 하나에서 이름이 같은 두 JPEG 폴더로 경로를 변경해 각 취득 ID를 확인하고 한쪽 누락을 검출했다. 최종 통합 명령은 정상 4건에서 exit 0, 확정 불일치 8건과 증거 부족 2건에서 예상 exit 1이었다. 읽기 전후 입력 SHA256은 일치했다. 이미지 회귀시험 32개·건너뜀 0·exit 0과 Ruff·`git diff --check`를 확인했다. 원시 기록과 외부 사본 56개의 SHA256을 재검산했다. [실제 명령·출력·원본 증거 검산](Z:/SmartFactory_v2_next/verification/20261127/U04_8_4_COMBINED_20261127_R3/verified-records.json)

Task Master에서 8.4를 완료하고 선행 조건이 충족된 8.5를 진행 상태로 전환했다. 8.5의 실제 종료·잔량·세대별 마감 자료 대조와 11.2의 출시 필수 전체 모델 검증이 남아 있다.

### 8.5 종료 시도별 기존 증거 독립 검산 (2026-11-27)

보관된 종료 영수증 3건의 시작·최종 파일과 SHA256 12개를 다시 읽어 같은 시도 ID·호출 경로·프로세스 식별값·이미지 종료 식별값으로 연결했다. CSV 종료가 성공했어도 이미지 실패 이력 13건이 있는 시도는 단계 종료 코드 2였다. 같은 이미지 종료에 대한 첫 시도는 코드 2와 미처리 1건, 후속 시도는 별도 ID에 코드 0과 잔량 0을 기록했다. 다른 시도의 최종 영수증이나 시작 해시를 연결한 사본 2개는 모두 거부했다. 독립 검산 exit 0과 NAS 사본 SHA256을 확인했다. 현재 범위는 기록된 종료 단계의 관찰이다. OS 프로세스 종료와 세대별 실제 마감 파일은 아직 대조하지 않았다. [시도별 원문 해시와 재현 스크립트](Z:/SmartFactory_v2_next/verification/20261127/U04_8_5_CLOSEOUT_BINDING_20261127/verified-records.json)

### 8.5 종료 영수증과 실제 프로세스 종료의 독립 대조 (2026-11-27)

[`persistence_closeout_audit.py`](../../scripts/persistence_closeout_audit.py)는 시작·최종 영수증의 바이트와 서로의 해시, 해당 실행의 프로세스·세션·세대 식별값을 대조한다. 종료 단계의 기록이 정상이어도 별도 OS 종료 관찰이 없으면 `INCOMPLETE`를 반환한다. 관찰 파일을 제공하는 경우 예상 SHA256, 프로세스 식별값, 종료 시도 ID, 최종 영수증 SHA256을 모두 확인한다. 같은 프로세스의 후속 시도 기록도 해당하는 시도에만 적용된다. 이 판독의 세대별 마감 판정은 `NOT_EVALUATED`다.

부모가 직접 띄운 격리 프로세스에 이미지·통합 CSV를 실제 저장하고, 시작 시 확인한 PID의 같은 프로세스 핸들에서 종료를 기다렸다. 정상은 단계 0·OS 0·`VERIFIED`, 마지막 로그 쓰기 확인을 차단한 사례는 단계 0·OS 2·`FAIL`, 이미지 실패 이력 13건이 있는 사례는 단계 2·OS 2·`FAIL`이었다. 세 경우의 CSV 실제 행과 종료 sidecar는 일치했다. 이미지 실패 이력 사례는 이전 마감 파일을 유지했고 다른 두 사례에서는 새 파일의 행 수와 SHA256을 읽어서 대조했다. 종료 순서·동시 종료·미처리 보존과 정확한 시도 결합의 회귀 5개가 exit 0이었다. 판독기와 테스트의 Ruff 및 `git diff --check`도 exit 0이었다. 재현기·관찰 파일·원시 로그·저장 파일 68개의 NAS SHA256을 재검산했다. [실제 프로세스 종료와 파일 증거](Z:/SmartFactory_v2_next/verification/20261127/U04_8_5_NATIVE_CLOSEOUT_20261127_R1/verified-records.json)

세대별 마감의 격리 회귀 5개가 별도로 exit 0이었다. 목적지 재사용 뒤 이전 파일의 내용과 연결 기록, 닫힌 세대의 바이트 변경, 종료 중 복구 잔량을 다뤘다. 이전에 보관한 원문도 다시 검산해 이전 세대 CSV에는 저장 행 0개, 재처리 파일에는 `synthetic-A:1`, 새 세대의 CSV에는 `synthetic-A:2`가 남아 있음을 확인했다. 같은 실행의 OS 종료와 세대별 마감 자료를 함께 판정하는 통합 검증이 남아 있어 8.5는 진행 상태다. [세대별 회귀와 원래 파일 SHA256](Z:/SmartFactory_v2_next/verification/20261127/U04_8_5_GENERATION_CLOSEOUT_20261127/verified-records.json)

### 8.5 실제 종료와 두 저장 세대의 파일 대조 및 결함 재현 (2026-11-27)

한 격리 프로세스 안에서 온도·이미지·통합 CSV를 저장하면서 로그 위치를 A에서 B로 바꿨다. 저장기가 돌려준 접수·세대 식별값과 부모가 보유한 프로세스의 실제 종료 코드, 각 위치의 CSV v1/v2·온도 기록·JPEG·sidecar를 대조했다. 정상 사례는 종료 코드 0과 양쪽 마감 일치였고, 이전 온도 목적지에 쓰기 오류를 넣은 사례는 종료 코드 2였다. A의 미저장 `synthetic-A:2`와 B의 정상 저장 `synthetic-A:3`, A의 이미 저장된 파일 바이트가 그대로 남았다. 첫 실행은 관찰기가 큐의 내부 속성 이름을 잘못 사용해 코드 1이었고, 실제 상태 조회를 사용한 재검산은 exit 0이었다. 원시 기록과 이전 오류 로그를 포함한 68개를 NAS에서 SHA256으로 대조했다. [두 저장 위치의 원본과 실제 종료 증거](Z:/SmartFactory_v2_next/verification/20261127/U04_8_5_NATIVE_GENERATIONS_20261127_R2/verified-records.json)

CSV 출력이 이미 시작된 뒤 A에 이미지를 한 장 더 저장하고 전환하면 A의 이미지 기록은 2행이었다. A의 CSV sidecar에 붙은 이미지 요약은 1행과 초기 해시를 유지했다. B의 요약은 실제 파일과 일치했다. 두 JPEG 모두 취득 기록의 바이트 해시로 확인했다. 프로세스는 코드 0으로 종료했고, 새 통합 판독은 A의 마감 불일치를 `FAIL`로 기록했다. 현재 CSV sidecar는 초기화 때 이미지 요약을 넣으며, 이후 온도 fact와 CSV 마감을 새로 기록하는 경로에서는 이 이미지 요약을 갱신하지 않는다.

종료 관찰 자료의 `storage`에는 관찰자가 고정한 로그 루트, CSV 생산자 ID, 추적 조각과 파일별 SHA256을 담을 수 있다. [`persistence_generation_audit.py`](../../scripts/persistence_generation_audit.py)는 종료 ID와 프로세스 기록이 먼저 일치한 경우에만 해당 자료를 읽어, CSV 종료 범위를 설정 세대에 연결하고 각 실제 파일의 해시·행 수를 비교한다. 같은 실행의 정상·이전 미저장·이전 마감 불일치, 파일 해시 누락·잘못된 해시·다른 실행 자료의 6개 판정이 예상과 일치했다. 종료 판독 회귀 1개와 Ruff, `git diff --check`는 exit 0이었다. 원문을 다시 읽어 확인했고 NAS 사본 56개는 SHA256이 일치했다. 8.5는 이전 이미지 세대의 최종 기록을 보정하고 재검증할 때까지 진행 상태다. [통합 판정·원래 오류·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U04_8_5_JOINED_GENERATIONS_20261127_R1/verified-records.json)

### 8.5 이전 이미지 위치의 최종 마감 재검증 (2026-11-27)

이미지 저장기는 위치별 마지막 행 수·파일 해시·파일 식별값을 유지한다. 파일 저장을 마친 뒤 같은 종료 시도와 실제 파일을 확인해 위치별 최종 기록을 게시한다. 판독기는 이 종료 시도에 속한 최종 기록으로 초기 CSV 요약 이후의 이미지 추가분까지 확인한다.

격리한 Windows 프로세스에서 이전 위치 A의 이미지 2건과 다음 위치 B의 1건을 각각 확인했다. 종료 코드 0, 두 위치의 최종 행 수·SHA256 일치와 통합 판정 `VERIFIED`를 확인했다. 기존 실패 자료를 포함한 통합 대조 7건과 위치 재사용·외부 파일 변경·기존 실패 보존 등을 다룬 회귀 5개는 각각 exit 0이었다. 실행기 첫 재검증은 파일 권한 오류, 두 번째는 준비 기록의 3초 확인 시간 초과였다. 최종 재검증은 준비 확인만 12초로 늘리고 종료 판정 조건을 유지했다. 재시작과 최종 기록 게시 경계의 형식 검사와 결과 보관을 마칠 때까지 8.5는 진행 상태다.

추가로 기록 쓰기 도중 새 실행이 시작되는 사례를 실제 저장 코드에서 재현했다. 이전 마감 파일의 바이트가 유지됐고 준비 파일은 정리됐다. 최종 회귀 8개·건너뜀 0·exit 0이다. TLC는 저장 위치 최대 2곳과 종료 시도 최대 2회의 네 조건 8,724개 상태와 의도한 상황 5개의 도달을 확인했으며 의도적 오류 7개를 모두 검출했다. 전체 모델은 U08 11.2에서 확인한다. 최종 자료 83개를 NAS에 보관하고 각각 SHA256을 재검산했다. 보관 목록 SHA256은 `185fd449296d166b00f759a78b4c6541690b00dcc0f21e2e3b67451b6f7f5261`이다. [8.5 최종 판정과 검산 목록](Z:/SmartFactory_v2_next/verification/20261127/U04_8_5_FINAL_IMAGE_CLOSEOUT_20261127_R1/verified-records.json)

Task Master에서 8.5 완료와 선행 조건을 다시 조회한 뒤 8.6을 진행 상태로 전환했다. 로컬 대시보드가 중지돼 기존 실행기로 다시 띄웠다. `/api/state`에서 완료 29개·진행 1개·대기 15개와 현재 단계 8.6을 확인했다.

### 8.6 기록 부족과 저장 오류의 판정 경계 (2026-11-27)

실제 저장 시험의 유효한 기록을 대조 기준으로 삼아 한 조건씩 바꾼 사본을 읽었다. 수정 전 통합 명령은 확인된 CSV 쓰기 실패를 `INCOMPLETE`, 이미지 추적 조각 누락을 `FAIL`로 처리했고, 이미지 추적을 제공하지 않으면 판정 파일을 쓰기 전에 인자 오류로 종료했다.

통합 명령에서 확인된 CSV 쓰기 실패는 `FAIL`, 추적 조각만 부족한 경우는 `INCOMPLETE`, 이미지 추적을 제공하지 않은 경우의 이미지 경로는 `NOT_EVALUATED`로 판정하도록 고쳤다. 같은 입력의 다섯 조건을 다시 검사해 각각의 판정과 종료 코드를 확인했으며 입력 SHA256은 전후 일치했다. 실제 4,096개 범위 상한, 추적 조각 2개 상한과 재시도, 형식 오류 및 조각 누락을 다룬 회귀 5개와 Ruff 및 `git diff --check`도 exit 0이었다. 이전 형식·비활성·추적 한도 초과에서 보존되는 총계와 두 종류의 문제가 겹치는 경우를 통합 검증하기 전까지 8.6은 진행 상태다.

### 8.6 완료와 U06 착수 (2026-11-27)

지원하지 않는 추적 형식과 입력이 없는 경로를 `NOT_EVALUATED`로 표시한다. 조회할 수 있는 기록의 불일치나 확인된 저장 실패는 추적 조각이 일부 없더라도 `FAIL`로 남긴다. 이전 형식·저장 비활성·실제 JPEG 손상과 추적 누락·온도 행 해시 불일치와 상세 누락·이미지 복구 대기와 최종 실패를 포함한 통합 14건의 예상 판정과 종료 코드가 일치했다.

실제 추적 기록기의 파일 게시 실패를 주입한 격리 시험에서 대기 조각을 보존했고, 4,096개 범위 상한 뒤에도 전체 4,097건의 집계가 유지됐다. 정책 제외 2,049건·거절 2,048건이며 상세 누락 1건을 `INCOMPLETE`로 표시했다. 추적·이미지 회귀 36개, CSV 구형·선택 출력·종료 회귀 3개는 모두 exit 0이었다. 이 변경은 검증 도구의 읽기·판정에 한정됐고 실행 중인 저장 작업의 수락이나 종료 순서를 바꾸지 않았다.

기존 입력의 SHA256 불변과 NAS 보관본 164개의 SHA256을 재확인했다. Task Master에서 U04 8.1~8.6이 모두 완료된 것을 확인하고 U06의 9.1을 시작했다. [8.6 실제 명령·원문·검산 목록](Z:/SmartFactory_v2_next/verification/20261127/U04_8_6_EVIDENCE_VERDICTS_20261127_R1/verified-records.json)

### 9.1 기존 설정·빌드 식별 범위 대조 (2026-11-27)

격리 실행의 CSV 설명 파일에서 빌드 커밋·설정 fingerprint·설정 파일 SHA256 필드를 확인했다. 통합 검증 결과의 최상위 계약에는 세 식별값이 없다. 온도 상태 API는 빌드 커밋을 허용 목록으로 노출하며 같은 설정 fingerprint를 아직 노출하지 않는다. 기존 설정 변경과 빌드 변경의 재확인, 누락·부적합 빌드 확인 거부의 회귀 3개는 exit 0이었다. 세 경로의 계약과 검증 도구 식별값을 연결하는 작업이 진행 중이다.

### 9.1 공개 설정 응답과 검증 도구 식별 (2026-11-27)

`/api/spot/config`와 이미지 오류 진단은 필요한 상태·계수와 진단 저널의 허용된 필드만 반환한다. 앱의 이미지 경로, 초점 연결 확인값, 진단 저널 보존 한도와 제어 HTTP 상태는 유지했다. 초점·액추에이터 오류 응답에서 원본 주소와 장비 응답 본문을 제외했다. 가상의 주소·인증 문자열로 공개 응답을 확인한 회귀를 포함해 API 시험 14개가 exit 0이었다. 첫 시험은 진단 저널 보존 한도 누락으로 실패했고, 필드를 복원한 뒤 다시 검사했다.

통합 검증 결과의 계약 버전은 `PERSISTENCE_OUTPUT_AUDIT_V1`이며 실행한 CLI 소스의 SHA256을 함께 기록한다. 같은 대상의 통합 판정 14건에서 버전과 SHA256을 실제 바이트와 대조했으며 보관 자료 124개의 SHA256도 일치했다. 전체 Ruff에 표시되는 4건은 기준 커밋에서도 확인했다. API와 저장 기록에 같은 허용 목록 기반 설정 지문 및 빌드 식별값을 결합하고 누락·불일치 판정을 검증하는 단계가 남아 있다. [9.1 시험 원문·도구 식별·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_1_PUBLIC_API_20261127_R1/verified-records.json)

## 9.1 CSV 저장 설정의 API·파일·검증 결과 일치 (2026-11-27)

`CSV_PERSISTENCE_IDENTITY_V1`에 실제 CSV 작성 설정의 출처, 생산자·설정 세대, 확인된 실행 빌드와 설정 SHA256을 기록한다. 지문에는 자동 저장, 필수 출력, 설명 파일 사용 여부, v1 헤더 해시, v2 스키마·열 해시·두 판정 플래그와 flush 주기가 들어간다. 경로나 센서 주소는 지문 입력에 넣지 않는다. 저장 위치만 바뀌면 세대가 바뀌며 공개 필드가 같을 경우 설정 지문은 같을 수 있다. 실제 저장 위치는 기존 독립 파일 검증에서 확인한다.

개발 PC의 격리 시험에서 두 저장 위치에 실제로 CSV를 쓰고 두 세대의 `/health`, `/api/spot/config`, 설정 활성 추적 및 v2 설명 파일이 각각 일치함을 확인했다. 실제 통합 명령으로 CSV 식별 결과까지 대조했다. 빌드 값 불일치는 `FAIL`, 구형 추적·빌드 미확인·설명 파일 사용 안 함은 각 조건에서 `NOT_EVALUATED`였다. CSV 식별 판정은 파일의 행 대조와 독립적으로 기록한다. 통합 도구는 CLI와 주요 검증 모듈 5개 SHA256을 검사 전후 대조해 결과에 남긴다.

최종 CSV 집약 시험 3개와 통합 판정 14개, 프런트 타입 검사, 변경 범위 Ruff와 `git diff --check`는 exit 0이었다. 최초 전체 모듈 시험은 격리 환경의 파일 승인 및 빈 SPOT 설정으로 exit 1이었다. 별도 설정·루프백 주소를 사용한 개발 PC 실행은 218개, 건너뜀 0, exit 0이었다. 이후 집약 시험에서 실제 CLI 대조를 추가하고 다시 통과시켰다. 자료 133개의 SHA256을 재확인했고 92개는 기존 NAS 사본을 재사용했다. 운영 서버와 설치본은 시험 범위에 포함되지 않았다. [명령·실패 및 통과 로그·파일별 SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_1_SETTINGS_IDENTITY_20261127_R2/verified-records.json)

9.1은 진행 상태다. 온도와 이미지의 실제 설정을 각 출력 세대의 마감 증거 및 공개 계약에 연결하는 범위를 추가 확인한다. 이번 변경은 설정 값과 검증 판정을 연결하며 기존 큐 수락·파일 전환·종료 순서를 바꾸지 않는다. 운영 판정과 실제 가용성은 후속 9.2~9.5의 검증 범위를 따른다.

## 9.1 온도 관측 설정과 저장 파일 대조 (2026-11-27)

온도 관측마다 기록한 저신호 알람·비교기와 측정 범위 설정을 `SPOT_TEMPERATURE_PERSISTENCE_IDENTITY_V1`로 식별한다. `/health`는 같은 관측 ID의 상태와 설정 지문을 함께 보낸다. `/api/spot/config`에는 최근 수신한 관측의 식별값을 표시한다. 첫 수신 전에는 식별값이 없다. 계약은 관측과 함께 캡처한 소프트웨어 설정을 나타내며, 장비 주소·인증 정보·설정 파일 전체 해시를 공개하지 않는다.

생산 추적에 전체 식별값을, 같은 온도 CSV 행의 기존 근거 필드에 해당 식별값의 SHA256을 남긴다. 독립 검증은 실제 행의 온도 기록과 관측·목적지를 먼저 대조한 후 설정 해시를 확인한다. 두 저장 위치에서 서로 다른 설정을 적용한 시험으로 API·추적·파일이 같은 관측을 가리키고 각 최종 manifest의 해시가 실제 파일과 일치함을 확인했다. 식별값의 빌드 불일치는 `FAIL`, 새 증거 일부 누락은 `INCOMPLETE`, 구형 자료와 빌드 미확인은 `NOT_EVALUATED`로 기록한다. 기존 CSV 헤더를 재사용하며 원본 구형 파일을 수정하지 않았다.

개발 PC의 격리 시험에 장비 응답을 재생했다. 최종 백엔드 회귀 53개·통합 검증 판정 14개·프런트 타입 검사·변경 범위 Ruff·`git diff --check`가 exit 0이었다. 전체 온도 fact 파일의 Ruff F841 세 건은 기준 커밋에서도 동일했다. 자료 136개의 SHA256을 검산했으며 96개는 검사된 NAS 사본을 재사용했다. 실제 장비 설정과 운영 환경 검증은 이 시험 범위에 포함되지 않았다. [온도 설정 검증과 파일별 SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_1_TEMPERATURE_IDENTITY_20261127_R3/verified-records.json)

9.1은 진행 상태다. 이미지 캡처에 적용한 설정을 취득 ID와 연결하고, 같은 파일의 여러 설정 세대 및 이전 위치의 마감 기록을 검증하는 단계가 남았다.

## 9.1 이미지 설정과 세 저장 경로의 통합 검증 완료 (2026-11-27)

이미지의 취득·저장 조건에 사용된 모드, 최대 크기, 간격, 보존 기간과 온도 연결 설정을 `SPOT_IMAGE_PERSISTENCE_IDENTITY_V1`에 기록한다. `/health`와 `/api/spot/config`에는 최근 저장 이미지의 취득 ID·빌드·설정 지문이 함께 나온다. 각 취득의 원래 설정과 출력 기록의 지문을 대조한 뒤 실제 JPEG·CSV 행의 바이트를 확인한다. 마감 manifest는 파일의 마지막 취득을 기준으로 설정·파일 해시·행 수와 연결된다. 공개 식별값의 입력은 승인된 설정 필드로 제한한다.

같은 파일 내부에서 두 설정으로 저장한 두 이미지와 새 위치의 이미지 한 장을 검증했다. 이전 위치와 새 위치의 마감 기록 두 개가 각각 일치했다. 설정 기록의 빌드 값 불일치와 이전 촬영을 가리키는 마감 기록은 `FAIL`, 마감 기록이 빠진 사본은 설정 `INCOMPLETE`였다. 통합 명령에 실제로 생성한 CSV·온도·이미지 시험 자료를 공급했을 때 각 설정 판정은 `VERIFIED`였다. 이미지 입력 전체를 생략하면 통합 설정 `INCOMPLETE`, 이전 형식으로 시험한 14건의 통합 설정은 `NOT_EVALUATED`였다. 최초 테스트의 추적 머리말 처리와 통합 실행기의 온도 증거 보존·추적 선택을 바로잡았으며, 최종 통합 판정은 보존한 원래 파일로 실행했다.

개발 PC 격리 회귀 142개, 기존 통합 판정 14건, 최종 통합 대조, 프런트 타입 검사와 범위 린트·`git diff --check`가 exit 0이었다. 이미지 fact 파일의 미사용 import 1건은 기준 커밋에서도 동일했다. 신규 증거와 재사용 NAS 사본을 포함한 178개 파일의 SHA256을 검산했다. 시험용 빌드는 합성 식별값을 사용했고 실제 운영 설치본의 승격은 후속 출시 검증에 포함된다. 큐 소유권과 종료 순서는 기존대로 적용했으며 설정 기록 수명은 저장 위치 전환·종료 회귀로 확인했다. [재현 명령·원시 자료·판정·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_1_SETTINGS_CLOSEOUT_20261127_R1/verified-records.json)

Task Master 9.1을 완료하고 9.2를 시작했다. 9.2의 완료 조건은 저장 가능 여부·복구 진행·과거 실패의 구분, 이미지 캐시 200·저장 압력 503과 발송 여부, IC02 복원·실패 분류를 공개 API와 소비부에서 확인하는 것이다.

## 9.2 저장 상태·복구·발송의 API와 프런트 연결 완료 (2026-11-27)

`/health`와 `/api/spot/config`의 `storage_persistence`에 현재 가용성, 압력 판정, 복구 대기, 과거 실패 기록을 연결했다. 유효한 모니터 표본에서 출력과 저장 세대, 목적지 지문별 probe·최근 오류·성공 시각 및 단계 기한을 반환한다. 누락되거나 만료된 표본은 `unknown`이며 준비된 수치가 없는 항목은 null이다. 이전 세대의 미해결 목적지가 있으면 현재 가용성에 반영한다. 출력 상태 계수의 범위는 CSV·이미지는 실행의 출력별, 온도는 해당 저장 담당 세대다.

CSV·온도·이미지의 실제 저장 시험에서 데이터 저장 후 증거 게시 대기값을 확인했다. 온도·CSV의 증거 재시도 뒤 이미 저장한 바이트는 일치했다. API 시험에서 복구 후 `available`과 과거 쓰기 실패 2건이 동시에 표시됐다. 브라우저가 읽을 수 있는 이미지 응답 헤더와 상태 API는 같은 발송 상태를 제공한다. 캐시 200과 저장 압력 503의 미발송, 압력 전환 전에 이미 발송된 이미지의 정상 완료를 구분했다. IC02의 부분 수신과 억제 뒤 저장한 진단 기록을 다시 열어 미발송 억제·timeout·미요청 분류와 집계가 유지되는지 확인했다.

개발 PC 격리 백엔드 41개, 프런트 상태·파서·이미지 효과 34개, TypeScript, 범위 Ruff 및 `git diff --check`가 exit 0이었다. NAS 30개 파일의 SHA256을 검산했다. 변경은 기존 상태 표본·HTTP 결과의 공개 및 파싱 경로에 적용했다. 운영 실장비 및 실제 화면에서 최신 표시와 저장 실패가 함께 보이는지는 각 후속 단계에서 검증한다. [정확한 명령·로그·소스 SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_2_STORAGE_STATUS_20261127_R1/verified-records.json)

Task Master 9.2를 완료하고 9.3을 시작했다. 9.3에서는 최신 온도·이미지가 표시되는 중에도 저장 문제를 알아볼 수 있는지, 이전 관측을 새 관측으로 처리하지 않는지, 타이머와 이미지 URL 정리 동작이 유지되는지 확인한다.

## 9.3 최신 온도 표시와 저장 상태 구분 완료 (2026-11-27)

대시보드 상단에서 `/health`의 저장 상태를 읽고 저장 경로 사용 불가, 저장 실패, 복구 대기, 파일 기록 후 확인 대기와 이전 오류를 표시한다. 저장 모니터의 표본이 없거나 이전 서버에서 상태 필드를 제공하지 않으면 `저장 상태 미확인`으로 표시한다. 상태 조회에 실패해도 마지막으로 확인한 저장 문제를 표시하고 수신이 지연됐음을 함께 알린다. 정상 동작에서는 추가 안내 공간을 쓰지 않는다.

실제 프런트 polling과 상태 표시에서 최신 온도와 저장 실패가 함께 보이고, 저장 상태가 복구돼도 동일한 온도 관측의 시각이 그대로이며 오래된 값은 `STALE`인 것을 확인했다. 기존 실제 이미지 effect 시험에서 숨김·복귀·설정 변경·종료 시 타이머 중복과 뒤늦은 callback·object URL의 정리를 확인했다. 5개 모듈 185개 시험, `npm run typecheck`, `git diff --check`는 exit 0이다. 원시 로그와 소스 사본 19개의 SHA256을 NAS에서 다시 대조했다. RR-T04/FR-T04의 화면 효과는 한 번만 집계한다. 이번 결과는 개발 PC의 격리 화면 검증이며 실장비·현장 설치본 시험은 출시 검증 범위다. [명령·결과·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_3_SCREEN_20261127_R1/verified-records.json) SHA256 `ed9b4555aacd87073bc43cc9505a54e7f8571c1d9243f087fc04982671a63621`.

Task Master 9.3을 완료하고 9.4를 시작했다. 원시 온도 관측 10건인 경우와 동일 원시 관측을 통합 CSV가 10번 참조한 경우를 현재 소스와 비교한다.

## 9.4 새 관측과 동일 관측 참조의 10대10 검증 완료 (2026-11-27)

사전 검증 이후 생산·저장·API 소스 6개가 바뀌어, 검산된 기존 시험기를 사용해 현재 소스로 다시 실행했다. 같은 524.4°C가 별개의 요청으로 들어온 경우 원시 CSV에서 서로 다른 관측 ID와 완료 시각 10건을 확인했다. 통합 CSV 10행이 동일한 poll을 참조한 경우에는 원시 관측 1건을 유지했다. `/api/data` 10회 응답과 통합 CSV 10행에서 원본 순서·시각이 모두 일치했다. 9.3의 실제 UI 조회 회귀에서 동일 관측의 표시가 새 관측으로 바뀌지 않는 동작을 재사용했다.

재생 시험 2개와 독립 대조 명령은 exit 0이다. 두 원시 온도 자료와 통합 CSV를 실제 저장 검증기로 확인한 결과 각각 `VERIFIED`였고 관측 시각 변경은 0건이었다. NAS 기록 38개의 SHA256을 대조했다. 장비 응답을 재생한 개발 PC 결과로, 현장 검증 범위는 포함하지 않는다. [원시 출력·재현 명령·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_4_OBSERVATION_20261127_R1/verified-records.json) SHA256 `508736ee5cea739e1dae5c3085886128ba629488c80738d5c1bacde0a1dd36a1`.

Task Master 9.4를 완료하고 9.5를 시작했다. 9.5에서는 이전 진단 기준을 유지하면서 승인된 운영 기준과 실제 HTTP·저장 결과를 함께 처리한다.

## 9.5 실제 HTTP 오류가 성공 표시로 가려지는 경계 수정 (2026-11-27)

수집 기록의 `request_success=true`와 명시적인 HTTP 503을 함께 제공하면 새 요청 상태가 `PASS`였던 문제를 재현했다. 기존 진단 요약과 원본은 보존한다. 현재 요청 판정에는 명시적인 비정상 HTTP 응답, 본문 미완료·해석 오류도 반영한다. 승인 정책의 HTTP 구간과 앞뒤 확인 요청 모두 같은 오류 판독을 적용한다. 운영 기준이 없는 일반 진단의 `operational_performance`는 계속 `NOT_EVALUATED`다.

재현 시험은 수정 전 exit 1, 수정 후 기존 승인 정책과 일반 진단을 포함한 시험 43개 및 하위 항목 38개가 exit 0이다. NAS 기록 9개의 SHA256을 대조했다. 승인 기준의 현재 빌드·활성 설정·계약 결합, 확인된 저장 거절·파일 불일치의 통합 판정이 남아 9.5는 진행 중이다. [명령·실패 재현·회귀 로그·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_5_HTTP_FAILURE_20261127_R1/verified-records.json) SHA256 `69874ef96c3008a3837e558bbcb3914d49dc316f004855e08195a37177184f33`.

## 9.5 운영 기준과 저장 오류 연결 완료 (2026-11-27)

운영 판정 도구는 기존 수집기가 남긴 읽기 전용 HTTP 관측과 온도·CSV·이미지 저장 검증 결과를 각각 별도 기록한 SHA256으로 확인한다. 200/500ms는 진단 참고값으로 유지한다. `sfl-approved-persistence-budget-v1` 기준은 동일한 빌드와 세 저장 경로의 설정 지문, 활성 기능 및 지원 계약이 확인된 관측에만 적용한다. 기준 누락·비활성·빌드 불명·계약 불일치에서는 운영 성능을 `NOT_EVALUATED`로 남긴다. HTTP 오류, 필수 저장 접수 거절, 해시가 일치하지 않는 파일은 실패로 표시한다. CSV 접수 거절을 통합 실패에 연결했고, 온도·이미지의 거절은 출력 파일이 빠져도 확인 가능한 추적으로 판독한다.

로컬 HTTP 수집기의 실제 출력까지 읽은 계약·회귀 75개, 실제 임시 저장과 재생 장비를 사용한 CSV·온도 시험 4개, Ruff와 `git diff --check`가 exit 0이었다. 실제 CSV 메타데이터를 바꾼 시험에서 운영 기준을 넣지 않아도 통합 결과가 `FAIL`인 것을 확인했다. NAS 기록 32개의 SHA256을 대조했다. 구성요소 범위 시험으로 출시 판정은 `HOLD`다. 현재 후보는 운영 기준 승인 전 상태다. 원래 1.0.32 승인 자료와 과거 판정을 보존했다. [실행 명령·원시 로그·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_5_OPERATING_CONTRACT_20261127_R2/verified-records.json) SHA256 `b31e515c6b3d42ed30b36102c02c1715f002bb657badbd355b24ce9617034683`.

Task Master 9.5와 U06을 완료하고 U08 첫 단계 10.1을 시작했다. 17개 시험의 기대 결과별 기존 근거와 새 검증에서 남은 조건을 대조한다.

## 10.1 명세 17개의 증거 대응표 완료 (2026-11-27)

r4의 RV 9개·RR 4개·FR 4개의 입력·기대 결과, 17개 구현 정책 항목, 실제 실행 증거와 아직 확인하지 않은 경계를 대조했다. 보관 목록 10개 및 중복을 제거한 기존 NAS 파일 611개의 SHA256이 일치했다. 현재 파일과 SHA256이 다른 이전 소스 14개를 표시해 해당 결과는 당시 경계의 증거로만 사용한다. RR-T04와 FR-T04의 화면 시험은 한 번만 센다. 통합 명세별 남은 부분은 10.2에서 검증한다. 검산기 최초 실행의 구문 오류 기록과 수정한 결과를 보존했고, 최종 검산 exit 0과 `git diff --check` exit 0을 확인했다. [17개 대응표](http-persistence-spec-evidence-preanalysis-20261126.report.md#101-현재-증거-대응-2026-11-27) · [최종 문서·원시 검산과 SHA256](Z:/SmartFactory_v2_next/verification/20261127/U08_10_1_EVIDENCE_MAP_20261127_R2/verified-records.json) SHA256 `872d8d9327ad733c7561172e0b7f03288e99d3cccb73c0ca66350f01a4e3d991`.

## 10.2 RV09 추적 한도 자료를 현재 판독기로 대조 (2026-11-27)

게시 실패와 범위 한도를 함께 시험한 기존 NAS 조각 7개를 읽었다. 생산 4,097건·제외 2,049건·거절 2,048건·미분류 0건이 유지됐다. 상세는 `INCOMPLETE`고 확인된 거절이 있는 현재 통합 결과는 `FAIL`과 exit 1이다. 검산 명령은 예상 판정과 입력 파일의 SHA256 불변을 확인해 exit 0이었다. 새 판독 자료 9개의 NAS SHA256도 대조했다. 같은 장애 구간에서 온도가 계속 갱신되는 검증은 아직 남아 있어 RV09 전체를 통과로 표시하지 않았다. [현재 판독 명령과 원문 해시](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV09_READBACK_20261127_R1/verified-records.json) SHA256 `db60d110a4f4cff4c32125c14cb7bc3cf2376148abbf18a2fdfe948f5590e0b3`.

## 10.2 RV09·RV03 격리 시나리오 검증 완료 (2026-11-27)

**RV09.** 실제 CSV 추적 게시에 파일 교체 오류를 주입하고, 온도 장비 응답을 재생하면서 원래 0.5초 온도 loop와 `/health`를 실행했다. `PERSISTENCE_BLOCKED` 상태에서 조회한 네 온도 관측의 ID와 시각이 차례로 바뀌었고, 두 관측은 상세 기록 한도를 초과한 뒤에도 `fresh`였다. 관측 간격은 493.745ms, 533.138ms, 474.423ms였다. 이번 실행의 CSV 생산 4,097건 중 제외 2,048건·거절 2,049건·미분류 0건을 확인했다. 확정된 상세 4,096개는 ID 1–4,096에 대응하고 생략된 ID 4,097의 상태는 집계 범위로 기록한다. 독립 판독은 온도 fact 11행을 `VERIFIED`로 대조했고, CSV 상세를 `INCOMPLETE`로 유지하면서 확인된 거절의 통합 판정을 `FAIL`로 표시했다. 첫 실행은 시험 입력의 NaN이 생성 시 정규화돼 정상 접수됐다. 입력값을 접수 직전에 설정한 두 번째 실행에서 장애와 한도 초과를 재현했다.

**RV03.** 하나의 접수 ID에서 v1 행 1개가 확정된 상태로 v2 쓰기만 실패했다. 해당 시점의 전체 확정은 0건이고 v2는 복구 대기 1건이었다. v2 재시도 후 두 파일은 각각 한 행이며 v1 SHA256은 재시도 전과 일치했다. 독립 판독기는 두 행을 원래 접수 ID에 연결했다. 종료와 통합 결과에 원래 v2 쓰기 실패 1건이 유지됐다.

두 격리 시나리오의 시험·독립 검산, 온도·추적 회귀 52개, CSV 회귀 5개, Ruff 및 `git diff --check`는 exit 0이었다. 의도한 저장 오류의 통합 결과는 두 사례 모두 exit 1이다. NAS 기록 66개의 SHA256을 대조했다. 17개 중 RV09·RV03 두 개를 판정했고 10.2는 15개 시나리오의 보완을 계속한다. [실행기·원시 추적·판독 결과·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV09_RV03_20261127_R1/verified-records.json) SHA256 `5b261af07a7e83f07e831369fafabeed5783e66081c68407b303060edb945961`.

## 10.2 RV05 데이터 저장 이후 증거 게시 실패 검증 (2026-11-27)

개발 PC의 격리 CSV 작성기에서 실제 행을 쓴 뒤 추적 조각 게시를 실패시켰다. v1 단독 복구, v1·v2 복구, v1·v2 미복구에서 기존 CSV 바이트가 유지됐고 중복 행은 0이었다. 정상 종료에 실패한 세 실행의 증거 대기 건수는 각각 0·0·2건이었다. 독립 검증기는 실제 CSV와 추적을 읽어 게시 증거 2·4·0행을 확인하고 세 사례 모두 CSV를 `INCOMPLETE`로 판정했다.

CSV 회귀 5개와 하위 사례 7개, 세 조건의 격리 시험·독립 검산, Ruff 및 `git diff --check`는 exit 0이었다. 의도한 증거 실패 자료에 대한 각 독립 검증기 판정은 exit 1이었다. NAS 기록 48개의 SHA256을 검산했다. 17개 중 3개를 검증했으며 10.2는 계속 진행한다. [실행기·원시 CSV·추적·검산 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV05_20261127_R1/verified-records.json) SHA256 `d6d6a6c1e83b2eca55286515f813601ad3ca40b670da0310804868e5243986e2`.

## 10.2 RV04 접수 후 저장 설정 변경 검증 (2026-11-27)

기존 경로의 v1 작성기를 잠시 대기시키고 자동 저장을 끈 뒤 새 경로와 v2 계약으로 다시 켰다. 기존에 접수한 두 건은 v1 원래 위치에 기록됐고 자동 저장이 꺼진 동안 들어온 한 건만 제외됐다. 이후 접수한 한 건은 새 v2 파일에 기록됐다. 독립 검산에서 3행의 위치·설정 세대·원본 바이트가 모두 일치했다. CSV·메타데이터·정상 종료는 `VERIFIED`였고 종료 시 미저장 0건이었다. 통합 검증기에는 CSV 증거만 제공했으므로 전체 판정은 `INCOMPLETE`와 exit 1이었다.

격리 시험, 독립 검산, CSV 회귀 5개와 하위 사례 5개, Ruff 및 `git diff --check`는 exit 0이었다. 첫 회귀 명령은 격리 설정 경로가 잘려 자동 검토에서 실행 전에 거부됐다. 설정 경로와 임시 폴더를 검사하도록 고친 뒤 회귀와 읽기 전용 검산을 마쳤다. NAS 기록 36개의 SHA256을 대조했다. 17개 중 4개를 검증했으며 13개는 보완 중이다. [실행기·두 저장 경로의 CSV·추적·검산 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV04_20261127_R1/verified-records.json) SHA256 `0e61a5f3c487d0fd7609a82f7464ce3dea5a607cf5f8d92144678fa342950561`.

## 10.2 RV06 온도 유효 시간 이후 재시도 검증 (2026-11-27)

쓰기 전 오류로 파일을 닫았다가 다시 열면, 재시도 행은 새 핸들이 저장했지만 추적은 닫힌 기존 범위를 가리켰다. 수정 전 격리 시험에서 기존 범위는 바이트 2,263에서 닫혔고 716바이트 행이 같은 위치부터 새 범위에 기록됐다. 독립 검증기는 행 바이트를 확인하면서 범위 불일치를 검출했다. 처음 시험에서 쓰기 직전에 래퍼를 바꿔 범위 식별자가 누락된 계측 오류가 있었다. 같은 핸들을 처음부터 열고 닫게 바꾼 재현에서 실제 잘못된 범위 연결을 확인했다. [재시도 구현](../../backend/FacilityData/repository.py#L4261) · [회귀 시험](../../backend/tests/test_csv_logger_service.py#L8287)

원래 파일의 동일성과 행의 부재가 확인된 경우 재시도 행을 현재 열린 핸들의 범위에 연결하도록 수정했다. 파일에 원래 바이트가 남아 있으면 기존 범위를 유지한다. 두 조건에서 최초 쓰기 시도는 관측 뒤 약 1.156초, 재시도는 약 3.812–3.813초였다. 시험의 유효 시간 기준은 3초였다. 최초 행·CSV 순번·시각과 공정 판정은 동일했고 후속 비교 행은 `stale`로 기록됐다. 각 실행은 중복 0, 종료 시 미저장 0이었다. 독립 검증기의 행 바이트와 파일 범위는 `VERIFIED`였고, 의도한 저장 실패로 종료와 최종 메타데이터는 미확정이다. 통합 CSV는 `FAIL`, 검증기는 exit 1을 유지했다. 재검산에서 Windows 시계의 0ms와 이미 쓴 행에 대한 추가 직렬화를 허용하되 원래 바이트와 중복 금지 검사는 유지했다.

단일 작성기·한 행·최대 한 번의 재시도를 대상으로 한 `CsvRetryFileExtent`는 TLC 3조건 88상태에서 오류가 없었고 지정 경로 8개에 도달했다. 의도적으로 넣은 결함 7개를 모두 탐지했다. 이전 범위 고정을 복원한 모델은 실제 오류와 같은 반례를 냈다. [모델과 검산 범위](../../tla/README.md#검증-대상과-범위)

수정 후 격리 시험·독립 검산, 집중 회귀 17개와 하위 사례 72개, Ruff와 `git diff --check`는 exit 0이었다. 전체 모듈 회귀는 285개 통과·실패 6개·exit 1이었다. 메타데이터 예약량 두 시험과 예외 객체 수명 네 하위 사례는 수정 전후 모두 실패했다. 예외 객체 수명은 pytest의 로그 보관을 끈 집중 실행에서 통과했다. Mypy 타입 오류 4개도 수정 전과 동일해 11.2에 남겼다. NAS 파일 168개의 SHA256을 대조했다. 10.2는 17개 중 5개 검증, 12개 보완이다. [수정 전·후 원시 자료와 보관 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV06_20261127_R1/verified-records.json) SHA256 `d265a56ecbb590c14ff64ccd17d2855392e633e90eaf08b3b5bb1f501227b6bd`.

## 메타데이터 회귀 및 프로젝트 타입 검사 수정 (2026-11-27)

CSV 메타데이터 읽기 오류 로그에 원래 예외 객체가 들어가면 수신 핸들러가 `JSONDecodeError.doc`를 메모리 예약의 반환 이후에도 보관할 수 있었다. 갱신과 억제 경로에서 메시지 문자열을 먼저 만들도록 변경했다. 강화한 회귀는 로그 레코드를 유지하는 핸들러와 운영 방식의 `QueueHandler`에서 같은 문구를 확인한다. 객체가 메모리 반환 전에 해제되는지도 대조한다. 수정 전 소스에 강화한 회귀를 실행하자 하위 사례 4개가 실패했고, 수정 소스의 기본 pytest 로그 설정에서는 모두 통과했다. 예약량 시험 2개는 기존 설정 식별 작업 공간 4,096바이트가 빠져 있어 추가했다. 관련 검사는 기존 64MiB와 사전 읽기·파싱 조건을 그대로 검증했다.

저장 가용성에 쓰는 기한과 샘플 목록의 유무를 타입 검사에 명시했고, 이미지 마감에서 이미 확인한 종료 ID를 `str`로 좁혔다. 기존 가용성·정상 종료·저장 인계의 순서는 유지하며, 실제 예외 객체의 보유 여부는 Python 수명 시험으로 확인했다. 4개 모듈 회귀는 299개·하위 사례 658개·exit 0이었다. 실패했던 집중 시험 3개·하위 사례 4개와 기본 Mypy 14파일, 변경 대상 Ruff 및 `git diff --check`도 exit 0이었다. 최종 전체 검사와 원래 전체 모델은 11.2에서 판정한다. [수정·재검사 자료](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV07_AND_REGRESSION_REPAIR_20261127_R1/verified-records.json)

## 10.2 RV07 이미지 장애와 화면 요청 없는 자동 복구 검증 (2026-11-27)

합성 센서와 격리 저장기에서 JPEG 쓰기·목적지 점검에 오류를 넣었다. JPEG 목적지만 차단됐고 실제 이미지 응답은 원래 캐시 바이트로 HTTP 200을 반환했다. 차단 중 새 장비 요청은 0건이었다. 실패 주입을 해제한 뒤 화면 요청 횟수가 그대로인 상태에서 원래 취득 1건을 저장했고, 가용성은 `NORMAL`로 돌아왔다. 저장 실패 시각과 재시도 오류는 남았다. 같은 시험의 이미지 기록 파일을 변경하자 폴더 점검 성공이 반복돼도 수동 복구·저장 차단을 유지했고, 변경된 파일을 덮어쓰지 않았다.

초기 실행의 잘못된 이미지 설정 키를 바로잡았다. 이후 격리 시험·독립 검산·이미지 회귀 8개·Ruff 모두 exit 0이었다. 독립 파일 검증은 원본 JPEG와 기록 1행이 일치해 exit 0, 변경된 기록은 exit 1이었다. 원본 실패 이력이 동일한 JPEG 해시와 취득 ID에 연결되는지 대조했다. NAS 보관본 60개의 SHA256을 확인했다. 10.2는 17개 중 6개 검증, 11개 보완이다. [원시 JPEG·기록·격리 시험·회귀 자료](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV07_AND_REGRESSION_REPAIR_20261127_R1/verified-records.json) SHA256 `73f301baa972aad5cddeb1bb6d1873c1e13cda225f4d25ada3d91c6d37b9f2a1`.

## 10.2 RV08 요청 간격과 FR-T03 센서 전환 검증 (2026-11-27)

**RV08.** 합성 센서와 제어한 단조 시계로 실제 ASGI 응답과 저장 압력 모니터를 확인했다. 250ms 이미지 간격에서 187.5ms 남은 대기와 10ms 온도 우선 대기를 각각 기록했다. 두 대기의 장치 잠금은 풀려 있었고, 요청 순서는 이미지·온도·온도·이미지였다. 동일 이미지의 HTTP 요청 두 건은 새 장비 요청 하나를 공유했다. 차단 중 원래 시각·30초 나이·억제 사유를 가진 캐시는 HTTP 200, 캐시가 없으면 `storage_pressure` 503을 반환했다. 신규 dispatch와 센서 실패는 0건이었다. 격리 시험·독립 검산·회귀 12개·Ruff는 exit 0이었고 검증 파일 19개의 SHA256을 대조했다. 수치는 시험에서 제어한 값이다. [RV08 요청 순서와 HTTP 원시 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV08_20261127_R1/verified-records.json) SHA256 `a1b5e9007a908253f102a77e8ee09985e92eadbfc7b213ecc3a7641c9e4ad0a3`.

**FR-T03.** 같은 센서 A의 캐시는 62.5ms와 30초 경과 시 원래 취득 시각·이미지·출처를 유지했다. 센서 B로 바꾼 경우 A 캐시가 유효할 때, 만료됐을 때, A 요청이 완료 전일 때와 완료 후에 B의 HTTP 503 응답 5건을 확인했다. B 대상 장비 발송·저장 접수·이전 A 이미지 반환은 모두 0건이었다. 전환 전에 발송한 A 요청 두 건의 JPEG는 모두 A 출처 해시로 저장됐다. 독립 검산과 실제 파일 검사에서 기록 2행·JPEG 2장·중복 0건을 확인했다. 최종 관련 회귀 13개·격리 시험·독립 검산·Ruff와 `git diff --check`는 exit 0이었다. NAS 파일 29개의 SHA256을 대조했다. FR-T02의 진단 종결과 복원 통합 시나리오는 남아 있다. 10.2는 17개 중 8개 검증, 9개 보완이다. [FR-T03 응답·JPEG·CSV 원시 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_FR_T03_20261127_R1/verified-records.json) SHA256 `747cbd3e5bade83d25703a8b497871fbf7d0e1096645fb4d609ec05606342eb7`.

## 10.2 FR-T01 이미지 저장 시작·자동 복구 검증 (2026-11-27)

외부 연결 없이 격리된 센서에서 시작했다. 이미지 저장 담당 한 곳이 화면 요청 전에 실제 JPEG와 기록 경로를 점검했다. 첫 JPEG 점검을 대기시킨 동안 상태는 미확인이었고 온도 두 건을 추가로 수신했다. 이후 권한 오류가 차단으로 게시됐고, 오류 주입을 해제하자 새 이미지 요청 없이 사용 가능으로 돌아왔다. 일곱 상태에서 `/api/spot/config`와 `/health`는 각각 일곱 번 HTTP 200을 반환했다. 저장을 다시 켜거나 경로를 바꿨을 때 같은 담당이 새 설정 세대로 점검했다. 저장을 끈 두 검증 구간에서 해당 경로 점검은 0건이었다. 센서 온도 요청 19건과 추적의 종료 순번이 일치했고 이미지 요청·저장 접수는 모두 0건이었다. 온도 저장은 이번 시험에서 꺼 두었다.

첫 실행은 공통 파일 함수를 쓰는 추적 기록의 점검까지 이미지 저장 점검에 합산해 실패했다. 실제 이미지 목적지만 구분해 재실행했고 제품 코드는 바꾸지 않았다. 격리 시험·독립 검산·회귀 9개·Ruff와 `git diff --check`는 exit 0이었다. 최초 기록을 포함해 NAS 파일 63개의 SHA256을 대조했다. 10.2는 17개 중 9개 검증, 8개 보완이다. [계측 원문·독립 검산·회귀 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_FR_T01_20261127_R2/verified-records.json) SHA256 `a5c53e8b9e3926d91b002f18de04aaef1d6d75d9da165e9255fa9cffe969435c`.

## 10.2 FR-T02 센서 발송 차단·진단 기록 복원 검증 (2026-11-27)

격리 HTTP 센서와 실제 압력 모니터에서 정상 대기, 잠금 대기 중 차단, 발송 후 차단을 한 번의 서비스 실행으로 대조했다. 차단된 이미지 공유 요청과 첫 진단의 센서 호출은 0건이었다. 스냅샷과 실시간 화면은 모두 `storage_pressure` HTTP 503을 받았고 각각 3초와 1초 뒤 재확인하도록 응답했다. 먼저 발송한 JPEG는 원래 내용으로 HTTP 200을 반환했다. 진단 일부 응답은 원래 값으로 표시됐고, 이미 발송된 요청에 별도로 주입한 응답 시간 초과는 통신 실패로 기록됐다. 차단된 이후 나머지 진단 항목은 추가 접수하지 않았다.

루프백 센서의 HTTP 호출 14건과 발송 기록을 대조했다. 진단 기록을 닫았다가 다시 열어 요청 13건과 이벤트 36건을 확인했다. 진단의 미발송 억제 3건, 응답 시간 초과 1건, 미종결 0건이었다. 제어한 시계에서 이미지 간격 대기 187.5ms와 온도 우선 대기 10ms 두 건은 모두 장치 잠금을 풀고 수행했다. 일반 대기 중 저장 차단·센서 오류는 0건이었다. 이 수치는 시험 시계에서 확인한 동작이다.

앞선 두 실행은 서로 다른 화면의 재확인 간격을 같다고 본 시험 조건과 실제 앱 형식에 맞지 않는 서비스 ID 때문에 실패했다. 시험만 고쳐 격리 실행·독립 검산·회귀 12개와 하위 사례 2개·Ruff·`git diff --check`에서 exit 0을 확인했다. 앞선 실패를 포함한 NAS 파일 35개의 SHA256을 대조했다. 10.2는 17개 중 10개 검증, 7개 보완이다. [원시 요청·진단 기록·검산 결과](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_FR_T02_20261127_R3/verified-records.json) SHA256 `39e70c70142fab57233fc95a99d2c2088a3b1254ebd0411b7f9f45414ae3c582`.

## 10.2 RR-T04·FR-T04 화면 자동 회복과 종료 통합 검증 (2026-11-27)

개발 PC의 설치된 Chrome에서 실제 카메라 컴포넌트와 화면 로직을 로컬 API에 연결했다. 화면과 API의 주소를 분리해 CORS 헤더를 확인했다. 캐시가 없는 저장 차단 503 다섯 건에서 재확인 헤더가 없거나 잘못되면 1초, 유효값 2는 2초였다. 센서 신규 호출은 0건이었다. 제어한 브라우저 시계 6.05초 뒤 압력이 해제된 상태에서 화면이 자동 복구됐으며, 기존 일반 통신 오류 3회 재시도 한도는 500·1,000·2,000ms에서 끝났다.

일반 재시도 두 번 뒤 캐시 JPEG의 실제 표시 완료 전달을 재확인 두 간격 넘게 늦췄다. 이전 이미지 콜백으로 화면이 바뀌지 않았고 현재 이미지 표시를 완료해도 재시도는 2회, 압력 재확인 타이머는 한 개였다. 현재 이미지 표시 오류는 직전 화면을 복원하고 일반 재시도 하나로 전환했다. 설정 변경으로 예정 타이머를 교체했고, 숨김과 종료 직전에 지연시킨 응답 두 건을 마감했다. 숨김 중 추가 요청은 없었고 복귀 시 정상 갱신을 재개했다. 종료 후 타이머와 살아 있는 이미지 주소 0개, 시험 전체에서 생성·해제한 이미지 주소 각각 7개였다.

첫 실행은 브라우저 내부 이미지 주소 7개를 외부 요청으로 잘못 집계했다. 계측 범위를 수정한 뒤 실제 화면, 독립 검산, 프런트 회귀 51개, 백엔드 회귀 6개, `node --check`와 `git diff --check`가 exit 0이었다. 수치는 격리 환경의 가상 시계와 제어한 저장 상태에서 확인했다. NAS 파일 43개의 SHA256을 대조했다. 두 명세를 하나의 통합 실행으로 집계했고 10.2는 17개 중 12개 검증, 5개 보완이다. [공통 시험·화면 캡처·검산 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_SCREEN_T04_20261127_R2/verified-records.json) SHA256 `e4db9c7ab1c62cabd176b28459a784c42dd715b296c902777d8e1580d38c5757`.

## 10.2 RR-T01 저장 기한 유지와 계속 수집 중 정상 복귀 검증 (2026-11-27)

개발 PC의 격리 온도 센서와 실제 추적 작성기에서 수집 간격 0.5초·3초와 제어기 대비 시작 위상 0.25초·0.75초를 조합했다. 네 조건에서 HTTP로 수신한 온도 51건의 시각·순번·값이 게시된 추적 파일과 일치했다. 제어 시각을 고정한 실험이다. 복귀 때 이어지는 주기 증거는 별도 시험 자료를 함께 넣었다.

정상 상태는 60% 점유와 기한을 1.5초 지난 지연에서 유지됐다. 첫 증거의 원래 1초 저장 기한 전에는 해당 파일을 게시하지 않았다. 게시 오류를 조건마다 두 번 넣고 새 온도 관측을 계속했다. 최초 기한과 파일 SHA256이 유지됐고, 재시도는 최초 시도 기준 1초와 3초에만 실행됐다. 회복 후 60% 점유에서 압력 상태를 유지했고, 정상 확인 두 번 뒤 기한을 1.5초 지나자 횟수를 초기화했다. 이후 대기 기록이 있는 채로 세 번 연속 확인한 뒤 정상으로 돌아왔다. 마지막 대기 기록은 0건이었고 게시 실패 8건은 이력에 남았다.

격리 실행·독립 검산·회귀 40개와 하위 사례 73개·Ruff·`git diff --check`는 exit 0이었다. NAS 파일 80개의 SHA256을 대조했다. 10.2는 17개 중 13개 검증, 4개 보완이다. CSV 배치 쓰기 장애의 합산 예산은 RV01의 별도 조건이다. [시각표·게시 추적·검산 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RR_T01_20261127_R1/verified-records.json) SHA256 `1d12bc1238be6614f880a6c444e5139008f20c930e5e1eb9b68f24afa97379bb`.

## 10.2 RV01 반복 CSV 장애와 수집 유지 검증 (2026-11-27)

배치 쓰기가 처음 실패한 뒤 원래 파일 `090101` 대신 대기 행 시각의 `090102`가 열리고 복구가 멈추는 결함을 재현했다. v1·v2 각각에서 추가 파일 생성을 확인했다. 출력별로 앞서 열었던 파일의 시각을 유지하고, 그 출력의 대기가 없거나 설정·날짜 전환 전에 기존 작업이 끝난 경우에만 파일 시각을 해제하도록 수정했다. 기존 파일 동일성·행 바이트 검증을 거친다.

격리 센서와 실제 CSV 작성기에서 쓰기 실패 3회와 추적 게시 실패 1회를 제어했다. 작업이 큐에서 빠진 뒤에도 대기 6건을 계속 계수했다. 관찰 시점의 최대 예약은 CSV 12,879,793바이트와 추적 6,858바이트였다. 건수와 바이트 한도에서 각각 1건을 거절했다. HTTP 온도는 관찰 시점마다 450.75→451.25→451.75→452.00→452.75°C로 증가했다. 최종 CSV 7행은 두 설정 세대의 접수 기록과 일치했고 미저장 잔량과 미분류 접수는 0이었다. 장애 이력이 남아 런타임 종료와 독립 CSV 검증 결과는 `INCOMPLETE`였다. 시험 건수는 6으로 낮췄고 CSV 64 MiB와 추적 2 MiB의 정책값을 사용했다. 5,000건 부하 및 메모리 최고 사용량은 이 실행의 범위 밖이다.

수정 직후 첫 계측은 정상 경로 점검에 쓰인 128바이트를 행 잔량으로 집계해 실패했다. 행과 경로 점검 예약을 따로 확인한 최종 격리 시험과 독립 검산, 회귀 273개·하위 사례 550개, Mypy 14개 소스, Ruff와 `git diff --check`가 exit 0이었다. TLC는 한 작성기·두 출력·출력별 대기 한 건에서 5개 조건·8개 도달 경로·126개 상태를 검사했다. 의도한 결함 9개를 감지했고 수정 전 파일명 오류를 여섯 상태로 재현했다. NAS 파일 149개의 SHA256을 대조했다. 10.2는 17개 중 14개 검증, 3개 보완이다. [수정 전후 결과·TLC·회귀 원문](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV01_20261127_R3/verified-records.json) SHA256 `c6efe2d6a1d1f52b4aba16cbf5ce31c172304ffd6609a624e69fbe3f103cb896`.

## 10.2 RV02 온도 대체 저장 한도와 미복구 자료 보존 (2026-11-27)

실제 온도 저장 작업자와 로컬 파일을 사용했다. 주 파일 접근 실패를 주입하고 제어 시계에서 반복 점검 세 번을 실행했다. 저장 95건이 대체 파일 19개에 66,832,913바이트를 사용했다. 파일별 4 MiB와 경로별 64 MiB 정책값을 사용했다. 이후 두 건은 메모리 큐에서 접수됐으나 디스크 저장에는 실패했고 `spool_byte_limit`로 기록됐다. 실패 전후 대체 파일 해시와 주 파일의 빈 헤더가 일치했다.

접근을 복구해 첫 회차에서 20건·49,013바이트를 읽고, 두 번째 회차에서 1MiB를 읽어 완전한 두 행만 저장했다. 마지막 일부 읽힌 행의 소비 위치는 전진하지 않았다. 읽기 계측 중 관찰한 공유 메모리 예약은 최대 14,735,278바이트로 16 MiB 안이었다. 다시 주 파일 접근을 차단하고 종료하자 73건·65,878,996바이트가 미복구 상태로 남았다. 실제 CSV 22행의 ID·내용과 종료 전후 대체 저장 파일 19개의 해시가 일치했다. 종료의 저장 완료 판정은 실패를 유지했고 메모리 대기는 0이었다.

첫 독립 검산은 대체 파일을 읽는 모든 시점에 접수 원본 예약이 0이어야 한다고 가정해 실패했다. 수집 중 읽기에는 접수 원본과 읽기 예약이 함께 남는 실제 상태를 적용해 기존 원시 자료를 재검산했다. 제품 소스는 바뀌지 않았다. 격리 실행·수정한 독립 검산·회귀 15개와 하위 사례 2개·`git diff --check`는 exit 0이었다. 파일 39개를 NAS에 보관해 SHA256을 대조했다. 10.2는 17개 중 15개 검증, 2개 보완이다. [대체 파일·CSV·시험 및 검산 원문](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV02_20261127_R1/verified-records.json) SHA256 `ecab44d47cfadb1dfa2d1c6bbb8846d1f66a547384e0f1bdece8aa18471e92b9`.

## 10.2 RR-T02·RR-T03 검증 및 완료 (2026-11-27)

**RR-T02.** 로그·JPEG·추적 폴더를 각각 차단해 다른 폴더가 열려도 전체는 차단이고, UI 요청 없이 해당 장소가 복구됨을 확인했다. 기존 CSV가 계속 열리며 즉시 점검 대상이 되면 다음 설정 세대가 13초 동안 미점검 상태로 남았다. 기한이 된 위치 중 가장 오래 확인하지 않은 위치부터 점검하도록 수정했다. 이전 행의 복구 대기를 유지하면서 새 위치를 점검했고, 날짜가 바뀐 JPEG 폴더는 별도 위치로 인식했다. 세 CSV 파일의 4행을 접수 세대별로 대조했다. 마지막 본 파일은 권한 오류로 차단을 유지했고, 폴더 점검 성공 뒤에도 오류가 남았다. 추적 위치의 현재 점검 상태와 과거 오류를 구분해, 복구 뒤 점검 성공을 게시하면서 과거 권한 오류를 보존했다.

**RR-T03.** 1MiB보다 1바이트 작은 JPEG, 1바이트 큰 JPEG, 1,500,000바이트 JPEG에 각각 JPEG 저장 전·fact 추가 저장 전 오류를 주입했다. 제어 시계에서 첫 취득은 1초·2초 간격으로 재시도했고, 성공한 뒤 후속 취득의 첫 간격은 다시 1초였다. 순간 활성 복구는 한 건이고 다음 취득은 대기했다. fact 저장을 재시도할 때는 기존 JPEG를 4KiB 버퍼로 확인해 같은 파일을 사용했다. 여섯 실행에서 접수한 JPEG 12개·fact 12행의 ID·길이·해시가 일치했고 미저장 잔량은 0이었다. RR-T03은 제품 변경 없이 확인했다.

RR-T02 실행기의 종료 인수와 Windows 경로 비교 오류를 기록하고 수정했다. 두 최종 격리 실행과 독립 검산, 관련 회귀 40개·하위 사례 48개 및 이미지 회귀 7개, Mypy 14개 소스, Ruff와 `git diff --check` 모두 exit 0이었다. TLC는 직렬 작성기·고정 경로 1–3개 조건에서 4개 구성·6개 도달 경로·86개 상태를 검사했다. 의도한 결함 6개를 탐지했고, 원래 순서에서는 새 경로가 영구히 뒤로 밀리는 반례가 나왔다. NAS 파일 126개의 SHA256을 대조했다. 10.2의 17개 명세를 모두 검증했다. RR-T04와 FR-T04는 앞서 보관한 동일 실행을 공유한다. [격리 실행·형식 검증·원문 검산 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RR_T02_T03_20261127_R1/verified-records.json) SHA256 `08085c8b5471d65e7a953b58454cd11c3a57e18e1148bc14b022569d56c23fd1`.

## 10.3 저장 상태의 시계 식별자 전달 수정 (2026-11-27)

RR-T02 원시 응답에서 확인한 서버의 시계 식별자를 화면 변환기에 전달했다. 기존 변환기가 두 구분자를 거절해 점검·최근 성공 시각, 단계 기한·초과 시간이 함께 비어 버리는 실패를 재현했다. 서버가 생성하는 PID 두 개와 32자리 16진수 형식을 인식하도록 수정했다. 기존 안전 문자 식별값은 계속 읽고 원본 파일 경로가 섞이면 식별자와 시각을 비워 둔다. 서버 저장 정책과 기록 스키마는 바꾸지 않았다.

수정 후 첫 회귀 실행은 작업 디렉터리가 저장소 루트라 화면 시험에서 CSS를 찾지 못했다. 프런트 디렉터리에서 다시 실행해 API 변환·상태 헤더·상태 폴링 114개, 백엔드 압력·현장 판정기 회귀 33개·하위 사례 28개, TypeScript·ESLint·`git diff --check` 모두 exit 0을 확인했다. NAS 파일 17개의 SHA256을 대조했다. **10.3 진행 중**이며 API 원문·화면·독립 검증기의 통합 판정, 민감정보 경계, 기존 FAIL·INCOMPLETE 증거 보존을 최종 대조해야 한다. [최초 실패·수정·회귀 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_3_CLOCK_DOMAIN_20261127_R1/verified-records.json) SHA256 `e03e0318cf4848eef5bad5ea7a4d7ee3b5761de2acfb171b876cf882ba9e7c8e`.

## 10.3 API·화면·독립 판독 대조 완료 (2026-11-27)

격리된 실제 CSV·이미지 작업자와 같은 모니터 표본에서 18개 시점의 `/health`·`/api/spot/config` 응답 36개를 대조했다. 로그·JPEG·추적 장애, 날짜와 설정 변경, 이전 세대 복구 대기, 원래 본 파일의 접근 실패 상태가 두 API에 일치했다. 합성 장비 주소·비밀번호·쿼리 토큰·저장 절대경로 노출은 0건이었다. 실제 JPEG 한 건의 기록에는 주소의 해시와 상대 경로만 남았다. 원시 응답을 기존 프런트의 변환기와 실제 헤더 구성요소에 넣어 JSDOM에서 10개 경우를 확인했다. 복구 뒤 현재 경로는 가용이며 과거 실패가 계속 표시됐다. 기존 버전 형식에 상태 필드가 없으면 미확인으로 표시됐다. 진단 기록의 복원 회귀 2개도 통과했다.

같은 실행의 CSV 4행을 독립 판독했다. 기록된 쓰기 실패에 따라 통합 `FAIL`·exit 1을 확인했고, 상세 CSV 판정은 `INCOMPLETE`였다. 과거 14개 사례를 현재 판독기로 재검사해 검증 1·미완료 7·실패 6을 확인했다. 13개는 원래 판정과 일치했다. RV09는 확인된 거절 2,048건에 대한 통합 `FAIL`과 상세 `INCOMPLETE`를 함께 확인했다. 기존 원시 파일과 판정 파일 59개의 SHA256이 그대로였고, 그중 NAS 보관본 25개를 다시 대조했다.

첫 격리 실행의 설정 이름 오류, 과거 결과의 새 계약 필드와 RV09 통합 판정을 동일하게 가정한 초기 검산 오류를 기록했다. 최종 API·화면·과거 판독 대조와 독립 검산의 exit는 모두 0이다. NAS 파일 296개의 SHA256을 대조했다. 다음 11.1은 수정한 온도 시험과 F01을 포함한 전체 `health`, 11.2는 전체 모델과 독립 도구 검증이다. [통합 검증과 과거 원문 보존 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_3_INTEGRATED_20261127_R2/verified-records.json) SHA256 `5abc79b4840690b57cd3c612c2bc48a1d57f0628ed38675fc228f67360c098d0`.

## 11.1 온도 시험 작업자 정비 및 전체 health 시작 (2026-11-27)

온도 시험이 별도 `facts.csv`를 만들어 실제 온도 저장 작업자와 갈라지는 실패를 재현했다. 기존 경로 비교와 종료 절차를 사용하도록 시험을 정비했다. 시계 역행·전진·자정·요청 지연·중단 시험에서 실제 생성 작업자가 하나이고, 종료 뒤 쓰기·접수 스레드가 모두 내려갔음을 확인했다. 집중 `unittest` 6개가 exit 0이었다. 제품 저장 동작은 변경하지 않았다.

기존 F01의 1,303,015바이트와 SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`를 대조했다. 해당 자료의 환경변수를 넣은 `npm run health`를 실행했다. 시작 시점 검사 입력 1,054개를 SHA256으로 고정했고, 최종 구성별 결과와 종료 코드는 검산 후 연결한다. [현재 원시 로그](../../.tmp/SFL_U08_11_1_HEALTH_20261127_R1/health.log)

## 11.1 첫 전체 health 실패 보존 및 집중 재검사 (2026-11-27)

F01을 포함한 첫 `npm run health`는 9개 구성 중 첫 7개를 통과했다. 8번째 백엔드 회귀는 **1,683개·1,060.312초·실패 8건·skip 0·exit 1**이었다. 마지막 QA 자체검사는 이 명령에서 실행되지 않았고, 별도 실행에서 6개·exit 0이었다. 검사 시작과 종료 시 입력 1,054개의 SHA256과 F01 해시가 일치했다. [전체 원시 로그와 보존 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_HEALTH_20261127_R1/verified-records.json) SHA256 `924f357bb960fb014f0c965af090da94b9d7a3d9a61ed2c5d4762fd85e6a949b`.

이미지 초기화 재시도 시험에서 작업자 교체가 끝나도 초기 실패 이력이 남는 것을 확인했다. 시험은 종료 판정이 실패이고 실제 작업자와 미저장 잔량은 정리됐음을 확인한다. 이미지 시험에서 생성한 온도 및 이미지 기록 작업자의 참조를 각 시험 범위로 제한했다. 이 변경 뒤 이미지 시험 바로 다음에 실행한 제어 종료 시험이 통과했다. 온도 통합 시험이 실제 운영 저장의 `write_fact_detailed`를 가로채도록 고쳤다. 정상·복구 두 실행에서 12개 작업 스레드의 종료와 프로세스 종료 코드 0을 확인했다. 두 수정 모두 시험에만 반영했다.

첫 집중 실행은 10개 중 제어 종료·온도 복구 2개 실패였고, 수정 뒤 같은 10개가 **37.343초·skip 0·exit 0**이었다. 첫 전체 검사에서만 실패한 진단 CSV 3건, 지연된 sidecar 1건, F01 1건은 첫 집중 실행에서도 통과했다. 전체 실행에서 발생했던 실패는 유지하며 재검사 대상에 포함했다. Ruff·변경 diff 검사는 exit 0이었다. [집중 실패와 수정 결과](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_TARGETED_20261127_R2/verified-records.json) SHA256 `6992b5b222350baa6416ba19e9bb4e74de4464e92974b05ab935768c346386dd`.

F01을 포함한 두 번째 전체 `health` 실행을 시작했다. 변경된 시험을 포함한 입력 1,054개의 시작 해시를 기록했다. **11.1 진행 중**이며 9개 구성의 실제 종료와 입력 재대조가 완료 조건이다. [두 번째 전체 검사 로그](../../.tmp/SFL_U08_11_1_HEALTH_20261127_R3/health.log)

## 11.1 두 번째 전체 health 종료와 CSV 종료 실패 재현 (2026-11-27)

두 번째 `npm run health`의 백엔드는 **1,683개·1,056.916초·실패 5건·skip 0·exit 1**이었다. 이미지 초기화 재시도, 제어 종료, 온도 복구 종료의 이전 실패 3건은 이번 전체 실패 목록에서 사라졌다. 진단 CSV 기록과 기존 형식 전환 3건, 이전 세대 sidecar 마감 1건, F01 종료 1건은 반복됐다. 다섯 건 모두 CSV 종료가 성공해야 하는 상황에서 `stop()`이 false를 반환했다. 마지막 QA 자체검사는 이 명령에서 실행되지 않았다.

시작·종료 입력 1,054개의 SHA256이 일치했다. 같은 unittest 탐색 경로에서 F01이 1,683개 시험에 포함되고 skip 조건이 해제됐음을 확인했으며, 전체 실행의 F01은 CSV 종료 단언에서 실패했다. 관련 파일 18개를 NAS에 보관해 원본과 SHA256을 대조했다. [두 번째 전체 검사 원문·F01·실패 목록·검산](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_HEALTH_20261127_R3/verified-records.json) SHA256 `10f35fcc38e6c5d10f1b34ce39facdcc63ffc9306336cc511733d2c898209544`.

실패한 CSV 종료 호출의 상태를 기록하는 격리 재현기를 준비했다. 단계 5 온도 검증부터의 후반 순서 43개는 전부 통과했다. 전체에서만 반복된 실패를 좁히기 위해 앞선 이미지 시험부터 같은 순서를 추가하고 있다. **11.1 진행 중**이며 전체 검증 합격과 11.2 착수는 대기한다.

## 11.1 CSV 종료 시험에 남던 이미지 시험 기록 수정 (2026-11-27)

앞선 이미지 시험부터 236개를 전체 검사와 같은 순서로 실행해 CSV 종료의 5건을 모두 재현했다. 전체 실행의 시스템 로그와 순서 재현에서 이미지 최종 기록의 미정리 판정이 CSV 종료 실패로 이어졌다. 이미지 보존 시험 하나만 먼저 실행하자 임시 위치의 이미지 저장 기록이 0개에서 1개로 남았고, 그 직후 정상 CSV 종료 시험이 실패했다.

이미지 보존 시험의 작업자 준비에서 이미지 저장 요약을 시험별로 격리했다. 동일한 두 시험에서 기존 기록 0개가 그대로 유지되고 CSV 종료가 성공했다. 같은 순서 236개는 **59.317초·실패 0·skip 0·exit 0**이었다. Ruff와 diff 검사도 exit 0이었다. 제품의 저장과 마감 기준은 변경하지 않았다. [재현·수정·원래 시험 바이트와 SHA256](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_CSV_ORDER_20261127_R1/verified-records.json) SHA256 `af05392633acb01d37f4fc66bb098594bdc426eb5ba918da367f92e7ee94b9d9`.

수정된 시험과 F01을 포함해 전체 `health`를 다시 실행했다. **11.1 진행 중**이며 9개 구성의 종료 코드, 검사 입력 및 F01 실행 결과의 최종 대조가 남아 있다. [세 번째 전체 검사 로그](../../.tmp/SFL_U08_11_1_HEALTH_20261127_R4/health.log)

## 11.1 진행 중인 CSV 위치 점검과 저장 비활성 시험 동기화 (2026-11-27)

세 번째 전체 `health`는 첫 7개 구성을 통과했다. 백엔드 1,683개는 **1,050.896초·실패 1건·skip 0·exit 1**이었다. 이전 CSV 종료 실패 5건은 반복되지 않았다. F01은 실제 마지막 단언까지 실행돼 온도 기록 3행과 CSV 마감 완료를 확인했다. 두 시각 값이 Windows의 같은 시계 눈금에 찍혀 첫 판독이 거절했으며, CSV 확인 전 작업자 해제가 금지된 Event 단언을 대조해 판독을 바로잡았다. 검사 시작과 종료 시 1,054개 입력 SHA256이 일치했다. 마지막 QA 자체검사는 이 실행에서 도달하지 않았다. [세 번째 전체 검사와 F01 원문](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_HEALTH_20261127_R4/verified-records.json) SHA256 `688958673ae43a225edcfce58401630a43853819e2a4e6ea0cc79feb0a1d38e6`.

새 실패는 자동 저장을 끈 직후 진행 중인 디렉터리 점검의 표시가 사라져야 한다고 기대했다. 같은 동작을 재현해 새 CSV 세대의 진행 중 점검, 작업 공간 128바이트, 미저장 이벤트 0건을 확인했다. 시험이 실제 두 번째 점검에서 저장을 끄도록 맞추고, 점검 진행 중에는 같은 세대 표시가 남으며 완료 뒤에는 목록과 작업 공간이 비는 것을 확인한다. 수정 시험 5회와 관련 시험 5개, Ruff와 diff 검사 모두 exit 0이었다. [재현·수정·집중 시험](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_CSV_PROBE_20261127_R1/verified-records.json) SHA256 `07026cef7b42ecd3f210f402fa2e3fd42d0b36c02ee432a803b4a1ed8cd661ec`.

F01을 포함해 네 번째 전체 `health`를 시작했다. **11.1 진행 중**이며 11.2 실제 재개는 이 실행의 결과 및 현재 소스 대응 확인 이후 진행한다. [현재 전체 검사 로그](../../.tmp/SFL_U08_11_1_HEALTH_20261127_R5/health.log)

## 11.1 이미지 저장 실패 후 재시도 중 위치 점검 복구 (2026-11-27)

네 번째 전체 `health`는 첫 7개 구성을 통과했다. 백엔드 **1,683개·1,058.671초·실패 1건·skip 0·exit 1**이었다. CSV 위치 점검 시험과 F01은 통과했고, 마지막 QA 자체검사는 이 실행에서 도달하지 않았다. 검사 전후 입력 1,054개가 일치했다. [네 번째 전체 검사와 F01](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_HEALTH_20261127_R5/verified-records.json) SHA256 `67f808a7072af88c0318f0dd5340fe8be943f2c303536d960f0da39d385411ba`.

성공한 저장 위치 점검 직후 JPEG 저장이 실패하는 순서를 고정해 같은 문제를 재현했다. 재시도할 이미지가 남으면 작업자가 유휴 상태에 들어가지 않아 점검이 중단됐고, 실제 저장 오류가 반복되는 동안 이전 ‘저장 가능’ 판정이 유지됐다. 재시도 대기 중에는 해당 작업의 원래 저장 위치와 세대가 현재 소유자에 일치할 때 점검한다. 이어서 기존 복구 일정대로 저장을 다시 시도한다.

동일 재현 시험과 관련 회귀를 합쳐 5개가 **33.638초·skip 0·exit 0**이었다. Ruff 및 diff 검사도 exit 0이었다. 점검 시작 조건의 한정 모델에서 고유 상태 2,088개를 확인했고, 세대 확인을 제거한 변형은 의도한 불변식 위반으로 exit 12였다. 이 모델은 단일 시점의 점검 조건을 평가한다. 실제 파일 I/O, 잠금 사이 경쟁과 11.2의 전체 모델은 별도다. [수정 소스·회귀·한정 형식 검사](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_IMAGE_PROBE_20261127_R1/verified-records.json) SHA256 `548ef1e24c69ef0bd818bb960ea4f1659d387d6d1f6f783c40d0e24fb709c538`.

21:07 KST에 수정 소스와 F01을 포함한 다섯 번째 `health`를 시작했다. **11.1 진행 중**이며 구성별 종료, F01 및 입력 해시 재대조가 남았다. [현재 전체 검사 로그](../../.tmp/SFL_U08_11_1_HEALTH_20261127_R6/health.log)

## 11.1 이미지 재시도 중 점검 메모리와 반환 검증 (2026-11-27)

다섯 번째 `health`에서 R5의 이미지 복구 시험과 F01은 통과했다. 백엔드 **1,683개·1,048.359초·실패 1건·skip 0·exit 1**이었다. 마지막 QA 자체검사는 이 실행에서 도달하지 않았다. 시작·종료의 입력 1,054개 SHA256이 일치했다. [전체 실행과 F01](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_HEALTH_20261127_R6/verified-records.json) SHA256 `a9ebfe23782a8e93f0714dce66e7942634bf1f627e05cacc7f8df52095d50e72`.

실패는 원래 이미지의 디코딩 예약만 예상한 시험에서 발생했다. 재시도 중 실제 위치 점검을 잠시 유지하자 차이 **128바이트**가 다시 나왔다. 원래 이미지의 예약과 위치 점검의 별도 예약이 모두 집계되고, 복구와 작업자 종료 뒤 총 예약·디코딩 예약·작업 공간이 각각 0바이트가 되는지 시험에 반영했다. 변경 범위는 시험 코드다. 이미지 종료 모듈 **68개·15.302초·skip 0·exit 0**, Ruff와 diff 검사도 exit 0이었다. [재현과 반환 확인](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_IMAGE_RESERVATION_20261127_R1/verified-records.json) SHA256 `40e3b5239ad0417b123954870063055d6da5d3ea3de64ffcf8f99415eb0eb3ab`.

여섯 번째 `health`를 시작했다. R6과 비교한 시작 입력에서 이미지 종료 시험 파일 하나만 달랐고 F01 원본은 동일했다. **11.1 진행 중**이며 11.2는 대기 상태다. [현재 전체 검사 로그](../../.tmp/SFL_U08_11_1_HEALTH_20261127_R7/health.log)

## 11.1 전체 검사 통과 및 11.2 독립 검사 착수 (2026-11-27)

`npm run health`의 9개 구성이 모두 exit 0이었다. 백엔드 **1,683개·1,047.809초·실패 0·건너뜀 0**에 F01이 포함됐다. F01에서 온도 자료의 기존 파일 검사를 보류하는 동안 CSV가 기록됐고, 이후 작업자와 CSV의 종료까지 확인했다. 입력 1,054개의 시작·종료 SHA256이 같았다. 기준 커밋 `6814593a52de015229c46fc7559663f99a4042f7` 및 검증한 작업 트리의 해시를 기록했고 NAS 파일 21개의 해시를 읽어 대조했다. [전체 실행·소스·F01](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_HEALTH_20261127_R7/verified-records.json) SHA256 `7282e3899f7082a8c3d46f0ec1315f00449cc7da2a2e9bde58ae931f63ce4ce3`.

Task Master에서 11.1만 완료로 처리했다. 선행 조건을 조회한 뒤 11.2를 진행 상태로 전환했고 현재 집계는 **완료 39·진행 1·대기 5**다. 검증한 작업 트리와 최종 커밋의 결합은 후속 단계에서 확인한다.

11.2의 첫 HTTP 실행은 `unittest` 전용 시험을 pytest로 수집해 설정 오류 12건이 나왔다. 현장 판정 pytest와 HTTP 수집기의 기존 `unittest` 실행을 분리한 뒤 **43개와 34개**가 각각 exit 0이었다. 첫 모델 판독 시험은 원래 해시로 고정했던 소스가 현재와 다르다는 이유로 판독을 거절했다. 동일 시험 클래스가 pytest에서 중복 수집됐으며, 격리 시험에 SHA256이 일치하는 과거 소스 32개를 연결하자 **162개·건너뜀 0·exit 0**이었다. 변경한 경로 연결은 격리된 모의 시험에만 사용했다. 실제 전체 모델과 최종 소스의 대응, Windows·Linux 독립 판독 및 나머지 도구의 검증은 진행 중이다. [독립 검사 오류와 교정 로그](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_FIRST_TOOL_TESTS_20261127_R1/verified-records.json) SHA256 `ca176642ab071fa5d002a23d09f4ac3db79f78dfea9bb0a1c3c69f1f57de971c`.

## 11.2 Windows·Ubuntu 독립 검사와 탐색 상태 대조 (2026-11-27)

Windows의 메모리 관찰기 12개와 파일 목록·디스크 보호 검사 11개, Ubuntu의 기존 완료 기록 연결과 잘못된 영수증 거절 시험 5개가 각각 exit 0이었다. 명령과 사용한 소스는 11.1의 검사 입력에 대조했다. Ubuntu 시험 5개는 기존 완료 조건을 읽고 어긋난 계약을 거절하는 범위다. `direct5`의 최종 Windows·Ubuntu 판독은 남아 있다.

원래 소스와 작은 `direct1` 설정을 고정해 탐색 상태를 묶는 후보를 비교했다. 두 탐색 모두 16개 불변식과 2개 시간 속성을 검사하고 대기열 0·exit 0으로 끝났다. 고유 상태는 **5,916개에서 1,002개로 83.1% 감소**했다. 실제 그래프에서 유지해야 할 상태 1,002개와 이름이 있는 전이 2,369개가 전수 일치했고, 전이 하나를 누락시킨 대조는 거절했다. 후보에서 호출자 공정성과 소유자 종료를 하나씩 빠뜨린 두 실행은 해당 시간 속성 위반으로 각각 exit 13이었다.

Lean 4.34.1에서 일회성 기록을 생략할 때 공정성이 이어지기 위한 일반 조건과 활성 조건의 함의 방향을 뒤집으면 성립하지 않는 반례를 확인했다. 초기 실행은 기본 도구 버전 설정이 없어 exit 1이었고, 설치된 지정 버전에서 전개 오류를 바로잡은 뒤 exit 0이었다. 이 증명과 그래프 판독의 적용 범위는 작은 조건과 명시된 공정성 전제다. 원래 `direct5` 전체에 대한 동등성과 현재 제품 소스·커밋 결합은 미검증이다. 원시 그래프·로그와 시험 증거 51개의 SHA256을 NAS에서 대조했다. [원래·후보 그래프 및 Windows·Ubuntu 검사](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_OBSERVER_GRAPH_AND_TOOLS_20261127_R1/verified-records.json) SHA256 `da4350edd844089d50fa72ba0284ced4575a5ea84c99b2cc964dcaa9751b8311`.

64비트 Windows PowerShell에서 실제 자식 명령의 종료 코드 0과 23을 관찰기가 그대로 기록했고, 두 관찰기와 실행기가 각각 exit 0으로 끝났다. 원래 저장점 실행기의 읽기 전용 검사는 보관된 실행기를 대조한 뒤 `temperature_production_trace.py` 해시 차이에서 exit 1이었다. Java 실행과 새 실행 폴더 생성은 발생하지 않았다. 실제 제품 소스와 원래 모델의 결합을 확인한 뒤에 이 실행 경로를 사용할 수 있다. [PowerShell 관찰과 저장점 보호 검사](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_NATIVE_CHECKS_20261127_R1/verified-records.json) SHA256 `c8c23d23ed9abd33c31623d5a90076f494fc23d25c0c876ee9caa7c40dbdf78d`.

## 11.2 추적 공간 경계와 원래 모델의 상태 참조 대조 (2026-11-27)

Windows에서 보관 자료 재검산 도구 90개와 체크포인트 순서 검사 7개가 각각 exit 0이었다. 원래 후보 판독 도구 시험 42개 중 현재 작업 트리에서는 1개가 소스 해시 차이에서 먼저 중단됐다. 보관 시점 소스 32개의 해시를 원래 목록과 전수 대조하고 시험의 읽기 경로만 그 사본으로 바꿔 실행하자 42개 모두 건너뜀 없이 exit 0이었다. 실제 작업 트리의 거절 결과도 보존했다. 두 조건 완료를 요구하는 보호된 Linux 판정은 실행하지 않았다.

원래 `direct5`의 소스·설정·구문 트리를 해시에 고정하고 추적 상태 참조 98곳을 분류했다. 생략 후보의 두 일회성 동작 외에 다음 상태 및 공정성 정의의 변경이 없는지 확인했다. 전체 추적 레코드를 새 조건으로 읽게 만든 구문 트리는 거절했다. 이 검사는 후보가 원래 모델의 어떤 규칙을 유지하는지 확인하는 근거다.

현재 온도 생산 코드와 연결한 격리 시험에서 추적 세그먼트의 남은 공간을 657바이트로 맞췄다. 설정 식별 정보를 담은 레코드의 계산 상한은 1,226바이트였다. 설정 정보가 없는 대조 입력과 여유 공간이 충분한 입력은 각각 저장 인계를 만들었다. 같은 공간에서 설정 정보를 포함한 입력은 `REJECTED_LIMIT`를 기록했고 해당 관측 1건이 계상됐으며 저장 큐 인계와 미처리 접수는 0건이었다. 시험은 포화 상태를 직접 구성하고 추적 기록 작업자를 멈춰 둔 조건이다. 운영 중 포화 상태에 도달하는지와 원래 모델이 이 거절을 같은 범위에서 포괄하는지는 미검증이다.

보관 도우미 첫 실행은 로그의 `skipped: 0` 표기를 건너뜀으로 잘못 읽어 복사 전에 중단됐다. 실제 시험 출력의 정상 요약과 건너뜀 행을 확인하도록 수정한 뒤 exit 0으로 끝났고 NAS 사본 27개의 SHA256을 대조했다. **11.2는 진행 중**이며, 원래 전체 모델의 불변식 16개·시간 속성 2개에 대한 전체 판정과 현재 제품 소스·최종 커밋 결합이 남아 있다. [원래 로그·진단 명령·NAS 검산](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_DIRECT5_SOURCE_AND_TOOLS_20261127_R1/verified-records.json) SHA256 `17530993dda0a99164b6c19ea343b159e59c5d494280397dc2566a4df3a7351b`.

## 11.2 두 작업자 검증 완료 및 전체 입력의 탐색 축소 시험 시작 (2026-11-27)

원래 `shared2`와 같은 상수에서 두 작업자가 함께 동작하는 조건을 Windows의 보호된 실행기로 순차 검사했다. 두 시험은 불변식 16개와 시간 속성 2개를 검사하고 대기열 0·Java exit 0으로 끝났다. 고유 상태는 **114,924개 → 16,674개(85.5% 감소)**, 실행 시간은 **30.27초 → 5.11초**였다. 실행기에서 자식 프로세스의 사전 소유권 할당과 종료 후 잔류 0을 확인했고 파일 169개의 SHA256을 NAS에서 대조했다. [두 작업자 원시 로그와 종료 검산](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_TWO_OWNER_OBSERVER_20261127_R1/verified-records.json) SHA256 `362561ccc221f2ca68ed9369779b404fee6df98e692f89088c1828fd3a31f07d`.

22:38 KST부터 원래 `direct5`의 입력 상수 전부와 속성 18개를 탐색 축소 후보에서 실제 검사 중이다. 22:40:04 기록에는 **고유 상태 849,828개, 대기 269,536개**와 두 번째 저장점 완료가 표시됐다. 실제 Windows Java PID와 생성 시각을 실행 초기 기록과 일치시켰다. Java 4GiB 힙, 물리 RAM·예약 여유 3GiB, 디스크 50GiB의 실행 보호선과 24시간 상한을 적용한다. 이 실행은 새 후보 모델용 독립 경로에서 시작했으며 원래 검사의 저장점을 보존한다. [현재 계산 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log) · [입력 범위와 보호선](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/scope.json).

전체 후보 결과는 실행 종료와 대기열 0, 최종 시간 속성 판독 및 자식 정리까지 확인한다. 원래 모델과의 범위 동등성, 기존 보호된 판독 및 현재 소스·최종 커밋 결합은 11.2의 완료 조건으로 남아 있다.

## 11.2 원래 모델 전이 대응과 두 환경의 종료 기록 대조 (2026-11-27)

실제 전체 후보 입력을 읽어 정상 전이 32개에서 진행을 구분하는 필드를 확인했다. 기존 구문 검사와 결합해 후보에 남은 동작의 진행 조건과 생략한 두 동작의 영향을 대조했다. Lean 4.34.1에서 상태 대응, 약한 공정성, 불변식과 두 종료 속성의 전달 조건을 검사했다. 처음 두 증명은 귀납 정의의 전개 오류로 exit 1이었다. 자연수 귀납을 명시한 결과는 exit 0이며, 정상 식별자가 외부 입력에 허용되는 변형은 해당 정리에서 exit 1이었다. 증명은 원래 동작과 상태의 대응 조건을 전제로 한다.

두 작업자 시험의 원본을 Windows와 Ubuntu에서 다시 읽었다. 고유 상태, 대기열, 최종 시간 검사, 실제 프로세스 종료와 PID·메모리 자료가 일치했다. 초기 판독기의 Windows 줄바꿈과 메모리 필드 이름 처리를 보완해 두 환경 모두 exit 0을 확인했다. 대기열 잔류, 시간 속성 검사 누락, 완료 줄 누락 변형은 각각 거절했다. 파일 31개를 NAS에 보관해 SHA256을 대조했다. [원래 동작 대응·증명·원시 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_OBSERVER_TRACE_BRIDGE_20261127_R1/verified-records.json) SHA256 `0d7da73ed0f68149457380d3477b7300313bfa71bf53e9ec5d12784e7d8de144`.

22:52:05 KST 기준 전체 후보는 고유 상태 **5,366,750개**, 대기 **1,406,432개**이며 같은 Java PID·생성 시각과 저장점 완료를 관찰했다. 원래 전체 조건과의 모델 대응 근거를 보완했으며 최종 원시 결과와 제품 소스·커밋 결합은 남아 있다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 실제 추적 용량 경계와 전체 검사 소스 재대조 (2026-11-27)

보관한 이전 온도 기록기와 현재 기록기를 같은 추적 작성기에서 격리 실행했다. 이전·현재 작성기의 레코드 준비, 추가, 게시 소스 구문은 일치했다. 게시를 잠시 보류한 상태에서 실제 온도 생산 레코드만 누적했다. 설정 식별 정보를 포함한 현재 기록기는 **1,754번째**에서 작업 공간 부족을, 이전 기록기와 현재의 설정 미첨부 대조는 **2,000번째**에서 세그먼트 한도를 기록했다. 세 경우 모두 관측의 거절을 계상했고 해당 관측을 온도 저장 큐에 인계하지 않았다. 첫 세그먼트를 직접 게시한 뒤 다음 관측의 인계를 다시 만들었다.

원시 파일에서 이전 기록기의 **999행**, 현재 설정 첨부 기록기의 **880행**, 현재 설정 미첨부 대조의 **999행**을 생산 순서와 설정 식별 유무로 대조했다. 임의 공간 채우기는 0건이다. 세 경우의 첫 5건은 모두 접수 준비가 됐다. 수치는 격리 입력의 경로와 레코드 크기에 따른 결과다. 운영 중 게시 지연의 실제 길이와 전체 모델의 현재 코드 대응은 별도 검증 범위다.

11.1에서 검증한 소스 1,054개의 SHA256을 현재 작업 트리에서 다시 읽어 모두 일치함을 확인했다. 두 검사와 NAS 보관·검산은 각각 exit 0이었고 복사한 파일 12개의 SHA256이 일치했다. 최종 커밋의 파일은 커밋 신원을 확정한 뒤 별도로 대조한다. [이전·현재 원시 추적과 소스 대조](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_SOURCE_TRACE_PRESSURE_20261127_R1/verified-records.json) SHA256 `1579bdd01da96813a0ec81b0d060e8cbcca1d24e8730ba41e355834374fde1d1`.

23:00:06 KST 기준 전체 후보는 **고유 상태 8,381,269개, 대기 2,055,027개**이며 같은 Java 프로세스와 저장점 완료를 확인했다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 현재 저장 검증기·현장 판정·대시보드 독립 검사 (2026-11-27)

개발 PC의 격리 HTTP·저장 시험에서 **21개**가 통과했다. 작업 환경 식별, 저장 판독과 HTTP 실행의 연결, 승인 체크값, 실제 요청 오류 등을 확인했다. 온도·이미지 저장 파일이 생성되기 전에 접수가 거절되거나 비활성화된 경우에도 저장 검증기의 판정이 각각 기대값 `FAIL`과 `INCOMPLETE`였다. 대시보드 API의 원본 갱신, 읽기 전용 접근, 해시·실행 범위 판정 등 **19개**도 통과했다. 두 명령은 exit 0·건너뜀 0이었다.

종료 검증의 이전 자료에서 `persistence_audit_inputs.py`와 `persistence_validation.py` 두 파일의 해시가 현재와 달랐다. 원본 입력을 그대로 읽고 현행 도구로 7개 사례를 새 폴더에 검증했다. 정상 세대 전환과 수정된 늦은 이미지 마감은 `VERIFIED`, 이전 세대 미저장·원래 늦은 마감·파일 해시 불일치·다른 실행은 `FAIL`, 필요한 파일 해시 누락은 `INCOMPLETE`였다. 입력 해시와 각 판정 세부 상태는 이전 사본과 일치했고 검증 실행기는 exit 0이었다. 관측 서버나 운영 자료에 연결하지 않았다.

수행에 사용한 소스는 11.1 해시와 일치했고 NAS 사본 70개를 SHA256으로 대조했다. 이 실행에 포함된 도구의 명령과 판정 근거를 연결했다. 다른 변경 검증 도구의 최종 대상과 전체 모델 판정은 진행 항목으로 남는다. [독립 시험·종료 자료·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_CURRENT_STORAGE_TOOLS_20261127_R1/verified-records.json) SHA256 `328aaae50c2d43306f20db7a5d1c32ca963e2faf421d8957c962dce2e66b317e`.

23:07:07 KST 기준 전체 후보의 고유 상태는 **10,955,089개**, 탐색 대기는 **2,573,467개**였다. 같은 Java 프로세스와 최신 저장점 완료를 확인했다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 검증 도구 목록 보완과 브라우저 독립 시험 (2026-11-27)

Git에서 계획 시작 전, 로컬 `master`, 현재 `HEAD`와의 차이 및 미추적 파일을 함께 조사했다. 이전 Python·PowerShell 후보 314개의 경로·해시·변경 분류가 일치했고, Node·Java 도구 48개, 대시보드 HTML 1개, 형식 모델 및 시험 입력 285개를 추가로 식별했다. **총 648개는 출처와 범위 검토를 위한 후보**다. 설치 구성의 QA 입력 3개는 변경 목록 밖에 있어 별도로 실제 소스와 R7 해시, 설치 예정 경로를 대조했다. 실제 설치본 파일 대조는 11.3 이후다.

영상 표시 측정 도구 5개 묶음을 격리 브라우저에서 순서대로 실행해 **35개 통과·건너뜀 0·exit 0**을 확인했다. 대시보드 브라우저 시험도 exit 0이었다. 작업 11.2 연결, 5초 갱신, 상세 펼침 유지, 화면 폭 1,540px·390px, 503 후 복구, 작업 원본 해시 불변을 확인했다. 시험 시점의 증거 요약 카드는 `unavailable`이었고, 최신 NAS 근거는 수행 기록의 직접 링크에서 확인할 수 있다. 파일 20개의 NAS 사본 SHA256이 일치했다. [변경 범위·설치 QA 입력·브라우저 시험](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_EXPANDED_TOOL_SCOPE_20261127_R1/verified-records.json) SHA256 `43b86c221dce7fdd4360f90939815d665bfa9f58439767095b2601a365f23ee9`.

23:15:07 KST 기준 전체 후보는 고유 상태 **13,816,732개**, 대기 **3,144,439개**였다. 같은 실행의 프로세스와 저장점 완료를 확인했다. 도구의 최종 반영 범위와 전체 시험 결과·최종 소스 결합은 남아 있다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 추적 중인 검증 파일의 시험 대조와 저장점 확인 (2026-11-27)

현재 `HEAD` 대비 수정된 추적 검증 파일 9개를 실제 Git 변경 목록과 대조했다. 필드 판정 파일 4개는 앞서 실행한 43개 시험, 대시보드 파일 4개는 API 19개와 브라우저 시험에 연결했다. 이미지 검증기에는 현재 바이트로 시험 11개를 실행해 모두 통과·exit 0을 확인했다. 잘린 이미지, 같은 이름의 대소문자 차이와 중복, 내용 변경, 원본 행·설정 세대 결합을 포함했다. 9개의 실제 소스 SHA256이 각 명령의 입력 및 11.1 해시와 일치했다. 이 대조는 미추적 파일 또는 이전 브랜치에서 들어온 모든 도구의 최종 반영 판정을 대신하지 않는다.

23:19:08 KST 저장점에서는 대기열, 변수, 8개 상태 분할, 두 시간 검사의 그래프 등 메타데이터 파일 **13개**를 읽고, 읽기 전후에 바뀌지 않았는지 대조했다. 현재 입력과 실행 명령의 SHA256을 결합했다. 기존 계산과 저장점은 유지했고 실제 복원은 실행하지 않았다. 저장점 뒤에 남는 상태 본문과 그래프 전체를 별도로 판독한 결과는 없다. 이미지 시험과 NAS 보관 검산 모두 exit 0이었으며 파일 8개의 SHA256을 확인했다. [추적 파일 시험 대응과 저장점 원문](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_TRACKED_TOOLS_AND_CHECKPOINT_20261127_R1/verified-records.json) SHA256 `2359d3807c439b2ccf1baaed7fdd9c8fd13acc49bf5fe9afb67a7770e71298b2`.

23:21:08 KST 기준 같은 계산은 고유 상태 **16,023,517개**, 대기 **3,537,883개**까지 진행했다. 전체 후보의 종료 결과와 현행 소스·최종 커밋의 결합은 남아 있다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 설치 구성의 QA 스크립트와 기존 NAS 소스 재사용 검산 (2026-11-27)

미추적 후보 297개의 현재 해시를 확인하고 11월 27일자 U04·U06·U08 검산 목록 78개에서 실제 보관 파일을 읽었다. 소스 19개가 경로와 SHA256으로 연결됐다. 실행 도구 6개와 형식 검증 입력 13개다. 기존 NAS 사본을 재사용하고 대응 목록만 남겼다. 이 날짜의 목록에서 일치 사본을 확인하지 못한 278개는 최종 반영과 관련한 검토 대상으로 남는다.

설치 구성의 이미지 확인 스크립트를 실제 Windows PowerShell에서 개발 PC loopback 응답으로 실행했다. 정상 JPEG·응답 헤더는 exit 0, 라이브 이미지의 `no-store` 누락과 관찰 중 HTTP 503은 각각 exit 1과 해당 차단 사유를 기록했다. 응답 완료 후 대기의 하한 250ms를 읽어 대조했다. 나머지 설치 QA 입력 2개는 11.1의 정상 번들·파일 변조 자체시험과 현재 소스 해시를 연결했다. 도구 원본을 격리 조건에서 확인한 결과이며 설치본 내부 파일·실장비 검증은 후속 단계다. 파일 18개의 NAS 사본 SHA256이 일치했다. [기존 사본 대응과 실행 원문](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_PACKAGE_QA_AND_ARCHIVE_REUSE_20261127_R1/verified-records.json) SHA256 `404b161c5fae3f3a1fd3b4741f94abb2edaa66d6f92eee6d23fcd21405723bb1`.

현재 빌드 스크립트는 실행 폴더의 `frontend/dist`와 `dist`를 정리하고 Git `HEAD`를 빌드 신원으로 기록한다. 따라서 11.3은 최종 소스·커밋의 대조가 끝난 뒤 격리된 체크아웃에서 실행할 경로로 준비한다. 현재 기존 작업 폴더의 산출물에는 접근해 변경하지 않았다.

23:28:09 KST 기준 전체 후보는 고유 상태 **18,549,322개**, 대기 **3,944,995개**이며 동일한 실행과 그 시각의 저장점 완료를 확인했다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 검증 소스와 현재 Git 커밋 대조 (2026-11-27)

11.1 R7에서 검사한 파일 1,054개를 현재 작업 폴더에서 SHA256으로 다시 확인했다. 모두 일치했다. Git HEAD `6814593a52de015229c46fc7559663f99a4042f7`의 파일 바이트를 읽어 대조하니 완전 일치 267개, 줄바꿈만 다른 파일 463개, 내용이 다른 파일 50개, 커밋에 없는 파일 274개였다. 별도로 `git diff`와 인덱스를 읽어 내용 차이 50개와 미포함 274개를 확인했다. 두 검사 모두 exit 0이었다. 이 커밋에는 검증한 온도·이미지 저장과 저장소 변경이 포함돼 있지 않아 최종 설치본의 소스 신원으로 사용할 수 없다. 기존 11.1 NAS 기록을 재사용했으며 새 기록 5개의 사본 SHA256을 확인했다. [파일별 소스 대조와 재검산 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_FINAL_SOURCE_PRECHECK_20261127_R1/verified-records.json) SHA256 `af3b20f2e3338af2cb58fe2f2b1b8066c6c278f9aff124c55c9886a5ca785d18`.

PyInstaller 명세는 빌드 전 깨끗한 Git 작업 폴더를 요구하고, 완료 후 같은 커밋인지 다시 검사한다. 이 기존 검사를 개발 PC의 실제 Git으로 호출했다. 현재 작업 폴더는 거절됐고 새로 만든 격리 시험 저장소의 깨끗한 커밋은 접수됐다. 격리 시험에서 추적 파일 수정, 깨끗한 다른 커밋으로 변경, 미추적 파일 추가도 모두 거절됐다. **5개 조건·exit 0** 및 R7 소스 두 파일의 SHA256 일치를 확인했다. 실행기와 결과 등 4개 사본은 NAS에서 재검산했다. [빌드 출처 검사 원문](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_BUILD_PROVENANCE_20261127_R1/verified-records.json) SHA256 `115cbc7e4739def5786c6749385b4f56a8349c815f0f64b096eec7d8c6d266a7`.

최종 소스와 커밋을 연결할 때는 검사에 사용한 경로, 소스 바이트, 새 체크아웃에 실제로 놓이는 파일 바이트를 대조한다. 11.3은 그 소스를 격리 체크아웃에서 빌드하고 실제 설치본과 연결한다. 이번에는 설치본을 생성하지 않았다.

23:36:10 KST 저장점 기준 전체 검사는 고유 상태 **21,335,025개**, 탐색 대기 **4,435,114개**다. 같은 프로세스가 진행 중이며 최종 결과 판정과 현행 제품 소스에 대한 적용 범위 검산이 남아 있다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 온도 추적 공간 부족 시 접수 거절과 회복 검증 (2026-11-27)

기존 온도 모델의 `Produce`는 큐의 여유와 파일 소유자의 상태로 준비 여부를 정한다. 실제 수집기는 추적 기록을 먼저 확보하므로, 큐가 비어 있어도 추적 공간이 부족하면 저장 접수 전에 해당 관측을 거절할 수 있다. 이전 시험은 기록기에서만 이 경계를 확인했다. 이번 격리 재생은 F01 응답을 실제 드라이버에 전달하고, 앞선 항목의 저장 결과를 시험용으로 설정해 추적 기록기를 일시 대기시켰다. 장비·운영 서버에는 연결하지 않았다.

기록기는 1,731번째 입력에서 `trace_workspace_full`을 반환했다. 드라이버의 1,732번째 관측도 `temperature_trace_capacity`로 거절됐다. 화면에 제공하는 최신 관측 번호는 1,732로 갱신됐고, 저장 큐에 위임한 건수와 CSV 본문 추가는 0건이었다. 기록을 발행해 공간이 확보된 다음 1,733번째 관측이 한 번만 저장됐다. 원시 추적 4개에서 거절된 두 번호와 최종 집계를 확인했고 CSV 행 하나를 직접 대조했다. 종료 증거와 저장은 마감됐으며, 거절 이력에 따라 정상 저장 종료 판정은 거절됐다. 실제 수집 코드 시험과 독립 판독은 exit 0이다.

별도의 작은 TLA+ 모형에 같은 접수 전 거절을 추가했다. 관측 2개와 소유자 1개 조건에서 원본 20,596개, 보조 모형 27,830개 상태를 끝까지 탐색했다. 원래 불변식 16개와 `DrainTerminates`, `CallerReturns`를 모두 검사했고 각 exit 0, 대기열 0을 확인했다. 첫 관측 거절 후 두 번째가 저장되고 닫히는 상태에 도달했다. 거절된 항목을 잘못 큐에 넣는 변이는 `PayloadOwnership` 위반으로 검출됐다. 도달성·변이 검사의 의도된 종료 코드는 각각 12다. 두 소유자 보조 시험의 최초 50초 제한과 드라이버 시험의 환경·판독 수정 전 기록도 보존했다.

이 보조 검사는 추적 공간 부족의 실제 동작과 작은 상태 범위를 연결한다. 운영 중 해당 한계에 도달하는지, 원래 `direct5`의 전체 조건을 현행 코드에 적용할 수 있는지는 개별 완료 조건으로 남아 있다. 새 증거 40개를 NAS에 보관하고 SHA256을 대조했다. 기존 원본 모델과 R7 소스 목록은 검산한 사본을 재사용했다. [드라이버·보조 모델 원시 자료와 SHA256](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_TEMPERATURE_EARLY_TRACE_REFUSAL_20261127_R1/verified-records.json) SHA256 `9276819c743b59ef152bca3a4245818c085347fb2bb1828ba17e912f2071665a`.

23:47:11 KST 저장점에서 원래 전체 검사는 고유 상태 **24,982,209개**, 탐색 대기 **4,975,340개**였다. 같은 실행의 PID와 시작 시각이 일치했다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 온도 CSV의 설정 기록 추가와 이전 임시 저장 복구 대조 (2026-11-27)

이전 전체 검증에 사용한 온도 CSV 작성기의 해시를 확인해 현재 코드와 함께 격리 실행했다. 현재 작성기·기록기·설정 증거 생성 코드의 SHA256은 11.1 R7에 일치했다. 중복 확인, 실제 추가 기록, 임시 저장 판독과 복구를 포함한 함수 7개의 구문 트리가 같았다. 두 작성기에 같은 관측을 넣어 비교하니 55열 중 설정 해시를 추가한 `evidence_provenance_json`만 달랐다. 기존 진단 근거는 유지됐고 설정 확인값이 없거나 수치가 유효하지 않은 경우 기존 행과 일치했다.

이전 작성기와 현재 작성기가 각각 남긴 임시 저장 행을 현재 코드로 복구했다. 두 경우 모두 55열 값이 각 원본과 같았고 복구를 한 번 더 호출해도 행은 한 개였다. 같은 식별자의 이전 CSV 행에 새 설정 해시를 포함한 내용으로 다시 쓰는 경우 `fact_content_conflict`와 `UNCERTAIN`이 기록됐다. 이전 CSV의 SHA256과 행 수는 그대로였으며 충돌한 새 내용은 확인용 임시 저장에 남았다. 실제 운영 버전 전환이나 이전 실행의 소유권을 가진 임시 파일 전체의 복구를 검증한 사례는 아니다.

작성기 시험·원시 데이터 독립 대조·NAS 재검산은 exit 0이었다. 독립 판독 첫 실행의 열 수 상수 오류는 실제 CSV의 55열을 읽어 정정했다. 파일 12개의 SHA256을 두 도구로 대조했다. [이전·현재 작성기 시험과 원시 CSV·임시 저장 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_TEMPERATURE_SPOOL_DELTA_20261127_R1/verified-records.json) SHA256 `f82bf7b3e5e8e8ce920ef4b83f38e33eaee659c21378ecdf6618c59819731b6f`.

23:54:11 KST 저장점 기준 전체 검사는 고유 상태 **27,268,521개**, 탐색 대기 **5,337,370개**이며 같은 Java 프로세스가 진행 중이다. 전체 판정과 최종 소스·커밋의 연결은 진행 항목으로 남는다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 윈도우 빌드 입력과 잠금 의존성 대조 (2026-11-28)

실제 PyInstaller 명세의 데이터 폴더, Vite 입력·공개 파일, Electron 파일 목록과 설치 QA 리소스를 읽어 명시적 소스 654개의 SHA256을 대조했다. 11.1 목록에 없던 `frontend/index.html`, 공개 자산 7개, 속성·무시 파일 3개도 별도로 확인했다. 프런트·백엔드·Electron 소스의 버전은 모두 1.0.32였다. 이 목록의 범위는 빌드 구성에 명시된 파일과 복사 폴더다. 최종 checkout이나 빌드가 만든 의존 관계 전체를 확인한 결과는 아니다.

설치된 PyInstaller 6.20.0의 파일 수집 함수로 `scripts` 폴더를 읽으니 727개를 복사 후보로 찾았다. Git 추적 347개, Git에서 제외되지 않은 미추적 파일 269개, Git이 무시하는 로컬 파일 111개다. 로컬 111개는 캐시 109개와 Python 파일 2개였다. 독립 Git 목록과 실제 디렉터리 대조도 같은 결과였다. 최종 빌드에서는 검증된 커밋의 격리 checkout을 사용하고, 포장 전에 복사 범위를 그 checkout의 소스와 대조한다. 현재 폴더에서 패키징은 실행하지 않았다.

기존 개발 가상환경의 `pip check`와 `requirements-build.txt`의 설치 없는 해석은 exit 0이었다. 그러나 윈도우 배포 잠금 파일의 44개 버전 중 **9개가 개발 가상환경과 달랐다**. FastAPI, Uvicorn, Playwright 등이 포함된다. 최종 검증에서는 기존 환경을 재사용하기 전에 잠금 버전으로 격리된 검증 환경을 확인한다. 초기 Git 조회의 `-z` 인수 배치를 수정한 기록과 최종 결과 14개를 NAS에 보관하고 SHA256을 검산했다. [빌드 입력·의존성 대조와 SHA256](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_EFFECTIVE_BUILD_INPUTS_20261128_R1/verified-records.json) SHA256 `eab81836d59a145d18b31ae1ae8c6f9e6fc93fb1b0dda050e3dc6e5b397b0f0c`.

00:02:12 KST 저장점 기준 전체 검사는 고유 상태 **29,858,417개**, 탐색 대기 **5,654,169개**이며 자정 이후에도 같은 프로세스로 진행됐다. [현재 TLC 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 배포 잠금 환경 준비 및 백엔드 재검증 시작 (2026-11-28)

윈도우 배포 잠금 파일과 SHA256이 일치하는 휠 44개를 별도 준비 폴더에 받았다. 네트워크 없이 격리 가상환경에 설치하고 44개의 이름·버전·휠 SHA256을 다시 확인했다. `pip check`는 exit 0이었다. 독립 휠 판독의 최초 시도는 패키지 내부에 포함된 보조 메타데이터까지 세어 중단됐다. 휠 최상위의 배포 메타데이터만 읽도록 고친 뒤 exit 0이었다. 개발 환경은 그대로 사용 중이다. [검산된 휠 목록](../../.tmp/SFL_U08_11_2_LOCKED_WHEEL_PREFLIGHT_20261128_R1/wheels-sha256.json) SHA256 `ba7b2e6e78a474992340f17bae10a1e236a9ff68c70b657231dbea5c4cfd2699`.

실행 전에 R7 파일 1,054개와 F01 입력 해시가 일치함을 확인했다. 같은 Windows 잠금 환경에서 Ruff는 exit 0, mypy는 14개 소스 검사·exit 0을 기록했다. `unittest discover -s backend/tests`는 독립 실행 경로에서 00:07 KST에 시작됐고 프로세스 생성을 확인했다. 종료 요약과 재검산 후 완료 여부를 판정한다. [실행기 현재 로그](../../.tmp/SFL_U08_11_2_LOCKED_WHEEL_PREFLIGHT_20261128_R1/backend-locked-launcher.log)

## 11.2 빌드에 섞일 수 있는 미추적 스크립트의 참조 대조 (2026-11-28)

PyInstaller가 수집한 미추적 `scripts` 파일 269개(3,649,703바이트)를 현재 Git 목록과 파일별 SHA256으로 확인했다. 백엔드·Electron 소스 85개와 백엔드 시험 소스 60개에서 파일 이름과 모듈 참조를 찾았다. 제품 소스에 걸린 두 후보는 문장과 변수 이름의 일반 단어였다. 실제 설치 구성에서 명시한 QA 파일 3개는 모두 Git 추적 파일이다. 이 검사는 소스에 명시된 파일명과 모듈 참조를 다루며 동적으로 조합되는 경로는 별도 범위다.

현재 시험에서 직접 불러오는 `validate_persistence_outputs.py`, `persistence_closeout_audit.py`, `field-v1028/assess_persistence_operation.py`의 호출 지점을 확인했다. 이 도구가 가져오는 `persistence_audit_inputs.py`와 `persistence_generation_audit.py`도 확인했다. 5개는 최종 Git 소스에서 기존 검증을 실행하는 데 필요한 미추적 파일이다. 첫 스캔에서 점이 포함된 Python 모듈 이름을 놓친 조건을 수정해 다시 검사했고 exit 0이었다.

NAS의 검산 목록 155개를 다시 읽어 현재 파일과 일치하는 기존 사본 6개를 확인했다. 필요한 도구 5개 모두 기존 사본을 재사용했다. 새 참조 검토 기록 12개의 NAS SHA256도 대조했다. 나머지 파일을 이동하거나 삭제하지 않았다. 최종 Git 반영과 실제 설치본에 들어간 파일 검사는 후속 항목이다. [경로별 참조·재사용 사본·SHA256](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_SCRIPT_SCOPE_20261128_R1/verified-records.json) SHA256 `620a26aeceff7971b344099d4c7fbbb1be204ce65e558c593b1ef15eda724d87`.

00:14:16 KST 저장점 기준으로 전체 모델 검사는 고유 상태 **32,699,460개**, 탐색 대기 **6,030,248개**였다. 배포 잠금 환경의 백엔드 전체 시험도 같은 실행으로 진행 중이다. [전체 모델 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log) · [잠금 환경 백엔드 시험 로그](../../.tmp/SFL_U08_11_2_LOCKED_WHEEL_PREFLIGHT_20261128_R1/unittest.log)

## 11.2 탐색 속도 저하의 Java 메모리 원인과 저장점 확인 (2026-11-28)

00:14 전후 고유 상태 처리량이 분당 30만 안팎에서 약 2만으로 감소했다. 기존 Java의 실제 실행 신원을 확인했고, 이 실행이 만든 성능 데이터를 `jstat`으로 읽었다. 8초 샘플 모음에서 장기 객체 영역은 3,670,016KiB였고 사용률은 **최소 99.9929%**였다. 전체 가비지 컬렉션 시간 카운터는 8.533초 증가했다. 카운터 갱신은 샘플 경계에서 비동기적으로 보이므로 이를 정확한 벽시계 비율로 환산하지 않는다. 개발 PC 물리 메모리 여유는 9.09GiB였다. 이 조건의 직접 원인은 PC의 물리 메모리 고갈보다 4GiB Java 힙 내 장기 객체 영역 포화다. 객체 유형별 점유는 아직 측정하지 않았다.

실행 전용 임시 폴더를 사용하는 Java여서 기본 PID 조회와 파일 URI 조회는 읽기에 실패했다. 자식 도구의 임시 경로만 맞춰 실제 메모리 통계를 성공적으로 수집했다. 시험이 보관한 원시 기록 10개는 NAS에서 SHA256을 재검산했다. [Java 메모리·GC 원문과 저장점 판독](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LIVE_GC_AND_CHECKPOINT_20261128_R1/verified-records.json) SHA256 `141b59376cd51c7def3f50a7eebae5c36122e7875a23ee3e0bcd97c6e161a8f5`.

저장점의 두 그래프에 대해 메타데이터와 마지막 레코드 경계를 읽었다. 한 저장점에서는 분기 0의 끝을 일치시킬 수 없었고, 더 뒤의 저장점에서는 두 분기 모두 마지막 레코드 끝이 일치했다. 기존 stock TLC에서 보고된 저장 순서 문제를 고려해, 마지막 레코드 일부 대조만으로 전체 복원을 승인할 수 없다. 현재 실행을 유지하며 별도 복원 시험에서 두 그래프의 전체 저장 범위와 최종 시간 속성 결과를 확인해야 한다. 이번 자료는 읽기 전용 진단이며 실제 복원은 실행하지 않았다.

00:21:26 KST 저장점 기준으로 같은 전체 검사는 고유 상태 **32,832,753개**, 탐색 대기 **6,051,193개**였다. [전체 검사 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log)

## 11.2 작은 저장점의 힙 변경 복원과 이미지 시험 수정 검증 (2026-11-28)

동일한 후보 모델의 작은 두 항목 조건에서 진행 중 저장점을 하나 캡처했다. 기존 저장 순서 보정 클래스를 캡처에만 사용했고, `-recover`는 원래 TLC JAR로 실행했다. 두 시간 그래프의 저장 범위를 처음부터 끝까지 판독했고, 잘못된 저장 범위의 기존 음성 사례 8개는 거절됐다. 저장점 사본을 사용해 192MiB와 384MiB에서 각각 복원하니 둘 다 **1,509개 검사 상태와 대기 436개**부터 이어졌다. 모두 **16,674개 상태, 대기 0, 시간 속성 2개, exit 0**이었다. 저장점 원본 16개의 해시가 복원 전후 일치했다.

첫 시도는 계속 저장하는 시험기가 덮어쓴 작은 저장점을 생성했다. 다음 시도는 중간에 한 번만 저장하도록 했다. 이 저장점의 큐 헤더가 `lo=1, hi=0`인 이유를 원래 JAR의 판독 순서로 확인했다. 작은 큐에서 디스크 큐 구간이 비어 있는 경우이며 대기 436개는 저장됐다. 판독기에서 이 조건과 TLC의 실제 복원 로그 형식을 고치고 같은 저장점을 재사용했다. 이 결과는 힙 변경 시 작은 저장점의 호환성을 확인한 것이다. 장시간 검사 저장점 전체, 복원 후 필요한 실제 힙 크기, 기존 검사와 연결된 전체 판정은 남아 있다.

배포 환경과 개발 환경에서 이미지 일시 쓰기 오류 후 재시도 시험 하나를 각각 실행했다. 둘 다 `pending_payload_bytes`의 실제값 1,500,128과 기대값 1,500,000의 차이로 exit 1이었다. 이 필드는 보관한 JPEG와 저장 위치 점검의 독립 예약을 함께 센다. JPEG 크기를 따로 확인하고 전체가 JPEG와 작업 공간의 합인지 확인하는 테스트 수정본을 별도 폴더에서 실행했다. 두 환경 모두 각 7개·exit 0이었다. 진행 중인 전체 시험과 같은 파일을 건드리지 않도록 프로젝트의 시험 파일에는 아직 적용하지 않았다.

두 작업의 원시 자료와 중간 오류를 포함한 NAS 파일 57개의 SHA256을 재검산했다. [복원 결과·시험 재현·수정본 검증 자료](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_SMALL_RECOVERY_AND_IMAGE_RETRY_20261128_R1/verified-records.json) SHA256 `9da900991a458e44d10c8029fd441446941777d031321f80338ed04a56945c88`.

00:34:40 KST 기준 기존 전체 모델은 같은 실행에서 고유 상태 **33,060,507개**, 탐색 대기 **6,088,505개**였다. 배포 환경의 전체 백엔드 시험은 프로세스가 살아 있으나 00:23:08 이후 출력이 없었고 최종 종료 상태는 아직 없었다. [전체 모델 원시 로그](../../.tmp/SFL_U08_11_2_OBSERVER_EXEC_20261127_R1/full-direct5/observer-direct5/stdout-stderr.log) · [전체 백엔드 시험 로그](../../.tmp/SFL_U08_11_2_LOCKED_WHEEL_PREFLIGHT_20261128_R1/unittest.log)

## 11.2 대형 저장점의 그래프 내부 불일치 확인 (2026-11-28)

작은 정상 저장점 두 분기의 레코드 1,073개·1,695개를 기준으로 스트리밍 판독기를 검증했다. 자료를 1바이트씩 줄인 음성 사례 2개를 모두 검출했다. 이 판독기로 실제 저장점의 분기 0을 처음부터 끝까지 읽어 **27,012,274개 레코드**, 노드 **3,094,168,508바이트**, 위치 목록 **465,994,136바이트**의 구조와 SHA256을 확인했다.

분기 1은 끝이 아닌 내부에서 불일치했다. 위치 목록은 오프셋 1,549,254,504의 노드에 96바이트를 배정하지만, 해당 노드 헤더의 값으로 읽으려면 최소 **86,172바이트**가 필요했다. 별도 Python으로 원시 바이트를 두 번 읽어 같은 결과를 얻었다. 원래 TLC JAR의 `GraphNode.read`도 격리 복사한 이 96바이트를 거절했고 작은 정상 노드는 읽었다. 현재 큰 저장점은 이어서 사용할 수 있는 복원 입력으로 검증되지 않았다. 파일 형식 불일치를 확인했으며, 그 바이트가 만들어진 원인이나 장비 저장 결과, 모델 속성의 반례는 아직 확인하지 않았다.

다른 복원 입력으로는 이전 원래 모델의 `DrainTerminates` 저장점이 있다. 이전 실행의 7,020개 파일을 기존 NAS 증표와 대조한 기록이 있고, 저장 시 대기열은 57,350,084개였다. 해당 실행은 Windows 예약 메모리 보호선에서 복원 중 종료됐다. 그 자료는 새 후보 저장점과 다르며 이번에 실제로 다시 복원한 자료는 아니다. [이전 종료 및 파일별 검산](Z:/SmartFactory_v2_next/verification/20261127/U04_DRAIN_RESUME_COMMIT_STOP_20261127_f10f966bf4e8/verified-records.json)

배포 잠금 환경의 전체 백엔드 시험은 00:23:08부터 새 출력이 없었다. 발견 순서와 가까운 메모리 시험 5개를 격리 실행하니 exit 0이었다. 전체 실행의 정체를 그 시험들에 귀속할 근거는 없다. 원시 그래프·네이티브 판독·백엔드 별도 시험 기록 26개의 NAS SHA256을 대조했다. [원시 기록과 검산](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LIVE_GRAPH_INTERIOR_REJECT_20261128_R1/verified-records.json) SHA256 `15ee50d610931288548bf4d3d8ece81563b28ee8770b893a710d3049bbfb164c`.

## 11.2 배포 백엔드 시험의 시간 초과와 이미지 시험 수정 반영 (2026-11-28)

배포 잠금 환경의 첫 백엔드 전체 시험은 00:47:01 KST에 40분 제한으로 종료됐다. `unittest`는 exit 124, 전체 실행기는 exit 1이었다. 원래 실행의 확인된 부모·자식 프로세스가 모두 없어졌음을 확인했다. 00:23:08 이후의 출력 공백은 기록했으며, 정체 지점과 원인은 이 출력만으로 확정하지 못했다.

원래 실행이 종료된 뒤 `backend/tests/test_image_shutdown_evidence.py`의 재시도 검사를 수정했다. 보관한 JPEG의 바이트 수와, 작업 공간을 합친 전체 예약량을 각각 확인한다. 격리 시험에서 검증한 바이트와 동일한 SHA256 `fe84f69e121cd1171c96c6218fed2cc518a76bd6ed8f01c1549b5ba3876126e4`를 확인했다. 실제 변경 파일에서 관련 시험은 개발 환경 3개·배포 환경 3개 모두 exit 0, Ruff와 `git diff --check`도 exit 0이었다. 제품 구현 파일의 변경은 없었다. [종료 원문·반영 파일·회귀 검산](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_BACKEND_TIMEOUT_AND_APPLIED_TEST_20261128_R1/verified-records.json) SHA256 `2e5c4324bb29383e9552bf5001da84f6bbb2968f931678d620d1c85e650a923f`.

같은 배포 환경에서 전체 백엔드 시험을 다시 시작했다. 기존 R7 입력에서 위 시험 파일 하나만 바뀌었는지 확인하며, 1,683개 시험 이름과 지연 시 현재 Python 호출 위치를 기록한다. 결과 판정은 새 실행의 전체 로그와 종료 코드가 필요하다. [두 번째 백엔드 시험 로그](../../.tmp/SFL_U08_11_2_LOCKED_BACKEND_R2_20261128/unittest.log)

대형 모델의 현재 실행은 계속되지만 앞서 확인한 분기 1의 내부 불일치가 있어 이 실행의 저장점은 복원 판정에 쓸 수 없다. 이전 원래 모델의 보관본은 별개로 존재한다. 현재 개발 PC의 예약 메모리 여유는 35.85GiB, C: 여유는 73.29GiB였고 새 복원 인덱스까지 포함한 여유는 아직 평가하지 않았다.

## 11.2 이전 DrainTerminates 저장점 그래프 전수 판독 (2026-11-28)

이전 실행의 로컬 저장점에서 보존된 그래프를 처음부터 끝까지 읽었다. 기존 포인터 대조와 같은 **356,350,364개**를 읽고, 그래프 노드 **43,199,271,608바이트**와 포인터 **7,061,537,184바이트**의 레코드 경계·파일 길이·SHA256을 확인했다. 판독은 137.52초, exit 0이었으며 원본 파일을 변경하지 않았다. 지난 중단 후 7,020개 파일을 검산한 NAS 기록과 이번 저장점 확인 결과를 연결했다. 새 결과·실행 기록·판독 코드 6개의 NAS SHA256을 대조했다. [전수 판독과 보관 목록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_PREVIOUS_DRAIN_GRAPH_20261128_R1/verified-records.json) SHA256 `4f8217686da6f1c30f9c45019a2f7a7bf84c53a8858748cf7de62fe3b846cca3`.

저장 시 대기했던 57,350,084개는 복원 시점의 수다. 실제 탐색 재개와 종료 판정은 남아 있다. 이번 검산은 이전 `DrainTerminates` 저장점에만 적용한다. `CallerReturns`, Windows·Linux 독립 결과와 최종 소스 결합을 포함한 11.2 출시 조건은 `NOT_VERIFIED`다.

원래 복원기의 사전 검사를 현재 작업 폴더에서 실행했다. `backend/FacilityData/temperature_production_trace.py`의 해시 차이를 감지해 exit 1로 끝났고 새 탐색이 시작되지 않았다. 원래 모델에 연결된 파일 32개는 기존 사본을 다시 읽어 모두 확인했다. 그중 18개는 현재 바이트와 다르다. 이 숫자에는 정책·작업 상태·시험 파일도 포함되며, 소스의 동작이 같은지는 별도로 확인해야 한다. 사전 검사와 파일 대조 기록 4개의 NAS SHA256을 확인했다. [원래 소스와 현재 파일의 대조 목록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_PREVIOUS_DRAIN_SOURCE_20261128_R1/verified-records.json) SHA256 `fc84d55ca8cd1e69ca65b03ad729c6d30bae0567ad263569f8a206ee6bc05c43`.

같은 시점의 C: 여유는 72.97GiB였다. 기존 보호선 50GiB 위의 쓰기 여유는 약 22.97GiB이며 앞선 중단 실행의 인덱스 1,825개는 15.13GiB를 차지한다. 이 크기는 당시 중단 시점의 값이다. 메모리 실측 여유 9,080MiB는 복원 실행기의 시작 조건 10,304MiB에 못 미쳤고 별도 TLC가 진행 중이었다. E:는 이동식 FAT32였다. 이 드라이브에는 원래 43,199,271,608바이트 그래프 파일을 단일 파일로 보관할 수 없다. 이번 사전 검사에서는 경로·보호선·운영 설정을 변경하지 않았다.

## 11.2 배포 환경 백엔드 전체 시험 결과와 실패 4건의 별도 실행 (2026-11-28)

두 번째 배포 환경 실행은 01:15:08 KST에 **1,683개 실행·실패 4건·건너뜀 0·exit 1**로 끝났다. 약 25분 46초가 걸렸다. 완료 시점에 실행 입력 1,054개의 해시를 재검산했다. 실패는 CSV 혼합 문자 폭 마감, 종료 시 동료 프로세스 재확인, HTTP 본문 정체 시험의 응답 시작 확인, 온도 접수 거부 사유였다. CSV 구조화 로그에는 `csv_v2`의 순번 1에서 `csv_output_byte_limit`이 기록됐다. 원시 전체 로그와 종료 코드 등 파일 7개의 NAS SHA256을 검산했다. [전체 결과와 CSV 실패 사유](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LOCKED_BACKEND_R2_20261128/verified-records.json) SHA256 `74dd0b6a56e5618c4f444fa496812f8ee7d3e944e7d996a89b8746004fc67f32`.

같은 잠금 환경에서 CSV 시험 1개, 나머지 실패 시험 3개를 새 시험 데이터 경로에서 실행했다. 둘 다 exit 0이었다. 별도 실행에서 실패는 재현되지 않았으며 전체 실행에서 조건이 달라진 이유는 미확정이다. 전체 시험 결과는 실패로 유지하고 제품 코드나 시험의 합격 조건을 변경하지 않았다. 별도 실행 파일 5개의 NAS SHA256을 확인했다. [별도 실행의 종료 코드와 로그](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LOCKED_BACKEND_FOCUSED_20261128_R1/verified-records.json) SHA256 `d637de792fb29be5e0b599cd9a09b51d6473956c06b1912e7cabd55a34ff7323`.

## 11.2 즉시 CSV 쓰기 전 변환 임시 데이터 해제 (2026-11-28)

기존 CSV 시험 3개를 네 차례 순서대로 실행하니 혼합 폭 시험이 한 번 실패했다. 첫 행의 해시 계산이 **8,394,202바이트**를 요청했을 때 공유 예산에는 **8,106,013바이트**가 남았고, 저장 경로 점검의 예약은 0이었다. 같은 행의 성공 사례와 비교하면 즉시 쓰기 쪽에 **4,196,976바이트**가 더 남아 있었다. `CSV_FLUSH_INTERVAL_SECONDS=0`은 이 경로를 재현하는 시험 전용 설정이다. 원래 코드에서 해당 시험의 두 경우 모두 exit 1이었다.

`backend/FacilityData/repository.py`의 CSV 루프에서 출력 행을 버퍼에 연결한 뒤, 변환에만 쓴 입력과 문자열 참조를 쓰기 전에 해제한다. 저장 행과 원래 접수 자료의 예약은 계속 소유자가 관리한다. 저장 한도·CSV 포맷·내용 해시에는 변경이 없다. 동일 즉시 쓰기 시험은 수정 후 두 경우 모두 exit 0이었다. 별도 회귀 10개는 원본 행과 증거 일치, 공유 예산, 부분 쓰기 재시도, 세대 전환을 확인해 exit 0이었다. Ruff, 대상 파일 mypy, `git diff --check`도 exit 0이었다.

함께 실패한 시험은 실제 접수 완료를 기다린 뒤 두 번째 응답을 보내도록 정리했고, 종료 로그의 두 번째 판정은 제어 가능한 시각에서 검증했다. 실제 HTTP 본문 정체 시험의 시험용 응답 제한은 50ms에서 300ms로 조정했다. 본문 정체·1초 안의 실패·포트 격리·후속 요청 검사는 유지했다. 관련 시험 6개가 exit 0이었다. 제품의 HTTP와 종료 제한은 변경하지 않았다.

배포 환경의 R3 전체 시험은 동일한 R7 증거의 1,054개 경로 중 정확히 다섯 파일의 새 해시를 참조한다. 결과 판정은 실행 종료와 종료 후 소스 재검산을 기다린다. 문제를 재현한 기록과 수정본 등 새 보관 파일 21개의 SHA256을 대조했다. [실행 명령·원시 결과·수정 소스](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_CSV_RELEASE_FIX_20261128_R1/verified-records.json) SHA256 `aaf87ec694b65220e272bce90245b3532f8f30dad2f66a1d5385f2c6eccf5638`.

### 변환 임시 데이터 해제의 범위 검증

[`CsvDecodeReleaseBeforeFlush`](../../lean/Model/CsvDecodeReleaseBeforeFlush.lean)는 모델의 비음수 정수와 참조 분할 가정에서, 다음 쓰기 전 두 저장 행의 공유 값과 원본 접수 자료의 예약을 유지하고 해제된 임시 데이터 예약만 반환함을 증명했다. 한도와 정확히 일치하는 요청은 접수하고 1바이트 초과는 거부한다. Lean의 해당 파일 검사 43개 선언, 작은 모델의 초기 분할 120개와 후보 쓰기 예약 최대 12개, 의도적 오류 5개 모두 검출, 실제 Python 메서드에 합성 예약을 넣은 비교 벡터 6개 일치였다. 세 검사는 exit 0이었다. 11.2의 전체 모델 판정과 별개다.

Ubuntu에서 고정 Lean 4.34.1로 `bash <skill-dir>/scripts/lean-check.sh <repo>/lean` 전체를 실행했다. **2,183개 선언**, 미완성 증명과 추가 공리 0개, exit 0이었다. Windows 배포 환경의 백엔드 전체 시험과 TLC 전체 모델 탐색은 별개의 검사다. [전체 Lean 원시 로그와 NAS 검산](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_FULL_LEAN_20261128_R1/verified-records.json) SHA256 `45efbcda3b3bf0adf14eff09be58311e4a7b9c689e966e5528b915a4450aee8e`.

R3 전체 실행에서 처음 문제였던 즉시 쓰기 시험이 통과했다. 닫기 불확실성 시험과 부분 쓰기 재시도 시험에는 각각 실패 표시가 나왔다. 첫 시험은 격리 반복 3개가 exit 0이었고, 두 번째는 격리 세 번 중 한 번에서 20개 접수 중 파일에 처음 7행만 남아 exit 1이었다. 그때의 원시 로그는 합성 오류가 정상 종료의 마지막 쓰기 중 발생했음을 보여준다. 동일한 종료 조건을 10행으로 고정한 별도 시험은 기존 바이트와 수정본 모두에서 첫 7행 기록, 접수 10건의 최종 증거 미완료, 종료 실패를 재현했고 재현 명령은 각각 exit 0이었다. 이전 코드에도 있는 조건이며 실제 운영 자료에서 발생했다는 근거는 없다. R3의 최종 판정과 이 종료 경계의 처리 검토는 남아 있다. [모델·벡터·종료 조건 비교와 NAS 검산](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_CSV_RELEASE_MODEL_AND_CLOSEOUT_20261128_R1/verified-records.json) SHA256 `8029636eca2785499952d7c76b81688a4b4ee8a6de70d7c11130726cbef70ae5`.

## 11.2 CSV 종료 중 일시 오류의 제한된 재시도 반영 (2026-11-28)

`_flush_final_csv_batch`에서 종료 중 새로 발생한 행 쓰기 오류를 확인한다. 기존 핸들과 디스크 경로가 같은 파일이고 원본 소유 상태에 문제가 없을 때 그 핸들에서 한 번 재시도한다. 이미 쓴 행은 내용·크기·파일 식별을 다시 대조해 보존한다. 증거상 없는 행만 저장한다. 부분 기록·파일 교체·반복 오류는 해당 조건대로 중단하고 원본을 보존한다. 재시도로 기록을 모두 보존한 경우에도 원래 중단 증거와 정상 종료 실패 판정을 유지한다.

격리 시험은 CSV v1·v2 각각에서 쓰기 전 오류, 완전 기록 후 오류, 부분 기록, 반복 오류, 경로 식별 불일치를 비교했다. 기존 코드에서 고정 회귀시험은 두 경우 모두 실패했고, 후보의 10개 경계 시험은 exit 0이었다. 복구 가능한 네 경우에 **각 10행·증거 10건·잔량 0**을 확인했다. 두 파일의 작업 트리 SHA256은 검증한 후보와 일치한다. 실제 작업 트리에서 신규 시험과 이전 오류·예약 회귀 6개, Ruff, 해당 모듈의 mypy, `git diff --check`는 모두 exit 0이었다.

[`CsvFinalFlushRetry`](../../tla/CsvFinalFlushRetry.tla)는 단일 작성자, 고정된 기존 파일 앞부분, 식별·내용 대조가 가능한 모델, 반환하는 I/O를 가정한다. 3개 구성 **108개 상태**, 경계 도달 12개, 의도적 오류 7개 모두 검출, 각각 exit 0이었다. 이 결과는 한 번의 재시도와 종료 실패 유지 조건에 한정된다. 기존 전체 TLC 검사 조건은 계속 적용한다.

R3는 01:44:06부터 출력이 멈췄다. 별도 진단에서 동일 메모리 시험의 결과를 쓴 뒤 시험별 감시 타이머 취소 경계에서도 정체를 관찰했다. 감시 타이머 하나를 둔 비교 실행은 그 시험을 지나갔지만, Windows `open_files`에서 오래 대기하고 다른 시험의 Python 스레드 시작에서 재차 멈췄다. 정확히 식별한 R3와 두 격리 진단만 종료했다. R3는 강제 종료 코드 `4294967295`이며 전체 백엔드 통과 기록이 없다. R4는 단일 감시 타이머와 시험별 진행 로그를 사용해 변경 소스로 **1,684개** 시험을 시작했다. 완료·판정은 아직 확인되지 않았다. 새 검증 자료 49개의 NAS SHA256을 대조했다. [원시 실행·변경 소스·모델·보관 목록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_FINAL_CSV_RETRY_20261128_R1/verified-records.json) SHA256 `dabef5d11dc57ba175ac70fc91270b263ad1d0c699fecdb10f66696ffb01695f`.

## 11.2 TLC 메모리 점유 객체와 디스크 인덱스 대조 (2026-11-28)

현재 전체 탐색과 같은 Java 프로세스에서 클래스별 객체 크기를 한 번 읽었다. `int[]`와 `int[][]`는 합계 3,523,140,832바이트로 측정한 객체 총량의 **89.36%**였다. TLC의 상태 위치 테이블은 `int[][]`와 개별 `int[]`를 할당하며, 측정에는 다른 객체의 배열과 아직 회수되지 않은 객체도 포함된다. 따라서 배열 전체가 이 테이블에 속한다고 볼 수 없다. 측정 전후 장기 객체 영역의 사용률은 모두 약 99.99%였다. [Java 원시 자료와 도구 대조](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_OBSERVER_ALLOCATIONS_AND_R4_CRASH_20261128_R1/verified-records.json) SHA256 `fa010234551c9ca840cf073d9b4acad10d80554e227be74c740a098298c360d3`.

작은 `shared2` 조건에서 원래 TLC와 기존 디스크 인덱스 적용본을 각각 384MiB 힙으로 시험했다. 두 실행 모두 **고유 상태 16,674개, 대기 0, 시간 속성 2개, exit 0**으로 끝났다. Windows와 Ubuntu의 서로 다른 판독기로 이 설정에서 사용하는 `ObserverView`의 상태값을 대조했고 두 쪽의 33,348개 기록이 일치했다. 전체 필드를 그대로 비교한 원래 기록에서는 투영이 생략하는 필드의 대표값이 달라 비교가 실패했다. 전체 필드 비교와 투영 비교 결과를 함께 보존했다. [Windows 원시 상태와 비교 로그](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_OBSERVER_ALLOCATIONS_AND_R4_CRASH_20261128_R1/verified-records.json) · [Ubuntu 독립 판독](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_OBSERVER_LINUX_AND_CSV_FIXTURES_20261128_R1/verified-records.json) SHA256 `be07458f6e19b2143eb1cd02eba07d500c2dbeb7ecee5c7cc775dfe2398967ad`.

02:30:39 KST 같은 전체 탐색에서 고유 상태 **34,662,298개**, 탐색 대기 **6,213,014개**를 확인했다. 아직 발견하지 못한 상태 수는 이 로그에서 알 수 없다. 원래 전체 모델의 두 시간 속성과 최종 제품 소스·커밋 결합은 `NOT_VERIFIED`다.

## 11.2 배포 환경 백엔드 충돌과 CSV 시험 입력 대조 (2026-11-28)

R4는 Windows가 `python312.dll` 접근 위반 `0xC0000005`를 기록하며 종료됐다. 마지막 스택 로그가 같은 시각에 끊겼고 충돌의 직접 원인은 확정하지 못했다. R5는 프로세스 내부 스택 덤프를 제거하고 진행·실패 기록을 남기는 방식으로 배포 환경의 동일한 **1,684개** 시험을 진행한다. 02:31:41 KST에는 저장 추적 시험을 실행 중이었다. [R4 충돌 기록과 실행기](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_OBSERVER_ALLOCATIONS_AND_R4_CRASH_20261128_R1/verified-records.json) · [R5 진행 로그](../../.tmp/SFL_U08_11_2_LOCKED_BACKEND_R5_20261128/test-lifecycle.log).

R5 중 보고된 CSV 실패 두 건을 격리했다. 한 시험에서 기존 파일을 다시 열면 쓰기 호출 횟수가 초기화되어 시험용 오류가 풀렸다. 파일 위치를 기준으로 이미 준비된 파일의 행 쓰기에 계속 같은 오류를 주도록 시험을 보완했다. 다른 시험의 128바이트 차이는 저장 위치 점검의 별도 예약과 합산된 값이었다. 해당 예약을 같은 시점에 발생시킨 검사에서 기존 시험은 exit 1, 예약을 구분하는 수정 시험은 exit 0이었다. 보완한 두 시험의 세 차례 반복 6개도 exit 0이었다. 진행 중인 R5의 입력을 유지하기 위해 수정 시험은 격리 사본에 두었다. [원시 실패·개별 재현·수정본과 NAS 대조 21개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_OBSERVER_LINUX_AND_CSV_FIXTURES_20261128_R1/verified-records.json) SHA256 `be07458f6e19b2143eb1cd02eba07d500c2dbeb7ecee5c7cc775dfe2398967ad`.

R5의 이미지 응답 시험에서는 예상된 온도 메타데이터 경고와 다른 CSV 경고가 같은 로거에 들어와 경고 전체 건수 검사가 실패했다. 격리 HTTP 요청에 두 경고를 함께 발생시키니 기존 시험은 exit 1이었다. 이미지 경고 문구의 횟수와 오류 유형을 대조하는 수정 시험은 exit 0이었다. 격리 시험의 첫 시도는 Windows 종료 증거 검사에서 권한 오류가 났고, 두 번째 시도는 앱 시작·종료를 격리한 HTTP 처리만 확인했다. 작업 트리 적용 및 전체 실행에서의 재검증은 남아 있다.

기존 모델에 묶인 운영 Python 13개에서 과거 사본과 현재 파일의 SHA256을 확인하고 구문 트리를 대조했다. **10개 모듈의 구문과 53개 함수·클래스 선언**이 달랐다. 저장소의 CSV 종료 재시도, 저장 위치 점검, 온도 추적 접수와 업데이트된 이미지 경로가 포함된다. 이 목록으로 대응 검토가 필요한 위치를 찾을 수 있으며 동작 동등성은 `NOT_VERIFIED`다. 대조 실행은 exit 0이었다. [실행 코드 변경 위치·경고 재현·NAS 대조 18개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_SOURCE_AST_AND_IMAGE_WARNING_20261128_R1/verified-records.json) SHA256 `8246a2d295b5e81953054590d589a4ee69cb8c442fa46f3a135b6212f51699e7`.

## 11.2 백엔드 전체 실행 종료와 시험 조건 수정 반영 (2026-11-28)

R5는 02:45:31 KST에 종료됐다. **1,684개 실행, 실패 기록 5건(시험 4개), 오류·건너뜀 0, exit 1**이었다. 시작·종료의 소스 및 검증 입력 1,054개 해시를 대조했다. 원래 3초를 넘긴 날짜 전환 시험을 그대로 실행하면 별도 반복 3개가 실패했다. 실패 시점에 전환 전후 CSV와 메타데이터 파일이 있었으며 일부 접수가 대기 상태였다. 같은 증거 조건을 계속 기다린 별도 시험에서 각각 3.437초와 3.765초에 두 저장 행의 해시까지 확인했고 3개 시험은 exit 0이었다. [전체 실패 원문과 날짜 전환 비교, NAS 대조 15개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LOCKED_BACKEND_R5_TERMINAL_20261128_R1/verified-records.json) SHA256 `159aa90af9bced793f57743a9b22e7abae3871324314e65f9f83b9ffb84d0659`.

R5 종료 뒤 CSV 시험 두 건과 이미지 경고 시험의 수정 내용을 작업 트리에 반영했다. 날짜 전환 시험의 증거 대기는 3초에서 6초로 조정했고 기존 행 수·내용 해시·파일 전환·정상 또는 실패 종료의 예상값을 유지했다. 본문이 먼저 실패하면 종료 결과 확인이 처음 실패를 가리지 않도록 했다. 제품 코드와 다른 시험의 기존 대기 기준을 바꾸지 않았다.

반영된 세 시험 파일에서 해당 사례를 **6개 실행·exit 0**으로 확인했다. Ruff는 수정 전후 모두 exit 1이며 이전 SHA256과 일치하는 원래 사본에서도 같은 미사용 항목 5건이 나왔다. 수정본의 입력 해시를 고정한 전체 R6가 진행 중이다. [반영 소스·집중 재시험·Ruff 대조와 새 실행 입력, NAS 대조 13개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_APPLIED_BACKEND_FIXTURES_20261128_R1/verified-records.json) SHA256 `9d76fbafa7cd7fa9fc00ac61fb4b087e4d5e9fd033a22b233d6f87f3f5f5f69c`.

## 11.2 원래 종료 모델의 세 진행 조건 검증 (2026-11-28)

원래 `TemperatureOutputHandover`의 `direct5` 입력과 같은 종료·공정성 조건을 읽어 세 구간의 증명을 작성했다. 약한 공정성은 계속 실행할 수 있는 동작이 결국 실행된다는 조건이다. 증명마다 원래 동작과의 대응에 필요한 전제를 코드에 명시했다.

| 확인한 구간 | 결과와 적용 범위 |
|---|---|
| [생산 마감과 접수·완료 통지](../../lean/Model/TemperatureDirect5AdmissionFair.lean) | 생산·접수·통지 각 동작 묶음에 원래 약한 공정성이 적용되면 생산은 동결되고 각 생산 건의 통지가 정리된다. 다섯 항목의 투영 728개 상태·3,037개 전이를 검사했고 원래 TLC의 접수·거절 활성 조건과 벡터 48개가 일치했다. |
| [추적 기록과 영수증 배출](../../lean/Model/TemperatureDirect5TraceDrain.lean) | 새 기록 추가가 끝나고, 미확정 영수증은 아직 추적 목록에 있다는 전제에서 기록 발행이 계속되면 두 대기량이 0이 된다. Lean의 64개 상태·94개 전이를 검사했다. 원래 TLA 모델의 작업자 두 명 조건 114,924개 상태에서 토큰과 대기열 관계를 대조했다. 토큰 갱신 누락과 정상 구간의 발행 차단을 주입한 TLC 검사 두 건은 각각 해당 불변식 위반으로 exit 12였다. |
| [종료 기록·요약 마감](../../lean/Model/TemperatureDirect5PublisherFair.lean) | 첫 종료 기록 단계에 도달한 뒤 두 제어 기록이 저장되어 종료 상태에 도달함을 확인했다. 원래 `direct5` 상수로 생산 전 즉시 종료한 TLC 상태 85개에서 마지막 구간 상태 76개를 뽑아 투영 상태 38개와 전이 37개를 직접 대조했다. |

Lean 4.34.1 전체 검사에서 **2,523개 선언·exit 0**, 미완성 증명과 추가 공리 0개였다. 각 Lean 모델의 의도적 오류는 **2+2+3개 모두 검출**했다. 벡터 대조는 원래 TLA 모델의 해당 조건을 사용했다. 현재 Python 동작과의 전체 대응, 파일 작업자가 마지막 발행에 도달할 조건과 실제 전이의 결합, 원래 전체 탐색과 현행 소스·최종 커밋 판정은 계속 진행 항목이다. 설치된 검사기의 Windows 줄바꿈 오류는 작업 폴더의 LF 사본으로 해결했다. 원본 도구는 유지했다. [세 증명·원시 비교와 NAS 대조 65개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_DIRECT5_FAIRNESS_COMPONENTS_20261128_R1/verified-records.json) SHA256 `437d21b45cabd4f84b6cd62973f5ad87e06594a10ead66061435ec2b8e55e46f`.

## 11.2 백엔드 재시험 중 복구 예약 대조 (2026-11-28)

R6에서 CSV 임시 메타데이터 재사용의 짧은 쓰기 조건과 이미지 재시도 후 종료 시험에서 각각 128바이트 차이가 관찰됐다. 실제 메모리 예약 함수를 사용해 CSV의 복구 본문과 저장 위치 점검 예약이 같은 순간에 보이도록 하니 일곱 조건 모두 기존 단언에서 실패했다. 본문 예약을 분리해 확인하는 후보는 일곱 조건을 통과했다. 이미지에서도 631바이트의 보존해야 할 이미지와 점검용 예약을 함께 관찰했다. 이미지 바이트 보존과 종료 후 임시 예약 0을 확인하는 후보는 exit 0이었다. 후보는 격리 파일이며 진행 중인 R6의 입력은 유지했다. [CSV 재현과 후보](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_R6_OWNED_SIDECAR_PROBE_20261128_R1/verified-records.json) · [이미지 재현·후보·부분 실행 원문](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_R6_IMAGE_PROBE_AND_MEMORY_20261128_R1/verified-records.json) SHA256 `abe346dc2881ace336dae5e1d6c67942b14f46bdc5f74f0ed997476263410087`.

R6는 종료 요약 없이 메모리 주기 수집 시험에서 멈춰 있다. 03:14 KST에 같은 Python 자식이 실행 중이었고 CPU 누적값이 앞선 관찰과 같았으며, Windows가 보고한 스레드 13개가 대기 상태였다. 이 시험의 격리 반복 3개는 exit 0이었다. 전체 실행에서 해당 대기가 발생한 원인과 실제 종료 코드는 아직 확인되지 않았다. [격리 실행과 당시 진행 기록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_R6_IMAGE_PROBE_AND_MEMORY_20261128_R1/verified-records.json).

## 11.2 R6 제한 시간 종료와 분할 백엔드 재시험 (2026-11-28)

R6는 40분 제한으로 exit 124를 기록했다. 종료가 기록된 시험 644개, 개별 실패 2건, 전체 완료 요약 없음이었다. 실행기와 확인한 자식 프로세스 모두 종료됐다. 마지막 진행 기록은 메모리 수집기 시험이었으며 정체 원인은 미확정이다. 원본 실행 기록 6개를 NAS에 보관하고 파일별 SHA256을 대조했다. [R6 종료와 원시 로그](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LOCKED_BACKEND_R6_TIMEOUT_20261128_R1/verified-records.json) SHA256 `dbcdcbda32b01c7521f9b46c103dbee6860aba69bc0dcfcb4e1ca16a92f8f9d1`.

R6의 종료를 확인한 뒤 CSV 임시 메타데이터 재사용 시험과 이미지 재시도 종료 시험에 앞서 검증한 수정본을 반영했다. CSV는 진행 중에 복구 본문과 저장 위치 점검용 예약량을 구분하고, 종료 후에는 복구 본문만 남아야 한다는 기존 조건을 유지했다. 이미지는 이미지 바이트가 그대로이고 종료 후 작업 공간이 0인지 별도로 검사한다. 두 파일의 반영 해시는 기존 격리 후보와 일치했다. 반영 소스의 집중 재시험에서 두 사례가 각각 `ok`였고, 같은 과정에 포함된 추가 메모리 시험은 별도 결과가 필요하다.

R7은 기존 전체 기록의 순서와 이름 **1,684개**를 시작·종료에서 대조한다. 메모리 모듈 31개를 새 프로세스에서 실행하고, 앞 구간 622개와 뒤 구간 1,031개를 각각 원래 순서로 실행한다. 변조된 목록 거절과 별도 합성 프로세스 트리 종료를 확인했다. 실제 R7은 배포 잠금 환경에서 시작됐으며 처음 구간의 CSV 시작 시험 두 개에서 0.5초 대기 제한과 관련한 실패 기록을 관찰했다. 전체 결과와 그 실패 원인은 검산 대기 중이다. [실행기·시험 목록·시작 기록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_R7_START_AND_DIRECT5_CAPACITY_20261128_R1/verified-records.json) SHA256 `10891926f60be44e9b74209ce8ea6a7da215d2b4fc2b01a2a2fd2292e422ffe4`.

## 11.2 원래 설정에서 다섯 기록이 대기한 뒤 종료되는 경로 (2026-11-28)

원래 `direct5`의 관측 5개·작업자 3명·용량 상수와 원래 동작을 사용했다. 다섯 건을 모두 접수하고 발행한 뒤 저장을 시작하는 제한된 순서를 검사했다. TLC는 고유 상태 152개, 대기 0, 원래 불변식 16개와 용량 불변식 4개 및 두 시간 속성 검사에서 exit 0이었다. 적용한 시간 속성은 `DrainTerminates`과 다섯 영수증이 모두 대기하는 상태의 도달이다. `ReceiptCap`을 4로 축소한 의도적 변이는 `CountedCapacity` 위반으로 exit 12였다.

Windows의 Python 판독기와 Ubuntu의 별도 AWK 판독기가 관측 5건의 영수증이 같은 추적 목록에 있던 상태 14개와, 두 종료 기록이 있고 대기 목록이 빈 종료 상태 8개를 원시 그래프에서 일치시켰다. 각 판독은 exit 0이었다. 이 실행은 지정된 고부하 진입 경로를 확인했다. 가능한 원래 순서 전체, `CallerReturns` 결과 및 현재 구현과의 전체 대응은 미검증이다. [원시 그래프·독립 판독과 NAS 대조](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_R7_START_AND_DIRECT5_CAPACITY_20261128_R1/verified-records.json) SHA256 `10891926f60be44e9b74209ce8ea6a7da215d2b4fc2b01a2a2fd2292e422ffe4`.

## 11.2 파일 작업자 종료와 기록 발행 상한 검증 (2026-11-28)

[`TemperatureDirect5FileOwnerFair`](../../lean/Model/TemperatureDirect5FileOwnerFair.lean)는 접수 마감, 신규 작업 없음, 발행 가능 상태 유지, 원래 작업자 단위 약한 공정성을 전제로 남은 파일 작업이 처리되고 작업자가 닫힘을 증명했다. 원래 `direct5` 동작을 제한한 TLC 실행의 고유 상태는 1,235개, 대기 0, exit 0이었다. 접수 완료 이후 상태 1,167개를 Lean의 20개 상태·20개 전이와 대조했다. 다른 작업자가 먼저 한 차례 발행 거절을 소비하는 경우와 같은 거절이 두 작업자의 동작 관계를 동시에 만족하는 경우를 포함했다. 준비된 판독과 의도적 오류 4개 검출은 exit 0이었다.

[`TemperatureDirect5PublicationBound`](../../lean/Model/TemperatureDirect5PublicationBound.lean)는 원래 모델대로 발행한 항목의 식별자를 추가할 때, 처음 상태에서 발행을 시작하면 더 이상 새 기록을 추가하지 않는 시점이 존재함을 증명했다. 중간 정체의 시간 제한은 사용하지 않았다. 정상 모델에서 복구 기록을 새로 만들지 않는 전제를 적용하면 데이터 5개와 종료 제어 2개가 상한이다. 장부 4,096개와 제안 전이 98,304개를 검사했고, 원래 TLA 입력의 토큰과 발행 조건 벡터 48개가 일치했다. 의도적 중복 발행·종료 기록 중복 두 건을 모두 검출했다. Lean 4.34.1 전체 검사는 **2,713개 선언·exit 0**, 미완성 증명과 추가 공리 0개였다.

상한과 작업자 종료 증명을 원래 `Spec`에 연결하려면, 정상 조건에서 복구 상태에 진입하지 않는 전이와 기록 토큰·실제 발행 활성 조건의 전 구간 유지를 이어서 검증해야 한다. 현재 Python 코드와 최종 커밋 대응도 남아 있다. [증명·원본 모델 대조와 NAS 검산 48개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_FILE_OWNER_PUBLICATION_AND_STARTUP_20261128_R1/verified-records.json) SHA256 `4183a2df05d5992b6b205f152cd244de661830d08e98bb9a1f668f4d7d856181`.

## 11.2 CSV 시작 순서와 현재 재시험 관찰 (2026-11-28)

R7의 두 시작 시험이 0.5초 제한에서 실패했다. 원래 시험에서 실제 CSV 열기가 끝난 직후 결과 반환에 0.75초를 추가하니 같은 두 실패가 재현됐다. 격리 사본에서는 실험 대기 한도를 3초로 두고, 이미지 잠금이나 초기화 차단이 그대로인 상태에서 CSV 열기와 메타데이터 확인이 끝나야 통과하도록 검사했다. 추가 지연 없는 6회에서 실제 열기는 227.0~2,109.9ms였고, 지연을 넣은 두 경우를 포함해 **8개 시험·exit 0**이었다. 기존 R7의 실제 실패 원인은 이 재현만으로 확정할 수 없다. 후보는 격리 보관 중이다.

R7에서 별도로 실패한 외부 메타데이터 보존 시험은 격리 반복 3회에서 exit 0이었다. 메모리 모듈을 함께 불러온 보조 시험은 R6과 같은 직전 구간에서 새 출력이 멈췄고, 해당 보조 프로세스만 신원을 확인해 종료했다. 두 복구 시험의 기존 `ok` 기록과 보조 작업의 중단 원문을 보존했다. 분할 R7과 전체 모델은 계속 실행 중이며 완료 판정은 없다. [원시 실패 대조·격리 시험·보조 실행 종료 기록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_FILE_OWNER_PUBLICATION_AND_STARTUP_20261128_R1/verified-records.json).

## 11.2 모델의 RAM 보호 종료와 메모리 시험 분리 검증 (2026-11-28)

이번 전체 입력의 축소 모형 실행은 03:47:46 KST에 개발 PC의 물리 RAM 여유가 **3.00GiB 보호 기준보다 낮은 2.948GiB**가 되어 종료됐다. 실행기 기록의 실제 Java 종료 코드는 1이며 해당 프로세스와 실행 소유자가 사라진 것을 확인했다. 마지막 온전한 진행 로그는 03:46:56 KST의 **고유 상태 35,386,486개·대기 6,288,399개**였다. 진행 로그 SHA256이 원래 실행기 기록과 일치했다. 종료 시 예약 메모리에는 약 28.54GiB 여유가 있었고, 당시 사용량이 증가한 다른 프로세스는 확인하지 못했다.

마지막 저장 지점의 두 시간 그래프를 모두 처음부터 읽었다. 분기 0은 저장 경계를 넘는 판독을 거절했고, 분기 1은 내부의 잘못된 후속 목록을 거절했다. 분기 1은 원시 바이트를 별도 판독해 파일에 배정된 96바이트와 헤더가 요구하는 최소 86,172바이트의 불일치를 다시 확인했다. 00시대 관찰에서 판독한 바이트와 해시가 같았다. 해당 저장 지점의 복원 자격과 전체 속성은 `NOT_VERIFIED`다. 데이터 원본과 저장 지점을 보존했다. 상세 대시보드의 계산 카드는 이전 원래 `DrainTerminates` 실행 기록을 읽으며, 이번 축소 모형의 종료는 최신 수행 기록에 반영했다.

분할 R7의 첫 구간은 **622개 전부 실행·실패 2·오류 1·건너뜀 0·exit 1**이었다. 새 프로세스에서 실행한 메모리 모듈은 **31개 전부 실행·실패 및 건너뜀 0·exit 0**이었다. 두 구간의 실행 순서와 시험 이름을 원래 목록에서 전수 대조했다. 마지막 1,031개 구간이 계속 실행 중이며 전체 통과 판정은 없다. [보호 종료·저장 지점 판독·두 시험 구간 원문과 NAS 대조 36개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_OBSERVER_STOP_AND_R7_MEMORY_20261128_R1/verified-records.json) SHA256 `2db497e91dab8f35ec716e0b427dcc63a95f377cdb55bc556080f64f5515f31d`.

## 11.2 백엔드 1,684개 완주와 세 시험 조건 수정 (2026-11-28)

분할 R7은 원래 시험 목록 **1,684개 전부 실행·실패 2·오류 1·건너뜀 0·exit 1**로 종료됐다. 첫 구간에서만 세 건이 발생했고, 메모리 31개와 마지막 1,031개는 각 exit 0이었다. 전체 실행 순서와 입력 1,054개의 해시를 시작과 종료에 확인했다. 시험 프로세스의 종료와 신규 결과 8개의 SHA256을 확인했고 처음 두 구간의 기존 보관 기록을 재사용했다. [종료 요약·원시 로그](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LOCKED_BACKEND_R7_TERMINAL_20261128_R1/verified-records.json) SHA256 `b698547f87958307055a454651cbbbf9fd341b063476322d3f9a61be35af8a62`.

CSV 시작 순서 시험 두 건은 0.5초 대기를 3초로 조정하고, 이미지 초기화·잠금 차단이 아직 풀리지 않았다는 단언을 각 시험에 추가했다. 외부 메타데이터 보존 시험에서 처음 접근 거부 응답을 3.25초 지연시키니 원래 시험은 3.003초에 미완료 이벤트 한 건을 보고 실패했다. 완료 대기를 6초로 둔 격리 실험에서는 3.268초에 미완료 이벤트가 0이고 메타데이터 복구 대기는 남아 있었으며, 이후 다른 주체가 쓴 파일과 기존 CSV의 보존을 확인했다. 인위적 지연 없이 실행한 같은 조건의 3회도 exit 0이었다. 이 지연이 R7에서 발생했다는 증거는 없다.

R7 종료 뒤 두 시험 파일에 범위를 한정해 수정했다. 외부 메타데이터 보존 시험은 미완료 이벤트가 0이고 복구 대기 상태가 실제로 나타났는지도 검사한다. 소스에 반영한 세 사례를 각각 세 차례 실행해 **9개·exit 0**이었다. 제품 코드의 동작과 출시 성능 수치는 수정하지 않았다. 동일한 순서로 전체 분할 R8을 시작했고, 원래 R7과 비교해 두 시험 파일의 해시만 실행기에 갱신했다. [시험 재현, 반영 파일, 재시험 시작 기록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_R8_START_AND_TOKEN_VIEW_PROBE_20261128_R1/verified-records.json) SHA256 `e54ced6db2972f57c65cabbc5f67582baa893fc9813d4c6c7550ecc49fd8a702`.

## 11.2 토큰 값의 상태 축소 시범 검사 (2026-11-28)

정상 입력에서 저장 토큰의 절대 번호 대신 미할당·확정·확정 전을 구분하는 상태 비교를 별도 후보로 시험했다. 원래 축소 모형과 새 후보에 같은 관측 2개·작업자 2명·정상 용량 조건을 넣었다. 두 실행은 불변식 16개와 시간 조건 2개를 검사해 각각 exit 0이었다. 고유 상태 수는 **16,674개에서 14,586개로 12.5% 감소**했고, 두 실행 모두 7초였다. 이 수치로 전체 계산의 비용을 추정할 수 없다. 원래 전체 입력에서 토큰 전이의 동등성은 미검증이며 출시 근거에는 적용하지 않았다. [동일 입력·명령·TLC 원시 로그](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_R8_START_AND_TOKEN_VIEW_PROBE_20261128_R1/verified-records.json).

## 11.2 정상 종료 증명과 원래 모델 전제 대조 (2026-11-28)

[`TemperatureDirect5HealthyInvariant`](../../lean/Model/TemperatureDirect5HealthyInvariant.lean)는 정상 조건의 파일 상태와 기록 토큰을 검증했다. 발행 가능한 원본 기록 다섯 건과 종료 기록 두 건의 상한에서 복구 상태에 진입하지 않고, 미확정 기록이 하나의 구간에 모이는 전이를 확인했다. [`TemperatureDirect5DrainComposition`](../../lean/Model/TemperatureDirect5DrainComposition.lean)은 접수·파일 작업자·일반 추적 기록·종료 기록의 증명을 연결했다. 원래 모델의 전이가 증명에 적힌 투영과 약한 공정성 조건을 만족하면, 종료 기록 작성에 처음 진입해 두 기록이 모두 내구 저장되고 종료에 도달한다. Lean 4.34.1 전체는 **2,986개 선언·종료 코드 0**, 미완성 증명과 추가 공리 0개였다. 두 새 모듈의 의도적 오류는 각각 3개를 검출했다.

원래 모델의 관측 2개 조건에서 작업자 1명·2명의 분기와 순서를 제한하지 않고, 원래 불변식 16개와 새 증명의 상태·전이 전제를 같이 검사했다. 각 **44,876개·114,924개 상태, 대기 0, 종료 코드 0**이었다. 종료 기록이 아직 저장되기 전인데 저장됐다고 바꾼 의도적 변이는 7단계 반례로 검출했다(TLC 종료 코드 12). 관측 5개·작업자 3명과 원래 용량인 `direct5`의 별도 제한 실행은 실제 기록 한 건과 세 작업자 종료를 지나 **2,256개 상태·대기 0·종료 코드 0**으로 두 시간 속성을 확인했다. 발행기의 약한 공정성만 제거하면 종료 기록 두 건이 저장된 뒤 최종 확인 전에 진행이 멈추는 반례가 나왔다(TLC 종료 코드 13).

Windows에서 남긴 원시 로그를 Ubuntu의 별도 AWK 판독기로 읽어 상태 수, 종료 확인과 의도적 오류 결과를 확인했다(종료 코드 0). 첫 판독은 Windows 줄 끝 문자를 처리하지 못해 중단됐고, 두 판독 기록을 보존했다. 원래 전체 규모·실패 조건에서 모든 투영 전제의 동등성, 현행 Python과 최종 커밋 결합, 전체 모델의 독립 판정은 여전히 `NOT_VERIFIED`다. [명령·증명·원시 로그와 NAS 검산 60개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_HEALTHY_DRAIN_AND_SOURCE_BRIDGE_20261128_R1/verified-records.json) SHA256 `acea3acc4b38e8e0603a27d038faf8c99b01a088d5445f6c23e9b759d0d52e2c`.

## 11.2 Windows 백엔드 R8 전수 재시험 통과 (2026-11-28)

R8은 04:18:18 KST에 종료됐다. Windows 배포 의존성을 고정한 환경에서 **622개·31개·1,031개, 총 1,684개가 모두 통과**했다. 실패·오류·건너뜀은 0건이며 원래 실행기 종료 코드는 0이다. 원래 목록의 고유 시험 이름, 실행 순서와 각 시험의 종료를 한 건씩 대조했다. 입력 파일 1,054개와 F01 자료의 해시도 현재 작업 트리에서 다시 확인했다. 첫 독립 판독에서 여러 줄로 된 로그의 `OK`를 잘못 읽었고, 이를 처리한 판독은 종료 코드 0이었다. 두 판독 원문과 실제 시험 원문을 보존했다. [종료 기록과 NAS 검산 25개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LOCKED_BACKEND_R8_TERMINAL_20261128_R1/verified-records.json) SHA256 `25e05d1e1f85580322f710a74a916ee59f97a3b779083cc9901dba4ac623cc4a`.

Windows 백엔드 회귀 시험의 전체 목록 판정은 통과다. 원래 전체 종료 모델과 최종 소스·커밋 결합은 `NOT_VERIFIED`이며 11.2는 진행 중이다. 11.3 설치본 생성, 11.4 격리 설치 검사와 U09 통합은 선행 조건 충족을 기다린다.

## 11.2 종료 모델의 상태 비교 축소와 원시 전이 전수 대조 (2026-11-28)

원래 상태와 전이, 16개 불변식과 `DrainTerminates`·`CallerReturns`, 작업자별 약한 공정성을 유지한 채 상태를 비교하는 방식만 시험했다. 정상 조건에서 확정 여부가 같은 토큰과 목록 내부 순서가 다른 상태를 묶는다. 목록 순서, 토큰 범위나 원래 불변식을 위반한 상태는 원래 값을 담은 별도 키를 쓴다. `Refuse`와 `ForeignAttempt`를 비롯해 원래 동작을 유지했다.

| 정상 관측 2개·작업자 2명 | 고유 상태 수 | 원래 16개 불변식과 두 시간 속성 |
|---|---:|---|
| 원래 비교 | 114,924 | 종료 코드 0, 대기 0 |
| 토큰을 세 상태로 분류 | 56,664 | 종료 코드 0, 대기 0 |
| 토큰 분류 및 대기·영수증 내부 순서를 묶음 | 50,952 | 종료 코드 0, 대기 0 |

원래 그래프의 **114,924개 상태, 571,392개 비정체 전이, 474개 명시적 정체 전이**를 보존했다. 독립 판독에서 같은 키를 공유하는 상태 **63,972개**를 해당 키의 첫 상태와 비교했다. 도달하는 키, 실행 동작과 공정성 그룹 집합이 일치했으며, 그룹의 실행이 정체로 숨는 경우는 0건이었다. 호출자 상태를 의도적으로 빼면 `CallerReturn`이 숨는 사례를 독립 판독에서 검출했다. 실제 ACK 순서를 뒤집은 별도 변이는 원래 비교와 축소 비교에서 모두 `ReceiptOwnership` 위반으로 검출됐다(TLC 종료 코드 12). Ubuntu AWK의 별도 원시 그래프와 로그 판독도 종료 코드 0이었다.

[`TemperatureReceiptOrderCongruence`](../../lean/Model/TemperatureReceiptOrderCongruence.lean)는 확정 영수증이 앞부분을 이룰 때 ACK 순서를 보존하고, 대기 기록이 한 토큰을 공유하면 플러시 결과가 목록 순서에 의존하지 않음을 증명했다. 원래 TLA+ 동작에서 ACK 8개와 플러시 4개를 대조했다. [`TemperatureProjectionFairness`](../../lean/Model/TemperatureProjectionFairness.lean)는 전이와 공정성 그룹을 보존하는 상태 비교가 두 시간 속성을 양방향으로 보존하는 조건을 증명했다. Lean 4.34.1 전체는 **3,100개 선언·종료 코드 0**, 미완성 증명·추가 공리 0개였다. 두 모듈의 의도적 오류 6개를 모두 검출했다.

최초 시험은 새 감시 변수에 초기값을 지정하지 않아 중단됐다. 감시 모듈을 분리한 뒤 검증했고 최초 원문을 보존했다. 관측 3개·작업자 3명 시험은 설정한 240초 상한에서 종료됐다. 마지막 기록은 **고유 상태 115,275개·대기 30,338개**이며 최종 결과와 전체 시간은 확인되지 않았다. 원래 `direct5`의 관측 5개·작업자 3명에 대한 전 범위 동등성 및 실제 소스·최종 커밋 결합은 `NOT_VERIFIED`다. **11.2 진행 중**으로 유지한다. [원래 그래프·검산 코드·Lean 증명과 NAS 대조 102개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_RECEIPT_PROJECTION_20261128_R1/verified-records.json) SHA256 `a00cc15b839a67189a75faf44cc75e39a483c4929501def1e082201e29be7de1`.

## 11.2 관측 3개·작업자 3명 완주 및 실제 저장 겹침 대조 (2026-11-28)

원래 TLA+ 전이와 불변식, 시간 속성을 유지하고, 이미 남겨 둔 집합에서 계산할 수 있는 토큰·세그먼트 필드를 상태 비교 키에서 제외했다. 원래 관측 2개·작업자 2명의 **114,924개 상태 전부**에서 기존 정규화 키를 정확히 복원했다. 기존 키와 새 키의 탐색 결과는 각각 고유 상태 50,952개, 대기 0, 종료 코드 0이었다. 동일 실행기가 순서대로 기록한 시간은 36.406초와 33.375초로 한 쌍의 관찰값이다. ACK 순서를 뒤집는 변이는 새 키에서도 `ReceiptOwnership` 위반으로 검출됐다(종료 코드 12).

**관측 3개·작업자 3명**에서는 새 비교 방식으로 고유 상태 **1,281,336개**를 탐색했다. 원래 불변식 16개와 `DrainTerminates`·`CallerReturns`를 모두 확인해 약 10분에 대기 0, 종료 코드 0으로 끝났다. 호스트 표본 399개의 최소 여유는 물리 RAM 9.14GiB, Windows 커밋 여유 32.37GiB, C: 68.91GiB였다. 이 수치는 해당 실행 중 관찰된 여유이며 최소 실행 요구량은 측정하지 않았다.

[`TemperatureReceiptEnvelope`](../../lean/Model/TemperatureReceiptEnvelope.lean)는 정상 투영의 발행·ACK·플러시에서 대기·확정 관계와 기록 7개 상한을 귀납적으로 확인했다. 원래 TLA+ 동작 대조 사례 7개가 일치했다. [`TemperatureCompactKey`](../../lean/Model/TemperatureCompactKey.lean)는 그 조건 아래 새 키와 기존 키가 같은 상태를 구분함을 증명했다. 원본 TLA+의 동작 35개와 관련 필드 14개의 쓰기 위치를 정적으로 대조했다. Lean 전체는 **3,473개 선언·종료 코드 0**, 미완성 증명·추가 공리 0개였다. 두 새 모듈의 의도적 오류 6개를 모두 검출했다.

격리한 실제 Python 코드에서는 첫 구간의 쓰기가 진행 중일 때 새 기록을 받으면 **오류 없이 구간 2개와 영수증 5개가 동시에 대기**했다. 실제 디스크 쓰기 직전 스레드 대기를 삽입했고 실패는 주입하지 않았다. 첫 구간 저장 직후에는 2건만 확정됐고, 두 번째 저장 후에는 총 5건이 확정됐으며 잔량 0이었다. 두 파일의 순서와 SHA256을 독립 대조했다. 원래 정상 TLA+ 모델의 단일 대기 구간은 실제 중간 스냅샷과 다르므로, 이 대기 구간을 모델에서 정의한 원자적 플러시 단계와 연결할 근거가 필요하다.

격리 TLA+ 보조 모델은 해당 구간을 쓰기 시작과 완료 두 동작으로 표현했다. 쓰기 성공이 보장되는 조건에서 시작을 원래 추상 플러시에, 실제 완료를 추상 정체 단계에 대응시켰다. 관측 2개·작업자 2명의 **128,012개 상태**에서 각 전이 대응, 원래 불변식 16개와 두 시간 속성을 검사해 대기 0, 종료 코드 0이었다. 같은 규모의 별도 도달성 시험에서 오류 없는 두 구간 대기를 14단계로 확인했다. 초기 두 버전에서 이름 중복과 초기값 지정 오류가 있었고 해당 원문을 보존했다. Ubuntu에서 Windows의 완주 로그와 실제 파일을 다시 판독해 종료 코드 0을 확인했다. 이 대응은 정상 I/O의 제한된 보조 모델에 적용한다. 전체 동작의 공정성·실패 시 대응과 원래 `direct5` 전 범위 동등성, 실제 최종 소스·커밋 결합은 `NOT_VERIFIED`다. **11.2 진행 중**을 유지한다. [원시 로그·실제 두 파일·증명과 NAS 대조 123개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_COMPACT_RECEIPT_AND_FLUSH_OVERLAP_20261128_R1/verified-records.json) SHA256 `d73cce914def62159cfdf6e358c0ada698b4d0da42fa741242eec95a11b026d5`.

## 11.2 관측 5개·작업자 3명 전체 탐색 시작 및 중간 저장 확인 (2026-11-28)

05:01:34 KST에 원래 정상 `direct5`의 입력으로 전체 후보 탐색이 시작됐다. 관측 5개와 작업자 3명, 모든 용량·실패 설정, 불변식 16개와 `DrainTerminates`·`CallerReturns`를 유지했다. 이미 보존된 원래 모델과 이전 저장 파일은 수정하지 않았다. 이번 후보는 영수증과 토큰 키에서 중복 상태를 묶고, 일회성 진단 동작 두 개를 제외한다. 05:12:38 KST 원시 로그는 **고유 상태 2,096,835개, 대기 496,210개**였다. Java PID 31868의 실행 명령과 생성 시각을 독립 판독했다. 기존 24시간 실행 상한, 디스크 50GiB와 RAM·Windows 커밋 여유 각 3GiB의 보호 기준을 유지한다.

기존에 중간 저장을 검산한 Java 엔진의 21개 클래스를 해시로 대조했다. 관측 2개·작업자 2명의 시험에서 두 엔진이 각각 **10,020개 상태, 대기 0, 실제 Java 종료 코드 0**으로 원래 16개 불변식과 두 시간 속성을 확인했다. 최초 실행 뒤 확인기가 해당 시험에 로드되지 않는 클래스를 요구해 바깥 실행기만 코드 1로 종료했다. 확인 대상을 실제 역할의 클래스 5개로 고쳐, 첫 결과의 실행 명령·클래스 출처와 원시 종료를 독립 판독했다. 첫 결과와 종료 코드 1을 보존했다.

같은 소규모 원래 그래프 **114,924개 상태**에서 새 키의 **10,020개** 상태를 독립 재구성했다. 진단 전이 64,214개는 키가 같은 상태에 도달했고, 나머지 전이 507,178개에서 동작과 공정성 그룹을 대조했다. 한 차례의 거절이 두 파일 작업자의 실행 그룹에 동시에 해당하는 512개 전이도 포함했다. [`TemperatureFiniteObservers`](../../lean/Model/TemperatureFiniteObservers.lean)의 증명은 생략 동작이 유한하고 남긴 동작과 실행 가능성이 연결되는 조건에서 원래 약한 공정성과 두 시간 속성을 보존한다. 새 모듈의 오류 주입 4개를 모두 검출했다. Lean 전체 **3,548개 선언·종료 코드 0**, 미완성 증명·추가 공리 0개였다. 전 범위에서 원래 동작을 새 키와 연결하는 검증은 진행 중이다.

05:08:38의 중간 저장에서 두 시간 속성의 그래프 위치가 각각 파일 범위 안에 있었고 대기열 저장 파일이 존재했다. 이번 실행 저장점의 독립 전수 판독과 실제 재개 성공은 아직 확인하지 않았다. [대시보드](http://127.0.0.1:8766/)는 현재 한 실행에서 두 조건을 검사하는 진행 수치, 자원 표본과 중간 저장 시각을 표시한다. 서버 시험 20개와 격리 브라우저 검사에 통과했다. 전체 탐색 종료, 전 범위 동등성, 원시 결과의 독립 판독과 최종 소스·커밋 결합이 남아 **11.2 진행 중**을 유지한다. [실행 시작·증명·대시보드 검산 자료 49개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_DIRECT5_EXEC_START_20261128_R1/verified-records.json) SHA256 `8ad7b35b114f81da182f7a799e14863334800bc94425864f063fd04cd7c208fd`.

## 11.2 전체 탐색 중간 저장의 두 그래프 판독 (2026-11-28)

05:20:39 KST에 완료된 중간 저장을 대상으로 두 시간 속성 그래프의 노드와 위치 레코드를 Windows에서 읽었다. 고정된 TLC 1.7.4 바이트코드와 실제 클래스 경로를 확인해, 두 위치 파일의 각 레코드가 대응하는 노드 시작을 가리키는지와 후속 상태 배열·비트 벡터가 기록된 경계 안에서 끝나는지를 검사했다. 두 그래프에서 **노드 6,994,083개와 후속 상태 참조 66,015,219개**, 원시 바이트 **1,023,759,824개**를 판독했다. 이 노드 수는 시간 속성 그래프의 레코드 수다.

Ubuntu 24.04에서 같은 저장 범위를 같은 판독기로 다시 읽어 레코드 수와 4개 파일 부분의 SHA256이 모두 일치했다. 두 실행은 종료 코드 0이다. 별도 입력에서 잘린 레코드·파일 범위 초과·잘못된 시작 위치를 포함한 오류 6종과, 형식이 유지된 데이터 변경에 대한 해시 차이를 확인했다. 기존 탐색과 기록은 유지했다. 이 확인은 두 그래프의 확정된 부분에 한정된다. 전체 대기열·인덱스와 중단 후 실제 복원, 탐색 최종 판정은 남아 있다. [검산 도구·원시 로그·Windows와 Linux 결과 7개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_DIRECT5_GRAPH_READBACK_20261128_R1/verified-records.json) SHA256 `ab4c3c7d64f790fb05bbcb59ae4cd306d44fea1bcbc4753ca745b006aaf149a1`.

[`TemperatureWakeReplay`](../../lean/Model/TemperatureWakeReplay.lean)는 축약된 상태에서 원래의 `wake` 값을 복원할 때, 한 전이가 여러 공정성 그룹에 동시에 해당해도 서로 다른 값을 요구하지 않음을 증명했다. 고정 소스 대조에서 남겨 둔 **33개 동작 전부**의 갱신 방식과 유효한 전이를 구분하는 필드를 확인했다. 공정성 대상 동작이 축약 키에 남는 값을 바꾸는지도 확인했다. 오류를 넣은 시험 3개를 모두 검출했다. Windows 사본의 줄바꿈과 Linux 검사 프로세스의 경로 설정을 정정한 뒤 Lean 프로젝트 전체가 **3,800개 선언, 종료 코드 0**으로 통과했다. 최초 두 실행의 종료 코드 2·3과 원시 로그도 보존했다. 이 증명은 `wake` 상태 복원에 적용한다. 전체 원본에 결합하려면 영수증·세그먼트 등 축약 필드의 전이와 실행 가능성 대응을 모두 확정해야 한다. [증명·원본 대조·검사 기록 15개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_WAKE_REPLAY_20261128_R1/verified-records.json) SHA256 `a4e9967f114cf20c97aaa1b27714318640e6876b808717112352cf56f4d81d1e`.

## 11.2 영수증 순서와 정상 상태 범위의 원본 대조 (2026-11-28)

실행 중인 `direct5` 후보의 입력 7개를 시작 시 기록한 SHA256으로 확인하고, 원본 모델의 35개 동작과 16개 불변식·2개 시간 속성을 대조했다. 영수증 순서·토큰 등 축약 대상 값에 직접 접근하는 연산은 28개였다. 필수 판정에서 이 값들을 참조하는 곳은 `TypeOK`, `ReceiptOwnership`, `MatchingCommit`, `NoPrematureTerminal`, `TerminalDurable` 다섯 불변식이다. 종료·호출자 복귀 속성이 사용하는 상태값은 키에 남아 있다. 별도 도달성 조건 `SharedToken`, `ReceiptsFull`, `StopWithoutSummary`와 원래 시험 설정의 연결을 보존했다.

정상 범위 전제에 관해서는 저장 상태·작업자 위치 등의 필드 11개를 쓰는 모든 동작과, 초기값·실패 분기·영수증 발행 범위를 결정하는 연산 19개를 원문에 연결했다. 예를 들어 초기 대기열은 비어 있고 접수는 관측 ID만 넣으며, 파일 작업자는 대기열에서만 ID를 받는다. 저장에 실패하는 조건이 없는 정상 입력에서는 복구·네이티브 실패 상태로 들어가는 동작이 원본에 의해 제한된다. 정적 대조 명령 2개는 종료 코드 0이며, 원래 순서에 대한 새 의존성·범위를 벗어난 상태 쓰기·필수 불변식 누락 등을 넣은 시험 6개를 모두 검출했다. 이 대조는 원본 표현과 증명 전제를 연결한다. 전체 탐색과 모든 전이의 동등성 판정은 진행 중이다. [원본 대조와 오류 검출 자료 4개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_RECEIPT_SOURCE_BINDING_20261128_R1/verified-records.json) SHA256 `04d38683290b4ab3bfa9c82fa12974d0f473cee303dee97a1d4cd081bedb247c`.

[`TemperatureReceiptEffectCongruence`](../../lean/Model/TemperatureReceiptEffectCongruence.lean)는 정상 영수증 범위에서 대기·확정·발행 구성과 제어 기록의 존재가 같으면 발행·확인·저장의 실행 가능 여부와 실행 뒤 영수증 상태가 같음을 증명했다. 영수증 7종의 범위에서 생성한 상태 1,291개를 144개 키로 대조했다. 토큰 번호가 다른 종료 기록 발행, 영수증 순서가 다른 확인·저장, 이미 발행한 종료 기록의 재발행 거절에 대해 원래 TLA+ 동작과 대표 입력 8개가 일치했다.

[`TemperatureObserverFields`](../../lean/Model/TemperatureObserverFields.lean)는 외부 바인딩 후보 다섯 가지의 거절, 정상 `direct5`에서 외부 시도 값 `0`·`11`의 `TypeOK` 충족, 동시에 여러 작업자에 해당할 수 있는 한 번의 거절, 작업자 정상 종료에서 `retiredEarly`의 복원을 확인했다. 원래 연산과 직접 대조한 바인딩 입력 15개가 모두 일치했다. 두 모듈의 오류 주입 7개를 검출했고, Lean 전체 프로젝트는 **4,043개 선언·종료 코드 0**, 미완성 증명·추가 공리 0개였다. 검사기에서 출력한 지원 종료 예정 전술의 경고 4개도 원시 로그에 남겼다. 구현 전체와 원래 모델의 완전한 대응을 확정하려면 남은 작업자·발행자 상태, 모든 공정성 전이와 최종 탐색 결과를 연결해야 한다. [정리된 증명·원본 대조·검사 근거 21개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_RECEIPT_OBSERVER_PROOFS_20261128_R1/verified-records.json) SHA256 `fee34daef5879e7512b8f62150d5710b5f19cd21c154430de4c5fc0e4c34a535`.

## 11.2 원래 시험 12개와 보존된 검출 결과 재판독 (2026-11-28)

현재의 원래 TLA+·matrix·변이 파일을 기존 SHA256과 대조했다. 보존된 **12개 설정**의 원본 모델·상수·필수 불변식과 속성·원시 로그·실제 Java 종료 코드를 Windows와 Ubuntu에서 다시 읽었다. 두 결과에서 각 설정의 파일 해시와 대기열 0, 실제 Java 종료 코드 0, 전체 시간 속성 평가 완료가 일치했다. 예전 `shipped-small3`는 **고유 상태 36,202,260개**의 원시 완료 로그 사본을 기존 사후 판독 기록과 대조했다. 당시 감시 프로그램의 종료 코드 1과 `NOT VERIFIED` 원문은 별도 보존했다.

`held1`은 원래 `PermanentRefusal=TRUE` 조건에서 `DrainTerminates`의 전제가 성립하지 않는다. 두 속성은 설정에 모두 들어 있으며, 원래 TLC가 그 조건에서 검사한 시간 속성 분기는 `CallerReturns` 한 개다. 최초 새 판독기는 모든 설정에 두 분기 로그를 요구해 중단됐다. 원래 수식과 원시 로그를 반영한 뒤 나머지 설정의 두 분기 및 이 설정의 한 분기를 모두 대조했다. 별도로 **도달성 증거 19개, 의도한 시간 속성 위반 2개, 오류 주입 검출 29개**의 보존 로그가 일치했다. 이 확인으로 기존 검사를 다시 실행하지 않고 원래 범위의 결과를 재사용할 수 있게 했다. 남은 원래 설정은 현재 실행 중인 `direct5`이며, 전체 판정과 최종 제품 소스·커밋 결합은 진행 중이다. [두 환경의 판독·비교 자료 4개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_ORIGINAL_MATRIX_READBACK_20261128_R1/verified-records.json) SHA256 `8a58d3a1352d2a6151550f120a03f117901781857dd9efdebfe479aca5f6c88e`.

`direct5` 종료 후 사용할 판독기를 기존 관측 2개·작업자 2명의 두 완료 기록으로 검증했다. Windows와 Ubuntu에서 각 파일 해시, 명령·프로세스 신원, 원래 16개 불변식과 두 속성의 설정, 고유 상태 10,020개·대기 0과 실제 Java 종료 코드 0을 동일하게 판독했다. 바깥 실행기의 당시 종료 코드 1도 보존했다. 현재 전체 탐색을 대상으로 한 판독기는 종료·자원 기록이 생기기 전이므로 코드 2를 반환했다. 원래 실행과 대시보드의 진행 기록은 별도로 확인했으며, 이 판독기는 후보 완료 근거를 읽는 데 사용한다. [종료 판독기와 검산 자료 4개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_DIRECT5_TERMINAL_READER_20261128_R1/verified-records.json) SHA256 `29b039cad4623e4442020e0e7a2270bd01d6e8a920f51df8ece71722a0e98056`.

[`TemperatureKeyFairGroups`](../../lean/Model/TemperatureKeyFairGroups.lean)는 정상 범위에서 축약 전이의 전후 값이 같을 때 원래 동작의 공정성 그룹도 같음을 증명했다. 생산·접수·콜백·발행·호출자 복귀는 각각 남겨 둔 상태 변화로, 파일 작업자 그룹은 위치가 바뀐 작업자로 식별한다. 원본 동작 33개의 변경 필드와 그룹을 대조했고, 조건을 충족한 조합 111개에서 불일치 0과 오류 주입 4개 검출을 확인했다. 전체 Lean 프로젝트는 **4,170개 선언·종료 코드 0**, 미완성 증명·추가 공리 0개였다. 이후에는 각 축약 전이의 원래 대표 상태에서의 실행 가능성을 이 그룹 판정과 결합해야 한다.

이전 원래 모델 시험이 연결한 제품 파일 7개 중 현재 5개가 달라졌다. 현재 7개 파일의 SHA256은 Windows R8 백엔드 1,684개 시험에서 사용한 입력과 모두 일치했다. 현재 Git HEAD 값은 기존 커밋을 식별하는 값으로 기록했다. 최종 커밋과 원본 모델의 대응은 확정 전이다. [그룹 증명·검사 로그·제품 입력 대조 11개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_KEY_FAIR_GROUPS_20261128_R1/verified-records.json) SHA256 `ddfa8c4f5cbe53568dfea1709fe5f5e6e23b3c33cb2803330590377c1ec17f5e`.

## 11.2 관측 5개와 작업자 3명의 대표 전이 대조 (2026-11-28)

원래 `direct5` 상수와 현재 전체 탐색에 고정된 모듈 6개를 읽어, 격리된 TLC 검사에서 원래 초기 상태부터 지정한 원본 동작을 실행했다. 첫 실행의 상태 쌍 6개를 보존하고 생산·동시 접수·콜백·데이터 작업·호출자 복귀를 더해 **총 11쌍**으로 검증을 확장했다. 각 쌍의 원래 상태는 영수증·대기 기록의 순서나 토큰 번호에서 달랐으며, 현재 후보의 상태 키는 같았다. 22개 대표 상태에서 매개변수를 포함한 동작 후보를 각 69개 확인했다. 각 쌍의 양쪽에서 실행 가능한 동작, 다음 상태의 키와 실제 공정성 그룹이 일치했다. 한쪽 대표 상태 기준 62개 동작이며 격리 탐색은 **778개 고유 상태, 대기 0, 종료 코드 0**으로 끝났다.

확인 동작에 영수증 순서에 따라 실행을 거부하는 조건을 격리 시험에 추가했다. 원래 동작의 두 대표 상태가 같은 키를 가지더라도 서로 다른 실행 가능 목록을 만들어 검산기가 검출했다. Windows와 Ubuntu에서 각각 원시 로그·입력 파일 SHA256·대표 상태와 검출 결과를 다시 대조했다. 판독 종료 코드는 모두 0이다. 이 결과는 지정한 원본 경로의 22개 대표 상태와 그 다음 동작에 적용한다. 실행 중인 전체 탐색과 전체 범위 대응 판정은 별도로 남아 있다. [실제 동작·오류 주입·원시 로그 및 판독 자료 22개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_REACHABLE_KEY_PAIRS_20261128_R1/verified-records.json) SHA256 `9d896ea4b5200681039a4290263541e690b468ff2f237a25919e77e60423e394`.

정상 범위의 영수증 모델에서는 저장 직전과 저장을 마친 뒤 모두 마지막 구간 기록 수가 최대 7개이며, 대기 중인 기록의 토큰은 최대 한 종류임을 증명했다. 요약 저장 완료와 ACK의 토큰 비교는 발행·대기 집합의 소속으로 복원된다. 원래 수식으로 재현한 입력 8개가 모두 일치했다. 원본의 발행 건수는 0으로 시작하고 새 원래 기록을 등록하는 `Publish`만 늘린다는 점도 고정된 소스에서 확인했다. [영수증 범위 증명](../../lean/Model/TemperatureHealthyReceiptTypes.lean)

영수증과 작업자 상태를 결합한 모형에서는 원래 동작의 조건과 작업자 갱신을 축약 키에서 계산할 수 있으면, 어떤 원래 대표 상태에서도 같은 이름·매개변수의 동작을 실행해 같은 다음 키를 얻는다. 한 전이의 공정성 그룹을 그대로 복원하는 정리까지 연결했다. 두 증명의 오류 주입 **6개를 모두 검출**했고, Lean 전체 프로젝트는 **4,347개 선언, 종료 코드 0**, 미완성 증명·추가 공리 0개였다. 이 결과를 원래 전체 모델에 적용하려면 모든 원본 동작의 조건과 상태 갱신을 결합 모형에 연결해야 한다. [전이 복원 증명](../../lean/Model/TemperatureFactoredProjection.lean) · [증명·원본 대조·검사 자료 24개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_FACTORED_PROJECTION_AND_TYPES_20261128_R1/verified-records.json) SHA256 `a8f3e4962205cc3cef149fd513990c6364e080ff84d4fff42ca3a2dc977d1ad5`.

## 11.2 원본 정상 동작 전체와 축약 전이 대응 (2026-11-28)

고정된 원본에서 유지한 동작 33개의 실행 조건, 작업자·발행자 상태 갱신, 영수증 연산을 분리했다. 분리한 규칙에서 이어지는 연산 88개를 검사했고, 생략한 순서나 개별 토큰 번호에 대한 직접 참조는 0곳이었다. 영수증 토큰을 직접 읽도록 바꾼 오류 주입을 검출했다. 원래 초기 상태에서 도달한 22개 대표 상태의 **실행 가능 여부 1,518개**, 원래 동작으로 실제 진행한 **상태 갱신 124개**가 분리한 규칙과 일치했다. 생성기의 처음 들여쓰기에서 TLC 구문 오류가 나 종료 코드 150을 기록했다. 들여쓰기를 바로잡은 두 격리 실행은 종료 코드 0이며, 판독기의 줄바꿈 비교를 정정한 뒤 Windows와 Ubuntu의 읽기 결과가 일치했다.

원래 동작 35개에서 정상 상태 범위가 유지되고, 원래 불변식 16개와 시간 속성 2개에서 같은 키의 판정값이 일치하는 경우를 각각 확인했다. 33개 동작의 조건·갱신과 여섯 공정성 조항을 앞서 검사한 전이 복원 정리에 적용했다. 원본에서 진단 동작 두 개는 한정된 횟수만 일어나며, 축약 실행을 원본으로 복원할 때는 필요한 최초 위치에서 거절을 한 번 끼워 넣어 이후 공정성 그룹의 실행 가능 여부를 일치시키는 방식을 확인했다. 자동 검사한 Lean 정리와 원래 소스의 경우 분석을 함께 사용했다. 현재 전체 탐색은 진행 중이며, 종료 원시 로그와 제품 소스·최종 커밋 결합은 아직 확인할 수 없다. [원래 실행 대응 검토](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LITERAL_SOURCE_EQUIVALENCE_20261128_R1/SFL_U08_11_2_LITERAL_ACTOR_20261128_R1/source-bridge-review.md) · [소스 증명·원시 실행·두 환경 판독 26개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_LITERAL_SOURCE_EQUIVALENCE_20261128_R1/verified-records.json) SHA256 `050fb83769ef9a3f7004748a80701b1792725775557301d83b8bd72a84a34665`.

## 11.2 현재 코드와 저장 실패 후 재시도의 근거 (2026-11-28)

이전 원래 모델과 함께 고정했던 제품 파일 7개 중 현재 5개가 변경됐다. 파이썬 구문 단위의 차이를 추적하고 현재 7개 파일이 R8 실행 입력에 기록된 SHA256과 일치함을 확인했다. 접수·소유권·종료·호출자 복귀 조건의 현재 코드 위치와 관련 R8 시험 ID를 대조했다. R8 입력 1,054개를 현재와 대조할 때 이후 갱신된 대시보드 파일 5개에서 해시가 달랐다. 최초 대조 명령은 이 차이에서 종료 코드 1을 반환했다. 변경 파일을 명시하고 백엔드 대조 범위를 확정한 도구는 종료 코드 0으로 끝났다.

R8 원시 로그의 1,684개 시험을 모두 확인했다. 탐색한 시험 파일 중 이미지 저장 영수증, 이미지 저장 근거, 온도 저장 근거를 검사하는 세 파일의 당시 내용 해시는 실행 입력 목록에 없었다. 상위 저장소의 Git 제외 규칙이 이 파일에 적용되는 동안 Python 시험 탐색에는 포함됐다. 같은 고정 Python 환경에서 해당 **33개 시험을 다시 실행해 33개 통과, 실패·오류·건너뜀 0, 종료 코드 0**을 확인했다. 재실행 전에 세 시험 파일의 바이트를 보존하고 실행 후 입력 해시와 원시 시험 ID를 대조했다. `.gitignore`에 검증한 세 파일만 예외로 추가해 이후 Git 검토와 입력 수집에 포함되도록 했다.

세 작업자가 만든 온도 기록 5건을 두 파일 구간에 나눠, 먼저 처리 중인 구간의 실제 파일 저장 직전과 직후에 각각 실패를 일으켰다. 재시도 대기 중 두 구간이 그대로 남았고, 먼저 저장이 확인된 구간의 기록 2건이 완료된 후 두 번째 구간을 더해 5건이 완료됐다. 저장 직후 실패한 경우 기존 파일의 식별값과 SHA256을 재확인해 그대로 사용했다. 두 경우에서 최종 원시 파일 2개씩을 독립적으로 읽어 중복·누락 0건과 대기 증거 0건을 대조했다. 실제 저장·확인 코드만 격리 실행했으며 애플리케이션 전체 종료와 무한 실행의 진행 보장은 별도 범위다.

현재 시험 소스·원시 실행·독립 판독을 묶어 40개 파일을 NAS에 보관하고 SHA256을 대조했다. 원래 전체 탐색의 종료, 전체 원시 결과의 Windows·Linux 판독과 최종 커밋 결합이 남아 **11.2는 진행 중**이다. [검산한 근거 목록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_PRODUCT_SOURCE_LINK_20261128_R1/verified-records.json) SHA256 `ae234a9d04145375e5defde5ecb0f7339de6e76af5c24f20cbf8b89a5a74abda`.

## 11.2 진행 중인 탐색의 복원 입력 점검 (2026-11-28)

06:54:46 KST에 끝난 중간 저장을 실제 Java 프로세스·명령·입력 SHA256과 연결했다. 고정된 TLC의 복원 바이트코드에서 대기열 헤더, 미리 읽는 파일, 작업자 기록과 두 시간 속성의 그래프를 확인했다. 저장 대기 **1,901,866개**는 **디스크에 저장된 1,892,352개**와 **메모리에서 저장한 9,514개**의 합과 일치했다. 미리 읽는 파일을 포함한 대기열 파일 **232개**, 작업자 파일 **8개**, 그래프 두 개의 저장 위치가 실제 파일 범위 안에 있었다. 직후 탐색 로그의 대기 **1,901,863개**는 계산이 이어진 시점의 집계다.

복원 입력은 **6,075,554,261바이트(5.66GiB)**로 산정했다. 현재 인덱스는 그래프 위치 파일로부터 다시 구성해야 하며, 그 과정의 새 저장 영역과 계산 중 작업 공간은 이 합계에 포함되지 않는다. 이전에 실제 복원한 소규모 저장점의 대기 436개를 같은 판독기로 재확인했다. 잘린 헤더, 빠진 파일, 위치 초과를 포함한 오류 주입 8종을 모두 검출했다. 판독기 시험과 실시간 읽기의 종료 코드는 각각 0이다. 최초 클래스 조사에서 작업자 클래스 이름을 잘못 지정한 원시 오류도 함께 보관했다.

이 점검은 현재 저장 입력의 존재, 길이와 배치를 확인한 결과다. 전체 대기열 레코드의 내용과 장시간 저장점의 실제 복원은 미검증이다. 06:55:20 기준 C: 여유는 61.79GiB로 실행 보호선 50GiB보다 11.79GiB 많았다. 현재 탐색은 같은 프로세스에서 이어지고 있다. [판독 도구·원시 결과·실행 자료 21개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_DIRECT5_RECOVERY_READINESS_20261128_R1/verified-records.json) SHA256 `86870ef0c9974900f655bb7fd0e9192b653bc7589a57dd97031fa23dda725b26`.

## 11.3 설치본에 사용할 의존성과 보존 설치본 사전 대조 (2026-11-28)

`deploy.ps1`이 실제로 사용하는 `requirements-build.txt`와 그 하위 입력에 대해 패키지 설치 모의 실행을 수행했다. Windows 출시 잠금 목록을 버전 제약으로 적용하고, SHA256을 확인한 휠 44개만 조회하도록 설정했다. 정상 실행에서는 **빌드 의존성 35개**가 확인됐고, 패키지별 버전·원본 경로·SHA256이 일치했다. 시험용 빈 휠 폴더에서는 외부 인덱스를 사용하지 않은 상태로 종료 코드 1을 반환했다. 첫 판독기는 이 실패의 출력이 버전 제약과 관련된 `ResolutionImpossible` 형태여서 확인에 실패했다. 그 형태를 확인하도록 고친 뒤 정상·오류 조건을 모두 확인했고 모의 실행 도구는 종료 코드 0으로 끝났다. 기존 Python 환경의 설치 목록은 실행 전후 일치했다.

Electron 44.3.0의 Windows x64 ZIP, NSIS 3.0.4.1과 NSIS 리소스 3.4.1 압축 파일을 로컬 도구가 지정한 해시와 대조했다. 잠긴 Playwright가 요구하는 브라우저 관련 파일 4종의 설치 표시는 개발 PC 캐시에 있었다. 실제 빌드는 별도 작업 경로에 브라우저를 준비하므로 해당 경로의 바이너리와 최종 번들 검산은 11.3에서 수행한다. 현재 운영 복귀용 1.0.32 설치본의 크기 164,158,258바이트와 승인 SHA256도 확인했다. 현재 작업 소스의 버전도 1.0.32이므로 새 빌드는 격리 경로, 실제 빌드 커밋, 설치본 SHA256으로 식별한다.

이번 작업은 의존성 해석과 기존 파일 검산이며, 실제 빌드와 설치는 선행 11.2 판정 및 최종 소스·커밋 결합 이후에 진행한다. [사전 검사·원시 로그·패키지별 근거 15개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_3_DEPLOY_INPUT_PRECHECK_20261128_R2/verified-records.json) SHA256 `87821c56900801bdd027da2f5e659c007e289c046efb83bc64baa9d4a65b4e3b`.

## 11.4 격리 설치에 사용할 종료·저장 판독 절차 검증 (2026-11-28)

격리한 개발용 프로세스 한 개에서 장비 통신을 합성 HTTP 응답으로 대체했다. 제품의 온도·이미지 수집과 실제 저장 작업자, 정상 종료 제어를 실행했다. 부모가 실제 자식 프로세스의 종료 코드 0을 관찰했다. 통합 CSV 두 행, 온도 행 한 개와 JPEG 한 개를 해당 추적에 대조했다. 세 경로와 종료·설정 세대별 저장 검사가 각각 `VERIFIED`였고 이미지 게시 잔량과 보류된 온도 복구 파일은 0이었다. 첫 시험은 실행 환경에서 종료 시작 증거 쓰기가 권한 오류로 중단돼 종료 코드 2를 남겼다. Windows에서 별도 시험 폴더로 환경을 고정한 후의 시험은 정상 종료했다.

온도·이미지·CSV의 추적을 하나씩 빼면 그 경로는 `NOT_EVALUATED`, 통합 결과는 `INCOMPLETE`와 종료 코드 1이었다. 세대별 저장 파일 목록을 뺀 종료 판독은 프로세스 정상 종료 범위에서 코드 0을 반환했으나 세대 저장 판정은 `NOT_EVALUATED`였다. 11.4에서는 실제 정상 종료, 세대별 저장과 세 출력 경로의 확인을 모두 요구한다. 개발용 프로세스는 빌드 커밋이 없어 설정 식별은 `NOT_EVALUATED`였다. 최종 설치본의 실제 빌드 신원 및 설치 전후 설정·기존 데이터 보존은 별도로 검사한다.

입력 파일 15개의 바이트가 같은 복사본으로 경로만 바꾸면 실제 CSV 기록의 원래 절대경로와 맞지 않아 세대별 저장 판독이 `INCOMPLETE`와 종료 코드 1을 반환했다. 따라서 11.4에서는 VM 원래 경로에서 먼저 종료·저장을 대조하고, 이후 영수증·원시 파일과 해시 목록을 회수한다. 고정된 원래 자료를 사용하는 독립 판독과 검사 소스 11개의 R8 해시 대조가 통과했다. 이번 실행에는 새 설치본이나 VM을 사용하지 않았다. [동일 실행의 원시 자료와 판독 결과 73개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_4_STORAGE_PREFLIGHT_20261128_R2/verified-records.json) SHA256 `8eb191743fbb4c4b1c61e14b4669f732e6071fc0e88af1d022a1873d2cc2b5c2`.

## 11.2 최종 커밋에 들어갈 시험 입력의 Git 체크아웃 대조 (2026-11-28)

현재 검증 소스 **1,057개**, Lean·TLA+ 검증 자료 **283개**와 Git 규칙 파일 두 개를 임시 인덱스와 임시 Git 객체 디렉터리에서 처리했다. 이전 해시 목록에서 빠졌다가 다시 시험한 세 파일도 모두 들어갔다. R7/R8와 추가 시험 기록의 SHA256을 읽어 현재 입력과 연결했고, 대시보드의 최신 검증 파일 다섯 개는 변경 후 기록을 사용했다. 임시 트리의 ID는 `774860c22df5e83fb88c36850dc39dc6bde81cfd`다. 실제 인덱스와 참조의 바이트는 실행 전후 일치했다.

같은 임시 트리에서 Windows의 CRLF 설정과 LF 설정으로 각각 **1,342개**를 체크아웃했다. Windows 설정에서는 **816개**, LF 설정에서는 **840개**의 SHA256이 현재 작업 파일과 일치했다. 나머지 차이는 각 파일의 CRLF를 LF로 바꿔 대조했을 때 모두 없어졌다. 원래 전체 탐색의 `TemperatureOutputHandover.tla`는 두 설정 모두 실행 입력과 SHA256이 같았다. 모델에 대응하는 제품 Python 파일 일곱 개는 두 체크아웃에서 구문 구조가 일치했다. 임시 체크아웃과 별도 판독은 각각 종료 코드 0이다.

이 결과는 최종 커밋 전에 줄바꿈 차이를 식별하기 위한 검사다. 최종 커밋 검산에서는 실제 빌드용 체크아웃의 바이트와 SHA256을 사용한다. 줄바꿈이 바뀐 자료의 원래 해시를 새 파일에 그대로 적용하지 않는다. 현재 전체 탐색의 종료, 원시 결과의 Windows·Linux 독립 판독과 최종 커밋 결합이 남아 있다. [파일별 원문 해시와 검산 자료 8개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_GIT_CANDIDATE_BYTES_20261128_R1/verified-records.json) SHA256 `8c9f8454c0c0e951579818e9e5ec4e1fa92a5f75f882abc0ec9355f11f3ec69c`.

## 11.2 최종 원시 로그와 시작 자료의 결합 판독 (2026-11-28)

최종 판독 도구가 NAS에 고정한 시작 명령·프로세스·모델 범위·로그 앞부분과 실제 실행을 먼저 대조하도록 확인했다. 완료가 기록되면 원래 판독의 대기열 0·실제 Java 종료 코드 0에 더해 두 시간 속성의 검사 시작과 완료, 전체 완료 문구와 마지막 집계 순서를 확인한다. 검사 엔진의 클래스가 실제로 로드된 경로와 프로세스가 끝난 뒤 자원 표본을 얻었다는 Windows 시각도 대조한다.

Windows와 Ubuntu에서 두 기존 소규모 실행을 각각 읽었다. 둘 다 **고유 상태 10,020개**의 같은 원시 결과와 종료를 확인했고 판독은 종료 코드 0이었다. 시작 명령 변경, 시간 속성 마감 순서 뒤집기, 종료 후 추가 오류, 집계 변경, 클래스 출처 변경·누락, 종료 전 자원 표본의 오류 7종은 두 환경이 모두 거부했다. 처음 Windows 실행은 판정 파일을 쓴 뒤 콘솔 출력 인자 오류로 코드 1을 반환했다. 출력 오류를 정정하고 실제 종료 코드까지 다시 확인했다.

현재 전체 탐색은 두 환경에서 시작 근거가 일치했고, 실제 종료와 자원 및 실행 제어 기록 네 개가 아직 없어 `TERMINAL_EVIDENCE_INCOMPLETE`와 코드 2를 반환했다. 이 결과는 판독 도구의 검증이며, 전체 모델의 최종 판정과 최종 커밋 결합은 진행 중이다. [판독·오류 검출 및 기존 시작 기록 참조 27개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_TERMINAL_BINDING_20261128_R1/verified-records.json) SHA256 `eb1a5b8c4e9ad1f1581ecc2dde33293d7589828477ed618cb86f7f5730bae13d`.

## 11.2 디스크 여유와 종료한 이전 계산 자료 보관 (2026-11-28)

이전에 승인한 계산 폴더 여섯 곳이 모두 정리된 상태임을 경로별로 확인했다. 개발 PC의 E:는 여유 68.85GiB인 FAT32 USB 볼륨이다. 이전 탐색의 그래프 파일 한 개가 5,818,081,280바이트이므로 현재 형식의 E:에 그대로 보관할 수 없다.

이번과 다른 이전 탐색의 Java PID와 시작 시각을 확인해 종료된 실행임을 대조했다. 보호선으로 중단된 종료 코드 1과 소유 작업 정리도 고정된 원시 기록에서 확인했다. 해당 실행의 `tlc-states` 폴더에 파일 **796개**, 논리 **14,435,066,020바이트**가 있었다. Windows 핸들로 실제 할당 **14,436,642,976바이트(13.45GiB)**와 각 파일의 링크 수 1을 확인했다. 이 값은 현재 C:에 차지한 공간이며 실제 회수 공간은 향후 정리 때 다시 측정한다.

07:30:21 KST에 시작한 NAS 보관은 **08:19:34 KST에 종료 코드 0**으로 끝났다. **794개**를 새로 복사해 원본과 NAS 사본의 SHA256을 파일별로 대조했고, 기존 그래프 위치 파일 **2개**는 두 위치의 SHA256이 일치해 재사용했다. 총 **796개·14,435,066,020바이트**이며 소요 시간은 **49분 13초**였다. 별도 판독에서 원본과 NAS 경로, 바이트 수, 재사용한 사본의 SHA256과 종료 기록을 다시 확인했다. 원래 실행은 중단 판정으로 기록하며, 그 계산 자료는 현재 탐색의 저장점과 별도다. C: 공간 회수에는 이 폴더에 대한 별도 정리 절차가 필요하다. [파일별 보관 목록](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_OBSERVER_STATES_ARCHIVE_20261128_R1/verified-records.json) SHA256 `c2b9480d0dbb1c05e7342bc9a0488dd65c17883c9fa594fbd5141348362f6664` · [별도 판독과 실행 원문](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_OBSERVER_STATES_ARCHIVE_20261128_R1/closeout/archive-closeout.json) SHA256 `808e02069c319cec520d72f74d80087313d643ed868f17b274ea9e6f96994ce2`.

## 11.2 현재 탐색의 고정 입력 복원 목록 (2026-11-28)

현재 실행의 고정 입력 7개와 검사 엔진 및 원래 설정 자료 26개를 기존 NAS 사본과 대조했다. 클래스 21개와 TLC JAR는 실제 실행에 사용한 경로의 원본과 기존 ZIP 내부 파일을 각각 읽어 SHA256을 확인했다. 파일 33개의 보관 경로, ZIP 내부 이름, 크기, SHA256을 하나의 목록에 기록했다. 기존 사본은 전부 재사용했다. 읽기 전용 대조와 목록 기록 실행이 각각 종료 코드 0이었고, PowerShell에서 보관 목록과 검사 도구의 SHA256을 다시 확인했다.

이 목록의 범위는 실행 전 고정된 자료다. 현재 탐색의 열린 계산 파일과 종료 결과는 실행이 끝난 뒤 확인한다. [복원 목록과 검산 도구](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_DIRECT5_FROZEN_INPUT_REUSE_20261128_R1/verified-records.json) SHA256 `92035202eb737325089a2137659a0be8b11cd18a24441d6000dcf075d07ab71f`.

## 11.2 상태 탐색 완료와 두 시간 속성 검사 시작 (2026-11-28)

08:57:40 KST에 원래 프로세스에서 생성 212,685,340개, 고유 상태 27,443,386개, 대기 0을 기록했다. 같은 시각 TLC가 전체 상태 공간에서 `DrainTerminates`와 `CallerReturns` 두 분기 검사를 시작했다. 시간 속성 판정은 해당 검사의 종료 원문과 실제 종료 코드가 기록된 뒤 대조한다.

마지막 탐색 기록에는 분당 처리율이 없었다. 대시보드가 이 줄을 읽지 않아 이전 대기 수 59,928개를 계속 표시하는 문제를 회귀 시험으로 재현했다. 로그 판독을 보완한 뒤 HTTP 시험 20개와 브라우저 검증이 모두 종료 코드 0이었다. 로컬 대시보드를 다시 실행해 실제 대기 0, 고유 상태 27,443,386개, 시간 속성 검사 진행을 확인했다. [대시보드 원시 시험·실제 화면 검증 자료 11개](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_DASHBOARD_TEMPORAL_20261128_R1/verified-records.json) SHA256 `3cee7253cfe8aa008da7a860d48a9fe0f32977e26aea5012f7a8e78fb69bab1a`.

종료 후 사용할 NAS 보관 도구는 앞서 종료한 소규모 실행의 99개 파일을 대조했다. 그중 자원 표본 44개는 ZIP 내부에서 각각 SHA256을 다시 확인했다. 아직 실행 중인 전체 검사 자료의 보관은 도구가 거절했다. 현재 실행의 고정 입력과 시작 자료 11개는 기존 NAS 사본과 일치해 종료 자료를 보관할 때 재사용한다. [보관 도구와 독립 판독](Z:/SmartFactory_v2_next/verification/20261128/U08_11_2_TERMINAL_ARCHIVE_PREFLIGHT_20261128_R1/verified-records.json) SHA256 `77e457ecfb222dc30cb708d81a21bee49250dad11a9a1f7c79eeef2e35c1a201`.
