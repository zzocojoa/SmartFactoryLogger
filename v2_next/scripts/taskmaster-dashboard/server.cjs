'use strict';

const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const {execFileSync} = require('node:child_process');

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

function parseTasks(text) {
  const source=JSON.parse(text);
  if (!Array.isArray(source.master?.tasks)) throw new Error('master 태그의 작업 목록이 없습니다.');
  const ids=new Set();
  return source.master.tasks.map(task=>{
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

function latestEvidence(progress, evidenceRoot) {
  const matches=[...progress.matchAll(/\]\(([^)\r\n]*verification[^)\r\n]*\.json)\)/g)];
  if (!matches.length) return {status:'unavailable',message:'연결된 검증 기록이 없습니다.'};
  const candidate=path.resolve(matches.at(-1)[1]);
  if (!inside(path.resolve(evidenceRoot),candidate)) return {status:'unavailable',message:'검증 기록의 허용 경로를 확인할 수 없습니다.'};
  try {
    const real=fs.realpathSync(candidate), root=fs.realpathSync(evidenceRoot);
    if (!inside(root,real)) throw new Error('outside evidence root');
    const bytes=fs.readFileSync(real), evidence=JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/,''));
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

function snapshot(repoRoot,evidenceRoot,readGit=gitInfo) {
  const text=Object.fromEntries(Object.entries(SOURCES).map(([key,file])=>[key,read(path.join(repoRoot,file))]));
  const tasks=parseTasks(text.tasks), subs=tasks.flatMap(t=>t.subtasks);
  const counts={total:subs.length,done:0,'in-progress':0,pending:0,other:0};
  for (const s of subs) {if (['done','in-progress','pending'].includes(s.status)) counts[s.status]++;else counts.other++;}
  const phases=PHASES.map(p=>{
    const children=tasks.filter(t=>p.taskIds.includes(t.id)), items=children.flatMap(t=>t.subtasks);
    if (children.length!==p.taskIds.length) throw new Error(`${p.id} 작업 연결을 확인해 주세요.`);
    const done=items.filter(s=>s.status==='done').length;
    const status=children.every(t=>t.status==='done')?'done':children.some(t=>t.status==='in-progress')?'in-progress':
      children.some(t=>t.status==='blocked')?'blocked':'pending';
    return {...p,status,total:items.length,done,remaining:items.length-done};
  });
  const next=text.remaining.match(/\*\*바로 다음 작업:\*\*([^\n]+)/)?.[1]?.trim()||null;
  const latestTitle=[...text.progress.matchAll(/^## (.+)$/gm)].filter(m=>m[1]!=='현재 상태').at(-1)?.[1]||null;
  const taskSource=path.join(repoRoot,SOURCES.tasks), git=readGit(repoRoot);
  const activityUpdatedAt=fs.statSync(path.join(repoRoot,SOURCES.progress)).mtime.toISOString();
  return {schema:'sfl-taskmaster-dashboard-v1',observedAt:new Date().toISOString(),repoRoot,tag:'master',
    revision:digest(JSON.stringify({text,git,activityUpdatedAt})),
    git,counts,phases,tasks,current:subs.filter(s=>s.status==='in-progress'),nextAction:next,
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
    if (url.pathname==='/api/state') {
      try {const body=JSON.stringify(snapshot(repoRoot,evidenceRoot,readGit));res.writeHead(200,{'Content-Type':'application/json; charset=utf-8'});res.end(body);}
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
