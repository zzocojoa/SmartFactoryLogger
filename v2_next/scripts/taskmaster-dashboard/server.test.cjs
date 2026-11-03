'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const crypto=require('node:crypto');
const http=require('node:http');
const {createServer}=require('./server.cjs');
const hash=value=>crypto.createHash('sha256').update(value).digest('hex');

async function fixture(t) {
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
  const server=createServer({repoRoot:root,evidenceRoot:root,readGit:()=>({branch:'test-branch',commit:'a'.repeat(40)})});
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
  let state=await (await fetch(f.url+'/api/state')).json();assert.equal(state.evidence.status,'verified');assert.equal(state.evidence.native.tests,3);
  fs.appendFileSync(path.join(f.root,'regression-r2.log'),'changed');
  state=await (await fetch(f.url+'/api/state')).json();assert.equal(state.evidence.status,'unconfirmed');assert.equal(state.evidence.native,null);
});
