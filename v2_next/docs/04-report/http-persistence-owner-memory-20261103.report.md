# U05 / 7.3 — spool·CSV 등록부·이전 세대·게시 보호 비용

- 기준 소스: `d5de61dab794cf2eea15e23bf932520b1e62da72`.
- 상태: **7.3 완료(MCP 확인) / 7.4 진행 중**.
- 이번 최종 관찰: **26조건·추적ON/OFF52회**, 모두 child exit0·예약 반환0·해당 파일 SHA256 대조 완료.
- 초기 이력11조건·22회는 [이전 실측](http-persistence-index-memory-20261103.report.md)의 source 일치를 확인해 재사용했다.
  합계37조건·74회 관찰은 unittest 수나 제품 전체 QA 점수가 아니다.

## 판정과 핵심 결과

7.3의 완료 조건인 **입력 규모·측정 방법·peak·제한 기록, payload와 객체/native 메모리 구분**을 충족했다.
제품 저장 코드·이력 상한·장비/서버 설정은 변경하지 않았다. 새 고정 key 제한·자동 삭제도 추가하지 않았다.
이 완료는7.4의 실제 수집 지연, U04 독립 대조, U06 계약/화면, U08 최종 QA/설치본, U09 통합을 대신하지 않는다.

- spool은 기본4MiB segment **1/4/16개**, 900,000자 ASCII field를 가진 관측4/16/64개를 실제 writer API로 생성했다.
  채움·1batch 복구·전량 복구를 구분했고, 프로파일 뒤 CSV의 순서/ID/본문을 읽어 전체 관측과 spool 잔량0을 확인했다.
- CSV 실패는 **1/100/1000목적지와 동일 목적지10000회 반복**, 실제 metadata receipt는 **1/20/200개**를 생성했다.
  상태 snapshot의 hash/clock 문자열은 원래 등록부와 같은 참조임을 확인했다.
- 실제 metadata 생성 실패의 복구 객체는 **1/20개 기본값과50개 큰 모델 문자열**로 측정했다.
  관찰 후 원래 worker가 재시도해 metadata SHA256이 일치했고 잔량은0이 됐다.
  **과거 실패 횟수와 정상 종료 실패(`stop=false`)는 유지했다.** 하네스 종료를 제품 정상 종료 PASS로 표시하지 않았다.
- 이전 세대 **1/10/100개(각1000행)**는 실제 큐를 순차 종료·retire했다. 이전 owner/writer weakref가 모두 해제되고 증거만 남는 것을 확인했다.
- 이전 파일 **1000/100000행, 10000서비스**의 실제 전체 대조와, driver의 **1/10/100세대 전체 파일 대조 + 게시 보호 guard**를 측정했다.

## 수치 구분표

KiB=1024B, MiB=1,048,576B. graph는 선택한 root의 고유 도달 객체 추정치다.
ON/OFF에서 실제 inode·시각 scalar의 공유가 달라 수~수십 byte 차이가 날 수 있어 원시값을 모두 둔다.
traced Python은 ON 실행, native private/working set은 **동일 의미 입력의 별도 OFF 실행**이다.
`private bytes`, working set, Python 할당량을 같은 지표로 합치지 않는다.

### 실제 spool 파일과 복구

| 조건 | 논리 예약 최대MiB | 선택 graph KiB ON / OFF | traced Python current / peak MiB | OFF private기준→관찰 최대MiB | OFF working set관찰 최대MiB |
|---|---|---|---|---|---|
| `spool-fill-1` | 12.332 | 16.080 / 16.080 | 0.061 / 2.647 | 30.383 → 30.582 | 41.258 |
| `spool-partial-1` | 13.027 | 20.051 / 20.051 | 0.068 / 6.151 | 30.867 → 36.957 | 46.395 |
| `spool-full-1` | 13.027 | 17.059 / 17.059 | 0.072 / 6.158 | 30.453 → 37.340 | 47.258 |
| `spool-fill-4` | 12.332 | 20.662 / 20.658 | 0.075 / 2.666 | 30.742 → 32.320 | 42.941 |
| `spool-fill-16` | 12.332 | 39.925 / 39.933 | 0.126 / 2.738 | 30.398 → 32.875 | 43.379 |
| `spool-partial-16` | 13.027 | 44.783 / 44.795 | 0.134 / 6.218 | 30.984 → 36.988 | 45.160 |
| `spool-full-4` | 13.027 | 20.085 / 20.085 | 0.103 / 6.189 | 30.734 → 37.125 | 47.664 |

`fill`은 전체 관측이 spool에 남은 상태, `partial`은1행 복구·offset 경로1개,
`full`은 전량 복구·stamp/offset/timed 경로0개다. 예를 들어16segment 부분 복구에서는
저장1행·대기63행·timed Path16개·offset Path1개였다. 기본64MiB pending/1MiB 행 제한은 바꾸지 않았다.
행 본문의900,000자 입력은 phase 전 준비한 단일 fixture 문자열이며 복구 뒤 모든 행의 본문과 대조했다.
정상 poll/admission 부하를 재현한 시험은 아니며, 실제 worker 안에서 writer API와 실제 예약을 사용했다.

### CSV 실패·확인 receipt·복구 intent

| 조건 | 논리 예약 최대MiB | 선택 graph KiB ON / OFF | traced Python current / peak MiB | OFF private기준→관찰 최대MiB | OFF working set관찰 최대MiB |
|---|---|---|---|---|---|
| `csv-fail-1` | 64.000 | 18.627 / 18.623 | 0.023 / 0.025 | 30.176 → 30.176 | 40.625 |
| `csv-fail-100` | 64.000 | 192.903 / 192.950 | 0.237 / 0.239 | 29.758 → 30.762 | 40.562 |
| `csv-fail-1000` | 64.000 | 1774.507 / 1774.452 | 2.179 / 2.181 | 30.051 → 33.188 | 42.809 |
| `csv-repeat-10000` | 64.000 | 18.705 / 18.705 | 0.023 / 0.025 | 30.133 → 30.133 | 40.547 |
| `csv-receipt-1` | 0.269 | 19.824 / 19.822 | 6.733 / 6.895 | 29.285 → 37.648 | 49.215 |
| `csv-receipt-20` | 0.269 | 63.360 / 63.372 | 6.809 / 6.971 | 29.496 → 37.949 | 49.551 |
| `csv-receipt-200` | 0.269 | 475.527 / 475.535 | 7.249 / 7.412 | 29.562 → 37.855 | 50.059 |
| `csv-recovery-1` | 0.269 | 73.544 / 73.544 | 6.786 / 6.894 | 30.145 → 37.453 | 49.324 |
| `csv-recovery-20` | 5.315 | 1121.720 / 1121.708 | 7.837 / 8.804 | 30.074 → 39.078 | 50.742 |
| `csv-recovery-50-large` | 29.854 | 10144.356 / 10144.372 | 16.698 / 17.485 | 29.855 → 48.430 | 60.340 |

- `csv-fail-*`의64MiB는 **의도적으로 보유한 논리 예약**이다.64MiB 내용을 새로 할당했다는 뜻이 아니다.
  이 상태에서도 목적지별 상태 객체가 별도로 증가하는 것을 관찰했다.
- `csv-repeat-10000`은 등록부1개·실패10001회다. 반복 횟수와 등록부 항목 수를 구분한다.
- `csv-receipt-*`는 실제 `_write_v2_sidecar(csv_handle=...)`가 만든 `_CSVSidecarReceipt`·Path·세대 map·written-path set을 포함한다.
- `csv-recovery-50-large`는24,576자 모델 문자열을 사용했다.50개 원래 content와 예약 intent를 보유한 상태를 측정한 뒤,
  원래 재시도 경로로 파일을 완성했다. 예약 해제 뒤에도 과거 실패50회와 `stop=false`가 남았다.
- 이 fixture의 CSV 본체는 `Time,Temperature` 최소 header다. operational CSV schema나 독립 저장 완전성의 통과 근거는 아니다.
  commit resolver는 알려진 fixture commit으로 고정했다. provenance 전체 경로의 품질 검사를 이 계측으로 대신하지 않는다.
- 복구 경로는 실제 CSV worker를 먼저 시작한 뒤 잠시 대기시켰다. 측정 후 기존 retry를 진행하고 종료했다.
  실패/receipt 전용 경로의 service는 시작하지 않았으므로 그 종료 상태도 제품 정상 운전 판정이 아니다.

### retired 증거와 이전 파일의 전체 대조

| 조건 | 논리 예약 최대MiB | 선택 graph KiB ON / OFF | traced Python current / peak MiB | OFF private기준→관찰 최대MiB | OFF working set관찰 최대MiB |
|---|---|---|---|---|---|
| `retired-1` | 0.004 | 19.987 / 19.987 | 0.024 / 0.426 | 29.582 → 30.043 | 40.605 |
| `retired-10` | 0.004 | 92.426 / 92.406 | 0.095 / 1.938 | 29.988 → 32.711 | 42.242 |
| `retired-100` | 0.004 | 806.965 / 806.965 | 0.776 / 6.626 | 29.906 → 37.184 | 47.570 |
| `verify-1000` | 0.274 | 22.548 / 22.548 | 0.213 / 0.389 | 29.973 → 30.977 | 41.652 |
| `verify-100000` | 0.274 | 22.554 / 22.554 | 0.410 / 1.257 | 31.617 → 34.648 | 46.043 |
| `verify-10000-services` | 0.274 | 4537.499 / 4537.499 | 2.372 / 5.484 | 40.195 → 40.844 | 52.258 |

`retired-*`는 실제 queue 생성/초기화/정상 종료/retire를 phase 안에서 수행했다.
최종 graph에는 원래 key 인덱스 대신 `_RetiredFactGeneration`의 state/manifest/Path를 보존했다.
`verify-*`는 실제 초기화·retire를 phase **전에** 완료했다. 따라서 native 기준값에는 그 준비의 allocator 잔존이 포함될 수 있다.
phase는 실제 `manifest_summary`의 SQLite 기반 전체 파일 대조와 반환된 summary를 포함한다.
tracemalloc은 SQLite의 C 할당 전체를 추적하지 않으며, native 관찰값도 전체 앱의 일반 상한은 아니다.

### U02 driver의 전체 파일 대조와 게시 보호 구간

| 조건 | 논리 예약 최대MiB | 선택 graph KiB ON / OFF | traced Python current / peak MiB | OFF private기준→관찰 최대MiB | OFF working set관찰 최대MiB |
|---|---|---|---|---|---|
| `driver-closeout-1` | 0.274 | 55.833 / 55.833 | 0.041 / 0.094 | 37.863 → 37.863 | 50.141 |
| `driver-closeout-10` | 0.274 | 149.260 / 149.260 | 0.152 / 0.186 | 38.312 → 38.312 | 50.883 |
| `driver-closeout-100` | 0.274 | 1063.080 / 1063.080 | 0.482 / 0.484 | 39.855 → 39.855 | 52.609 |

각 파일100행의1/10/100세대를 준비·종료한 뒤 실제 driver의
`get_spot_observation_fact_manifest_summary(allow_offline_rebuild=False)`를 호출했다.
이전 모든 파일의 대조가 끝난 summary로 실제 `spot_observation_fact_closeout_guard`를 열고,
true token과1/10/100개 닫힌 세대 snapshot이 유지되는 동안 프로파일했다.
현재 root writer1개만 의도적으로 유지했고 이전 writer들은 weakref 해제를 확인했다.

guard의 정확한 `states`/`state` root를 선택하기 위해 해당 suspended generator의 locals를 명시적으로 읽었다.
임의 frame 전체를 graph로 순회하지 않았다. frame materialization 등 관찰 비용은 traced/native 값에 섞일 수 있다.
이 계측에서는 metadata rename을 수행하지 않았고, 잠금 경합·poll 일정 영향의 합격은7.4에 남긴다.

## 측정 방법·가정·제한

1. 실제 작업PID를 child가 보고하고 외부 부모가 `GetProcessMemoryInfo`를 약5ms 간격으로 읽었다.
   샘플 사이의 짧은 peak를 놓칠 수 있어 **관찰 최대**라고 부른다. raw의 `after_initialization`은 재사용 수집기의 필드명이며
   이번 여러 mode에서는 각 측정 phase 종료 값이다. OS lifetime peak도 별도로 보존했다.
2. 선택 graph는 dict/list/tuple/set/Counter·이미 채워진 Path slot과 dataclass의 실제 dictionary/slot을
   identity로 중복 제거한다. 개별 component 합은 겹칠 수 있고 최종 union과 구분한다.
   공유 scalar/sentinel도 도달 객체에 포함하므로 전부 독점 소유 bytes는 아니다.
3. 모듈·임의 객체/함수/frame·lock/thread·generator context 전체·allocator·SQLite native·OS cache는 graph에 전부 포함되지 않는다.
   예약된 content 범위, Python 객체와 실제 프로세스 메모리의 구분이 목적이다. 전체 RSS 상한 증명은 아니다.
4. 각 ON/OFF 쌍의 workload spec hash와 의미상 상태 개수는 일치했다. UUID·시각·inode 값의 실제 차이와 graph 차이는 보존했다.
   입력 fixture 생성/모듈 import/일부 준비 phase는 측정 시작 전에 끝냈으며 이 기준값을 포함한 native 전후를 기록했다.
5. 실제 부모·child 명령·script/제품 source SHA256·배치 JSON·파일 SHA256·예약 반환·worker 종료가 최종 검산에 연결된다.
   원래 새 기본 child 예산은60초이고, 큰 파일 추적 대조만 사전 보완한180초를 사용했다. batch 예산은10분이다.
6. 새 행/서비스/파일/세대가 늘면 이력과 증거 객체 비용도 증가한다. active owner 제한과 별개로 retired 기록 및
   파일별 등록부의 전체 비용이16/64MiB payload 한도에 의해 제한되는 것은 아니다.
   이번 입력 규모 밖의 장기 운전 메모리는 추가 관찰이 필요하다. 근거 없는 history cap/자동 삭제는 추가하지 않는다.

## 실패·계측 오류 보존

- 최초10만 행 trace ON 파일 대조는60초에서 중단됐다. 그 실행은 **NOT VERIFIED**로 보존한다.
  새180초 실행은 같은 CSV SHA256·같은 비교 조건으로 완료됐다. 예산 변경은 제품 성능 합격 기준 변경이 아니다.
- 원래52회 이전의 owner46회는 union/native 값은 남았지만 하네스의 `dict.clear()` 때문에 component 상세 map이 비워졌다.
  이 자료를 최종 component 근거로 쓰지 않고 그대로 보존했다. map을 복사하도록 고친 하네스로46회를 전부 재실행했다.
  추가 driver6회와 함께 최종52회 모든 component 기록을 다시 검산했다.
- publication 하네스 초안은 source 치환 개수 점검에서 중단됐고 실행 파일이 없어 시작되지 않았다.
  원래 tool 오류를 보존했으며 실제 데이터 실행6회는 수정된 준비 파일로 완료했다.
- 초기 이력의 잘못된 중계PID 수치는 이전 보고서의 무효 기록을 유지한다.

## 완료 조건 대응과 실제 실행

| 7.3 조건 | 근거 |
|---|---|
| 초기 이력/index·행 fingerprint 비용 | 이전11조건/22회 source 일치 및 이번 retired/대조 실측 |
| spool Path/stamp/offset/timing·복구 | 실제1/4/16segment·부분/전체 drain·본문/ID 대조 |
| 미해결 metadata/receipt·이전 세대 | 실제CSV API·recoveries/receipts dataclass·weakref 해제·파일hash |
| 경로 캐시·중복 참조·객체 비용 | Path slot/dataclass/container union 및 component 표·공유 문자열 대조 |
| U02 전체 파일 대조·게시 보호 | 실제 driver1/10/100세대 전체 대조·held guard snapshot |
| payload/RSS 구분·방법/규모/peak/제한 | 위 구분표·raw baseline/sample·ON/OFF 비교·제외 범위 |
| 임의의 이력 제한 금지 | 제품 source hash 불변·새 cap/삭제 없음 |

실제 실행 명령(저장소 루트, 모두 최종 exit0):

```powershell
.\backend\.venv\Scripts\python.exe -X utf8 -B C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\measure-owner-final-r1.py
.\backend\.venv\Scripts\python.exe -X utf8 -B C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\measure-publication-memory-r1.py
.\backend\.venv\Scripts\python.exe -X utf8 -B C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\verify-owner-memory-r3.py
```

결과가 있는 폴더는 덮어쓰지 않는다. 재현할 때는 source/도구 식별을 확인한 새 실행 폴더를 사용한다.

- [최종52회·source/script/입력 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-owner-memory-verification-r3.json)
- [owner 최종46회](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-owner-memory-final-r1/batch.json)
- [실제 driver와 게시 보호6회](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-owner-memory-publication-r1/batch.json)
- [예산 보완과 원래 실패 보존](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-owner-memory-plan-r2-amendment.md)

## 위험 평가와 남은 범위

계측과 문서·개발용 읽기 전용 대시보드 연결만 변경했다. 큐 수락/자원 소유권/drain·CSV 전환·Count/sentinel/TTL·
이력/커서의 제품 상태 전이는 그대로이므로 새 형식 모델은 추가하지 않았다. 기존 형식 검증의 가정은 유지한다.
이 결과는 제한된 실측이며 형식 증명·제품 전체 정확성·전체 health·새 설치본 검증으로 확대하지 않는다.
다음은 **7.4 — 접수 전 직렬화·설정 잠금·게시 보호 지연과 실제0.5초/기본3초 poll·1초 증거 flush 연속성**이다.
U04/U06/U08/U09와 별도A01, 기존 startup/control/lifespan 원인 미확정도 남는다.
