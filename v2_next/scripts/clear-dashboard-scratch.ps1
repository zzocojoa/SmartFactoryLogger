# Accept only the generating process's in-memory list of disposable dashboard previews.
param([Parameter(Mandatory)][string]$Root,[Parameter(Mandatory)][string]$Day,
      [Parameter(Mandatory)][string]$RunId,[Parameter(Mandatory)][string]$PreviewJson)
$ErrorActionPreference='Stop'
if($Day -notmatch '^\d{8}$' -or $RunId -notmatch '^dashboard-qa-[0-9a-f]{10}-[0-9a-f-]{36}$'){throw 'Invalid run'}
function Assert-RegularPath([string]$p) {
  $entry=Get-Item -LiteralPath $p -Force
  if($entry.FullName -ne $p){throw 'Unresolved path'}
  for($q=$entry;$q;){
    if(($q.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $q.LinkType){throw 'Link'}
    if($q.PSIsContainer){$q=$q.Parent}else{$q=$q.Directory}
  }
  return $entry
}
$dir=Join-Path $Root "runs\$Day\$RunId"
$report=Join-Path $dir 'evidence\result.json'
$receipt=Join-Path $dir 'run.json'
$scratch=Join-Path $dir 'scratch'
$null=Assert-RegularPath $receipt
$null=Assert-RegularPath $report
$null=Assert-RegularPath $scratch
$run=Get-Content -Raw -LiteralPath $receipt|ConvertFrom-Json
$result=Get-Content -Raw -LiteralPath $report|ConvertFrom-Json
if($run.state -ne 'finished' -or $run.task -ne 'dashboard-qa' -or $result.status -ne 'PASS'){throw 'Not finished'}
$previews=@($PreviewJson|ConvertFrom-Json)
$files=@(Get-ChildItem -LiteralPath $scratch -Force)
if(!$files.Count){return}
if($previews.Count -ne 4 -or $files.Count -ne 4 -or @($previews.name|Sort-Object -Unique).Count -ne 4){throw 'Mixed scratch'}
function Confirm-Preview($row){
  if($row.name -cnotin @('desktop.png','mobile.png','runtime-model.png','desktop-final.png')){throw 'Unexpected file'}
  $path=Join-Path $scratch $row.name
  $f=Assert-RegularPath $path
  if($f.PSIsContainer -or $f.Length -ne $row.bytes -or ($f.LastWriteTimeUtc.Ticks - 621355968000000000L) -ne [long]$row.ticks){throw 'Changed'}
  $stream=[IO.File]::Open($path,'Open','Read','None')
  $stream.Dispose()
  return $path
}
foreach($row in $previews){$null=Confirm-Preview $row}
foreach($row in $previews){
  $file=Confirm-Preview $row
  Remove-Item -LiteralPath $file
  if(Test-Path -LiteralPath $file){throw 'Deletion not confirmed'}
}
if(!(Test-Path -LiteralPath $report -PathType Leaf)){throw 'Report missing'}
