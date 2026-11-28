# 새 실행의 사후 검산 R3

메모리 보호선으로 중단된 R2를 보존하고 새 계약과 실제 fixture에만 고정한다.
실행 모듈은 R2의 계약 SHA·fixture SHA 두 값만 바꾸며 검사 순서·예산·판정 조건은 같다.

- 계약: `C:/Users/user/Desktop/SmartFactory/IDXFULL_71bfa583a3b6/contract.json`
- 계약 SHA256: `809c8f764a2a22dd2cb4af352ecc2f7e4530a3e8af6552ffe896378aca07af75`
- 실제 fixture SHA256: `f2b7bc4736cdea6987a69174fd4d9417eb81b8859f9f1d5c7fd0fba7d3b63eb2`

## 준비 검사

```powershell
./backend/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s scripts/temperature-rehash-postcheck-r3 -p test_rehash_postcheck.py -v
./backend/.venv/Scripts/python.exe -X utf8 -B ./scripts/temperature-rehash-postcheck-r3/rehash_postcheck.py --prepared
```

기존66조건을 새 실제 fixture로 확인하며, 이전 계약·이전 fixture 바이트의 혼입 거부도 직전 R2 자료를 대상으로 한다. 준비 결과는 실행별 봉인 기록에 남긴다. Windows 도구 검사는 큰 모델 완료나 실제 Linux gate를 대신하지 않는다.

## 전체 검증 후의 실제 Linux 명령 템플릿

```bash
python3 -B /mnt/c/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/scripts/temperature-rehash-postcheck-r3/rehash_postcheck.py \
  --run \
  --contract /mnt/c/Users/user/Desktop/SmartFactory/IDXFULL_71bfa583a3b6/contract.json \
  --contract-sha256 809c8f764a2a22dd2cb4af352ecc2f7e4530a3e8af6552ffe896378aca07af75 \
  --shipped-receipt <actual-shipped-path> --shipped-sha256 <actual-shipped-sha256> \
  --pair-receipt <actual-pair-path> --pair-sha256 <actual-pair-sha256> \
  --output /mnt/c/Users/user/Desktop/SmartFactory/IDXDIRECT_0af9ec6d4364/rehash-linux-source.json
```

원래 source 보호→source binding→root FD→source 보호의 순서와120초, 별도 사전/최종 검산1800초를 유지한다. Java 종료와 두 전체 조건의 실제 영수증을 확인한 뒤에만 실행한다. 기존 출력은 덮어쓰지 않는다. JSON 소비 바이트 결합과 raw_handoff의 전후 해시 신뢰 한계는 [이전 R2 설명](../temperature-rehash-postcheck-r2/README.md)을 유지한다. 현재 소스/실제 commit 결합과 U04/8.3 전체 완료는 별도다.
