# 5.5GiB 상한 후보의 후속 검산

기존 R3 검산은 보존하고, 새 R3 실행기의 계약과 5.5GiB 프로세스 상한을
이 R4에서 연결한다. 모델·속성·공정성·시간 예산·보호된 소스 검사 순서는 바꾸지 않는다.

- 계약: `IDXFULL_4360e49b3070/contract.json`
- 작은 실행의 검산: 같은 폴더의 `fixture-readback.json`.
- 실제 대규모 `shipped`와 `pair`를 모두 완료한 원본·독립 검산 기록이 필요하다.
- 부분 탐색, 작은 시험, 상한을 한 바이트 초과한 기록으로는 통과할 수 없다.
- 기존 Linux 검사 4단계의 총 120초, 별도 증거 검사 전후 각 1,800초를 유지한다.
- 최종 소스·모델 대응 및 실제 커밋 결합은 후속 필수 조건이다.

개발 PC의 준비 확인(보호된 Linux 검사나 모델을 실행하지 않음):

```powershell
& .\backend\.venv\Scripts\python.exe -X utf8 -B .\scripts\temperature-rehash-postcheck-r4\rehash_postcheck.py --prepared
```

Windows 검사 도구와 RED/GREEN 원본은
`C:\Users\user\Desktop\SmartFactory\POSTLOW_20261119_572ba8e6`에 보존한다.
실제 두 조건 완료 전에는 `--run`을 실행하지 않는다. 준비 검사 통과는
대규모 모델 통과·최소 RAM 확정·8.3 완료를 뜻하지 않는다.
