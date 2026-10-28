# 실제 코드 기준 미완료 작업

재점검 기준: 2026-10-28 22:40 KST · 브랜치: `codex/production-release-risk-validation-20261010`

문서 재점검 당시 HEAD: `6cbb0f014b164c80586a8e56dd7cb6bf1df59bf0`와 미커밋 U03/3.2 시험. 22:40의 문서 점검에서는 제품 코드·시험·Task Master 상태를 수정하지 않았다. **후속 구현 갱신(23:10 회귀 완료): 최초 sidecar 쓰기 실패의 무유입 복구를 구현했다.** 최종 소스와 539개 회귀 근거는 [구현 검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-idle-verification.json)에 연결한다. 3.2 전체는 진행 중이다. 별도 데이터 설계 감사 문서는 보존했다.

이 문서는 **지금 진행해야 할 미완료만** 관리한다. 완료 이력은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에 둔다. 코드에 이미 반영된 처리를 다시 구현 과제로 넣지 않으며, 검증이 부족한 경계를 확정된 결함으로 표현하지 않는다.

**기존 실행계획의 미완료는 U03–U09의 7개 묶음, 하위 단계 36개다.** 현재 U03/3.2가 진행 중이며 나머지 35개 단계는 대기다. 이 수는 [현재 작업 목록](../../.taskmaster/tasks/tasks.json)의 분해 수이며 결함 수나 기능 완료율이 아니다. [단계별 실행계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md)의 표는 최초 등록 시점의 목록이므로 현재 상태로 읽지 않는다.

추가로 확인한 **수집 주기 설정 반영 결함 A01**은 기존 36개에 포함된 것으로 세지 않고 아래 별도 조치 항목에 기록한다. 기존 온도 시험의 경로 불일치는 U08의 전체 검사 선행 작업에 포함한다. 새로운 분석·딥러닝 기능을 이 구현 계획의 필수 작업으로 임의 추가하지 않는다. 이전 재점검의 원본 해시는 [R5](../../.taskmaster/reports/remaining-code-audit-20261028-r5.json)에 그대로 보존한다.

## 실행할 목록

| 순서 | ID / 남은 단계 | 해야 할 일 | 현재 부족한 근거·처리 |
|---|---|---|---|
| 1 | U03 / 3.2–3.3 | 필수 CSV 설명 파일의 복구·종료 판정 완성 | 최초 쓰기 실패 복구는 구현. 갱신·마감 복구와 파일 경계·종료 대조가 남음 |
| 2 | U07 / 4.1–6.3 | 파일 교체·정리 실패·시작 중단 경계 검증 | 아래 경계는 결함 확정 전 시험이 필요함 |
| 3 | U05 / 7.1–7.4 | 예산 밖 메모리와 접수 전 지연 보완·계측 | 읽기/메타데이터 임시 사본, 이력 비용, 직렬화·잠금 지연 |
| 4 | U04 / 8.1–8.6 | 온도·이미지·CSV의 생산부터 저장까지 독립 대조 | 현재 독립 검증기는 CSV 범위이며 전체 무결성은 미평가 |
| 5 | U06 / 9.1–9.5 | 저장 상태를 공개 API·화면·판정 도구에 연결 | 최신 온도와 저장 성공 여부를 구분하는 전체 계약이 미완성 |
| 6 | U08 / 10.1–11.4 | 시험 경로 정합성·명세 대응표·최종 전체 검사·새 설치본 검증 | 기존 poll 시험의 목적지 불일치와 최종 전체 검사가 남음 |
| 7 | U09 / 12.1–12.3 | 검증된 변경의 master 통합·원격 반영 | 로컬 후속 변경이 원격 작업 브랜치·master에 미반영 |
| 별도 | A01 / 기존 36개 밖 | 수집 주기 변경의 저장값·실행값 불일치 수정 | 설정 파일 1.0초 / 실행값 0.2초인 재현과 원인 코드 확인 |

`구현 보완`은 부족한 코드 처리를 확인한 항목이다. `검증 보완`은 해당 경계의 완료 증거가 부족하다는 뜻이며, 운영 장애가 발생했다는 단정이 아니다. 각 항목은 아래 완료 조건을 충족한 뒤 목록에서 내린다.

## U03 — CSV 설명 파일의 현재 저장 상태 연결

sidecar는 CSV와 함께 저장하는 `.metadata.json` 설명 파일이다.

**현재 코드와 남은 범위:** [repository.py](../../backend/FacilityData/repository.py)의 `_record_csv_sidecar_write_failure`는 최초·갱신·미완료 표시 쓰기 실패를 원래 경로·설정 세대의 미해결 상태에 기록한다. `get_storage_pressure_samples`는 이를 `csv_v2_metadata`의 `blocked` 상태로 전달한다. 이 처리는 재구현 대상이 아니다. [실제 파일 시험](../../backend/tests/test_csv_logger_service.py)의 `test_required_sidecar_failure_blocks_storage_pressure`와 `test_required_sidecar_refresh_failure_blocks_original_destination`에서 최초 실패·정상·비활성·v1, A→B 갱신 실패와 정상 대조군을 확인했다. 상태 조회에는 파일 I/O가 없고 A·B 데이터가 각각 한 번 저장된다.

실제 fact writer 때문에 이전 경로의 마감을 유예한 경우도 `test_deferred_sidecar_failure_keeps_original_generation`으로 확인했다. 최초 쓰기 실패는 `_retry_csv_sidecar_if_due`가 원래 CSV 신원·내용·세대를 유지해 복구하고 실제 metadata 대조 뒤 미해결 상태를 해제한다. **갱신·미완료 표시 실패의 복구와 계속적인 필수 파일 확인은 남아 있다.** `_write_v2_sidecar`의 기존 파일 처리도 내용 확인 없이 건너뛰므로 추가 보완 대상이다. [종료 검증기](../../backend/FacilityData/persistence_validation.py)의 metadata 해시·내용·계약 검사는 재사용한다.

**현재 확인 범위:** `test_required_sidecar_recovers_without_arrivals`를 실제 파일 내용으로 관찰하도록 고쳐 [예상 실패](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-idle-red-r2.log)를 먼저 확인했다. 수정 후에는 경로 변경·sidecar OFF 뒤에도 새 입력/상태 조회 없이 원래 metadata가 복구되고, CSV 바이트와 과거 실패가 보존된다. 기존 설명 파일 단독 생성 호출도 유지한다. [최종 회귀](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-idle-regression-r2.log)는 539개·0 skip·exit 0이다. 파일 교체·읽기/닫기 오류·예산·backoff·종료 경계의 전용 검증은 이어서 진행할 범위이며, 이 결과만으로 3.2–3.3을 완료하지 않는다.

**남은 작업**

- **3.2:** 초기 실패 복구의 경계 검증을 마치고 갱신·미완료 표시 실패의 복구 및 계속적인 실제 파일 확인에 연결한다. 실패 당시 계약·내용·파일 신원을 유지하며, 나중 설정이나 오래된 최초 내용을 다른 갱신의 복구로 대신 쓰지 않는다. 실제 복구 확인 전에는 미해결 상태를 지우지 않고 과거 실패는 보존한다.
- **3.3:** 누락·손상·교체·설정/날짜 전환을 종료 검증기와 대조한다. 다른 파일의 정상 상태를 빌려 성공 처리하지 않는다.

**완료 조건:** 위 조합을 실제 파일로 검증하고 현재 상태와 종료 판정이 일치한다. 비필수·legacy 계약을 소급 변경하지 않는다.

## U07 — 먼저 시험으로 판정할 경계

다음은 **미확정 경계**다. 시험에서 실패한 부분만 최소 수정한다.

| 단계 | 실제 코드에서 확인한 위치 | 남은 시험과 완료 조건 |
|---|---|---|
| 4.1–4.2 | [spot_image_fact.py](../../backend/FacilityData/spot_image_fact.py) `_initialize_manifest_state`, [spot_image_fact.py](../../backend/FacilityData/spot_image_fact.py) `_read_fact_rows`, [spot_image_fact.py](../../backend/FacilityData/spot_image_fact.py) `_read_fact_digest` | 이미지 fact 초기 파일 열기 직전/도중 교체, reader 닫기 오류. 일시 읽기 오류와 자원 해제 불확실성을 구분하고 다른 파일을 정상 자료로 채택하지 않는다. |
| 4.3 | [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_get_spot_image_capture_writer`, [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_spot_image_capture_worker` | 목적지 변경으로 writer가 교체되는 도중 이전 retention scan 닫기가 실패하는 경우. 이전 자원·실패 근거 유실 및 잘못된 새 available 판정이 없어야 한다. |
| 5.1–5.3 | [spot_observation_fact.py](../../backend/FacilityData/spot_observation_fact.py) `_spool_fact`, [spot_observation_fact.py](../../backend/FacilityData/spot_observation_fact.py) `_flush_spool` | 마지막 검사와 append/unlink 사이 파일 교체, 삭제 실패와 재시도. 다른 파일 변경·삭제 및 동일 관측 중복 저장 없이 원래 미해결 자료를 보존한다. |
| 6.1–6.3 | [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_start_spot_poll_loop` | journal 초기화 await 중 취소/예외, poll은 끝났지만 diagnostics/internal-temperature 작업만 남은 상태의 재시작. 실제 task·writer·monitor와 종료 기록을 대조한다. |

이미 있는 [초기화·정리 실패 시험](../../backend/tests/test_csv_image_startup.py), [정상 owner 교체 시험](../../backend/tests/test_spot_image_retention.py), [spool 읽기 전후 교체 시험](../../backend/tests/test_temperature_fact_queue.py), [lifespan·monitor 시험](../../backend/tests/test_spot_api.py)은 재사용한다. 예를 들어 `test_failed_owner_cleanup_blocks_initializer_replacement`는 초기화 실패 뒤 worker 정리 실패를 확인하며, 위 **목적지 변경 중 writer 교체**와는 실행 경로가 다르다.

## U05 — 메모리 범위와 접수 전 지연

**남은 작업**

- **7.1 / 구현·검증:** [spot_observation_fact.py](../../backend/FacilityData/spot_observation_fact.py) `_load_manifest_state_from_output`와 [spot_observation_fact.py](../../backend/FacilityData/spot_observation_fact.py) `_extend_manifest_digest`의 최대 1MiB 읽기 사본을 실제 중첩 수명에 맞게 예산에 반영한다.
- **7.2 / 구현·검증:** sidecar JSON 생성 등 임시 metadata 사본 비용을 반영한다. 공유 참조를 중복 청구하지 않는다.
- **7.3 / 계측:** `_seen_keys`의 ID→내용 해시 사전, spool 인덱스, Python 객체, 종료 세대 증거와 등록부 순회 비용을 별도로 측정한다. U02의 이전 범위 해시 읽기·최종 전체 파일 대조·게시 보호 구간의 이름 교체, U03의 파일별 미해결 metadata 상태 비용도 포함한다. payload 한도를 프로세스 전체 메모리 상한으로 표현하지 않는다.
- **7.4 / 계측 후 필요 시 수정:** [spot_observation_queue.py](../../backend/FacilityData/spot_observation_queue.py) `enqueue_detailed`는 직렬화 후 접수 시각을 기록한다. 직렬화·설정 잠금·접수 전 처리 지연과 접수 이후 대기를 분리해 온도 수신 유지 여부를 확인한다.

**완료 조건:** 경계 크기·반복 복구·이력 증가에서 실제 사본/객체 비용과 처리 지연을 설명한다. 계획의 0.5초/기본 3초 poll·1초 증거 flush 시험 조건에서 원래 예정 시각을 재시도로 늦추지 않으며, 거절·계측 부족은 원래 ID에 연결한다. 과거 키 인덱스에 근거 없는 새 고정 한도를 추가하지 않는다.

## U04 — 온도·이미지·CSV 전체 무결성 대조

**코드 근거:** [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_write_spot_observation_fact_async`는 비활성일 때 반환하고 접수 거절을 로그에 기록한다. [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) `_enqueue_spot_image_capture_locked`에는 정책 제외·한도 거절 결과가 있다. [persistence_validation.py](../../backend/FacilityData/persistence_validation.py) L900의 검증 범위는 `CSV_ADMISSION_AND_REQUIRED_SINK_EVIDENCE`이며 `data_integrity_status`는 `NOT_EVALUATED`다. 이는 전체 검증을 이미 통과했다는 뜻이 아니다.

**남은 작업**

- **8.1–8.2:** 온도·이미지의 생산 시작/끝, 정책 제외, 접수, 최종 거절을 ID별로 대조한다. 저장된 ID의 최소/최대값만으로 기대 범위를 만들지 않는다.
- **8.3:** CSV 출력별 결과, JPEG와 이미지 fact, 데이터와 추적 증거의 성공·실패를 분리한다. 일부 저장 성공을 전체 성공으로 처리하지 않는다.
- **8.4:** 실제 CSV·fact·JPEG·내용 해시로 누락·중복·손상·같은 ID 다른 내용을 독립 검증한다. 재시도를 새 취득으로 세지 않고 같은 이미지 hash의 서로 다른 취득 ID는 보존한다.
- **8.5:** 종료와 접수 경쟁, 이전 세대 잔량, 마감 manifest를 연결한다. U02의 세대별 마감 결과를 재사용한다.
- **8.6:** 상세 추적 한도 초과 시 집계는 유지하고 상세 판정은 INCOMPLETE로 남긴다. legacy·증거 누락을 PASS로 채우지 않는다.

**완료 조건:** 첫·중간·마지막 거절과 JPEG만 존재/fact만 존재하는 경우까지 설명 가능해야 한다. [기존 이미지 파일 검증기](../../scripts/validate_spot_image_files.py)는 선택한 fact와 이미지 하위 트리 대조에 재사용하되 전체 생산 범위 검증을 대신하지 않는다.

## U06 — 공개 API·화면·검증기 계약

**코드 근거:** [service.py](../../backend/FacilityData/service.py) `_spot_temperature_health`는 freshness·일부 저장 상태를 제공한다. 그러나 프런트 소스에는 `observation_persistence` 소비가 없고 [SpotWidget.tsx](../../frontend/src/domains/FacilityData/components/widgets/SpotWidget.tsx)는 온도/임계 상태를 표시한다. [관측 freshness 처리](../../frontend/src/domains/Observability/hooks/useSystemViewModel.health.ts)와 [이미지 억제 헤더 타입](../../frontend/src/domains/FacilityData/api/spotService.types.ts)은 이미 존재한다.

**남은 작업**

- **9.1:** 설정 세대·build·도구 버전·설정 출처와 허용된 fingerprint를 공개 계약에 연결한다. 인증정보·원본 센서 URL은 새 필드에 노출하지 않는다.
- **9.2:** 현재 가용성/복구 대기/과거 실패, 필수 출력별 상태, 실제 발송과 억제를 API·소비부에서 같은 의미로 해석한다.
- **9.3:** 최신 온도가 표시되면서 저장에는 실패한 상태를 화면에서 구분한다. 기존 freshness·이미지 timer·URL 정리는 유지한다.
- **9.4:** 같은 온도의 서로 다른 poll 10건=관측 10건, 같은 poll 참조 10행=관측 1건/참조 10건을 최종 검증까지 잇는다.
- **9.5:** 기존 200/500ms 참고값과 승인된 운영 budget의 의미를 구분한다. budget 없음·기능 비활성·build 불명·계약 불일치를 신규 PASS로 처리하지 않는다.

**완료 조건:** API·화면·종료 증거·검증기의 해석이 일치한다. [현장 평가 코드](../../scripts/field-v1028/field_operational_assessment.py)의 기존 `diagnostic_reference_ms`/`operational_budget` 구분을 재사용한다.

## U08 — 최종 명세 대응·검사·설치본

**남은 작업**

- **10.1–10.3:** RV01–RV09, RR-T01–RR-T04, FR-T01–FR-T04의 17개 명세를 기대 결과별 코드·시험·로그·소스에 연결한다. 이미 충족한 근거를 재사용하고 빠진 조건만 보완한다. [실제 visibility/config effect 시험](../../frontend/src/domains/FacilityData/hooks/useSpotViewModelEffects.test.ts)을 누락하지 않으며 같은 근거를 RR-T04/FR-T04의 별도 성공 실적으로 중복 집계하지 않는다.
- **11.1 선행 시험 정비:** [test_temperature_followup_polling.py](../../backend/tests/test_temperature_followup_polling.py)의 `run_loop`는 `facts.csv`에 queue를 만들지만 실제 `_spot_observation_fact_path`는 `spot_observation_fact.csv`를 선택한다. 파일명뿐 아니라 목적지 교체 시 생기는 실제 owner의 종료·정리까지 맞추고 원본 시험을 재실행해야 한다. [분리 재검사 로그](../../.tmp_data_quality_audit_20261028/failure-recheck.log)는 7개 실행에 failures=3/errors=3을 기록한다. 관련 poll 시험·driver 소스 해시는 당시와 현재가 같다. [파일명만 메모리에서 맞춘 진단](../../.tmp_data_quality_audit_20261028/fixture-path-diagnostic.log)의 6개 통과는 원본 시험 통과가 아니며, 이 실패를 운영 자료 유실로 단정하지 않는다.
- **11.1–11.2:** 남은 수정 후 최종 소스의 `npm run health`와 변경 검증 도구의 실제 pytest/PowerShell 검사를 실행한다. 명령·종료 코드·전체 로그·소스 식별자를 남긴다.
- **11.3–11.4:** 최종 프런트/PyInstaller/NSIS 산출물을 만들고 격리 환경에서 설치·기동·데이터 보존·정상 종료를 확인한다. [deploy.ps1](../../scripts/deploy.ps1)의 portable/ZIP과 [package.json](../../package.json)의 `npm run dist` NSIS 설치본을 구분한다.

**현재 전체 통과를 주장할 수 없는 이유:** 최신 [3.2 회귀 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-idle-verification.json)의 539개·0 skip·exit 0은 CSV·온도 fact/queue·압력·SPOT API·PLC·stage5의 7개 백엔드 모듈이다. 위 `test_temperature_followup_polling.py`와 프런트·Electron·전체 QA/빌드는 포함하지 않는다. 앞선 450개 및 90개 분리 검사와 수를 합산하지 않는다. **최종 전체 검사·17개 명세 대조·새 설치본 검증은 미완료다.**

**자료 준비 때문에 대기하지 않는다.** F01은 [이미 보유한 시험 CSV](C:/Users/user/Downloads/Codex_Temperature_20260909_Goal_Package/fixtures/F01_startup_and_poll1.csv)다. [시험 코드](../../backend/tests/test_temperature_fact_queue.py)의 `TEMPERATURE_GOAL_PACKAGE` 조건이 없으면 이 한 시험을 건너뛴다. 파일 존재와 SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`를 이번 점검에서 재확인했다. 초기 fact 파일 읽기가 지연돼도 온도 poll·게시·CSV 기록이 계속되는지를 저장된 원시 입력과 시험용 지연으로 확인하는 자료다. 원래 현장의 당시 성능을 재현하는 시험은 아니다. **사용자가 새 파일을 준비하거나 장비를 조작할 필요는 없다.** 최종 검사에서는 아래 환경을 지정한다.

```powershell
$env:TEMPERATURE_GOAL_PACKAGE='C:\Users\user\Downloads\Codex_Temperature_20260909_Goal_Package'
npm run health
```

이는 **향후 최종 검사 명령**이며 이번 문서 점검에서 전체 health를 실행한 것은 아니다. backend APPDATA/config 격리는 [공식 실행기](../../scripts/run_backend_unittest.cjs)가 설정한다. 직접 Python 검사를 실행할 때에도 같은 격리를 적용한다.

## U09 — 최종 master 통합과 원격 확인

이번 점검의 `git ls-remote --heads origin codex/production-release-risk-validation-20261010 master`는 exit 0이다. 다음은 이번에 실제 조회한 ref다.

| 대상 | 확인한 commit |
|---|---|
| 로컬 작업 HEAD | `6cbb0f014b164c80586a8e56dd7cb6bf1df59bf0` + 미커밋 U03/3.2 시험·문서 |
| 원격 작업 브랜치 | `896727c2220f44b557a44917a8f633739144ec58` |
| 로컬 master | `eb9af6f1398d588733f3f1884411e2612496d267` |
| 원격 master | `eb9af6f1398d588733f3f1884411e2612496d267` |

`master...HEAD` 차이는 `0 / 542`이다. 이 숫자는 기능 수가 아니다. 원격 작업 브랜치 이후의 로컬 후속 커밋은 원격 작업 브랜치나 master에 반영되지 않았다. 미커밋 시험·문서는 소유 작업과 근거를 확인해 통합해야 하며, 다른 작업의 미추적 문서를 일괄 commit하지 않는다.

**남은 작업:** 12.1에서 U01–U08 완료 근거·변경 diff·산출물 신원을 검토하고, 12.2에서 master 통합과 영향 검사를 수행한다. 12.3에서 원격 반영·실제 HEAD·최종 증거의 일치를 확인한다. 충돌 해결로 코드가 바뀌면 영향받는 검사·빌드 근거를 갱신한다. 원본 자료·보호 stash·기존 운영 설치본을 보존한다.

## A01 — 별도 확인된 수집 주기 설정 반영 결함

**분류:** 재현 기록과 원인 코드가 있는 기존 결함. 현재 Task Master의 36개 단계에 등록된 것으로 간주하지 않는다. 이 문서에서는 조치 필요성을 기록하며 제품 수정이나 계획 상태 변경은 하지 않는다.

[Configuration_DB_Manager.py](../../backend/Configuration/Configuration_DB_Manager.py)의 `_build_values`는 새 INI 대신 기존 `config.INTERVAL_SEC`으로 `system.interval_sec`를 구성한다. `apply_changes`의 비교 키는 `system.intervalsec`여서 생성 키와도 다르다. [설정 저장 경로](../../backend/Configuration/service.py)의 `update_config`는 파일 저장 뒤 이 reload/apply 경로를 사용한다.

[기존 격리 재현](../../.tmp_data_quality_audit_20261028/interval-probe.json)은 요청·파일 1.0초, 실행값·스냅샷 0.2초, `apply_interval` 호출 0회, `restart_required=false`다. 당시 [소스 해시](../../.tmp_data_quality_audit_20261028/recheck-source-hashes.json)의 Configuration manager와 현재 바이트가 같다. 이 점검에서는 재현을 새로 실행하지 않았다.

**남은 조치:** INI 읽기와 변경 키를 일치시키고, 설정 저장→실행값→실제 수집 간격→응답의 적용/재시작 안내까지 검증한다. SPOT 쪽도 `_spot_poll_loop`가 시작할 때만 간격을 계산하므로, 실행 중 설정 변경의 실제 적용 시점과 안내를 별도 시험으로 확정해야 한다. SPOT의 동적 적용 문제는 정적 확인 단계이며 통합 주기 재현과 합쳐 통과/실패 수를 세지 않는다. 현재 운영 수집 주기를 임의 변경하거나 SPOTViewer 기본값을 복사하는 작업은 아니다.

## 확인 범위·사용자 조치·완료 판단

현재 실행 지점은 **U03/3.2의 최초 쓰기 실패 복구 구현·관련 회귀 검증까지**다. 남은 복구·파일 경계와 3.3을 이어가고 이후 기존 계획의 표 순서로 진행한다. 나머지 대기 항목을 동시에 수정 중이라고 표현하지 않는다. A01은 별도 발견 사항으로 관리한다.

**지금 필요한 사용자 조치는 없다.** 코드·시험 정비, 최종 검사와 문서 대조는 개발 PC에서 진행할 일이다. F01 자료 부족이나 장비 시험 장비 부재를 이 작업의 대기 사유로 사용하지 않는다. 향후 서버 적용은 이 로컬 구현·검증 완료와 구분한다.

22:40 문서 점검은 코드/시험 검색·함수 읽기, Task Master 45개 단계 상태 대조(완료 9·진행 1·대기 35), 기존 로그·소스·F01 SHA256 확인, 로컬/원격 Git ref 조회였다. 당시 로컬 링크 47곳·함수/시험 이름 27개와 해시·단계 대조, `git diff --check`가 exit 0이었다. 이후 구현은 위 별도 검산 기록의 539개 회귀·ruff·mypy(13개 소스) exit 0과 연결한다. 전체 health·최종 빌드·서버 검증은 실행하지 않았다.

현재 확인한 주요 파일 식별값:

| 파일 | SHA256 |
|---|---|
| `backend/FacilityData/repository.py` | `9f59717e6f1381b3f4f3992bd9213e27b4db7802a11abc63c4ef656b18d2afb8` |
| `backend/tests/test_csv_logger_service.py` | `ff9640cdaa63c55fe178952c2529088d280bc9be59c94d2f706ce32d7cb6c2c2` |
| `backend/FacilityData/drivers/spot_api.py` | `8ea6a04a8da0447a34fd79d45b775d3b96ce3e2225ff0953a07d45ff6da4ff49` |
| `backend/tests/test_temperature_followup_polling.py` | `a59d9d5de2ea2383e99c34441d5601679330c330f2f48bae15c8dfcc56289e42` |
| `backend/Configuration/Configuration_DB_Manager.py` | `6268cf4e44f7e62c0794a43df2abf0a4847b515e4db72d84fe10ccbeaaaeae58` |

Low Signal 물리 시험, 서명 인증서 확보, 사용 보류 승인된 과거 손상 자료의 전면 복구, 이미 완료·예외 수용한 화면 관찰의 반복은 이 목록에 추가하지 않는다. 서버 설치·운영 승격·전체 백업·120분 현장 관찰 반복도 이 문서의 자동 후속 작업이 아니다.

문서 점검의 완료와 U03–U09 구현 완료는 구분한다. 실제 파일·ID·종료 상태와 관련 검사 근거를 갖춰야 작업을 완료 처리하며, 승인만으로 미검증을 PASS로 바꾸지 않는다.
