'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const crypto=require('node:crypto');
const {chromium}=require('playwright');
const {createServer}=require('./server.cjs');

(async()=>{
  const root=path.resolve(__dirname,'../..');
  const output=fs.mkdtempSync(path.join(os.homedir(),'Desktop/SmartFactory/TASKDASH_QA_'));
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
    if(state.evidence.kind==='memory-observation'){
      assert.ok((await page.locator('#evidence').innerText()).includes('회 관찰 실행'));
      assert.ok((await page.locator('#evidence').innerText()).includes(String(state.evidence.measurement.runs)));
      assert.ok(!(await page.locator('#evidence').innerText()).includes('개 시험'));
    }
    await page.screenshot({path:path.join(output,'desktop.png'),fullPage:true});
    assert.ok((await page.locator('#activity-date').innerText()).includes('문서 갱신'));
    const checked=await page.locator('#checked').innerText();
    await page.waitForTimeout(5300);assert.notEqual(await page.locator('#checked').innerText(),checked,'polling should actually refresh');
    const docChange={...state,revision:'docs-only-ui-probe',nextAction:'문서만 바뀐 다음 조치 자동 반영'};
    await page.route('**/api/state',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(docChange)}));
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('next').textContent.includes('문서만 바뀐 다음 조치 자동 반영'));
    await page.unroute('**/api/state');await page.locator('#refresh').click();
    if(state.nextAction)await page.waitForFunction(value=>document.getElementById('next').textContent.includes(value),state.nextAction);
    const cleanGit={...state,revision:'git-only-ui-probe',git:{...state.git,worktree:{tracked:0,untracked:0}}};
    await page.route('**/api/state',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(cleanGit)}));
    await page.locator('#refresh').click();
    await page.waitForFunction(()=>document.getElementById('worktree').textContent.includes('커밋 전 변경 없음'));
    await page.unroute('**/api/state');await page.locator('#refresh').click();
    await page.waitForFunction(()=>data.revision!=='git-only-ui-probe');
    await page.locator('#phases [data-phase="U04"]').click();
    assert.equal(await page.locator('#rows tr').count(),state.tasks.find(t=>t.id==='8').subtasks.length);
    await page.locator('#rows [data-task="8.4"]').click();
    assert.ok((await page.locator('#detail').innerText()).includes('JPEG'));
    await page.locator('#search').fill('JPEG');assert.ok(await page.locator('#rows tr').count()>0);
    await page.locator('#search').fill('no_such_task_84729');assert.ok(await page.locator('#empty').isVisible());
    await page.locator('#search').fill('');await page.locator('#status').selectOption('done');
    assert.equal(await page.locator('#rows tr').count(),state.tasks.find(t=>t.id==='8').subtasks.filter(s=>s.status==='done').length);
    await page.locator('#status').selectOption('all');await page.locator('#navigation [data-phase="done"]').click();
    assert.equal(await page.locator('#rows tr').count(),state.counts.done);
    await page.route('**/api/state',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({message:'isolated UI error probe'})}));
    await page.locator('#refresh').click();await page.locator('#error').waitFor({state:'visible'});
    assert.ok((await page.locator('#error').innerText()).includes('마지막으로 확인한 상태'));
    assert.ok(await page.locator('#connection.stale').isVisible());
    await page.unroute('**/api/state');await page.locator('#refresh').click();await page.locator('#error').waitFor({state:'hidden'});
    await page.locator(`#navigation [data-phase="${currentPhase}"]`).click();
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'mobile page must not overflow horizontally');
    await page.screenshot({path:path.join(output,'mobile.png'),fullPage:true});
    await page.setViewportSize({width:1540,height:1080});
    await page.locator(`#rows [data-task="${current.id}"]`).click();
    await page.locator('#evidence-details summary').click();
    await page.evaluate(()=>window.scrollTo(0,0));
    const detailBox=await page.locator('#detail').boundingBox(), evidenceBox=await page.locator('#evidence').boundingBox();
    assert.ok(evidenceBox.y>=detailBox.y+detailBox.height,'evidence must remain below task detail');
    await page.screenshot({path:path.join(output,'desktop-final.png'),fullPage:true});
    const doc=await browser.newPage();await doc.goto(url+'/document/remaining');assert.ok((await doc.locator('pre').innerText()).includes('U05'));
    assert.deepEqual(errors,[]);assert.deepEqual(external,[]);assert.equal(hash(),before);
    const result={status:'PASS',url,counts:state.counts,current:state.current.map(t=>t.id),evidence:state.evidence.status,
      checks:['actual state and current task','evidence scope and remaining limitations','document-only next action refresh','Git-only worktree refresh','five phase navigation','task detail and dependencies','search and status filter',
        'completed work view','5-second polling','503 stale state and recovery','1540px and390px layouts','source documents','no external requests/page errors','task source unchanged'],
      sourceSha256:before,output};
    fs.writeFileSync(path.join(output,'result.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
  } finally {if(browser)await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
