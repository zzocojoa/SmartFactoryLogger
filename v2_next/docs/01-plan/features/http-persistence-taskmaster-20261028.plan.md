# HTTP 저장 무결성 미완료 작업 — Task Master 실행 계획

- 작성일: 2026-10-28
- 등록 당시 상태: **계획 등록 완료 / 구현 작업 12개·하위 단계 45개 모두 pending**
- 2026-11-04 현재: **하위 단계 완료26개·진행1개·대기18개**. U05의7.1–7.4와 **U04 8.1·8.2 완료, 8.3 진행 중**이다. U05는 관련11모듈834개·0skip·exit0, Unicode 산술 증명과 실제 시간/설정·게시 보호 관찰9조건으로 검산했다. U04는 아래8.1·8.2 범위만 완료했으며 전체health·설치본·U04/U06/U08/U09·별도A01은 남는다. 이전FAIL/INCOMPLETE와 원시 관찰을 보존하며 [수행 기록](../../04-report/http-persistence-taskmaster-progress-20261028.report.md)과 [미완료 목록](../../04-report/http-persistence-integrity-remaining-20261028.report.md)을 따른다.
- 등록 당시 기준 소스: `896727c2220f44b557a44917a8f633739144ec58`
- 8.1 완료: 실제 온도 생산/선택 owner/callback/영속 trace/종료를 연결하고 관련9모듈534개·0skip·exit0, 보존한3회poll의 파일/ID 대조, TLC18/18구성·24/24도달·3,009,069상태와 의도적 오류17/17을 주 담당자가 독립 검산했다. 5개 비순서 callback 조건은 같은 속성/조건에서 계산 예산만300초로 늘려 끝까지 확인했고 원래120초 NOT VERIFIED는 보존했다. 8.2는 실제 취득/제외/재시도 코드 검토와 제어 재현 준비에 착수했다.
- 8.2 진행: 실제 이미지 취득/접수/native preparation/종료를 연결하고 최종8모듈366개·0skip·exit0, 별도7회 취득의 원래UUID·정책/거절·CSV/JPEG/trace를 검산했다. 완료 Task 문맥이 종료 recorder를 보유하던 결함도 native RED→GREEN으로 수정했다. 최종 형식 모델의 독립 전체 검사와 소스/커밋 대조가 남아8.2는계속in-progress다. 원래 mixed5의120초/600초 NOT VERIFIED는 보존하며 기준을 낮추지 않는다.
- 8.2 최종 형식 검사 갱신: 3,600초 예산 R2는 exit1로 종료됐고 Java 종료 원인은 미확정이다. 입력·모델·15속성은 그대로 두고 공식 `-lncheck final`로 최종 전체 검사를 유지하는 R3를 실행한다. 작은 동일 조건2,592상태/4도달 통과와 종료 결함 복사본의 temporal 위반 검출을 확인했다. R3 계산 예산7,200초와 원시 로그/실제 Java 종료 코드는 별도 보존하며, 끝나기 전8.2를 완료하지 않는다. 상세 근거는 수행 기록의 최신 항목을 따른다.
- 8.2 마감 검산: R3 mixed5의35,880,782상태·최종 temporal 검사·Java/helper exit0을 확인했다. 같은 최종 모델의 원래15조건+추가2조건을 중복 없이 대조해17/17구성·17/17도달·18/18변이를 검산했으며 총40,824,550상태다. native366개·실제7회 취득 파일/ID·Ruff/Mypy·소스/index·보호 자료도 마감 검산했다. 현재 남은8.2 조건은 실제 커밋과의 결합이며 그 전에는Task Master를done으로 바꾸지 않는다. 한정 모델 결과이며 전체U04·최종health·설치본·운영 적용을 완료한 것은 아니다.
- 8.2 완료: 실제 커밋86709cd7dd2fd7dc9a904eadb358427d43f79661의13개 blob을 사전 index/시험 소스와 대조했다. 사용자AGENTS/감사 원본/stash는 포함·변경하지 않았다. Task Master8.2를done,8.3을in-progress로 갱신했다. 8.3은 기존 CSV/이미지 복구 경로를 검토하고 필수 출력별 상태의 첫 부족한 행동을 재현하는 단계다.
- Git 브랜치: `codex/production-release-risk-validation-20261010`
- Task Master MCP/CLI: `0.43.1`; 프로젝트 루트: `C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next`
- Task Master 태그: `master` — 작업 목록의 이름이다. Git `master`에 병합했다는 뜻이 아니다.

## 1. 목적과 근거

실제 코드와 시험을 대조한 [미완료 감사 U01–U09](../../04-report/http-persistence-integrity-remaining-20261028.report.md)를 실행 가능한 순서로 분해했다. 기존 [r4 계획](http-persistence-integrity.plan.md)의 계약·7단계·17개 시험 명세를 유지한다. 이 문서의 완료는 계획 작성의 완료이며, 제품 수정·최종 빌드·master 통합 완료가 아니다.

기준 요구사항은 [PRD](../../../.taskmaster/docs/remaining-work.prd.md), 실제 상태의 기준은 MCP가 저장한 [tasks.json](../../../.taskmaster/tasks/tasks.json)이다. 아래 표는 등록 시점의 읽기용 목록이며, 이후 상태는 Task Master에서 조회한다.

## 2. 공식 문서 적용

| 공식 근거 | 이번 적용 |
|---|---|
| [PRD 작성](https://tryhamster.com/docs/taskmaster/getting-started/quick-start/prd-quick) | 목적·기존 구조·제약·완료 조건을 `.taskmaster/docs`의 PRD에 정리 |
| [Task Structure](https://tryhamster.com/docs/taskmaster/capabilities/task-structure) | 각 작업에 설명·구현 근거·testStrategy·우선순위·선행 작업·하위 단계 지정 |
| [MCP Tools](https://tryhamster.com/docs/taskmaster/capabilities/mcp), [공식 add_task 구현](https://github.com/eyaltoledano/claude-task-master/blob/main/mcp-server/src/tools/add-task.js) | `add_task`의 명시 필드와 `add_subtask`로 등록하고 `get_tasks/get_task/next_task`로 재조회 |
| [Dependencies](https://tryhamster.com/docs/taskmaster/task-workflow/dependencies) | 실제 선행 관계만 지정하고 누락 참조·순환을 검사; 완료 전 후속 실행 방지 |
| [CLI 명령](https://tryhamster.com/docs/taskmaster/capabilities/cli-root-commands) | 현재 MCP 목록에 없는 의존성 검증만 설치된 공식 CLI `validate-dependencies`로 수행 |

코드 감사로 요구사항이 이미 확정돼 있어 자동 재해석으로 범위를 바꾸지 않도록 명시 필드 등록을 선택했다. `parse_prd`, AI 복잡도 분석, AI 하위 작업 생성은 실행하지 않았다. 아래 분해는 **수동 기술 판단**이다. 초기 설정 파일의 모델 기본값은 AI 실행을 검증했다는 의미가 아니다. 작업 등록·조회는 별도 모델 API 호출 없이 완료했으며, 상태 변경은 실제 구현 착수 때 수행한다.

## 3. 상위 작업과 의존관계

| ID | 감사 항목 | 작업 | 우선순위 | 선행 ID | 하위 수 |
|---|---|---|---|---|---|
| 1 | U01 | 온도 fact의 불확실 쓰기를 같은 ID로 복구 | high | 없음 | 4 |
| 2 | U02 | 온도 fact 목적지와 설정 세대 전환 | high | 1 | 4 |
| 3 | U03 | 필수 CSV sidecar 상태와 복구 연결 | high | 없음 | 3 |
| 4 | U07 | 이미지 초기 reader와 owner 교체 불확실성 검증 | high | 없음 | 3 |
| 5 | U07 | spool append와 완료 삭제의 파일 교체 경쟁 검증 | high | 1 | 3 |
| 6 | U07 | 시작 취소와 비-poll 잔여 producer 수명 검증 | high | 2, 4 | 3 |
| 7 | U05 | 남은 메모리 비용과 접수 전 지연 계측 | high | 2, 3, 4, 5 | 4 |
| 8 | U04 | 세 저장 경로의 생산부터 종료까지 독립 대조 | high | 1, 2, 3, 4, 5, 6, 7 | 6 |
| 9 | U06 | 공개 저장 계약과 화면·관측 참조 연결 | high | 8 | 5 |
| 10 | U08 | 17개 r4 명세의 증거 대응과 누락 검사 | medium | 6, 7, 8, 9 | 3 |
| 11 | U08 | 최종 전체 검사와 새 설치본 검증 | medium | 10 | 4 |
| 12 | U09 | 검증한 작업 브랜치를 master에 통합 | medium | 11 | 3 |

권장 순서는 **1→2→3→4→5→6→7→8→9→10→11→12**다. 의존성이 없는 1·3·4도 같은 코드/owner 상태를 다룰 수 있으므로 병렬로 실행하지 않는다. 하위 단계는 부모 안에서 앞 단계에 의존한다. 예를 들어 `2.2`의 의존성 `[1]`은 부모 2의 `2.1`을 가리킨다.

| 분해 판단 | 이유와 경계 |
|---|---|
| 1–3: 높은 위험 | 이미 확인한 저장 불확실성·세대 전환·필수 파일 상태를 서로 다른 회귀 행동으로 분리 |
| 4–6: 경계 검증 우선 | 결함 확정 전 실제 reader/owner/task로 재현하고, 실패할 때만 수정 |
| 7–9: 높은 연결 복잡도 | 메모리·접수 지연, 세 저장 경로의 독립 대조, 공개 계약/화면을 선후 관계로 연결 |
| 10–12: 최종 완료 관문 | 기존 증거 재사용→최종 소스 검사/설치본→통합; medium은 생략 가능하다는 의미가 아님 |

## 4. 하위 단계와 완료 조건

모든 단계의 정확한 코드 참조와 상위 testStrategy는 Task Master `get_task`에 있다. 아래 조건을 실제 결과로 충족하기 전에는 done으로 바꾸지 않는다.

| ID | 수행할 행동 | 확인할 완료 조건 |
|---|---|---|
| 1.1 | 닫기 오류 뒤 같은 관측의 중복 append 방지 | audit:1,audit:1,audit:2가 재현되는 RED와 수정 뒤 audit:1,audit:2만 남는 GREEN, 실패 이력 보존. |
| 1.2 | 부분 write·flush 실패의 고정 행 복구 | partial write/flush 오류에서 설명 없는 누락·중복0; 불확실한 tail은 원본 보존 및 정상 종료 차단. |
| 1.3 | 같은 ID 다른 내용 충돌을 명시적으로 거절 | 같은 ID·같은 내용은 중복쓰기0, 같은 ID·다른 내용은 명시적 충돌이며 파일 원문 불변. |
| 1.4 | 재시작·스풀 복구와 종료 근거를 일치 | 재시작 전후 ID집합/고정 행·미복구 원본/실패 이력·종료 상태를 실제 파일로 대조. |
| 2.1 | 저장 ON의 A→B 변경을 새 접수에 적용 | 변경 이전 A행과 이후 B행이 각 목적지에만 존재. 새 접수를 영구 거절해 시험을 우회하지 않는다. |
| 2.2 | 이전 pending과 off→on 전환의 계약 보존 | A 실패·B활성·off→on에서도 ID/경로불변, 이전 pending의 DISABLED 소급처리0. |
| 2.3 | 세대별 가용성과 합산 예약 연결 | A blocked/B available을 구분하고 이전 pending 포함 예산초과 거절. owner 수 무한증가0. |
| 2.4 | 여러 세대의 drain·manifest 마감 검증 | 전환+종료 경쟁에서 이전 owner가 남거나 불확실하면 정상 완료 금지; 모두 마감되면 실제 ID대조 일치. |
| 3.1 | sidecar 쓰기 실패를 required 상태로 게시 | CSV본체정상/metadata write 실패 시 required unavailable; 비필수 legacy는 계약대로 유지. |
| 3.2 | 유입 없는 sidecar 검사와 복구 연결 | 새 기록/UI 없이 blocked→회복 갱신, 잘못된 파일/세대의 probe성공 차용0, 과거실패 보존. |
| 3.3 | sidecar와 종료 validator의 동일 근거 검증 | 세대/날짜 전환, metadata누락·손상·교체를 최종 검사에서 거절하고 보존된 파일내용 대조. |
| 4.1 | 이미지 초기 reader의 파일 교체 경계 검증 | 다른파일로 바뀐 초기화를 정상으로 채택하지 않음. 기존 transient read/시도 사이 교체 시험 재사용. |
| 4.2 | 이미지 초기 reader 닫기 불확실성 검증 | close불확실 시 원본/자원 근거 보존·자동 정상전환 차단. 정상인 경계는 근거로 종료. |
| 4.3 | 이미지 owner 교체 중 이전 정리 실패 검증 | 이전 close실패와 목적지전환에서 이전 근거 유실0·잘못된 새 available0·중복 owner0. 기존 정상교체 시험 유지. |
| 5.1 | spool append 직전 파일 교체 검증 | 교체된 다른파일 변경0, 원래pending/ID/uncertain 유지. 실패가 확인된 경우만 최소수정. |
| 5.2 | spool unlink 직전 파일 교체 검증 | 다른파일 삭제0, 미해결 근거보존, 데이터 이미저장 시 중복append0. |
| 5.3 | spool 삭제 실패 재시도와 잔량 일치 | 원본재사용, 중복0, 미확정 삭제/임의새segment 우회0, 종료 잔량/파일존재 사실 일치. |
| 6.1 | journal 초기화 도중 시작 취소 검증 | 취소 후 중복 owner/누출0, 남은 작업은 명시적 pending, 다음 시작이 상태를 지우지 않음. |
| 6.2 | 비-poll producer만 남은 재시작 검증 | 새 실행으로 조용히 재사용/종료근거초기화0; 기존 pending poll/monitor 거절 회귀 유지. |
| 6.3 | 실제 owner로 부분 시작 오류 마감 검증 | 실제 thread/task/파일 상태와 shutdown결과 일치, 예외가 이전 complete snapshot에 가려지지 않음. |
| 7.1 | 온도 fact 읽기 scratch 예약 보완 | 한도경계에서 초과할당/미설명거절0, 초기화/복구·기존 ID보존. |
| 7.2 | sidecar와 임시 metadata 사본 비용 반영 | 큰 metadata와 반복실패에서 workspace예산 유지, 공유참조 중복청구0, 정상수집 유지. |
| 7.3 | 이력 인덱스·Python 객체 비용 별도 계측 | payload와 RSS/객체비용 구분표, 측정방법·입력규모·peak·제한 보존. 근거없는 새 인덱스 상한 금지. |
| 7.4 | 접수 전 직렬화·잠금 지연과 수집 연속성 확인 | 접수 전/후 latency 분리·0.5초/기본3초 poll·1초증거flush 위상에서 기존 예정시각이 밀리지 않고 온도수신 유지. |
| 8.1 | 온도 생산 경계와 제외·거절 ID 대조 | 첫/중간/마지막 거절도 생산=제외+접수+최종거절로 설명. 저장된 min/max만으로 기대범위 생성금지. |
| 8.2 | 이미지 생산·정책 제외·거절 대조 | 같은hash 별도취득 보존, 정책별제외설명, 재시도를 새취득으로 중복계수0. |
| 8.3 | required 출력별 상태와 evidence pending 연결 | v1성공/v2실패·JPEG성공/fact실패·data성공/trace실패가 전체success가 아니며 재쓰기중복0. |
| 8.4 | 독립 validator에서 실제 파일·ID·내용 대조 | JPEG만있음/fact만있음/누락·중복·손상·같은ID다른내용·세대불일치 검출; 입력파일hash불변. |
| 8.5 | 종료 경계·drain·세대별 manifest 대조 | enqueue/종료경쟁·이전세대pending·실패이력·잔량을보존, 미종료/미확정을clean으로승격0. |
| 8.6 | 추적 한도·legacy·증거 부족의 정직한 판정 | 집계유지+상세INCOMPLETE, legacy/비활성/누락은unknown/NOT_EVALUATED, 실제오류는FAIL. 예전증거재작성0. |
| 9.1 | 설정·build·도구 식별과 공개 계약 정의 | 비밀/원본센서URL노출0, build/설정출처·도구hash결합, missing필드를성공으로채우지않음. |
| 9.2 | 현재 가용성·복구·과거 무결성 API/소비부 연결 | unknown/blocked/available과과거failure독립, cache200/pressure503·미발송/발송구분, IC02복원/실패분류일치. |
| 9.3 | 화면에서 freshness와 저장 실패 구분 | 최신값+저장실패 조합 표시, stale값을새관측으로표시0, 실제effect timer/URL수명 회귀유지. |
| 9.4 | 새 관측과 반복 참조의 10대10 계약 검증 | 같은값서로다른poll10=관측10; 같은poll참조10=관측1/참조10; API재조회관측시각갱신0. |
| 9.5 | 진단 참고값과 운영 budget의 호환 판정 | budget없음·flags off·build불명·계약불일치=NOT_EVALUATED/unknown; HTTP오류·저장거절·파일불일치는실패 유지. |
| 10.1 | 17개 명세의 기대 결과별 증거 대응표 작성 | 17ID와R/RR/FR/IC별 누락이 드러나며 작은시험통과를전체PASS로확대0. |
| 10.2 | 미충족 경계만 하나씩 보완 | 전체17명세충족또는명시적미완료, RR-T04/FR-T04동일fixture중복집계0. 미해결핵심은done금지. |
| 10.3 | 계약·상태 전파·민감정보 최종 검토 | API/화면/validator상태일치, 비밀노출0, 원문/기존FAIL/INCOMPLETE보존, 후속검사대상확정. |
| 11.1 | 최종 소스의 전체 health 실행 | 모든 health 구성 exit0·전체로그·소스hash, F01포함/skip이유확인. 이전1226통과만으로대체금지. |
| 11.2 | 변경 검증 도구의 독립 검사 실행 | 대상누락0·명령/exit/로그기록, 실패/건너뜀의진짜이유와미완료표시. |
| 11.3 | 최종 프런트·backend·NSIS 산출물 생성과 검산 | bundle/installer SHA256·buildcommit·버전연결, portable/ZIP/NSIS구분, 기존운영설치본보존. |
| 11.4 | 격리 설치·기동·정상 종료 및 데이터 보존 검증 | 실행본신원·데이터보존·정상종료·미저장잔량0·결과hash검산. 새생성본/서버적용범위구분. |
| 12.1 | master 통합 전 변경과 승인 범위 검토 | 필수미완료0, 원본/보호stash/기존태그·운영installer보존, 통합대상정확. |
| 12.2 | master 통합과 영향 검사 | 최종tree검증, 코드변경있으면영향검사/빌드근거갱신, 단순merge성공을QA통과로표시0. |
| 12.3 | 원격 반영과 최종 완료 기록 | remotehead/commit·검사·installer결합, 필수task실제완료확인. 서버배포/운영승격과구분. |

## 5. 실행과 완료 기록

1. `next_task`로 선행 조건이 충족된 작업을 조회한다. 등록 당시 조회 결과는 작업 **1**, 첫 행동은 **1.1 닫기 오류 뒤 중복 append 재현·수정**이었다. 재개할 때는 현재 Task Master 상태를 사용하며 완료한 1.1부터 다시 시작하지 않는다.
2. `get_task`로 부모와 해당 하위 단계의 근거·완료 조건을 읽고 현재 소스가 기준과 달라졌는지 확인한다.
3. 시작할 하위 단계와 부모만 `in-progress`로 바꾼다. 한 실패 행동을 기존 시험에 고정하고 최소 수정 후 관련 회귀를 실행한다. U07은 먼저 정상/비정상을 판정하며 정상인 코드는 억지로 변경하지 않는다.
4. 아래 형식으로 실제 결과를 검증 기록에 남긴다. AI 설정이 없는 상태에서 `update_subtask(prompt)` 등 AI 호출을 무작정 실행하지 않는다. 현재 MCP에는 비AI 상위 내용 수정 도구가 없으므로 필요한 설명 갱신은 공식 파일 구조에 맞춰 검토한 뒤 반영하고 재조회한다.
5. 하위 단계 완료 증거를 확인한 뒤 해당 상태를 done으로 바꾼다. 모든 하위 단계와 부모 testStrategy를 충족한 뒤에만 부모를 done으로 바꾼다.

공식 도구는 부모를 done으로 바꾸면 하위 단계도 완료 처리할 수 있고, cancelled도 후속 의존성을 충족시킨다. 따라서 **부모 일괄 완료 또는 cancelled로 필수 요구사항을 건너뛰지 않는다.** 실패한 검증은 blocked/review 등 실제 상태와 미충족 조건으로 기록한다.

MCP 조회 예:

```json
{
  "projectRoot": "C:/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next",
  "tag": "master",
  "id": "1.1"
}
```

위 인수로 `get_task`를 호출한다. 실제 착수 때만 같은 인수에 `status: "in-progress"`를 추가하여 `set_task_status`를 호출한다. 이번 계획 작성에서는 상태 변경을 하지 않았다.

기록 예:

```text
Task: 1.1 / 대응 명세: RV02, RV05
Source commit + dirty diff identity:
RED command / exit / complete log:
GREEN + related regression command / exit / complete log:
Expected vs actual IDs / bytes / terminal state:
Preserved evidence / known limitations:
Completion decision:
```

## 6. 최종 검증과 범위

- 최종 소스의 `npm run health`를 실행한다. 현재 package.json에는 의존성·Electron·프런트 typecheck/lint/test·backend lint/typecheck/test·QA 자체 검사가 연결돼 있다.
- 변경된 검증 도구의 별도 시험은 실제 파일과 기존 실행 절차를 읽고 명령을 확정한다. 존재하지 않는 일반 명령을 임의로 추가하지 않는다.
- `scripts/deploy.ps1`의 프런트/PyInstaller 산출물과 `npm run dist`의 NSIS 설치본을 구분하고 동일 소스·bundle/installer SHA256에 연결한다. 격리 설치·기동·정상 종료·원본 보존을 확인한다.
- 이미 확보한 F01 fixture와 기존 1,226개 backend 통과·0 skip 기록은 재사용 가능한 기준이다. 신규 수정의 최종 통과나 현재 전체 health 통과로 확대하지 않는다.
- 기존 운영 설치본·검증 원본·보호 stash를 보존한다. 서버 설치·운영 승격·장비 설정 변경·관행적 전체 백업·120분 현장 시험 반복은 이 계획의 자동 후속 작업이 아니다.
- Low Signal 물리 시험, 과거 손상 자료 전면 복구, 서명 인증서 마련, 이미 완료한 동시 화면 관찰을 새 미완료로 추가하지 않는다.

## 7. 계획 자체의 검증

- MCP 재조회: 상위 12개, 하위 45개, 모두 pending.
- 공식 CLI `task-master validate-dependencies --file .taskmaster/tasks/tasks.json --tag master`: exit 0, 55개 명시 의존관계 유효.
- `next_task`: 작업 1 선택; 구현을 시작하거나 완료 처리하지 않음.
- 감사 항목 대응·중복 ID·필수 필드·하위 순서·MCP/파일 일치·문서 링크는 [검증 기록](../../../.taskmaster/reports/remaining-plan-validation.json)에 기록한다.
- 초기화 도구가 추가한 불필요한 Cursor 예제/규칙과 API key 예시 파일은 생성 시각·정확한 파일 목록을 확인해 제거했고, 기존 `.gitignore`는 원상 복원했다. 제품 코드와 기존 운영 설정은 변경하지 않았다.

