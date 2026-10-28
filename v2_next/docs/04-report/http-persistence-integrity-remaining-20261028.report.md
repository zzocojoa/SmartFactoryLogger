# 현재 코드 기준으로 남은 작업

재점검: 2026-10-28 18:21 KST · 브랜치: `codex/production-release-risk-validation-20261010`

검토 기준은 HEAD `24352320` 이후의 종료 객체·세대 증거 분리 변경이며 아래 소스 해시와 수행 기록으로 식별한다. 함수 본문·호출부·관련 시험·기존 실행 로그·Task Master 상태·실제 원격 Git ref를 대조했다. 아래는 [HTTP 저장 무결성 r4 계획](../01-plan/features/http-persistence-integrity.plan.md)에 따라 **앞으로 진행해야 할 U02–U09, 총 8개 묶음**이다. 하위 단계는 진행 중 1개와 대기 38개, 합계 39개다. 이는 작업 분해 수이며 결함 39건이나 기능 완료율을 뜻하지 않는다.

`구현 보완`은 실제 코드에 부족한 처리를 확인한 항목, `검증 보완`은 결함이 확정되지 않았지만 해당 경계의 완료 근거가 부족한 항목이다. 완료된 행동은 다시 할 일에서 제외하고 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)을 참조한다. **현재 구현 중인 단계는 U02/2.3뿐이며, 다른 항목들이 동시에 수정 중인 것은 아니다.** 문서 재점검 이후 승인된 구현을 재개해 이전 스레드 종료 변경의 회귀와 종료 코드 기록을 마무리했다. Task Master 2.3 상태와 서버는 변경하지 않았다.

다음 작업은 **U02/2.3의 미확정 owner 상한 경계·같은 실제 경로 인계·종료 경쟁·스풀 예산 검증**이다. 정상 경로 복귀와 일시 쓰기 실패 후 복구 인계는 재사용 가능한 근거가 있다. 정상 저장이 끝난 이전 스레드 종료는 `04f50b46`에 커밋했다. 후속 변경은 종료가 확인된 큐·writer·키 인덱스를 회수하고 세대 증거를 별도로 보존한다. 미확정 owner는 8개 자원 예산에 남는다. 중단된 미확정 owner의 상한 경계, 같은 실제 경로의 별칭/스풀 인계와 종료 경쟁을 이어서 확인해야 한다.

검토 시 작업 트리 파일 바이트의 식별값(SHA256):

| 파일 | SHA256 |
|---|---|
| `backend/FacilityData/drivers/spot_api.py` | `98146f86e6cc35178c84dcf58e00ad44ba8e2d9725f2e7be0846a8c9b025a632` |
| `backend/FacilityData/spot_observation_fact.py` | `a1e4cb3805cc087170bee0a0c499aeed7b1ec9fce29ec1fdd09a2dd723b2e9ce` |
| `backend/FacilityData/spot_observation_queue.py` | `c0fc7190b5a0d7886f354ac91d667474b0e50b6b8cd6a35af81b90f40a394576` |
| `backend/tests/test_spot_observation_fact.py` | `b08203d1b6b1a8c2ba08b155a9cccbb9e05ab3305c6f424b92ed36cd96ffe42c` |
| `backend/tests/test_temperature_fact_queue.py` | `6f6aeb21a24ac0ce389c35597abda533f4678529a441e97dd36c3477ecf134c5` |
| `backend/tests/test_shutdown_closeout_regression.py` | `4316fe7478e9b8260f985ad56666ba0676d407c338f7fd0bb04dc2561c6a986c` |
| `.taskmaster/tasks/tasks.json` | `477b4da24d5a51a909a9702fd8b8e583530128202625a6a25555229ab11101e9` |

이 저장소는 `core.autocrlf=true`다. 위 값은 실제 작업 트리 파일 바이트의 SHA256이다. Git blob의 LF와 작업 트리의 CRLF를 같은 hash로 취급하지 않는다. 후속 변경의 실제 소스·시험 바이트를 이 해시로 식별한다. 아래 코드 줄 번호도 이번 재점검 시점 기준이다.

## 남은 작업 목록

| ID | 해야 할 작업 | 구분 | 남은 Task Master 단계 | 완료를 막는 이유 |
|---|---|---|---|---|
| U02 | 온도 원시 기록의 설정·저장 경로 전환 완성 | 구현·시험 보완 | 2.3–2.4 (2개) | 경로별 스풀/별칭·미확정 담당자 경계·전체 마감이 남음 |
| U03 | 필수 CSV 메타데이터의 현재 저장 상태 연결 | 구현 보완 | 3.1–3.3 (3개) | sidecar 실패가 현재 required 저장 상태에 독립적으로 반영되지 않음 |
| U04 | 온도·이미지까지 포함한 생산–접수–저장 대조 완성 | 구현 보완 | 8.1–8.6 (6개) | CSV 범위 검증은 있으나 세 저장 경로의 전체 대조 계약은 미완성 |
| U05 | 남은 임시 메모리·이력 비용과 접수 전 지연 계측 | 구현·검증 보완 | 7.1–7.4 (4개) | 현재 payload 예산으로 전체 메모리·처리 지연을 설명할 수 없음 |
| U06 | 공개 상태·화면·검증기의 새 계약 연결 | 구현·검증 보완 | 9.1–9.5 (5개) | 내부 저장 상태와 화면/최종 판정 사이의 연결이 미완성 |
| U07 | 파일 교체·저장 담당자 교체·시작 중단의 경계 검증 | 검증 보완 후 필요 시 수정 | 4.1–4.3, 5.1–5.3, 6.1–6.3 (9개) | 기존 정상 복구/종료 시험으로 아래 경계까지 입증되지 않음 |
| U08 | 17개 명세의 증거 대응과 최종 통합 검사·빌드 | 검증·산출물 미완료 | 10.1–10.3, 11.1–11.4 (7개) | 남은 수정 이후 최종 소스 전체의 검사와 새 설치본 근거가 필요 |
| U09 | 검증된 최종 작업 브랜치의 master 통합 | 통합 미완료 | 12.1–12.3 (3개) | 작업 브랜치와 master가 분리돼 있으며 로컬 후속 변경도 원격 미반영 |

## U02 — 설정 변경 전후 온도 fact의 경로·세대 분리

**남은 범위:** 2.3의 잔여 작업과 2.4. 새 경로 접수·off→on·이전 실패 보존은 [2.1](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.1-completion-verification.json)·[2.2](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.2-completion-verification.json) 근거를 재사용한다. 공유 접수 건수는 `8f8c74d4`와 [2.3 부분 검증](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-shared-count-verification.json), 기존 payload/디코딩/writer 예약의 세대 합산은 [공유 메모리 검증](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-shared-bytes-verification.json)을 재사용한다.

**확인한 코드:** [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) L252 `_get_spot_observation_queue`, L319 `_storage_pressure_samples`, L3838 `get_spot_observation_fact_manifest_summary`; [spot_observation_queue.py](../../backend/FacilityData/spot_observation_queue.py) L103 `_FactQueueBudget`, L198 `owners`, L449 `manifest_summary`, L479 `close`, L506 `request_retirement`, L732 `_run`.

실제 코드에서 남은 부분은 다음과 같다. owner는 파일 쓰기와 복구를 맡는 큐·writer를 뜻하며, 세대는 설정 변경 전후의 저장 계약을 구분하는 번호다.

- **2.3 / 디스크 스풀:** `_spool_fact`는 writer 자신의 `spool_storage_usage()`로 한도를 검사한다. 이전/현재 세대가 같은 실제 경로를 다시 사용할 때 예약·미복구량·반환을 일관되게 관리하고 중복 계산과 한도 우회를 검증해야 한다. r4의 디스크 상한은 **저장 경로별 64MiB**이므로, 서로 다른 경로까지 합쳐 프로세스 전체 64MiB로 바꾸라는 뜻은 아니다. 건수와 기존 메모리 예약은 이미 공유하며, 미예약 읽기 버퍼·sidecar 메모리는 U05 범위다.
- **2.3 / 압력의 잔여 경계:** 공유 capacity·pending 건수·bytes 전달은 검증했다. owner 정리·경로 재사용을 추가할 때 세대별 실제 목적지와 공유 점유를 유지하고, 닫힌 이전 목적지를 공유 예산만으로 다시 필수로 취급하지 않는 경계를 함께 확인한다.
- **2.3 / owner 수와 경로 재사용:** 현재 작업 트리에는 경로가 바뀔 때 `previous_owner.request_retirement()`를 호출하는 수정이 있다. 정상 저장을 끝낸 이전 스레드의 종료를 다시 구현할 필요는 없다. 후속 변경은 동시 실행 스레드를 8개로 제한한다([검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-owner-limit-verification.json)). 후속 [종료 객체 분리 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-owner-retention-verification.json)에서는 세대 증거를 남기고 종료한 큐·writer를 회수했다. 미확정 owner를 상한에서 제외하지 않는 코드도 연결했으나, 이미 중단된 미확정 owner의 상한 경계 검증은 남는다. 불확실 파일·동시 종료에서도 안전하게 인계하고 원래 세대·미복구 자료·실패 근거를 보존하며 담당자 수와 불필요한 보관 상태의 증가를 제한해야 한다. 일시 쓰기 실패 후 인계 근거는 [기존 검증](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-path-recovery-verification.json)을 재사용한다.
- **2.4 / 종료 대조:** `close`는 현재·이전 실행 객체를 순회하고 종료 세대의 상태도 대조하지만, manifest 조회는 현재 큐 경로만 허용한다. 이전 큐의 manifest는 파일 크기·수정 시각을 보관하므로 같은 경로에 새 세대가 append한 경우와 구분해야 한다. 모든 세대의 실제 파일 범위·ID·잔량·미확정 자원을 대조하고 반복 전환 및 전환과 종료가 겹치는 경우를 검증해야 한다.

**해야 할 일:** 변경 전에 접수한 자료는 이전 경로·계약으로 마감하고, 변경 뒤 접수한 자료는 새 경로·세대로 연결한다. 이전/현재 owner의 가용성·미해결 상태·종료 결과를 구분하되 건수/bytes 예산은 합산한다. owner를 무제한 늘리거나 새 접수를 계속 거절하는 것만으로 경로 전환 완료를 선언하지 않는다.

**완료 조건:** 기존 경로 전환 시험을 유지하면서 반복 전환·A→B→A·이전 경로 쓰기 실패에서 합산 한도를 지키고, 중복 owner 없이 복구를 이어가며, 모든 세대의 파일/ID가 최종 manifest와 일치해야 한다. 이전 실패 또는 미종료 자원이 있으면 정상 완료로 처리하지 않는다. RV04/RR-T02와 연결한다.

**이어서 할 순서:** 2.3 세대별 상태와 합산 예산·owner 수 제한 → 2.4 전체 세대 종료·파일 대조. 새 경로 저장만 고치고 이전 큐의 잔량·실패를 버리면 U02 완료가 아니다.



## U03 — 필수 sidecar의 저장 상태를 실제 제어에 연결

**확인한 코드:** [repository.py](../../backend/FacilityData/repository.py) L1751 `_write_v2_sidecar`, L2092 부근 쓰기 예외 처리, L4089 `get_storage_pressure_samples`.

sidecar는 CSV와 함께 저장하는 `.metadata.json` 설명 파일이다. 이미 존재하면 생성 함수에서 건너뛰며, 쓰기 실패는 warning으로 기록된다. 현재 상태 제공부는 CSV 목적지와 trace를 합치지만 필수 sidecar의 쓰기 실패·복구 상태를 별도 required 상태로 합치지 않는다. `_close_v2_file`와 종료 validator에는 메타데이터 대조가 이미 있으므로, 메타데이터 검증 전체가 없다는 뜻은 아니다.

**해야 할 일:** sidecar가 필수인 계약에서는 같은 설정 세대·CSV 파일에 결합된 상태를 제공한다. CSV 폴더가 정상이라는 이유로 sidecar 실패를 정상으로 처리하지 않으며, 필요한 파일의 누락·불일치·복구 상태를 독립 owner 검사와 종료 판정에 연결한다. 비활성/legacy 계약을 소급 변경하지 않는다.

**완료 조건:** CSV 쓰기 성공/sidecar 실패, 기존 sidecar의 누락·변경, sidecar만 복구되는 경우를 실제 파일로 확인한다. 새로운 자료 유입이나 UI 요청 없이 가용성이 갱신되고 과거 실패는 남아야 한다. [기존 sidecar 최종 검증 시험](../../backend/tests/test_csv_logger_service.py) L148·L249 등은 재사용한다. 이들은 이미 있는 **종료 후 대조 검사**이며, 이번 잔여 항목은 **현재 저장 가용성 연결**이다. RR-T02/FR-T01 및 7단계와 연결한다.

## U04 — 온도·이미지의 ID별 대조와 전체 무결성 판정

**확인한 코드:** [spot_observation_queue.py](../../backend/FacilityData/spot_observation_queue.py) `enqueue_detailed`·`snapshot`, [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_maybe_enqueue_spot_image_capture`·`_enqueue_spot_image_capture_locked`·`_write_spot_observation_fact_async`, [persistence_validation.py](../../backend/FacilityData/persistence_validation.py) L894–925.

온도 fact 접수 결과는 개별 영수증과 집계/로그에 남지만, 비활성인 실제 호출부는 바로 반환한다. 이미지도 접수 결과·저장/실패 계수와 종료 증거가 있으나, 모든 생산 ID의 정책 제외·거절·접수·필수 출력별 결과를 신규 계약으로 묶은 전체 대조는 남아 있다. CSV 독립 검증기의 범위는 `CSV_ADMISSION_AND_REQUIRED_SINK_EVIDENCE`이고 전체 `data_integrity_status`는 아직 `NOT_EVALUATED`다.

**해야 할 일:** CSV에 구현한 대조를 유지하면서 온도 관측과 이미지 취득의 생산 시작/종료 경계, 제외/거절 범위, 접수 ID, 실제 fact/JPEG, 복구 잔량과 추적 증거를 연결한다. 재시도 횟수를 새 관측/취득 수로 더하지 않는다. ID별 세부 설명 한도를 넘으면 집계는 보존하고 상세는 INCOMPLETE로 남긴다.

**완료 조건:** 첫·중간·마지막 거절, 자료만 있고 fact 없음, 같은 hash의 서로 다른 취득, 종료 경쟁, 세대 변경, 증거 저장 실패를 최종 파일과 대조할 수 있어야 한다. 기존 [이미지 파일 검사](../../scripts/validate_spot_image_files.py) L119는 선택한 fact와 복사된 이미지 하위 트리를 검사하므로 재사용하되, 이것만으로 전체 생산 범위 검증을 대신하지 않는다. 계획 2·4단계, RV02–RV05/RV09/RR-T03과 연결한다.

## U05 — 예산 밖 비용과 접수 전 지연 확인

**확인한 코드:** [spot_observation_fact.py](../../backend/FacilityData/spot_observation_fact.py) `_seen_keys`·L468 `_pending_fact_exists`·L1038 `_load_manifest_state_from_output`·L1132 `_extend_manifest_digest`, [repository.py](../../backend/FacilityData/repository.py)·L1751, [spot_observation_queue.py](../../backend/FacilityData/spot_observation_queue.py) `enqueue_detailed`, [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_enqueue_spot_image_capture_locked`.

- 온도 fact 초기 읽기/추가 hash 읽기의 1MiB 버퍼, sidecar JSON 생성 등은 현재 pending payload 예약만으로 모두 설명되지 않는다. 실제 중첩 사본을 확인해 계획이 요구하는 임시 payload 범위에 포함한다.
- `_seen_keys`, spool 파일별 사전, Python 컨테이너와 이력 인덱스는 계획대로 별도 계측해야 한다. 현재 `_seen_keys`는 **ID→내용 해시 사전**이므로 이 추가 비용도 포함한다. 복구 시 기존 파일 전체를 작은 청크로 재검산하는 비용도 측정한다. 작은 읽기 버퍼가 전체 재검산 시간을 제한한다는 뜻은 아니다. 이미 제한한 payload 상한을 프로세스 RSS 상한으로 표현하지 않는다. 계획은 기존 과거 키 인덱스에 임의의 새 고정 한도를 요구하지 않는다.
- 큐 접수 시각은 직렬화가 끝난 뒤 기록되는 경로가 있다. 직렬화/설정 잠금/접수 전 처리에서 지연돼도 현재 pending 예정 시각만으로는 그 구간을 관찰할 수 없다. 접수 전 비용을 별도 계측하고 실제 수집 유지에 영향을 주는지 확인한다.

**완료 조건:** 실제 경계 크기·반복 복구·이력 증가에서 payload, workspace, 별도 인덱스/객체 비용과 처리 지연을 구분한 결과가 있어야 한다. 새 온도 관측이 유지되고, 메모리 부족이나 추적 한도 초과가 원래 ID의 명시적 결과로 남아야 한다. 종료 세대의 보존 정보와 새 등록부 순회 비용도 별도로 계측한다. 실행 객체 회수는 이 비용이 0이라는 뜻이 아니다. 기존 예산 시험을 재사용하며 RV01/RV02/RV09/RR-T01/RR-T03의 남은 범위를 연결한다.

U02는 **여러 세대가 같은 한도를 공유하는 처리**, U05는 **한도에서 빠진 임시 메모리와 별도 이력 비용·지연의 계측**이다. 같은 일을 두 번 수행하는 항목으로 계산하지 않는다.

## U06 — 화면과 공개 판정 계약 완성

**확인한 코드:** [service.py](../../backend/FacilityData/service.py) L551 `_spot_temperature_health`, [SpotWidget.tsx](../../frontend/src/domains/FacilityData/components/widgets/SpotWidget.tsx) L23, [spotService.types.ts](../../frontend/src/domains/FacilityData/api/spotService.types.ts) L3, [field_operational_assessment.py](../../scripts/field-v1028/field_operational_assessment.py) L83–97, [persistence_validation.py](../../backend/FacilityData/persistence_validation.py) L900.

기존 health에는 freshness·온도 fact 일부 상태가 있고 이미지에는 억제 헤더/parser가 있다. 화면에도 [관측 시각 보정](../../frontend/src/domains/Observability/hooks/useSystemViewModel.health.ts)과 [SPOT 상태 표시](../../frontend/src/shared/utils/commBadge.ts)가 있다. 현장 평가 도구에도 `diagnostic_reference_ms`와 `operational_budget: null`의 구분이 이미 있다. 이 기능들을 다시 만들라는 뜻이 아니며, 남은 일은 이를 새 저장 계약 전체와 일관되게 연결하는 것이다.

**해야 할 일:**

- 현재 목적지 가용성, 복구 대기, 과거 무결성, 설정 세대·출력별 상태·단계 지연·dispatch/억제 의미를 공개 스키마와 소비부에 연결한다.
- 화면에서 온도 값이 최신인지와 저장에 실패했는지를 구분해 확인할 수 있게 한다.
- 기존 poll ID·관측 시각을 유지하며 새 관측과 같은 관측의 반복 참조를 최종 검증기까지 연결한다.
- 실제 설정·출처·build·도구 버전과 허용 목록 fingerprint를 계약에 연결한다. 인증정보와 원본 센서 URL을 새 공개 진단 필드에 노출하지 않는다.
- 기존 200/500ms 필드의 호환 의미를 보존한다. budget 없음·flags 비활성·설치본 불명·계약 불일치·증거 누락을 신규 PASS로 채우지 않는다.

**완료 조건:** 같은 온도의 서로 다른 poll 10건은 관측 10건, 같은 poll을 참조하는 통합 행 10개는 관측 1건/참조 10개로 설명된다. 화면·API·종료 manifest·검증기가 같은 계약을 해석하고 위 미평가 조건을 보존한다. 기존 ID 자체가 없다는 뜻은 아니다. 계획 6·7단계와 RR04/FR02/IC02–IC04 소비 계약에 연결한다.

## U07 — 아직 완료로 인정할 수 없는 파일·생명주기 경계

다음은 **이번 검토에서 운영 장애로 확정한 항목이 아니다.** 실제 구성요소를 사용한 경계 시험으로 먼저 판정하고 실패하는 부분만 수정한다. Task Master 4.1–4.3은 이미지 reader/owner, 5.1–5.3은 spool append/unlink, 6.1–6.3은 시작·재시작 경계다.

| 경계 | 현재 코드에서 확인한 범위 | 남은 검증·완료 조건 |
|---|---|---|
| 이미지 fact 초기 읽기 | [spot_image_fact.py](../../backend/FacilityData/spot_image_fact.py) L703은 초기 읽기의 `OSError`를 재시도 가능한 미준비 상태로 남긴다. L757/L598의 초기 hash/행 reader에는 온도 fact의 `_initial_fact_reader`와 같은 닫기 불확실성 구분이 없다. | 파일 열기 직전/도중 교체와 reader 닫기 오류를 구분한다. 자원 해제가 불확실한 상태가 자동 재시도 성공으로 지워지지 않아야 한다. 기존 transient read/시도 사이 교체 시험은 재사용한다. |
| 이미지 owner 교체 | [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_get_spot_image_capture_writer`는 새 writer를 전역에 설치하고, `_spot_image_capture_worker`가 이전 writer의 retention scan을 닫는다. 정상 교체와 worker 최종 정리 실패 시험은 이미 있다. | 교체 도중 이전 scan의 close 실패, 이전 세대 미확정 상태를 가진 채 목적지 변경을 실제 owner로 확인한다. 이전 자원/실패 근거를 잃거나 새 owner를 정상으로 오인하지 않아야 한다. 단순히 “owner close가 없다”고 판정하지 않는다. |
| spool append·완료 삭제 경쟁 | [spot_observation_fact.py](../../backend/FacilityData/spot_observation_fact.py) L569 `_flush_spool`·L718 `_spool_fact`는 기존 stamp 검사 후 append하거나 완료 segment를 unlink한다. 짧은 쓰기·닫기 실패·읽기 중 교체 검사는 이미 있다. | 마지막 검사와 실제 append/unlink 사이의 교체, unlink 실패를 재현한다. 다른 파일에 append/삭제하지 않고 원래 미해결 근거를 유지해야 한다. 전체 spool 복구가 미구현인 것으로 취급하지 않는다. |
| 시작 실패·취소와 비-poll 잔여 task | [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_start_spot_poll_loop`는 잔여 poll/monitor 등을 검사한다. journal 초기화의 `to_thread` await는 monitor 시작 try 이전에 있고, diagnostics/internal-temperature만 살아 있는 경우의 별도 선행 검사는 없다. | 실제 시작 중 취소/예외, poll은 끝났지만 다른 producer가 남은 상태의 재시작을 검사한다. task·writer·monitor 중복, 이전 종료 기록 초기화, 미정리 자원 방치가 없어야 한다. [기존 lifespan·monitor 시험](../../backend/tests/test_spot_api.py)과 구분해 실제 남은 자원까지 대조한다. |

FR-T01/RR-T02와 계획 3·5단계의 초기화·종료·복구 계약에 연결한다. 이미 수정된 “종료 중 poll을 정상 실행으로 재사용” 문제를 다시 미수정 항목으로 올리지 않는다.

재사용할 실제 시험은 [test_csv_image_startup.py](../../backend/tests/test_csv_image_startup.py)의 초기 읽기 재시도·worker 최종 정리 실패, [test_spot_image_retention.py](../../backend/tests/test_spot_image_retention.py)의 정상 owner 교체, [test_temperature_fact_queue.py](../../backend/tests/test_temperature_fact_queue.py)의 spool 읽기 전후 파일 교체다. 이 시험들의 존재를 확인했으나, 그것만으로 위의 **교체 중 close 실패·append/unlink 직전 경쟁·부분 시작 취소**가 검증됐다고 확대하지 않는다.

## U08 — 남은 명세의 증거 연결, 최종 검사와 설치본

**해야 할 일:** 17개 추가 명세를 각 기대 결과별로 코드·시험·실행 결과에 연결하고 남은 U02–U07 이후의 최종 상태를 검사한다. 이것은 “17개 시험을 모두 새로 만들거나 모두 처음부터 실행”하라는 뜻이 아니다.

| 명세 묶음 | 최종 완료에 필요한 남은 연결 |
|---|---|
| RV01/RV02/RV09, RR-T01 | 완료된 U01 근거와 U04/U05의 장기 실패·복구·거절 범위·단계 지연을 잇는 종합 증거. 기존 budget/controller/3회 복귀 시험은 재사용 |
| RV03/RV04/RV05/RV06, RR-T02 | 기존 CSV 출력 분리·고정 행 시험을 재사용하고 U01–U04의 온도 fact/메타데이터/설정 전환까지 대조 |
| RV07, RR-T03, FR-T01 | 실제 owner의 초기화/복구/큰 capture 시험을 재사용하고 U02/U03/U07의 교체·필수 파일·불확실 경계를 연결 |
| RV08, RR-T04, FR-T02/FR-T03/FR-T04 | dispatch gate·다른 센서 캐시 차단·실제 effect/timer 시험을 재사용하고 U06의 공개/복원 계약 및 최종 회귀 결과와 대응 |

[useSpotViewModelEffects.test.ts](../../frontend/src/domains/FacilityData/hooks/useSpotViewModelEffects.test.ts)에는 실제 visibility/config effect를 쓰는 검사가 이미 있다. `useSpotViewModel.integration.test.ts`의 effect mock만 보고 실제 effect 시험 전체를 미구현이라고 판단하지 않는다. FR-T04와 RR-T04의 같은 근거를 독립 성공 실적으로 중복 계산하지 않는다.

**최종 완료 조건:**

1. 각 미완료 항목의 실패 재현 → 최소 수정 → 관련 회귀 결과와 남은 제한이 기록돼 있다.
2. 최종 소스에서 [package.json](../../package.json)의 `npm run health`와 변경한 검증 도구의 실제 pytest/PowerShell 절차가 통과한다. 실행 명령·종료 코드·전체 출력·소스 식별자를 보존한다.
3. [scripts/deploy.ps1](../../scripts/deploy.ps1)의 프런트 빌드/PyInstaller 경로와 [package.json](../../package.json)의 `dist` 설치본 생성 경로를 검토해, 최종 소스로 새 산출물을 만들고 bundle·installer hash, build commit 및 설치/기동/정상 종료 검증을 연결한다. `deploy.ps1`은 portable/ZIP 생성도 하므로 이것만 실행하고 NSIS 설치본까지 확인했다고 보고하지 않는다.
4. 기존 승인 운영 설치본과 새 개발 산출물을 구분한다. 이 문서는 서버 설치·새 운영 승격이나 기존 120분 현장 관찰의 자동 반복을 지시하지 않는다.

**기존 검증을 재사용할 수 있는 범위:** [경로 복귀 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-path-return-verification.json)의 276개·exit 0은 그 기록에 결합된 이전 소스의 결과다. 이전 스레드 종료 변경은 [현재 검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-idle-retirement-verification.json)으로 구분한다. 앞선 실행의 종료 코드를 회수하지 못해 관련 검사를 다시 실행했으며 **278개·0 skip·119.807초·exit 0**, ruff·mypy exit 0을 확인했다. 소스·명령·환경·로그 해시와 종료 코드 파일을 결합했다. 후속 [실행 스레드 예산 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-owner-limit-verification.json)은 현재 소스의 279개·0 skip·120.542초·exit 0 및 ruff·mypy exit 0이다. 종료 객체 분리 후 [확대 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-owner-retention-verification.json)은 fact·큐·압력·SPOT·종료·CSV **499개·0 skip·317.297초·exit 0**, ruff·mypy exit 0이다. **전체 health·17개 명세 전체·최종 설치본 검증은 여전히 미완료**다.

**F01 때문에 대기할 작업은 없다.** 해당 자료는 [시험용 CSV](C:/Users/user/Downloads/Codex_Temperature_20260909_Goal_Package/fixtures/F01_startup_and_poll1.csv)이며 실제 장비나 신규 현장 수집물이 아니다. 이번에 존재·SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`를 재확인했다. [시험 코드](../../backend/tests/test_temperature_fact_queue.py) 의 F01 시험은 `TEMPERATURE_GOAL_PACKAGE`가 없을 때 건너뛰도록 되어 있다. 위 기존 276개 검사 기록에는 이 환경변수가 지정돼 있다. 시험은 저장 초기화가 지연되는 동안 온도 수신·게시·CSV 기록이 계속되는지 확인하며, 원래 현장의 시간 성능을 재현했다고 주장하지 않는다. 최종 health 때도 같은 환경변수를 지정하면 되므로 사용자 자료 준비는 필요 없다.

```powershell
# U08 최종 소스에서 실행할 때 사용. 이번 문서 점검에서는 실행하지 않음.
$env:TEMPERATURE_GOAL_PACKAGE='C:\Users\user\Downloads\Codex_Temperature_20260909_Goal_Package'
npm run health
```

backend 시험의 APPDATA/config 격리는 `health:backend:test`가 호출하는 [run_backend_unittest.cjs](../../scripts/run_backend_unittest.cjs)에서 설정한다. 직접 Python 시험을 실행할 때에는 해당 실행기의 APPDATA/config 환경도 먼저 맞춘다.

## U09 — master 통합

2026-10-28 재점검에서 `git ls-remote --heads origin codex/production-release-risk-validation-20261010 master`(exit 0)와 로컬 ref를 확인했다.

- 로컬 HEAD: `480336c33b8e99aa386df4a334c5d2552e478935`와 위에 구분한 미커밋 변경.
- 원격 작업 브랜치: `896727c2220f44b557a44917a8f633739144ec58`
- 로컬·원격 master: `eb9af6f1398d588733f3f1884411e2612496d267`

`git rev-list --left-right --count master...HEAD`는 이번 재점검에서 `0 520`이었다. master 통합과 후속 로컬 변경의 원격 반영은 완료되지 않았다. 이 숫자는 기능의 완료율이나 필요한 새 커밋 수가 아니다.

**해야 할 일:** U01–U08의 최종 결과를 갖춘 뒤 남은 변경을 커밋하고, 로컬에만 있는 수정과 함께 검토해 master에 통합·원격 반영한다. 충돌이 있으면 해결한 최종 트리에서 영향받는 검사를 다시 수행한다. 기존 원본 자료·보호 stash·승인 운영 태그/설치본은 유지한다. 이미 끝난 원격 작업 브랜치 생성과 upstream 연결을 다시 할 필요는 없다.

## 진행 순서와 문서 종료 기준

실행 단계·선행 관계·완료 조건은 [Task Master 실행 계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md)과 `.taskmaster/tasks/tasks.json`에 있다. 등록 총수는 상위 12개·하위 45개다. **현재 하위 단계는 완료 6개(1.1–1.4, 2.1–2.2), 진행 중 1개(2.3), 대기 38개다.** 상위 작업 1은 완료, 2는 진행 중이며 3–12는 대기다. 남은 하위 단계는 39개이며 이 수는 기능 전체의 완료율이 아니다.

기존 승인 계획의 순서 **U02 → U03 → U07 → U05 → U04 → U06 → U08 → U09**를 유지한다(Task Master 상위 2→12). 다음은 **U02/2.3의 미확정 owner 상한 경계, 같은 실제 경로 인계·종료 경쟁, 경로별 스풀 예산의 세대 간 일관성**이다. U07은 먼저 경계 시험을 수행하고 결함이 확인된 부분만 수정한다. 한 번에 하나의 행동을 검증하고 같은 파일과 owner 상태를 동시에 변경하지 않는다. 이 문서로 신규 시험이나 서버 배포 범위를 추가하지 않는다.

Low Signal 물리 시험, 서명 인증서 확보, 사용 보류하기로 승인된 과거 손상 자료의 전면 복구, 이미 완료·예외 승인된 화면 관찰의 반복은 이 개발 작업의 미완료 목록에 다시 올리지 않는다. 새 필수 사용자 입력은 현재 확인되지 않았다. 서버 적용은 최종 개발 산출물과 별도로 적용 범위를 확인한다.

각 항목은 실제 코드 변경 또는 검증 결과, 해당 commit, 실행 명령/종료 코드, 완료 조건 충족 근거가 갖춰진 뒤 이 목록에서 내린다. 사용자 승인만으로 미검증을 PASS로 바꾸지 않는다. 문서 점검 시에는 코드·Task Master 상태·서버를 변경하지 않았다. 이후 구현 재개에서 수행한 회귀 검산은 U08의 근거 문단과 수행 기록에 별도로 구분했다. 파일 해시 7개·당시 로컬 문서/근거 링크 45개·주요 함수 위치 11곳·잔여 단계 수·F01 해시의 대조는 PASS(exit 0), `git diff --check`도 exit 0이었다. **이 문서의 정리가 끝났다는 것과 U02–U09 개발 작업이 끝났다는 것은 다르다.**
