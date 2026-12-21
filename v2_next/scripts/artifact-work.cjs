'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {randomUUID, createHash} = require('node:crypto');
const GB = 1e9;
const repo = path.resolve(__dirname,'..');

function workRoot(explicit) {
  const root = explicit || process.env.SFL_WORK_ROOT ||
    path.join(process.env.LOCALAPPDATA || path.join(os.homedir(),'.local','share'),'SmartFactoryWork');
  if (!path.isAbsolute(root) || path.parse(root).root === path.resolve(root))
    throw Error('A dedicated absolute work directory is required');
  return path.resolve(root);
}

function limits(value=process.env.SFL_MIN_FREE_GB) {
  if(value===undefined)return {min:300*GB,warn:400*GB};
  if(!/^[1-9]\d*$/.test(value)||!Number.isSafeInteger(Number(value)*GB*2))
    throw Error('SFL_MIN_FREE_GB must be a positive whole number of GB');
  const min=Number(value)*GB;
  return {min,warn:Math.ceil(min*4/3)};
}
function reportRun(run,output=console.log,warn=console.error){
  output(run.dir);
  if(run.warning)warn('Storage warning');
}
function budget(free, used, reserved, extra, policy=limits()) {
  if (![free, used, reserved, extra].every(n=>Number.isSafeInteger(n) && n>=0))
    throw Error('Invalid storage estimate');
  const remaining = free-reserved-extra;
  const peak = used+reserved+extra;
  return {remaining,peak,allowed:remaining>=policy.min && peak<=100*GB,
    warning:remaining<policy.warn || peak>=60*GB};
}

function read(file, initial) {
  try { return JSON.parse(fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'')); }
  catch(e) { if(e.code==='ENOENT') return initial; throw e; }
}
function write(file,obj,compact=false) {
  const tmp=file+'.'+randomUUID()+'.tmp';
  fs.writeFileSync(tmp,JSON.stringify(obj,null,compact?0:2)+'\n',{flag:'wx'});
  fs.renameSync(tmp,file);
}
function status(root=workRoot()) {
  // Query the containing volume, including mounted drives.
  let volume=root;
  while(!fs.existsSync(volume)&&path.dirname(volume)!==volume)volume=path.dirname(volume);
  const d=fs.statfsSync(volume);
  const data = read(path.join(root,'inventory','usage.json'),{used:0,active:{}});
  const reserved=Object.values(data.active).reduce((n,r)=>n+r.bytes,0);
  const free=d.bavail*d.bsize, policy=limits();
  let external=null;
  try {
    const snapshot=read(path.join(root,'inventory','external.json'),null);
    if(snapshot && Number.isFinite(Date.parse(snapshot.checked))){
      const bytes=n=>Number.isSafeInteger(n)&&n>=0?n:null;
      external={checked:snapshot.checked,server:bytes(snapshot.server),nas:bytes(snapshot.nas),
        transfer:typeof snapshot.transfer==='boolean'?snapshot.transfer:null};
    }
  }catch{/* External data must never block a local run. */}
  return {total:d.blocks*d.bsize,review:data.review||null,free,external,reserved,used:data.used,updated:data.updated||null,
    legacy:read(path.join(root,'inventory','legacy.json'),null),
    policy,...budget(free,data.used,reserved,0,policy)};
}
function requireStopped(pid){
  if(!Number.isSafeInteger(pid)||pid<=0||pid>2147483647)throw Error('Invalid owner');
  try {
    process.kill(pid,0);
    throw Error('Owner is still running');
  } catch(e) {if(e.code!=='ESRCH')throw e;}
}
function unlock(explicit){
  const root=workRoot(explicit);
  const lock=path.join(root,'inventory','usage.lock');
  if(fs.realpathSync(lock)!==lock||!fs.lstatSync(lock).isDirectory())throw Error('Unexpected lock path');
  const entries=fs.readdirSync(lock);
  if(entries.length!==1||!/^owner-[a-f0-9-]{36}\.json$/.test(entries[0]))throw Error('Unknown lock owner');
  const marker=path.join(lock,entries[0]);
  const stat=fs.lstatSync(marker);
  if(!stat.isFile()||stat.nlink!==1||stat.size>1024)throw Error('Invalid owner file');
  const owner=read(marker,null);
  if(owner?.host!==os.hostname()||entries[0]!=='owner-'+owner.token+'.json')throw Error('Unknown lock owner');
  requireStopped(owner.pid);
  // Only the inspected UUID can be removed, even if another operator recovered first.
  fs.unlinkSync(marker);
  fs.rmdirSync(lock);
  return {released:owner.pid};
}
function update(root, callback, waitMs=0) {
  const dir=path.join(root,'inventory');
  fs.mkdirSync(dir,{recursive:true});
  const lock=path.join(dir,'usage.lock');
  const token=randomUUID();
  const marker=path.join(lock,'owner-'+token+'.json');
  const deadline=performance.now()+waitMs;
  for(;;){
    try{fs.mkdirSync(lock);break;}
    catch(e){
      if(e.code!=='EEXIST')throw e;
      if(performance.now()>=deadline)throw Error('Storage registry locked. Check the owner before retrying.');
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,25);
    }
  }
  try {
    fs.writeFileSync(marker,JSON.stringify({pid:process.pid,host:os.hostname(),token}),{flag:'wx'});
  } catch(e) {
    if(!fs.readdirSync(lock).length)fs.rmdirSync(lock);
    throw e;
  }
  try {
    const file=path.join(dir,'usage.json');
    const data=read(file,{used:0,active:{}});
    // Keep only counters in the existing inventory. No scan or per-run history file.
    data.review??={since:new Date().toISOString(),peakUsed:data.used,peakBudget:0,
      rejected:0,finished:0,failed:0};
    const result=callback(data);
    if(result?.unchanged)return result;
    data.review.peakUsed=Math.max(data.review.peakUsed,data.used);
    data.updated=new Date().toISOString();
    write(file,data);
    return result;
  } finally {fs.unlinkSync(marker);fs.rmdirSync(lock);}
}
function begin(task,bytes,explicit) {
  if (!/^[a-z0-9][a-z0-9_-]{0,63}$/i.test(task)) throw Error('Invalid task');
  const root=workRoot(explicit);
  const admitted=update(root,data=>{
    const state=status(root);
    const check=budget(state.free,data.used,state.reserved,bytes);
    if(!check.allowed){data.review.rejected++;return null;}
    data.review.peakBudget=Math.max(data.review.peakBudget,check.peak);
    const started=new Date().toISOString();
    const day=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date(started)).replaceAll('-','');
    const tree=createHash('sha256').update(repo).digest('hex').slice(0,10);
    const id=task+'-'+tree+'-'+randomUUID();
    const dir=path.join(root,'runs',day,id);
    fs.mkdirSync(path.dirname(dir),{recursive:true});
    fs.mkdirSync(dir);
    for (const sub of ['input','scratch','output','evidence']) fs.mkdirSync(path.join(dir,sub));
    const run={id,task,repo,dir,bytes,day,started,pid:process.pid,state:'active',warning:check.warning};
    write(path.join(dir,'run.json'),run);
    data.active[id]=run;
    return run;
  });
  if(!admitted)throw Error('Insufficient project or disk budget');
  return admitted;
}
function reconcile(explicit) {
  const root=workRoot(explicit);
  return update(root,data=>{
    if(Object.keys(data.active).length) throw Error('Active reservations');
    const runs=path.join(root,'runs');
    const summary=fs.existsSync(runs)?measure(runs):{size:0,skipped:0};
    if(summary.skipped) throw Error('Linked entries require review');
    if(data.updated && data.used===summary.size)return {...summary,unchanged:true};
    data.used=summary.size;
    return summary;
  });
}
function measure(dir) {
  let size=0, skipped=0;
  const stack=[dir], seen=new Set();
  while(stack.length) {
    const p=stack.pop();
    const s=fs.lstatSync(p);
    if(s.isSymbolicLink()){skipped++; continue;}
    if(s.isDirectory()){
      for(const child of fs.readdirSync(p))stack.push(path.join(p,child));
    }else if(s.isFile()){
      if(s.nlink>1){
        // NTFS identifiers can exceed the safe integer range. Only shared entries need them.
        const exact=fs.lstatSync(p,{bigint:true});
        if(!exact.isFile()||exact.nlink<2n)throw Error('File changed during inventory');
        const key=exact.dev+':'+exact.ino;
        if(seen.has(key))continue;
        seen.add(key);
      }
      size+=Number(s.size);
    }
  }
  return {size,skipped};
}
function recover(id,explicit) {
  const root=workRoot(explicit);
  const active=read(path.join(root,'inventory','usage.json'),{active:{}}).active;
  if(!Object.hasOwn(active,id))throw Error('Unknown reservation');
  const run=active[id];
  requireStopped(run.pid);
  // The operator must also verify that no child tool is still writing.
  return finish(id,false,root);
}
function preview(run,name,buffer){
  if(run.task!=='dashboard-qa'||!['desktop.png','mobile.png','runtime-model.png','desktop-final.png'].includes(name))
    throw Error('Unexpected preview');
  const target=path.join(run.dir,'scratch',name);
  fs.writeFileSync(target,buffer,{flag:'wx'});
  const stat=fs.lstatSync(target,{bigint:true});
  return {name,bytes:buffer.length,ticks:String(stat.mtimeNs/100n)};
}
function clearPreviews(root,run,items){
  const child=require('node:child_process').spawnSync('pwsh.exe',['-NoProfile','-File',
    path.join(__dirname,'clear-dashboard-scratch.ps1'),'-Root',root,'-Day',run.day,
    '-RunId',run.id,'-PreviewJson',JSON.stringify(items)],{windowsHide:true,encoding:'utf8'});
  if(child.status!==0)throw Error(child.error?.message||child.stderr||'Cleanup failed');
}
// ok1 is restricted to successfully completed profiler runs. The four numbers
// encode start (epoch ms), elapsed ms, reserved bytes and skipped entries.
function readReceipt(dir){
  const raw=read(path.join(dir,'run.json'),null);
  if(!raw || typeof raw!=='object') throw Error('Invalid receipt');
  if(!Object.hasOwn(raw,'ok1')){
    if(!['active','finished','failed'].includes(raw.state))throw Error('Invalid receipt');
    return raw;
  }
  const values=raw.ok1;
  if(!/^profile-[a-f0-9]{10}-[a-f0-9-]{36}$/.test(path.basename(dir))||
    Object.keys(raw).length!==1||!Array.isArray(values)||values.length!==4||
    !values.every(n=>Number.isSafeInteger(n)&&n>=0))throw Error('Invalid profile receipt');
  const [start,elapsed,estimate,skipped]=values;
  if(start+elapsed>8640000000000000)throw Error('Invalid timestamps');
  return {task:'profile',state:'finished',started:new Date(start).toISOString(),
    ended:new Date(start+elapsed).toISOString(),estimate,skipped,review:'check-references'};
}
function finish(id,success,explicit,previews=[]) {
  const root=workRoot(explicit);
  return update(root,data=>{
    if(!Object.hasOwn(data.active,id)) throw Error('Unknown or closed run');
    const run=data.active[id];
    const dir=path.join(root,'runs',run.day||run.started.slice(0,10).replaceAll('-',''),id);
    if((run.day&&!/^\d{8}$/.test(run.day))||!/^[a-z0-9_-]+$/i.test(id)||dir!==run.dir||run.repo!==repo||fs.realpathSync(dir)!==dir)
      throw Error('Unexpected work path');
    const measured=measure(dir);
    const result={...run,...measured,ended:new Date().toISOString(),state:success?'finished':'failed',
      review:success?'Check active references before cleanup':'Retain reproduction evidence'};
    // The enclosing directory already identifies the task, tree and run.
    // Failed runs retain full diagnostics. Successful runs need only the summary.
    const receipt=success?{task:run.task,state:result.state,started:run.started,ended:result.ended,
      estimate:run.bytes,skipped:measured.skipped,review:'check-references'}:result;
    const start=Date.parse(run.started), elapsed=Date.parse(result.ended)-start;
    const compact=success && run.task==='profile' && elapsed>=0;
    write(path.join(dir,'run.json'),compact?{ok1:[start,elapsed,run.bytes,measured.skipped]}:receipt,compact);
    if(success && run.task==='dashboard-qa' && previews.length && process.platform==='win32'){
      try {clearPreviews(root,run,previews);}
      catch(e){console.warn('Preview cleanup held:',e.message);}
    }
    data.used+=measure(dir).size;
    data.review[success?'finished':'failed']++;
    delete data.active[id];
    return result;
  },5000);
}
module.exports={limits,reportRun,unlock,readReceipt,workRoot,status,begin,finish,measure,budget,reconcile,recover,preview,clearPreviews};
if(require.main===module){
  const [command,task,bytes]=process.argv.slice(2);
  if(command==='status') console.log(JSON.stringify(status()));
  else if(command==='unlock' && task==='--confirmed-no-writers')console.log(JSON.stringify(unlock()));
  else if(command==='recover' && bytes==='--confirmed-no-writers')console.log(JSON.stringify(recover(task)));
  else if(command==='reconcile')console.log(JSON.stringify(reconcile()));
  else if(command==='dashboard' && /^\d{1,5}$/.test(task))
    console.log(path.join(workRoot(),'dashboard',task,randomUUID()));
  else if(command==='run'){
    const tools={
      qa:['powershell.exe','-NoProfile','-File','scripts/qa_spot_image_server.ps1','-OutputPath'],
      temperature:['powershell.exe','-NoProfile','-File','scripts/qa_spot_temperature_v25.ps1','-OutputPath'],
      kit:['powershell.exe','-NoProfile','-File','scripts/build-spot-realtime-image-canary-kit.ps1','-OutputRoot'],
      profile:[process.execPath,'scripts/collect_react_profiler.cjs','--out']
    };
    if(!Object.hasOwn(tools,task)||!(Number(bytes)>0))throw Error('Expected tool and peak bytes');
    const args=process.argv.slice(5);
    if(args.some(a=>/^(-output(root|path)|--out)(:|=|$)/i.test(a)))throw Error('Use direct invocation for explicit output');
    const run=begin(task,Number(bytes));
    reportRun(run);
    let ok=false;
    try {
      const [exe,...params]=tools[task];
      const target=task==='kit'?path.join(run.dir,'output'):path.join(run.dir,'output',task+'.json');
      if(task==='profile')args.push('--compact-json');
      const env={...process.env};
      if(exe==='powershell.exe'){
        for(const key of Object.keys(env))if(key.toLowerCase()==='psmodulepath')delete env[key];
      }
      const child=require('node:child_process').spawnSync(exe,[...params,target,...args],{cwd:repo,env,windowsHide:true,stdio:'inherit'});
      if(child.error)throw child.error;
      ok=child.status===0;
      process.exitCode=child.status??1;
    } finally {finish(run.id,ok);}
  } else throw Error('Expected status, dashboard or run');
}
