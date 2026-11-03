# U05 / 7.3 — 초기 이력 인덱스 메모리 실측

후속 상태: 추가52회·실제 게시 보호 대조를 마쳐7.3을 완료했다. [전체 완료 보고서](http-persistence-owner-memory-20261103.report.md)를 따른다. 아래 진행/미완료 표현은 초기 실측 작성 당시 기록이다.

기준 소스 commit: `a1abcc00f3bf83e0aa3f368d1405a0c3bf08e713`.
작성 당시 상태: **초기 이력11조건·추적ON/OFF22회 관찰 완료 / Task7.3 전체는 진행 중**.
제품 저장 로직·설정·이력 상한은 변경하지 않았다. 서버·VM·설치·배포·백업은 사용하지 않았다.

## 결과와 해석

실제 `SpotObservationQueue`가 `defer_initial_read=True`인 writer를 생성하고, 공유 예산을 연결한 뒤
정상 CSV를 초기화하도록 했다. `build_spot_observation_fact`와 실제 field 목록으로 만든 입력을 사용했다.
모든 관찰에서 행 수/고유 key/서비스별 poll 개수·공백0·무효/중복ID0·파일SHA256을 대조했고,
worker 정상 종료·논리 예약 반환0·원본 바이트 불변을 확인했다.

**16MiB payload 한도는 Python 객체나 프로세스 메모리 한도가 아니다.**
100,000행의 선택 root 고유 객체 graph는 **27,142,998B(25.886MiB)**였고, 해시 읽기의 논리 예약 최대는
4,096B였다. 추적기를 끈 별도 프로세스의 관찰 private 최대는 **52,785,152B(50.340MiB)**였다.
이는 입력과 실행 조건에 따른 관찰값이며 새 RSS 합격 기준이나 일반 상한이 아니다.

단위: 메모리 열은 MiB(1,048,576B), 논리 예약 열만 B다. `current / peak`는 tracemalloc을 켠 실행,
private/working set은 **tracemalloc을 끈 동일 입력의 별도 실행**이다.

| 입력 조건 | CSV MiB | 논리 예약 최대 | 선택 객체 graph | Python traced current / peak | 추적 OFF private 기준 → 관찰 최대 | 추적 OFF working set 관찰 최대 |
|---|---|---|---|---|---|---|
| 0행 기준 | 0.001 | 1,152B | 0.017 | 0.037 / 0.063 | 21.598 → 21.668 | 30.574 |
| 1행 | 0.002 | 1,692B | 0.020 | 0.043 / 0.186 | 21.867 → 21.938 | 30.711 |
| 1,000행 | 0.521 | 4,096B | 0.247 | 0.268 / 0.422 | 21.832 → 21.906 | 30.926 |
| 10,000행·단일 서비스 | 5.234 | 4,096B | 2.628 | 2.649 / 2.804 | 21.711 → 24.035 | 33.895 |
| 100,000행·단일 서비스 | 52.612 | 4,096B | 25.886 | 25.907 / 26.062 | 22.453 → 50.340 | 59.125 |
| 10,000행·서비스10개 | 5.205 | 4,096B | 1.906 | 1.926 / 2.080 | 22.203 → 23.277 | 33.074 |
| 10,000행·Unicode 서비스1개 | 5.348 | 4,096B | 3.092 | 3.113 / 3.293 | 21.449 → 24.812 | 34.082 |
| 10,000행·Unicode 서비스10개 | 5.320 | 4,096B | 2.342 | 2.362 / 2.539 | 23.348 → 25.426 | 33.445 |
| 10,000행·서비스10,000개 | 5.206 | 4,096B | 6.807 | 6.934 / 7.430 | 21.629 → 29.457 | 38.945 |
| 10행·행마다20,000개 emoji | 0.769 | 4,096B | 0.022 | 0.046 / 0.544 | 22.168 → 22.988 | 31.215 |
| 10,000행·서로 다른 상태 문자열10,000개 | 5.366 | 4,096B | 3.614 | 3.738 / 4.336 | 21.598 → 26.215 | 35.285 |

- 행/고유 key 증가에 따라 사전·set 비용이 증가한다. 현재 소스는 과거 key 개수 자체에 고정 상한을 두지 않는다.
- 서비스 수·poll 번호 중복·set 용량·Unicode key와 상태 Counter cardinality가 비용에 영향을 준다.
  Unicode 단독 비교는 같은10,000행·서비스1개 조건을 사용한다. 서비스10개/Unicode 동시 변경을 한 원인으로 해석하지 않는다.
- 서로 다른 상태 문자열10,000개는 입력 의존 Counter 비용을 드러내기 위한 합성 경계다.
  일반 운영에서 상태 문자열이 매 관측마다 바뀐다고 주장하지 않는다.
- 큰 instrument field는 이력 index에 본문을 계속 보관하지 않아도 파싱·fingerprint 중 임시 할당을 만든다.
  이 비용도4KiB hash scratch 예약으로 보장한 것으로 표현하지 않는다.
- 같은100,000행에서 추적 ON의 native private 관찰 최대는 **87,334,912B(83.289MiB)**,
  OFF는50.340MiB였다. 추적기의 자체 테이블·할당기·시점 효과가 있으므로 ON 값을 제품의 통상 RSS로 쓰지 않는다.
  각 조건1쌍의 관찰이며 반복 측정 분산이나 일반적인 오버헤드 배율을 확정하지 않는다.

## 측정 범위와 한계

1. `tracemalloc`은 import 뒤 시작해 실제 queue 초기화·기존 행 파싱·manifest 게시·첫 파일 probe까지 측정했다.
   초기화 뒤 첫 probe에서 worker를 잠시 멈추어 안정된 root를 대조하고, graph 탐색 전에 추적을 중지했다.
2. 외부 부모 프로세스가 실제 작업 PID의 `GetProcessMemoryInfo`를 약5ms 간격으로 읽었다.
   짧은 peak를 놓칠 수 있으므로 **관찰 최대**로 부른다. OS의 lifetime peak working set은 별도 raw 필드다.
   `private_bytes`와 working set은 다른 지표이며 이를 같은 RSS 값으로 합치지 않는다.
3. 선택 graph는 `_seen_keys`, `_seen_poll_sequences`, `_polls_by_service`, `_poll_bounds_by_service`,
   진단Counter·spool root와 owner summary/state/storage 경로를 `sys.getsizeof`로 탐색한다.
   같은 identity는 한 번만 세고 이미 생성된 Path slot도 포함한다. 개별 component 합은 중복될 수 있어
   union과 구분한다. 공유 sentinel·작은 정수 등 도달 가능한 참조를 포함하므로 전부 독점 소유 비용은 아니다.
4. 모듈·함수·프레임·thread/lock·전체 owner의 임의 객체·C allocator·SQLite native 메모리·OS 파일 cache를
   해당 graph나 traced Python에 모두 포함한 것은 아니다. 프로세스 지표에도 환경·import 기준값이 있다.
5. 추적 ON/OFF11쌍은 입력SHA256과 선택 graph의 전체 type별 byte/count가 일치했다.
   제품 source4파일은 모든 batch 전후 일치했다. fixture 생성은 자식 측정 전에 끝냈다.
6. 각 자식60초/첫 batch10분 제한을 적용했다. Windows 프로세스 계수는 별도 .NET `Get-Process`와
   동일한 제어 프로세스에서 일치했고, 의도적 종료 경로와 native handle 반환도 검사했다.

## 계측 오류 기록

첫 `smoke-r1`은 가상환경의 실행 중계 PID를 읽었다. 실제 Python의 `os.getpid()`와 달라
그 실행의 **Windows 메모리 수치는 무효**로 제외했다. 원래JSON은 보존하고 별도 오류 기록을 남겼다.
R2부터 자식이 보낸 실제PID와 결과PID를 대조했으며 R3는 동일 측정을 추적 OFF로 수행했다.
첫 결과를 제품 메모리 합격 근거로 사용하지 않는다.

## 실행·근거

아래는 실제 실행한 명령이며 모두 exit0이다. 결과 폴더가 존재하면 덮어쓰지 않고 중단한다.
재현은 소스/스크립트 식별을 확인한 **새 실행 폴더**에서 수행해야 한다.

```powershell
.\backend\.venv\Scripts\python.exe -X utf8 -B C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\measure-index-memory-r2.py --batch smoke-r2
.\backend\.venv\Scripts\python.exe -X utf8 -B C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\measure-index-memory-r2.py --batch matrix-r2
.\backend\.venv\Scripts\python.exe -X utf8 -B C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\measure-index-controls-r1.py
.\backend\.venv\Scripts\python.exe -X utf8 -B C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\measure-index-untraced-r1.py
.\backend\.venv\Scripts\python.exe -X utf8 -B C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\verify-index-memory-r1.py
```

- [검산·스크립트/소스/배치 hash](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-index-memory-verification-r2.json)
- [초기 조건3개](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-index-memory-smoke-r2/batch.json)
- [확대 조건6개](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-index-memory-matrix-r2/batch.json)
- [요인 분리2개](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-index-memory-controls-r1/batch.json)
- [추적 OFF11개](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-index-memory-untraced-r1/batch.json)
- [무효 PID 기록](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.3-index-memory-smoke-r1-native-target-review.json)

## 작성 당시 남은 검증과 위험 평가

Task7.3은 계속 in-progress다. 이번 입력에는 spool·이전 세대·CSV 실패 등록부의 증가가 없었다.
다음은 실제 spool 생성/복구의 Path·stamp·offset·timing 상태, 파일별 metadata 실패/receipt 등록부,
retired 세대 증거와 경로 캐시를 실제 API·독립 프로세스로 계측한다. 기존7.2 관찰의 source/범위도 연결한다.
SQLite를 사용하는 offline summary와 전체 앱의 native 비용 상한은 이번11조건만으로 확정하지 않는다.
접수 전 직렬화·설정 잠금·게시 보호 구간의 **실제 poll 지연 판정은7.4**에 남는다.

이번 변경은 계측·문서와 개발용 읽기 전용 대시보드 표시다. 큐 수락/소유권/drain·영속 쓰기·CSV 전환·
Count/sentinel/TTL·이력/커서의 제품 상태 전이는 변경하지 않아 새 형식 모델은 적용하지 않았다.
기존 형식 검증의 가정과 범위를 유지하며 이 실측을 형식 증명이나 전체 health/설치본 통과로 표현하지 않는다.
