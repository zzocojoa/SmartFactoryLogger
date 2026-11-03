# 실제 코드 기준 — 앞으로 진행할 미완료 작업

최종 코드 대조: **2026-11-03 재점검** · 브랜치: `codex/production-release-risk-validation-20261010`
이번 수정 기준 HEAD는 **`a46a241d1c8def2718b9651a4dd410695b4d9b0f`**다. 7.1 완료, 7.2 진행 중이다. 접수·저장된 큰 Unicode 행과 ASCII/Unicode 혼합 행의 정상 마감 실패를 재현하고, 행별 내용·버퍼 동시 보유량으로 예약을 보완했다. 선택한12개 큰 입력 조합은 원문·ID 보존/정상 마감, 더 큰8개 입력은 저장 전 명시적 출력 예산 실패로 구분했다. 최종 관련 회귀636개·0 skip·588.000초·exit0, 한정 상태 모델·조건부 산술 증명·Python 수치 대조를 확인했다. 전체 RSS나 모든 입력의 정상 저장을 증명한 것은 아니다. 운영 metadata 중첩·반복 실패 요구의 최종 대조는7.2, 초기 이력/index·객체/RSS는7.3, 접수 전·scan/field-limit 지연은7.4에 남는다. 이전625개 회귀의 startup 시간 초과·control/lifespan 종료 실패는11.1/11.2에 원인 미확정으로 보존한다. 완료 이력·검사 범위·재검사 명령은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md), 최종 소스·전체 로그·exit는 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-unicode-reader-verification-r1.json)을 따른다.

**기존 실행계획에서 남은 것은 U04·U05·U06·U08·U09의 5개 묶음·24개 하위 단계다.** 현재 하위 작업 목록은 45개 중 완료 21개, 진행 1개, 대기 23개다. U07의 작업 4·5·6과 하위 단계 7.1은 `done`이며, 현재 7.2는 `in-progress`이다. 이는 작업 분해 수이며 결함 수나 기능 완료율이 아니다. 추가로 확인된 설정 주기 결함 A01은 기존 24개와 별도로 기록한다.

이 문서는 구현 부족, 검증 부족, 최종 검사·통합을 구분한다. **24개 모두가 확인된 결함이라는 뜻은 아니다.** 아래 판정은 개발 브랜치 기준이며, 같은 문제가 운영 서버에서 발생했다는 판정이 아니다. 완료 이력과 예전 실패 로그는 별도 수행 기록에 보존한다.

기준: [현재 작업 목록](../../.taskmaster/tasks/tasks.json), [단계별 실행계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md), [구현 계약 r4](../01-plan/features/http-persistence-integrity.plan.md). 완료 이력은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에서 관리한다.

## 남은 작업 요약

분류는 다음처럼 사용한다.

- **확인된 오류:** A01은 재현 기록과 관련 소스가 현재와 일치한다. U08의 poll 시험 실패는 시험 구성 정비 대상이며, 실패만으로 실제 장비 수집 장애를 확정하지 않는다.
- **구현 보완:** 코드에서 누락·불일치 또는 미완성 범위를 확인했다. 실제 영향은 해당 회귀 시험으로 확인해야 한다.
- **검증 부족:** 해당 경계의 완료 근거가 없다. 시험부터 진행하고 실제로 실패한 처리만 수정한다.
- **최종 검사·통합:** 개별 수정이 끝난 뒤 전체 검사·설치본 검증·master 반영이 남았다.

| 실행 순서 | ID / 단계 수 | 앞으로 할 일 | 분류 |
|---|---|---|---|
| 1 | U05 / 3개: 7.2–7.4 | metadata 사본·별도 메모리 비용과 접수 전 지연 보완·계측 | 구현·계측 |
| 2 | U04 / 6개: 8.1–8.6 | 온도·이미지·CSV의 생산부터 저장·종료까지 독립 대조 | 구현·검증 보완 |
| 3 | U06 / 5개: 9.1–9.5 | 저장 상태를 API·화면·최종 판정에 일관되게 연결 | 계약·소비부 보완 |
| 4 | U08 / 7개: 10.1–11.4 | 17개 명세 대응, 시험 오류 정비, 최종 전체 검사·설치본 검증 | 검증·패키징 |
| 5 | U09 / 3개: 12.1–12.3 | 검증된 변경의 master 통합·원격 반영 | 통합 |
| 별도 | A01 / 기존 24개 밖 | 설정에 저장한 주기와 실행 중 주기가 달라지는 결함 처리 | 확인된 결함·계획 등록 필요 |

**진행 중인 단계는 7.2**이며, 대기 항목을 동시에 수정 중이라는 의미가 아니다. **코드에 필요한 처리가 없음을 읽어서 확인한 경우, 시험에서 실제 실패한 경우, 아직 시험하지 않은 경우를 구분한다.** 경계 시험이 처음부터 통과하면 근거를 남기고 불필요한 제품 수정을 하지 않는다.

**바로 다음 작업:** 7.2의 운영 metadata 중첩·반복 실패 완료 조건을 기존 source별 검산과 실제 owner 호출에 대응해 최종 대조한다. 이번 Unicode 정상 마감 수정의 근거는 아래7.2에 추가했지만, 선택된 입력 통과를 모든 입력의 무조건 정상 저장으로 확대하지 않는다. 저장 전 출력 예산 실패는 같은 ID의 실패 이력으로 남긴다. 운영 strict와 explicit offline 호환 경로를 구분한다. reader/index·등록부 전체 객체 비용은7.3, 접수 전/scan/field-limit 잠금 지연과 수신 연속성은7.4이며 A01·U08도 남는다.

## U05 — 메모리 비용과 접수 전 지연

| 단계 | 코드 근거와 남은 조치 | 완료 조건 |
|---|---|---|
| 7.2 | 설정 원문·decode·캐시된 정규화 결과와 fingerprint JSON·UTF-8 예약은 검증했다. 파서 내용·StringIO·진단 문자열의 선예약과 정리 수명은 검증했고, 설치본 provenance 원문·decode·파싱의 선예약과 반환 commit40의 호출자 수명까지 검증했다. 개발 환경 Git 출력도 실행 전 641바이트를 예약하고 stdout 전체를 메모리에 보유하지 않으며 HEAD 최대43바이트 읽기·오류 후 정리를 검증했다. 설정 스냅샷의 새 내용 선예약·반환 후 보유·공유 참조·일반 오류 정리는 검증했다. 반복 실패 때 기존 오류 등록부의 식별 해시·최초 시각을 재사용하는 것은 검증했다. 공정 이력 fact manifest 2종의 경로·SHA 반환 내용도 생성 전 예약과 호출자 사용/일반 오류 정리까지 검증했다. 최초 metadata의 runtime_info·created_at도 반환 내용 예약·일반 오류 정리를 검증했다. 이미지 최종 JSON의 출력 사본은 생성 전 예약·오류 정리·반환을 검증했다. 이미지 runtime manifest의 새 경로·해시 내용은 생성 전 예약, caller 반환 후 보유, 긴 공유 시각 중복 청구 방지와 오류 정리를 검증했다. 온도 활성/종료/retired 세대의 검증된 반환 문자열 공유와 컨테이너 분리는 확인했다. 종료 summary의 해시 읽기는 고정4KiB 선예약·재사용·일반 오류 정리와 현재 root 연결을 확인했다. 이전 파일의 원래 구간만 읽는 버퍼도 min(8192, 원래 크기)를 예약하고 현재 root에 연결했다. 인계 해시는 새 담당자의 adaptive 예약을 사용하며 여유0의 재시도/종료와 실패 이력을 보존한다. 운영 strict 경로의 독립 writer 우회는 차단했고 실제 큐의 초기화·정상 종료·원본 보존을 검증했다. runtime summary CSV의 원문 크기 사전 검사·파서 선예약·일반 오류/반환 전 참조 정리를 검증했다. 디코더 입력의 object/args/완료 프레임 수명과 표준 진단 문자열 공유도 검증했다. runtime summary 진단 JSON 3필드의 추가 문자열 해석 비용과 정리 수명은 검증했다. runtime 종료/과거 구간 SHA 비교의 임시 내용·반환 canonical 공유는 검증했다. realtime CSV의 join·마지막 행 읽기는 CSV 예산을 소비자 범위 끝까지 유지하고 일반 오류·헤더·C 파서·행 정리 후 반환하도록 검증했다. 새 읽기 예산 거절은 같은 등록 원본의 최신 이유를 보존해 재시도하며 이전 stage로 대체하지 않는다. 약4MiB ASCII 필드는 프로파일별 workspace63,179,984바이트로 기존 CSV64MiB 안에서 원본·ID를 보존하고 정상 마감하는 것을 검증했다. 읽기 청크의 ASCII/BOM 재검사·첫 헤더 H 한계·생성자/읽기 오류 정리도 검증했다. 추가로 큰 Latin1/비BMP Unicode와 ASCII 혼합 행에서 저장 후 마감 실패를 재현하고, [행별 메모리 산식](../../backend/FacilityData/spot_observation_fact.py#L1378)과 [디코딩 전 prefix 검사](../../backend/FacilityData/spot_observation_fact.py#L1527)로 보완했다. 선택한12개 조합은 정상 마감이며, 더 큰8개 조합의 저장 전 출력 예산 실패는 통과로 세지 않았다. 모든 입력 크기·owner 조합의 정상 저장이나 RSS 한도를 확정한 것은 아니다. 운영 owner의 남은 metadata 중첩·반복 실패 근거의 최종 대조도 남는다. 최초 오류 식별 등록부의 선택 규모·반복/전역 예산 포화 계측을 수행하고 7.3의 기존 등록부 비용에 연결했다. 등록부 전체 상한이나 정상 수집 연속성을 이번 짧은 probe만으로 통과 처리하지 않는다. 명시적 offline 경로는 호환성만 확인했다. 기본 runtime_info API의 호환성은 확인했으며 CSV 예산 밖이라는 범위를 명시한다. 이미지 offline 재구성의 범위는 실제 운영 호출과 구분해 점검한다. 공정 이력 fact의 bounded raw 해시 읽기·실패 후 CSV 보존은 검증했다. 최종 증거 읽기의 선택된 중첩 구간은 실제 시험·상태 모델·산술 증명으로 확인했다. 최초·갱신 aggregate 선예약·갱신 지역 참조 정리·[등록/미등록 읽기](../../backend/FacilityData/repository.py#L1888)의 성공·일반적인 잡힌 오류·미종료 핸들 예약은 검증했다. | 큰 metadata·반복 실패에서 읽기·직렬화·보관 내용의 중첩 수명과 실제 작업 공간을 설명하고 공유 참조를 중복 청구하지 않는다. 일부 경로의 예약·정리만으로 전체 메모리 비용을 완료 처리하지 않는다. |
| 7.3 | [이력 키 사전](../../backend/FacilityData/spot_observation_fact.py#L256), spool 인덱스, Python 객체, 이전 세대 증거·등록부, 파일별 미해결 metadata 상태 비용을 계측한다. 초기 CSV 파싱·행 fingerprint, 실행 경로 탐색·Path 캐시의 작업 공간과 U02의 전체 파일 대조·게시 보호 구간 비용도 포함한다. 해시 버퍼 예약으로 이 비용까지 검증했다고 보지 않는다. | 입력 규모·peak·측정 한계를 기록하고 payload 예산과 프로세스 메모리를 구분한다. 과거 키에 근거 없는 고정 한도를 추가하지 않는다. |
| 7.4 | [enqueue_detailed](../../backend/FacilityData/spot_observation_queue.py#L293)는 직렬화 뒤 접수 시각을 기록한다. 직렬화·설정 잠금·접수 전 지연을 접수 후 대기와 분리해 계측한다. | 계획의 0.5초/기본 3초 poll·1초 증거 flush 조건에서 수신 연속성과 원래 예정 시각을 대조한다. 실패·거절·계측 부족은 원래 ID에 연결한다. |


**7.2에서 실제로 다음에 할 일(제품 결함 확정 목록과 구분):**

1. 이미 검증한 설정/runtime/manifest/JSON/CSV 읽기 단위의 근거를 실제 운영 owner 호출 순서에 연결한다.
   각 내용의 생성·공유·소비자 보유·정리 시점과 CSV64MiB/SPOT16MiB 중 어느 예약이 유지되는지 한 표로 대조한다.
   초기 이력 인덱스나 Python 객체/RSS는7.3에 두며, 같은 문자열의 공유 참조를 새 사본으로 더하지 않는다.
2. 기존 반복 실패·복구 시험을 같은 원본 식별자/최초 실패 시각/최신 실패 이유/원래 ID와 연결하고,
   정상 온도 접수·저장 유지 근거가 실제 활성 owner 경로를 포함하는지 확인한다. 이미 있는 근거는 재사용하고
   빠진 조합만 시험한다. 단위 통과를 운영 metadata 전체 완료로 확대하지 않는다.
3. 위 대조에서 근거가 모두 연결된 경우에만7.2를 완료한다. 확인된 누락만 최소 수정한다. 이번 큰 Unicode 행의
   마감 수정은 그 대조에 사용할 완료 근거이며, 저장 전 출력 예산 실패8개를 정상 저장으로 바꾸는 작업은 아니다.

## U04 — 세 저장 경로의 생산부터 종료까지 독립 대조

[현재 검증기](../../backend/FacilityData/persistence_validation.py#L900)의 범위는 `CSV_ADMISSION_AND_REQUIRED_SINK_EVIDENCE`, 전체 `data_integrity_status`는 `NOT_EVALUATED`다. [온도 접수 호출부](../../backend/FacilityData/drivers/spot_api.py#L3107)는 비활성 시 반환하고 거절 시 로그를 남긴다. [이미지 접수](../../backend/FacilityData/drivers/spot_api.py#L1771)에는 비활성·정책/간격 제외·한도 거절 결과가 이미 있지만, 이 결과의 존재만으로 전체 생산 ID와 필수 출력의 독립 대조를 완료했다고 볼 수 없다. 이 경계부터 전체 대조를 완성해야 한다.

- **8.1:** 온도 생산 시작/끝과 정책 제외·접수·최종 거절을 ID별로 연결한다. 저장된 최소/최대 ID만으로 기대 범위를 만들지 않는다.
- **8.2:** 이미지 생산·정책 제외·거절을 연결한다. 재시도를 새 취득으로 세지 않고 같은 hash의 서로 다른 취득 ID는 보존한다.
- **8.3:** CSV 출력별 결과, JPEG/이미지 fact, 데이터/추적 증거의 성공·실패를 분리한다. 일부 저장 성공을 전체 성공으로 처리하지 않는다.
- **8.4:** 실제 CSV·fact·JPEG와 내용 hash를 독립 대조한다. 누락·중복·손상·같은 ID 다른 내용, JPEG만 있음/fact만 있음까지 검출한다. [기존 이미지 검증기](../../scripts/validate_spot_image_files.py)는 부분 근거로 재사용한다.
- **8.5:** 접수와 종료의 경쟁, 이전 세대 잔량, 마감 manifest를 실제 파일과 연결한다. 미종료·미확정을 정상 완료로 올리지 않는다.
- **8.6:** 추적 한도 초과 때 집계를 유지하고 상세 판정은 `INCOMPLETE`로 남긴다. legacy·비활성·증거 누락을 `PASS`로 채우지 않는다.

**구분해야 할 현재 동작:** 설명 파일을 끈 v2 수집은 실제 저장·정상 종료가 가능하지만, 현재 엄격한 v2 검증기는 설명 파일이 없어 `INCOMPLETE`를 반환한다([실제 회귀 시험](../../backend/tests/test_csv_logger_service.py#L5853)). 이를 운영 중 쓰기 실패와 혼동하지 않도록 필수 출력 계약·증거 부족을 U04/U06에서 구분해야 한다. 비활성 설명 파일을 새로 필수로 만들거나 과거 자료를 소급 수정하는 작업이 아니다.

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
| 10.1 | RV01–RV09, RR-T01–RR-T04, FR-T01–FR-T04의 17개 명세를 기대 결과별 코드·시험·로그·소스에 연결한다. | 재사용할 증거와 미충족 경계를 구별한다. 같은 근거를 독립 성공 실적으로 중복 집계하지 않는다. |
| 10.2 | 10.1에서 확인한 미충족 경계만 보완한다. | [실제 effect 시험](../../frontend/src/domains/FacilityData/hooks/useSpotViewModelEffects.test.ts)을 포함하고 mock 시험으로 실제 timer·URL 정리를 대신하지 않는다. |
| 10.3 | 계약·상태 전파·민감정보 최종 검토. | API·화면·검증기의 의미가 일치하고 비밀 노출이 없으며 과거 FAIL·INCOMPLETE가 보존돼야 한다. |
| 11.1 | poll 시험 경로·owner 정리를 수정하고 최종 소스의 `npm run health`를 실행한다. 아래 알려진 시험 구성 오류를 먼저 처리한다. | 전체 구성의 명령·로그·종료 코드·소스 식별자와 F01 포함 여부를 남긴다. 일부 모듈 검사로 전체 QA 통과를 주장하지 않는다. |
| 11.2 | health 밖의 변경 검증 도구에 실제 pytest/PowerShell 검사를 실행한다. | 변경 파일별 필요한 검사를 확정하고 누락·실패·건너뜀 이유를 기록한다. |
| 11.3 | 최종 프런트·PyInstaller·NSIS를 만든다. | [deploy.ps1](../../scripts/deploy.ps1)의 portable/ZIP과 [package.json](../../package.json)의 `npm run dist` NSIS를 구분해 버전·build commit·hash를 연결한다. |
| 11.4 | 새 설치본의 격리 설치·기동·정상 종료·데이터 보존 검증. | 설치된 바이트·원본 보존·미저장 잔량·종료 결과를 검산한다. 서버 설치는 자동 후속 작업이 아니다. |

**11.1의 알려진 시험 구성 오류:** [기존 poll 시험](../../backend/tests/test_temperature_followup_polling.py#L54)은 `facts.csv`, [실제 목적지 함수](../../backend/FacilityData/drivers/spot_api.py#L3082)가 쓰는 [파일명 상수](../../backend/FacilityData/spot_observation_fact.py#L46)는 `spot_observation_fact.csv`다. 실제 생성 owner의 종료/정리까지 맞춰 원본 시험을 다시 실행해야 한다. [기존 분리 검사](../../.tmp_data_quality_audit_20261028/failure-recheck.log)는 7개 실행에 failures=3/errors=3이며 시험 파일과 해당 목적지 결정 로직은 현재에도 유지된다. 이후 다른 이미지 처리 변경이 있으므로 spot_api.py 전체 바이트가 당시와 같다는 의미는 아니다. 파일명만 메모리에서 바꾼 진단 결과로 원본 시험 통과를 대신하지 않는다.

**최종 검사에 남은 조건:** 이번 JSON 변경의 관련617시험·0 skip·exit0, Ruff4파일·프로젝트 Mypy14소스 exit0은 수행 기록을 따른다. 추가한 `spot_diagnostics.py` 직접 Mypy는 기존 타입 오류3개(130/158/209행)로 exit1이고 baseline68d0에서도130/158/208행의 동일 오류가 재현됐다. 기본 검사 통과로 이 직접 검사 실패를 덮지 않으며11.2에서 영향 범위와 처리 근거를 최종 확인해야 한다. 이번 개발 환경 provenance 변경의 관련 회귀는 **395개·0 skip·435.452초·exit0**이며 최종 Ruff·프로젝트 Mypy14소스·version 직접 Mypy1소스는 exit0이다. 실제 자식 프로세스의 큰 출력·시간 초과 정리도 검사했다. 범위·이전 회귀 실패·제한은 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-dev-provenance-verification-r1.json)과 수행 기록을 따른다. 아래 이전 단위 수치와 합산하지 않는다. 이번 bundled provenance 변경의 관련 회귀는 **392개·0 skip·445.593초·exit0**이며 Ruff·프로젝트 Mypy14소스·version 직접 Mypy1소스도 exit0이다. 한정 상태 모델과 산술 증명·native 대조는 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-bundled-provenance-verification-r1.json)에 둔다. 전체 health나 실제 설치본 검사로 확대하지 않는다. 이번 고정 sentinel 변경의 관련 검사는 **214개·0 skip·380.857초·exit0**, Ruff·프로젝트 Mypy14소스·diff 검사 exit0이다. [7.2 고정 sentinel 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-fixed-sentinel-verification-r1.json)에 범위를 기록한다. 앞선 파서 예약 변경의 관련 7개 전체 모듈+10개 호출자 시험은 **388개·0 skip·433.077초·exit 0**, Ruff·프로젝트 Mypy(14개 소스) exit 0이다. 추가한 설정 지문 파일 직접 Mypy는 기존 `optionxform=str` 오류 2개로 exit1이며 기준 커밋에서도 동일하게 재현됐다. 이 추가 검사를 통과로 표시하지 않으며 11.2의 영향 파일 확인에 남긴다. 이전 소스의 8개 모듈 701개 결과와 합산하거나 전체 health 통과로 표현하지 않는다. 앞선 파서 변경의 범위·명령·소스 hash는 [7.2 파서 예약 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-parser-budget-verification-r1.json)에 둔다. F01 시험 모듈은 이 변경의 재실행 대상에서 제외했으며 자료의 존재·hash는 재확인했다. 11.1의 별도 poll 시험 경로·owner 정리 오류, 남은 변경 후 전체 health·17개 명세 대응·새 설치본 검증은 여전히 필요하다.

추가 검증 미완료: 이번625개 선택 회귀 r2의 기존 CSV-image startup0.5초 TimeoutError와 r3의 control/lifespan overlap 종료코드2는 원인 미확정이다. 집중5회/20회는 각각 통과했지만 전체 실패를 덮지 않으며11.1/11.2에서 원인과 최종 결과를 확인해야 한다. 제품·기존 시험의 시간 제한을 바꾸지 않았다. 자세한 로그·최신 실패는 수행 기록을 따른다.

F01은 사용자 준비가 필요한 미완료에서 제외한다. [보유 CSV](C:/Users/user/Downloads/Codex_Temperature_20260909_Goal_Package/fixtures/F01_startup_and_poll1.csv)는 1,303,015바이트이며 SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`가 시험의 기대값과 일치한다. 이 CSV는 [해당 시험](../../backend/tests/test_temperature_fact_queue.py#L1763)이 기존 기록 초기화를 기다리는 동안 새 온도 수신·공개·CSV 저장이 계속되는지 확인할 때 사용하는 원래 응답 자료다. 별도 장비나 새 현장 측정 자료를 뜻하지 않는다. 환경변수가 없으면 skip하므로, **최종 검사에 아래 환경변수를 포함하는 것이 개발 측 조치**다.

최종 검사 때 사용할 명령이며, 이번 문서 점검에서 전체 health를 다시 실행한 것은 아니다.

```powershell
$env:TEMPERATURE_GOAL_PACKAGE='C:\Users\user\Downloads\Codex_Temperature_20260909_Goal_Package'
npm run health
```

[백엔드 공식 실행기](../../scripts/run_backend_unittest.cjs)가 시험용 APPDATA/config를 분리한다. 직접 Python을 실행할 때도 같은 격리를 적용한다.

## U09 — master 통합·원격 반영

7.1 첫 읽기 경계 점검 시 로컬 master는 `eb9af6f1398d588733f3f1884411e2612496d267`, 당시 작업 브랜치 기준 HEAD는 `4826e87b505a356d95f161977e2d89c91f1aacbd`였다. `git merge-base --is-ancestor HEAD master`는 exit 1로, 당시 기준 HEAD가 로컬 master에 포함되지 않았음을 확인했다. 이후 읽기 경계 수정은 `5fc69b55`로 작업 브랜치에 커밋했으며 master 통합은 하지 않았다. 로컬에 저장된 원격 추적 ref는 실제 원격의 현재 상태를 보장하지 않는다. 실제 원격의 마지막 조회 기록은 [문서 점검 r6](../../.taskmaster/reports/remaining-code-audit-20261029-r6.json)이며, 이번에는 원격을 새로 조회하거나 쓰지 않았다. 통합 단계에서 다시 확인해야 하며, 로컬 수정·커밋을 원격 반영 완료로 세지 않는다.

- **12.1:** U01–U08 완료 근거·diff·산출물 신원을 검토하고 소유 작업의 미커밋 변경을 정리한다. 다른 작업의 미추적 문서를 일괄 commit하지 않는다.
- **12.2:** master에 통합하고 영향 검사를 수행한다. 충돌 해결로 코드가 바뀌면 해당 검사·빌드 근거도 갱신한다.
- **12.3:** 원격 ref·최종 HEAD·검증 증거의 일치를 확인해 완료 기록을 남긴다. 원본 자료·보호 stash·기존 운영 설치본을 보존한다.

## A01 — 별도 조치가 필요한 설정 주기 결함

**확인된 결함이며 현재 24개 잔여 단계에 포함된 것으로 세지 않는다.** 기존 계획에 등록할 처리 범위를 정리한 뒤 수정·검증해야 한다.

[Configuration manager](../../backend/Configuration/Configuration_DB_Manager.py#L383)는 새 INI 대신 기존 `config.INTERVAL_SEC`으로 값을 만들고, [변경 비교](../../backend/Configuration/Configuration_DB_Manager.py#L475)는 `system.intervalsec`을 사용해 생성 키 `system.interval_sec`와 다르다. [설정 저장 함수](../../backend/Configuration/service.py#L703)는 파일 저장 후 이 reload/apply 경로를 사용한다.

[격리 재현 기록](../../.tmp_data_quality_audit_20261028/interval-probe.json)은 요청/파일 1.0초, 실행값/스냅샷 0.2초, 적용 함수 호출 0회, `restart_required=false`다. 당시 Configuration manager의 [소스 hash](../../.tmp_data_quality_audit_20261028/recheck-source-hashes.json)와 현재 바이트가 일치한다. 이번 점검에서 재현을 새로 실행하지는 않았다.

**할 일:** INI 읽기와 변경 키를 일치시키고 저장값→실행값→실제 수집 간격→응답의 적용/재시작 안내를 검증한다. [화면의 변경 항목 명칭 매핑](../../frontend/src/domains/Configuration/components/SettingsModal/useSettingsModalState.ts#L225)에도 `system.intervalsec`이 있으므로 같은 계약으로 정비한다. 여기서 `system.interval_sec`은 [PLCService의 통합 수집 주기](../../backend/FacilityData/service.py#L161)이며 SPOT 장비의 온도 HTTP 요청 간격과 동일하지 않다. SPOT도 [poll 시작 시 간격 계산](../../backend/FacilityData/drivers/spot_api.py#L4566)을 하므로 실행 중 변경의 적용 시점은 별도 검증이 필요하다. SPOT 동적 적용은 정적 검토 사항이며 위 통합 주기 결함의 재현 결과와 혼합하지 않는다. 운영 주기를 임의 변경하거나 SPOTViewer 기본값을 복사하는 작업이 아니다.

**관리상 남은 조치:** A01을 정식 작업으로 등록해 담당 범위·회귀 검사를 연결해야 한다. 현재 24개만 완료한 뒤 A01을 누락한 채 “브랜치의 모든 작업 완료”로 보고하지 않는다. 이번 문서 점검에서는 작업을 새로 등록하거나 기존 실행 순서를 변경하지 않았다.

## 점검 근거와 적용 범위

[r10](../../.taskmaster/reports/remaining-code-audit-20261029-r10.json)은 6.2 수정 전 27개 대기 항목의 코드·기존 근거 대조다. 이후 6.2·6.3·7.1을 완료했고 현재는 7.2 진행 1개·대기 23개다. 이전 개발 환경 provenance 수정의 소스·검사는 [7.2 개발 환경 provenance 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-dev-provenance-verification-r1.json), 당시 완료 근거는 각 단계의 이전 검산을 따른다. 그 단위의 관련 회귀 395개·0 skip·435.452초·exit0, Ruff·기본 Mypy·version 직접 Mypy는 exit0이다. 설정 지문 파일 직접 Mypy의 기존 2개 오류(exit1)는 별도 남아 있다. 앞선 파서 변경의 첫 회귀에서는 살아있는 sidecar 확인 예약34,456바이트를 CSV 행 잔량으로 오인한 시험1개가 실패했다. 같은 예약 겹침을 재현해 행 소유 예약과 종료 후 전체 잔량을 구분하도록 고쳤고 원래 실패 로그를 보존했다. 이전 최종 증거 읽기 단위의 첫 전체 실행에서 발생한 재시도 시험 실패와, 별도로 확인한 시험 관찰 읽기의 Windows 공유 간섭 재현·수정도 수행 기록에 보존했다. 그 이전 실패의 정확한 원인은 확정하지 않았다. 기존 로그는 재실행 결과로 표현하지 않는다. 이미 완료한 처리를 다시 미완료로 올리거나 아직 시험하지 않은 경계를 확정 결함으로 표현하지 않는다. 전체 health·새 설치본·서버 확인·배포·원격 쓰기는 수행하지 않았다.

**이전 검증의 위험 평가:** 이전 Git 출력 변경은 예약·프로세스·임시 핸들·예외 정리의 순서가 결합돼 고위험으로 평가했다. 단일 호출·고정된 다른 점유량·유한한 stdlib 종료/정리라는 가정 아래 TLA+/TLC 24설정·15도달·309상태와 의도적 오류14개를 주 담당자가 재검사했다. native RED는 예약 전 Git 실행을 재현했고, 실제 프로세스 종료와 핸들 닫힘은 회귀 시험으로 대조했다. 임시 디스크 크기·자식 메모리·RSS·동적 경합·영구 정지한 OS 종료는 이 모델의 보장이 아니다. 고정641 산식은 실제 경계 시험으로 확인했으며 새 Lean 증명을 주장하지 않는다. 이전 고정 sentinel 해시 재사용은 상태·소유권·산술 변경이 없어 별도 모델을 생략하고 실제 설명표 전체의 canonical SHA256 일치와 native 의도적 오류2개를 검사했다. 형식 모델의 통과로 표시하지 않는다. 파서 내용의 선예약·거절 후 생성 방지·정리 후 반환은 TLA+/TLC 20설정·16도달·347상태와 실제 Python에서 확인했다. 예약 산식은 명시한 내용량 가정 아래 Lean 정리6개와 실제 입력19개·한도 경계57개를 대조했다. 의도적 오류는 TLA13개·Lean12개 모두 탐지했다. CPython 내부 할당량 자체나 RSS를 증명한 것은 아니다. 이전 캐시 정규화의 예약·일반 오류 정리는 TLA+/TLC, 28×본문 문자 수 상한은 명시된 파서/Unicode 가정 아래 Lean과 native 대조로 확인했다. 이전 설정 지문 JSON의 검증도 보존한다. 파서 C 구현의 식 평가 중 임시 할당·decoder/encoder 내부 할당·RSS·동일 크기 외부 파일 변경까지 포함한 증명이 아니며 상세 결과는 수행 기록에 둔다. 이전 공정 이력 해시 읽기의 고정 8KiB 검증도 보존한다. 새 AGENTS.md에 따라 metadata 읽기의 예외·예약 이전·미종료 핸들 보유를 고위험으로 평가했다. 등록/미등록 읽기 모델의 이전 근거는 보존하고, 최종 증거 읽기의 상태 모델·예약 산술 증명·의도적 오류 검사와 native 대조를 주 담당자가 수행했다. 미확정 핸들은 복구 대기 상태로 남기며 정상 정리 완료로 간주하지 않는다. 실제 Python의 일반적인 catch 정리는 회귀 시험으로 대조했다. 상태 모델은 실제 바이트 산식을 증명하지 않으며, 산술 증명은 명시한 가정 아래 최종 읽기의 선택된 중첩 구간만 다룬다. Python GC·임의 외부 예외 보관·후속 복구 전체·시작/종료 전체는 두 모델의 범위 밖이다. 모델별 소스 대응·가정·범위·수치·명령과 초기 모델 표현의 미해결 관찰은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에 둔다. 모델 통과를 실제 구현 전체의 검증으로 확대하지 않는다. 앞으로 U05의 남은 작업 공간·수명과 U04의 접수·종료·설정 세대·필수 출력 집계도 [프로젝트 검증 지침](../../AGENTS.md)에 따라 평가한다.

**지금 사용자가 준비할 자료나 수행할 조작은 없다.** F01 확보는 완료됐고, 남은 항목은 개발·시험·통합 작업이다. 향후 격리 VM 인증처럼 실제 사용자 입력이 필요한 단계는 구체적인 실행이 준비됐을 때만 안내한다.

Low Signal 물리 시험, 서명 인증서 확보, 사용 보류된 과거 자료의 전면 복구, 이미 완료·예외 수용한 화면 관찰 반복은 이 목록에서 제외한다. [1.0.32 운영·롤백 기준](../V2/05_운영_배포/operating_rollback_baseline.md)과 이번 후속 개발은 구분한다. 서버 적용·전체 백업·120분 재측정·새 딥러닝 기능은 자동 후속 작업이 아니다.

목록에서 항목을 내리는 조건은 **해당 코드와 실제 검증 근거가 위 완료 조건을 충족하는 것**이다. 이번 문서 정리는 제품 구현 완료나 전체 QA 통과를 뜻하지 않는다.
