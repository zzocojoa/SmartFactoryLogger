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
test('invalid or missing source returns503 rather than a synthetic pass',async t=>{
  const f=await fixture(t);fs.writeFileSync(path.join(f.root,f.files.tasks),'{broken');
  const bad=await fetch(f.url+'/api/state');assert.equal(bad.status,503);assert.equal((await bad.json()).error,'SOURCE_UNAVAILABLE');
  fs.unlinkSync(path.join(f.root,f.files.tasks));assert.equal((await fetch(f.url+'/api/state')).status,503);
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
