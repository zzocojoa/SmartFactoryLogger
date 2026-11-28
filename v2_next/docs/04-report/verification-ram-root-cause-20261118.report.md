# 검증기 RAM 원인과 절감 실측 — 2026-11-18

**후속 업데이트:** [실제 Tableau 인덱스 구조 개선·새 비교](verification-bounded-index-20261118.report.md)에서 이전 young512 후보보다 RSS peak가 추가로39.97% 낮았다. 아래는 앞선 GC 진단 당시 기록이며, 실제 현재 모델의 주 인덱스는 일반 NodePtrTable이 아닌 TableauNodePtrTable/Graph다. 원래 [J histogram 전부를 liveness 인덱스로 귀속하지 않는다. 전체 최소RAM은 계속 미확정이다.

사용자 요청: 다른 업무와 Codex를 유지하면서 검증을 진행할 수 있도록 RAM 사용 자체를 줄인다. 다른 앱 종료나 19.5GiB 여유 확보를 반복 요청하는 방식으로 처리하지 않는다.

**결론: 단기 객체 처리 공간을 조정한 후보에서 초기 탐색 RAM 절감을 확인했다. 전체 탐색의 구조적 메모리 문제와 실측 최소 요구량은 아직 해결·확정하지 못했다.** 제품 수집기의 RAM 측정이나 제품 코드 개선 결과가 아니다. 대상은 U04/8.3의 Java/TLC 검증기다.

## 1. 실제 원인과 확인 범위

- 이전 R3 전체 시도는 155.05분 뒤 PC 여유 RAM 3GiB 보호선에서 종료했다. heap OOM이 아니었다. 최종 RSS peak 13.315GiB, private commit peak 13.601GiB다. 두 필수 전체 속성은 미완료다.
- 새 120초 진단의 기존 설정에서는 heap used가 2,828,859,984B였고, 진단용 명시적 GC 뒤에는 234,677,824B였다. 그 시점의 상당량은 회수 가능한 객체였다. 자연적인 GC나 OS RAM 반환을 측정한 결과와는 구분한다.
- 기존 ParallelGC/NewRatio63은 최대 young 영역이 208MiB였다. 작은 영역에서 잦은 GC와 오래된 영역의 공간 증가가 관찰됐다. 어떤 객체가 언제 승격됐는지까지 직접 추적한 것은 아니므로, 승격이 유일한 원인이라고 확정하지 않는다.
- 별도로 TLC의 liveness 인덱스는 상태 수에 비례해 증가한다. `NodePtrTable`은 두 long 배열을 보유하고 확장할 때 기존 배열과 새 배열이 겹친다. GC 조정으로 이 필수 자료 자체가 없어지지는 않는다. [고정 v1.7.4 소스](https://raw.githubusercontent.com/tlaplus/tlaplus/v1.7.4/tlatools/org.lamport.tlatools/src/tlc2/tool/liveness/NodePtrTable.java)

RSS는 실제 RAM에 올라온 프로세스 페이지이며, private commit은 프로세스에 확보된 메모리다. 두 값을 더하거나 private commit을 실제 RAM·개별 프로세스 swap으로 해석하지 않는다. histogram의 class byte는 살아 있는 객체의 shallow byte 합계이며 객체별 소유 관계의 retained size가 아니다.

## 2. 같은 진행량에서 확인한 개선

고정 TLC JAR·원래 전체 모델/첫 singleton `DrainTerminates` cfg·16불변식·fairness·8 workers·FP116·seed·fpbits1·fpmem0.05·DiskStateQueue8192를 유지했다. 첫 distinct 1,000,000 이상을 50ms마다 관찰하고, 180초 안에 도달하지 못하면 비교에서 거부한다. worker를 정지시키지 않으므로 overshoot와 순차 읽기를 그대로 기록했다.

| 항목 | 기존 Parallel/NewRatio63 | 후보 Parallel/young512MiB |
|---|---:|---:|
| heap 직전 distinct | 1,000,209 | 1,000,407–1,000,408 |
| 같은 시점 queue | 398,803 | 398,965–398,966 |
| TLC 보고 level | 18 | 18 |
| 실제 FP 최대 항목 / leaf | 33,554,432 / 2 | 33,554,432 / 2 |
| 실제 OS RSS peak — 진단 JVM 전체 수명 | 2.247GiB | **1.651GiB** |
| 실제 OS private commit peak — 진단 JVM 전체 수명 | 2.965GiB | **2.069GiB** |
| GC 전 heap used | 2,487.09MiB | 1,490.25MiB |
| 진단 GC 후 heap used | 204.40MiB | 209.45MiB |
| 실제 모델 자식 실행 시간 | 103.734초 | 82.875초 |
| 진단 Java / controller exit / job 잔류 | 42 / 0 / 0 | 42 / 0 / 0 |

명목 `-Xmx13312m`은 같지만 세대 구성에 따라 JVM이 보고한 실효 heap max는 기존 13,886,291,968B, 후보 13,779,861,504B로 달랐다. 이 차이도 원문에 보존했다. 실제 FP 용량은 위와 같이 같았다. 동일 실효 heap을 고정한 순수 GC 비교나 전체 실행 최소값으로 해석하지 않는다.

위 OS peak와 절감률은 요청한 Full GC·histogram 및 약간의 후속 진행을 포함한 진단 JVM 전체 수명의 값이다. 정확히 100만 상태에 도달하기 직전의 순수 탐색 peak는 아니다. 진단 전 gate의 RSS peak도 기존 2,279,010,304B·후보 1,731,751,936B로 별도 보존했다.

이 한 쌍의 초기 탐색에서 RSS peak는 **26.51%**, private commit peak는 **30.23%** 낮았다. 서로 가까운 진행량·queue·동일 level/FP 용량을 확인했지만 반복 벤치마크는 아니다. 이 비율을 전체 실행이나 운영 서버에 확대하지 않는다. Java42는 의도한 진단 종료이며 TLC 전체 PASS가 아니다. `CallerReturns` 전체 실행은 이번 비교로 수행되지 않았다.

후보 JVM 변경의 핵심은 아래와 같다. `NewRatio63`을 제거하고 young의 초기·최대 크기를 512MiB로 지정했다. 나머지 heap/free ratio/오류 즉시 종료 설정은 해당 비교에서 유지했다. 이는 [Java21의 generation 크기 조정 옵션](https://docs.oracle.com/en/java/javase/21/docs/specs/man/java.html)에 따른 검증기 전용 설정이다.

```text
-Xmx13312m -XX:+UseParallelGC
-XX:NewSize=512m -XX:MaxNewSize=512m
-XX:+ExitOnOutOfMemoryError
-XX:MaxHeapFreeRatio=10 -XX:MinHeapFreeRatio=5
-XX:-ShrinkHeapInSteps -XX:GCTimeRatio=19
```

## 3. 채택하지 않은 후보도 보존

다음은 같은 모델의 약 120초 prefix를 의도한 탐색이다. 종료 시점의 진행량은 달라 이 표만으로 절감률을 계산하지 않는다. 모두 host 여유 3GiB·프로세스 RSS/private 각 5GiB 상한·소유 job·시간/디스크/자원 관찰을 유지했다.

| 후보 | RSS peak / private peak | 결과 |
|---|---|---|
| 기존 Parallel63 | 2.505 / 3.219GiB | 진단 회수 |
| BAQueue + buffer1024, 기존 Parallel63 | private 상한 초과 | 77.156초에 중단, 미채택 |
| G1 기본 generation | 2.892 / 2.972GiB | GC 횟수는 줄었지만 RAM 후보로 선정하지 않음 |
| G1 + pause 목표20ms | 3.096 / 3.179GiB | RAM 개선으로 채택하지 않음 |
| Parallel young512 | 2.132 / 2.525GiB | 같은 진행량 비교의 후보로 선정 |
| G1 + MaxNew512 | private 상한 초과 | 10.5초에 중단, 미채택 |
| G1 + MaxNew512 + GCTimeRatio4 | 3.188 / 3.257GiB | RAM 개선으로 채택하지 않음 |

BAQueue의 stock 구현 존재와 기능 검토는 실측 절감을 뜻하지 않았다. 실제 실패 결과를 근거로 현재 조합을 제외했다. 준비된 BAQueue parity 묶음은 실행하지 않았고 통과 근거로 사용하지 않는다.

## 4. 검증·원문·남은 조건

- 각 최종 진단 도우미의 실제 단위 검사: **32개, 실패/오류/skip0, exit0**. 이는 도우미 검증이며 제품 전체 health나 모델 완료가 아니다. 최종 파일을 대상으로 한 Ruff F도 exit0이다. 초기에 디렉터리 제외로 파일을 찾지 못한 Ruff 결과 대신 실제 파일을 명시한 검사를 사용했다.
- 성공한 각 prefix의 독립 reader는 실제 exit0으로 argv·입력 해시·PID/birth·자원 관찰·실제 held HANDLE peak·시간순서·정리0을 확인했다. cap 실패 두 건은 실제 Java/root1과 raw cap 위반·job 잔류0으로 보존했다.
- 앞선 R1의 한 표본은 current RSS가 peak보다 4096B 커 자료 품질 중단됐다. 새 도우미는 같은 HANDLE/PID/birth에서 **최대3회·50ms**만 재조회한다. 모든 실패 raw를 보존하고 실제 정상 raw 하나를 선택한다. peak 보정이나 cap 위반 무시는 하지 않는다. 지속 불일치·다른 오류는 계속 실패한다.
- [전체 비교 결과](C:/Users/user/Desktop/SmartFactory/RAMMATCH_20261118_e4961f30/comparison-result-r1.json), SHA256 `a75cbd7dd117cbdc05bcfd409b1deca43a3ed0aa8fb6c22573d279685f8410d0`.
- 같은 진행량 기존본: `RAMMATCH_BASE_20261118_f7162a80`, work `RAMDIAG_RUN_2170c9741fb4`, 독립 receipt SHA256 `43190ec8ad3731a49a3f6e93af8951407b237293fa495952899722b0d3adde6e`.
- 같은 진행량 후보: `RAMMATCH_P512_20261118_723d4f19`, work `RAMDIAG_RUN_5e0ffe2aca08`, 독립 receipt SHA256 `d684b3755d9e0664d3a4ce666b1940addb96a9d2f5304e35b08cfb19bedc1042`.

검증기 설정과 진단 observer만 별도 폴더에 만들었다. 제품 큐·저장·CSV 전환·완료 집계·공정 상태·이력 접근은 변경하지 않았으며 원래 모델 입력/속성도 유지했다. 이 진단에 새 TLA/Lean 모델을 추가하지 않는다. 원래 8.3의 필수 형식 검증과 회귀 검사는 생략하거나 통과로 처리하지 않았다. 기존 FAIL/INCOMPLETE와 고정 소스/manifest는 보존했다.

다음 실행 체크리스트:

1. 기존 해시 결합 묶음을 수정하지 않고 새 실행 폴더에 개선 JVM 프로필의 qualification·실패 즉시 종료·독립 사후 검산을 연결한다. 이번 prefix를 전체 실행 자격 완료로 간주하지 않는다.
2. 다른 업무를 유지하며 제한된 RAM/시간에서 더 큰 진행량의 증가 곡선을 확인한다. host 3GiB 보호선을 낮추거나 기존 19.5GiB 정책을 실측 최소값으로 이름만 바꾸지 않는다.
3. 원래 liveness 인덱스가 계속 한계가 되면 **동일한 공정 실행·두 liveness를 보존하는 상태 축약 증명** 또는 **정확한 lookup/update/위치 의미를 유지하는 인덱스 구조 변경**을 별도 검증한다. 단순 off-heap 이동은 OS RAM 절감으로 간주하지 않는다. 중복된 큰 배열의 확장 peak와 지속 보관량을 따로 줄여야 한다.
4. 필요한 두 전체 실행을 완료하고 최종 peak·정리·원문을 검산한 뒤에만 해당 조건의 완주 RAM을 보고한다. 현재 **전체 모델/실측 최소 RAM은 NOT VERIFIED**, U04/8.3은 진행 중이다.

Python/Rust 전환은 제품의 별도 성능 과제다. 현재 Java/TLC의 인덱스·GC 메모리 문제를 직접 해결하는 변경으로 처리하지 않는다. 이번 작업에서 서버·VM·설치본·Task Master 완료 상태·커밋은 변경하지 않았고, Codex나 다른 업무 프로세스도 종료하지 않았다.
