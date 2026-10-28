# 실제 코드 기준 미완료 작업

재점검 기준: 2026-10-28 20:28 KST · 브랜치: `codex/production-release-risk-validation-20261010`

이 문서는 **앞으로 해야 할 작업만** 관리한다. 완료 이력은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에 둔다. 이전 경로 조회·파일 교체 검출·A→B CSV 마감·종료 파일의 실제 바이트 대조·A→B→A 재진입 전 이전 파일 검사는 이미 보완됐으므로 새 작업으로 반복하지 않는다. 마지막 보완은 아래 미커밋 변경에 포함된다.

**진행할 미완료는 U02–U09의 8개 묶음, 하위 단계 38개다.** 후속 회귀 337개와 완료 조건 대조로 [2.3을 완료](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.3-completion-verification.json)했다. 현재 진행 중은 U02/2.4 하나이며 37개는 대기 상태다. 38개는 작업 분해 수이며 결함 수나 기능 완료율이 아니다. 기존 [r4 계획](../01-plan/features/http-persistence-integrity.plan.md)과 [단계별 실행계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md)의 범위를 유지한다.

검토 대상은 HEAD `3a4d4d76f1acc9a63aebf68cb0d3fdaaf41736a3`와 이미 진행 중이던 미커밋 변경 3파일(`spot_api.py`, `spot_observation_queue.py`, `test_temperature_fact_queue.py`)이다. 함수 본문·호출부·시험·완료된 회귀 로그와 Task Master 상태를 대조했다. 현재 파일 SHA256·함수 위치·남은 38개 단계·Git ref는 [재점검 기록 R3](../../.taskmaster/reports/remaining-code-audit-20261028-r3.json)에 고정한다. 이전 R1/R2 기록은 당시 코드의 증거이며 현재 코드 판정으로 재사용하지 않는다. 이번 문서 점검에서는 기존 회귀의 종료 결과를 회수했으며 제품 코드나 Task Master 상태를 추가로 바꾸지 않았다.

## 실행할 목록

| 순서 | ID / 남은 단계 | 해야 할 일 | 현재 부족한 근거·처리 |
|---|---|---|---|
| 1 | U02 / 2.4 | 온도 저장의 모든 세대 최종 마감 | 이전 경로까지 포함한 파일·ID·manifest 대조와 전체 마감 검증 |
| 2 | U03 / 3.1–3.3 | 필수 CSV 설명 파일의 저장 실패·복구 상태 연결 | sidecar 실패가 현재 필수 저장 상태에 독립적으로 반영되지 않음 |
| 3 | U07 / 4.1–6.3 | 파일 교체·정리 실패·시작 중단 경계 검증 | 아래 경계는 결함 확정 전 시험이 필요함 |
| 4 | U05 / 7.1–7.4 | 예산 밖 메모리와 접수 전 지연 보완·계측 | 읽기/메타데이터 임시 사본, 이력 비용, 직렬화·잠금 지연 |
| 5 | U04 / 8.1–8.6 | 온도·이미지·CSV의 생산부터 저장까지 독립 대조 | 현재 독립 검증기는 CSV 범위이며 전체 무결성은 미평가 |
| 6 | U06 / 9.1–9.5 | 저장 상태를 공개 API·화면·판정 도구에 연결 | 최신 온도와 저장 성공 여부를 구분하는 전체 계약이 미완성 |
| 7 | U08 / 10.1–11.4 | 명세 대응표·최종 전체 검사·새 설치본 검증 | 부분 회귀 결과를 최종 전체 통과로 사용할 수 없음 |
| 8 | U09 / 12.1–12.3 | 검증된 변경의 master 통합·원격 반영 | 로컬 후속 변경이 원격 작업 브랜치·master에 미반영 |

`구현 보완`은 부족한 코드 처리를 확인한 항목이다. `검증 보완`은 해당 경계의 완료 증거가 부족하다는 뜻이며, 운영 장애가 발생했다는 단정이 아니다. 각 항목은 아래 완료 조건을 충족한 뒤 목록에서 내린다.

## U02 — 온도 저장 경로와 설정 세대의 최종 마감

**남은 작업**

- **2.4 / 모든 목적지 검산:** 현재 CSV가 참조하지 않는 이전 저장 경로도 최종 마감에서 검사한다. 현재 요약 함수는 요청한 경로의 최신 담당자 하나를 선택하므로, B만 요청한 상태에서 이전 A가 바뀐 경우까지 확인하는 연결이 남는다.
- **2.4 / 같은 파일의 여러 세대:** A→B→A 재진입 전 검사는 구현됐지만, A에 정상 추가 저장한 뒤에도 예전 A의 바이트 범위·ID와 새 A의 전체 파일을 함께 대조해야 한다. 정상 추가를 변조로 오인하지 않고, 이전 범위의 변경도 새 요약으로 덮어 숨기지 않는 최종 검증이 남는다.
- **2.4 / 판정 도중 설정 변경:** 요약 반환과 metadata 공개 사이 root/설정 세대가 바뀌면 접수 건수가 같아도 거절해야 한다. 현재 반환 토큰은 `accepted_count`이고 CSV 최종 게시부도 건수를 비교한다. 세대가 다르지만 건수가 같은 경계는 추가 보완·시험 대상이다.
- **2.4 / 미확정 이전 세대:** 미복구 자료·해제 불확실성이 남은 이전 세대가 있으면 실제 CSV의 최종 마감을 거절하는지 대조한다. 경로 별칭과 유예된 이전 CSV도 포함한다.

**코드 근거:** [spot_api.py](../../backend/FacilityData/drivers/spot_api.py)의 `_get_spot_observation_queue`는 실제 목적지가 같은 이전 담당자와 종료 증거를 찾는다. [spot_observation_queue.py](../../backend/FacilityData/spot_observation_queue.py)의 `_run`은 새 writer 생성 전에 이전 `_verified_file_summary`를 확인한다. 반면 `get_spot_observation_fact_manifest_summary`(L3847)는 요청한 경로만 조회하고 `_persistence_generation`에 접수 건수를 넣는다. [repository.py](../../backend/FacilityData/repository.py)의 `refresh_spot_observation_fact_manifest_for_csv`(L1562, 최종 비교 L1659)는 이 건수 토큰을 대조한다. 모든 목적지/세대 범위 대조와 게시 시점의 설정 세대 결합은 아직 남는다. 위치는 R3 소스 스냅샷 기준이다.

단일 파일 조회·정상 A→B 마감·A 재진입 검사만으로 모든 세대의 최종 마감을 완료 처리하지 않는다. 미확정 이전 세대는 [repository.py](../../backend/FacilityData/repository.py)의 `_finalize_deferred_observation_closeouts`까지 연결해 실제 파일로 대조한다.

[spot_observation_fact.py](../../backend/FacilityData/spot_observation_fact.py) `_spool_fact`는 writer의 `spool_storage_usage()`로 한도를 검사한다. 계획의 디스크 한도는 **저장 경로별 미복구 64MiB**이며, 서로 다른 경로를 합쳐 전체 64MiB로 바꾸는 작업이 아니다. 여러 세대의 건수·기존 payload 예약 공유는 구현돼 있으므로 다시 구현하지 않는다.

**완료 조건:** 반복 전환·A→B→A·쓰기 실패·전환과 종료의 동시 발생에서 한도와 원래 경로/ID를 유지한다. 미확정 자원이나 미복구 자료가 있으면 정상 종료로 표시하지 않으며, 모두 마감됐을 때 실제 파일과 전체 세대 증거가 일치한다.

**중복 작업 제외:** 2.3의 세대별 가용성·합산 건수/bytes·담당자 8개 제한·종료 객체 회수·별칭 인계·경로별 스풀·미복구 인계 중 종료는 완료 근거가 있다. 해당 처리를 반복 구현하지 않는다. 이는 2.4의 모든 세대 파일 대조까지 완료했다는 뜻은 아니다.

## U03 — CSV 설명 파일의 현재 저장 상태 연결

sidecar는 CSV와 함께 저장하는 `.metadata.json` 설명 파일이다.

**코드 근거:** [repository.py](../../backend/FacilityData/repository.py) `_write_v2_sidecar`는 파일이 있으면 생성 처리를 건너뛰고 쓰기 실패는 warning으로 남긴다. [repository.py](../../backend/FacilityData/repository.py) `get_storage_pressure_samples`는 CSV 목적지·추적 상태를 제공하지만 필수 sidecar의 현재 실패·복구 상태를 별도로 합치지 않는다. 종료 시 metadata 해시·내용을 확인하는 기존 검사는 있으므로 이를 재작성하는 작업은 아니다.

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
- **7.3 / 계측:** `_seen_keys`의 ID→내용 해시 사전, spool 인덱스, Python 객체, 종료 세대 증거와 등록부 순회 비용을 별도로 측정한다. payload 한도를 프로세스 전체 메모리 상한으로 표현하지 않는다.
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

**현재 재사용 근거:** A→B→A 재진입 검사 보완 후 온도 큐·fact·저장 압력·SPOT API **342개 통과·0 skip·130.422초·exit 0**을 [회귀 로그](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-destination-history-regression.log)와 [종료 코드](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-destination-history-regression-exit.json)에서 확인했다. 이 실행은 CSV logger 전체 모듈·프런트·빌드를 포함하지 않는다. 직전 소스의 [429개 확대 회귀](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/2.4-csv-destination-closeout-verification.json)는 별도 범위로 보존하며 서로 더해 시험 수를 보고하지 않는다. **현재 작업 전체 통과가 아니다.** 전체 health·17개 명세 전체·최종 설치본은 미완료다.

**자료 준비 때문에 대기하지 않는다.** F01은 [이미 보유한 시험 CSV](C:/Users/user/Downloads/Codex_Temperature_20260909_Goal_Package/fixtures/F01_startup_and_poll1.csv)다. [시험 코드](../../backend/tests/test_temperature_fact_queue.py) L1282는 `TEMPERATURE_GOAL_PACKAGE`가 없으면 이 한 시험을 건너뛴다. 파일 존재와 SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`를 재확인했다. 사용자 제공이나 장비 조작이 필요한 항목이 아니며 위 342개 실행에서도 skip은 없다. 최종 검사에서는 아래 환경을 지정한다.

```powershell
$env:TEMPERATURE_GOAL_PACKAGE='C:\Users\user\Downloads\Codex_Temperature_20260909_Goal_Package'
npm run health
```

이는 **향후 최종 검사 명령**이며 이번 문서 점검에서 전체 health를 실행한 것은 아니다. backend APPDATA/config 격리는 [공식 실행기](../../scripts/run_backend_unittest.cjs)가 설정한다. 직접 Python 검사를 실행할 때에도 같은 격리를 적용한다.

## U09 — 최종 master 통합과 원격 확인

이번 재점검의 `git ls-remote --heads origin codex/production-release-risk-validation-20261010 master`는 exit 0이다. 다음은 점검 시점의 ref이며 이후 갱신 여부는 다시 확인한다.

| 대상 | 확인한 commit |
|---|---|
| 로컬 작업 HEAD | `3a4d4d76f1acc9a63aebf68cb0d3fdaaf41736a3` + 위 미커밋 변경 3파일 |
| 원격 작업 브랜치 | `896727c2220f44b557a44917a8f633739144ec58` |
| 로컬 master | `eb9af6f1398d588733f3f1884411e2612496d267` |
| 원격 master | `eb9af6f1398d588733f3f1884411e2612496d267` |

`master...HEAD` 차이는 `0 / 531`이다. 이 숫자는 기능 수가 아니다. 이미 검증된 미커밋 보완도 최종 검토·커밋 대상이며, 원격에 반영된 것으로 표시하지 않는다.

**남은 작업:** 12.1에서 U01–U08 완료 근거·변경 diff·산출물 신원을 검토하고, 12.2에서 master 통합과 영향 검사를 수행한다. 12.3에서 원격 반영·실제 HEAD·최종 증거의 일치를 확인한다. 충돌 해결로 코드가 바뀌면 영향받는 검사·빌드 근거를 갱신한다. 원본 자료·보호 stash·기존 운영 설치본을 보존한다.

## 범위와 완료 판단

현재 착수 지점은 **U02/2.4의 모든 세대 manifest·파일·ID 마감 연결**이다. 이후 표의 순서대로 진행한다. 다른 항목을 동시에 수정 중이라고 표현하지 않는다.

Low Signal 물리 시험, 서명 인증서 확보, 사용 보류 승인된 과거 손상 자료의 전면 복구, 이미 완료·예외 수용한 화면 관찰의 반복은 이 목록에 추가하지 않는다. 서버 설치·운영 승격·전체 백업·120분 현장 관찰 반복도 이 문서의 자동 후속 작업이 아니다.

문서 점검의 완료와 U02–U09 구현 완료는 구분한다. 실제 파일·ID·종료 상태와 관련 검사 근거를 갖춰야 작업을 완료 처리하며, 승인만으로 미검증을 PASS로 바꾸지 않는다.
