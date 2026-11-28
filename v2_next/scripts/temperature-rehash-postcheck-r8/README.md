# 4GiB 후보의 독립 사후 검산 준비

R7 checker의 새4GiB/FP0.17 계약을 연결하는 R8 후속 도구다. 이전R7은13GiB R6용으로 보존한다.

- 계약: IDXFULL_79bd8b16829b/contract.json
- 계약 SHA256: 3cf6e10ba3c1aa8e8b955f0557165ea7985dbbf2b421e771a3c99fce8b2246a6
- fixture SHA256: c609fb5c92a98331fab11683aa0ea60a50e2e0e332df6bb8e487f72b3b1ad41d
- 기존78개 제어를 보존·새 실제 fixture에 연결하고8개 heap/근거 혼용 거부 조건을 추가했다.

현재는 소스 준비만 완료했다. 실제86개·Linux source/FD는 NOT_RUN이다.
현재 native Java가 끝나기 전에는 회귀/WSL을 실행하지 않는다. 두 전체 의무의 실제 완료와
독립 판독이 있어야 source gate를 실행할 수 있다. 작은 fixture나 이전13GiB 자료로 대체하지 않는다.

실행 예시(두 전체 결과가 검산된 이후에만):
`python -B rehash_postcheck.py --run --contract <새 계약> --contract-sha256 <위 SHA>
 --shipped-receipt <완료 판독> --shipped-sha256 <SHA>
 --pair-receipt <완료 판독> --pair-sha256 <SHA> --output <pair 안의 새 결과>`

원래4단계 Linux gate의 순서/총120초와 증거 전후 각1800초, 모델/속성/상태 범위와
5.5GiB/3GiB 보호선을 유지한다. native/작은 관문은 각각 수행한 원래 heap 범위의 자격으로만
재사용하며 새4GiB flags/sizing·실제 FP 생성과 구분한다. 실제 source/FD·최종 source/commit
결합은 별도 미완료다. 준비·짧은 모델·작은 heap 지정만으로 전체PASS나 최소RAM을 만들지 않는다.
