# 데이터 수집 설계 6개 기준 광역 점검

점검일: 2026-10-28. 대상: 현재 `v2_next` 작업 트리의 구현, 테스트, 설계·운영 문서.

## 판정 기준과 범위

사용자가 요청한 것은 설계 반영 여부 조사다. 제품 코드는 수정하지 않았다. 아래의 **반영(부분)**은 관련 실행 로직이 있다는 뜻이며, 요구사항 전체 충족이나 운영 데이터의 분석 적합성 인증을 뜻하지 않는다. **미반영**은 저장·통계 등의 주변 기능은 있어도 해당 기준을 판정하는 핵심 로직을 확인하지 못했다는 뜻이다.

| 번호 | 요청 기준 | 분류 | 핵심 판단 |
|---|---|---|---|
| 1 | 시간 간격·주기 및 시간 표준화 | 반영(부분) | 주기 제어와 UTC 기록은 있음. 원천별 주기가 다르고, 수집 주기 변경의 실행 중 적용 결함을 재현함. |
| 2 | 충분한 기간과 표본 수 | 미반영 | 장기 CSV 누적은 가능하지만 분석 목적별 최소 기간·독립 유효 관측 수·충분성 판정이 없음. |
| 3 | 결측·이상값 관리 | 반영(부분) | 특히 SPOT의 오류·범위·캐시·신선도 처리가 상세함. 모든 채널과 CSV/replay/화면의 의미가 일관되지는 않음. |
| 4 | 측정 기준의 일관성 및 변경 이력 | 반영(부분) | 단위·주소·스키마·규칙 버전과 SPOT 설정 출처는 있음. 전 장비의 변경 이력과 행별 적용 경계는 불완전함. |
| 5 | 대표성·편향 점검 | 미반영 | 공정 분류·상태별 건수는 있지만 시간대·교대·제품 등의 분포를 기대 모집단과 비교하는 판정이 없음. |
| 6 | 실제 관측·저장·전달 시각 구분 | 반영(부분) | 여러 단계의 시각을 구분함. 장비 자체의 물리 측정 시각과 행별 저장 완료·전달 완료 시각까지 보장하지는 않음. |

조사 범위는 `backend/FacilityData`, `backend/Configuration`, `backend/Observability`, API, `frontend/src`의 시계열·조회·설정 화면, Electron 진입부, `scripts`의 CSV/현장 검증·공정 추론 도구, 관련 테스트와 문서다. 전체 범위의 파일·기호·키워드를 검색한 뒤 각 기준과 연결되는 실행 경로를 직접 읽고 대조했다. 외부 라이브러리, 빌드 산출물, 과거 임시 실행 디렉터리를 제품 소스로 취급하지 않았다. 초기 무제한 파일 탐색 중 접근 거부된 기존 임시 폴더는 범위에서 제외하고 Git 추적 파일 및 명시적인 소스 디렉터리로 재탐색했다.

서버 접속, 운영 설정 변경, 실장비 측정 및 운영 데이터 전량의 통계 검사는 수행하지 않았다. 현재 작업 트리와 설치 운영본이 같다는 주장도 하지 않는다. 운영 기준 문서에는 별도 `cd46692a…` 빌드가 등록되어 있다. [운영 기준](../V2/05_운영_배포/operating_rollback_baseline.md)

## 1. 시간 간격·주기 — 반영(부분)

### 반영된 로직

- 통합 수집 주기는 기본 **0.2초**, 허용 범위 **0.1~2.0초**다. 드라이버 반복은 `time.monotonic()`으로 실행 시간을 빼고 다음 주기까지 기다린다. 벽시계 변경과 반복 간격 계산을 분리했다.
- 실제 Extruder/LS 조회는 `max(0.25, INTERVAL_SEC)`이므로 최소 **0.25초**다. SPOT은 `max(0.5, SPOT_REFRESH_INTERVAL)`이고 설정 기본값은 **3초**다. 통합 행 생성, 장비 조회, 화면 조회는 서로 다른 주기다.
- V2 CSV는 `timestamp_local`, UTC의 `timestamp_utc`, `ingest_timestamp`를 기록한다. V1은 `YYYY-MM-DD`, `HH:MM:SS.mmm` 형식이다. 조회 이력에는 epoch 밀리초와 실행 ID·순번이 있다.
- 시계가 뒤로 이동하거나 동일한 시각이 반복되어도 이력 순번으로 구분하며, 백엔드 이력 만료는 monotonic 경과시간으로 계산한다.

근거: [수집 설정](../../backend/config.py), [PLCService](../../backend/FacilityData/service.py)의 `_driver_loop`, `_record_history_sample`, `_select_history_page`, [실장비 드라이버](../../backend/FacilityData/drivers/real_plc.py)의 주기 함수, [CSV writer](../../backend/FacilityData/repository.py)의 `_build_v2_row`, `_to_local_timestamp`, [이력 테스트](../../backend/tests/test_history_cursor.py), [시계 테스트](../../backend/tests/test_temperature_clock_service.py).

### 빠진 부분과 확인한 결함

1. 분석 목표에 맞춰 주기가 충분한지 평가하는 규칙은 없다. 예를 들어 통합 행이 이상적으로 0.2초마다 생성되어도 3초마다 갱신되는 SPOT 값은 여러 행에 재사용될 수 있다. **3 / 0.2 = 15는 설정상의 비율**이지 새 온도 관측 15회를 뜻하지 않는다. 실제 행 간격과 관측 수는 실행 결과로 확인해야 한다.
2. `_driver_loop`는 최신 값 하나를 갱신하고 `_loop`는 그 스냅샷을 소비한다. 소비 지연 중 중간 드라이버 결과가 덮어써질 수 있으며, `_loop`는 처리 후 설정 간격을 추가로 기다린다. 설정값이 정확한 저장 주기나 모든 원천 결과의 저장을 보장하지 않는다.
3. **주기 변경의 실행 중 적용 결함을 재현했다.** `update_config()`에 `system.interval_sec=1.0`을 전달하면 파일은 변경되지만 실행값과 내부 스냅샷은 0.2에 남았다. 원인은 `ConfigManager._build_values()`가 새 INI 값 대신 기존 `config.INTERVAL_SEC`을 사용하고, 생성 키 `system.interval_sec`과 적용 분기 키 `system.intervalsec`도 다르기 때문이다.
4. `FactoryData.Time`은 실장비 경로에서 시간대 없는 로컬 ISO 문자열이다. V2 저장 시 OS의 로컬 시간대를 붙인다. V1과 일부 표시 경로까지 포함한 전체 시스템의 엄격한 UTC/시간대 계약은 아니다. 시간 문자열 파싱 실패 시 현재 시각을 대입하며 별도 행 단위 시간 품질 플래그는 없다.
5. SPOT의 `_spot_poll_loop()`도 시작 전에 `interval`을 한 번 계산한다. 설정 변경 경로는 `SPOT_REFRESH_INTERVAL`을 갱신하지만 해당 poll task를 다시 시작하는 호출이 없다. 따라서 실행 중 새 SPOT 주기가 실제 HTTP poll 간격에 즉시 반영되는 구조도 아니다. 이 항목은 호출 경로의 정적 확인이며 위 통합 주기 재현과는 별도 근거다.

재현 결과(격리된 설정 파일, 권한 검사만 mock, 실제 reload/apply_changes 경로 사용):

```json
{
  "requested_interval_sec": 1.0,
  "persisted_interval_sec": 1.0,
  "runtime_interval_sec": 0.2,
  "snapshot_interval_sec": 0.2,
  "apply_interval_call_count": 0,
  "restart_required": false,
  "reported_changes": {},
  "reported_apply": {"applied": [], "pending": []}
}
```

이 재현의 종료 코드 0은 **결함이 재현됐다는 assertion 통과**이며 기능 정상 판정이 아니다. 근거: [설정 저장](../../backend/Configuration/service.py)의 `update_config`, [설정 반영](../../backend/Configuration/Configuration_DB_Manager.py)의 `_build_values`, `_flatten`, `apply_changes`.

## 2. 충분한 기간과 표본 수 — 미반영

### 존재하는 주변 기능

- CSV는 자동 저장, 일자별 파일 전환, 큐와 flush, 저장 실패·거부 기록이 있어 데이터를 계속 누적할 수 있다. CSV를 1시간 후 삭제하는 정책은 아니다.
- **백엔드 조회 이력과 프런트엔드 차트 버퍼**는 최대 1시간/36,000개다. 이것은 실시간 조회 메모리 한도이며 장기 CSV 보관 한도와 구분해야 한다.
- SPOT 원천 fact는 관측 키·고유 poll 수·서비스별 순번 누락·중복을 집계한다. 반복 통합 행과 원천 poll을 구별할 근거가 있다.
- 이미지 저장은 선택 기능이고 기본 보관 일수는 7일이다. 관리 대상 이미지의 실제 정리 코드가 있으므로 이미지 기반 장기 분석은 별도의 보관 요구 검토가 필요하다.

근거: [CSV writer](../../backend/FacilityData/repository.py)의 `_loop`, [백엔드 이력 한도](../../backend/FacilityData/service.py)의 `HISTORY_MAX_AGE_MS/HISTORY_MAX_SAMPLES`, [화면 이력 한도](../../frontend/src/domains/FacilityData/hooks/useMetricsViewModel.ts), [원천 관측 집계](../../backend/FacilityData/spot_observation_fact.py)의 `summarize_spot_observation_fact`, [이미지 보관 처리](../../backend/FacilityData/spot_image_fact.py)의 `_cleanup_retention`.

### 미반영으로 판단한 이유

계절성/장기 추세별 필요 관측 기간, 최소 유효 관측 수, 최대 허용 중단 구간, 반복 캐시를 제외한 표본 수, 기간·공정별 자료 충족 여부를 계산하고 부족 시 알리는 실행 경로를 확인하지 못했다. **오래 저장할 수 있음과 충분한 데이터를 확보했음은 다르다.**

전역 검색에서 발견된 `minimum_sample_count=48`, `minimum_window_sec=240`은 [프로세스 자원 증가 측정](../../backend/Observability/service.py)의 성능 계약이다. 제조 데이터의 계절성·표본 적정성 기준이 아니다. [기준 CSV 비교](../../backend/Observability/Observability_Logic_Verification.py)의 `INSUFFICIENT`도 값이 존재하지 않을 때의 판정이며 분석 목적별 충분한 N을 요구하지 않는다.

SPOT 순번 gap 집계는 **관측된 서비스별 첫~마지막 순번 사이**를 검사한다. 수집기가 실행되지 않은 기간 전체나 관측 범위 밖의 앞·뒤 누락까지 증명하지 않는다. 보관 중인 파일만으로 필요한 분석 기간이 충족됐다고 판단하면 안 된다.

## 3. 결측·이상값 관리 — 반영(부분)

### 반영된 로직

- `FactoryData`가 비수치·NaN·무한대·음수와 일부 물리 범위를 검사하고 `None` 처리한다. 환경 온도 -40~100, 습도 필드 0~100, SPOT 0~2000, 여러 온도 채널 0~1000 등의 규칙이 있다.
- SPOT은 timeout, 연결 실패, HTTP 오류, 빈 응답, 파싱 오류, 범위 이탈과 sentinel `6553.4/6553.5`를 구별한다. raw 값·해시·HTTP 상태·원인 코드를 보존한다.
- 신선도와 캐시 출처를 구별한다. 허용된 통신 오류에서만 TTL 유효 캐시를 재사용하며, 캐시 사용 여부·원래 유효값 시각·값의 나이를 기록한다. 센서의 명시적 이상 응답을 정상값으로 바꾸지 않는다.
- V2는 주요 필드의 `*_quality`, `*_missing_reason`, 온도 출력 상태와 원인 후보를 기록한다. 운영 필드가 켜진 경우 유효하지 않은 온도 출력은 비운다. 저장 큐 거부와 처리 실패도 별도 증거·카운터로 남긴다.

근거: [모델 검증](../../backend/FacilityData/schemas.py)의 `coerce_float`, [SPOT 응답 분류](../../backend/FacilityData/spot_observation.py), [캐시 정책](../../backend/FacilityData/temperature_state.py), [온도 운영 판단](../../backend/FacilityData/temperature_operational.py), [저장 품질·거부 처리](../../backend/FacilityData/repository.py), [수집 서비스의 거부 기록](../../backend/FacilityData/service.py).

### 한계와 분석 시 주의점

- 모든 센서에 동일 수준의 raw 값·기각 사유가 남지는 않는다. 일반 모델의 범위 초과 값은 `None`으로 정규화되며, SPOT만큼 상세한 이상값 원인 기록이 없는 채널이 있다. 급변·고착·통계적 이상 탐지는 공통 로직으로 확인되지 않았다.
- **압력 결측은 `_build_row()` → `_to_float(None)`에서 `MainPress=0.0`으로 기록된다.** V2에도 호환 숫자값이 포함되지만 `MainPress_quality=missing`으로 구별한다. V1만 읽거나 V2의 숫자 열만 읽으면 결측을 실제 0 압력으로 잘못 해석할 수 있다. 이 동작은 기존 `test_v2_row_marks_mainpress_missing_without_changing_v1_zero`에도 명시되어 있다.
- CSV 재생 모드는 온도를 제외한 여러 결측 필드를 `_safe_float()`로 0 처리한다. 따라서 실수집 경로의 결측 의미가 재생 경로에 완전히 보존되지 않는다.
- 화면 데이터는 null을 보존하지만 차트 설정은 `spanGaps: true`다. 결측 앞뒤를 선으로 이어 보여줄 수 있다. 이는 원본 데이터 보간 저장과는 별개의 **표시상 한계**다.
- 일반 압력·속도의 품질 함수는 값과 source timestamp 유무 등을 확인하며, SPOT과 같은 행 시점의 상세 age/오류 판정을 모든 열에 적용하지 않는다. 공정 판정의 PLC 신선도 보호와 일반 숫자 열의 품질 표시를 같은 것으로 보지 않아야 한다.

근거: [CSV 품질 함수](../../backend/FacilityData/repository.py)의 `_quality_for_mainpress`, `_quality_for_speed`, `_build_row`, `_to_float`, [재생 드라이버](../../backend/FacilityData/drivers/csv_replay.py), [차트 설정](../../frontend/src/domains/FacilityData/components/widgets/TimeSeriesWidget.parts.tsx), [기존 압력 결측 테스트](../../backend/tests/test_real_plc.py).

## 4. 측정 기준의 일관성 — 반영(부분)

### 반영된 로직

- V2 메타데이터에 필드 의미, 원천 장비, PLC 주소, 단위, 매핑 상태가 있다. 압력 `bar`, 온도 `degC`, 속도 `mm/s`, 길이 `mm`를 명시하며 드라이버에서 `/10`, `/100` 등 스케일 변환을 수행한다.
- CSV 스키마 버전·열 해시·빌드 commit·규칙 버전이 있고, 알려진 스키마 변경 시 기존 파일을 그대로 이어 쓰지 않도록 계약과 파일 전환을 관리한다.
- SPOT은 모델, 앱 모드, 온도 범위, 아날로그 환산 범위, 저신호 임계값, 필터 설정, 설정 파일 해시 등을 fingerprint로 묶는다. 설정 기록 시각·검증자·검증 시각·drift 상태가 있다. 설정이나 빌드가 달라지면 기존 확인을 그대로 인정하지 않는 테스트도 있다.
- 작업자 입력 제품·금형 번호와 `operator_metadata_updated_at`를 행에 기록한다. 저장 설정은 `config_generation`과 적용 시작 `producer_seq`를 trace에 남긴다.

근거: [V2 메타데이터](../../backend/FacilityData/repository.py)의 `_write_v2_sidecar`, `_record_trace_config`, [SPOT 설정 출처](../../backend/FacilityData/spot_config_provenance.py), [출처 테스트](../../backend/tests/test_spot_config_provenance.py), [필드 의미 문서](../V2/02_상세_설계/01_UI/csv_v2_ui_field_semantics.md).

### 미완성인 부분

- 단위·주소 설명과 파일 시작 시점 설정 스냅샷이 있다고 해서 **전 장비의 교체·교정·펌웨어·단위·주소·주기 변경 이력**을 모두 가진 것은 아니다. 적용 시작/종료 시각 및 해당 측정 행과 연결되는 공통 측정 설정 revision은 확인하지 못했다.
- 일반 `config_meta.json`은 최신 version/source/time을 갱신하며 이전 상태 전부를 누적하지 않는다. 저장 경로의 `.bak`은 직전 사본이며 영구 감사 이력이 아니다. reload diff 출력과 API 응답 역시 행 단위 측정 기준 이력을 대신하지 않는다.
- SPOT runtime은 `device_readback_status="not_supported"`로 스냅샷을 만든다. 로컬 설정 확인과 실제 장비의 모든 설정을 읽어 대조하는 것은 구분해야 한다.
- SPOT fact에는 일부 설정값이 행에 들어가지만 전 PLC/LS 채널의 장비 serial·교정 revision·변경 전후 값과 적용 경계를 일괄 기록하는 체계는 아니다. 저장 `config_generation`도 모든 측정 설정을 나타내는 번호가 아니다.

근거: [일반 설정 메타](../../backend/Configuration/Configuration_Logic_Meta.py), [일반 설정 저장](../../backend/Configuration/service.py), [설정 변경 감지](../../backend/Configuration/Configuration_DB_Manager.py), [장비 readback 사용처](../../backend/FacilityData/drivers/spot_api.py)의 `_spot_configuration_snapshot`, [관측 fact 열](../../backend/FacilityData/spot_observation_fact.py).

## 5. 대표성·편향 점검 — 미반영

### 존재하는 기반

공정 상태 후보, 생산/정지/교체 구간, 제품·금형 정보, 상태별 행 건수, 진단 필드 누락 수, 관측 연결률을 기록한다. 이 값들은 나중에 자료를 나누어 분석하는 데 사용할 수 있다.

근거: [공정 구간](../../backend/FacilityData/process_state.py), [공정 상태 판단](../../backend/FacilityData/process_phase.py), [운영 카운터](../../backend/FacilityData/repository.py)의 `get_v2_4_operational_summary`, [관측 fact 집계](../../backend/FacilityData/spot_observation_fact.py).

### 없는 핵심 판단

시간대·요일·교대조·제품·금형·공정 상태별 **예상 관측량 대비 실제 유효 관측량**, 특정 조건에 집중된 결측/수집 중단, 특정 상태의 과대·과소 대표, 분포 변화에 대한 기준과 알림을 확인하지 못했다. 관측 연결률 100%나 공정별 건수 집계는 이런 대표성 판정이 아니다.

예를 들어 생산 상태 행이 95%여도 실제 생산 시간이 전체의 95%인지, 정지 중 수집 실패 때문에 그렇게 됐는지 현재 집계만으로는 판단하지 않는다. 필요한 모집단·운영 일정 기준이 없다.

또한 CSV 재생은 최초 `Speed > 0.5`인 행까지 앞부분을 건너뛰고 마지막에는 처음으로 순환한다. 이는 **재생 경로**의 동작이며 실장비 수집이 정지 자료를 버린다는 뜻은 아니다. 다만 화면 재생 장면을 원본 전체의 대표 표본으로 사용하는 것은 부적절하다. [재생 로직](../../backend/FacilityData/drivers/csv_replay.py)의 `_load_csv`, `read_data`.

## 6. 수집 시점의 기록 — 반영(부분)

| 시각 | 실제 구현 의미 | 구분 수준 |
|---|---|---|
| `captured_at_extruder`, `captured_at_ls` | 수집 PC가 PLC 읽기를 완료해 스냅샷을 갱신한 시각 | 원천별 수신/갱신 시각을 구분함 |
| `captured_at_spot` | 드라이버가 SPOT 캐시·진단 결과를 읽어 통합 스냅샷에 반영한 시각 | 새 HTTP 관측 시각과 같다고 볼 수 없음 |
| `spot_last_poll_started_at/completed_at` | 온도 HTTP poll의 시작/완료 시각 | 원천 요청 경계를 기록함 |
| `spot_last_response_at`, `spot_last_valid_value_at` | 마지막 응답과 마지막 유효 온도값의 시각 | 응답과 유효값을 구분함 |
| `Time`, `timestamp_local/utc` | 통합 샘플 구성 시각과 저장 시 형식 변환 | 장비 물리 측정 시각은 아님 |
| API `timestamp_ms` | 드라이버 `read_data()` 결과를 서비스가 받은 시각 | 이력 조회용 수집 시각 |
| `ingest_timestamp` | CSV writer가 큐를 처리해 행을 구성·판정하는 시각 | enqueue 시각이나 디스크 저장 완료 시각이 아님 |
| `csv_closeout.persisted_at` | 파일의 최종 저장된 순번과 함께 남기는 저장 완료 기준 시각 | 파일 마감 단위. 각 행의 저장 완료 열은 없음 |

근거: [실장비 드라이버](../../backend/FacilityData/drivers/real_plc.py)의 worker/read_data/_read_spot, [서비스](../../backend/FacilityData/service.py)의 `_driver_loop`, `_record_history_sample`, [SPOT API](../../backend/FacilityData/drivers/spot_api.py)의 poll 시작/완료 처리, [CSV writer](../../backend/FacilityData/repository.py)의 `_loop`, `_build_v2_row`, `_flush_v2_buffer`, `_prepare_v2_rows_persisted`, `refresh_spot_observation_fact_manifest_for_csv`.

**차이를 보존하는 설계 자체는 있다.** 다만 다음은 별도로 남아 있다.

- 센서·PLC 내부에서 물리량을 측정한 원래 시각과 장비 시계 오차/동기화 상태를 수신하는 공통 필드가 없다. PC 수신 완료 시각을 실제 물리 측정 시각이라고 단정할 수 없다.
- 버퍼가 20행 또는 시간 조건으로 flush되므로 `ingest_timestamp`를 디스크 기록 완료로 해석하면 안 된다. 마감 메타데이터의 `persisted_at`도 개별 행의 완료 시각이 아니다. 비런타임 보조 경로에는 파일 mtime을 사용하는 경우도 있다.
- API 응답/화면 수신/외부 전달 완료의 시각을 각 측정 행에 연결하는 종단 기록은 확인하지 못했다. 일반 요청 지연·통신 로그와 개별 데이터 행 전달 완료 증명은 다르다.
- CSV replay는 원본 `Date/Time` 대신 현재 시각을 넣는다. 재생 결과를 원본 관측 시간 분석에 그대로 사용할 수 없다.

## 기능 활성화 조건

위의 상세 품질·시각·출처 설명 중 많은 부분은 **V2 CSV, sidecar, operational/hardening, observation fact**가 활성화된 경로에 해당한다. 코드 기본값은 V1 켜짐, V2·operational·hardening·fact 꺼짐이다. V2.4 기능 묶음의 부분 활성화는 오류로 막고, hardening은 operational 활성화를 요구한다. [기본 설정과 플래그 검증](../../backend/config.py), [저장 모드 문서](../V2/02_상세_설계/03_통합_설계/csv_logging_modes.md)

따라서 구현이 존재한다는 판정만으로 현재 서버나 모든 과거 CSV에 해당 열과 메타데이터가 있다고 볼 수 없다. 기존 [과거 자료 사용 보류 정책](../V2/05_운영_배포/historical_data_use_policy.md)도 원본 보존·사용 제한 방침이지 학습 입력의 자동 차단 기능은 아니다.

## 검증과 증거

조사 시작 HEAD는 `7f00d2373db5e974f9b5e999389c4975ff5e259a`, 재검사 시 HEAD는 `1362e82c6c79fc67c9a9a5537eddfe2f3ba07031`, 최종 대조 시 HEAD는 `b344c44caa4408d8f3ed6d3ee5715a9c87fdd84e`였다. 다른 작업에서 commit 및 `repository.py`/`test_csv_logger_service.py` 변경이 진행 중이었다. 이 조사에서는 해당 변경을 수정·복구·commit하지 않았다. 전체 시험 도중의 파일 변경을 고려해 현재 소스로 실패 분리 재실행과 핵심 200개 검사를 추가했다. 마지막 commit 이후에도 아래 재검사 대상 5파일의 바이트가 동일한지 확인했다.

| 검증 | 실제 결과 | 종료 코드 | 해석 |
|---|---|---|---|
| 백엔드 전체 unittest discovery | 1,262개 실행, failures=2, errors=5, skipped=1 | 1 | 전체 통과 아님. 실행 도중 다른 작업의 코드 변경도 있었음. |
| 실패 경로 원본 분리 재실행 | 7개 실행, failures=3, errors=3 | 1 | subtest 포함 수치. poll 4개 메서드의 fact 확인 실패 지속. worker clock 2개와 sidecar 1개는 통과. |
| poll 테스트 파일명 진단 | 6개 통과 | 0 | 메모리에서 테스트의 파일명만 실제 계약과 일치시킨 진단. 원본 테스트 통과로 계산하지 않음. |
| 6개 기준 관련 백엔드 재검사 | 200개 통과 | 0 | 모델, 설정 출처, 이력, clock/source/duration, poll 완전성, 온도 판단, PLC/CSV 매핑 범위. |
| 프런트엔드 관련 검사 | 사전 Node 테스트 9개, Vitest 7파일/68개 통과 | 0 | 시계열 버퍼·순번·복구·렌더링·시간대 번들 범위. |
| 수집 주기 변경 재현 | 파일 1.0초, 실행값 0.2초, apply 호출 0, restart_required=false 확인 | 0 | 결함 재현 성공. 동작 정상 판정 아님. |

원본 poll 테스트는 `tmp/facts.csv`를 읽고 종료를 기다리지만 현재 runtime의 목적지는 `tmp/spot_observation_fact.csv`다. 목적지가 달라 queue가 교체되고, 원래 테스트가 읽는 파일이 비었으며 일부 cleanup에서 WinError 32/145도 발생했다. **메모리에서** `fact_path = Path(tmp) / "facts.csv"` 한 곳만 `spot_observation_fact.csv`로 바꿔 실행하면 6개가 통과했다. 디스크의 테스트와 제품 소스는 변경하지 않았다. 따라서 이 실패만으로 운영 센서 자료 유실을 확정하지 않으며, 원본 테스트 정합성 문제는 남아 있다.

전체 시험에서 실패한 `test_required_sidecar_refresh_failure_blocks_original_destination`은 현재 소스 분리 재실행에서 통과했다. 이 한 결과로 원래 전체 시험을 소급 PASS 처리하지 않았다.

실행 명령은 프로젝트의 `scripts/run_backend_unittest.cjs`와 `frontend/package.json`에서 확인했다. 백엔드는 공유 기본 시험 디렉터리와의 충돌을 줄이기 위해 실행별 `APPDATA`, `SFL_CONFIG_PATH`, `TEMP/TMP`와 `V2_MODE=MOCK`을 지정하고 동일 unittest discovery를 직접 실행했다. 일부 기존 테스트가 자체 임시 경로를 쓰는 점은 유지된다. 다음은 실제 실행한 테스트 선택이다.

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests

.\backend\.venv\Scripts\python.exe -m unittest -v `
  backend.tests.test_temperature_followup_polling `
  backend.tests.test_csv_logger_service.CSVLoggerServiceTests.test_required_sidecar_refresh_failure_blocks_original_destination

.\backend\.venv\Scripts\python.exe -m unittest `
  backend.tests.test_schemas backend.tests.test_spot_config_provenance `
  backend.tests.test_history_cursor backend.tests.test_data_history_api `
  backend.tests.test_temperature_clock_service backend.tests.test_temperature_clock_source `
  backend.tests.test_temperature_clock_duration backend.tests.test_temperature_poll_completeness `
  backend.tests.test_temperature_operational backend.tests.test_real_plc

npm --prefix frontend run test -- src/domains/FacilityData/timeseries `
  src/domains/FacilityData/hooks/useMetricsViewModelEffects.test.ts `
  src/domains/FacilityData/components/widgets/TimeSeriesWidget.render.test.tsx `
  src/shared/build/timezoneBundlePolicy.test.ts
```

로컬 원본 증거(ignored 실행 폴더): [전체 시험](../../.tmp_data_quality_audit_20261028/backend-tests.log), [실패 재검사](../../.tmp_data_quality_audit_20261028/failure-recheck.log), [파일명 진단](../../.tmp_data_quality_audit_20261028/fixture-path-diagnostic.log), [백엔드 200개](../../.tmp_data_quality_audit_20261028/criteria-tests.log), [프런트엔드](../../.tmp_data_quality_audit_20261028/frontend-tests.log), [주기 재현 JSON](../../.tmp_data_quality_audit_20261028/interval-probe.json), [재검사 소스 해시](../../.tmp_data_quality_audit_20261028/recheck-source-hashes.json).

실패 재검사 이후 최종 대조에서 다음 소스의 SHA256이 동일함을 확인했다: `repository.py`, `test_csv_logger_service.py`, `test_temperature_followup_polling.py`, `spot_api.py`, `Configuration_DB_Manager.py`. 주요 구현 식별값은 아래와 같다.

| 파일 | SHA256 |
|---|---|
| `backend/FacilityData/repository.py` | `B86A307104787EE7D828863E9FC8ADA8565F9E464000FC511DD14E4DBE22FD70` |
| `backend/FacilityData/drivers/spot_api.py` | `8EA6A04A8DA0447A34FD79D45B775D3B96CE3E2225FF0953A07D45FF6DA4FF49` |
| `backend/Configuration/Configuration_DB_Manager.py` | `6268CF4E44F7E62C0794A43DF2ABF0A4847B515E4DB72D84FE10CCBEAAAEAE58` |

빌드·lint·typecheck·실장비 검증·장기 운영 측정·운영 데이터의 실제 대표성 검사는 실행하지 않았다. 코드 변경 작업이 아닌 설계 조사이며, 위 테스트 결과를 이 범위까지 확대하지 않는다. 이번 조사로 새로 만든 저장소 산출물은 이 보고서다. 백업이 필요한 운영/제품 파일 변경은 수행하지 않았다.

## 후속 보완의 관찰 가능한 완료 기준

이번 요청은 조사이므로 아래 변경은 구현하지 않았다. 추후 보완 시 사용할 수 있는 점검표다.

| 항목 | 완료를 판단할 수 있는 예시 |
|---|---|
| 주기 | 0.2→1.0초 저장 후 실행값·다음 수집 간격·화면 응답이 일치하며 변경 시각/적용 순번이 남는다. 분석별 요구 빈도와 실제 원천 갱신 간격을 비교한다. |
| 기간·표본 | 분석 목적별 필요 기간·원천별 고유 유효 N·허용 gap을 선언하고, 자료가 부족하면 부족한 기간/조건을 표시한다. |
| 결측·이상 | 모든 채널에서 실제 0/결측/범위 오류/오래된 값/대체값을 분리하고 CSV·replay·차트에서 의미가 유지되는지 검증한다. |
| 측정 일관성 | 장비/주소/단위/교정/주기 변경 전후 값과 적용 시작 행을 영구 이력으로 연결한다. 실제 장비 확인 여부도 분리한다. |
| 대표성 | 시간대×교대×제품×공정별 예상/실제 고유 관측 수와 결측률을 비교하고 편중 기준 초과를 알린다. |
| 시각 | 장비 측정·PC 수신·enqueue·행 생성·저장 완료·전달 완료를 정의하고, 알 수 없는 시각은 추정값/미상으로 표시한다. |

분석 기간이나 최소 N의 구체적 숫자는 분석 목표·공정 변화 속도·사용 가능한 장비 정보를 바탕으로 정해야 한다. 이번 조사에서 근거 없이 임의의 기간이나 표본 수를 합격 기준으로 정하지 않았다.
