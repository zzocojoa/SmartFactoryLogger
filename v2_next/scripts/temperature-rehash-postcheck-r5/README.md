# 선택한 캐시 후보의 독립 사후 검산

256MiB 캐시·32채널 후보를 사용하는 R4 실행기의 근거를 연결한다.
기존 R4 검산 파일과 실패 기록은 보존한다.

- 실행 계약: `IDXFULL_9cf5e00755d4/contract.json`
- 계약 SHA256: `aed0c83064ad7ecfd4686f01fe6214706fd91b5e2cb64ec3059efa6cfa34aa37`
- 작은 실행의 독립 검산: 같은 폴더의 `fixture-readback.json`
- 작은 실행 SHA256: `e9d7de1ade2f2995bffddeb48b8b8c660d8f9526e25c4b8c3c4845201d4757ab`

새 소스 사본·작은 모델 검사 도구·추가 검산 자료의 연결을 확인한다.
기존 모델, 속성, 공정성, 자원 상한, 전체 상태 범위와 시간 예산은 같다.
Linux 검사 4단계의 총 120초와 증거 검사 전후 각 1,800초를 유지한다.

실제 전체 `shipped`와 `pair`의 완료 기록 및 독립 검산이 모두 있어야
`--run`을 실행할 수 있다. 부분 탐색, 작은 모델 통과, 메모리 상한 준수만으로
전체 검사나 최소 RAM을 확정하지 않는다. 최종 소스·모델·실제 커밋 결합도
별도로 필요하다.

개발 PC에서 준비 상태만 확인하는 명령:

```powershell
& .\backend\.venv\Scripts\python.exe -X utf8 -B .\scripts\temperature-rehash-postcheck-r5\rehash_postcheck.py --prepared
```

이 명령은 보호된 Linux 소스·파일 핸들 검사를 실행하지 않는다.
도구 검사와 원시 결과는 바탕화면 `SmartFactory`의
`CACHEPOST_20261120_1193c02b` 폴더에 보존한다.
