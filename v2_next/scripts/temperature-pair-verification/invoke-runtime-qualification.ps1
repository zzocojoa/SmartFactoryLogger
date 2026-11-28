param(
    [Parameter(Mandatory=$true)][string]$Pins,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{64}$')][string]$PinsSha256
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if([Environment]::MachineName -cne 'DESKTOP-SS5CURC' -or -not [Environment]::Is64BitProcess -or $PSVersionTable.PSEdition -cne 'Desktop' -or $PSVersionTable.PSVersion.Major -ne 5){throw 'NATIVE_DEVELOPMENT_PS51_X64_REQUIRED'}
# Use the built-in Desktop modules in this process, independent of inherited Core paths.
$env:PSModulePath=[IO.Path]::Combine($PSHOME,'Modules')
$repo='C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next'
$desktop=Join-Path ([Environment]::GetFolderPath('Desktop')) 'SmartFactory'
$base=Join-Path $desktop 'U01_20261028_ed706747\8.3-required-output-state-r1'
$template=Join-Path $repo 'scripts\field-v1028\invoke-field-run.template.ps1'
$templateSha='d4237376c03afc729acd1158d206079c8a63bdfdb07c04d15ee9f1b75f3333ba'
$oldManifest=Join-Path $base 'native-windows-preparation-r5\full-pins.json'
$oldSha='157b2a5e77f7a039a28e0dbb7db93b85c98700843e3460b73364096197bb0ef6'
$python=Join-Path $repo 'backend\.venv\Scripts\python.exe'
$runtimeScript=Join-Path $repo 'scripts\temperature-pair-verification\runtime_probe.py'
function Assert-RuntimeHash([string]$Path,[string]$Expected){
    if((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() -cne $Expected){throw ('RUNTIME_PIN_CHANGED: '+$Path)}
}
function Write-RuntimeRecord([string]$Path,$Value){
    $stream=[IO.File]::Open($Path,'CreateNew','Write','Read')
    try{$raw=[Text.UTF8Encoding]::new($false).GetBytes(($Value|ConvertTo-Json -Depth 30)+"`r`n");$stream.Write($raw,0,$raw.Length);$stream.Flush($true)}finally{$stream.Dispose()}
}
function Assert-FixtureResourcePolicy($Value){
    if($null -eq $Value -or $Value -isnot [pscustomobject]){throw 'RUNTIME_FIXTURE_POLICY_CHANGED'}
    $expected=@{scope='BOUNDED_JVM_FIXTURES_ONLY';heap='15g';resident_cap_bytes=[long]2147483648;private_commit_cap_bytes=[long]2147483648;runtime_margin_bytes=[long]3221225472;java_prelaunch_bytes=[long]5905580032}
    if(@($Value.PSObject.Properties).Count -ne $expected.Count){throw 'RUNTIME_FIXTURE_POLICY_CHANGED'}
    foreach($name in $expected.Keys){
        $property=$Value.PSObject.Properties[$name]
        if($null -eq $property){throw 'RUNTIME_FIXTURE_POLICY_CHANGED'}
        $actual=$property.Value
        if($expected[$name] -is [string]){
            if($actual -isnot [string] -or $actual -cne $expected[$name]){throw 'RUNTIME_FIXTURE_POLICY_CHANGED'}
        }elseif(($actual -isnot [int] -and $actual -isnot [long]) -or $actual -ne $expected[$name]){throw 'RUNTIME_FIXTURE_POLICY_CHANGED'}
    }
}
$locks=[Collections.Generic.List[IO.Stream]]::new()
try{
    foreach($path in @($Pins,$oldManifest,$template)){$locks.Add([IO.File]::Open($path,'Open','Read','Read'))}
    Assert-RuntimeHash $Pins $PinsSha256
    Assert-RuntimeHash $oldManifest $oldSha
    Assert-RuntimeHash $template $templateSha
    $runtime=Get-Content -LiteralPath $Pins -Raw|ConvertFrom-Json
    $old=Get-Content -LiteralPath $oldManifest -Raw|ConvertFrom-Json
    if($runtime.schema -cne 'sfl-paired-runtime-contract-v3' -or $runtime.old_full_manifest_sha256 -cne $oldSha -or $runtime.parent_seconds -ne 180 -or $runtime.stage_seconds -ne 30 -or $runtime.model_result -cne 'NOT_EVALUATED'){throw 'RUNTIME_POLICY_CHANGED'}
    Assert-FixtureResourcePolicy $runtime.fixture_resource_policy
    foreach($set in @($old.files,$runtime.source_pins,$runtime.source_snapshots,$runtime.controller_executable_pins)){
        foreach($item in $set.PSObject.Properties){
            $locks.Add([IO.File]::Open($item.Name,'Open','Read','Read'))
            Assert-RuntimeHash $item.Name $item.Value
        }
    }
    foreach($item in $old.current_source_pins.PSObject.Properties){
        $path=Join-Path $repo $item.Name
        $locks.Add([IO.File]::Open($path,'Open','Read','Read'))
        Assert-RuntimeHash $path $item.Value
    }
    $parseTokens=$null;$parseErrors=$null
    $ast=[Management.Automation.Language.Parser]::ParseFile($template,[ref]$parseTokens,[ref]$parseErrors)
    if($parseErrors.Count -ne 0){throw 'OWNED_TEMPLATE_PARSE_FAILED'}
    foreach($name in @('Assert-RunCondition','Get-RunPath','Initialize-RunNative','Invoke-RunNative')){
        $definitions=@($ast.FindAll({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq $name},$false))
        if($definitions.Count -ne 1){throw 'EXACT_OWNED_FUNCTION_NOT_FOUND'}
        . ([scriptblock]::Create($definitions[0].Extent.Text))
    }
    $manifestPath=Get-RunPath $Pins
    $preparation=Join-Path $base 'native-paired-full-preparation-r1\runtime-r3-preparation-r1'
    if([IO.Path]::GetDirectoryName($manifestPath) -cne $preparation -or [IO.Path]::GetFileName($manifestPath) -cnotmatch '^runtime-contract-r[1-9][0-9]*\.json$'){throw 'UNEXPECTED_RUNTIME_MANIFEST'}
    $runtimeWork=Get-RunPath $runtime.work
    if([IO.Path]::GetDirectoryName($runtimeWork) -cne $desktop -or [IO.Path]::GetFileName($runtimeWork) -cnotmatch '^TPAIR_RUNTIME_[a-f0-9]{12}$'){throw 'UNEXPECTED_RUNTIME_WORK'}
    if(-not [IO.Directory]::Exists($runtimeWork) -or [IO.Directory]::GetFileSystemEntries($runtimeWork).Length -ne 0){throw 'NEW_EMPTY_RUNTIME_WORK_REQUIRED'}
    $checks=@()
    foreach($case in @('normal','oom')){
        $folder=Join-Path $runtimeWork $case
        [void][IO.Directory]::CreateDirectory($folder)
        $childArguments=@('-B',$runtimeScript,'--pins',$manifestPath,'--pins-sha256',$PinsSha256,'--run-case',$case,'--work',$folder)
        $observed=Invoke-RunNative $python $childArguments $folder 180
        Write-RuntimeRecord ($folder+'\outer-owned-job-result.json') $observed
        $expected=if($case -ceq 'normal'){0}else{3}
        if($observed.actual_exit_code -ne $expected -or $observed.termination_requested -or $observed.errors.Count -ne 0 -or $observed.job_after_cleanup[1] -ne 0 -or -not $observed.created_suspended -or -not $observed.job_assigned_before_resume){throw 'RUNTIME_CASE_NOT_VERIFIED'}
        if($observed.status -cne $(if($expected -eq 0){'PASS'}else{'FAIL'})){throw 'RUNTIME_OWNED_VERDICT_MISMATCH'}
        $checks+=@{case=$case;actual_exit=$observed.actual_exit_code;active_after=$observed.job_after_cleanup[1]}
    }
    Write-RuntimeRecord ($runtimeWork+'\runtime-execution.json') @{schema='sfl-runtime-owned-execution-v1';manifest_sha256=$PinsSha256;checks=$checks;model_result='NOT_EVALUATED';scope='RUNTIME_FIXTURES_REQUIRE_INDEPENDENT_READBACK'}
    Write-Output ('RUNTIME_CAPTURED_REQUIRES_READBACK='+$runtimeWork)
    exit 0
}finally{foreach($lock in $locks){$lock.Dispose()}}
