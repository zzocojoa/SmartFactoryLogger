# 실제 코드 기준 미완료 작업

재점검 기준: 2026-10-28 21:16 KST · 브랜치: `codex/production-release-risk-validation-20261010`

이 문서는 **지금 진행해야 할 미완료만** 관리한다. 완료 이력은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에 둔다. 코드에 이미 반영된 처리를 다시 구현 과제로 넣지 않으며, 검증이 부족한 경계를 확정된 결함으로 표현하지 않는다.

**관리상 남은 항목은 U02–U09의 8개 묶음, 하위 단계 38개다.** U02/2.4는 구현·개별 검증 이후의 완료 근거 정리와 최종 대조가 남았고, U03–U09의 37개 단계는 대기 상태다. 38개는 작업 분해 수이며 발견된 결함 수나 기능 완료율이 아니다. 기존 [r4 계획](../01-plan/features/http-persistence-integrity.plan.md)과 [단계별 실행계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md)의 범위를 유지한다.

검토 대상은 HEAD `27488a797dd8c3e4659f6b1fae4c5fc4b7bb1e52`와 기존 미커밋 시험 1개(`test_temperature_fact_queue.py`의 81행 추가)다. 함수 본문·호출부·시험·회귀 로그·Task Master 상태·실제 원격 ref를 확인했다. 파일 SHA256·근거 위치·남은 단계와 이번 검사 결과는 [재점검 기록 R4](../../.taskmaster/reports/remaining-code-audit-20261028-r4.json)에 고정한다. R1–R3는 당시 상태의 증거로 보존한다. 이번 작업은 문서 점검이며 제품 코드·기존 시험·Task Master 상태를 변경하지 않았다.

## 실행할 목록

| 순서 | ID / 남은 단계 | 해야 할 일 | 현재 부족한 근거·처리 |
|---|---|---|---|
| 1 | U02 / 2.4 | 완료 조건 대조·증거 정리·미커밋 시험 반영 | 아래 구현과 개별 시험은 확인됨. 통합 완료 기록과 단계 종료가 남음 |
| 2 | U03 / 3.1–3.3 | 필수 CSV 설명 파일의 저장 실패·복구 상태 연결 | sidecar 실패가 현재 필수 저장 상태에 독립적으로 반영되지 않음 |
| 3 | U07 / 4.1–6.3 | 파일 교체·정리 실패·시작 중단 경계 검증 | 아래 경계는 결함 확정 전 시험이 필요함 |
| 4 | U05 / 7.1–7.4 | 예산 밖 메모리와 접수 전 지연 보완·계측 | 읽기/메타데이터 임시 사본, 이력 비용, 직렬화·잠금 지연 |
| 5 | U04 / 8.1–8.6 | 온도·이미지·CSV의 생산부터 저장까지 독립 대조 | 현재 독립 검증기는 CSV 범위이며 전체 무결성은 미평가 |
| 6 | U06 / 9.1–9.5 | 저장 상태를 공개 API·화면·판정 도구에 연결 | 최신 온도와 저장 성공 여부를 구분하는 전체 계약이 미완성 |
| 7 | U08 / 10.1–11.4 | 명세 대응표·최종 전체 검사·새 설치본 검증 | 부분 회귀 결과를 최종 전체 통과로 사용할 수 없음 |
| 8 | U09 / 12.1–12.3 | 검증된 변경의 master 통합·원격 반영 | 로컬 후속 변경이 원격 작업 브랜치·master에 미반영 |

`구현 보완`은 부족한 코드 처리를 확인한 항목이다. `검증 보완`은 해당 경계의 완료 증거가 부족하다는 뜻이며, 운영 장애가 발생했다는 단정이 아니다. 각 항목은 아래 완료 조건을 충족한 뒤 목록에서 내린다.

## U02 — 온도 저장 세대 마감의 완료 근거 정리

**남은 작업**

- **2.4 / 완료 조건 대조:** 경로 전환·동일 경로 재사용·이전 세대 미복구·전환과 종료 경쟁·전체 파일/ID/manifest 대조의 근거를 하나의 완료 기록에 연결한다. 실제 실행한 시험 범위와 해당 소스를 함께 고정한다.
- **2.4 / 변경 정리:** 기존 미커밋 시험 `test_logger_closeout_preserves_unresolved_previous_destination`을 검토·커밋하고, 위 대조를 마친 뒤 Task Master 2.4 및 부모 U02의 상태를 갱신한다. 현재 상태는 계속 `in-progress`다.

**재구현하지 않을 코드:** [spot_api.py](../../backend/FacilityData/drivers/spot_api.py) L3847의 `get_spot_observation_fact_manifest_summary`는 모든 목적지와 이전 파일 범위를 검산한다. L3905의 `spot_observation_fact_closeout_guard`는 담당자 ID·설정 세대·접수 건수·전체 종료 상태를 같은 전환 잠금 안에서 확인한다. [repository.py](../../backend/FacilityData/repository.py) L1674–1680은 임시 쓰기 이후 이 보호 구간에서 최종 이름 교체만 수행한다. 이전 문서의 “확인 뒤 게시까지 보호가 없다”는 미완료 설명은 현재 코드에는 해당하지 않는다.

**이번에 확인한 근거:** 미복구 A→B→A의 실제 CSV 마감 거절(일반 경로·Windows 별칭), 정상 A→B 마감, 게시 중 실제 전환의 대기·재개, F01 시험을 합쳐 **4개 통과·0 skip·8.951초·exit 0**이다. [전체 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/remaining-audit-r4-targeted.log)와 [종료 코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/remaining-audit-r4-targeted-exit.json)를 확인했다. 미복구 시험은 원본 CSV·fact·스풀 바이트 보존과 최종 마감 거절을 직접 단언한다. 로그의 의도된 쓰기/마감 오류는 해당 실패 주입 경로이며, 이 결과만으로 모든 이미지 실패 원인까지 검증한 것으로 확대하지 않는다.

[spot_observation_fact.py](../../backend/FacilityData/spot_observation_fact.py) `_spool_fact`는 writer의 `spool_storage_usage()`로 한도를 검사한다. 계획의 디스크 한도는 **저장 경로별 미복구 64MiB**이며, 서로 다른 경로를 합쳐 전체 64MiB로 바꾸는 작업이 아니다. 여러 세대의 건수·기존 payload 예약 공유는 구현돼 있으므로 다시 구현하지 않는다.

**완료 조건:** 반복 전환·A→B→A·쓰기 실패·전환과 종료의 동시 발생에서 한도와 원래 경로/ID를 유지한다. 미확정 자원이나 미복구 자료가 있으면 정상 종료로 표시하지 않으며, 모두 마감됐을 때 실제 파일과 전체 세대 증거가 일치한다.

**완료 처리 경계:** 위 개별 통과는 이미 확보한 증거다. 아직 작성하지 않은 2.4 통합 완료 기록이나 Task Master 완료 처리까지 끝났다고 표시하지 않는다. U01 및 U02/2.1–2.3은 이 미완료 목록에서 제외한다.

## U03 — CSV 설명 파일의 현재 저장 상태 연결

sidecar는 CSV와 함께 저장하는 `.metadata.json` 설명 파일이다.

**구현 보완 근거:** [repository.py](../../backend/FacilityData/repository.py) L1749의 `_write_v2_sidecar`는 파일이 있으면 생성 처리를 건너뛰고, L2092–2093의 쓰기 실패는 warning으로 남긴다. L4087의 `get_storage_pressure_samples`는 CSV 목적지·추적 상태를 제공하지만 필수 sidecar의 현재 실패·복구 상태를 별도로 합치지 않는다. [종료 검증기](../../backend/FacilityData/persistence_validation.py) L576–713에 metadata 해시·내용·계약 검사가 이미 있으므로 이를 재작성하는 작업은 아니다.

**남은 작업**

- **3.1:** sidecar가 필수인 설정에서 CSV 본체 성공/sidecar 실패를 필수 저장 불가 상태로 게시한다.
- **3.2:** 새 자료나 화면 요청 없이도 같은 경로·설정 세대의 sidecar 가용성을 재확인하고 복구를 반영한다. 과거 실패는 보존한다.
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
- **7.3 / 계측:** `_seen_keys`의 ID→내용 해시 사전, spool 인덱스, Python 객체, 종료 세대 증거와 등록부 순회 비용을 별도로 측정한다. 이번 U02에서 추가한 이전 범위 해시 읽기, 최종 전체 파일 대조, 게시 보호 구간의 이름 교체 비용도 포함한다. payload 한도를 프로세스 전체 메모리 상한으로 표현하지 않는다.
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
- **11.1–11.2:** 남은 수정 후 최종 소스의 `npm run health`와 변경 검증 도구의 실제 pytest/PowerShell 검사를 실행한다. 명령·종료 코드·전체 로그·소스 식별자를 남긴다.
- **11.3–11.4:** 최종 프런트/PyInstaller/NSIS 산출물을 만들고 격리 환경에서 설치·기동·데이터 보존·정상 종료를 확인한다. [deploy.ps1](../../scripts/deploy.ps1)의 portable/ZIP과 [package.json](../../package.json)의 `npm run dist` NSIS 설치본을 구분한다.

**현재 재사용 근거:** 게시 보호 수정 후 온도 큐·fact·CSV logger·SPOT API **435개 통과·0 skip·243.424초·exit 0**을 [회귀 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-publication-regression.log), [종료 코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-publication-regression-exit.json), [소스 검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-publication-verification.json)에서 확인했다. 기록된 제품 코드 3파일의 SHA256은 현재 파일과 같다. 이후 추가된 시험을 포함한 이번 4개 검사도 통과했으나, 겹치는 시험 수를 더하지 않는다. 이 근거는 전체 backend·프런트·Electron·최종 빌드를 포함한 `npm run health` 통과가 아니다. **최종 전체 검사·17개 명세 전체 대조·새 설치본은 계속 미완료다.**

**자료 준비 때문에 대기하지 않는다.** F01은 [이미 보유한 시험 CSV](C:/Users/user/Downloads/Codex_Temperature_20260909_Goal_Package/fixtures/F01_startup_and_poll1.csv)다. [시험 코드](../../backend/tests/test_temperature_fact_queue.py) L1579는 `TEMPERATURE_GOAL_PACKAGE`가 없으면 이 한 시험을 건너뛴다. 파일 존재와 SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`를 재확인했고, 해당 환경을 지정한 이번 실제 실행도 통과했다. 초기 fact 파일 읽기가 지연돼도 온도 poll·게시·CSV 기록이 계속되는지를 저장된 원시 입력과 시험용 지연으로 확인하는 시험이다. **사용자가 새 자료를 준비하거나 장비를 조작할 필요는 없다.** 최종 검사에서는 아래 환경을 지정한다.

```powershell
$env:TEMPERATURE_GOAL_PACKAGE='C:\Users\user\Downloads\Codex_Temperature_20260909_Goal_Package'
npm run health
```

이는 **향후 최종 검사 명령**이며 이번 문서 점검에서 전체 health를 실행한 것은 아니다. backend APPDATA/config 격리는 [공식 실행기](../../scripts/run_backend_unittest.cjs)가 설정한다. 직접 Python 검사를 실행할 때에도 같은 격리를 적용한다.

## U09 — 최종 master 통합과 원격 확인

이번 재점검의 `git ls-remote --heads origin codex/production-release-risk-validation-20261010 master`는 exit 0이다. 다음은 점검 시점의 ref이며 이후 갱신 여부는 다시 확인한다.

| 대상 | 확인한 commit |
|---|---|
| 로컬 작업 HEAD | `27488a797dd8c3e4659f6b1fae4c5fc4b7bb1e52` + 기존 미커밋 시험 1개 |
| 원격 작업 브랜치 | `896727c2220f44b557a44917a8f633739144ec58` |
| 로컬 master | `eb9af6f1398d588733f3f1884411e2612496d267` |
| 원격 master | `eb9af6f1398d588733f3f1884411e2612496d267` |

`master...HEAD` 차이는 `0 / 537`이다. 이 숫자는 기능 수가 아니다. 현재 HEAD까지의 후속 커밋은 위 원격 작업 브랜치나 master에 반영되지 않았다. 기존 미커밋 시험과 이번 문서 변경도 별도 검토·커밋 대상이다.

**남은 작업:** 12.1에서 U01–U08 완료 근거·변경 diff·산출물 신원을 검토하고, 12.2에서 master 통합과 영향 검사를 수행한다. 12.3에서 원격 반영·실제 HEAD·최종 증거의 일치를 확인한다. 충돌 해결로 코드가 바뀌면 영향받는 검사·빌드 근거를 갱신한다. 원본 자료·보호 stash·기존 운영 설치본을 보존한다.

## 범위와 완료 판단

다음 실행 지점은 **U02/2.4 완료 근거 대조·기록·미커밋 시험 정리**이며, 이를 마치면 **U03/3.1 필수 sidecar 실패 상태 연결**이다. 이후 표의 순서대로 진행한다. U03–U09를 이미 수정 중이라고 표현하지 않는다.

Low Signal 물리 시험, 서명 인증서 확보, 사용 보류 승인된 과거 손상 자료의 전면 복구, 이미 완료·예외 수용한 화면 관찰의 반복은 이 목록에 추가하지 않는다. 서버 설치·운영 승격·전체 백업·120분 현장 관찰 반복도 이 문서의 자동 후속 작업이 아니다.

문서 점검의 완료와 U02–U09 구현 완료는 구분한다. 실제 파일·ID·종료 상태와 관련 검사 근거를 갖춰야 작업을 완료 처리하며, 승인만으로 미검증을 PASS로 바꾸지 않는다.
