param([int]$Port=8766,[switch]$NoBrowser)
$ErrorActionPreference='Stop'
if($Port -lt 1 -or $Port -gt 65535){throw 'Invalid port'}
$dashboardRoot=Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$dashboardUrl="http://127.0.0.1:$Port/"
$dashboardState=$null
try{$dashboardState=Invoke-RestMethod -Uri ($dashboardUrl+'api/state') -TimeoutSec 3}catch{}
if($dashboardState){
    if($dashboardState.schema -ne 'sfl-taskmaster-dashboard-v1' -or $dashboardState.repoRoot -ne $dashboardRoot){throw 'This port belongs to another dashboard. Choose another -Port.'}
}else{
    $dashboardNode=(Get-Command node -ErrorAction Stop).Source
    $dashboardLog=& $dashboardNode (Join-Path $dashboardRoot 'scripts/artifact-work.cjs') dashboard $Port
    if($LASTEXITCODE -ne 0 -or !$dashboardLog){throw 'Dashboard log directory unavailable'}
    New-Item -ItemType Directory -Path $dashboardLog | Out-Null
    $dashboardProcess=Start-Process -FilePath $dashboardNode -ArgumentList @(('"'+(Join-Path $PSScriptRoot 'server.cjs')+'"'),'--port',"$Port") -WorkingDirectory $dashboardRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $dashboardLog 'stdout.log') -RedirectStandardError (Join-Path $dashboardLog 'stderr.log')
    $dashboardProcess.Id | Set-Content -LiteralPath (Join-Path $dashboardLog 'pid.txt')
    for($dashboardTry=0;$dashboardTry -lt 40;$dashboardTry++){
        try{$dashboardState=Invoke-RestMethod -Uri ($dashboardUrl+'api/state') -TimeoutSec 1;break}catch{Start-Sleep -Milliseconds 250}
    }
    if(-not $dashboardState -or $dashboardState.schema -ne 'sfl-taskmaster-dashboard-v1' -or $dashboardState.repoRoot -ne $dashboardRoot){throw "Dashboard did not become ready. See $dashboardLog"}
}
if(-not $NoBrowser){Start-Process $dashboardUrl}
Write-Output ('DASHBOARD_URL='+$dashboardUrl)
