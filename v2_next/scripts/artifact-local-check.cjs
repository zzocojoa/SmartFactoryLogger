'use strict';
// Cross-check the output contract on loopback only. No installed app, device or production path.
const assert=require('node:assert/strict');
const http=require('node:http');
const path=require('node:path');
const fs=require('node:fs');
const {promisify}=require('node:util');
const exec=promisify(require('node:child_process').execFile);
const work=require('./artifact-work.cjs');
const root=path.resolve(__dirname,'..');
const fixture=http.createServer((req,res)=>{
  if(req.url.startsWith('/dashboard')){
    res.setHeader('Content-Type','text/html');
    const ids=process.argv.includes('--empty-summary')?[]:
      ['App','DashboardHeader','NativeDashboardSurface','Widget:kpi','Widget:spot','Widget:temps',
       'Widget:camera','Widget:molds','Widget:env','Widget:operatorMetadata','Widget:timeseries'];
    const summary=ids.map(id=>({id,commits:2,totalActualDuration:2,totalBaseDuration:3,maxActualDuration:1,
      avgActualDuration:1,mountCommits:1,updateCommits:1}));
    res.end('<div class="App">SmartFactoryLogger QA</div><script>window.__SF_REACT_PROFILER__={samples:Array('+
      Math.max(1,2*ids.length)+'),summarize:()=>'+JSON.stringify(summary)+'}</script>');
  }else if(req.url.endsWith('.jpg')){
    res.writeHead(200,{'Content-Type':'image/jpeg','Cache-Control':'no-store',
      'X-Spot-Image-Profile':req.url.includes('live')?'operator_live':'snapshot'});
    res.end(Buffer.from([255,216,255,217]));
  }else{res.setHeader('Content-Type','application/json');res.end('{}');}
});
async function main(){
  const mode=process.argv[2];
  if(!['kit','qa','profile'].includes(mode))throw Error('Expected kit, qa or profile');
  const dir=path.join(work.workRoot(),'checks');
  fs.mkdirSync(dir,{recursive:true});
  const base=fs.mkdtempSync(path.join(dir,'compare-'+mode+'-'));
  const env={...process.env,APPDATA:path.join(base,'isolated'),SFL_WORK_ROOT:path.join(base,'managed')};
  fs.mkdirSync(env.APPDATA);
  // Windows PowerShell resolves its own system modules instead of inheriting pwsh 7.
  for(const key of Object.keys(env))if(key.toLowerCase()==='psmodulepath')delete env[key];
  // The kit builder validates HEAD and rejects tracked modifications itself.
  const cwd=root;
  const entry=path.join(__dirname,'artifact-work.cjs');
  await new Promise(resolve=>fixture.listen(0,'127.0.0.1',resolve));
  const host='127.0.0.1:'+fixture.address().port;
  const params={kit:[],qa:['-BackendBaseUrl','http://'+host,'-SpotIp',host,'-ObservationSeconds','3'],
    profile:['--url','http://'+host+'/dashboard','--duration-ms','3000']}[mode];
  let reference;
  const times=[[],[]],sizes=[[],[]], totals=[[],[]];
  console.log(base);
  for(let round=0;round<(mode==='kit'?1:3);round++){
    for(const managed of [round%2,1-round%2]){
      const direct=path.join(base,'direct-'+round);
      const out=mode==='kit'?direct:path.join(direct,mode+'.json');
      const args=managed?[process.execPath,entry,'run',mode,'100000000',...params]:
        mode==='profile'?[process.execPath,'scripts/collect_react_profiler.cjs','--out',out,...params]:
        ['powershell.exe','-NoProfile','-File',mode==='qa'?'scripts/qa_spot_image_server.ps1':
        'scripts/build-spot-realtime-image-canary-kit.ps1', mode==='kit'?'-OutputRoot':'-OutputPath',out,...params];
      const t=performance.now();
      const {stdout}=await exec(args[0],args.slice(1),{cwd,env,windowsHide:true,timeout:180000});
      times[managed].push(Math.round(performance.now()-t));
      const runDir=managed?stdout.split(/\r?\n/)[0].trim():direct;
      const output=managed?path.join(runDir,'output'):direct;
      if(managed){
        assert.ok(runDir.startsWith(env.SFL_WORK_ROOT+path.sep));
        const receipt=work.readReceipt(runDir);
        assert.equal(receipt.state,'finished');
        assert.equal(receipt.task,mode);
        assert.equal(receipt.estimate,100000000);
        assert.equal(receipt.skipped,0);
        assert.ok(Date.parse(receipt.ended)>=Date.parse(receipt.started));
      }
      if(mode==='kit'){
        assert.match(stdout,/SPOT_REALTIME_IMAGE_V1022_VALIDATION_KIT_BUILD_PASS/);
        assert.equal(fs.readdirSync(output).filter(x=>x.endsWith('.zip')).length,1);
      }else{
        const data=JSON.parse(fs.readFileSync(path.join(output,mode+'.json'),'utf8').replace(/^\uFEFF/,''));
        if(mode==='qa'){assert.equal(data.blockers.length,0);assert.ok(data.observation.successes>0);}
        else {assert.equal(data.sampleCount,process.argv.includes('--empty-summary')?1:22);
          assert.deepEqual(data.pageErrors,[]);delete data.capturedAt;reference??=data;assert.deepEqual(data,reference);}
      }
      sizes[managed].push(work.measure(output).size);
      totals[managed].push(work.measure(runDir).size);
    }
  }
  const median=x=>[...x].sort((a,b)=>a-b)[Math.floor(x.length/2)];
  const change=x=>Number(((median(x[1])/median(x[0])-1)*100).toFixed(2));
  const result={mode,times,sizes,totals,timePct:change(times),outputPct:change(sizes),totalPct:change(totals)};
  fs.writeFileSync(path.join(base,'results.json'),JSON.stringify(result));
  console.log(JSON.stringify(result));
}
main().catch(e=>{console.error(e.message);process.exitCode=1;}).finally(()=>fixture.close());
