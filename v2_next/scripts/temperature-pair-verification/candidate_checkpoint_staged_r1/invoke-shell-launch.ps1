param(
    [ValidateSet('Prepared','Launch')][string]$Mode='Prepared',
    [Parameter(Mandatory=$true)][string]$Manifest,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{64}$')][string]$ManifestSha256
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if(-not [Environment]::Is64BitProcess -or $PSVersionTable.PSEdition -cne 'Desktop' -or $PSVersionTable.PSVersion.Major -ne 5){throw 'NATIVE_PS51_X64_REQUIRED'}
$env:PSModulePath=[IO.Path]::Combine($PSHOME,'Modules')
$repo='C:\Users\user\Documents\GitHub\SmartFactoryLogger\v2_next'
$desktop=Join-Path ([Environment]::GetFolderPath('Desktop')) 'SmartFactory'
$wrapper=Join-Path $repo 'scripts\temperature-pair-verification\candidate_checkpoint_staged_r1\invoke-rehash.ps1'
function Require-ShellLaunch([bool]$Value,[string]$Reason){if(-not $Value){throw $Reason}}
function Get-ShellLaunchHash([string]$Path){return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()}
function Save-ShellLaunchRecord([string]$Path,$Value){
    $bytes=[Text.UTF8Encoding]::new($false).GetBytes(($Value|ConvertTo-Json -Depth 20)+"`r`n")
    $stream=[IO.File]::Open($Path,'CreateNew','Write','Read')
    try{$stream.Write($bytes,0,$bytes.Length);$stream.Flush($true)}finally{$stream.Dispose()}
}
$locks=[Collections.Generic.List[IO.Stream]]::new()
$shell=$null;$windows=$null;$view=$null;$application=$null
try{
    $manifestPath=[IO.Path]::GetFullPath($Manifest)
    $root=[IO.Path]::GetDirectoryName($manifestPath)
    Require-ShellLaunch ([IO.Path]::GetDirectoryName($root) -ceq $desktop -and [IO.Path]::GetFileName($root) -cmatch '^SHELLLAUNCH_[a-f0-9]{12}$' -and [IO.Path]::GetFileName($manifestPath) -ceq 'launch.json') 'FIXED_LOCAL_MANIFEST_PATH_REQUIRED'
    $locks.Add([IO.File]::Open($manifestPath,'Open','Read','Read'))
    Require-ShellLaunch ((Get-ShellLaunchHash $manifestPath) -ceq $ManifestSha256) 'LAUNCH_MANIFEST_CHANGED'
    $request=Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $identity=[Security.Principal.WindowsIdentity]::GetCurrent()
    $self=[Diagnostics.Process]::GetCurrentProcess()
    Require-ShellLaunch ($request.schema -ceq 'sfl-explorer-owned-native-launch-v1' -and $request.machine -ceq [Environment]::MachineName -and $request.user_sid -ceq $identity.User.Value -and $request.session_id -eq $self.SessionId) 'EXACT_CURRENT_USER_SESSION_REQUIRED'
    Require-ShellLaunch ($request.automatic_retries -is [int] -and $request.automatic_retries -eq 0) 'NO_AUTOMATIC_RETRY_REQUIRED'
    $locks.Add([IO.File]::Open($PSCommandPath,'Open','Read','Read'))
    Require-ShellLaunch ((Get-ShellLaunchHash $PSCommandPath) -ceq $request.launcher_sha256) 'LAUNCHER_SOURCE_CHANGED'
    Require-ShellLaunch ($request.wrapper -ceq $wrapper) 'FIXED_OWNED_WRAPPER_REQUIRED'
    $locks.Add([IO.File]::Open($wrapper,'Open','Read','Read'))
    Require-ShellLaunch ((Get-ShellLaunchHash $wrapper) -ceq $request.wrapper_sha256 -and $request.wrapper_sha256 -ceq '9610add5a52a91aa0369e97c8499f22f67d867dee0481ffaaedf0b38903facec') 'QUALIFIED_WRAPPER_BYTES_REQUIRED'
    $contract=[IO.Path]::GetFullPath([string]$request.contract)
    $locks.Add([IO.File]::Open($contract,'Open','Read','Read'))
    Require-ShellLaunch ((Get-ShellLaunchHash $contract) -ceq $request.contract_sha256) 'NATIVE_CONTRACT_CHANGED'
    $pins=Get-Content -LiteralPath $contract -Raw | ConvertFrom-Json
    Require-ShellLaunch ($pins.schema -ceq 'sfl-experimental-checkpoint-staged-v1' -and $pins.source_pins.PSObject.Properties[$wrapper].Value -ceq $request.wrapper_sha256) 'CHECKPOINT_CONTRACT_WRAPPER_BINDING_REQUIRED'
    $work=[IO.Path]::GetFullPath([string]$request.work)
    Require-ShellLaunch ([IO.Path]::GetDirectoryName($work) -ceq $desktop) 'DESKTOP_RUN_FOLDER_REQUIRED'
    Require-ShellLaunch (-not [IO.File]::Exists($work) -and (-not [IO.Directory]::Exists($work) -or @(Get-ChildItem -LiteralPath $work -Force).Count -eq 0)) 'FRESH_WORK_NO_REPLAY_REQUIRED'
    Require-ShellLaunch ($request.native_mode -cin @('Lifecycle','Run') -and $request.action -cin @('fixture','shipped','drain','caller')) 'FIXED_NATIVE_OPERATION_REQUIRED'
    if($request.native_mode -ceq 'Lifecycle'){
        Require-ShellLaunch ([IO.Path]::GetFileName($work) -cmatch '^TPAIR_LIFE_[a-f0-9]{12}$' -and $request.action -ceq 'fixture' -and $request.qualification_sha256 -ceq '') 'EXACT_LIFECYCLE_FIXTURE_REQUIRED'
        Require-ShellLaunch ($work -ceq $pins.lifecycle_work) 'EXACT_CONTRACT_LIFECYCLE_WORK_REQUIRED'
    }else{
        Require-ShellLaunch ($work -ceq $pins.works.PSObject.Properties[[string]$request.action].Value) 'EXACT_CONTRACT_ACTION_WORK_REQUIRED'
        if($request.action -cne 'fixture'){
            $qualification=Join-Path ([IO.Path]::GetDirectoryName($contract)) 'fixture-readback.json'
            $locks.Add([IO.File]::Open($qualification,'Open','Read','Read'))
            Require-ShellLaunch ($request.qualification_sha256 -cmatch '^[a-f0-9]{64}$' -and (Get-ShellLaunchHash $qualification) -ceq $request.qualification_sha256) 'ACTUAL_SMALL_QUALIFICATION_REQUIRED'
        }else{Require-ShellLaunch ($request.qualification_sha256 -ceq '') 'FIXTURE_CANNOT_CONSUME_ITSELF'}
    }
    $native=Join-Path ([Environment]::GetFolderPath('Windows')) 'System32\WindowsPowerShell\v1.0\powershell.exe'
    Require-ShellLaunch ($request.native_ps -ceq $native -and (Get-ShellLaunchHash $native) -ceq $request.native_ps_sha256) 'NATIVE_POWERSHELL_BYTES_REQUIRED'
    $arguments=@('-NoProfile','-NonInteractive','-STA','-WindowStyle','Hidden','-ExecutionPolicy','Bypass','-File',$wrapper,'-Mode',[string]$request.native_mode,'-Contract',$contract,'-ContractSha256',[string]$request.contract_sha256,'-RunDirectory',$work,'-Action',[string]$request.action)
    if($request.qualification_sha256 -cne ''){$arguments+=@('-QualificationSha256',[string]$request.qualification_sha256)}
    foreach($argument in $arguments){
        Require-ShellLaunch (-not [string]::IsNullOrEmpty($argument) -and $argument.IndexOfAny([char[]]@([char]0,[char]10,[char]13,[char]34)) -lt 0 -and -not $argument.EndsWith('\')) 'LITERAL_WINDOWS_ARGUMENT_REQUIRED'
    }
    $quoted=($arguments|ForEach-Object{'"'+$_+'"'}) -join ' '
    $shell=New-Object -ComObject Shell.Application
    $windows=$shell.Windows();$hwnd=[int]0
    $view=$windows.FindWindowSW(0,$null,8,[ref]$hwnd,1)
    Require-ShellLaunch ($null -ne $view -and $hwnd -ne 0) 'EXISTING_DESKTOP_DISPATCH_REQUIRED'
    $application=$view.Document.Application
    Require-ShellLaunch ($null -ne $application) 'EXPLORER_SHELL_APPLICATION_REQUIRED'
    if(-not ('SflShellDesktopIdentity' -as [type])){
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SflShellDesktopIdentity {
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr w,out uint pid);
    public static uint ProcessId(int window){uint pid;GetWindowThreadProcessId(new IntPtr(window),out pid);return pid;}
}
'@
    }
    $explorerPid=[SflShellDesktopIdentity]::ProcessId($hwnd)
    $explorer=[Diagnostics.Process]::GetProcessById([int]$explorerPid)
    try{
        Require-ShellLaunch ($explorer.ProcessName -ceq 'explorer' -and $explorer.SessionId -eq $self.SessionId) 'SAME_SESSION_EXPLORER_REQUIRED'
        $owner=Get-CimInstance Win32_Process -Filter ('ProcessId='+$explorerPid) | Invoke-CimMethod -MethodName GetOwnerSid
        Require-ShellLaunch ($owner.ReturnValue -eq 0 -and $owner.Sid -ceq $identity.User.Value) 'SAME_USER_EXPLORER_REQUIRED'
        $explorerBirth=$explorer.StartTime.ToUniversalTime().ToFileTimeUtc().ToString([Globalization.CultureInfo]::InvariantCulture)
    }finally{$explorer.Dispose()}
    if($Mode -ceq 'Prepared'){Write-Output 'PREPARED_NO_DISPATCH; EXISTING_EXPLORER; ORIGINAL_OWNED_WRAPPER';exit 0}
    $record=[ordered]@{schema='sfl-shell-launch-intent-v1';status='INTENT_SAVED_NOT_RUNTIME_VERIFIED';utc=[DateTime]::UtcNow.ToString('o');manifest_sha256=$ManifestSha256;launcher_sha256=$request.launcher_sha256;client_pid=$self.Id;client_created_filetime=$self.StartTime.ToUniversalTime().ToFileTimeUtc().ToString([Globalization.CultureInfo]::InvariantCulture);explorer_pid=$explorerPid;explorer_created_filetime=$explorerBirth;executable=$native;arguments=$arguments;work=$work;automatic_retries=0}
    # This exclusive record forbids dispatch retry even if the transport loses
    # the return value. Runtime evidence is always read from the original guard.
    Save-ShellLaunchRecord (Join-Path $root 'launch-intent.json') $record
    $application.ShellExecute($native,$quoted,$repo,'open',0)
    Save-ShellLaunchRecord (Join-Path $root 'dispatch-returned.json') @{status='DISPATCH_RETURNED_NOT_RUNTIME_VERIFIED';manifest_sha256=$ManifestSha256;utc=[DateTime]::UtcNow.ToString('o');automatic_retries=0}
    Write-Output 'DISPATCH_RETURNED_NOT_RUNTIME_VERIFIED'
}finally{
    foreach($item in @($application,$view,$windows,$shell)){
        if($null -ne $item -and [Runtime.InteropServices.Marshal]::IsComObject($item)){[void][Runtime.InteropServices.Marshal]::ReleaseComObject($item)}
    }
    foreach($stream in $locks){$stream.Dispose()}
}
