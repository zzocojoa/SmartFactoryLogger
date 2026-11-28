# HTTP 수집·저장 명세 17개 검증 근거

2026-11-26 사전 대조 기록이다. [기준 명세 r4](../01-plan/features/http-persistence-integrity.plan.md#3-check--시험과-완료-기준)와 [단계별 실행계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md#4-하위-단계와-완료-조건)의 U08 10.1–10.3에서 사용한다. 현재 개발 작업 트리의 기준 HEAD는 `6814593a52de015229c46fc7559663f99a4042f7`이다. 실행별 시험 소스의 실제 SHA256은 각 기록에 둔다.

## 명세별 근거와 남은 확인

각 행의 시험은 증거가 있는 경계에만 연결했다. 마지막 열은 최종 판정에 필요한 확인이다. 17개 모두 최종 소스의 통합 판정을 기다린다.

| 명세 | 계약 | 확인된 경계와 원시 근거 | 최종 판정에 필요한 확인 |
|---|---|---|---|
| RV01 | R01, R02 | 처리 중 항목과 두 출력에 대기를 합산하는 CSV 시험을 실행했다. 별도 온도 시험에서 저장 증거가 대기 중이어도 신선도가 유지됐다. [CSV 예산 시험](../../backend/tests/test_csv_logger_service.py#L9880) · [이번 경계 시험][current] · [온도 상태][status] | CSV flush 실패가 지속되는 한 실행에서 queue·deferred·buffer·inflight·trace의 개수·bytes 상한, 신규 저장 거절, 온도 갱신을 함께 확인한다. |
| RV02 | R02 | 실제 스풀의 복구 읽기가 공유 예산을 사용하고 원본을 보존하는 사례와 같은 관측의 재시도 뒤 원시 fact 한 행을 확인했다. [스풀 예산 시험](../../backend/tests/test_temperature_fact_queue.py#L6764) · [이번 경계 시험][current] · [온도 출력][temperature] | 본 파일 쓰기가 장시간 실패하고 스풀만 가능한 조건에서 누적 bytes, 복구 단위, 한도 도달·명시 거절, 미복구 파일 보존을 함께 확인한다. |
| RV03 | R03 | 한 이벤트의 v1 성공과 v2 전용 실패를 주입해 미완료 상태와 출력별 처리·재시도를 확인했다. [CSV 출력별 시험](../../backend/tests/test_csv_logger_service.py#L8557) · [이번 경계 시험][current] | v1·v2 실제 파일과 출력 증거를 최종 독립 검증기로 연결하고 v1 중복 쓰기 0건 및 미완료 종료의 판정을 확인한다. |
| RV04 | R03 | 온도 출력 두 행에서 이전·새 목적지와 설정 세대를 원래 접수 자료에 연결했다. 이미지에도 접수 목적지 시험이 있다. [온도 세대 변경](../../backend/tests/test_temperature_production_integration.py#L248) · [이미지 접수 목적지](../../backend/tests/test_image_production_integration.py#L193) · [온도 출력][temperature] · [종료 증거][closeout] | 접수 직후 AUTO_SAVE, 경로, CSV 계약을 바꾸는 각각의 경우에 기존 접수가 소급 비활성화되거나 이동하지 않는지 독립 대조한다. |
| RV05 | R04 | CSV 데이터 쓰기 뒤 추적 게시 재시도에서 데이터 바이트가 유지됐다. 온도 관측은 증거 대기에서 완료로 바뀌어도 과거 실패를 보존했다. [CSV 증거 재시도](../../backend/tests/test_csv_logger_service.py#L8381) · [이번 경계 시험][current] · [온도 상태][status] | 실제 CSV와 추적의 성공·대기·불확정, 한 번만 저장, 미확정이 남은 종료의 실패를 동일 실행의 원시 자료에서 연결한다. |
| RV06 | R04 | CSV 접수 때 payload와 ID를 고정하는 시험을 실행했다. 반복 참조·API 재조회 중 원래 관측 시각도 유지됐다. [CSV 접수 고정](../../backend/tests/test_csv_logger_service.py#L9716) · [이번 경계 시험][current] · [관측·참조 대조][reference] | 재시도에 실제 freshness 경계를 넘겨도 최초 행·시각·sample_seq·공정 판정이 동일함을 재시도 전후 바이트로 확인한다. |
| RV07 | R05 | UI 요청이 없는 경우 이미지의 실제 목적지 장애와 회복을 확인했다. 별도 종료 시험에서는 이미지 과거 실패가 남아 종료 코드 2를 기록했다. [독립 목적지 복구](../../backend/tests/test_csv_image_startup.py#L1082) · [이번 경계 시험][current] · [종료 증거][closeout] | 한 실행에서 이미지 저장 실패→upstream 억제→UI 비의존 회복, 이전 실패 유지, 영구 손상의 수동 복구를 상태와 실제 자료로 연결한다. |
| RV08 | R06, IC04 | 압력 중 같은 장비의 캐시 200, 캐시 없음 503, 억제된 요청과 이미 발송한 요청을 대조했다. 온도 우선 대기의 별도 시험 코드가 있다. [온도 우선 대기](../../backend/tests/test_spot_api.py#L5686) · [이미지·API 상태][status] | BLOCKED의 신규 dispatch 0과 NORMAL의 간격·온도 양보를 같은 관찰에서 비교한다. 잠금 밖 양수 대기, 캐시 나이, 억제 사유와 센서 오류 분류를 확인한다. |
| RV09 | R02 | 범위 상세 제한 뒤 총계 보존을 시험했다. 별도 판독에서 상세 2건이 생략되어도 생산·거절 총계 3건이 유지됐고 `INCOMPLETE`였다. [범위 상한 시험](../../backend/tests/test_persistence_trace.py#L795) · [이번 경계 시험][current] · [판독 범위][scope] | 명세의 4,096개 경계와 실제 추적 쓰기 실패를 함께 주고, 감시 유지·상세 증거 부족·종료 집계의 범위를 확인한다. |
| RR-T01 | RR01 | pending이 남아도 정상 복귀에 연속 제어 주기 3회가 필요한 시험을 실행했다. 기존 실제 0.5초·3초 poll 및 1초 flush 관찰은 주기 시험의 근거다. [복구 주기 시험](../../backend/tests/test_persistence_pressure.py#L97) · [이번 경계 시험][current] · [실제 주기 관찰][timing] | 50–80% 점유, 처음 1–2초 지연, 여러 제어 위상, 실제 쓰기 실패 뒤 유입 지속을 함께 실행해 예정 시각 유지와 NORMAL 복귀, 과거 실패 보존을 확인한다. |
| RR-T02 | RR02 | 다른 목적지의 probe 성공을 재사용할 수 없는 사례와 온도 세대 전환 원시 파일을 확인했다. [목적지 독립 probe 시험](../../backend/tests/test_csv_image_startup.py#L917) · [이번 경계 시험][current] · [온도 출력][temperature] | 로그 폴더만 실패, 이미지 폴더만 실패, 추적만 실패를 각각 구분한다. 설정·날짜 전환과 UI 없이 회복된 실제 목적지, 본 파일 미해결 오류를 함께 대조한다. |
| RR-T03 | RR03 | JPEG 부분 쓰기 후 원래 취득 ID를 유지하는 시험을 실행했다. JPEG 성공 뒤 fact 재시도에서도 원래 JPEG revision과 JPEG/fact 각 1개를 대조했다. [부분 JPEG 시험](../../backend/tests/test_image_shutdown_evidence.py#L1376) · [이번 경계 시험][current] · [이미지 출력][image] | 유효 JPEG 1MiB 직하·직상 및 1,500,000바이트, 동시 활성 한 건, 추가 복사 예약, 실제 백오프 초기화를 기존 두 실패 경로와 대조한다. |
| RR-T04 | RR04, IC03 | 서버 응답 코드·CORS 헤더와 실제 화면 effect의 타이머·URL 수명 경계를 확인했다. 화면 증거는 아래 FR-T04와 같은 기록이다. [실제 effect 시험](../../frontend/src/domains/FacilityData/hooks/useSpotViewModelEffects.test.ts#L68) · [공유 이미지·화면 증거][status] | 억제 4회 이상 뒤 자동 회복, upstream 0·downstream 503, 양수 fallback, 일반 3회 재시도, 숨김·설정 변경·종료를 서버와 화면의 같은 시험에서 연결한다. |
| FR-T01 | FR01 | UI나 첫 취득 없이 시작·설정 변경에서 이미지 owner가 준비되는 시험을 실행했다. [시작 시험](../../backend/tests/test_csv_image_startup.py#L366) · [설정 전환](../../backend/tests/test_csv_image_startup.py#L940) · [이번 경계 시험][current] | 새 프로세스·빈 큐, 초기 I/O 실패 뒤 회복, off→on, 목적지 변경, off/no-pending에서 단일 owner·실제 probe와 수집·API 비차단을 대조한다. |
| FR-T02 | FR02, IC02, IC04 | 잠금 대기 중 BLOCKED 전환의 신규 미발송과 이미 발송된 요청의 정상 완료를 확인했다. 중도 진단 억제와 journal 종결 시험 코드가 있다. [중도 진단](../../backend/tests/test_spot_api.py#L5363) · [journal 복원](../../backend/tests/test_spot_api.py#L8175) · [이미지·API 상태][status] | 첫 진단 전·일부 응답 뒤 억제, waiter 동일 결과, journal 종결과 복원, 센서 실패 계수 유지, NORMAL 대기 분류를 동일 잠금/dispatch 경계로 묶는다. |
| FR-T03 | FR03 | 가상 같은 센서의 fresh/stale JPEG와 다른 센서의 503을 확인했다. 설정 변경 중 잠금 대기 시 캐시 재확인 시험 코드가 있다. [잠금·센서 변경](../../backend/tests/test_spot_api.py#L6133) · [이미지·API 상태][status] | A→B 전환과 in-flight 완료, 신규 dispatch·저장 후보 0, 캐시 원래 시각·age·source, 모든 반환 경로의 억제 헤더를 함께 대조한다. |
| FR-T04 | IC01, IC03 | 지연 onLoad와 대체 URL, 실제 visibility effect 시험을 실행했다. RR-T04와 같은 화면 증거를 사용한다. [지연 onLoad](../../frontend/src/domains/FacilityData/hooks/useSpotViewModelEffects.test.ts#L112) · [공유 이미지·화면 증거][status] | 일반 재시도 2회 상태에서 억제 캐시 callback, 이전 callback·URL, 숨김·종료와 정상 복귀를 RR-T04와 같은 fixture에서 대조한다. 독립 성공을 두 건으로 집계하지 않는다. |

## 증거 재사용과 판정

- 이번 경계 실행은 기존 시험 12개·0 skip·exit 0이었다. CSV v2와 JPEG 실패를 의도적으로 주입한 로그도 보존했다. 실행 명령·소스 SHA256·로그·사본 검산은 [이번 경계 시험][current]을 따른다.
- RR-T04와 FR-T04의 화면 근거는 같은 `U06_STATUS_20261126_e185c054` 실행이다. 여러 명세에 같은 파일을 연결할 수 있으며 시험 실행 수는 한 번만 센다. [공유 이미지·화면 증거][status]
- U04의 독립 대조와 U06의 API·화면 계약을 실제 최종 소스에 연결한 뒤 각 행을 판정한다. 누락된 입력, 실패, 미실시 항목을 남긴다. [남은 단계](http-persistence-integrity-remaining-20261028.report.md)

[current]: Z:/SmartFactory_v2_next/verification/20261126/U08_MATRIX_20261126_1c65e9c7/verified-records.json
[status]: Z:/SmartFactory_v2_next/verification/20261126/U06_STATUS_20261126_e185c054/verified-records.json
[temperature]: Z:/SmartFactory_v2_next/verification/20261126/U04_TEMP_REUSE_20261126_bd20d3947953/verified-records.json
[image]: Z:/SmartFactory_v2_next/verification/20261126/U04_IMG_OUTPUT_20261126_affd35ad0a86/verified-records.json
[closeout]: Z:/SmartFactory_v2_next/verification/20261126/U04_CLOSEOUT_REUSE_20261126_0de2792e67ee/verified-records.json
[scope]: Z:/SmartFactory_v2_next/verification/20261126/U04_SCOPE_REUSE_20261126_7d78c5bbdd49/verified-records.json
[reference]: Z:/SmartFactory_v2_next/verification/20261126/U06_OBSERVATION_REF_20261126_4c12bb2c/verified-records.json
[timing]: C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-unicode-preflight-cost-r1/regression-wide-r2/verification.json

## 10.1 현재 증거 대응 (2026-11-27)

**전체 통과 0건, 보완 대상 17건.** 아래 표는 실행계획의 기대 결과를 실제 실행 증거와 대응한다. 앞의 표는 11월 26일 시점의 사전 대조로 보존한다. 11월 27일에 확인한 8.4–9.5의 해당 경계를 추가했다. 각 증거의 실행 명령, 개별 결과, 종료 코드와 시험 소스는 연결된 보관 목록에 있다.

| 명세 | 보완 계약 | 기대 결과 | 확인된 증거와 범위 | 10.2 보완 조건 |
|---|---|---|---|---|
| RV01 | R01, R02 | 계속되는 CSV flush 실패에도 전체 대기 예약 상한, 명시적 거절, 최신 온도 표시 유지 | 부분 확인. CSV 처리 중과 두 출력의 대기 예산 회귀, 온도 쓰기 증거 대기 중에도 최신 표시, 실제 접수 거절의 실패 전달을 각각 확인했다. [예산 회귀][current] · [저장 상태 API][status27] · [거절 판정][budget27] | 같은 실패 구간에서 큐·지연·버퍼·처리 중·추적 대기 건수와 바이트를 확인하고, 저장 거절과 새 온도 관측을 동시에 기록한다. |
| RV02 | R02 | 주 파일이 실패하는 동안 스풀과 복구 읽기 상한을 지키고 미복구 원본 유지 | 부분 확인. 실제 스풀에서 복구 읽기 예약과 원본 보존을 검증했고, 같은 온도 관측의 출력 대기와 완료의 바이트를 대조했다. [스풀 회귀][current] · [온도·이미지·CSV 대조][outputs27] | 주 파일 장애가 지속돼 스풀 한도에 닿을 때 신규 거절과 예약 합계, 장애 중 복구 단위 및 원본 보존을 같은 실행에서 확인한다. |
| RV03 | R03 | v1만 성공한 항목은 출력별 미완료이며 v1 중복 쓰기 0 | 부분 확인. v2 쓰기만 실패시키고 v1 성공과 분리하는 회귀를 실행했다. 통합 판독기는 실제 v1/v2와 파일 bytes 불일치를 확인했다. [v2 실패 회귀][current] · [세 출력 대조][outputs27] · [실패 판정][budget27] | 같은 부분 성공의 v1/v2 파일과 대기·실패 기록을 종료 판정까지 연결해 v1 재쓰기 0과 미완료 종료를 확인한다. |
| RV04 | R03 | 접수 후 AUTO_SAVE·경로·CSV 계약을 바꿔도 이전 작업의 계약과 저장 위치 유지 | 부분 확인. 접수 후 두 로그 위치에서 온도·이미지·CSV 실제 바이트와 마감 자료를 대조했다. 이전·새 CSV 설정을 공개 API와 행 metadata에서 확인했다. [실제 종료와 위치 전환][close27] · [저장 설정 계약][settings27] | 접수 직후 AUTO_SAVE 비활성 및 CSV 출력 계약 전환을 각각 재현해 소급 제외 0과 신규 작업에만 설정이 적용되는지 확인한다. |
| RV05 | R04 | 데이터가 한 번 저장되고 증거 게시 실패는 대기 또는 불확정으로 남으며 성공 종료되지 않음 | 부분 확인. 실제 CSV 게시 재시도에서 원래 행을 유지했고, API·화면이 증거 대기를 표시했다. 종료 결과와 미처리 자료의 독립 대조도 확인했다. [CSV 재시도][current] · [대기 상태 API][status27] · [종료 판독][close27] | v1/v2·추적 조각의 게시 실패 상태, 데이터 한 번 저장, 미확정 상태의 종료 실패를 한 실행의 원본과 종료 기록으로 대조한다. |
| RV06 | R04 | 재시도가 freshness 경계를 지나도 원래 행·시각·sample_seq·공정 판정 유지 | 부분 확인. 접수 시 payload와 ID를 고정하는 시험과 원본 관측 하나를 참조한 실제 CSV 10행·API 조회 10회의 시각 유지가 확인됐다. [접수 고정][current] · [관측과 참조][observation27] | 실패 뒤 시간 경계를 넘겨 재시도하고, 최초 행과 저장 행 바이트 및 공정 판정이 같은지 확인한다. |
| RV07 | R05 | 저장 장애의 upstream 억제 뒤 UI 없이 실제 목적지 회복, 이전 실패와 영구 손상 보존 | 부분 확인. UI 요청 없는 이미지 목적지 대조, API의 현재 가용성과 과거 오류 분리, 장애 시 종료 실패를 확인했다. [독립 회복 회귀][current] · [API 상태][status27] · [실제 종료][close27] | 실제 목적지 장애에서 억제·회복까지 한 실행을 추적하며 원래 파일의 영구 손상에서 수동 복구 유지도 연결한다. |
| RV08 | R06, IC04 | BLOCKED 중 신규 upstream 0과 올바른 200/503, NORMAL 간격·온도 양보는 별도 계측 | 부분 확인. 캐시 200·무캐시 503과 이미 발송된 완료의 구분 및 상태·헤더 전달을 확인했다. [압력 대조][status] · [발송 상태 API][status27] | 같은 흐름에서 NORMAL 간격·온도 양보와 BLOCKED를 대조해 잠금 밖 양수 대기, 나이·사유, 센서 오류 증가 0을 확인한다. |
| RV09 | R02 | 4,096개 범위 초과와 게시 실패에도 감시 유지, 총계 보존, 상세 자료 부족 명시 | 부분 확인. 실제 4,097 범위에서 제외·거절 총계와 세부 누락을 기록했다. 현재 판정 도구는 확인된 거절만 통합 `FAIL`로 올리고 상세 자료 부족을 별도로 유지한다. [범위·게시 실패 판독][scope27] · [확인된 거절 판정][budget27] | 현재 판정 코드와 실제 감시를 함께 실행해 계속된 온도 관측, 전체 집계, `INCOMPLETE`인 상세와 확인된 거절 `FAIL`을 대조한다. |
| RR-T01 | RR01 | 정상 예약은 유지하고 실제 지연만 압력에 반영하며, 장애 후 계속 유입돼도 NORMAL로 복귀 | 부분 확인. pending을 가진 3회 연속 복귀 회귀와 실제 0.5초·3초 수집, 1초 증거 flush 관찰을 확인했다. [제어기 회귀][current] · [수집 지연 관찰][timing] | 50–80% 점유와 처음 1–2초 지연, 여러 제어 위상에서 실제 쓰기 실패를 넣고 기한이 늦춰지지 않는지 및 신규 유입 중 복귀·과거 실패 보존을 확인한다. |
| RR-T02 | RR02 | 목적지별 실제 probe를 사용하고, 이전 세대 pending은 원래 위치에서 해결 | 부분 확인. 다른 목적지의 probe를 재사용하지 않는 회귀, 이전 목적지의 blocked 및 공개 기한, 두 세대 실제 마감 자료를 대조했다. [probe 회귀][current] · [API 상태][status27] · [두 세대 마감][close27] | 로그만·이미지만·추적만 실패하는 조건과 날짜 전환을 각각 실제 폴더에서 확인하고 UI 없이 회복하되 본 파일 미해결 오류를 보존하는지 확인한다. |
| RR-T03 | RR03 | JPEG 크기·동시 활성 한도 내 같은 capture ID를 보존하고 복구 진전 때 backoff 재설정 | 부분 확인. 짧은 JPEG 쓰기 뒤 같은 취득으로 재시도한 회귀와 실제 JPEG·fact 각각 한 파일의 대조가 있다. [짧은 쓰기 회귀][current] · [JPEG와 fact 대조][outputs27] | 유효 JPEG 1MiB 직하·직상 및 1,500,000바이트에서 활성 한 건, 추가 사본 예약과 두 실패 유형, backoff 초기화까지 확인한다. |
| RR-T04 | RR04, IC03 | 무캐시 억제가 반복돼도 자동 재개, upstream 0과 실제 503, 일반 3회와 독립 재확인 | 부분 확인. CORS·압력 헤더와 실제 재시도·visibility·설정 효과를 확인했다. 화면 로그는 FR-T04와 공유한다. [응답과 발송][status27] · [공유 화면 로그][screen27] | 무캐시 억제 4회 이상, 헤더 누락·오류, 기존 3회 제한보다 늦은 회복과 UI 결과를 같은 API·화면 실행에서 연결한다. |
| FR-T01 | FR01 | 빈 큐와 UI 요청 없이 단일 owner가 실제 목적지를 준비하며 수집·API를 막지 않음 | 부분 확인. 실제 시작·설정 변경에서 이미지 취득 없이 초기 probe가 시작되는 시험이 있다. 공개 상태의 비활성 운용 경계를 확인했다. [이미지 초기화 회귀][current] · [압력 상태 API][status27] | 새 프로세스에서 초기 I/O 오류→회복, off→on, 목적지 변경, off/no-pending을 순서대로 확인하고 단일 owner 및 비차단을 계측한다. |
| FR-T02 | FR02, IC02, IC04 | 잠금 이후 미발송과 이미 발송한 요청 구분, 진단의 부분 응답·종결·복원, NORMAL 대기 분리 | 부분 확인. 잠금 대기 중 억제 뒤 발송 횟수와 이미 전송된 정상 완료를 확인했다. 부분 진단 후 journal 종결·복원과 실패 분류를 확인했다. [원본 압력 시험][status] · [진단 복원][status27] | waiter 일치, 첫 진단 전·일부 응답 후 억제, NORMAL 간격·양보의 별도 계수와 잠금 밖 대기를 같은 서비스 관찰에서 검증한다. |
| FR-T03 | FR03 | A→B 전환에서는 A의 캐시 금지, 같은 센서면 원래 시각·나이 보존 및 신규 저장 없음 | 부분 확인. 가상 같은 센서의 fresh·stale 캐시 200과 다른 센서 503 및 억제 헤더를 비교했다. [캐시 복원 대조][status] · [헤더·발송 검증][status27] | A에서 B로 설정을 바꾸는 동안 in-flight 자료를 마치고, 경로별 시각·나이·원래 출처, 신규 dispatch·저장 후보 0을 함께 확인한다. |
| FR-T04 | IC01, IC03 | 늦은 이전 callback은 예산·화면을 바꾸지 않고 압력 timer만 한 개, 정상 복귀와 URL 정리 | 부분 확인. 실제 hook/effect의 지연 onLoad, 이전 onError, 숨김·종료·설정 변경, object URL 회귀를 실행했다. RR-T04와 공유한 증거다. [공유 화면 로그][screen27] · [공유 사전 검증][status] | 일반 재시도 2회 상태부터 서버 억제 캐시의 실제 callback과 정상 복귀를 RR-T04의 같은 fixture에 결합한다. |

**재사용 범위.** 각 행의 저장 출력, API, 화면 또는 지연 로그는 확인한 경계에 한해 사용한다. 10.1 검산 목록에 최종 작업 트리와 SHA256이 다른 과거 소스가 나오면, 그 실행은 당시 근거로 유지하고 바뀐 경계는 현재 소스로 확인한다. RR-T04와 FR-T04는 동일한 화면 시험과 다음 통합 fixture를 공유하며 실행 수를 한 번만 센다. 11.2 전체 모델과 출시 승격은 별도의 필수 조건이다.

[outputs27]: Z:/SmartFactory_v2_next/verification/20261127/U04_8_4_COMBINED_20261127_R3/verified-records.json
[close27]: Z:/SmartFactory_v2_next/verification/20261127/U04_8_5_FINAL_IMAGE_CLOSEOUT_20261127_R1/verified-records.json
[scope27]: Z:/SmartFactory_v2_next/verification/20261127/U04_8_6_EVIDENCE_VERDICTS_20261127_R1/verified-records.json
[settings27]: Z:/SmartFactory_v2_next/verification/20261127/U06_9_1_SETTINGS_CLOSEOUT_20261127_R1/verified-records.json
[status27]: Z:/SmartFactory_v2_next/verification/20261127/U06_9_2_STORAGE_STATUS_20261127_R1/verified-records.json
[screen27]: Z:/SmartFactory_v2_next/verification/20261127/U06_9_3_SCREEN_20261127_R1/verified-records.json
[observation27]: Z:/SmartFactory_v2_next/verification/20261127/U06_9_4_OBSERVATION_20261127_R1/verified-records.json
[budget27]: Z:/SmartFactory_v2_next/verification/20261127/U06_9_5_OPERATING_CONTRACT_20261127_R2/verified-records.json

## 10.2 통합 시나리오 판정 (2026-11-27)

**검증 17개, 보완 0개.** RR-T04와 FR-T04의 통합 성공 실행 수는 한 건이다. 10.1의 표는 대응표를 완성했을 때의 상태를 보존한다. 후속 계약 검토와 11.2 전체 검사에 남은 조건은 [미완료 목록](http-persistence-integrity-remaining-20261028.report.md)에 있다.

| 명세 | 격리 판정 | 확인한 결과 |
|---|---|---|
| RV01 | 검증 | 실제 CSV 배치 쓰기 실패 세 번과 추적 게시 실패 한 번 동안 queue·deferred·buffer·inflight·trace의 대기와 예약을 대조했다. 시험용 6건 상한과 기존 CSV 64 MiB·추적 2 MiB 상한에서 건수·바이트 거절 각 한 건을 기록했다. HTTP 온도는 계속 갱신됐다. 복구 뒤 접수 7건을 두 세대의 원래 파일에 각각 한 번 저장했다. 미저장 잔량은 0이고 기존 오류에 대한 종료·CSV 판정은 `INCOMPLETE`다. |
| RV02 | 검증 | 주 파일에 접근할 수 없는 동안 현행 64 MiB 한도 바로 아래까지 95건을 대체 저장했다. 추가 2건은 접수 후 `spool_byte_limit` 저장 실패였다. 두 복구 회차는 각각 20건·49,013바이트와 2건·1,048,576바이트를 읽었다. 저장 22행과 남은 73건을 ID·내용·파일 해시로 확인했고, 다시 차단된 상태로 종료해도 기존 대체 저장 파일 19개가 보존됐다. |
| RV03 | 검증 | v2 전용 실패 중 v1 확정 1·v2 복구 대기 1·전체 확정 0. 재시도 후 각 1행이며 v1 SHA256 일치. 두 행을 원래 접수 ID에 연결했고, 통합 판정과 종료에 최초 실패가 유지됨. |
| RV04 | 검증 | v1 작업 두 건이 대기 중일 때 자동 저장을 껐다가 새 경로와 v2 계약으로 켰다. 두 건은 기존 위치에 저장됐고 꺼진 동안 들어온 한 건만 제외됐다. 마지막 한 건은 새 위치의 v2에 저장됐다. 행 3개의 접수 ID·설정 세대·파일·바이트를 대조했고 종료 시 미저장 0건을 확인했다. |
| RV05 | 검증 | v1 복구, v1·v2 복구, v1·v2 미복구에서 데이터 중복 0. 게시된 행 증거는 각각 2·4·0개, 종료 시 증거 대기는 각각 0·0·2건. 세 실행의 정상 종료 판정이 모두 실패했고 독립 검증기의 CSV 판정은 각각 `INCOMPLETE`. |
| RV06 | 검증 | 설정된 3초 경계의 앞뒤에서 직렬화 바이트·시각·순번·공정 판정이 일치했다. 행이 없으면 재개한 파일 범위로 연결하고 이미 있으면 기존 범위를 유지한다. 두 조건에서 행 중복 0, 파일 범위 `VERIFIED`, 주입한 오류 때문에 통합 CSV와 정상 종료는 실패 판정을 유지했다. |
| RV07 | 검증 | 격리 시험에서 JPEG 목적지에만 오류를 넣었을 때 이전 이미지로 HTTP 200을 응답하고 신규 장비 요청은 0건이었다. UI 요청 없이 저장기가 원래 취득 1건을 복구하고 가용성이 정상으로 돌아왔다. 최초 오류 기록은 유지됐다. 기록 파일 변경 뒤에는 폴더 점검에 성공해도 수동 복구·저장 차단을 유지했고 파일 바이트가 보존됐다. |
| RV08 | 검증 | 정상 이미지 간격 250ms에서 남은 대기 187.5ms, 온도 요청 양보 10ms를 제어한 시계로 대조했다. 두 대기에서 장치 잠금을 해제했고 온도 요청이 먼저 처리됐다. 차단 후 원래 시각과 나이를 가진 캐시 200·무캐시 503 및 억제 사유를 확인했다. 신규 이미지 요청 0건과 센서 오류 0건이었다. |
| RV09 | 검증 | CSV 파일 게시 실패 및 상세 범위 4,096개 초과 중 새 온도가 계속 보고됨. 생산 4,097건과 미분류 0건, 상세 1건 누락, 확인된 거절과 미완료 상세에 대한 별도 판정 확인. |
| RR-T01 | 검증 | 0.5초·3초 수집과 두 시작 위상을 제어한 시계로 재현했다. 실제 루프백 온도 요청 51건을 저장 추적에서 대조했다. 네 조건에서 게시 실패 두 번과 새 유입에도 최초 기한과 파일 바이트를 보존했다. 점유 60%와 기한을 1.5초 지난 지연에서 기존 상태를 유지했고, 정상 확인이 끊긴 뒤 보통 대기가 있는 상태에서 다시 3회 확인 후 복귀했다. |
| RR-T02 | 검증 | 로그·JPEG·추적 디렉터리를 각각 차단해 다른 위치는 가용, 전체는 차단임을 확인했다. UI 요청 없이 같은 위치가 복구됐다. 이전 세대 CSV가 대기 중일 때 새 목적지만 가용이었고, 이전 행은 원래 파일에 복구됐다. UTC 날짜별 JPEG와 CSV의 실제 위치를 확인했고, 마지막 CSV의 본 파일 접근 오류는 디렉터리 점검을 통과해도 차단을 유지했다. |
| RR-T03 | 검증 | 유효 JPEG 1,048,575·1,048,577·1,500,000바이트에서 JPEG 저장 전 실패와 JPEG 저장 후 fact 실패를 각각 적용했다. 활성 한 건과 대기 한 건의 예약을 대조했다. 같은 ID로 복구하고 이미 저장된 JPEG를 4KiB 읽기 버퍼로 검산했다. 다음 취득의 재시도 간격이 1초로 초기화됐으며 6개 실행에서 JPEG 12개와 fact 12행을 대조했다. |
| RR-T04 | 검증 | 설치된 Chrome과 루프백 API에서 캐시가 없는 503 응답 5건과 저장 차단 중 센서 호출 0건을 대조했다. 헤더 누락·오류는 1초, 유효한 2초 헤더는 2초로 처리했다. 압력 해제 뒤 자동 복귀했고 일반 오류의 자동 재시도는 500·1,000·2,000ms 총 세 번이었다. FR-T04와 같은 실행이다. |
| FR-T01 | 검증 | 이미지 요청·저장 접수 0건에서 단일 저장 담당이 JPEG 초기 오류를 감지하고 자동 복구했다. 첫 검사가 대기하는 동안 온도 두 건을 수신하고 상태 API가 HTTP 200을 반환했다. 다시 켤 때와 경로 변경 때 새 설정 세대로 점검했고, 꺼진 두 구간에서는 실제 이미지 저장 목적지 점검 0건이었다. |
| FR-T02 | 검증 | 잠금 대기 중 차단된 공유 이미지와 첫 진단의 신규 센서 호출은 0건이었다. 두 화면은 동일한 저장 차단 응답을 받았다. 먼저 발송한 JPEG는 HTTP 200으로 완료됐고, 일부 진단 응답과 주입한 응답 시간 초과는 각각 보존됐다. 진단 요청 13건과 기록 36건을 대조했다. 기록을 다시 열어 차단 3건, 시간 초과 1건, 미종결 0건을 확인했다. |
| FR-T03 | 검증 | 같은 센서 A의 캐시는 새 상태와 30초 경과 상태에서 원래 시각·나이·출처·바이트를 유지했다. B 전환 후 HTTP 503 응답 5건, B 요청과 저장 후보 0건이었다. 전환 전에 발송해 늦게 완료된 A 요청은 A 출처에만 저장됐다. 실제 JPEG 2장과 기록 2행의 SHA256을 대조했다. |
| FR-T04 | 검증 | 일반 재시도 2회에서 캐시 이미지의 실제 표시 완료를 두 재확인 간격 뒤 전달해도 재시도 횟수와 압력 재확인 타이머가 유지됐다. 현재 표시 오류, 이전 콜백, 숨김·복귀와 종료를 대조했다. 동시에 활성인 이미지 타이머는 최대 한 개였고 이미지 주소 7개가 모두 해제됐다. RR-T04와 같은 실행이다. |

명령·소스 SHA256·원시 출력은 보관 목록에 있다. [RV09·RV03 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV09_RV03_20261127_R1/verified-records.json) · [RV04 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV04_20261127_R1/verified-records.json) · [RV05 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV05_20261127_R1/verified-records.json) · [RV06 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV06_20261127_R1/verified-records.json) · [RV07 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV07_AND_REGRESSION_REPAIR_20261127_R1/verified-records.json) · [RV08 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV08_20261127_R1/verified-records.json) · [FR-T03 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_FR_T03_20261127_R1/verified-records.json)

FR-T01의 최초 계측 실패, 센서·공개 응답 원시 기록과 독립 대조도 보관했다. [FR-T01 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_FR_T01_20261127_R2/verified-records.json)

FR-T02는 센서 요청·HTTP 응답·진단 기록을 한 실행에서 대조했다. 기존 RV08 판정에 이번 정상 간격 대기를 별도 성공으로 추가하지 않았다. [FR-T02 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_FR_T02_20261127_R3/verified-records.json)

RR-T04와 FR-T04는 실제 Chrome의 카메라 컴포넌트와 격리 API를 연결해 함께 검증했다. 브라우저 시각과 화면 숨김·종료 신호는 시험에서 제어했다. [두 명세의 공통 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_SCREEN_T04_20261127_R2/verified-records.json)

RR-T01의 제어 시각, 파일 SHA256, 복귀 판정과 생산 시퀀스를 보관했다. 회복 시의 추가 정기 증거는 시험 데이터로 넣었다. [RR-T01 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RR_T01_20261127_R1/verified-records.json)

RV01은 수정 전의 파일명 변경 오류, 실제 온도 응답과 CSV·추적 원문, 재시도 회귀 및 한정 모델을 보관했다. [RV01 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV01_20261127_R3/verified-records.json)

RV02는 원래 설정의 디스크·회차·메모리 한도를 적용하고 주 파일의 접근 오류와 경과 시각을 제어했다. 실제 대체 저장 파일과 CSV를 독립적으로 대조했다. [RV02 검증 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV02_20261127_R1/verified-records.json)

RR-T02는 수정 전 점검 지연·상태 불일치와 수정 뒤 17개 상태를 대조했다. RR-T03은 제어 시계와 실제 JPEG·fact 파일로 여섯 조건을 확인했다. [두 명세의 공동 검산 목록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RR_T02_T03_20261127_R1/verified-records.json)
