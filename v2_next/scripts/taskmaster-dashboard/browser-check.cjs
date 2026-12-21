'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const work=require('../artifact-work.cjs');
const crypto=require('node:crypto');
const {chromium}=require('playwright');
const {createServer}=require('./server.cjs');

(async()=>{
  const root=path.resolve(__dirname,'../..');
  const run=work.begin('dashboard-qa',50e6);
  const output=path.join(run.dir,'evidence');
  const previews=[];
  let ok=false;
  try {
  const taskFile=path.join(root,'.taskmaster/tasks/tasks.json');
  const hash=()=>crypto.createHash('sha256').update(fs.readFileSync(taskFile)).digest('hex');
  const before=hash(), server=createServer();
  let browser;
  const errors=[],external=[];
  try{
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const url=`http://127.0.0.1:${server.address().port}`;
    const state=await (await fetch(url+'/api/state')).json();
    assert.equal(state.schema,'sfl-taskmaster-dashboard-v1');
    const current=state.current[0]||state.tasks[0]?.subtasks[0];
    assert.ok(current,'the plan must contain a task to inspect');
    const currentPhase=state.phases.find(p=>p.taskIds.includes(current.id.split('.')[0]))?.id||'all';
    // The host's headless GPU path can omit painted content from captures.
    // Software rendering keeps these review screenshots reproducible.
    browser=await chromium.launch({headless:true,args:['--disable-gpu']});
    const page=await browser.newPage({viewport:{width:1540,height:1080},deviceScaleFactor:1});
    page.on('pageerror',error=>errors.push(error.message));
    page.on('request',req=>{if(!req.url().startsWith(url+'/'))external.push(req.url());});
    await page.goto(url);await page.locator('#content').waitFor({state:'visible'});
    assert.equal(await page.locator('#phases .phase').count(),5);
    assert.ok((await page.locator('#stats').innerText()).includes(String(state.counts.done)));
    assert.ok((await page.locator('#detail').innerText()).includes(current.title));
    if(state.git.worktree?.tracked+state.git.worktree?.untracked>0)assert.ok((await page.locator('#worktree').innerText()).includes('커밋 전 변경:'));
    if(state.nextAction)assert.ok((await page.locator('#next').innerText()).includes(state.nextAction));
    await page.locator('#evidence-details summary').click();
    if(state.evidence.scope)assert.ok((await page.locator('#evidence-details').innerText()).includes(state.evidence.scope));
    for(const item of state.evidence.remaining||[])assert.ok((await page.locator('#evidence-details').innerText()).includes(item));
    if(state.evidence.kind==='postcheck-tool-tests'){
      assert.equal(state.evidence.native,null);
      assert.ok((await page.locator('#evidence').innerText()).includes(state.evidence.message));
      assert.equal(state.evidence.toolRuns.length,2);
    }
    if(state.evidence.kind==='native-model-condition'){
      assert.equal(state.evidence.native,null);
      assert.ok((await page.locator('#evidence').innerText()).includes(state.evidence.message));
      assert.ok((await page.locator('#evidence').innerText()).includes('미완료'));
      assert.ok(!(await page.locator('#evidence').innerText()).includes('개 시험'));
    }
    assert.ok((await page.locator('#evidence-details').innerText()).includes('이 검증 기록 작성 당시 남은 내용'));
    if(state.evidence.kind==='memory-observation'){
      assert.ok((await page.locator('#evidence').innerText()).includes('회 관찰 실행'));
      assert.ok((await page.locator('#evidence').innerText()).includes(String(state.evidence.measurement.runs)));
      assert.ok(!(await page.locator('#evidence').innerText()).includes('개 시험'));
    }
    await page.waitForFunction(()=>document.getElementById('space').textContent.includes('GB'));
    previews.push(work.preview(run,'desktop.png',await page.screenshot({fullPage:true})));
    assert.ok((await page.locator('#activity-date').innerText()).includes('문서 갱신'));
    const checked=await page.locator('#checked').innerText();
    await page.waitForTimeout(5300);assert.notEqual(await page.locator('#checked').innerText(),checked,'polling should actually refresh');
    const docChange={...state,revision:'docs-only-ui-probe',nextAction:'문서만 바뀐 다음 조치 자동 반영',
      modelProgress:{condition:'DrainTerminates',loggedAt:'2026-11-26 00:42:10',distinct:70100,queued:17000,logStatus:'delayed'}};
    await page.route('**/api/state',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(docChange)}));
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('next').textContent.includes('문서만 바뀐 다음 조치 자동 반영'));
    const modelProgress=await page.locator('#model-progress').innerText();
    assert.ok(modelProgress.includes('고유 상태 70,100개') && modelProgress.includes('탐색 대기 17,000개')
      && modelProgress.includes('로그 갱신 지연'));
    await page.unroute('**/api/state');await page.locator('#refresh').click();
    if(state.nextAction)await page.waitForFunction(value=>document.getElementById('next').textContent.includes(value),state.nextAction);
    const cleanGit={...state,revision:'git-only-ui-probe',structureRevision:'git-only-ui-probe',git:{...state.git,worktree:{tracked:0,untracked:0}}};
    await page.route('**/api/state',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(cleanGit)}));
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('worktree').textContent.includes('커밋 전 변경 없음'));
    await page.unroute('**/api/state');await page.locator('#refresh').click();
    await page.waitForFunction(()=>data.revision!=='git-only-ui-probe');
    await page.locator('#phases [data-phase="U04"]').click();
    assert.equal(await page.locator('#rows tr.task-row').count(),state.tasks.find(t=>t.id==='8').subtasks.length);
    if(state.modelTaskId==='11.2') {
      assert.equal(await page.locator('#runtime-details').count(),0);
      await page.locator('#phases [data-phase="U08"]').click();
    }
    const runtime=page.locator('#runtime-details');
    assert.ok(await runtime.isVisible(),'the model gate has an inline summary');
    assert.match(await runtime.locator('summary').innerText(),new RegExp(state.modelTaskId+' 전체 모델 검증'));
    const showingSavedCounts=await page.evaluate(()=>Boolean(data.modelProgress?.runtime?.saved));
    const showingRestore=await page.evaluate(()=>Boolean(data.modelProgress?.runtime?.restoration));
    const countLabels=showingRestore?['복원에서 읽은 기록','이 단계에서 읽을 기록']:
      showingSavedCounts?['저장점까지 처리한 수','저장점 당시 대기 수']:['처리한 수(로그 기준)','아직 기다리는 수'];
    const countsText=await page.locator('#runtime-counts').innerText();
    assert.ok(countLabels.every(label=>countsText.includes(label)));
    await runtime.locator('summary').click();
    assert.ok(await page.locator('#runtime-body').innerText().then(value=>
      value.includes(showingRestore?'새 상태 탐색을 시작하면':'최근 30분')&&value.includes('전체 완료 시각 미정')));
    if(await page.evaluate(()=>Boolean(data.modelProgress?.runtime?.combined))){
      const stages=await runtime.locator('.runtime-stages').innerText();
      assert.match(stages,/두 종료 조건 검사/);
      assert.match(stages,/원시 결과 검산/);
      const checkpoint=await page.evaluate(()=>data.modelProgress.runtime.checkpointAt);
      if(checkpoint)assert.match(await page.locator('#runtime-times').innerText(),/마지막 중간 저장/);
    }
    if(state.modelProgress?.runtime?.history.length>1)assert.equal(await runtime.locator('.runtime-plot').count(),2);
    const stableStructure=await page.evaluate(()=>data.structureRevision);
    const runtimeFixture=state.modelProgress?.runtime ?? {history:[],phase:'running',limits:{disk:null,memory:null}};
    const modelOnly={...state,structureRevision:stableStructure,revision:'runtime-only-ui-probe',
      modelProgress:{...state.modelProgress,condition:'DrainTerminates',loggedAt:'2026-11-26 00:45:10',distinct:78000,queued:18000,
        runtime:{...runtimeFixture,processed:60000,saved:null,restoration:null}}};
    await page.route('**/api/state',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(modelOnly)}));
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('runtime-counts').textContent.includes('60,000'));
    assert.ok(await runtime.evaluate(el=>el.open),'live refresh must preserve expanded details');
    await page.unroute('**/api/state');await page.locator('#refresh').click();
    await page.waitForFunction(()=>data.revision!=='runtime-only-ui-probe');
    const restoreOnly={...state,structureRevision:stableStructure,revision:'restore-only-ui-probe',
      modelProgress:{...state.modelProgress,condition:'DrainTerminates',distinct:null,queued:null,loggedAt:null,
        runtime:{...runtimeFixture,phase:'restoring',failure:null,
          saved:{processed:356351112,queued:57350084},restoration:{stage:'frontier',records:2097152,total:356350364}}}};
    await page.route('**/api/state',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(restoreOnly)}));
    await page.locator('#refresh').click();
    const restored=runtime.getByRole('progressbar',{name:'다음 탐색 후보 복원'});
    await restored.waitFor({state:'visible'});
    assert.deepEqual(await restored.evaluate(el=>[el.value,el.max]),[2097152,356350364]);
    assert.match(await page.locator('#runtime-counts').innerText(),/2,097,152개[\s\S]*354,253,212개/);
    assert.match(await page.locator('#runtime-body').innerText(),/저장점까지 검사한 상태 356,351,112개/);
    await page.unroute('**/api/state');await page.locator('#refresh').click();
    await page.waitForFunction(()=>data.revision!=='restore-only-ui-probe');
    await page.setViewportSize({width:886,height:893});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'runtime details fit in-app view');
    assert.equal(await page.locator('.table-wrap').evaluate(element=>getComputedStyle(element).maxHeight),'none');
    await runtime.locator('summary').scrollIntoViewIfNeeded();
    previews.push(work.preview(run,'runtime-model.png',await page.screenshot({})));
    await page.setViewportSize({width:1540,height:1080});
    await page.locator('#phases [data-phase="U04"]').click();
    await page.locator('#rows [data-task="8.4"]').click();
    assert.ok((await page.locator('#detail').innerText()).includes('JPEG'));
    await page.locator('#search').fill('JPEG');assert.ok(await page.locator('#rows tr').count()>0);
    await page.locator('#search').fill('no_such_task_84729');assert.ok(await page.locator('#empty').isVisible());
    await page.locator('#search').fill('');await page.locator('#status').selectOption('done');
    assert.equal(await page.locator('#rows tr.task-row').count(),state.tasks.find(t=>t.id==='8').subtasks.filter(s=>s.status==='done').length);
    await page.locator('#status').selectOption('all');await page.locator('#navigation [data-phase="done"]').click();
    assert.equal(await page.locator('#rows tr.task-row').count(),state.counts.done);
    await page.route('**/api/state',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({message:'isolated UI error probe'})}));
    await page.locator('#refresh').click();await page.locator('#error').waitFor({state:'visible'});
    assert.ok((await page.locator('#error').innerText()).includes('마지막으로 확인한 상태'));
    assert.ok(await page.locator('#connection.stale').isVisible());
    await page.unroute('**/api/state');await page.locator('#refresh').click();await page.locator('#error').waitFor({state:'hidden'});
    await page.locator(`#navigation [data-phase="${currentPhase}"]`).click();
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'mobile page must not overflow horizontally');
    const longPath={...state,revision:'mobile-long-path-probe',nextAction:'긴 검증 경로 C:/SmartFactory/'+('evidence_'.repeat(60))+'/verification.json'};
    await page.route('**/api/state',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(longPath)}));
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>data.revision==='mobile-long-path-probe');
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'long evidence paths must wrap within the mobile layout');
    await page.unroute('**/api/state');await page.locator('#refresh').click();
    await page.waitForFunction(()=>data.revision!=='mobile-long-path-probe');
    previews.push(work.preview(run,'mobile.png',await page.screenshot({fullPage:true})));
    await page.setViewportSize({width:1540,height:1080});
    await page.locator(`#rows [data-task="${current.id}"]`).click();
    await page.locator('#evidence-details summary').click();
    await page.evaluate(()=>window.scrollTo(0,0));
    const detailBox=await page.locator('#detail').boundingBox(), evidenceBox=await page.locator('#evidence').boundingBox();
    assert.ok(evidenceBox.y>=detailBox.y+detailBox.height,'evidence must remain below task detail');
    previews.push(work.preview(run,'desktop-final.png',await page.screenshot({fullPage:true})));
    const doc=await browser.newPage();await doc.goto(url+'/document/remaining');assert.ok((await doc.locator('pre').innerText()).includes('U05'));
    assert.deepEqual(errors,[]);assert.deepEqual(external,[]);assert.equal(hash(),before);
    const result={status:'PASS',url,counts:state.counts,current:state.current.map(t=>t.id),evidence:state.evidence.status,
      checks:['actual state and current task','model gate placement and preserved expansion on refresh','evidence scope and remaining limitations','document-only next action refresh','Git-only worktree refresh','five phase navigation','task detail and dependencies','search and status filter',
        'completed work view','5-second polling','503 stale state and recovery','1540px and390px layouts','source documents','no external requests/page errors','task source unchanged'],
      sourceSha256:before,output};
    fs.writeFileSync(path.join(output,'result.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));ok=true;
  } finally {if(browser)await browser.close();await new Promise(resolve=>server.close(resolve));}
  } finally {work.finish(run.id,ok,undefined,previews);}
})().catch(error=>{console.error(error);process.exitCode=1;});
