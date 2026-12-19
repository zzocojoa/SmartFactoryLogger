param([Parameter(Mandatory = $true)][string]$OutputRoot)

$ErrorActionPreference = 'Stop'
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path -LiteralPath $OutputRoot) { throw 'Use a new fixture directory' }
New-Item -ItemType Directory -Path $OutputRoot | Out-Null
$compiler = Join-Path $env:windir 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$hostPath = Join-Path $OutputRoot 'HiddenRecoveryHost.exe'
& $compiler /nologo /target:winexe ("/out:" + $hostPath) (Join-Path $PSScriptRoot 'HiddenRecoveryHost.cs')
if ($LASTEXITCODE -ne 0) { throw 'Host compilation failed' }

# Simulate the recovered desktop application without starting the product.
$guiSource = Join-Path $OutputRoot 'ProbeGui.cs'
@'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
internal static class ProbeGui {
    [DllImport("kernel32.dll")] static extern uint GetConsoleCP();
    [DllImport("kernel32.dll")] static extern IntPtr GetConsoleWindow();
    static int Main(string[] args) {
        File.WriteAllText(args[0], GetConsoleCP() + "," + GetConsoleWindow().ToInt64());
        if (args.Length == 1) Thread.Sleep(12000);
        return 0;
    }
}
'@ | Set-Content -LiteralPath $guiSource -Encoding utf8
$guiPath = Join-Path $OutputRoot 'ProbeGui.exe'
& $compiler /nologo /target:winexe ("/out:" + $guiPath) $guiSource
if ($LASTEXITCODE -ne 0) { throw 'GUI fixture compilation failed' }
$consolePath = Join-Path $OutputRoot 'ProbeConsole.exe'
& $compiler /nologo /target:exe ("/out:" + $consolePath) $guiSource
if ($LASTEXITCODE -ne 0) { throw 'Console fixture compilation failed' }

function New-Case([string]$Name, [string]$Body) {
    $directory = Join-Path $OutputRoot $Name
    New-Item -ItemType Directory -Path $directory | Out-Null
    Copy-Item -LiteralPath $hostPath, $guiPath, $consolePath -Destination $directory
    $script = Join-Path $directory 'worker.ps1'
    $Body | Set-Content -LiteralPath $script -Encoding utf8
    [pscustomobject]@{ Directory = $directory; Hash = (Get-FileHash -LiteralPath $script).Hash }
}

function Invoke-Case($Case, [string]$Hash) {
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = Join-Path $Case.Directory 'HiddenRecoveryHost.exe'
    $start.Arguments = 'worker.ps1 ' + $Hash
    $start.WorkingDirectory = $Case.Directory
    $start.UseShellExecute = $false
    $process = [Diagnostics.Process]::Start($start)
    try {
        if (!$process.WaitForExit(30000)) { throw 'Host did not return within 30 seconds' }
        $process.ExitCode
    } finally { $process.Dispose() }
}

$normal = New-Case 'normal' @'
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class ProbeConsole {
 [DllImport("kernel32.dll")] public static extern uint GetConsoleCP();
 [DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
}
"@
& (Join-Path $PSScriptRoot 'ProbeConsole.exe') (Join-Path $PSScriptRoot 'native-console.txt') 'instant'
if ($LASTEXITCODE -ne 0) { throw 'Native recovery child failed' }
$gui = Start-Process -FilePath (Join-Path $PSScriptRoot 'ProbeGui.exe') -ArgumentList ('"'+(Join-Path $PSScriptRoot 'gui-console.txt')+'"') -PassThru
@{codePage=[ProbeConsole]::GetConsoleCP();window=[ProbeConsole]::GetConsoleWindow().ToInt64();guiPid=$gui.Id} |
    ConvertTo-Json -Compress | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'worker-console.json') -Encoding utf8
exit 0
'@
if ((Invoke-Case $normal $normal.Hash) -ne 0) { throw 'Normal host execution failed' }
$worker = Get-Content -LiteralPath (Join-Path $normal.Directory 'worker-console.json') -Raw | ConvertFrom-Json
if ($worker.window -ne 0) { throw 'Worker owns a console window' }
$nativeConsole = (Get-Content -LiteralPath (Join-Path $normal.Directory 'native-console.txt') -Raw).Split(',')
if ($nativeConsole.Count -ne 2 -or $nativeConsole[1] -ne '0') { throw 'Native recovery child owns a console window' }
$guiResult = Join-Path $normal.Directory 'gui-console.txt'
$deadline = [DateTime]::UtcNow.AddSeconds(5)
while (!(Test-Path -LiteralPath $guiResult) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 100 }
if ((Get-Content -LiteralPath $guiResult -Raw) -ne '0,0') { throw 'Recovered GUI owns a console' }
$gui = Get-Process -Id $worker.guiPid -ErrorAction Stop
if ($gui.HasExited) { throw 'GUI did not survive controller exit' }
$gui.WaitForExit(15000) | Out-Null

$failure = New-Case 'failure' 'Write-Output "fixture stdout"; [Console]::Error.WriteLine("fixture stderr"); exit 7'
if ((Invoke-Case $failure $failure.Hash) -ne 7) { throw 'Worker failure exit was not propagated' }
if (!(Get-Content -LiteralPath (Join-Path $failure.Directory 'recovery-stdout.log') -Raw).Contains('fixture stdout') -or
    !(Get-Content -LiteralPath (Join-Path $failure.Directory 'recovery-stderr.log') -Raw).Contains('fixture stderr')) {
    throw 'Worker output was not captured'
}
$wrong = New-Case 'wrong-hash' 'Set-Content -LiteralPath (Join-Path $PSScriptRoot "ran.txt") -Value "unexpected"'
if ((Invoke-Case $wrong ('0' * 64)) -ne 1 -or (Test-Path -LiteralPath (Join-Path $wrong.Directory 'ran.txt'))) {
    throw 'Unverified worker was executed'
}
if ((Invoke-Case $normal $normal.Hash) -ne 1) { throw 'Reused output directory was accepted' }

[pscustomobject]@{ result = 'PASS'; workerConsoleWindow = $false; nativeChildConsoleWindow = $false; recoveredGuiConsole = $false;
    guiSurvivedHostExit = $true; failureExit = 7; outputCaptured = $true; hashMismatchRejected = $true; rerunRejected = $true;
    host = $hostPath } | ConvertTo-Json -Compress
