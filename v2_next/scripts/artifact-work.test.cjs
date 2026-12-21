'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const art=require('./artifact-work.cjs');
const {createServer}=require('./taskmaster-dashboard/server.cjs');
const GB=1e9;
// Exercise reservation math independently of the machine's free space.
delete process.env.SFL_MIN_FREE_GB;
const fakeVolume=()=>({blocks:800,bavail:500,bsize:1e9});
test.beforeEach(t=>{t.mock.method(fs,'statfsSync',fakeVolume);});
test('external observations are optional and independent of the local budget',t=>{
  const root=fixture(t);
  const file=path.join(root,'inventory','external.json');
  fs.mkdirSync(path.dirname(file),{recursive:true});
  const checked=new Date().toISOString();
  for(const raw of ['{','null',JSON.stringify({checked,server:null,nas:100,transfer:false})]){
    fs.writeFileSync(file,raw);
    const state=art.status(root);
    assert.equal(state.used,0);
    assert.deepEqual(state.external,raw.startsWith('{"')?{checked,server:null,nas:100,transfer:false}:null);
  }
});
test('preview cleanup requires a closed successful run and rejects mixed, changed and linked files',
  {skip:process.platform!=='win32'},t=>{
    const root=fixture(t);
    for(const kind of ['pass','fail','mixed','link','changed']){
      const run=art.begin('dashboard-qa',100000,root);
      const scratch=path.join(run.dir,'scratch');
      const files=['desktop','mobile','runtime-model','desktop-final'].map(name=>
        art.preview(run,name+'.png',Buffer.from('example')));
      const first=path.join(scratch,'desktop.png');
      const result=path.join(run.dir,'evidence','result.json');
      fs.writeFileSync(result,'{"status":"PASS"}');
      if(kind==='pass')assert.throws(()=>art.clearPreviews(root,run,files),/Not finished/);
      if(kind==='mixed')fs.writeFileSync(path.join(scratch,'user.csv'),'source');
      if(kind==='link')fs.linkSync(first,path.join(run.dir,'other'));
      if(kind==='changed')fs.appendFileSync(first,'changed');
      art.finish(run.id,kind!=='fail',root,kind==='pass'?files:[]);
      if(kind==='pass'){
        assert.equal(fs.readdirSync(scratch).length,0);
        art.clearPreviews(root,run,files);
        assert.equal(fs.readdirSync(scratch).length,0);
      }else{
        assert.throws(()=>art.clearPreviews(root,run,files));
        assert.equal(fs.readdirSync(scratch).length,kind==='mixed'?5:4);
      }
      assert.equal(fs.readFileSync(result,'utf8'),'{"status":"PASS"}');
    }
  });
function fixture(t) {
  const dir=fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()),'sfl-work-test-'));
  t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  return dir;
}
test('disk and project budgets account for concurrent reservations',()=>{
  assert.equal(art.budget(400*GB,0,0,0).warning,false);
  assert.equal(art.budget(401*GB,59*GB,GB,0).warning,true);
  assert.equal(art.budget(400*GB,0,GB,99*GB).allowed,true);
  assert.equal(art.budget(400*GB,0,GB,99*GB+1).allowed,false);
  assert.equal(art.budget(300*GB,0,0,1).allowed,false);
  assert.throws(()=>art.budget(500*GB,0,0,-1));
});
test('warning never becomes part of the output path',()=>{
  const logs=[],warnings=[];
  art.reportRun({dir:'folder with spaces',warning:true},s=>logs.push(s),s=>warnings.push(s));
  assert.deepEqual(logs,['folder with spaces']);
  assert.deepEqual(warnings,['Storage warning']);
});

test('local free-space policy keeps defaults and rejects malformed overrides',()=>{
  assert.equal(art.budget(120*GB,0,0,GB,art.limits('50')).allowed,true);
  assert.equal(art.budget(50*GB,0,0,1,art.limits('50')).allowed,false);
  assert.throws(()=>art.limits('0'));
  assert.throws(()=>art.limits('5GB'));
});

test('small volumes require explicit configuration and keep the project cap',t=>{
  const root=fixture(t);
  t.mock.method(fs,'statfsSync',p=>{
    assert.equal(p,root);
    return {blocks:200,bavail:120,bsize:GB};
  });
  assert.throws(()=>art.begin('qa',GB,root),/budget/);
  process.env.SFL_MIN_FREE_GB='50';
  try {
    const run=art.begin('qa',55*GB,root);
    assert.equal(run.warning,true);
    assert.equal(art.status(root).policy.min,50*GB);
    assert.equal(art.budget(500*GB,100*GB,0,1).allowed,false);
    art.finish(run.id,true,root);
  } finally {delete process.env.SFL_MIN_FREE_GB;}
});

test('lock recovery refuses live, unknown and remote owners and preserves reservations',async t=>{
  const root=fixture(t), lock=path.join(root,'inventory','usage.lock');
  const active=art.begin('qa',1,root);
  fs.mkdirSync(lock);
  assert.throws(()=>art.unlock(root),/owner/i);
  const owner={pid:process.pid,host:os.hostname(),token:require('node:crypto').randomUUID()};
  const marker=path.join(lock,'owner-'+owner.token+'.json');
  fs.writeFileSync(marker,JSON.stringify(owner));
  assert.throws(()=>art.unlock(root),/running/);
  const pid=Number(require('node:child_process').execFileSync(process.execPath,['-p','process.pid']));
  fs.writeFileSync(marker,JSON.stringify({...owner,pid,host:'other-host'}));
  assert.throws(()=>art.unlock(root),/owner/i);
  fs.writeFileSync(marker,JSON.stringify({...owner,pid}));
  art.unlock(root);
  assert.equal(art.status(root).reserved,1);
  art.finish(active.id,true,root);
});

test('profile receipt fits the empty report budget without dropping history',t=>{
  const root=fixture(t);
  for(const ok of [true,false]){
    const run=art.begin('profile',100000000,root);
    const file=path.join(run.dir,'run.json');
    assert.equal(art.readReceipt(run.dir).state,'active');
    const result=art.finish(run.id,ok,root);
    if(!ok){assert.deepEqual(art.readReceipt(run.dir),result);continue;}
    assert.ok(fs.statSync(file).size+174<=207*1.05);
    const expected={task:'profile',state:'finished',started:run.started,ended:result.ended,
      estimate:run.bytes,skipped:0,review:'check-references'};
    assert.deepEqual(art.readReceipt(run.dir),expected);
    assert.equal(art.status(root).used,art.measure(path.join(root,'runs')).size);
    fs.writeFileSync(file,JSON.stringify(expected));
    assert.deepEqual(art.readReceipt(run.dir),expected);
    for(const ok1 of [[123],[-1,1,2,3],[1,0,2,null],[1,2,3,4,5]]){
      fs.writeFileSync(file,JSON.stringify({ok1}));
      assert.throws(()=>art.readReceipt(run.dir),/Invalid/);
    }
  }
});

test('capacity review separates observed use, refusals and failed runs',t=>{
  const root=fixture(t);
  const a=art.begin('qa',100000,root);
  assert.throws(()=>art.begin('other',100*GB,root),/budget/);
  assert.equal(art.status(root).reserved,100000);
  art.finish(a.id,true,root);
  const b=art.begin('profile',100000,root);
  art.finish(b.id,false,root);
  const state=art.status(root);
  assert.equal(state.review.rejected,1);
  assert.equal(state.review.failed,1);
  assert.equal(state.review.finished,1);
  assert.equal(state.review.peakUsed,state.used);
  assert.ok(state.review.peakBudget>100000 && state.review.peakBudget<200000);
  assert.equal(state.reserved,0);
  assert.equal(art.reconcile(root).unchanged,true);
  assert.deepEqual(art.status(root).review,state.review);
});

test('count shared files once and skip unchanged writes',t=>{
  const root=fixture(t);
  assert.equal(art.reconcile(root).size,0);
  const run=art.begin('shared',5000,root);
  const file=path.join(run.dir,'scratch','a');
  fs.writeFileSync(file,'shared');
  fs.linkSync(file,path.join(run.dir,'scratch','b'));
  assert.equal(art.measure(path.dirname(file)).size,6);
  art.finish(run.id,true,root);
  assert.equal(art.reconcile(root).unchanged,true);
  fs.appendFileSync(file,'new');
  const previous=art.status(root).used;
  assert.equal(art.reconcile(root).size,previous+3);
});

test('distinct runs, exact reservation release, failed evidence retained',t=>{
  const root=fixture(t);
  const a=art.begin('test',10000,root), b=art.begin('test',20000,root);
  assert.notEqual(a.dir,b.dir);
  assert.equal(art.status(root).reserved,30000);
  assert.throws(()=>art.reconcile(root),/Active/);
  assert.match(a.day,/^\d{8}$/);
  assert.throws(()=>art.begin('test',100*GB,root));
  assert.throws(()=>art.begin('../bad',1,root));
  const file=path.join(a.dir,'evidence','example');
  fs.writeFileSync(file,'ok');
  assert.equal(art.finish(a.id,false,root).state,'failed');
  assert.equal(fs.readFileSync(file,'utf8'),'ok');
  assert.throws(()=>art.finish(a.id,true,root));
  assert.equal(art.status(root).reserved,20000);
  assert.equal(art.finish(b.id,true,root).state,'finished');
  assert.equal(art.status(root).reserved,0);
  assert.equal(art.status(root).used,art.measure(path.join(root,'runs')).size);
});
test('explicit root wins and existing lock blocks a second writer',t=>{
  const root=fixture(t);
  assert.equal(art.workRoot(root),root);
  assert.throws(()=>art.workRoot('relative'));
  fs.mkdirSync(path.join(root,'inventory','usage.lock'),{recursive:true});
  assert.throws(()=>art.begin('locked',1,root),/locked/);
});
test('a crashed process leaves a reservation until checked recovery',async t=>{
  const root=fixture(t);
  const active=art.begin('live',1000,root);
  assert.throws(()=>art.recover(active.id,root),/still running/);
  const {execFile}=require('node:child_process');
  const launch=require('node:util').promisify(execFile);
  const script="require('node:fs').statfsSync="+fakeVolume.toString()+";const a=require(process.argv[1]);try {console.log(a.begin('interrupted',60e9,process.argv[2]).id)}catch(e){if(!/budget|locked/.test(e.message))throw e;console.log('blocked')}";
  const results=await Promise.all([1,2].map(()=>launch(process.execPath,['-e',script,require.resolve('./artifact-work.cjs'),root])));
  const ids=results.map(r=>r.stdout.trim()).filter(x=>x!=='blocked');
  assert.equal(ids.length,1);
  assert.equal(art.status(root).reserved,60e9+1000);
  const recovered=art.recover(ids[0],root);
  assert.equal(recovered.state,'failed');
  assert.ok(fs.existsSync(path.join(recovered.dir,'run.json')));
  assert.equal(art.status(root).reserved,1000);
  assert.throws(()=>art.recover(ids[0],root));
  art.finish(active.id,true,root);
});
test('dashboard displays storage separately, without writable endpoints',async t=>{
  const server=createServer();
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  t.after(()=>server.close());
  const url='http://127.0.0.1:'+server.address().port;
  const response=await fetch(url+'/api/storage');
  assert.equal(response.status,200);
  assert.ok((await response.json()).free>0);
  assert.equal((await fetch(url+'/api/storage',{method:'POST'})).status,405);
  assert.match(await (await fetch(url)).text(),/space-detail/);
});
