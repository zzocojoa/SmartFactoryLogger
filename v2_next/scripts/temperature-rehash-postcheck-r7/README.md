# 스택 버퍼 제한 후보의 독립 사후 검산 준비

R6 checker의 근거를 연결하는 R7 후속 도구다. 이전 R6 후속 도구는 R5 checker용으로 보존한다.

- 계약: IDXFULL_14f238dd722d/contract.json
- 계약 SHA256: 8138f696bb31efb8e1b55345c71d363f1932ebc162e4c27104e18905a166dc36
- fixture SHA256: af2ad7cd1607f2b6f5427093a6862817f61de1631365d0f19fe3276bc6b83580
- 기존73개를 보존하고 이전R5 계약/fixture·core19 대입·factory proof 누락 거부5개를 추가했다.

현재 소스/구문/함수 대응 준비만 마쳤다. 실제78개와 Linux source/FD는 NOT_RUN이다.
진행 중인 native 전체 검사와 병렬 실행하지 않는다. shipped/pair의 실제 완료·독립 판독 후
두 근거를 전달한다. 실행 방법은 rehash_postcheck.py --help와 이전 도구 README를 따른다.

원래 모델·속성·공정성·상태 범위·5.5GiB/3GiB·시간 예산은 유지한다. 기존core19와 별도
factory1class/산술·native 대응의 역할을 구분하고 현재20class 및 raw 집합과 일치시킨다.
qualification 함수와 두 경로 문자열을 제외한 함수 AST는 이전과 같다. 원래4단계 Linux
gate 총120초와 증거 검산 전후 각1800초도 유지한다. 실제 source/FD와 최종 source/commit
결합은 별도 미완료이며 도구 준비·작은 모델·산술 증명으로 전체PASS를 만들지 않는다.
