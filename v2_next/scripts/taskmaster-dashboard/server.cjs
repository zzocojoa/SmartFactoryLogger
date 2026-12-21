'use strict';

const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const {execFileSync} = require('node:child_process');

const workspace = require('../artifact-work.cjs');
const SOURCES = {
  tasks: '.taskmaster/tasks/tasks.json',
  remaining: 'docs/04-report/http-persistence-integrity-remaining-20261028.report.md',
  progress: 'docs/04-report/http-persistence-taskmaster-progress-20261028.report.md',
  plan: 'docs/01-plan/features/http-persistence-taskmaster-20261028.plan.md',
  requirements: '.taskmaster/docs/remaining-work.prd.md',
};
const PHASES = [
  {id:'U05', title:'메모리 비용과 접수 전 지연', summary:'메모리 예약·공유 참조와 수집 지연을 확인합니다.', taskIds:['7']},
  {id:'U04', title:'생산부터 저장·종료까지 독립 대조', summary:'온도·이미지·CSV가 빠짐없이 대응하는지 확인합니다.', taskIds:['8']},
  {id:'U06', title:'저장 상태와 API·화면 연결', summary:'저장 성공·실패·복구 상태의 의미를 일치시킵니다.', taskIds:['9']},
  {id:'U08', title:'최종 검증과 설치본 확인', summary:'명세별 근거·전체 검사·새 설치본을 확인합니다.', taskIds:['10','11']},
  {id:'U09', title:'master 통합과 원격 반영', summary:'검증한 변경을 통합하고 최종 상태를 기록합니다.', taskIds:['12']},
];
const STATUS = new Set(['pending','in-progress','done','blocked','review','deferred','cancelled']);
const STAGED_MODEL_WORK = [
  ['CallerReturns', 'IDXDIRECT_6a7580cf6628'],
  ['DrainTerminates', 'IDXDIRECT_f10f966bf4e8'],
];
const STAGED_CONTRACT = 'dd3cd1090811e77ae7924d66fc17472f25b719f8f17879ca201e96ff1301ddf6';
const STAGED_RECEIPTS = 'IDXFULL_f5bba660fb0d';
const RESUMED_DRAIN_WORK = '.tmp/SFL_DRAIN_RECOVERY_20261126_f10f966bf4e8';
const RESUMED_DRAIN_R2 = '.tmp/SFL_DRAIN_RECOVERY_R2_20261127_f10f966bf4e8';
const RESUMED_R2_BINDING = '8c54ec87aaf7f128306eb21c68088e0179458f9ac1b49d89e0ea71d7f3976587';
const RESUMED_DRAIN_POINTERS = {records:356350364, shortRecords:16367524, bytes:7061537184};
const FULL_MODEL_WORK = '.tmp/SFL_U08_11_2_DIRECT5_EXEC_20261128_R1';
const GIB = 1024 ** 3;
const RUNTIME_LIMITS = {seconds:86400, disk:50 * GIB, memory:3 * GIB};
const digest = value => crypto.createHash('sha256').update(value).digest('hex');
const inside = (parent, child) => {const r=path.relative(parent,child); return r!=='' && !r.startsWith('..'+path.sep) && r!=='..' && !path.isAbsolute(r);};
const read = file => fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'');
const escape = text => String(text).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

function gitInfo(root) {
  const run = args => execFileSync('git',args,{cwd:root,encoding:'utf8',timeout:2500,windowsHide:true,maxBuffer:1024*1024}).trim();
  try {
    const branch=run(['branch','--show-current']), commit=run(['rev-parse','HEAD']);
    const entries=execFileSync('git',['status','--porcelain=v1','-z','--untracked-files=normal','--','.'],
      {cwd:root,encoding:'utf8',timeout:2500,windowsHide:true,maxBuffer:1024*1024}).split('\0');
    const worktree={tracked:0,untracked:0};
    for(let i=0;i<entries.length;i++){
      if(!entries[i])continue;
      const status=entries[i].slice(0,2);
      if(status==='??')worktree.untracked++;
      else worktree.tracked++;
      // In porcelain -z, a rename/copy has a second path record, not another change.
      if(/[RC]/.test(status))i++;
    }
    return {branch,commit,worktree};
  }
  catch {return {branch:null,commit:null,worktree:null};}
}

function listProjects(source){
  return Object.entries(source)
    .filter(([tag,plan])=>/^[a-z0-9][a-z0-9_-]*$/i.test(tag)&&Array.isArray(plan?.tasks))
    .map(([tag,plan])=>({tag,title:String(plan.metadata?.title||tag)}));
}
function parseTasks(text,tag='master') {
  const source=typeof text==='string'?JSON.parse(text):text;
  if (!Object.hasOwn(source,tag)||!Array.isArray(source[tag]?.tasks)) throw new Error('선택한 태그의 작업 목록이 없습니다.');
  const ids=new Set();
  return source[tag].tasks.map(task=>{
    const id=String(task.id);
    if (!/^\d+$/.test(id)||ids.has(id)||!STATUS.has(task.status)||typeof task.title!=='string') throw new Error('작업 ID·상태·제목을 확인해 주세요.');
    ids.add(id);
    const seen=new Set();
    const subtasks=(task.subtasks||[]).map(sub=>{
      const sid=String(sub.id);
      if (!/^\d+$/.test(sid)||seen.has(sid)||!STATUS.has(sub.status)||typeof sub.title!=='string') throw new Error('하위 작업 ID·상태·제목을 확인해 주세요.');
      seen.add(sid);
      return {...sub,id:`${id}.${sid}`,localId:sid,parentId:id,dependencies:(sub.dependencies||[]).map(d=>`${id}.${d}`)};
    });
    return {...task,id,dependencies:(task.dependencies||[]).map(String),subtasks};
  });
}

function memoryObservation(evidence, root) {
  const owner=evidence.schema==='sfl-owner-memory-observation-verification-v1';
  const runs=[];
  for (const entry of Object.values(evidence.batches||{})) {
    const file=fs.realpathSync(entry.path);
    if (!inside(root,file)||fs.statSync(file).size>4*1024*1024) throw new Error('Observation path refused');
    const bytes=fs.readFileSync(file);
    if (digest(bytes)!==entry.sha256) throw new Error('Observation hash mismatch');
    const batch=JSON.parse(bytes.toString('utf8'));
    if (!Array.isArray(batch.results)||batch.results.length!==entry.runs) throw new Error('Observation count mismatch');
    runs.push(...batch.results);
  }
  const traced=new Map(),plain=new Map();
  for (const run of runs) {
    if (run.exit_code!==0||run.closed_cleanly!==true||run.final_budget_bytes!==0
        ||run.logical_payload?.end!==0||!(run.logical_payload.peak>=0)
        ||!(run.logical_payload.peak<=run.logical_payload.limit)||run.pid!==run.native_memory?.target?.pid
        ||!run.case?.name
        ||!Number.isSafeInteger(run.selected_graph_unique?.bytes)) throw new Error('Incomplete observation');
    if(owner){
      if(run.workload_spec_unchanged!==true||!Array.isArray(run.worker_threads_alive)||run.worker_threads_alive.length
          ||!/^[a-f0-9]{64}$/.test(run.case.workload_sha256||'')||run.details?.kind!==run.case.kind
          ||!['spool','csv-failures','csv-receipts','csv-recovery','retired','verify','driver-closeout'].includes(run.case.kind))throw new Error('Incomplete owner observation');
      if(run.case.kind==='csv-recovery'&&(run.post_profile?.normal_stop!==false
          ||run.post_profile.pending_metadata!==0||run.post_profile.historic_failures!==run.case.destinations))throw new Error('Historical failure was hidden');
      if(run.case.kind==='driver-closeout'&&(run.details.guard_token!==true||run.details.guard_states!==run.case.generations
          ||run.details.verified_rows!==run.case.rows*run.case.generations))throw new Error('Publication guard evidence missing');
    }else if(run.input_unchanged!==true||run.counts?.keys!==run.case.rows||!run.case.input_sha256)throw new Error('Incomplete index observation');
    const group=run.traced_python?.enabled===false?plain:traced;
    if(group.has(run.case.name))throw new Error('Duplicate observation');
    group.set(run.case.name,run);
  }
  if (!runs.length||runs.length!==evidence.observations?.runs||traced.size!==plain.size
      ||traced.size!==evidence.observations?.pairs) throw new Error('Incomplete observation pairs');
  for (const [name,run] of traced) {
    const pair=plain.get(name);
    if(!pair)throw new Error('Observation pair missing');
    if(owner){
      if(pair.case.workload_sha256!==run.case.workload_sha256)throw new Error('Workload pair mismatch');
      const stable=value=>Object.fromEntries(Object.entries(value).filter(([key])=>!['pending_bytes','logical_live_bytes','retained_content_characters'].includes(key)));
      if(JSON.stringify(stable(pair.details))!==JSON.stringify(stable(run.details)))throw new Error('Owner state pair mismatch');
    }else if(pair.case.input_sha256!==run.case.input_sha256
        ||JSON.stringify(pair.selected_graph_unique)!==JSON.stringify(run.selected_graph_unique))throw new Error('Observation pair mismatch');
  }
  return {runs:runs.length,pairs:traced.size,completedAt:evidence.completed_at};
}

function postcheckToolEvidence(evidence, file, root) {
  if(evidence.linux_source_postcheck_executed!==false||evidence.actual_large_model_completed!==false
      ||evidence.current_source_commit_binding!=='NOT_EVALUATED'||evidence.whole_8_3_complete!==false)
    throw new Error('Postcheck completion scope differs');
  const folder=fs.realpathSync(path.dirname(file));
  const load=name=>{
    const real=fs.realpathSync(path.join(folder,name));
    if(!inside(root,real)||!inside(folder,real)||!fs.statSync(real).isFile()
        ||fs.statSync(real).size>4*1024*1024)throw new Error('Postcheck evidence path refused');
    return fs.readFileSync(real);
  };
  const validHash=value=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
  const runs=[];
  for(const [key,prefix,environment] of [['windows','green','Windows'],['linux','wsl-tests','Ubuntu-24.04']]){
    const item=evidence[key];
    if(!Number.isSafeInteger(item?.tests)||item.tests<=0||item.skipped!==0||item.exit_code!==0
        ||!validHash(item.receipt_sha256))throw new Error('Postcheck test result missing');
    const receiptBytes=load(prefix+'.json');
    if(digest(receiptBytes)!==item.receipt_sha256)throw new Error('Postcheck receipt hash mismatch');
    const receipt=JSON.parse(receiptBytes.toString('utf8')),logBytes=load(prefix+'.stdout.log');
    if(receipt.actual_exit!==0||!validHash(receipt.log_sha256)||digest(logBytes)!==receipt.log_sha256)
      throw new Error('Postcheck log hash or exit differs');
    const log=logBytes.toString('utf8'),counts=[...log.matchAll(/^Ran (\d+) tests? in ([\d.]+)s\r*$/gm)];
    if(counts.length!==1||Number(counts[0][1])!==item.tests||!Number.isFinite(Number(counts[0][2]))
        ||!/^OK\r*\s*$/m.test(log)||/^\s*(FAILED|FAIL:|ERROR:|Traceback)/m.test(log)
        ||/\bskipped\s*=/.test(log))throw new Error('Postcheck test log is incomplete');
    runs.push({environment,tests:item.tests,skipped:0,exitCode:0,seconds:Number(counts[0][2]),logHashVerified:true});
  }
  const required=['postcheck.py','test_postcheck.py','README.md'];
  const sources=Object.entries(evidence.source_sha256||{}),snapshots=Object.entries(evidence.source_snapshots||{});
  if(sources.length!==3||snapshots.length!==3)throw new Error('Postcheck source snapshot set differs');
  const sourceNames=new Map(sources.map(([name,hash])=>[path.win32.basename(name),hash]));
  const snapshotNames=new Map(snapshots.map(([name,hash])=>[path.win32.basename(name),{name,hash}]));
  if(sourceNames.size!==3||snapshotNames.size!==3)throw new Error('Postcheck duplicate source basename');
  for(const name of required){
    const item=snapshotNames.get(name),sourceHash=sourceNames.get(name);
    if(!item||!validHash(sourceHash)||item.hash!==sourceHash
        ||path.resolve(item.name)!==path.join(folder,'sources',name)
        ||digest(load(path.join('sources',name)))!==sourceHash)throw new Error('Postcheck tested source snapshot differs');
  }
  return {status:'verified',kind:'postcheck-tool-tests',native:null,formal:[],toolRuns:runs,
    scope:evidence.evidence_scope,verdict:evidence.status,remaining:evidence.remaining||[],
    message:`후처리 도구 시험: Windows ${runs[0].tests}개 · Linux ${runs[1].tests}개 로그·해시 확인. 전체 모델과 Linux 보호 검사는 미완료입니다.`};
}

function nativeModelEvidence(evidence, file, root) {
  const names=evidence.action==='shipped'?['shipped-small3']:evidence.action==='pair'?['DrainTerminates','CallerReturns']:null;
  if(!names||path.basename(file)!==evidence.action+'-readback.json'||evidence.full_conditions_completed!==1||evidence.final_owned_active!==0
      ||evidence.per_phase_closure_guard!==true||evidence.whole_task_or_product_pass!==false
      ||evidence.minimum_ram!=='NOT_VERIFIED'||evidence.linux_source_postcheck!=='NOT_EVALUATED'
      ||evidence.current_source_commit_binding!=='NOT_EVALUATED')throw new Error('Native readback scope differs');
  const work=path.resolve(evidence.work),realWork=fs.realpathSync(work),max=64*1024*1024;
  if(!inside(root,realWork))throw new Error('Native work outside evidence root');
  const load=(name,pin)=>{
    const real=fs.realpathSync(name);
    if(!inside(root,real)||!fs.statSync(real).isFile()||fs.statSync(real).size>max)throw new Error('Native metadata path refused');
    const bytes=fs.readFileSync(real);
    if(bytes.length>max||!/^[a-f0-9]{64}$/.test(pin||'')||digest(bytes)!==pin)throw new Error('Native raw hash differs');
    return bytes.toString('utf8').replace(/^\uFEFF/,'');
  };
  const contract=JSON.parse(load(path.join(path.dirname(file),'contract.json'),evidence.contract_sha256));
  if(path.resolve(contract.works?.[evidence.action]||'')!==work)throw new Error('Native contract/work differs');
  const consumers=Object.entries(contract.source_pins||{}).filter(([name])=>path.win32.basename(name)==='audit_rehash.py');
  if(consumers.length!==1||consumers[0][1]!==evidence.consumer_sha256
      ||!/^[a-f0-9]{64}$/.test(evidence.consumer_sha256||''))throw new Error('Native consumer binding differs');
  const raw=name=>{const requested=path.join(work,name);return load(requested,evidence.evidence_sha256?.[requested]);};
  const main=JSON.parse(raw('candidate-result.json')),outer=JSON.parse(raw('outer-owned-job-result.json'));
  if(main.status!=='CAPTURED_REQUIRES_INDEPENDENT_READBACK'||main.action!==evidence.action
      ||main.contract_sha256!==evidence.contract_sha256||main.errors?.length!==0||main.automatic_retries!==0
      ||main.checkpoint_recovery!==false||outer.status!=='PASS'||outer.actual_exit_code!==0
      ||outer.errors?.length!==0||outer.termination_requested!==false||outer.job_drain?.idle_confirmed!==true
      ||outer.job_after_cleanup?.length!==3||outer.job_after_cleanup[1]!==0||outer.job_after_cleanup[2]!==0)
    throw new Error('Native terminal records incomplete');
  if(JSON.stringify(evidence.stages?.map(s=>s.name))!==JSON.stringify(['flags','sizing',...names])
      ||evidence.stages.some(s=>s.actual_exit!==0)||JSON.stringify(main.cases?.map(s=>s.name))!==JSON.stringify(names))
    throw new Error('Native phase set differs');
  const counts=[];
  for(const [index,name] of names.entries()){
    const stage=evidence.stages[index+2],cfg=contract.cases?.[name],observed=stage.observed;
    if(!cfg||!Number.isSafeInteger(stage.memory_samples)||stage.memory_samples<=0
        ||!Array.isArray(observed)||observed.length!==3||!observed.every(Number.isSafeInteger)
        ||observed[0]<observed[1]||observed[1]<=0||observed[2]!==0
        ||(cfg.distinct!==null&&cfg.distinct!==observed[1])
        ||JSON.stringify(main.cases[index].final_counts)!==JSON.stringify(observed))throw new Error('Native counts differ');
    const execution=JSON.parse(raw(name+'/execution-result.json')),held=JSON.parse(raw(name+'/final-held-memory.json'));
    const log=raw(name+'/stdout-stderr.log');
    if(execution.actual_java_exit!==0||execution.reason!==null||!(execution.elapsed_seconds>0&&execution.elapsed_seconds<cfg.seconds)
        ||execution.log_sha256!==digest(Buffer.from(log))||held.available!==true||held.actual_exit!==0||held.errors?.length!==0)
      throw new Error('Native child did not complete');
    for(const [field,cap] of [['peak_resident_bytes','resident_cap_bytes'],['peak_commit_bytes','private_commit_cap_bytes']]){
      if(!Number.isSafeInteger(contract.policy?.[cap])||contract.policy[cap]<=0
          ||!Number.isSafeInteger(stage[field])||stage[field]<=0||stage[field]>contract.policy[cap]
          ||held.memory?.[field]!==stage[field])throw new Error('Native memory scope differs');
    }
    const terminal=[...log.matchAll(/^([0-9,]+) states generated, ([0-9,]+) distinct states found, ([0-9,]+) states left on queue\.\r*$/gm)];
    const temporal=[...log.matchAll(/^Checking (\d+) branches of temporal properties for the complete state space with ([0-9,]+) total distinct states at /gm)];
    if(terminal.length!==1||JSON.stringify(terminal[0].slice(1).map(s=>Number(s.replaceAll(',',''))))!==JSON.stringify(observed)
        ||temporal.length!==1||Number(temporal[0][1])!==cfg.branches
        ||(cfg.temporal_distinct!==null&&Number(temporal[0][2].replaceAll(',',''))!==cfg.temporal_distinct)
        ||!log.includes('Finished checking temporal properties')||!log.includes('Model checking completed. No error has been found.')
        ||/^Error:|OutOfMemoryError|Starting recovery from checkpoint|Exception in thread/m.test(log))throw new Error('Native model log incomplete');
    counts.push(observed[1]);
  }
  if(counts.some(n=>n!==counts[0]))throw new Error('Native singleton domains differ');
  return {status:'verified',kind:'native-model-condition',native:null,formal:[],
    modelCondition:{action:evidence.action,cases:names},verdict:evidence.status,
    scope:'해당 action의 원래 전체 모델 검산 기록입니다. 전체 자원·graph를 이 화면에서 다시 검사하는 기능은 아닙니다.',
    remaining:['다른 원래 조건의 완료 여부는 최근 개발 기록을 확인하세요.','현재 소스·Linux·커밋 결합과 전체 모델의 완료 판정','PC 전체의 실측 최소 RAM'],
    message:`${evidence.action} 전체 모델 검산 기록 확인 (${names.join(', ')}). 전체 모델과 최소 RAM은 미완료입니다.`};
}

function latestEvidence(progress, evidenceRoot) {
  const matches=[...progress.matchAll(/\]\(([^)\r\n]*(?:verification[^)\r\n]*|(?:shipped|pair)-readback)\.json)\)/g)];
  if (!matches.length) return {status:'unavailable',message:'연결된 검증 기록이 없습니다.'};
  const candidate=path.resolve(matches.at(-1)[1]);
  if (!inside(path.resolve(evidenceRoot),candidate)) {
    const runs=path.join(workspace.workRoot(),'runs');
    if (inside(runs,candidate)) evidenceRoot=runs;
  }
  if (!inside(path.resolve(evidenceRoot),candidate)) return {status:'unavailable',message:'검증 기록의 허용 경로를 확인할 수 없습니다.'};
  try {
    const real=fs.realpathSync(candidate), root=fs.realpathSync(evidenceRoot);
    if (!inside(root,real)) throw new Error('outside evidence root');
    if(fs.statSync(real).size>64*1024*1024)throw new Error('Evidence receipt too large');
    const bytes=fs.readFileSync(real), evidence=JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/,''));
    if(/^(shipped|pair)-readback\.json$/.test(path.basename(real))){
      const match=matches.at(-1),line=progress.slice(match.index+match[0].length).split(/\r?\n/,1)[0];
      const pin=line.match(/\bSHA256\s+`([a-f0-9]{64})`/)?.[1];
      if(pin!==digest(bytes)||evidence.status!=='CANDIDATE_NATIVE_CONDITIONS_VERIFIED_REQUIRES_SOURCE_POSTCHECK')throw new Error('Pinned native readback required');
      return {...nativeModelEvidence(evidence,real,root),file:real,sha256:pin};
    }
    if(evidence.status==='POSTCHECK_BOUNDARIES_VERIFIED_ACTUAL_LARGE_AND_LINUX_GATES_PENDING'){
      return {...postcheckToolEvidence(evidence,real,root),file:real,sha256:digest(bytes)};
    }
    if (['sfl-memory-observation-verification-v1','sfl-owner-memory-observation-verification-v1'].includes(evidence.schema)) {
      return {status:'verified',kind:'memory-observation',file:real,sha256:digest(bytes),
        native:null,measurement:memoryObservation(evidence,root),scope:evidence.scope,
        remaining:evidence.remaining||[],message:'계측 배치 해시와 비교 기록 확인'};
    }
    const native=evidence.native;
    const logPath=real.replace(/verification[^/\\]*\.json$/,'regression-r2.log');
    // The receipt identifies its log by hash; find only same-directory regression logs.
    let nativeLog=null;
    if (native?.log_sha256) {
      const logs=fs.readdirSync(path.dirname(real)).filter(n=>/regression[^/\\]*\.log$/.test(n));
      const preferred=[path.basename(logPath),...logs.filter(n=>n!==path.basename(logPath))];
      for (const name of preferred) {
        const file=path.join(path.dirname(real),name);
        if (!fs.existsSync(file)||fs.statSync(file).size>4*1024*1024) continue;
        if (!inside(root,fs.realpathSync(file))) continue;
        const contents=fs.readFileSync(file);
        if (digest(contents)===String(native.log_sha256).toLowerCase()) {nativeLog=contents.toString('utf8');break;}
      }
    }
    const run=nativeLog?.match(/Ran (\d+) tests? in ([\d.]+)s/);
    const ok=!!(run&&native.exit_code===0&&/^OK(?:\s*\([^\n]*\))?\s*$/m.test(nativeLog));
    const skipped=nativeLog?.match(/skipped=(\d+)/);
    const formal=Object.entries(evidence.formal||{}).map(([name,item])=>({name,exitCode:item.exit_code}));
    return {status:ok?'verified':'unconfirmed',file:real,sha256:digest(bytes),scope:evidence.scope||null,
      verdict:evidence.verification_status||null,
      native:run?{tests:Number(run[1]),seconds:Number(run[2]),skipped:skipped?Number(skipped[1]):0,
        exitCode:native.exit_code,completedAt:native.completed_at||native.completed,logHashVerified:true}:null,
      formal,remaining:evidence.remaining||[],message:ok?'검산된 범위 검증 기록':'원본 로그와 통과 결과를 확인하지 못했습니다.'};
  } catch {return {status:'unavailable',file:candidate,message:'검증 기록을 읽거나 검산할 수 없습니다.'};}
}

function evidenceText(root, file, limit, tail = false) {
  try {
    const real=fs.realpathSync(file);
    if (!inside(root, real)) return null;
    const fd=fs.openSync(real,'r');
    try {
      const info=fs.fstatSync(fd), {size,mtimeMs}=info;
      if (!info.isFile() || (!tail && size > limit)) return null;
      const offset=tail?Math.max(0,size-limit):0;
      const bytes=Buffer.alloc(size-offset);
      const length=fs.readSync(fd,bytes,0,bytes.length,offset);
      let text=bytes.toString('utf8',0,length);
      if (offset) {
        const firstLineEnd=text.indexOf('\n');
        text=firstLineEnd<0?'':text.slice(firstLineEnd+1);
      }
      return {text,mtimeMs};
    } finally {fs.closeSync(fd);}
  } catch {return null;}
}

function jsonRecord(source) {
  try {return JSON.parse(source?.text);}
  catch {return null;}
}

function readProgress(root, file) {
  const source=evidenceText(root,file,64*1024,true);
  if (!source) return null;
  // TLC omits the rates from the last exploration record before checking temporal properties.
  const pattern=/^Progress\(\d+\) at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d): [\d,]+ states generated(?: \([^\r\n]+\))?, ([\d,]+) distinct states found(?: \([^\r\n]+\))?, ([\d,]+) states left on queue\.\r?$/gm;
  const points=[];
  for (const [,loggedAt,total,waiting] of source.text.matchAll(pattern)) {
    const at=Date.parse(loggedAt.replace(' ','T')+'+09:00');
    const distinct=Number(total.replaceAll(',','')), queued=Number(waiting.replaceAll(',',''));
    if (!Number.isFinite(at) || !Number.isSafeInteger(distinct) || !Number.isSafeInteger(queued) || queued>distinct) continue;
    const point={at,loggedAt,distinct,queued,processed:distinct-queued};
    const previous=points.at(-1);
    if (previous && point.at===previous.at) {
      if (point.distinct>=previous.distinct && point.processed>=previous.processed) points[points.length-1]=point;
      continue;
    }
    if (previous && (point.at<previous.at || point.distinct<previous.distinct || point.processed<previous.processed)) points.length=0;
    points.push(point);
  }
  const last=points.at(-1);
  if (!last) return null;
  const recent=points.filter(point=>point.at>=last.at-30*60_000);
  const first=recent[0], minutes=(last.at-first.at)/60_000;
  const processed=last.processed-first.processed;
  return {last,delayed:Date.now()-source.mtimeMs>180_000,history:recent,
    change:minutes>0?{minutes,processed,discovered:last.distinct-first.distinct,queued:last.queued-first.queued}:null,
    backlogMinutes:minutes>=5 && processed>0?Math.ceil(last.queued*minutes/processed):null};
}

function restoreProgress(log, domain) {
  if (!log || !domain || /^Recovery completed\./m.test(log)) return null;
  const marker=/^SFL_RESTORE_PROGRESS graph=0 stage=(index|frontier) records=(\d+) total=(\d+) bytes=(\d+) limit=(\d+)\r?\n/gm;
  let latest=null;
  for (const [,stage,count,bound,consumed,limit] of log.matchAll(marker)) {
    const records=Number(count), total=Number(bound), bytes=Number(consumed);
    if (total!==domain.records || Number(limit)!==domain.bytes ||
        !Number.isSafeInteger(records) || records<=0 || records>total ||
        bytes!==16*records+4*Math.max(0,records-domain.shortRecords)) continue;
    if (latest?.stage==='frontier' && stage==='index') continue;
    if (latest?.stage===stage && (records<latest.records || bytes<latest.bytes)) continue;
    latest={stage,records,total,bytes};
  }
  return latest;
}

function liveSample(root, phase, owned) {
  const ledger=evidenceText(root,path.join(phase,'memory-observation-ledger.jsonl'),16*1024,true);
  if (!ledger || !owned || !Number.isSafeInteger(owned.pid)) return null;
  const birth=owned.source.text.match(/"created_filetime"\s*:\s*(\d+)/)?.[1];
  if (!birth) return null;
  for (const line of ledger.text.trim().split(/\r?\n/).slice(-8).reverse()) {
    const row=jsonRecord({text:line});
    if (row?.status!=='SELECTED' || row.pid!==owned.pid || !Number.isSafeInteger(row.sequence) ||
        line.match(/"created_filetime"\s*:\s*(\d+)/)?.[1]!==birth) continue;
    const identities=row.identity_observations;
    if (!Array.isArray(identities) || identities.length<2 ||
        !identities.every(value=>value?.pid===row.pid && value.times?.created===owned.created_filetime && value.times.exited===0)) continue;
    const file=evidenceText(root,path.join(phase,'owned-memory-'+row.sequence+'.json'),16*1024);
    const memory=jsonRecord(file);
    if (memory?.pid!==row.pid || file.text.match(/"created_filetime"\s*:\s*(\d+)/)?.[1]!==birth ||
        typeof memory.resource_sample_path!=='string') continue;
    const samples=path.join(phase,'resource-samples');
    const number=path.basename(memory.resource_sample_path);
    if (path.relative(samples,memory.resource_sample_path)!==number || !/^\d+\.json$/.test(number)) continue;
    const sample=jsonRecord(evidenceText(root,path.join(samples,number),32*1024));
    const at=Date.parse(sample?.utc);
    if (sample?.sample_complete!==true || !Number.isFinite(at) || at>Date.now()+5_000 || at<owned.created*1000) continue;
    const valid=value=>Number.isSafeInteger(value) && value>=0?value:null;
    return {at:new Date(at).toISOString(),fresh:Date.now()-at<=20_000,
      freeMemory:valid(sample.host_available_bytes),commitMargin:valid(sample.system_commit_available_bytes)};
  }
  return null;
}

function stageEvidence(root, directory, condition, action, saved = null) {
  const work=path.join(root,directory), phase=path.join(work,condition);
  const outerFile=evidenceText(work,path.join(work,saved?'outer-resume-result.json':'outer-owned-job-result.json'),64*1024);
  const outer=jsonRecord(outerFile), executionPath=path.join(phase,'execution-result.json');
  const executionFile=evidenceText(phase,executionPath,64*1024), execution=jsonRecord(executionFile);
  const candidate=jsonRecord(evidenceText(work,path.join(work,saved?'resume-result.json':'candidate-result.json'),64*1024));
  const ownedSource=evidenceText(phase,path.join(phase,'owned-process.json'),16*1024);
  const owned=jsonRecord(ownedSource);
  const startDate=new Date(Number.isFinite(owned?.created)?owned.created*1000:NaN);
  const startedAt=Number.isFinite(startDate.getTime())?startDate.toISOString():null;
  const log=path.join(phase,'stdout-stderr.log');
  const progress=readProgress(phase,log);
  const recoveryLog=saved&&!progress?evidenceText(phase,log,64*1024,true)?.text:null;
  const restoration=restoreProgress(recoveryLog,saved?.pointers);
  const restoring=recoveryLog?.split(/\r?\n/).includes(`Starting recovery from checkpoint ${saved.checkpoint}\\`) &&
    !/^Recovery completed\./m.test(recoveryLog);
  const ended=Number.isInteger(execution?.actual_java_exit);
  const closed=Number.isInteger(outer?.actual_exit_code) && outer.job_after_cleanup?.[1]===0 && outer.job_drain?.idle_confirmed===true;
  const resultMatches=saved?candidate?.scope==='ORIGINAL_DRAIN_CHECKPOINT_CONTINUATION' &&
    (!saved.r2Binding || candidate.r2_binding_sha256===saved.r2Binding) &&
    candidate.staged_receipt_sha256===saved.sha256 && candidate.execution?.log_sha256===execution?.log_sha256:
    candidate?.action===action && Array.isArray(candidate.cases) &&
    candidate.cases.some(item=>item?.name===condition && item.final_counts?.[2]===0);
  const pass=closed && outer.actual_exit_code===0 && execution?.actual_java_exit===0 &&
    execution.reason===null && resultMatches && candidate.contract_sha256===STAGED_CONTRACT &&
    candidate.status==='CAPTURED_REQUIRES_INDEPENDENT_READBACK';
  const receipt=jsonRecord(evidenceText(root,path.join(root,STAGED_RECEIPTS,action+'-linux-readback.json'),64*1024));
  const verified=!saved && pass && receipt?.contract_sha256===STAGED_CONTRACT && receipt.action===action &&
    receipt.property===condition && receipt.work===work &&
    receipt.status==='ORIGINAL_STAGE_READ_BACK_REQUIRES_PAIR_AND_SOURCE_GATES' && receipt.counts?.[2]===0;
  const failure=(ended && execution.actual_java_exit!==0) || (closed && outer.actual_exit_code!==0);
  const endedAt=ended||closed?new Date((executionFile||outerFile).mtimeMs).toISOString():null;
  const reason=failure?String(execution?.reason || candidate?.errors?.[0] || outer?.errors?.[0] || '').slice(0,360):null;
  return {condition,progress,startedAt,ended,endedAt,outerRecorded:Boolean(outerFile),pass,verified,failure,reason,
    restoring:restoring||Boolean(restoration),restoration,saved,
    sample:startedAt?liveSample(phase,phase,{...owned,source:ownedSource}):null};
}

function recentNativeSample(phase, ownedSource, owned) {
  const birth=ownedSource?.text.match(/"created_filetime"\s*:\s*(\d+)/)?.[1];
  if (!birth || !Number.isSafeInteger(owned.pid) || !Number.isFinite(owned.created)) return null;
  const directory=path.join(phase,'resource-samples');
  const exists=index=>fs.existsSync(path.join(directory,index+'.json'));
  if (!exists(0)) return null;
  // The launcher writes contiguous sample numbers. Bound lookups on long runs.
  let first=0,last=1;
  while (last<262144 && exists(last)) {first=last;last*=2;}
  while (last-first>1) {
    const between=Math.floor((first+last)/2);
    if (exists(between)) first=between; else last=between;
  }
  for (let index=first;index>=Math.max(0,first-2);index--) {
    const resource=path.join(directory,index+'.json');
    const memoryFile=evidenceText(phase,path.join(phase,'owned-memory-'+(index+1)+'.json'),16*1024);
    const memory=jsonRecord(memoryFile), sample=jsonRecord(evidenceText(phase,resource,32*1024));
    if (memory?.pid!==owned.pid || memoryFile.text.match(/"created_filetime"\s*:\s*(\d+)/)?.[1]!==birth ||
        typeof memory.resource_sample_path!=='string' || path.relative(resource,memory.resource_sample_path)!=='') continue;
    const at=Date.parse(sample?.utc);
    if (sample?.sample_complete!==true || !Number.isFinite(at) || at<Date.now()-180_000 ||
        at>Date.now()+5_000 || at<owned.created*1000) continue;
    const valid=value=>Number.isSafeInteger(value) && value>=0?value:null;
    return {at:new Date(at).toISOString(),fresh:Date.now()-at<=20_000,
      freeMemory:valid(sample.host_available_bytes),commitMargin:valid(sample.system_commit_available_bytes)};
  }
  return null;
}

function fullCandidateProgress(repoRoot) {
  const work=path.join(repoRoot,FULL_MODEL_WORK,'full'), phase=path.join(work,'direct5');
  const scope=jsonRecord(evidenceText(repoRoot,path.join(work,'scope.json'),32*1024));
  const cfg=evidenceText(repoRoot,path.join(work,'inputs','case.cfg'),16*1024);
  if (scope?.scope!=='FULL_HEALTHY_DIRECT5_OBSERVER_COMPACT_CANDIDATE' ||
      scope.full_equivalence!=='NOT_VERIFIED' || scope.original_obligations?.invariants!==16 ||
      JSON.stringify(scope.original_obligations.temporal_properties)!=='["DrainTerminates","CallerReturns"]' ||
      !cfg || digest(cfg.text)!==scope.inputs?.['case.cfg']) return null;
  if (!/^  Items = 5\r?$/m.test(cfg.text) || !/^  Sources = 3\r?$/m.test(cfg.text) ||
      !/^PROPERTIES DrainTerminates CallerReturns\r?$/m.test(cfg.text)) return null;
  const ownedFile=evidenceText(repoRoot,path.join(phase,'owned-process.json'),16*1024), owned=jsonRecord(ownedFile);
  const startDate=new Date(Number.isFinite(owned?.created)?owned.created*1000:NaN);
  if (!Number.isFinite(startDate.getTime()) || !Array.isArray(owned.argv) || !owned.argv.includes('tlc2.TLC') ||
      owned.argv.at(-1)!==path.join(work,'inputs','ObserverCompact.tla')) return null;
  const startedAt=startDate.toISOString(), sample=recentNativeSample(phase,ownedFile,owned);
  const log=path.join(phase,'stdout-stderr.log'), progress=readProgress(phase,log);
  const tail=evidenceText(phase,log,64*1024,true)?.text??'';
  const checkpoints=[...tail.matchAll(/^Checkpointing completed at \((\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\)\r?$/gm)];
  const exitFile=evidenceText(phase,path.join(phase,'execution-result.json'),64*1024), execution=jsonRecord(exitFile);
  const outerFile=evidenceText(repoRoot,path.join(repoRoot,FULL_MODEL_WORK,'outer-full.json'),64*1024);
  const outer=jsonRecord(outerFile);
  const ended=Number.isInteger(execution?.actual_java_exit) || Boolean(outerFile && Number.isInteger(outer?.actual_exit_code));
  const endedAt=ended?new Date((exitFile||outerFile).mtimeMs).toISOString():null;
  const failed=ended && (Boolean(execution?.reason) || (execution && execution.actual_java_exit!==0) ||
    (outer && outer.actual_exit_code!==0));
  const finalCounts=tail.match(/^[\d,]+ states generated, ([\d,]+) distinct states found, 0 states left on queue\.\r?$/m);
  const completedDistinct=finalCounts?Number(finalCounts[1].replaceAll(',','')):NaN;
  const nativePass=ended && !failed && execution?.actual_java_exit===0 && Number.isSafeInteger(completedDistinct) &&
    /^Model checking completed\. No error has been found\.\r?$/m.test(tail) &&
    tail.includes('Finished checking temporal properties');
  const temporal=!ended && tail.includes('Checking 2 branches of temporal properties for the complete state space');
  const p=nativePass?{...progress?.last,distinct:completedDistinct,queued:0,processed:completedDistinct}:progress?.last;
  let diskFree=null;
  try {const disk=fs.statfsSync(phase);diskFree=disk.bavail*disk.bsize;}
  catch {/* Runtime disk capacity is optional. */}
  return {condition:'direct5 · 두 종료 조건',loggedAt:p?.loggedAt??null,distinct:p?.distinct??null,queued:p?.queued??null,
    logStatus:ended?'terminal-recorded':progress?.delayed?'delayed':progress?'recent':'unavailable',
    runtime:{combined:true,startedAt,endedAt,sample,diskFree,limits:RUNTIME_LIMITS,
      checkpointAt:checkpoints.at(-1)?.[1]??null,
      processed:p?.processed??null,history:progress?.history??[],change:progress?.change??null,
      backlogMinutes:sample?.fresh&&!ended&&!temporal&&!progress?.delayed?progress?.backlogMinutes??null:null,
      failure:failed?{at:endedAt,reason:String(execution?.reason||'실행 종료 코드 '+(execution?.actual_java_exit??outer.actual_exit_code)).slice(0,360)}:null,
      stages:{fullRun:failed?'failed':nativePass?'done':'current',readback:nativePass?'current':'waiting',final:'waiting'},
      phase:failed?'failed':nativePass?'final-review':ended?'finalizing':
        sample?.fresh?(temporal?'temporal':'running'):'unknown'}};
}

function stagedModelProgress(repoRoot, evidenceRoot, taskStatus) {
  let root;
  try {root=fs.realpathSync(evidenceRoot);}
  catch {return null;}
  const [caller,originalDrain]=STAGED_MODEL_WORK.map(([condition,directory],index)=>stageEvidence(root,directory,condition,index===0?'caller':'drain'));
  const work=path.join(repoRoot,RESUMED_DRAIN_WORK);
  const stageFile=evidenceText(repoRoot,path.join(work,'checkpoint-stage-receipt.json'),64*1024);
  const stage=jsonRecord(stageFile);
  const isStaged=stage?.status==='STAGED_SAVED_PREFIX' && stage.files===7020 && stage.prefix_bytes===79710570773 &&
    stage.checkpoint===path.join(work,'checkpoint');
  const saved=isStaged?{sha256:digest(stageFile.text),checkpoint:stage.checkpoint,
    processed:356351112,queued:57350084,pointers:RESUMED_DRAIN_POINTERS}:null;
  const resumed=saved?stageEvidence(repoRoot,RESUMED_DRAIN_WORK,'DrainTerminates','drain',saved):null;
  const r2=saved?stageEvidence(repoRoot,RESUMED_DRAIN_R2,'DrainTerminates','drain',{...saved,r2Binding:RESUMED_R2_BINDING}):null;
  const drain=[r2,resumed].find(run=>run&&(run.startedAt||run.outerRecorded))??originalDrain;
  const active=(caller.startedAt||caller.progress||caller.outerRecorded)?caller:drain;
  if (!active.progress && !active.startedAt && !active.outerRecorded) return null;
  const done=taskStatus==='done' && drain.verified && caller.verified;
  let diskFree=null;
  try {const disk=fs.statfsSync(root);diskFree=disk.bavail*disk.bsize;}
  catch {/* Disk capacity is optional when the volume cannot be queried. */}
  const p=active.progress;
  return {condition:active.condition,loggedAt:p?.last.loggedAt??null,distinct:p?.last.distinct??null,queued:p?.last.queued??null,
    logStatus:active.outerRecorded?'terminal-recorded':p?.delayed?'delayed':p?'recent':'unavailable',
    runtime:{startedAt:active.startedAt,endedAt:active.endedAt,sample:active.sample,diskFree,limits:RUNTIME_LIMITS,
      processed:p?.last.processed??null,history:p?.history??[],change:p?.change??null,
      saved:active.saved&&!p?{processed:active.saved.processed,queued:active.saved.queued}:null,
      restoration:active.restoration,
      backlogMinutes:active.sample?.fresh && !active.ended && !active.outerRecorded && !p?.delayed?p?.backlogMinutes??null:null,
      failure:active.failure?{at:active.endedAt,reason:active.reason}:null,
      stages:{drain:drain.pass?'done':drain.failure?'failed':drain.startedAt||drain.progress?'current':'waiting',
        drainReview:drain.verified?'done':drain.pass?'current':'waiting',
        caller:caller.pass?'done':caller.failure?'failed':caller.startedAt||caller.progress?'current':'waiting',
        final:done?'done':caller.pass?'current':'waiting'},
      phase:done?'complete':active.failure?'failed':caller.pass?'final-review':
        drain.verified && active===drain?'caller-wait':drain.pass && active===drain?'drain-review':
        active.ended?'finalizing':active.sample?.fresh?(active.restoring?'restoring':'running'):'unknown'}};
}

function snapshot(repoRoot,evidenceRoot,readGit=gitInfo,tag='master') {
  const legacy=tag==='master';
  const sources=legacy?SOURCES:{tasks:SOURCES.tasks};
  const text=Object.fromEntries(Object.entries(sources).map(([key,file])=>[key,read(path.join(repoRoot,file))]));
  const source=JSON.parse(text.tasks);
  const projects=listProjects(source);
  const project=projects.find(p=>p.tag===tag);
  if(!project)throw Error('등록되지 않은 플랜입니다.');
  const tasks=parseTasks(source,tag), subs=tasks.flatMap(t=>t.subtasks);
  const counts={total:subs.length,done:0,'in-progress':0,pending:0,other:0};
  for (const s of subs) {if (['done','in-progress','pending'].includes(s.status)) counts[s.status]++;else counts.other++;}
  const groups=legacy?PHASES:tasks.map(t=>({id:'T'+t.id,title:t.title,taskIds:[t.id]}));
  const phases=groups.map(p=>{
    const children=tasks.filter(t=>p.taskIds.includes(t.id)), items=children.flatMap(t=>t.subtasks);
    if (children.length!==p.taskIds.length) throw new Error(`${p.id} 작업 연결을 확인해 주세요.`);
    const done=items.filter(s=>s.status==='done').length;
    const status=children.every(t=>t.status==='done')?'done':children.some(t=>t.status==='in-progress')?'in-progress':
      children.some(t=>t.status==='blocked')?'blocked':'pending';
    return {...p,status,total:items.length,done,remaining:items.length-done};
  });
  const taskSource=path.join(repoRoot,SOURCES.tasks), git=readGit(repoRoot);
  const current=subs.filter(s=>s.status==='in-progress');
  if(!legacy){
    const ready=tasks.filter(t=>['pending','in-progress'].includes(t.status)&&t.dependencies.every(id=>tasks.some(x=>x.id===id&&x.status==='done')))
      .flatMap(t=>t.subtasks.filter(s=>['pending','in-progress'].includes(s.status)&&
        s.dependencies.every(id=>t.subtasks.some(x=>x.id===id&&x.status==='done'))));
    const actionable=ready.filter(s=>s.status==='in-progress');
    const next=actionable[0]||ready[0];
    const updatedAt=fs.statSync(taskSource).mtime.toISOString();
    return {schema:'sfl-taskmaster-dashboard-v1',observedAt:new Date().toISOString(),repoRoot,tag,projects,
      revision:digest(JSON.stringify({tag,text,git})),git,counts,phases,tasks,current:actionable,
      readyTaskIds:ready.map(s=>s.id),nextAction:next?.title||null,latestTitle:project.title,
      activityUpdatedAt:updatedAt,modelProgress:null,evidence:{status:'unavailable'},
      separateIssues:[],documents:[],source:{file:SOURCES.tasks,sha256:digest(text.tasks),updatedAt}};
  }
  const next=text.remaining.match(/\*\*바로 다음 작업:\*\*([^\n]+)/)?.[1]?.trim()||null;
  const latestTitle=[...text.progress.matchAll(/^## (.+)$/gm)].filter(m=>m[1]!=='현재 상태').at(-1)?.[1]||null;
  const activityUpdatedAt=fs.statSync(path.join(repoRoot,SOURCES.progress)).mtime.toISOString();
  const releaseModelTask=subs.find(task=>task.id==='11.2' && typeof task.details==='string' &&
    task.details.includes('DrainTerminates') && task.details.includes('CallerReturns'));
  const modelTaskId=releaseModelTask?.id??'8.3';
  const modelStatus=subs.find(task=>task.id===modelTaskId)?.status;
  const modelProgress=releaseModelTask||['in-progress','blocked','done'].includes(modelStatus)?
    (releaseModelTask?fullCandidateProgress(repoRoot):null)??stagedModelProgress(repoRoot,evidenceRoot,modelStatus):null;
  const structureRevision=digest(JSON.stringify({text,git,activityUpdatedAt}));
  return {schema:'sfl-taskmaster-dashboard-v1',observedAt:new Date().toISOString(),repoRoot,tag,projects,
    structureRevision,revision:digest(JSON.stringify({structureRevision,modelProgress})),
    git,counts,phases,tasks,current,nextAction:next,modelTaskId,modelProgress,
    latestTitle,activityUpdatedAt,evidence:latestEvidence(text.progress,evidenceRoot),
    separateIssues:text.remaining.includes('A01')?[{id:'A01',title:'설정 주기 불일치',status:'별도 감사 항목',note:'Task Master 하위 단계 집계에 포함되지 않습니다. 미완료 목록에서 관리합니다.'}]:[],
    source:{file:SOURCES.tasks,sha256:digest(text.tasks),updatedAt:fs.statSync(taskSource).mtime.toISOString()},
    documents:Object.entries(SOURCES).filter(([key])=>key!=='tasks').map(([id,file])=>({id,file,url:`/document/${id}`}))};
}

function createServer({repoRoot=path.resolve(__dirname,'../..'),evidenceRoot=path.join(process.env.USERPROFILE||process.env.HOME,'Desktop','SmartFactory'),readGit=gitInfo}={}) {
  return http.createServer((req,res)=>{
    res.setHeader('Cache-Control','no-store');
    res.setHeader('X-Content-Type-Options','nosniff');
    res.setHeader('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'");
    const port=req.socket.localPort;
    if (![`127.0.0.1:${port}`,`localhost:${port}`].includes(req.headers.host)) {res.writeHead(403);res.end('Local access only');return;}
    if (req.headers.origin&&!['http://127.0.0.1:'+port,'http://localhost:'+port].includes(req.headers.origin)) {res.writeHead(403);res.end('Origin refused');return;}
    if (req.method!=='GET') {res.writeHead(405,{Allow:'GET'});res.end('Read only');return;}
    const url=new URL(req.url,'http://127.0.0.1');
    if (url.pathname==='/api/storage') {
      try {
        const state=workspace.status();
        res.writeHead(200,{'Content-Type':'application/json; charset=utf-8'});
        res.end(JSON.stringify(state));
      } catch {
        res.writeHead(503);res.end('Storage unavailable');
      }
      return;
    }
    if (url.pathname==='/api/state'||url.pathname==='/api/projects') {
      try {
        const body=JSON.stringify(url.pathname==='/api/projects'
          ?listProjects(JSON.parse(read(path.join(repoRoot,SOURCES.tasks))))
          :snapshot(repoRoot,evidenceRoot,readGit,url.searchParams.get('project')??'master'));
        res.writeHead(200,{'Content-Type':'application/json; charset=utf-8'});res.end(body);}
      catch (error) {res.writeHead(503,{'Content-Type':'application/json; charset=utf-8'});res.end(JSON.stringify({error:'SOURCE_UNAVAILABLE',message:error.message}));}
      return;
    }
    if (url.pathname==='/'||url.pathname==='/index.html') {
      res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});res.end(fs.readFileSync(path.join(__dirname,'index.html')));return;
    }
    const key=url.pathname.replace(/^\/document\//,'');
    if (url.pathname.startsWith('/document/')&&key!=='tasks'&&Object.hasOwn(SOURCES,key)) {
      try {
        const doc=read(path.join(repoRoot,SOURCES[key]));
        res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});
        res.end(`<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${escape(SOURCES[key])}</title><style>body{max-width:1050px;margin:40px auto;padding:0 24px;color:#19332f;background:#f7f8f6;font:15px/1.8 'Malgun Gothic',sans-serif}a{color:#176c55}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}header{position:sticky;top:0;background:#f7f8f6;padding:14px 0;border-bottom:1px solid #ccd8d3}</style><header><a href="/">← 구현 현황으로</a> · ${escape(SOURCES[key])}</header><pre>${escape(doc)}</pre></html>`);
      } catch {res.writeHead(404);res.end('Document unavailable');}
      return;
    }
    res.writeHead(404);res.end('Not found');
  });
}

if (require.main===module) {
  const index=process.argv.indexOf('--port'), port=index<0?8766:Number(process.argv[index+1]);
  if (!Number.isInteger(port)||port<1||port>65535) throw new Error('Invalid port');
  const server=createServer();
  server.on('error',error=>{console.error(error.message);process.exitCode=1;});
  server.listen(port,'127.0.0.1',()=>console.log(`Task Master dashboard: http://127.0.0.1:${port}/ (read only)`));
}
module.exports={createServer,snapshot,parseTasks,PHASES};
