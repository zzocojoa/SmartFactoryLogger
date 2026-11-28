# HTTP 저장 무결성 — 실제 진행할 미완료 작업

2026-11-27 현재 **U05·U04·U06과 U08의 10.1–10.3·11.1 완료, 11.2 진행 중**이다. 8.6은 기존 형식, 비활성 기능, 상세 기록 누락, 확인된 저장 오류를 통합 14건에서 확인했다. [8.6 검증 기록·SHA256](Z:/SmartFactory_v2_next/verification/20261127/U04_8_6_EVIDENCE_VERDICTS_20261127_R1/verified-records.json)
하위 45개 중 **완료 39개·진행 1개·대기 5개**, 남은 것은 U08·U09의 2묶음과 6개 하위 단계다. 아래 장시간 실행은 이력이다. 전체 모델은 U08의 11.2 출시 필수 조건에서 미검증으로 유지한다.
별도A01은 이 집계 밖이다. 작업 수는 결함 수나 기능 완성도 점수가 아니다.

**현재 작업은 11.2**다. 여섯 번째 `npm run health`는 9개 구성 모두 exit 0이었다. F01을 포함한 백엔드 1,683개가 건너뜀 없이 통과했고 시작·종료의 입력 1,054개 SHA256이 일치했다. 검증한 코드의 기준 커밋과 작업 트리 해시를 보존했으며, 최종 커밋 결합은 11.2에서 확인한다. [전체 검사 통과와 F01](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_HEALTH_20261127_R7/verified-records.json) · [이전 검사 이력](http-persistence-taskmaster-progress-20261028.report.md)

11.2의 Windows 판독·체크포인트 도구 시험 90개와 7개가 통과했다. 기존 후보 도구 42개는 보관 시점의 원본 소스를 사용한 시험에서 통과했고, 현재 소스의 해시 차이로 실제 판독이 거절된 기록을 보존했다. 원래 모델에서 추적 상태를 참조하는 98곳을 확인했다. 현재 온도 기록 코드는 격리 시험에서 설정 식별 정보를 담은 레코드가 제한된 추적 공간을 초과하면 저장 인계 전에 거절을 계상했다. 이 경계의 원래 모델 대응과 전체 판정은 남아 있다. [시험 원문과 NAS SHA256](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_DIRECT5_SOURCE_AND_TOOLS_20261127_R1/verified-records.json)

10.3은 API 36개 응답과 실제 화면 구성요소 10개 경우, 같은 실행의 CSV 4행과 과거 14개 판정을 대조했다. [10.3 검증 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_3_INTEGRATED_20261127_R2/verified-records.json)

**이전 모듈 회귀 실패 6개와 프로젝트 타입 오류 4개 해결.** 메타데이터 예약량 시험 2개에 기존 4,096바이트 설정 식별 예약을 반영했다. CSV 메타데이터 파싱 실패는 문자열만 로그에 넘겨 예외 수명 시험의 하위 사례 4개가 기본 pytest 로그 설정에서 통과했다. 수정한 소스에서 관련 4개 모듈 회귀 299개와 하위 사례 658개, 프로젝트 Mypy 14파일이 exit 0이었다. 11.2의 최종 전체 검사·별도 타입 검사·원래 모델 판정은 남아 있다. [초기 실패 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV06_20261127_R1/verified-records.json) · [수정과 재검사](Z:/SmartFactory_v2_next/verification/20261127/U08_10_2_RV07_AND_REGRESSION_REPAIR_20261127_R1/verified-records.json)

직전 U05는 최종 관련11모듈834개·0skip·exit0, Unicode 산술 증명, 실제0.5초/기본3초 poll·1초flush와 설정/게시 보호 관찰9조건으로 완료 검산했다.
이는 전체health·새설치본·현장/운영 승격 완료가 아니다. [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)과 [최종 범위 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.4-unicode-preflight-cost-r1/regression-wide-r2/verification.json)에서 실제 source hash·명령·로그·범위·제한을 확인한다.
이전4/4·3/5거절·625.4151ms·false close/FAIL과 현재 원시 관찰을 모두 보존했다.

기준: [작업 목록](../../.taskmaster/tasks/tasks.json), [실행계획](../01-plan/features/http-persistence-taskmaster-20261028.plan.md), [구현 계약r4](../01-plan/features/http-persistence-integrity.plan.md).

## 남은 작업 요약

`shipped-small3`의 원래 실행은 독립 판독 exit 0으로 완료됐다. 최신 `DrainTerminates`는 11월 26일 21:37 KST에 24시간 한도로 종료돼 `NOT_VERIFIED`다. 21:37:23의 완료 저장분을 직접 읽어 **처리 완료 356,351,112개와 당시 대기 57,350,084개**를 확인했다. 재개용 목록의 전체 순서·중복·SHA256과 대기 파일의 건수는 별도 판독에서 일치했다. 11월 27일 본 조건의 원본 313,913개를 NAS에 보존했다. 전송 중 파일별 SHA256을 검산하고, 독립 판독에서 전체 증표와 파일 목록을 대조했다. `shipped-small3` 시험 사본은 저장 지점에서 이어가 02:35 KST에 고유 상태 36,202,260개·대기열 0·최종 속성 검사 Java exit 0으로 종료됐다. 독립 판독에서 기존 검증의 그래프 노드 787,760개와 내용 차이 0을 확인했다. 기존 비교 도구의 `NOT_VERIFIED` 기록과 집계 방식에 따른 차이 16,440개도 함께 보존했다. 다음 조건 `CallerReturns`는 대기 상태다. [시험 종료 기록](Z:/SmartFactory_v2_next/verification/20261127/U04_RECOVERY_TERMINAL_20261126_0c13d22f/terminal-graph-audit-result.json) · [현재 실행·검산 근거](../../artifacts/temperature-policy-binding/20261122/binding-26be159d/execution-start.md)

|실행 순서|ID / 단계 수|앞으로 할 일|분류|
|---|---|---|---|
|현재|U08 /3개:11.2–11.4|독립 도구·전체 모델 검증과 새 설치본 빌드·격리 검사|출시 검증·패키징|
|다음|U09 /3개:12.1–12.3|검증된 변경의master 통합·원격 반영|통합|
|별도|A01 /위 6개 밖|설정과 실제 수집 주기 불일치 처리|확인된 결함·계획 등록 필요|

11월 27일 06:52 KST에 `DrainTerminates` 본 검사를 마지막 저장 지점에서 재개했다. Java PID 46964가 저장점의 처리 완료 목록 356,351,112개를 읽은 뒤 복원을 진행하다 10:08 KST에 Windows 예약 메모리 여유 2.90GiB로 3GiB 보호선에 닿아 종료했다. Java exit 1·Windows Job 잔류 0이며 복원 완료와 새 탐색 기록은 없다. 종료 후 저장점 파일 7,020개의 SHA256이 기존 NAS 기록과 일치했다. 다음 실행은 같은 저장점의 처리 완료분을 재사용할 수 있다. 이번에 중단된 복원용 인덱스는 현재 실행기로 다시 만들어야 한다. 대기열 소진, 최종 시간 속성 검사, Java·Windows Job 정상 종료, Windows·Ubuntu의 독립 판독과 `CallerReturns`가 남는다. [중단 및 저장점 검산 근거](Z:/SmartFactory_v2_next/verification/20261127/U04_DRAIN_RESUME_COMMIT_STOP_20261127_f10f966bf4e8/verified-records.json)

같은 저장점의 원본 그래프 포인터 파일을 7,061,537,184바이트 경계까지 전수 판독해 356,350,364개 기록을 확인했다. 현재 복원 도구는 이 범위를 인덱스 생성과 다음 탐색 후보 복원에서 각각 읽는다. 이 수는 두 복원 작업의 진행률을 계산하는 데 사용할 수 있다. 복원 후 새로 탐색할 상태 수와 최종 완료 시각은 아직 확정되지 않았다. [복원 입력 전수 판독](Z:/SmartFactory_v2_next/verification/20261127/U04_DRAIN_RESTORE_POINTER_DOMAIN_20261127_f10f966bf4e8/verified-records.json)

복원 도구 R2의 격리 사본은 이미 초기화된 인덱스의 항목을 유지한 채 저장점의 포인터 수만큼 용량을 확보하고, 두 복원 단계의 실제 기록 수를 각각 출력한다. 용량 확장 시험에서 기존 162개 항목과 완료·대기 표시를 대조했다. 작은 저장점의 정상 완료 및 두 시간 속성 위반 사례의 결과가 기존과 일치했고, 잘못된 포인터 수는 복원 완료 전에 거절했다. 추가 시험은 첫 실행이 Windows 예약 메모리 3GiB 보호선에서 중단된 뒤 여유가 회복된 시점에 새 격리 폴더에서 완료했다. 실제 그래프 복원 경로에서 기존 256개 완료 표시, 저장 노드 8,192개, 다음 탐색 후보 8,192개를 대조했고 두 방식의 매핑이 일치했다. 본 검사 결과는 미검증이다. [R2 검증](Z:/SmartFactory_v2_next/verification/20261127/U04_DRAIN_PRESIZE_R2_20261127_f10f966bf4e8/verified-records.json) · [추가 그래프 시험](Z:/SmartFactory_v2_next/verification/20261127/U04_DRAIN_PRESIZE_GRAPH_20261127_f10f966bf4e8/verified-records.json)

중단 실행에서 새로 생긴 원본 46,490개·19,534,685,214바이트를 NAS ZIP으로 보관하고 저장한 모든 원본 항목의 SHA256을 다시 읽어 대조했다. 독립 판독으로 목록·참조용 파일 두 개를 제외한 원본 파일 수·크기가 증표와 일치함을 확인했다. 기존 79,710,570,773바이트의 저장점은 이미 검산한 NAS 사본을 참조하며, 로컬 원본도 보존 중이다. [NAS 전체 검산 증표](Z:/SmartFactory_v2_next/verification/20261127/U04_DRAIN_RESUME_COMMIT_STOP_20261127_f10f966bf4e8/unique-run-files-verified.json)

`DrainTerminates` 원래 실행 인수에 격리 검증을 마친 R2 클래스와 검산된 포인터 범위를 결합할 수 있음을 읽기 전용으로 확인했다. 지정 모델·시간 속성·시드·저장점 경로는 원래 인수와 대조했다. 로컬 저장점 범위 7,020개 외에 이전 재개에서 생긴 세 파일이 있어 실제 실행 전에 별도 실행 영역을 준비하고 저장점 재사용 검사를 해야 한다. 대시보드의 복원 단계 표시를 포트 8766에 반영했고 서버 시험 19개, 격리 Chromium 표시 시험 및 실제 HTTP HTML 해시 판독은 모두 exit 0이었다. 본 검사는 중단 상태다. [실행 인수와 대시보드 검산](Z:/SmartFactory_v2_next/verification/20261127/U04_DRAIN_PRESIZE_BINDING_20261127_f10f966bf4e8/verified-records.json)

R2를 기존 Windows Job 실행기에 연결했다. 고정 실행기·R2 클래스·입력 증표를 검사하고, 이전에 재생성된 세 파일은 시작 자원이 충족된 뒤 해시를 대조해 별도 보존하는 경로를 준비했다. 저장점과 신규 실행 폴더의 사용량 합계에 원래 150GiB 한도 및 C: 50GiB 보호선을 적용한다. Windows PowerShell 5.1 사전 확인은 자식 없이 exit 0, 잘못된 실행기 해시는 exit 1, 보호 경계 7개와 대시보드 19개 및 Chromium 검사는 exit 0이었다. 11:24 KST 원래 측정기로 연속 3회 확인한 결과 모두 물리 RAM 여유 10.0625GiB와 Windows 예약 여유 10GiB의 시작 조건에 미달했다. R2 본 실행 폴더는 생성되지 않았고 첫 번째 조건은 미검증이다. [보호 실행기와 자원 측정 검산](Z:/SmartFactory_v2_next/verification/20261127/U04_DRAIN_PROTECTED_R2_20261127_f10f966bf4e8/verified-records.json)

중간 저장은 대기열과 당시까지 만든 상태 그래프를 복원한다. 현재 검증기는 최종 단계에 들어가면 그래프의 연결을 새 작업 대기열과 스택으로 검사한다. 이 최종 검사 중 한도에 걸리면 마지막 저장점 이후의 작업과 최종 그래프 검사를 다시 수행해야 한다. 실제 실행에 쓰인 검증기의 바이트코드를 읽어 확인한 범위이며, 본 조건의 재개 성공은 별도로 검증한다. [최종 단계 재개 범위 확인](Z:/SmartFactory_v2_next/verification/20261127/U04_FINAL_STAGE_RESUME_READBACK_f10f966bf4e8/final-check-resume-readback.json)

[현재 실행 기록](../../artifacts/temperature-policy-binding/20261122/binding-26be159d/execution-start.md)

**11월 26일 00:42 KST 진행 기록:** 이전 실행 자료 166,928개·69.71GB의 NAS 이관과 독립 검산을 완료했다. 사용자가 승인한 로컬 계산 폴더 네 곳을 모두 정리했고 두 차례에 합계 103.61GiB를 확보했다. 00:03 정리 직후 C: 여유는 184.68GiB였다. 00:42의 `DrainTerminates` Java PID 45376 로그는 고유 상태 75,276,886개와 탐색 대기 17,309,811개를 기록해 계약의 최소 확인 수 66,449,979개를 넘겼다. 당시 `CallerReturns`와 최종 소스·Git 결합은 대기 상태였다. [NAS 검산 및 로컬 정리 기록](Z:/SmartFactory_v2_next/verification/20261125/PF40_20261125_c651d1b5/second-approved-reclaim/verified-records.json)

11월 23일 `DrainTerminates` 실행은 12시간 한도로 07:38 KST에 종료됐다. 마지막 고유 상태는 234,300,541개, 탐색 대기는 40,983,387개였다. 전체 자료 126,405개의 NAS 보관과 독립 검산을 마쳤으며, 당시 `CallerReturns`는 대기 상태였다. [이전 실행·검산 근거](../../artifacts/temperature-policy-binding/20261122/binding-26be159d/execution-start.md)

후속21 판독기는 이전 계약 바이트로100개 실제 회귀를 마쳤지만 현재 계약용 변경과 실제Linux source·FD는 미실행이다. 과거311개 소스목록·정책5개의 준비/판독 exit0도 당시 이력이다. 현재 파일을 다시 대조하니 이 목록의 caller/시험2개가 변경됐고 `MemorySamplingGC` 모델/행렬/변이3파일이 빠져 있어 최종 소스 관문에 그대로 사용할 수 없다. 과거 해시2곳/시험경로12곳의 C53 patch도 미적용 상태로 보존하고 현재 계약에 적용하지 않는다. 원래 두full action·각native 판독 후 실제 새 계약에 결합한 변경·관련 회귀/Linux를 수행하고 최종 소스목록/정책을 갱신한다. 기존285/306/311 및 과거222개 자료는 당시 이력으로 보존하며 새 현재 소스의 실제Git객체/checkout·최종commit 결합으로 사용하지 않는다. 원래 두singleton·최종 전체판독/Linux·새 바이트/Git/source/model/commit 결합과8.4이후가 남는다. 이전FAIL·원문·고정해시를 다시 쓰지 않으며 [단일 사실 기록](verification-index-gates-20261118.report.md)을 따른다.

**앞선 전체 탐색과 보존 근거:** R2 전체 탐색은 시간 한도·실제Java/controller exit1로 종료했고 세션46696도 닫혔다. 첫조건의 최종 temporal 검사는 미완료이며 둘째조건은 시작하지 않았다. `TPAIR_FULL_120aa4ee41b0`의 마지막 부분값은 distinct164,003,809/queue32,078,011이다. [실패-only 독립 검산R2](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/paired-budget-stop-root-r2.json)는 실제exit0으로 시간 종료·저장 표본·원래OS신원의 종료·job active0을 확인했다. 종료 순간의 자원/peak 기록2개는 없어 `NOT_VERIFIED`다. 앞선 읽기300초 소진·exit1은 보존했고, 실패 자료 읽기만900초로 선언한 R2는76.218초에 끝났다. 원래full/양성/Linux 시간 조건은 변경하지 않았다. 동결R2 source12개104,809바이트는 [정확한 근거 사본](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r2/sources/source-map.json)으로 보존했다. 원본TLC의 OOM 복구 오류와 JVM 즉시exit3 옵션은 [별도64MiB 시험·독립 검산](C:/Users/user/Desktop/SmartFactory/TPAIR_DIAG_20261117_cf4350003750/nodeptr-root-r1.json)으로 구분하며 R2가 해당 오류 경로에 진입했는지는 미확정이다. 같은 조건을 자동 반복하지 않고 이전FAIL/NOT VERIFIED를 보존한다. 두full 완료·native/Linux 사후검산·현재소스/커밋 결합·8.4 이후는 계속미완료이며 원래12/13·8.3진행을 유지한다.

**최종 소스 결합 준비:** 새 전체 실행을 유지하며 반영 입력159개(사용자 보호4개 제외)와 공유 Lean96입력의 바이트/HEAD 대조를 exit0으로 확인했다. 미커밋 증명5파일을 목록에 보완했다. 새 작업본 대조에는 반영 후보155개와 공통 증명67개를 합친222개를 포함하며, 경로별 규칙5개의 준비·별도 판독은exit0이다. 실제 저장소 정책은 변경하지 않았다. 새 Git 저장/추출 시험·실제 최종 커밋 대조는 남는다. 이는 준비 목록 검산이며 전체 모델이나8.3 완료가 아니다. [누락 발견·원시 검산·후속 범위](verification-index-gates-20261118.report.md)를 따른다.

확장 Git 실행기의14개 제어 검사·Ruff F·실제 CLI 거부 검사는의도한 종료로마쳤다. 실제 전체 모델 두 조건과 후속Linux 검사가완료된 뒤222입력의 Git 저장/추출과독립 판독을실행해야 한다. 새 Git fixture는아직NOT_RUN이며 최종source/commit결합도미완료다.

별도 판독기도11개 제어 검사와 기존 Git 객체1개의 실제 읽기/거부 확인을마쳤다. 이는 판독 경로의 준비이며 새222입력의 전체 판독을대신하지 않는다. 실제 실행 결과의 객체·추출 파일·원시 명령 대조는아직NOT_RUN이다.

## U04 — 세 저장 경로의 생산부터 종료까지 독립 대조

**이전 full-r4의 준비·진행:** R10 도구106개·0fail/error/skip과17소스/109fixture의 결합을 확인했다. runtime R6 자격 검증과 새 lifecycle 근거를 포함한 [준비 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r4/preparation-root-r1.json)은 현재 계약 `b39016201a4d30efe4602a96ec799bd59a4598e1c982ffdb053e599df74e7849`와 연결된다. runtime 영수증의 파일명은 계획된 `runtime-root-r5.json`이지만 내용은 R6 manifest에 연결되며, 이전 R5 RAM 거절 결과는 보존했다. 실제 전체 모델의 현재 상태와 남은 관문은 위 '바로 다음 작업'을 따른다. 아래 R3/R1/R2 서술은 당시 실패·준비 이력이며 현재의 실행 중단이나 자격 미충족을 뜻하지 않는다.

**이전 full-r3 준비 기록(2026-11-17):** 최적화Python·실제수명·종료 관찰 guard를 최종 소스에 보완했다. R8 도구95개·0fail/error/skip·exit0과 실제 소유 runtime R4 normal0/OOM3·독립 reader0, 새 lifecycle5조건/정리0을 검산했다. 최종16소스와 fixture102개를 결합한 full-r3 계약도 준비했다. 첫 전체 시작 세션31131은90.742초·exit1이며90개 RAM 표본이17,197,686,784–17,343,250,432바이트로 시작 기준에 미달해 본체가 생성되지 않았다. 당시 같은 기준으로 시작할 RAM 여유가 필요했으며, 두full 및 후속 관문은 미완료였다. [당시 runtime 근거](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-root-r4.json) · [당시 준비 근거](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/preparation-root-r1.json) · [시작 거절 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-r3/startup-refusal-root-r1.json).

**이전 runtime R1/R2 준비 기록(2026-11-17):** 주담당1+서브3의 독립 읽기 검토를 재확인했고 실제 세 검토를 완료했다. runtime R1은 실제normal0/OOM3을 수집했지만 venv launcher와 interpreter의PID가 같다는 reader 가정 때문에 판정exit1이며 양성 receipt가 없다. 직접 부모의PID/생성FILETIME/실제exe·소유root 수명·고정exe hash를 결합하도록 수정했다. R2는 compiler0/flags0 뒤 sizing 실행 전 가용RAM16,597,938,176바이트가 기존 시작 하한16,642,998,272바이트보다 작아 중단됐다. 실제outer1·두 원래 프로세스 종료·최종job active0을 확인했지만 runtime 자격 검증은 계속미완료다. 후속10개 읽기 표본도 기존 안정 시작 기준17,783,848,960바이트에 미달해 새 실행을 시작하지 않았다. 현재16소스에 결합한 도구 검사87개·0fail/error/skip·exit0은 parser/가상 reader/실행 순서의 좁은 결과다. 실제OOM 소유 경로의 최종 독립 판정·새 lifecycle/전체 계약 동결·두full·Linux gate·소스/커밋 결합은 여전히 남는다. [도구 검사](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/full-tool-tests-r7.json) · [R2 자원 중단 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-paired-full-preparation-r1/runtime-r3-preparation-r1/runtime-resource-stop-root-r2.json). 기존12/13·8.3진행은 유지하며 서버와 제품 코드는 이번 준비로 변경하지 않았다.

8.1은 실제poll·영속trace 연결, native534개와 보존한3회poll의 생산3=제외1+접수1+거절1/실제 저장ID2 한 번, 최종한정모델/주 담당자독립 검산으로 완료했다. 8.2는 이미지 취득·제외/거절·원래 binding을 연결하고 native366개·별도7회 취득 파일/ID 대조·17구성/17도달/18변이·86709cd7의 실제 소스/커밋 대조로 완료했다. 남은 것은 아래8.3–8.6이다. 원래 실패와 완료 범위는 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에서구분한다.

[현재 검증기](../../backend/FacilityData/persistence_validation.py#L904)의 범위는 `CSV_ADMISSION_AND_REQUIRED_SINK_EVIDENCE`, 전체 `data_integrity_status`는 `NOT_EVALUATED`다. [온도 접수 호출부](../../backend/FacilityData/drivers/spot_api.py#L3409)와 이미지 취득은 새 생산 범위·제외/거절의 영속 trace와 연결됐지만 세 저장 경로 전체의 독립 검증기는 아직 완성하지 않았다. 완료된 이미지 취득/접수 증거도 필수 출력 데이터와 종료의 전체 대조를 대신하지 않는다. 아래8.3–8.6의 전체 대조가 남는다.

- **8.3:** CSV 출력별 결과, JPEG/이미지 fact, 데이터/추적 증거의 성공·실패를 분리한다. 실제 접수·두 출력·원래 source 수명·정상 종료·상태 API·hash 예약을 연결했고, 최신 관련12모듈540개·0skip·252.972초·exit0(F01 포함), Ruff2파일·프로젝트 Mypy14소스 exit0으로 검사했다. JPEG 성공/fact 복구대기, metadata만 재시도,128MiB 실제 hash·snapshot 없음·Unicode, Thread.start 실패, 원래 publisher 실패, 초기화 재시도·새 실행 재시작·CSV 초기화 owner의 같은 실행 인계를 포함한다. 이미지 한정 모델30/30조건·33/33도달·39/39변이와 Lean25파일 근거는 독립 검산했다. 온도는 원래13조건 중12조건을 초기 상태 검사 근거로 확인했다. 마지막 direct5는 R3의 실제 GC 압력을 확인한 뒤 부분 결과/Java143/NOT VERIFIED를 보존하고, 같은 모델/cfg·16불변식·2시간 속성을 힙11GiB/RSS11.5GiB의 R4로 실행했으나 RSS 상한 위반으로 종료해 원시 RESOURCE_NOT_VERIFIED를 보존했다. Linux R6와 초기 Windows native 시작 관찰은 메모리 미달로 종료했다. 이후 자원 변화로 Windows full direct5가 실제 시작됐지만279.438초 뒤 전역 paging 카운터 변화 또는 리셋 guard로 중단돼 Java1/NOT VERIFIED를 보존했다. 실패 순간 표본이 없어 증가·감소·리셋이나 원인 프로세스를 확정하지 않는다. 새 resident/private commit·시스템 commit 여유 정책의40경계·실제 정상/오류 환경 시험·563도구/32소스 검산은 완료했다. 이후90개 시작 표본의 RAM 미달·본체/Java 미생성/exit1 기록을 보존한 뒤, 실제 자원 여유가 확보된11월16일22:52에 같은 전체 모델을 새 빈 폴더에서 시작했다. 이 full 실행은11월17일04:52에 시간 예산 소진·실제Java1로 중단돼 NOT VERIFIED로 보존했다. 고정563도구/32소스·저장 표본·잔류0의 독립 검산은exit0이며 종료 순간의 최종 자원/peak 근거는 미검증이다. 동일한 전체 모델·16불변식·두 시간 속성을 유지하는 다음 실행 방법 검토와 정상 전체 완료·Linux 보존 자료 사후 대조는 남는다. 복구 중 시간 속성 경로 손실이 확인된 기존 checkpoint 재개 PASS는 완료 근거에서 제외한다. 이전 실패5FAIL/15ERROR·표현 오류·timeout·부분 탐색 원문은 수행 기록에 보존한다. 현재 소스의 형식 모델 대응·실제 커밋 결합과 마지막 온도 조건 전체 종료 전에는8.3을 완료하지 않는다. 이전637/217/535/538/539개 등과 최신540개는 중첩된 별도 실행이므로 합산하거나 전체health 통과로 확대하지 않는다. [최신 수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에서 실제 명령·소스·원시 로그·범위와 제약을 확인한다.
- **8.4:** 실제 CSV·fact·JPEG와 내용 hash를 독립 대조한다. 누락·중복·손상·같은 ID 다른 내용, JPEG만 있음/fact만 있음까지 검출한다. [기존 이미지 검증기](../../scripts/validate_spot_image_files.py)는 부분 근거로 재사용한다.
- **8.5:** 접수와 종료의 경쟁, 이전 세대 잔량, 마감 manifest를 실제 파일과 연결한다. 미종료·미확정을 정상 완료로 올리지 않는다.
- **8.6:** 추적 한도 초과 때 집계를 유지하고 상세 판정은 `INCOMPLETE`로 남긴다. legacy·비활성·증거 누락을 `PASS`로 채우지 않는다.

**8.4 사전 코드 대조(구현 미착수):** 기존 CSV 검증기의 SQLite 기반 범위/내용·파일 세대·sidecar 대조와 이미지 검증기의 역참조/해시/실제 decode/입력 불변 검사를 재사용한다. 다만 둘의 부분 통과를 전체 생산 대조로 합치지 않는다. 온도 `temperature_production`/`temperature_output_result`, 이미지 `image_acquisition`/`image_admission_binding`/`image_output_result`와 disposition·start/stop/summary를 같은 원래 scope/ID/세대로 연결해야 한다. 이미지 revision과 온도 recovery를 새 생산으로 중복 집계하지 않고, 파일은 실제 행과 canonical 내용 hash를 다시 계산해야 한다. 파일 identity는 device/inode/size/mtime이므로 정상 후속 append에 따른 크기·시각 변화와 파일 교체를 구분해야 한다. 이 준비는 소스 읽기이며 새 validator 구현·시험·8.4 완료 근거가 아니다.

**8.3 사후 검산 준비 갱신(2026-11-17):** 기존 준비본을 보존한 별도 R2에서 원래 실행기의 비원자적 이전 snapshot과 실제2초 이내 최종 idle 판정을 일치시켰다. 검산기 자체의 오거절/거짓 idle 수용을32개 RED(fail1/error1·exit1)로 재현하고35개 GREEN·0skip·exit0/Ruff F exit0으로 검사했다. 실제 종료 뒤에는 [R2 준비본·명령](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-postcheck-preparation-20261117-r2/README.md)을 사용한다. 실행 중인 모델/한도/소스는 바꾸지 않았으며 실제 전체 모델 완료·native/Linux 사후 검산·소스/커밋 결합은 여전히 미완료다.

**8.3 실행 중 진단(2026-11-17):** 같은 실제 프로세스의 탐색 속도 저하를278개 원시 진행 행으로 대조했다. 짧은 `jstat` 관찰에서Old 영역100%·Full GC2회/누적9.109초 증가가 확인돼 GC 압력을 기여 원인으로 기록했다. 유일 원인이나 완료 예상 시간을 확정하지 않는다. 현재 JAR의 배포 hash는 다중 worker 시간 속성 결함이 수정된 공식v1.7.4와 일치한다. [진단 root 대조](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.3-required-output-state-r1/native-full-live-diagnostic-root-20261117-r1.json)와 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에 원문·범위·제한을 보존했다. 현재 실행·모델·JVM 인수·한도는 유지하며, 이 관찰로12/13·8.3진행을 완료로 바꾸지 않는다.

**8.4에 필요한 현재 계약 추가 대조(2026-11-16, 읽기 전용):** 8.3의 전체 검사가 진행되는 동안 아래 실제 필드를 확인했다. 구현 착수·검증 통과·후속 의존성 충족을 뜻하지 않는다.

| 경로 | 독립 대조에 쓸 원래 연결 | 재사용 및 빠진 검사 |
|---|---|---|
| 기존 CSV v1/v2 | trace의 producer/writer, `producer_seq`·`sink_id`·`config_generation`·원래 source hash → 실제 파일 ID/행 byte 범위 | [기존 SQLite 검증기](../../backend/FacilityData/persistence_validation.py#L116)의 접수/출력·행 위치·내용·세대·sidecar 대조를 유지한다. 이 부분의 `VERIFIED`를 전체 온도/이미지 생산 검증으로 확대하지 않는다. |
| 온도 fact | `temperature_production`의 `scope_id`·`producer_seq` → `observation_key`·owner·세대·fact 경로 → `temperature_output_result` → CSV의 `spot_observation_key` | [생산 binding](../../backend/FacilityData/temperature_production_trace.py#L138)과 [출력 결과](../../backend/FacilityData/temperature_output_evidence.py#L103)를 같은 원래 binding으로 연결한다. 출력 결과에는 생산 순번이 없으므로 key 문자열에서 임의 범위를 만들어서는 안 된다. `recovery=true` 결과를 새 생산/접수로 세지 않는다. |
| 이미지 fact/JPEG | `image_acquisition`의 원래 `capture_id`·scope·순번 → `image_admission_binding`의 세대·목적지 → `image_output_result.outputs`의 두 sink | [이미지 binding](../../backend/FacilityData/image_production_trace.py#L132)과 [출력 revision](../../backend/FacilityData/image_output_evidence.py#L155)을 연결한다. 동일 JPEG 재확인·fact 재시도를 새 취득/새 JPEG 저장으로 중복 계산하지 않으며, revision과 이전 실패 이력을 보존한다. |
| 실제 내용 | 온도/이미지 fact는 각각 `SPOT_OBSERVATION_FACT_ROW_CONTENT_V1` / `SPOT_IMAGE_FACT_ROW_CONTENT_V1`의 계약명·원래 열 순서·최종 문자열 값, JPEG는 실제 바이트 SHA256 | [온도 행 계약](../../backend/FacilityData/fact_output_content.py#L27)·[이미지 행 계약](../../backend/FacilityData/image_output_content.py#L48)을 독립적으로 재계산해야 한다. UTF-8·compact/sorted JSON·`ensure_ascii=False` 의미를 유지한다. source envelope hash, fact 행 hash, 전체 CSV 파일 hash, JPEG hash는 서로 다른 값이다. 원래 envelope가 없으면 새로 추측해 source hash 일치로 처리하지 않는다. |
| 파일과 종료 | receipt의 device/inode/size/mtime, producer start/stop/summary와 required 출력 상태 | 정상 append에 따른 size/mtime 증가를 파일 교체와 구분하되 inode 교체·잘림·행 내용 변경을 허용하지 않는다. 실제 producer summary가 durable 출력 이후 기록됐는지 대조해야 하며, [기존 CSV 전용 판정](../../backend/FacilityData/persistence_validation.py#L904)의 전체 `data_integrity_status=NOT_EVALUATED`를 그대로 존중한다. 종료/세대별 마감의 전체 판정은8.5에 남긴다. |

**8.4의 첫 검증 사례를 합성 입력으로 재현했다.** 현행 [이미지 파일 검사](../../scripts/validate_spot_image_files.py#L119)는 정상 사본과 JPEG를 그대로 두고 `spot_image_linked_observation_key`만 바꾼 사본에 각각 exit 0, JPEG 본문만 바꾼 사본에는 해시 불일치로 exit 1을 반환했다. 세 결과 모두 전체 데이터 판정은 `NOT_EVALUATED`였다. 변경한 연결 키는 현재 코드와 독립적으로 계산한 fact 행 해시를 모두 바꿨다. 검사 전후의 입력과 관련 소스 SHA256은 일치했다. 8.4에서는 이 행 해시를 원래 출력 증거에 연결해 연결 키 변경을 검출하고, JPEG만 있음/fact만 있음·온도 동일 key 다른 내용·세대 불일치·재시도 중복계수도 확인한다. 합성 입력으로 확인한 준비 결과이며 새 검증기 구현과 Task Master 착수는 대기 중이다. [재현 명령](Z:/SmartFactory_v2_next/verification/20261124/U04_IMAGE_SCOPE_20261124_c24a53c9/probe.ps1)과 [검사 결과](Z:/SmartFactory_v2_next/verification/20261124/U04_IMAGE_SCOPE_20261124_c24a53c9/scope-result.json)의 NAS 사본을 SHA256으로 대조했다.

**8.4에서 재사용할 기존 파일 검사를 확인했다.** 현행 이미지 검사는 참조 없는 JPEG, JPEG가 없는 fact, 중복 ID·경로, 손상된 이미지와 SHA256 불일치를 잡는 기존 10개 회귀를 0 skip·exit 0으로 통과했다. 새 검증기는 기존 파일·행 검사에 생산과 필수 출력의 교차 대조를 연결해야 한다. [이미지 시험 출력](Z:/SmartFactory_v2_next/verification/20261124/U04_FILE_REUSE_20261124_8c790ef2/image-file-validation.log)

현행 CSV 검사기로 이전 격리 시험의 CSV 7개와 원래 trace 28개를 다시 읽었다. 저장 행 48개의 바이트와 canonical 출력 해시, CSV 종료 상태를 모두 `VERIFIED`로 확인했다. 35개 입력의 SHA256은 전후 일치했고 읽기 명령은 exit 0이었다. 전체 데이터의 판정은 7개 모두 `NOT_EVALUATED`였다. CSV 서비스 재실행 대신 원래 닫힌 기록을 사용한 결과다. [CSV 판독 결과](Z:/SmartFactory_v2_next/verification/20261124/U04_CSV_REUSE_20261124_703a61ea/csv-scope-readback.json)

8.1의 온도 시험은 결과 기록과 입력 4개의 고정 SHA256이 일치했다. 생산 3회 중 접수·제외·거절 각 1회의 검증에 재사용할 수 있다. 해당 기록에는 `temperature_output_result`가 없어 8.4의 최종 온도 출력 대조에는 이 기록이 포함된 별도 검증 입력이 필요하다. [8.1 보존 시험](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/8.1-stream-integration-r1/actual-three-poll-r2/result.json)

11월 26일 기존 격리 시험 3개에서 온도 `production`과 `output_result`가 함께 있는 원시 자료를 보존했다. 정상 종료 1행, 저장 경로·설정 세대 전환 2행, 최초 저장 실패 후 복구 1행의 생산 ID·원래 owner·세대·파일 경로와 CSV 행 SHA256을 독립적으로 대조했다. 복구 사례는 같은 관측의 출력 결과가 2건이고 실제 저장 행은 1개다. 시험과 대조 명령은 exit 0이었다. 결과 23개를 NAS에 보관하고 SHA256을 확인했다. 8.4 구현 착수와 통합 판정은 8.3 완료 후 진행한다. [격리 명령·원시 자료·SHA256 목록](Z:/SmartFactory_v2_next/verification/20261126/U04_TEMP_REUSE_20261126_bd20d3947953/verified-records.json)

8.2의 보존 이미지 시험도 다시 읽었다. 원래 취득 7개가 접수 3개·제외 3개·거절 1개로 연결됐고, 같은 ID를 두 번 시도한 경우에도 fact에는 한 행만 저장됐다. 현행 파일 검사에서 JPEG 3개와 fact 3행이 일치했으며, 결과 기록·원시 trace·파일 등 입력 10개의 SHA256은 전후 일치했다. 실제 판독은 exit 0, 전체 데이터 판정은 `NOT_EVALUATED`였다. 이 기록에는 `image_output_result`가 없어 8.4의 최종 출력 해시 대조에는 별도 입력을 사용한다. [이미지 판독 결과](Z:/SmartFactory_v2_next/verification/20261124/U04_IMAGE_REUSE_20261124_49dd43c1/image-readback.json)

11월 26일 기존 이미지 격리 시험 2개에서 취득·저장 접수·출력 결과가 연결된 원시 자료를 보존했다. 합성 입력으로 실제 저장한 JPEG 2개와 fact 2행의 SHA256, 파일 신원, 취득 ID·세대를 독립 대조했다. fact 저장 실패 후 복구 사례에서는 출력 결과 2건에 JPEG의 같은 revision이 기록됐고 JPEG 파일과 fact 행은 각각 1개였다. 시험과 대조는 exit 0, NAS 파일 19개는 SHA256 일치였다. 8.4에서 필수 출력 대조의 회귀 입력으로 사용한다. [재현 명령·원시 자료·SHA256 목록](Z:/SmartFactory_v2_next/verification/20261126/U04_IMG_OUTPUT_20261126_affd35ad0a86/verified-records.json)

현행 이미지 기록기의 기존 재시도 시험을 격리 실행해 JPEG 1개, fact 1행과 `image_output_result` 원문 2개를 보존했다. 시험 1개는 0 skip·exit 0이었다. 첫 결과는 JPEG 저장 성공과 fact 복구 대기를 기록했고, 다음 결과는 같은 취득 ID·설정 세대에서 기존 JPEG를 재사용하고 fact를 저장했다. NAS 사본에서 독립 계산한 JPEG와 fact 해시는 마지막 출력 기록과 일치했다. fact의 연결 관측 키만 바꿔 독립 계산하면 원래 출력 해시와 다른 값이 나왔다. 보관 사본에서 실행 당시 절대 경로나 파일 식별값을 그대로 사용할 수는 없으므로, 그 값까지 검사할 때에는 함께 보관한 명령으로 시험을 다시 만든다. 이 자료는 8.4의 출력 내용과 재시도 대조용 입력이며 생산 전체 검증은 대기 중이다. [원래 출력과 시험 기록](Z:/SmartFactory_v2_next/verification/20261124/U04_IMAGE_OUTPUT_20261124_a81ec13d/fixture-receipt.json)

합성 온도 관측 1건을 현행 큐·fact 기록기·출력 기록기로 처리했다. 큐가 정상 종료했고, 저장 행과 `temperature_output_result` 원문이 각각 1개 생성됐다. 원래 입력 해시와 fact 행 해시를 별도로 계산해 출력 기록과 일치하는 것을 확인했다. 동일 관측 키에서 `spot_temperature_raw` 값만 450.0에서 451.0으로 바꿔 계산한 해시는 달랐다. 명령은 exit 0이었고 NAS에 보관한 원문과 재현 명령의 SHA256을 확인했다. 온도 출력 내용 대조용 준비 자료이며 생산 전체 검증은 대기 중이다. [온도 출력과 시험 기록](Z:/SmartFactory_v2_next/verification/20261124/U04_TEMP_OUTPUT_20261124_06b952f7/fixture-receipt.json)

별도 격리 실행에서 현행 온도 생산 기록기와 큐를 연결하고 합성 관측 3건을 넣었다. 첫 관측은 제외, 둘째는 접수 후 저장, 마지막은 종료된 큐에서 거절됐다. 저장한 둘째 관측의 생산과 출력이 같은 관측 키·scope·owner·설정 세대·목적지에 연결됐고, 독립 계산한 원래 입력과 저장 행 해시도 출력 기록에 일치했다. 원래 시작·종료·요약을 포함한 trace 4개와 fact 1행을 확보해 재현 명령과 함께 NAS에 보관하고 SHA256을 대조했다. 명령은 exit 0이었다. 합성 자료로 구성한 온도 대조 입력이며 전체 데이터 판정은 `NOT_EVALUATED`다. [온도 생산·출력·종료 재현 자료](Z:/SmartFactory_v2_next/verification/20261124/U04_TEMP_CHAIN_20261124_3b81ddfb/fixture-receipt.json)

현행 이미지 통합 시험의 합성 취득 1건이 같은 `capture_id`·scope·설정 세대에서 JPEG 1개와 fact CSV 1행으로 연결됐다. 원래 입력·JPEG·CSV 행의 해시와 닫힌 파일 식별값이 각각 출력 기록과 일치했다. 목적지 키는 CSV 절대경로와 JPEG의 UTC 날짜별 디렉터리 경로를 정규화해 각각 SHA256으로 대조했다. 출력 기록 뒤 종료·요약이 기록됐으며, 저장 완료는 두 경로 각각 1건, 대기 항목과 장비 연결 호출은 0건이었다. 목적지 키를 경로로 읽은 첫 보조 검사 실패를 보존했고, 수정한 검사는 기존 시험 1개·0 skip·exit 0으로 끝났다. NAS에 보관한 10개 파일의 SHA256을 대조했다. 8.4의 대조 입력으로 확보한 자료이며 전체 데이터 판정은 `NOT_EVALUATED`다. [이미지 취득·출력·종료 재현 자료](Z:/SmartFactory_v2_next/verification/20261124/U04_IMAGE_CHAIN_20261124_c1b5c2de/fixture-receipt.json)

**8.4의 설정 세대 불일치 입력을 확보했다.** 11월 25일 기존 온도 목적지 변경 시험을 격리 실행했다. 관측 키 2개가 서로 다른 소유자·설정 세대·CSV로 연결됐다. 각 생산 기록을 출력 결과와 연결했고 CSV 행 해시와 파일 식별값도 대조했다. 첫 출력의 세대 값만 1에서 2로 바꾼 별도 입력은 같은 관측 키와 같은 행 해시를 유지했지만 생산 기록과 세대가 달랐다. 초기 실행의 샌드박스 로컬 소켓 대기와 다음 실행의 추적 헤더 처리 오류를 보존했다. 최종 시험 1개·0 skip, 입력과 산출물 SHA256 대조 및 Ruff F는 exit 0이었고 NAS 사본 12개의 파일별 해시를 확인했다. 새 독립 검증기 구현은 아직 대기 상태이며 전체 판정은 `NOT_EVALUATED`다. [정상·불일치 재현 자료](Z:/SmartFactory_v2_next/verification/20261125/U04_TEMP_GENERATIONS_20261125_42ddfcaf/verified-records.json)

11월 25일에 위 이미지 생산·재시도와 온도 생산·설정 세대 불일치의 NAS 자료 네 묶음을 다시 읽었다. 보관 목록에 있는 파일 30개의 크기와 SHA256이 모두 일치했고, 세 묶음이 고정한 소스 11개도 현재 작업 트리의 바이트와 일치했다. 두 읽기 전용 확인은 exit 0이었다. 8.4 구현과 독립 판정은 선행 단계 종료 뒤 진행한다.

**구분해야 할 현재 동작:** 설명 파일을 끈 v2 수집은 실제 저장·정상 종료가 가능하지만, 현재 엄격한 v2 검증기는 설명 파일이 없어 `INCOMPLETE`를 반환한다([실제 회귀 시험](../../backend/tests/test_csv_logger_service.py#L7931)). 이를 운영 중 쓰기 실패와 혼동하지 않도록 필수 출력 계약·증거 부족을 U04/U06에서 구분해야 한다. 비활성 설명 파일을 새로 필수로 만들거나 과거 자료를 소급 수정하는 작업이 아니다.

**완료 조건:** 첫·중간·마지막 거절도 설명할 수 있고 생산→제외/접수/최종 거절→필수 출력→종료 근거가 대응한다. 원본 입력과 과거 실패 기록은 보존한다.

## U06 — API·화면·판정 계약 완료 기록

아래 사전 대조는 변경 전 관찰 기록이다. 개발 PC의 완료 판정 범위와 후속 출시 검증은 수행 기록에서 확인한다.

- **9.1 완료:** 설정 세대·build·도구 버전·설정 출처 및 허용 목록 기반 지문을 공개 계약에 연결했다. [세 경로 통합 검증](Z:/SmartFactory_v2_next/verification/20261127/U06_9_1_SETTINGS_CLOSEOUT_20261127_R1/verified-records.json)
- **9.2 완료:** 현재 가용성·복구 대기·과거 실패·필수 출력별 상태 및 발송/억제를 API와 소비부에 연결했다. [계약 검증과 파일별 SHA256](Z:/SmartFactory_v2_next/verification/20261127/U06_9_2_STORAGE_STATUS_20261127_R1/verified-records.json)
- **9.3 완료:** 최신 관측과 저장 실패·복구 상태를 화면에서 확인했다. [화면 회귀 근거](Z:/SmartFactory_v2_next/verification/20261127/U06_9_3_SCREEN_20261127_R1/verified-records.json)
- **9.4 완료:** 서로 다른 poll 10건과 원본 관측 하나를 참조한 10행을 분리하고 조회로 시각이 바뀌지 않는 것을 확인했다. [독립 대조 근거](Z:/SmartFactory_v2_next/verification/20261127/U06_9_4_OBSERVATION_20261127_R1/verified-records.json)
- **9.5 완료:** 진단 참고값과 승인된 운영 기준의 적용을 구분하고 확인된 오류는 실패로 유지했다. [통합 판정 근거](Z:/SmartFactory_v2_next/verification/20261127/U06_9_5_OPERATING_CONTRACT_20261127_R2/verified-records.json)

**9.1 사전 대조.** 가상 장비 응답을 재생한 뒤 실제 API 직렬화 결과를 읽었다. `/health`에는 빌드 필드와 저장 설정 세대가 있었으나 설정 출처·fingerprint·도구 해시 공개 계약이 없었다. 빌드 미확인 사례에서는 빌드 필드가 비었고 내부 설정 확인은 `invalid_metadata`였다. `/health`와 `/api/data`에서 가상 장비 주소를 찾지 못했다. `/api/spot/config` 응답은 온도·초점·액추에이터의 가상 원본 주소나 쿼리를 7개 필드에 돌려줬다. U06에서 공개 응답 필드를 지정하고, 저장 설정 세대와 빌드·설정 출처·허용된 fingerprint·검증 도구 해시를 연결해야 한다. 빌드가 없을 때는 확인 보류를 유지한다. API 격리 재현 2개와 기존 설정 출처 시험 5개, 독립 대조는 모두 exit 0이었다. NAS 23개 파일의 SHA256이 일치했다. 시험에는 가상 주소와 가상 파라미터만 사용했다. [격리 명령·필드 경로·SHA256](Z:/SmartFactory_v2_next/verification/20261126/U06_PROVENANCE_20261126_28c7c0ac/verified-records.json)

**9.2·9.3 사전 대조.** 장비 응답을 재생하면서 온도 저장 증거의 게시를 막은 뒤 실제 `/health` 응답을 읽었다. 같은 관측이 계속 `fresh`로 표시됐고, 저장 증거 대기 중에는 `DATA_WRITTEN_EVIDENCE_PENDING=1`, 복구 후에는 `COMMITTED=1`이었다. 복구 뒤에도 과거 게시 실패 1건과 마감 미충족이 남았고, 저장된 CSV의 SHA256은 동일했다. 이미지 시험 4개에서 같은 장비의 캐시 `200`, 새 전송을 억제한 `503`, 브라우저에서 읽을 수 있는 억제 헤더, 이미 전송한 요청의 완료 처리를 확인했다. 기존 화면 시험 127개에서 온도 관측의 갱신 여부, 이미지 재시도와 타이머·URL 정리를 재확인했다. 현재 프런트에는 `observation_persistence`를 읽고 최신 온도 수신과 저장 상태를 함께 표시하는 연결이 필요하다. 첫 시도의 이미지 시험은 시험기가 Windows 이벤트 루프 초기화에 필요한 소켓까지 차단해 exit 1이었다. 차단 시점을 바로잡은 백엔드 5개, 화면 시험 127개, 독립 판독은 모두 exit 0이며 NAS 50개 파일의 SHA256을 대조했다. 실제 장비·운영 화면의 통합 판정은 U06 단계에서 수행한다. [두 시도의 명령·원시 결과·SHA256](Z:/SmartFactory_v2_next/verification/20261126/U06_STATUS_20261126_e185c054/verified-records.json)

**9.4 사전 대조.** 개발 PC에서 기존 온도 응답 자료를 재생하고 실제 저장 코드와 `/api/data`의 HTTP 응답을 대조했다. 524.4°C를 별개의 요청 10건으로 수신했을 때 원본 관측이 10건 저장됐다. 같은 관측 하나를 통합 CSV 10행이 참조한 경우에는 원본 관측 1건이 유지됐다. API를 10번 조회해도 관측 ID와 시각은 유지됐다. 기기 통신은 재생으로 대체했다. 두 시험과 NAS 원시 CSV·추적·응답 기록 독립 대조는 exit 0이며 보관 파일 26개의 SHA256이 일치했다. U06의 최종 통합 판정은 U04 완료 후 진행한다. [실행기·원시 기록·SHA256](Z:/SmartFactory_v2_next/verification/20261126/U06_OBSERVATION_REF_20261126_4c12bb2c/verified-records.json)

**9.5 사전 대조.** 동일한 가상 HTTP 표본을 일반 진단 평가와 승인된 1.0.32 구성요소 평가에 각각 입력했다. 기준 초과가 100건 중 1건이면 진단은 초과 1건과 운영 미평가를 남겼고, 승인 정책에서는 p99가 200/500ms와 같아 해당 HTTP 항목이 합격했다. 초과 2건이나 수집기가 기록한 HTTP 오류는 불합격이었으며 요청 누락만 있는 경우는 `INCOMPLETE`였다. 정책 해시 오류·미승인·build 누락 또는 불일치·미지원 형식 다섯 가지를 모두 거부했다. 기존 HTTP 평가 함수는 수집기가 확정한 `request_success`를 사용한다. 이 경로를 우회한 가상 모순 입력에서 `status=503`과 `request_success=true`를 함께 주면 HTTP 항목이 합격하고 승격은 차단됐다. 신규 통합 판정은 구성요소 결과를 쓰기 전에 실제 build·활성 조건·정책과 원시 응답의 일관성을 확인하고, 저장 거절과 파일 불일치의 판정도 연결해야 한다. 1.0.32 승인 기록은 해당 build에 한정된다. 기존 시험 42개 및 독립 p99·SHA256 대조는 exit 0이며 NAS 보관 파일은 18개다. [경계 표본·실행기·검산 기록](Z:/SmartFactory_v2_next/verification/20261126/U06_BUDGET_20261126_9abf418d/verified-records.json)

**완료 조건:** API·화면·종료 증거·검증기의 상태 해석이 일치해야 한다.

## U08 — 시험 정비·명세 대응·최종 검사·설치본

**10.1 사전 대응표.** 계획상의 명세 17개·요구 ID 17개와 실제 시험 소스 20곳, 원시 근거 8개를 대조했다. 명세마다 확인된 경계와 최종 소스에서 확인할 범위를 기록했다. RR-T04·FR-T04의 실제 화면 effect는 같은 실행 근거를 공유한다. 추가 경계 시험 12개·0 skip·exit 0과 NAS 사본 9개의 SHA256을 확인했다. 최종 명세별 판정은 U04와 U06의 통합 근거를 연결한 뒤 수행한다. [17개 명세 검증 근거](http-persistence-spec-evidence-preanalysis-20261126.report.md)

| 단계 | 해야 할 일 | 완료 조건 |
|---|---|---|
| 10.1 | RV01–RV09, RR-T01–RR-T04, FR-T01–FR-T04의 17개 명세를 기대 결과별 코드·시험·로그·소스에 연결한다. | 재사용할 증거와 미충족 경계를 구별한다. 같은 근거를 독립 성공 실적으로 중복 집계하지 않는다. |
| 10.2 | 10.1에서 확인한 미충족 경계만 보완한다. | [실제 effect 시험](../../frontend/src/domains/FacilityData/hooks/useSpotViewModelEffects.test.ts)을 포함하고 mock 시험으로 실제 timer·URL 정리를 대신하지 않는다. |
| 10.3 | 계약·상태 전파·민감정보 최종 검토. | API·화면·검증기의 의미가 일치하고 비밀 노출이 없으며 과거 FAIL·INCOMPLETE가 보존돼야 한다. |
| 11.1 | 완료. `npm run health`의 9개 구성, F01, 입력 해시를 대조했다. | [전체 실행 로그·종료 코드·입력 해시](Z:/SmartFactory_v2_next/verification/20261127/U08_11_1_HEALTH_20261127_R7/verified-records.json) |
| 11.2 | 진행 중. 변경 검증 도구와 원래 전체 모델의 결과를 독립 판독한다. | 도구의 누락·실패·건너뜀을 기록한다. 16개 불변식, 두 종료의 시간 속성과 Windows·Linux 독립 대조 및 최종 소스·커밋 결합이 출시 전 필수다. |
| 11.3 | 최종 프런트·PyInstaller·NSIS를 만든다. | [deploy.ps1](../../scripts/deploy.ps1)의 portable/ZIP과 [package.json](../../package.json)의 `npm run dist` NSIS를 구분해 버전·build commit·hash를 연결한다. |
| 11.4 | 새 설치본의 격리 설치·기동·정상 종료·데이터 보존 검증. | 설치된 바이트·원본 보존·미저장 잔량·종료 결과를 검산한다. 서버 설치는 자동 후속 작업이 아니다. |

**11.3 미서명 설치본 사전 대조.** 보존된 1.0.32 실행 파일을 읽기 전용으로 열어 7-Zip의 `Type = Nsis`, Authenticode `NotSigned`, 164,158,258바이트와 기존 승인 SHA256의 일치를 확인했다. 기존에 풀어 둔 NSIS 자료와 패키징 당시 풀린 폴더에서 앱 버전·ASAR·백엔드 manifest·내장 build commit·프런트 진입 파일의 해시 6개를 대조했다. 백엔드 파일 1,739개는 manifest와 일치했다. 가상 표본 5개에서 파일 변경·누락·추가를 검출했고, 파일이 일치해도 build가 다른 묶음은 외부 예상 커밋 조건을 추가해야 거부됐다. 현재 작업 트리는 변경점이 있어 실제 build provenance 함수가 build commit 발급을 거절했다. 최종 검증된 커밋의 깨끗한 격리 작업 경로에서 새 프런트·PyInstaller·NSIS를 만들고 그 커밋을 검산의 외부 기준으로 사용한다. Windows PowerShell 5.1 기본 모듈 경로와 누락된 7-Zip 바로가기를 바로잡은 최종 판독 및 독립 검산은 exit 0이며 NAS 37개 파일의 SHA256이 일치했다. [기존 설치본·시험 표본·검산 기록](Z:/SmartFactory_v2_next/verification/20261126/U08_PACKAGE_20261126_71f84705/verified-records.json)

**11.4의 기존 도구 재사용 경계(2026-11-18, 읽기 전용 대조):**

- [개발본 종료 재현기](../../scripts/run_closeout_hang_reproduction.ps1#L543)는 `dist\win-unpacked\smart-factory.exe`만 허용한다. `WM_CLOSE`·Electron exit0·종료 trace를 검사하지만 예외/잔류 정리에 강제 종료가 가능하며, CSV·JPEG 보존이나 모든 저장 경로의 잔량0을 검사하지 않는다. 이 결과를 설치본 정상 종료·데이터 보존 통과로 대체하지 않는다.
- [기존 smoke 후처리](../../scripts/write_server_smoke_closeout.py#L550)는 이미지 수집 OFF를 요구하며 앱 종료를 유발하지 않는다. 이미지 저장 ON 시험의 종합 판정기로 그대로 쓰지 않는다. [CSV 검사](../../scripts/validate_csv_v2_shadow.py#L2566)도 `csv_closeout` 누락을 허용하므로 그 exit0만으로 종료 증거가 있다고 판단하지 않는다.
- 재사용할 강한 계약은 [종료 metadata 결합](../../scripts/field-v1028/field_shutdown_binding.py#L68)과 [닫힌 입력의 실제 CSV·이미지 검산](../../scripts/field-v1028/field_closed_data_qa.py#L327)이다. 전자는 이번 logger/build/CSV와 필수 `csv_closeout`·최종 seq를, 후자는 잠긴 같은 입력·두 검사기의 실제 결과·입력 재검사와 context 닫힘을 확인한다. 실제 앱 종료·모든 sink 잔량·설치 전후 원본 보존은 이 분항 판정의 범위 밖이다.
- [설치 파일 결합](../../scripts/field-v1028/field_installation_binding.py#L192)도 재사용 후보이나, [CandidateIdentity](../../scripts/field-v1028/field_installation_binding.py#L43)는 등록된 1.0.28·1.0.29·세 가지 1.0.30만 허용한다. 새 설치본 신원·reference와 검사기 바이트를 명시적으로 결합해야 하며, 기존 해시 검사를 제거하거나 과거 승인 기록을 새 후보 승인으로 차용하지 않는다.

**11.4 상위 절차 추가 확인(2026-11-18, 실행 없음):** 기존 `C32VM_20261023_cd46692a_R2`의 아래 절차를 읽어 설치·정상 종료·보존을 함께 다루는 재사용 기반도 확인했다.

- [guest_install_qa.py](C:/Users/user/Desktop/SmartFactory/C32VM_20261023_cd46692a_R2/transfer-input/guest_install_qa.py)의 `install`은 installer hash·실제 exit·전체 payload/버전/등록/바로가기를 대조하고, `preserve=True`이면 설치 전후 시험용 데이터·설정·프로필 목록과 바이트 hash를 비교한다. 원래 VM 사용자 자료도 별도로 보존 대조한다. `session`은 설치본 신원·온도/이미지 수집과 정상 종료를 관찰한다.
- [electron_controller.py](C:/Users/user/Desktop/SmartFactory/C32VM_20261023_cd46692a_R2/transfer-input/electron_controller.py)와 [Electron 제어기](C:/Users/user/Desktop/SmartFactory/C32VM_20261023_cd46692a_R2/transfer-input/electron-controller.cjs)는 시험이 소유한 실제 `BrowserWindow.close()`를 요청한다. Python 쪽은 launcher와 Electron main을 구분하고 실제 main의 native HANDLE을 유지해 종료 코드를 확인한다. 새 시험에서도 backend 종료·강제 처리 여부·종료 기록을 독립적으로 대조해야 한다.
- [matrix_runner.py](C:/Users/user/Desktop/SmartFactory/C32VM_20261023_cd46692a_R2/transfer-input/matrix_runner.py)와 [vm_process_lifecycle.py](C:/Users/user/Desktop/SmartFactory/C32VM_20261023_cd46692a_R2/transfer-input/vm_process_lifecycle.py)는 VM/사용자/경로·잠긴 payload 확인 후 gated worker를 job에 귀속시킨다. 시간 초과에는 협조 종료와 소유 job의 강제 정리 경로가 있으며, 강제 정리가 발생한 결과는 `CONTROL_FLOW_COMPLETE`가 될 수 없다.
- [review_matrix_r2.py](C:/Users/user/Desktop/SmartFactory/C32VM_20261023_cd46692a_R2/review_matrix_r2.py)는 회수 파일 집합·hash, 실제 설치/종료, CSV 마감/seq, observation·image manifest, 이미지 writer 잔량과 이전 닫힌 파일 보존을 별도로 대조한다. 당시 source의 CSV/이미지 검사도 실제 호출한다.

이 원본은 이전 VM 경로·Node driver·source·candidate/원본/rollback 자료와 시험 순서에 고정돼 있다. 기존 바이트는 보존하고, 후속 새 묶음에서 최종 설치본/소스·VM binding·필수 case를 고정해야 한다. 현재 U04의 생산/접수/필수 출력별 독립 validator와 모든 sink의 새 종료 계약은 아직 연결하지 않았으므로 과거 결과로 새 후보를 PASS 처리하지 않는다. 이번에는 원본을 읽기만 했고 VM·설치본·시험을 실행하지 않았다.

**11.4 연결 점검표:** 확인한 기존 상위 절차의 재사용 범위를 적용한다. 설치본 신원과 설치 전 자료 고정 → 실제 정상 창 닫기(시험 소유 `BrowserWindow.close()` 등) → 원래 앱 프로세스의 실제 정상 종료·강제 종료 없음 → 이번 종료 receipt 존재·모든 필수 저장 경로의 미저장 잔량0 → CSV·설정·JPEG의 전후 대조와 허용한 변경 확인 → U04 최종 독립 대조 → 설치 payload 재검사·결과 SHA256을 연결한다. 위 검토는 도구의 재사용 범위를 정한 것이며 VM 시험 실행·8.3 이후 구현 완료가 아니다.

**11.1에서 정비한 시험 구성.** 기존 온도 시험의 `facts.csv`와 제품의 `spot_observation_fact.csv`가 서로 다른 두 작업자를 열었다. [온도 시험](../../backend/tests/test_temperature_followup_polling.py)은 실제 경로와 기존 저장 작업자를 사용하며 종료 뒤 쓰기·접수 스레드가 내려갔음을 검사한다. 이미지 시작 시험에서 기록 작업자의 참조를 시험마다 격리했고, 온도 종료 시험은 실제 저장 호출을 관찰하도록 수정했다. 온도 6개와 집중 10개가 각각 exit 0이었다. 두 번째 전체 검사에서 반복된 CSV 종료 실패 5건은 이미지 보존 시험이 남기는 임시 요약의 격리로 수정했다. 수정 뒤 같은 순서 236개가 통과했다. 전체 검증은 미완료다.

**11.1 온도 수집 시험 사전 대조.** 현재 모듈의 시험 6개를 제품 코드와 원본 시험 파일을 바꾸지 않고 격리 실행했다. 원본은 수집 구간 6곳에서 두 쓰기 작업을 만들고, 행이 없는 `facts.csv`를 읽어 검사에 실패했다. 실제 경로 `spot_observation_fact.csv`에는 순번 누락·중복 없이 19행이 저장됐으며 시험 종료 시 수집기가 만든 작업이 구간마다 하나씩 남았다. 격리 사본에서 파일명만 일치시킨 경우와 실제 제품 생성 함수로 같은 쓰기 작업을 열고 닫는 경우 모두 6개가 통과했다. 실제 생성 함수를 쓴 시험은 취소·자정·시계 역행/전진·요청 지연을 재생한 6개 구간에서 순번과 저장 행 19개를 대조했고, 종료 뒤 쓰기·접수 스레드가 모두 정리됐다. 최종 매트릭스와 독립 검산은 exit 0이고 NAS 72개 파일의 SHA256이 일치했다. 첫 두 격리 실행기의 줄 끝 처리와 예상 시험 개수·빈 파일 처리 오류도 보존했다. U08에서 제품의 경로 결정과 작업 생명주기를 사용하는 방식으로 실제 시험을 정비하고 최종 `health`를 실행해야 한다. [세 시도·원시 CSV·SHA256](Z:/SmartFactory_v2_next/verification/20261126/U08_POLL_OWNER_20261126_9eb3bfd1/verified-records.json)

**최종 검사에 남은 조건:** 이번 JSON 변경의 관련617시험·0 skip·exit0, Ruff4파일·프로젝트 Mypy14소스 exit0은 수행 기록을 따른다. 추가한 `spot_diagnostics.py` 직접 Mypy는 기존 타입 오류3개(130/158/209행)로 exit1이고 baseline68d0에서도130/158/208행의 동일 오류가 재현됐다. 기본 검사 통과로 이 직접 검사 실패를 덮지 않으며11.2에서 영향 범위와 처리 근거를 최종 확인해야 한다. 이번 개발 환경 provenance 변경의 관련 회귀는 **395개·0 skip·435.452초·exit0**이며 최종 Ruff·프로젝트 Mypy14소스·version 직접 Mypy1소스는 exit0이다. 실제 자식 프로세스의 큰 출력·시간 초과 정리도 검사했다. 범위·이전 회귀 실패·제한은 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-dev-provenance-verification-r1.json)과 수행 기록을 따른다. 아래 이전 단위 수치와 합산하지 않는다. 이번 bundled provenance 변경의 관련 회귀는 **392개·0 skip·445.593초·exit0**이며 Ruff·프로젝트 Mypy14소스·version 직접 Mypy1소스도 exit0이다. 한정 상태 모델과 산술 증명·native 대조는 [이번 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-bundled-provenance-verification-r1.json)에 둔다. 전체 health나 실제 설치본 검사로 확대하지 않는다. 이번 고정 sentinel 변경의 관련 검사는 **214개·0 skip·380.857초·exit0**, Ruff·프로젝트 Mypy14소스·diff 검사 exit0이다. [7.2 고정 sentinel 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-fixed-sentinel-verification-r1.json)에 범위를 기록한다. 앞선 파서 예약 변경의 관련 7개 전체 모듈+10개 호출자 시험은 **388개·0 skip·433.077초·exit 0**, Ruff·프로젝트 Mypy(14개 소스) exit 0이다. 추가한 설정 지문 파일 직접 Mypy는 기존 `optionxform=str` 오류 2개로 exit1이며 기준 커밋에서도 동일하게 재현됐다. 이 추가 검사를 통과로 표시하지 않으며 11.2의 영향 파일 확인에 남긴다. 이전 소스의 8개 모듈 701개 결과와 합산하거나 전체 health 통과로 표현하지 않는다. 앞선 파서 변경의 범위·명령·소스 hash는 [7.2 파서 예약 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-settings-parser-budget-verification-r1.json)에 둔다. F01 시험 모듈은 이 변경의 재실행 대상에서 제외했으며 자료의 존재·hash는 재확인했다. 11.1의 별도 poll 시험 경로·owner 정리 오류, 남은 변경 후 전체 health·17개 명세 대응·새 설치본 검증은 여전히 필요하다.

**11.2 사전 확인에서 검출한 소스 차이.** 세 번째 전체 `health`가 도는 동안 이전 Windows 실행기의 읽기 전용 사전 확인을 했다. 원래 실행기와 재개 인수의 해시는 일치했다. 당시 고정된 원본과 비교해 현재 32개 중 18개 파일이 달랐고 `temperature_production_trace.py`의 불일치에서 사전 확인이 exit 1이었다. Java와 새 실행 폴더는 생성되지 않았다. 기존 파일·Git에서 원래 SHA256에 맞는 32개 사본을 모두 찾았고, 변경된 Python 16개 파일의 함수·클래스 차이를 목록으로 남겼다. 원래와 현재의 모델 파일은 같으며 원래 direct5 설정은 불변식 16개와 두 시간 속성을 요구한다. 당시 세 자원 표본은 기존 진입 하한을 충족했다. 실제 재개 승인 여부는 최종 소스의 모델 대응과 실행 직전 보호 검사에 달려 있다. [사전 확인과 원래 소스 비교](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_PREFLIGHT_20261127_R1/verified-records.json) SHA256 `1628b2094ed720f2bda9e561891aca54d19fd1806f7535698d7e1fc9254e6765`.

여섯 번째 `health`의 시작 입력에 맞춰 이 목록을 다시 검산했다. 모델에 묶였던 원본 32개를 각각 찾았고 14개 일치·18개 차이였다. 핵심 온도 경로에서는 함수 28개 중 앞서 확인한 두 선언이 달랐다. 갱신한 파일 8개의 SHA256을 NAS에서 대조했다. 현재 소스의 모델 대응은 미검증이다. [이번 실행 입력과 원래 소스 대조](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_SOURCE_SNAPSHOT_20261127_R7/verified-records.json) SHA256 `3e2d0c1566a1fea2a7a6a491a0ddd4835077c88c9e616e6bb5bbe2bc254b8997`.

**11.2 온도 기록의 용량 경계 사전 확인.** 고정 원본과 현재 소스에서 온도 접수·저장·종료에 연결된 함수 28개를 비교했다. 선언 26개가 같았고, 생산 추적에 설정 정보를 넣는 `prepare`와 CSV 근거의 설정 지문을 구성하는 `_build_evidence_provenance_json`이 달랐다. 현재 기록기는 합성 입력에서 새 형식의 기록을 빈 대기열에 접수했다. 대기 구간 두 곳을 채운 경계에서는 이전 형식의 상한 642바이트를 접수했고, 새 형식의 상한 1,211바이트는 `trace_segments_full`로 거절했다. 비교와 재현은 exit 0이며, 현장 도달 가능성과 현재 소스의 모델 대응은 `NOT_VERIFIED`다. 최종 모델 결과를 적용하려면 기록 크기에 따른 접수 거절도 대응에 포함해야 한다. [함수 대조와 재현 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_SOURCE_ACTIONS_PRECHECK_20261127_R1/verified-records.json) SHA256 `b8ad45c761260887ef825f5ce9a9b89cb37db7c1ddb8548e7c958daf3187fad8`.

**11.2 독립 도구 검사 대상 사전 목록.** 실행계획 등록 직전, 로컬 `master`, 현재 `HEAD`의 차이와 미추적 파일을 합쳐 `scripts` 아래 Python·PowerShell 후보 314개를 확인했다. 각 파일을 이번 11.1 검사 시작 시점의 SHA256과 대조했다. 파일 이름으로 식별한 시험 파일 92개, 자체검사 인수를 선언한 도구 1개, 기존 시험 코드에서 참조가 확인되는 후보 135개, 연결을 더 확인할 후보 86개다. 이 목록은 실제 독립 검사 대상과 시험 범위를 확정하기 위한 사전 자료다. 현재 설치된 WSL2 Ubuntu 환경의 존재와 정지 상태도 확인했으며, Linux 독립 판독 실행은 남아 있다. [후보 목록과 검산](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_TOOLS_PRECHECK_20261127_R1/verified-records.json) SHA256 `ccfb4c29daa98186269b9bd5fab0c455ea5dc2ed795390fe455b256436b6e644`.

11.2 착수 후 현장 판정 pytest 43개와 HTTP 수집기 `unittest` 34개가 통과했다. 원래 해시와 일치하는 과거 소스 32개를 격리된 모의 시험에 연결해 모델 판독 도구 162개도 통과했다. 첫 실행의 잘못된 HTTP 실행 방식과 과거 소스 해시 보호가 현재 소스를 거절한 기록은 함께 보존했다. 현재 소스의 모델 대응과 전체 판독은 미검증이다. [독립 시험과 첫 실패 기록](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_FIRST_TOOL_TESTS_20261127_R1/verified-records.json) SHA256 `ca176642ab071fa5d002a23d09f4ac3db79f78dfea9bb0a1c3c69f1f57de971c`.

Windows 독립 시험 23개와 Ubuntu 기존 기록 판독 시험 5개가 추가로 통과했다. 제한된 `direct1` 시험에서 고유 상태 5,916개를 1,002개로 줄였을 때 유지해야 할 상태 1,002개와 전이 2,369개가 일치했다. 같은 후보에서 두 시간 속성 위반을 각각 검출했다. 실제 PowerShell 관찰기도 자식 종료 코드 0과 23을 보존했다. 원래 저장점 실행기는 현재 온도 소스의 해시 차이에서 사전 검사를 종료했다. `direct5` 전체의 동등성과 최종 제품 소스의 모델 대응은 남아 있다. [작은 전체 그래프와 도구 검사](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_OBSERVER_GRAPH_AND_TOOLS_20261127_R1/verified-records.json) · [실제 PowerShell과 원래 실행기 검사](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_NATIVE_CHECKS_20261127_R1/verified-records.json)

**11.2 탐색 상태를 줄일 수 있는지 사전 대조.** 원래 `TemperatureOutputHandover` 모델과 당시 SANY 구문 트리의 SHA256을 대조했다. `wake`는 초기값·갱신·상태 유지 선언에만 나온다. `refused`와 `foreignTried`를 읽는 곳은 각각 일회성 동작과 도달 확인식이다. 원래 `OriginalIdentity`는 `foreignAccepted`를 읽고 `TypeOK`는 `t.foreign` 범위를 검사한다. 따라서 기록용 상태를 묶는 방식이 원래 안전성·공정성·도달 확인을 보존하는지 별개로 증명해야 한다. 임의의 `wake` 읽기가 추가된 검사용 목록을 거부함을 확인했다. 구문 대조는 exit 0이며, 원래 전체 모델의 동등성과 종료 조건은 미검증이다. [구문 대조와 출처](Z:/SmartFactory_v2_next/verification/20261127/U08_11_2_OBSERVER_PRECHECK_20261127_R1/verified-records.json) SHA256 `660005905160c4adbb43aea75ab846653c0556e8e23e9e0e452b0de99911f8c7`.

**11.2 직접 타입 검사 사전 대조.** 현재 기본 Mypy는 지정된 14개 파일에서 exit 0이었다. 진단 모듈과 설정 지문 모듈을 직접 검사하자 각각 3건, 2건으로 exit 1이었다. 같은 검사 설정에 원래 Git 기준 바이트를 넣어 오류 문구 5건이 일치함을 확인했다. 타입 선언을 보완한 격리 사본은 직접 Mypy 2개 파일·Ruff·기존 회귀 39개(0 skip)·독립 검산이 모두 exit 0이었다. 후보는 기존 숫자 변환과 INI 키 대소문자 처리 경로를 유지하며, 제품 소스 반영과 최종 소스에서의 재검사가 남았다. 첫 후보도 통과했고, 다음 격리 후보 생성의 인용 오류(exit 1)를 바로잡은 뒤 최종 후보를 재검사했다. NAS에는 Git 원문·후보·실제 명령·원시 로그 등 39개 파일의 SHA256을 확인해 보관했다. [직접 검사와 비교 기록](Z:/SmartFactory_v2_next/verification/20261126/U08_MYPY_20261126_ebeddb5f/verified-records.json)

추가 검증 미완료: 이번625개 선택 회귀 r2의 기존 CSV-image startup0.5초 TimeoutError와 r3의 control/lifespan overlap 종료코드2는 원인 미확정이다. 집중5회/20회는 각각 통과했지만 전체 실패를 덮지 않으며11.1/11.2에서 원인과 최종 결과를 확인해야 한다. 제품·기존 시험의 시간 제한을 바꾸지 않았다. 자세한 로그·최신 실패는 수행 기록을 따른다.

**11.1 시작·종료 사전 대조.** 11월 3일 두 실패 로그를 원래 종료 영수증의 SHA256과 대조했다. 현재 코드에서는 이미지 파일 잠금이 유지된 동안 실제 CSV 열기와 메타데이터 읽기가 150ms에 끝났고 메타데이터에는 이미지 처리 대기가 남았다. CSV 열기가 끝난 뒤 시험기 반환만 늦추면 기존 `0.5초 TimeoutError`와 같은 증상이 발생했다. 겹친 종료 시험에서는 각 경로의 영수증을 따로 검산했고 제어 종료 `0`, 의도한 부분 시작 실패의 정리 `2`, 제어 종료 로그 기록 완료를 확인했다. 기존 최종 시간 제한 시험은 두 경로가 예산을 공유할 때의 실패 판정도 확인했다. 과거 두 실패의 원인은 여전히 미확정이다. 정상·경계 시험 3개와 의도한 시간 초과 1개의 결과, 두 종료 영수증과 NAS 사본 43개의 독립 검산은 exit 0이었다. 첫 관찰 실행기의 과거 파일명 조합 오류(exit 1)도 보존했다. [관찰 원문·실행기·SHA256](Z:/SmartFactory_v2_next/verification/20261126/U08_START_STOP_20261126_345c0e39/verified-records.json)

F01은 사용자 준비가 필요한 미완료에서 제외한다. [보유 CSV](C:/Users/user/Downloads/Codex_Temperature_20260909_Goal_Package/fixtures/F01_startup_and_poll1.csv)는 1,303,015바이트이며 SHA256 `bab8f61354124b5fdfa155abdb289255a2514fb710f4fa5e23a7e43418dec4b4`가 시험의 기대값과 일치한다. 이 CSV는 [해당 시험](../../backend/tests/test_temperature_fact_queue.py#L3410)이 기존 기록 초기화를 기다리는 동안 새 온도 수신·공개·CSV 저장이 계속되는지 확인할 때 사용하는 원래 응답 자료다. 별도 장비나 새 현장 측정 자료를 뜻하지 않는다. 환경변수가 없으면 skip하므로, **최종 검사에 아래 환경변수를 포함하는 것이 개발 측 조치**다.

최종 검사 때 사용할 명령이며, 이번 문서 점검에서 전체 health를 다시 실행한 것은 아니다.

```powershell
$env:TEMPERATURE_GOAL_PACKAGE='C:\Users\user\Downloads\Codex_Temperature_20260909_Goal_Package'
npm run health
```

[백엔드 공식 실행기](../../scripts/run_backend_unittest.cjs)가 시험용 APPDATA/config를 분리한다. 직접 Python을 실행할 때도 같은 격리를 적용한다.

## U09 — master 통합·원격 반영

**11월 26일 통합 범위 사전 대조.** GitHub에서 실제 `master`와 작업 브랜치, `v1.0.32`를 조회했다. 당시 원격·로컬 `master`는 `eb9af6f1`로 일치했고 로컬 작업 HEAD `6814593a`의 조상이다. `master`에서 작업 HEAD까지 662커밋·584파일이며, GitHub의 작업 브랜치 `896727c2` 이후 로컬 차이는 159커밋·306파일이다. 이 306파일은 모두 `v2_next` 안에 있다. 전체 `master` 비교에는 이전 원격 작업에 이미 포함된 저장소 루트 `.gitignore` 수정과 `.gstack-redact-allowlist` 추가도 포함된다. U09의 범위 검토 때 두 경로와 나머지 변경의 승인·검증 근거를 각각 확인한다. 검사 당시 수정 21경로·미추적 80경로·staged 0개였고, 사용자 지침·별도 감사 원본·stash 6개·운영 태그와 모든 확인 ref를 보존했다. 현재 조상 관계만으로 최종 시점의 fast-forward 가능성이나 최종 빌드 동일성을 확정하지 않는다. 실제 통합 직전에 ref와 검증된 commit/tree·설치본을 다시 대조한다. 읽기와 독립 검산은 exit 0이며 NAS 8개 파일 SHA256이 일치했다. [GitHub refs·로컬 범위·SHA256](Z:/SmartFactory_v2_next/verification/20261126/U09_GIT_SCOPE_20261126_9d45f7c5/verified-records.json)

7.1 첫 읽기 경계 점검 시 로컬 master는 `eb9af6f1398d588733f3f1884411e2612496d267`, 당시 작업 브랜치 기준 HEAD는 `4826e87b505a356d95f161977e2d89c91f1aacbd`였다. `git merge-base --is-ancestor HEAD master`는 exit 1로, 당시 기준 HEAD가 로컬 master에 포함되지 않았음을 확인했다. 이후 읽기 경계 수정은 `5fc69b55`로 작업 브랜치에 커밋했으며 master 통합은 하지 않았다. 로컬에 저장된 원격 추적 ref는 실제 원격의 현재 상태를 보장하지 않는다. 실제 원격의 마지막 조회 기록은 [문서 점검 r6](../../.taskmaster/reports/remaining-code-audit-20261029-r6.json)이며, 이번에는 원격을 새로 조회하거나 쓰지 않았다. 통합 단계에서 다시 확인해야 하며, 로컬 수정·커밋을 원격 반영 완료로 세지 않는다.

- **12.1:** U01–U08 완료 근거·diff·산출물 신원을 검토하고 소유 작업의 미커밋 변경을 정리한다. 다른 작업의 미추적 문서를 일괄 commit하지 않는다.
- **12.2:** master에 통합하고 영향 검사를 수행한다. 충돌 해결로 코드가 바뀌면 해당 검사·빌드 근거도 갱신한다.
- **12.3:** 원격 ref·최종 HEAD·검증 증거의 일치를 확인해 완료 기록을 남긴다. 원본 자료·보호 stash·기존 운영 설치본을 보존한다.

## A01 — 별도 조치가 필요한 설정 주기 결함

**확인된 결함이며 승인된 U01–U09의 하위45개 집계 밖에서 관리한다.** 기존 계획에 등록할 처리 범위를 정리한 뒤 수정·검증해야 한다.

[Configuration manager](../../backend/Configuration/Configuration_DB_Manager.py#L383)는 새 INI 대신 기존 `config.INTERVAL_SEC`으로 값을 만들고, [변경 비교](../../backend/Configuration/Configuration_DB_Manager.py#L475)는 `system.intervalsec`을 사용해 생성 키 `system.interval_sec`와 다르다. [설정 저장 함수](../../backend/Configuration/service.py#L703)는 파일 저장 후 이 reload/apply 경로를 사용한다.

[격리 재현 기록](../../.tmp_data_quality_audit_20261028/interval-probe.json)은 요청/파일 1.0초, 실행값/스냅샷 0.2초, 적용 함수 호출 0회, `restart_required=false`다. 당시 Configuration manager의 [소스 hash](../../.tmp_data_quality_audit_20261028/recheck-source-hashes.json)와 현재 바이트가 일치한다. 이번 점검에서 재현을 새로 실행하지는 않았다.

**할 일:** INI 읽기와 변경 키를 일치시키고 저장값→실행값→실제 수집 간격→응답의 적용/재시작 안내를 검증한다. [화면의 변경 항목 명칭 매핑](../../frontend/src/domains/Configuration/components/SettingsModal/useSettingsModalState.ts#L225)에도 `system.intervalsec`이 있으므로 같은 계약으로 정비한다. 여기서 `system.interval_sec`은 [PLCService의 통합 수집 주기](../../backend/FacilityData/service.py#L161)이며 SPOT 장비의 온도 HTTP 요청 간격과 동일하지 않다. SPOT도 [poll 시작 시 간격 계산](../../backend/FacilityData/drivers/spot_api.py#L4566)을 하므로 실행 중 변경의 적용 시점은 별도 검증이 필요하다. SPOT 동적 적용은 정적 검토 사항이며 위 통합 주기 결함의 재현 결과와 혼합하지 않는다. 운영 주기를 임의 변경하거나 SPOTViewer 기본값을 복사하는 작업이 아니다.

**관리상 남은 조치:** A01을 정식 작업으로 등록해 담당 범위·회귀 검사를 연결해야 한다. 승인된 U01–U09의 완료와 A01을 포함한 브랜치 전체 완료를 구분하며, A01을 누락한 채 “브랜치의 모든 작업 완료”로 보고하지 않는다. 이번 문서 점검에서는 작업을 새로 등록하거나 기존 실행 순서를 변경하지 않았다.

## 점검 근거와 적용 범위

[r10](../../.taskmaster/reports/remaining-code-audit-20261029-r10.json)은 6.2 수정 전 27개 대기 항목의 코드·기존 근거 대조다. 당시 후속 대조는 6.2·6.3·7.1 완료·7.2 진행 1개·대기 23개 상태였다. 현재 상태는 상단과 Task Master를 따른다. 이전 개발 환경 provenance 수정의 소스·검사는 [7.2 개발 환경 provenance 검산](C:/Users/user/Desktop/SmartFactory/U01_20261028_ed706747/7.2-dev-provenance-verification-r1.json), 당시 완료 근거는 각 단계의 이전 검산을 따른다. 그 단위의 관련 회귀 395개·0 skip·435.452초·exit0, Ruff·기본 Mypy·version 직접 Mypy는 exit0이다. 설정 지문 파일 직접 Mypy의 기존 2개 오류(exit1)는 별도 남아 있다. 앞선 파서 변경의 첫 회귀에서는 살아있는 sidecar 확인 예약34,456바이트를 CSV 행 잔량으로 오인한 시험1개가 실패했다. 같은 예약 겹침을 재현해 행 소유 예약과 종료 후 전체 잔량을 구분하도록 고쳤고 원래 실패 로그를 보존했다. 이전 최종 증거 읽기 단위의 첫 전체 실행에서 발생한 재시도 시험 실패와, 별도로 확인한 시험 관찰 읽기의 Windows 공유 간섭 재현·수정도 수행 기록에 보존했다. 그 이전 실패의 정확한 원인은 확정하지 않았다. 기존 로그는 재실행 결과로 표현하지 않는다. 이미 완료한 처리를 다시 미완료로 올리거나 아직 시험하지 않은 경계를 확정 결함으로 표현하지 않는다. 전체 health·새 설치본·서버 확인·배포·원격 쓰기는 수행하지 않았다.

**이전 검증의 위험 평가:** 이전 Git 출력 변경은 예약·프로세스·임시 핸들·예외 정리의 순서가 결합돼 고위험으로 평가했다. 단일 호출·고정된 다른 점유량·유한한 stdlib 종료/정리라는 가정 아래 TLA+/TLC 24설정·15도달·309상태와 의도적 오류14개를 주 담당자가 재검사했다. native RED는 예약 전 Git 실행을 재현했고, 실제 프로세스 종료와 핸들 닫힘은 회귀 시험으로 대조했다. 임시 디스크 크기·자식 메모리·RSS·동적 경합·영구 정지한 OS 종료는 이 모델의 보장이 아니다. 고정641 산식은 실제 경계 시험으로 확인했으며 새 Lean 증명을 주장하지 않는다. 이전 고정 sentinel 해시 재사용은 상태·소유권·산술 변경이 없어 별도 모델을 생략하고 실제 설명표 전체의 canonical SHA256 일치와 native 의도적 오류2개를 검사했다. 형식 모델의 통과로 표시하지 않는다. 파서 내용의 선예약·거절 후 생성 방지·정리 후 반환은 TLA+/TLC 20설정·16도달·347상태와 실제 Python에서 확인했다. 예약 산식은 명시한 내용량 가정 아래 Lean 정리6개와 실제 입력19개·한도 경계57개를 대조했다. 의도적 오류는 TLA13개·Lean12개 모두 탐지했다. CPython 내부 할당량 자체나 RSS를 증명한 것은 아니다. 이전 캐시 정규화의 예약·일반 오류 정리는 TLA+/TLC, 28×본문 문자 수 상한은 명시된 파서/Unicode 가정 아래 Lean과 native 대조로 확인했다. 이전 설정 지문 JSON의 검증도 보존한다. 파서 C 구현의 식 평가 중 임시 할당·decoder/encoder 내부 할당·RSS·동일 크기 외부 파일 변경까지 포함한 증명이 아니며 상세 결과는 수행 기록에 둔다. 이전 공정 이력 해시 읽기의 고정 8KiB 검증도 보존한다. 새 AGENTS.md에 따라 metadata 읽기의 예외·예약 이전·미종료 핸들 보유를 고위험으로 평가했다. 등록/미등록 읽기 모델의 이전 근거는 보존하고, 최종 증거 읽기의 상태 모델·예약 산술 증명·의도적 오류 검사와 native 대조를 주 담당자가 수행했다. 미확정 핸들은 복구 대기 상태로 남기며 정상 정리 완료로 간주하지 않는다. 실제 Python의 일반적인 catch 정리는 회귀 시험으로 대조했다. 상태 모델은 실제 바이트 산식을 증명하지 않으며, 산술 증명은 명시한 가정 아래 최종 읽기의 선택된 중첩 구간만 다룬다. Python GC·임의 외부 예외 보관·후속 복구 전체·시작/종료 전체는 두 모델의 범위 밖이다. 모델별 소스 대응·가정·범위·수치·명령과 초기 모델 표현의 미해결 관찰은 [수행 기록](http-persistence-taskmaster-progress-20261028.report.md)에 둔다. 모델 통과를 실제 구현 전체의 검증으로 확대하지 않는다. U05 완료 근거는 수행 기록에 보존하며, 앞으로 U04의 접수·종료·설정 세대·필수 출력 집계도 [프로젝트 검증 지침](../../AGENTS.md)에 따라 평가한다.

**지금 사용자가 준비할 자료나 수행할 조작은 없다.** F01 확보는 완료됐고, 남은 항목은 개발·시험·통합 작업이다. 향후 격리 VM 인증처럼 실제 사용자 입력이 필요한 단계는 구체적인 실행이 준비됐을 때만 안내한다.

Low Signal 물리 시험, 서명 인증서 확보, 사용 보류된 과거 자료의 전면 복구, 이미 완료·예외 수용한 화면 관찰 반복은 이 목록에서 제외한다. [1.0.32 운영·롤백 기준](../V2/05_운영_배포/operating_rollback_baseline.md)과 이번 후속 개발은 구분한다. 서버 적용·전체 백업·120분 재측정·새 딥러닝 기능은 자동 후속 작업이 아니다.

목록에서 항목을 내리는 조건은 **해당 코드와 실제 검증 근거가 위 완료 조건을 충족하는 것**이다. 이번 문서 정리는 제품 구현 완료나 전체 QA 통과를 뜻하지 않는다.

**8.5 종료 증거 사전 확보.** 기존 격리 시험 3개에서 실제 이미지·CSV·종료 파일을 보존했다. CSV 마감이 성공해도 이미지 과거 실패 13회가 남으면 종료 코드는 2였고 이전 manifest 바이트는 유지됐다. 종료 대기 초과 후 같은 작업이 뒤늦게 마무리된 경우에는 미처리 1건을 남긴 원래 종료 기록이 유지됐고, 다음 시도는 새 ID로 성공을 기록했다. 설정 전환 뒤에는 이전 세대의 미저장 온도 기록과 새 세대의 저장 행을 각각 확인했다. 세 시험 및 독립 자료 대조는 exit 0, NAS 사본 35개는 SHA256 일치였다. 8.5 통합 검증은 8.3과 8.4 완료 이후 진행한다. [격리 명령·종료 기록·SHA256](Z:/SmartFactory_v2_next/verification/20261126/U04_CLOSEOUT_REUSE_20261126_0de2792e67ee/verified-records.json)

**8.6 판정 경계 사전 확보.** 현재 CSV 검증기로 기존 격리 시험 2개와 판독 사례 4개를 대조했다. 추적 한도 초과 자료는 생산·거절 총계 3건을 유지했고 상세 2건이 생략돼 `INCOMPLETE`였다. CSV v1과 지원하지 않는 trace 형식은 해당 증거를 `NOT_EVALUATED`로, 설명 파일을 끈 CSV v2는 실제 행·종료가 확인돼도 설명 파일 판정은 `INCOMPLETE`로 남겼다. 검사 전후 입력 SHA256은 일치했고 명령은 exit 0이었다. NAS 보존 19개도 SHA256이 일치했다. 이 자료는 8.6의 회귀 입력이며 실제 무결성 실패를 연결하는 통합 판정은 8.4·8.5 이후다. [원시 입력·판독 결과·SHA256](Z:/SmartFactory_v2_next/verification/20261126/U04_SCOPE_REUSE_20261126_7d78c5bbdd49/verified-records.json)
