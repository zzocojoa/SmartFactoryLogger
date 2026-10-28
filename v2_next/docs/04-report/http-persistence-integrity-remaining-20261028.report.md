# 실제 코드 기준 — 앞으로 진행할 미완료 작업

최종 코드 대조: **2026-10-29 01:10 KST** · 브랜치: `codex/production-release-risk-validation-20261010`
개발 기준: `4471f3ab` 이후 U03 최초 metadata 쓰기 닫기 불확실성 수정. 아래 소스 SHA256과 검산 기록으로 실제 검증 바이트를 구분한다. 파일명의 20261028은 최초 작성일이다.

**기존 실행계획에서 남은 것은 U03–U09의 7개 묶음·36개 하위 단계다.** 현재 작업 목록은 45개 중 완료 9개, 진행 1개, 대기 35개다. 이는 작업 분해 수이며 결함 수나 기능 완료율이 아니다. 추가로 확인된 설정 주기 결함 A01은 기존 36개와 별도로 기록한다.

이 문서는 **현재 남은 작업만** 구현 부족, 검증 부족, 최종 검사·통합으로 구분한다. 36개 모두가 확인된 결함이라는 뜻은 아니다. 문서 재점검 뒤 승인된 실행계획에 따라 U03의 최초 metadata 쓰기 닫기 불확실성을 수정했다. 해당 부분의 근거는 아래에 추가했으며 전체 하위 단계 상태는 바꾸지 않았다. 3.2의 전체 완료 조건은 아직 충족하지 않았다. 아래 판정은 개발 브랜치의 코드 기준이며, 같은 문제가 운영 서버에서 발생했다는 판정이 아니다.

기준: [현재 작업 목록](../../.taskmaster/tasks/tasks.json), [단계별 실행계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md), [구현 계약 r4](../01-plan/features/http-persistence-integrity.plan.md). 완료 이력은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에서 관리한다.

## 남은 작업 요약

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

현재 진행 상태는 **3.2 하나**다. 마지막 갱신 내용의 무유입 복구와 재시도 전 외부 파일 보존은 확인했다. 정상 작성된 metadata의 무유입 접근 회복 및 파일 누락·손상·교체·읽기 닫기 불확실성은 확인했다. 최초 쓰기 닫기 전후 오류의 소유권 보존도 수정했고, 다음은 임시 쓰기와 기존 파일 건너뛰기 등 남은 경계다. 다른 대기 항목을 동시에 수정 중이라는 의미가 아니다.

## U03 — 필수 CSV 설명 파일의 복구·종료 판정

sidecar는 CSV와 함께 저장하는 `.metadata.json` 설명 파일이다. 최초 쓰기 실패의 무유입 복구는 이미 구현돼 있으므로 남은 작업은 다음과 같다.

| 단계 | 실제 코드에서 확인한 미완료 | 해야 할 일·완료 조건 |
|---|---|---|
| 3.2 | [갱신 준비](../../backend/FacilityData/repository.py#L1810)·[게시](../../backend/FacilityData/repository.py#L1870)·[복구](../../backend/FacilityData/repository.py#L2364)를 연결했지만 임시 파일 쓰기/flush/close, 마지막 rename 직전 파일 교체 경쟁과 연속 갱신의 경계 검증은 남았다. 갱신 임시 파일은 여전히 `write_text`를 사용해 닫기 실패 때 실제 쓰기 handle을 보관하는 경로가 없다. 최초 쓰기 닫기 전후 오류는 수정·검증했고, 최초 부분 쓰기/flush는 원문 보존과 자동 재쓰기 차단을 확인했으며, 존재 확인과 생성 사이 교체는 남아 있다. | 실제 파일과 보존된 마지막 요청 내용·원래 세대를 대조한다. 다른 파일을 덮어쓰지 않고 닫힘/소유권 불확실성은 보존한다. 실제 실패를 재현한 뒤 필요한 처리만 수정한다. stat/hash의 사전 확인만으로 마지막 교체 경쟁까지 해결됐다고 주장하지 않는다. |
| 3.2 | [기존 metadata 처리](../../backend/FacilityData/repository.py#L1915)는 파일 존재/캐시만으로 건너뛴다. 현재 실행이 새로 생성하거나 복구한 metadata의 주기 검사는 연결했다. 이미 존재하는 파일을 캐시/존재만으로 건너뛰는 경로의 소유권 확인·검사 편입은 남았다. 갱신·미완료 표시의 파일 없음/읽기·JSON 실패 경로는 `None`을 반환하며 쓰기 실패와 같은 미해결 상태 등록을 하지 않는다. | 새 입력·화면 조회가 없어도 필수 파일의 누락·손상·교체를 감지한다. 읽기 실패·종료 실패와 실행 중 필수 파일 상태를 연결한다. [종료 함수](../../backend/FacilityData/repository.py#L3895)가 실패를 반환하는 기존 보호는 유지하며, 다른 경로나 세대의 정상 결과를 차용하지 않는다. |
| 3.2 | [주기 검사](../../backend/FacilityData/repository.py#L2369)의 예산 포화·재시도 상한·종료 경쟁 검증이 남았다. 파일 누락·손상·동일 내용 교체·읽기 닫기 전후 오류는 실제 파일 시험으로 확인했으므로 재실행 대상으로 올리지 않는다. | 실제 파일과 자원으로 시험한다. 닫힘/소유권이 불확실하면 원문과 잔량을 보존하고 자동 정상 판정을 막는다. 원래 세대·예약·실패 이력도 함께 대조한다. |
| 3.3 | 실행 중 상태와 [종료 검증기](../../backend/FacilityData/persistence_validation.py)의 내용·해시·계약 판정을 연결한 전체 경계 시험이 남았다. 검증기의 누락·해시 변경·오래된 마감 거절 자체는 [기존 시험](../../backend/tests/test_csv_logger_service.py#L997)에 있으므로 새 구현으로 반복하지 않는다. | 3.2 복구 전후와 설정/날짜 전환을 거친 같은 파일·세대를 실행 중 상태와 최종 검증기 양쪽에서 대조한다. CSV 행·metadata·원래 세대와 종료 결과가 일치해야 한다. 비필수·legacy 계약은 소급 변경하지 않는다. |

중복 작업을 피하기 위해 재사용할 근거: [최초 복구의 외부 파일 보존](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-foreign-verification.json), [최초 복구의 읽기·닫기](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-readback-verification.json), [마지막 갱신 내용의 복구](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-verification.json), [재시도 전 파일 교체](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-update-replacement-verification.json), [정상 파일의 무유입 읽기 장애·회복](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-existing-access-verification.json). 이 근거가 다루는 범위는 다시 미완료로 올리지 않으며, 마지막 rename 경쟁이나 위 남은 경계까지 통과한 것으로 확대하지 않는다.

[주기 검사의 불확실성 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-continuous-uncertainty-verification.json): 처음부터 1개 시험/5개 경우·10.569초·exit 0, ruff exit 0. 제품 바이트와 기존 시험 AST가 같아 직전 204개 근거를 재사용했다. 새 결함 수정이나 전체 회귀 재실행으로 집계하지 않는다.


[최초 쓰기 닫기 불확실성 수정·검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-initial-close-verification.json): 실제 열린 writer와 파일 신원이 빠지는 RED 1개/2개 경우를 수정했다. 관련 206개·0 skip·246.763초·exit 0 후 타입 선언만 정정했으며, 실행 AST 동등성을 확인하고 최종 3개·9.729초 및 ruff·mypy(13개 소스)를 다시 통과했다. 원문·예약·실패 이력은 유지한다. 기존 생성 내용 캡처 시험은 실제 JSON 직렬화/파일 열기 경계로 옮겼으며 무유입 복구 검증 조건은 유지했다.

[최초 쓰기·flush 경계](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-initial-write-verification.json)는 실제 부분 쓰기·부분 쓰기 뒤 예외·flush 오류 3개 경우를 처음부터 통과했다(1개 시험·3.479초·exit 0, ruff exit 0). 제품 바이트와 기존 시험 AST는 직전 검산과 같으며, 별도 전체 회귀를 재실행하지 않았다.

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
| 7.2 | [metadata JSON 생성](../../backend/FacilityData/repository.py#L1915)은 예약 전에 수행된다. 최초 복구의 보관 내용 예약과 별도로 생성·갱신·마감 임시 사본 비용을 반영한다. | 큰 metadata·반복 실패에서 실제 작업 공간을 설명하고 공유 참조를 중복 청구하지 않는다. |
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

**현재 검사 근거의 한계:** [최초 쓰기 닫기 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/3.2-sidecar-initial-close-verification.json)의 관련 회귀는 206개·0 skip·exit 0이다. 뒤이은 타입 선언 변경은 별도 실행 AST 대조·최종 3개 검사와 ruff·mypy exit 0으로 확인했다. 검사 수를 합산하지 않으며 전체 health·17개 명세·새 설치본 검증은 미완료다.

F01은 대기 사유가 아니다. [보유 CSV](C:/Users/user/Downloads/Codex_Temperature_20260909_Goal_Package/fixtures/F01_startup_and_poll1.csv)의 존재와 SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`를 확인했다. [해당 시험](../../backend/tests/test_temperature_fact_queue.py#L1669)은 환경변수가 없으면 skip한다. 이미 보유한 원시 입력과 인위적 I/O 지연으로 poll·화면 게시·CSV 기록의 지속을 검사하며, 과거 현장의 당시 성능을 재현하는 자료는 아니다. **사용자가 새 파일을 준비할 필요는 없다.**

최종 검사 때 사용할 명령이며, 이번 문서 점검에서 전체 health를 다시 실행한 것은 아니다.

```powershell
$env:TEMPERATURE_GOAL_PACKAGE='C:\Users\user\Downloads\Codex_Temperature_20260909_Goal_Package'
npm run health
```

[백엔드 공식 실행기](../../scripts/run_backend_unittest.cjs)가 시험용 APPDATA/config를 분리한다. 직접 Python을 실행할 때도 같은 격리를 적용한다.

## U09 — master 통합·원격 반영

2026-10-29 00:50 KST에 `git ls-remote --heads origin codex/production-release-risk-validation-20261010 master`와 로컬 ref를 다시 읽어 확인했다(exit 0). 원격 쓰기나 master 통합은 하지 않았다. 아래는 해당 확인 시점의 스냅샷이다.

| 대상 | 확인한 commit |
|---|---|
| 로컬 작업 HEAD | `23c5ce6eb8eac11dcfb2cfd5e2f30e5d3cd1d8e7` |
| 원격 작업 브랜치 | `896727c2220f44b557a44917a8f633739144ec58` |
| 로컬/원격 master | `eb9af6f1398d588733f3f1884411e2612496d267` |

`git rev-list --left-right --count master...HEAD` 결과는 `0 / 547`다. 커밋 수이며 기능 수가 아니다. 표의 로컬 HEAD와 현재 미커밋 수정은 원격 작업 브랜치와 master에 미반영이다. 원격 작업 브랜치에 이미 반영된 이전 작업까지 전부 미반영이라는 뜻은 아니다.

- **12.1:** U01–U08 완료 근거·diff·산출물 신원을 검토하고 소유 작업의 미커밋 변경을 정리한다. 다른 작업의 미추적 문서를 일괄 commit하지 않는다.
- **12.2:** master에 통합하고 영향 검사를 수행한다. 충돌 해결로 코드가 바뀌면 해당 검사·빌드 근거도 갱신한다.
- **12.3:** 원격 ref·최종 HEAD·검증 증거의 일치를 확인해 완료 기록을 남긴다. 원본 자료·보호 stash·기존 운영 설치본을 보존한다.

## A01 — 별도 조치가 필요한 설정 주기 결함

**확인된 결함이며 기존 36개 단계에 포함된 것으로 세지 않는다.** 기존 계획에 등록할 처리 범위를 정리한 뒤 수정·검증해야 한다.

[Configuration manager](../../backend/Configuration/Configuration_DB_Manager.py#L383)는 새 INI 대신 기존 `config.INTERVAL_SEC`으로 값을 만들고, [변경 비교](../../backend/Configuration/Configuration_DB_Manager.py#L475)는 `system.intervalsec`을 사용해 생성 키 `system.interval_sec`와 다르다. [설정 저장 함수](../../backend/Configuration/service.py#L703)는 파일 저장 후 이 reload/apply 경로를 사용한다.

[격리 재현 기록](../../.tmp_data_quality_audit_20261028/interval-probe.json)은 요청/파일 1.0초, 실행값/스냅샷 0.2초, 적용 함수 호출 0회, `restart_required=false`다. 당시 Configuration manager의 [소스 hash](../../.tmp_data_quality_audit_20261028/recheck-source-hashes.json)와 현재 바이트가 일치한다. 이번 점검에서 재현을 새로 실행하지는 않았다.

**할 일:** INI 읽기와 변경 키를 일치시키고 저장값→실행값→실제 수집 간격→응답의 적용/재시작 안내를 검증한다. 여기서 `system.interval_sec`은 [PLCService의 통합 수집 주기](../../backend/FacilityData/service.py#L161)이며 SPOT 장비의 온도 HTTP 요청 간격과 동일하지 않다. SPOT도 [poll 시작 시 간격 계산](../../backend/FacilityData/drivers/spot_api.py#L4558)을 하므로 실행 중 변경의 적용 시점은 별도 검증이 필요하다. SPOT 동적 적용은 정적 검토 사항이며 위 통합 주기 결함의 재현 결과와 혼합하지 않는다. 운영 주기를 임의 변경하거나 SPOTViewer 기본값을 복사하는 작업이 아니다.

## 이번 점검의 식별값과 제외 범위

아래 제품 소스는 최초 쓰기 닫기 수정의 최종 3개 검사·정적 검사와 결합한다. 시험 소스는 이후 부분 쓰기/flush 경계 추가를 별도 검산으로 구분한다. 앞선 관련 206개 검사와의 차이는 파일 모드 타입 선언뿐이며 검산 기록의 실행 AST 대조로 구분한다. 현재 소스의 전체 health는 아직 실행하지 않았다.

| 파일 | SHA256 |
|---|---|
| `backend/FacilityData/repository.py` | `f99ad6be7690c923bd50adf657c99f465bb14e451373bad68035c37701399eca` |
| `backend/tests/test_csv_logger_service.py` | `1cb8271f322eed9e13b5c1eb35eee68ec721b93f24cbcd59513ce482b080db36` |
| `backend/FacilityData/drivers/spot_api.py` | `8ea6a04a8da0447a34fd79d45b775d3b96ce3e2225ff0953a07d45ff6da4ff49` |
| `backend/tests/test_temperature_followup_polling.py` | `a59d9d5de2ea2383e99c34441d5601679330c330f2f48bae15c8dfcc56289e42` |
| `backend/Configuration/Configuration_DB_Manager.py` | `6268cf4e44f7e62c0794a43df2abf0a4847b515e4db72d84fe10ccbeaaaeae58` |

**지금 필요한 사용자 조치는 없다.** 위 항목은 코드·시험 정비와 개발 PC의 검증 작업이다. 이번 문서 점검은 최종 전체 시험이나 서버 검증을 뜻하지 않는다.

Low Signal 물리 시험, 서명 인증서 확보, 사용 보류된 과거 자료의 전면 복구, 이미 완료·예외 수용한 화면 관찰 반복은 이 목록에서 제외한다. 현재 [1.0.32 운영·롤백 기준](../V2/05_운영_배포/operating_rollback_baseline.md)과 이번 후속 개발은 구분한다. 서버 적용·전체 백업·120분 재측정도 이 문서의 자동 후속 작업이 아니다. 새 딥러닝/대표성 분석 기능은 이번 기존 실행계획에 임의 추가하지 않았다.

문서 정리 완료와 구현 완료는 다르다. 각 항목은 위 완료 조건과 실제 검증 근거를 충족한 뒤 목록에서 내린다.

문서 재점검에서는 실제 코드·시험의 경계, 링크·소스 hash, 작업 45개 중 남은 36개 ID, F01, 기존 로그와 원격 ref를 대조했다. 최근 제품 수정·관련 206개 검사·타입 선언 정정 후 최종 3개 검사의 소스를 별도 hash로 구분했다. 새 전체 health·빌드·설치·서버 검증은 실행하지 않았다.
