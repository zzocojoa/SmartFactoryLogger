# Rehash R2의 native 결과와 기존 Linux 원본 검사 연결

`candidate_rehash_r2`의 **shipped와pair가 모두 정상 완료·독립 검산된 뒤** 기존 Linux 보호 원본·source binding·root FD 검사를 실행하는 별도 adapter다. 기존 `temperature-candidate-postcheck`와 실행된 모델/collector는 수정하지 않는다. 현재 준비한 도구이며 실제 큰 모델과 Linux gate의 통과 기록은 아니다.

- 검토 계약: `C:\Users\user\Desktop\SmartFactory\IDXFULL_acaef9521076\contract.json`
- 계약 SHA256: `f87d7e3a52fa80374cfeb3dc7bb70c62cada9eb961aa0310654d0535bf962bb9`
- 실제 fixture admission SHA256: `ad01c83ffd892d6520ee5a862352731f7b486a281bd1ae6cd3a07a691b61769b`
- 최종 Windows 도구 근거: `C:\Users\user\Desktop\SmartFactory\POSTREHASH_20261119_fee7bc3f\checks\tests-r4\result.json`

## 준비와 도구 검사

```powershell
& ./backend/.venv/Scripts/python.exe -X utf8 -B ./scripts/temperature-rehash-postcheck/rehash_postcheck.py --prepared
& ./backend/.venv/Scripts/python.exe -X utf8 -B -m unittest discover -s scripts/temperature-rehash-postcheck -p test_rehash_postcheck.py -v
```

`--prepared`는 원래 helper4개와 snapshot 해시만 확인한다. Linux gate나 관리자 FD 관찰자를 실행하지 않는다. 최종 Windows 도구 검사는 **64개·0fail/error/skip·exit0**이고, 별도의 명시2파일 Ruff F도 확인한다. 이전56/61/63개는 보완 중의 중첩된 실행이며 합산하지 않는다. 실제 보존 fixture의 flags/sizing·controller·inventory·admission 재사용과 합성 오류 검출을 포함한다. 실제 큰 모델 완료·WSL 실행·root FD 검사를 증명하지 않는다.

## 실행 전 조건

1. 현재 shipped 실행이 끝나면 원래 Windows reader로 독립 검산한다.
2. 그 뒤 원래 direct5 두 시간 의무의 순차 실행과 독립 검산을 마친다. 두 영수증 모두 동일한 위 계약과 collector에 결합되어야 한다.
3. 준비 근거의 최종 source SHA와 이 adapter의 실제 파일 SHA가 같은지 확인한다. 이전 adapter나 합성 결과를 제출하지 않는다.
4. 진행 중인 Java/checker가0임을 확인한 뒤 기존 WSL 배포판에서 실행한다. 현재 큰 모델 실행과 병렬로 Linux gate를 실행하지 않는다.

아래는 **아직 실행하지 않은 명령 템플릿**이다. `<actual-...>`는 끝난 실제 영수증의 경로와SHA로 채워야 한다. 출력과`-fd.json`은 같은 pair work의 새 파일이어야 하며 덮어쓰지 않는다.

```bash
python3 -B /mnt/c/Users/user/Documents/GitHub/SmartFactoryLogger/v2_next/scripts/temperature-rehash-postcheck/rehash_postcheck.py \
  --run \
  --contract /mnt/c/Users/user/Desktop/SmartFactory/IDXFULL_acaef9521076/contract.json \
  --contract-sha256 f87d7e3a52fa80374cfeb3dc7bb70c62cada9eb961aa0310654d0535bf962bb9 \
  --shipped-receipt <actual-shipped-readback-path> --shipped-sha256 <actual-shipped-sha256> \
  --pair-receipt <actual-pair-readback-path> --pair-sha256 <actual-pair-sha256> \
  --output /mnt/c/Users/user/Desktop/SmartFactory/IDXDIRECT_38b28ee6e5be/rehash-linux-source.json
```

## 보존한 검사와 추가한 연결

원래 보호 source→원래 source binding→root FD→보호 source 순서와 helper/reference/module origin 검사를 유지한다. 최종 helper·driver·FD 해시까지 포함한 **120초 협조적 gate 예산**과 native 증거 사전 검사·최종 재봉인 각각1800초는 별도다. 정지한 OS I/O를 강제로 끊는 watchdog은 아니다. gate 뒤 전후 근거가 다르거나 예산을 넘으면 COMPLETE를 쓰지 않는다.

새 연결은 다음과 같다.

- Q2 compile/qualify와원래 작은 검증의 동일19class, 정확한 qualification10참조와6071개 raw 목록. 실제 실행 시 raw 전체 해시를 전후 대조한다.
- 각 phase 및모델 index 전체 파일 목록과 receipt 해시 일치. 추가·누락·경로 탈출·중복 정규 경로·다른 phase 혼입을 거부한다.
- 새 lifecycle의 계약·wrapper/template·87600 ceiling·5조건·abandon before/after·survivors0.
- 실제 controller CLI/고정fixture admission·held root 또는직접 parent 연결·PID/생성/종료·순차 stage 수명. venv redirector를 controller와같은PID로 가정하지 않는다.
- 실제 fixture receipt와모든 해당raw가 여전히 존재하고 같은지 확인한다. CLI에 해시 문자열만 남아 있는 것으로 수용하지 않는다.

계약·qualification·controller·inventory·lifecycle JSON은 **파싱한 바이트와SHA를 직접 결합**한다. 기존 `raw_handoff`의 stage JSON/log 읽기는 고정 Windows reader receipt와전후 전체 해시를 신뢰하는 기존 방식이다. 모든 소비 바이트가 직접SHA에 결합된 것으로 확대하지 않는다.

제품 큐·저장·CSV·Count/TTL·이력 상태 전이는 변경하지 않았다. 이 adapter의 위험은 증거 혼용·누락·오수용/오거절이므로 기존 형식 모델을 보존하고 focused 음성/보존 자료 회귀와독립 source 검토로 확인한다. 새 형식 모델은 추가하지 않았다. 결과 schema는 `sfl-rehash-original-source-postcheck-v1`이고, 실행 성공 후에도 `CURRENT_BINDING_PENDING`, `current_source_commit_binding=NOT_EVALUATED`, `whole_task_or_product_pass=false`를 유지한다. 현재 source/실제commit 결합·U04/8.3과전체목표의 완료는 별도다.
