# 검증기 인덱스 구조 개선과 RAM 실측 — 2026-11-18

사용자 승인에 따라 U04/8.3의 Java/TLC 검증기에 디스크 기반 인덱스 후보를 구현했다. 같은 약 100만 상태까지의 새 비교에서 **최대 실제 RAM 1.658→0.995GiB, 39.97% 감소**를 확인했다. 이미 young512MiB를 적용한 기존본과 비교한 추가 개선이다. 제품 수집기 성능이나 전체 검사의 최소 RAM을 뜻하지 않는다. 전체 두 속성 완주와 새 검증기의 전체 적용 자격은 **NOT VERIFIED**, 8.3은 계속 미완료다.

## 실제 수정과 최초 가정의 정정

처음 구현한 일반 `NodePtrTable`만으로는 실제 문제를 해결하지 못했다. 실제 histogram과 class-load 로그는 이 모델이 `TableauNodePtrTable`/`TableauDiskGraph`를 사용하는 것을 보여줬다. 일반 표만 들어간 첫 모델 대조는 변경 경로가 미사용이므로 개선 근거에서 제외했다.

현재 [실험용 구현](../../scripts/temperature-pair-verification/index-storage/README.md)은 큰 해시 디렉터리와 tableau 배열 레코드를 새 실행 폴더의 디스크 파일에 보관하고, 최근 접근한 페이지만 RAM에 남긴다. 물리 slot과 재해시 순서, 조회 시 성장, key-only/UNDONE/DONE·seen·parent 값, 3/4-int stride와 정상/오류 경로를 유지했다. 반환 배열을 보유한 호출자는 같은 객체를 다시 얻고, append 전의 옛 배열은 별도 레코드로 남는다. reverse-path subclass의 추가 tableau-index 쓰기도 저장한다.

첫 tableau 시제품은 작은 SCC마다 4MiB 파일을 생성해 direct1이 118초 걸렸다. 더 큰 사례는 소유 PID/생성 시각/실행 파일을 확인하고 의도적으로 exit81로 중단했으며 controller1·job잔류0과 원문을 보존했다. 이를 PASS로 사용하지 않았다. 현재 후보는 4,095 slot 이하의 작은 표를 RAM에 유지한다. 보완된 direct1은 2초, shared2는 25초에 완료했다. 작은 표는 상태 배열 수가 무제한으로 증가하는 경로가 아니다.

페이지 payload는 전체 표·성장 중 표를 합해 **64MiB**, 열린 채널은 **8개**로 제한한다. 레코드 강한 캐시는 최대4,096개/계산상1MiB, weak alias 등록부는 최대262,144개다. 한계에서는 죽은 alias만 회수하고 살아 있는 alias를 버리지 않는다. 파일/메타데이터와 JVM 전체 메모리는 별도이며 이 수치를 전체 RAM 상한으로 부르지 않는다. 디스크 chunk·레코드와 descriptor는 실행 동안 남으므로 디스크/시간 보호도 필요하다.

## 같은 진행량의 새 비교

두 실행 모두 원래 전체 모델/DrainTerminates cfg·16불변식·fairness·8workers·FP116·seed·fpbits1/fpmem0.05·queue8192, Xmx13312m/Parallel/young512MiB를 유지했다. 서로 다른 새 JVM/작업 폴더에서 순차 실행했고 원래 JAR을 덮어쓰지 않았다. 실제 class origin으로 후보 코드 사용을 확인했다.

| 항목 | 기존 young512 | 인덱스 개선 후보 |
|---|---:|---:|
| 첫 heap 직전 distinct | 1,000,386 | 1,000,447–1,000,448 |
| FP 최대 항목/leaf | 33,554,432 / 2 | 33,554,432 / 2 |
| OS lifetime 최대 실제 RAM | 1,780,060,160B / 1.658GiB | 1,068,646,400B / **0.995GiB** |
| OS lifetime 최대 private commit | 2,224,107,520B / 2.071GiB | 1,519,988,736B / **1.416GiB** |
| 최대 RAM / private 감소 | 기준 | **39.97% / 31.66%** |
| 실행 시간 | 85.984초 | 96.266초 |
| Java / controller exit / job잔류 | 42 / 0 / 0 | 42 / 0 / 0 |

한 쌍의 진단 비교다. worker는 계속 실행되므로 counter/queue 읽기는 비원자적이며 overshoot와 네 시점을 모두 기록했다. OS peak는 진단용 Full GC와 histogram까지 포함한 **JVM 전체 수명**의 값이다. 진단 GC 후 살아 있는 heap은 오히려 후보가 더 컸다(고정 캐시·등록부 overhead 포함). 이를 숨기거나 단기 peak 절감률을 장기 최소 RAM/처리량 개선율로 확대하지 않는다. 현재 비교 시간도 후보가 더 길었다.

실행 보호는 host 여유3GiB, diagnostic RSS/private 각각5GiB, 새 경로·도구/입력 해시·PID/birth·paging/시간/디스크 관찰·job 종료를 유지했다. 시작5.5GiB는 이 진단의 정책이며 전체 검사의 실측 최소 요구량이 아니다. Codex와 업무 앱은 종료하지 않았다.

## 검증 결과와 범위

| 검사 | 실제 결과 |
|---|---|
| 고정 원본 JAR와 일반 표 API/경로/eviction 대조 | 150,068 assertion, exit0 |
| 실제 tableau 표·alias·성장·append·reset·GC후재조회·3/4 stride 경로 | 53,593 assertion, exit0 |
| 작은 모델 direct1/shared2 원본↔후보 | 각5,916/114,924 distinct, 최종 temporal 완료·queue0·exit0 |
| 완전한 상태 대조 | 원본·후보의 ten-variable 상태를 SQLite 전체 TEXT 양방향 EXCEPT로 비교, 각 상태2회 dump multiplicity도 일치 |
| 잘못된 ACK·publisher wake 누락·caller timeout 변이 | 원본·후보 모두 safety12 / temporal13 / temporal13, genuine final-LTL 오류 확인 |
| 파일 IO / heap OOM | 별도 의도 오류 exit74 / exit3, 성공 출력 없이 종료 |
| 다른 arena 소유·불가능한 record 길이·살아 있는 alias 한계 | 각각 exit78, 실제 원인과 종료 확인 |
| 진단 도우미 | 각32개 unit check, 실패/skip0·exit0; 최종 명시 파일 Ruff F exit0 |
| Lean 전체 프로젝트 | 1,744 declarations, sorry/추가axiom 없음, exit0 |
| 새 Lean 오류 변이 | geometry7/7·cache7/7·alias3/3 탐지, 모두 exit0 |
| Lean↔실제 Java | geometry18·64bit codec6·cache6·alias1벡터(4값) 일치, 소유 실행·독립 reader exit0 |

새 Lean 모델은 geometry/encoding·페이지 view/dirty flush/다른 저장소 격리·레코드 alias detach/성장 보존을 각각 다룬다. 증명 전에 정의·정리 명세를 동결했다. cache는 성공한 완전 page IO·외부 파일 변경 없음·순차 monitor 소유를, alias는 모든 pinned mutation hook·fresh offset·살아 있는 alias 재사용과 ID 비오버플로를 가정한다. Java GC/OS IO/모든 동시 실행/TLC 전체가 증명된 것은 아니다. 의도 변이 반례는 **model-only**로 분류하며 현재 제품 결함으로 세지 않는다.

범위: geometry는 int32 위치/64bit 값·경계 벡터와 모든 유효 위치의 산술 정리, cache는 임의 cache 함수에 대한 view 정리와 두 저장소/세 page의 유한 검사, alias는 임의 record/key의 정리와 두 arena·두 offset·0..2 payload의 유한 검사다. 실제 소스와 모델의 가정은 각 `.lean` header와 README에 있다. 새 모델은 기존 형식 검증·회귀를 대체하지 않는다. `agent-formal-verify:formal-verify`의 [사용 스킬](C:/Users/user/.codex/plugins/cache/agent-formal-verify/agent-formal-verify/0.4.2/skills/formal-verify/SKILL.md)을 적용했다.

초기 JSON 콘솔 파싱은 GC 로그가 JSON 중간에 삽입돼 실패했다. 원문/해시를 그대로 보존하고 **완전한 고정 JVM GC 한 줄만 분리해 구조화 frame을 재조립**한 별도 reader를 사용했다. 삽입 회수와 reader SHA를 보존했다. 메모리 숫자 보정·누락 frame 추정이나 원본 로그 재작성은 하지 않았다. 최초 reader 실패도 보존했다.

## 재현 자료와 다음 작업

실행 자료 루트: `C:\Users\user\Desktop\SmartFactory\IDXBOUND_20261118_4d71a908`.

- [R2 고정 자격·독립 검산](C:/Users/user/Desktop/SmartFactory/IDXBOUND_20261118_4d71a908/tableau-qualification-readback-r2.json), SHA256 `002480d03561e44d22d9d094a01034f71859c70fca80b66764068eb3712ae468`.
- [실제 사용 경로의 작은 모델 대조](C:/Users/user/Desktop/SmartFactory/IDXBOUND_20261118_4d71a908/tableau-model-readback-r2.json), SHA256 `8bf8ef8b266cdcad157578c1ea8fb45921a08a5ab592516224f2cdf57c794d96`.
- [새 RAM 비교](C:/Users/user/Desktop/SmartFactory/IDXBOUND_20261118_4d71a908/prefix-pair-comparison-r1.json), SHA256 `8ed2f05a8a3bcd07a4739284209b76dd276e0cf3596c366ede99a68469941b68`.
- [최종 Lean 명령·종료](C:/Users/user/Desktop/SmartFactory/IDXBOUND_20261118_4d71a908/lean-final-whole-r1/result.json)·[전체 출력](C:/Users/user/Desktop/SmartFactory/IDXBOUND_20261118_4d71a908/lean-final-whole-r1/stdout.log)·[native bridge 검산](C:/Users/user/Desktop/SmartFactory/IDXBOUND_20261118_4d71a908/native-model-vector-readback-r1.json).

R2 JVM 각2GiB 상한·parent600초, 작은 모델10회 각180초/parent2100초, 각prefix parent500초/Java240초, Lean whole180초·각변이 묶음120~180초로 제한했다. 명령 전체·argv·해시·실제 종료는 각 plan/command/result에 기록했다. `.statements`를 재동결해 통과시키지 않았다.

다음은 새 검증기 프로필의 나머지 필수 matrix/reach/mutation·전체 실행 자격과 더 큰 prefix/두 필수 전체 속성을 확인하는 일이다. 원래13조건·19reach·29변이 등 기존 의무를 이 작은 대조로 완료 처리하지 않는다. 큰 실행을 완주하고 OS 최종 peak·결과를 독립 검산한 뒤에만 그 조건의 완주 RAM을 보고한다. 더 낮은 조건의 경계 시험 없이 최소값으로 단정하지 않는다. **기존 full-r6는 그대로 유지했고 새 후보를 최종 검사 기본값으로 자동 채택하지 않았다.** 제품 코드·서버·VM·설치본·운영/롤백 기준·커밋·Task Master 완료 상태는 변경하지 않았다.

폐기한 첫 시제품의 임시 인덱스만 정리했다. 정확한 두 `IDXMP_bbd9bae2e07e\index-positive-…-paged` 폴더 안의 `index-N.bin` 39,365개·82,603,339,712B(약76.93GiB)다. [파일별 경로·크기·전체SHA256 기록](C:/Users/user/Desktop/SmartFactory/IDXBOUND_20261118_4d71a908/rejected-index-retirement-inventory-r1.jsonl)·[정리 결과](C:/Users/user/Desktop/SmartFactory/IDXBOUND_20261118_4d71a908/rejected-index-retirement-result-r1.json)를 보존했다. 소유 job 종료·절대경로·파일ID/시각을 확인했고, 소스/plan/class·console/resource log·states.dump·graph 파일과 채택 검토 중인 R2 증거는 삭제하지 않았다. 이는 드라이브 용량 회수이며 RAM 절감 수치에 더하지 않는다.
