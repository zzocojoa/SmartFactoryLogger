# 12시간 예산·수정된 실행기의 독립 사후 검산 준비

R9 checker의 실제 계약과 짧은 모델 판독에 고정된 후속 R9 도구다.
이전 후속 R8은 6시간 R7 계약의 출처로 보존한다.

- 계약: C:\Users\user\Desktop\SmartFactory\IDXFULL_8fb2b45df6f3\contract.json
- 계약 SHA256: d343ff3c537576cf0b81a2a33879db8dc452a9ffd2cd114cbabd37ed0c5512fc
- 실제 fixture SHA256: 61425c687ac3211664c3d0980c0ab6825a85354b6059f5ece56d477d1ebc825c
- 기존86개 제어를 유지하고 이전 계약/fixture 혼입과 이전 shipped 예산 거부4개를 추가했다.
- 현재90개 회귀·실제 Linux source/FD는 **NOT_RUN**이다. 소스 준비는 통과 기록이 아니다.

전체 native Java와 겹쳐 회귀/WSL을 실행하지 않는다. 두 전체 의무의 실제 완료·독립 판독
이후에만 아래 명령을 WSL에서 실행한다. 짧은 fixture를 전체 결과 대신 받지 않는다.

```text
python -B rehash_postcheck.py --run --contract <위 계약> --contract-sha256 <위 SHA>
 --shipped-receipt <전체 완료 판독> --shipped-sha256 <SHA>
 --pair-receipt <전체 완료 판독> --pair-sha256 <SHA> --output <pair 안의 새 결과>
```

원래4단계 Linux gate의 순서·총120초와 증거 사전/최종 검산 각각1800초를 유지한다.
shipped 부모 시간 예산은44400초, 각 모델은43200초이며 pair 부모87600초는 그대로다.
4GiB heap/FP0.17·5.5GiB 프로세스 상한·host3GiB 보호선·모델 입력/속성을 유지한다.
실제 source/FD·최종 source/Git/commit 결합은 별도 미완료이며 최소 RAM은 미검증이다.
