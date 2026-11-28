Set-StrictMode -Version Latest

function Start-SflReadOnlyHostObservation {
    param(
        [Parameter(Mandatory=$true)][string]$Python,
        [Parameter(Mandatory=$true)][string]$Observer,
        [Parameter(Mandatory=$true)][string]$ObserverSha256,
        [Parameter(Mandatory=$true)][string]$OutputDirectory,
        [Parameter(Mandatory=$true)][ValidateRange(1,90000)][int]$Seconds
    )
    $ErrorActionPreference='Stop'
    if(Test-Path -LiteralPath $OutputDirectory){throw 'PRESERVE_EXISTING_OBSERVATION'}
    foreach($suffix in @('.stdout.log','.stderr.log')){
        if(Test-Path -LiteralPath ($OutputDirectory+$suffix)){throw 'PRESERVE_EXISTING_OBSERVER_LOG'}
    }
    $sourceLock=[IO.File]::Open($Observer,'Open','Read','Read')
    $launcher=$null;$actual=$null
    try{
        if((Get-FileHash -LiteralPath $Observer -Algorithm SHA256).Hash.ToLowerInvariant() -cne $ObserverSha256){throw 'OBSERVER_SHA256_DIFFERS'}
        $owner=[Diagnostics.Process]::GetCurrentProcess()
        try{$null=$owner.Handle;$owner.Refresh();$ownerBirth=$owner.StartTime.ToUniversalTime().ToFileTimeUtc()}finally{$owner.Dispose()}
        $arguments=@('-X','utf8','-B',('"'+$Observer+'"'),'--owner-pid',[string]$PID,
            '--owner-created-filetime',[string]$ownerBirth,'--output',('"'+$OutputDirectory+'"'),
            '--source-sha256',$ObserverSha256,'--seconds',[string]$Seconds)
        $launcher=Start-Process -FilePath $Python -ArgumentList $arguments -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput ($OutputDirectory+'.stdout.log') -RedirectStandardError ($OutputDirectory+'.stderr.log')
        $null=$launcher.Handle
        $clock=[Diagnostics.Stopwatch]::StartNew();$ready=$null
        do{
            $path=Join-Path $OutputDirectory 'ready.json'
            if(Test-Path -LiteralPath $path){
                try{$ready=Get-Content -LiteralPath $path -Raw|ConvertFrom-Json}catch{$ready=$null}
            }
            if($null -ne $ready){break}
            $launcher.Refresh();if($launcher.HasExited){throw 'OBSERVER_EXITED_BEFORE_READY'}
            [Threading.Thread]::Sleep(100)
        }while($clock.Elapsed.TotalSeconds -lt 15)
        if($null -eq $ready){throw 'OBSERVER_NOT_READY'}
        if($ready.owner_pid -ne $PID -or $ready.owner_created_filetime -ne $ownerBirth -or
            $ready.source_sha256 -cne $ObserverSha256 -or -not $ready.metadata_only){throw 'OBSERVER_READY_IDENTITY_DIFFERS'}
        if($ready.observer_pid -ne $launcher.Id -and $ready.observer_parent_pid -ne $launcher.Id){throw 'OBSERVER_LAUNCHER_LINEAGE_DIFFERS'}
        $actual=Get-Process -Id $ready.observer_pid -ErrorAction Stop
        $null=$actual.Handle;$actual.Refresh()
        if($actual.HasExited -or $actual.StartTime.ToUniversalTime().ToFileTimeUtc() -ne $ready.observer_created_filetime){throw 'OBSERVER_PROCESS_IDENTITY_DIFFERS'}
        return [pscustomobject]@{Directory=$OutputDirectory;Launcher=$launcher;Actual=$actual;SourceLock=$sourceLock;Ready=$ready}
    }catch{
        if($null -ne $launcher -and -not(Test-Path -LiteralPath $OutputDirectory)){
            $null=New-Item -ItemType Directory -Path $OutputDirectory -ErrorAction SilentlyContinue
        }
        if(Test-Path -LiteralPath $OutputDirectory){
            $stop=Join-Path $OutputDirectory 'stop.json'
            if(-not(Test-Path -LiteralPath $stop)){[IO.File]::WriteAllText($stop,'{"reason":"startup-failed"}',(New-Object Text.UTF8Encoding($false)))}
        }
        if($null -ne $launcher){$null=$launcher.WaitForExit(10000)}
        if($null -ne $actual){$actual.Dispose()}
        if($null -ne $launcher){$launcher.Dispose()}
        $sourceLock.Dispose()
        throw
    }
}

function Complete-SflReadOnlyHostObservation {
    param([Parameter(Mandatory=$true)]$Observation,[Parameter(Mandatory=$true)][int]$NativeExitCode)
    $ErrorActionPreference='Stop'
    try{
        $stop=Join-Path $Observation.Directory 'stop.json'
        if(Test-Path -LiteralPath $stop){throw 'PRESERVE_EXISTING_STOP_RECORD'}
        $value=@{native_exit_code=$NativeExitCode;scope='REQUEST_OBSERVATION_END_ONLY_NOT_MODEL_VERDICT'}|ConvertTo-Json -Compress
        [IO.File]::WriteAllText($stop,$value,(New-Object Text.UTF8Encoding($false)))
        if(-not $Observation.Actual.WaitForExit(10000)){throw 'OBSERVER_NOT_TERMINAL'}
        $Observation.Actual.Refresh()
        if(-not $Observation.Launcher.WaitForExit(10000)){throw 'OBSERVER_LAUNCHER_NOT_TERMINAL'}
        $Observation.Launcher.Refresh()
        $result=Get-Content -LiteralPath (Join-Path $Observation.Directory 'result.json') -Raw|ConvertFrom-Json
        if($Observation.Actual.ExitCode -ne 0 -or $Observation.Launcher.ExitCode -ne 0 -or $result.status -cne 'OBSERVED' -or
            -not $result.source_unchanged -or $result.owner_pid -ne $PID -or $result.owner_times.created_filetime -ne $Observation.Ready.owner_created_filetime -or
            $result.model_verdict -cne 'NOT_EVALUATED' -or $result.other_processes_changed){throw 'OBSERVER_COMPLETION_DIFFERS'}
        return [pscustomobject]@{observer_exit=$Observation.Actual.ExitCode;launcher_exit=$Observation.Launcher.ExitCode;native_exit=$NativeExitCode;
            snapshots=$result.snapshots;model_verdict='NOT_EVALUATED';result_path=(Join-Path $Observation.Directory 'result.json')}
    }finally{
        $Observation.Actual.Dispose();$Observation.Launcher.Dispose();$Observation.SourceLock.Dispose()
    }
}
