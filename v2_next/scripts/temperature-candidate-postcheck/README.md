# Candidate native 결과와 기존 Linux 원본 검사 연결

이 도구는 새 후보의 `shipped`와 `pair` **두 실제 완료 영수증**을 받은 뒤,
기존 Linux 원본 보존·source binding·관리자 FD 검사만 실행한다.
검증기의 전체 모델 실행이나 Windows 원시 자원 검산을 대신하지 않는다.
결과도 `CURRENT_BINDING_PENDING`이며 현재 소스/커밋 결합과8.3 완료는 별도다.

## 준비 확인

```powershell
& .\backend\.venv\Scripts\python.exe -B `
  .\scripts\temperature-candidate-postcheck\postcheck.py --prepared
```

기존 helper·snapshot 해시만 읽는다. `approval_gates`와 root FD 관찰자를
실행하지 않는다. Windows와 Ubuntu-24.04의 준비 확인을 각각 exit0으로 확인했다.
검사 결과와 source 사본은 다음 실행 묶음에 보존했다.

초기31검사 기록은 `C:\Users\user\Desktop\SmartFactory\POSTCAND_20261118_6b79214e`에
보존했다. 이후 경계 보완의 RED/GREEN과 최종 소스는
`C:\Users\user\Desktop\SmartFactory\POSTCAND_R2_20261118_a3c64d90`에 구분해 보존한다.

## 실제 후처리의 선행 조건

1. 동일한 candidate 계약의 shipped와 pair를 Windows 독립 reader로 각각 검산한다.
2. 두 영수증·계약의 실제 SHA256을 확인하고, 이 도구도 준비 시 source SHA와 대조한다.
3. 기존 WSL 배포판에서 아래 인수를 **모두 실제 경로·해시로 채워** 실행한다.
   아직 실행 중인 조건이나 fixture 영수증을 넣지 않는다.

```bash
python3 -B /mnt/c/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/scripts/temperature-candidate-postcheck/postcheck.py \
  --run \
  --contract /mnt/c/Users/user/Desktop/SmartFactory/IDXFULL_0a67b4a46bad/contract.json \
  --contract-sha256 b795d1c4867337eb058c518b7572a45f975701dafde43d402a674580295ff77d \
  --shipped-receipt <actual-shipped-readback-path> --shipped-sha256 <actual-sha256> \
  --pair-receipt <actual-pair-readback-path> --pair-sha256 <actual-sha256> \
  --output /mnt/c/Users/user/Desktop/SmartFactory/IDXDIRECT_fb16b740d605/candidate-linux-source.json
```

위 명령은 템플릿이다. 두 큰 native 조건은 아직 미완료이며 실제 `--run`을 실행하지 않았다.
출력과 `-fd.json`은 같은 pair work의 새 파일이어야 한다.
이 도구는 위 `b795d1…ff77d` 검토 계약만 허용한다. 상수·CLI SHA·실제 계약 파일 SHA가
모두 같아야 하며, 다른 cases/input root/snapshot/work를 가진 새 계약은 별도 검토가 필요하다.

사전 검산은 원래 모델/cfg·보호 정책,563도구/32현재 소스,후보 source/input/
dependency/snapshot/closed tree,두 영수증과 모든 raw 해시를 확인한다.
실제 command/PID/생성 시각/exit/reason/log/held·terminal과 완료 BFS/temporal 값도 대조한다.
streaming SHA로 큰 ledger를 한 번에 메모리에 복사하지 않는다.
Windows reader의 전체 자원·ledger·root lifetime 검산을 다시 구현한 도구가 아니다.
검산된 Windows 영수증 SHA와 그 불변 raw의 handoff·모델 완료 재확인을 담당한다.

그 뒤 원래 body를 `protected_identity → original_source_binding → fd_gate →
protected_identity` 순서와120초 gate 예산으로 호출한다.
최종 helper/reference/driver·FD 해시까지 확인한 뒤120초를 다시 검사한다.
큰 native 증거의 사전 대조와 gate 뒤 재봉인은 각각1,800초의 별도 예산과 elapsed로
기록하며, 원래120초 gate body에 합산하지 않는다. 이는 호출 반환 뒤 초과를 거절하는
협조적 검사이며, 정지한 OS I/O를 강제로 끊는 hard watchdog은 아니다.
gate 뒤 계약·현재 소스·closed tree·영수증·raw를 다시 읽고 해시를 대조하며,
driver·FD·원래 helper도 재확인한다. 불일치나 예산 초과 시 COMPLETE를 쓰지 않는다.
출력 JSON 저장 시간은 gate의 `elapsed_seconds`에 포함하지 않는다.
toy/recovery·과거 memory acceptance 함수는 호출하지 않는다.
옛 원본 일치는 현재 구현 일치가 아니므로 `current_source_commit_binding=NOT_EVALUATED`를 유지한다.

## 도구 검사와 범위

```powershell
& .\backend\.venv\Scripts\python.exe -B -m unittest discover `
  -s scripts/temperature-candidate-postcheck -p test_postcheck.py -v
```

보완한 Windows 도구 검사는42개·0skip·exit0, 명시2파일 Ruff F exit0이다.
합성 완료 자료는 구조 검사이며 실제 모델 완료로 세지 않는다.
실제 flags/sizing 두 stage의 재사용, 실제 fixture를 큰 조건으로 제출했을 때 거부,
누락·순서·PID·exit·raw log·graph·hash·정책 변경 거부를 포함한다.
추가 모의 run 검사는 원래 gate 순서, 최종 해시 시간 초과, 실행 중 driver/증거 변경,
증거 사전/재봉인 예산 초과와 미검토 계약 거절을 확인한다. 모의 Linux gate를 사용하며
실제 protected-source/관리자 FD 검사나 large 모델 성공을 증명하지 않는다.

제품 큐/저장/종료 protocol·Count/TTL·커서·TLA/Lean·동결된 candidate7소스는 바꾸지 않았다.
순차 증거 소비 경계만 추가했고 원래 Linux body를 재사용하므로 추가 형식 모델 대신
위 음성·실제 재사용 검사를 수행했다. 실제 전체 native 완료·Linux gate·현재 소스/커밋
결합은 아직 검증하지 않았다.
