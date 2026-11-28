# 개발 PC의 읽기 전용 메모리 관찰

전체 검증을 실행하는 PowerShell과 함께 사용한다. 검증기의 코드·모델·자원 보호선·소유 작업 묶음을 변경하지 않는다. 다른 앱의 종료·중단·설정 변경이나 모델 PASS 판정은 제공하지 않는다.

## 기록과 종료

- Windows `GetPerformanceInfo`의 물리 RAM·system commit·cache·kernel 카운터를 기록한다.
- 프로세스 이름·PID·생성 시각·실제 RAM·private commit만 읽는다. 상위12개의 실제 RAM/private 사용 프로세스와 직전 표본 대비128MiB 이상 private가 늘어난 프로세스를 남긴다. 명령행·문서 내용·암호는 읽지 않는다.
- 다른 프로세스의 표본은 비원자적이며 생성 시각의 초 단위 표현에도 정밀도 한계가 있다. 프로세스 종료·읽기 거부와 private 값 누락을 원문에 보존한다. 합계를 원자적인 전체 메모리 계산이나 과거 사건의 확정 원인으로 쓰지 않는다.
- 실행을 맡은 PowerShell은 읽기/동기화 HANDLE의 정확한64-bit 생성 FILETIME으로 확인한다. 같은 HANDLE을 유지해 PID 재사용을 거부한다. Python 실행기와 실제 Python 프로세스가 다른 경우 부모 관계와 실제 생성 FILETIME을 구분한다.
- 기본5초 간격이며 가용 RAM이8GiB 아래이면1초 간격이다. 최대90,000초·128MiB를 넘으면 관찰을`INCOMPLETE`로 끝낸다. 출력은 새 폴더와 새 파일로만 만들고 기존 자료를 덮어쓰지 않는다.
- `Complete-SflReadOnlyHostObservation`은 관찰용 새 폴더에 종료 요청만 남긴다. 관찰기는 해당 요청이나 원래 PowerShell의 종료를 감지해 스스로 끝난다. 새 모델을 실행하거나 원래 모델을 종료하지 않는다. 관찰 실패와 모델의 실제 종료 코드는 별도로 기록한다.

## 실행 예

준비·검산을 마친 전체 검증의 호출 앞뒤에 다음을 연결한다. `Start-Process`는 숨김 창으로 실행하며, Python 소스는 실행 동안 읽기 잠금과 SHA로 고정한다. 아래 경로·해시는 실제 새 실행 묶음의 값으로 사용한다.

```powershell
. 'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next\scripts\host-memory-observation\observe-owner.ps1'
$observation = Start-SflReadOnlyHostObservation `
    -Python 'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next\backend\.venv\Scripts\python.exe' `
    -Observer 'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next\scripts\host-memory-observation\observe.py' `
    -ObserverSha256 '<검산한 SHA256>' `
    -OutputDirectory 'C:\Users\user\Desktop\SmartFactory\새실행\host-observation' `
    -Seconds 22920
$nativeExit = -1
try {
    # 이 위치에서 기존의 고정된 전체 검증 명령을 실행한다.
    # 즉시 $nativeExit = $LASTEXITCODE 로 원래 종료 코드를 보존한다.
} finally {
    Complete-SflReadOnlyHostObservation -Observation $observation -NativeExitCode $nativeExit
}
```

새 실행 묶음은 관찰 결과의 누락/불완전과 원래 검증의 종료 코드를 구분해야 한다. 관찰 실패만으로 이미 완주한 모델 증거를 버리거나 모델을 자동 반복하지 않는다. 독립 검증기는 원래 실행의 실제 종료·소유권·모델 결과를 계속 판정한다.

## 검증 범위

2026-11-19 `HMONQUAL_20261119_a61d3b40`의 R1은 Python 실행기를 실제 프로세스로 취급한 시험 오류1개를 보존했다. 수정 후 R2의12시험·0skip·exit0과 실제 Windows PowerShell 두 조건(원래 명령 exit0/23, 관찰기 exit0)을 확인했다. 잘못된 source/생성 시각·기존 경로, 관찰 시간/크기 한도의 불완전 판정, PID 재사용에 대한 증가량 차용 거부, 부모 종료 시 실제 관찰기 종료를 포함한다. 실행된 소스·완전한 로그·원시 출력은 실행별 봉인 기록으로 연결한다.

위험은 읽기 HANDLE 누출·프로세스 오인·진단이 남는 경우다. 원래 검증기와 제품의 큐·영속성·종료 프로토콜을 변경하지 않으므로 새 형식 모델 대신 실제 Windows HANDLE/종료 시험을 적용했다. 이12시험이나 관찰 결과는 전체 TLC 모델·Linux source/FD 검사·전체 health·설치본·U04/8.3 완료 근거가 아니다.
