param(
    [ValidateSet('Prepared','Lifecycle','AbandonFixture','Run')][string]$Mode='Prepared',
    [Parameter(Mandatory=$true)][string]$Contract,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{64}$')][string]$ContractSha256,
    [string]$RunDirectory,
    [ValidateSet('fixture','shipped','drain','caller')][string]$Action='fixture',
    [string]$QualificationSha256=''
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if([Environment]::MachineName -cne 'DESKTOP-SS5CURC' -or -not [Environment]::Is64BitProcess -or $PSVersionTable.PSEdition -cne 'Desktop' -or $PSVersionTable.PSVersion.Major -ne 5){throw 'NATIVE_DEVELOPMENT_PS51_X64_REQUIRED'}
# Use the built-in Desktop modules in this process, independent of inherited Core paths.
$env:PSModulePath=[IO.Path]::Combine($PSHOME,'Modules')
$repo='C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next'
$desktop=Join-Path ([Environment]::GetFolderPath('Desktop')) 'SmartFactory'
$base=Join-Path $desktop 'U01_20261028_ed706747\8.3-required-output-state-r1'
$source=Join-Path $repo 'scripts\field-v1028\invoke-field-run.template.ps1'
$oldManifest=Join-Path $base 'native-windows-preparation-r5\full-pins.json'
$sourceSha='d4237376c03afc729acd1158d206079c8a63bdfdb07c04d15ee9f1b75f3333ba'
$oldSha='157b2a5e77f7a039a28e0dbb7db93b85c98700843e3460b73364096197bb0ef6'
$python=Join-Path $repo 'backend\.venv\Scripts\python.exe'
$script=Join-Path $PSScriptRoot 'run_rehash.py'
$activePolicy='C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next\AGENTS.md'
$historicalPolicy='C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next\artifacts\temperature-policy-binding\20261122\binding-26be159d\AGENTS.historical.md'
function Assert-PairHash([string]$Path,[string]$Expected){
    if($Path -ieq $activePolicy -and $Expected -ceq '3ef503f6fd1907c59a97ad238d0f8021f4584eeec43901a1fd7edc0f785d24e2'){
        Assert-PairHash $activePolicy 'fadf9ed76e0d84c714d34df4b9d3afadee9f85a01d0e9e922a0971fdbbe4bae3'
        Assert-PairHash $historicalPolicy $Expected
        return
    }
    if((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() -cne $Expected){throw ('PAIR_PIN_CHANGED: '+$Path)}
}
function Write-PairRecord([string]$Path,$Value){
    $stream=[IO.File]::Open($Path,'CreateNew','Write','Read')
    try{$bytes=[Text.UTF8Encoding]::new($false).GetBytes(($Value|ConvertTo-Json -Depth 30)+"`r`n");$stream.Write($bytes,0,$bytes.Length);$stream.Flush($true)}finally{$stream.Dispose()}
}
function Get-StableStartDecision([double]$Elapsed,[int]$Consecutive){
    if($Elapsed -ge 90){return 'STOP'}
    if($Consecutive -ge 3){return 'HANDOFF'}
    return 'WAIT'
}
function Close-HeldController($Controller){
    if($null -ne $Controller){
        try{
            if(-not $Controller.HasExited){
                $Controller.Kill()
                if(-not $Controller.WaitForExit(5000)){throw 'OWNED_CONTROLLER_CLEANUP_FAILED'}
            }
        }finally{$Controller.Dispose()}
    }
}
$locks=[Collections.Generic.List[IO.Stream]]::new()
try{
    foreach($path in @($Contract,$oldManifest,$source)){$locks.Add([IO.File]::Open($path,'Open','Read','Read'))}
    Assert-PairHash $Contract $ContractSha256
    Assert-PairHash $oldManifest $oldSha
    Assert-PairHash $source $sourceSha
    $pins=Get-Content -LiteralPath $Contract -Raw | ConvertFrom-Json
    $old=Get-Content -LiteralPath $oldManifest -Raw | ConvertFrom-Json
    if($pins.schema -cne 'sfl-experimental-checkpoint-staged-v1' -or $pins.old_full_manifest_sha256 -cne $oldSha -or $pins.policy.parent_seconds -ne 87600 -or $pins.policy.stage_seconds -ne 86400){throw 'PAIR_POLICY_CHANGED'}
    if($pins.policy_binding.active_path -cne $activePolicy -or $pins.policy_binding.active_sha256 -cne 'fadf9ed76e0d84c714d34df4b9d3afadee9f85a01d0e9e922a0971fdbbe4bae3' -or $pins.policy_binding.historical_path -cne $historicalPolicy -or $pins.policy_binding.historical_sha256 -cne '3ef503f6fd1907c59a97ad238d0f8021f4584eeec43901a1fd7edc0f785d24e2' -or $pins.policy_binding.evidence_path -cne 'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next\artifacts\temperature-policy-binding\20261122\binding-26be159d\binding-readback.json' -or $pins.policy_binding.evidence_sha256 -cne '93cd1871e102b5a5bce67a0d227e5245fc25bdddab4f4ccc5f5ddebce6e003fd'){throw 'POLICY_BINDING_CHANGED'}
    $locks.Add([IO.File]::Open($activePolicy,'Open','Read','Read'))
    $locks.Add([IO.File]::Open($historicalPolicy,'Open','Read','Read'))
    Assert-PairHash $activePolicy 'fadf9ed76e0d84c714d34df4b9d3afadee9f85a01d0e9e922a0971fdbbe4bae3'
    Assert-PairHash $historicalPolicy '3ef503f6fd1907c59a97ad238d0f8021f4584eeec43901a1fd7edc0f785d24e2'
    Assert-PairHash 'C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next\artifacts\temperature-policy-binding\20261122\binding-26be159d\binding-readback.json' '93cd1871e102b5a5bce67a0d227e5245fc25bdddab4f4ccc5f5ddebce6e003fd'
    $pinSets=@($old.files,$pins.source_pins,$pins.input_pins,$pins.evidence_pins,$pins.dependency_pins)
    # Historical raw qualification is needed by the real Java action. The
    # fixed lifecycle child validates the owned-process helper and its source.
    if($Mode -ceq 'Run'){$pinSets+=@($pins.qualification_raw_pins)}
    foreach($set in $pinSets){
        foreach($item in $set.PSObject.Properties){
            $locks.Add([IO.File]::Open($item.Name,'Open','Read','Read'))
            Assert-PairHash $item.Name $item.Value
        }
    }
    foreach($item in $old.current_source_pins.PSObject.Properties){
        $path=Join-Path $repo $item.Name
        $locks.Add([IO.File]::Open($path,'Open','Read','Read'))
        Assert-PairHash $path $item.Value
    }
    $tokens=$null;$parseErrors=$null
    $ast=[Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$parseErrors)
    if($parseErrors.Count -ne 0){throw 'OWNED_PROCESS_SOURCE_PARSE_FAILED'}
    foreach($name in @('Assert-RunCondition','Get-RunPath','Initialize-RunNative','Invoke-RunNative')){
        $definitions=@($ast.FindAll({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq $name},$false))
        if($definitions.Count -ne 1){throw 'EXACT_OWNED_FUNCTION_NOT_FOUND'}
        $definition=$definitions[0].Extent.Text
        if($name -ceq 'Invoke-RunNative'){
            $oldClause='$TimeoutSeconds -le 9000'
            if(($definition.Length-$definition.Replace($oldClause,'').Length) -ne $oldClause.Length){throw 'ORIGINAL_TIME_GUARD_CHANGED'}
            # Only the fixed upper budget changes. The C# ownership/handles,
            # suspended start, cleanup, first-zero drain and deadline body stay.
            $definition=$definition.Replace($oldClause,'$TimeoutSeconds -le 87600')
        }
        . ([scriptblock]::Create($definition))
    }
    $contractPath=Get-RunPath $Contract
    # Pass the exact canonical path that the Python reader will derive. An
    # accepted forward-slash invocation must not change the captured CLI.
    $Contract=$contractPath
    $parent=[IO.Path]::GetDirectoryName($contractPath)
    if([IO.Path]::GetFileName($contractPath) -cne 'contract.json' -or [IO.Path]::GetDirectoryName($parent) -cne $desktop -or [IO.Path]::GetFileName($parent) -cnotmatch '^IDXFULL_[a-f0-9]{12}$'){throw 'EXACT_EXPERIMENTAL_CONTRACT_PATH_REQUIRED'}
    foreach($pair in @(@(0,0,'WAIT'),@(45,2,'WAIT'),@(45,3,'HANDOFF'),@(90,3,'STOP'))){
        if((Get-StableStartDecision $pair[0] $pair[1]) -cne $pair[2]){throw 'STARTUP_DECISION_BOUNDARY_FAILED'}
    }
    if($Mode -ceq 'Prepared'){Write-Output 'PREPARED_NO_CHILD; BUDGET=87600; STARTUP_BOUNDARIES=4';exit 0}
    $directory=Get-RunPath $RunDirectory
    if($Mode -ceq 'AbandonFixture'){
        if($directory -cne (Join-Path $pins.lifecycle_work 'abandon')){throw 'ABANDON_FIXTURE_PATH'}
        Initialize-RunNative
        $block='SYSTEMROOT='+[Environment]::GetFolderPath('Windows')+[char]0+'PATH='+[Environment]::SystemDirectory+[char]0+[char]0
        $child=[SflOwnedRun]::new($python,@('-I','-c','import time;time.sleep(120)'),$block,$directory,($directory+'\stdout.log'),($directory+'\stderr.log'))
        Write-PairRecord ($directory+'\before-abandon.json') $child.ObserveJob()
        [Environment]::Exit(23)
    }
    $prefix=if($Mode -ceq 'Lifecycle'){'TPAIR_LIFE_'}else{$pins.actions.PSObject.Properties[$Action].Value.prefix}
    if([IO.Path]::GetDirectoryName($directory) -cne $desktop -or [IO.Path]::GetFileName($directory) -cnotmatch ('^'+$prefix+'[a-f0-9]{12}$')){throw 'UNEXPECTED_PAIR_WORK_PATH'}
    if(-not [IO.Directory]::Exists($directory) -or [IO.Directory]::GetFileSystemEntries($directory).Length -ne 0){throw 'NEW_EMPTY_PAIR_DIRECTORY_REQUIRED'}
    if($Mode -ceq 'Lifecycle'){
        if($directory -cne $pins.lifecycle_work){throw 'EXACT_LIFECYCLE_WORK_REQUIRED'}
        $checks=@()
        foreach($fixture in @(
            @{name='normal';body='print("NORMAL")';timeout=87600;exit=0;termination=$false},
            @{name='nonzero';body='import sys;sys.exit(23)';timeout=20;exit=23;termination=$false},
            @{name='deadline';body='import time;time.sleep(120)';timeout=2;exit=1;termination=$true},
            @{name='descendant';body='import subprocess,sys;subprocess.Popen([sys.executable,"-c","import time;time.sleep(120)"]);sys.exit(17)';timeout=20;exit=17;termination=$true}
        )){
            $folder=Join-Path $directory $fixture.name;[void][IO.Directory]::CreateDirectory($folder)
            $observed=Invoke-RunNative $python @('-I','-c',$fixture.body) $folder $fixture.timeout
            Write-PairRecord ($folder+'\result.json') $observed
            if($observed.actual_exit_code -ne $fixture.exit -or $observed.termination_requested -ne $fixture.termination -or $observed.job_after_cleanup[1] -ne 0 -or -not $observed.created_suspended -or -not $observed.job_assigned_before_resume){throw 'LIFECYCLE_FIXTURE_FAILED'}
            if($observed.status -cne $(if($fixture.name -ceq 'normal'){'PASS'}else{'FAIL'})){throw 'LIFECYCLE_VERDICT_MISMATCH'}
            $checks+=@{name=$fixture.name;actual_exit=$observed.actual_exit_code;termination=$observed.termination_requested;active_after=$observed.job_after_cleanup[1]}
        }
        $rejected=$false
        try{$null=Invoke-RunNative $python @('-I','-c','print("MUST_NOT_RUN")') $directory 87601}catch{if($_.Exception.Message -cne 'outer-time-budget'){throw};$rejected=$true}
        if(-not $rejected){throw 'OVER_BUDGET_NOT_REFUSED'}
        $abandon=Join-Path $directory 'abandon';[void][IO.Directory]::CreateDirectory($abandon)
        $native=Join-Path ([Environment]::GetFolderPath('Windows')) 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $arguments='-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "'+$PSCommandPath+'" -Mode AbandonFixture -Contract "'+$Contract+'" -ContractSha256 '+$ContractSha256+' -RunDirectory "'+$abandon+'"'
        $controller=$null
        try{
            $controller=Start-Process -FilePath $native -ArgumentList $arguments -WindowStyle Hidden -PassThru
            $null=$controller.Handle
            if(-not $controller.WaitForExit(20000)){throw 'ABANDON_CONTROLLER_NOT_TERMINAL'}
            $controller.Refresh();if($controller.ExitCode -ne 23){throw 'ABANDON_EXIT_MISMATCH'}
            $controllerEvidence=@{controller_pid=$controller.Id;controller_exit=$controller.ExitCode;controller_created_filetime=$controller.StartTime.ToUniversalTime().ToFileTimeUtc();controller_exited_filetime=$controller.ExitTime.ToUniversalTime().ToFileTimeUtc()}
        }finally{Close-HeldController $controller}
        $before=Get-Content -LiteralPath ($abandon+'\before-abandon.json') -Raw | ConvertFrom-Json
        if($before.status -cne 'OBSERVED' -or -not $before.root.owned -or $before.members.Count -eq 0){throw 'ABANDON_PRESTATE_NOT_OWNED'}
        $limit=[Diagnostics.Stopwatch]::StartNew()
        do{
            $survivors=@(foreach($member in $before.members){
                $process=$null
                try{$process=Get-Process -Id $member.pid -ErrorAction Stop}catch{if($_.FullyQualifiedErrorId -notlike 'NoProcessFoundForGivenId*'){throw}}
                if($null -ne $process){try{if($process.StartTime.ToUniversalTime().ToFileTimeUtc() -eq $member.created_filetime){$member.pid}}finally{$process.Dispose()}}
            })
            if($survivors.Count -eq 0){break};[Threading.Thread]::Sleep(50)
        }while($limit.Elapsed.TotalSeconds -lt 5)
        if($survivors.Count -ne 0){throw 'ABANDON_OWNED_SURVIVOR'}
        Write-PairRecord ($abandon+'\after-abandon.json') @{controller_pid=$controllerEvidence.controller_pid;controller_exit=$controllerEvidence.controller_exit;controller_created_filetime=$controllerEvidence.controller_created_filetime;controller_exited_filetime=$controllerEvidence.controller_exited_filetime;survivors=@($survivors);survivor_wait_ms=$limit.ElapsedMilliseconds;checked_members=@($before.members)}
        $checks+=@{name='abrupt-controller-exit';actual_exit=23;owned_survivors=0}
        Write-PairRecord ($directory+'\lifecycle-result.json') @{status='OWNED_LIFECYCLE_CHECKED';scope='DEVELOPMENT_FIXTURES_ONLY';contract_sha256=$ContractSha256;source_sha256=$sourceSha;wrapper_sha256=(Get-FileHash -LiteralPath $PSCommandPath -Algorithm SHA256).Hash.ToLowerInvariant();budget_ceiling=87600;over_budget_rejected=$rejected;checks=$checks;model_result='NOT_EVALUATED'}
        Write-Output ('LIFECYCLE_CHECKED='+$directory);exit 0
    }
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class SflNativeStartMemory {
    [StructLayout(LayoutKind.Sequential)] struct M {
        public uint length,load;public ulong total,available,totalPage,availablePage,totalVirtual,availableVirtual,extended;
    }
    [DllImport("kernel32.dll",SetLastError=true)] static extern bool GlobalMemoryStatusEx(ref M value);
    public static ulong Available(){M value=new M();value.length=(uint)Marshal.SizeOf(typeof(M));if(!GlobalMemoryStatusEx(ref value))throw new Win32Exception(Marshal.GetLastWin32Error());return value.available;}
}
'@
    $selfSha=(Get-FileHash -LiteralPath $PSCommandPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $ready=[ordered]@{status='READINESS_STARTED_NO_CHILD';wrapper_sha256=$selfSha;full_pins_sha256=$oldSha;paired_contract_sha256=$ContractSha256;required_bytes=10804527104;consecutive_required=3;decision_budget_seconds=90;automatic_child_retries=0;samples=@()}
    $clock=[Diagnostics.Stopwatch]::StartNew();$consecutive=0
    while((Get-StableStartDecision $clock.Elapsed.TotalSeconds $consecutive) -ceq 'WAIT'){
        $available=[SflNativeStartMemory]::Available();if($available -ge $ready.required_bytes){$consecutive++}else{$consecutive=0}
        $ready.samples+=@{elapsed_seconds=$clock.Elapsed.TotalSeconds;available_bytes=$available;consecutive=$consecutive}
        if((Get-StableStartDecision $clock.Elapsed.TotalSeconds $consecutive) -ceq 'HANDOFF'){break}
        [Threading.Thread]::Sleep(1000)
    }
    $ready.elapsed_seconds=$clock.Elapsed.TotalSeconds
    $ready.status=if((Get-StableStartDecision $ready.elapsed_seconds $consecutive) -ceq 'HANDOFF'){'THREE_CONSECUTIVE_NATIVE_SAMPLES_ONE_CHILD_HANDOFF'}else{'HEADROOM_NOT_VERIFIED_NO_CHILD'}
    Write-PairRecord ($directory+'\stable-startup-result.json') $ready
    if($ready.status -cne 'THREE_CONSECUTIVE_NATIVE_SAMPLES_ONE_CHILD_HANDOFF'){throw 'STABLE_HEADROOM_NOT_VERIFIED_NO_CHILD'}
    if((Get-StableStartDecision $clock.Elapsed.TotalSeconds $consecutive) -cne 'HANDOFF'){throw 'STARTUP_BUDGET_EXHAUSTED'}
    if($directory -cne $pins.works.PSObject.Properties[$Action].Value){throw 'FIXED_ACTION_WORK_REQUIRED'}
    $budget=[int]$pins.actions.PSObject.Properties[$Action].Value.parent_seconds
    $expectedBudget=if($Action -ceq 'fixture'){300}elseif($Action -ceq 'shipped'){44400}else{87600}
    if($budget -ne $expectedBudget){throw 'FIXED_ACTION_BUDGET_REQUIRED'}
    $argv=@('-X','utf8','-B',$script,'--contract',$Contract,'--contract-sha256',$ContractSha256,'--action',$Action,'--work',$directory)
    if($Action -cne 'fixture'){
        if($QualificationSha256 -cnotmatch '^[a-f0-9]{64}$'){throw 'BOUNDED_QUALIFICATION_SHA_REQUIRED'}
        $qualification=Join-Path $parent 'fixture-readback.json'
        $locks.Add([IO.File]::Open($qualification,'Open','Read','Read'))
        Assert-PairHash $qualification $QualificationSha256
        $argv+=@('--qualification-sha256',$QualificationSha256)
    }elseif($QualificationSha256 -cne ''){throw 'FIXTURE_CANNOT_CONSUME_ITSELF'}
    $record=Invoke-RunNative $python $argv $directory $budget
    Write-PairRecord ($directory+'\outer-owned-job-result.json') $record
    Write-Output ('PAIR_FULL_PATH='+$directory+'; OUTER_STATUS='+$record.status)
    if($record.status -cne 'PASS' -or $record.actual_exit_code -ne 0){exit 1};exit 0
}finally{foreach($lock in $locks){$lock.Dispose()}}
