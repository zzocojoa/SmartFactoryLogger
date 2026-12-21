'use strict';
const {createServer}=require('./server.cjs');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
async function main(){
  const repoRoot=fs.mkdtempSync(path.join(os.tmpdir(),'dashboard-plans-'));
  const plans={};
  for(const tag of ['example','follow-up']){
    plans[tag]={metadata:{title:tag},tasks:[{id:1,title:tag,status:'pending',
      subtasks:[{id:1,title:'Check '+tag,status:'pending'}]}]};
  }
  const file=path.join(repoRoot,'.taskmaster','tasks','tasks.json');
  const server=createServer({repoRoot,readGit:()=>({branch:'example',commit:null})});
  let browser;
  try{
    fs.mkdirSync(path.dirname(file),{recursive:true});
    fs.writeFileSync(file,JSON.stringify(plans),{flag:'wx'});
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const url='http://127.0.0.1:'+server.address().port;
    const projects=await(await fetch(url+'/api/projects')).json();
    assert.deepEqual(projects.map(p=>p.tag),Object.keys(plans));
    assert.ok(projects.length>=2);
    assert.equal((await fetch(url+'/api/state?project=__proto__')).status,503);
    for(const route of ['/api/storage','/api/projects']){
      assert.equal((await fetch(url+route,{method:'POST'})).status,405);
      assert.equal((await fetch(url+route,{headers:{origin:'http://example.invalid'}})).status,403);
    }
    browser=await chromium.launch({headless:true});
    const page=await browser.newPage();
    page.setDefaultTimeout(12000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    for(const {tag} of projects){
      const query='?project='+encodeURIComponent(tag);
      const response=await fetch(url+'/api/state'+query);
      assert.equal(response.status,200);
      const state=await response.json();
      assert.equal(state.tag,tag);
      assert.equal(state.counts.total,plans[tag].tasks.reduce((n,t)=>n+t.subtasks.length,0));
      if(tag!=='master')assert.equal(state.evidence.status,'unavailable');
      if(!page.url().startsWith(url))await page.goto(url+'/'+query);
      else await Promise.all([page.waitForURL(url+'/'+query),page.selectOption('#project',tag)]);
      await page.locator('#content').waitFor();
      assert.equal(await page.inputValue('#project'),tag);
      await page.waitForFunction(()=>document.querySelector('#space').textContent.includes('GB'));
      await page.locator('#space').click();
      await page.locator('#rows tr.task-row').first().waitFor();
      const row=page.locator('#rows button[data-task]').first();
      await row.click();
      assert.ok((await page.locator('#detail').innerText()).includes('TASK '+await row.getAttribute('data-task')));
      assert.ok((await page.locator('#detail').innerText()).includes('Check '+tag));
      console.log(tag,'PASS');
    }
    assert.deepEqual(errors,[]);
  } finally {
    if(browser)await browser.close();
    await new Promise(resolve=>server.close(resolve));
    if(fs.existsSync(file) && fs.readFileSync(file,'utf8')===JSON.stringify(plans)){
      fs.unlinkSync(file);
      fs.rmdirSync(path.dirname(file));
      fs.rmdirSync(path.join(repoRoot,'.taskmaster'));
      fs.rmdirSync(repoRoot);
    }
  }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
