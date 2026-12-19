# 필수 출력 인계 검증

U04 8.3의 온도·이미지 필수 출력 모델과 관련 산술 증명을 다시 확인할 때 사용하는 안내다.
현재 완료·미완료 판정, 실제 소스/도구 hash·명령·종료 코드·원시 로그는
[수행 기록](../docs/04-report/http-persistence-taskmaster-progress-20261028.report.md)에 둔다.
모델의 소스 좌표와 가정은 각 모델 헤더, 의도적 오류 목록은 각 `.mutations` 파일을 따른다.
여기서 모델 검사·산술 증명·실제 Python 시험의 범위를 구분한다.

이미지 원장 압축(작업 17.6) 검증은 다음 두 모델을 사용한다.

| 대상 | 확인하는 속성 | 경계와 한계 |
|---|---|---|
| [ImageArchivePublication](ImageArchivePublication.tla) · [행렬](ImageArchivePublication.matrix) | 확인된 봉인 part와 품질 검토, 압축·복원 검증을 게시 경계에서 유지하며, 중단·중복 실행·사본 조회 중 원본과 논리 이력을 보존한다. | 1개 대표 part 및 1–3개 worker, OS 비차단 lease 및 SQLite DELETE 저널을 가정한다. 실제 압축 바이트, 저장 타이밍 및 전원 차단 내구성은 별도 시험한다. |
| [ImageArchiveRetirement](ImageArchiveRetirement.tla) · [행렬](ImageArchiveRetirement.matrix) | 원본 처분 전에 승인과 pending 증빙을 기록하며 확인된 압축본만 기존 논리 이력으로 판정한다. 중단 복구는 새 삭제 없이 원본 보존 또는 압축 확인으로 정리한다. | 1개 대표 part, 1회 처분·복구·live 요청과 제한된 read lease, Windows handle 기반 처분을 가정한다. 실제 반복 강제 종료·파일 변조·성능은 구현 시험에서 검증한다. |

## 검증 대상과 범위

| 대상 | 확인하는 속성 | 경계와 한계 |
|---|---|---|
| [ImageIntervalReceiptDeadline](ImageIntervalReceiptDeadline.tla) · [행렬](ImageIntervalReceiptDeadline.matrix) | 기존 저장 제외 범위의 예정 마감을 유지하고, 미결 취득 또는 정상 출력 준비만으로 조기 확정하지 않으며, 원래 frame의 내구 확인 뒤에만 증거를 인정한다. | staged head 하나, 후속 취득 하나, 두 출력 sink, 한 번의 trace 재시도 또는 수동 복구. 실제 Windows 동기화·시각·후속 frame·전체 저장 결과는 구현 시험으로 확인한다. |
| [GracefulShutdownRetry](GracefulShutdownRetry.tla) · [행렬](GracefulShutdownRetry.matrix) | 같은 소유 세대에 요청을 재전송하며, 응답 유실과 대기 중 마감 기한에서 강제 종료를 금지하고, 동시에 하나의 정상 마감만 실행되며 실제 무신호 exit0인 close만 성공으로 확인한다. | 하나의 종료 시도·자식·리스너와 실제 재시도 한도(시간 초과3회·접속 거절30회)를 포함한다. 지연 전달은 제한된 상태로 모델링하며 타이머의 실제 시간, 세대 헤더를 생략한 별도 클라이언트, 예외로 끝난 서버 작업 및 운영 파일 내용의 검증은 별도다. |
| [TemperatureOutputHandover](TemperatureOutputHandover.tla) · [행렬](TemperatureOutputHandover.matrix) | 원래 온도 관측과 owner의 필수 출력 의무가 유지되고, 데이터/복구/증거 전달이 중복되거나 미완료 상태가 정상 종료로 바뀌지 않는지 확인한다. 호출 반환과 drain의 진행도 검사한다. | 행렬의 0–5개 관측·1–3개 source, 작은 용량 경계와 Queue256/Receipt2000/Segment1000 조건을 유지한다. 유한 입력·지정 fairness·일시적 I/O 회복 등 헤더의 가정이 적용된다. 영구 증거 거절은 미완료 반환으로 관리한다. CSV/JSON/해시 구현·실제 파일 동일성·실제 시간 상한은 별도다. |
| [ImageOutputHandover](ImageOutputHandover.tla) · [행렬](ImageOutputHandover.matrix) | 한 번의 원래 취득이 JPEG/fact 두 의무를 유지하며, 부분 성공·재시도·source 교체·게시 실패·종료에서도 본문과 결과의 소유권을 보존하는지 확인한다. | 0–5개 취득·최대3개 논리 source 구간·물리 native worker1개와 초기 warm box를 모델링한다.128 task/2000 receipt 경계는 명시한 opaque prefix 투영이다. 실제128개 본문을 모두 열거한 검사나 실제 JPEG/파일시스템 증명으로 확대하지 않는다. |
| [ImageGenerationCloseout](ImageGenerationCloseout.tla) · [행렬](ImageGenerationCloseout.matrix) | 이미지 저장 작업이 끝나야 최종 기록을 준비하며, 준비한 기록의 종료 시도·저장 위치·파일 버전이 다시 확인된 경우에만 게시하는지 검사한다. 대기 작업과 준비한 마감 기록이 언젠가 처리되는지도 확인한다. | 저장 위치 1–2개·저장 0–3건·종료 시도 최대 2회·외부 파일 교체 최대 1회다. 저장과 마감 I/O가 끝난다는 가정이 있으며 실제 파일시스템 동작과 저장 오류는 native 시험에서 별도로 확인한다. |
| [CsvRetryFileExtent](CsvRetryFileExtent.tla) · [행렬](CsvRetryFileExtent.matrix) | 재시도 전 행이 없으면 새 파일 범위에 연결하고, 이미 존재하면 기존 범위를 유지한다. 행 중복과 범위 밖 증거를 금지하고 파일 동일성·행 바이트가 불확실한 경우 발행하지 않는다. | 하나의 작성기, 하나의 원래 행과 두 파일 핸들을 사용한다. 원래 쓰기 실패 뒤 재시도 중 다시 I/O 오류가 발생하지 않는 조건이다. 실제 파일 대조, 시간 판정과 종료 메타데이터는 RV06 격리 시험에서 확인한다. |
| [CsvRetryFileAnchor](CsvRetryFileAnchor.tla) · [행렬](CsvRetryFileAnchor.matrix) | 대기 행의 저장 목적지를 유지하며 원래 파일을 다시 연다. 설정·날짜 전환은 기존 행이 마감된 뒤 새 파일로 넘어가고, 미처리 행이 없는 작성기의 파일명은 새 작업에 승계하지 않는다. | 작성기 한 개, 두 출력, 출력별 대기 행 한 개와 복구 가능한 쓰기 오류 한 번을 모델링한다. RV01의 반복 쓰기 장애, 대기 예산, 온도 수집은 실제 격리 시험에서 별도로 확인한다. |
| [CsvDestinationProbeFairness](CsvDestinationProbeFairness.tla) · [행렬](CsvDestinationProbeFairness.matrix) | 점검 기한이 된 경로에 차례를 주고, 이전 파일의 반복 재개가 새 경로의 점검을 막지 않는지 확인한다. 경로 점검 성공 뒤에도 미복구 저장 오류를 유지한다. | 직렬 작성기 한 개와 고정 경로 1–3개를 사용한다. 시간의 동률 없이 완료 순서가 진행된다는 가정이며, 실제 파일별 차단과 설정·날짜 전환은 RR-T02에서 대조했다. |
| [ImageOutputHashCapacity](../lean/Model/ImageOutputHashCapacity.lean) | `2*T+H`가 기존 retained 한도 `R≤2*T`와 남은 hash scratch `H-B`를 포함하는지 증명한다. `T=0`도 포함한다. | `H=204828`, `R≤2*T`, `B≤H`라는 명시된 조건의 비음수 임의 정밀도 정수 산술이다. Python의 잘못된 형식/음수 입력 거절·실제 예약/대여·객체 overhead·RSS는 native 시험과 관찰로 확인한다. |
| [ReceiptHistoryProjection](../lean/Model/ReceiptHistoryProjection.lean) | 게시/ACK 이력의 표현을 독립적인 미처리 순서와 sticky 검증으로 바꾸었을 때, 이전의 올바른 상태와 최초 안전성 위반을 보존하는지 증명한다. | 일반 원소 형식의 유한 list와 임의 길이를 다룬다. 이전 표현 관계가 성립한다는 가정이 필요하다. 이미 잘못된 상태 이후 전체 동등성·시간 속성·Python 구현 전체의 동등성은 증명하지 않는다. |
| [TemperaturePropertyCoverage](../lean/Model/TemperaturePropertyCoverage.lean) | 검증 도구의 `covers_all_properties`가 두 원래 조건을 한 번씩 포함할 때만 수락하고, 같은 Spec의 두 의무를 따로 확인하는 논리가 conjunction을 보존함을 증명한다. | 임의 길이 `List String`의 닫힌 증명과0–4길이121입력·12철자 경계의 native 대조다. 동일한 행동 영역·Spec·fairness를 가정한다. 실제 cfg 생성·TLC 완료·자원/receipt/소스/커밋 결합과 제품 전체는 별도다. |
| [TableauKeyCoherence](../lean/Model/TableauKeyCoherence.lean) · [선언 동결](../lean/Model/TableauKeyCoherence.statements) | 유효 payload 수정 이력이32비트 두 word의 FP를 보존하고, 실제 기록 시작점/Arena에 연결된 directory key가 store·live flush·단일 binding 복사 후에도 일치함을 증명한다. | 단일 graph owner·성공한 완전 IO·유효 인덱스·fresh 또는 같은 FP의 기존 record라는 가정이다.27개 명시 정리/141개 선언·9/9변이·native prefix4입력을 확인했다. 실제 전체 probe/fold·임의 offset의 시작점 판정·weak-reference/IO 자체·전체 TLC 또는 최소 RAM의 증명이 아니다. [원문과 정확한 범위](../docs/04-report/verification-index-gates-20261118.report.md)를 따른다. |
| [TableauRelocation](TableauRelocation.tla) · [행렬](TableauRelocation.matrix) | 새 directory를 먼저 게시하고 old 슬롯을 오름차순으로 첫 빈 칸에 key→offset 순으로 복사할 때 prefix·count·배치·live writeback·성공 후 retire가 유지되는지 확인한다. | 슬롯1/2/3/5·자료0–5개의 large 분기 추상화다. 단일 owner·같은 Arena의 유효 start·FP 일치·성공 IO·실패 후 재사용 금지가 필요하다. 실제 >4095 분기 선택·임의 크기·torn write·crash durability·cold read와 전체 RAM은 증명하지 않는다. 실제 native fixture와 원래 Temperature 전체 검사는 별도다. 실행·판독 명령은 [검증 기록](../docs/04-report/verification-index-gates-20261118.report.md)의 해당 항목을 따른다. |

TLC는 행렬의 유한 크기에서 모델에 적힌 순서를 탐색한다. 상태 수는 실제 운영 실행 횟수가 아니다.
Lean은 명시한 가정 아래 정리를 증명한다. 두 결과 모두 수동 모델과 실제 소스의 대응 검토 및
native 회귀/실제 파일 대조와 함께 사용한다. 의도적 오류를 심은 복사본에서 검사기가 위반을
탐지하는지도 확인하며, 기존 실패·timeout·미완료 기록을 보존한다.

## 실행 전 확인

1. [프로젝트 지침](../AGENTS.md)의 형식 검증 위험 평가·원본 보존·병렬 실행 제한을 적용한다.
2. 원래 `.tla`/`.matrix`/`.mutations`와 Lean 정의/정리 선언의 hash를 동결한다. 검사 통과를 위해 조건이나 속성을 줄이지 않는다.
3. Java·TLC·Lean과 `<skill-dir>`의 실제 설치 위치 및 pin을 확인한다. 설치 여부를 추정하지 않는다.
4. 각 명령의 유한 시간·worker·heap·메모리 여유·디스크/로그 한도와 종료/회수 경로를 실행 전에 정한다.
5. 같은 제품·모델 입력에 영향을 주는 작업을 겹쳐 실행하지 않는다. 이미 실행 중이면 같은 PID/명령/세션을 먼저 확인한다.

기본 `tlc-matrix.sh`는 행렬의 주석에 쓴 예산을 자동 적용하지 않는다. helper 자체의 기본 heap과
시간 속성 검사 시점도 이번 별도 자원 감시 실행의 설정과 구분해야 한다. 특히 큰 온도 조건에는
수행 기록에 결합된 전체 원래 cfg·16불변식·2시간 속성·FP/seed·실제 argv·자원 감시를 적용한다.
현재 확인된 TLC checkpoint 재개의 시간 속성 경로 손실은 수행 기록에 남겼다. 재개 결과는
시간 속성 완료 근거에서 제외하고 새 빈 metadir의 초기 상태 검사 결과를 사용한다.

## 재검사 명령 예시

Linux/WSL Bash 예시다. `<skill-dir>`와 두 절대경로를 실제 환경으로 바꾸고, 필요한 자원 한도를
검토한 뒤 실행한다. 아래 120초 `direct1` 명령은 작은 조건의 smoke 검사다. 전체 행렬 완료 판정에는
원래 모든 `run`·`reach`와 변이/시간 속성 오류 검출 결과가 필요하다. 기록된 대형 조건의 별도
실행과 소스/원본 사후 검산도 완료 목록에서 빠뜨리지 않는다.

```bash
SFL_FORMAL_SKILL='<skill-dir>'
SFL_REPO='/absolute/path/to/v2_next'
SFL_JAVA='/absolute/path/to/jdk/bin/java'

# 실제 준비 명령의 exit0 및 READY를 확인한다.
JAVA="$SFL_JAVA" timeout --kill-after=20s 120s bash "$SFL_FORMAL_SKILL/scripts/setup.sh" tla

# 선택한 작은 조건만 확인한다. 전체 행렬 통과 수로 합산하지 않는다.
JAVA="$SFL_JAVA" TLC_WORKERS=4 timeout --kill-after=20s 120s \
  bash "$SFL_FORMAL_SKILL/scripts/tlc-matrix.sh" "$SFL_REPO/tla/TemperatureOutputHandover.matrix" direct1

# 같은 Lake 프로젝트의 전체 소유 파일·미완성 증명·추가 axiom을 검사한다.
timeout --kill-after=20s 600s \
  bash "$SFL_FORMAL_SKILL/scripts/lean-check.sh" "$SFL_REPO/lean"

# 원래 변이 목록의 모든 항목과 속성 coverage를 확인한다.
timeout --kill-after=20s 900s \
  python3 "$SFL_FORMAL_SKILL/scripts/mutate.py" "$SFL_REPO/lean/Model/ImageOutputHashCapacity.mutations"
timeout --kill-after=20s 900s \
  python3 "$SFL_FORMAL_SKILL/scripts/mutate.py" "$SFL_REPO/lean/Model/ReceiptHistoryProjection.mutations"
timeout --kill-after=20s 600s \
  python3 "$SFL_FORMAL_SKILL/scripts/mutate.py" "$SFL_REPO/lean/Model/TemperaturePropertyCoverage.mutations"

# key/record-start binding component의 고정된 한정 검사
timeout --kill-after=5s 120s \
  bash "$SFL_FORMAL_SKILL/scripts/lean-check.sh" "$SFL_REPO/lean" Model/TableauKeyCoherence.lean
timeout --kill-after=5s 120s \
  python3 "$SFL_FORMAL_SKILL/scripts/mutate.py" "$SFL_REPO/lean/Model/TableauKeyCoherence.mutations"
```

각 실제 실행은 명령·입력 hash·환경·전체 로그·실제 종료 코드와 한도를 남긴다. `READY`는 도구 준비,
smoke 통과는 해당 작은 조건, `SUMMARY`는 그 명령이 실제 다룬 구성에만 적용한다.
timeout/OOM/도구 오류/관찰 누락은 `NOT VERIFIED`로 기록하며, 부분 상태 수나 로그의 중간 진행만으로
완료를 판정하지 않는다. 현재 미완료 항목은 [미완료 목록](../docs/04-report/http-persistence-integrity-remaining-20261028.report.md)을 따른다.
