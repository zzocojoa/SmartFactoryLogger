# 전원 종료 후 새 전체 실행에 연결한 사후 검산 R2

이 디렉터리는 이전 temperature-rehash-postcheck를 보존한 별도 버전이다.
새 계약과 실제 fixture 영수증에 고정하며 원래 Linux 검사 순서·시간 한도·판정 조건은 유지한다.

- 계약: C:/Users/user/Desktop/SmartFactory/IDXFULL_9c25a539a77c/contract.json
- 계약 SHA256: 4d9b94203a4607c735b7daa6cc575c6b908efc2484b4bd1050f61adc5b1068df
- 실제 fixture SHA256: 4c3349ec8f7cd15296a065feed6dc85775ab9cff661740675ef72ce22c420785
- Windows 도구 검사: 66조건·실패/오류/건너뜀 0개·exit 0. 명시 파일 Ruff F와 준비 CLI도 exit 0이다.
- [실제 로그·입력 해시·검산 범위](C:/Users/user/Desktop/SmartFactory/POSTREHASH_R2_20261119_a3d528b6/verification.json)를 보존한다. Linux 실행과 큰 모델 완료는 아직 미검증이다.

## 준비와 도구 검사

    ./backend/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s scripts/temperature-rehash-postcheck-r2 -p test_rehash_postcheck.py -v
    ./backend/.venv/Scripts/python.exe -X utf8 -B ./scripts/temperature-rehash-postcheck-r2/rehash_postcheck.py --prepared

기존 64조건에 이전 계약·이전 fixture 바이트의 오수용 차단 2조건을 추가했다.
준비 시험은 큰 모델 완료나 Linux gate를 대신하지 않는다.
실제 실행은 새 shipped·pair 전체 검사와 독립 판독을 모두 마치고 Java가 종료된 뒤에만 한다.
원래 보호 source → 원래 source binding → root FD → 보호 source 순서와 120초 예산,
사전/최종 증거 검산 각각 1800초를 유지한다.

## 실제 전체 실행 후 사용할 명령 템플릿

    python3 -B /mnt/c/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/scripts/temperature-rehash-postcheck-r2/rehash_postcheck.py \
      --run \
      --contract /mnt/c/Users/user/Desktop/SmartFactory/IDXFULL_9c25a539a77c/contract.json \
      --contract-sha256 4d9b94203a4607c735b7daa6cc575c6b908efc2484b4bd1050f61adc5b1068df \
      --shipped-receipt <actual-shipped-path> --shipped-sha256 <actual-shipped-sha256> \
      --pair-receipt <actual-pair-path> --pair-sha256 <actual-pair-sha256> \
      --output /mnt/c/Users/user/Desktop/SmartFactory/IDXDIRECT_737811364a67/rehash-linux-source.json

위 명령은 미실행 템플릿이며 실제 완료 영수증으로 채운다.
기존 출력 파일을 덮어쓰지 않는다.
기존 JSON 소비 바이트 결합 범위와 raw_handoff의 전후 해시 신뢰 한계를 그대로 유지한다.
제품 큐·저장·종료 프로토콜은 바꾸지 않았다. 이번 변경은 증거의 잘못된 결합을 막는 고정값 변경이며
회귀와 원래 검사 순서 대조로 확인한다. 새 형식 모델은 추가하지 않는다.
성공 후에도 현재 소스/실제 커밋 결합과 U04/8.3 전체 완료는 별도로 확인한다.
