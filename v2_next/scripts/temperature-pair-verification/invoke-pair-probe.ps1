param(
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{64}$')][string]$ManifestSha256,
    [Parameter(Mandatory=$true)][string]$RunDirectory
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$repo='C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next'
$base='C:\Users\user\Desktop\SmartFactory\U01_20261028_ed706747\8.3-required-output-state-r1'
$manifest=Join-Path $base 'native-paired-full-preparation-r1\probe-pins-r4.json'
$oldManifest=Join-Path $base 'native-windows-preparation-r5\full-pins.json'
$oldSha='157b2a5e77f7a039a28e0dbb7db93b85c98700843e3460b73364096197bb0ef6'
$source=Join-Path $repo 'scripts\field-v1028\invoke-field-run.template.ps1'
$sourceSha='d4237376c03afc729acd1158d206079c8a63bdfdb07c04d15ee9f1b75f3333ba'
$script=Join-Path $repo 'scripts\temperature-pair-verification\probe_singletons.py'
$python=Join-Path $repo 'backend\.venv\Scripts\python.exe'
if([Environment]::MachineName -cne 'DESKTOP-SS5CURC' -or -not [Environment]::Is64BitProcess -or $PSVersionTable.PSEdition -cne 'Desktop' -or $PSVersionTable.PSVersion.Major -ne 5){throw 'NATIVE_DEVELOPMENT_PS51_X64_REQUIRED'}
function Assert-ProbeHash([string]$Path,[string]$Expected){
    if((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() -cne $Expected){throw ('PROBE_PIN_CHANGED: '+$Path)}
}
function Write-ProbeRecord([string]$Path,$Value){
    $stream=[IO.File]::Open($Path,'CreateNew','Write','Read')
    try{$bytes=[Text.UTF8Encoding]::new($false).GetBytes(($Value|ConvertTo-Json -Depth 30)+"`r`n");$stream.Write($bytes,0,$bytes.Length);$stream.Flush($true)}finally{$stream.Dispose()}
}
$locks=[Collections.Generic.List[IO.Stream]]::new()
try{
    $locks.Add([IO.File]::Open($manifest,'Open','Read','Read'))
    $locks.Add([IO.File]::Open($oldManifest,'Open','Read','Read'))
    Assert-ProbeHash $manifest $ManifestSha256
    Assert-ProbeHash $oldManifest $oldSha
    $pins=Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    $old=Get-Content -LiteralPath $oldManifest -Raw | ConvertFrom-Json
    if($pins.schema -cne 'sfl-temperature-singleton-probe-pins-v1' -or $pins.old_full_manifest_sha256 -cne $oldSha -or $pins.stage_seconds -ne 120 -or $pins.total_seconds -ne 900){throw 'PROBE_POLICY_CHANGED'}
    foreach($set in @($old.files,$pins.files)){
        foreach($item in $set.PSObject.Properties){
            $locks.Add([IO.File]::Open($item.Name,'Open','Read','Read'))
            Assert-ProbeHash $item.Name $item.Value
        }
    }
    Assert-ProbeHash $source $sourceSha
    $tokens=$null;$parseErrors=$null
    $ast=[Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$parseErrors)
    if($parseErrors.Count -ne 0){throw 'OWNED_PROCESS_SOURCE_PARSE_FAILED'}
    foreach($name in @('Assert-RunCondition','Get-RunPath','Initialize-RunNative','Invoke-RunNative')){
        $definitions=@($ast.FindAll({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq $name},$false))
        if($definitions.Count -ne 1){throw 'EXACT_OWNED_FUNCTION_NOT_FOUND'}
        # All four original bodies, including the 9000-second ceiling and
        # two-second first-zero drain, are used byte-for-byte without edits.
        . ([scriptblock]::Create($definitions[0].Extent.Text))
    }
    $directory=Get-RunPath $RunDirectory
    $parent=Join-Path ([Environment]::GetFolderPath('Desktop')) 'SmartFactory'
    if([IO.Path]::GetDirectoryName($directory) -cne $parent -or [IO.Path]::GetFileName($directory) -cnotmatch '^TPAIR_PROBE_[a-f0-9]{12}$'){throw 'UNEXPECTED_PROBE_DIRECTORY'}
    if(-not [IO.Directory]::Exists($directory) -or [IO.Directory]::GetFileSystemEntries($directory).Length -ne 0){throw 'NEW_EMPTY_PROBE_DIRECTORY_REQUIRED'}
    Assert-ProbeHash $manifest $ManifestSha256
    $record=Invoke-RunNative $python @('-B',$script,'--work',$directory,'--manifest-sha256',$ManifestSha256) $directory 900
    Write-ProbeRecord ($directory+'\outer-owned-job-result.json') $record
    Write-Output ('PROBE_PATH='+$directory)
    Write-Output ('OUTER_STATUS='+$record.status+'; EXIT='+$record.actual_exit_code)
    if($record.status -cne 'PASS' -or $record.actual_exit_code -ne 0){exit 1}
    exit 0
}finally{foreach($lock in $locks){$lock.Dispose()}}
