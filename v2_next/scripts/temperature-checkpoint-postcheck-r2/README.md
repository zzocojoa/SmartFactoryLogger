# 8.3의 기존 통과 기록과 새 실행 결과 연결

첫 전체 검사(shipped)의 영수증은 당시 실행 계약과 자격 시험 기록에 결합한다.
남은 종료 검사 두 건(pair)은 새 계약 및 새 자격 시험 기록에 결합한다.
두 계약의 실행 폴더가 서로 달라야 하며, 실행 경로를 정규화한 뒤에는
모델·설정·속성·도구·실행 한도를 포함한 계약 내용이 일치해야 한다.
기존 판독기의 파일 해시를 고정하고, 실행별 판독기 인스턴스에 해당 계약과
자격 시험 해시를 지정한다.

새 자격 시험과 종료 검사 두 건의 독립 판독이 모두 끝나면 Ubuntu-24.04 WSL에서 실행한다.
`<pair-work>`는 새 계약에 기록한 pair 실행 폴더의 WSL 경로다.

```bash
python3 -B scripts/temperature-checkpoint-postcheck-r2/postcheck.py \
  --pair-fixture-sha256 <fresh-fixture-readback.sha256> \
  --pair-receipt-sha256 <completed-pair-readback.sha256> \
  --output <pair-work>/source-postcheck.json
```

새 영수증 경로는 새 계약 폴더의 `fixture-readback.json`과 `pair-readback.json`이다.
기존 원시 자료·현재 소스·도구와 두 실행의 증거를 대조한 뒤 기존 Linux 검사 네 단계를
120초 한도에서 수행한다. 검사 후 같은 근거를 다시 읽고 결과를 기록한다.
이 결과가 나오면 현재 소스 및 실제 커밋의 결합 검사가 남는다.

```bash
python3 -B -m unittest discover -s scripts/temperature-checkpoint-postcheck-r2 -p test_postcheck.py -v
```

이 도구 검사는 기존 완료 원문 연결과 경로 외 변경, 실행 폴더 재사용, 다른 계약의
영수증 및 디스크 한도로 중단된 영수증의 거절을 확인한다.
새 pair 양성 실행과 실제 Linux 소스·FD 검사는 별도 결과를 남긴다.
