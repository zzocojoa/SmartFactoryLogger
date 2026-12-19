param(
    [Parameter(Mandatory = $true)][string]$OutputRoot,
    [string]$PrebuiltDirectory
)

$ErrorActionPreference = 'Stop'
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path -LiteralPath $OutputRoot) { throw 'Use a new fixture directory' }
New-Item -ItemType Directory -Path $OutputRoot | Out-Null
$hostPath = Join-Path $OutputRoot 'BoundedDiagnosticHost.exe'
$childPath = Join-Path $OutputRoot 'ProbeChild.exe'
if ($PrebuiltDirectory) {
    Copy-Item -LiteralPath (Join-Path $PrebuiltDirectory 'BoundedDiagnosticHost.exe') -Destination $hostPath
    Copy-Item -LiteralPath (Join-Path $PrebuiltDirectory 'ProbeChild.exe') -Destination $childPath
} else {
    $compiler = Join-Path $env:windir 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $compiler /nologo /target:winexe ("/out:" + $hostPath) (Join-Path $PSScriptRoot 'BoundedDiagnosticHost.cs')
    if ($LASTEXITCODE -ne 0) { throw 'Diagnostic host compilation failed' }

    $childSource = Join-Path $OutputRoot 'ProbeChild.cs'
    @'
using System;
using System.Runtime.InteropServices;
using System.Threading;
internal static class ProbeChild {
    [DllImport("kernel32.dll", SetLastError=true)] static extern IntPtr VirtualAlloc(IntPtr p, UIntPtr size, uint type, uint protect);
    [DllImport("kernel32.dll")] static extern bool VirtualFree(IntPtr p, UIntPtr size, uint type);
    static int Main(string[] args) {
        if (args[0] == "memory") {
            IntPtr memory = VirtualAlloc(IntPtr.Zero, new UIntPtr(768UL * 1024 * 1024), 0x3000, 4);
            if (memory == IntPtr.Zero) { Console.WriteLine("allocation_denied"); return 7; }
            VirtualFree(memory, UIntPtr.Zero, 0x8000);
            return 0;
        }
        Thread.Sleep(60000);
        return 0;
    }
}
'@ | Set-Content -LiteralPath $childSource -Encoding utf8
    & $compiler /nologo /target:exe ("/out:" + $childPath) $childSource
    if ($LASTEXITCODE -ne 0) { throw 'Child fixture compilation failed' }
}

function New-Case([string]$Name, [string]$Body) {
    $directory = Join-Path $OutputRoot $Name
    New-Item -ItemType Directory -Path $directory | Out-Null
    Copy-Item -LiteralPath $hostPath, $childPath -Destination $directory
    $script = Join-Path $directory 'worker.ps1'
    $Body | Set-Content -LiteralPath $script -Encoding utf8
    [pscustomobject]@{ Directory = $directory; Hash = (Get-FileHash -LiteralPath $script).Hash }
}

function Start-Case($Case, [int]$Timeout, [int]$Memory, [string]$Hash = $Case.Hash) {
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = Join-Path $Case.Directory 'BoundedDiagnosticHost.exe'
    $start.Arguments = 'worker.ps1 ' + $Hash + ' ' + $Timeout + ' ' + $Memory
    $start.WorkingDirectory = $Case.Directory
    $start.UseShellExecute = $false
    [Diagnostics.Process]::Start($start)
}

function Wait-Case([Diagnostics.Process]$Process) {
    if (!$Process.WaitForExit(30000)) { throw 'Fixture host did not finish' }
    $Process.ExitCode
}

function Read-FixturePids($Case) {
    $file = Join-Path $Case.Directory 'pids.json'
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    do {
        if (Test-Path -LiteralPath $file) {
            try { return ([IO.File]::ReadAllText($file) | ConvertFrom-Json) } catch { }
        }
        Start-Sleep -Milliseconds 100
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'Fixture process identities were not recorded'
}

function Confirm-ChildrenStopped($Pids) {
    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    do {
        $left = @(Get-Process -Id @($Pids.root, $Pids.child) -ErrorAction SilentlyContinue)
        if (!$left.Count) { return }
        Start-Sleep -Milliseconds 100
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'A diagnostic process remained alive'
}

$normal = New-Case 'normal' 'Write-Output "fixture stdout"; [Console]::Error.WriteLine("fixture stderr"); exit 7'
$process = Start-Case $normal 10 256
if ((Wait-Case $process) -ne 7) { throw 'Failure code not propagated' }
$process.Dispose()
if (![IO.File]::ReadAllText((Join-Path $normal.Directory 'diagnostic-stdout.log')).Contains('fixture stdout') -or
    ![IO.File]::ReadAllText((Join-Path $normal.Directory 'diagnostic-stderr.log')).Contains('fixture stderr')) {
    throw 'Output capture failed'
}

$spawnChild = @'
$ErrorActionPreference = 'Stop'
$child = Start-Process -FilePath (Join-Path $PSScriptRoot 'ProbeChild.exe') -ArgumentList 'sleep' -PassThru -WindowStyle Hidden
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'pids.json'),(@{root=$PID;child=$child.Id}|ConvertTo-Json -Compress))
'@
$timeout = New-Case 'timeout' ($spawnChild + [Environment]::NewLine + 'Start-Sleep -Seconds 60')
$process = Start-Case $timeout 6 256
$pids = Read-FixturePids $timeout
if ((Wait-Case $process) -ne 124) { throw 'Deadline did not stop the job' }
$process.Dispose()
Confirm-ChildrenStopped $pids

$disconnect = New-Case 'disconnect' ($spawnChild + [Environment]::NewLine + 'Start-Sleep -Seconds 60')
$process = Start-Case $disconnect 30 256
$pids = Read-FixturePids $disconnect
$process.Kill() # Simulate loss of the controller, only this synthetic host.
if (!$process.WaitForExit(5000)) { throw 'Fixture controller did not exit' }
$process.Dispose()
Confirm-ChildrenStopped $pids

$orphan = New-Case 'normal-exit-child-remains' ($spawnChild + [Environment]::NewLine + 'exit 0')
$process = Start-Case $orphan 10 256
$pids = Read-FixturePids $orphan
if ((Wait-Case $process) -ne 2) { throw 'Leftover child was not reported' }
$process.Dispose()
Confirm-ChildrenStopped $pids

$memory = New-Case 'memory' '& (Join-Path $PSScriptRoot "ProbeChild.exe") memory; exit $LASTEXITCODE'
$process = Start-Case $memory 10 256
if ((Wait-Case $process) -ne 7 -or ![IO.File]::ReadAllText((Join-Path $memory.Directory 'diagnostic-stdout.log')).Contains('allocation_denied')) {
    throw 'Job memory limit did not deny the excess allocation'
}
$process.Dispose()

$output = New-Case 'output' '$line="A"*8192; for($i=0;$i -lt 1024;$i++){[Console]::Out.WriteLine($line)}; exit 0'
$process = Start-Case $output 10 256
if ((Wait-Case $process) -ne 125 -or (Get-Item -LiteralPath (Join-Path $output.Directory 'diagnostic-stdout.log')).Length -gt 2MB) {
    throw 'Output cap did not stop the diagnostic job'
}
$process.Dispose()

$wrong = New-Case 'wrong-hash' 'Set-Content -LiteralPath (Join-Path $PSScriptRoot "unexpected.txt") -Value "ran"'
$process = Start-Case $wrong 10 256 ('0' * 64)
if ((Wait-Case $process) -ne 1 -or (Test-Path -LiteralPath (Join-Path $wrong.Directory 'unexpected.txt'))) { throw 'Hash mismatch was not rejected' }
$process.Dispose()

$json = Join-Path $OutputRoot 'small.json'
[IO.File]::WriteAllText($json, '{"value":42}', [Text.UTF8Encoding]::new($false))
if ((& (Join-Path $PSScriptRoot 'Read-DiagnosticJson.ps1') -LiteralPath $json -MaxBytes 100).value -ne 42) { throw 'Bounded JSON read failed' }
$large = Join-Path $OutputRoot 'oversized.json'
[IO.File]::WriteAllText($large, ('{"value":"' + ('x' * 1024) + '"}'), [Text.UTF8Encoding]::new($false))
$rejected = $false
try { & (Join-Path $PSScriptRoot 'Read-DiagnosticJson.ps1') -LiteralPath $large -MaxBytes 100 | Out-Null } catch { $rejected = $true }
if (!$rejected) { throw 'Oversized JSON was accepted' }

[pscustomobject]@{ result='PASS'; timeoutExit=124; timeoutChildrenStopped=$true; controllerLossChildrenStopped=$true;
    leftoverChildrenStopped=$true; memoryLimitDenied=$true; outputLimitExit=125; hashMismatchRejected=$true;
    oversizedJsonRejected=$true; host=$hostPath } | ConvertTo-Json -Compress
