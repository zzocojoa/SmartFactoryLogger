# RAM 개선 후보로 U04/8.3 재개 — 작은 기능 검증 결과

**현재(2026-11-21):** 고정 TLC의 checkpoint 순서 결함을 실제 메서드와 실제 엔진에서 재현했고, 별도21클래스 후보의 형식/바이트·새 실행기98회귀·수명/작은 native 자격을 독립 검산했다. 원래 shipped 전체 검사는03:11:50 KST에 시작해 같은 Java43848/생성 FILETIME134396719100967174를 관찰 중이다. 기존 R9의 동일 원인 확정·큰 조건 완료·최소 RAM·최종 기본값 채택은 미검증이다. 실제 계약/실행 신원/후속 미실행 범위는 마지막 절을 따른다.

2026-11-18 사용자가 목표를 active로 재개했다. 개선 검증기로 남은 작은 기능 조건 **56개를 실행하고 원시 기록을 독립 검산했다**. 실제 parent exit0·job잔류0이다. U04/8.3과 전체 목표는 계속 진행 중이며, 이 결과를 전체 검사 기본값 채택이나 출시 PASS로 처리하지 않는다.

| 이번 실행 | 결과 |
|---|---|
| 남은 작은 정상 조건9개 | 각 완전한 BFS·queue0·최종 temporal 완료, 원래 상태 수와 일치·exit0 |
| 도달 조건19개 | 각 지정한 negated witness의 실제 위반·exit12 |
| 남은 safety 변이26개 | 각 지정 invariant 위반·exit12 |
| 속성별 종료 오류2개 | DrainTerminates/CallerReturns를 각각 단독 검사, genuine final-LTL 위반·exit13 |
| 기존 완료분 재사용 | direct1/shared2 양성, 이름이 확인된 ACK 오류, 동일 바이트의 IO/OOM/metadata 시험 |
| 결합한 기능 범위 | 작은 양성11/전체matrix13, reach19/19, mutation29/29 |
| 준비 검사 | 도구27개·closure 경계5개, 실패/skip0·exit0; 명시 파일 Ruff F·PS5.1 parse exit0 |

변이24·25는 source가 같아도 target invariant가 달라 모두 실행했다. 앞선 두 LTL 음성은 두 속성을 함께 검사한 결과로 보존하고, 이번 단독 검사를 통해 속성별 탐지 근거를 명확히 했다. 원본 stock 검증기의 같은26개 조건을 자동 반복하지 않았다.

작은 정상 조건의 최종 distinct는 empty651, distinct3 63,924, recovery2 566,616, retry2 256,012, source-fail2 277,692, held1 1,332, terminal-retry1 7,996, frozen-two-source-distinct713,860, frozen-two-source-recovery792,992다. 양성은16불변식·두 속성을 유지한다. reach와 변이는 원래 절차대로 각각 단일 witness/target으로 검사한다. 현재 reach는 기본 deadlock 검사를 유지한 절차 차이가 있다. 실제 witness/exit12만 존재 근거로 사용하고 deadlock11·timeout·IO74·OOM3·metadata78은 탐지 성공으로 세지 않는다.

## 실행·메모리·독립 검산

- 실제 batch는 **1,393.363초(약23.22분)**였다. 각 child의 lifetime 최대 RSS 중 가장 큰 값은 **1,195,991,040B(약1.114GiB)**, private commit은 **1,202,290,688B(약1.120GiB)**다. 서로 다른 작은 조건·작은 JVM profile의 값이며 앞선13GiB prefix와 직접 성능 비교하거나 full 최소RAM으로 사용하지 않는다.
- profile은 Xmx1024m/Parallel/ExitOnOOM, RSS/private각2GiB, launch5.5GiB/runtime3GiB 보호였다. 총5400초·양성900초/나머지120초 안에서 원래 native finalization 예약을 적용했다. Codex와 업무 앱은 종료하지 않았다.
- 독립 reader는56개의 실제 argv·PID/생성시각·종료/held-HANDLE peak·모든 resource/paging/UTC/terminal 표본·로그 hash·필수 class origin과 순차 종료를 대조했다. 원래 full-r6·도구·모델·cfg와 재사용 근거도 다시 대조했다. 임의 retry·메모리 보정·미검증 PASS는 없었다.
- 실행기에는 미핀 추가 class/추가 TLA 파일을 매 단계마다 거부하는 guard가 없었다. 실제 **19class·131input**의 정확한 집합/해시는 실행 중 관찰과 최종 검산에서 일치했다. 이 한 시점의 관찰을 매 단계 guard로 표현하지 않는다. 이번 결과는 관찰된 고정 입력의 기능 검증이다. 다음 full 계약에 `closed_tree` 검사와 소스·시험·해시를 직전/직후 결합해야 하며 **full_adoption=false**를 유지한다.
- 최초 독립 reader는 재사용 파일 루프에서 계획 해시 변수를 덮어 잘못된 provenance 필드를 썼다. 해당 derived 결과와 오류 기록을 보존하고 R3에서 변수 분리·최종 계획 해시 재대조를 추가해 원문을 다시 검산했다. Java/TLC56개를 재실행하거나 결과를 수정하지 않았다. 아래의 **R3만 최종 기능 검산 근거**다.

## 정확한 근거

- 준비 폴더: `C:\Users\user\Desktop\SmartFactory\IDXGATE_20261118_3f7a80c2\r2`.
- 실제 실행 폴더: `C:\Users\user\Desktop\SmartFactory\IDXSG_93cb5cd992e2`.
- [고정 plan](C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/r2/plan-r1.json), SHA256 `1b951f5cdf277a918530d41e3f33c56dc5fadca5bff793426d878070506199cf`.
- [R3 최종 기능 검산](C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/functional-gate-readback-r3.json), SHA256 `bd55f5af5944890292c3398b21e59f2a68275249cbf191730752098ca77c8195`.
- [실제 종료·메모리·다음 단계 요약](C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/resume-status-r2.json), [추가 파일 거부 경계 함수](C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/closure_checks.py).

native 실행 명령은 `r2/invoke_gate.ps1 -Plan …/plan-r1.json -PlanSha256 1b951f…6199cf`, 실제 byte-preserving 결과 읽기는 `backend/.venv/Scripts/python.exe -X utf8 -B …/audit_gate_r3.py`였으며 각각 실제exit0이다. 완료 폴더를 다시 실행하지 않고 새 실행은 새 경로·계획으로 만든다.

제품/Java/TLA/Lean 논리는 이번 단계에서 변경하지 않았다. serial 도구와 판정·입력 경계를 보완했으며 원래 owned protocol을 재사용했다. 따라서 추가 형식 모델 대신 의미 있는 음성 단위 검사와 실제 native 결과 검산을 수행했다. 앞선 [RAM 개선·1,744개 Lean 선언·17개 의도 오류 탐지](verification-bounded-index-20261118.report.md)는 그대로 보존한다. 이번 통과는 기존 회귀·형식 검증을 대체하지 않는다.

## 작은 기능 검사 완료 시점의 다음 설계

새 full 계약의 정확한 class/input 집합 guard,13GiB/young512 profile의 실제 flags·FP aggregate33,554,432 sizing, 새 계약과 결합한 lifecycle/source 검증을 준비한다. 8GiB process cap 등은 보호 정책 후보이며 실측 최소나 다른 업무 무영향 보장이 아니다. [구체적인 다음 설계](C:/Users/user/Desktop/SmartFactory/IDXGATE_20261118_3f7a80c2/full-candidate-draft.md)는 아직 실행·채택하지 않았다.

그 뒤 큰 미완료 조건인 **shipped-small3**, 원래 full-direct5의 **DrainTerminates·CallerReturns 두 fresh singleton**을 이어간다. 두 full은 같은 최종 distinct·queue0·최종 temporal 완료와 독립 검산이 필요하다. 전체 최소RAM·8.3·U04/U06/U08/U09 완료·새 설치본·운영 승격은 여전히 미완료다.

## 후속 실제 profile 확인·목표 진행 (2026-11-18)

사용자가 목표 재진행을 확인해 active 상태를 읽고 다음 준비를 실제 수행했다. 위 설계 중 **configuration 확인만 완료**했으며 full 실행기 채택·큰 모델 완료는 아직 아니다. 원래 full-r6와17소스·563도구·32제품 소스는 변경하지 않았다.

| 실제 확인 | 최종 R2 결과 |
|---|---|
| 새 JVM | Xmx13312m/Parallel, young512MiB, free10·5, Shrinkfalse, GCTime19, ExitOnOOM; 실제10개 flags 일치 |
| FP sizing | Runtime.maxMemory **13,779,861,504B**, aggregate **33,554,432**. 구성 계산이며 FPSet 실제 할당 시험은 아님 |
| 보호 정책 | RSS/private 각각8GiB, prelaunch11.5/body12.5/stable12.5625GiB, runtime physical·system commit floor3GiB 유지 |
| 입력 검사 | 새 코드5파일·원래 모델/cfg3파일·overlay19class·sizing1class의 정확한 집합/해시를 두 phase 직전·직후와 최종 reader에서 대조 |
| 소유 실행 | 새 계약에 연결한 lifecycle5조건, flags/sizing 실제0·owner0·job잔류0·독립 reader0 |
| 도구 검사 | 단위17개·0skip·exit0, 실제 증거의14개 변조 사례를 원문 변경 없이 모두 거부(별도1 test method·exit0), 명시4파일 Ruff F·PS parse exit0 |

8GiB는 약0.5초 간격 collector의 중단 기준이며 OS 강제 한도나 전체 완주에 충분한 RAM의 실측값이 아니다. 이번 두 Java는 설정 확인이므로 그 작은 peak로 큰 모델의 RAM을 추정하지 않는다. 13GiB heap 상한도 프로세스가 실제13GiB를 사용했다는 뜻이 아니다.

첫 R1은 실제 설정을 확인했지만 음성 검사에서 controller의 self.pid를 자기 자신의 기대값으로 넘긴 누락1건이 드러났다. R1 계약·원시 실행·reader·실패 로그를 보존하고 새 R2에서 별도로 기록한 PID/고정 argv와 HANDLE 기반 원래 lineage를 대조했다. R2의 새 실제 실행·reader·14개 음성 사례까지 최종 바이트에서 확인했다. R1의 값을 삭제하거나 판정을 소급 변경하지 않았고, [R1 사용 범위 제한](C:/Users/user/Desktop/SmartFactory/IDXPROFILE_20261118_98e4b56c/readback-r1-limitation.json)을 남겼다.

- [최종 R2 계약](C:/Users/user/Desktop/SmartFactory/IDXPROFILE_20261118_98e4b56c_r2/contract.json), SHA256 `2acd5b8804d74daa500908b6b9519bcaa04c894313cb659bd8e2dc90bcc2e2b4`.
- [실제 원문 독립 검산](C:/Users/user/Desktop/SmartFactory/IDXPROFILE_20261118_98e4b56c_r2/profile-readback-r2.json), SHA256 `6a4dc93ff3a1c22e7bfa5c8ef2939be8c9c163ffd176c34d2bf93c1023fcac5a`.
- [검사·원문 해시·미완료 범위](C:/Users/user/Desktop/SmartFactory/IDXPROFILE_20261118_98e4b56c_r2/verification.json), SHA256 `2c47ef70b67280027acdcc76de0c5a4429db455225fe289ed4bf7d81d445a5a0`.

재현 명령은 새 빈 work에서 `code/invoke-profile.ps1 -Mode Lifecycle|Run -Contract …/contract.json -ContractSha256 2acd5b…e2b4`, 결과 읽기는 `backend/.venv/Scripts/python.exe -B …/code/readback.py --contract …/contract.json --contract-sha256 2acd5b…e2b4 --output <새 JSON>`이다. 이미 완료된 work에 다시 실행하지 않는다. 단위 검사는 `python -B -m unittest discover -s …/code -p test_profile.py -v`, 증거 변조 검사는 `python -B …/test_readback_negative.py -v`였다.

기존64MiB OOM3은128MiB byte 배열 할당에 대한 **JVM fail-fast** 근거이며 overlay 인덱스의 append/grow 도중 OOM 안전성을 검증한 것은 아니다. stock56MiB public-grow normal/OOM 근거도 해당 옛 profile의 범위로만 재사용한다. 기존 IO74·metadata78·parity 및 형식 검증의 범위를 확대하지 않는다.

위험 평가는 제품 큐·영속 저장·Count/TTL·커서·상태 전이를 변경하지 않는 검사 실행/증거 소비 변경이다. 원래 소유 protocol·JRE·TLA/Lean 바이트를 유지했으므로 추가 형식 모델 대신 새 증거 음성 검사와 실제 lifecycle/terminal 검산을 적용했다. 다음은 이 정확한 결과를 별도 full 계약과 완전한 실행기/reader에 연결하고, shipped-small3 및 두 fresh direct5를 수행하는 일이다. **full_adoption=false·minimum_ram=NOT_VERIFIED·8.3진행**을 유지하며, 이번 확인 때문에 기존56조건·전체health·서버·VM·설치·커밋을 반복하거나 변경하지 않았다.

## 별도 전체 실행기 자격 검사·큰 조건 실제 시작

같은 날 [후보 전용 도구](../../scripts/temperature-pair-verification/candidate/candidate_contract.py)를 추가했다. 원래17소스와 full-r6는 변경하지 않았다. 새7소스는 실행별 계약·원문 사본으로 보존하고, 기존 configuration R2와19class를 결합했다. 직전/직후 code/input/class/sizing/profile-code 집합·해시 검사와 파일 잠금을 유지한다.

| 고정 실행 | owner / stage | 입력과 완료 조건 |
|---|---|---|
| 실제 실행기 자격 |300초 / 각 flags·sizing30초/모델120초|원래direct1, BFS5,916·joint temporal11,832·queue0·최종LTL |
| shipped-small3 |22,800초 /21,600초|원래cfg4c269…0bb·worker8/fp17/seed-4685286266038446160, BFS36,202,260·joint temporal72,404,520 |
| direct5 pair |87,600초 /43,200초×2|원래full-r6의두singleton, worker8/fp116/seed-8572661684580612463, 각각BFS≥66,449,979·같은최종D·각complete temporal graph=D |

shipped를 pair의87,600초에 끼워 넣지 않는다. 각 stage 시작 전 원래 고정 시간과20초 finalization 여유가 남는지 확인한다. 두 joint 수치는 일반적인 `2×BFS` 가정이 아니라 **해당 고정 원본의 실제 완료 로그**에서 다시 읽은 값이다. shipped의 원래 Linux raw25,739B/SHA256 `2f1b8eec66c59caf05634c21283db3ec7d0d1d189958eb61f1b51e8ecdf782ce`와 direct1 원래 로그를 새 묶음에 보존했다. Java/TLC는 직접 실행하며 histogram wrapper·exit42를 쓰지 않는다.

메모리 관찰의 모든 순번·선택 원문·HANDLE 신원을 append-only ledger로 남긴다. 재조회가 있었으면 필수 raw 파일명·SHA를 연결하며 독립 reader가 순번·누락/추가 파일·실제로 사용한 원문을 대조한다. cap 위반·큰 skew·다른 실패를 재조회로 숨기지 않고 종료 HANDLE의 추가 원문도 전체 classifier로 검사한다. source의 tuple 바이트·음성 검사에 더해 실제 실행기와 reader 경로를 확인했다.

- 최종 도구 **38tests·0skip·exit0**, 명시6파일 Ruff F·PS parse exit0. 초기 unused import2개는 동결 전에 제거했다.
- 새 계약의 실제 lifecycle5조건·root/descendant 정리0, flags/sizing/원래direct1 실제 Java0·owner0·독립 reader0. 기준 모델의 전체 탐색/최종LTL은 실행기 자격 근거이며 큰 미완료 조건 통과로 세지 않는다.
- 실제 결과를 메모리에서 바꾼 **17사례(3 test methods)·0fail/error/skip·exit0**. 원문은 바꾸지 않았다. 별도PID/정확한CLI·완료count·완료temporal·전후closure·held raw·ledger누락·FP/seed의숫자접두 혼동 등을 거부했다.
- [새 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/contract.json), SHA256 `b795d1c4867337eb058c518b7572a45f975701dafde43d402a674580295ff77d`.
- [실제 자격 검산](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/fixture-readback.json), SHA256 `315f07f407f582adff5b300caf3cab75d4c1bb797b0842fb98c7792051a15fb5`. 큰 실행은 이 SHA를 CLI와 PowerShell 잠금으로 추가 결합한다.
- [38검사 원문·소스 결합](C:/Users/user/Desktop/SmartFactory/IDXPTOOLS_20261118_167be835_r2/tests.json), [실제 증거 음성 검사](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/native-negative.json).

**shipped의 큰 탐색은 실제 시작했다.** `IDXSHIP_1767135954af`에서 2026-11-18 21:34:16 시작, tool session44497이다. 처음 [실제 live HANDLE 관찰](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r1.json)은 Java96212의 PID/생성 FILETIME·Wait258·exited0을 확인했다. 그 표본은 distinct522,411/queue172,292 진행 로그와 RSS1,239,023,616B/peak1,244,856,320B였다. 시간에 따라 변하는 **부분 관찰이며 전체 peak·최소RAM·모델 완료가 아니다**. 같은 실제 handle/session의 새 관찰을 이어간다. direct5 pair는 아직 시작하지 않았다.

실행 명령은 native PS5.1의 `candidate/invoke-candidate.ps1 -Mode Run -Action shipped -Contract …/contract.json -ContractSha256 b795d1…ff77d -QualificationSha256 315f07…15fb5 -RunDirectory …/IDXSHIP_1767135954af`다. 이미 실행 중인 폴더에 재실행하지 않는다. 완료 뒤 `candidate/audit_candidate.py --contract … --contract-sha256 … --action shipped --output <새 JSON>`으로 실제 terminal·자원·원문을 검산한다. 종료·timeout·자원 실패나 재관찰 오류를 PASS/재시작 사유로 임의 치환하지 않는다.

이번 변경은 검증기 실행·증거 소비에 한정되며 제품 큐/영속성/Count·TTL/커서의 상태 전이를 바꾸지 않는다. TLA/Lean·Java 인덱스의 기존 증명/대조는 보존하고 새 bounded native·음성 검사를 추가했다. 전체 모델·Linux/source/commit 연결과8.4 이후는 계속 미완료이고 목표는 active다. 서버/VM/설치/커밋·다른 업무 앱/Codex 종료는 없다.

## 실제 실행 관찰·필수 Linux 후처리 도구 준비

같은 Java96212/생성FILETIME134394788557127642와 session44497을 재확인했다. [live-r6](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r6.json)은실제HANDLE의Wait258/exited0, 마지막22:24:38의distinct2,189,521/queue569,754와현재RSS3,251,425,280B·peak3,262,406,656B/private3,625,136,128B·peak3,636,461,568B를보존한다. 전수자원감사나전체RAMpeak/최소값이아니다. 일부구간에서속도가낮아졌다가회복했으므로선형완료시각·지속누수·단일원인을확정하지않는다.

[OS IO관찰차이](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/io-delta-r1.json)는같은신원의111.234초동안read33,080회/270,991,312B·write32,820회/335,203,975B·CPU13.796875초였다. **프로세스전체의논리IO**이며물리디스크/인덱스만의IO·cache miss·GC원인으로치환하지않는다. source읽기에서64MiB page payload·8채널/개별read/write공유lock과append-only arena를확인했고,조회시점index30파일/281,018,320B도관찰했다. 이는실제cache event계측이아니며캐시변경·GC·JVM attach·우선순위변경을하지않았다. 프로세스우선순위32/NORMAL·12CPU affinity를읽기만했다.

실행완료후필수관문을준비하려고 [별도source postcheck도구](../../scripts/temperature-candidate-postcheck/README.md)를추가했다. 동결된candidate7소스/19class·원래17소스·원래Linux gate body는수정하지않았다. 기존paired postcheck는old schema와`sizing+pair`만소비하므로새후보의`flags+sizing+shipped/pair`를그대로넣을수없었다. 새도구는명시계약SHA·두큰조건의실제영수증SHA·collector source와모든source/raw/snapshot/closedtree를대조하고원래모델/정책/예산을유지한다. actualcommand/PID/birth/exit/reason/loghash·held/terminal·최종BFS/temporal도별도로연결한다.

- 최종31tests·0fail/error/skip·exit0, 명시2파일Ruff F exit0.
- 실제완료flags/sizing두stage의handoff를확인하고raw/metadata불일치를거부했다. 합성큰완료shape는단위검사용이며실제큰모델통과가아니다. 실제fixture를큰조건으로제출하면거부한다.
- Windows와Ubuntu-24.04에서`--prepared`를각각exit0으로확인했다. 원래helper4파일해시가같고 `approval_gates`·보호원본검사·root FD를실행하지않았다.
- [최종검사기록·소스사본](C:/Users/user/Desktop/SmartFactory/POSTCAND_20261118_6b79214e/verification.json), SHA256 `016e38f9e6d9f1c2e609a16d482cd2b11a2c61c0901af263985f154c84a7f601`.
- [주담당준비검산](C:/Users/user/Desktop/SmartFactory/POSTCAND_20261118_6b79214e/preparation-root-r1.json)은실행중candidate7소스해시도그대로임을확인했다. `linux_source_postcheck_executed=false`,현재source/commit결합pending을유지한다.

새도구의실제gate는**shipped와pair모두완료·독립native검산후** 기존`protected_identity→original_source_binding→fd_gate→protected_identity`와120초예산만호출한다. old source일치는현재구현일치가아니며original_source_binding의`current_source_correspondence_asserted=false`를임의true로바꾸지않는다. toy/recovery·옛memory acceptance는호출하지않는다. 순차증거소비의schema연결만추가했고제품/모델상태전이를바꾸지않아추가형식모델대신원래formal/회귀를보존하면서새음성·실제원문handoff검사를수행했다.

목표·8.3과shipped실행은계속진행이다. direct5pair·실제Linuxgate·현재source/commit결합·8.4이후는아직미완료다. 다른Java/GC/성능시험이나backend공유임시경로시험을동시에실행하지않았고,서버/VM/설치/커밋및Codex/업무앱을변경/종료하지않았다.

## 목표 계속 수행·기존 소스 대응 근거 재검산

사용자의 목표 재진행 확인에 따라 같은 실행을 유지했다. [live-r8](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r8.json)은 동일 Java96212의 실제 HANDLE·생성 시각·Wait258/exited0을 확인했다. 22:48:39의 마지막 진행 값은 distinct2,660,504/queue668,269이고, 당시 RSS는3,252,178,944B(약3.03GiB)·관찰된 lifetime peak3,262,406,656B였다. 이는 진행 중 값이며 전체 성공·최종 peak·실측 최소 RAM이 아니다. 원래 종료 시간·보호 기준이나 현재 실행 소스를 바꾸지 않았다.

대기 중 [기존 증거와 현재 소스 대조](C:/Users/user/Desktop/SmartFactory/SOURCECORR_20261118_72c4a901/existing-evidence-readback-r1.json)를 수행했다. `revalidate-existing-evidence.py`는 exit0이며 결과 SHA256은 `10ef50e926a451de6786816fbb5794824b99676a7540350b65660ecff2fc0e62`다. 현재32개 pin·native23개·기존540검사 로그/exit·이미지 bounded30/reach33/mutation39의 기존 영수증 연결을 다시 확인했다. 이 수치는 **과거 정확한 바이트의 근거 재사용**이며 새 시험 실행 수가 아니다. 같은540검사나 모델 행렬을 다시 실행하지 않았다.

온도 모델 헤더의 옛 trace/driver 해시를 현재 파일과 동일하다고 처리하지 않았다. 보존된 temperature1 specialization 영수증과 현재 대응 기록의 해시를 확인했고, driver AST도 독립 대조하여 기존199개 정의 동일·13개 변경·3개 추가·삭제0이 기록과 일치함을 확인했다. 공유 startup·partial cleanup·이미지 종료 조건의 차이와 native 회귀 범위는 유지한다. 전체 앱 동등성·컴파일러 증명·모델과 구현의 완전한 bisimulation을 주장하지 않으며, 헤더나 원래 모델을 고쳐 과거 증거를 재작성하지 않았다.

기준 HEAD는 `6814593a52de015229c46fc7559663f99a4042f7`이며 미커밋 구현이 남아 있다. 이번 대조는 현재 소스/최종 commit 결합의 완료가 아니다. 같은 shipped 완료 → 실제 terminal 독립 검산 → 통과 시 direct5 두 singleton → 필수 Linux/source 검사와 현재 commit 결합 순서를 유지한다. U04/8.3과 전체 목표는 계속 진행 중이다.

## 후처리 도구의 최종 시간·계약·변경 검출 보완

이번 turn은 같은 native 프로세스를 실제 관찰하면서, 실행 계획5.1의 주담당+3개 읽기 전용 검토로 별도 후처리 도구를 점검했다. 기존 gate 뒤 helper/reference/driver·FD 해시 처리의 시간 초과를 확인하지 않고 완료를 쓸 수 있었고, 현재 검토 계약 이외의 계약을 독립적으로 거절하는 조건과 gate 중 native 증거 변경의 최종 대조도 부족했다. 현재 `b795…ff77d` 계약 자체가 잘못됐거나 실제 large 모델이 통과했다는 뜻은 아니다.

[후처리 도구](../../scripts/temperature-candidate-postcheck/postcheck.py)를 해당 검토 계약 SHA 전용으로 제한했다. 상수·CLI·실제 파일 해시가 같아야 하므로 cases/input root/snapshot/work가 달라진 새 계약은 자동 수용하지 않는다. 원래4개 Linux gate와 최종 helper/reference/driver·FD 해시 뒤120초를 다시 확인한다. native 증거의 사전 검산·gate 뒤 재봉인은 각각1,800초의 별도 협조적 예산으로 기록하며, 마지막에 계약·현재32소스·closed tree·영수증·raw와 driver/FD/helper를 다시 대조한다. 실패하면 COMPLETE를 쓰지 않는다. OS I/O를 강제로 끊는 hard watchdog은 아니며 출력 JSON 저장 시간은 gate elapsed 밖이다.

- 수정 전 모의 경계6개는 **6fail·exit1**로 재현했다. 이전31검사와 실행 소스도 별도 기록으로 보존했다.
- 수정 후 전체 도구 검사는 **Windows42개·0skip·1.052초·exit0**, **Ubuntu-24.04의42개·0skip·5.084초·exit0**이다. 같은 시험을 서로 다른 환경에서 확인한 것이므로84개의 독립 기능으로 합산하지 않는다. 명시2파일 Ruff F exit0, Windows/WSL `--prepared` exit0이다.
- 새11개 시험은 실제 Linux 보호 gate 대신 모의 gate를 사용한다. 순서·최종 해시 시간 초과·driver 변경·gate 중 receipt 변경·사전/재봉인 예산 초과·미검토 계약과 변경 계약의 거절을 확인했다. 실제 raw 재사용은 기존 fixture의 flags/sizing 범위다. large 성공·실제 root FD 검사·전체 native resource/ledger 검증으로 확대하지 않는다.
- [최종 실행 기록·원문·소스 사본](C:/Users/user/Desktop/SmartFactory/POSTCAND_R2_20261118_a3c64d90/verification.json), SHA256 `78c38e23874e0238f3c118eb11012bac6f27c2aedb2251e3a157d6837c617185`. 최초31검사 묶음은 재작성하지 않았다. 실제 후처리 때는 이 수정본의 소스·사본 해시를 확인한다.

후처리는 **검산된 Windows reader 영수증의 불변 raw handoff와 모델 완료 재확인**이다. Windows reader의 root HANDLE 상세·전체 resource/ledger·phase 순서/예산 검사를 대체하지 않는다. 순차 증거 소비 guard만 바꿨고 제품 큐·수락·drain/종료·CSV·Count/TTL·이력 상태 전이는 변경하지 않았다. 원래 helper/model/proof를 유지하면서 집중 RED와 모의 run 회귀로 검사했으며 새 형식 모델 실행은 하지 않았다. 주담당이 최종 전체 시험 출력·exit·소스와 source closure를 직접 검산했고, 후속 읽기 검토에서도 추가 확정 제어 흐름 결함은 보고되지 않았다.

[live-r11](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r11.json)은 같은 Java96212가 살아 있음을 실제 HANDLE로 확인했다. 23:03:41의 마지막 distinct는2,823,121/queue701,498이고 RSS3,316,338,688B(약3.09GiB)다. session44497도 계속 실행 중이다. 전체 peak·최소 RAM·완료 시각·large 성공은 아직 미확정이다. 동결candidate7소스·19class와5개closed tree·현재32소스가 그대로임을 재검산했다. direct5pair·실제 Linux gate·현재 commit 결합·8.4 이후는 미완료이며8.3과 전체 목표는 active다.

## 후처리 도구 시험의 대시보드 표시 연결

같은 실행의 실제 HANDLE/session을 관찰하던 중 로컬 대시보드가 새 후처리 R2 형식을 인식하지 못해, 이미 확인한 도구 시험도 `unconfirmed`로 표시하는 것을 재현했다. [대시보드 parser](../../scripts/taskmaster-dashboard/server.cjs)에 해당 형식의 영수증·원래 로그·시험한 소스 사본 해시 대조를 추가했다. Windows42개와Linux42개를 별도로 표시하고 native/product 시험 수로 반환하지 않는다. 실제 large·Linux 보호 gate·8.3의 미완료 주장도 확인하며, 로그/영수증/시험 수/skip/exit/소스 사본이 불일치하거나 허용 폴더 밖이면 확인 완료로 표시하지 않는다.

집중 RED1개·exit1 뒤 최종 Node HTTP 회귀 **12개·0skip·exit0**, 실제 headless 브라우저 **exit0**을 확인했다. 데스크톱1540px/모바일390px,5초 갱신·검색/필터·상세/제약·오류/복구·외부 요청/콘솔 오류0·Task Master 원본 불변을 검사했다. 실제 API도 Windows42/Linux42와 `native=null`, Task26완료/1진행/18대기·현재8.3을 반환했다. desktop-final 화면에서 범위 검산과8.3 미완료 문구가 함께 표시되는지 직접 보았다.

[실행·소스·화면 검산](C:/Users/user/Desktop/SmartFactory/DASH_POST_20261118_51a0e763/checks.json), SHA256 `ba922729f356e544bc2576a83cbd03a6c7c55101b7ee3dc8109193658cd451f3`에 원문과 최종4파일 사본을 연결했다. 개발 PC의 소유 대시보드 Node26744의 실행 경로/명령/생성 시각·8766 포트 소유권을 확인한 뒤, 수정본 Node89784로 같은 로컬 주소에 재시작했다. 운영 서버나 Codex는 종료하지 않았다. 이12개는 대시보드 자체 검사이며 후처리42개나 실제large 통과 수에 합산하지 않는다. 현재32소스·candidate7/19class·5closed tree도 다시 해시 대조했다.

이 변경은 로컬 읽기 전용 증거 표시만 다루며 제품 큐·영속 저장·drain·CSV/Count/TTL·이력 상태 전이는 바꾸지 않는다. 기존 HTTP/경로 거절 회귀와 실제 브라우저 검사로 확인했고 추가 형식 모델을 실행하지 않았다. 기존 후처리 R2 기록은 재작성하지 않는다. 대시보드의 범위 검증 카드는 계속 그 R2 영수증을 가리키며, 대시보드 자체 검사와 구분한다.

[live-r21](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r21.json)은 같은 Java96212/생성FILETIME134394788557127642의 Wait258/exited0을 확인했다. 23:39:44의 마지막 distinct3,144,624/queue769,462·RSS3,465,879,552B(약3.23GiB)다. 부분 관찰이며 full 완료·최종 peak·최소 RAM은 아니다. 다음은 같은 shipped 종료 시 실제 terminal 독립 검산이며, 성공할 때만 direct5pair로 이어간다. 전체 목표와8.3은 계속 진행 중이다.

## 진행 로그 정체와 실제 페이지 I/O 진단 (2026-11-19)

동일 실행을 기다리던 중 stdout이11월18일23:39:44의 distinct3,144,624/queue769,462에서 갱신되지 않는 것을 확인했다. 실제 Java96212/생성FILETIME134394788557127642는 Wait258/exited0으로 살아 있다. 따라서 이 관찰을 종료나 정상적인 BFS 진전으로 바꾸지 않았다. `live-r24`의 RSS는3,465,879,552B·private3,832,475,648B지만 현재값과 보존된 lifetime peak만 확인한 것이며 전체 최소 RAM은 아니다.

[주담당의 읽기 전용 OS/소스 진단](C:/Users/user/Desktop/SmartFactory/IDXSTALL_20261118_4c2a9e8f/diagnosis.json), SHA256 `6dfbd9bcd394ddd7ca0e0e9509f46d24c395bab353b42799e01e5779360de011`에 두 원문 관찰·소스 해시·파일 metadata를 결합했다. 같은 정확한 신원에서 **52.297초 동안 CPU6.28125초, 읽기12,535회/102,686,720B, 쓰기12,470회/102,154,240B**가 증가했다. 읽기/쓰기 바이트는 모두 횟수×8,192B다. 이는 프로세스 전체의 **논리 I/O**이며 물리 디스크나 해당 index만의 I/O로 단정하지 않는다. 완전 정지나 관찰 JSON 재사용과는 다른 증거다.

새 `index-74.bin`은23:39:54 생성됐고134,217,712B로,16B×8,388,607슬롯 directory 크기와 일치한다. 기존4,194,303슬롯의0.75 threshold는3,145,727이다. 현재 `TableauNodePtrTable.grow`는 이전 슬롯을 전수 순회하며 `arena.get`과 재삽입을 호출하고, 같은 arena의 `store`도 원래 record를 다시 쓴다. 이전 directory 약64MiB·새 directory 약128MiB와 record/다른 branch가 전역64MiB page cache·8채널을 공유한다. 생성 시각·크기·계속 증가하는 페이지 I/O는 **큰 grow/rehash와 cache eviction에 강하게 부합하지만**, thread stack이나 실제 caller/branch를 확인한 것은 아니므로 단일 원인으로 확정하지 않는다.

주담당과 두 읽기 전용 검토에서 정상 lock 순서는 graph owner→record LOCK→page CACHE→FileChannel임을 확인했고, CACHE에서 record/graph로 역호출하는 경로는 찾지 못했다. 이는 deadlock 부재의 증명이 아니다. 원래 queue notification의 정적 interleaving 후보도 검토됐으나 재현·현재 원인으로 확정하지 않았으며 새 제품 결함이나 필수 gate로 추가하지 않는다. JVM attach·stack/heap 검사·GC·Java 추가 실행·소스/프로필/우선순위 변경·프로세스 중단은 하지 않았다.

초기 진단 집계가 Java 파일8개를 가정해 exit1로 멈췄다. 실제 폴더9개를 확인하고 집합 그대로를 기록하는 collector로 수정한 뒤 exit0이었다. 실제 checker·원문·모델은 변경하지 않았다. 이 진단은 모델 통과나 형식 검증 결과가 아니다.

다음은 같은 실행·고정 예산을 유지하며 실제 종료 결과를 검산하는 일이다. 출력 정체나 관찰 시간 초과만으로 재실행하지 않는다. 이 실행이 실패하면 진단을 보존하고 다른 수정본의 자격 검사를 준비하며, 같은 조건을 무변경 반복하지 않는다. direct5pair·실제 Linux gate·현재 source/commit 결합·8.4 이후와 전체 목표는 계속 미완료다.

## 같은 Arena 재배치 후보와 시험 입력 보완 (2026-11-19)

목표를 이어가며 [격리 후보·실행 전 절차](C:/Users/user/Desktop/SmartFactory/IDXREHASH_PREP_20261119_7a65d19c/README.md)를 준비했다. **미컴파일·미실행·미채택**이며 현재 Java96212/계약과 원래 저장소 소스·19class는 변경하지 않았다. 캐시64MiB/8채널을 늘리지 않고, 충돌 탐색에서 불필요한 배열 복원을 줄이며 같은 Arena의 큰 directory 확장 때 기존 key/offset을 옮기는 수정안이다. cold record는 복원·재쓰기하지 않고 live array만 writeback한다. 작은 배열 전환, 원래 old-slot 순서·hash/probe·count·성장 시점·copy 뒤 retire는 보존한다. 이것이 현재 정체의 단일 원인을 해결했다는 실행 근거는 아직 없다.

실행 계획5.1의 읽기 전용 검토 결과를 주담당이 통합해 후보 fixture도 보완했다. 조회 중 record writes0, 차가운 target의 key-only 조회0read/body 조회1read, 교체·done·append·missing-key 삽입의 read1/write4, 살아 있는 alias와 detached alias·재로드를 별도로 검사하도록 작성했다. 성장 전 모든 mapped weak 참조가 zero/current 두 live array 외에는 실제 수거됐다는 전제를 확인한 뒤, 성장 구간의 record reads0/writes2를 요구한다. 이 수치는 **작성한 시험의 기대값**이며 실제 Java 결과가 아니다.

입력 산술 점검에서 초기 후보의 키 공식이 새 directory에서도 충돌0·wrap0인 빈틈을 확인했다. key0/offset0과 모든 old-slot을 유지하면서1–64번 key를 새 끝 슬롯에 충돌시키도록 보완했다. 별도 Python 점검은6,143개 고유 key·음수 signed64 key3,071개·collision step2,079·wrap63을 확인했다. 이 점검은 Java 실행·모델 검사·RAM 측정이 아니다. baseline RED는 새 probe만 별도 경로에 컴파일해 `LOOKUP_COLLISION_BEGIN`/정확한 reconstruction assertion과 `LARGE_REHASH_BEGIN`/정확한 reconstruction assertion을 각각 확인해야 한다. GC 전제 실패나 단순 exit1을 회귀 탐지로 받아들이지 않는다. 후보 전용 offset probe를 baseline과 혼합 컴파일하지 않는다.

[준비 바이트·산술 검산](C:/Users/user/Desktop/SmartFactory/IDXREHASH_PREP_20261119_7a65d19c/preparation-review-r1.json), SHA256 `bb1397aa71afe4724882e756649828e1f1e37b303ae0485784c043c542f61b92`은 주담당의 `review-preparation.py --output …/preparation-review-r1.json` 실제 exit0과 연결된다. 원래 Java9소스/사본9개, active source7/dependency208/snapshot7/input5/evidence4의 해시, closed tree7/5/19/1/5가 일치했다. 후보에서는4개 Java만 다르며 `.class`는 없다. 결과의 `compiled/java_executed/new_formal_proof_verified=false`, `full_conditions_completed=0`, `minimum_ram=NOT_VERIFIED`, `whole8_3_complete=false`를 유지한다.

인덱스 key/offset·alias·물리 슬롯은 경로 재구성의 의미에 영향을 주므로 고위험으로 평가했다. directory key와 record FP의 일치, 실제 record 시작 offset/Arena 소유권, 원래 호출자의 FP 불변·외부 graph owner, same-Arena copy와 live-only writeback을 새 순차 대응 증명에 연결해야 한다. 기존 `TableauRecordAlias.grow := identity`는 새 copy/probe 알고리즘의 증명이 아니다. 실제 순서는 length/thresh 갱신→새 nodes 연결→copy→old directory retire이며 copy 뒤 publish하는 모델로 치환하면 안 된다. range guard는 음수/끝 범위만 검사하고 내부 offset·chunk 여백·다른 Arena의 같은 숫자를 모두 검출하지 않는다. 이 경계와 작은 copy/retire/실패 모델·변이·native 대조는 **NOT VERIFIED**다.

기존 검사는 이미64MiB cache 초과·eviction을 확인했다. 기존 근거가 전혀 없다는 뜻이 아니다. 다만 새6,143-key fixture는8191→16383슬롯(약128→256KiB)이며 실제64→128MiB directory 성장 완료를 대신하지 않는다. 기존 실행 종료 후 필요한 경우 새 동결 계약에서 큰 성장·기존 IO/OOM/metadata/cache/channel·모델 parity/음성 탐지·형식/native 연결을 검증한다. 원래36m/66m full 완료와 Linux/source/commit 조건도 유지한다. 현재 실행이 실제 성공하면 그 계약의 결과를 재사용하며 미검증 후보를 자동 채택하지 않는다.

[live-r32](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r32.json)은11월19일01:14의 같은 PID/생성FILETIME·Wait258/exited0·RSS3,465,879,552B(약3.23GiB)를 확인했다. 마지막BFS는 여전히23:39:44의3,144,624상태다. 부분 메모리 관찰이며 full 완료·최소 RAM이 아니다. 현재 실행과 고정 예산을 유지하고 실제 terminal 검산 전에는 pair로 넘어가지 않는다. 제품·서버·VM·설치·커밋·브랜치·index와 Task Master 완료 수는 변경하지 않았다.

## 실제 큰 성장 경계용 독립 probe 작성 (2026-11-19)

[별도 LargeRehashProbe와 절차](C:/Users/user/Desktop/SmartFactory/IDXGROW_PREP_20261119_d47e82ba/README.md)를 작성했다. 앞선 후보 R1·원래 repo9소스·실행 중19class는 수정하지 않았다. 이 supplementary probe는 **미컴파일·미실행**이다. 기존 owned run이 실제 끝나고 독립 terminal 검산을 마치기 전에는 실행하지 않는다. 새 소유 실행기/계약도 아직 준비되지 않았으며, 단독 Java 실행이나 협조적 시간 검사만으로 이를 대신하지 않는다.

full은 원래4,194,303슬롯에3,145,727개 고유 key를 채운 뒤 실제 public 조회로8,388,607슬롯 성장을 유발한다. small은8191/6143/16383이다. 입력을65537 순열로 넣어 Arena 순서와 old-slot 순서를 다르게 만든다. 물리 슬롯별 독립 expected int[]는 후보 directory를 읽지 않고 old bucket 오름차순 first-empty fold를 계산한다. 약32MiB의 expected 배열과 대조 비용은 fixture 자체 비용이며 full TLC나 제품 최소 RAM이 아니다.

코드의 기대 조건은 실제 grow 반환·record reads0/writes2·원래 directory의 retire·live identity·detached 격리·모든 슬롯/FP/tidx/값 대조·새 key 삽입·GC/flush/clear 후 전수 재로드다. 조회를 body decode 뒤에 수행하면 live alias가 잘못된 stored key를 가릴 수 있다는 읽기 검토 결과를 반영해, 각 expected key의 위치를 **본문 복원 전에** 먼저 검사한다. 성공 시 오류 문자열 수백만 개를 만들지 않도록 검사 메시지도 실패할 때만 구성한다. 프로세스 생존/I/O 증가/작은 조건의 성공만으로 이 큰 조건을 완료 처리하지 않는다.

[입력·고정 바이트 점검](C:/Users/user/Desktop/SmartFactory/IDXGROW_PREP_20261119_d47e82ba/input-review-r1.json), SHA256 `7376b422e6a2bb477f9a56f97c0599f5e0bef7fe9185d1ed5f2f99fd5bb67969`은 주담당의 `check-inputs.py --output …/input-review-r1.json` 실제 exit0이다. **Python 작은 입력 fold와 큰 입력 산술만 확인한 결과**다. small6,143개를 전수 계산해 collision step5,868·wrap63·max probe100을 확인했다. 큰3,145,727개 입력은 전수 탐색하지 않았으며, 두 threshold와 순열의 최대공약수1·low-word 상계·시작/마지막/new key의16개 예상 native 출력 줄을 보존했다. 새 Java에서 같은16줄이 나오는지는 미확인이다. 현재5closed tree와 봉인 후보 R1 source/절차 해시도 일치했다.

Java 내부 예산은 small300초/full5400초의 협조적 검사이며 강제 중단 감시자가 아니다. 실제 실행 전 같은3GiB host floor와 resident/private·디스크/로그·HANDLE/생성시각·source/class closure·소유 작업 정리 및 별도 고정 parent/stage/finalization 예산을 새 계약에 결합해야 한다. GC 전제 실패를 회귀 탐지나 PASS로 치환하지 않는다. 모델/형식 검증·native bridge·large/full 완료·최소 RAM·Linux/source/commit 결합은 계속 **NOT VERIFIED**이며 U04/8.3은 진행 중이다.

## 키 불변·정상 final 소유권의 정적 소스 대응 (2026-11-19)

새 key-only 경로의 가정을 점검하려고 원래 stock 소스와 봉인 후보 R1을 읽었다. 기존7소스의 source-map 해시를 재확인했고, 부족한 GraphNode 및 상위 ModelChecker/AbstractChecker/TLCGlobals를 GitHub 플러그인으로 **JAR manifest의 전체 revision `5a47802b5c391f59ecdd44117981f4ff8c0656ba`**에서 조회했다. JAR SHA는 그대로다. raw class의 TNPT 이름 참조7개만으로 모든 배열 소비자를 확인했다고 주장하지 않는다. 실제 LiveCheck의 nested TableauLiveChecker는 TableauDiskGraph wrapper로 배열을 얻으며, 별도 wrapper 이름 검색도 이를 확인했다. reflection·동적 dispatch·외부 plugin을 포함한 전체 binary call graph 증명이 아니다.

읽은 정상 호출에서 FP 두 word는 addKey/addElem의 생성과 append prefix 복사로 설정된다. LiveCheck의 table alias는 읽기만 하고, LiveWorker는 지원 helper로 payload/seen/parent를 바꾼다. GraphNode의 FP 쓰기는 별도 private successor 배열이다. 후보 R1의 setDone/resetElems/putElem/setSeen/setParent와 Reverse subclass의 추가 word 뒤 persist, 생성/append의 Arena.store 연결도 대조했다. **유효한 tableau membership/위치라는 원래 전제 아래의 정적 결론**이다. public putElem은 `loc>=2`를 강제하지 않고 putLink는 `getIdx==-1`을 별도 검사하지 않으므로, 임의 잘못된 helper 입력까지 FP 불변이 증명됐다고 확대하지 않는다. 실제 도달하는 새 결함으로 재현한 것은 아니며 이 검토 때문에 stock 오류/새 출시 gate를 임의 추가하지 않는다.

정상 fixed-final 경로에서는 ModelChecker의 doInit/addInit 완료→AbstractChecker의 worker 시작→정상 runTLC 반환 전 모든 safety worker join→ModelChecker.finalCheck 순서를 확인했다. final 설정의 비강제 중간 SCC는 건너뛰며, final queue의 checker 한 항목을 poll한 worker가 그 graph의 PEM들을 순차 처리한다. 이는 해당 경로의 같은 table 소유권에 대한 소스 근거다. 임의 강제 검사·오류/디버거/외부 동시 호출을 배제한 전체 JVM 증명이 아니며, graph cache/파일 전체가 무동시라는 뜻도 아니다. 새 directory copy/probe/retire·key/offset coherence의 형식/native 연결은 계속 미검증이다.

입력 봉인의 [최종 R2](C:/Users/user/Desktop/SmartFactory/IDXKEY_AUDIT_20261119_9194e7a2/source-inputs-r2.json), SHA256 `652b8bbf744c5313eee9f2bbad7b42cf6e9a13a1aca3e3a059afff5c62aa341a`는 소스11개·봉인 후보9개·wrapper 참조와 조회 정규화 메타데이터를 결합한다. 초기 메타데이터는 AbstractChecker의 CRLF→LF563개를 반영하지 못했다. 보존한 원래 응답과 저장 본문을 V8에서 정확히 비교해 CRLF 정규화 및 ModelChecker 끝 LF1개 추가만 있음을 확인했고, `retrieved-sources-r2.json`에 수정 근거와 실제 바이트 SHA를 남겼다. 옛 메타데이터/영수증을 재작성하지 않았다. 이는 소스 본문 대응이며 원래 JAR 바이트코드와의 의미 증명은 아니다. collector R1·R2 실제 exit0, 명시 Python2파일 Ruff F exit0이다. Java/javap/attach·형식 checker·공유 backend 시험은 실행하지 않았다.

별도 읽기 검토에서는 새 native 실행에 원래 `native_envelope._run_java`, candidate MemoryCapture/ledger와 owned PS AST wrapper를 재사용할 수 있음을 확인했다. 다만 옛 R2의2GiB/600초/단순 reader는 full-large5400초·8GiB 정책과 맞지 않는다. 그 reader의 같은 identity JSON에서 PID를 다시 비교 인수로 가져오는 자기대조도 새 reader에 복제하지 않는다. 이는 실제 과거 증거의 위조를 확인했다는 뜻은 아니다. 새 controller·reader·wrapper/고정 plan에서 독립 controller PID/argv·root/HANDLE lineage·active-checker0·phase 전후 closed tree·정확한 RED/오류 원인·held/ledger/UTC·parent/stage/finalization과 잔류0을 결합해야 한다. 구현/실제 자격 확인 전까지 기존 helper를 그대로 큰 실행에 사용하지 않는다.

### 실제 로그 재개 관찰

[live-r39](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r39.json)은 같은 Java96212/생성FILETIME134394788557127642의 Wait258/exited0을 확인했다. stdout은 기존11월18일23:39:44의 distinct3,144,624에서 **11월19일01:43:33의3,145,743**으로 실제 증가했고 checkpoint 완료도 기록됐다. 01:43:34에는 같은134,217,712B 크기의 `index-75.bin`이 새로 생성됐다. 이는 연속 큰 확장에 부합하지만 실제 stack/caller나 정확한 grow 소요 시간의 직접 계측은 아니다. 현재 snapshot의 RSS는3,465,613,312B(약3.23GiB)이며 전체 완료·최소 RAM 근거가 아니다. 최신 상태를 영구 정지로 취급하지 않고 같은 실행의 원래 예산을 유지해 실제 terminal을 검산한다. pair·Linux/source/commit·8.3과 전체 목표는 계속 미완료다.

## 새 native 단계 판독 component의 회귀 보완 (2026-11-19)

[별도 판독 component](C:/Users/user/Desktop/SmartFactory/IDXPROBE_STAGE_20261119_61dc8a2e/README.md)를 작성했다. 원래 native envelope와8GiB memory ledger decoder는 수정하지 않았다. 이 component는 단일 자식 단계의 고정 명령·예상 exit·held PID/생성시각·전체 종료시각·UTC/resource 체인·선택 표본/ledger·peak/cap을 대조한다. **전체 새 controller/reader/wrapper는 아직 미완성**이며, root/controller lineage·단계 목록·독립 plan·source/class closure·class origin·각 실제 오류 로그의 의미는 바깥 검증기에 남긴다. command 기록에서 expected를 역산해서는 안 된다.

처음17개 시험은 통과했지만 positive terminal coverage를 빠뜨렸다. 원래 native producer는 `terminal-coverage-<time.monotonic_ns()>.json`을 저장하는데 주담당이 연속번호0부터의 조건을 추가한 오류가 있었다. 새 positive2개가 정확히 이 조건에서 **ERROR2/exit1**로 재현됐다. 정상 양의 timestamp 형식·정렬·중복 거부로 고치고 기존 resource guard/마지막 terminal 연결을 유지했다. 이후29개 실행의2fail/2error는 합성 자료가 실제 시계를 전진시키지 않고 commit 산술도 맞추지 않은 데서 발생했다. 이 자료를 고쳤으며 predicate를 약화하거나 실패 이력을 삭제하지 않았다. 모든 옛 로그와 당시 source snapshot을 보존했다.

최종 [R4 실행·실제 child exit·원문·소스 사본](C:/Users/user/Desktop/SmartFactory/IDXPROBE_STAGE_20261119_61dc8a2e/reader-tests-r4.json), SHA256 `b83353f61408cfa5339e2da955ebc1d91d6d2db38b07ffa4ba9d2f893d878f03`은 **32tests·0skip·0.729초·exit0**이다. 명시 Python3파일 Ruff F exit0이다. 실행 전 기존 fixture의 게시된 reader 영수증 SHA `315f07…15fb5` 및175개 원문 hash를 검산하고, flags/sizing/fixture의 실제 보존3단계를 재판독했다. 전후4파일 해시와 source snapshot도 일치했다. 실제 명령은 `…/run-reader-tests.py --revision r4`이며 새 Java나 backend 시험을 시작하지 않았다. R1/RED/R2/R3/R4의 중첩 counts를 합산하지 않는다.

합성 nonzero1/3/74/78은 실제 IO/OOM/error 실행이 아니다. 예상 exit와 기록이 일치하더라도 budget/resource reason을 거부하고, 실제 UTC predicate·일관된3GiB host/commit floor·stale/reset clock/counter·중간 peak·실제 ledger 행 raw/identity 변조와 ledger/storage 이후600초 초과를 검사했다. 타임스탬프 suffix만으로 중간 coverage 파일 삭제를 검출할 수는 없으므로, 새 부모가 실제 단계 종료 때 파일 목록/hash를 봉인해야 한다. 이번 한정 reader는 정상/오류 판독을 보완하며 native lifecycle, 새 compiler/classes 자격, 형식/native 대응과 full 모델 조건을 대신하지 않는다.

위험은 검증 증거의 오수용/오거절이다. 제품의 큐/저장/CSV/Count·TTL/이력 상태 전이를 바꾸지 않았고, 기존 ownership/형식 모델을 유지하며 실제 보존 raw와 집중 회귀·정적 읽기 검토로 확인했다. 새 형식 checker는 실행하지 않았다. **native_controller_ready=false·native_qualification=false·full_conditions_completed=0·minimum_ram=NOT_VERIFIED·whole8_3_complete=false**를 결과에 명시했다.

[live-r43](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r43.json)은 같은 실제 프로세스/생성FILETIME·Wait258/exited0을 확인했다. 02:26:45의 마지막 distinct는3,918,581/queue912,849이고 RSS3,613,622,272B(약3.37GiB)다. 모델이 더 진행한 부분 관찰이며 full 완료·최종 peak·최소 RAM은 아니다. 현재 실행·원래 예산/보호·입력/기존19class를 유지한다. 성공하면 같은 계약의 독립 terminal 검산과 pair로 이어가고, 실패하면 이번 판독 component를 새 고정 native 실행 경로에 통합해 후보를 자격 검사한다. 서버/VM/설치/커밋과 Task Master 완료 수는 바꾸지 않았다.

## 격리 개선 후보의 소유 실행·독립 판독 경로 준비 (2026-11-19)

사용자의 목표 재개 지시에 따라 AGENTS와 실행계획5.1을 다시 읽고, Task Master `get_task(8.3)` 및 `next_task`가 모두8.3/in-progress임을 확인했다. [별도 실행 묶음](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_7c09f4a2/README.md)에 controller·독립 reader·native PS5.1 wrapper·집중 회귀4파일을 준비했다. 원래 실행 중7소스/19class·후보 R1·큰 성장 probe·32시험 판독 component는 수정하지 않았다.

새 고정 plan SHA256은 `358eeb11bed5242beddf9699f11c11e9199ebeb08b9d6ce2868c12839985433c`다. compile600초와 qualify8500초를 분리하고, 원래 owned template의9000초 상한·환경 allowlist를 바꾸지 않는다. overlay19/supplementary2/baseline probe1 클래스를 별도 폴더로 검사한다. baseline의 의도한 오류 원인, 실제 단계별 명령/exit·held root/controller 계보·source/class 전후 관찰·raw resource/ledger·정확한 class origin과 전체 evidence 목록을 대조한다. 큰 파일 SHA는1MiB씩 읽어 새 전체 사본 할당을 피한다. 구체적인 단계·명령·미검증 경계는 묶음 README에만 둔다.

읽기 전용 서브 검토가 before-closure 재사용과 증거 폴더 자체의 링크 허용 공백을 찾았다. `red-r2`의 실제2fail/exit1 뒤 이전 child 종료/after→현재 before→현재 child 생성 시각 연결과 leaf/ancestor의 symlink·Windows reparse 거부를 보완했다. 앞선 `red-r1`은 한 시험의 index 폴더 누락으로 재현 준비가 잘못됐으므로 실제 결함 재현2건으로 세지 않는다. 모든 로그·당시 소스를 보존했다. Java/javac 동시 실행 차단, grow/alias 필수 구현 origin, preflight의 소유 실행/120초/격리 환경, held controller의 예외 시 Dispose와 조회 오류의 정직한 거절도 보완했다.

주담당이 최종 소스에서 확인한 결과는 다음과 같다.

| 검사 | 실제 결과와 범위 |
|---|---|
| `check-package.py --revision tests-r3` | Python41개·0skip·exit0,4소스 전후/사본 SHA 일치. 새 Java/native job 실행 없음 |
| native PS5.1 x64 `check-ps.ps1 -Revision ps-tests-r2` | parser/helper14조건·exit0.4개 cleanup 조건은 모의 Process이며 새 lifecycle이 아님 |
| `seal-preparation.py` 내부 Ruff F | 명시 Python5파일·exit0, 원문 로그 보존 |
| 실제 `invoke.ps1 -Mode Prepared` | exit0·`PREPARED_NO_CHILD`, 원래9000초 상한 유지 |
| 새 plan의 입력·4소스/snapshot·새 작업 폴더 검산 | exit0. compile/qualify/lifecycle 폴더 모두 빈 상태 |
| 실제 중복 실행 관문 | 기존Java96212를 읽기만 하고 새 실행을 거부. 해당 프로세스는 중단하지 않음 |

[준비 검산 원문](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_7c09f4a2/verification.json) SHA256은 `41350ee370840303068e0ec043349b68cc1ecdce32042d959d083bb785a6ea43`이다.41시험과 이전32시험·기존42시험을 합산하지 않는다. 원래 lifecycle4조건은 reader 형태를 재판독한 것이며 새5조건 실행으로 세지 않는다. 새 native lifecycle·컴파일·probe·실제 큰 성장·형식/native 대응·full·최소 RAM은 **NOT VERIFIED**다. 이 준비의 위험은 검증 근거의 오수용/오거절이며 제품 큐/저장/Count·TTL·이력 전이는 변경하지 않았다. 집중 재현·원래 raw 판독기·소스 검토를 적용했고 새 형식 checker는 실행하지 않았다. 후보의 고위험 index 의미에는 앞서 명시한 별도 형식 검증이 계속 필요하다.

[live-r48](C:/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/live-observation-r48.json)은 같은Java96212/생성FILETIME·Wait258/exited0과03:10:48의distinct4,789,776/queue1,048,314를 확인했다. RSS3,613,847,552B(약3.37GiB)는 실행 중 관찰값이며 전체 최소 요구량이 아니다. session44497도 계속 실행 중이다. 기존 고정 예산/보호를 유지해 실제 terminal을 독립 검산한다. 성공한 근거는 재사용하고, 실패한 경우에만 이번 후보의 별도 자격 실행으로 이어간다. U04/8.3·전체 목표는 active이며 Task26완료/1진행/18대기와 서버/VM/설치/Git 상태를 유지했다.

## 기존6시간 실행의 실제 종료 검산 (2026-11-19)

session44497은 실제 exit1로 종료됐다. Java96212의 실제 생성FILETIME와 held HANDLE 종료를 확인했으며, 직접 중단 조건은 `Native checker stage time budget exhausted`다. stage21600초 중 원래20초 정리 예약을 제외한21580.297초에 중단됐다. 마지막 distinct는5,086,418, queue1,110,035이며 목표36,202,260의 전체 탐색·최종 temporal 검사를 완료하지 못했다. 메모리 한도 위반으로 판정된 실행이 아니며, 같은 실행을 재시작하거나 checkpoint 재개를 완료 근거로 사용하지 않는다.

[실패 전용 독립 검산](C:/Users/user/Desktop/SmartFactory/IDXSTOP_20261119_2b4d8c1e/budget-stop-readback.json) SHA256 `ac7a076ffac22940e8151c6533b045b1ef2d80eac8b486c7077e4ffb1458d953`은 actual Java/controller exit1·원래 세 프로세스의 종료/부재·job active0·원래 source/class 전후 결합을 확인한 collector exit0이다. **실패 원문 판독의 성공이며 모델 PASS가 아니다.** 전체36,345표본 재판독은 수행하지 않았고 종료 순간 UTC resource coverage도 없어 `NOT_VERIFIED`로 남겼다. held HANDLE의 실제 OS peak는 RSS3,616,366,592B/commit3,978,362,880B다. 중단된 이 실행의 peak이며 전체 최소 RAM을 뜻하지 않는다.

## 키 일치·시작점 binding의 한정 증명과 native 대조 (2026-11-19)

[TableauKeyCoherence](../../lean/Model/TableauKeyCoherence.lean)는 FP의 두32-bit word, 유효 payload 수정의 유한 합성, 기존/fresh record 갱신과 같은 Arena의 단일 binding 복사를 모델링한다. 처음 빈 directory의 coherence, 실제 내용 쓰기 roundtrip, start 집합의 정확한 추가와 다른 record/slot 보존을 포함했다. 서브 읽기 검토가 key 보존만으로는 no-op writeback과 모든 offset 허용을 놓칠 수 있음을 찾아 보완했으며 해당 두 변이도 포함했다. `starts`는 실제 append에서 등록한 시작점이라는 전제이지 `offset<end`와 같은 조건이 아니다.

| 대상 | 확인 결과 | 범위와 남은 부분 |
|---|---|---|
| 유효 수정·append/reset 이력의 FP prefix | named Lean141선언·미완성 증명/추가 axiom0·exit0, native4/4벡터 일치 | 임의32-bit word와 유효 인덱스에 대한 정리. native4입력은 zero/high-bit 경계다. 잘못된 public helper 인덱스는 제외 |
| known/fresh record·start 집합·같은 Arena 단일 copy | 조건부 Lean 증명 통과 | 기존 coherence·fresh 또는 같은 key·완전 IO·단일 graph owner·live prefix 일치가 필요. 물리 offset 배치·전체 first-empty/grow 증명이 아님 |
| 고의 오류 검출 |9/9변이 DETECTED·exit0 | 모델 복사본의 오류다. 실제 Java 결함9건이나 운영 실행9회로 세지 않음 |
| 전체 Lean 프로젝트 최종 바이트 |1885선언·exit0,93개 source/config/statement의 전후/사본 hash 일치 | 현재 Lean 프로젝트의 증명 검사다. TLC 전체 탐색·제품 전체 QA가 아님 |

기존 도구의 `READY Lean4.34.1`을 실제 확인했다. 선언/정의는 먼저 [statements](../../lean/Model/TableauKeyCoherence.statements)로 동결했고 이후 proof만 작성했으며 재동결하지 않았다. freeze의 실제 child exit는0이었지만 Windows cp949 콘솔이 경고 문자를 출력하지 못해 driver가 exit1을 냈다. 당시 로그/record를 보존하고 이후 출력만 UTF-8로 고쳤다. freeze는 증명 통과가 아니며 named·변이·전체 검사를 별도로 완료했다. whole-r1은 새3소스만 기록했으므로 전체 소스 결합이 부족했고, whole-r2에서93개 전체 파일의 실제 전후 바이트를 추가 검산했다.

[최종 증명·native 결합 영수증](C:/Users/user/Desktop/SmartFactory/KEYCOHER_20261119_69ed4a20/verification.json) SHA256 `4052bdfdfe44dc176a3c18cfe8b32167a574122a7e53888923b7fefa6d55513b`에 명령·전체 로그·해시를 연결했다. native prefix 비교는 원래 소유 실행 template/깨끗한 환경의60초 제한·256MiB heap에서 수행한 순수 함수 시험이다. RAM 자격 검증이나 디스크 copy/grow 시험으로 세지 않는다. candidate19class의 실제 출처·두32-bit word/Java long 결합과24개 출력 word가 Lean4벡터와 일치했다.

재현 명령은 `<skill-dir>/scripts/lean-check.sh <repo>/lean Model/TableauKeyCoherence.lean`과 `python3 <skill-dir>/scripts/mutate.py <repo>/lean/Model/TableauKeyCoherence.mutations`이며 각각120초 제한이었다. 전체 Lean 검사는600초 제한이다. 실제 출력은 named `PASS ...141 declarations checked`, 변이 `SUMMARY 9 of 9 mutations detected`, 전체 `PASS ...1885 declarations checked`다. 이 결과는 원래 Temperature full 조건을 대체하지 않는다.

## 수정한 소유 실행기의14단계 실제 자격 확인 (2026-11-19)

Q1의 실제 lifecycle5조건과 compile은 독립 판독을 통과했다. 첫 API 실행은 launcher가 `probe-work` 부모를 만들지 않아 `NoSuchFileException`/Java1로 중단됐다. Java 개선 로직의 비교를 마친 결과가 아니며 Q1 전체 자격은 미완료로 보존했다. 실행된 Q1을 수정하지 않고 [새 Q2 묶음](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_4d928b6f/README.md)에서 실제 controller 흐름의 RED42개/1fail을 재현했다. 별도 `probe-*` 선행 생성과 producer/reader의 세 번째 evidence root를 추가해 stock/candidate graph 자료도 봉인한다.

최종 Q2는45개·0skip·exit0, 명시 Python4파일 Ruff F·Prepared mode exit0이다. 첫45개 실행의 실패는 기존 generic phase fixture가 새 고정 phase 명단에 없었기 때문이며 유효한 API fixture로 고쳤다. 원래 path/ownership guard를 약화하지 않았다. 새 plan SHA는 `ce6c150d23654316d4883fb5f2fb24f632a43a5ee7ad103f0579d9e66c3fc492`다. 실제 새 lifecycle5조건·compile600초/qualify8500초 소유 실행과 독립 판독을 마쳤다. Java 소스와 세19/2/1 클래스 역할의 bytes는 Q1과 같고, 앞선 native4벡터를 같은19class hash에 연결해 재사용했다. PS wrapper도 원래92a5…바이트와 같다.

[compile 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_4d928b6f/compile-readback.json) SHA256 `e172b6e51f9737cb38fc08ae69013d66123b8f6d14384892ec0c11a56036a70d`, [14단계 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_4d928b6f/qualify-readback.json) SHA256 `f29a34ec5029672d01ffe7f5a118f686c0052d702816aa6a6cbe85c6be85eb49`는 actual exit/원인·held identity·root 계보·모든 단계의 source/class·원래 resource/UTC/ledger·완전한 evidence inventory를 대조했다. API/tableau parity, 의도한 baseline RED2, alias/cache, IO74/OOM3/metadata78, 작은/큰 성장의14개 단계다. 의도한 음성 exit를 일반 성공이나 TLC PASS로 바꾸지 않았다.

큰 native fixture는3,145,727개 key에서4,194,303→8,388,607슬롯 확장을 유발하고, 독립 expected fold와 모든 물리 슬롯·FP·값을 대조한 뒤 새 key 삽입·GC/flush/reload 후 다시 전수 비교했다. 전체 fixture는131.430255601초, OS peak RSS2,138,001,408B/private commit2,169,581,568B다. **grow 구간**의 cold record reads0/live writes2를 확인했다. 전체 fixture는 검산을 위해6,291,456 record reads를 수행했으므로 전체 읽기0이라고 해석하지 않는다. cache64MiB/8192pages·8channels와 종료 시 cache/channel0·job active0을 확인했다. 이 수치는2GiB heap의 별도 fixture 결과이며 기존 전체 TLC 실행과의 메모리 절감률·전체 최소 RAM이 아니다.

후보는 계속 **미채택**이다. 다음은 실제 first-empty/오름차순 copy의 한정 형식 대응과 변경된19class의 원래 작은 TLC 양성/음성 비교다. 기존 flags/sizing·runtime 근거는 의존성이 바뀌지 않은 범위를 명시해 재사용하고 부족한 연결만 보완한다. 원래56조건은 flags/sizing을 포함하지 않으며2GiB small envelope이므로 이번8GiB native14조건으로 대체하지 않는다. 그 뒤 새 동결 full 계약에서 원래 shipped36m/direct5 두 의무와 Linux/source/commit을 마쳐야 한다. 모델·cfg·16불변식·fairness·전체 완료 조건은 유지한다. [Q2 최종 봉인](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_4d928b6f/verification.json) SHA256 `8f76f26123d321a60189051d57ebce3d1c3a9e11b3cf820546f56b929fc04dd6`은 native14조건의 증거만 결합하며 full/최소RAM/8.3을 완료로 표시하지 않는다. U04/8.3/전체 목표 active·Task26완료/1진행/18대기이며 서버/VM/설치·Git 상태는 바꾸지 않았다.

## 인덱스 복사 순서의 제한 모델과 실제 종료 검산 (2026-11-19)

목표를 재개하며 [TableauRelocation](../../tla/TableauRelocation.tla)을 추가했다. 주담당이 봉인 후보 두 Java 파일 전체를 읽고, 별도 읽기 검토와 대조했다. 실제 grow는 length/thresh 변경→새 빈 nodes 게시→old 슬롯 오름차순 순회→live writeback→첫 빈 위치 탐색→key/offset 기록→old retire 순서다. 모델도 복사 전 게시와 부분 target을 표현하며 완료 후 원자적 교체나 오류 뒤 자동 rollback으로 바꾸지 않았다. source 좌표·단일 owner·유효 record-start/FP 조건·IO 추상화는 모델 헤더에 둔다. 형식 검증의 가치는 일반 시험만으로 모두 관찰하지 못하는 중간 단계·충돌/wrap·zero offset·부분 실패를 조사하는 데 있다.

[고정 native 실행·독립 판독](C:/Users/user/Desktop/SmartFactory/TRCOPY_R2_20261119_a092b6d1/readback.json), SHA256 `18f09e083d912f516f7a000f68ebfb6d3ba3458f1fbd3bf0143a22f6ba35f282`의 결과는 다음과 같다.

| 검사 | 결과와 의미 |
|---|---|
| 원래 모델의 제한 행렬 | **8/8·exit0**, 최종 temporal 검사·queue0, 합계181,409 distinct states. 실제 운영 횟수가 아니라 모델 상태 수다. 슬롯1/2/3/5·자료0/1/2/3/5·모든 source injection과 방문 시 live/cold 부분집합을 포함한다. 작은 수치는 실제 large 분기를 선택하는 설정이 아니라 알고리즘 추상화다. |
| 경계 도달성 | **6/6**. zero 복사7상태, collision10, wrap11, key만 쓴 중간 상태6, 부분 게시 실패8, empty 완료5상태의 witness다. 실제 Java 반례가 아니라 해당 모델 상태가 비어 있지 않다는 확인이다. 비어 있지 않은 무실패 실행의 완료는 `Terminates`도 요구한다. |
| 의도적 오류 | **15/15 검출**, 지정 invariant14건/exit12와 최종 시간 속성1건/exit13. 잘못된 Arena/count/key/offset, zero 건너뛰기·첫 빈 칸 건너뛰기·중복·live 쓰기 누락·cold 쓰기·wrap 누락·조기 retire·실패를 성공으로 반환·게시 순서 변경·조기 반환·진행 정지를 심은 **model-only** 복사본이다. 실제 코드 결함15건이 아니다. |
| 실제 소유 실행과 독립 검산 | native PS5.1 x64·부모3600초/단계120초·worker1/heap1024m·RSS/private2GiB cap·사전5.5GiB/운전3GiB 여유. 원래 소유 template/2GiB consistency adapter를 재사용했다. 실제29단계·부모65.511초·exit0/job0·held PID/생성/종료·terminal UTC/resource·명령/입력/로그·완전한 raw 목록을 검산해 reader도exit0이다. 이 한도는 전체 최소 RAM의 측정이 아니다. |

실행 plan SHA는 `d52052636c1a26e40618a8c8af7b30550b905613d6b4502267882979a8159bc5`, 실제 work는 `C:\Users\user\Desktop\SmartFactory\TRC_5289267b5004`다. 원본3파일과 실제 사용한 각 모델/cfg/변이·전체 로그·자원 원문을 보존했다. 도구 준비 시 WSL 기본 Java 부재로 공식 setup은 `UNAVAILABLE`이었다. 설치나 환경 완화 없이 이미 검산된 Windows JDK21.0.10/TLC JAR로 실행했다. 공식 mutation parser의 정확한 단일 치환과 property coverage를 사용하되, 실행은 시간/소유권/전체 raw를 남기는 고정 native 경로다. 공식 `tlc-matrix.sh`를 실행한 것으로 표시하지 않는다.

주담당의 재현 명령은 아래와 같다. 현재 work는 이미 사용했으므로 실행 명령을 다시 보내지 않는다. 재실행에는 원래 source/모델/속성을 유지한 새 입력/작업 폴더가 필요하다.

```powershell
& 'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File 'C:/Users/user/Desktop/SmartFactory/TRCOPY_R2_20261119_a092b6d1/invoke.ps1' -PlanSha256 d52052636c1a26e40618a8c8af7b30550b905613d6b4502267882979a8159bc5
python 'C:/Users/user/Desktop/SmartFactory/TRCOPY_R2_20261119_a092b6d1/audit.py' --plan-sha256 d52052636c1a26e40618a8c8af7b30550b905613d6b4502267882979a8159bc5
```

실제 출력은 `ACTUAL_ROOT_EXIT=0`과 `BOUNDED_RELOCATION_CHECKED_NATIVE_FULL_PENDING`, `positive=8 / reach=6 / mutations_detected=15`다. 명시 Python3파일 Ruff F와 PS parser도exit0이다. 초기 준비 R1에서 실행 전 저장 helper 참조 오류를 찾아 보존하고 별도 R2를 만들었다. R1은 Java 실패 실행으로 세지 않는다.

소스 대응의 한계도 유지한다. `live`는 held 배열만을 뜻하지 않고 각 mapped offset 방문 시 HOT/아직 수거되지 않은 weak를 포함해 nonnull로 관찰된 집합이다. offset당 한 번 관찰하므로 모든 subset으로 GC 방문 선택을 포괄하지만 실제 weak-reference/lock 구현을 증명하지 않는다. `WriteBound`는 cold **쓰기**만 검사하며 변이 설명의 reconstruct/rewrite 중 read-only reconstruction은 직접 모델링하지 않았다. cold reads0는 앞선 native grow 구간의 한정 관찰이다. 유효 start·FP 일치·single-owner·완전 IO는 선행 가정이고 torn write/retire 중간 파일 내용·fsync/crash durability·오류 후 table 재사용 안전은 보장하지 않는다. 실제 record 형식/임의 크기의 전체 grow·새19class의 원래 작은 TLC 비교·원래 Temperature full/shipped/direct5·Linux/source/commit은 별도다. 제품 큐/저장/CSV/Count·TTL·이력 코드는 이번에 수정하지 않았다. U04/8.3·전체 목표active와 Task26/1/18을 유지한다.

## 개선19class의 원래 작은 TLC 비교와 자원 근거 재사용 (2026-11-19)

[새 고정 묶음](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/README.md)은 원래56조건과 선행 parity5개를 Q2의 동일19class에 연결한다. plan SHA256은 `89d773f0b99fde3e2b79fb5704cef30e2496b9e6817810157b9fcbdebf78a3e8`다. 기존 모델/cfg·16불변식·2시간속성·FP/seed·workers·단계 예산을 그대로 두었다. 원래 작은 검사와 동일한 heap1024m·RSS/private2GiB cap·시작 여유5.5GiB/운전 여유3GiB를 적용하며 Q2의8GiB native fixture로 대체하지 않는다.

새 판독기의 source 검토에서 별도 controller PID/CLI, terminal memory 신원·swap·전체 times, 입력 모듈 집합, live memory 완전성·resource shape·원문 race·정상 재조회 처리를 보완했다. 실제 `checks/red-r1`의24시험/6실패·exit1을 보존했고, 최종 `checks/green-r2`는 **28시험·0skip·exit0**,4소스 전후/snapshot SHA 일치다. 의미 없는 전체 시험 반복으로 세지 않으며 이 수치는 native 모델 실행 수가 아니다. 명시 Python8파일 Ruff F와 native PS5.1 parser도exit0이다. 새 ledger는 원래 consistency selector의50ms/3read/4096B 경계를 유지하고2GiB classifier를 사용한다. 기존 decoder의8GiB 요청은2GiB로만 좁혀 원래 raw attempts·선택값·held identity를 대조한다.

동결 직후 추가 검토가 resource sample 수0과 비정상 terminal timestamp 수용 가능성을 찾아, 동결된4소스를 수정하지 않고 별도 `readback_r2.py`를 추가했다. 강화 guard의4개 unittest는 actualexit0이며 실제 native 실행으로 세지 않는다. 최종 채택 근거는 기존 R1 파일만이 아니라 **강화된 R2 영수증**이어야 한다. 이 도구 변경은 판독 오수용/오거절 위험이며 제품 큐·저장·CSV/Count/TTL·이력 프로토콜은 바꾸지 않았다. 실제 보존 raw 기반 회귀·별도 source 검토로 확인했고, 이번 판독 코드에 새 형식 모델을 추가하지 않았다. 원래 protocol/산술 모델과 음성 조건은 유지한다.

작은 parity는 실제 새5회와 stock5회 원문 재사용으로 완료했다. actual owned root exit0/job0이고, held identity·단계별 source/class closure·원래2GiB resource/UTC·ledger·실제 class origin·전체 raw inventory를 독립 판독했다. [강화 parity 판독](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/parity-readback-r2.json) SHA256은 `414c5771f73b9d55937af5bb50772ee86d7dedbb33d85a8a585f878210dad09f`다. 두 정상 그래프는 **5,916/114,924개 상태**이며 각각11,832/229,848개의 dump 레코드를 보존한다. 각 상태가2번 나타나는 tableau multiplicity까지 SQLite의 전체 문자열·횟수에 대한 양방향 EXCEPT로 일치했다. hash/상태 수만 비교한 결과가 아니다. reverse-ack는 지정 invariant/exit12, lost-publisher-wake와 caller-timeout은 실제 최종 temporal violation/exit13으로 검출했다. 기존 stock 원문276파일과 부모3파일의 hash/입력/JAR origin을 전후 대조했으며, 새19class에 옛 paged 결과를 차용하지 않았다.

원래56조건은 `IDXRSG_881f0de7f5fa`의 소유 실행에서 진행 중이다. parent5400초·양성9개900초/worker4,도달19개120초/worker1,안전성 음성26개120초/worker4,시간 속성 음성2개120초/worker4를 유지한다. 시간 속성 음성2개에만 `-deadlock`을 사용한다. 실제 종료 뒤 R2 raw 판독을 마치기 전 완료로 표시하지 않는다. 전체 작업은 현재 U04/8.3이고 Task26완료/1진행/18대기를 유지한다.

[flags/sizing 재사용 검토](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/profile-reuse-review.json) SHA256 `07d3259cd326d06b6b328b138c691fc56b8c04de2784f84bfdf3b71148071ed1`는 원래 profile6a4…의 모든 raw hash·실제 argv/exit·출력을 읽었다. flags는 classpath가 없고 sizing의 실제 classload에는 liveness class가0개다. 새19class는 liveness namespace만 포함하며 sizing FP 구현은 같은 JAR에서 로드됐다. **정확히 같은 JVM/JDK/JAR/sizing classes일 때만** flags/sizing 자격 근거를 재사용할 수 있다. runtime probe 재사용·새 full 완료·최소 RAM은 이 결과에 포함하지 않는다.

다음 full revision은 실행된 candidate7을 보존하고 overlay 자격을 Q2·위 parity·56조건에 연결해야 한다. 기존 profile의 overlay와 같아야 한다는 결합을 새19class의 독립 qualification으로 분리하되 JVM/정책/원래 model/cfg/완료 의무는 유지한다. Q2가 원래 `candidate_contract`·`memory_capture`를 absolute import하므로 새 계약과 memory helper는 고유 모듈명으로 분리해 cache 충돌을 피해야 한다. 새 계약의 lifecycle/fixture·shipped36m/direct5 두 의무·Linux/source/commit은 아직 미완료이며, 기존6시간 budget stop이나 이번 작은 결과로 대체하지 않는다.

## 원래56조건의 실제 최종 판독과 작은 검증 마감 (2026-11-19)

위 실행은 actual owned root exit0/job0으로 끝났고, [강화 gates R2 판독](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/gates-readback-r2.json)도 actualexit0이다. SHA256은 `b1e1d16f0eba6f15749c10f21d0aaccc606d9c83022772a784ca1dc2ab63d50f`다. 원래 **정상9·도달19·안전성 의도 오류26·시간 속성 의도 오류2**를 빠짐없이 대조했다. 예상12/13은 지정 invariant 또는 최종 temporal counterexample이며 runtime 실패를 통과로 바꾼 것이 아니다. 단계별 정확한 argv/expected exit/원인·held PID/생성/종료·source/class 전후 관찰·모든 resource/UTC·2GiB ledger·raw inventory의 실제 바이트가 일치했다. 독립 판독 전후 전체 raw hash도 같았다.

이56단계의 부모 실측 시간은 **1,110.4528671초**다. 단계별 Java OS peak 중 최대 RSS는 **1,079,541,760B**, private commit은 **1,088,237,568B**다. 원래2GiB 작은 검사 정책 안의 결과이며 전체 모델 최소 RAM이나 이전6시간 실행과의 절감률이 아니다. 실제 재조회는0회였으며 합법적 재조회 지원의 focused test와 구분한다. 선행 parity 새5회·조건부 stock5회 재사용과 합쳐 **새 actual 실행61개**의 작은 범위를 확인했다. 원래 전체 shipped/direct5 완료로 합산하지 않는다.

[최종 작은 범위 봉인](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/verification.json) SHA256 `9169be28e2a9c609584353c7d184d4c096d466116c77942914abff79b20524f0`은 두 강화 R2·동일19class·28회귀 소스·profile 조건부 재사용을 연결하며 `full_conditions_completed=0`, `full_adoption=false`, `whole8_3_complete=false`, `minimum_ram=NOT_VERIFIED`를 유지한다. 최종 봉인 도구의 별도 Ruff F와 실제 실행도exit0이다.

비교에만 생성한 두 SQLite scratch는 검사 종료 뒤 정확한 절대경로·일반 파일 여부·크기/SHA를 확인해 제거했다. **1,136,787,456B(약1.06GiB)**의 임시 중복이며 기존/새 상태 dump4개와 native raw·소스·검증 영수증은 보존했다. [정확한 대상·보존 입력 hash·처리 결과](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_5eb308a4/comparison-scratch-cleanup.json)를 남겼다. 기존 백업이나 운영 데이터를 삭제한 작업이 아니다.

다음은 원래 candidate7을 보존한 별도 full revision이다. overlay 자격을 Q2/이 작은 결과에 결합하고 기존 profile의 JVM/sizing 자격과 분리한다. 새 계약·메모리 helper는 `rehash_contract`와 `rehash_memory_capture` 같은 별도 모듈명으로 분리해 원래 Q2 absolute import의 cache 충돌을 막는다. 원래87600초 owned 경로·8GiB 정책·stable90초/3표본·원본 model/cfg·정확한 완료 조건을 유지한다. 새 revision의 도구/lifecycle/fixture·shipped36,202,260 및 direct5 두 singleton 각각66,449,979 이상·동일 BFS/final LTL·Linux/source/commit은 아직 남는다. 현재 U04/8.3·전체 목표active,Task26완료/1진행/18대기이며 운영 적용으로 확대하지 않는다.

## 새 full R2 실행기와 짧은 자격 검산 완료 (2026-11-19)

새 실행 코드는 `scripts/temperature-pair-verification/candidate_rehash_r2`의7파일이다. [동결 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_acaef9521076/contract.json) SHA256은 `f87d7e3a52fa80374cfeb3dc7bb70c62cada9eb961aa0310654d0535bf962bb9`다. 개선 overlay19class는 위 Q2·원래 작은61개·형식/source 근거와 결합하고 JVM/sizing 자격은 기존 profile로 구분했다. 원래 candidate7·처음 rehash7·실행 raw는 변경하지 않았다. 전체 파일 SHA 계산은1MiB streaming을 사용하고 stage/index 전체 inventory와 최초 root/closure hash를 최종 읽은 바이트에 대조한다.

첫 rehash 계약 `b3c81a24d69e0090dcf6800fd94a43525a3be3435e4504835dc2a89c79b84928`의 actual fixture는 모델0으로 끝났으나, `--contract C:/...`와 판독기가 기대한 `C:\...`의 표기 차이 때문에 독립 판독exit1로 거부됐다. [실패 원문](C:/Users/user/Desktop/SmartFactory/FULLREHASH_20261119_9d4c7e11/fixture-readback.stderr.log)을 보존했고, 이를 통과로 바꾸거나 같은 work를 재실행하지 않았다. 첫 reader의 마지막 consumer hash가 시간 검사 뒤였던 좁은 경계도 독립 검토에서 확인했다. 별도 R2는 기존 `Get-RunPath` 결과를 실제 child CLI에도 사용하고, consumer hash I/O 이후 최종1800초 경계를 검사한다. 전후 raw 검산을 유지한다.

[R2 도구 기록](C:/Users/user/Desktop/SmartFactory/FULLREHASH_R2_20261119_da29088b/checks/tests-r1/result.json)은 **52시험·0fail/error/skip·exit0**이며7소스 전후/snapshot hash가 같다. 새 마지막 hash 시간 초과 회귀와 실행된 두 이전 revision 보존을 포함한다. native PS5.1 x64 helper9개·parser, Python7파일/준비 driver의 Ruff F도exit0이다. 처음 revision의49회귀·추가 reader4회귀는 별도 범위이며52개에 합산하지 않는다. 읽기/CLI 변경의 위험은 증거 오거절·오수용·예산 범위이며 제품 큐/저장/CSV/Count/TTL 프로토콜은 바뀌지 않았다. 실제 실패·원문 기반 검산과 focused boundary로 확인하고 새 형식 모델은 추가하지 않았다. 기존 모델·cfg·16불변식·2시간속성·공정성·시간 예산은 유지했다.

새 lifecycle 실제5조건과 원래 ceiling87600/초과87601 거부를 확인했다. actual owned root/child 종료와 job0, abrupt-controller exit23 후 survivors0을 검산했다. [lifecycle 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_acaef9521076/lifecycle-readback.json) SHA256은 `721ed45356a7eebde8f2f1e312a1ed2e90125852ef32f4440f813e21aa83ae9e`이며22개 raw의 전후 hash를 대조했다. 이5조건은 제품의 실장비 시험이 아니다.

[새 fixture 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_acaef9521076/fixture-readback.json) SHA256 `ad01c83ffd892d6520ee5a862352731f7b486a281bd1ae6cd3a07a691b61769b`은 actual native root/reader exit0·job0, flags→sizing→direct1 순서, 실제 class origin·모든 resource/UTC·held identity/peak·ledger·phase/root inventory를 확인했다. controller 실측15.437초이며 모델은17,637generated/5,916distinct/queue0, final temporal11,832상태다. fixture Java peak RSS576,012,288B/private commit1,166,876,672B이고 재조회0회다. 원래 full JVM/8GiB 정책의 작은 자격 실행이며 전체 최소 RAM이나 전체 그래프 완료가 아니다. `full_conditions_completed=0`, `minimum_ram=NOT_VERIFIED`, source/commit 미평가를 유지한다.

실제 시작한 다음 action은 `IDXSHIP_f81df6bebe9c`의shipped-small3이다. 새 fixture SHA를 admission으로 사용하며 contract/현재32소스/원래 helper 및 qualification raw를 읽기 잠금으로 보호한다. stable90초/3표본은2.026초에 충족했고 원래 소유 controller를 생성했다. 새 OS 신원과 로그의 진행을 계속 확인한다. 이 action은36,202,260distinct와72,404,520final temporal 전체를 요구하며 원래21600초/8worker/FP17/seed를 유지한다. 부분 진행을 완료로 표시하지 않는다. 그 뒤 direct5의 원래 두 시간 의무와 Linux/source/실제commit 결합이 남고 U04/8.3·전체 목표active·Task26/1/18을 유지한다.

재현 명령은 아래와 같다. 아래 작업 폴더는 이미 사용 중이므로 **명령을 재실행하지 않는다**. 재실행이 필요하면 원래 입력·기준을 유지한 새 동결 계약과 빈 work를 준비한다.

```powershell
& 'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File 'C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/scripts/temperature-pair-verification/candidate_rehash_r2/invoke-rehash.ps1' -Mode Run -Action shipped -Contract 'C:/Users/user/Desktop/SmartFactory/IDXFULL_acaef9521076/contract.json' -ContractSha256 f87d7e3a52fa80374cfeb3dc7bb70c62cada9eb961aa0310654d0535bf962bb9 -RunDirectory 'C:/Users/user/Desktop/SmartFactory/IDXSHIP_f81df6bebe9c' -QualificationSha256 ad01c83ffd892d6520ee5a862352731f7b486a281bd1ae6cd3a07a691b61769b
```

## 새 full R2 후속 source adapter 준비 확인 (2026-11-19)

첫 전체 실행의 session38468과 Java39688/생성FILETIME134395104591010977을 실제로 재확인했다. **06:39:04** 마지막 progress는25,531,414generated/4,903,707distinct/queue1,089,506이며 실행은계속중이다. PID/생성/실제 HANDLE 관찰에서도 미종료다. 이 부분 수치는 완료나최소 RAM 근거가 아니며 같은 실행을 재시작하지 않았다.

대기 중 [별도 후속 adapter](../../scripts/temperature-rehash-postcheck/README.md)를 준비했다. [실제 Windows 도구/소스 봉인](C:/Users/user/Desktop/SmartFactory/POSTREHASH_20261119_fee7bc3f/verification.json) SHA256은 `77da3bc7e6f77334b563ea91ce9bd318ab96c7fb42d354447446398aa008e463`이다. 최종`checks/tests-r4`의 **64시험·0fail/error/skip·exit0**,2 Python 소스 전후/snapshot·전체 로그·기존 adapter3파일 보존을 검산했다. 명시2파일/준비driver·봉인helper의 Ruff F와diff 검사는exit0이다. 이전56/61/63개는 중첩한 준비 실행이며 합산하지 않는다.

기존 source/FD gate 실행 prefix를 AST 원문 추출·개행 정규화 후 문자 단위로 대조했다. 보호 source→원래binding→root FD→보호 source 순서, 최종 helper/reference/driver·FD 해시를 포함한120초와 별도1800초 사전/재봉인 조건을 유지했다. 실제 Windows fixture의 flags/sizing·전체 inventory·controller/원래 direct-parent·admission raw를 재사용했으며, 큰 조건으로 제출하면 거부했다. 새 인덱스 자격의10참조/6071raw 집합·같은19class·compile SHA 연결, 단계/index 누락·추가·탈출·중복 정규 경로, lifecycle/abandon-after, 잘못된root/순차수명·fixture 소실/다른work·원시 오류·gate시간 초과를 검사한다. `native_inputs`는 실제 두 큰 완료 영수증을 먼저 요구하므로, 아직 없는 완료를 준비 시험으로 대신할 수 없다.

독립 source 검토가 찾은 fixture 결합 공백도 보완했다. CLI의 admission SHA 문자열만 확인하지 않고, 실제`fixture-readback.json`의ad01… SHA·계약/work/collector/full0·모든raw·controller/inventory/lifecycle를 실행 전후 다시 확인한다. 실제 전체 그래프를 작은fixture로 축소하지 않았다. 새 schema는`sfl-rehash-original-source-postcheck-v1`이며 현재source/실제commit은 계속미평가다.

파싱 바이트 결합의 범위도 제한한다. 계약/qualification/controller/inventory/lifecycle JSON에는 consumed-byte SHA를 적용했으나 기존`raw_handoff`의 stage JSON/log는 고정 Windows reader 영수증과전후 전체 해시를 신뢰하는 기존 방식이다. 모든 소비 바이트의 직접SHA 보장으로 확대하지 않는다. 제품 큐/저장/CSV/Count/TTL/이력·실행 중인7소스·모델/cfg/형식 검증 속성은 변경하지 않았다. 이 변경의 위험은 증거의혼용/누락/오수용·오거절이며 기존 형식 근거를 보존하고 focused 음성·실제 보존자료 회귀와독립 읽기검토로 확인했다. 새 형식 모델은 추가하지 않았다.

**현재 실제 Linux gate 실행은0회**다. Windows 준비 CLI는 helper4개 읽기만 확인했고 현재 모델과병렬로WSL/관리자FD 검사를 실행하지 않았다. Linux 환경에서 새adapter의64회귀, 두 큰native완료 후 실제source/FD gate 및현재source/commit 결합은 남는다. 따라서 U04/8.3·전체 목표active·Task26완료/1진행/18대기와전체최소RAM 미검증을 유지한다.

## 개선 Java의 저장소 소스 보존·기존 제품 근거 재사용 확인 (2026-11-19)

전체 검증은 같은 session38468/Java39688로 계속 실행 중이다. WSL2 두 배포판은 stopped인 것을 조회했고, 현재 모델의 메모리 관찰과 별개 VM 부팅을 섞지 않도록 Linux 검사 시작은 보류했다. 이 대기는 blocker나모델 종료가 아니며 실제 세션과 PID/생성을 다시 확인한다.

현재 개선 Java는 실행 원본이 바탕화면에만 있었으므로 [별도 저장소 소스](../../scripts/temperature-pair-verification/index-storage-rehash/README.md)에 동일 바이트로 보존했다. [실제 복사·대조 근거](C:/Users/user/Desktop/SmartFactory/JAVASRC_20261119_31b7e736/verification.json) SHA256은 `380f9b2b2bf20bde575777814cb425d06bb72bb4a7b693c4704d1ed796de048f`, 저장소`source-pins.json` SHA256은 `921d610fb84fdee0a74f265ddb5bd94b82a2c379255b14ea5478f2ae6fb9bf9d`다. Q2 최종plan.input_pins의Java10/10과SHA가 일치한다. root9개 중 기존과동일5·상이4이며 별도LargeRehashProbe1개를 포함한다. 실제컴파일 command3개도compile-readback의원문SHA와일치하고 NOTICE/MIT는그대로보존했다. 원래index-storage의모든기존파일과실행원본은변경하지않았다.

새디렉터리의nested `.gitattributes`만text/filter변환을끄고기존상위설정은보존했다. Git check-attr와nonwriting hash-object에서소스10개의raw/filtered blob OID가모두일치했다. 객체저장·index추가·commit이나Java/컴파일을실행하지않았으며, 동일입력보존을새위치의컴파일/새14조건실행/최종후보채택으로부르지않는다.

[현재제품소스·기존시험재사용검산](C:/Users/user/Desktop/SmartFactory/JAVASRC_20261119_31b7e736/source-reuse-preparation.json) SHA256은 `209b17105e40954cfbe159457b02bf71b2c2195544dfb8e67387bb138ac2fa52`다. full-pins의현재32/32와보존된native540의23/23·전후source JSON이같다. 실제540log의SHA·단일`Ran540/252.972s/OK`와exit0·F01시험명·당시commandSHA,현재F01실제파일SHA`bab8f613…dec4b4`를재검산했다. 보호3파일과stash6도같다. **새backend시험을실행한것이아니며540을추가통과수로합산하지않는다.** 같은바이트의그범위만재사용하고전체health/설치본의근거로확대하지않는다. 두보존helper의명시Ruff F와실제실행은exit0이다.

현재온도소스와모델의연결도새모델을발명하지않고기존근거를재사용한다. core5파일은원래SHA이고, 과거recorder`c93…`/driver`ac462…`는현재`dd02…`/`6c5c…`와명시온도specialization=1의ASTprojection·driver199 unchanged/13changed·공유lifecycle검토로연결된다. 기존R5projection의model/matrix/mutations3pin은현재저장소와같지만matrix/mutations가current32/full-pins.files에들어있다는뜻은아니다. 파이썬전체의미/컴파일러동등성·실제시간SLO·crash durability나영구metadata거부에서의drain을증명하지않으며원래가정을유지한다.

최종8.3의남은순서는 **현재shipped완료/독립reader→direct5두singleton순차완료/독립reader→active Java0뒤Linux64회귀와원래source/FD gate→현재source/모델/projection/실제run의최종index·commit결합**이다. 실제commit없는기존base_commit이나`CURRENT_BINDING_PENDING`을최종결합으로올리지않는다. 보호AGENTS/사용자속성·TaskMaster원본/감사원본/stash를포괄git add 대상으로삼지않는다. 전체health·패키징/VM·master/push는U08/U09에남겨현재8.3으로앞당기지않는다. U04/8.3·전체목표active와Task26/1/18·최소RAM미검증을유지한다.

## 대시보드 현재 화면·소스 연결 확인 (2026-11-19)

대시보드의 별도 미커밋5파일을 backend540 근거로 포함하지 않고, 자체 검증 범위를 대조했다. 기존 `DASH_POST_20261118_51a0e763/checks.json`과 source/snapshot4개·실제 HTTP12개 로그/exit0가 현재 파일과 일치하여 그 HTTP 결과를 재사용했다. 새 HTTP12회귀를 실행하거나 두 번 합산하지 않았다. 현재 HTML을 포함한5파일의 전후 해시와 snapshot을 기록하고 기존 실제 브라우저 검사만 한 번 실행했다.

[현재 화면 확인 근거](C:/Users/user/Desktop/SmartFactory/DASH_CURRENT_20261119_2daf92b8/verification.json)의 SHA256은 `f693a99f70592515382d8470b7f59e032a0023ae9c1925f9e3038268fb8bd1af`이며 실제 UI exit0이다. `node scripts/taskmaster-dashboard/browser-check.cjs`로 desktop1540px/mobile390px·자동 갱신·검색/필터/상세·503 후 복구·긴 경로 줄바꿈·외부 페이지 요청/콘솔 오류0·Task Master 원본 불변을 확인했다. 실제 localhost8766의 HTML도 체크한 `index.html`과 byte SHA가 같고 API의 Task Master SHA/집계도 일치했다. [데스크톱 캡처](C:/Users/user/Desktop/SmartFactory/TASKDASH_QA_ZaM8Af/desktop-final.png)와 [모바일 캡처](C:/Users/user/Desktop/SmartFactory/TASKDASH_QA_ZaM8Af/mobile.png)를 직접 읽기 확인했다. 진단용 headless browser와 임시 로컬 서버는 검사 종료 후 닫혔다.

이 화면 검사의 PASS는 제품 또는 모델의 PASS가 아니다. 현재 최신 연결 JSON은 소스 보존 기록이어서 일반 회귀 영수증 parser의 범위 밖이며, 범위 검증 카드는 `unconfirmed`를 유지한다. 이를 native/모델 통과로 올리지 않았다. Task26완료/1진행/18대기·8.3진행도 그대로다. 불필요한 parser 확대나 제품/모델/운영 설정 변경 없이 현재 화면의 연결·원본·별도 소스 검증 범위만 확인했다. UI 코드가 바뀌지 않은 문서 ‘다음 작업’ 설명은 읽기 쉽게 정리했다. 실제 모델 세션38468/Java39688은 계속 관찰한다.

## 첫 전체 조건의 탐색 완료·최종 시간 속성 검사 진행 (2026-11-19)

**09:51:38 KST**에 같은 `shipped-small3` 실행의 [원시 로그](C:/Users/user/Desktop/SmartFactory/IDXSHIP_f81df6bebe9c/shipped-small3/stdout-stderr.log)에서 generated **208,479,495**·distinct **36,202,260**·queue **0**을 확인했다. 같은 조건의 원래 완료 기록과 탐색 수가 일치한다. 이어 두 시간 속성의 전체 그래프 **72,404,520상태** 최종 검사가 시작됐다. 이 값은 두 검사 분기의 합이며 고유 모델 상태가 새로 두 배 생겼다는 뜻은 아니다.

09:52:38 KST의 실제 HANDLE 관찰에서도 Java39688/생성 FILETIME134395104591010977은 미종료였다. session38468도 계속 살아 있다. 따라서 이번 확인은 **탐색 완료와 최종 검사 시작**의 근거이며, 최종 시간 속성 통과·정상 종료·전체 실행 통과 또는 최소 RAM 확정의 근거가 아니다. 실행 중인 원시 로그는 계속 기록되므로 이 시점의 부분 파일을 최종 봉인으로 취급하지 않는다.

남은 순서는 같은 실행의 최종 검사/실제 종료/독립 reader, direct5 두 원래 시간 속성의 순차 전체 검사, Java 종료 후 Linux64회귀·원래 source/FD gate, 현재 소스와 실제 commit의 최종 결합이다. 계약 `f87d7e3a52fa80374cfeb3dc7bb70c62cada9eb961aa0310654d0535bf962bb9`와 원래 모델·입력·속성·한도는 유지했다. U04/8.3·전체 목표active·Task26완료/1진행/18대기·전체 최소 RAM 미검증을 유지한다.

## PC 전원 종료로 최종 검사 중단·동일 기준의 새 실행 준비 (2026-11-19)

도구 연결이 다시 열린 뒤 원래 Java39688과 세션38468이 없음을 확인했다. System/User32 1074에는 **09:57:16 KST 전원 끄기 요청**, EventLog 6006에는 **09:57:33 서비스 종료**가 남았고, 현재 OS의 다음 부팅은 **12:56:49 KST**다. 마지막 메모리 ledger도09:57:21에 끝난다. 따라서 앞선 전체 탐색과 최종 검사 시작은 보존하지만, 이 실행의 정상 종료나 최종 속성 통과로 사용할 수 없다. 실제 model/controller exit와 최종 OS peak는 기록이 없어 `NOT_VERIFIED`다.

[중단 기록의 별도 판독](C:/Users/user/Desktop/SmartFactory/IDXINT_20261119_2a20004f/interruption-readback.json) SHA256은 `438998c646e16d2c1f76db2b04ddd7204737e775a3543356979710d7885575e7`이다. 원시 log·신원·계약·22,301개 ledger 표본·System 이벤트·현재7소스의 SHA를 대조하고 actual reader exit0과 별도 SHA 재확인을 마쳤다. `candidate-result.json`과 `outer-owned-job-result.json`은 없고, 최종 temporal 완료 문구도 없다. 표본에서 관찰된 peak RSS3,756,093,440B/private4,138,422,272B는 중단 전 관찰이며 전체 완주 또는 최소 RAM 근거가 아니다. 첫 판독의 CRLF 정규식 오류와 원본 helper는 보존하고 R2에서 같은 원시 바이트 SHA를 유지한 채 줄바꿈 파싱만 수정했다.

checkpoint는 최종 시간 속성의 연속성을 입증하지 못하므로 재개에 사용하지 않는다. 원래 부분 폴더와 자료를 유지하고 새 계약 `IDXFULL_9c25a539a77c/contract.json`(SHA256 `4d9b94203a4607c735b7daa6cc575c6b908efc2484b4bd1050f61adc5b1068df`)을 준비했다. 새 fixture는 `IDXCFX_a499f96e3723`, shipped는 `IDXSHIP_f81253c2285e`, direct5 두 속성은 `IDXDIRECT_737811364a67`, 새 lifecycle은 `TPAIR_LIFE_373e5744690b`다. 같은7소스의 기존52회귀·원래19class/모델/cfg/속성/한도를 해시로 다시 연결했으며, 동일52시험을 새로 실행하거나 과거 결과에 더하지 않았다. 새 lifecycle과 fixture의 실제 검산을 마쳐야 새 전체 실행을 시작할 수 있다.

전체 완료 조건0·최소 RAM 미검증·U04/8.3 진행을 유지한다. 후속 source/FD adapter도 새 계약과 실제 fixture 영수증에 다시 고정한 별도 revision이 필요하다. 기존 adapter와 원시 증거를 수정하지 않는다. 재부팅으로 종료된 개발용 대시보드 서버만 기존8766 포트에서 복구했으며 서버/VM/설치/운영 설정·Git index/commit은 변경하지 않았다.

## 새 전체 검증 재개·후속 검산 도구66조건 확인 (2026-11-19)

새 계약은 `IDXFULL_9c25a539a77c/contract.json`, SHA256 `4d9b94203a4607c735b7daa6cc575c6b908efc2484b4bd1050f61adc5b1068df`다. 실행된 검증기7소스와 기존52회귀의 전후/snapshot SHA가 같아 그 도구 근거를 재사용했다. 새로운52회귀나 기존61모델을 다시 실행한 것으로 합산하지 않는다. 같은19class·모델/cfg·16불변식·2시간 속성·공정성·8GiB/시간/여유 공간 보호 기준을 유지했다.

- 새 lifecycle `TPAIR_LIFE_373e5744690b`: 실제5조건·exit0·잔류0, 원시22파일의 독립 검산exit0. [독립 기록](C:/Users/user/Desktop/SmartFactory/IDXFULL_9c25a539a77c/lifecycle-readback.json) SHA256 `9de8e29e4648443d27df283bd9ad2a999d79a880eb26641da1a5d72f7f4b771a`.
- 새 fixture `IDXCFX_a499f96e3723`: actual root/reader exit0, generated17,637·distinct5,916·queue0·최종 시간 속성11,832상태·최종 소유 잔류0. [실제 영수증](C:/Users/user/Desktop/SmartFactory/IDXFULL_9c25a539a77c/fixture-readback.json) SHA256 `4c3349ec8f7cd15296a065feed6dc85775ab9cff661740675ef72ce22c420785`.
- 새 shipped `IDXSHIP_f81253c2285e`: **13:23:57 KST**에 모델을 시작했다. session82296·Java31080·생성 FILETIME134395358368873477을 실제 HANDLE과 대조했다. [13:32:29의 한정 실행 관찰](C:/Users/user/Desktop/SmartFactory/IDXFULL_9c25a539a77c/live-start-r1.json)은 실행 중이라는 근거이며 완료나 최소 RAM 근거가 아니다. 앞선 프로세스의 소실과 전원 종료를 확인한 뒤 새 빈 경로를 사용했고 checkpoint 복구·자동 retry는 없다.
- 후속 direct5 두 시간 의무의 새 경로는 `IDXDIRECT_737811364a67`이며 아직 시작하지 않았다.

이번 독립 검산 보조 R1의 CRLF 파싱 오류와 비정상 종료 기대값 오류도 각각 원문/실패 기록을 보존했다. 별도 R2에서 CRLF를 파싱할 때만 정규화하고, 고정 wrapper에 명시된 normal0/nonzero23/deadline1/descendant17을 대조했다. 원래 종료·정리 시험이나 fixture를 그 보조 오류 때문에 다시 실행하지 않았다. 원래 모델/collector7소스는 변경하지 않았다.

[새 Linux 사후 검산 R2](../../scripts/temperature-rehash-postcheck-r2/README.md)는 기존 adapter를 보존한 별도 소스다. 실행 모듈의 변경은 위 새 계약과 실제 fixture의 고정 SHA 두 값뿐이다. 기존64조건을 새 실제 fixture로 검사하고 이전 계약·이전 fixture 바이트 혼입 거부2조건을 추가해 **Windows66조건·0fail/error/skip·exit0**을 확인했다. 명시 파일 Ruff F·준비 CLI도exit0이다. 준비 CLI는 기존 helper4개 해시만 읽었으며 실제 Linux gate는 실행하지 않았다.

[새 도구 봉인 기록](C:/Users/user/Desktop/SmartFactory/POSTREHASH_R2_20261119_a3d528b6/verification.json) SHA256은 `13deb4a88e74e208979f55df47b80f49ad4a167be527badff9a6b133ca9abb5b`다. 소스 전후/시험 사본·로그 SHA·기존 adapter3파일 불변·원래 Linux 검사 prefix/순서/120초 및 사전/재봉인1800초를 대조했다. 새 폴더의 좁은 byte 보존 속성에서 두 Python 파일의 raw/filtered Git OID가 일치하며 Git 객체/index/commit을 쓰지 않았다. JSON 소비 바이트와 기존 raw_handoff 전후 해시 신뢰의 한계를 확대하지 않는다. 위험은 증거 혼입/오수용이므로 기존 형식 근거를 유지하고 위 음성 회귀로 확인했다. 제품 큐·영속 저장·Count/TTL·커서·종료 프로토콜의 새 변경이나 새 형식 모델은 없다.

[재개 경로·해시·실제 실행 명령과 남은 관문](C:/Users/user/Desktop/SmartFactory/IDXFULL_9c25a539a77c/restart-readiness.json)의 SHA256은 `a3cf92e90e42d08b432b95e45eb3e73541354f6dd1b1f37d80dfb22369098fc6`이며 연결6기록을 별도로 다시 검산했다. 현재 shipped 종료/독립 reader→두 direct5 순차 전체 검사/reader→Java 종료 후 Linux66회귀·원래 source/FD gate→현재 소스·모델/projection·실제 commit 결합이 남는다. 전체 완료 조건0·최소 RAM 미검증·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active를 유지한다.

## PC 전체 RAM 보호선 중단·실패와 후속 관찰 검산 (2026-11-19)

13:23:57 KST에 시작한`IDXSHIP_f81253c2285e`는14:38:33에 PC 전체 사용 가능 RAM이2,777,194,496B로3GiB 보호선 아래가 되어 중단됐다. 실제 Java/controller exit1이며 마지막 generated84,735,875·distinct15,499,522·queue2,013,111이다. 고정21600초의 시간 예산 중단이나 모델 반례가 확인된 결과로 해석하지 않는다. 전체 탐색·최종 시간 속성 완료가 없어 모델 판정은`NOT_VERIFIED`다.

[실패-only 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFLOOR_20261119_36ab3c9e/floor-stop-readback.json) SHA256은 `5005bddf463894315ae75e51d712ae71ed2b5340540cb69f3afd5e5f0c9c05b2`다. 실제 reader exit0·Ruff F exit0·별도 PowerShell SHA 검산으로8,441자원 표본과8,440개 memory ledger·선택 근거16,896개의 전후 바이트, 원래 PID/생성/종료와 job 잔류0, 전후 소스/class 결합을 확인했다. 종료된 Java의 원래 HANDLE 최대 실제 RAM은3,741,888,512B, 최대 private commit은4,110,753,792B다. 종료 직전 자원 표본의 host 가용량은 위2,777,194,496B이며 system commit 여유는73,454,915,584B다. 성공 종료의 resource coverage·graph/checkpoint 전체 inventory와 전체 최소 RAM은 미검증이다.

사용자는 같은 시각 VoiceStudio 음성 생성 후 종료했다고 보고했다. 직전 약23초 동안 host 가용 RAM이11,338,448,896→2,777,194,496B, system commit이32,982,847,488→52,064,636,928B로 변했다. 당시 프로세스별 자료가 없어 VoiceStudio 인과관계는`PLAUSIBLE_NOT_VERIFIED`로 보존한다. 이 시각의 System Resource-Exhaustion-Detector2004 이벤트는 조회되지 않았다. 이벤트 부재를 메모리 급증 부정의 근거로 쓰지 않는다.

별도의 읽기 전용`observe-host.py`를300초/2.5초 주기로 실제 실행해120표본·exit0을 확인하고`read-host.py`로 원시 JSONL·소스 SHA·시간/순번·결과를 검산했다. [후속 관찰 판독](C:/Users/user/Desktop/SmartFactory/IDXFLOOR_20261119_36ab3c9e/host-observer-readback.json) SHA256은 `3308a2eb8a260243036e0dc3ceef92869cc358bb9820445e86afabc37a52fbf2`다. 관찰 기간의 host 가용 RAM 최솟값은18,647,969,792B이며 각 표본 사이 같은 프로세스의256MiB 이상 private 증가가 기록되지 않았다. 185회의 프로세스 종료/접근 거부와 비원자적 읽기 한계를 보존했으며, 과거 급증의 원인을 소급 확정하지 않는다. 다른 앱을 닫거나 설정을 변경하지 않았다.

[원시 자료·세 도구·사용자 보고의 봉인](C:/Users/user/Desktop/SmartFactory/IDXFLOOR_20261119_36ab3c9e/verification.json) SHA256은 `91b777bdd0b07944270da409c66b7c3965ea38b306df20580f0e7cb89469c61c`다. 변경은 읽기 전용 진단과 문서이며 제품 큐·영속성·Count/TTL·커서·종료 프로토콜을 바꾸지 않아 새 형식 모델은 추가하지 않았다. 원래7소스/모델/속성/한도와 모든 이전 실패·checkpoint를 유지한다. 다음은 프로세스별 관찰을 장시간 소유 실행과 연결하는 절차를 준비·검사하고 새 계약/빈 경로로 같은 전체 검증을 진행하는 것이다. 현재 원래 실행은 종료됐고 새 전체 실행은 시작하지 않았다. shipped/full direct5·새 계약의 Linux source/FD 검사·현재 source/실제 commit 결합과U04/8.3·전체 목표·전체 최소 RAM은 여전히 미완료다.

## 읽기 전용 RAM 관찰 자격·새 준비 단계에서 모델 미생성 확인 (2026-11-19)

[관찰 도구](../../scripts/host-memory-observation/README.md)는 원래 PowerShell의 HANDLE/정확한 생성 FILETIME을 유지하고5초(가용 RAM8GiB 아래1초)마다 메모리 메타데이터를 기록한다. 최대90,000초/128MiB와 기존 결과 보존을 지키며, 다른 앱이나 모델을 종료하지 않는다. 원래 명령의 종료 코드와 관찰 결과를 구분한다. 첫12시험 중 Python 실행기 PID와 실제 Python PID를 같은 것으로 본1fail/exit1·그 소스를 보존했다. 보완한 최종12시험·0skip·exit0 및 실제 native PowerShell 원래 exit0/23 두 조건을 확인했다. 자격 기록 SHA256 `9aa14a990710a988ee42e02fa1badfb4dfa8e1de1d39af4ac414dfd9791f7a80`이며 실제 부모/관찰기 종료와 PID 재사용·잘못된 source·기존 파일·시간/크기 cap을 확인했다. 새 제품 프로토콜이나 TLA 모델을 바꾸지 않아 추가 형식 모델 대신 실제 Windows HANDLE 경계 검사를 적용했다.

새 계약은 `IDXFULL_71bfa583a3b6/contract.json`, SHA256 `809c8f764a2a22dd2cb4af352ecc2f7e4530a3e8af6552ffe896378aca07af75`다. 같은7실행 소스의52회귀를 재사용했다. 새 `TPAIR_LIFE_f29b31c649cb`의5조건/22원시 파일을 실제 확인했고 lifecycle reader exit0·SHA256 `f39076e2f7dd29e5cfe3f4f7c6256b07c0ed66facc25753079bc6310028af64e`다. 새 `IDXCFX_21933e355661`은 generated17,637/distinct5,916/queue0·최종 temporal11,832·actual root/reader exit0·소유 잔류0이며 실제 fixture 영수증 SHA256은 `f2b7bc4736cdea6987a69174fd4d9417eb81b8859f9f1d5c7fd0fba7d3b63eb2`다.

[후속 검산 R3](../../scripts/temperature-rehash-postcheck-r3/README.md)는 R2를 보존하고 실행 모듈의 계약/fixture 두 SHA만 교체했다. Windows66조건·0fail/error/skip·exit0, Ruff F와준비 CLI exit0을 확인했다. SHA256 `ab9aa54f37e1e173bdaa09d6fd18ef22c567f312753ed94360f10d5c517da8ed`의 봉인 기록이 실제 전후 소스/사본/전체 로그 및 두 값 역치환 byte 일치를 연결한다. 원래 Linux source/FD 검사 순서·120초·사전/재봉인1800초와 JSON/raw_handoff의 신뢰 한계는 유지한다. 실제 Linux gate는 실행하지 않았다.

관찰 연결의 준비 기록은 `HMONRUN_20261119_117f348e/readiness.json`, SHA256 `ba5c70a93ad8e54ab8536b08254e09b18101ae0f386fb61a3044eb13374049d0`다. 현재 shipped 대상 `IDXSHIP_5aacdd398142`는 원래90초 준비 판정에서3개 연속 RAM 표본을 얻지 못해 `HEADROOM_NOT_VERIFIED_NO_CHILD`로 종료됐다. wrapper 실제 native exit1, 관찰기/실행기 exit0·17개 비원자적 표본이며 Java/원래 Python controller·flags/sizing/model은 생성하지 않았다. 관찰 표본 가용 RAM은10,996,609,024–11,575,205,888B였다. [독립 시작 거절 판독](C:/Users/user/Desktop/SmartFactory/HMONRUN_20261119_117f348e/startup-readback.json) SHA256 `2aa346121eb81f82de5736a0e2708a06594985b1cdc5fd277bf7cf6726757f49`, reader/Ruff F exit0으로 기록했다. 해당 폴더나17표본·종료 결과를 삭제하거나 원래 경로를 비워 재실행하지 않는다.

현재8GiB 프로세스 상한에 대한 시작 기준은12.5625GiB다. 과거74분 중단 실행의 최종 Java peak RSS3.49GiB/private3.83GiB는 해당 부분 범위의 관찰이고 전체 최소 RAM은 아니다. 더 낮은 프로세스 상한의 후보를 검토하되, 3GiB host/runtime 여유와 원래 전체 모델·모든 속성·시간 예산·FP/JVM 설정을 유지하고 후보 초과도 미완료로 남긴다. 전수 탐색을 작은 모델이나 부분 결과로 대체하지 않는다. 동시에 조회한 MCP/업무 프로세스의 사용 여부는 확정하지 않아 임의 종료하지 않았다. 현재 전체 모델은 실행 중이 아니며, 전체 조건0·최소 RAM 미검증·U04/8.3/전체 목표active·Task26/1/18을 유지한다.


## 5.5GiB 자원 후보 검산·프로세스별 관찰을 연결한 전체 실행 (2026-11-19)

기존8GiB 허용 상한의 준비 조건은12.5625GiB였고 직전 시도는 Java 생성 전에 거절됐다. 별도 `candidate_rehash_r3`에서 RSS와 private commit 상한을 각각5.5GiB로 더 엄격히 제한했다. 같은 준비 여유를 적용해 시작 조건을10.0625GiB, 제어 본체10GiB, Java 직전9GiB로 정했다. **3GiB runtime 물리 RAM·시스템 commit 보호선은 그대로**다. 상한 조정 자체를 실제 사용량 감소나 실측 최소 RAM 확정으로 해석하지 않는다.

기존 R2 실행 소스는 보존했다. 변경은 계약의 자원5값·reader 상한4곳·PowerShell 시작값뿐이며 실행/prepare/memory capture3파일은 바이트가 동일하다. 원래 전체 모델·16불변식·2시간 속성·공정성·JVM/FP·worker·시간 예산·완료 판정·소유/정리 절차를 줄이지 않았다. 원래52조건에8개 경계를 추가한 실제60시험은 RED8fail/exit1을 보존한 뒤 GREEN60·0fail/error/skip·exit0이다. [후보 도구 검산](C:/Users/user/Desktop/SmartFactory/LOWCAP_20261119_73ae9421/verification.json) SHA256은 `4f14831a90ef1f2a1fe43c1a94dec4c3f145a2e339a943996320582355257622`다. 이는 도구 범위이며 큰 모델 완료 근거가 아니다.

- 새 계약: `IDXFULL_4360e49b3070/contract.json`, SHA256 `d31532c23164753b6282ae12a8d6a849f7440d65be6126f0c75c94f2bbb8e35b`.
- 새 native lifecycle: 실제5조건·잔류0·root/독립 reader exit0. [판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_4360e49b3070/lifecycle-readback.json) SHA256 `813163c8f00b13b58023aaafef0d57327c2ab3f7f1f64f6cfe8679c78f8de73c`.
- 새 작은 모델: generated17,637·distinct5,916·queue0, 최종 시간 속성11,832상태와 정상 종료를 확인했다. root/독립 reader exit0. [판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_4360e49b3070/fixture-readback.json) SHA256 `2f415cd50d9b9bd2ad07a263ba829e31a7354b075e0aa23e2fce8f159ecd6e3a`.
- 별도 후속 검산 R4: 새 계약/collector/fixture와 상한을 연결했다. 상한 정확히 일치/1바이트 초과를 포함한69조건에서 초과 거부2fail의 RED와 GREEN69·0fail/error/skip·exit0을 보존했다. Ruff F·준비 CLI exit0. [도구 봉인](C:/Users/user/Desktop/SmartFactory/POSTLOW_20261119_572ba8e6/verification.json) SHA256 `8dcbb5a5c67d3c94ba127b3cd75ff908b9131f7201fd9c62e134ff6e4e2ea5af`. 원래 Linux 검사 순서·120초·별도 증거 검사 전후1800초는 동일하며 실제 Linux gate는 아직0회다.

관찰기를 연결한 실제 전체 `shipped-small3`는 **16:07:39 KST**에 시작했다. session9946·Java48020·생성 FILETIME134395456590102258을 실제 HANDLE/원시 신원과 대조했다. 시작3개 연속 표본은 새 조건을 충족했으며, 16:08:43의 원시 기록은 generated1,969,957·distinct403,004·queue139,327이다. [자격·실제 시작의 별도 판독](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/start-readback.json) SHA256은 `44a85d08da5380132d04e4e7363f264f65e9df09c774bbe8532534a6787be939`다. 이 문장의 실행 상태는 해당 관찰 시점이며 영구적인 현재 상태나 완료 근거가 아니다.

실제 실행 명령은 아래와 같다. 이미 사용 중인 폴더이므로 재실행하지 않는다.

```powershell
& 'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File 'C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/run-observed.ps1' -Action shipped
```

위험은 자원 계약 혼입·상한 오수용과 시작 조건 불일치다. 비교 경계와 실제 소유/종료 시험을 추가했고, 전체 형식 모델은 필수로 유지한다. 제품 큐·저장·Count/TTL·커서 프로토콜은 바꾸지 않아 새 형식 모델을 추가하지 않았다. 프로세스별 관찰기는 기존 자격의 동일5소스이며 메타데이터만 읽고 다른 앱을 종료하지 않는다. 사용자의 VoiceStudio 실행 보고는 기존 실패와 시점이 겹친다는 범위로 보존하며 인과관계를 확정하지 않는다.

남은 순서는 **같은 shipped의 전체 탐색36,202,260·최종 시간 속성72,404,520·실제 정상 종료와 R3 독립 reader → 원래 direct5 두 의무의 순차 전체 검사/reader → Java0 확인 후 Linux R4의69회귀·원래 source/FD gate → 현재 source/모델/projection·실제 commit 결합**이다. 프로세스 상한을 넘거나 자원 보호선에 걸리면 미완료로 남긴다. 작은 모델이나 부분 탐색을 전체 통과로 올리지 않는다. 전체 조건0·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active·최소 RAM 미검증을 유지한다.


**8.3 최종 커밋 입력의 읽기 전용 사전 대조:** 같은 Java48020을 실제 HANDLE로 재확인한 뒤, 현재 native32소스와 실행기/후속 검산/관찰기/개선 Java의 저장소 입력을102개로 목록화했다. [읽기 전용 목록](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/commit-input-readiness.json) SHA256은 `a16b977e55693fbcfa5f09f5e8e8980e008ce671384c4bfde2b237a2d152e3a9`다. 보호 대상 AGENTS·사용자 루트 속성·Task Master 원본·감사 원본4개는 커밋 후보에서 제외한다. Git 객체/index/commit을 쓰지 않았으며 HEAD·index·stash와 선택된 원시 파일의 전후 불변을 확인했다. 실제 reader와 명시 Ruff F는exit0이다.

현재 worktree 속성으로 Git blob을 계산하면8개가 원시 바이트와 달랐다. [줄바꿈의 별도 대조](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/line-ending-review.json) SHA256 `7fba04a35559d12ff3d5eb908e0edf7670d68eece1e75874ae13349e268ab6f6`에서8개 모두 CRLF→LF와 정확히 일치했다. 이는 현재 속성에서의 바이트 계산이며 동작 동등성이나 향후 commit의 속성/실제 blob 결합을 증명하지 않는다. 원래 전체 검사와 Linux 관문을 마친 뒤 보호된 사용자 파일을 변경하지 않는 범위에서 정확한 원본 바이트 보존·실제 index/commit 대조를 수행한다. 과거 `bind-csv-commit-r1.py`는 이전 CSV 일부와 루트 속성을 함께 stage하므로 실행하지 않았다. 이번 목록은 전체 저장소 변경 목록이나 최종8.3 commit 완료가 아니다. 실행 중 소스·검사 조건·Task 상태는 변경하지 않았다.


**격리 Git에서 원본 바이트 보존 규칙 확인:** 기존 원본98개와 추가 Lean 입력6개를 별도 fixture에 복사하고, 현재 사용자 루트 규칙 대신 기준 commit의 루트 규칙과 `core.autocrlf=true`를 사용했다. 기본 규칙에서 index8개·새 작업본 추출63개의 바이트 차이를 실제로 재현했다. backend 선택 경로·검증 소스 폴더·두 TLA 모델과 세 Lean 입력 그룹에 한정한 별도 정책4개로 재검사해 **index104/104·추출104/104·정책4/4의 원본 SHA 일치**를 확인했다. 실제 fixture Git 명령219개의 모든 exit0, 별도 읽기 검산exit0·명시 Ruff F exit0이다.

[원시 fixture 결과](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/byte-policy-fixture-readback.json) SHA256은 `4e3630142748008ca6ba27b9cb9bfe25e0f6b9dc01f249ed22df132edd9b52d3`이며 [준비한 정책·명령·적용 순서](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/byte-policy-review.md)를 따른다. 실제 프로젝트의 네 정책 경로는 아직 없고 실제 HEAD/index/stash와 입력·사용자 보호4파일을 변경하지 않았다. Git 객체/index 생성은 격리 fixture에만 해당한다. 이 결과는 바이트 보존 준비이며 실제 최종 commit 결합·제품 동작 또는 형식 모델 통과로 확대하지 않는다. 모델·큐·저장·종료·Count/TTL·커서 프로토콜은 그대로여서 새 형식 모델을 추가하지 않았다. 원래 전체 모델/소유 종료/후속 관문을 유지하며 실제 적용과 최종 결합은 그 뒤에 검산한다.


## 첫 기준 모델 전체 탐색 완료·최종 시간 속성 검사 진행 (2026-11-19)

같은 `IDXSHIP_addbef7d3f49` 실행의 원시 로그에서 **19:25:23 KST**에 generated208,479,495·distinct36,202,260·queue0을 확인했다. 이어 두 시간 속성 분기의 합인72,404,520상태 최종 검사가 시작됐다. 이는 고유 모델 상태가 두 배로 증가했다는 의미가 아니다. session9946과 Java48020/생성 FILETIME134395456590102258을 실제 HANDLE로 계속 대조했으며, 전체 탐색 완료를 최종 모델 통과나 정상 종료로 처리하지 않는다. 기준 모델의 원시 로그는 계속 기록 중이고 최종 봉인 전이다.

최종 검사에서 메모리가 증가했다. 20:16:45 KST의 추가 관찰은 현재 RSS4,050,624,512B·private commit5,194,002,432B다. 각5.5GiB 허용 상한과 runtime3GiB 보호선은 그대로이며, 이 순간 값은 전체 실행의 최종 OS peak나 최소 요구 RAM이 아니다. 원래 모델/cfg·16불변식·2시간 속성·공정성·JVM/FP/worker·시간 예산을 변경하지 않았다.

[짧은 CPU·프로세스 I/O 관찰](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/scc-activity-r1.json) SHA256은 `d87f71d3bea79fbb459799629cc822db7f2a234f18369e4c6d4ae80197b1b42a`다. 같은 PID/생성 시각과 실제 HANDLE을 확인한5.124초 구간에서 CPU 누적시간2.53125초·프로세스 읽기1,014,854,324B·쓰기6,995,968B가 증가했다. 실제 PowerShell 관찰은exit0이다. 프로세스가 해당 짧은 구간에 계산/I/O를 수행했다는 근거이며, 캐시를 포함할 수 있는 프로세스 I/O 카운터를 물리 디스크 처리량이나 전체 성능 벤치마크로 해석하지 않는다. 완료 비율·검사 통과도 아니다.

[읽기 경로의 코드 대조](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/io-path-review.json) SHA256은 `d2fa652a400c4e834bbb727b5b88b5fce2b0d6803860f64bf51adc32de391f71`이다. 저장소의 BoundedIndexStorage·TableauRecordStorage·NodePtrTable3소스를 Q2의 실제 컴파일 입력 원본 및 고정 source-pins와 바이트 SHA로 대조했고 실제 reader exit0을 확인했다. 저장소 사본의 경로에서 새로 컴파일했다는 뜻은 아니다.

- 색인 페이지 본문 캐시는64MiB이며, 초기화 scratch1MiB와 객체/맵 부대비용은 별도다. 이 수치가 JVM 전체 메모리 상한이라는 뜻은 아니다.
- 색인 저장소의 열린 파일 채널은 전체 저장소/rehash 합계8개로 제한된다. JVM의 모든 파일 핸들 수를8개로 제한한다는 뜻은 아니다.
- record arena는4MiB 파일 조각을 사용하며 이는 상주 RAM 버퍼 크기가 아니다. hot 배열은 계산 기준1MiB/4,096개, live alias는262,144개로 제한된다.
- page miss 때 파일을 읽고, 파일 채널 LRU의 한도에 도달하면 기존 채널을 닫고 다시 연다. 공유 잠금은 캐시 소유권과 I/O를 직렬화한다. 따라서 읽기/채널 교체 비용이 기여할 가능성은 있으나, 실제 page miss·채널 open 횟수와 지배 비용은 아직 측정하지 않아 지연 원인은미확정이다.

현재 소스나 실행을 수정하지 않았다. 현재 결과가 원래 기준을 충족하면 추가 최적화를 자동으로 붙이지 않는다. 시간 예산 등 실제 미완료가 확인돼 추가 개선이 필요하면, 별도 후보에서 자원 경계·파일 크기 검사·dirty 사본의 완전 쓰기·I/O 오류 시 실패 종료·alias 동일성·원래 전체 모델과 속성을 유지한 채 검증해야 한다. 파일 크기 검사나 오류 중단을 제거해 통과시키지 않는다. 이번은 읽기 전용 관찰·문서 변경으로, 새 프로토콜 변경이나 새 형식 모델 실행은 없다.

남은 순서는 같은 실행의 최종 시간 속성 완료/실제 정상 종료/R3 독립 reader, 원래 direct5 두 의무의 순차 전체 검사/reader, Java0 확인 뒤 Linux R4의69회귀와 원래 source/FD gate, 현재 소스/모델/projection 및 실제 commit 결합이다. 전체 조건 완료0·최소 RAM 미검증·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active를 유지한다. 원래 실패·부분 결과·checkpoint는 보존한다.


보조 관찰기의 파일 목록에는18:45시각이 남아 있었지만, 이것만으로 기록 중단을 판정하지 않았다. 실제 HANDLE/PID/생성을 확인하고 본문을 두 번 직접 읽어 순번·바이트 증가와 약3.55초 전의 새 기록을 확인했다. 이어20:58:14 KST의 [본문 prefix 검산](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/observer-freshness-readback-r1.json) SHA256 `553a663b450d88133ef419eafdfc0124ceea111c07140a69b8c570df20277b5c`에서0부터 시작하는2,492개 순번과 시각 순서를 대조했다. snapshot 사이의 대기 최대5.109초·snapshot 처리 자체 최대11.722초·완료된 행 사이의 elapsed 증가 최대16.735초였다. 설정된5초 대기와 실제 전체 측정 간격을 구분한다.

관련 [소유 프로세스·본문의 원시 관찰](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/observer-stale-r1.json) SHA256은 `dac0422ed9a1102a42ca7c76700f4a5712bff1e19191d8e97f1aac65e8d4998e`다. 이 파일명은 조사 당시 의심을 뜻하며 실제 내용은 sequence_unchanged=false·바이트 증가·새 표본을 기록한다. 파일 목록 시각이 오래됐다는 이유로 보조 관찰기나 본 검증을 중단·재시작하지 않았다. 두 읽기 검산은 실제exit0이며 현재 prefix의 관찰 유효성만 확인했다. 실행 중이므로 전체 기간의 완결·모델 통과·최소 RAM은 여전히미검증이다.


21:09:58 KST의 [기타 I/O를 포함한 짧은 프로세스 카운터](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/scc-io-other-activity-r1.json) SHA256 `edfac2626c0ff6887e1aa91a101588ed0504c76513a9064b7aa1afc0263a142a`를 추가 대조했다. 같은 PID/생성/실제 HANDLE의5.143초 구간에서 CPU3.078초·읽기289,926회/1,330,422,464B·쓰기751회/6,152,192B·기타 I/O10,880회/2,590,384B 증가를 확인했다. JVM 전체 HANDLE 수는전후444개로, 앞서 설명한 색인 저장소의8채널과 범위가 다르다. 실제 관찰 및 값·신원 읽기 검산은exit0이다. 특정 파일·API별 비용, page miss율, 물리 디스크 처리량은 측정하지 않아 채널 교체가 주원인이라고 결론내리지 않는다. 이 짧은 카운터 증가는 활동 근거이며 최종 완료율이나 성능 통과가 아니다. 현재 실행과 소스·필수 관문은 그대로 유지한다.


21:18:57 KST에 [기준 실행의 시간 문맥](C:/Users/user/Desktop/SmartFactory/HMONLOW_20261119_1220488f/reference-timing-readback-r1.json) SHA256 `abd74b766c1c4fbadd10eb1cf01f18cad8ca51430108c5e280b2b187d7494d9d`를 대조했다. 고정 기준 로그의 두 시간 속성 최종 검사는2026-11-05 14:40:37→14:50:07의570초(9분30초)였고 정상 완료 문구가 있다. 현재 로그의 해당 검사는2026-11-19 19:25:23에 시작됐으며 이번 읽기 prefix에는 최종 완료 문구가 없다. 현재 후보는 프로세스 메모리 상한을 유지하고 있으나 최종 검사 시간 비용의 해결도 남아 있다.

두 로그의 worker8/FP17/seed 및 최종 검사 상태 수72,404,520은 일치하지만, 기준은WSL/Linux·JDK21.0.13·로그상12core/heap7282MB이고 현재는Windows·JDK21.0.10·heap13141MB다. 이는 통제된 성능 비교가 아니어서 후보의 속도·메모리 개선율이나 특정 지연 원인을 산출하지 않았다. 초기 보조 파서는 종료 시각에 괄호가 있다고 잘못 가정해exit1로 결과를 만들지 못했고, 원문 형식을 직접 확인해 수정한 읽기 검산은exit0이다. 원본 로그와 모델·실행 조건은 그대로 보존한다. 원래 최종 검사/정상 종료·독립 검산·후속 의무가 모두 충족되기 전에는 상한 준수만으로 전체 완료나 최소 RAM을 선언하지 않는다.


## 6시간 한도 종료·실패 기록 독립 검산 진행 (2026-11-19)

원래 session9946이 실제exit1로 종료됐다. `IDXSHIP_addbef7d3f49/candidate-result.json`은NOT_VERIFIED이고 원시 단계 결과의 사유는 `TimeoutError('Native checker stage time budget exhausted')`다. Java48020의 단계 elapsed는21,580.578초, 외부 제어 실행은21,606.535초다. 기존21600초 예산·20초 마감 여유를 바꾸지 않았다. 전체 탐색은generated208,479,495/distinct36,202,260/queue0에 도달했지만, 시작된 두 시간 속성 최종 검사에는 완료 문구가 없다. 따라서 전체 모델 완료0·최소 RAM 미검증을 유지하며 후속pair/Linux를 시작하지 않는다.

원시 종료 HANDLE에는 peak RSS4,068,507,648B·peak private commit5,204,766,720B가 있다. 종료 코드1과 소유 job 잔류0·정리 완료가 기록됐고 실제 기존 Java PID도 사라졌음을 읽었다. 성공 종료의 `terminal-owned-memory.json`과 `terminal-resource.json`은 없다. 이 누락을 채워 쓰지 않으며 전체 성공 coverage로 해석하지 않는다. 보조 host 관찰은별도로exit0·3,104개 표본으로 끝났고, 관찰 종료가 모델 성공을 뜻하지 않는다.

[실패 기록 전용 검산 준비](C:/Users/user/Desktop/SmartFactory/IDXTIME_20261119_e9997705/preparation.json)의 `read-budget-stop.py` SHA256은 `596e0468bd499f05d59fa384236d009e764a4fe93fa9a1d560aef50d7d0047f2`다. 기존 물리 RAM 보호선 중단 reader를 기반으로 현재 계약·신원·시간 중단 사유와5.5GiB 상한을 연결하고, 이번에는 모든 자원 표본이3GiB 보호선을 충족하는지 대조한다. 전체 상태 그래프 inventory와 성공 coverage는 평가하지 않는다. AST와Ruff F는exit0이며 실제 읽기 검산 session65959는진행 중이다. 완료 전에 검산 성공으로 기재하지 않는다.

다음은 이 실패의 원시 자원/ledger/전후 소스·class 및 종료 신원을 독립 검산한 뒤, 원래 모델·cfg·16불변식·2시간 속성·공정성·상태 범위·시간 예산을 보존하는 검사기 비용 개선이다. 현재 소스나 실행 조건을 바꿔 반복 실행하지 않았으며 checkpoint를 재개하지 않는다. 개선 후보의 작은 검사와 실제 전체 검증을 마친 뒤에만 원래direct5 두 의무·Linux R4 회귀/원래source·FD gate·현재 소스/모델/projection/실제commit 결합으로 진행한다. U04/8.3·전체 목표active, Task26완료/1진행/18대기를 유지한다.


## 시간 한도 중단 검산 완료·검사기 비용 개선 준비 (2026-11-19)

실제 실패-only reader session65959는exit0으로 끝났다. [독립 검산](C:/Users/user/Desktop/SmartFactory/IDXTIME_20261119_e9997705/budget-stop-readback.json) SHA256 `eba761b89634059199c1c91f66c82a2ce37bf2ed64eee7d0a5f5f13625d09339`, [검토 영수증](C:/Users/user/Desktop/SmartFactory/IDXTIME_20261119_e9997705/verification.json) SHA256 `4b4e021ccdcadb8b88a715a9e53ba908b4c3237e4317e65836bf2332e1fc5158`에 연결된다. 자원35,962개·메모리 ledger35,961개·선택한 근거71,938개의 신원/시각/내용 결합과 전후 소스/class를 대조했다. 모든 자원 표본의 원래3GiB 보호선과5.5GiB 프로세스 상한 검사를 통과했고, 실제 Java/controller exit1·시간 예산 소진·소유 job 정리0을 확인했다. 기록된 중단은 메모리 상한이나 host 보호선 위반이 아니다.

종료 HANDLE의 실측 peak RSS는4,068,507,648B(3.789GiB), private commit은5,204,766,720B(4.847GiB)다. 이는 중단된 이번 실행의 peak이며 완료된 전체 검증의 최소 요구 RAM이 아니다. BFS36,202,260상태/queue0 이후 두 시간 속성 검사는미완료이며 전체 완료 조건0을 유지한다. 성공 terminal 자원2파일은 실제로 없고 성공 coverage는NOT_VERIFIED, 전체 상태 그래프/checkpoint inventory는NOT_EVALUATED다. 검산exit0을 모델PASS로 바꾸지 않는다.

다음 구현은 검사기의 최종 시간 속성 단계에서 발생하는 메모리·I/O 비용을 줄이는 별도 후보와 작은 비교 시험이다. 현재 읽어 본 페이지 캐시·파일 채널·record hot cache는 비용 후보지만 특정 주원인은 아직미확정이다. 캐시 크기와 채널 수는 같은 의미와 자원 경계를 지키는 작은 대조 시험의 시간·RAM·실제 I/O 결과에 따라 정한다. 원래 모델/cfg·16불변식·2시간 속성·공정성·전체 상태 범위·6시간/12시간 예산·3GiB host 보호선을 유지한다. 원래 실패·checkpoint·R3실행/증거를 보존하며 같은 조건 자동 반복이나checkpoint 재개는 하지 않는다. 후속direct5 두 의무·Linux R4 회귀/원래source·FD gate·현재 소스/모델/projection/실제commit 결합·U04/8.3 및 전체 목표는계속미완료다.


## 캐시 네 조합 컴파일·소유 정리 검산 완료, 비용 측정 진행 (2026-11-19)

[비교 묶음의 범위·조건·위험 평가](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_088b361a/review.md)에 따라 64/256MiB 페이지 본문 캐시와 8/32개 채널의 네 조합을 준비했다. 세 시험용 저장소 소스는 두 상수와 설명만 바뀌며, 원래 값으로 역치환한 바이트가 기준 소스와 같음을 확인했다. 공통 큰 재해시 probe의 자원 비교만 각 조합의 정확한 상수에 연결했고 데이터·순서·alias·grow·재로딩·정리 검사는 유지했다. 제품 소스나 원래 R3 실행·증거는 변경하지 않았다.

최종 검사 도구의 실제 회귀는 13개/실패0/오류0/skip0·exit0이고, Python 파일 세 개를 명시한 Ruff F도 exit0이다. 첫 Ruff 호출은 ‘No Python files found’여서 코드 검사의 근거로 쓰지 않으며 원시 결과를 보존했다. 그 뒤 명시 경로·격리 옵션으로 검사했고, 계획 봉인 전 의존성 집합 검사를 보완한 최종 소스에서도 회귀와 명시 Ruff를 확인했다. 계획 SHA256은 `60c93454428c651d40e4b2594efcc931c3b552e76111a3d9ab679e906a1540a2`다.

변경하지 않은 실행기 바이트 `92a5a8da7379f4e31a5c03d7fd1510c7c17ca3cab950eb94eb34726f59bef0d9`로 정상0·비정상23·시간 제한1·descendant17·제어 프로세스 종료23의 다섯 조건을 실제 확인했고, 독립 읽기 검산도 exit0이다. 원래 9,000초 상한 초과 거부와 소유 잔류0을 확인했다. [수명 검산](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_088b361a/lifecycle-readback.json) SHA256은 `c122773ecb08142d4fb9f42081e5223eed3901fde69e2e9bb8614ef23a0cc536`, 원시 수명 기록 SHA256은 `646b4de923e22e950bdc213dc872318af4769b9203d86746712e46930aa293ae`다.

네 조합의 실제 컴파일과 독립 검산은 exit0이다. 조합별 21class는 비교용 probe 두 개를 포함하며 전체 모델에 쓸 19class 채택 결과가 아니다. [컴파일 검산](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_088b361a/compile-readback.json) SHA256은 `0a97f46a70ab79dfae69764657590cb687e0a8b2f809616752cc1be2312e2561`이다. 별도로 저장소 원본을 직접 컴파일한 기준 조합의 핵심 19class가 기존 Q2/R3 실행 바이트와 모두 일치함을 실제 확인했다. [기준 클래스 대조](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_088b361a/baseline-class-parity.json) SHA256은 `77915e8d3ec51b4abbc4c95df22b8ed209ed7ae5915254f51d5358799d229db8`다.

현재 비용 측정 session21736은 네 조합을 순차 실행한다. 같은 3,145,727 key와 4,194,303→8,388,607 슬롯, 같은 JVM/입력·실제 OS RAM/시간/I/O 카운터를 비교한다. 각 probe의 시간 상한은360초(기존 마감 여유20초 포함), RSS/private 상한은 각5.5GiB, runtime host 보호선은3GiB다. 기존 reader의 원시 신원·자원 검사에 R3의5.5GiB 메모리/재조회 검사를 추가했다. 보수적인 시험 시작 여유는 변경하지 않은 실행기에 맞춘 값이며 전체 모델의 최소 RAM이나 R3 시작 기준 변경을 뜻하지 않는다.

측정의 종료와 독립 검산 전에는 성능 개선율이나 후보 선택을 확정하지 않는다. 이번 비교는 실제 전체 SCC의 접근 분포를 재현한다고 주장하지 않으며 최종 모델 통과·최소 RAM·8.3 완료가 아니다. 원래 모델·cfg·16불변식·2시간 속성·공정성·전체 상태 범위·6시간/12시간 예산과 후속 native/Linux/source/FD/현재commit 결합은 그대로 필수다. Task26완료/1진행/18대기와 전체 목표active를 유지한다.


## 캐시 비용 비교 검산 완료·후속 자격 검증 후보 선정 (2026-11-19)

네 조합의 실제 실행과 독립 검산은 exit0이며, 소유 잔류0과 동일한 입력의 슬롯/값·alias·확장·재로딩·정리 조건을 확인했다. [독립 측정 검산](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_088b361a/qualify-readback.json) SHA256은 `b922bbce50937299e174b66e286007fca2c7c6a974ee6756be6b461c68b778a6`, [대조·후보 선정](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_088b361a/cost-comparison.json) SHA256은 `adbc281a74d0ed98f52195d24c09b586b3d16c40b1a110254c89abdb5e4deea1`다. 비교 범위는 같은3,145,727 key·JVM과4,194,303→8,388,607 슬롯의 진단 시험이다.

| 페이지 캐시 / 채널 | 시험 시간 | peak RSS | peak private commit | 페이지 읽기 |
|---|---:|---:|---:|---:|
| 64MiB / 8 | 132.000초 | 2.164GiB | 2.558GiB | 1,836,270 |
| 64MiB / 32 | 28.982초 | 2.974GiB | 3.344GiB | 1,836,270 |
| 256MiB / 8 | 43.426초 | 0.798GiB | 1.313GiB | 59,394 |
| 256MiB / 32 | 13.005초 | 0.792GiB | 1.310GiB | 59,394 |

후속 자격 검증의 후보는256MiB/32채널이다. 이번 시험에서 기준 대비 시간90.15%·peak RSS63.39%·페이지 읽기96.77% 감소를 관찰했다. source의 successful page_reads마다8KiB Page가 만들어지는 구조와 함께 볼 때 페이지 재생성 비용 감소가 기여했을 수 있다. 이는 코드 기반 해석이며 전체 heap profiler나 모든 RAM 차이의 원인 증명은 아니다. 같은 조합의 반복 통계 시험이나 실제 전체 SCC 접근 분포를 검증한 것이 아니므로 전체 모델의 개선율·최소 RAM으로 확대하지 않는다.

[선정 범위와 다음 확인](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_088b361a/comparison-review.md)을 따른다. 실제 열린 채널 최대는21개여서32 경계/eviction은 다음 자격 검증에서 확인해야 한다. 기존 IndexStorageProbe의24저장소 부분은 새32채널 상한을 넘지 못하므로 원래8→24 관계를 유지하는 `MAX_CHANNELS + 16` 저장소로 대조해야 한다. 페이지 dirty eviction은 기존 `MAX_PAGES + 37`을 유지한다. 두 의도적 baseline 회귀 실패의 수정 전 class 참조도 유지해 음성 시험을 없애지 않는다.

다음은 선정 소스의 원래14 native 조건과 작은 모델·변이·형식 검증 적용 범위/소스 대응, 그 뒤 원래 전체 모델 검증이다. 원래16불변식·2시간 속성·공정성·전체 상태 범위·6시간/12시간 예산·5.5GiB/3GiB 경계·native/Linux/source/FD/현재commit 결합을 유지한다. 후보는미채택, 전체 모델 완료0·최소 RAM 미검증·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active다. 이전R3실패와 소스·실행·checkpoint·원시 증거는 보존한다.

## 선정 캐시의14조건·용량 증명 검산 완료, 작은 모델 비교 진행 (2026-11-19)

새 `IDXREHASH_OWNER_20261119_584a1f1a`의 plan SHA256은 `5f3c804cd3929db3a059afa2946207eebdb81a3ac801678af3cc35624f601b4e`다. 기존 Q2의 정확한14조건·컴파일 역할19/2/1·예산·두 수정 전 baseline 음성 회귀를 유지하고, 이미 자격을 확인한 R3의5.5GiB 상한·3GiB runtime 보호선과 일관된 원시 메모리 기록/reader를 연결했다. 새 wrapper는 시작 여유 한 줄만 기존 보수값에서 R3의10.0625GiB로 바꾸며 원래 C#소유/정리·9000초 ceiling을 유지한다. 후보/검산 파일은 새로운 실행 폴더에만 만들었다.

실제 lifecycle5조건·독립 검산, 컴파일3단계·독립 검산, 원래 native14조건·독립 검산은각exit0이다. [14조건 원시 검산](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_584a1f1a/qualify-readback.json) SHA256은 `9daff97c386a92248dd5c21195e62654eadc4f5ea9ff69da2c656a95d9a1cd08`이다. native API는174668개 assertion과 실제 peak_pages32768·peak_channels32, final page/channel0을 기록했다. `MAX_CHANNELS+16` 저장소의 서로 다른 값·dirty eviction·재읽기가 포함된다. [실제 진단 요약](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_584a1f1a/native-selection-report.json) SHA256은 `38b00bd985eb03f7a9a0c93cb789f1a456bb9f8328431a30bba70e21b438c9f2`다. 원래 full-grow의 확장/전체 슬롯 비교/재읽기는13.5577913초였으며, 이는2GiB heap의 진단 조건으로 전체 SCC나 앞선13GiB heap 비용 실험과구분한다. 최종 소유 잔류0이다.

이전 핵심19class 중15개는새 컴파일과 같은 바이트다. 바뀐 네 개는 BoundedIndexStorage·그 Shared 및 두 cache/API probe로, 상수 인라인도포함한다. [class 대조](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_584a1f1a/class-difference-review.json) SHA256은 `e5aaf10f152b5eefdf561a7d68b116140b712faf39d9b918ffc908a68d63b265`다. 이 대조만으로 전체 모델 동등성을 선언하지 않는다. 기존 key/rehash·alias 프로토콜 증명은해당 불변 소스의 범위로유지하고, 기존8192페이지 용량 정리를32768페이지에그대로적용하지 않았다.

새 [BoundedIndexCapacity](../../lean/Model/BoundedIndexCapacity.lean)는 양의 한도·초기 count≤limit·Shared monitor에 의한 직렬화와 성공한 접수/제거라는 가정 아래 임의 유한 이력의 항목 수와32768페이지/32채널·256MiB 본문·시험 슬롯 signed32 범위를증명한다. 실제 명세 동결/개별 검사66선언/오류 변이6개/공유 Lean 전체1951선언과 [주담당 검산](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261119_584a1f1a/capacity-component-readback.json)은exit0, 후자 SHA256은 `cad5212c6290f48d3a3c15ddf7a3b9570ad0eb898a1ac511ad5357f2d036c138`다. 개별 Java 함수에 대한13개 count·4개 payload 입력의 직접 비교는실행하지 않았으며, 실제 native 경계 진단과별도다. GC가 보유한 객체·전체 JVM/OS RAM·LRU 순서·I/O 원자성·전체 모델 정확성은이 증명의범위 밖이다. 최초 주담당 reader가 증명 전 `sorry` 본문을증명후 본문과같은 바이트로요구해exit1이었고, 원본/실패를보존한 R2에서동결 명세 불변과증명전 snapshot·최종 증명후 바이트를각각대조해exit0을확인했다. 모델/속성/기준은바꾸지 않았다.

다음 단계인 `IDXRSMALL_20261119_0efe6e9a` plan SHA256은 `ca3b1ab2aa8f1dff683ae664748f031972331bfbaeabd339670ceb02ab6d826e`다. 원래5개 작은 모델 비교·56개 양성/변이 조건,5개 stock 비교 원시 근거·2GiB cap·기존 예산을유지하고 새19class와용량 증명의원시 파일/소스까지고정했다. 도구28회귀·추가 관찰 모양4검사·명시 Ruff F는exit0이며, 현재첫 parity를실행 중이다. 두 작은 실행의실제 종료·독립 reader 이후 원래 전체 shipped/direct5 두 의무·Linux/source/FD·현재 소스/모델/projection·실제commit 결합이남는다. 후보미채택·전체 모델 완료0·최소 RAM 미검증·U04/8.3 진행과Task26/1/18·전체 목표active를유지한다.

## 작은 모델 검산 완료·개선 검사기로 전체 모델 시작 (2026-11-20)

원래5개 parity와56개 양성/도달/오류 변이를 새19class로 실제 실행하고 strict reader를 각각 exit0으로 마쳤다. [parity 검산](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_0efe6e9a/parity-readback-r2.json) SHA256은 `377f12b600abee3f715181bcb511b5ae4496f704a748596dfb21083a16f46c82`, [56조건 검산](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_0efe6e9a/gates-readback-r2.json)은 `33c426e252a8bdec64222df7a79303918da83dc8fac6f5e52f2ae5284ab90b9d`다. 정상 direct1/shared2의 전체 상태 내용과 중복 횟수를 기존 stock 원본과 양방향 SQLite로 대조했고, 나머지는 원래 오류와 종료 코드가 일치했다. 모든 원시 자료와 파생 SQLite를 보존했다. 정리 R1의 성공 시험명 오판 exit1과 수정 R2의 회귀2개/검산 exit0도 보존한다. [작은 범위 봉인](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261119_0efe6e9a/verification.json) SHA256은 `d16cc504239b999c30c4c587d29f3a112268fecc764bd8ef497d426e271acd60`이다.

선정 소스는 [새 저장소 사본](../../scripts/temperature-pair-verification/index-storage-cache/README.md)으로 보존했다. 실제 Desktop 컴파일 입력과 Java10개/NOTICE의 SHA가 모두 같으며 별도로 재컴파일했다는 뜻은 아니다. 과거 불변 계약에서 읽는 기존 저장소 사본은 그대로 뒀다. 새 실행기 R4는 자격/소스 연결을 갱신하고 두 음성 회귀를 추가했다. 정책·모델/cfg·속성·공정성·실제 실행 argv·기존14개 다른 계약 함수는 같다. 초기62회귀의 과거 class 경로와 공유 import fixture 기대2개 실패를 보존하고, 선정 경로 및 독립 Q3의 R3 모듈 namespace를 검사한 최종62개·0skip·exit0을 확인했다. 기존 Q3 원본이나 모델 수용 조건은 수정하지 않았다.

새 계약 `IDXFULL_9cf5e00755d4` SHA256은 `aed0c83064ad7ecfd4686f01fe6214706fd91b5e2cb64ec3059efa6cfa34aa37`다. 실제 lifecycle5/22파일의 독립 검산 exit0, 원래 flags/sizing/5916상태 및 마지막11832상태 시간 속성 실행/독립 검산 exit0을 확인했다. 작은 실행 검산 SHA256은 `e9d7de1ade2f2995bffddeb48b8b8c660d8f9526e25c4b8c3c4845201d4757ab`다. 최초 lifecycle 호출은 RunDirectory 인수 누락으로 자식/작업 파일 생성 전 exit1이었고, 이 기록과 비어 있는 경로 확인을 보존한 뒤 완전한 인수로 실행했다. 가드나 소스는 바꾸지 않았다.

R5 사후 검산기는 새 자격·소스/작은 도구 연결과 추가 원시 근거를 검사한다. 원래 전체 상태·자원 정책·Linux4단계/120초·전후 증거 예산 각1800초는 유지했다. Windows71회귀·Ruff F·준비 CLI는 exit0이며 실제 Linux 관문은0회다. [전체 준비 봉인](C:/Users/user/Desktop/SmartFactory/CACHEFULL_20261120_f563da5a/verification.json) SHA256은 `4155b73cac3afe68fe23b59bfedfc09ecd8e2175f4a803970959e52c2a79f28a`, 후속 준비 SHA256은 `39655afa14deeedeecd2484f3636550ab07f79c27147f49ae0f113ada53532d6`다. 상한/작은 모델의 통과를 전체 모델 통과나 최소 RAM으로 올리지 않는다.

**00:40:22 KST**에 `IDXSHIP_2567cafddaa9`의 원래 전체 shipped를 시작했다. session81230·Java48252/생성 FILETIME134395764219654343·실행 파일을 실제 OS와 대조했다. [실제 시작 기록](C:/Users/user/Desktop/SmartFactory/CACHEFULL_20261120_f563da5a/shipped-start-readback.json) SHA256은 `c1a6deb2018a905d66dc0d6a341306b6134bfae98be6b5df0b8b278ba3aafa35`다. 시작 여유10.0625GiB의 연속3표본을 충족했고, 첫 진행은 distinct24591/queue11839였다. 이 prefix와 순간 working set은 최종 결과/peak/최소 RAM이 아니다. 원래 shipped21600초·direct5 각43200초·16불변식·2시간 속성·공정성·전체 상태 범위·RSS/private 각5.5GiB·runtime3GiB 보호선을 유지한다.

같은 shipped의 최종 시간 속성·실제 정상 종료와 R4 reader, 원래 direct5 두 조건의 순차 전체 검사/reader, Java0 뒤 Linux71회귀·원래4개 source/FD 관문, 현재 소스/모델/projection·실제commit 결합이 남는다. 선택한 소스와 추가 Lean 입력도 최종 바이트/커밋 결합 범위에 포함해야 한다. 기존 Git 바이트 정책 fixture는104개 범위이므로 이 추가 입력의 최종 결합을 대신하지 않는다. 전체 모델 완료0·최소 RAM 미검증·후보미채택·U04/8.3 진행·Task26완료/1진행/18대기·전체 목표active를 유지한다. 이전 실패·원시 자료·checkpoint는 그대로 보존하고 재개하지 않았다. 서버·VM·운영 AppData·기존 사용자 파일과 Git index/commit은 변경하지 않았다.

## 최종 반영 입력의 누락 대조 보완 (2026-11-20)

실행 중인 전체 모델과 소스는 그대로 유지하며 최종 반영 입력만 읽기 전용으로 다시 조사했다. R1의139개 목록에는 직접 사용한 캐시·키·주소 재배치 증명과 공유 Lake 입력이 빠져 있었다. 이를 추가한 R2는 나머지 공유 증명이 모두 HEAD 기준본이라는 가정을 검사하다 실제 exit1로 중단됐다. 원인은 아직 커밋되지 않은 TableauRecordAlias였으며 제품 또는 실행 중 모델의 반례가 아니다. 두 목록·도구·실제 실패 기록을 보존했다.

R3는 공유 Lean 입력96개 전부를 실제 바이트와 HEAD blob으로 대조했다. **67개는 정확한 HEAD 기준본, 29개는 명시적인 반영 후보**다. 추가로 식별된 미커밋 입력은 TableauRecordAlias의3파일과 UnicodeCsvBudget의 lean/mutations2파일이며, 완료된 증명 원시 snapshot과 현재 SHA가 같음을 확인했다. 이 파일들을 이미 커밋됐다고 처리하지 않고 실제 최종 결합을 대기 상태로 기록했다.

[읽기 전용 입력 목록](C:/Users/user/Desktop/SmartFactory/BINDR4_20261120_75b970e1/commit-input-readiness.json)은159개/SHA256 `8ad0c70be0dc11b971d6b295df2a69612249cd2bf5966c863e4c76527fc93d2e`이며, 보호4파일을 제외한 제안 입력은155개다. [별도 원문·HEAD 재검산](C:/Users/user/Desktop/SmartFactory/BINDR4_20261120_75b970e1/independent-readback.json) SHA256은 `cad5a05f3805cdeb6bf5ca2ec7b49bdb0a9bd08313ba6feadcd5ed124c3b79e8`다. 실제 목록 검사와 별도 reader·명시 Ruff F는각exit0이다. 실제 Git index SHA·HEAD·보호4파일과 native32소스의 불변을 확인했으며 Git 객체/index/commit을 쓰지 않았다.

현재 속성을 적용한 Git blob과 원시 바이트가 다른 대상은14개다. 기존8개 외에 R4 실행기, UnicodeCsvBudget2파일과 Lake 설정3파일이 포함된다. 과거104개 바이트 정책 fixture로 이 추가 입력을 검증했다고 주장하지 않는다. 전체 모델·후속 Linux 관문을 마친 뒤 추가 경로의 바이트 정책을 격리 환경에서 검사하고, 실제 index/commit과 검증 바이트를 최종 대조해야 한다. 이번 결과는 준비 목록의 완결성 확인이며 최종 commit 결합·전체 모델 PASS·최소 RAM·8.3 완료가 아니다.

후속 checkout 대조의 준비 범위는 명시적 반영 후보155개에 정확한 HEAD 공통 증명67개를 더한 **222개**다. 공통 증명도 새 작업본의 줄바꿈 변환에서 제외되는지 확인해야 하므로, 앞선 목록의29개 선택 증명만 검사하는 범위로 줄이지 않았다. 이222개는 backend25·scripts92·tla9·공유 Lean/config96개다. 원시 파일을 바꾸지 않고 backend·scripts·tla·lean·lean/Model 아래의 새 정책5개를 실행 폴더에 준비했다. 마지막 두 정책은 Lake 설정3개와 공유 Model 입력93개에 각각 정확한 파일명 규칙을 적용하며, 사용자 루트 속성은 기준 HEAD의 원문을 별도 보존해 사용한다.

[준비 입력·규칙](C:/Users/user/Desktop/SmartFactory/BYTE222_20261120_6c71313f/byte-policy-plan.json) SHA256은 `5953c4bb9156add72a1ff4964026e55e3f154711edef8990de3d8ea91c8d9c0e`, [별도 준비 범위 판독](C:/Users/user/Desktop/SmartFactory/BYTE222_20261120_6c71313f/prepared-scope-readback.json)은 `f48d4c57ef57aa003db53446a1c0e9d38e378040e66d82b3d20e9d6ef874b3ad`다. 실제 준비/별도 판독과 두 파일의 명시 Ruff F는각exit0이다. 222개 현재 SHA·경로별 규칙의 중복/누락0·보호4파일·실제 index/HEAD/stash 불변을 확인했다. **새 Git fixture는 NOT_RUN, 실제 정책 적용은false, 최종 commit 결합은NOT_EVALUATED**다. 정책 문법이 Git에서 의도대로 작동한다는 판정이나 완료된104개 시험의 범위 확장은 하지 않는다. 원래 전체 모델·Linux 관문을 마친 뒤 새 규칙의 실제 index/checkout 바이트와 정책 자체를 검사한다.

## 전체 모델 진행 중·후속 바이트 대조 실행기·판독기 준비 (2026-11-20)

같은 실행 폴더에 [확장 시험 실행기·범위](C:/Users/user/Desktop/SmartFactory/BYTE222_20261120_6c71313f/runner-review.md)를 준비했다. 실행기 SHA256은 `8f7f207764907e635411567cc99b71d680f634ff1fc5786a1b6fcce115f9f394`, [최종 제어 검사 봉인](C:/Users/user/Desktop/SmartFactory/BYTE222_20261120_6c71313f/runner-readiness.json)은 `dc98299216fdb1f06fa13c85ee85cb93ffb1fb85884f3b03f1b8f1a04d9f2aa6`다. 부분/다른 실행의 기록, 소유 프로세스 미종료, 이전 reader/driver, 미실행 Linux 관문, 시간 예산 경계, 바이트 변경을 다루는14검사와 명시 Ruff F는exit0이다. 실제 CLI help는exit0, 필수 기록 인수 누락은예상exit2였다. 실제 작은 실행의 검산 원문을 full 완료로 넣은 CLI는 **Both full native conditions must be complete**로예상exit1을 반환했으며 Git fixture·index·명령 로그를 생성하지 않았다. 이 부정 시험은 전체 모델 실패로 집계하지 않는다.

실제 시험은 full shipped/pair의 완료 검산과 같은 두 기록을 묶은 R5 Linux source/FD 결과·SHA를 요구한다. 별도 Linux71회귀는 원래 순서에서 따로 확인하며 R5 결과를 그 회귀의 근거로 사용하지 않는다. 총300초의 새 Git fixture만 생성하고222개 원문·두 시점의 index blob OID/checkout·정책5개 자체·원시 명령을 보존하도록 구현했다. 아직 실제 Git 저장/추출 및 그 결과의 독립 판독은미실행이다. 14개 제어 검사를 제품·전체 모델·Git 바이트 보존의 통과로 확대하지 않는다. 이 도구는 실제 저장소에 정책 작성·staging·commit을 하지 않으며 원래 모델·제품 소스와 자원/시간 조건은 그대로다. 새 형식 모델을 추가하지 않는 이유와 남은 실제 검사 범위는 위 설명서에 명시했다.

새14경로의 바이트 차이도 현재 실제 Git 속성으로 다시 대조했다. 각 원본의 SHA/Git blob, filter 미지정/해제, 실제 hash-object 결과를 확인했고, **14개 모두 정확히 CRLF→LF 변환**과 같았다. [확장한 줄바꿈 판독](C:/Users/user/Desktop/SmartFactory/BYTE222_20261120_6c71313f/extended-line-ending-review.json) SHA256은 `906e543155c3eff73c53004d54b80a44390b9a47dcf978c5a43ca08c38c6c7bd`다. 실제 읽기 전용 Git31명령·판독·명시 Ruff F는exit0이고 실제 index/HEAD와 보호4파일은 불변이다. 기존8경로 결과를 재작성하지 않았다. 이 결과는 **현재 작업본 속성의 변환 설명**이며 새 Git fixture·checkout·최종 commit 결합 또는 코드 동작 동등성의 근거가 아니다. 그 실제 검사는 그대로 남는다.

후속 결과를 요약 문자열만으로 수용하지 않도록 [독립 판독기·절차](C:/Users/user/Desktop/SmartFactory/BYTE222_20261120_6c71313f/reader-review.md)도 준비했다. 최종 reader SHA256은 `1f4c93fe4cce7105e590f0d63194d2c54ee1fa4cb3fc57c4c88fd707a0603c52`, [제어/실제 객체 확인 봉인](C:/Users/user/Desktop/SmartFactory/BYTE222_20261120_6c71313f/reader-readiness.json)은 `e61578eeff275b10976af39d41b3c8e1e86fe638e5c58c08501f7764467219f7`다. 누락·중복·객체 재연결·허위 일치/누락 목록·index 형식을 검사한11회귀와 명시3파일 Ruff F·실제 CLI help는exit0이다. 별도로 과거104입력 시험의 Git 객체 **1개/278218바이트**를 읽기 전용3명령으로 확인했고, 틀린 예상 SHA·비정상 참조·쓰기 명령3조건을 올바른 이유로 거부했다. [실제 객체 벡터](C:/Users/user/Desktop/SmartFactory/BYTE222_20261120_6c71313f/historical-object-vector.json) SHA256은 `dc32a31b804a99111613d449e058b846069b387ab2f7ae56a0ff098a215feefc`이며 과거 fixture index와 기존104입력 결과는 불변이다.

이 실제 객체1개는 판독 경로의 자격 확인이며 과거104개 전체 재검산이나 새222개 판독으로 세지 않는다. 새 결과의 실제 정상 종료0·각 phase의222행/객체 식별자·444개 추출 행·규칙5개·원시 명령 인수/출력·실제 HEAD/index를 모두 대조하는 첫 전체 판독은 **NOT_RUN**이다. 원래 전체 모델과 Linux 관문→새 Git 실행→그 결과의 독립 판독→실제 소스/commit 결합 순서를 유지한다. 판독기 준비는 제품·모델·최소 RAM·8.3 완료가 아니다. 제품/모델 프로토콜을 바꾸지 않은 순차적 증거 소비 변경이므로 새 형식 모델 대신 위 제어 검사와 실제 원시 객체 벡터를 적용했고 기존 형식·회귀 관문은 유지한다.

## Java 메모리 상한 중단 검산 완료·확장 구간 진단 (2026-11-20)

00:40:22 KST에 시작한 같은 R4 shipped 실행은 **02:07:47.671 KST**에 종료됐다. 실제 session81230·Java48252/controller exit1이며 이유는 원래 classifier의 **Native owned commit or peak commit cap breached**다. 마지막 원문은 generated141,208,211·distinct25,165,692·queue1,838,080이다. BFS와 최종 시간 속성 검사는미완료이며 모델 반례나6시간 시간 한도 종료로 분류하지 않는다. 체크포인트·소스·원시 기록을 보존했고 같은 조건을 자동 재실행하거나 재개하지 않았다.

| 실제 기록 | 값과 범위 |
|---|---|
| 종료 HANDLE의 최대 working set | 5,826,449,408B / 5.426GiB |
| 종료 HANDLE의 최대 private commit | 6,161,313,792B / 5.738GiB |
| 유지한 RSS/private 각 상한 | 5,905,580,032B / 5.5GiB |
| private 상한 초과 | 255,733,760B / 약243.887MiB |
| 전체 구간 host 가용 RAM 최솟값 | 10,519,015,424B / 9.797GiB |
| 실제 모델 경과 | 5,246.172초 / 약87.436분 |

working set과 private commit은다른 지표다. 이번 종료 조건은 private commit 상한이며, 두 값이 동일한 실제 RAM 사용량이라는 뜻이 아니다. host3GiB 보호선은전체 표본에서 유지됐다. 측정기의 MemoryConsistencyError라는 외형 대신 실제 raw·원래 classifier·종료 HANDLE을 대조해 상한 초과로 분류했다. 초과 raw를 재조회로 지우거나 수치를 보정하지 않았다.

[실패 원문 독립 판독](C:/Users/user/Desktop/SmartFactory/CAPFAIL_20261120_3127e820/cap-stop-readback.json) SHA256은 `e84c25d2df0528383f2cee403e1b47585fa75d786c1ab71a3bf538c499e1bb98`, [검산 봉인](C:/Users/user/Desktop/SmartFactory/CAPFAIL_20261120_3127e820/verification.json)은 `6f9bc54fe9f14fad613558845fc31a4db0eed9a73feb63f942ab433b0cd5154c`다. 실제 reader session75377·Ruff F는exit0이다. 자원9831개·정상 memory9830개·실패 memory1개·ledger9831개와선택 근거19,683파일을 전후 SHA로 대조했고, 유일한 실패 재조회 원문의 실제1회 읽기/동일 HANDLE 신원/상한 위반을 확인했다. 실패한 owned-memory9831은 sample_available=false임을 그대로 유지한다. source/class/argv/flags/sizing과 OS 종료 신원·소유 job 잔류0도 확인했다. 성공 terminal-resource/owned-memory2파일은없고 성공 terminal coverage와 전체 graph/checkpoint 무결성은검증하지 않았다.

다음은 **큰 색인 확장 구간의 할당 비용을 분리하는 진단**이다. 파일 크기 메타데이터에는16×33,554,431바이트의 이전 디렉터리1개와16×67,108,863바이트의 새 디렉터리2개가 남아 있다. 해당 크기와 마지막 상태 수는 확장 구간을 조사할 근거이며 그 파일들의 내부 무결성이나 특정 할당 함수의 원인 확정은 아니다. [현재 페이지 로더](../../scripts/temperature-pair-verification/index-storage-cache/BoundedIndexStorage.java)는 캐시 miss마다8192바이트 ByteBuffer를 새로 할당한다. 반복적인 페이지 교체의 누적 할당과 GC/heap commit 증가가 기여했을 가능성을 측정해야 하며 아직원인 확정으로 처리하지 않는다.

진단은같은256MiB/32채널·JVM/원래5.5GiB/3GiB 경계를 유지하고, 캐시보다 큰 고정 working set의 동일 접근·값·순서에서 실제 할당량·heap used/committed·OS working set/private와 시간/IO를 기록한다. 값·dirty eviction·부분 페이지와 서로 다른 저장소의 바이트를 검증하고, 요약값 대신 원문을독립 판독한다. 개선 후보가 필요하면 변경 부분의 소유권/내용 보존·원래 native/작은 모델·형식 대응과새 계약 자격을 먼저 확인하고 전체 모델을다시 평가한다. 기존16불변식·2시간 속성·공정성·전체 상태 범위·6시간/12시간 예산과자원 경계는유지한다.

전체 모델 완료0·최소 RAM 미검증·R4후보 미채택·U04/8.3 진행·Task26완료/1진행/18대기·목표active다. direct5 두 조건·Linux71회귀/source/FD·실제 source/model/projection/commit 결합·8.4이후는미완료다. BYTE222의준비·실행기·판독기 근거는이번 R4 출처에한정해보존하며, 개선 후보가바뀌면 새 후보의 소스/계약/완료 근거에맞게 후속 결합을갱신해야 한다. 기존 준비만으로 새 후보를 승인하지 않는다. 서버·VM·운영 AppData·사용자 보호 파일·Git index/commit·검증 조건을변경하지 않았고 Codex/업무 앱을종료하지 않았다.

## 페이지 버퍼 재사용 후보의 실측·한정 모델 검산 (2026-11-20)

원래 캐시는 보관 중인 페이지 본문을256MiB로 제한하지만, miss 때마다8192바이트 ByteBuffer를 새로 만든다. 이 경로만 실행하는 별도 시험에서 같은 메모리 상한 중단을 재현했다. 두 저장소의32,805페이지(캐시32,768보다37개 많음)를64회 순서대로 읽고 수정하는 고정 작업이며 마지막 페이지는1슬롯만 유효하다. 원래 R4 소스/class·JAR·모델과 실패 기록은 보존했다. 새 [버퍼 재사용 소스와 위험 평가](../../scripts/temperature-pair-verification/index-storage-reuse/README.md)는 dirty victim의 완전한 저장·캐시 제거 후 같은 Shared monitor 안에서 버퍼를 직접 넘긴다. free pool을 추가하지 않았고 페이지/채널 한도·슬롯/부호 인코딩·IO 실패 종료·테이블/별칭 로직은 바꾸지 않았다.

원판과 후보에 같은13GiB JVM profile, RSS/private 각5.5GiB와 host3GiB 보호선을 적용했다. [원판 실패 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_7e5c3a84/failed-allocation-readback.json) SHA256은 `f32a30ffbf202fef20e42fe7c42c78de0168a29aba450503f7c6a6a179f3598f`다. 원판은18/64회 뒤13.156초에 private commit 상한으로 실제exit1이었다. 캐시 본문은계속256MiB였고 host 가용 RAM은10.957GiB 이상이었다. 후보는64/64회·실제exit0·종료 잔류0이며 [독립 원문/저장 바이트 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_8d912c7f/qualify-readback.json) SHA256은 `a3c78ba481b1ae63ef81007b77f88507f609a0990d449e19c37e4655174d4edd`다. 66개 단계별 표본, 원래 실제 프로세스/상한·source/class 출처, 최종2,132,325회 page read/write 일치와 cache/channel0을 확인했다. 별도 reader는32,805페이지의 최종 key/value, 유효 전체 페이지의 미사용 끝 슬롯0, 부분 페이지 크기 및 두 원시 파일의 SHA를 직접 대조했다.

| 비교 항목 | 원판 | 재사용 후보 | 범위 |
|---|---|---|---|
| 완료 반복 | 18/64, 상한 중단 exit1 | 64/64, exit0 | 완료 길이가 다른 실행 |
| 최대 실제 working set | 5,507,649,536B /5.129GiB | 725,815,296B /0.676GiB | 각 실행 전체의 종료 HANDLE peak |
| 최대 private commit | 6,011,797,504B /5.599GiB | 1,299,275,776B /1.210GiB | 실제 RAM과 다른 지표 |
| 같은18회·워밍업 제외 메인 스레드 누적 할당 추정 | 4,960,725,664B | 80,914,232B | 약98.369% 감소, ThreadMXBean 근사 카운터 |

[동일 구간 비교 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_8d912c7f/comparison-readback.json) SHA256은 `732cc3567cd9a085de7560444faf260eb2d2e28ae7c42c33026efba23555f589`다. 같은 Java·probe class bytes·JVM 인수·페이지 수·18회/590,490회 page read를 비교했고 원판 실패를 완료로 채우지 않았다. 누적 할당 감소율을 실제 RAM 감소율로 표현하지 않는다. 각1회 실행의 구성요소 시험이며, 원래 전체 모델 실패의 특정 할당 출처나 전체 실행의 최소 RAM을 확정하지 않는다. 사용자의 VoiceStudio 실행 보고는 이전14:38 host 메모리 급증과 겹친다는 범위이고, 이번 별도 재현의 원인으로 사용하지 않았다.

새 [IndexBufferTransfer](../../tla/IndexBufferTransfer.tla)는 캐시 용량1/2/3·호출0/1/3/4/5의 한정 모델이다. Shared 잠금을 유지한 dirty flush→제거→버퍼 인계→position/limit 초기화→유효 prefix 완전 읽기→게시를 표현했다. [matrix](../../tla/IndexBufferTransfer.matrix) 실제7/7조건·10/10도달·462,780고유 상태, [의도적 오류](../../tla/IndexBufferTransfer.mutations)12/12탐지를 주 담당자가 실행하고 모두exit0을 확인했다. 불변식은 항상 유지해야 하는 조건, 종료 속성은 모델의 IO 진행/공정성 가정 아래 결국 끝난다는 조건이다. 잘못된 dirty 제거·중복 소유·불완전 읽기 게시·position 미초기화·정리 잔량 등의 모델 사본 오류를 탐지한 결과이며 실제 제품에서 새 결함을 재현한 결과로 세지 않는다.

[형식 결과 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_8d912c7f/formal-readback.json) SHA256은 `5776ebed75307fb01e3371e31ac954726b2ec345d9aa18e2d085d9126302d9be`다. 실제 owned root exit0/잔류0,7정상·10도달의 native 종료, 의도적 변경12종의 실제 모델 bytes/검사 속성/비정상 종료 및 변경 전후 원문 SHA를 확인했다. Windows 전달 경로·help·줄바꿈 오류와 최초 모델 구문 오류의 실패 원문은별도 실행별 폴더에 보존했다. 최종 경로는 Windows native cwd/모듈명과 Git Bash 경로를 맞추고 임시 matrix를LF로 기록하며 설치된 스킬은 수정하지 않는다. 모델·속성을 약화하지 않았다. 각 Java120초·1GiB heap·worker1, 전체1200초 안의 직렬 실행이다.

재현 명령은 각 실행 폴더의 `package/invoke.ps1 -Mode Run`과 `package/audit.py --action compile|qualify`, 형식 모델은 `<skill-dir>/scripts/tlc-matrix.sh <repo>/tla/IndexBufferTransfer.matrix` 및 `<skill-dir>/scripts/mutate.py <repo>/tla/IndexBufferTransfer.mutations`다. 이 PC의 실제 Windows 경로 어댑터/원시 인수·cfg는 `formal-transfer-r5`(정상/도달)와 `formal-transfer-r8`(변이)에 보존했다. 최종 SUMMARY는 각각 `7 of 7 runs passed, 10 of 10 reach checks passed, 462780 distinct states in total` 및 `12 of 12 mutations detected`다. metadata 제어16개를 원판/후보 패키지별로 실행했고 명시 Python 파일 Ruff F·각 독립 판독은exit0이다. 이16개는 합성 admission 검사로 native API 회귀 개수와 합산하지 않는다.

**아직 미완료:** 새 후보의 원래14 native API/alias/IO·작은 모델/변이·기존 산술/내용 보존의 소스 대응, 새 소스/class/실행 계약 결합, 원래 full 두 조건과 후속Linux71/source/FD·최종Git/commit 결합이다. 작은 모델은32768페이지 일반 증명·JVM/OS 메모리·실제 IO/중단·전체 TLC 정확성을 보장하지 않는다. 새 후보는미채택이며 전체 모델 완료0·최소 RAM미검증·U04/8.3진행·Task26/1/18·목표active를 유지한다. 다음 작업은 새 후보의 기존 회귀 자격 확인이며 같은 R4 full을 재실행하거나 상한을 올리지 않는다.

## 재사용 후보의 원래14 동작 검사·5모델 전체 내용 대조 완료 (2026-11-20)

새 `IDXREHASH_OWNER_20261120_613c7d94`에서 원래3컴파일과14 native 조건을 실행했다. [컴파일 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_613c7d94/compile-readback.json) SHA256은 `1da3d5778566cf68d93a2abd91857a4b901dae2d58fd9dbfb4d3bd5eecf3365c`, [14조건 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_613c7d94/qualify-readback.json)은 `52a04b37ddf7df61c62ac6bcd94daefdb88b7bca8a33ba1be990654ab2ef19e5`다. compile/qualify 두 outer 소유 실행과 각 독립 판독은exit0·최종 소유 잔류0이다. 14조건에는 API/tableau·native 별칭·작은/큰 rehash뿐 아니라 원래 두 baseline 실패, IO/OOM, 잘못된 arena/record length/별칭 한도/relocation 거부가 포함된다. 각 조건은 기대한 실제 exit와 원인 문구를 확인했다. 예상 오류를 정상 수집 오류0건으로 합산하지 않는다. 같은 C# 소유권/정리 구현과 해시가 같은 wrapper의 기존5 lifecycle 근거를 명시적으로 재사용했고 새5회 실행으로 세지 않았다. 5.5GiB 소유 메모리와 원래 host 경계는 그대로다.

[실제 소스·class 차이 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_613c7d94/native-source-review.json) SHA256은 `4d066c94d24d6b07083d1228705f3bde89fa72bc1e7f7b03cbf954a8ddb9f15c`다. Java9개 중8개는 원판과 바이트가 같고, BoundedIndexStorage는 검토한4치환으로만 구성된다. class19개 중16개와 extras2/baseline1은원판과 같고 BoundedIndexStorage/Page/Shared3개만 달라졌다. API174,668개 assertion·실제32768페이지/32채널 경계와 종료0, 별칭 `[10,55,55,77]` 및 cache-view6벡터를 확인했다. 이전 증명 원문·소스 SHA를 검산해 재사용 범위를 보존했으며, capacity 모델의 일반 입력 벡터를 native 함수에 직접 호출하지 않은 기존 한계는 그대로 기록했다. 이번 비교로 그 한계를 완료로 바꾸지 않았다. [저장소 소스와 실제 컴파일 입력의11경로 대응](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_613c7d94/selected-source-mirror.json) SHA256은 `8b697e1a11c68f9667c972ea483fa0ee5de19be64a664fd7e181ef20cccf2339`다. 원래 mirror는 바꾸지 않았고 새 소스의 재컴파일로 세지 않는다.

새 `IDXRSMALL_20261120_c8d34f5a`는 원래5 candidate/5 stock 기준과56 관문을 같은 조건·정책·시간 한도로 결합했다. 새 candidate5회는실제exit0으로끝났고, [강화한 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261120_c8d34f5a/parity-readback-r2.json) SHA256은 `97da04955822747f9f176a0050a09631042a4a400052edcf814f7665e978fb93`다. 5 stock 원문은 해시/출처/실제 종료를 대조해 재사용했다. direct1의5,916개와 shared2의114,924개 상태는 두 원문 전체 문자열 및 각2회 중복을 SQLite 양방향 EXCEPT로 확인했다. 반례3개도 원래 불변식/최종 시간 속성 위반을 보존한다. SQLite 파생 색인과 원시 dump는 모두 보존하며 새 전체 모델 통과로 표현하지 않는다.

[JVM 설정 재사용 조건 판독](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261120_c8d34f5a/profile-reuse-review.json) SHA256은 `7f6bad4bd50a63b7477a82aa2708a604f6be275d31a899201a88fe9f17c41374`다. 기존 flags/sizing 원문에서 바뀐 liveness19클래스를 쓰지 않았고 Java·JVM 인수·sizing class/JAR가 같은 조건임을 확인했다. 이는조건부 설정 근거 재사용이며 새 실행의 runtime/전체 검증을 대신하지 않는다. native 실행기45개 제어·Ruff F, 작은 모델 도구28개와 강화 표본 형식4개는각exit0이다. 작은 도구의 초기 누락 decoder import 오류는 raw를 보존한 뒤 이미 pin된 원래 모듈 경로를 복구했다. 모델·검증 속성·수락 기준은 바꾸지 않았다.

`IDXRSG_dd250be5447e`의 원래56 관문은 실제 outer exit0·소유 잔류0으로 완료했다. [강화 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261120_c8d34f5a/gates-readback-r2.json) SHA256은 `cfbce2b7ab6128a0d0a895f7d8b1fce22110f015fed890ad997dc0c3ad89678c`다. 양성/도달/의도 오류의 원래 종료 코드·원인·전체 상태/시간 속성·메모리 원시 표본·실행 코드 출처를 각각 대조했으며 reader도 실제 exit0이다. [작은 범위 최종 검산](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261120_c8d34f5a/verification.json) SHA256은 `4232a3e78dfdbcd0ee76e20a4b202085aa421f126fd4a05bec9734c2fb55fee3`이며 새5모델/기존5stock/새56관문과 원시·SQLite 자료 보존을 결합했다. 작은 모델5회·14 native·버퍼 소유권 한정 모델7/10/12는 별도 범위로 유지한다.

## 버퍼 재사용 R5의 전체 탐색 진행 (2026-11-20)

**중단 후 스택 생성자 분리 실측·독립 검산:** [검산 요약](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_4c9d20e6/verification.json) SHA256은 ece1bfd3db1f4a86557b9bfc335932c43ac88f766da54765e61efb35ac9f2808이다. 같은13GiB JVM profile·RSS/private 각5.5GiB·host3GiB 보호선에서 변경 없는 JAR의 생성자로 버퍼2개를 강하게 유지했다. 각 조건1회이며, 전체 모델이나 실패 당시 실제 factory 분기의 재현은 아니다.

|구성요소 조건|배열 본문 합계|OS 종료 HANDLE 최대 실제 RAM|최대 private commit|
|---|---|---|---|
|최대 인수268,435,456 int ×2|2,147,483,648B /2GiB|2,203,258,880B /약2.053GiB|3,236,151,296B /약3.014GiB|
|기존 기본 인수8,388,608 int ×2|67,108,864B /64MiB|114,606,080B /약0.107GiB|1,075,056,640B /약1.001GiB|

두 조건 모두 값 순서62개를 확인했다. 최대/기본/작은 디스크 넘침3단계 native 실행(session13048)과 [독립 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_4c9d20e6/qualify-readback.json)은 실제exit0이며 판독 SHA256은 b28da01d9e97e22a0f1c925f9a2a3b699ccecb13ddaba73dab87ce0c0ed733c1이다. 크기3/4/5/7/8/17의 정수822개·긴 정수426개 역순과 reset, 디스크 사본150개/3,244바이트를 별도 Python 계산으로 확인했다. 컴파일(session63537)·독립 컴파일 판독·16개 메타데이터 검사·Ruff F·native Prepared도exit0이다. 원래 wrapper/5 lifecycle은 출처를 검산해 재사용했으며 새5회로 세지 않는다. [계약](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_4c9d20e6/plan.json) SHA256은 2db1d8f293faa641290d0aebf4c21ebab0b22f39e61ece8dc4cad759a89a09eb다. 위 수치는 생성자 매개변수의 효과이며 full 최소 RAM이나 전체 개선율이 아니다.

**미채택 factory 제한 후보:** [빌더와 위험·수용 조건](../../scripts/temperature-pair-verification/index-stack-budget/README.md)을 작성했다. 원래 LiveWorker.getStack의 shift 상한5를0으로 바꾸는 instruction1바이트만 별도 class로 생성한다. 비음수 비율 경로의 disk stack을 기존 기본값32MiB로 유지하는 후보이며, 원래 JAR·스택 구현·다른 메서드·MemIntStack 분기/OOM fallback은 보존한다. [별도 바이트·javap 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_4c9d20e6/factory-byte-readback.json) SHA256은 e7e08db88696b713e4b47e85ca062324044834dc82629afdce0972eab29cb3df다. class20,617바이트 중 절대12759번 opcode8→3과 실제 disassembly1행만 다르며, 원래 JAR 불변과 이중 적용/변형/절단/기존 출력 거부9개를 확인했다. 이 준비 시점의 후보 factory native 호출과 산술 형식 검증은 미실행이었다. 이후 실제 완료 범위는 아래의 새 factory 검증 절을 따른다. 후보는별도 폴더에만 있고 기존 full 계약/실행 class는 변경하지 않았다. 채택·전체 재실행·최소 RAM 판정은 아직 하지 않는다.

**최신 결과 — 최종 시간 속성 단계의 상한 중단:** 같은 R5 shipped는 07:03:20 KST의 private commit 상한 초과로 Java/controller 실제 exit1, outer FAIL로 종료됐다. 전체 BFS36,202,260개·대기0은 완료했으나 최종 시간 속성은 미완료다. 최종 관측 private/peak commit6,502,313,984B(약6.056GiB)가 원래5.5GiB 한도를 넘었고, 종료 HANDLE의 최대 working set은5,222,821,888B(약4.864GiB)였다. 마지막 실패 표본의 resident5,174,915,072B와 종료 때의 lifetime 최대값은 서로 다른 관찰로 보존했다. host 가용 RAM은 모든 표본에서12,184,731,648B(약11.348GiB) 이상이므로 이번 중단을 PC 전체 RAM 부족이나 VoiceStudio 실행의 결과로 분류하지 않는다. 모델 반례·시간 예산 소진으로 판정한 실행도 아니다.

[실패 전용 독립 판독](C:/Users/user/Desktop/SmartFactory/CAPFAIL_R5_20261120_ef79e414/cap-stop-readback.json) SHA256은 `66eeb76aebebf08bbdaaaabd7f518a82b505808b0b8fbf7b6512c62ee6a9467a`, [검산 요약](C:/Users/user/Desktop/SmartFactory/CAPFAIL_R5_20261120_ef79e414/verification.json)은 `a664507410cd33a8a62829ccef4d094cbe1a3be6ee51679c8e195b8c99c203a8`다. 실제 reader session81089·exit0과 명시 Ruff F exit0을 확인했다. 자원17,025개·정상 메모리17,024개/실패1개·ledger17,025행 및 선택 원문34,071파일을 재검산했다. 원래 계약/flags/sizing·소스/class·argv·종료 HANDLE·outer 소유 정리 잔류0도 확인했다. 이전 R4 판독기는 보존하고 별도 읽기 도구의15개 명시 치환으로 현재 R5 신원·개수·BFS 완료/최종 시간 속성 미완료·서로 다른 두 resident 최대 관찰을 연결했다. 성공 terminal 자원2파일 부재는 그대로 NOT_VERIFIED이며, reader exit0을 모델 PASS로 바꾸지 않는다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active다. direct5 두 의무는 시작하지 않았다.

**다음 원인 분리:** 실제 실행 JAR936a…e88을 변경하지 않고 javap 두 명령을 각각 exit0으로 실행했다. [바이트코드 판독](C:/Users/user/Desktop/SmartFactory/CAPFAIL_R5_20261120_ef79e414/bytecode-readonly/review.json) SHA256은 `5a47ce54aacc8f20133744606997d531415117c8ef007984c5184243bd57ca6f`다. `LiveWorker.checkSccs`는 검사 작업마다 `getStack`을 두 번 호출하며, 해당 경로와 `SynchronousDiskIntStack` 생성자는 버퍼 한 개당 최대268,435,456개 int, 본문1GiB를 허용한다. 두 작업이 동시에 이 경로를 택하면 본문만4GiB가 될 수 있다. 이는 코드의 할당 가능량이며 실패 당시 실제 분기/배열 길이는 수집되지 않았으므로 인과관계는 미확정이다. 06:58:05와07:03:20의 실제 private 증가와 해당 클래스 로드 시점을 근거로, 이 계산/할당 경로의 제한된 native 진단을 먼저 수행한다. 새 버퍼 정책의 실제 효과·스택 내용/디스크 넘침 보존·원래 검사 자격을 확인하기 전 채택하거나 전체 실행을 반복하지 않는다. R5 전체 재시작/checkpoint 복구·상한/속성 완화는 하지 않았다. 기존 R6/BYTE238 준비는 R5 출처로 보존하며 차기 후보에는 근거 결합을 갱신해야 한다.

**06:45 단계 전환 관측(이후 위 상한 중단):** 같은 실행의 [원시 로그](C:/Users/user/Desktop/SmartFactory/IDXSHIP_1566bfb93831/shipped-small3/stdout-stderr.log)에서 06:45:14 KST에 generated208,479,495·distinct36,202,260·queue0을 확인했다. 원래 shipped 완료 기준의 고유 상태 수와 일치하며, 이어 두 시간 속성의 전체 그래프72,404,520상태 검사가 시작됐다. 이 수는 두 검사 분기의 합이며 새로운 고유 모델 상태가 두 배 생겼다는 뜻은 아니다. 06:46:04의 OS 읽기에서 같은 Java20584/생성 FILETIME `134395900072159253`이 계속 실행 중이고 working set1,760,387,072B·현재 private2,181,935,104B·관측된 lifetime 최대 working set1,764,917,248B임을 확인했다. 이때 관찰 명령은 exit0이었고 최종 속성·소유 실행 종료·독립 판독은 미완료였다. 이후 종료 상태와 판독 결과는 위 최신 기록을 따른다.

**이전 메모리 중단 규모를 넘긴 중간 관측:** 06:05:30 KST에 같은 R5 실행의 Java20584/생성 FILETIME `134395900072159253`이 살아 있음을 확인했다. 고유 상태27,408,789개·queue1,643,245개로, R4의 메모리 상한 중단 당시25,165,692개를 넘었다. 이 시점 working set은1,658,470,400B, 현재 private commit은2,090,033,152B이고, OS에서 관측한 실행 중 최대 working set은1,667,268,608B(약1.553GiB)다. 현재 private commit을 전체 실행의 peak로 해석하지 않는다. [중간 관측 원문](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_613c7d94/r5-previous-stop-scale-observation.json) SHA256은 `683f04daf1ea55dfd1cf3bfd0e51ad2fc4cc29d094643f37ce461cb395351fa1`이다.

동결한 R4 실패 판독 SHA를 다시 확인하고, 두 실제 계약의 policy/cases/actions·원래 모델/cfg5개·JVM profile 결합이 같음을 대조했다. 별도 읽기 명령은 현재도 증가 중인 로그의 고정 prefix 길이/해시·전체 진행 행·원래 PID/생성 시각·관측 범위를 확인해 exit0이었다. 두 실행의 OS 부하·탐색 순서·완료 길이는 다르다. 06:05 시점의 판정은 **이전 중단 규모를 넘긴 실행 중간 관측**이며, 당시 전체 조건 완료0·최소 RAM NOT_VERIFIED·8.3 진행이었다. R4의 실패·원시 기록은 그대로 보존했다. 이후 BFS 완료와 현재 남은 조건은 위 최신 단계 기록을 따른다.

[새 전체 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_1dfb7e3771af/contract.json) SHA256은 `894d37969f11635159f3a388c16793c17bef267421846cd4a612d49d2a285e5b`다. 저장소 `candidate_rehash_r5`의7파일을 고정하고 새19class·작은 범위 완료 근거·검산된 이전 산술 증명의 출처를 연결했다. 원래 R4의7파일은 변경하지 않았다. production 함수 AST와5개 실행/검산 파일의 바이트는 R4와 같으며 새 후보의 근거 경로/해시 및 관련 제어 시험만 갱신했다. 새 [실행기64개 제어 검사](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_613c7d94/full-tool-checks-r1/result.json) SHA256은 `10aa749af83f218e94af6826b043af6eceaf6c1a060f83f6ea193acdf1854149`이며 실제64개·실패/오류/skip0·exit0, 명시6개 Python 파일 Ruff F도 exit0이다. 이64개는 합성 도구 검사이며 모델 실행 횟수가 아니다.

native PS5.1 x64의 `Prepared` 검사와 새 계약에 연결한 정상/비정상/시간 제한/자손/제어기 종료의5 lifecycle 실행은 실제 exit0이다. 각 기대한 비정상 exit와 정리 경로를 구분했고 소유 잔류0을 확인했다. `IDXCFX_a6a940c25a6f`의 짧은 fixture는 flags/sizing·5,916개 고유 상태·queue0·최종 시간 속성11,832개를 완료하고 outer exit0이었다. [fixture 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_1dfb7e3771af/fixture-readback.json)도 실제 exit0이며 SHA256은 `72cd1bb45a9c228a5c2ed047260b787ec7b7aaa7b8230978d6ddbedc392baa96`다. 세 phase의 실제 종료·원시 자원/코드 출처와 소유 잔류0을 대조했다. fixture의 작은 메모리 사용량을 전체 모델 최소 RAM으로 사용하지 않는다.

같은 R5의 shipped 전체 실행을 `IDXSHIP_1566bfb93831`에서 시작했다. 개발 PC 가용 RAM 약15.9GiB의 native3연속 표본으로 시작 조건을 충족하고 단일 소유 실행에 넘겼다. 원래 shipped의36,202,260개 고유 상태·queue0와 최종 시간 속성72,404,520개 완료, 실제 정상 종료 및 독립 판독까지 필요한 실행이다. 현재 시작은 통과가 아니다. 이후 원래 direct5 두 의무의 순차 전체 실행/판독 → Java0 확인 뒤 Linux71/source/FD → 현재 source/model/projection 및 실제 Git/commit 결합이 남는다. 원래 모델·16불변식·2시간 속성·공정성·상태 범위·6시간/12시간 예산·RSS/private 각5.5GiB·host3GiB 보호선은 그대로다. 새 후보 미채택·전체 조건 완료0·최소 RAM 미검증·U04/8.3 진행·Task26/1/18·목표active를 유지한다. 원래 R4 실패·BYTE222 출처·원시 자료와 checkpoint는 보존하고 재개하지 않는다. 서버·VM·운영 AppData·Codex와 업무 앱은 조작하지 않았다.

**후속 도구의 새 출처 연결 준비:** 이전 `temperature-rehash-postcheck-r5`는 R4 계약/fixture/소스 경로에 고정돼 있어 현재 R5 결과를 처리할 수 없다. 원문을 보존하고 [후속 R6 설명](../../scripts/temperature-rehash-postcheck-r6/README.md)과4파일을 별도로 준비했다. [소스 준비 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_613c7d94/postcheck-r6-source-preparation.json) SHA256은 `7c5b22b9331a9e62eefd0bd5eddfb0ec8363b00aae703e7a4efc0f99d006af46`이다. 새 계약/fixture·검산된 qualification 출처와 실행기 경로를 연결했으며20개 함수 AST는 경로 문자열2곳을 제외하고 같다. 원래71개 시험은 유지하고 이전 R4 계약/fixture 거부2개를 추가했다. 준비 도우미와 새2개 Python 파일의 명시 Ruff F·구문 검사는 exit0이다. **73개 회귀와 실제 Linux source/FD는 NOT_RUN**이며 native 전체 실행이 끝난 뒤 원래 순서로 수행한다. 새 소스를 작성했다는 사실을 사후 검산 통과로 처리하지 않는다.

기존 BYTE222는 R4 입력에 한정해 보존하고, 새 R5의 보존 대상을 [238개 입력의 읽기 전용 목록](C:/Users/user/Desktop/SmartFactory/BINDR5_20261120_2975a345/commit-input-readiness.json)에 보완했다. SHA256은 `7e9f6362ad8f2052c8b6e2f95b1d5c951d0267970a147920c8bbcfde49ba5b96`다. 기존222개에 R5 실행기7개·재사용 Java와 설명2개·버퍼 모델3개·후속 R6의4개를 더했다. 명시적 반영 후보171개와 HEAD 공통 증명67개이며, 공유 Lean/config96개를 유지했다. 현재238개 원문 SHA와 새 경로의 실제 계약/컴파일 입력/형식 모델 원문/후속 소스 연결을 확인했고, 실제 HEAD/index/stash·사용자 보호4파일은 불변이다. 준비 도우미와 명시 Ruff F는 exit0이다. 원본 파일 복사·새 바이트 규칙 작성·Git 쓰기는0회다. 이는 목록 보완이며 새 Git fixture·checkout 바이트·실제 commit 결합의 검증은 아니다. 전체 모델과 R6 후속 검사를 마친 뒤 이 범위에 맞는 바이트 정책·실제 Git 시험/독립 판독을 진행한다.

**현재 R5 범위의 바이트 규칙 준비:** 위238개 입력에 맞춘 규칙5개를 [새 준비 묶음](C:/Users/user/Desktop/SmartFactory/BYTE238_20261120_48260fe8/README.md)에 작성했다. [계획](C:/Users/user/Desktop/SmartFactory/BYTE238_20261120_48260fe8/byte-policy-plan.json) SHA256은 `ba5d1c92c4e28d08876b71f3d5303355b1d9d1c5d3b08d5e81ca0fc436d8c97b`다. 경로는 backend25·scripts105·tla12·Lean/config96개이며, 독립된 읽기 명령에서 누락/중복0·238개 현재 SHA·규칙5개 원문·기준 HEAD의 루트 속성 SHA를 확인했다. 준비/별도 판독·명시 Ruff F는 exit0이다. `proposed-policies`는 새 바탕화면 묶음에만 존재하며 실제 저장소의 정책·index/HEAD/stash·사용자 보호 파일은 불변이다. 원본 소스 복사와 Git 쓰기는0회다. 원래 R4의 BYTE222와 실행기/판독기는 보존했다. 이 규칙 준비 시점에는 R5용 실제 Git 실행기/판독기가 미준비였으며, 새 규칙의 실제 index/checkout 보존과 최종 commit 결합은 NOT_RUN/NOT_EVALUATED다. 이 준비를 원래 전체 모델·R6 회귀/실제 source/FD의 통과로 처리하지 않는다.

**R5용 Git 실행기·독립 판독기 후속 준비 완료:** 위 규칙 작성 뒤 두 도구를 현재 계약/fixture·R6 출처와238개 입력에 연결했다. 원래 수용 조건은 경로 문자열 이외에 AST가 같고, Git 객체 판독 클래스·index/행 파서·명령 순서 구성도 AST가 같다. 두 도구의300초 예산과 실제 전체 두 결과/R6 완료 요구는 유지한다. 14개 수용·11개 판독 제어와 추가4개 기준 목록 제어의 실제29개·실패/오류/skip0·exit0을 확인했다. [메타데이터 검사 기록](C:/Users/user/Desktop/SmartFactory/BYTE238_20261120_48260fe8/metadata-checks-r1/result.json) SHA256은 `676efb59724ad65e63f58ebd1e000f8179340720d34be34ec79cc3457b0f39b8`, [실제 CLI 확인](C:/Users/user/Desktop/SmartFactory/BYTE238_20261120_48260fe8/cli-checks-r1/result.json)은 `702cbc6ca91a3737c774843581b43081cf51bb7453740731092bca2b1b159460`다. 도움말2개는exit0, 인수 누락은예상exit2, 실제 R5 짧은 fixture의 전체 결과 대입은 `Both full native conditions must be complete`로예상exit1이었다. 실제 Git fixture/index/명령 로그는 생성하지 않았다. 이29개는 메타데이터 검사이며 R6의73개 회귀나 native/TLC/Linux/Git 저장·추출 통과로 세지 않는다. 명시5개 Python 소스·준비/검사 도우미 Ruff F와 AST 대조도 exit0이다.

[읽기 전용 초기 blob 계산](C:/Users/user/Desktop/SmartFactory/BYTE238_20261120_48260fe8/baseline-readonly-projection.json) SHA256은 `664b57c35053edf44ed5471e12e1218c82f1030681efb09d94e8b89f31e5012e`다. HEAD 루트와 입력에 포함된6개 하위 속성 파일만 별도 참조 폴더에 복사하고, 없는 별도 index 경로·global/system 속성 차단·원래 autocrlf 조건으로 Git239개 읽기 명령을 실행했다. 원본238개 blob 계산 중15개는 정확한 CRLF→LF였으며 기존14개와 새 `candidate_rehash_r5/invoke-rehash.ps1`1개다. 실제 index/객체를 쓰지 않았고, 별도 읽기 검산에서238개 원문/변환 결과·239개 명령/출력 SHA·속성7파일·index 미생성을 확인했다. 실제 Git 시험은 초기238개 index ID/내용이 이 고정 계산과 일치하고 규칙 적용 후 모두 원문과 같음을 요구한다. 이전의14개 고정값을 새 범위에 그대로 사용하거나 초기 차이 검사를 생략하지 않는다. 실행기 SHA는 `0e9b7365d40d697c504ae4584d7d7df48baac2ef058a7f489c0ccec06b1b4d3a`, 판독기는 `5997329fa593f0e47468fa94f2fc5fa5a9c4719e1c0f21de4f240c489b3da00a`다. 제품·모델 프로토콜을 바꾸지 않은 사후 근거 연결 변경이므로 위 제어/실제 거부 검사와 향후 실제 객체 검산을 사용하며 기존 형식 검증을 대체하지 않는다. 원래 전체 모델·R6 실제 회귀/source/FD·새 Git fixture/독립 판독·최종 실제 commit 결합은 계속 필수다.


## 실제 factory 버퍼 제한·산술 검증·20class 결합 (2026-11-20)

별도 후보의 실제 private `LiveWorker.getStack` 호출을 검사했다. [native 컴파일 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_64fa273b/compile-readback.json) SHA256은 `cc5ab4b308c49120787a8ad5162fde698322dbe7da961af68c21fdb62d0f8707`, [실제 factory 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_64fa273b/qualify-readback.json)은 `9f52546a3004f186a47d70e611e3b74ed579ec351bb05aa3588731bb5ae40cb9`다. 컴파일(session96178)·실제 호출(session90518)·각 독립 판독 모두 exit0·소유 잔류0이다. 원판의 비율 추정6.25 조건은 실제1GiB disk 버퍼를 선택했고, 후보15호출은 memory 분기3건과 disk 분기12건으로 모두 기대한 값을 보였다. 후보 disk12건은 기존 기본값8,388,608 int/32MiB였고, 각 호출의31개 long 순서와 최종 크기0을 확인했다. 실제 factory-local 실수를 직접 포착하지 않았고 getter 시점의 추정값을 기록한 시험이다. 가상 graph 크기를 사용했으며 전체 모델 graph를 재현한 시험은 아니다.

원판1호출의 최대 working set/private commit은1,142,259,712/2,164,772,864B, 후보15호출은771,993,600/1,391,996,928B였다. 호출 수와 유지 객체 수가 다르므로 이 두 peak의 비율을 전체 RAM 절감률로 쓰지 않는다. 같은 변환 추정6의 호출에서 실제 배열 길이가 달라졌다는 범위와, 앞선 두 생성자 조건의 구성요소 실측을 구분한다. 이전 R5 실패 당시 실제 배열 길이는 여전히 미수집이다.

[StackFactoryBudget](../../lean/Model/StackFactoryBudget.lean)는 이미 변환된 비음수 Java signed32 입력(최대2,147,483,647), 하위5비트 shift와32비트 wrap을 모델링한다. 실제 opcode 상한0에서 explicit/default/fallback 경로의 배열 본문 계산, DFS/component 두 스택 집계 및 **동시 checker가2개 이하라는 전제**의128MiB 배열 본문 상한을 증명했다. 초기 동결 statements SHA `346dff5bc569e057cf8b4aa1fd49cd654278bc7a912b5272ed6ae178a5ba0cbb`는 불변이며, 최종 source는 `057464a053288f0f94c35244ba7a4d7877ba197019e50f7f4c58ee6e997458c2`다. 명명 검사110 declarations·의도적 오류7/7탐지·공유 Lean 프로젝트2,061 declarations가 실제 exit0·소유 잔류0이었다. 미완성 증명(sorry)과 추가 공리(증명 없이 참으로 두는 선언)는0개이며, 이것을 입력·동시성 전제가 없다는 의미로 해석하지 않는다. 108개 입력과324개 집계 입력의 한정 검사 위반도0개다. 초기 큰 자연수 직접 계산의 메모리 증가/timeout124와 후속 실행 환경·증명 오류 raw는 모두 보존하고 증명 본문만 수정했으며 기준을 재동결하지 않았다.

[최종 native/Lean 대응 판독](C:/Users/user/Desktop/SmartFactory/STACK_FORMAL_20261120_f9d791e1/factory-formal-readback.json) SHA256은 `724dd08c5b45b124686b188e39ac065c395be9b843744294dc1f0c3be6202996`다. 판독기와 Ruff F는 exit0이며174개 근거의 SHA·원시 전체 출력·종료 결과를 읽었다. 실제 disk12행/고유 변환 추정10개가 Lean 출력과 일치했고, 의도적으로 native 또는 proof 값을 바꾼 불일치2개를 거부했다. 추가 입력33은 형식 모델만 확인했으며 OOM fallback 실제 주입·정확한 IEEE754 변환·파일 IO·전체 JVM RAM·최소 RAM은 증명하지 않았다. 공유 출력의 기존 linter9건과 새 simpa 권고3건은 보존했으며 오류나 미완성 증명으로 판정된 것은 아니다.

보호 실행기는 실행별 한 스레드/64MiB 스택 설정, Linux 자식별 data-segment5.5GiB 제한·관측 그룹 RSS5.5GiB·Windows host3GiB 보호선을 적용했다. virtual size는 기록만 하고 RAM으로 합산 판정하지 않는다. 해당 한계는 Linux data/RSS 기준이며 Windows Java private commit과 같은 값이 아니다. [정확한 자원 종류](https://man7.org/linux/man-pages/man2/getrlimit.2.html)와 [고정 Lean runtime의 스택 설정](https://raw.githubusercontent.com/leanprover/lean4/5045d0056413266e57c625dcd7c365b10e377c52/src/runtime/thread.cpp)에 근거한 실행 환경 변경이며 원래 full Java의13GiB profile/RSS·private 각5.5GiB 정책을 완화하지 않았다. 실행 명령은 보존한 `run-protected-lean-r5.py --mode check --revision check-r8-protected`, `--mode mutations --revision mutations-r1-protected`, `--mode whole --revision whole-r1-protected`이고, 재실행할 때는 반드시 새 revision을 사용한다.

기존 native14에 사용한 core19class는 동일 바이트로 재사용하고 새 factory1class만 더했다. [20class 독립 결합 판독](C:/Users/user/Desktop/SmartFactory/STACKJOIN_20261120_c264e871/readback.json) SHA256은 `d20cd71cb8230039082bbc95f0959458367d0b3f76019691dee741ab86a3a2da`다. 조립·독립 판독·명시 두 소스 Ruff F는 exit0이다. 20개를 새로 컴파일했다고 표현하지 않으며, 원래 JAR/R5 실행 폴더는 변경하지 않았다. 같은 원래 작은5모델/56관문을 새 `IDXRSMALL_20261120_0526cfb3`에 결합했다. 도구30개·강화 표본 형식4개와 명시 Ruff F는 exit0이다. 계약 SHA는 `becfde206391f9427c648058e74878ab8045d63a2a67c9381ba608f6d717fb55`이며 원래 모델/cfg/예산/메모리 경계는 같다. 새5모델은 실제 outer exit0으로 완료했고, [강화 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261120_0526cfb3/parity-readback-r2.json)도 exit0이며 SHA256은 `3891935ec4e0ebf9ded46ea3e78ef2f5c1e52f3509fe5d09dc9eee5a9d7e66df`다. 원래5stock의 출처/원문은 재사용하고 direct1의5,916개와 shared2의114,924개 전체 상태 문자열·각2회 중복을 양방향으로 대조했다. 반례3개는 원래 불변식/최종 시간 속성 위반을 탐지했다. 최종 시간 속성을 실행한 조건에서는 새 factory의 실제 overlay 로드 출처도 필수로 확인했다. 초기 불변식 반례로 끝난 조건에 factory 실행을 요구한 것으로 확대하지 않는다. 파생 SQLite와 원시 dump는 보존한다. 같은 새20class의 원래56관문 `IDXRSG_fe071e8ad780`도 실제 outer exit0·소유 잔류0으로 완료했다. [강화 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261120_0526cfb3/gates-readback-r2.json)은 실제 exit0이며 SHA256은 `8b477985728b76cbb63743aab3fe5fbc3ae619fe639c9f1757d5af1547d7a35d`다. 정상9조건·도달19조건·의도적 오류28조건의 원래 종료/원인·완전 상태/시간 속성·표본 형식·메모리/실행 코드 출처를 대조했다. [작은 범위 최종 검산](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261120_0526cfb3/verification.json)도 exit0이고 SHA256은 `7defcb74df377c220fd97abbeca7146576ad73263fb399ce3d38dbdcd3a4d4b8`다. source30시험·강화 표본4시험, 새5모델/기존5stock/새56관문과 원시·SQLite 보존을 결합했으며 전체 모델 통과로 올리지 않는다. [JVM 설정 재사용 조건](C:/Users/user/Desktop/SmartFactory/IDXRSMALL_20261120_0526cfb3/profile-reuse-review.json) SHA256은 `ccccf0ae908eab2aca1f31724f6a7cc2728848403261250fa7c3646da3c8410a`이며 별도 읽기 exit0이다. flags/sizing에 새20개가 로드되지 않고 원래 Java/JVM/sizing 조건이 같은 범위만 재사용하며 새 runtime/전체 완료로 세지 않는다.

위험은 버퍼 크기 산식·두 스택/여러 checker 집계 누락과 class 출처 혼입이다. 산술은 Lean·native 대응 및 의도 오류로, IO는 변경 없는 stack의 앞선 경계/원시 바이트 시험으로 분리 확인했다. 제품 큐·영속 저장·Count/TTL·커서 상태는 변경하지 않았으며 산술 증명으로 전체 탐색이나 파일 IO를 대체하지 않는다. 새 후보는 여전히 미채택·전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·전체 목표active다. 이후 새20class의 전체 계약/실행 자격 결합과 시작은 아래 R6 절을 따른다. 원래 전체 의무와 실제 후속 source/FD·최종 바이트/Git 결합은 계속 남는다. 이전 R6/BYTE238는 R5 출처로 보존하고 새 결합 없이 재사용하지 않는다.


## 스택 버퍼 제한 R6의 전체 탐색 시작 (2026-11-20)

[새 R6의7소스](../../scripts/temperature-pair-verification/candidate_rehash_r6/rehash_contract.py)를 준비하고 실제 차이를 검토했다. 실행/독립 판독/준비/PowerShell 소유 wrapper/메모리 capture의5파일은 R5와 바이트가 같고, 계약의 자격 연결·core19+factory1 결합·완료된 시간 검사에서 factory 출처 확인의3함수와 관련 시험만 변경됐다. 원래 POLICY/CASES/ACTIONS·인수·완료 기준·소유 정리/시간 경계는 유지한다. [소스 준비 기록](C:/Users/user/Desktop/SmartFactory/STACKJOIN_20261120_c264e871/full-r6-source-preparation.json)에7개 SHA·AST 대응을 보존했다. 현재 계약 소스 SHA는 `5a99fed10c1211631741300c23c223fc3283e8e8a1d0ab1e6ec87ddf2b9bb135`, 시험은 `bac462de26620e8a4e78b049dbab436449231f29f75307d7cada5673325361e5`다. 이미 실행한 R5의7파일은 그대로 보존하며 새R6의 원래64개+추가3개 제어 시험·명시6소스 Ruff F는 exit0이다. [실제67개 검사 기록](C:/Users/user/Desktop/SmartFactory/STACKJOIN_20261120_c264e871/full-tool-checks-r1/result.json) SHA256은 `b73bb2d10cbc5ab877f39611895b068f077539e9a5eab4b8c5679aeaa1122fb7`이며 실패/오류/skip0이다. 합성 로그 제어를 실제 전체 모델 실행으로 세지 않는다.

[새 전체 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_14f238dd722d/contract.json) SHA256은 `8138f696bb31efb8e1b55345c71d363f1932ebc162e4c27104e18905a166dc36`다. 원래 source/16불변식/두 시간 속성/공정성·shipped/direct5 모델/cfg와 상태 범위·6시간/각12시간·RSS/private 각5.5GiB·host3GiB·단일 검사기 원칙을 보존한다. native PS5.1 x64 Prepared와 새 `TPAIR_LIFE_e626468f7dda`의 정상/비정상/시간 제한/자손/제어기 종료5조건은 실제 exit0으로 확인했다. 의도한 비정상 child exit와 parent 시험 성공을 구분했으며, 새 짧은 fixture 판독에서 같은 소유/정리 근거도 소비했다.

`IDXCFX_8c234f0b56d4`의 flags/sizing·원래5,916고유 상태/queue0·최종 시간 속성11,832개는 실제 outer exit0이었다. [fixture 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_14f238dd722d/fixture-readback.json)은 exit0·소유 잔류0이고 SHA256은 `af2ad7cd1607f2b6f5427093a6862817f61de1631365d0f19fe3276bc6b83580`다. 실제 Java/JVM/class 출처·원시 표본/ledger·종료·입력 바이트를 대조했다. fixture의 작은 peak를 전체 최소 RAM으로 해석하지 않는다.

같은 검산된 후보의 shipped 전체를 `IDXSHIP_a277860ec404`에서 **09:23:41 KST**에 시작했다. 실제 Java52020/생성 FILETIME `134396078214472413`과 실행 파일을 OS에서 다시 읽어 원래 소유 신원과 일치함을 확인했다. SDK 세션18583은 실행 중이며 native3연속 시작 표본을 통과했다. 새20class의 실제 classpath와 원래 workers8/fp17/seed·최종 시간 검사 인수를 유지한다. 첫 진행 행은 완료 근거가 아니다. 전체36,202,260고유 상태·대기0 및 최종 시간 속성72,404,520개·실제 정상 종료/독립 판독을 마친 뒤 원래 direct5 두 의무를 같은 조건으로 순차 검사해야 한다. 기존R5/checkpoint를 재개하지 않았으며 이전 실패 원문을 보존했다.

**상태 탐색 완료·최종 시간 속성 검사 시작 관측:** 같은 실행의 [원시 로그](C:/Users/user/Desktop/SmartFactory/IDXSHIP_a277860ec404/shipped-small3/stdout-stderr.log)에서 **11:40:10 KST**의 generated208,479,495·distinct36,202,260·queue0과, 같은 시각 두 시간 속성 분기의 전체 그래프72,404,520개 검사 시작을 확인했다. 이 수는 두 분기의 검사 범위이며 새 고유 모델 상태가 두 배 생겼다는 뜻은 아니다. **11:44:51 KST**의 실제 OS 읽기에서도 같은 Java52020/생성 FILETIME `134396078214472413`이 살아 있었고 working set1,692,864,512B·현재 private commit2,132,287,488B를 확인했다. 이 값은 해당 시점 표본이며 전체 peak·최소 RAM이 아니다. 최종 시간 속성 완료·실제 정상 종료·전후 소유 정리와 독립 판독은 아직 미완료다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행을 유지한다.

**이후 확정된 R6 종료 결과 — 확보 메모리 상한 중단:** 같은 실행은 **11:56:22 KST**에 Java/controller 실제exit1·outer FAIL로 종료됐다. 실패 순간 private commit8,517,570,560B·peak commit8,530,276,352B(약7.94GiB)가 원래5.5GiB 상한을 넘었다. 실패 순간 resident/peak resident3,173,097,472B와 종료 HANDLE의 lifetime peak resident3,234,701,312B(약3.01GiB)는 서로 다른 관찰로 보존했다. 종료 HANDLE의 작은 현재 resident/commit은 정리 이후 값이며 실행 요구량으로 쓰지 않는다. 전체 상태 탐색은 완료했지만 최종 시간 속성은 미완료이며, 이번 결과를 모델 통과나 최소 RAM 확정으로 처리하지 않는다.

[R6 실패 전용 독립 판독](C:/Users/user/Desktop/SmartFactory/CAPFAIL_R6_20261120_b17a9f21/cap-stop-readback.json) SHA256은 `e1d1b0d903489abece04dcc7b762f3179b83873553ebd025bd87551e188d89ef`다. 실제 판독/캡처 실행 session31818·exit0, 명시 reader/launcher 및 준비 도우미 Ruff F·실제 차이/AST 대조도exit0이다. 이전 R5 reader의 판정·재조회·소유 정리/원시 해시 검사 함수는 유지하고 현재 계약/fixture·PID/생성 시각·실제 개수/peak만 연결했다. reader SHA256은 `a1b9ed5a5fe0ae0dca6f067eb788e8ba43a368c28e9754c48b2f4404cb7cb9eb`다. 자원16,488개·정상 메모리16,487개/실패1개·ledger16,488행과 선택 근거32,997파일을 대조했다. 실제 argv/JVM 설정·전후 source/class closure·로드된 overlay/LiveWorker·원래 OS 신원·최종 소유 잔류0을 확인했다. 전체 표본의 host 가용 RAM 최솟값은11,505,577,984B(약10.72GiB), system commit 여유 최솟값은70,602,911,744B였다. 이번 중단의 직접 분류는 검증 프로세스의 commit 상한 초과이며 host3GiB 보호선 미달이 아니다. 성공 terminal 자원2파일 부재는 NOT_VERIFIED로 보존한다. reader exit0은 실패 원인/보존 자료의 검산이며 모델 PASS가 아니다.

**다음 원인 분리:** 원래 R6/계약/실패 원문과 checkpoint를 보존하고 자동 재실행·복구는 하지 않았다. 실제 classload에는 새 overlay의 LiveWorker가 포함돼 있어 스택 제한 후보가 로드되지 않았다고 단정하지 않는다. 정적 bytecode에서는 원래 MemIntQueue의 메모리 배열/확장 복사 경로도 확인했다. 마지막 유효 private commit3,573,817,344B에서 실패 표본8,517,570,560B로 급증했지만, 개별 할당과 GC 로그를 수집하지 않아 정확한 할당 원인은 미확정이다. [Java21 Parallel collector 설명](https://docs.oracle.com/en/java/javase/21/gctuning/parallel-collector3.html)은 처리량 목표에 따른 heap 확대 가능성을, [Java21 명령 설명](https://docs.oracle.com/en/java/javase/21/docs/specs/man/java.html)은 적응형 세대 크기 조절과 해당 비활성화 옵션을 명시한다. 이를 이번 실패 원인의 증명으로 쓰지 않고, 먼저 같은 최대 heap/실제 FP 크기와 원래5.5GiB·host3GiB 보호선을 유지하는 짧은 할당·큐/GC 진단에서 확보량 확대와 자료 자체의 수명을 분리한다. GC 로그와 실제 flags/sizing을 대조하기 전 새 설정을 채택하거나 전체 검사를 반복하지 않는다. 모델·16불변식·두 시간 속성·공정성·상태 범위·원래 시간 예산은 유지한다. 원래 shipped/direct5 전체 완료·사후 source/FD·최종 바이트/Git 결합은 계속 필수다.

별도 보조 관찰의 완료 행에는 속도 괄호가 없어 기존 관찰용 정규식이 해당 행을 놓쳤다. 원시 완료 행과 직전 속도 포함 행을 함께 읽도록 보완하고 두 실제 형식/무관한 문자열 거부를 확인했다. 추가 원문 표시 명령의 첫 문자열 구성은 PowerShell ParserError·exit1이었고, 구성을 바로잡은 실제 읽기는 exit0이었다. 이 오류는 관찰 명령에 한정되며 네이티브 검증 실패나 재실행으로 분류하지 않는다. 실제 모델·고정 입력·검증기/독립 판독기·자원/시간 정책은 변경하지 않았다. 당시 같은 SDK18583과 원래 Java를 계속 관찰했으며, 이후 실제 종료와 실패 원문 판독 결과는 위 R6 종료 기록을 따른다.

새 버퍼 계산 자체는 앞선 Lean/native 대응으로 확인했지만 전체 검증기의 상태/시간 속성과 실제 자원 상한 준수는 이 실행으로 별도 확인한다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·후보 미채택·U04/8.3 진행·Task26/1/18·목표active를 유지한다. Java0 뒤 실제 Linux 후속 회귀/source·FD, 현재source/model/projection 및 실제Git/commit 결합이 남는다. 기존 `temperature-rehash-postcheck-r6`와 BYTE238는 R5 checker 출처에 고정된 준비로 보존하며, 새R6 checker의 완료 근거로 그대로 사용할 수 없다. 해당 후속 도구와 바이트 대조는 새 출처로 연결해야 한다. 서버·VM·운영 AppData·Codex·업무 앱·사용자 보호 파일은 조작하지 않았다.


## 새 R6용 사후 검산R7·254개 입력/바이트 규칙 준비 (2026-11-20)

진행 중인 Java와 그 고정 입력을 유지하며 [새 사후 검산R7](../../scripts/temperature-rehash-postcheck-r7/README.md)의4파일을 별도 준비했다. [준비 기록](C:/Users/user/Desktop/SmartFactory/STACKJOIN_20261120_c264e871/postcheck-r7-source-preparation.json) SHA256은 `1b208ab73f1336a1a8cbaf8e4d004c0ce4a5eaa8bf3d14a5fcdce138ddb869f9`다. 새R6 계약/fixture·실제20class·core19와 별도 factory/산술/native 근거를 연결한다. 이전20함수 중 자격 결합1개와 경로 문자열2곳만 변경됐고, 원래 정책·모델입력·4단계 Linux gate 총120초·증거 전후1800초는 유지한다. 원래73시험을 보존하고 R5 계약/fixture·core19 대입·factory proof 참조/raw 누락 거부5개를 추가했다. **78회귀와 실제 Linux source/FD는 NOT_RUN**이다. 소스 준비·실제 차이 검토·AST/명시 Ruff F만exit0이며, 이를78개 시험 통과로 표시하지 않는다. Java0인 구간에 회귀를 실행하고 실제 source/FD는 shipped/pair 둘 다 완료한 근거를 요구한다. 기존 사후 검산R6는 R5 checker 출처로 그대로 보존했다.

새 [254개 입력의 읽기 전용 목록](C:/Users/user/Desktop/SmartFactory/BINDR6_20261120_4ea08f9b/commit-input-readiness.json) SHA256은 `583f0fa14b68ab9d3b0f5728bbf03ab8e2bedffb0014bb94e71968fe6c059adf`다. 이전238개에 새R6 실행기7개·스택 빌더/설명2개·StackFactoryBudget3개·사후R7의4개를 더했다. 현재 명시 후보187개·HEAD 공통 증명67개, backend25/scripts118/tla12/Lean·config99개를 실제 SHA와 대조했다. 최초 준비의 빌더 출처 키 누락 exit1은 `STACKJOIN_20261120_c264e871/input-inventory-attempt-r1`에 source와 실제 종료 기록을 보존했다. 빌더의 실제1바이트 검산 receipt와 산술 증명 receipt의 역할을 구분해 연결하고 최종 준비·Ruff F를 exit0으로 재검사했다. 원문/장비 자료를 복사하거나 실제 Git에 쓰지 않았다. 별도 PowerShell의254개 전체 SHA·16개 추가·역할/Lean/보호4파일 대조도exit0이며 [독립 판독](C:/Users/user/Desktop/SmartFactory/BINDR6_20261120_4ea08f9b/independent-readback.json) SHA256은 `0c0adcdade3cd6ccce284d5dff94d4679c686629a626e3d25f5bd81d4bb7f05f`다.

위 목록에 맞춘 [새 바이트 규칙 준비 묶음](C:/Users/user/Desktop/SmartFactory/BYTE254_20261120_43e8fc87/README.md)의 계획 SHA256은 `1a08bc0ab89926731ab5bdc6ba31855199cba2093df20d3a34d79cb5a256d734`다. 정확한5규칙의 대상 수는25/118/12/3/96이며, 공유 Lean99개 중 모델96개와 설정3개를 구분한다. 현재254개 SHA·규칙의 정확한 경로 소유/중복0·HEAD 루트 속성 원문·실제 index와 사용자 보호4파일의 불변을 별도 읽기 검사로확인했다. 준비·명시 Ruff F·[별도 판독](C:/Users/user/Desktop/SmartFactory/BYTE254_20261120_43e8fc87/policy-preparation-readback.json)은exit0이고 판독 SHA256은 `c5f151f05f438f3feb6b2c1bb748708660916b8183d633434802b9299ed7a000`이다. 규칙은 바탕화면 준비 폴더에만 있으며 실제 저장소에는 적용하지 않았다. 이 바이트 규칙 준비에서254개 입력이나 기존 운영 원시 자료의 이동·복사는0회이며, Git 쓰기·index/HEAD/stash/사용자 정책 변경도0회다. 실패 도우미 source 사본은 앞서 명시한 실패 보존 폴더에만 남겼다. HEAD 속성 참조1파일과 새 proposed 규칙을 만든 것을 source 백업으로 세지 않는다.

**새254개 범위의 초기 blob 계산·도구 제어 검산 완료:** [읽기 전용 계산](C:/Users/user/Desktop/SmartFactory/BYTE254_20261120_43e8fc87/baseline-readonly-projection.json) SHA256은 `3fa7700a52fb79267cd4cfdb8672e2838067dd80862fcb79250746c2b0e07593`다. HEAD 루트/하위 속성8파일만 별도 참조 폴더에 두고 별도 index 미생성·global/system 속성 차단·원래 autocrlf 조건으로 Git255개 읽기 명령을 actual exit0으로 수행했다.254개 중16개에서 정확한 CRLF→LF가 확인됐으며 기존238개 행은 이전 계산과 같고 새 차이는 `candidate_rehash_r6/invoke-rehash.ps1` 하나다. 실제 Git 쓰기는0회이고 격리 fixture도 만들지 않았다. [별도 내용/ledger 판독](C:/Users/user/Desktop/SmartFactory/BYTE254_20261120_43e8fc87/baseline-projection-readback.json) SHA256 `1649a66886e5856dc5896ee1987a4fee7bd804999b733c0e08ad74bd0d72ecb7`에서254개 현재 내용/변환 blob ID·255개 저장 명령과 출력 SHA·8개 참조/실제 index/보호4파일을 재계산·대조했다. reader와 명시 Ruff F는 actual exit0이다. 이는 저장된 읽기 명령/내용의 대조이며 실제 index 객체·checkout 보존 검증은 아니다.

실행기·독립 판독기와 기존 제어3파일을 새R6 계약/fixture·사후R7·254개/Lean99개에 연결했다. [소스 준비 기록](C:/Users/user/Desktop/SmartFactory/BYTE254_20261120_43e8fc87/tools-source-preparation.json) SHA256은 `3157eb5e3a2af4e2ed676f1153ff0efa1781ade64fbab32cb982a081859b6029`다. 숫자 토큰과 명시 경로/해시만 갱신해 실제 계약 폴더의 `238` 부분이 훼손되지 않음을 확인했다. 수용 조건·Git 객체 판독 클래스·index/행 파서·명령 순서와300초 예산은 유지했다. 기존14수용/11판독/4기준 목록의 **29개 실제 시험·실패/오류/skip0·exit0**, 명시5소스와 도우미 Ruff F·AST/실제 차이 검토를 마쳤다. [29개 기록](C:/Users/user/Desktop/SmartFactory/BYTE254_20261120_43e8fc87/metadata-checks-r1/result.json) SHA256은 `b50d61c97dd713eed78ea3b477ecb6fcc4bf05381670abd44c26b3d1933a2ad0`, [CLI 기록](C:/Users/user/Desktop/SmartFactory/BYTE254_20261120_43e8fc87/cli-checks-r1/result.json)은 `7b43f80b68868d2d5df41c740e2152eb40d88722b5e5f69ddac2a14049b16a53`다. 도움말2개 exit0·필수 인수 누락 예상exit2·실제R6 짧은 fixture를 전체 결과로 대입하면 `Both full native conditions must be complete`로 예상exit1을 확인했다. 전체 출력과 실제 종료를 읽었으며 Git fixture/명령 로그가 만들어지지 않았음을 확인했다. 실행기 SHA는 `5a5086e94ee2de6c22f913fd62474f69dcbfe4562a309bb30fe6fc667fd76942`, 독립 판독기는 `501e0321c9e82a8e258715cadaf667cad2a2e0dcb13b3b81831be4156b397fac`다.

이전 BYTE238 도구는 이전R5/후속R6·238개 범위로 보존하며 새 결과를 그대로 소비할 수 없다. 이번29개는 작은 메타데이터 제어 시험이며 사후R7의78회귀·실제 Linux source/FD·TLC/전체 모델/Git 저장·추출 통과가 아니다. 실제 native 전체 결과와 사후R7 회귀/source·FD 이후 새 Git 저장·추출/객체 대조·현재source/model/projection 및 실제commit 결합이 필수다. 준비 목록·정적 검사·읽기 전용 계산/판독은 모델/최소 RAM/8.3 완료가 아니다. U04/8.3 진행·Task26/1/18·목표active를 유지한다. 자격 결합은 프로토콜 전이를 바꾸지 않아 별도 형식 모델을 추가하지 않았으며, 기존 형식 검증과 향후78개/실제 완료 자료 검산을 유지한다.

## GC 설정과 동일 큐·할당 작업의 제한 실측 (2026-11-20)

사용자가 보고한 VoiceStudio 음성 생성·종료는 11월19일14:38 host 급증의 단서이며, 기존 `PLAUSIBLE_NOT_VERIFIED` 분류를 유지한다. 당시 프로세스별 기록이 없어 인과관계를 소급 확정하지 않는다. 11월20일 R5/R6의 검증기 자체 private commit 상한 초과와 구분한다. 이번 진단에서는 다른 앱·Codex·서버·VM을 종료하거나 변경하지 않았다.

먼저 [설정 진단](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_d7f2c980/qualify-readback.json)의 세 조합을 실제 실행했다. 기본값, `-XX:-UseAdaptiveSizePolicy`, 여기에 `-XX:SurvivorRatio=1`을 더한 조합이다. 각각 flags/sizing 두 단계, 총6단계 native와 독립 판독이 실제exit0이었다. 설정 수용 제어20개·Ruff F·native PS5.1 parse도exit0이다. 동일 wrapper의 소유/종료5조건은 바이트와 원시 근거를 대조해 재사용했으며, lifecycle을 새로5회 실행했다고 세지 않는다. plan SHA256 `348850687c873882d63139ec0b722d960b8d17d628eead01650a6671cb8c1e83`, compile 판독 `96df4ab8dcad517c10610cad949c82b6d758c9c233ad5c511850e80127bce942`, 설정 판독 `c9a02d4968a0b0701168b1ef95fd40b3b876ffc6bab64055882893be94c0e31c`다.

모든 조합의 `MaxHeapSize`는13,958,643,712B이며 FP **계산** 슬롯은33,554,432개였다. `Runtime.maxMemory()`는 기본13,779,861,504B, 자동 조절만 끄면13,891,534,848B, survivor 비율까지 지정하면 원래13,779,861,504B였다. 마지막 조합만 다음 비교에 사용했다. 원래 고정 sizing class의 바이트/출처와 새 wrapper의 독립 Runtime 값·정수/FP 계산을 대조한 결과이며, 이6단계에서 실제 FP set을 생성하거나 모델을 검사하지 않았다. 최대 heap·FP 규모를 줄여 통과시키는 변경은 하지 않았다.

이어서 [동일 합성 큐·할당 진단](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_6a2bc581/comparison-readback.json)을 실행했다. 각 설정당1회이며, 원래 JAR의 MemIntQueue 두 개에 wrap/growth 후 각16,777,217개를 보유·순서 대조해 비웠다. 배열 길이는 각각25,165,825int, 합계201,326,600B로 같았다. 별도의512MiB 배열과 마지막8MiB scratch를 강하게 참조한 상태에서 임시 배열 본문4GiB를 누적 생성했으며 명시 GC 호출은0회였다. 두 실행의 입력/완료 집계는 정확히 같고, 끝에서 보유한 배열을 해제해 RAM 감소를 만든 시험이 아니다.

|관찰값|기본 설정|자동 조절 끔·SurvivorRatio=1|해석|
|---|---:|---:|---|
|OS lifetime 최대 resident|1,324,453,888B|1,324,822,528B|실제 RAM 절감이 확인되지 않음|
|OS lifetime 최대 private commit|1,859,465,216B|1,821,577,216B|이번 단일 비교에서 약2.04% 감소|
|8개 표본의 최대 heap committed|1,251,999,744B|1,102,577,664B|표본 기준 약11.93% 감소; OS 확보량/전체 peak와 다름|
|마지막 표본의 누적 GC 횟수|13|30|같은4GiB 임시 본문에도 수거 횟수 증가|
|같은 표본의 누적 GC 시간|211ms|285ms|각1회 관찰이며 일반적인 성능 저하율로 확대하지 않음|

새 수용 제어22개와 Ruff F·native Prepared·compiler/독립 판독·두 실제 할당 실행/독립 판독·최종 GC 비교 reader가 모두exit0이었다. 모델이나 전체 health의 시험 수에 합산하지 않는다. 두 컴파일의 원래 JAR manifest가 참조하는 선택 모듈 `CommunityModules.jar` 부재 경고1개씩은 원문에 보존했다. 실제 compiler exit0·정확한1개 class·원래 JAR queue/base class 출처를 확인했으며 경고를 삭제하거나 오류로 바꾸지 않았다. 새 plan SHA256 `9924691bb960c0d3a9f23b617826cd9ceba882c5c0d38e477b95fd1c806444b2`,22제어 기록 `227c6f1ea65373d9a3bdb15241d8fac120f55be5f1c38536811468af3e64239a`, compile 판독 `e575d09b300595c287fa50381bae2bfb7ee241798d911040c12354525bc726fc`, native 판독 `cbe824f177cc6ba6c1e83bf6660ffa8c19cb5f483135556a737e74aab5b58c94`, 최종 비교 판독 `cdabef0a7c804dd9be9bc773854b329adc907be8baf8a0639544fcc602c4f9e6`다. 각 raw GC 로그의 모든 행·시각·종료 세대 용량과 최종 관찰, 원시 파일 hash·실제 종료0·소유 잔류0을 대조했다.

재현 명령은 각 root의 `package/invoke.ps1 -Mode Run -Action compile|qualify -Plan <root>/plan.json -PlanSha256 <위 plan SHA> -LifecycleSha256 622d363b876889424e8fc2f2093dbb7dafa4af0d7462edaea25949190634b2c4`다. qualify에는 해당 compile 판독 SHA를 `-CompiledSha256`으로 추가한다. 독립 판독은 같은 root의 `package/audit.py --plan ... --plan-sha256 ... --action compile|qualify --lifecycle-sha256 ... [--compiled-sha256 ...]`이며, 마지막 비교는 `summarize-comparison.py`다. 기존 결과 폴더는 보존하고 재실행에는 새 계획/작업 폴더가 필요하다.

위험은 합성 자료·GC counter·heap 예약량을 실제 전체 모델의 요구 RAM과 혼동하는 것이다. 소유/메모리·source/argv·엄격한 정수/단위·동일 입력/실제 JAR 출처 검사를 유지했고 프로토콜 본체는 바꾸지 않았다. 이번은 관찰용 합성 프로그램이라 새 형식 모델을 추가하지 않았으며, 기존 산술·큐/종료 형식 검증과 원래 전체 의무는 계속 필수다. **설정은 미채택**이며, 이 결과만으로 원래 최종 검사의 약7.94GiB 확보량을 설명하거나 해결했다고 보지 않는다. 다음 진단은 R6 마지막 유효 시점의 더 큰 생존 자료량과 가까운 제한된 메모리 압력에서 GC heap 확대·OS 확보량·큐 배열 수명을 분리하는 것이다. 보호선5.5GiB/host3GiB·원래 모델/속성/시간 조건을 유지하고 전체 검사를 자동 반복하지 않는다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active다.

## 큰 입력의 GC 비교와 4GiB heap 후보의 제한 확인 (2026-11-20)

**큰 입력의 자동 조절 비교:** [별도 큰 입력 결과](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_b6d0e2c4/comparison-readback.json)는 원래 큐/임시4GiB 할당을 유지하고 강하게 보유하는 배열 본문만512MiB→2.5GiB로 늘렸다. 각 설정당1회이며 요청/실제 보유량·33,554,434개 drain 순서·같은 큐 배열 크기·최종 잔량0을 대조했다. 자동 조절을 끈 설정도 기본값에 비해 실제 RAM·확보량 최대값이 거의 같아 채택하지 않았다. 원래 R6의 급증이 이 짧은 합성 입력에서 재현됐다는 뜻은 아니다. 새22제어·Ruff F·Prepared·컴파일/판독·두 native/독립 판독·전체 GC 비교가 실제exit0이었다. plan `1ffccd78c0c9d0b88e6215521a99e37ec4fd7aad220393ded6ff73d301ea6bcc`, compile 판독 `d24d0b302b2d7a676212339c6fe89f7a79ef14dd90b70b3e18b15dfe44f199df`, native 판독 `0ccab1ca3906acc351a0ffbd8f1a24d141190bdcd546678377aaaebc46bb8b9b`, 비교 판독 `5d544ff967e96dedbdda55bcf9e6d7e598c25c89a547e1065c6b869dee241c80`다.

다음 후보는 자동 조절 변경이 아니라 **Java heap 상한을13GiB→4GiB로 제한**하는 것이다. 기존5.5GiB 프로세스 확보량 상한과 host3GiB 보호선은 유지한다. heap은 프로세스 전체 private commit과 다르므로,4GiB 지정만으로 전체 프로세스가5.5GiB 이하임을 보장하거나 실제 최소 RAM을 확정하지 않는다. 원래13GiB 계약/실패/소스는 수정하지 않고 새 실험 자식에만 적용했다.

**FP 계산 규모 유지 확인:** [별도 heap 설정 결과](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_29dc1a4e/qualify-readback.json)의 reference/capped flags·sizing4단계와 독립 판독은exit0이다.20개 수용 제어·Ruff F·Prepared·컴파일/판독도exit0이다. capped는 `-Xmx4096m`, 그 외 기존 Parallel GC/young512MiB/ExitOnOOM·free ratio·GCTimeRatio 설정을 유지한다. 실제 `MaxHeapSize`4,294,967,296B, 독립 `Runtime.maxMemory()`4,116,185,088B를 확인했다. FP 비율을0.05→0.17로 조정했을 때 total budget699,751,464B·nested budget349,875,732B이고, 계산된 nested 최대16,777,216개·합계33,554,432개는 기존과 같다. 이는 원래 pinned sizing class와 실제 Runtime 값의 대조이며 **FP set을 실제 생성한 시험은 아니다**.

FP 비율 해석은 [TLC1.7.4의 인수 처리](https://raw.githubusercontent.com/tlaplus/tlaplus/v1.7.4/tlatools/org.lamport.tlatools/src/tlc2/TLC.java)와 [FPSetConfiguration](https://raw.githubusercontent.com/tlaplus/tlaplus/v1.7.4/tlatools/org.lamport.tlatools/src/tlc2/tool/fp/FPSetConfiguration.java)을 읽어 확인했다. 실제 capacity의 반올림/보조 공간은 [HeapBasedDiskFPSet](https://raw.githubusercontent.com/tlaplus/tlaplus/v1.7.4/tlatools/org.lamport.tlatools/src/tlc2/tool/fp/HeapBasedDiskFPSet.java)에 있으므로 비율 숫자만 같게 유지하는 것으로 슬롯 동등성을 가정하지 않았다. 공개 소스는 해석 근거이고, 이번 수치는 실제 pinned JAR/기존 sizing class의 출력이다. 새 plan `3b32e708549209f0b9b6b75a4dfc5bab2e12bed4bc41b4cb084c8bcc48e7451b`,20제어 기록 `42c5b4c729e90635a6f16a105bf0b186f87c317efe88824838ad39b13df41e1e`, compile 판독 `2f39ddc560061a4b603ec61635882f7e18e1ff2a1855ef2365d50f4b575b7f3f`, 설정 판독 `17adc30ddc78d218121568aca825d1b96f9176ae83300582436140be7b367954`다.

**4GiB 후보의 같은 큰 할당 완료:** [최종 제한 비교](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_f45b09ce/comparison-readback.json)는 위 큰 입력과 native Java class bytes가 정확히 같으며 입력의 Runtime 최대값만 다르다.2.5GiB 본문·201,326,600B 큐 배열·마지막8MiB scratch를 유지한 채 임시4GiB를 누적 생성하고 같은 순서/잔량 검사를 마쳤다. 새22제어·Ruff F·Prepared·컴파일/판독·native1단계/독립 판독·비교 reader가 실제exit0이며 소유 잔류0이었다. 같은22개/20개 등의 검사는 겹치는 별도 실행이며 모델/전체health 실적으로 합산하지 않는다.

|큰 입력의 관찰값|기본13GiB heap|13GiB·자동 조절 끔/SurvivorRatio1|새4GiB heap 후보|
|---|---:|---:|---:|
|OS lifetime 최대 resident|3,482,251,264B|3,478,568,960B|3,482,214,400B|
|OS lifetime 최대 private commit|3,981,086,720B|3,982,336,000B|3,658,502,144B|
|같은 최종 표본의 누적 GC 횟수|19|42|19|
|같은 표본의 누적 GC 시간|602ms|517ms|333ms|
|실제 종료/소유 잔류|0/0|0/0|0/0|

4GiB 후보의 실제 RAM은약3.24GiB로 기존과 거의 같고, 확보량 최대는약3.41GiB였다. 각1회이며 GC 시간 차이를 일반 성능 개선율로 해석하지 않는다. 이 입력은 기본13GiB에서도 보호선 안에서 완료됐으므로, 후보가 원래 R6의 약7.94GiB 급증을 해결했다고 판단할 수 없다. 효과 주장은 동일 입력의 위 관찰과 새 heap 상한의 확인에 한정한다.

새 plan `08344d2a26542ef045cd005acb79dc27722f42aab474065815174e7095c56648`,22제어 기록 `cd2627f7b9f5af3ee3cfebc4911eb58817f99b863f53afe7f138c1e3a2903da8`, compile 판독 `60e83a591bd18c357ebb84ebf11ee8b5cee2994a19d791083786fb91c261a407`, native 판독 `ad17105f7e73c8461cf46d32e9412a4e00195be2a2bab0ae081e3841520f05ae`, 최종 비교 판독 `2b96a14837e84cc49b062f909a8e207d41f30327fa009fbfa46780e10bdcdb12`다. 비교 reader는 reference/current raw 전부의 hash·동일 compiled class·같은 입력/완료 집계·capped GC 모든 행/시각·19회 완료·마지막 세대 용량과 Runtime 표본을 대조했다. 원래 네이티브 wrapper·소유 정리·5.5GiB/host3GiB 보호선은 그대로 재사용했다. 컴파일의 선택 모듈 부재 경고는 원문에 보존했다.

세 묶음의 실행 절차는 앞 절의 같은 `invoke.ps1`/`audit.py` 명령에 각 plan/compile SHA를 대입하며, 앞 두 묶음의 비교는 `summarize-comparison.py`, 마지막은 `verify-capped-comparison.py`다. 기존 폴더에 다시 실행하지 않는다. Java·compiler·TLC·Lean을 겹치지 않았고 제품/서버/VM·다른 앱·사용자 보호 파일은 변경하지 않았다.

**이 단계 당시의 다음 조건:** 새4GiB/FP0.17에서 실제 FP set의 내부 최대값/동작 확인, 기존 native/작은 모델/의도적 오류 관문의 자격 범위 확인과 독립 판독을 마친 뒤 새 계약으로 원래 shipped/direct5 의무를 검사한다. 기존 R6 성공 전제의 자료를 빌리거나 모델·16불변식·두 시간 속성·공정성·상태 범위·원래6시간/각12시간을 완화하지 않는다. 이후 실제 source/FD·최종 바이트/Git/commit 결합도 남는다. 작은 heap의 OOM/GC 지연 위험은 새 전체 결과로 확인해야 하며, 이번 단계는 프로토콜 변경 없는 실측이라 새 형식 모델을 추가하지 않았다. 이 단계에서는 후보 **미채택**, 실제 FP 생성/원래 전체 모델/최소 RAM은 **NOT VERIFIED**였다. 이후 실제 FP 생성과 새 실행기 검증은 아래 절에 구분한다.

## 실제 FP 생성·4GiB 실행기 검산 완료·새 전체 검사 시작 (2026-11-20)

**실제 FP 생성:** [네이티브 생성 판독](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_56c1e9ab/qualify-readback.json) SHA256은 `a051f20ec333686c822db20ca473444a091ef97a3981518748a608bce0ca7379`다. 같은 pinned JAR의 MultiFPSet과 MSBDiskFPSet 두 개를 기존13GiB/0.05와 새4GiB/0.17에서 각각 실제 생성했다. 두 구성 모두 nested 최대 `[16777216,16777216]`, 합계33,554,432개, 실제 table capacity `[1048576,1048576]`였다. 단순 계산값을 실제 생성으로 대체한 것이 아니다. 각 구성에서512개 키의 미존재/새 삽입/조회/중복 조회와 root512/nested256씩을 확인했다. 전체 capacity를 채우거나 디스크 영속성·동시 접근을 검사한 시험은 아니다.

두 native의 actual exit0·정상 close/unexport·소유 잔류0과 원래 JAR/class 출처를 대조했다. 시험의 RMI socket은127.0.0.1만 bind했으며 외부 연결은 만들지 않았다. 준비24개 제어·명시 Ruff F·Prepared·compile/독립 판독·native pair/독립 판독은exit0이었다. plan SHA256은 `44609b6c12882163edca88601a5c49da502a4717cb66cac6720dad1cd51535f7`, compile 판독은 `09836c09b94de8f9f9eb656e6de8c75c24dd5ac1336a14bcb64447495810e7cb`다. 실행은 같은 owner의 `invoke.ps1 -Mode Run -Action compile|qualify -Plan <root>/plan.json -PlanSha256 <plan SHA> -LifecycleSha256 622d363b876889424e8fc2f2093dbb7dafa4af0d7462edaea25949190634b2c4`, qualify에는 `-CompiledSha256 <compile 판독 SHA>`를 더했다. `package/audit.py`로 각각 판독했다. 기존5조건 소유 시험의 재사용과 새 native 실행을 구분한다.

**기존 자격의 실제 범위:** [재사용 범위 검토](C:/Users/user/Desktop/SmartFactory/IDXREHASH_OWNER_20261120_56c1e9ab/gate-scope-review.json) SHA256은 `fc811ddcecf922ff98ac2bee46db15294165019b9405558a5b1a36251ebad24a`다. 원시5,471파일·3,128,577,369바이트를 stream 재해시하고 실제 명령/종료·동일20 class를 대조했다. core19 native14조건은 원래64MiB/1GiB/2GiB, 작은 모델5조건/오류 관문56조건은 원래1GiB에서 수행된 자격으로 유지한다. 이 검토의 새 Java 실행은0회이며 해당 관문들을4GiB에서 다시 실행했다고 보고하지 않는다. 이전13GiB flags/sizing 재사용 기록은 새로운4GiB 설정의 자격으로 쓰지 않는다. 실제 새 flags/sizing·FP 생성 자료를 따로 결합했다. 검토 reader는1800초 범위 내 actual exit0이었다.

**새 연결부와 실행기:** 제품 코드는 바꾸지 않고 `scripts/temperature-pair-verification/heap_profile_r1/code/profile.py`와 `candidate_rehash_r7`을 별도로 만들었다. 전자는 실제 구성요소 자료를 읽어 결합하며 새 Java 생산 실행이라고 가장하지 않는다. [결합 계약](C:/Users/user/Desktop/SmartFactory/IDXHEAP4_20261120_b8912da3/contract.json) SHA256은 `10a8d00d9025f919af0ad15a622993d9bd750dbbbe23c8e7b8f9b9a299058f25`, 결합 receipt는 `740d2a982ac09adf44151cc54d5267fae6e8b228872fbca7b03d5f4a481233a3`다. 새 연결부의28개 검사·명시 Ruff F와 새 실행기의72개 검사·명시 Ruff F·native PS5.1 parse는 각각exit0이다. 두 시험 집합은 별도 도구의 검사이며 전체health/모델 시험 수로 합산하지 않는다. 실행기72개 결과 SHA256은 `94a2266107800a8a879949b2328709fcb9b9cdf4b1382302eef1da176fb05db9`다.

원래R6의7소스·계약/실패·class를 보존했다. 새 실행기는 그중4파일을 byte 그대로 재사용하고 계약/준비/시험3파일만 바꿨다. 상태 범위·16불변식·두 시간 속성·공정성·worker/seed·최종 전체 검사·시간/자원 보호선은 유지한다. 인수의 의도한 차이는 새 profile과 `-fpmem 0.17`이다. AST 검사에서는 이 차이만 명시적으로 허용하고 나머지 모델 인수·상태/완료 판정을 원래 실행기와 대조했다. 최초 소스 준비의 줄바꿈 literal 대조 오류는 Java 실행 전에exit1로 끝났으며, 실패 도우미 원문을 결합 root의 `source-preparation-attempt-r1`에 보존했다. 수정 후 전체 도구 검사를 수행했다.

**새 계약의 소유/짧은 모델 검증:** [새 전체 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_79bd8b16829b/contract.json) SHA256은 `3cf6e10ba3c1aa8e8b955f0557165ea7985dbbf2b421e771a3c99fce8b2246a6`다. 실제 Prepared는exit0이었다. 새 계약 아래 정상/비정상/시간 초과/남은 자식/제어 프로세스 종료의5조건을 실행하고 예상 종료·소유 잔류0을 확인했다. lifecycle receipt SHA256은 `a82660f2cd81c95ea07243b6b1dbe7e582bfe3c138f982f491c6298378ad0e57`이다. 새 `IDXCFX_a91187c29bf0`의 flags/sizing/fixture actual exit0, outer PASS, 독립 판독exit0과 소유 잔류0을 확인했다. fixture는5,916개 상태와 최종2분기 시간 속성을 완료했으며 생성17,637/대기0이었다. [fixture 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_79bd8b16829b/fixture-readback.json) SHA256은 `c609fb5c92a98331fab11683aa0ea60a50e2e0e332df6bb8e487f72b3b1ad41d`다. 이 작은 결과로 전체 의무나 최소 RAM을 완료 처리하지 않는다.

재현 절차는 새 실행기의 `invoke-rehash.ps1 -Mode Prepared|Lifecycle|Run -Contract <새 계약> -ContractSha256 <새 SHA>`다. Lifecycle에는 계약의 `lifecycle_work`, Run에는 `-Action fixture|shipped|pair -RunDirectory <해당 works>`를 전달한다. shipped/pair에는 `-QualificationSha256 <fixture 판독 SHA>`도 필수다. 별도 `audit_rehash.py --contract ... --contract-sha256 ... --action fixture|shipped|pair --output <새 판독 경로>`로 실제 terminal 자료를 대조한다. 기존 작업 폴더에는 재실행하지 않는다.

**새 전체 검사:** `IDXSHIP_58c2d362f979`에서11월20일14:03:21 KST에 원래shipped BFS가 실제 시작됐다. Java PID36920·생성FILETIME `134396246007494384`이며 banner에서worker8/원래fp17/seed·실제3925MB usable heap·2분기를 확인했다. heap4GiB는 프로세스 전체 RAM 상한이나 실측 최소 RAM이 아니다. RSS/private 각5.5GiB·host 여유3GiB, 시작 여유/안정 표본·6시간/각12시간 예산은 그대로다. 다른 앱·Codex·서버·VM은 종료하거나 변경하지 않았다. 원래 동일 입력의 두 전체 의무와 최종 시간 속성·정상 종료·독립 판독이 끝나기 전까지 **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**를 유지한다. shipped SDK session4108을 관찰하며 pair는 동시에 시작하지 않는다.

위험은 작은 heap의 OOM/GC 지연, 제한 FP 시험과 전체 저장/동시성 혼동, 과거 관문을 새 실행 결과로 잘못 세는 것이다. 새로운 제품 프로토콜이나 checker class 알고리즘은 바꾸지 않아 형식 모델을 추가하지 않았다. 기존 산술/프로토콜 증명과 원래 전체 모델을 유지하며 실제 native 구성·의도적 오류 거부·자료 결합 검사를 보완했다. source/FD·새 source 목록/바이트/Git/실제commit 결합은 후속으로 남고, 기존R6에 묶인 사후R7/254개 준비를 새R7 결과에 그대로 적용하지 않는다.

## 4GiB 전체검사 관찰·후속 R8와 267개 입력 준비 (2026-11-20)

**진행 확인:** 14:18:50 KST에 SDK4108과 실제 Java36920/생성FILETIME `134396246007494384`의 동일성·미종료를 재확인했다. 마지막14:18:26의 원시 BFS는 generated36,816,943/distinct6,996,532/queue1,380,739였다. 순간 working set1,542,205,440B·private1,656,283,136B는 당시 관찰값이며 lifetime 최대값이나 실측 최소 RAM이 아니다. 최종 시간 속성·정상 종료·독립 전체 판독은 아직 미완료다. 같은 실행을 유지하고 다른 Java/컴파일러/TLC/Lean/Linux 검사를 겹치지 않았다.

**독립 사후 도구의 새 연결 준비:** `scripts/temperature-rehash-postcheck-r8`의4파일을 새R7/4GiB 계약과 fixture에 연결했다. 이전 `temperature-rehash-postcheck-r7`은 이전R6/13GiB용 바이트 그대로 보존했다. [준비 기록](C:/Users/user/Desktop/SmartFactory/IDXHEAP4_20261120_b8912da3/postcheck-r8-source-preparation.json) SHA256은 `3fdd8e8cb2568e2a3ec661ad6b081594fd34d9871bad321c8c220756af953905`다. 원래78개 제어의 이름과 역할을 보존해 새 fixture에 연결하고, 이전13GiB 계약/fixture·오래된 profile receipt·누락된4GiB 설정 근거·계산뿐인 FP 생성·재사용 관문의 heap 범위 변경·오래된 sizing·다른 runtime budget을 거부할8개 조건을 더했다. **실제86회귀와 Linux source/FD는 NOT_RUN**이며 native Java가 끝난 뒤 수행한다. 양쪽 전체 의무의 실제 완료/독립 판독 없이는 Linux 관문을 열 수 없다.

준비 도우미와 새2소스의 명시 Ruff F·AST/구문 검사는 actual exit0이다. [별도 정적 판독](C:/Users/user/Desktop/SmartFactory/IDXHEAP4_20261120_b8912da3/postcheck-r8-static-readback.json) SHA256은 `b1d6bfc7ffc0801601e45214217b53b6fcf15b4696d97cf593eed747ea265cd9`이며 actual exit0이다. 이전4파일/새4파일과 현재R7 실행기7소스의 SHA를 재계산했다. 원래20함수 중14개는 AST가 같고, 나머지6개는 새 profile/FP 근거·엄격한 sizing·실행 경로/인수 연결을 바꿨다. profile 근거 reader1개를 더했다. controller/파일목록 함수는 경로 문자열만, 모델 인수 함수는 FP 비율 문자열 두 개만 바뀐 것을 독립 대조했다. **원래 Linux run 함수 전체 AST·4관문 순서/총120초·전후 각1800초·원래 모델/완료 기준은 유지**했다. 정적 준비가 실제 회귀/출처 검사 통과를 뜻하지 않는다.

**새 입력 목록 준비:** [현재267개 목록](C:/Users/user/Desktop/SmartFactory/BINDR7_20261120_6cc80a92/commit-input-readiness.json) SHA256은 `b49e1927a1f696d1781c20bbdbef57798aeaa3bd9005dcc5cb5bacb82eb02302`다. 이전254개를 모두 재해시해 유지하고, 새 profile/시험2개·R7 실행기7개·사후R8의4개를 더했다. 명시 후보200개·HEAD 공통 증명67개, backend25/scripts131/tla12/Lean99개다. 이 목록은 현재 검증 입력 후보의 보존 범위이며 실제 commit 결합이나 전체 작업 트리 감사 완료가 아니다. 원시 센서 자료/운영 파일을 추가 복사하지 않았고 새 source 사본도 만들지 않았다.

목록 준비·명시 Ruff F·[별도 native PS5.1 판독](C:/Users/user/Desktop/SmartFactory/BINDR7_20261120_6cc80a92/independent-readback.json)은 actual exit0이다. 판독 SHA256은 `7717164b6316db401db4e976e57c2c8bdbdaa12c88597568f399d9b2cb74ac53`이다. 267개 실제 SHA·새13개·역할200/67·참조 자료·보호4파일·실제index/HEAD를 대조했다. `read-commit-scope.ps1`로 판독을 재현할 수 있으며 기존 출력이 있으므로 새 출력 경로로 준비해야 한다. Git 명령은 읽기뿐이고 실제 index SHA `95eff91b18739fb568df8e6cfae8a99ff05ecfdcf65dda3632fe5cbdcbcf7707`, HEAD `6814593a52de015229c46fc7559663f99a4042f7`은 변하지 않았다. Git 저장/추출·객체/checkout 검산·267개용 최종 바이트 규칙·현재 source/model/projection/실제commit 결합은 아직 수행하지 않았다. 이전254개 도구를 새267개에 그대로 적용하지 않는다.

실제 source/FD와 최종 소스가 고정되기 전에는 목록을 최종 commit 증거로 쓰지 않는다. source가 바뀌면 새 목록과 영향 검사를 연결해야 한다. 이번은 검증 도구의 근거 결합/자료 목록 준비이며 제품 프로토콜·모델 전이는 바꾸지 않았다. 새 형식 모델은 추가하지 않았고 기존 형식 검증·후속86회귀·실제 native/Linux 조건을 유지한다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**이며 현재 shipped와 pair를 동시에 실행하지 않는다.

## 267개 바이트 보존 준비·읽기 전용 계산·도구 제어 완료 (2026-11-20)

**규칙 준비와 별도 판독:** [새267개 준비 묶음](C:/Users/user/Desktop/SmartFactory/BYTE267_20261120_b069ea5b/README.md)의 계획 SHA256은 `ef927a42aced0d2956676ea5c7bafd4268467cc815d4bdaca2c01594cb0b9e20`다. 정확한5규칙의 대상 수는25/131/12/3/96이며267개 경로의 중복은0이다. 실제 저장소에는 규칙을 적용하지 않았다. 준비·명시 Ruff F·[별도 PS5.1 판독](C:/Users/user/Desktop/SmartFactory/BYTE267_20261120_b069ea5b/policy-preparation-readback.json)은 actual exit0이다. 판독 SHA256은 `8f84cc809bbf91e5f8a241498be31acf349107f0f2eca89dc7b98f3db7def3e1`이다. 최초 판독은 PowerShell의 지역화 정렬과 원래 Python 문자순서의 차이로exit1이었다. 실패 reader 원문은 `policy-reader-attempt-r1`에 보존하고 reader의 정렬만 Ordinal로 맞췄다. 원래267개 source·계획·규칙 바이트와 정확한 바이트 대조 조건은 바꾸지 않았다. 보호4파일·실제index·HEAD는 유지했다.

**새267개 기본 변환 계산:** [읽기 전용 projection](C:/Users/user/Desktop/SmartFactory/BYTE267_20261120_b069ea5b/baseline-readonly-projection.json) SHA256은 `ebea957e44b3b081fa6805c169e860eb0a6cf2ae9a8c060411e1666e5eb4d17c`다. 실제268개 Git 읽기 명령은 모두exit0이었고,267개 중17개에서 정확한 CRLF→LF 변환이 관찰됐다. 기존254개 행은 모두 이전 계산과 같고 새13개 중 추가 변환은 `candidate_rehash_r7/invoke-rehash.ps1` 하나였다. 실제 index 생성/변경과 Git 쓰기는0회다. HEAD 루트 속성 원문과 필요한 하위 속성9개만 별도 참조 폴더에 뒀고, global/system 속성·사용자 filter/encoding 영향·fsmonitor를 차단했다. 원래300초 범위와 `hash-object`의 비쓰기 모드를 유지했다. source 파일의 사본이나 실제 Git fixture는 만들지 않았다.

[별도 내용/ledger 판독](C:/Users/user/Desktop/SmartFactory/BYTE267_20261120_b069ea5b/baseline-projection-readback.json) SHA256은 `9f812997717dccfd4e1ea5ca43b198aba95ce03611dad5d620767cfe07b54eff`다. 현재267개 내용·raw/변환 blob ID와 SHA·268개 저장 명령/입출력 hash·속성 참조9개·이전254개 행·보호/index 불변을 재계산했다. reader·명시 Ruff F는 actual exit0이었다. 이 판독의 Git 실행은0회이며 실제 index 객체·checkout 보존 검증은 아니다. `IDXHEAP4_20261120_b8912da3/project-baseline-r7.py`와 `read-baseline-r7.py`가 각각 계산/판독 도우미이고, 원문은 보존한 채 새 결과 폴더에 대해 준비해야 재실행할 수 있다.

**현재 범위의 Git 실행기·독립 판독기 준비:** [5소스 준비 기록](C:/Users/user/Desktop/SmartFactory/BYTE267_20261120_b069ea5b/tools-source-preparation.json) SHA256은 `7ef1b80e2aef08ae68fbed111d7bfaa644767ae6164176ecad877d21780fbaa4`다. 계약/R7 native consumer·사후R8 source·267개/실제17변환/268명령의 결합만 갱신했다. Git 객체 reader 클래스·index/행 parser·명령 순서와300초 예산은 AST로 유지 확인했다. 수용 조건은 원래 전체 native 두 의무·원래 실제 Linux source/FD·해당 reader/driver SHA를 계속 요구하며 작은 결과를 대신 받지 않는다. 실행기 SHA256은 `240fade82e4c65d979c78b0f0143679cae520941a8d4d2daac526f6cda8b1646`, 독립 판독기는 `4c652fc3a6106ac63a10382397d861c8d94e71fd7b9fe6d9e103595d5e0e3f9d`다. 이전 BYTE254 도구와 원시는 그대로 보존했다.

**실제 가벼운 제어 검사:** [메타데이터·CLI 기록](C:/Users/user/Desktop/SmartFactory/BYTE267_20261120_b069ea5b/metadata-checks-r1/result.json) SHA256은 `85d321af61f1bbb848acff295f1f678ccf540532098baa4042af084591d821ac`다. 수용14개·판독11개·기준목록4개의29개 검사·실패/오류/skip0·exit0과 명시5소스 Ruff F exit0을 확인했다. CLI 도움말0/0·필수 인수 누락 예상2·현재 작은 fixture를 전체 결과로 대입했을 때 예상1을 실제 확인했다. 마지막은 `Both full native conditions must be complete`에서 거부됐으며 전후 모두 Git fixture/명령 로그/checkout/실제 결과 폴더가 생기지 않았다. 전체 출력과 실제 종료를 읽었다. 이29개는 메타데이터 제어이며 사후R8의 실제86회귀·Linux source/FD나 제품/전체 모델 시험에 합산하지 않는다.

검사의 재현 명령과 실제 실행 순서는 위 묶음 README를 따른다. 현재 native shipped/pair 실제 완료와 독립 판독 → native Java0에서 사후R8 회귀/실제 Linux → 새 Git fixture → 실제 객체/checkout 독립 판독 → 현재 source/model/projection/실제commit 결합 순서를 유지한다. 실제 Git fixture와 정책 적용·commit 결합은 계속 NOT_RUN/NOT_EVALUATED다. 이 단계의 source는 바탕화면 도우미뿐이며 진행 중인R7 실행기 source와267개 입력은 바꾸지 않았다. 기존 복구 자료·제품/서버/VM·다른 앱·보호 파일·실제Git 상태도 변경하지 않았다. 제품/모델 전이를 바꾸지 않는 결합 작업이라 새 형식 모델을 추가하지 않고 기존 모델/형식 증명·도구 제어와 향후 실제 판독을 유지했다.

**전체 검사는 계속 실행 중:** 14:33:13 KST에 같은 Java36920/생성FILETIME `134396246007494384`의 미종료를 확인했다. 마지막14:32:27 raw는 generated59,755,139/distinct11,140,933/queue1,817,576이었다. 당시 순간 working set1,541,988,352B·private1,655,951,360B는 부분 관찰이며 전체 최대/최소 요구량이 아니다. SDK4108을 계속 관찰하고 pair를 겹쳐 시작하지 않는다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**를 유지한다.

## 실제 프로그램별 RAM 보조 관찰 시작 (2026-11-20)

**목적과 재사용 근거:** 현재 실행 중 앞으로 host RAM이 급증할 때 검증기 자체와 다른 앱의 사용량을 대조할 수 있도록 기존 읽기 전용 관찰기를 별도 연결했다. 새 profiler나 제품 코드를 만들지 않았다. 원래 [관찰기 자격](C:/Users/user/Desktop/SmartFactory/HMONQUAL_20261119_a61d3b40/verification.json) SHA256은 `9aa14a990710a988ee42e02fa1badfb4dfa8e1de1d39af4ac414dfd9791f7a80`이다. qualified source5개와 원시 근거를 합친87파일·4,309,748바이트를 재해시해 actual exit0으로 확인했다. 이전12시험·0skip·exit0과 실제 Windows2조건의 전체 로그/종료를 읽었다. 이12/2를 새로 실행했다고 세지 않는다. 현재 source `observe.py` SHA256은 `d956d1e3dd8bbc99176f94a7361734f4b8dbf45a661a92926f86656e0b33dfe9`이며 바꾸지 않았다.

**실제 연결 범위:** [별도 관찰 폴더](C:/Users/user/Desktop/SmartFactory/HMONR7_20261120_b1762a48/README.md)는14:43 KST에 준비했다. 관찰 대상 owner는 PowerShell이 아니라 **진행 중인 Java36920/생성FILETIME `134396246007494384`**이다. qualified reader가 해당 Java의 읽기/동기화 HANDLE을 유지하고 정확한 생성 시각으로 PID 재사용을 거부한다. Java가 종료되면 관찰기도 스스로 끝난다. 관찰기는 별도 SDK1571의 Python19820/생성FILETIME `134396270017218717`이며, 본 검사는 기존 SDK4108에서 그대로 계속된다. wrapper source SHA256은 `11261ef46be0d699b0232508f157a2bc7832018097564525612109551d7873a5`, [연결 기록](C:/Users/user/Desktop/SmartFactory/HMONR7_20261120_b1762a48/attachment.json)은 `7d6939c77e57fc83008aa6b3d5aae58664962e572b9aa328b2dfa9272f7c655c`다. 별도 wrapper는 qualified5소스를 읽기 잠금으로 유지한다.

최대6시간/64MiB이며, 표본 후 기본 대기5초·host 여유8GiB 미만이면 대기1초다. 실제 조회 시간은 표본 간격에 더해진다. host physical/system commit/cache/kernel과 앱 이름·PID·생성 시각·RSS/private만 읽고 상위12개 및 이전 표본 대비 private128MiB 이상 증가한 앱을 남긴다. 명령행·문서 내용·암호는 읽지 않으며 다른 앱·모델의 종료/중단/설정 변경 API를 호출하지 않는다. 타 프로세스 종료·읽기 거부·private 누락을 원문에 남기고, 타 앱 통계의 비원자성/시각 정밀도 한계 때문에 합계를 원자적인 host 계산이나 확정 원인으로 해석하지 않는다.

**준비/살아 있는 신원 대조:** [별도 연결 판독](C:/Users/user/Desktop/SmartFactory/HMONR7_20261120_b1762a48/attachment-readback.json) SHA256은 `3e1964de274cb8913719086cde836418d7dba8ad91f12d44886d94a4307f3bbb`다. 실제 Java/관찰기 HANDLE·정확한 시각·미종료·source/자격/연결 hash와 처음10개 완전 행을 대조했다. 앞부분32,714바이트의 길이/hash를 고정했으며 추가 중인 파일 전체의 최종 hash라고 주장하지 않는다. source5개를 재확인한 reader·명시 Ruff F는 actual exit0이다. 모델/관찰기의 최종 종료를 판독한 결과는 아니다.

**비용과 빠진 구간:** 해당 판독 순간 관찰기의 resident25,030,656B·private14,200,832B는 관찰기 자체의 부분값이다. CPU 비용도0이 아니다. 앞선14:45 신원 확인에서 누적CPU44.890625초/생존104.8803144초를 관찰했다. host 총량에는 이 보조 프로세스 비용도 포함되며 Java 자체 지표와 분리해야 한다.14:03에 시작한 본 검사의 앞 약40분은 이 기록에 없다. 과거 VoiceStudio 사건이나 현재 기록 시작 이전의 급증 원인을 소급 확정하지 않는다. 이 관찰로 원래6시간/각12시간·5.5GiB/host3GiB 보호선을 바꾸거나 최소 RAM을 확정하지 않았다.

Java terminal 뒤 `observation/result.json`의 원시 표본 최종 hash·owner 종료 시각·관찰기 실제 종료를 별도로 검산한다. `launcher-result.json`과 SDK1571의 actual exit도 확인한다. 관찰기OBSERVED/exit0은 메타데이터 종료일 뿐 주 모델의 성공이 아니며, 관찰 실패/부분 표본만으로 모델을 다시 실행하지 않는다. 주 모델의 원래 actual exit·최종 시간 속성·소유 정리·독립 판독이 계속 필수다. 기존 범용 HANDLE reader/프로세스별 표본 코드와 source를 그대로 사용했고 새 앱/모델 전이가 없어 형식 모델을 추가하지 않았다. 추가 연결의 위험은 PID 오인·진단의 미종료/비용·비원자적 합계 오해이며 위 실제 신원·자가 종료·한도/기존 자격·범위 분리로 다룬다. 현재 **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**다.

## 4GiB R7 전체 탐색 완료·최종 시간 속성 검사 시작 (2026-11-20)

같은 [실행 로그](C:/Users/user/Desktop/SmartFactory/IDXSHIP_58c2d362f979/shipped-small3/stdout-stderr.log)에서 **16:21:59 KST에 generated208,479,495·distinct36,202,260·queue0**을 확인했다. 이어서 두 시간 속성을 전체 상태 공간의72,404,520상태에 대해 검사하기 시작했다. 전체 탐색이 끝났다는 근거이며 시간 속성 검사 완료·모델 통과·실제 정상 종료를 뜻하지 않는다. 진행 중인 원시 로그에는 계속 출력이 추가되므로 이 시점의 파일 전체를 최종 hash로 고정하지 않는다.

16:23:26 KST의 OS 조회에서 SDK4108의 Java36920/생성FILETIME `134396246007494384`가 같은 프로세스이며 미종료임을 확인했다. 순간 working set1,785,851,904B·private1,892,040,704B는 최종 시간 속성 검사 중의 부분 관찰이다. 전체 최대 사용량이나 최소 RAM 요구량으로 해석하지 않는다. 이전 R6의 자원 상한 중단 기록도 그대로 보존한다.

원래 시간/자원 제한과 모델·입력·속성은 바꾸지 않았다. 실제 종료 코드·최종 시간 속성 완료·소유 프로세스 정리·독립 전체 판독이 나온 뒤 원래 singleton 두 조건을 순차 수행한다. 사후R8의86회귀/실제 Linux source·FD와267개 바이트/Git/source/model/실제commit 결합도 남는다. 이번 갱신은 단계 전환을 기록한 문서 변경이며 새 모델이나 시험을 실행하지 않았다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**를 유지한다.

## 4GiB R7 시간 예산 종료 검산·12시간 후속 실행 준비 (2026-11-20)

같은 R7 실행은 **20:03:00 KST에 최종 시간 속성 검사 중 시간 예산 소진으로 종료**됐다. 설정된 단계 예산은21,600초, 정리 예약은20초이며 실제 Java 단계는21,580.125초다. Java·제어 프로세스·외부 실행의 실제 exit는 모두1이다. 실패 원문은 `TimeoutError('Native checker stage time budget exhausted')`이며, 원래6시간 기록을 통과나 메모리 부족 판정으로 바꾸지 않는다. 전체 탐색36,202,260상태/queue0은 보존하지만 두 시간 속성의 전체 검사 완료는 없다.

[실패 전용 독립 판독](C:/Users/user/Desktop/SmartFactory/R7TIME_20261120_310d468c/timeout-stop-readback.json) SHA256은 `149306194b8fcfe6e4aeada17bd8e5a451fc45dbbfaa2a12f60c9105d25da75f`다. `read-timeout.py`·`run-reader.py`의 명시 Ruff F와 AST 확인, 실제 판독은exit0이었다. 총71,123개 근거의 전후 해시·35,545개 자원 표본·35,544개 선택 메모리 기록·실패 메모리 기록0·동일 PID/정확한 생성/종료 시각·실제 argv·소스/20 class의 전후 일치를 대조했다. 소유 작업 묶음의 잔류 프로세스는0이며 원래 Java·제어·보조 관찰 프로세스의 종료도 확인했다. 정상 성공 시 필요한 두 terminal 표본은 없으므로 성공 종료의 자원 증거는 미검증이고, graph/checkpoint 전체 inventory는 NOT_EVALUATED로 남긴다.

**실제6시간 관찰 범위의 비용:** 원래 HANDLE에 남은 lifetime 최대 resident는1,811,132,416B(약1.69GiB), 최대 private commit은1,919,590,400B(약1.79GiB)였다. 선택된 모든 원시 메모리 기록과 마지막 HANDLE의 분류에서5.5GiB 상한 초과는 없었다. 자원 표본의 host 가용 RAM 최솟값은12,161,351,680B이며3GiB 보호선 검사를 통과했다. 이는 해당 미완료 실행의 관찰값이며, 전체 검증을 끝낸 최소 RAM 요구량은 아니다.

보조 관찰도 실제exit0으로 끝났다.2,538행·8,229,123바이트의 전체 stream SHA256 `1172d6090f28d23e21bb9bae0297bf1eaff6103699c2fe8aba8aaa7dc673dba2`와 같은 Java 종료 시각을 검산했다. 타 프로세스 종료/읽기 거부 등1,006개 원시 읽기 오류를 보존했으며 비원자적 조회·진단 자체 비용·앞 약40분 누락의 범위를 유지한다. 이 관찰기의 정상 종료는 모델 성공을 뜻하지 않는다. 별도 OS 논리 I/O 누적 관찰은 입출력 활동을 확인한 메타데이터이며 실제 디스크 전송량·특정 함수의 병목 원인으로 확정하지 않는다.

**다음 실행 준비:** 같은 모델·범위·16불변식·두 시간 속성·공정성·Java/20 class·4GiB heap/FP0.17과5.5GiB/host3GiB 한도를 유지하고 shipped 계산 예산을12시간으로 둔 새 계약을 준비한다. 원래 singleton 두 조건도 기존12시간 예산을 유지한다. 새 실행기 경계 검사·소유 종료 자격·짧은 실제 fixture와 독립 판독 후 새 폴더에서 실행하며 이전 checkpoint를 복구하거나 기존 실패를 덮어쓰지 않는다. 아직 새 전체 실행은 시작하지 않았다. 파일 읽기 소스 검토만으로 캐시나 저장 구현을 변경하지 않았으며 함수별 실행시간 원인은 미확정이다.

이번 판독은 읽기 전용 근거 대조와 문서 갱신으로, 제품 큐·저장·종료 프로토콜을 바꾸지 않아 새 형식 모델을 추가하지 않았다. 기존 모델·전체 native·사후 회귀/Linux·바이트/Git/실제commit 조건은 계속 필수다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**를 유지한다.

## 12시간 실행기 예산 불일치 수정·R9 전체 검증 시작 (2026-11-20)

**R8 준비와 시작 거부:** Python 계약의 shipped 단계43,200초·부모44,400초를 준비했다. 기존72개와 추가6개 도구 검사는 최종78개·실패/오류/skip0·actual exit0이었다. [최종 R8 검사](C:/Users/user/Desktop/SmartFactory/R7TIME_20261120_310d468c/r8-metadata-r2/result.json) SHA256은 `278f022ac008731e3e4cad2a7241b10ff3a2492cde3f69098b6842551f8fec02`다. 앞선 비교 검사의 실패와 당시 시험 소스의 해시 검증 복원본도 보존했으며, 복원본을 당시 생성한 스냅샷으로 표현하지 않는다. R8의 소유 종료5조건과 실제 짧은 모델·독립 판독도exit0이었지만 이들은 shipped 분기의 실제 예산 전달을 검사하지 않았다. 전체 시작에서는 PowerShell의 `$expectedBudget`에 이전22,800초가 남아 **`FIXED_ACTION_BUDGET_REQUIRED`·실제exit1로 Java 생성 전에 거부**됐다. [실제 거부 출력](C:/Users/user/Desktop/SmartFactory/R7TIME_20261120_310d468c/r8-start-rejection-tool-result.json)과 원래 계약/7소스/짧은 결과를 보존했다. 짧은 검사의 성공을 전체 실행의 시작이나 완료로 계산하지 않는다.

**R9의 수정과 실제 회귀:** 실행한 R8 소스는 수정하지 않고 [새 R9 실행기](../../scripts/temperature-pair-verification/candidate_rehash_r9/invoke-rehash.ps1)를 준비했다. 실행 로직의 차이는 shipped 예산 확인값22,800→44,400초 한 곳이다. 나머지 wrapper 바이트와 모델·속성·Java/20 class·메모리 정책은 그대로다. 시험에서는 기존78개를 유지하고 실제 native PowerShell AST의 예산 식을 fixture/shipped/pair 세 분기에 대해 실행해 Python 계약과 대조한다. 이전 wrapper로 실제81개 중3개 실패를 재현하고 동시점7소스 스냅샷을 보존했다. [RED 결과](C:/Users/user/Desktop/SmartFactory/R7TIME_20261120_310d468c/r9-metadata-red/result.json) SHA256은 `f163707534aa7ad63863800511ba78b9944b013d6e7c2df9f8cdbf0a0639f9ab`다. 한 확인값을 수정한 뒤 [GREEN 결과](C:/Users/user/Desktop/SmartFactory/R7TIME_20261120_310d468c/r9-metadata-green/result.json)는 **81개·실패/오류/skip0·actual exit0**, SHA256 `e9d63ea4a36dc4fe4cebf47c6481e7e11de585174dd15aaa4459a19f2bb05543`이다. 전체 stdout/stderr와 종료 코드를 읽었고 명시 Ruff F도exit0이었다. [정확한 변경 대조](C:/Users/user/Desktop/SmartFactory/R7TIME_20261120_310d468c/r9-final-source-preparation.json) SHA256은 `f5054c7e54c107ce79e2cd9ffd9ebe6daccfdcaf1a6fe1534158c6c4c47803f0`이다. 현재 wrapper SHA256은 `a3901e5b33db3e988f861cf2fa1a9d420f7baeda43ccd8d3449b360363b5dd36`이며 시험 소스는 `b098a60e69da3dd70ef91596a1baf881444430419535b7536a5f03fe96886dfb`다.

**새 계약의 실제 사전 조건:** [R9 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_8fb2b45df6f3/contract.json) SHA256은 `d343ff3c537576cf0b81a2a33879db8dc452a9ffd2cd114cbabd37ed0c5512fc`이다. native PS5.1 Prepared와 [소유 종료5조건](C:/Users/user/Desktop/SmartFactory/TPAIR_LIFE_f159c9a780cf/lifecycle-result.json)은 actual exit0이었다. lifecycle SHA256은 `44434e09e7a02fc76d314fcbc2bbd71608d77da7c7ed56e08563000ecb8d50c1`이다. 정상0·비정상23·기한 중단1·자식 잔류 정리17·제어 프로세스 종료23의 실제 결과와 정리 잔량0을 새 계약에서 확인했다. 새 실제 fixture는 generated17,637·distinct5,916·queue0과 두 시간 속성11,832개 완료, Java/상위 실행exit0이었다. [별도 fixture 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_8fb2b45df6f3/fixture-readback.json)도 actual exit0이며 SHA256은 `61425c687ac3211664c3d0980c0ab6825a85354b6059f5ece56d477d1ebc825c`다. 전체 조건 완료 수는 여전히0이다. [실제 도구 반환 기록](C:/Users/user/Desktop/SmartFactory/R7TIME_20261120_310d468c/r9-preflight-launch-tool-results.json)은 SDK 출력의 기록이며 원시 stdout 바이트를 별도로 인증한 기록과 구분한다.

**현재 전체 실행:** 새 `IDXSHIP_ffb576e793e2`에서 SDK59159를 시작했고, **20:52:52 KST**에 생성된 Java25320/FILETIME `134396491720964695`를 OS에서 정확히 다시 확인했다. 20:54:36의 동일 프로세스는 generated3,092,576·distinct626,162·queue204,764의 진행 로그를 가지며 살아 있었다. 그 순간 resident1,117,532,160B·private1,249,058,816B는 진행 중 표본이다. 최종 최대값이나 전체 검사의 최소 RAM이 아니다. 이전 checkpoint를 재개하지 않았다. 모델·16불변식·두 시간 속성·공정성·workers8/fp17/seed와4GiB heap/FP0.17, 프로세스resident/private 각5.5GiB·host3GiB 보호선을 유지한다. 시간 예산 확장은 계산 허용 시간의 변경이며 알고리즘의 속도 개선으로 표현하지 않는다.

**후속 준비와 남은 순서:** [새 후속 R9](../../scripts/temperature-rehash-postcheck-r9/README.md)는 위 실제 계약/fixture·새 wrapper 경로와44,400초 예산에 연결했다. 기존86개 제어에 이전 R7/R8 계약·fixture 혼입과 이전 shipped 예산 거부4개를 더한90개가 정적으로 수집된다. [소스 준비](C:/Users/user/Desktop/SmartFactory/R7TIME_20261120_310d468c/postcheck-r9-source-preparation.json) SHA256은 `0c02908387936ab38e252b6d1f46ed5b829faa0a2cab942051ebd026c12d5b28`이다. 실제 차이·역치환·AST·Ruff F만 확인했으며 **90회귀와 실제 Linux source/FD는 NOT_RUN**이다. Linux 원래4단계/총120초·증거 사전/최종 검산 각1800초를 유지한다. 현재 native 실행과 겹쳐 새 Java/Lean/WSL 검사를 시작하지 않는다. 순서는 현재 shipped의 최종 시간 속성·정상 종료·독립 판독→원래 singleton 두 조건의 순차 전체 검사/판독→새 후속 회귀/실제 Linux source·FD→추가 소스를 포함한 새 바이트/Git/source/model/실제commit 결합이다. 이전267개 준비 목록은 이번 추가 소스를 포함한 최종 결합의 대체물이 아니다.

재현 근거는 `run-r9-metadata-red.py`, `run-r9-metadata-green.py`와 실제 계약/fixture CLI, 소스 스냅샷에 남겼다. 다시 실행할 때에는 새 출력 폴더를 준비하고 보존된 결과를 덮어쓰지 않는다. 위험은 Python/PowerShell 사이 예산 불일치와 과거 근거 혼입이며 실제 AST 실행·RED/GREEN·완전 바이트 대조·새 계약 결합으로 검사한다. 제품 프로토콜은 바꾸지 않아 새 형식 모델을 추가하지 않고 기존 한정 모델의 전체 검사를 유지한다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**다. 서버·VM·다른 앱·보호4파일과 실제 index/HEAD는 변경하지 않았다.

**추가된 실제 소스까지 포함한 후속 검산 입력 준비:** [새285개 목록](C:/Users/user/Desktop/SmartFactory/BINDR9_20261120_6824a0a8/commit-input-readiness.json) SHA256은 `bb138fb7589cf4827d1835ca5517f6ce81a9c0e52080bb45f7173f5dfcc1e2d2`다. 기존267개와 그 역할을 보존하고 실행한 R8의7소스·현재 R9의7소스·후속 R9의4소스를 더했다. 명시 후보218개·기준 HEAD 공통 증명67개이며 backend25/scripts149/tla12/Lean99개다. 추가18개를 기존267개와 중복 없이 확인했다. 현재 전체 Java 실행 중에 한 일은 원본 소스의 읽기·해시와 Git 읽기5명령뿐이며 source 사본·Git 쓰기·실제 index 변경은0회다.

준비 도우미의 명시 Ruff F와 [별도 native PS5.1 판독](C:/Users/user/Desktop/SmartFactory/BINDR9_20261120_6824a0a8/independent-readback.json)은 actual exit0이다. 판독 SHA256은 `7444c75d5c27beb9e6617d88a99f4f5441e67e3896fa391048d3f36c2059b577`이다. 실제285개 내용·18개 추가 수·218/67 역할·참조 해시·보호4파일·실제 index SHA/HEAD를 다시 읽었다. 재현 도우미는 `prepare-commit-scope-r9.py`와 새 목록 폴더의 `read-commit-scope.ps1`이며 현재 결과를 덮어쓰지 않고 새 폴더로 준비해야 한다. 목록 준비와 판독은 전체 모델·바이트 규칙·Git 객체/checkout·실제commit 결합의 완료가 아니다. 기존267개용 BYTE267은 과거 범위로 보존하고 새285개 범위에 맞는 바이트/Git 준비가 추가로 필요하다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행을 유지한다.

**새285개 바이트 규칙과 실제 읽기 계산:** 이후 [BYTE285 준비](C:/Users/user/Desktop/SmartFactory/BYTE285_20261120_6fe6650b/README.md)에서 새 소스 목록에 고정된5규칙을 만들었다. [계획](C:/Users/user/Desktop/SmartFactory/BYTE285_20261120_6fe6650b/byte-policy-plan.json) SHA256은 `5faf48c60b128c5fe485941d63c3faf0d0ecd22c331ee1ce142359311aca6569`다. 규칙별 대상 수25/149/12/3/96,285개 정확한 경로·중복0과 보호4파일·실제 index 불변을 별도 native PS5.1에서 확인했다. [규칙 준비 판독](C:/Users/user/Desktop/SmartFactory/BYTE285_20261120_6fe6650b/policy-preparation-readback.json) SHA256은 `b897413b63f0f1423f7a485849a95668a2d28f9c2342ce5f84f383a617d0d921`이며 actual exit0이다. 명시 Ruff F와 준비 도우미도exit0이었다. 정책 파일은 준비 폴더에만 있으며 실제 저장소에는 적용하지 않았다.

[실제 읽기 전용 계산 R2](C:/Users/user/Desktop/SmartFactory/BYTE285_20261120_6fe6650b/baseline-readonly-projection-r2.json) SHA256은 `a026f311dd45b5cda236ed50a939147cf1f84f393f5a637607d97047bae17080`다. 실제286개 Git 읽기 명령은 모두exit0이며285개 중19개의 CRLF→LF 변환을 확인했다. 기존267개 계산 행은 모두 이전과 같고, 추가18개 중 새 변환은 R8/R9 PowerShell wrapper 두 파일뿐이었다. 루트 HEAD 속성 원문과 실제 하위 속성9개, 총10개 참조만 별도 읽기 작업 폴더에 두고 global/system 속성·사용자 filter/encoding 영향·fsmonitor를 차단했다. Git 쓰기와 실제/격리 index 생성은0회다. 원래300초 예산 안에서18.062초에 끝났다. 첫 계산은 새 후속R9의 `.gitattributes`가 추가됐는데 기존 참조9개 가정을 유지해 Git 명령 전에exit1이었다. 원래 소스와10개 참조 폴더를 그대로 두고 [첫 거부 검토](C:/Users/user/Desktop/SmartFactory/BYTE285_20261120_6fe6650b/projection-r1-rejection-review.json)를 남겼다. R2는 참조 수를 실제10개로 확인하고 새 작업 폴더/출력명만 사용했다. 실패 결과를 덮어쓰거나 검사 대상을 줄이지 않았다.

[별도 내용·명령 기록 판독](C:/Users/user/Desktop/SmartFactory/BYTE285_20261120_6fe6650b/baseline-projection-readback-r2.json) SHA256은 `97042763c9d2643ae5f06d3d1f2ccc6edc09dd1a3a74b04db897c71cf1500511`이다. 현재285개 raw/변환 내용·blob ID와286개 저장 명령의 인수/입출력 SHA·실제 종료0·10개 속성 참조·이전267개 행·보호/index 불변을 재계산했고 reader/명시 Ruff F는 actual exit0이었다. reader 자체의 Git 실행은0회다. `R7TIME_20261120_310d468c/project-baseline-r9-r2.py`와 `read-baseline-r9.py`가 계산/판독 도우미이며 재실행은 같은 고정 소스와 새 결과 경로로 준비한다. 이 결과는 보존 규칙 준비와 비쓰기 계산의 판독이며, 실제 Git 객체 저장/checkout·새285개용 실행기/객체 reader·현재 source/model/실제commit 결합은 여전히 미완료다. 현재 전체 Java와 회귀/WSL/Lean을 겹쳐 실행하지 않았으며 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행을 유지한다.

**285개용 후속 Git 도구 준비·실제 메타데이터 제어:** 이후 새 범위의 실행기·독립 판독기와 제어3파일, 총5소스를 준비했다. [소스 준비 기록](C:/Users/user/Desktop/SmartFactory/BYTE285_20261120_6fe6650b/tools-source-preparation.json) SHA256은 `48b5e9d315dbc95a80c3fb53c21200de2a2cdd49addbc08b8a835c0b3af6c20e`다. 새 R9 계약/fixture·후속 R9 driver·285개/실제19개 변환/286개 읽기 명령의 결합만 변경했다. Git 객체 판독 클래스·index/행 parser·명령 순서는 AST로 유지 확인했고 원래300초 예산과 전체 native 두 조건/실제 Linux120초·증거 검산 각1800초 수용 조건은 그대로다. 실행기 SHA256은 `d7dade3a2243b828a7ffb4fe8fce7bb67bb676b612eea4e3f12bede1b4dc7a95`, 독립 판독기는 `b4a7da6afad09218745670a6623c90421c03be14c2f79d3407823c9774f26870`다. 이전 BYTE267의 소스와 결과를 수정하지 않았다.

[메타데이터/CLI 실제 검사](C:/Users/user/Desktop/SmartFactory/BYTE285_20261120_6fe6650b/metadata-checks-r1/result.json) SHA256은 `aafbd690ba00a66d9b06ec88aefe2ab0efbb1cae6f1e1a6453076f3f3b4ecaf2`다. 기존14개 수용·11개 판독·4개 실제 준비 계산 제어의29개를 유지했고 실패/오류/skip0·actual exit0과 명시5소스 Ruff F exit0을 확인했다. CLI 도움말은0/0, 필수 인수 누락은예상2, 현재 실제 짧은 fixture를 전체 결과 대신 넣은 경우예상1이었다. 마지막은 `Both full native conditions must be complete`에서 거부됐다. 전체 테스트 출력·여섯 명령의 stdout/stderr·실제 종료를 읽었고 전후5소스 SHA가 같으며 Git fixture·명령 로그·checkout·실제 결과가 생기지 않았음을 확인했다. 현재 Java와 겹쳐 실행한 것은 이 가벼운 메타데이터/CLI 거부 검사뿐이다. 후속 R9의90회귀·실제 Linux source/FD·전체 native·실제 Git 저장/객체/checkout을 수행한 것으로 세지 않는다.

실제 후속 실행 방법은 위 BYTE285 README와 각 CLI 도움말을 따른다. 소스 준비와29개 제어는 실제 whole8.3/최소 RAM의 완료가 아니다. 다음은 같은 전체 Java의 최종 시간 속성·실제 정상 종료·독립 판독이며 원래 singleton 두 조건→새 후속R9의 실제90회귀/Linux→현재285개 실제 Git fixture/객체 판독→source/model/projection/실제commit 결합을 계속 요구한다. 이 변경은 준비 도구의 출처 결합으로 제품 상태 전이를 바꾸지 않아 새 형식 모델을 추가하지 않았다. 모델의 범위·16불변식·시간 속성·공정성·시간/메모리 보호선과 보호4파일·실제 index/HEAD는 유지했다. 전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active다.

## R9 전체 탐색 완료·최종 시간 속성 검사 시작 (2026-11-20)

같은 [R9 원시 로그](C:/Users/user/Desktop/SmartFactory/IDXSHIP_ffb576e793e2/shipped-small3/stdout-stderr.log)에서 **23:06:45 KST에 generated208,479,495·distinct36,202,260·queue0**을 확인했다. 이어서 두 시간 속성을 전체 그래프72,404,520상태에 대해 검사하기 시작했다. 이 수는 두 분기의 검사 범위이고 새 고유 모델 상태가 두 배 생겼다는 뜻은 아니다. 전체 탐색 완료의 관측이며 최종 시간 속성 검사 완료·모델 통과·실제 정상 종료를 뜻하지 않는다. 진행 중인 로그에 출력이 추가되므로 현시점의 파일 전체를 최종 SHA256으로 고정하지 않는다.

23:07:53 KST의 OS 읽기에서 SDK59159의 Java25320/생성 FILETIME `134396491720964695`가 같은 프로세스이며 미종료임을 확인했다. 그 순간 resident1,807,769,600B·private1,905,225,728B는 최종 검사 중의 부분 관찰이다. 전체 최대값이나 최소 RAM 요구량이 아니다. `execution-result.json`도 아직 없으며 실제 종료·최종 두 시간 속성 완료·전후 소유 정리·독립 전체 판독을 기다린다. 이전 R7의 시간 예산 종료 기록은 그대로 보존한다.

기존 모델·입력·16불변식·시간 속성·공정성·12시간 단계 예산과5.5GiB/host3GiB 보호선을 유지했다. 이 기록은 단계 전환에 대한 문서 갱신이며 실행기/제품 소스나 운영 설정은 바꾸지 않았고 새로운 검사도 시작하지 않았다. 현재 실행의 실제 완료/판독 이후 원래 singleton 두 조건을 순차 검사하고, 새 후속R9의90회귀/실제 Linux source·FD,285개 실제 Git fixture/객체·현재 source/model/projection/실제commit 결합을 이어가야 한다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**를 유지한다.

## R9 최종 검사 중 Java 힙 부족 종료·실패 독립 검산 (2026-11-20)

R9는 **23:27:14 KST에 실제 Java exit3·외부 실행기 exit1로 종료**됐다. 원시 로그의 직접 오류는 `Terminating due to java.lang.OutOfMemoryError: Java heap space`다. 앞선 전체 탐색36,202,260고유 상태·queue0은 유지되지만 두 시간 속성 검사는 완료되지 않았다. 모델 반례가 확인된 결과도, 정상 통과도 아니다. Java 내부4GiB heap 조건이 이번 실행을 완료하지 못한 사실이며, 필요한 최소 RAM 또는 구체적인 할당 위치를 확정하지 않는다. `ExitOnOutOfMemoryError` 때문에 할당 위치의 stack trace는 **NOT_CAPTURED**다.

[실패 전용 독립 판독 R2](C:/Users/user/Desktop/SmartFactory/OOM_R9_20261120_946a0e7c/oom-stop-readback-r2.json) SHA256은 `9444dec034e1a3ee686cc7c9278e693debe36bbce703e2cd7b12c28877f8fcf3`이며 actual exit0이다. 원시34,381파일의 전후 SHA·전체16,837자원 표본·소유 메모리/재조회 기록·정확한 PID/생성 FILETIME·terminal UTC 범위·원래 입력/20클래스·flags/sizing 실제exit0·실패 Java actualexit3·상위job 정리 후active0을 검산했다. 시간 예산이나 프로세스 보호선에 의한 중단은 아니며 자동 재시도/체크포인트 복구는0회다. 최대 resident2,386,677,760B(약2.223GiB)·private commit4,559,974,400B(약4.247GiB)는 소유 HANDLE의 실행 전체 최대값이다. 종료 후 남은32KiB/77,824B를 실제 사용량으로 해석하지 않는다. 관찰된 host 여유 최소13,924,585,472B(약12.97GiB), 종료 시17,842,003,968B(약16.62GiB)여서 **이번 중단을 PC 전체 RAM 부족으로 분류하지 않는다.**

첫 독립 reader는 실패 시 `closure-after`도 없어야 한다는 잘못된 가정으로exit1이었다. 실제 `rehash_memory_capture.phase`는 종료 코드를 판정하기 전에 해당 소스 해시 기록을 남긴다. [R1 거부 기록](C:/Users/user/Desktop/SmartFactory/OOM_R9_20261120_946a0e7c/reader-r1-rejection.json)과 원래 소스를 보존하고 R2에서 실제 전후 closure의 내용/수명과 성공한flags/sizing inventory를 대조했다. 실패 모델의 success inventory는 원래 없으며 재구성하지 않았다. R2 reader SHA256은 `8d8c51da03078b56ee19c2cc3798453e80edce3ea398f3a39a6a3d68cfb829fd`, 명시 Ruff F와 reader는exit0·고정600초 안98.75초다. 재현은 원래 출력이 없는 새 결과 경로를 준비해 `backend/.venv/Scripts/python.exe -X utf8 -B <read-oom-r2.py>`로 하며, 기존 결과를 덮어쓰지 않는다.

사용자가 보고한 **11월19일14:38 전후 VoiceStudio 음성 생성 후 종료**는 이전 host 급증과 대조할 단서다. 해당 시각의 프로세스별 동시 기록이 없어 인과는 **PLAUSIBLE_NOT_VERIFIED**이며 이번11월20일 R9의 내부 heap 오류와 별개다. 앱을 임의 종료하거나 다른 업무 중단을 최소 RAM의 전제로 삼지 않는다.

다음은 마지막 시간 속성 경로의 실제 할당 원인을 좁히는 제한 진단이다. 현재 원시 자료/모델/20클래스/실행기는 수정하지 않고, heap·보호선·속성을 임의로 늘리거나 줄인 전체 재실행을 하지 않는다. 원인과 수정이 확인된 새 후보에는 필요한 자격과 새 전체 의무를 적용한다. R9에 연결해 준비한90회귀/Linux·285개 Git 도구는 준비 기록일 뿐이며 실패한 전체 결과를 통과로 수용할 수 없다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**를 유지한다.

## 마지막 단계 진단의 작은 그래프 재사용 경로 검산 (2026-11-20)

전체 탐색을 반복하기 전에 저장 그래프의 마지막 검사만 분리하는 [진단 준비 R3](C:/Users/user/Desktop/SmartFactory/OOM_R9_20261120_946a0e7c/replay-r3/README.md)를 만들었다. 원래 `LiveWorker` 두 개를 호출하며 모델/선택20클래스/원시 실패는 수정하지 않았다. TLC가 파일을 쓰기 모드로 열기 때문에 작은 fixture의 `nodes_0/1`·`ptrs_0/1` 네 파일만 새 시험 폴더에 복사했다. 운영 자료나 전체 백업이 아니다. 이 경로는 앞선 BFS의 객체 보유량을 재현하지 않아 **원래 전체 실패 원인·전체 메모리·최소 RAM을 단독으로 입증하지 못한다.** 큰 R9 그래프 진단은 아직NOT_RUN이다.

[작은 실행 기록](C:/Users/user/Desktop/SmartFactory/OOM_R9_20261120_946a0e7c/replay-r3/fixture-r3/result.json) SHA256은 `e42d92240a22790aeeea78f400b54aa1f26f0f8f57989641a8e7b1531c48070d`다. 컴파일exit0, 원래 JAR/선택 overlay의 작은 재검사exit0/0, 잘못된 개수·누락 파일은예상exit31/31이었다. 모두512MiB heap·명령별120초와 Java 비중첩/host10GiB 시작 확인 아래 순차 실행했다. 원본/복사 파일·Java/Python 소스·20클래스의 전후 SHA를 확인했다. [별도 원문/출처 판독](C:/Users/user/Desktop/SmartFactory/OOM_R9_20261120_946a0e7c/replay-r3/fixture-r3/readback.json) SHA256은 `406dd0e8e3a7c08e311f85a80424b2283ff0a0fe5e539da8d773af57d1690816`이며actual exit0이다. 다른 포인터 parser·실제 입출력/exit·복사 파일 불변·로드한 클래스 출처를 대조했고 두 Python 도우미의 명시 Ruff F도exit0이었다. 재현 명령/새 출력 경로 조건은 위 README를 따른다. 작은 진단 경로 시험을 기존 전체 관문의 추가 통과로 세지 않는다.

첫 준비R1은 설정 이름의 `.cfg`가 중복돼 그래프 읽기 전exit31이었다. R2는 모델 상태 수5,916을 양쪽 포인터 테이블 수와 같게 가정해 첫 분기에서exit31이었다. 두 소스/실패 로그를 보존하고 R3에서 포인터 바이트를 별도 계산했다. 분기별 고유 fingerprint는5,708/5,916이고 둘째 분기의 fingerprint/tableau 쌍은9,944개로 서로 다른 양이다. 새 기대값은 줄인 모델 범위가 아니라 실제 포인터 내용의 독립 계산값이다. 사전 `javap`의 한 번의exit1은 잘못 적은 `util.FP64` 조회로 보존했고 실제 `tlc2.util.FP64` API 및 포인터 codec 조회는exit0이었다.

코드에서 `MemIntQueue`의 보유량에 따른 새 배열 할당을 확인했고 R9의 해당 클래스 로드도 확인했다. **조사 경로일 뿐 실제 OOM 할당 위치는 미확정**이다. 큰 그래프의 제한된 외부 인덱스 집계·최소 입력 복사·고정 경로/소유 job/원래 자원 보호·별도 시간 예산과 작은 의도적 메모리 오류의 stack 수집을 먼저 검증해야 한다. 아직 큰 파일 복사나 큰 재검사, 새 검증기 개선 채택은 하지 않았다. 진단 harness는 원래 worker를 호출할 뿐 제품/검증기 상태 전이를 바꾸지 않아 새 형식 모델을 추가하지 않았으며 이후 구현 수정의 형식/회귀/전체 조건은 그대로다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**다.

## 큰 그래프의 제한 메모리 개수 계산·오류 stack 수집 준비 검산 (2026-11-21)

마지막 단계 진단의 선행 조건 두 가지를 실제로 마쳤다. [진단 도구·정확한 명령과 범위](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/README.md)에 따라 원래 포인터 파일을 읽기 전용으로 처리했다. fingerprint를64개 외부 파일에 나누고 한 조각씩 정렬하며, 입력2GiB/조각64MiB 상한을 적용했다. 전체 상태를 Python 객체 집합에 보관하지 않는다. 별도 reader도 원본 포인터 전체를 다시 해독해 조각별 SHA·길이를 맞추고 한 조각씩 고유값을 독립 집계했다. 원래 네 그래프 파일은 복사/변경하지 않았다.

작은 구성요소는 컴파일과11개 native 조건을 실제 검사했다. 네 양성은 signed64/0/중복/두 길이 offset·빈 입력·원래 작은 두 분기, 여섯 거부는 다른 SHA/잘린 입력/범위/정수 경계/64MiB 조각 초과다. 의도한32MiB 큐 오류에서는 `MemBasedSet.ensureCapacity → MemIntQueue.enqueueInt`의 stack과expected exit33을 회수했다. **이 의도적 오류는 원래 R9의 실패 지점이 확인됐다는 뜻이 아니다.** [구성요소 원문](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/components-r1/result.json) SHA256은 `f65650b0cd941d9649a5d222293de0768a8ad43bc099ec6e8fbe52e864314586`, [별도 바이트/원문 판독](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/components-r1/readback.json)은 `5323e8594e530d9929c5d224b2c718a358d0e7f5288f86d8bf037985b3117aa2`이며 도우미/reader actual exit0이다.

개수 전용 계약은1,431파일과 입력을 고정했다. SHA256은 `2a5a41b55d4a3e3bf3db1bad8083bea910502f7bbdbd6bd5bdb360516f391ac1`이다. 원래 소유 job 함수를 수정 없이 사용하고 normal/nonzero/deadline/descendant/제어기 이탈5조건의0/23/1/17/23과 정리 잔량0을 확인했다. [소유 제어의 별도 판독](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/native-controls-r1/readback.json) SHA256은 `a3eea536a2fd40bcfedcb5afc8f73bf7a557495417249eb1dec2061aef2594e6`이고 actual exit0이다. 준비0·잘못된 계약 SHA 거부1·실제 lifecycle0의 원문도 보존했다.

큰 개수 계산의 실제 작업은 `PTRCOUNT_a47e2cd1a47a`이며 양쪽 Java와 외부 job은actual exit0이다. 각256MiB heap·900초/부모2100초 진단 예산과 원래RSS/private5.5GiB·host3GiB·disk50GiB·artifact96GiB 보호선 안에서 순차 실행했다. controller는36.266초, [전체 독립 판독](C:/Users/user/Desktop/SmartFactory/PTRCOUNT_a47e2cd1a47a/independent-readback.json)은1800초 예산 안93.235초·actual exit0이었다. 판독 SHA256은 `783a4e8c99ffb9aaab6c9a73c07b75bde95057b43832c40360469557b5f833cf`다. 원시 포인터/64조각씩의 전체 내용, 자원48표본·소유 신원/수명·memory ledger·terminal UTC·실행 전체 peak·정리0과 전후 입력/소스 SHA를 확인했다.

|분기|포인터 레코드|고유 fingerprint|실행 전체 최대 resident|실행 전체 최대 private commit|
|---|---:|---:|---:|---:|
|0|36,150,856|36,150,856|116,346,880B|360,108,032B|
|1|56,213,736|36,202,260|127,803,392B|359,735,296B|

이는 **개수 계산 도구의 자원 관찰**이며 전체 모델의 최소 RAM이나 메모리 개선 완료가 아니다. 다음 copied-graph 진단의 기대값은 `36150856,36202260`이고 모델 전체 상태 수를 양쪽에 그대로 넣지 않는다. 실제 R9의 OOM 할당 지점은NOT_CAPTURED이고 큰 시간 속성 재현·필요한 최소 그래프 사본/소유 실행 결합은 남는다. heap/수치 기준·모델 속성·기존 실패는 변경하지 않았다. 순수 진단 파일 처리로 제품/검증기 상태 전이를 바꾸지 않아 새 형식 증명은 추가하지 않았으며, 실제 구현 수정의 형식/회귀/전체 의무는 유지한다. 이후 singleton·후속 회귀/Linux·Git/source/commit도 미완료다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**다.

## 원본을 보호한 큰 그래프의 마지막 단계 진단 실제 시작 (2026-11-21)

[새 진단 절차](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/REPLAY.md)에 따라 필요한 `nodes_0/1`·`ptrs_0/1` 네 파일10,463,438,660바이트만 새 `LREPLAY_959bf7d6e82f/graph`에 복사했다. TLC가 쓰기 모드로 여는 입력을 원본에서 분리하기 위한 최소 사본이며 전체 백업이 아니다. 원래 파일/선택20클래스/모델/이전 실패는 보존했다. [독립 준비 판독](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/replay-preparation-readback.json) SHA256은 `71fff09cff00cab73d6cfdd34feb14bc9b5705e1bd8524ee06b74107a7210155`이고actual exit0이다.1,446핀·원본/사본 전후 전체 SHA·정확한4파일·바이트/기대값을 재계산했다. 실제 Windows 핸들 시험에서 원본의 쓰기 열기는 sharing violation으로 차단되고 사본만 read/write 열기가 됐으며 바이트 쓰기는 하지 않았다.

진단 계약 SHA256은 `ade2c9616e5233114340c97da76293941ebb44283bc368759daaeeea86a2561b`다. phase7200초·parent7500초와 원래RAM5.5GiB/host3GiB/disk50GiB/artifact96GiB 보호선을 적용했다.4GiB heap은 유지하고 **진단에 한해** `ExitOnOutOfMemoryError=false` 및 `HeapDumpOnOutOfMemoryError=true`를 써 호출 위치/객체 덤프를 수집한다. 원래 full profile이나 판정을 바꾼 것은 아니다. [작은 덤프 시험](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/heapdump-component-r1/result.json) SHA256은 `4d1a33cb4c6e4e69f68689f64fae8161174158a92f1862f2d3690c15a11a0356`이고 의도한exit33·13,798,127바이트 HPROF/stack을 확인했다. 최초 wrapper 생성의 문자열 치환은 파일 생성 전 실패해 수정했으며 Java/기존 바이트는 실행·변경하지 않았다. 최종 PS parse·명시 Ruff F는exit0이다.

새 wrapper에서 원래 소유 함수를 바꾸지 않고5개 수명 조건을 실제 실행했다.0/23/1/17/23·정리0의 [독립 판독](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/replay-controls-r1/readback.json) SHA256은 `d798823d33cba468c07a34dac488a74fe627c52e37f03a78bbe462f1529055d1`이고actual exit0이다. 다른 계약 SHA와 원본 파일을 계획으로 넘긴 [사전 CLI 거부2건](C:/Users/user/Desktop/SmartFactory/LIVEDIAG_20261120_7297b804/replay-negative-cli-r1/result.json)은expected exit1/1이며 Java/phase 파일이 만들어지지 않았다. 준비0·계약 SHA 거부1·실제 lifecycle0의 전체 원문도 보존했다.

**00:25:36 KST에 SDK62412의 Java51204/생성 FILETIME `134396619365681309`가 실제 시작됐다.**00:31 전후 읽기 핸들로 같은 생성 시각·미종료를 재확인했다. 그 표본 resident815,759,360B·private1,151,692,800B는 진행 중인 한 번의 OS 읽기이며 최종 최대값이나 최소 RAM이 아니다. 현재 포인터 테이블을 구성하며 시간 속성 최종 결과·오류 위치·정상 종료는 아직 없었다. 같은 SDK/소유 신원을 관찰하고 관찰 지연 때문에 새 실행을 시작하지 않는다.

이 진단은 앞선 BFS 객체 보유량을 재현하지 않고, 사본의 크기 확인을 위한 포인터 재구성과 worker의 재구성도 수행하므로 원래 전체 실행과 비용/인과를 직접 등치하지 않는다. 결과가 나면 실제 terminal/소유 정리·자원/클래스·원본/사본 불변과 stack/dump의 독립 판독을 해야 한다. 준비한 `read-replay.py`는 lint만 마쳤고 실제 terminal 판독은NOT_RUN이다. 전체용 `k.class_origins`의 TLC main 전제는 유지하고, 새 진단 reader는 별도 entry point와 실제 overlay/JAR 출처를 검사한다. 제품/검증기 상태 전이는 바꾸지 않아 새 형식 모델은 추가하지 않았으며 실제 구현 수정의 형식/회귀/원래 전체 의무는 남는다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**다.

## 사본의 두 포인터 테이블 대조 완료·원래 worker 단계 진입 (2026-11-21)

같은 진단 로그에서 `DIAGNOSTIC_GRAPH_READY branches=2 distinct_per_branch=36150856,36202260 initial_states=1 fp=17`을00:40:12 KST까지 관찰했다. 이는 사본의 두 포인터 테이블을 실제로 재구성해 독립 계산값과 맞춘 결과다. 최종 시간 속성 완료·모델 통과는 아니다. 같은 `classload.log`의823059ms `LiveWorker` 출처는 검산한 `STACKJOIN_20261120_c264e871/classes-overlay/`였고 원래 worker를 호출하는 단계로 넘어갔다.

00:41:13 KST의 읽기에서 SDK62412가 계속 실행 중이며 Java51204/생성 FILETIME `134396619365681309`의 동일성·미종료를 OS 핸들로 확인했다. 그 표본 resident828,723,200B·private1,155,244,032B는 진행 관찰이다. 원래 R9의 OOM 할당 위치, 이 진단의 최종 결과/정상 종료·독립 terminal 판독은 아직 미완료다. 새 실행·heap 변경·다른 검사기는 시작하지 않았으며 원래 보호선과 source/model을 유지한다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·목표active**다.

## 사본 진단의 BitVector 읽기 OOM·독립 종료 판독 완료 (2026-11-21)

같은 Java51204는 00:59:26 KST 전후 실제 exit31로 종료됐다. 외부 wrapper/SDK62412의 exit0은 오류 수집·소유 정리 완료이며 모델 통과가 아니다. [독립 판독](C:/Users/user/Desktop/SmartFactory/LREPLAY_959bf7d6e82f/independent-readback.json) SHA256은 `c80d3b46464221e3e5430214691cfd30ad0dbdca7bc9808ee87ff8af7ca2bf11`이다. reader actual exit0·80.14초로 3,940개 자원 기록·정확한 PID/생성/종료 FILETIME·held-HANDLE 메모리·실제 클래스 출처·원본/사본과1,446핀 불변·소유 잔량0을 대조했다. 재조회0이며 표본 host 여유 최저는15,876,050,944바이트(약14.79GiB)였다. lifetime peak resident1,994,563,584B/private4,555,706,368B이며 종료 후32,768/77,824B를 실행 중 사용량으로 해석하지 않는다.

실제 stack은 `BitVector.read:214 → GraphNode.read:388 → AbstractDiskGraph.getNodeFromDisk:246 → LiveWorker.checkSccs:351`이다. [호출 원문](C:/Users/user/Desktop/SmartFactory/LREPLAY_959bf7d6e82f/replay/stdout-stderr.log) 최종 SHA256은 `d4a5fee3afa7bffa40ef8c0771567679d1cccae4c8cefcf1e71cb7886877c37c`이며, [HPROF 덤프](C:/Users/user/Desktop/SmartFactory/LREPLAY_959bf7d6e82f/replay/allocation-oom.hprof)는1,291,014,106바이트·SHA256 `d1d466aebfcff9f9ba4558a7cdc837b9329339c6e0c88993bed4080d873225eb`다. 고정 JAR의 실제 `javap`에서 `BitVector.read`가 파일의 Nat 길이로 `long[]`을 할당하는 지점을 확인했다. 큐 성장 가설은 실제 실패 위치가 아니므로 그 가설만으로 큐 구현을 바꾸지 않는다. 다음은 제한 메모리의 덤프 판독과 파일 위치/요청 길이 대조다. 잘못된 길이·그래프 손상·포인터 오류 여부는 아직 미확정이다.

원래 R9는 할당 stack을 수집하지 않았으며, 사본 진단은 앞선 BFS 객체 수명 전체를 재현하지 않는다. 따라서 이번 재현을 원래 R9의 동일 원인 확정이나 최소 RAM으로 확대하지 않는다. VoiceStudio 실행 후 종료는11월19일 host 급증의 사용자 제공 단서로 유지하고 프로세스별 동시 기록이 없으므로 인과는 `PLAUSIBLE_NOT_VERIFIED`다. host 여유가 있었던 이번 내부 heap 오류와 분리한다. 모델/선택 클래스·제품/서버/VM·다른 앱·원래 실패/보호 파일을 변경하거나 전체 모델을 자동 재실행하지 않았다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**다.

## 덤프의 실제 요청 길이·원래 저장 그래프 구조 불일치 확인 (2026-11-21)

[읽기 전용 분석 묶음](C:/Users/user/Desktop/SmartFactory/HEAPREAD_20261121_d081f635/README.md)에 목적·범위·원문·재현 방법을 정리했다. HPROF 전체를 객체 그래프로 적재하지 않고 metadata/root와 선택84개만 보관했다. 32/64비트 ID·상속·잘림/형식/큰 길이 거부7개, Nat/포인터 경계4개, 파일 framing/EOF/상한7개의 **18개 진단 도구 시험·실패/오류/skip0·actual exit0**과 최종 소스의 명시 Ruff F exit0을 확인했다. 제품 회귀나 모델 통과 수에 합산하지 않는다. 첫 prefix 도구와 실행 원문을 유지하고 R2에서 마지막2바이트의 정상 short Nat 처리 및 별도60m/600초 진단 경계를 명시했다. 원래 모델·전체 검사 범위를 바꾼 것이 아니다.

[선택 덤프 판독](C:/Users/user/Desktop/SmartFactory/HEAPREAD_20261121_d081f635/selected-objects-r1.json) SHA256은 `881ae9adca7f357e698e83ae6b8d1587fdd050c892eed4f698b6a040bf3305e9`다. 실제 exit0·36.297초·reader peak resident31,588,352/private22,974,464B였다. 실패 thread의 `BitVector.read` frame이 참조하는 RAF는 `nodes_1`이며 커서4,318,184,366, 해당8,192바이트 heap page와 실제 파일 page가 전부 일치했다. 실제 Nat `e126dc6b`는517,546,901개의 long, payload4,140,375,208바이트로 해석된다. [원래 포인터 전체 대조](C:/Users/user/Desktop/SmartFactory/HEAPREAD_20261121_d081f635/pointer-file-correlation-r1.json) SHA256은 `45db7f19c50216dd8948af5a0a65cf0cbe784c59dbaf6cde124c372dfccb14c1`다.56,213,736개를 해독한 actual exit0·79.766초에서 같은 key의 원래 포인터4,318,184,236과 실패 시 시작 위치가 같았다. 해당 위치에서 해석한 record 끝8,458,559,574는 실제 파일5,610,162,036바이트를 넘어간다. 사본 worker가 원래와 다른 포인터를 고른 것으로 처리하지 않는다.

[순차 구조 판독 R2](C:/Users/user/Desktop/SmartFactory/HEAPREAD_20261121_d081f635/graph-framing-r2.json) SHA256은 `e391d6e4af23a18f72de28919035bb060343dd83c7d9b3157438921e958957ca`, actual exit0·87.172초다. 첫 불일치까지 각각12,918,770/22,026,457개를 순회했다. actual exit0은 불일치 수집 완료이며 그래프 정상이나 모델 성공이 아니다.

| 분기 | 첫 불일치의 0-based record | 원래 노드 포인터 | 해석된 neighbor int 수 |
|---|---:|---:|---:|
| 0 | 12,918,769 | 1,219,026,868 | 2,081,226,752 |
| 1 | 22,026,456 | 2,351,464,388 | 1,362,100,224 |

두 경우 모두 앞 record의 계산상 끝과 다음 raw 포인터는 같았으나, 그 위치의 다음 배열 길이가 파일 범위를 넘었다. 뒤의 나머지는 이 순회에서 평가하지 않았으며 전체 손상 범위·생성 원인·원래 R9의 할당 위치는 미확정이다. RAM 증설이나 큐 교체를 먼저 채택하지 않고 **그래프 생성/쓰기 경로에서 구조가 처음 어긋나는 조건을 작은 native 재현으로 좁히는 것**이 다음 일이다. 별도 재현의 명백한 잘못된 길이 문제와 다른 큰 배열의 정상 보유량을 구분한다. 이 파일들은 개발 검증기의 중간 자료이며 서버의 온도/CSV/이미지 자료가 아니다.

[raw witness 별도 판독 R2](C:/Users/user/Desktop/SmartFactory/HEAPREAD_20261121_d081f635/raw-witness-readback-r2.json) SHA256은 `1fe7b63691398358f1016c3d1d94fc6815760879497a50cb27910b2e401bf926`이다. actual exit0·18.891초로 raw HPROF header/필드·page/Nat·두 불일치와 직전4개 record·raw 포인터를 다시 읽고, 원본/사본8파일의 전체 SHA·선택20클래스·R9 계약/input 핀의 모델/cfg·18시험의 최종 소스 불변을 확인했다. prefix 전체를 별도 재순회하거나 heap의 모든 의미를 검증한 결과는 아니다. 최초 reader는 복사 모델/cfg가 진단의 직접 핀에 있다는 잘못된 가정으로 KeyError/exit1이었다. 원문/실패를 보존하고 R2에서 SHA로 고정된 원래 R9 계약의 `input_pins`를 참조했다. 실행된 source나 원래 입력·판정을 덮어쓰지 않았다. 실제 source/명령/종료 원문은 묶음의 console receipts와 각 tests.log/result.json을 따른다.

위 변경은 제한된 read-only 진단·증거 해석이며 제품/검증기 전이·큐·저장·Count/TTL·커서를 수정하지 않았다. 새 형식 모델을 추가하지 않았고, 이후 실제 수정에는 원래 형식/회귀/전체 두 native 조건을 유지한다. 실제 Git index·HEAD와 보호4파일도 원래 SHA를 유지했다. 서버/VM/설치/백업/다른 앱 종료는 하지 않았다. **전체 조건 완료0·최소 RAM NOT_VERIFIED·U04/8.3 진행·Task26/1/18·목표active**를 유지한다.


## 고정 TLC checkpoint 순서 결함 재현·별도 수정 후보 검증 (2026-11-21)

실제 고정 JAR의 `ModelChecker.checkpoint()`는 queue/trace/FP의 `beginChkpt` 뒤에 worker를 먼저 재개하고, 그 뒤 intern table과 liveness graph의 `beginChkpt`를 호출한다. 실제 `AbstractDiskGraph.addNode`는 포인터를 게시한 뒤 노드 본문을 쓴다. 따라서 worker가 다시 쓰는 도중 두 파일 위치를 서로 다른 경계에서 저장할 수 있다. [당시 소스 사본](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/ModelChecker.stock.java)의 SHA256은 `cd905a8c59acf88fef2d60a8c680b770b82c90aee7218fb333a658301260430d`이며 원래 checkpoint는705–727행이다. 소스 사본과 고정 JAR 전체의 빌드 동일성을 주장하지 않고 실제 class 바이트와 메서드 호출로 확인했다. 현재 upstream의 begin-before-resume 순서를 별도 overlay로 옮기며 원래 JAR은 수정하지 않았다.

[후보 빌더·사용법](../../scripts/temperature-pair-verification/checkpoint-order/README.md)은 고정 원본 class SHA256 `a5f49038dfc96ecff1f7e325895126215c2e8870006a87f67d8871992ffaec65`만 받는다. 25,412바이트 class에서 checkpoint의 기존 resume9바이트와 begin26바이트 순서를 바꾸고 line PC·StackMap만 보정한다. Code 길이124, Java8 class version, 상수 풀, 다른 메서드와 분기 명령 바이트는 유지한다. 후보 SHA256은 `414baf75374d763ad8e0c23608033bdfb1f5777aa9fba65fb74ffbe3a2d4fbb1`이다. 원래 분기47의 목적지는 새 resume 시작59이며, 두 StackMap 절대 위치는59/117이다. PC 변경은 단순 상수 더하기가 아니라 두 인접 구간의 순열이다.

실행별 새 폴더는 `C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1` 아래다. 기존 graph/실패/20클래스/JAR/제품/서버/VM/보호 파일은 변경하지 않았다. 아래는 서로 다른 검증 범위이며 개수를 합산하지 않는다.

| 검증 | 실제 결과와 범위 |
|---|---|
| Python 빌더 |7개·실패/오류/skip0·actual exit0. 고정 입력/구조·수정된 입력/중복 실행·비허용 바이트 변경 거부 |
| 결정적 실제 메서드 fixture |컴파일0. stock-live와 selected20-live는 partial checkpoint를 검출한 **expected exit41**. 수정-live/수정+selected20-live·두 no-live는exit0. `-Xverify:all`에서 잘못된 StackMap은VerifyError/expected exit1 |
| 노드 쓰기 대응 |latch로 나눈 primitive 쓰기가 실제 `GraphNode.write`와40바이트 전부 일치. stock은 snapshot node6/ptr16, 완료 후node40. 수정은 worker 재개 전node0/ptr0. queue/trace/FP만 fixture stub이며 RMI 생성은 생략 |
| checkpoint 순서 TLA |정상8/8·도달11/11·총1,170상태·actual exit0. 의도 오류10/10검출·actual exit0. 원래9속성 각각의 탐지와 도달 변이 포함 |
| PC 산술 Lean |32선언·actual exit0, 의도 오류12/12검출·actual exit0. 공유 프로젝트 전체2,093선언·sorry/새 axiom 없이actual exit0. 15개 theorem body의 일반 Nat 경계와1,380개 유한 tuple을 구분 |
| 실제 바이트 독립 판독 |Lean의124 byte PC·16 line PC·3 branch/frame/region 행으로 class 전체25,412바이트를 독립 재구성. native 원문/실제 출처·정리·formal 전체 로그와 최종 소스 SHA까지actual exit0 |

[최종 독립 qualification](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/qualification-readback-r1.json)의 SHA256은 `3dec5aacc07769c3dc710c3980f0ea3c8007aec572c1bb3573eaf7a3d1b8e75c`다. 연결된 native R2는 `3cb64dd146718dd743b219fc4f0e7a0db159fa0965601f6aed239fe3d9e3a74e`, 최종 TLA matrix는 `5f23f6f18826d402b67d0b690a5adc055b9de445be588f85e6d742fd3be9dddb`, TLA mutations는 `5bb5daa2cd9e1b734e28f54b28d714719e030b5f666889f2f41a938101848f03`다. Lean named/변이/whole 결과 SHA와 전체 stdout SHA는 qualification에 기록했다. 주 담당자가 전체 로그를 다시 읽고 exit/소스·원문을 검산했으며 다른 담당자의 통과 보고만으로 수용하지 않았다.

위험은 worker 재개와 영속 snapshot/commit의 동시성·소유권이다. [TLA](../../tla/VerifierCheckpointOrder.tla)는 최초 정상 suspension barrier, worker1/2/3·graph1·기존 record0/1·각 worker 후속 쓰기 최대1회·두 liveness 분기와 유한 성공 IO를 가정한다. 반복 checkpoint 전체·예외/충돌·파일시스템 durability는 증명 범위가 아니다. [Lean](../../lean/Model/CheckpointBlockRotation.lean)은 구간 회전의 순열/역함수·PC/branch/frame·u2 범위를 증명하며 builder parser/JVM 전체를 증명하지 않는다. stock 실제 native 반례는 `reproduced`, 나머지 의도적인 순서/산술 변이는 `model-only`다. **기존 R9 graph 손상이 정확히 이 경로에서 생겼는지는 `unresolved/NOT_VERIFIED`**다.

실패 이력도 보존한다. 첫 Lean freeze의 reserved binder `prefix`는 `pre`로 바꾼 뒤 R2 freeze를 수행했고 이미 동결한 속성을 수동으로 재작성하지 않았다. 초기 TLA 변이 검사에서 assignment RHS의 괄호 누락을 찾아5개 RHS 괄호만 수정하고 같은 matrix/속성/경계/변이로 재검사했다. WSL 기본 java 부재와 설치 스킬의 CRLF 실행 문제는 실제 존재하는 고정 portable JDK 및 기존 검산된 LF 실행 adapter로 해결했으며 설치된 스킬/환경을 바꾸지 않았다. 최종 검사는 모두 순차 실행했고 Linux process-group 정리0/host3GiB/process5.5GiB 보호를 검산했다. 실제 formal 명령과 frozen source는 각각의 `lean-*`, `tla-*` 폴더에 보존했다. 재실행은 README와 스킬의 명령을 사용하되 새 결과 경로로만 수행한다.

## 실제 작은 엔진의 반복 checkpoint·비어 있지 않은 저장 경계 독립 검산 (2026-11-21)

결정적 fixture 외에 [실제 엔진용 요청기](../../scripts/temperature-pair-verification/checkpoint-order/PeriodicCheckpointProbe.java)를 추가했다. 이 요청기는 최대30초 동안5ms마다 checker monitor 안에서 `forceChkpt(); notifyAll()`만 호출한다. 실제 `doPeriodicWork/checkpoint`는 기존 한 coordinator만 수행하며 queue/graph에 직접 접근하지 않는다. 원래 진행 대기/초기 대기를 깨우는 **진단 전용** 경로다. 요청 횟수는 합쳐질 수 있어 checkpoint 완료 횟수로 세지 않는다. 원래 전체 실행의 `-checkpoint 1`이나 model/cfg/속성/공정성은 바꾸지 않는다.

실제 명령은 native PS5.1의 `invoke-periodic-r3.ps1 -PlanSha256 f34d31dd82f0bf0019563524494256cee2a64333441a2233a35409eb564f239b`였다. 새 `periodic-r3`에서 원래 owned helper를 수정 없이 사용했고 compiler128MiB·각 Java256MiB·worker8/fp17/seed-4685286266038446160·각120초/부모600초·진입RAM10GiB·runtime host/commit3GiB·RSS/private각2GiB·원래 paging/UTC/디스크 보호로 순차 실행했다. 모델/CFG는 원래 R9의 `TemperatureOutputHandover.tla`/`direct1.cfg`이며 새 모델·축소한 속성을 만들지 않았다. `GraphNode`/`TLCGlobals`는 반드시 원래 JAR, 수정한 `ModelChecker`만 후보 출처임을 실제 classload에서 대조했다.

| 실제 역할 | Java/모델 결과 | 완료 checkpoint | 마지막 보존 checkpoint 두 분기 | 최종 전체 graph |
|---|---|---:|---|---|
| stock 원본 |exit0·BFS5,916/queue0·두 temporal11,832 완료|22|**둘 다 불일치**: saved node 끝을 넘어 다음 노드를 가리키는 포인터 존재|각5,708/9,944레코드·정상 경계 |
| 기존 selected20 |동일 작은 모델·exit0|25|**둘 다 불일치**|각5,708/9,944레코드·정상 경계 |
| 수정+selected20=새21 후보 |동일 작은 모델·exit0|30|두 분기 각각5,653/9,743레코드·node333,612/626,632바이트와 ptr90,448/155,888바이트가 완전한 동일 레코드 경계|각5,708/9,944레코드·정상 경계 |

**원본/기존20의 Java exit0을 checkpoint 정상으로 수용하지 않는다.** 예를 들어 stock 분기0은 node335,232바이트에서 snapshot이 끝나지만 보존 ptr91,184바이트에는 해당node 끝부터 읽어야 할 항목까지 들어 있다. selected20 분기0도node321,420/ptr86,288에서 같은 구조를 보였다. 이 진단은 실제 정상 쓰기의 commit 파일 불일치도 재현했다. 최종 저장 graph는 세 역할 모두 정상이므로 이 작은 실행으로 원래 큰 R9의 최종 graph 손상 원인까지 확정하지 않는다. 원본 실패는 보존하며 원래 그래프를 복구하거나 checkpoint 재개 통과로 치환하지 않는다.

[독립 원문 판독 R3](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/periodic-readback-r3.json) SHA256은 `860e7a91da12c49b23709f1566b5cf24cc8cee359684c31085db44755d1edc6f`, actual exit0이다. 모든 raw 파일 전후 SHA, 고정33핀, 실제 명령·소유 신원·terminal UTC/메모리·자원 순서·최종 job잔량0과 class 출처를 대조했다. 마지막 commit의 **비어 있지 않은 prefix 전부와 최종 graph 전부**를 독립 Nat/포인터 parser로 해독했으며 잘림/범위/불연속/잔여 바이트 등8개 의도적 손상은 모두 거부했다. 나머지29개 중간 commit을 각각 보존·판독했다고 주장하지 않는다. 이 진단의 최대 resident262,828,032/private442,724,352바이트와 host 여유 최저16,539,336,704바이트는 compiler/작은 모델의 범위이며 큰 모델의 RAM 요구량이 아니다.

첫 실행기 R1/R2는 원래 owned helper가 만든 `stdin.empty` 및4개 격리 환경 디렉터리를 준비 상태 판정에서 누락해 **Java 실행 전** 각각exit1이었다. 원래 소스/계획/실패/정리0을 보존하고 R3에서 helper의 실제7개 초기 항목을 정확히 대조했다. 첫 reader R1은 baseline을 자기 자신과 비교해 증가 시각 guard가 거부했고, R2는 원본 checkpoint의 실제 잘림을 발견해exit1이었다. 해당 reader 바이트는 보존했다. R3는 baseline margin과 실제 이웃 표본을 구분하고 원본/기존20의 불일치를 **재현된 실패로 기록**하며 수정 후보의 모든 저장 경계는 계속 엄격히 요구한다. Java를 다시 실행하거나 원문/실패를 수정하지 않았다. 명시 Python Ruff F와 wrapper PS parse는exit0이다.

**다음 채택 조건:** 기존 R9 계약/postcheck는 정확히20개 liveness 클래스만 받으므로 새 후보21개를 끼워 넣지 않는다. 원래20개 SHA가 그대로이고 추가 class가 위 고정 `ModelChecker` 하나뿐인 새 조합 영수증·계약/회귀를 만들고, checkpoint 이외 메서드/상수 불변과 위 실제 checkpoint qualification을 연결한다. 기존 parity5+gate56은 checkpoint 미실행·동일 입력/JAR/경로로 확인한 **조건부 재사용** 근거이지 새21개의 실제 재실행61건이 아니다. 새 계약과 결합한 lifecycle/flags/sizing/작은 fixture, 원래 shipped와 두 단독 시간 속성 전체 완료·독립 판독, Linux/source/FD·현재 source/model/실제commit 결합이 모두 남는다. **full_adoption=false·전체 조건 완료0·minimum_ram=NOT_VERIFIED·U04/8.3진행·목표active**다.


**판독 보강·새21 조합 확인:** 읽기 전용 검토에서 R3가 명령 일부와 세 클래스 출처만 필수 검사한 점을 확인했다. 실제 원문에는 누락/다른 출처가 없었으며 새 [독립 판독 R4](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/periodic-readback-r4.json)는 역할별 **전체 argv** 및 TLC/기존 tableau/LiveWorker 출처까지 필수로 대조했다. SHA256은 `718cfaab78d2a331bb69b3bac1476441b2e62cb0d77d2cc14d3c73aaf0e3cd17`, actual exit0·Ruff F exit0이다. 원래33핀·172개 실제 파일 집합/해시와 두 branch의 마지막 commit/최종 전체 graph를 다시 읽었고 Java를 반복하지 않았다. R3와 원문은 보존했다. 이후 새 계약은 R4의 강화 범위를 결합한다.

별도 [21개 바이트 조합/조건부 재사용](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/composed21-r1/readback.json) SHA256은 `0e2ee34b59120a9bf06237ec1e38e1e714714ddc3da13c0efd0d4cd84202c114`다. 원래20파일을 재컴파일 없이 새 폴더로 복사하고 고정 ModelChecker 하나만 추가했다. 원래20과 새21의 정확한 파일 집합/해시를 모두 맞췄다. 앞선 parity5/gate56의 실제 command/execution/stdout/classload244개 원문과 고정141개 입력(80TLA/61CFG)도 전후 해시를 재대조했다. 이전61개 명령/입력에는 checkpoint/override 호출이 없고 두 필수 원래 class 출처122개가 일치했다. 최장25.938초/163.297초는 기본 checkpoint1,800.042초보다 짧으며 기본 cleanup checkpoint도 비활성이다. 기존 실행 환경의 JVM override 제한과 변경되지 않은 checkpoint 이외 바이트를 함께 가정한 조건부 재사용이다. 새21로61건을 다시 실행했다는 뜻이 아니다.

[최종 조합의 별도 독립 결합](C:/Users/user/Desktop/SmartFactory/CHKPT_20261121_70b7c2a1/composition-independent-r1.json) SHA256은 `9d0a462c4ca25c1be52f93228d4a615839a3184793fda54dae4396e874aabbac`이며 actual exit0·명시 Ruff F exit0이다. 새21에서1개를 제외한 바이트가 원래20과 정확히 같은지, 두 입력 root의 실제 전체 집합141개, 이전244원문과 새172원문·R4의 강화 결합을 독립 대조했다. 새 전체 계약·자격/회귀·원래 큰 실행·source/commit 의무는 완료되지 않았다. 끝 확인에서 HEAD/index·AGENTS·gitattributes·Task Master·보호 감사 report의 고정 SHA가 유지됐고 실행 중인 Java/javac/Lean/WSL은 없다. 문서의 다음 조치/최신 제목과26/1/18을 대시보드 API에서 확인했다. **목표는active이며8.3·최소 RAM은 미완료**다.


## 새21 전용 전체 실행기 자격 완료·원래 shipped 실제 시작 (2026-11-21)

[별도7소스 실행기](../../scripts/temperature-pair-verification/candidate_checkpoint_r1/rehash_contract.py)를 만들고 R9 소스/계약/실패를 보존했다. 기존20의 자격은 `historical_checker_qualification`으로 그대로 검사하고, 새21은 byte 조합·기존61개 비checkpoint 경로의 조건부 재사용·강화 R4의 실제 checkpoint·native/형식/바이트 증거를 별도로 요구한다. ModelChecker는 후보 출처, TLCGlobals/GraphNode는 원래 JAR 출처가 필수다. metadata만 바꿔 전체 완료/최소 RAM/새61실행으로 올리지 않는다.

원래 controller·독립 reader·소유 memory collector3파일은 R9와 바이트가 같고, wrapper는 새 schema만 변경했다. prepare는 새 schema 및 실제98개·정수형 검사 수/동일 소스 자격을 요구한다. 원래 CASES/ACTIONS/POLICY·4GiB heap/FP0.17·shipped43200/부모44400초·두singleton 각43200/부모87600초·RSS/private각5.5GiB·runtime host/commit3GiB·9/10/10.0625GiB 시작 보호·디스크/로그/자동재시도0을 유지했다. 실행·판독 protocol을 새로 바꾸지 않아 추가 형식 모델 대신 이전TLA/Lean/실제 바이트 대응과 원래 상태 전이의 AST/바이트 불변·새 거부 검사·실제 소유 실행을 결합했다.

| 실제 자격 | 결과 |
|---|---|
| 최종 도구 검사 |98개·실패/오류/skip0·actual exit0. 명시6개Python Ruff F·native PS5.1 parse도exit0 |
| 새 metadata 거부 |원래20/빠진MC/다른SHA/추가class/바뀐20/혼입refs/과장한재사용/미완성graph/불충분byteproof/부분 결과의full 재표기·원래class 출처 변경·구schema·소스/검사수 mismatch 거부 |
| 실제 lifecycle |normal0/nonzero23/deadline1/descendant17/controller-exit23. 모든 잔류0·새 계약과wrapper/원래helper source 결합·독립 판독exit0 |
| 실제 flags/sizing |모든 효과적flags·Runtime.maxMemory4,116,185,088B·FP aggregate33,554,432 일치. 설정/크기 계산이지 전체RAM 실측이 아님 |
| 원래 작은 native 모델 |BFS5,916/queue0·두 temporal11,832·실제Java0/owner0·새MC/기존tableau 출처·held HANDLE/자원/원시215파일·closure/UTC·독립 판독exit0 |

최종 [도구 검사](C:/Users/user/Desktop/SmartFactory/CPFULL_746c44351fd0/tool-tests.json) SHA256은 `0020d6a80189c16d26630b1ad58f39198f064f741d5ab8dbdaabf91fa2129082`다. 앞선96개 통과와 소스는 `CPFULL_e0741f09cc88`에 보존하고 준비 검사 수/소스 거부2개를 추가한 최종98개로 다시 확인했다. 처음 실험 중 formal stdout 파일명을 `stdout.log`로 잘못 읽은 오류는 실제 `child.stdout.log`로 바로잡은 뒤 자격을 고정했다. 일반 폴더 인자의 Ruff가 ignore 때문에 검사 대상을 찾지 못해 최종 검사는6개파일을 명시했다. 앞선 무대상 결과를 lint 통과로 세지 않는다.

[새 고정 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/contract.json) SHA256은 `a49c816059457d5193a66bc56c74a08e5841db75a9b5364215ee2063eddf5f4f`다. [수명 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/lifecycle-readback.json)은 `068ca7e1de6584833257c3fddf368096dabcb5119d4e21d1a6f61077232fcc74`, [실제 작은 자격 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/fixture-readback.json)은 `12ec7abcf6f51f4e4d076f3677e54b0a5ee07d4850cd08da1815136d87671b83`다. 각각actual exit0이며 small `full_conditions_completed=0`을 유지한다. source snapshot7개·정확한21class closure·기존 자격 raw5,912개와 입력/소스1,405개를 결합한 새 의존성은 총1,448개다. 이 수는 제품 회귀 개수가 아니다.

실제 native 명령은 `candidate_checkpoint_r1/invoke-rehash.ps1 -Mode Prepared|Lifecycle|Run -Contract <새 계약> -ContractSha256 a49c816…f5f4f`다. Lifecycle 경로는 `TPAIR_LIFE_35aa4bd5e176`, fixture는 `IDXCFX_6e24ea0dcae6`였다. 실제 reader는 `candidate_checkpoint_r1/audit_rehash.py --contract <새 계약> --contract-sha256 <SHA> --action fixture --output <계약폴더>/fixture-readback.json`이며actual exit0이다. 이미 끝난 실행 폴더는 다시 사용하지 않는다.

**원래shipped가 실제 시작됐다.** `-Mode Run -Action shipped -QualificationSha256 12ec7ab…71b83 -RunDirectory C:/Users/user/Desktop/SmartFactory/IDXSHIP_e9f0701dba73`이며 SDK79257이다. Java43848/생성FILETIME `134396719100967174`의 실제 시작은03:11:50 KST였다. [읽기 핸들 관찰 R2](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r2.json) SHA256 `755040ccb0b7eae67353908c905bb24ae35c016f07ef796242a2177d4e063e10`은 same PID/birth·Wait258/미종료를 확인했다.03:19:54 로그는 generated22,232,748/distinct4,291,074/queue981,629였고, 매분 중간 저장 완료도 관찰했다. 그 시점의 resident1,542,049,792/private1,656,496,128바이트는 **진행 중 한 번의 OS 표본**이며 최종 최대값/최소 RAM/모델 완료가 아니다. 독립 observer는 같은 계약/고정PID·birth를 검사하고 읽기 핸들로만 관찰하며 로그는 마지막8KiB만 읽는다.

같은 SDK/실제 신원을 이어서 관찰하고 단순 관찰 timeout 때문에 새 실행을 시작하지 않는다. 완료 후 같은 새 reader의 `--action shipped`로 원래 전체BFS36,202,260/queue0·joint temporal72,404,520·terminal/자원/소유 정리·전후 source/원문을 판독한다. 이후 `IDXDIRECT_c2da5b041d12`에서 원래 두singleton을 각각fresh로 실행·완료 판독해야 한다. 이 큰 실행 중에는 다른Java/TLC/Lean/WSL·회귀를 겹치지 않는다.

새 [21용 후속 판독기](../../scripts/temperature-checkpoint-postcheck-r1/README.md)는 실제 새 계약/fixture에 고정한 소스만 준비했다. 원래20의 qualification은 당시 고정 계약으로 분리 대조하고 새21/추가checkpoint 증거·원래 의존성 보존·전체 raw 집합과 실제MC/기존tableau/원래GraphNode 출처를 요구한다. AST 구문 읽기만 했으며 **새 후속 회귀와 실제Linux source/FD는NOT_RUN**이다. 원래90검사를 새21에서 실행했다고 쓰지 않는다. 원래 네 단계/120초 Linux body·preflight/seal 각1800초·두 전체 의무 선행 조건은 유지한다. 원래R9용285source/Git 준비를 현재 소스/커밋 결합으로 수용하지 않으며 새21의 완주 뒤 필요한 새 결합을 해야 한다.

**전체 조건 완료0·minimum_ram=NOT_VERIFIED·full_adoption=false·U04/8.3진행·26완료/1진행/18대기·목표active**다. 제품/서버/VM·설치·기존 실패/그래프·HEAD/index/보호 문서를 변경하지 않았다.


### 같은 shipped 실행 관찰·후속 경로 정적 보완 (2026-11-21)

같은 SDK79257과 Java43848/생성FILETIME134396719100967174를 OS 읽기 핸들로 재확인했다. 관찰4–6은 모두Wait258/미종료였고,03:29:55 로그는generated42,609,674/distinct8,017,796/queue1,488,663이었다. 마지막 완료 checkpoint도03:29:55다. [실제 관찰 R6](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r6.json) SHA256은 `45192205917e4d032a4c74f633e415e69aca1b7ec68a28cf92e890d2947d69e1`이며observer actual exit0이다. 이때resident1,557,217,280/private1,670,504,448바이트는진행중단일OS표본이다. 전체시간속성/최종최대값/최소RAM으로확대하지않는다. 새실행·중단·다른Java/WSL/회귀는시작하지않았다.

종료후판독기 소스를읽어 `controller_handoff`의실행기경로와 `complete_inventories`의wrapper경로에이전R9가남은것을찾아새 `candidate_checkpoint_r1`으로일치시켰다. 원래20개자격을대조하는당시계약경로는그대로유지한다. 두함수의AST구문과상수경로를다시읽었으며실제fixture handoff를검사하는기존회귀를보존했다. **새postcheck 회귀·실제Linux source/FD는NOT_RUN**이며현재Java종료뒤실행한다. [소스/현재실행결합기록](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/continuation-r2.json)에최종소스SHA와범위를남겼다. 전체0·minimum_ram NOT_VERIFIED·U04/8.3진행·목표active를유지한다.


같은 실행 확인(2026-11-21): 관찰7–9와SDK79257에서같은Java43848/생성FILETIME134396719100967174·Wait258/미종료를확인했다.03:39:56 로그는generated59,220,410/distinct11,065,645/queue1,833,223,같은시각checkpoint완료다. [관찰R9](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r9.json) SHA256 `3bb48c90c7f6b154131bd118b37ae72757e8b771a58f3ca4d8013b61e3f2acba`, observer actual exit0. [검증된대기기록](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/continuation-r3.json)에세관찰을결합했다. 원래실행/입력/보호선은유지하며재시작/다른native검사/회귀는0회다. 최종시간속성/종료/전체최대메모리는아직없으며전체0·minimum_ram NOT_VERIFIED·8.3진행·목표active다.


## 같은 전체 실행 유지·현재306소스 결합 범위 준비 (2026-11-21)

SDK79257/Java43848/생성FILETIME134396719100967174를같은OS읽기핸들로확인했다.03:48:57 로그는generated72,850,651/distinct13,429,866/queue1,941,257이며같은시각checkpoint완료다. [관찰R11](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r11.json) SHA256은 `6b46558a971622710597d35e4c89c777809089d083f8e99fbcb5572462685d66`, observer actual exit0이다. 이때resident1,620,815,872/private1,732,067,328바이트는진행중단일OS표본이며전체최대값/최소RAM은아니다. 원래실행/속성/보호를유지하고다른native/회귀/WSL은시작하지않았다.

기존285개바이트/Git준비는R9계약·그당시소스에만고정돼있으므로새21클래스의현재커밋결합으로사용하지않는다. 기존285소스의현재SHA와기준HEAD/index/보호4파일불변을읽기전용으로대조하고, 이번에추가한builder/실제probe·TLA/Lean·새실행기7개·후속판독소스/README의21개정확한경로를추가했다. 총306개는backend25/scripts164/TLA15/Lean102, 명시후보239개/기존HEAD공통증명67개다. 코드내용변경이나새후속회귀통과가아니라 **검산할소스범위준비**다. 후속판독기는현재미시험이므로앞으로소스가바뀌면새스냅샷으로갱신해야한다.

[새준비묶음·순서/제약](C:/Users/user/Desktop/SmartFactory/BINDCP_c41026e98e91/README.md)의 [정확한소스목록](C:/Users/user/Desktop/SmartFactory/BINDCP_c41026e98e91/source-readiness.json) SHA256은 `0d7702bd542a1747fabb7e6840e9528c774974c0dedae2752be372801385b6c5`다. 별도nativePS5.1읽기검산306개·추가21/역할/3참조/보호4/HEAD/index·actual exit0의 [결과](C:/Users/user/Desktop/SmartFactory/BINDCP_c41026e98e91/independent-readback.json) SHA256은 `79d04d81f6fb289703a2b86ef222dc47a8642c28fec5b0625b0b7b6308fce89d`다. 저장소write/커밋/소스복사는0회다. 기존참조는같은HEAD와같은285바이트라는조건으로유지한다.

[바이트보존규칙준비](C:/Users/user/Desktop/SmartFactory/BINDCP_c41026e98e91/byte-policy-preparation.json) SHA256은 `0a6972d38bf31e33275123f2f27c3722700e6058fd4c08741f9643a732be0758`다. 기존규칙접두바이트를보존하고새21개정확한경로규칙만준비폴더에추가했다. 별도parser로5개정책의경로집합/중복/속성문구·306소스현재SHA·미적용/보호파일을확인한 [독립판독](C:/Users/user/Desktop/SmartFactory/BINDCP_c41026e98e91/policy-independent-readback.json) SHA256은 `258b323fa426d6310708b386ea5e727222f368e219b63e05b1b4599d35da1978`, actual exit0이다. 이는문구/집합검사이며실제Git속성해석·객체/checkout통과는아니다. 실제저장소의root/하위속성이나index를바꾸지않았다.

원래전체native/두singleton·독립판독 → 새후속회귀/실제Linux → 새306용격리Git/객체/checkout → 실제source/model/commit결합순서를유지한다. 기존285용runner/reader는여전히옛범위에고정돼있어새306개실행기로표현하지않으며, 새306용실행기/reader준비와실제실행은남는다. **전체0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다.


같은실행의검증된대기(2026-11-21): SDK79257과관찰12–14의OS핸들에서Java43848/생성FILETIME134396719100967174·Wait258/미종료를확인했다.03:55:58 generated83,355,789/distinct15,276,205/queue2,050,708·checkpoint완료다. [관찰R14](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r14.json) SHA256 `9b5bba3d9826bc257c956b2e94005db662ed3d1afcc372f95d128598d1f83055`, observer actual exit0. [결합기록](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/verified-wait-r1.json)에세실제관찰을보존했다. 해당OS읽기의resident1,620,869,120/private1,732,083,712바이트는최종최대값/최소RAM이아니다. 같은실행/입력/보호를유지하고재시작/다른native·회귀는0회다. 최종시간속성·실제종료/원시/자원판독은미완료이며전체0·minimum_ram NOT_VERIFIED·8.3진행·목표active다.


같은실행의관찰18–21(2026-11-21): SDK79257과OS읽기핸들에서Java43848/생성FILETIME134396719100967174·Wait258/미종료를재확인했다.04:06:59 generated99,669,597/distinct18,153,163/queue2,075,719·checkpoint완료다. 현재BFS의예상최종36,202,260상태중절반을넘었지만BFS완료·최종시간속성·전체목표진행률을뜻하지않는다. [관찰R21](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r21.json) SHA256 `f04577e4970bd0b1fe08b72344a2f2c5d7975afe871fc5e0b20375c8793f58ca`, observer actual exit0. [결합기록](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/verified-wait-r3.json)에네실제관찰을보존했다. source/입력/시간·메모리보호변경과재시작·추가native/회귀실행은하지않았다. 전체0·minimum_ram NOT_VERIFIED·U04/8.3진행·목표active를유지한다.


## 306소스 전용 바이트 도구 준비·읽기 전용 변환 대조 (2026-11-21)

현재 native와 겹치지 않는 메타데이터 준비를 진행했다. [새 묶음·실행 순서](C:/Users/user/Desktop/SmartFactory/BYTE306_20261121_2766b7f9/README.md)의 계획 SHA256은 `abf8b2988fbb5e088aae89a6b2c86e8f84f0523b74d8cf863d98126840abad8a`다. 기존285개 현재 바이트와 추가21개/새 계약/작은 자격을 결합하고 준비 정책5개·committed HEAD의 루트 속성만 별도 준비 폴더에 보존했다. 사용자 root 속성·실제 index/commit·제품/서버/VM을 변경하지 않았다.

원래 검토 알고리즘의 읽기 전용 투영을306개로 확장했다. 실제 `check-attr`1건과 `hash-object`306건, 총307건이actual exit0이었다. Git 객체나 index를 쓰는 `-w`/add/init는 허용하지 않았고, 별도 index 경로가 계속 존재하지 않음을 확인했다. 기존285행은 이전 투영과 같았으며 새21개 중 checkpoint wrapper1개만 CRLF→LF 후보여서 총20개가 원래 정책의 변환 대상이다. 이 변환은 적용된 변경/손상이 아니며 실제 index/checkout 결과도 아니다. 속성 참조10개만 읽기 뷰에 복사했다.

[실제 투영](C:/Users/user/Desktop/SmartFactory/BYTE306_20261121_2766b7f9/baseline-readonly-projection-r3.json) SHA256은 `83f03806bf68e8e8fde7c1adb314a18a49a811c994a2106c70a0cb2ec70b3fd4`, [별도 원시 내용/OID/307명령 판독](C:/Users/user/Desktop/SmartFactory/BYTE306_20261121_2766b7f9/baseline-projection-readback-r3.json)은 `4102a921499fc344e3b50bfd89158726c5d6c3e9958b69207a9bbdfe7a412c37`이며reader actual exit0이다. 전후306개/보호4/실제index/HEAD·원래285투영과의 관계를 확인했다.

새306용 runner/reader와 기존29개 검사 소스를 준비했다. [도구 준비](C:/Users/user/Desktop/SmartFactory/BYTE306_20261121_2766b7f9/tools-source-preparation.json) SHA256 `6e99cc5d9207c6117bb98a1fcf8e7c22d01fd287b60da19f7dbcf7c1a4f4020c`다. 계약/fixture SHA·새 native/후속 판독 경로·306/307/612/20/102 개수와 소스 결합만 변경했다. `GitObjects`/index·행 파서/명령 순서와300초/64MiB·두 큰 조건+실제Linux 선행 조건을 유지했다. [독립 준비 판독](C:/Users/user/Desktop/SmartFactory/BYTE306_20261121_2766b7f9/preparation-independent-readback.json) SHA256 `aa1e7df8207d09dbba213c257ed669bf6d549ccc2d8cefd46de41264783c5ca0`는5개 도구의 전체AST를 원래 소스의 명시 상수 변환과 대조하고 현재306개/보호/index/HEAD·실제 fixture/checkout 결과가 아직 없음을 확인했으며 actual exit0이다. 원래 29개는 소스 보존·정적 대조이며 **새 29회귀는 NOT_RUN**이다. Python 코드는 `-X utf8 -B`로 실행했고 새 회귀·다른 Java·WSL은 시작하지 않았다.

이번 준비는 제품의 큐·영속 저장·세대·종료·Count/TTL·커서 상태를 바꾸지 않는다. 주요 위험은 다른 출처나 부분 판독의 수용, 바이트 변환이다. 정확한 SHA·경로, 원래 선행 조건·한도, 전체 AST의 상수 외 불변 판독과 이후 회귀·실제 객체 검사로 다룬다. 읽기 전용 메타데이터 준비이므로 새 형식 모델은 추가하지 않았다. 현재 미시험인 후속 소스가 바뀌면 새 묶음으로 갱신해야 한다. **실제 306개 Git fixture/객체/checkout·새 후속 회귀/Linux·실제 commit 결합은 여전히 미완료**다.

같은 SDK79257·Java43848·생성 FILETIME134396719100967174를 관찰27–29에서 OS 읽기 핸들로 재확인했다. 04:28:00 checkpoint 완료·generated129,951,444/distinct23,294,693/queue1,967,156이다. [실제관찰R29](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r29.json) SHA256 `3fa9b88af0b14c633fefe8b1a1b4b9e6471b635f75fe0b61c3812e88a808a59d`, observer actual exit0·Wait258/미종료다. 당시 resident1,621,520,384/private1,732,235,264바이트는 진행 중 단일 표본이며 최종 최대값·최소 RAM이 아니다. 재시작·실제 Git 쓰기·다른 native·회귀 실행은 0회다. 원래 native→후속/Linux→Git/commit 순서를 유지하며 **전체0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3 진행·Task26/1/18·목표active**다.


### 후속 판독기의 현재28참조 정적 대조 (2026-11-21)

실제 실행을 기다리는 동안 새 후속 판독기와 검사 소스를 읽었다. 현재 실행용 audit/controller/wrapper 경로는 모두 `candidate_checkpoint_r1`이며 이전 R9 경로 한 곳은 원래20개의 과거 자격 대조에만 사용된다. 참조28개의 경로·SHA를 AST에서 실행 없이 추출해 새 전체 계약의 참조 집합 및 실제28파일 바이트와 대조했다. 과거 계약·현재 작은 자격·현재306소스의 해시도 맞았다. 판독기 소스를 변경하지 않았으며 현재306개 준비를 갱신할 이유는 발견하지 않았다.

[별도 정적 참조 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/postcheck-static-references-r1.json) SHA256은 `c897a90d8e3a27b14a71532155390060931595de711f4a2298b83e10f69ce9d0`, 판독 대상 소스 SHA256은 `d25d78ed813900113e6e82e615ad77d3251da81612c39124563113530f1898bf`다. 실제 읽기는exit0이며 **새 후속 회귀·Linux gate의 실행/통과가 아니다**. 기존 전체 native/독립 판독 두 조건이 먼저 필요하다.

같은SDK79257/Java43848/생성FILETIME134396719100967174의 OS 읽기 핸들은 관찰31–32에서 Wait258/미종료였다.04:36:01 generated140,809,621/distinct25,107,712/queue1,843,952·checkpoint완료다. [관찰R32](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/live-observation-r32.json) SHA256 `53a8a416664e3e6c6786132500877dcb23d00b284f2bc6a064c7306a96324637`, observer actual exit0이다. 당시 resident1,621,336,064/private1,731,944,448바이트는 진행 중 한 표본이다. 전체 BFS/최종시간속성/최대값·최소RAM으로 판정하지 않는다. 같은 실행과 원래 보호를 유지하며 재시작·추가native/회귀/WSL은 시작하지 않았다. **전체0·minimum_ram NOT_VERIFIED·8.3진행·목표active**다.


## 원래 전체 검사 계속 진행 (2026-11-21)

같은 SDK79257/Java43848/생성 FILETIME134396719100967174를 관찰34–63의 OS 읽기 핸들과 매회 같은 SDK poll로 연속 확인했다. 모든 observer actual exit0·Wait258/미종료이며 새 실행을 만들지 않았다.05:07:03 로그는 generated184,692,979/distinct32,311,375/queue997,511·checkpoint완료다. 원래 전체 BFS 기준36,202,260개에 아직 도달하지 않았으며 최종 시간 속성도 미완료다.

[관찰34–48 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/verified-wait-r7.json) SHA256 `b87571be0fcf92e1c49c15b7a1ca070c1e39f13370f2e8790c2af242f81617cb`와 [관찰49–63 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_fa367976b49d/verified-wait-r8.json) SHA256 `a4162438e0215144c8db2e9e701e6cf5dea1e110b767dc234c8234e199dd3f99`에 실제 신원·원문별SHA·진행·OS메모리를 보존했다. 두 기록을 결합한30개 **부분 OS 표본**의 resident 범위는1,662,627,840–1,663,766,528B, private commit은1,771,769,856–1,772,482,560B였다. 상태 수가 약2,600만→3,231만으로 늘어난 그 구간의 관찰값이며 전체 실행의 최종 피크·최소 RAM·기준 대비 절감률이 아니다. 실제 보호5파일·고정7소스의 불변도 다시 확인했다.

같은 native 실행과 원래 입력·속성·보호를 유지했고 재시작·다른 Java/Lean/WSL·회귀·Git 쓰기·서버/VM 작업은 하지 않았다. 현재 shipped의 실제 종료·자원/정리/독립 판독 → 원래 두 fresh singleton과 독립 판독 → 새 후속 회귀/원래 Linux source·FD → 306바이트 회귀/실제 Git·최종 source/model/commit 결합 순서를 유지한다. 단순한 관찰 구간 종료를 native 실행 종료로 해석하지 않는다. **전체 조건 완료0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**를 유지한다.

## 전송 오류 뒤 실제 중단 확인·판독기 수정·독립 진입 준비 (2026-11-21)

SDK79257은 도구 연결 재구성 뒤 조회되지 않았다. 실제 OS HANDLE에서 원래 Java43848·생성FILETIME134396719100967174를 대조한 결과 Wait0·actual exit1·종료FILETIME134396900381220981, **08:13:58.122098 KST 종료**였다. 로그는05:24:13 BFS generated208,479,495/distinct36,202,260/queue0과 두 temporal branch72,404,520 시작까지이며 완료 문구는 없다. `candidate-result.json`·`outer-owned-job-result.json`·원래 `final-held-memory.json`도 없다. 원래 폴더와 누락 기록은 고치지 않았고 전체 조건은 통과하지 않았다.

사용자는 `stream disconnected before completion: Transport error: network error: error decoding response body`로 작업이 중지된 것 같다고 답했다. 이는 연결 오류의 단서이며 실제 종료 트리거는 미확정이다. 기존 [owned helper](../../scripts/field-v1028/invoke-field-run.template.ps1)는 job flag0x2000과 소유자 close 시 job 핸들 해제를 유지한다. 해당 Windows 동작은 [공식 job 문서](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)에 설명돼 있다. 이 구조와 사용자 보고만으로 당시 어떤 소유자가 어떤 경로로 종료됐는지 확정하지 않는다.

[중단 증거·재현 범위](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/README.md)의 `terminal-diagnostic.json` SHA256은 `1499550267f5efec625d4c848332eba770c7bc8e14433423dc9adf09253807bb`, [별도 판독](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/terminal-independent-readback.json)은 `f657041347dc6b5ad9ae60487c2d1b8a44c6433748c306bd77ef7bbd7cc581f1`이며actual exit0이다. 핵심11원문·원래7소스·30,810개 SELECTED ledger의 신원·순번·선택 raw와 마지막 자원을 대조했다. 모든 resource 파일 내용·모델 그래프·전체 owned job 정리는 **NOT VERIFIED**다. Windows Application1000/1001의08:10–08:18 범위 조회에 관련 오류가 없었으나 다른 종료 원인의 부재를 증명하지 않는다.

종료된 원래 HANDLE의 OS peak resident는1,766,043,648B, peak commit은1,863,315,456B였다. 마지막 실제 자원은08:13:57.648171에 host 여유15,027,904,512B·system commit 여유68,815,286,272B였다. 종료 직전 RAM 부족의 근거는 확인되지 않았으며 완료된 전체 검증의 최소 RAM도 아니다. 이전 VoiceStudio 사건과 R9 내부OOM을 별도로 유지한다.

### 후속 판독기 실패 수정과 실제100회귀

Java 종료 뒤 새21용 postcheck98시험을 실행해failure1/error1을 발견했다. 실제 작은 fixture는두temporal branch·11,832상태인데 `case_log`가fixture에1branch를 기대했다. 다른 실패는 원래19class를 거부하는 더 강한 새21 guard의 문구와 검사 기대의 불일치였다. [실패 R1 결과](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/postcheck-regression-r1/result.json) SHA256 `9bed78ef9abb3f19cbf17e0eaa64ea35b47702b18b4f83198f55c2d4b07ea7ba`와 원래 두 소스·경로/SHA 대응표를 보존했다.

판독기는fixture/shipped의2branch와 fixture의두배graph를 요구하도록 고쳤다. direct/full의 원래 수치·오류·종료 조건은 유지했다. 잘못된branch1·graph5,916을 거부하는 두 검사를 추가했다. 최종 [100회귀·명시 Ruff F](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/postcheck-regression-r2/result.json) SHA256은 `451ee5fedef1c3b920a43f872a7a06c4596aecd0f67656e158544564331a8fc3`, **tests100·fail/error/skip0·actual exit0, Ruff F exit0**이다. 최종 postcheck SHA는 `da0cf49d77e1560f8a4d11e4b2ba8a27a01e2fded2a51525f1a8ead4af7c0fb8`, 검사 SHA는 `7d385fd1777b90d795a0061fe1953999faf9b8fe243a57a5a4051016dab0b3d8`다.

이는 순수 판독 조건 수정이며 큐·저장·종료 프로토콜을 바꾸지 않는다. 추가 형식 모델 대신 실제 raw 양성·변형 거부와 전체 관련 회귀를 사용했다. 실제Linux gate 통과는 아니다. 이 두 소스 변경과 새 진입 코드·모델 때문에 이전306개 목록·투영·byte 도구는 **현재 소스에 재결합 전 사용 불가**다. 기존 기록을 고치지 않고 새로운 범위·원문·SHA를 준비해야 하며 이전29개 byte회귀를 새 상태에서 실행했다고 쓰지 않는다.

### 기존 사용자 Explorer를 통한 독립 진입 준비

[새 launcher](../../scripts/temperature-shell-launch-r1/invoke-shell-launch.ps1)는 현재 사용자·세션의 기존 desktop Explorer에 고정된 원래 wrapper만 요청한다. 기존 소유 job·suspended/assigned start·owner close 시 정리·deadline·자원 보호를 바꾸지 않는다. exclusive intent를 먼저 CreateNew/flush하고 한 번만 dispatch하며 반환을 runtime 성공으로 기록하지 않는다. [Microsoft의 Explorer 경유 예제](https://devblogs.microsoft.com/oldnewthing/20131118-00/?p=2643)와 [ShellExecute 인수·숨김 표시 문서](https://learn.microsoft.com/en-us/windows/win32/shell/shell-shellexecute)를 확인했다. 서비스·예약 작업·계정·관리자 권한은 추가하지 않았다.

실제 nativePS5.1 x64의 desktop COM 읽기와 Prepared CLI는exit0이다. [거부·준비13조건](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/shell-preconditions-r1/result.json) SHA256 `a8c46c7ed40a6964d9a76109e99110795331bb2dc22cfc992d8e6b3c1724a3f8`은 준비 양성과 바뀐 manifest/source/계약/wrapper·다른 사용자/세션·retry0위반·다른exe·이미 사용한work·기존intent 거부를 확인했으며actual exit0이다. **실제 native dispatch·client-loss 생존/owner 정리 fixture는 아직 NOT_RUN**이다. launcher SHA는 `d1434574cb6de49a553b549458bb4880f8983605c1cefda1d54ce3b0378311f6`, 단기 lifecycle manifest는 `SHELLLAUNCH_917f5ffbfcb5/launch.json` SHA `0eb7aa1000dfe20dced7465cde6c61e59b103289027b8882c51e0cb1cfefed33`다.

새 소유권 caller는 고위험 상태 전이여서 README target표의 `NativeShellLaunch`를 골라 formal-verify의1target/1agent 절차를 적용했다. 기존 LF helper·portableJDK/JAR를 재사용한 [setup READY](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/formal-setup-r1.json) SHA256은 `2ff9f22d2de0350b0307a030a3258e7c574a320604bb832492afb21936146cd3`, actual exit0이며 설치하지 않았다. agent가 모델3파일만 작성하고 protected600초·Java256MiB·직렬 검사로 작은 경계·변이를 확인한다. root의 실제 출력 재확인과 연결 단절·소유 정리 재현이 필요하다. 이 모델을 전체 native나 Windows 내부의 증명으로 확대하지 않는다.

현재 새 장기 실행·복구·재설치·서버·VM·원래7소스·Git 쓰기 없이 **전체 조건0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다. 순서는 새 진입의 bounded protocol/실제 lifecycle·연결 단절 자격 → 새 계약·work의 원래shipped와 두singleton 전체·독립 판독 → 원래Linux·새바이트/Git/source/model/commit결합 →8.4 이후다. 기존 FAIL·부분 상태·원래 model 요구를 낮추지 않는다.

## 독립 진입 자격 확인·새 전체 검사 시작 (2026-11-21)

실제 시험 전 launcher의 Lifecycle 분기에 계약의 `lifecycle_work`와 일치하는지 확인하는 guard가 빠진 것을 발견했다. 원래 wrapper는 불일치를 거부하므로 기존 Prepared가 해당 실행 가능성을 보장하지 않았다. d143 원문은 CPTERM의 `launcher-r1-source.ps1`로 보존하고 equality guard 한 줄을 추가했다. 현재 launcher SHA256은 `1daff8d3080121e144a126f4c650cc9fd47f1da6003531a37b2469bd70484439`다. [새14조건](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/shell-preconditions-r2/result.json) SHA256 `1ab9800c71e99892a23c94699c824ce0d7b24d20947e97908833c7cf3a9e739f`, actual exit0이다. 잘못된 Lifecycle 결합은 dispatch 전에 거부했다.

현재 소스에 연결한 `NativeShellLaunch`는 clients1/2·valid/invalid·intent absent/present의8구성,9reach,합계2,999상태를 검사했다. TLC는 이 작은 범위에서 단계들의 순서를 탐색한 것이며 실제 Windows 실행2,999회를 뜻하지 않는다. [matrix r4](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/shell-tla-check-r4/result.json) SHA256 `d86381223ad904e6a5bb3c33a8d4d58387d09a7daf82e1d18bc3fb108e132dcb`, [mutations r3](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/shell-tla-mutations-r3/result.json) SHA256 `6052c7f403786e9db05fab91c46d438c63a3bedba38e3732fe43d5c6322e1ae7`다. 두 실제CLI/WSL/child exit0·owned survivors0·전후 소스 동일,8/8·9/9·15/15 탐지를 root가 전체 stdout/stderr/guard와 대조했다. [별도 판독](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/shell-formal-independent-readback.json) SHA256 `23bfdb078061af3efc4acaff3af8fb2904345c19c3a406ffc6b2542ebd14f6a0`, actual exit0이다.

중복 dispatch·검증 우회·client의 job 소유·client 단절 시 runtime 종료·owner-loss 정리 누락·완료 아닌 증거 수용·관측 중단을 임시 모델 복사본의 의도적 오류로 탐지했다. 모델 식은 앞선 r3와 동일하고 header의 현재 소스 대응만 갱신했다. 약한 공정성은 계속 실행 가능한 deadline/cleanup/observer 단계가 결국 실행된다는 가정이며 Explorer가 반드시 시작한다는 가정은 없다. 이미 assigned된 자식과 원래 job semantics를 가정하고 CreateProcess→Assign 사이 crash·Windows/COM 내부·원시 해시 비교는 증명하지 않는다. 정확한 속성·행 대응·경계와 재검사 명령은 [모델/시험 문서](../../scripts/temperature-shell-launch-r1/README.md)에 둔다. 초기 모델 sentinel/괄호·mutation 표현 오류는 model-only로 보존했다.

실제 caller-loss fixture R1은 시험 스크립트의 미정의 LASTEXITCODE, R2는 managed Exit에 대한1.5초 기대에서 실패했다. 실패 폴더/결과를 보존하고 기존 앱이 아닌 새 fixture의 owned caller job만 원래 native TerminateJobObject로 종료하는 R3로 교정했다. caller48640·생성FILETIME134396963588018307은의도한exit1, 독립owner34288·생성134396963601654640과실제child40072·생성134396963653801965는 caller 종료 뒤에도live였다. caller job을 close한 뒤 owner live를 다시 확인했고 이후 owner exit0·원래 lifecycle5조건·over-budget거부·최종owned active0을 확인했다. [실제R3](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/shell-client-loss-r3/result.json)와 [별도 원문/신원/계약/5결과 판독R2](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/shell-client-loss-independent-readback-r2.json) SHA256 `cbe0408d6df2e2e15c8722dede279f46a1a7f6fe9bce56ce94a80d53dbc598d7`을 보존했다. driver/reader actual exit0이다. 이는 제어한 caller-job 단절 재현이며 과거 network 오류의 원인을 증명하지 않는다.

원래 prepare 소스와 변경 없는98개 도구 시험 근거로 [새 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/contract.json) SHA256 `c53eceeb4c05b65e90eb35ceac0bb04c60e731b3232b36149fc1dd42a4927963`을 만들었다. 원래7소스·모델·policy/시간/자원 보호를 바꾸지 않고 새 works를 사용했다. 새 계약의 실제 작은 fixture는5,916상태·두temporal branch11,832·원래class/flags/sizing·정상마감이actual exit0이었다. [독립 native 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/fixture-readback.json) SHA256 `681b2f325adc48042b69a73bd990e70dd23024e319eb5ee76607766a05a706cc`, actual exit0이다. 모델·실제진입 fixture·새 작은 자격을 서로 다른 범위로 구분한다.

10:04:37 새 shipped의 실제Java37912·생성FILETIME134396966765926715가 시작됐다. `IDXSHIP_3187fb46225f`의 기존 사용자 Explorer14448→독립guard53368→원래Python controller→Java 경로를 확인했다. launcher CLI가exit0으로 끝난 뒤에도 [독립 owner](C:/Users/user/Desktop/SmartFactory/CPTERM_20261121_81ea11ea/shell-live-owner-r1.json)와 Java가live였다. [OS 관찰R2](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/live-observation-r2.json) SHA256 `df435b07401339527385e3c679b463b5275b7ce69acc282c48038f01998c55aa`는actual exit0·Wait258이며10:05:40 distinct571,894/queue190,474·checkpoint완료를 기록했다. 이는 진행 표본이고 최종 peak·최소 RAM·전체 통과가 아니다. 전송이 끊겨도 같은 신원·계약·원시 결과부터 다시 확인하며 기존 intent를 재실행하지 않는다.

현재 하나의 원래 전체 native만 진행한다. 새 Java/WSL 병행·다른 앱 종료·서버/VM·재설치·백업·실제Git 쓰기는 하지 않았다. **전체 조건 완료0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다. shipped의 실제 종료/정리/독립 판독 → 원래두singleton·각독립판독 → 새계약용postcheck결합/Linux → 현재소스목록·바이트/Git/source/model/commit결합 →8.4 이후를 계속한다. 옛306개 준비는 현재 결합에 사용하지 않는다.

## 실행 중 현재311소스·후속 결합안 준비 (2026-11-21)

같은 Java37912·생성FILETIME134396966765926715를 관찰5–8의 실제OS HANDLE에서 Wait258/미종료로 확인했다. 관찰8 actual exit0,10:19:42 distinct6,770,389/queue1,343,673·checkpoint완료다. [관찰8](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/live-observation-r8.json) SHA256 `2c6d12320ce86fefdf005c518a101d90c0672f0eaaf6eeed31ac25f566e76397`이다. 원래 전체 실행·입력·속성·보호를 유지했고 재시작이나 다른 Java/WSL/Lean은 실행하지 않았다. 관찰 시점의 RSS/commit은 최종 peak·최소 RAM이 아니다.

기존306개 목록을 바꾸지 않고 [현재311개 준비](C:/Users/user/Desktop/SmartFactory/BINDENTRY_b623cf1480aa/README.md)를 새로 만들었다. 기존306개 중304개 SHA가 같고, 바뀐2개는 실제100회귀를 마친 postcheck/검사 소스다. 신규5개는 launcher/README와 NativeShellLaunch3파일이다. backend25/scripts166/TLA18/Lean102, 명시후보244·동일HEAD공유증명67로 계산했으며 원래285개는 그대로다. [정확한 목록](C:/Users/user/Desktop/SmartFactory/BINDENTRY_b623cf1480aa/source-readiness.json) SHA256 `ddf9866851e920cca502549ad12c96bf0741398bd6e81e0c767291b99d7607ac`, [nativePS5.1 별도 판독](C:/Users/user/Desktop/SmartFactory/BINDENTRY_b623cf1480aa/independent-readback-r2.json) SHA256 `ce384eed9682b24d59c0656b5a357847edecb78a70a82c9d0cede1688e9262aa`, actual exit0이다. 현재311소스·참조9개·보호4파일·실제index/HEAD를 대조했다. 초기reader의 PS5 property collection Count 오류는 원문을 보존하고 명시적 배열 count로 고쳤다.

준비 정책5개는 기존 전체 접두바이트를 보존하고 신규5경로 규칙만 추가했다. [정책 준비](C:/Users/user/Desktop/SmartFactory/BINDENTRY_b623cf1480aa/byte-policy-preparation.json) SHA256 `e2725803575c7b8eb2f42b18fd72ad721529eb6b2a1b72e8fbe1e21af8c7859f`다. [별도 경로/절/접두 판독R2](C:/Users/user/Desktop/SmartFactory/BINDENTRY_b623cf1480aa/policy-independent-readback-r2.json) SHA256 `973acd3f0c599874372196d15f5c586d132cda1e463d5c8f3151ab54cfa8561b`, actual exit0이다. 초기reader가 원래부터 있던 각 정책의 자기 자신 `.gitattributes` 보호절1개를 입력 수와 혼동해 실패했다. R2는 정확히 입력경로 집합+기존self절1개를 요구하며 실제 정책은 삭제/변경하지 않았다. **실제Git 속성해석·311객체/checkout·새바이트회귀는 NOT_RUN**이다. 정책을 실제 저장소에 적용하지 않았다.

새 계약용 [postcheck 결합안](C:/Users/user/Desktop/SmartFactory/POSTBIND_480daf7d6086/README.md)은 별도로 준비했다. [제안](C:/Users/user/Desktop/SmartFactory/POSTBIND_480daf7d6086/proposal.json) SHA256 `25c658e359d104c696ef36bdd834dd3630054890b7a58592671c037d93d7a982`, patch SHA256 `dfb53246c6365b8f5feef96898d2f6c1cef4c18aaea96231fcce98c82e40b394`다. consumer의 계약/fixture 해시2곳과 시험의 현재경로12곳만 대체하며 과거 음성 조건·수치·로직을 유지했다. [별도 AST/literal·원본불변 판독](C:/Users/user/Desktop/SmartFactory/POSTBIND_480daf7d6086/independent-readback.json) SHA256 `726a6bab575de62569219b0e8fd275d547a952b6a907ed88e9a23f97cc3549fa`, actual exit0이다. 두 원문 사본은 기존100회귀 바이트의 재현 근거로 보존했다. 이 제안은 **미적용·새회귀 NOT_RUN·Linux NOT_RUN**이며 원래 두 full action과 각 native 판독이 끝난 뒤 적용/관련검사를 진행한다. 이후 현재311해시도 다시 갱신해야 한다.

이번 변경은 실행 중 코드나 제품 상태를 바꾸지 않는 목록/제안 준비다. 출처 오인·부분 결과의 수용·다른 바이트의 재사용 위험을 정확한 SHA/경로·원래 선행 조건·별도 판독으로 다룬다. 새 큐/소유권/영속 상태 전이를 추가하지 않아 별도 형식 모델은 추가하지 않았다. 실제Git 쓰기·원래7소스·서버/VM·설치·백업·Codex/업무앱 종료는0회다. **전체0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**를 유지한다.

## 같은 native의 검증된 대기·디스크 현황 읽기 (2026-11-21)

Java37912·생성FILETIME134396966765926715를 관찰10–50의 실제OS HANDLE에서 확인했다. 각 observer actual exit0·Wait258/미종료이며 같은 실행을 재시작하지 않았다. [관찰50](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/live-observation-r50.json) SHA256 `89a944b4779379af88912220ce5cf93e1ba43978efaf53f65a676e8f705d80cf`는11:07:47 generated105,827,512/distinct19,200,628/queue2,078,882·checkpoint완료를 기록했다. 원래 BFS 기준36,202,260개와 최종 시간 속성 완료는 아직 남는다. 관찰의 peak는 실행 중 값이며 최종 peak·최소 RAM을 뜻하지 않는다.

디스크는 읽기 전용으로 확인했다. C: 가용 공간의 두 실제 표본은92,561,367,040B와92,138,577,920B로 원래 floor53,687,091,200B를 충족했다. 원래 cap103,079,215,104B는 허용 상한이며 새 최소 여유 조건으로 바꾸지 않았다. 같은 model/Drain CFG SHA의 과거 중단 실행 `TPAIR_FULL_120aa4ee41b0`에서 cold states 디렉터리의 직속파일3,943개·논리 길이 합36,431,925,359B를 읽었다. 이는 일부 과거 입력의 길이 합이며 현재 두 조건의 실제 필요 공간이나 물리 할당량의 보장이 아니다. 현재 계약의 명시 pin6집합과 closed tree에 그 old work 경로가 없음을 확인했지만 이를 삭제 승인으로 해석하지 않았다.

원래 상태 파일·과거 검증 근거는 모두 보존했고 이동/삭제/새백업은0회다. 첫 shipped가 끝나면 실제 결과 판독 후 다음 pair 시작 전에 여유 공간을 다시 확인한다. 현재 값만으로 미래 전체 실행의 공간 충족을 확정하지 않는다. **같은 native 진행·전체 조건0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다.

관찰51–110도 같은Java37912·생성FILETIME134396966765926715의 실제OS HANDLE에서 Wait258/미종료였고 각 observer actual exit0이었다. [60관찰 별도 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/verified-wait-r1.json) SHA256 `b5adef976b3bad059974fd255ba2ace67b1df4c5856a510309c3ffbc2c41240e`, actual exit0이다. 실제 원문별SHA·같은 계약/observer/신원·미종료·CPU시간 비감소를 대조했다.12:01:53 generated171,341,864/distinct30,161,416/queue1,340,035·checkpoint완료다. 원래 BFS36,202,260과 최종 시간 속성은 아직 미완료다. 이60개 **부분 표본**의 resident1,546,313,728–1,640,865,792B/private commit1,745,756,160–1,763,762,176B는 최종peak·최소RAM·이전조건대비절감률이 아니다. 같은 입력/속성/보호와 원래실행을 유지하며 재시작·다른Java/WSL/Lean·새회귀/배포/Git쓰기는0회다. **전체0·minimum_ram NOT_VERIFIED·U04/8.3진행·목표active**를 유지한다.

## 원래 두 singleton의 실행 요청 준비 (2026-11-21)

현재 실행은 그대로 유지했다. [관찰130](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/live-observation-r130.json) SHA256 `03379d248a11116a1a706a581a257b346fc7fef90da63a55aa0941f473e06caa`는 observer actual exit0·같은 Java37912/생성FILETIME134396966765926715·Wait258/미종료다. 12:24:55 generated199,487,174/distinct34,649,127/queue492,507이며 원래 BFS와 최종 시간 속성은 아직 미완료다. Task Master 실제 읽기에서도 8.3 진행·8.4 의존 대기임을 확인했다.

다음 원래 `pair` 실행의 [고정 요청](C:/Users/user/Desktop/SmartFactory/SHELLLAUNCH_20b25464166c/README.md)을 준비했다. manifest SHA256은 `a264a660a4cc05fa2f5d8d2f975cd3475224471b0ba134f4836f9cc67248916b`, [준비 결과](C:/Users/user/Desktop/SmartFactory/SHELLLAUNCH_20b25464166c/preparation.json) SHA256은 `baf9f1798714bfff619b1fe589a7e94e3ff86c584a47ffd935d8b303445ecfb5`다. 원래 shipped 요청에서 `action`/`work` 두 필드만 계약의 `pair`/`IDXDIRECT_69618a1ea1c7`로 바꿨고 `DrainTerminates`→`CallerReturns`의 원래 순서·qualification·한도·소스를 유지했다. nativePS `Prepared` actual exit0이며 intent/dispatch 파일은 없고 pair 경로는 미사용이다. **두 번째 Java를 시작하지 않았다.**

별도 Python 판독은 두 요청의 전체 필드, 현재 계약/fixture/launcher/native exe, 원래7소스 SHA, 준비 stdout/stderr/exit, pair 미사용을 대조해 actual exit0이었다. [판독 결과](C:/Users/user/Desktop/SmartFactory/SHELLLAUNCH_20b25464166c/independent-readback.json) SHA256은 `3bb9ed67be4701f88a9619e25273baf52339280e799b13d89e62a8392f758f1e`다. 준비는 실제 자원 충족·dispatch·전체 모델 통과가 아니다. 현재 shipped의 실제 종료·정리·원래 독립 판독이 끝나고 원래 정책으로 RAM/디스크를 다시 확인한 뒤 한 번만 실행한다. 입력 요청만 추가했고 큐/저장/소유권 프로토콜은 변경하지 않아 새 형식 모델은 추가하지 않았다. **전체 조건0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·목표active**를 유지한다.

## 기본 탐색 완료·최종 시간 속성 검사 중 (2026-11-21)

12:32:04 같은 원래 shipped의 BFS가 generated208,479,495/distinct36,202,260/queue0에 도달했다. 이어 `Checking 2 branches of temporal properties for the complete state space with 72404520 total distinct states`가 실제 로그에 기록됐다. [관찰138](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/live-observation-r138.json) SHA256 `5bba59906f40a8c9dc825d3575ec7b522408870169ea5a2f19bf63fca58507a2`, observer actual exit0·원래 Java37912/생성FILETIME134396966765926715·Wait258/미종료다. 72,404,520은 두 시간 속성 분기의 검사 그래프 수이며 새로운 기본 고유 상태 수로 더하지 않는다.

관찰112–138은 동일 신원의 OS 핸들을 실제로 확인했고 재시작하지 않았다. 마지막 resident1,733,963,776B/private commit1,846,812,672B는 실행 중 표본이며 최종 peak·최소 RAM이 아니다. `Finished checking temporal properties`·정상 종료 footer·실제 Java/controller/owner 종료·최종 자원·정리·원래 독립 판독은 아직 미완료다. 준비한 pair도 아직 미실행이다. **BFS 완료·최종 시간 속성 진행·전체 조건0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·목표active**로 구분한다.

### 최종 검사 중 읽기 전용 I/O 활동 대조

중간 진행률이 없는 최종 검사에서 CPU 시간 외의 활동도 확인했다. [I/O 판독기](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/read_process_io.ps1) SHA256 `4cffbbbe467e67530f0979a6c5de539ba6c3e708ba445d714c5bba67c63ebd39`는 원래 Java37912/생성FILETIME134396966765926715의 OS 프로세스 핸들을 유지하고 `Win32_Process` 카운터를 읽었다. 두 nativePS5.1 x64 CLI는 actual exit0이다. 14:33:17.585–14:35:12.116의114.530초 사이 ReadOperationCount는8,591,030, WriteOperationCount는19,645 증가했다. ReadTransferCount/WriteTransferCount 증분은 각각37,734,490,452/160,931,840이다. 이는 **프로세스 I/O 활동**이며 물리 디스크 처리량·처리한 모델 상태 수·남은 시간으로 해석하지 않는다.

원시 [표본1](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/io-observation-r1.json) SHA256 `595118dd0ea75b9b7b7256f7188028a71f188aa4ebf61c97d66e6c11c581894e`, [표본2](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/io-observation-r2.json) SHA256 `a8ed4eb0ae71e3636c90e489580a3bafec4888e7948385a4e6a9e45e16096db5`를 보존했다. 별도 Python으로 실제 원문/SHA·같은 신원/판독기·순서·정수 카운터와 증분을 대조한 [판독 결과](C:/Users/user/Desktop/SmartFactory/IDXFULL_39ab48e944e3/io-readback-r1.json)는 SHA256 `e0a9f0fd65cbbe3cf112b6fc9932753b28602ef9df50d1381ff567e7fcf4b413`, actual exit0이다. 원래7소스·모델·실행·자원/시간 한도는 바꾸지 않았다. 진단 파일만 추가하는 관찰이며 저장 프로토콜/소유권을 바꾸지 않아 새 형식 모델이나 제품 회귀는 추가하지 않았다. 이 결과도 **전체 조건 완료나 최소 RAM의 근거는 아니다.**

같은 읽기를 재현할 때는 nativePS5.1 x64에서 아래와 같이 아직 없는 양의 정수 revision을 사용한다. 기존 표본은 덮어쓰지 않으며 사용자에게 이 실행을 요청하는 절차가 아니다.

```powershell
& 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' -NoProfile -NonInteractive -ExecutionPolicy Bypass -File 'C:\Users\user\Desktop\SmartFactory\IDXFULL_39ab48e944e3\read_process_io.ps1' -Revision 3
```

## 관측 시간 초과로 종료·측정 경로 수정 착수 (2026-11-21)

14:45:23 같은 Java37912가 actual exit1로 종료됐다. 원래 controller도 actual exit1이며 owned job의 최종 active0·정리18.3962ms를 확인했다. BFS36,202,260개는 완료했지만 최종 시간 속성 완료 footer가 없어 **모델은 NOT_VERIFIED**다. 원래 결과·상태 파일·7소스 snapshot을 보존했고 재개나 같은 요청 재실행은 하지 않았다.

직접 중단 사유는 `MemoryConsistencyError('memory-observation-time-budget')`다. 마지막27924번째 메모리 표본은 같은 OS 신원 전후 확인·원래 classifier·수치 일관성/상한을 통과했으나, 분류 뒤 clock 확인에서94ms가 원래50ms 창을 초과했다. attempts1·classification빈목록·read/identity오류0·선택없음이다. 앞선27,923개는 SELECTED였다. 마지막 호스트 여유11,748,196,352B·system commit 여유56,591,376,384B였고, 강제 종료까지의 실제 Java 누적 peak resident1,764,200,448B/commit1,877,647,360B다. 이는 완료 실행의 최소 RAM이 아니다.

[실패 전용 판독](C:/Users/user/Desktop/SmartFactory/MEMWIN_20261121_b075b9560a34/failure-readback.json) SHA256 `44959da3e13c9bdb7e969dc1cb23a7307af071a8adbfa29c55d37521c4b32374`, actual exit0이다. 전체27,924행 ledger의 신원/순서/선택·실패·원시 cap, 재조회 원문 SHA, 실제 종료/정리, 마지막 resource, 종료 held peak, 입력 전후 closure와 원래7소스 snapshot을 대조했다. 모든 resource 파일·상태 그래프 무결성 검사는 이 판독 범위가 아니며 terminal-resource/terminal-owned-memory는 없다. 첫 판독기는 closure의 파일 수/해시 요약과 계약의 입력 map 형식을 혼동해 exit1이었다. 실제 root·count·hash projection으로 바로잡았고 원래 native 자료는 변경하지 않았다.

동일 Python의 후속 실제 clock 조회에서 `monotonic`은 GetTickCount64/해상도15.625ms, `perf_counter`는 QueryPerformanceCounter/해상도100ns였다. 실패 순간 GC·스케줄러 추적은 없으므로 **94ms 지연의 내부 원인은 UNCONFIRMED**다. 측정 창 안의 불필요한 자동 GC 개입과 거친 clock을 줄이는 caller 수정부터 재현·검증한다. 원래50ms·최대3회·4KiB skew·5ms retry·메모리/호스트 상한, 원래 모델/공정성/16불변식/두 시간 속성과 전체 시간 예산은 유지한다. 실제로 늦거나 잘못된 원시 표본은 계속 거부해야 한다.

| 형식 검증 검토 대상 | 호출/공유 상태·소유권 | 확인할 속성 | 상태 |
|---|---|---|---|
| `MemorySamplingGC` | 단일 sampler, 기록 callback, 예외 finally; 관측 controller의 GC enabled/disabled 복구 책임 | 시간 임계 구간의 자동 GC 억제, 기록 전 원래 상태 복구, 기존 비활성 상태 보존과 자기 소유 복구, 복구/기록 실패 뒤 성공 반환 금지 | 아래 최종 caller 회귀·작은 상태 모델·Windows 실측 결과 참조. 동시 sampler/중첩 호출을 발명하지 않음 |

현재 Java/owner/controller는 종료됐으며 다음 pair 요청 `SHELLLAUNCH_20b25464166c`는 **미실행·이 계약으로 실행 금지**다. C53용 postcheck patch도 미적용 상태로 보존한다. 측정 caller 수정·관련 회귀/작은 형식 검증·실제 관측 자격을 마친 뒤 새 계약/작업 폴더/필수 작은 자격을 준비한다. 311개 source/byte 준비는 수정 후 갱신해야 한다. **전체0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**를 유지한다. 디스크 가용94,776,569,856B를 읽었고 새 백업·이동·삭제·서버/VM/Git 쓰기는 하지 않았다.

## 관측 caller 수정 검증·새 원래 전체 실행 시작 (2026-11-21)

`rehash_memory_capture.py`의 변경은 한 호출 helper로 제한했다. controller의 원래 GC 활성 상태를 기억하고 실제 취득/신원 확인/분류 창 동안만 자동 GC를 비활성화한다. qualified reader에는 `time.perf_counter`를 명시적으로 전달한다. 기록 전에 원래 GC 상태를 복원하고, reader 설정/최종 snapshot 오류로 기록 callback에 도달하지 못해도 outer finally가 복원한다. 기존 비활성 GC는 활성화하지 않으며 복원·기록 오류 뒤 원시 표본을 성공 반환하지 않는다. Java GC·제품 수집 코드·Windows 설정은 변경하지 않았다. 단일 sampler와 외부 GC 설정 writer 없음이 전제다.

원래 `consistent_memory.py` SHA256 `692d0fbadade99b3c287793a66d6f761485b5218f430e1a55659a3d22e73043e`와50ms/3read/4KiB/5ms는 변경하지 않았다. 최초6개 회귀의 RED는1failure/1error·exit1로 보존했다. 이는 GC가 활성화된 경계의 지연 노출 재현이며 실제94ms 원인의 확정은 아니다. 최종 도구 회귀는108개·0failure/error/skip·actual exit0이고 두 변경 Python의 명시적 Ruff F도exit0이다. 이전 helper와의 전체 바이트 대조는 정확한 GC helper/import/call 추가만 투영하며, 별도 phase 예산 변경이 이 투영으로 숨겨지지 않는 음성 검사도 유지한다.

| 한정 검사 | 실제 결과 | 범위 |
|---|---|---|
| `MemorySamplingGC` 작은 모델 | 9/9구성·17/17도달성·3,988상태, 12/12의도 결함 탐지; CLI/WSL/child exit0, owned survivor0 | 초기 GC 활성/비활성, read1/2/3, 유한 callback와 설정/신원/read/분류/clock/sleep/snapshot/기록/복원 실패의 순서. 8불변식과1진행 속성 |
| 실제 Windows HANDLE 조회 | 2,048선택, 최대 취득0.983ms, 같은 PID/생성시각·원시 cap·객체 유지; 실제60.581ms 지연은 실패로 거부; CLI exit0 | 자기 Python 프로세스의 짧은 API/GC 검사. 실제 실행0.744초, 장시간 Java나 scheduler 무중단 보장이 아님 |
| 새 계약 lifecycle | 정상/비정상/시간 제한/잔여 자식/owner 급종료5조건 검산 완료, 모든 owned active/survivor0 | 원래 owned helper와 새 계약/work 연결 |
| 새 native 작은 fixture | flags/sizing/fixture actual Java exit0, 최종5,916상태·queue0·두 temporal branch11,832상태, 독립 audit exit0 | 원래21class·JVM/resource policy·실제 MemoryCapture/종료 증거. 원래 full 완료 수에는 포함하지 않음 |

형식 모델은 정상 primitive와 유한 callback 완료, 외부 writer 없음, 단일 호출 진행을 가정한다. 최초 inner enable 실패 뒤 outer 재시도는 복구하되 원래 오류를 전파한다. 설정/snapshot 실패 뒤 outer의 유일한 enable 자체가 실패하거나 primitive가 계속 실패하는 경우에는 복구를 보장하지 않고 성공 반환을 금지한다. 실제 collector 시점·Windows scheduler·RSS·50ms 산술·무한 OS 대기·반복 async interrupt는 증명 범위 밖이다. 새 산술 변경이 없어 Lean 대상은 추가하지 않았다. 모델에만 심은12개 결함은 `model-only`이며 실제 소스 결함으로 분류하지 않는다.

[통합 독립 판독](C:/Users/user/Desktop/SmartFactory/MEMWIN_20261121_b075b9560a34/qualification-readback.json) SHA256 `82687437f403a5b34985aaa4354639005120b3033e2583951c30d011bf4bf738`, actual exit0이다. 108개 전체 결과/원문 해시, 두 최종 형식 실행의 전체 출력/guard/전후 source·잔존0, 실제2,049행과 지연 거부를 대조했다. caller 최종 SHA는 `7a59b314014858c90cb9f628c5b8e8fd444507f69803f215b304b70a9e3f2d32`, 시험 SHA는 `29b3afe2aa71ad194ae9d4b7446abf917652a0f7b963c671daf9fbbbd1bc0255`다. 모델3파일·최종 실행/원문 해시는 이 판독을 따른다. r1 모델 통과 후 선택된 raw의 실패 경계 도달 조건을 강화한 r2를 최종으로 사용했고 r1도 보존했다.

새 [계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/contract.json) SHA256은 `326192e83adf7a2685d7c30602a0d2d6229bafbb049319983f8e4c73c788fcc9`다. 원래 C53 대비7소스 중 caller/시험2개만 변경됐고 원래 모델/CFG/21class/예산/cap은 같다. [새 계약·lifecycle 독립 판독](C:/Users/user/Desktop/SmartFactory/MEMWIN_20261121_b075b9560a34/new-contract-readback.json) SHA256 `9511040c70f4ae3f33c54093faa397a19d69190b23605aeaaf783ffc96b13055`, actual exit0이다. 실제 HEAD `6814593a52de015229c46fc7559663f99a4042f7`, real index·workspace `.gitattributes`·AGENTS·Task JSON 불변도 대조했다. 이것은 새 source/byte/Git/commit 관문 완료가 아니며 과거311개 준비는 그대로 재사용할 수 없다.

새 [fixture 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/fixture-readback.json) SHA256 `9d5b1d5b30143f46ef330e67c1a9b27be25a195ef83331e7ea463124651663a8`, actual exit0을 입장 근거로 사용했다. 원래 Explorer launcher/native wrapper는 불변이어서 기존 client-loss 자격을 재사용하고 새 계약의 필수 lifecycle/fixture만 실행했다. 새 shipped intent `SHELLLAUNCH_1e567b987697/launch.json` SHA256 `891e5046def72e92dd46f47e7e3769a6d2c0bf4d2ee6a221192372be9bab5b2f`를 한 번만 dispatch했다. intent/dispatch return은 실행 완료 판정이 아니다. Explorer14448→독립 owner34704·생성FILETIME134397169001710205와 전체 CLI를 실제 관찰했다.

새 shipped work는 `C:\Users\user\Desktop\SmartFactory\IDXSHIP_18afbdb0a5c2`, pair work는 `C:\Users\user\Desktop\SmartFactory\IDXDIRECT_43afd81367db`다. shipped는36.381초 안에 원래10GiB+64MiB의 연속3회 시작 여유 검사를 충족했다. 마지막 세 값은11,073,802,240/11,056,701,440/11,022,790,656B다. flags/sizing 뒤 **15:43:06KST Java57928·생성FILETIME134397169866527682**가 시작됐다. [첫 OS HANDLE 관찰](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/live-observation-r1.json) SHA256 `34bcab2e1404f39951c6f9dbba1649ae4e52371a383b15bc87122cc471afdc46`, actual exit0, Wait258·exitFILETIME0으로 동일 실행을 확인했다. read-only observer는 이전 검증된 reader에서 계약/PID/생성시각 핀만 바꿨으며 source SHA는 `a7c9cabcce9229ae267595eaed4189a83df8dc442282c8aee45635c7c4c4074f`다. 이 한 시점의 자원은 완료 peak나 최소 RAM이 아니다.

재현 명령은 다음과 같으며 기존 결과 경로/intent를 다시 실행하지 않는다. 관찰 revision은 미사용 양의 정수로만 늘린다.

```powershell
& 'backend/.venv/Scripts/python.exe' -X utf8 -B 'C:/Users/user/Desktop/SmartFactory/MEMWIN_20261121_b075b9560a34/read-qualification.py'
# 독립 판독 자체도 exclusive 결과를 쓰므로 재판독은 새 결과 경로로 준비한다.
& 'backend/.venv/Scripts/python.exe' -X utf8 -B 'C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/watch_checkpoint_full.py' --revision 2
```

이전08:13 중단에 관한 사용자 transport/body decode 오류 답변은 위 원인 미확정 기록에 유지한다. 현재 새 shipped는 실행 중이며 pair는 아직 시작하지 않았다. **전체0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다. 새 source/byte 목록·실제 Git/commit, 두 원래 native full·독립 audit·새 계약 postcheck/Linux와8.4이후는 남아 있다. 과거 C53 pair/postcheck 요청은 실행하지 않는다. 새 전체 백업·삭제·서버/VM/운영 설정 변경이나 Git 쓰기는 하지 않았다.

후속 read-only 관찰1–32에서도 PID57928·생성FILETIME134397169866527682·Wait258·exitFILETIME0이 같다. [1–10 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r1.json) SHA256 `1ae152a241dfc4d694fc2cda1db2b8d8b80fe3cd1900d40795d7e70e7ffeaff5`, [11–32 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r2.json) SHA256 `979fc3d50442a97c4e89196a1df169b6588dbf8d34ac4e3e2ae21034ed322d56`, 각 actual exit0이다. 두 판독은 원래 observer의 정확한 계약/신원 핀 변경, 관찰 신원/해시, 로그 크기·CPU·peak 증가와 표본 상한을 대조한다. R2는 R1의 범위/결과명/개수3literal만 변경했고 원래 reader와 결과도 보존했다. 실제 전체 로그/resource/그래프/종료를 검산한 것은 아니다. 원래 observer에는 별도 관찰 wall-clock 필드가 없다는 제한도 유지한다. 마지막 로그16:12:14KST는 generated55,175,361/distinct10,329,252/queue1,760,116이며, 해당 OS 표본의 resident1,538,662,400B·누적 peak1,550,598,144B다. 이는 중간값이며 최소 RAM이 아니다.

미완료 문서의 상단 요약도 현재 계약과 과거 C53 준비를 분리하도록 정정했다. 실제 과거311목록 SHA256 `ddf9866851e920cca502549ad12c96bf0741398bd6e81e0c767291b99d7607ac`을 다시 읽고 current caller/시험2개 변경과 새 `MemorySamplingGC`3파일 누락을 확인했다. 현재 계약의 pair 요청은 아직 준비/실행하지 않았으며 과거 C53의 준비 exit0을 차용하지 않는다. 새 최종 소스목록과 정책의 실제 적용·Git/commit 검증은 원래 후속 순서에 남긴다. 문서 내용과 loopback dashboard의26/1/18·8.3진행·최신 제목을 확인한 검사는 exit0이다. 제품 코드·모델·관측 guard는 이번 문구 정정으로 변경하지 않았다.

## 동일 shipped 실행의 기본 탐색 유지 (2026-11-21)

후속 OS 관찰33–114도 같은 Java57928·생성FILETIME134397169866527682·Wait258·exitFILETIME0이다. [33–74의42개 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r3.json) SHA256 `093b0885af07bd4cf86499cbc51f33de232a4694c9d18338f285727f35bea5f2`, [75–114의40개 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r4.json) SHA256 `c8bb2579c354951fe8fe4e19dbeb0af845189a5762fd5dd84e349276402cc508`, 각 actual exit0이다. 원래 observer/신원 bytes·로그 크기·CPU/peak 증가·관찰 표본 cap과 원시 파일 해시를 대조했다. 판독기는 보존한R1에서 범위/결과명/개수와 설명4literal만 변경했으며 R3/R4 source SHA는 각각 `f08a29d8ecc2e070a273eda5ab97618c7271df011be719ebbb1c0bcb82ac67ed` / `e121d9a3429ff32c105a7e0b925b53b0a85b34da8ca4f6eb0ccc056bb9c5bfdf`다. 전체 resource/로그/상태 그래프·실제 종료의 최종 audit은 이 중간 판독 범위 밖이다.

114번째 관찰의 마지막 로그17:19:23KST는 generated149,617,521/distinct26,574,944/queue1,721,785다. 해당 OS 표본의 resident/peak resident는1,650,216,960B이며 CPU 누적24,847.8125초다. 이 값은 현재 Java 한 프로세스의 중간 관찰이며 전체 실행 peak 확정이나 최소 RAM이 아니다. 기본 탐색 중이어서 최종 시간 속성 완료/모델 완료 footer는 없고 `candidate-result.json`·`outer-owned-job-result.json`도 아직 없다.

현재 계약의7개 native source와 real index SHA 불변, 새 pair work가 빈 상태임을 별도 읽기exit0으로 다시 확인했다. 원래 실행을 중지·교체·재개하지 않았으며 새 Java/WSL을 병렬로 시작하지 않았다. **원래 전체0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다. 원래 shipped 최종 완료/독립 audit, singleton pair, 현재 계약 postcheck/Linux, 소스목록·정책·실제 Git/commit과8.4이후의 순서를 유지한다.

## 기본 탐색 완료·최종 시간 속성 검사 진입 (2026-11-21)

같은 Java57928·생성FILETIME134397169866527682의 로그가18:02:13KST에 generated208,479,495/distinct36,202,260/queue0을 기록했고, 바로 이어 두 temporal branch의 전체 상태72,404,520개에 대한 최종 검사를 시작했다. [165번째 OS 관찰](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/live-observation-r165.json) SHA256 `f910c2caedf5633d2c6907bdc52fd26ce025195c795d7ee291194ff693e995bb`에서 Wait258·exitFILETIME0으로 동일 실행의 생존을 확인했다. 이 표본의 resident1,787,072,512B·peak resident1,795,416,064B와 commit/peak1,893,584,896/1,903,431,680B는 중간값이며 완료 peak나 최소 RAM이 아니다.

[기본 탐색→temporal 진입 독립 판독R2](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/bfs-temporal-transition-readback-r2.json) SHA256 `67fda0577064dc9009d85026dfd8617464da70652f86f3f93a3fbaecb9bee835`, actual exit0이다. 관찰/observer/신원/계약 SHA, 실제 live log의 고정48,092바이트 prefix와 마지막8,192바이트의 원래 해시, 정확한 기본 탐색 수/queue0·두 branch의 진입 문구, source7/input 핀을 대조했다. 최종 시간 속성/모델 완료 footer는 아직 없다. 첫 reader는 bytes.decode로 보존된 CRLF를 정규식 줄 끝에서 처리하지 못해 exit1이었다. 원래 reader/원문을 보존하고 R2는 그 줄의 CR 처리와 새 결과명2literal만 바꿨다. 첫/수정 reader SHA는 `4d69c44463e44c8aee90ae306bf85fc7c4922ee7bae180139731f166948cbe52` / `4ff8fdd2395d45bc4c23c2d31a8cdde9d0347b2a4966e06a19e38b3df8155d86`이다. 원래 전체 native consumer는 read_text의 universal-newline 처리를 쓰므로 변경하지 않았다. 모델 조건·원시 바이트·예상 수치는 변경하지 않았다.

115–165의51개 관찰을 읽은 [중간 판독R5](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r5.json) SHA256 `bdffce3e3dec071796faaff59747995a7fb184c9ccf1f7607220d54614aba9a2`, actual exit0이다. 이전과 같은 한정 관찰 검사이며 R1의 범위/결과명/개수/설명4literal만 바꾼 source SHA는 `33e89d07a5dbe64be716ff1e374fcc63a9ca4db363cf04354eb9797c7161c0e0`다. 이 중간 판독과 진입 판독은 전체 resource/상태 그래프/index·실제 종료 audit을 대신하지 않는다.

현재는 **기본 탐색만 완료, 최종 시간 속성은 실행 중**이다. 원래 전체 완료 수0·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active를 유지한다. 새로운 pair는 아직 시작하지 않고 같은 Java의 최종 footer·실제 종료·owned 정리·독립 native audit을 먼저 확인한다. 이후 원래 singleton pair, 현재 계약용 postcheck/관련 회귀/Linux, 새 소스/정책·Git/실제commit과8.4이후를 이어간다.

후속166–207의42개 OS 관찰도 같은 PID/생성시각·Wait258·exitFILETIME0이며 CPU 누적은34,474.265625→36,493.65625초로 증가했다. 이 구간의 로그 길이는48,092바이트로 같고 최종 시간 속성/모델 완료 문구는 없다. 마지막 resident1,796,534,272B·peak resident1,820,565,504B도 한정된 중간 관찰이다. [중간 판독R6](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r6.json) SHA256 `2323aa6b37d6b2da8c2f8455c513517036946038aaffded63a036ed8a21abf1f`, actual exit0이다. R1의 범위/결과명/개수/설명4literal만 변경한 source SHA는 `cd25d5abde6df8f97f37b4bfc3e644e690cf22cbf8dd494c7bcb7ac480096088`다. 원래 전체 resource/그래프/index/종료 검산이나 최소 RAM 확인으로 확대하지 않는다. 18:45KST의 별도 계약/source7/index 읽기exit0에서도 핀 불변·원래 두 결과 파일 없음·빈 pair work를 확인했다. 실행을 중지·교체하지 않고 동일 실행을 계속 관찰한다.

208–269의62개 후속 관찰도 동일 Java의 생존·CPU 증가를 보였고 [중간 판독R7](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r7.json) SHA256 `1456b753b65791e787d590a4b89cbbcf98d004f2c3f8bf5d9d7f3f996c6ecce2`, actual exit0이다. source SHA `dc1b00d95d9d3ab7eb8891a094dad00c133b21485d05f31a2a0a13a5d2e1f28a`도 원래R1의 범위/결과명/개수/설명만 변경했다. 최종 완료 문구/종료 결과는 아직 없으며 현재 계약/source7 핀과 빈 pair도 다시 확인했다.

로그가 추가되지 않는 최종 단계의 활동을 별도 읽기로 대조했다. 원래 `read_process_io.ps1` SHA256 `4cffbbbe467e67530f0979a6c5de539ba6c3e708ba445d714c5bba67c63ebd39`에서 PID/생성시각/현재 root3literal만 바꾼 새 reader SHA는 `bafdb5867b9ad80ab4235ce103ce306c45901fd7ced9ea83a0d3066c24f3a4bb`다. 같은 프로세스 HANDLE을 보유하고 출생/생존을 확인한 두 nativePS5.1 CLI는 각각 actual exit0이다. [첫 관측](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/io-observation-r1.json) SHA256 `4c108cb80a6e98f2bd27102b5ec20698f949d85c8f59eb31e7f313ed98d13f2a`, [둘째 관측](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/io-observation-r2.json) SHA256 `e0bed6d721efe8904a92db74845a38c62c74745b684f28f959c0d1de9f313d06`이다.

19:44:46.0285932→19:46:19.2056241KST의 관측 시작 간격93.1770309초에서 `ReadOperationCount`는7,809,601·`ReadTransferCount`는34,588,866,280B, write는18,026회/147,668,992B 증가했다. 실제 counter query는 각 start/end 창 안에 있으므로 그 간격의 정확한 단일 시각 표본이나 물리 disk throughput으로 계산하지 않는다. [I/O 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/io-readback-r1.json) SHA256 `5132a1be95ecbbf33c3981061de6c2a9f9bf75e9f02f7211c279512fe33318d4`, actual exit0으로 source3literal 한정·관측 신원/해시/시각 창·64비트 정수 counter 증가를 확인했다. 이는 **프로세스의 논리적 I/O 활동 근거만**이며 모델 상태 진척률·남은 시간·물리 매체 기록량·전체 완료·최소 RAM으로 확대하지 않는다. 모델/상한/예산/원문/판정은 변경하지 않았다.

## 과거 중단 순번 이후의 메모리 관측 prefix 검산 (2026-11-21)

같은 실행의 검증기 메모리 ledger에서 완료된29,222행을 읽어 모두 SELECTED·순서 연속·동일 PID/생성시각/생존 신원·원래 classifier/cap 충족임을 확인했다. 현재 실행의27,924번째 행도 SELECTED이며 재조회는0행이다. 과거 실행의 실패 순번27,924를 지난 관찰이라는 의미이며 서로 다른 실행/OS 조건이므로 과거94ms의 원인을 규명하거나 동일 순간을 재현한 것은 아니다. 최종 시간 속성 검사와 전체 실행은 아직 완료되지 않았다.

[live ledger prefix 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/live-ledger-prefix-r1.json) SHA256 `df7a6d13c347907bb324892f446a32fb727c3b88a73460314d874ca859ec0ce0`, actual exit0·0.453초다. reader source SHA는 `56cdc33098cc02ad803d3ace7ab16c245014c6bdf5df73b14dc22b2056fdbf57`이며120초/64MiB prefix/100,000행/64KiB chunk·행의 선언된 읽기 한도 안에서 실행했다. 완료 prefix16,769,826바이트·잘린 tail0·SHA256 `41c1e3c3abcd60823417ab3949158b9ccb51851557a75d56ee38923293eab3b4`를 같은 열린 파일에서 두 번 대조했고 경로의 volume/file ID와 append 관계도 확인했다. 원본 복사나 잠금·변경 없이 chunk 단위로 읽었다. 계약/source7의 전후 SHA, 원래 classifier source와 과거 실패 판독의 고정 해시도 대조했다.

일반 SELECTED행에는 개별 elapsed가 저장되지 않으므로 이 판독만으로 각 관측의 지연 수치를 새로 계산하지 않는다. 읽은 완료 prefix 이후의 append, 전체 terminal/resource/그래프/index, 실제 종료 peak·최소 RAM은 범위 밖이다. 원래50ms/3read/4KiB/5ms와 모든 model/heap/상한/시간 조건은 유지한다. [270–310의41개 OS 관찰 판독R8](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r8.json) SHA256 `d2114a1bbba69eb7ee2e29c6a205c39504317a7db7a92922bd9d1e8157e169b2`도 actual exit0이다. R1의 범위/결과명/개수/설명4literal만 바꾼 source SHA는 `366cc4ced2691c431602f0b05c88d4fa3bd9c98bfcacf04dcc5487bc96b3aab2`다. 같은 실행을 계속 관찰하며 원래 전체0·minimum_ram NOT_VERIFIED·U04/8.3진행·Task26/1/18·목표active를 유지한다.

311–338의28개 후속 OS 관찰도 같은 Java57928·생성FILETIME134397169866527682·Wait258/미종료와 CPU 누적 증가를 확인했다. [중간 판독R9](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/verified-wait-r9.json) SHA256 `d1cc3b70cbbd7b59f220dfc3ece16624377965c5a62f46b35aee5785ddfed0af`, actual exit0이다. reader source SHA는 `65ca975941208bd05b1e97d9f31470febc1a0cff10ffdb29ee77d9e73711bf19`이며 이전 reader의 범위/결과명/개수/설명만 바꿨다. 21:05KST 이후 별도 읽기에서도 source7·real index·Task JSON 불변, 원래 종료 결과 없음과 pair 미시작을 재확인했다. 최종 시간 속성/전체 종료·자원 검산·최소 RAM은 미확인이고 기존 전체0·U04/8.3진행·Task26/1/18·목표active를 유지한다.

## 첫 전체 조건 검산 완료·종료 속성 두 조건 실행 (2026-11-21)

현재 계약 `326192e83adf7a2685d7c30602a0d2d6229bafbb049319983f8e4c73c788fcc9`의 shipped action이 원래 전체 모델을 마치고 독립 판독까지 actual exit0으로 완료됐다. 작은 fixture나 중간 표본을 전체 완료로 센 결과가 아니다. Java57928은22:04:32KST에 actual exit0으로 종료됐고, 최종 시간 속성 검사 완료와 모델의 오류 없음 문구·고유 상태36,202,260개·생성208,479,495개·queue0을 확인했다. 두 temporal branch의 최종 그래프는72,404,520상태다. 이 결과는 선언한 모델·상수·공정성·불변식/속성 범위이며 실제 제품 전체의 정확성이나 출시 통과를 뜻하지 않는다.

[전체 native 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/shipped-readback.json) SHA256 `d5afccb047d8b14a3de32017747851d85fbc0b2b3ec8444955a547bdbca3377c`, actual CLI exit0이다. 원래 `candidate_checkpoint_r1/audit_rehash.py --contract .../IDXFULL_c43b897ab3e9/contract.json --contract-sha256 326192e83adf7a2685d7c30602a0d2d6229bafbb049319983f8e4c73c788fcc9 --action shipped --output .../IDXFULL_c43b897ab3e9/shipped-readback.json`을 실행했고 consumer SHA는 `03af46130b19f3e3cf11da293f05aa6b3f5035123b7ba46a34fe755df80485af`다. 고정1800초 판독 예산을 변경하지 않았다. 원문75,811개와 source/입력 closure, 실제 class 출처, 전체 자원 시계열·terminal coverage·모델 로그·저장 범위·프로세스 소유/정리를 대조했다. 본 모델의 메모리 관측37,475개와 재조회0을 확인했으며 최종 owned active0이다. controller/outer도 actual exit0이고 정리의 idle 확인은7.4645ms였다.

| 이번 완료 실행의 Java 계측 | 원시 값 | 해석 |
|---|---:|---|
| 최대 실제 RAM(RSS) |1,820,565,504B, 약1.70GiB|단일 Java 프로세스의 전체 실행 peak|
| 최대 private commit |1,919,959,040B, 약1.79GiB|확보한 commit이며 실제 RAM·프로세스 swap과 구분|
| native phase 경과 |22,891.906초, 약6시간21분|단계 실행/계측을 포함하며 미래 실행의 종료 예측값이 아님|

**이 수치는 PC 전체의 실측 최소 RAM이나 새 시작 여유 조건이 아니다.** owner/Python·OS·파일 캐시·다른 업무를 포함한 전체 최소 요구량은 아직 NOT_VERIFIED다. 원래4GiB heap·RSS/commit5.5GiB cap·호스트3GiB floor·9GiB prelaunch·10GiB+64MiB stable gate와 모델/공정성/시간 조건은 유지했다. 현재 원래 두 full action 중 shipped1개만 완료했으며 pair action은 미완료다.

남은 singleton 두 개를 같은 원래 영역에서 DrainTerminates→CallerReturns 순서로 실행하는 새 요청을 준비했다. [준비 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/pair-prepared-readback.json) SHA256 `ad30166fb64192ac95c9d12d570d30ae9e1fbbf2879b880e5b3fee8490377bc5`와 nativePS Prepared는 각각 actual exit0이다. manifest는 `SHELLLAUNCH_9aaa46d23e8f/launch.json` / SHA256 `2e7ea3dd2b7d1aefd25861165a40ad4e72c248022a5f622d8ab780b004d4447d`, 새 work는 `C:\Users\user\Desktop\SmartFactory\IDXDIRECT_43afd81367db`다. 시작 전 active checker0과 C: 여유85,430,947,840B를 확인했고50GiB floor를 충족했다. 원래 stable gate의 세 연속 available 값12,384,579,584·12,292,214,784·12,215,345,152B가2.034초 안에 충족됐다. artifact cap96GiB를 disk floor에 더한 새 최소 조건을 만들지 않았다.

단 한 번의 Launch CLI exit0 뒤 기존 Explorer14448의 자식인 별도 owner50736·생성FILETIME134397409114616581을 실제 OS에서 확인했다. [실제 시작 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/pair-runtime-entry-readback.json) SHA256 `52338927c08d2c48164e06fa436130b53af1f01ce939f690167dfd0996d69732`, actual exit0으로 intent/manifest·준비/운영자 owner 신원·stable gate·실제 Java argv/한 branch의 시작 로그와 OS 생존을 대조했다. 첫 진단 reader는 존재하지 않는 `full_contract.OLD` 조회로 exit1이었고, 기존 `k.check()`의 반환값을 사용하도록 바로잡았다. 이 오류와 수정 범위는 판독에 보존했으며 native 소스/모델/조건은 변경하지 않았다.

22:23:26KST부터 **DrainTerminates Java30096·생성FILETIME134397410055952380이 실행 중**이다. 현재 OS 관찰1의 SHA256은 `b86837ff177a4d4aa2459c9ba26dce8d57ef797141834d538b4af64fed081810`이며 read-only observer SHA는 `27bce31fd1cec9cf052600998aba09c3ef3281b469d5f4d1a6953354afeedef8`다. 원래 shipped observer의 phase/work·고정 PID/출생·표시/결과명·완료 action 개수만 바꿨고 Win32 HANDLE의 신원/생존·CPU/메모리/로그 읽기는 유지했다. CallerReturns는 아직 시작하지 않았으며 두 Java를 병렬 실행하지 않는다. 각 단계43200초·pair parent87600초와 원래 나머지 요구를 유지한다. 과거 C53 pair 요청은 재사용하지 않았다.

다음은 두 singleton의 실제 완료·정리·pair 독립 판독, 현재 계약용 postcheck/관련 회귀/Linux, 갱신한 source/byte/Git/실제commit 결합 순서다. 옛 C53 postcheck patch와311개 소스 목록은 현재 결합 근거로 적용하지 않는다. **full action 완료1·minimum_ram NOT_VERIFIED·full_adoption=false·U04/8.3진행·Task26/1/18·목표active**다. 아직8.4 구현·제품/설치본/현장 전체 통과나 운영 승격을 선언하지 않는다.

### 로컬 작업 대시보드의 완료 기록 연결

본문은 새 상태를 표시했지만 최근 검증 카드는 이름에 verification이 들어간 옛 JSON만 선택하던 결함을 확인했다. 새 full readback을 연결해도 옛 시험 통과로 되돌아가던 세 사례를 RED3실패·actual exit1로 재현했다. 로컬 대시보드4파일(server.cjs·server.test.cjs·browser-check.cjs·README.md)을 보완해 같은 줄의 고정 SHA가 있는 shipped/pair readback을 최신 기록으로 선택한다. 계약/consumer 결합, 원래 로그/실제 종료/정리/peak 원문 해시와 값·두 singleton의 같은 영역을 확인하고 누락·변조·범위 확대 때는 옛 통과로 대체하지 않는다. 이 화면은 전체75,811파일의 native 독립 검산을 다시 수행하거나 작업 상태를 승격하는 기능이 아니다.

[도구 검사·최종4파일 SHA·원시 출력](C:/Users/user/Desktop/SmartFactory/TASKDASH_NATIVE_20261121_4182b7be/dashboard-link-check.json) SHA256 `cab6b59ebf4f0c9cc76ff48d3c35a183504d6d3f6fa8f3f4ccd9e5daf45a16f4`에서 실제 node --test16개·0fail/skip·exit0과 npm run taskmaster:dashboard:ui의1540/390px 실제 브라우저 PASS·exit0을 연결한다. 화면에서 최신 native 기록과 전체8.3/최소 RAM 미완료 문구를 구분하고 페이지 오류/외부 요청0·Task JSON 불변을 확인했으며 실제 screenshots도 검토했다. [현재8766 연결 판독](C:/Users/user/Desktop/SmartFactory/TASKDASH_NATIVE_20261121_4182b7be/dashboard-live-check.json) SHA256 `fdc449114b07d1d5dc581375e84af1763aa3e4298cbf74fdee739d85860a2f50`, actual exit0으로 원래 shipped 판독 SHA·kind=native-model-condition·native 시험 수 없음·Task26/1/18·8.3진행을 확인했다. 명령/포트/저장소가 일치하는 기존 개발용 Node15420만 교체했고 새 서버는127.0.0.1:8766에 연결됐다.

이 변경은 개발용 읽기/표시 소비부이며 작업·생산·영속 저장·큐·drain·세대/TTL·커서 상태를 변경하지 않는다. 추가 형식 모델은 적용하지 않고 HTTP/스키마의 거짓 완료 거절 시험과 실제 브라우저 검사를 사용했다. 기존 모델/CFG/21class/native7소스·실행 한도는 유지한다. 제품 health·설치·서버/VM 작업은 수행하지 않았다. 이후 최종 source/byte/Git 결합에는 이4파일의 현재 바이트도 포함해야 한다.

동시에 같은 DrainTerminates Java30096의 OS 관찰3도 actual exit0·같은 생성FILETIME·Wait258/미종료였고22:43:32KST 로그의 고유 상태10,523,694개/queue3,135,823을 확인했다. 관찰 SHA256 `f31920970b342fb0d57e360ae7536945732a984cffc3500b338717432716bd52`는 중간 생존/자원 표본이며 해당 singleton 완료나 최종 peak·PC 최소 RAM 판정이 아니다. 원래 shipped action만1개 완료·pair미완료·U04/8.3진행·목표active를 유지한다.

## 남은 종료 조건의 실행 현황 (2026-11-22)

이전 턴은 같은 native 실행을 OS HANDLE로 확인한 검증된 대기다. DrainTerminates Java30096·생성FILETIME134397410055952380의 관찰1–143에서 동일 신원·Wait258/미종료·CPU 누적 증가·선택한 자원 cap 범위를 확인했다. 01:01:47KST 로그의 기본 탐색 부분값은 generated468,440,810·distinct66,847,541·queue15,643,812다. 기본 탐색/최종 시간 속성/해당 singleton/pair는 아직 완료되지 않았고, CallerReturns는 이후 순차 조건이다. 전체 상태 수와 남은 시간을 부분 수치로 추정하지 않는다.

[동일 실행의 부분 관찰 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/drain-wait-readback-r1.json) SHA256 `bb19365cc30c85ed97940309c0c215f4ad4b67daf28dd8db01c49e41c70e0e7f`, actual exit0이다. observer SHA `27bce31fd1cec9cf052600998aba09c3ef3281b469d5f4d1a6953354afeedef8`·각 원문SHA·현재 신원 파일/계약·마지막 live log prefix/tail hash·부분 counts를 대조했다. 관찰 기록에는 별도 wall-clock 시각이 없으며 표시한 시각은 TLC 로그의 시각이다. 전체 resource/terminal/graph/index 검산·최종 peak·PC 최소 RAM을 판정한 것은 아니다. UI 수정 이후 원래 k.check() 전체 계약/의존성 대조도actual exit0으로 확인했고 새 도구/기준/모델 변경 없이 원래 실행을 유지한다.

원래 shipped action1개 완료와 판독 SHA는 그대로 유효하다. 남은 필수 순서는 현재 DrainTerminates→CallerReturns→pair 전체 native 독립 판독→현재 postcheck/Linux→현재 source/byte/Git/실제commit 결합이다. 현재 조건의12시간 한도는11월22일10:23 무렵이며 완료 예측값이 아니다. 완료되지 않았거나 실제 실패한 조건을 PASS로 바꾸지 않는다. **U04/8.3진행·Task26/1/18·full action 완료1·minimum_ram NOT_VERIFIED·목표active**다.

## 종료 조건의 디스크 보호선 중단 (2026-11-22)

02:40:20KST DrainTerminates Java30096·생성FILETIME134397410055952380은actual exit1로 종료됐다. 직접 사유는 `AssertionError('Native disk floor breached')`다. 실제 사용한 storage_guard는 work가 놓인 볼륨의 free가50GiB 이상인지 먼저 검사하며 artifact96GiB/log64MiB는 별도 상한이다. 완료 문구나 최종 시간 속성 진입 없이 기본 탐색100,577,245개 고유 상태·queue22,026,914에서 중단됐고 CallerReturns는 시작하지 않았다. 이 실행의 이전10:23 한도는 더 이상 실행 중인 검사 일정이 아니다.

[실패 전용 독립 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/pair-disk-failure-readback.json) SHA256 `112e021fb0ecc49385b3fe6faf38492d7b749f5e5f59ca004c2fedbbe0fd6901`, actual reader exit0이다. native/controller exit1·같은 OS 출생/종료 신원·정리active0·idle9.1422ms와 원래 source/input/class closure를 확인했다. 전체 메모리 ledger25,649행은 SELECTED·재조회0이며 held OS peak RSS1,662,709,760B/private commit1,785,151,488B다. 마지막 host available11,737,559,040B도 보존했다. 현재 종료 뒤 C: free51,119,054,848B(약47.6GiB)와 원래 floor53,687,091,200B를 대조했다. 정확한 실패 순간의 free 값은 저장되지 않았으며 이 종료 뒤 수치를 그 순간의 계측값으로 바꾸지 않는다. terminal-owned-memory/terminal-resource 두 파일은 없고 전체 resource/graph/해당 조건과 pair의 최종 검증·PC 최소 RAM은 NOT_VERIFIED다.

shipped action의 이전 native 전체 판독exit0·SHA `d5afccb047d8b14a3de32017747851d85fbc0b2b3ec8444955a547bdbca3377c`는 보존한다. 현재 실패를 PASS로 바꾸거나 현재 폴더에서 재실행/partial recovery하지 않는다. 원래 모델·16불변식·시간 속성·공정성·RAM/시간/디스크 한도도 변경하지 않았다.

공간 원인과 이관 범위를 읽기 전용으로 조사했다. [바탕화면 폴더의 bounded 용량 조사](C:/Users/user/Desktop/SmartFactory/IDXFULL_c43b897ab3e9/smartfactory-capacity-inventory.json) SHA256 `ac1acd3970fec6354089031c12f51bb6aef3e422995032febbf9b082474fd722`는96.953초/3,000,000파일에서 선언한 상한에 도달한 부분 조사이며 미처리64디렉터리가 남는다. 전체 C:나 바탕화면 전수를 완료한 자료가 아니다. 링크를 따라가지 않았고 결과를 삭제 승인으로 사용하지 않는다. NAS Z:에는 조사 시 약1.78TB가 남아 있었다.

별도로 중단된4실행(TPAIR_FULL_5b47be35f1a2·TPAIR_FULL_120aa4ee41b0·TPAIR_FULL_8b368437a023·IDXDIRECT_43afd81367db)의 states4폴더와 마지막 실행의 index1폴더를 정확히 대조했다. 총14,801파일/논리137,486,934,623B이며 reparse와 현재 계약·legacy runtime·통과한 shipped 판독/이번 실패 판독의 직접 file-pin 참조는 없었다. 소스·로그·종료/실패/자원 원문과 통과한 현재 shipped 계산자료는 C:에 보존한다. 이 계산파일5폴더의 NAS 사본·파일별 해시·외부 경로 대응표와 역사 helper 참조를 준비한 뒤 C: 회수 대상을 확정한다. 원본 제거는 이관 검산·정확한 대상 승인과 삭제 직전 재대조 뒤의 별도 단계이며 지금은 삭제하지 않았다.

**현재 full action 완료1·pair NOT_VERIFIED·8.3진행·Task26/1/18·minimum_ram NOT_VERIFIED·목표active**다. 현재 native 실행은 모두 끝났으며 공간 회수 준비가 다음 필수 작업이다.

## 디스크 회수와 다음 실행 준비 (2026-11-22)

중단된 실행의 계산 파일 14,801개에 대해 원본 SHA256 목록을 만들었다. [파일 목록](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/file-manifest.jsonl) SHA256 `abc5f866c0f93c18356fd9405467aed7cf555c75ae43632a8b34cafd1affbc42`와 이관 계획은 C:와 NAS의 파일 바이트가 일치했다. 계산 파일 자체는 Robocopy가 사본을 만드는 중이며 사본 해시 검사는 복사 후에 진행한다. [대상별 기존·새 경로와 입력 참조 대조](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/dependency-review.json) SHA256 `3146514fd91c85a84bacb6c2432837da20061c7ecc804eb2e8e598c48fcf3de2`, exit 0이다. 현재 계약·실행 전 검사·작은 시험 기록·기존 통과/실패 판독의 대상 경로 참조는 0건이다. 바탕화면과 시작 프로그램 폴더의 바로가기 18개에서도 참조가 없었다. 과거 고정 경로 도우미의 재현에는 대응표 또는 복원이 필요할 수 있다.

새 실행 준비 도구와 Windows PowerShell 준비 명령은 각각 exit 0이다. [새 계약](C:/Users/user/Desktop/SmartFactory/IDXFULL_b5a26e1390b6/contract.json) SHA256 `804c70abb41a5af3c75494374986a0f391e2dfcce63a06f670a2b293b38c141e`의 변경은 새 실행·입력·사본 경로에 한정된다. [입력·명령 대응 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_b5a26e1390b6/fresh-input-equivalence.json) SHA256 `1383b49ef55be708d76d97453131f15fb99870031569386f6bfbbdcf4ac4f941`, exit 0으로 원래 속성·한도·도구·입력 바이트와 경로만 달라진 실행 인수를 확인했다. 첫 전체 검사의 증거에는 원래 계약과 실행 신원을 유지하고, 최종 판독에서 두 계약을 각각 검증한다.

새 계약의 Windows 소유 프로세스 시험 다섯 조건은 예상 종료 코드 0·23·1·17·23과 잔류 0을 확인했다. [종료 원문 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_b5a26e1390b6/fresh-lifecycle-readback.json) SHA256 `7255e9480730a8c5ea0de8f753735db73a7fec7c4792ff687ec0fbbeab4c8a1f`, exit 0이다. 첫 판독은 종료 유형별 기록 필드 차이로 exit 1이었으며 해당 필드 판정을 바로잡아 같은 원문을 검사했다. 전체 실행기 자격 판독의 저장 공간 검사에서는 기존 C: 50GiB 보호선에 걸렸다. 공간 회수 후 해당 자격 재확인과 새 작은 모델 시험을 거쳐 두 장시간 조건을 순서대로 실행한다. 이번 실행에서는 새 모델이 시작되지 않았다.

[두 계약을 대조하는 후처리](../../scripts/temperature-checkpoint-postcheck-r2/README.md)를 준비했다. 기존 통과본은 원래 계약·자격 시험·실행 신원으로 확인한다. 새 pair에는 새 계약·자격 시험·종료 기록이 필요하다. 경로 변경 외 모델·속성·한도·도구 차이, 과거 실행 폴더 재사용, 계약이 다른 영수증과 실패 영수증을 거절한다. 기존 판독기 해시를 고정하고 원래 Linux 검사 순서와 시간 한도를 적용한다. 변경 범위는 증거를 읽고 결합하는 코드여서 기존 제품 상태 모델을 그대로 사용한다.

Windows와 Ubuntu-24.04에서 동일한 다섯 시험을 각각 실행해 모두 exit 0, Ruff F 검사 exit 0을 확인했다. 두 계약의 현재 닫힌 입력 트리와 참조 파일 경로·해시 선언 7,065개도 대조했다. [검사 명령·출력·소스 해시](C:/Users/user/Desktop/SmartFactory/IDXFULL_b5a26e1390b6/postcheck-r2-verification.json) SHA256 `d76900c402f2d5a9fcdc7f11947089c9f23ddd11016023649d70b289b8aeb7ff`. 두 장시간 조건, 실제 Linux 소스·FD 검사, 현재 커밋 결합은 미완료다.

### NAS 복사 시간 제한 대비

03:38 KST에 같은 Robocopy 프로세스의 누적 쓰기 약 20.0GB를 확인했다. 첫 폴더에서 관찰한 약 11.4MB/s가 유지되면 137.5GB 복사만 약 3시간 20분이 걸리므로, 당초 3시간 안에 사본 해시 검사까지 마치기 어렵다. 같은 복사 세션을 유지한다. 실제 시간 제한 종료가 확인될 때는 기존 사본의 SHA256을 대조해 일치 파일을 사용하고, 빠졌거나 해시가 다른 파일만 새 NAS 폴더에 복사한다. 원본과 검증된 사본의 실제 경로를 파일별로 기록하며 원래 사본과 실패 결과를 보존한다.

[이어받기 준비 판독](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/resume-preparation.json) SHA256 `cce62559e3b11c785ebe8b786684b2c798a5613cc03ecdd3fdbd9e4f3ea1cbcc`, exit 0. 양쪽 계획과 14,801개 목록, 실제 NAS 파일 3개의 본문 해시, 원래 작업의 실패 기록이 없는 상태에서 이어받기 거절을 확인했다. 처음 지정한 표본 크기에 해당하는 파일이 없어 exit 1이었으며 범위를 넓혀 실제 파일로 다시 확인했다. Ruff F는 exit 0이다. [정리 후보의 NTFS 스트림 검사](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/archive-source-streams.json) SHA256 `3029f9fff4e9573d4ae4a3f135683f406cebb2a554fd3cb1329f4795637d5293`, exit 0으로 14,801개 본문 스트림과 추가 이름 스트림 0건을 확인했다. 사본 전체 판독·원본 제거는 남아 있다.

### 현재 소스의 격리 Git 바이트 시험

이전 311개 목록에서 달라진 파일은 메모리 관찰 코드와 시험 2개다. 메모리 형식 모델 3개, 두 계약을 연결하는 후처리 3개, 대시보드의 현재 실행·화면·검사·문서 5개를 더해 현재 검산 범위 322개를 확정했다. 이 중 67개 공통 근거는 기준 HEAD의 실제 Git 객체 ID와 일치했다.

별도 시험 저장소에서 현재 파일과 제안 속성 규칙으로 Git 저장·객체 읽기·꺼내기를 실행했다. 322개, 6,024,849바이트가 원본과 모두 일치했다. 실제 Git 명령 12개와 전체 판독은 exit 0이다. 제안한 속성은 격리 저장소에만 적용했다. 실제 브랜치 HEAD, index, 사용자 보호 파일은 검사 전후 해시로 확인했다. [파일별 해시·객체 ID·Git 명령](C:/Users/user/Desktop/SmartFactory/BYTE322_20261122_d85e814f/isolated-git-readback.json) SHA256 `e1a3ea8bad8016c60c8f27013e6df1f74c9189cafa61fff4f081baf006d6a1ed`.

이 결과를 실제 브랜치 커밋에 연결하려면 남은 두 장시간 조건과 Linux 소스·FD 검사 결과가 필요하다. 8.3의 상태는 진행 중이다.

### NAS 압축 전송의 제한된 실측

대상에서 고른 1MiB 구간 72개를 NAS ZIP에 저장한 뒤 다시 읽었다. 72MiB가 41.9MiB로 줄었고, 각 구간의 SHA256이 일치했다. 작성 36.9초, 판독 28.4초였다. 원래 복사와 함께 측정한 값이므로 전체 이관이 빨라진다고 단정할 수 없다. 현재는 원래 복사와 준비된 이어받기 절차를 유지한다. [표본·전후 크기·해시 기록](C:/Users/user/Desktop/SmartFactory/TLCZIP_PROBE_16522d0f/compression-roundtrip.json) SHA256 `b432b0cddffbc9707f12c851a8aa99f7d877d01b6567f83bae193187f4778989`, exit 0.

같은 NAS ZIP의 43,932,564바이트 순차 SHA256 읽기는 원래 복사와 함께 실행했을 때 64.6초였다. 파일 크기와 마지막 쓰기 시각은 전후에 일치했다. 이 관찰값에는 동시 I/O의 영향이 포함될 수 있다.

별도 C: 표본에서 Windows NTFS 압축과 압축 해제를 실행했다. 72MiB의 할당량이 54.3MiB로 줄었고, 압축·해제 단계 모두 파일 ID, 내용 SHA256, 마지막 쓰기 시각을 대조했다. 파일 종류에 따라 절감량 차이가 있어 이 표본만으로 실제 계산 파일의 공간 확보량을 확정할 수 없다. 원래 계산 파일은 별도로 압축하지 않았다. [할당량·원본 대조·실제 명령](C:/Users/user/Desktop/SmartFactory/TLCCOMPACT_PROBE_0fbb2ea9/ntfs-byte-roundtrip.json) SHA256 `8d8cbde9f9990c1c8ebc119a93d61c489f78438df3a95b3454b849b7ae797ca4`, exit 0.

### 작은 사전시험 직전 C: 여유 공간 재감소

다른 실패 실행 11건의 계산 파일 9,960개를 읽기 전용으로 점검했다. 할당량 약 158.6GiB에 표본 비율을 적용한 추정 절감량은 약 46.4GiB다. 이는 확보량 실측이나 장시간 검사 성공 보장이 아니다. [추정 근거](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/other-failed-graph-compression-estimate.json) SHA256 `df58a0ae65bc61a30afdb049cc758b65ea8cd018a510a3923193a185c45fc7d4`.

작은 사전시험 여유 공간을 확보하려고, 원래 검사에서 시간 제한으로 종료된 `TNATIVE_FULL_30d8528936de`의 계산 파일 `nodes_1` 한 개에만 NTFS 압축을 적용했다. 현재 NAS 복사 대상이나 통과한 검사 증거에는 포함되지 않는 경로다. 할당량이 13,893,550,080B에서 8,163,909,632B로 감소했고 SHA256, 크기, 파일 ID, 수정 시각이 입증 범위에서 일치했다. [압축 원문](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/local-compact-result.json) SHA256 `2d5bfcaf862f17e52ced6cc2b769663fc2cdb7edb388d6ec81861900f3c739c0`, exit 0.

압축 직후 C: 여유는 55,290,548,224B였지만 사전시험 시작 확인의 최종 디스크 검사에서 다시 50GiB 보호선 미만으로 떨어져 exit 1이었다. 03:59 KST 후속 확인에서 약 45.13GB, 압축 파일 할당량은 8,163,909,632B 그대로였으며 새 사전시험 폴더는 비어 있었다. 볼륨 전체 공간 감소의 원인은 미확정이다. 추가 파일 압축은 보류하고 기존 NAS 복사를 유지한다. 이번 exit 1은 사전 점검 결과이며 모델은 시작되지 않았다.

03:55:30~04:01:30 KST에 마지막 쓰기 시각이 포함된 64MiB 이상 파일을 일곱 후보 경로에서 제한적으로 찾았다. 확인 범위에서는 약 87MiB의 로컬 로그 하나가 조건에 맞았으나 이전 크기를 알 수 없어 해당 시각의 증가량으로 처리하지 않는다. 탐색 상한에 도달한 경로와 접근할 수 없는 항목이 남았다. [시간대별 메타데이터 조사](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/disk-change-window-readback.json) SHA256 `000e56681146a1ccea0c27ddfd02831545349a9bcbd92d2d448049648477893c`, exit 0. NTFS 변경 저널 본문 및 섀도 복사 저장 공간 조회는 현재 권한에서 거부됐다. 이 범위에서 약 10GB 감소 원인은 미확정이다.

04:13:07 KST 첫 폴더의 Robocopy 구간이 종료 코드 1(복사 수행)로 끝났다. 복사 로그에서 오류·누락·불일치 0건, 별도 목록 판독에서 디렉터리 2개·파일 4,575개·44,289,631,597B가 원본 계획과 일치했다. 파일 본문의 전체 해시 검사는 남아 있다. 같은 부모 작업이 두 번째 폴더 복사를 시작했다. [첫 폴더 복사 판독](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/target1-copy-readback.json) SHA256 `847974829bb8871077926be6d7366ca573c3e13a223cedb493c9ae13f78ffaae`, 별도 판독 exit 0.

첫 폴더의 원본·NAS 사본에서 읽은 64MiB 원시 파일 표본은 SHA256이 일치했다. 동시 복사 중 NAS 읽기·해시 계산은 7.75초였다. 이어 첫 폴더 전체에 대한 독립 SHA256 판독을 시작했다. 하나의 폴더를 닫은 뒤 다음 폴더에 쓰는 원래 작업과 읽기 범위가 분리된다. 판독기 SHA256 `f1ee9bf76cd4df01ab033a54fa12e0fce99dc5e10487bf3a62f639a26feeb061`, Ruff F exit 0. [시작 기록](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/target1-hash-started.json) SHA256 `c43eba32b02450ccd2a440edb55e671fa4ccc2dcabe6411af1f2085fbb18bd4a`. 최초 1GiB 순차 읽기를 101.594초에 관찰했다. 첫 파일의 최종 해시 비교와 나머지 전체 판독은 진행 중이다.

04:18:51~04:20:31 KST의 짧은 동시 실행 구간에서 판독 프로세스 읽기 약 1.07GB, 두 번째 복사 프로세스 쓰기 약 0.10GB 증가를 확인했다. 이 구간에는 두 번째 복사가 느려졌다. 먼저 끝난 폴더의 내용 검증을 앞당기는 선택이며, 전체 이관이 빨라진다는 근거는 아니다.

시간 제한 종료 뒤 이어받기가 필요하면 첫 폴더의 독립 판독을 재사용할 수 있도록 R2를 준비했다. 완료 영수증·4,575개 전체 경로와 원본 해시 목록을 대조하고, 현재 사본의 파일 ID·크기·수정 시각이 기록과 같은 파일에만 기존 해시를 사용한다. 현재 식별값이 달라진 파일은 다시 SHA256을 읽는다. 처음에는 식별값 배열의 순서 차이로 준비 검사 exit 1이었으며 순서를 정규화한 뒤, 실제 NAS 파일 재읽기와 완료되지 않은 증거의 거절·변조된 항목 여섯 종류를 검사했다. 최종 집중 검사·Ruff F·14,801개 기존 계획 준비 판독은 exit 0이다. [이어받기 R2 준비 판독](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/resume-r2-preparation.json) SHA256 `93913c0622e50f25e7b76b3133b87631030d5c107a537fcb0c8c7b53bb351bb3`. 실제 첫 폴더 처리는 계속 진행 중이며 R2를 실행한 사본은 아직 없다.

04:52 KST에는 첫 파일을 통과한 실행 중 출력(`complete_files=1`, 누적 읽기 21,482,373,120B)을 확인했다. 고정 판독기의 처리 순서상 원본의 가장 큰 `nodes_0` 20,450,574,336B에 해당한다. 완료 수는 내용 해시와 양쪽 파일 식별 대조를 통과한 뒤 증가한다. 확인 시 파일별 영수증은 아직 버퍼에 있었으므로 실행 중 기록으로 보존한다. [첫 대형 파일 통과 관찰](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/target1-first-file-observed.json) SHA256 `4ed16e636bae58a690c61526ba00af248c6c5d025855b0f8038ae2fea7e44883`, 판독 exit 0. 첫 폴더 전체 해시 검사와 두 번째 폴더 복사는 계속 진행 중이다.

05:07 KST에는 파일별 기록의 처음 250개(29,106,555,402B)를 읽어 원본 목록의 경로·내용 해시와 대조했다. 새 이어받기 도구가 실제 기록의 파일 식별자 형식을 해석하는지 확인하고, 세 파일의 현재 원본·사본 식별자도 대조했다. [저장된 부분 기록 검산](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/target1-durable-prefix-readback.json) SHA256 `dee204d9217c8e25bd496f928c8763823373a096819b1d4b96e4f7c75f8793b9`, exit 0. 첫 폴더 전체 및 이관 완료 판정에는 4,575개 전부의 완료 결과를 사용한다.

05:51:55 KST 두 번째 폴더의 복사가 종료 코드 1(복사 수행)로 끝났다. Robocopy 로그의 실패·불일치·추가 항목은 0건이다. 별도 판독에서도 파일 3,943개·36,431,925,359B의 상대 경로와 크기가 원본 계획과 일치했다. 해당 폴더의 본문 SHA256은 미검사이며, 같은 부모 작업이 세 번째 폴더를 복사 중이다. [두 번째 폴더 복사 판독](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/target2-copy-readback.json) SHA256 `ee030f2b4da198706b2a087d31726abb48282527b164f05f666ef25c85b31f75`, exit 0.

06:05:34 KST 원래 복사 세션은 세 번째 폴더에서 실제 시간 제한 종료(exit 1)를 기록했다. 첫 두 폴더 구간의 복사 로그·종료 기록·해시는 일치했다. 세 번째 폴더에 있는 1,774개·6,631,554,848B는 계획과 이름·크기가 일치하고, 1,206개는 아직 없었다. 네 번째와 다섯 번째 사본 폴더는 생성되지 않았다. [시간 제한 종료·부분 사본 판독](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/original-copy-timeout-readback.json) SHA256 `917ea41f446ccf65168a723b7dccb8ed80fb3487291f281274908761d84f4ca1`, exit 0. 첫 폴더의 독립 SHA256 판독이 여전히 실행 중이다. 완료 기록을 확인한 후 이어받기 R2에서 이미 검증한 첫 폴더의 해시를 사용할 수 있다.

06:21 KST 첫 폴더의 별도 판독기는 실제 exit 0으로 종료됐다. 4,575개 파일·44,289,631,597B의 NAS 본문 SHA256이 원본 목록과 일치했다. [첫 폴더 전체 해시 결과](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/target1-hash-result.json) SHA256 `7387e406247c6f6836a5d34c428fc75d230331c5ed7b5078c8ab5e4ad25b0214`. 이 영수증을 고정한 이어받기 R2 준비 명령은 원래 14,801파일·137,486,934,623B와 해시 재사용 대상 4,575개를 확인해 exit 0이었다.

06:21:31 KST 같은 범위의 이어받기를 시작했다. 실제 Python 54456(부모 36212)의 읽기와 쓰기가 시작됐으며, 새 복사는 `Z:\SmartFactory\20261122\records\TLCARCH_3b3fb404\resume-2f1da8c1f7c9`에 저장된다. [이어받기 시작 기록](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/resume-started.json) SHA256 `fca887eab7ef2bed215e2f1aaa8f3fdcb1c5c439ca637338b34cfcffec5a583d`. 첫 폴더 전체 해시 확인과 이관 전체 완료는 구분한다. 이관 도구의 전체 판독 및 C: 원본 정리 승인 단계는 남아 있다.

정리 후보인 C: 경로 다섯 개는 현재도 계획의 14,801파일·9디렉터리, 파일 ID·크기·수정 시각과 일치한다. 모든 대상 파일의 링크 수가 1임을 재확인했다. Windows가 보고한 할당량 합계는 137,486,934,623B(약 128.0GiB)다. 다른 사용량이 그대로라면 현재 약 41.8GiB와 합해 약 169.8GiB 여유가 예상된다. 실제 확보 공간은 전체 이관 검증과 승인된 정리 후에 다시 측정한다. [다섯 경로와 실제 할당량](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/cleanup-source-allocation-readback.json) SHA256 `f824f5f6b37558200c8e08a357c25070d02da03ee2852aa5bd6426944dddaf45`, exit 0.

이어받기 작업이 기록한 첫 437개·1,349,668,207B의 원본 경로·새 NAS 경로·크기·내용 해시를 원래 목록과 대조했다. 전부 새로 복사하고 SHA256을 확인한 기록이다. 그중 세 파일은 현재 NAS의 크기와 일반 파일 여부를 별도로 확인했다. [이어받기 부분 기록 판독](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/resume-prefix-readback.json) SHA256 `a623192af7a19b0394af0238587806488a5d3a83aaaae76c2d75ca8e6ef4e954`, exit 0. 전체 판독과 원본 정리는 진행 전이다.

전체 결과가 생성되면 로컬·NAS 종료 기록과 복원 목록을 각각 해시 대조하고, 원래 14,801개 전체 경로·이관 방식·실제 NAS 파일의 존재와 크기를 확인할 독립 판독기를 준비했다. 실제 진행 기록 2,342개·7,547,836,307B의 경로와 해시 대조, 정상 2개·잘못된 목록 8개 검사, Ruff F가 각각 exit 0이었다. [최종 판독기 준비 결과](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/archive-final-audit-preparation.json) SHA256 `8b6d9cdf5ac0bb9390438408b5e834ac35088c1e5a02b446815b72bbbb5d0ceb`. 최종 판독은 실제 이어받기 종료 뒤 수행하며, 현재 진행 결과에는 전체 통과나 정리 승인이 없다.

### 새 계약의 작은 사전시험 완료 (2026-11-22)

C: 여유가 54,988,816,384B로 회복돼 기존 50GiB 보호선을 충족했다. 새 계약의 입력, 종료 기록 113개, 사전 검증 자료 5,912개를 확인한 뒤 기존 Windows 실행기로 작은 사전시험을 시작했다. 사전 검사 첫 호출은 `-S`로 가상환경의 `psutil` 로딩을 막아 exit 1이었다. `-I -X utf8 -B`로 다시 읽어 exit 0을 확인했으며 계약과 도구 파일은 동일하다.

07:39:35~07:40:30 KST의 Windows 실행에서 실제 소유 작업 종료 코드 0과 남은 프로세스 0을 확인했다. 작은 모델은 생성 17,637개, 고유 5,916개, 탐색 대기 0개로 종료했다. [실행 원문](C:/Users/user/Desktop/SmartFactory/IDXCFX_9f06ed3355e8/outer-owned-job-result.json) SHA256 `a9ed4e0f9d1352a3cd389bf2904b2c3fb905f156842236711228806b4aa4beff`. `audit_rehash.py --action fixture`의 독립 판독은 exit 0이다. [작은 사전시험 판독](C:/Users/user/Desktop/SmartFactory/IDXFULL_b5a26e1390b6/fixture-readback.json) SHA256 `8a4b23eca8b71e2cdacddd130edc18a45a858363abd653c8b6cf6b986c383923`.

이 결과에 연결한 [두 종료 조건 실행 요청](C:/Users/user/Desktop/SmartFactory/SHELLLAUNCH_49d52f680842/launch.json) SHA256 `66c3221008da0d3865b7b5aa45c0b617ed43d7043ebe4e16ad5246b2bfdb3af8`의 `Prepared`는 exit 0이다. C:의 보호선 위 여유가 약 1.2GiB여서 장시간 실행은 보류한다. NAS 이관과 검산 이후 공간을 확보하고 `DrainTerminates`와 `CallerReturns`를 순서대로 실행한다. U04/8.3은 진행 중이며 Task Master는 완료 26개·진행 1개·대기 18개다.

### NAS 이관 완료와 C: 정리 승인 대상 (2026-11-22)

09:54 KST에 이관과 독립 최종 판독이 각각 exit 0으로 완료됐다. 고정 목록의 14,801개·137,486,934,623B에 대해, 이미 본문 해시를 확인한 첫 사본 4,575개를 파일 식별값 대조 후 재사용했고, 이전에 복사한 사본 5,717개와 새 사본 4,509개는 현재 본문 SHA256을 확인했다. 독립 판독은 두 위치의 결과 및 복원 목록, 사본 경로·크기, 현재 원본의 식별값과 링크 수를 대조했다. [이관 결과](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/resume-result.json) SHA256 `5cc647f9aa6fdc86179e2a617553ffd32a04769f02cc59ec786b8667f5d9f72b`. [독립 판독](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/resume-final-independent-readback.json) SHA256 `9f1e710a9a52b0854d1636db685dc8dac7318095076f3bdbed5e64d7706f8e6e`.

C:에서 영구 제거를 검토하는 범위는 중단된 네 실행의 다음 다섯 계산 폴더다.

| 삭제 대상 절대 경로 | 파일 | 바이트 |
|---|---:|---:|
| `C:\Users\user\Desktop\SmartFactory\TPAIR_FULL_5b47be35f1a2\DrainTerminates\states` | 4,575 | 44,289,631,597 |
| `C:\Users\user\Desktop\SmartFactory\TPAIR_FULL_120aa4ee41b0\DrainTerminates\states` | 3,943 | 36,431,925,359 |
| `C:\Users\user\Desktop\SmartFactory\TPAIR_FULL_8b368437a023\DrainTerminates\states` | 2,980 | 25,648,991,325 |
| `C:\Users\user\Desktop\SmartFactory\IDXDIRECT_43afd81367db\DrainTerminates\states` | 2,724 | 22,253,822,022 |
| `C:\Users\user\Desktop\SmartFactory\IDXDIRECT_43afd81367db\index-DrainTerminates` | 579 | 8,862,564,320 |
| **합계** | **14,801** | **137,486,934,623** |

복원할 때에는 NAS에 보존한 파일을 복원 목록에 기록된 원래 경로로 복사한다. C:에서 지워진 이 다섯 폴더의 복원에는 NAS 사본이 필요하다. 소스, 모델, 로그, 실패·자원 기록, 계약 및 통과한 `IDXSHIP_18afbdb0a5c2` 결과는 보존 대상이다. [원래 경로와 NAS 경로의 복원 목록](Z:/SmartFactory/20261122/records/TLCARCH_3b3fb404/resume-2f1da8c1f7c9/resume-file-map.jsonl) SHA256 `988f0ada3e0ad51edf4f19f4de4a135eda52a4f0ceae107a49ed8d1805f072df`.

이관 후 확인한 프로세스 703개·서비스 342개·예약 작업 228개와 새 계약의 고정 경로 7,051개에는 대상 계산 폴더의 사용 참조가 없었다. 기존 검토의 바로가기 18개와 역사적 경로 참조는 [의존성 기록](C:/Users/user/Desktop/SmartFactory/TLCARCH_20261122_3b3fb404/dependency-review.json)에 보존했다. 검토 시 C: 여유는 50.95GiB였다. 대상 파일의 확인된 할당량은 약 128.04GiB이고, 다른 사용량이 같으면 정리 후 약 179.0GiB가 예상된다. 실제 확보량은 삭제 직후 다시 측정한다. 삭제는 이 정확한 목록에 대한 승인을 받고 직전 재확인을 마친 뒤에만 진행한다.
