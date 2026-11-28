# 검증기 인덱스의 개선 소스 보존

이 디렉터리는 Q2에서 실제 컴파일·검사한 **동일 바이트의 Java 소스10개**를 이후 커밋에 포함할 수 있도록 보존한다. Smart Factory 제품의 실행 코드가 아니라 TLC 검증기의 실험용 overlay다. 후보는 아직 미채택이며 전체 모델 완료·최소 RAM·U04/8.3 완료를 뜻하지 않는다.

기존 `../index-storage`와 실행 중인 바탕화면 소스·19class·원래 모델/설정은 변경하지 않았다. 현재 전체 검증도 바탕화면의 고정된 class를 계속 사용한다. 이 경로에서 새 컴파일이나 Java 실행을 하지 않았다.

## 원본과의 연결

- [source-pins.json](source-pins.json): Q2의 원래 절대경로/SHA256→이 저장소 상대경로→Git blob OID 대응.
- [.gitattributes](.gitattributes): 이 새 디렉터리에만 text/filter 변환을 끄며 기존 상위 설정은 변경하지 않는다. 소스10개에서 raw와Git 적용 후의 blob OID가 같음을 실제 확인했다. 객체 저장·index 추가·커밋은 하지 않았다.
- [NOTICE](NOTICE): 원래 adapted TLC3클래스의 upstream revision·저작권과MIT 전문을 동일 바이트로 보존했다.
- [실제 원래 compile 명령](provenance/compiler-overlay.command.json), [extras](provenance/compiler-extras.command.json), [baseline](provenance/compiler-baseline.command.json)은 Q2 compile reader가 검산한 원문 복사다. 기록의 과거 경로를 이 경로로 고쳐 쓰지 않았다.

신뢰 원천은 `IDXREHASH_OWNER_20261119_4d928b6f/plan.json`의 최종 input pins다. 처음 준비 기록이나 파일명만으로 동일성을 판단하지 않았다.

| 원래 근거 | SHA256 |
|---|---|
| Q2 plan | `ce6c150d23654316d4883fb5f2fb24f632a43a5ee7ad103f0579d9e66c3fc492` |
| 실제 compile 판독 | `e172b6e51f9737cb38fc08ae69013d66123b8f6d14384892ec0c11a56036a70d` |
| 실제14조건 판독 | `f29a34ec5029672d01ffe7f5a118f686c0052d702816aa6a6cbe85c6be85eb49` |
| 이번 동일 바이트 보존 | `C:\Users\user\Desktop\SmartFactory\JAVASRC_20261119_31b7e736\verification.json` / `380f9b2b2bf20bde575777814cb425d06bb72bb4a7b693c4704d1ed796de048f` |

기존9소스와 비교하면5개는 동일하고4개가 다르다. 다른 파일은 `NativeAliasVectorProbe.java`, `TableauNodePtrTable.java`, `TableauRecordStorage.java`, `TableauStorageProbe.java`다. 별도 `probes/LargeRehashProbe.java`는 Q2에서 사용한3,145,727 key 확장 fixture다. 소스/라이선스·컴파일 명령만 보존했으며 exe/JAR/class나대용량 raw를 복제하지 않았다.

## 개선 범위와 제약

큰 tableau directory 확장 때 cold record 본문을 매번 복원하지 않고 키/offset을 재배치한다. 현재 nonnull로 관찰한 live 배열의 write-back·같은 Arena·물리 슬롯 순서·첫 빈 슬롯·게시/retire 순서는 유지한다. `TableauKeyCoherence`와 `TableauRelocation`의 가정/범위, 실제 native 경계와원래 작은 조건의 근거는 [검증 보고서](../../../docs/04-report/verification-index-gates-20261118.report.md)를 따른다.

64MiB page payload와8채널·hot/weak alias bound는 전체 JVM RAM 제한이나일정한 디스크 사용을 뜻하지 않는다. 기존 IO74/OOM3/metadata78·소유 프로세스·시간/디스크/3GiB host floor를 유지한다. 오류 후 table 재사용, torn write·fsync/crash durability, 임의 third-party 배열 쓰기나전체 Python 구현을 증명하지 않는다.

Q2 준비·프로브에 사용한 프로세스 상한은8GiB였다. 현재 R3 전체 실행은 동일한19class를 사용하면서 RSS와 private commit 각각의 상한을5.5GiB로 제한한다. 원래 모델·속성·공정성·시간 예산과3GiB host floor는 유지한다. 이는 실행 허용 상한이며 실측 최소 요구 RAM이나 전체 검사 완료를 뜻하지 않는다. 현재 계약·실행 상태·남은 검증은 [검증 보고서](../../../docs/04-report/verification-index-gates-20261118.report.md)의 최신 절을 따른다.

## 재현 시 source/class 역할

원래 compile은 pinned JDK21.0.10과 TLC JAR `936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`을 사용했다. `javac *.java`로 묶으면 qualification 역할이 달라질 수 있으므로 원래 목록을 유지한다.

| 출력 역할 | Java 입력 | 원래 출력 |
|---|---|---|
| overlay | root의8개: BoundedIndexStorage, NodePtrTable, TableauNodePtrTable, TableauDiskGraph, TableauRecordStorage, IndexStorageProbe, IndexCacheVectorProbe, TableauStorageProbe | 19class |
| extras | root의NativeAliasVectorProbe + probes/LargeRehashProbe | 2class |
| baseline 비교 probe | root의TableauStorageProbe를보존된이전overlay와같은JAR에대해컴파일 | 1class |

재현에는 별도 새 `SmartFactory` 실행 폴더와입력/소스 pins를 만들고 원래 flags·class 역할·명령·소유 프로세스·guard를 보존한다. 이미 끝난 Q2 경로나현재 전체 검증 경로에 명령을 다시 보내지 않는다. 이 저장소 경로에서 만들어진 새 class는 아직 없으며, source byte 동일성과새 위치에서의 재컴파일 결과를 구분한다. 현재 shipped/direct5의 완주·Linux/source/실제commit 결합을 이 보존 작업으로 대신하지 않는다.
