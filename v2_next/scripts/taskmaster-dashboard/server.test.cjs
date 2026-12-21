'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const crypto=require('node:crypto');
const http=require('node:http');
const {execFileSync}=require('node:child_process');
const {createServer}=require('./server.cjs');
const hash=value=>crypto.createHash('sha256').update(value).digest('hex');

async function fixture(t,realGit=false) {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'sfl-task-dashboard-'));
  t.after(()=>{
    const resolved=fs.realpathSync(root), temp=fs.realpathSync(os.tmpdir());
    assert.equal(path.dirname(resolved),temp);
    assert.ok(path.basename(resolved).startsWith('sfl-task-dashboard-'));
    fs.rmSync(resolved,{recursive:true,force:true});
  });
  const files={tasks:'.taskmaster/tasks/tasks.json',remaining:'docs/04-report/http-persistence-integrity-remaining-20261028.report.md',
    progress:'docs/04-report/http-persistence-taskmaster-progress-20261028.report.md',plan:'docs/01-plan/features/http-persistence-taskmaster-20261028.plan.md',requirements:'.taskmaster/docs/remaining-work.prd.md'};
  const tasks=Array.from({length:12},(_,i)=>({id:String(i+1),title:`[U05] Task ${i+1}`,status:i<6?'done':i===6?'in-progress':'pending',
    dependencies:[],subtasks:[{id:1,title:i===6?'<script>window.attack=true</script>':'Subtask',status:i<6?'done':i===6?'in-progress':'pending'}]}));
  for (const [key,file] of Object.entries(files)) {
    const name=path.join(root,file);fs.mkdirSync(path.dirname(name),{recursive:true});
    fs.writeFileSync(name,key==='tasks'?JSON.stringify({master:{tasks}}):key==='remaining'?'A01\n**바로 다음 작업:** 실제 근거 대조':key==='progress'?'## 7.1 이전 기록\n## 현재 상태':'<script>window.attack=true</script>');
  }
  const server=createServer({repoRoot:root,evidenceRoot:root,readGit:realGit?undefined:()=>({branch:'test-branch',commit:'a'.repeat(40)})});
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  t.after(()=>new Promise(resolve=>server.close(resolve)));
  return {root,tasks,files,url:`http://127.0.0.1:${server.address().port}`,server};
}

test('non-actionable parents and unmet dependencies cannot recommend children',async t=>{
  const f=await fixture(t);
  const tasks=['blocked','cancelled','deferred','review','done','pending','pending'].map((status,i)=>({
    id:i+1,title:'parent',status,dependencies:i===5?[1]:[],subtasks:[
      {id:1,title:'step '+i,status:i===0?'in-progress':'pending'},
      {id:2,title:'waiting',status:'in-progress',dependencies:[1]}]
  }));
  fs.writeFileSync(path.join(f.root,f.files.tasks),JSON.stringify({local:{tasks}}));
  const state=await (await fetch(f.url+'/api/state?project=local')).json();
  assert.deepEqual(state.readyTaskIds,['7.1']);
  assert.equal(state.nextAction,'step 6');
  assert.deepEqual(state.current,[]);
});

test('local plans resolve their own tasks without master documents or another checkout',async t=>{
  const f=await fixture(t);
  const plan={metadata:{title:'Independent'},tasks:[
    {id:1,title:'Plan',status:'pending',subtasks:[
      {id:1,title:'First',status:'pending'},
      {id:2,title:'Second',status:'pending',dependencies:[1]}]}
  ]};
  const file=path.join(f.root,f.files.tasks);
  const store={master:{tasks:f.tasks},independent:plan};
  fs.writeFileSync(file,JSON.stringify(store));
  fs.unlinkSync(path.join(f.root,f.files.remaining));
  const list=await (await fetch(f.url+'/api/projects')).json();
  assert.deepEqual(list.map(p=>p.tag),['master','independent']);
  const url=f.url+'/api/state?project=independent';
  const first=await (await fetch(url)).json();
  assert.equal(first.counts.total,2);
  assert.deepEqual(first.readyTaskIds,['1.1']);
  assert.deepEqual(first.documents,[]);
  assert.equal(first.evidence.status,'unavailable');
  plan.tasks[0].subtasks[0].status='done';
  fs.writeFileSync(file,JSON.stringify(store));
  assert.deepEqual((await (await fetch(url)).json()).readyTaskIds,['1.2']);
  for(const tag of ['missing','__proto__','../master']){
    assert.equal((await fetch(f.url+'/api/state?project='+encodeURIComponent(tag))).status,503);
  }
});

test('reads actual source on every request and preserves all source bytes',async t=>{
  const f=await fixture(t), taskfile=path.join(f.root,f.files.tasks);
  const before=fs.readFileSync(taskfile), first=await (await fetch(f.url+'/api/state')).json();
  assert.equal(first.schema,'sfl-taskmaster-dashboard-v1');assert.equal(first.counts.total,12);
  assert.equal(first.counts.done,6);assert.equal(first.counts['in-progress'],1);
  assert.deepEqual(first.phases.map(p=>p.id),['U05','U04','U06','U08','U09']);
  assert.equal(first.current[0].id,'7.1');assert.equal(first.evidence.status,'unavailable');
  assert.equal(first.source.sha256,hash(before));assert.deepEqual(fs.readFileSync(taskfile),before);
  fs.writeFileSync(path.join(f.root,f.files.remaining),'A01\n**바로 다음 작업:** 문서만 변경한 다음 조치');
  const docOnly=await (await fetch(f.url+'/api/state')).json();
  assert.equal(docOnly.source.sha256,first.source.sha256);
  assert.notEqual(docOnly.revision,first.revision);
  assert.equal(docOnly.nextAction,'문서만 변경한 다음 조치');
  f.tasks[6].subtasks[0].status='done';fs.writeFileSync(taskfile,JSON.stringify({master:{tasks:f.tasks}}));
  const updated=await (await fetch(f.url+'/api/state')).json();assert.equal(updated.counts.done,7);
  assert.notEqual(updated.source.sha256,first.source.sha256);assert.equal(updated.current.length,0);
  assert.equal(updated.phases[0].status,'in-progress','child completion must not promote the parent');
});

test('8.3 shows changed raw counts, delayed logs, and unverified terminal records', async t => {
  const f = await fixture(t);
  f.tasks[7].subtasks[0] = {id:3, title:'Required sink checks', status:'in-progress'};
  const taskfile = path.join(f.root, f.files.tasks);
  fs.writeFileSync(taskfile, JSON.stringify({master:{tasks:f.tasks}}));
  const readState = async () => (await fetch(f.url + '/api/state')).json();
  assert.equal((await readState()).modelProgress, null);

  const work = path.join(f.root, 'IDXDIRECT_f10f966bf4e8');
  const directory = path.join(work, 'DrainTerminates');
  fs.mkdirSync(directory, {recursive:true});
  const log = path.join(directory, 'stdout-stderr.log');
  fs.writeFileSync(log, 'Progress(30) at 2026-11-26 00:41:10: 500,000 states generated (500 s/min), 70,000 distinct states found (200 ds/min), 17,999 states left on queue.\r\n');
  const first = await readState();
  const {runtime,...firstProgress}=first.modelProgress;
  assert.deepEqual(firstProgress, {
    condition:'DrainTerminates', loggedAt:'2026-11-26 00:41:10', distinct:70000, queued:17999, logStatus:'recent',
  });
  assert.equal(runtime.processed,52001);
  assert.equal(runtime.phase,'unknown');
  assert.equal(runtime.backlogMinutes,null);
  fs.appendFileSync(log, 'Progress(31) at 2026-11-26 00:42:10: 501,000 states generated (500 s/min), 70,100 distinct states found (200 ds/min), 17,000 states left on queue.\r\nProgress(31) at ');
  const latest = await readState();
  assert.equal(latest.modelProgress.distinct, 70100);
  assert.equal(latest.modelProgress.queued, 17000);
  assert.equal(latest.modelProgress.runtime.processed,53100);
  assert.equal(latest.modelProgress.runtime.change.processed,1099);
  assert.equal(latest.modelProgress.runtime.change.discovered,100);
  assert.notEqual(latest.revision, first.revision);
  assert.equal(latest.structureRevision, first.structureRevision);
  assert.equal(latest.source.sha256, first.source.sha256);

  const old = new Date(Date.now() - 240_000);
  fs.utimesSync(log, old, old);
  assert.equal((await readState()).modelProgress.logStatus, 'delayed');
  fs.writeFileSync(path.join(work, 'outer-owned-job-result.json'), '{}');
  const terminal = await readState();
  assert.equal(terminal.modelProgress.logStatus, 'terminal-recorded');
  assert.equal(terminal.current.some(task => task.id === '8.3'), true);
  assert.notEqual(terminal.evidence.status, 'verified');
});

test('11.2 shows the current combined direct5 run without promoting its verification status', async t => {
  const f=await fixture(t);
  f.tasks[10].subtasks[0]={id:2,title:'Required shutdown properties',status:'in-progress',details:'DrainTerminates CallerReturns'};
  fs.writeFileSync(path.join(f.root,f.files.tasks),JSON.stringify({master:{tasks:f.tasks}}));
  const work=path.join(f.root,'.tmp','SFL_U08_11_2_DIRECT5_EXEC_20261128_R1','full');
  const phase=path.join(work,'direct5'), resource=path.join(phase,'resource-samples','0.json');
  fs.mkdirSync(path.dirname(resource),{recursive:true});
  fs.mkdirSync(path.join(work,'inputs'));
  const cfg='  Items = 5\n  Sources = 3\nPROPERTIES DrainTerminates CallerReturns\n';
  fs.writeFileSync(path.join(work,'inputs','case.cfg'),cfg);
  const write=(file,value)=>fs.writeFileSync(file,JSON.stringify(value));
  write(path.join(work,'scope.json'),{
    scope:'FULL_HEALTHY_DIRECT5_OBSERVER_COMPACT_CANDIDATE',full_equivalence:'NOT_VERIFIED',
    original_obligations:{invariants:16,temporal_properties:['DrainTerminates','CallerReturns']},
    inputs:{'case.cfg':hash(cfg)},
  });
  const birth=134402832939338294n, pid=4242;
  const writeIdentity=(file,fields,time)=>fs.writeFileSync(file,JSON.stringify(fields).replace(/}$/,',"created_filetime":'+time+'}'));
  writeIdentity(path.join(phase,'owned-process.json'),{
    pid,created:Date.now()/1000-120,argv:['tlc2.TLC',path.join(work,'inputs','ObserverCompact.tla')],
  },birth);
  const memory=path.join(phase,'owned-memory-1.json');
  writeIdentity(memory,{pid,resource_sample_path:resource},birth);
  write(resource,{sample_complete:true,utc:new Date().toISOString(),host_available_bytes:10*1024**3,system_commit_available_bytes:20*1024**3});
  const log=path.join(phase,'stdout-stderr.log');
  fs.writeFileSync(log,'Checkpointing completed at (2026-11-28 05:02:37)\r\n'+
    'Progress(18) at 2026-11-28 05:02:37: 1,286,400 states generated (3 s/min), 219,074 distinct states found (2 ds/min), 75,841 states left on queue.\r\n');
  const state=async()=>(await (await fetch(f.url+'/api/state')).json());
  const live=await state();
  assert.equal(live.modelTaskId,'11.2');
  assert.equal(live.modelProgress.runtime.phase,'running');
  assert.equal(live.modelProgress.runtime.combined,true);
  assert.equal(live.modelProgress.runtime.checkpointAt,'2026-11-28 05:02:37');
  assert.equal(live.modelProgress.queued,75841);
  assert.equal(live.modelProgress.runtime.processed,143233);
  writeIdentity(memory,{pid,resource_sample_path:resource},birth+1n);
  assert.equal((await state()).modelProgress.runtime.phase,'unknown','different process creation time cannot support an active state');
  writeIdentity(memory,{pid,resource_sample_path:resource},birth);
  fs.appendFileSync(log,
    'Progress(68) at 2026-11-28 05:02:58: 1,373,400 states generated, 220,487 distinct states found, 0 states left on queue.\r\n'+
    'Checking 2 branches of temporal properties for the complete state space with 440974 total distinct states at (2026-11-28 05:02:58)\r\n');
  const temporal=(await state()).modelProgress;
  assert.equal(temporal.runtime.phase,'temporal');
  assert.equal(temporal.loggedAt,'2026-11-28 05:02:58');
  assert.equal(temporal.distinct,220487);
  assert.equal(temporal.queued,0);
  assert.equal(temporal.runtime.processed,220487);
  assert.equal(temporal.runtime.backlogMinutes,null);
  fs.appendFileSync(log,'Finished checking temporal properties\r\nModel checking completed. No error has been found.\r\n'+
    '1373400 states generated, 220487 distinct states found, 0 states left on queue.\r\n');
  write(path.join(phase,'execution-result.json'),{actual_java_exit:0,reason:null});
  const ended=await state();
  assert.equal(ended.modelProgress.runtime.phase,'final-review');
  assert.equal(ended.modelProgress.runtime.stages.final,'waiting');
  assert.equal(ended.modelProgress.queued,0);
  assert.equal(ended.current.find(task=>task.id==='11.2')?.status,'in-progress');
});

test('8.3 verifies execution samples and distinguishes running, finalizing and failed', async t => {
  const f=await fixture(t);
  f.tasks[7].subtasks[0]={id:3,title:'Required sink checks',status:'in-progress'};
  fs.writeFileSync(path.join(f.root,f.files.tasks),JSON.stringify({master:{tasks:f.tasks}}));
  const work=path.join(fs.realpathSync(f.root),'IDXDIRECT_f10f966bf4e8'), phase=path.join(work,'DrainTerminates');
  const samplePath=path.join(phase,'resource-samples','0.json');
  fs.mkdirSync(path.dirname(samplePath),{recursive:true});
  const write=(directory,name,value)=>fs.writeFileSync(path.join(directory,name),JSON.stringify(value));
  const state=async()=>(await (await fetch(f.url+'/api/state')).json()).modelProgress.runtime;
  const pid=4242,birth=134400838671062841n;
  const trace=JSON.stringify({pid,created:Date.now()/1000-3600,created_filetime:String(birth)})
    .replace('"'+birth+'"',String(birth));
  fs.writeFileSync(path.join(phase,'owned-process.json'),trace);
  fs.writeFileSync(path.join(phase,'stdout-stderr.log'),
    'Progress(30) at 2026-11-26 00:32:00: 500,000 states generated (500 s/min), 70,000 distinct states found (200 ds/min), 17,000 states left on queue.\n'+
    'Progress(31) at 2026-11-26 00:42:00: 600,000 states generated (500 s/min), 71,000 distinct states found (200 ds/min), 17,200 states left on queue.\n');
  const sample={utc:new Date().toISOString(),sample_complete:true,host_available_bytes:4*1024**3,system_commit_available_bytes:8*1024**3};
  write(path.dirname(samplePath),path.basename(samplePath),sample);
  fs.writeFileSync(path.join(phase,'owned-memory-1.json'),JSON.stringify({resource_sample_path:samplePath,pid,created_filetime:String(birth)}).replace('"'+birth+'"',String(birth)));
  const row=number=>JSON.stringify({pid,created_filetime:String(number),sequence:1,status:'SELECTED',identity_observations:[
    {pid,times:{created:String(number),exited:0}},{pid,times:{created:String(number),exited:0}}]}).replaceAll('"'+number+'"',String(number));
  fs.writeFileSync(path.join(phase,'memory-observation-ledger.jsonl'),row(birth+1n)+'\n');
  assert.equal((await state()).phase,'unknown','an adjacent filetime does not confirm the process');
  fs.writeFileSync(path.join(phase,'memory-observation-ledger.jsonl'),row(birth)+'\n');
  const running=await state();
  assert.equal(running.phase,'running');
  assert.equal(running.processed,53800);
  assert.equal(running.backlogMinutes,215);
  assert.equal(running.sample.freeMemory,4*1024**3);
  write(path.dirname(samplePath),path.basename(samplePath),{...sample,utc:new Date(Date.now()-30_000).toISOString()});
  assert.equal((await state()).phase,'unknown');
  assert.equal((await state()).backlogMinutes,null);
  write(phase,'execution-result.json',{actual_java_exit:0,reason:null});
  assert.equal((await state()).phase,'finalizing');
  write(phase,'execution-result.json',{actual_java_exit:1,reason:'Native checker stage time budget exhausted'});
  const failure=await state();
  assert.equal(failure.phase,'failed');
  assert.match(failure.failure.reason,/time budget exhausted/);
  assert.equal(failure.stages.final,'waiting');
});
test('invalid or missing source returns503 rather than a synthetic pass',async t=>{
  const f=await fixture(t);fs.writeFileSync(path.join(f.root,f.files.tasks),'{broken');
  const bad=await fetch(f.url+'/api/state');assert.equal(bad.status,503);assert.equal((await bad.json()).error,'SOURCE_UNAVAILABLE');
  fs.unlinkSync(path.join(f.root,f.files.tasks));assert.equal((await fetch(f.url+'/api/state')).status,503);
});

test('8.3 distinguishes a checkpoint restoration from fresh calculation progress',async t=>{
  const f=await fixture(t);
  f.tasks[7].subtasks[0]={id:3,title:'Required sink checks',status:'in-progress'};
  fs.writeFileSync(path.join(f.root,f.files.tasks),JSON.stringify({master:{tasks:f.tasks}}));
  const root=fs.realpathSync(f.root);
  const work=path.join(root,'.tmp','SFL_DRAIN_RECOVERY_20261126_f10f966bf4e8');
  const phase=path.join(work,'DrainTerminates'), resources=path.join(phase,'resource-samples');
  fs.mkdirSync(resources,{recursive:true});
  const state=async()=>(await (await fetch(f.url+'/api/state')).json()).modelProgress;
  const save=(directory,name,value)=>fs.writeFileSync(path.join(directory,name),JSON.stringify(value));
  const checkpoint=path.join(work,'checkpoint');
  const stage={status:'STAGED_SAVED_PREFIX',files:7020,prefix_bytes:79710570773,checkpoint};
  save(work,'checkpoint-stage-receipt.json',stage);
  assert.equal(await state(),null,'a staged directory cannot claim a running verifier');
  const pid=7712,birth=123456789,now=Date.now();
  save(phase,'owned-process.json',{pid,created:now/1000-20,created_filetime:birth});
  const times={created:birth,exited:0};
  fs.writeFileSync(path.join(phase,'memory-observation-ledger.jsonl'),JSON.stringify({pid,created_filetime:birth,sequence:1,
    status:'SELECTED',identity_observations:[{pid,times},{pid,times}]})+'\n');
  const sample=path.join(resources,'0.json');
  save(phase,'owned-memory-1.json',{pid,created_filetime:birth,resource_sample_path:sample});
  save(resources,'0.json',{utc:new Date(now).toISOString(),sample_complete:true,host_available_bytes:7*1024**3});
  const log=path.join(phase,'stdout-stderr.log');
  fs.writeFileSync(log,`Starting recovery from checkpoint ${checkpoint}\\\n`);
  const restoring=await state();
  assert.equal(restoring.runtime.phase,'restoring');
  assert.deepEqual(restoring.runtime.saved,{processed:356351112,queued:57350084});
  assert.equal(restoring.queued,null);
  assert.equal(restoring.runtime.backlogMinutes,null);
  assert.equal(restoring.runtime.restoration,null);
  fs.appendFileSync(log,'SFL_RESTORE_PROGRESS graph=0 stage=index records=1048576 total=356350364 bytes=16777216 limit=7061537184\r\n');
  assert.deepEqual((await state()).runtime.restoration,{stage:'index',records:1048576,total:356350364,bytes:16777216});
  fs.appendFileSync(log,'SFL_RESTORE_PROGRESS graph=0 stage=index records=2097152 total=356350364 bytes=33554431 limit=7061537184\n');
  assert.equal((await state()).runtime.restoration.records,1048576,'an offset outside a saved record boundary is ignored');
  // Once the log tail no longer includes the starting line, the tied restore marker still proves the phase.
  fs.appendFileSync(log,'layout-neutral output\n'.repeat(4000)+
    'SFL_RESTORE_PROGRESS graph=0 stage=index records=356350364 total=356350364 bytes=7061537184 limit=7061537184\n'+
    'SFL_RESTORE_PROGRESS graph=0 stage=frontier records=2097152 total=356350364 bytes=33554432 limit=7061537184\n'+
    'SFL_RESTORE_PROGRESS graph=0 stage=frontier records=3145728 total=356350364 bytes=50331648 limit=7061537184');
  const frontier=await state();
  assert.equal(frontier.runtime.phase,'restoring');
  assert.deepEqual(frontier.runtime.restoration,{stage:'frontier',records:2097152,total:356350364,bytes:33554432});
  fs.appendFileSync(log,'\n');
  fs.appendFileSync(log,'Recovery completed. 413701196 states examined. 57350084 states on queue.\n'+
    'Progress(40) at 2026-11-27 08:00:00: 500,000,000 states generated (500 s/min), 423,000,000 distinct states found (300 ds/min), 50,000,000 states left on queue.\n');
  const running=await state();
  assert.equal(running.runtime.phase,'running');
  assert.equal(running.runtime.saved,null);
  assert.equal(running.runtime.restoration,null);
  assert.equal(running.runtime.processed,373000000);
  assert.equal(running.queued,50000000);
  const replacement=path.join(root,'.tmp','SFL_DRAIN_RECOVERY_R2_20261127_f10f966bf4e8');
  const replacementPhase=path.join(replacement,'DrainTerminates');
  const replacementResources=path.join(replacementPhase,'resource-samples');
  fs.mkdirSync(replacementResources,{recursive:true});
  assert.equal((await state()).runtime.phase,'running','an empty R2 directory cannot supersede an owned run');
  const replacementSample=path.join(replacementResources,'0.json');
  const replacementPid=7713;
  save(replacementPhase,'owned-process.json',{pid:replacementPid,created:now/1000-10,created_filetime:birth});
  save(replacementPhase,'owned-memory-1.json',{pid:replacementPid,created_filetime:birth,resource_sample_path:replacementSample});
  save(replacementResources,'0.json',{utc:new Date(now).toISOString(),sample_complete:true,host_available_bytes:7*1024**3});
  fs.writeFileSync(path.join(replacementPhase,'memory-observation-ledger.jsonl'),JSON.stringify({
    pid:replacementPid,created_filetime:birth,sequence:1,status:'SELECTED',
    identity_observations:[{pid:replacementPid,times},{pid:replacementPid,times}]})+'\n');
  const replacementLog=path.join(replacementPhase,'stdout-stderr.log');
  fs.writeFileSync(replacementLog,`Starting recovery from checkpoint ${checkpoint}\\\n`);
  const newer=await state();
  assert.equal(newer.runtime.phase,'restoring','R2 can use a preserved checkpoint outside its output folder');
  assert.equal(newer.runtime.restoration,null);
  fs.appendFileSync(replacementLog,'SFL_RESTORE_PROGRESS graph=0 stage=index records=1048576 total=356350364 bytes=16777216 limit=7061537184\n');
  assert.equal((await state()).runtime.restoration.records,1048576);
  const logSha='1'.repeat(64);
  save(replacementPhase,'execution-result.json',{actual_java_exit:0,reason:null,log_sha256:logSha});
  save(replacement,'outer-resume-result.json',{actual_exit_code:0,job_after_cleanup:[5,0,0],job_drain:{idle_confirmed:true}});
  const candidate={scope:'ORIGINAL_DRAIN_CHECKPOINT_CONTINUATION',staged_receipt_sha256:hash(JSON.stringify(stage)),
    execution:{log_sha256:logSha},contract_sha256:'dd3cd1090811e77ae7924d66fc17472f25b719f8f17879ca201e96ff1301ddf6',
    status:'CAPTURED_REQUIRES_INDEPENDENT_READBACK'};
  save(replacement,'resume-result.json',candidate);
  assert.equal((await state()).runtime.phase,'finalizing','R2 exit 0 requires its exact binding record');
  save(replacement,'resume-result.json',{...candidate,r2_binding_sha256:'8c54ec87aaf7f128306eb21c68088e0179458f9ac1b49d89e0ea71d7f3976587'});
  assert.equal((await state()).runtime.phase,'drain-review','a bound run still requires independent readback');
  f.tasks[7].subtasks[0].status='done';
  f.tasks[10].subtasks.push({id:2,title:'Release validation',status:'pending',
    details:'DrainTerminates and CallerReturns are required'});
  fs.writeFileSync(path.join(f.root,f.files.tasks),JSON.stringify({master:{tasks:f.tasks}}));
  const release=await (await fetch(f.url+'/api/state')).json();
  assert.equal(release.modelTaskId,'11.2');
  assert.equal(release.modelProgress.runtime.phase,'drain-review');
  assert.equal(release.modelProgress.runtime.stages.final,'waiting','8.3 completion cannot finish the release model');
});

test('Git-only changes refresh the view without changing Task Master or implying completion',async t=>{
  const f=await fixture(t,true);
  const git=args=>execFileSync('git',args,{cwd:f.root,windowsHide:true,encoding:'utf8',stdio:'pipe',
    env:{...process.env,GIT_CONFIG_GLOBAL:path.join(f.root,'nonexistent-global-config'),GIT_CONFIG_NOSYSTEM:'1',GIT_TERMINAL_PROMPT:'0'}}).trim();
  git(['init','-q']);git(['add','.']);
  git(['-c','user.name=Dashboard QA','-c','user.email=dashboard-qa@example.invalid','-c','commit.gpgsign=false','commit','-qm','temporary dashboard fixture']);
  const first=await (await fetch(f.url+'/api/state')).json();
  assert.deepEqual(first.git.worktree,{tracked:0,untracked:0});
  fs.writeFileSync(path.join(f.root,'pending-work.txt'),'not a completed task');
  const pending=await (await fetch(f.url+'/api/state')).json();
  assert.deepEqual(pending.git.worktree,{tracked:0,untracked:1});
  assert.notEqual(pending.revision,first.revision,'Git changes alone must refresh the dashboard');
  assert.equal(pending.git.commit,first.git.commit);assert.equal(pending.source.sha256,first.source.sha256);
  assert.deepEqual(pending.counts,first.counts);
  fs.appendFileSync(path.join(f.root,f.files.plan),'\nwork in progress');
  const modified=await (await fetch(f.url+'/api/state')).json();
  assert.deepEqual(modified.git.worktree,{tracked:1,untracked:1});
  assert.equal(modified.source.sha256,first.source.sha256);
});
test('read-only routes refuse mutations, arbitrary files and foreign origins',async t=>{
  const f=await fixture(t), before=fs.readFileSync(path.join(f.root,f.files.tasks));
  assert.equal((await fetch(f.url+'/api/state',{method:'POST',body:'{}'})).status,405);
  assert.equal((await fetch(f.url+'/api/state',{headers:{Origin:'https://example.com'}})).status,403);
  const foreignHost=await new Promise((resolve,reject)=>{const req=http.get(f.url+'/api/state',{headers:{Host:'untrusted.example'}},res=>{res.resume();res.on('end',()=>resolve(res.statusCode));});req.on('error',reject);});
  assert.equal(foreignHost,403);
  for (const url of ['/document/tasks','/document/../server.cjs','/.taskmaster/tasks/tasks.json','/server.cjs']) assert.equal((await fetch(f.url+url)).status,404);
  assert.deepEqual(fs.readFileSync(path.join(f.root,f.files.tasks)),before);
});
test('source documents render as escaped text, with no executable source markup',async t=>{
  const f=await fixture(t), result=await fetch(f.url+'/document/plan'), html=await result.text();
  assert.equal(result.status,200);assert.ok(html.includes('&lt;script&gt;window.attack=true&lt;/script&gt;'));
  assert.ok(!html.includes('<script>window.attack=true'));
  assert.ok(result.headers.get('content-security-policy').includes("frame-ancestors 'none'"));
});
test('latest scope evidence requires an actual matching native log hash',async t=>{
  const f=await fixture(t), log='Ran 3 tests in 1.200s\n\nOK\n', native={exit_code:0,log_sha256:hash(log),completed_at:'2026-11-03T08:00:00Z'};
  const manifest=path.join(f.root,'verification-r1.json');fs.writeFileSync(manifest,JSON.stringify({native,scope:'one selected unit'}));
  fs.writeFileSync(path.join(f.root,'regression-r2.log'),log);
  fs.writeFileSync(path.join(f.root,f.files.progress),`## 7.2 current\n[proof](${manifest.replaceAll('\\','/')})\n## 현재 상태`);
  const progressTime=new Date('2026-11-04T02:00:00Z');
  fs.utimesSync(path.join(f.root,f.files.progress),progressTime,progressTime);
  let state=await (await fetch(f.url+'/api/state')).json();assert.equal(state.evidence.status,'verified');assert.equal(state.evidence.native.tests,3);
  assert.equal(state.activityUpdatedAt,progressTime.toISOString());
  assert.notEqual(state.activityUpdatedAt,state.evidence.native.completedAt,'new activity must not inherit an older test timestamp');
  fs.appendFileSync(path.join(f.root,'regression-r2.log'),'changed');
  state=await (await fetch(f.url+'/api/state')).json();assert.equal(state.evidence.status,'unconfirmed');assert.equal(state.evidence.native,null);
});

test('managed evidence can be verified outside the desktop root while unrelated paths stay excluded',async t=>{
  const f=await fixture(t),old=process.env.SFL_WORK_ROOT;
  const managed=fs.mkdtempSync(path.join(os.tmpdir(),'sfl-evidence-'));
  t.after(()=>{
    if(old===undefined)delete process.env.SFL_WORK_ROOT;else process.env.SFL_WORK_ROOT=old;
    assert.equal(path.dirname(managed),os.tmpdir());fs.rmSync(managed,{recursive:true});
  });
  process.env.SFL_WORK_ROOT=managed;
  const folder=path.join(managed,'runs','20000101','test','evidence');
  fs.mkdirSync(folder,{recursive:true});
  for(const dir of [folder,managed]){
    const log=path.join(dir,'regression.log'),file=path.join(dir,'verification.json');
    const text='Ran 1 test in 0.123s\n\nOK\n';
    fs.writeFileSync(log,text);
    fs.writeFileSync(file,JSON.stringify({native:{log_sha256:hash(text),exit_code:0}}));
    fs.writeFileSync(path.join(f.root,f.files.progress),'[proof]('+file.replaceAll('\\','/')+')');
    const state=await(await fetch(f.url+'/api/state')).json();
    if(dir===folder)assert.equal(state.evidence.status,'verified');
    else assert.match(state.evidence.message,/허용 경로/);
  }
});

async function postcheckFixture(t) {
  const f=await fixture(t),folder=path.join(f.root,'postcheck');fs.mkdirSync(folder);
  const code=path.join(folder,'sources');fs.mkdirSync(code);
  const evidence={status:'POSTCHECK_BOUNDARIES_VERIFIED_ACTUAL_LARGE_AND_LINUX_GATES_PENDING',
    windows:{tests:42,skipped:0,exit_code:0},linux:{tests:42,skipped:0,exit_code:0},
    source_sha256:{},source_snapshots:{},linux_source_postcheck_executed:false,
    actual_large_model_completed:false,current_source_commit_binding:'NOT_EVALUATED',whole_8_3_complete:false,
    evidence_scope:'Postcheck tool tests only; actual large models and Linux gates remain pending.',
    remaining:['Actual large model completion','Actual Linux gates','Current commit binding']};
  const logs={};
  for(const [environment,prefix] of [['windows','green'],['linux','wsl-tests']]){
    const log=`Ran 42 tests in ${environment==='windows'?'1.052':'5.084'}s\n\nOK\n`;
    logs[environment]=path.join(folder,prefix+'.stdout.log');fs.writeFileSync(logs[environment],log);
    const receipt={actual_exit:0,log_sha256:hash(log)};
    fs.writeFileSync(path.join(folder,prefix+'.json'),JSON.stringify(receipt));
    evidence[environment].receipt_sha256=hash(JSON.stringify(receipt));
  }
  for(const name of ['postcheck.py','test_postcheck.py','README.md']){
    const file=path.join(code,name),content=`# ${name}\n`;
    fs.writeFileSync(file,content);evidence.source_snapshots[file]=hash(content);
    evidence.source_sha256[path.join(f.root,'repo-source',name)]=hash(content);
  }
  const manifest=path.join(folder,'verification.json'),publish=()=>fs.writeFileSync(manifest,JSON.stringify(evidence));
  publish();fs.writeFileSync(path.join(f.root,f.files.progress),`## Postcheck tool\n[proof](${manifest.replaceAll('\\','/')})`);
  return {...f,evidence,manifest,folder,logs,publish};
}

test('postcheck tool logs are verified without promoting model, Linux gates or tasks',async t=>{
  const f=await postcheckFixture(t),state=await (await fetch(f.url+'/api/state')).json();
  assert.equal(state.evidence.status,'verified');assert.equal(state.evidence.kind,'postcheck-tool-tests');
  assert.equal(state.evidence.native,null,'tool tests must not appear as model or product-native tests');
  assert.deepEqual(state.evidence.toolRuns.map(r=>[r.environment,r.tests]),[['Windows',42],['Ubuntu-24.04',42]]);
  assert.ok(state.evidence.message.includes('Windows 42개'));assert.ok(state.evidence.message.includes('Linux 42개'));
  assert.ok(state.evidence.message.includes('미완료'));assert.equal(state.counts.done,6);
  assert.equal(state.current[0].id,'7.1');assert.equal(state.evidence.scope,f.evidence.evidence_scope);
});

test('postcheck evidence rejects changed logs, wrong counts, bad receipts and unsupported completion claims',async t=>{
  const f=await postcheckFixture(t),original=structuredClone(f.evidence),log=fs.readFileSync(f.logs.windows);
  const state=async()=> (await (await fetch(f.url+'/api/state')).json()).evidence.status;
  fs.appendFileSync(f.logs.windows,'CHANGED');assert.notEqual(await state(),'verified');fs.writeFileSync(f.logs.windows,log);
  for(const [field,replacement] of [['tests',43],['skipped',1],['exit_code',1],['receipt_sha256','0'.repeat(64)]]){
    f.evidence.windows[field]=replacement;f.publish();assert.notEqual(await state(),'verified');
    f.evidence.windows=structuredClone(original.windows);
  }
  for(const field of ['linux_source_postcheck_executed','actual_large_model_completed','whole_8_3_complete']){
    f.evidence[field]=true;f.publish();assert.notEqual(await state(),'verified');f.evidence[field]=false;
  }
  f.evidence.current_source_commit_binding='PASS';f.publish();assert.notEqual(await state(),'verified');
});

test('postcheck source snapshots must match tested source hashes and remain inside the evidence folder',async t=>{
  const f=await postcheckFixture(t),original=structuredClone(f.evidence),name=Object.keys(original.source_snapshots)[0];
  const state=async()=> (await (await fetch(f.url+'/api/state')).json()).evidence.status;
  fs.appendFileSync(name,'CHANGED');assert.notEqual(await state(),'verified');fs.writeFileSync(name,'# postcheck.py\n');
  delete f.evidence.source_snapshots[name];f.publish();assert.notEqual(await state(),'verified');
  f.evidence.source_snapshots=structuredClone(original.source_snapshots);
  const key=Object.keys(f.evidence.source_sha256)[0];f.evidence.source_sha256[key]='0'.repeat(64);
  f.publish();assert.notEqual(await state(),'verified');f.evidence.source_sha256=structuredClone(original.source_sha256);
  const outside=path.join(f.root,'postcheck.py');fs.writeFileSync(outside,'# postcheck.py\n');
  delete f.evidence.source_snapshots[name];f.evidence.source_snapshots[outside]=hash(fs.readFileSync(outside));
  f.publish();assert.notEqual(await state(),'verified');
});
test('memory observations stay distinct from tests and require matching paired batch bytes',async t=>{
  const f=await fixture(t);
  const run={case:{name:'selected-case',rows:1,input_sha256:'c'.repeat(64)},exit_code:0,
    closed_cleanly:true,input_unchanged:true,final_budget_bytes:0,logical_payload:{end:0,peak:100,limit:200},
    pid:123,native_memory:{target:{pid:123}},counts:{keys:1},selected_graph_unique:{bytes:300},traced_python:{enabled:true}};
  const pair=structuredClone(run);pair.traced_python.enabled=false;
  const batch=path.join(f.root,'batch.json'),writeBatch=results=>fs.writeFileSync(batch,JSON.stringify({results}));
  writeBatch([run,pair]);
  const manifest=path.join(f.root,'memory-verification-r1.json');
  const evidence={schema:'sfl-memory-observation-verification-v1',observations:{runs:2,pairs:1},
    batches:{selected:{path:batch,sha256:hash(fs.readFileSync(batch)),runs:2}},completed_at:'2026-11-03T09:00:00Z'};
  const writeManifest=()=>fs.writeFileSync(manifest,JSON.stringify(evidence));writeManifest();
  fs.writeFileSync(path.join(f.root,f.files.progress),`## Memory observations\n[proof](${manifest.replaceAll('\\','/')})`);
  let state=await (await fetch(f.url+'/api/state')).json();
  assert.equal(state.evidence.status,'verified');assert.equal(state.evidence.kind,'memory-observation');
  assert.equal(state.evidence.native,null);assert.equal(state.evidence.measurement.runs,2);
  assert.equal(state.evidence.measurement.pairs,1);
  fs.appendFileSync(batch,' ');
  state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
  pair.selected_graph_unique.bytes=301;writeBatch([run,pair]);
  evidence.batches.selected.sha256=hash(fs.readFileSync(batch));writeManifest();
  state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
  pair.selected_graph_unique.bytes=300;pair.exit_code=1;writeBatch([run,pair]);
  evidence.batches.selected.sha256=hash(fs.readFileSync(batch));writeManifest();
  state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
  pair.exit_code=0;pair.pid=124;writeBatch([run,pair]);
  evidence.batches.selected.sha256=hash(fs.readFileSync(batch));writeManifest();
  state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
  pair.pid=123;pair.logical_payload.peak=201;writeBatch([run,pair]);
  evidence.batches.selected.sha256=hash(fs.readFileSync(batch));writeManifest();
  state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
  pair.logical_payload.peak=100;
  const outside=await fixture(t),outsideBatch=path.join(outside.root,'outside-batch.json');
  fs.writeFileSync(outsideBatch,JSON.stringify({results:[run,pair]}));
  evidence.batches.selected.path=outsideBatch;evidence.batches.selected.sha256=hash(fs.readFileSync(outsideBatch));writeManifest();
  state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
});
test('owner observations retain historical failures and compare semantic workload rather than clock-dependent graph sizes',async t=>{
  const f=await fixture(t),batch=path.join(f.root,'owner-batch.json'),manifest=path.join(f.root,'owner-verification.json');
  const run={case:{name:'recovery',kind:'csv-recovery',destinations:1,workload_sha256:'d'.repeat(64)},
    exit_code:0,closed_cleanly:true,final_budget_bytes:0,logical_payload:{end:0,peak:100,limit:200},
    pid:123,native_memory:{target:{pid:123}},selected_graph_unique:{bytes:300},traced_python:{enabled:true},
    workload_spec_unchanged:true,worker_threads_alive:[],details:{kind:'csv-recovery',destinations:1,logical_live_bytes:100},
    post_profile:{normal_stop:false,pending_metadata:0,historic_failures:1}};
  const pair=structuredClone(run);pair.traced_python.enabled=false;pair.selected_graph_unique.bytes=304;
  const evidence={schema:'sfl-owner-memory-observation-verification-v1',observations:{runs:2,pairs:1},batches:{},completed_at:'2026-11-03T10:00:00Z'};
  const publish=()=>{fs.writeFileSync(batch,JSON.stringify({results:[run,pair]}));evidence.batches.owner={path:batch,sha256:hash(fs.readFileSync(batch)),runs:2};fs.writeFileSync(manifest,JSON.stringify(evidence));};
  publish();fs.writeFileSync(path.join(f.root,f.files.progress),`## Owner memory\n[proof](${manifest.replaceAll('\\','/')})`);
  let state=await (await fetch(f.url+'/api/state')).json();assert.equal(state.evidence.status,'verified');assert.equal(state.evidence.measurement.pairs,1);assert.equal(state.evidence.native,null);
  pair.post_profile.normal_stop=true;publish();state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
  pair.post_profile.normal_stop=false;pair.case.workload_sha256='e'.repeat(64);publish();state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
  pair.case.workload_sha256=run.case.workload_sha256;pair.details.destinations=2;publish();state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
});
test('multi-generation publication observations require the real guarded state count and token',async t=>{
  const f=await fixture(t),batch=path.join(f.root,'guard-batch.json'),manifest=path.join(f.root,'guard-verification.json');
  const run={case:{name:'guard',kind:'driver-closeout',generations:10,rows:100,workload_sha256:'f'.repeat(64)},
    exit_code:0,closed_cleanly:true,final_budget_bytes:0,logical_payload:{end:0,peak:100,limit:200},
    pid:123,native_memory:{target:{pid:123}},selected_graph_unique:{bytes:300},traced_python:{enabled:true},
    workload_spec_unchanged:true,worker_threads_alive:[],details:{kind:'driver-closeout',guard_token:true,guard_states:10,verified_rows:1000}};
  const pair=structuredClone(run);pair.traced_python.enabled=false;
  const evidence={schema:'sfl-owner-memory-observation-verification-v1',observations:{runs:2,pairs:1},batches:{}};
  const publish=()=>{fs.writeFileSync(batch,JSON.stringify({results:[run,pair]}));evidence.batches.guard={path:batch,sha256:hash(fs.readFileSync(batch)),runs:2};fs.writeFileSync(manifest,JSON.stringify(evidence));};
  publish();fs.writeFileSync(path.join(f.root,f.files.progress),`## Publication memory\n[proof](${manifest.replaceAll('\\','/')})`);
  let state=await (await fetch(f.url+'/api/state')).json();assert.equal(state.evidence.status,'verified');
  pair.details.guard_token=false;publish();state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
  pair.details.guard_token=true;pair.details.guard_states=9;publish();state=await (await fetch(f.url+'/api/state')).json();assert.notEqual(state.evidence.status,'verified');
});

async function nativeModelFixture(t) {
  const f=await fixture(t),folder=path.join(f.root,'native-model'),work=path.join(f.root,'native-run');
  fs.mkdirSync(folder);fs.mkdirSync(work);
  const name='shipped-small3',phase=path.join(work,name);fs.mkdirSync(phase);
  const log='Checking 2 branches of temporal properties for the complete state space with 6 total distinct states at now\n'
    +'Finished checking temporal properties in 1s\nModel checking completed. No error has been found.\n'
    +'5 states generated, 3 distinct states found, 0 states left on queue.\n';
  const contract={policy:{resident_cap_bytes:1000,private_commit_cap_bytes:1000},
    source_pins:{[path.join(f.root,'audit_rehash.py')]:'c'.repeat(64)},
    works:{shipped:work},cases:{[name]:{distinct:3,temporal_distinct:6,branches:2,seconds:120}}};
  const contractFile=path.join(folder,'contract.json');fs.writeFileSync(contractFile,JSON.stringify(contract));
  const stage={name,actual_exit:0,observed:[5,3,0],memory_samples:2,requery_count:0,pid:123,
    peak_resident_bytes:100,peak_commit_bytes:200};
  const receipt={status:'CANDIDATE_NATIVE_CONDITIONS_VERIFIED_REQUIRES_SOURCE_POSTCHECK',action:'shipped',work,
    contract_sha256:hash(fs.readFileSync(contractFile)),consumer_sha256:'c'.repeat(64),
    stages:[{name:'flags',actual_exit:0},{name:'sizing',actual_exit:0},stage],
    full_conditions_completed:1,final_owned_active:0,per_phase_closure_guard:true,minimum_ram:'NOT_VERIFIED',
    whole_task_or_product_pass:false,linux_source_postcheck:'NOT_EVALUATED',current_source_commit_binding:'NOT_EVALUATED',evidence_sha256:{}};
  const raw={
    'candidate-result.json':{status:'CAPTURED_REQUIRES_INDEPENDENT_READBACK',action:'shipped',contract_sha256:receipt.contract_sha256,
      errors:[],automatic_retries:0,checkpoint_recovery:false,cases:[{name,final_counts:stage.observed}]},
    'outer-owned-job-result.json':{status:'PASS',actual_exit_code:0,errors:[],termination_requested:false,
      job_drain:{idle_confirmed:true},job_after_cleanup:[3,0,0]},
    [`${name}/execution-result.json`]:{actual_java_exit:0,reason:null,elapsed_seconds:1,log_sha256:hash(log)},
    [`${name}/final-held-memory.json`]:{available:true,errors:[],actual_exit:0,
      memory:{peak_resident_bytes:100,peak_commit_bytes:200}},
  };
  const manifest=path.join(folder,'shipped-readback.json');
  // The newer readback must replace this genuinely valid but older unit-test receipt.
  const oldLog='Ran 3 tests in 1.200s\n\nOK\n',oldFile=path.join(f.root,'verification-old.json');
  fs.writeFileSync(oldFile,JSON.stringify({native:{exit_code:0,log_sha256:hash(oldLog)},scope:'older unit tests'}));
  fs.writeFileSync(path.join(f.root,'regression-r2.log'),oldLog);
  const publish=()=>{
    for(const [name,value] of Object.entries(raw)){
      const file=path.join(work,name);fs.writeFileSync(file,JSON.stringify(value));receipt.evidence_sha256[file]=hash(fs.readFileSync(file));
    }
    const file=path.join(phase,'stdout-stderr.log');if(!fs.existsSync(file))fs.writeFileSync(file,log);
    receipt.evidence_sha256[file]=hash(fs.readFileSync(file));
    fs.writeFileSync(manifest,JSON.stringify(receipt));
    fs.writeFileSync(path.join(f.root,f.files.progress),`[old](${oldFile.replaceAll('\\','/')})\n## Native full\n[full](${manifest.replaceAll('\\','/')}) SHA256 \`${hash(fs.readFileSync(manifest))}\`\n`);
  };
  publish();return {...f,manifest,receipt,raw,publish,phase,contractFile};
}

test('native model readback supersedes older verification without promoting tasks or minimum RAM',async t=>{
  const f=await nativeModelFixture(t),s=await (await fetch(f.url+'/api/state')).json();
  assert.equal(s.evidence.kind,'native-model-condition');assert.equal(s.evidence.status,'verified');
  assert.equal(s.evidence.file,fs.realpathSync(f.manifest));assert.equal(s.evidence.native,null);
  assert.equal(s.evidence.modelCondition.action,'shipped');assert.deepEqual(s.evidence.modelCondition.cases,['shipped-small3']);
  assert.ok(s.evidence.message.includes('미완료'));assert.equal(s.counts.done,6);assert.equal(s.current[0].id,'7.1');
});

test('native model readback rejects changed raw logs and missing inline pins instead of falling back',async t=>{
  const f=await nativeModelFixture(t),state=async()=> (await (await fetch(f.url+'/api/state')).json()).evidence;
  const progress=path.join(f.root,f.files.progress),linked=fs.readFileSync(progress,'utf8');
  fs.writeFileSync(progress,linked.replace(/SHA256 `[^`]+`/,'SHA256 `'+ '0'.repeat(64)+'`'));
  assert.notEqual((await state()).status,'verified');fs.writeFileSync(progress,linked);
  fs.appendFileSync(path.join(f.phase,'stdout-stderr.log'),'CHANGED');
  assert.notEqual((await state()).status,'verified');
  fs.writeFileSync(path.join(f.root,f.files.progress),`[full](${f.manifest.replaceAll('\\','/')})\n`);
  assert.notEqual((await state()).status,'verified');
});

test('native model readback refuses incomplete outcomes, false scope and unbound raw metadata',async t=>{
  const f=await nativeModelFixture(t),original=structuredClone(f.receipt),originalRaw=structuredClone(f.raw);
  const mutate=[
    r=>r.full_conditions_completed=2,r=>r.final_owned_active=1,r=>r.whole_task_or_product_pass=true,
    r=>r.minimum_ram='PASS',r=>r.linux_source_postcheck='PASS',r=>r.current_source_commit_binding='PASS',
    r=>r.consumer_sha256='0'.repeat(64),r=>r.per_phase_closure_guard=false,r=>r.stages[2].memory_samples=0,
    r=>r.stages[2].observed=[6,4,0],r=>r.stages[2].peak_resident_bytes=1001,
    ()=>f.raw['outer-owned-job-result.json'].actual_exit_code=1,
    ()=>f.raw['shipped-small3/execution-result.json'].reason='deadline',
    ()=>f.raw['shipped-small3/final-held-memory.json'].actual_exit=1,
  ];
  for(const change of mutate){
    Object.assign(f.receipt,structuredClone(original));
    for(const name of Object.keys(f.raw))f.raw[name]=structuredClone(originalRaw[name]);
    change(f.receipt);f.publish();
    const result=await (await fetch(f.url+'/api/state')).json();
    assert.notEqual(result.evidence.status,'verified',String(change));
  }
  Object.assign(f.receipt,structuredClone(original));
  for(const name of Object.keys(f.raw))f.raw[name]=structuredClone(originalRaw[name]);
  const contract=JSON.parse(fs.readFileSync(f.contractFile));delete contract.policy.resident_cap_bytes;
  fs.writeFileSync(f.contractFile,JSON.stringify(contract));
  f.receipt.contract_sha256=hash(fs.readFileSync(f.contractFile));
  f.raw['candidate-result.json'].contract_sha256=f.receipt.contract_sha256;f.publish();
  assert.notEqual((await (await fetch(f.url+'/api/state')).json()).evidence.status,'verified');
});

test('native model pair requires both original singleton outcomes over the same complete domain',async t=>{
  const f=await nativeModelFixture(t),contract=JSON.parse(fs.readFileSync(f.contractFile));
  const stage=structuredClone(f.receipt.stages[2]),oldRaw=structuredClone(f.raw),names=['DrainTerminates','CallerReturns'];
  f.receipt.action='pair';contract.works={pair:f.receipt.work};contract.cases={};
  f.receipt.stages=f.receipt.stages.slice(0,2);
  delete f.raw['shipped-small3/execution-result.json'];delete f.raw['shipped-small3/final-held-memory.json'];
  f.raw['candidate-result.json'].action='pair';f.raw['candidate-result.json'].cases=[];
  for(const name of names){
    contract.cases[name]={distinct:null,temporal_distinct:null,branches:1,seconds:120};
    f.receipt.stages.push({...structuredClone(stage),name});
    f.raw['candidate-result.json'].cases.push({name,final_counts:[5,3,0]});
    const folder=path.join(f.receipt.work,name);fs.mkdirSync(folder);
    const log=fs.readFileSync(path.join(f.phase,'stdout-stderr.log'),'utf8').replace('Checking 2 branches','Checking 1 branches').replace('with 6 total','with 3 total');
    fs.writeFileSync(path.join(folder,'stdout-stderr.log'),log);
    f.raw[name+'/execution-result.json']={...oldRaw['shipped-small3/execution-result.json'],log_sha256:hash(log)};
    f.raw[name+'/final-held-memory.json']=structuredClone(oldRaw['shipped-small3/final-held-memory.json']);
  }
  fs.writeFileSync(f.contractFile,JSON.stringify(contract));
  f.receipt.contract_sha256=hash(fs.readFileSync(f.contractFile));f.raw['candidate-result.json'].contract_sha256=f.receipt.contract_sha256;
  const file=path.join(path.dirname(f.manifest),'pair-readback.json');
  const publish=()=>{
    f.publish();
    for(const name of names){const p=path.join(f.receipt.work,name,'stdout-stderr.log');f.receipt.evidence_sha256[p]=hash(fs.readFileSync(p));}
    fs.writeFileSync(file,JSON.stringify(f.receipt));
    fs.appendFileSync(path.join(f.root,f.files.progress),`[pair](${file.replaceAll('\\','/')}) SHA256 \`${hash(fs.readFileSync(file))}\`\n`);
  };
  publish();let s=await (await fetch(f.url+'/api/state')).json();assert.equal(s.evidence.status,'verified');
  assert.deepEqual(s.evidence.modelCondition.cases,names);assert.equal(s.counts.done,6);
  f.receipt.stages[3].observed=[6,4,0];f.raw['candidate-result.json'].cases[1].final_counts=[6,4,0];
  const log=path.join(f.receipt.work,'CallerReturns/stdout-stderr.log');
  fs.writeFileSync(log,fs.readFileSync(log,'utf8').replace('with 3 total','with 4 total').replace('5 states generated, 3 distinct','6 states generated, 4 distinct'));
  f.raw['CallerReturns/execution-result.json'].log_sha256=hash(fs.readFileSync(log));publish();
  s=await (await fetch(f.url+'/api/state')).json();assert.notEqual(s.evidence.status,'verified');
});
