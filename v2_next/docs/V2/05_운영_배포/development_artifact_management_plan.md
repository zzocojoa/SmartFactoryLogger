# 개발 산출물 관리

## 저장 위치

관리형 실행은 Windows 사용자 로컬 앱 데이터의 SmartFactoryWork 아래에 결과를 남긴다.
작업별 경로를 분리하려면 현재 셸에서만 SFL_WORK_ROOT에 전용 절대 경로를 지정한다.
운영 설정, 인증 정보, 실제 작업 원장 및 측정 결과는 이 경로로 자동 이관하지 않는다.

## 실행과 검증

v2_next에서 다음 명령으로 관리 상태와 자동 검사를 확인한다.

~~~powershell
npm run artifacts -- status
npm run artifacts:test
npm run artifacts:plans
node scripts/artifact-local-check.cjs profile --empty-summary
~~~

- runs에는 날짜와 작업별 실행 폴더, inventory에는 사용량과 예약량, dashboard에는 실행 로그를 기록한다.
- checks는 직접 실행과 관리형 실행을 비교하는 별도 경로다. 공통 목록과 비교 사본은 runs의 용량에 포함되지 않는다.
- 예시 명령 `npm run artifacts -- run kit 100000000`의 마지막 인수는 예상 추가 공간의 바이트 수다. 패키징은 현재 커밋의 추적 파일에 수정 사항이 없을 때 실행한다.
- 진행 중 예약과 여유 공간을 함께 검사한다. 초기값은 로컬 여유 목표 400GB, 하한 300GB, 관리형 사용량 경고 60GB, 한도 100GB다. GB는 10억 바이트다.
- 사용량 검토 시 review.since와 완료·실패·거절 건수를 함께 확인한다. peakUsed는 집계한 보관량, peakBudget은 예약을 포함한 승인 시점의 최고치다. 순간 디스크 사용량은 별도로 측정한다.
- 화면 분석 성공 이력은 run.json의 ok1 배열에 시작 시각과 경과 시간(밀리초), 예약 바이트, 건너뛴 항목 수를 기록한다. 기존 이력과 함께 읽을 때 scripts/artifact-work.cjs의 readReceipt 함수를 사용한다.

### 다른 용량의 개발 PC와 2주 검토

기본 하한 300GB를 유지한다. 용량이 작은 개발 PC에서만 필요한 여유를 정해 실행 셸에
예를 들어 `$env:SFL_MIN_FREE_GB='50'`을 설정한다. 양의 정수 GB만 허용한다.
경고 기준은 하한의 4/3이며 관리형 사용량의 60GB 경고와 100GB 상한은 유지한다.
대시보드도 같은 환경에서 시작하고 표시된 하한을 확인한다. 설정 해제는
`Remove-Item Env:SFL_MIN_FREE_GB`이다. 실행 경로는 표준 출력 첫 줄, 경고는 표준 오류에 표시한다.

사용량 검토는 별도 후속 작업이다. review.since 이후 14일간 같은 하한에서
사용량 최고치, 예약 포함 최고치, 거절·실패 건수와 드라이브 여유를 비교하고 조정 여부를 결정한다.
이전 기록과 새 설정을 섞어 판단하지 않는다.

## 정리와 복구

성공한 대시보드 시험에서 생성한 미리보기 4개만 목록과 대조해 정리한다.
실패한 시험과 다른 파일이 섞인 폴더, 링크, 변경된 자료는 보존한다.
사용자가 별도로 정리한 뒤에는 활성 실행이 없는 상태에서 `npm run artifacts -- reconcile`로 집계를 맞춘다.
목록 갱신 중 비정상 종료로 usage.lock이 남으면 먼저 소유 PC와 PID를 owner 파일에서 확인한다.
해당 PC에서 쓰기 작업 및 자식 도구가 모두 종료된 경우에만
`npm run artifacts -- unlock --confirmed-no-writers`로 잠금만 해제한다.
다른 PC, 실행 중인 PID, 연결 파일, 불명확한 소유자 또는 구형 빈 잠금은 자동 해제하지 않는다.
이 경우 관리자 확인 전까지 보류한다. 잠금 해제는 예약이나 결과 파일을 지우지 않는다.
중단된 예약은 소유 프로세스와 자식 도구의 쓰기가 모두 끝난 것을 확인한 경우에만
`npm run artifacts -- recover 실행ID --confirmed-no-writers`로 실패 기록을 남기고 해제한다.

검증 자료와 개별 환경 정보는 로컬에서 관리한다. 공유할 검사는 합성 자료로 재현한다.
