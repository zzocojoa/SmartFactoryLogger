# 실제 코드 기준 — 앞으로 진행할 미완료 작업

최종 코드 대조: **2026-10-29** · 브랜치: `codex/production-release-risk-validation-20261010`
개발 기준: `dd7d482a` 이후 metadata 미완료 표시 요청의 읽기 오류 복구와 대응 시험을 반영했다. 앞선 문서 감사에서 발견한 타입 오류는 수정해 mypy 13개 소스 검사를 통과했다. 아래 SHA256으로 최신 검증 바이트를 식별한다. 일반 마감 갱신과 나머지 3.2 경계는 미완료다. 파일명의 20261028은 최초 작성일이다.

**기존 실행계획에서 남은 것은 U03–U09의 7개 묶음·36개 하위 단계다.** 현재 작업 목록은 45개 중 완료 9개, 진행 1개, 대기 35개다. 이는 작업 분해 수이며 결함 수나 기능 완료율이 아니다. 추가로 확인된 설정 주기 결함 A01은 기존 36개와 별도로 기록한다.

이 문서는 **현재 남은 작업만** 구현 부족, 검증 부족, 최종 검사·통합으로 구분한다. 36개 모두가 확인된 결함이라는 뜻은 아니다. 이미 수정·검사한 개별 경계는 아래 미완료에서 제외했다. 3.2의 전체 완료 조건은 아직 충족하지 않아 작업 상태는 유지한다. 아래 판정은 개발 브랜치의 코드 기준이며, 같은 문제가 운영 서버에서 발생했다는 판정이 아니다.

기준: [현재 작업 목록](../../.taskmaster/tasks/tasks.json), [단계별 실행계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md), [구현 계약 r4](../01-plan/features/http-persistence-integrity.plan.md). 완료 이력은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에서 관리한다.

## 남은 작업 요약

분류는 다음처럼 사용한다.

- **확인된 오류:** 현재 명령에서 실패했거나 기존 재현 기록의 관련 소스가 현재와 일치한다. A01이 해당한다. 앞선 U03 타입 오류는 수정·검사해 이 목록에서 제외했다. U08의 poll 시험 실패는 시험 구성 정비 대상이며, 그 실패만으로 실제 장비 수집 장애를 확정하지 않는다.
- **구현 보완:** 코드에서 누락·불일치 또는 미완성 범위를 확인했다. 실제 영향은 해당 회귀 시험으로 확인해야 한다.
- **검증 부족:** 해당 경계의 완료 근거가 없다. 시험부터 진행하고 실제로 실패한 처리만 수정한다.
- **최종 검사·통합:** 개별 수정이 끝난 뒤 전체 검사·설치본 검증·master 반영이 남았다.

| 실행 순서 | ID / 단계 수 | 앞으로 할 일 | 분류 |
|---|---|---|---|
| 1 | U03 / 2개: 3.2–3.3 | CSV 설명 파일 감시·복구의 남은 경계와 종료 검증 연결 | 구현·검증 보완 |
| 2 | U07 / 9개: 4.1–6.3 | 파일 교체·자원 정리 실패·시작 취소 경계 시험 | 먼저 검증, 실패한 처리만 수정 |
| 3 | U05 / 4개: 7.1–7.4 | 예산 밖 메모리 비용과 접수 전 지연 보완·계측 | 구현·계측 |
| 4 | U04 / 6개: 8.1–8.6 | 온도·이미지·CSV의 생산부터 저장·종료까지 독립 대조 | 구현·검증 보완 |
| 5 | U06 / 5개: 9.1–9.5 | 저장 상태를 API·화면·최종 판정에 일관되게 연결 | 계약·소비부 보완 |
| 6 | U08 / 7개: 10.1–11.4 | 17개 명세 대응, 시험 오류 정비, 최종 전체 검사·설치본 검증 | 검증·패키징 |
| 7 | U09 / 3개: 12.1–12.3 | 검증된 변경의 master 통합·원격 반영 | 통합 |
| 별도 | A01 / 기존 36개 밖 | 설정에 저장한 주기와 실행 중 주기가 달라지는 결함 처리 | 확인된 결함·계획 등록 필요 |

현재 진행 상태는 **3.2 하나**다. 다음 순서는 아래 CSV 설명 파일의 남은 경계이며, 다른 대기 항목을 동시에 수정 중이라는 의미가 아니다. **코드에 필요한 처리가 없음을 읽어서 확인한 경우, 시험에서 실제 실패한 경우, 아직 시험하지 않은 경우를 구분한다.** 경계 시험이 처음부터 통과하면 근거를 남기고 불필요한 제품 수정을 하지 않는다.

**다음으로 처리할 미완료:** ① 일반 마감 갱신의 읽기 실패를 원래 파일·설정 세대·복구할 요청에 연결한다. ② 아래 3.2의 남은 파일 교체·자원·예산·종료 경계를 검증한 뒤 3.3으로 진행한다. 이미 통과한 단일 오류 복구 시험만으로 이 전체 범위를 완료 처리하지 않는다. 설정 주기 A01은 별도 계획 등록 대상이고, poll 시험의 경로·정리 오류는 U08 대상이다.

## U03 — 필수 CSV 설명 파일의 복구·종료 판정

sidecar는 CSV와 함께 저장하는 `.metadata.json` 설명 파일이다. 최초 쓰기 실패의 무유입 복구는 이미 구현돼 있으므로 남은 작업은 다음과 같다.

| 단계 | 실제 코드에서 확인한 미완료 | 해야 할 일·완료 조건 |
|---|---|---|
| 3.2 | **정적 검토상 경쟁 구간·재현 필요:** 임시 파일 `open("w")`, [최종 게시](../../backend/FacilityData/repository.py#L1915)의 검사 뒤 `replace` 사이 파일 교체 가능성이 남는다. | 각 실제 파일 연산 직전에 교체를 주입해 다른 파일의 덮어쓰기 여부를 확인하고 필요한 처리를 수정한다. stat/hash의 사전 확인만으로 마지막 교체 경쟁까지 해결됐다고 주장하지 않는다. |
| 3.2 | **등록 경계 검증 필요:** [기존 metadata 등록](../../backend/FacilityData/repository.py#L1981)은 원래 파일 신원·계약을 보관해 일시 읽기 오류를 재시도한다. 등록 reader 닫기·파일/내용 변경·예산 포화는 확인했고 최초 파일 신원 확보 전에 실패한 경우의 실제 상태 보존 검증은 남았다. | 다른 파일·세대의 성공 차용, 이중 예약·자원 소실이 없음을 실제 파일로 확인한다. 변경·닫힘 불확실성은 원문·자원·예약·과거 실패와 함께 보존하고 자동 정상 판정을 막는다. |
| 3.2 | **일반 마감 갱신은 미수정:** [갱신 읽기](../../backend/FacilityData/repository.py#L1609)는 파일 없음/읽기·JSON 오류에서 `None`을 반환하며 갱신 요청을 보관하지 않는다. [일반 reader](../../backend/FacilityData/repository.py#L1835)는 owner 인자 없이 호출돼 닫기 실패 시 실제 handle 보관 경로도 없다. | 실제 파일 장애로 재현하고 원래 요청·파일·설정 세대·열린 자원·미해결 상태를 연결한다. 파일을 다시 읽을 수 있다는 이유만으로 요청 완료로 바꾸지 않는다. 실제 갱신 게시와 최종 마감까지 확인한다. |
| 3.2 | **미완료 표시 복구는 부분 구현·검증:** 새 helper는 등록된 파일의 일시 읽기 거부를 pending에 올리고 마지막 `writes_drained/reason` 요청을 재시도한다. [단일 행동 시험](../../backend/tests/test_csv_logger_service.py#L72)과 관련 검사 근거는 확보했다. 아래 미검사 조합까지 완료한 것은 아니다. 등록 receipt가 없는 호출은 기존 읽기 경로를 사용한다. | 파일 없음·JSON/내용 변경·reader 닫힘 불확실성·예산 부족·등록 없음·세대 전환의 처리를 검증한다. 기존 등록/쓰기 경계 시험과 중복되지 않는 새 요청 경로만 추가한다. 불확실성을 안전하게 보존하고 원문·과거 실패를 유지해야 한다. |
| 3.2 | **종료 뒤 복구 문맥 검증 필요:** [_close_v2_file의 정리](../../backend/FacilityData/repository.py#L4138)는 deferred 대상이 아니면 마감 실패 때도 저장 순번·저장 시각을 제거한다. 성공 때만 세대 매핑을 제거하는 처리와 수명이 다르다. | 설정/날짜 전환 후 일반 마감 요청을 재시도할 때 필요한 원래 범위를 잃지 않는지 실제 종료 경로로 확인하고 필요한 수명 처리를 수정한다. 정상 마감 자료를 재구성하지 못하면 미완료로 유지한다. |
| 3.2 | **검증 부족:** 생성·갱신 복구의 예산 포화와 [주기 검사](../../backend/FacilityData/repository.py#L2492)·[복구 재시도](../../backend/FacilityData/repository.py#L2551)의 재시도 상한·종료 경쟁 검증이 남았다. 정상 파일의 주기 검사에서 예산 포화→읽기 억제→가용성 회복은 [실제 예약·파일 검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-budget-verification.json)로 확인했다. | 실제 파일과 자원으로 시험한다. 닫힘/소유권이 불확실하면 원문과 잔량을 보존하고 자동 정상 판정을 막는다. 원래 세대·예약·실패 이력도 함께 대조한다. |
| 3.3 | **통합 검증 부족:** 실행 중 상태와 [종료 검증기](../../backend/FacilityData/persistence_validation.py)의 내용·해시·계약 판정을 연결한 전체 경계 시험이 남았다. 누락·해시 변경·오래된 마감 거절 자체의 [기존 시험](../../backend/tests/test_csv_logger_service.py#L1823)은 재사용한다. | 3.2 복구 전후와 설정/날짜 전환을 거친 같은 파일·세대를 양쪽에서 대조한다. CSV 행·metadata·원래 세대와 종료 결과가 일치해야 한다. 비필수·legacy 계약은 소급 변경하지 않는다. |

**종료 처리의 정확한 범위:** 현재 `_close_v2_file`은 갱신·미완료 표시 함수가 `None`을 반환하면 종료 실패로 처리한다([실제 분기](../../backend/FacilityData/repository.py#L4095)). 따라서 “설명 파일 읽기 실패가 모두 정상 종료로 처리된다”는 결함은 확인되지 않았다. 남은 것은 그 실패를 실행 중 미해결 상태·원래 파일·열린 자원·복구 경로와 일관되게 연결하고 최종 검증까지 대조하는 작업이다.

같은 3.2를 여러 오류 경로로 나눠 적은 것이며 하위 단계 수를 늘린 것은 아니다. 완료한 경계의 원래 실패/성공 로그는 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에서 재사용한다. 최초 파일 신원 확보 전에 실패한 경로는 수동 복구 상태의 보존을 확인할 대상이며, 무조건 자동 복구로 바꾸는 요구가 아니다.

## U07 — 파일 교체·정리·시작 중단 경계

아래는 모두 실제 경계 시험을 먼저 완료할 항목이다. 아직 시험하지 않은 조합을 확정된 운영 장애로 표현하지 않는다.

| 단계 | 실제 코드 근거 | 남은 시험·완료 조건 |
|---|---|---|
| 4.1–4.2 | [이미지 초기 읽기](../../backend/FacilityData/spot_image_fact.py#L598), [초기화](../../backend/FacilityData/spot_image_fact.py#L703), [해시 읽기](../../backend/FacilityData/spot_image_fact.py#L757) | 파일 열기 직전/도중 교체와 reader 닫기 오류. 일시 읽기 오류와 자원 해제 불확실성을 구분하며 다른 파일을 정상 자료로 채택하지 않는다. |
| 4.3 | [writer 선택](../../backend/FacilityData/drivers/spot_api.py#L776), [이전 writer 정리](../../backend/FacilityData/drivers/spot_api.py#L969) | 목적지 변경 중 이전 retention scan 닫기 실패. 이전 자원·실패 근거를 잃거나 새 경로를 잘못 available로 판정하지 않는다. |
| 5.1–5.3 | [spool 추가 쓰기](../../backend/FacilityData/spot_observation_fact.py#L718), [복구 후 삭제](../../backend/FacilityData/spot_observation_fact.py#L569) | 마지막 검사와 append/unlink 사이 파일 교체, 삭제 실패·재시도. 다른 파일 변경/삭제 및 같은 관측 중복 저장 없이 원래 미해결 자료를 보존한다. |
| 6.1–6.3 | [SPOT 시작 함수](../../backend/FacilityData/drivers/spot_api.py#L4620) | journal 초기화 await 중 취소/예외, poll은 끝났지만 diagnostics/internal-temperature 작업만 남은 재시작. 실제 task·writer·monitor와 종료 기록이 일치해야 한다. |

[기존 초기화/정리 시험](../../backend/tests/test_csv_image_startup.py), [정상 owner 교체](../../backend/tests/test_spot_image_retention.py), [spool 읽기 교체](../../backend/tests/test_temperature_fact_queue.py), [서비스 수명 시험](../../backend/tests/test_spot_api.py)은 재사용한다. 예를 들어 초기화 실패 뒤 worker 정리 실패와 목적지 변경 중 writer 교체는 다른 경계다.

## U05 — 메모리 비용과 접수 전 지연

| 단계 | 코드 근거와 남은 조치 | 완료 조건 |
|---|---|---|
| 7.1 | [온도 fact 초기 읽기](../../backend/FacilityData/spot_observation_fact.py#L1038)·[추가 해시 읽기](../../backend/FacilityData/spot_observation_fact.py#L1132)의 최대 1MiB 읽기 사본을 중첩 수명에 맞게 예산에 반영한다. | 초기화·복구·크기 경계에서 초과 할당/설명 없는 거절 없이 기존 ID와 원문을 보존한다. |
| 7.2 | [최초 metadata JSON 생성](../../backend/FacilityData/repository.py#L2383)·[갱신 JSON 생성](../../backend/FacilityData/repository.py#L1870)은 예약 전에 수행된다. 일반 갱신의 [원문 읽기·JSON 변환](../../backend/FacilityData/repository.py#L1835), 새 suppression helper가 반환한 payload의 수명도 포함해 비용을 반영한다. | 큰 metadata·반복 실패에서 읽기·직렬화·보관 내용의 중첩 수명과 실제 작업 공간을 설명하고 공유 참조를 중복 청구하지 않는다. 등록·suppression 읽기의 사전 예약만으로 반환 이후 payload와 전체 객체 비용까지 완료 처리하지 않는다. |
| 7.3 | `_seen_keys`, spool 인덱스, Python 객체, 이전 세대 증거·등록부, 파일별 미해결 metadata 상태 비용을 계측한다. U02의 전체 파일 대조·게시 보호 구간 비용도 포함한다. | 입력 규모·peak·측정 한계를 기록하고 payload 예산과 프로세스 메모리를 구분한다. 과거 키에 근거 없는 고정 한도를 추가하지 않는다. |
| 7.4 | [enqueue_detailed](../../backend/FacilityData/spot_observation_queue.py#L286)는 직렬화 뒤 접수 시각을 기록한다. 직렬화·설정 잠금·접수 전 지연을 접수 후 대기와 분리해 계측한다. | 계획의 0.5초/기본 3초 poll·1초 증거 flush 조건에서 수신 연속성과 원래 예정 시각을 대조한다. 실패·거절·계측 부족은 원래 ID에 연결한다. |

## U04 — 세 저장 경로의 생산부터 종료까지 독립 대조

[현재 검증기](../../backend/FacilityData/persistence_validation.py#L900)의 범위는 `CSV_ADMISSION_AND_REQUIRED_SINK_EVIDENCE`, 전체 `data_integrity_status`는 `NOT_EVALUATED`다. [온도 접수 호출부](../../backend/FacilityData/drivers/spot_api.py#L3100)와 이미지 정책 제외/한도 거절부터 전체 대조를 완성해야 한다.

- **8.1:** 온도 생산 시작/끝과 정책 제외·접수·최종 거절을 ID별로 연결한다. 저장된 최소/최대 ID만으로 기대 범위를 만들지 않는다.
- **8.2:** 이미지 생산·정책 제외·거절을 연결한다. 재시도를 새 취득으로 세지 않고 같은 hash의 서로 다른 취득 ID는 보존한다.
- **8.3:** CSV 출력별 결과, JPEG/이미지 fact, 데이터/추적 증거의 성공·실패를 분리한다. 일부 저장 성공을 전체 성공으로 처리하지 않는다.
- **8.4:** 실제 CSV·fact·JPEG와 내용 hash를 독립 대조한다. 누락·중복·손상·같은 ID 다른 내용, JPEG만 있음/fact만 있음까지 검출한다. [기존 이미지 검증기](../../scripts/validate_spot_image_files.py)는 부분 근거로 재사용한다.
- **8.5:** 접수와 종료의 경쟁, 이전 세대 잔량, 마감 manifest를 실제 파일과 연결한다. 미종료·미확정을 정상 완료로 올리지 않는다.
- **8.6:** 추적 한도 초과 때 집계를 유지하고 상세 판정은 `INCOMPLETE`로 남긴다. legacy·비활성·증거 누락을 `PASS`로 채우지 않는다.

**완료 조건:** 첫·중간·마지막 거절도 설명할 수 있고 생산→제외/접수/최종 거절→필수 출력→종료 근거가 대응한다. 원본 입력과 과거 실패 기록은 보존한다.

## U06 — API·화면·최종 판정의 일치

[백엔드 상태 응답](../../backend/FacilityData/service.py#L608)에 `observation_persistence`가 있지만 프런트 소스에서 해당 필드 소비는 확인되지 않았다. [SpotWidget](../../frontend/src/domains/FacilityData/components/widgets/SpotWidget.tsx)은 온도·임계 상태를 표시하며, [기존 freshness 처리](../../frontend/src/domains/Observability/hooks/useSystemViewModel.health.ts)와 이미지 억제 헤더 처리는 재사용 대상이다.

- **9.1:** 설정 세대·build·도구 버전·설정 출처·허용된 fingerprint를 공개 계약에 연결한다. 비밀과 원본 센서 URL은 노출하지 않는다.
- **9.2:** 현재 가용성·복구 대기·과거 실패·필수 출력별 상태 및 실제 발송/억제를 API와 소비부에서 같은 의미로 해석한다.
- **9.3:** 최신 온도 표시와 저장 실패가 동시에 발생했을 때 화면에서 구분한다. 기존 freshness·이미지 timer·URL 정리를 유지한다.
- **9.4:** 같은 값의 서로 다른 poll 10건은 관측 10건, 같은 poll 참조 10행은 관측 1건/참조 10건으로 최종 검증까지 연결한다.
- **9.5:** 200/500ms 진단 참고값과 승인된 운영 budget을 구분한다. budget 없음·기능 비활성·build 불명·계약 불일치를 신규 PASS로 처리하지 않는다. [기존 운영 평가](../../scripts/field-v1028/field_operational_assessment.py)의 구분을 재사용한다.

**완료 조건:** API·화면·종료 증거·검증기의 상태 해석이 일치해야 한다.

## U08 — 시험 정비·명세 대응·최종 검사·설치본

| 단계 | 해야 할 일 | 완료 조건 |
|---|---|---|
| 10.1–10.3 | RV01–RV09, RR-T01–RR-T04, FR-T01–FR-T04의 17개 명세를 기대 결과별 코드·시험·로그·소스에 연결하고 미충족 경계만 보완한다. 상태 전파·민감정보도 최종 검토한다. | [실제 effect 시험](../../frontend/src/domains/FacilityData/hooks/useSpotViewModelEffects.test.ts)을 포함한다. RR-T04/FR-T04의 같은 근거를 독립 성공 실적으로 중복 집계하지 않는다. |
| 11.1 선행 | [기존 poll 시험](../../backend/tests/test_temperature_followup_polling.py#L49)은 `facts.csv`, [실제 목적지](../../backend/FacilityData/drivers/spot_api.py#L3075)는 `spot_observation_fact.csv`다. 시험 경로·실제 생성 owner의 종료/정리를 맞추고 원본 시험을 재실행한다. | [기존 분리 검사](../../.tmp_data_quality_audit_20261028/failure-recheck.log)는 7개 실행에 failures=3/errors=3이다. 파일명만 메모리에서 바꾼 진단 통과를 원본 시험 통과로 대신하지 않는다. |
| 11.1–11.2 | 남은 수정 후 최종 소스의 `npm run health`와 변경 검증 도구의 실제 pytest/PowerShell 검사를 실행한다. | 명령·전체 출력·종료 코드·소스 식별자를 남긴다. 일부 모듈 검사로 프런트/Electron/전체 QA 통과를 주장하지 않는다. |
| 11.3–11.4 | 최종 프런트·PyInstaller·NSIS를 만들고 격리 환경에서 설치·기동·정상 종료·데이터 보존을 검증한다. | [deploy.ps1](../../scripts/deploy.ps1)의 portable/ZIP과 [package.json](../../package.json)의 `npm run dist` NSIS를 구분하고 각 산출물 hash와 검증 소스를 연결한다. 서버 설치는 자동 후속 작업이 아니다. |

**검사 근거의 한계:** [확장 회귀·보완 검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-read-verification.json)는 첫 475개에서 기존 runtime 시험 1개가 실패했다. 해당 시험이 등록된 metadata를 직접 덮어쓴 구성을 실제 읽기 오류 주입으로 정정한 뒤, 관련 4개·18.887초와 runtime 전체 24개·1.639초가 각각 exit 0이다. 제품 바이트와 나머지 시험 AST는 첫 475개 검사 뒤 바뀌지 않았다. 475개 전체를 정정 후 다시 실행했다는 뜻은 아니다. ruff·mypy(13개 소스)는 exit 0이며, 위 poll 시험 모듈·전체 health·17개 명세·새 설치본 검증은 여전히 미완료다.

F01은 대기 사유가 아니다. [보유 CSV](C:/Users/user/Downloads/Codex_Temperature_20260909_Goal_Package/fixtures/F01_startup_and_poll1.csv)의 존재와 SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`를 이번 점검에서 확인했다. [해당 시험](../../backend/tests/test_temperature_fact_queue.py#L1674)은 환경변수가 없으면 skip하며 이전 216개 실행에는 포함됐다. 원시 입력과 인위적 I/O 지연으로 poll·화면 게시·CSV 기록의 지속을 검사한다. **사용자가 새 자료를 준비할 필요는 없고, 최종 실행에 해당 환경변수를 포함하는 것은 개발 작업이다.**

최종 검사 때 사용할 명령이며, 이번 문서 점검에서 전체 health를 다시 실행한 것은 아니다.

```powershell
$env:TEMPERATURE_GOAL_PACKAGE='C:\Users\user\Downloads\Codex_Temperature_20260909_Goal_Package'
npm run health
```

[백엔드 공식 실행기](../../scripts/run_backend_unittest.cjs)가 시험용 APPDATA/config를 분리한다. 직접 Python을 실행할 때도 같은 격리를 적용한다.

## U09 — master 통합·원격 반영

2026-10-29 이번 문서 점검에서 `git ls-remote origin refs/heads/master refs/heads/codex/production-release-risk-validation-20261010`와 로컬 ref를 다시 읽었다(exit 0). 아래는 점검 시점 스냅샷이며 원격 쓰기·master 통합은 하지 않았다.

| 대상 | 확인한 commit |
|---|---|
| 로컬 작업 HEAD | `dd7d482a6e38d670ba51ec293734ab8a24e79afc` |
| 원격 작업 브랜치 | `896727c2220f44b557a44917a8f633739144ec58` |
| 로컬/원격 master | `eb9af6f1398d588733f3f1884411e2612496d267` |

`git rev-list --left-right --count master...HEAD`는 `0 / 562`다. 커밋 수이며 기능 수가 아니다. 로컬의 최신 커밋까지 원격 작업 브랜치·master에 반영된 상태가 아니다. 이 ref 점검 이후의 metadata 복구 수정과 시험 정정도 로컬 작업 범위다. 다른 작업의 미추적 보고서 1개는 이 변경과 분리해 보존한다.

- **12.1:** U01–U08 완료 근거·diff·산출물 신원을 검토하고 소유 작업의 미커밋 변경을 정리한다. 다른 작업의 미추적 문서를 일괄 commit하지 않는다.
- **12.2:** master에 통합하고 영향 검사를 수행한다. 충돌 해결로 코드가 바뀌면 해당 검사·빌드 근거도 갱신한다.
- **12.3:** 원격 ref·최종 HEAD·검증 증거의 일치를 확인해 완료 기록을 남긴다. 원본 자료·보호 stash·기존 운영 설치본을 보존한다.

## A01 — 별도 조치가 필요한 설정 주기 결함

**확인된 결함이며 기존 36개 단계에 포함된 것으로 세지 않는다.** 기존 계획에 등록할 처리 범위를 정리한 뒤 수정·검증해야 한다.

[Configuration manager](../../backend/Configuration/Configuration_DB_Manager.py#L383)는 새 INI 대신 기존 `config.INTERVAL_SEC`으로 값을 만들고, [변경 비교](../../backend/Configuration/Configuration_DB_Manager.py#L475)는 `system.intervalsec`을 사용해 생성 키 `system.interval_sec`와 다르다. [설정 저장 함수](../../backend/Configuration/service.py#L703)는 파일 저장 후 이 reload/apply 경로를 사용한다.

[격리 재현 기록](../../.tmp_data_quality_audit_20261028/interval-probe.json)은 요청/파일 1.0초, 실행값/스냅샷 0.2초, 적용 함수 호출 0회, `restart_required=false`다. 당시 Configuration manager의 [소스 hash](../../.tmp_data_quality_audit_20261028/recheck-source-hashes.json)와 현재 바이트가 일치한다. 이번 점검에서 재현을 새로 실행하지는 않았다.

**할 일:** INI 읽기와 변경 키를 일치시키고 저장값→실행값→실제 수집 간격→응답의 적용/재시작 안내를 검증한다. 여기서 `system.interval_sec`은 [PLCService의 통합 수집 주기](../../backend/FacilityData/service.py#L161)이며 SPOT 장비의 온도 HTTP 요청 간격과 동일하지 않다. SPOT도 [poll 시작 시 간격 계산](../../backend/FacilityData/drivers/spot_api.py#L4558)을 하므로 실행 중 변경의 적용 시점은 별도 검증이 필요하다. SPOT 동적 적용은 정적 검토 사항이며 위 통합 주기 결함의 재현 결과와 혼합하지 않는다. 운영 주기를 임의 변경하거나 SPOTViewer 기본값을 복사하는 작업이 아니다.

## 이번 점검의 식별값과 제외 범위

이번 점검에서는 현재 파일을 읽고 아래 식별값과 기록을 대조했다. 작업 3.2는 계속 in-progress다.

| 확인 | 현재 확인 결과·제한 |
|---|---|
| 읽기 복구·회귀 | [검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-read-verification.json)에 원래 RED·첫 GREEN·475개 중 1개 실패·정정 후 4개와 runtime 24개 통과를 구분. 최신 소스 hash를 대조했다. |
| 현재 ruff·mypy | ruff exit 0, mypy 13개 소스 exit 0. 앞선 타입 오류의 실패 로그는 보존했다. |
| 전체 검사 범위 | 첫 475개 결과와 보완 검사 범위만 사용하며 새로운 전체 health 통과로 확대하지 않음. |
| 설정 주기·poll 오류 | 재현 파일과 해당 소스 hash를 대조. 이번에 다시 재현한 결과로 표현하지 않음. |
| 전체 health·새 설치본·서버 | 이번 문서 점검에서 실행하지 않음. 위 개발 완료 조건이 충족된 것으로 표시하지 않음. |

| 파일 | SHA256 |
|---|---|
| `backend/FacilityData/repository.py` | `cd289a226ba18285a00114c62dc9b0ff0cabe7563ef51792cc2bc3288b2db398` |
| `backend/tests/test_csv_logger_service.py` | `c2cf00b03a04d63eaff80a8dc30631c491ffcd15ffe04875045a7048f3fa6fda` |
| `backend/tests/test_csv_logger_runtime.py` | `c1548b687984639a9982f7024edb0f3b1f7540a775cfec56b66ed204abd25951` |
| `backend/tests/test_temperature_fact_queue.py` | `11caba0a240883423f366327d769124c1afb9d0e96b156fc15eaefc50dd0045d` |
| `backend/FacilityData/drivers/spot_api.py` | `8ea6a04a8da0447a34fd79d45b775d3b96ce3e2225ff0953a07d45ff6da4ff49` |
| `backend/tests/test_temperature_followup_polling.py` | `a59d9d5de2ea2383e99c34441d5601679330c330f2f48bae15c8dfcc56289e42` |
| `backend/Configuration/Configuration_DB_Manager.py` | `6268cf4e44f7e62c0794a43df2abf0a4847b515e4db72d84fe10ccbeaaaeae58` |

**지금 필요한 사용자 조치는 없다.** 위 항목은 코드·시험 정비와 개발 PC의 검증 작업이다. 이번 문서 점검은 최종 전체 시험이나 서버 검증을 뜻하지 않는다.

Low Signal 물리 시험, 서명 인증서 확보, 사용 보류된 과거 자료의 전면 복구, 이미 완료·예외 수용한 화면 관찰 반복은 이 목록에서 제외한다. 현재 [1.0.32 운영·롤백 기준](../V2/05_운영_배포/operating_rollback_baseline.md)과 이번 후속 개발은 구분한다. 서버 적용·전체 백업·120분 재측정도 이 문서의 자동 후속 작업이 아니다. 새 딥러닝/대표성 분석 기능은 이번 기존 실행계획에 임의 추가하지 않았다.

문서 정리 완료와 구현 완료는 다르다. 각 항목은 위 완료 조건과 실제 검증 근거를 충족한 뒤 목록에서 내린다.

앞선 문서 감사와 후속 구현 기록을 구분해 보존한다. 최신 변경 경로 검토·소스 hash·문서 검산은 [읽기 복구 검산 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-read-verification.json)을 따른다. 이는 3.2 전체 완료나 제품 전체 통과를 뜻하지 않는다.
