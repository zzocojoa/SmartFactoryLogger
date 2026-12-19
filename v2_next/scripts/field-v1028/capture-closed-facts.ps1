[CmdletBinding()]
param([string]$RequestPath='',[string]$ExpectedRequestSha256='',[switch]$LibraryOnly)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
# Reuse the already exercised path, ACL, JSON, cold-state and hash functions.
$library=[IO.File]::Open((Join-Path $PSScriptRoot 'observe-health-runtime-close.ps1'),'Open','Read','Read')
try{
    $hasher=[Security.Cryptography.SHA256]::Create()
    try{$pin=[BitConverter]::ToString($hasher.ComputeHash($library)).Replace('-','').ToLowerInvariant()}finally{$hasher.Dispose()}
    if($pin -cne '94f458788bb1eea2fbd0a44c20ca092e85a3fc4a9f6a832709edb3182301a170'){throw 'runtime-library-pin'}
    $library.Position=0;$reader=[IO.StreamReader]::new($library,[Text.UTF8Encoding]::new($false,$true),$true,4096,$true)
    try{$source=$reader.ReadToEnd()}finally{$reader.Dispose()}
    $tokens=$null;$errors=$null;$ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$tokens,[ref]$errors)
    if($errors.Count){throw 'runtime-library-parse'}
    foreach($name in @('Require-Runtime','Plain-Runtime','Hash-Runtime','Read-RuntimeBytes','Write-RuntimeBytes','Write-RuntimeJson','Read-RuntimeJson','Observe-Runtime','Assert-RuntimeCold','New-RuntimeResult')){
        $functions=@($ast.FindAll({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq $name},$false))
        if($functions.Count -ne 1){throw 'runtime-library-function'}
        . ([scriptblock]::Create($functions[0].Extent.Text))
    }
}finally{$library.Dispose()}

function Get-CaptureHash([IO.Stream]$Stream,[Diagnostics.Stopwatch]$Clock=$null){
    $h=[Security.Cryptography.SHA256]::Create()
    try{
        $Stream.Position=0
        if($null -eq $Clock){return [BitConverter]::ToString($h.ComputeHash($Stream)).Replace('-','').ToLowerInvariant()}
        $length=$Stream.Length;$count=0L;$buffer=New-Object byte[] 1048576
        while(($read=$Stream.Read($buffer,0,$buffer.Length)) -gt 0){
            Require-Runtime ($Clock.ElapsedMilliseconds -le 900000) 'capture-copy-time-budget'
            $count+=$read;Require-Runtime ($count -le $length) 'capture-copy-length'
            $null=$h.TransformBlock($buffer,0,$read,$null,0)
        }
        $null=$h.TransformFinalBlock([byte[]]@(),0,0)
        Require-Runtime ($count -eq $length -and $Stream.Length -eq $length) 'capture-copy-length'
        return [BitConverter]::ToString($h.Hash).Replace('-','').ToLowerInvariant()
    }finally{$h.Dispose()}
}
function Read-CaptureJson([IO.Stream]$Stream){
    Require-Runtime ($Stream.Length -gt 0 -and $Stream.Length -le 4MB) 'capture-json-budget'
    $Stream.Position=0;$reader=[IO.StreamReader]::new($Stream,[Text.UTF8Encoding]::new($false,$true),$true,4096,$true)
    try{return ($reader.ReadToEnd()|ConvertFrom-Json)}finally{$reader.Dispose()}
}
function Assert-CaptureRequest($Request){
    Require-Runtime (($Request.schema -ceq 'sfl-closed-fact-capture-request-v1' -and $Request.candidate_commit -ceq '0732c8e810be3c46096b397812f53a9767354229') -or
        ($Request.schema -ceq 'sfl-closed-fact-capture-request-v2' -and $Request.candidate_commit -ceq '685dde946e8ce2e34c65c6dde05be16e342f068e') -or
        ($Request.schema -ceq 'sfl-closed-fact-capture-request-v3' -and $Request.candidate_commit -ceq '8de064317d6de42d321afb8395f7a30a1f31cd55')) 'capture-request-contract'
    Require-Runtime ($Request.csv_name -cmatch '^Factory_Integrated_Log_v2_[0-9]{8}_[0-9]{6}\.csv$' -and $Request.logger_service_instance_id -cmatch '^[a-f0-9-]{36}$') 'capture-request-generation'
    Require-Runtime (($Request.minimum_sample_seq -is [int] -or $Request.minimum_sample_seq -is [long]) -and $Request.minimum_sample_seq -gt 0) 'capture-minimum-sequence'
    foreach($name in @('config_sha256','close_result_sha256')){Require-Runtime ($Request.$name -cmatch '^[a-f0-9]{64}$') 'capture-request-pin'}
    Require-Runtime ($Request.close_result_path -cmatch '^C:\\Users\\user\\Desktop\\SmartFactory\\R[0-9a-f]{12}\\result\.json$') 'capture-close-result-path'
}
function Test-CaptureLimit([long]$Limit,[string]$Role){
    $maximum=if($Role -ceq 'image' -or $Role -cmatch '^image_part_[0-9]{8}$'){8589934592L}elseif($Role -cmatch '^image_archive_[0-9]{8}$'){129MB}elseif($Role -cmatch '^image_archive_(?:receipt|retirement)_[0-9]{8}$'){8KB}else{4294967296L}
    return ($Limit -gt 0 -and $Limit -le $maximum)
}
function Get-CaptureImageSelection([string]$DataRoot,$ImageFinal=$null,$Catalog=$null,[string]$CatalogSha256=''){
    # Historical callers/tests without a final receipt select the legacy role.
    # The real capture entry point always passes the held final receipt.
    $legacy=[ordered]@{role='image';name='spot_image_fact.csv';limit=8589934592L;expected_sha256=$null;expected_bytes=$null}
    if($null -eq $ImageFinal){return ,@($legacy)}
    $data=Plain-Runtime $DataRoot
    $inventory=@(Get-ChildItem -LiteralPath $data -Force|ForEach-Object Name)
    Require-Runtime ($inventory -inotcontains 'spot_image_archive_view.json') 'capture-native-image-source-required'
    $names=@($inventory|Where-Object {$_ -ieq 'spot_image_fact.csv' -or $_ -ilike 'spot_image_fact.part-*'})
    $segmented=$null -ne $ImageFinal.PSObject.Properties['segments']
    Require-Runtime ($ImageFinal.sha256 -cmatch '^[a-f0-9]{64}$') 'capture-image-final-binding'
    if(-not $segmented){
        Require-Runtime ((Plain-Runtime $ImageFinal.fact_path) -ieq (Join-Path $data $legacy.name)) 'capture-image-final-binding'
        Require-Runtime ($names.Count -eq 1 -and $names[0] -ceq $legacy.name -and $inventory -inotcontains 'spot_image_fact.parts.json' -and $inventory -inotcontains 'spot_image_fact.parts.lock') 'capture-image-inventory'
        return ,@($legacy)
    }
    $summary=$ImageFinal.segments
    Require-Runtime ($null -ne $Catalog -and $summary.file -ceq 'spot_image_fact.parts.json' -and $summary.sha256 -cmatch '^[a-f0-9]{64}$' -and $CatalogSha256 -ceq $summary.sha256) 'capture-image-catalog-pin'
    $body=$Catalog.body
    Require-Runtime ($body.schema -is [int] -and $body.schema -eq 1 -and $null -eq $body.pending -and $Catalog.checksum -cmatch '^[a-f0-9]{64}$' -and $ImageFinal.enabled -is [bool] -and $ImageFinal.enabled -and $ImageFinal.image_shutdown_id -is [string] -and $ImageFinal.image_shutdown_id.Length -gt 0) 'capture-image-catalog-state'
    $capture=Plain-Runtime $ImageFinal.capture_root
    $binding=Hash-Runtime ([Text.Encoding]::UTF8.GetBytes($data.ToLowerInvariant()+[char]0+$capture.ToLowerInvariant()))
    Require-Runtime ($body.binding -ceq $binding) 'capture-image-catalog-binding'
    $parts=@($body.parts)
    Require-Runtime ($body.parts -is [array] -and $parts.Count -gt 0 -and ($summary.count -is [int] -or $summary.count -is [long]) -and $summary.count -eq $parts.Count) 'capture-image-inventory'
    $specs=[Collections.Generic.List[object]]::new();$total=0L;$rows=0L;$nativeCount=0
    for($n=0;$n -lt $parts.Count;$n++){
        $part=$parts[$n];$name=if($n -eq 0){'spot_image_fact.csv'}else{'spot_image_fact.part-{0:00000000}.csv' -f $n}
        Require-Runtime ($part.name -ceq $name -and $part.stamp -is [array] -and $part.stamp.Count -eq 5 -and $part.sha256 -cmatch '^[a-f0-9]{64}$') 'capture-image-part-binding'
        $size=$part.stamp[2]
        Require-Runtime (($size -is [int] -or $size -is [long]) -and $size -gt 0 -and $size -le $legacy.limit -and ($part.rows -is [int] -or $part.rows -is [long]) -and $part.rows -ge 0) 'capture-image-part-budget'
        $total+=$size;$rows+=$part.rows
        Require-Runtime ($total -le $legacy.limit) 'capture-image-aggregate-budget'
        $prefix='spot_image_archives/'+$name+'/'
        $retirementName=$prefix+'retirement.json';$retirementPath=Join-Path $data $retirementName
        if([IO.File]::Exists($retirementPath)){
            Require-Runtime ($n -gt 0 -and $n -lt ($parts.Count-1) -and $names -cnotcontains $name -and $size -le 128MB) 'capture-image-archive-selection'
            $markerStream=Open-CaptureInput $retirementPath 8KB
            try{$marker=Read-CaptureJson $markerStream;$markerSha=Get-CaptureHash $markerStream;$markerBytes=$markerStream.Length}finally{$markerStream.Dispose()}
            Require-Runtime ($marker.schema -eq 1 -and $marker.state -ceq 'retired' -and $marker.binding -ceq $binding -and $marker.name -ceq $name -and $marker.approval -is [string] -and $marker.approval.Trim().Length -gt 0 -and $marker.archive_sha256 -cmatch '^[a-f0-9]{64}$' -and $marker.receipt_sha256 -cmatch '^[a-f0-9]{64}$' -and $marker.archive_stamp -is [array] -and $marker.archive_stamp.Count -eq 5 -and $marker.receipt_stamp -is [array] -and $marker.receipt_stamp.Count -eq 5) 'capture-image-archive-marker'
            Require-Runtime ($marker.archive_stamp[2] -gt 0 -and $marker.archive_stamp[2] -le 129MB -and $marker.receipt_stamp[2] -gt 0 -and $marker.receipt_stamp[2] -le 8KB) 'capture-image-archive-budget'
            $specs.Add([ordered]@{role=('image_archive_{0:00000000}' -f $n);name=($prefix+'part.csv.zst');limit=129MB;expected_sha256=$marker.archive_sha256;expected_bytes=$marker.archive_stamp[2]})
            $specs.Add([ordered]@{role=('image_archive_receipt_{0:00000000}' -f $n);name=($prefix+'receipt.json');limit=8KB;expected_sha256=$marker.receipt_sha256;expected_bytes=$marker.receipt_stamp[2]})
            $specs.Add([ordered]@{role=('image_archive_retirement_{0:00000000}' -f $n);name=$retirementName;limit=8KB;expected_sha256=$markerSha;expected_bytes=$markerBytes})
        }else{
            Require-Runtime ($names -ccontains $name -and -not [IO.Directory]::Exists($retirementPath)) 'capture-image-part-binding'
            $nativeCount++
            $specs.Add([ordered]@{role=('image_part_{0:00000000}' -f $n);name=$name;limit=$legacy.limit;expected_sha256=$part.sha256;expected_bytes=$size})
        }
    }
    Require-Runtime ($names.Count -eq $nativeCount) 'capture-image-inventory'
    $last=$parts[-1]
    Require-Runtime ((Plain-Runtime $ImageFinal.fact_path) -ieq (Join-Path $data $last.name) -and $ImageFinal.sha256 -ceq $last.sha256 -and ($ImageFinal.row_count -is [int] -or $ImageFinal.row_count -is [long]) -and ($summary.total_rows -is [int] -or $summary.total_rows -is [long]) -and $ImageFinal.row_count -eq $last.rows -and $summary.total_rows -eq $rows) 'capture-image-final-binding'
    $specs.Add([ordered]@{role='image_catalog';name='spot_image_fact.parts.json';limit=4194304L;expected_sha256=$CatalogSha256;expected_bytes=$null})
    return ,@($specs)
}
function Get-CaptureSelection($Metadata,$Request,[string]$DataRoot,$ImageFinal=$null,$Catalog=$null,[string]$CatalogSha256=''){
    Require-Runtime ($Metadata.schema_metadata.git_commit -ceq $Request.candidate_commit -and $Metadata.schema_metadata.logger_service_instance_id -ceq $Request.logger_service_instance_id) 'capture-metadata-generation'
    $close=$Metadata.csv_closeout
    Require-Runtime ($close.finalized -is [bool] -and $close.finalized -and $close.closeout_reason -ceq 'shutdown' -and $close.csv_file_name -ceq $Request.csv_name -and $close.logger_service_instance_id -ceq $Request.logger_service_instance_id) 'capture-metadata-not-finalized'
    Require-Runtime (($close.final_persisted_sample_seq -is [int] -or $close.final_persisted_sample_seq -is [long]) -and $close.final_persisted_sample_seq -ge $Request.minimum_sample_seq) 'capture-closeout-sequence'
    Require-Runtime ($Metadata.schema_metadata.v1_csv_enabled -is [bool] -and -not $Metadata.schema_metadata.v1_csv_enabled) 'capture-v1-not-disabled'
    Require-Runtime (-not [IO.File]::Exists((Join-Path $DataRoot $Request.csv_name.Replace('_v2_','_')))) 'capture-unbound-v1'
    $specs=[Collections.Generic.List[object]]::new()
    $specs.Add([ordered]@{role='v2';name=$Request.csv_name;limit=1073741824L;expected_sha256=$null;expected_bytes=$null})
    $specs.Add([ordered]@{role='metadata';name=$Request.csv_name.Replace('.csv','.metadata.json');limit=4194304L;expected_sha256=$null;expected_bytes=$null})
    $specs.Add([ordered]@{role='observation';name='spot_observation_fact.csv';limit=2147483648L;expected_sha256=$Metadata.spot_observation_fact_manifest.sha256;expected_bytes=$null})
    foreach($spec in (Get-CaptureImageSelection $DataRoot $ImageFinal $Catalog $CatalogSha256)){$specs.Add($spec)}
    $specs.Add([ordered]@{role='image_final';name='spot_image_fact_manifest.final.json';limit=4194304L;expected_sha256=$null;expected_bytes=$null})
    Require-Runtime ($specs[2].expected_sha256 -cmatch '^[a-f0-9]{64}$') 'capture-observation-manifest-pin'
    $absent=[Collections.Generic.List[string]]::new()
    $retention='spot_image_retention.sqlite'
    $retentionAbsent=[Collections.Generic.List[string]]::new()
    foreach($suffix in @('-journal','-wal','-shm')){
        $name=$retention+$suffix;$path=Join-Path $DataRoot $name
        Require-Runtime (-not [IO.File]::Exists($path) -and -not [IO.Directory]::Exists($path)) 'capture-retention-journal-unresolved'
        $retentionAbsent.Add($name)
    }
    $retentionPath=Join-Path $DataRoot $retention
    Require-Runtime (-not [IO.Directory]::Exists($retentionPath)) 'capture-retention-file-required'
    if([IO.File]::Exists($retentionPath)){
        $specs.Add([ordered]@{role='image_retention';name=$retention;limit=2147483648L;expected_sha256=$null;expected_bytes=$null})
    }else{$retentionAbsent.Add($retention)}
    $sections=@(
        @('changeover','changeover_candidate_resolution_fact_manifest','fact_path','sha256'),
        @('phase','process_phase_event_fact_manifest','fact_path','sha256'),
        @('linkage','spot_image_linkage_fact_manifest','fact_path','sha256'),
        @('linkage_report','spot_image_linkage_fact_manifest','report_path','report_sha256'))
    foreach($entry in $sections){
        $property=$Metadata.PSObject.Properties[$entry[1]]
        if($null -eq $property){continue}
        $manifest=$property.Value;$path=Plain-Runtime ([string]$manifest.($entry[2]))
        Require-Runtime ([IO.Path]::GetDirectoryName($path) -ieq (Plain-Runtime $DataRoot)) 'capture-optional-path'
        $name=[IO.Path]::GetFileName($path)
        Require-Runtime ($name -cmatch '^[A-Za-z0-9_.-]+\.(csv|json)$' -and $name -notmatch '\.\.') 'capture-optional-name'
        if($entry[0] -cin @('changeover','phase') -and $manifest.row_count -eq 0 -and $null -eq $manifest.sha256){
            Require-Runtime (-not [IO.File]::Exists($path) -and -not [IO.Directory]::Exists($path)) 'capture-optional-absence'
            $absent.Add($name);continue
        }
        $expected=[string]$manifest.($entry[3]);Require-Runtime ($expected -cmatch '^[a-f0-9]{64}$') 'capture-optional-pin'
        $specs.Add([ordered]@{role=$entry[0];name=$name;limit=2147483648L;expected_sha256=$expected;expected_bytes=$null})
    }
    Require-Runtime (@($specs|ForEach-Object{[string]$_['name']}|Group-Object|Where-Object Count -gt 1).Count -eq 0) 'capture-role-alias'
    return [pscustomobject]@{specs=@($specs);absent=@($absent);retention_absent=@($retentionAbsent)}
}
function Open-CaptureInput([string]$Path,[long]$Limit,[string]$Role=''){
    Require-Runtime (Test-CaptureLimit $Limit $Role) 'capture-input-limit'
    $pathValue=Plain-Runtime $Path
    $streams=@(Get-Item -LiteralPath $pathValue -Stream * -ErrorAction Stop)
    Require-Runtime ($streams.Count -eq 1 -and $streams[0].Stream -ceq ':$DATA') 'capture-named-stream-unhandled'
    $stream=[IO.File]::Open($pathValue,'Open','Read','Read')
    try{Require-Runtime ($stream.Length -gt 0 -and $stream.Length -le $Limit) 'capture-input-budget';return $stream}
    catch{$stream.Dispose();throw}
}
function Copy-CaptureStream([IO.Stream]$InputStream,[string]$Destination,[long]$Limit,[string]$Role=''){
    Require-Runtime ((Test-CaptureLimit $Limit $Role) -and $InputStream.Length -gt 0 -and $InputStream.Length -le $Limit) 'capture-copy-budget'
    $destinationPath=Plain-Runtime $Destination;$outputStream=$null;$h=$null
    try{
        $outputStream=[IO.File]::Open($destinationPath,'CreateNew','Write','None')
        $h=[Security.Cryptography.SHA256]::Create();$InputStream.Position=0
        $length=$InputStream.Length;$count=0L;$buffer=New-Object byte[] 1048576;$clock=[Diagnostics.Stopwatch]::StartNew()
        while(($read=$InputStream.Read($buffer,0,$buffer.Length)) -gt 0){
            Require-Runtime ($clock.ElapsedMilliseconds -le 900000) 'capture-copy-time-budget'
            $count+=$read;Require-Runtime ($count -le $length) 'capture-copy-length'
            $outputStream.Write($buffer,0,$read);$null=$h.TransformBlock($buffer,0,$read,$null,0)
        }
        $null=$h.TransformFinalBlock([byte[]]@(),0,0);$outputStream.Flush($true)
        Require-Runtime ($count -eq $length -and $InputStream.Length -eq $length) 'capture-copy-length'
        $sha=[BitConverter]::ToString($h.Hash).Replace('-','').ToLowerInvariant()
        $outputStream.Dispose();$outputStream=$null
        $verify=[IO.File]::Open($destinationPath,'Open','Read','Read')
        try{Require-Runtime ($verify.Length -eq $length -and (Get-CaptureHash $verify $clock) -ceq $sha) 'capture-destination-verification'}finally{$verify.Dispose()}
        Require-Runtime ($clock.ElapsedMilliseconds -le 900000) 'capture-copy-time-budget'
        return [ordered]@{bytes=$count;sha256=$sha}
    }finally{if($h){$h.Dispose()};if($outputStream){$outputStream.Dispose()}}
}
function Copy-CaptureInputs($Selection,$Opened,[IO.Stream]$Config,$CloseResult,$ImageFinal,[string]$OutputRoot){
    $copied=[ordered]@{}
    $copied['config.ini']=Copy-CaptureStream $Config (Join-Path $OutputRoot 'config.ini') 4MB
    Require-Runtime ($copied['config.ini'].sha256 -ceq $CloseResult.files.'config.ini'.sha256 -and $copied['config.ini'].bytes -eq $CloseResult.files.'config.ini'.bytes) 'capture-close-copy:config'
    foreach($spec in $Selection.specs){
        $destination=Join-Path $OutputRoot $spec.name
        if($spec.role -cmatch '^image_archive_(?:(?:receipt|retirement)_)?[0-9]{8}$'){
            Require-Runtime ($spec.name -cmatch '^spot_image_archives/spot_image_fact\.part-[0-9]{8}\.csv/(?:part\.csv\.zst|receipt\.json|retirement\.json)$') 'capture-image-archive-copy-path'
            $null=[IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
        }
        $entry=Copy-CaptureStream $Opened[$spec.role] $destination $spec.limit $spec.role
        $copied[$spec.name]=$entry
        if($null -ne $spec.expected_sha256){Require-Runtime ($entry.sha256 -ceq $spec.expected_sha256) ('capture-ledger-hash:'+ $spec.role)}
        if($null -ne $spec.expected_bytes){Require-Runtime ($entry.bytes -eq $spec.expected_bytes) ('capture-ledger-length:'+ $spec.role)}
        if($spec.role -ceq 'image'){Require-Runtime ($entry.sha256 -ceq $ImageFinal.sha256) 'capture-image-final-hash'}
        if($spec.role -cin @('v2','metadata')){Require-Runtime ($entry.sha256 -ceq $CloseResult.files.($spec.name).sha256 -and $entry.bytes -eq $CloseResult.files.($spec.name).bytes) ('capture-close-copy:'+ $spec.role)}
    }
    return $copied
}
if($LibraryOnly){return}
$held=[Collections.Generic.List[IDisposable]]::new();$resultRoot=$null;$files=[ordered]@{};$phase='preflight'
try{
    $native=[Environment]::SystemDirectory+'\WindowsPowerShell\v1.0\powershell.exe'
    $sid='S-1-5-21-2762931165-1280404403-2847611662-1001';$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
    Require-Runtime ($env:COMPUTERNAME -ceq 'DESKTOP-CIIT7LK' -and $identity.User.Value -ceq $sid -and ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) 'capture-server-admin-required'
    Require-Runtime ([Environment]::Is64BitProcess -and $PSVersionTable.PSEdition -ceq 'Desktop' -and $PSVersionTable.PSVersion.ToString() -like '5.1.*' -and [Diagnostics.Process]::GetCurrentProcess().MainModule.FileName -ieq $native) 'capture-native-ps51-required'
    $env:PSModulePath=[IO.Path]::GetDirectoryName($native)+'\Modules'
    $requestBytes=Read-RuntimeBytes $RequestPath
    Require-Runtime ($ExpectedRequestSha256 -cmatch '^[a-f0-9]{64}$' -and (Hash-Runtime $requestBytes) -ceq $ExpectedRequestSha256) 'capture-request-hash'
    $request=Read-RuntimeJson $requestBytes;Assert-CaptureRequest $request
    Assert-RuntimeCold (Observe-Runtime)
    $closeBytes=Read-RuntimeBytes $request.close_result_path
    Require-Runtime ((Hash-Runtime $closeBytes) -ceq $request.close_result_sha256) 'capture-close-result-pin'
    $closeResult=Read-RuntimeJson $closeBytes
    Require-Runtime ($closeResult.status -ceq 'CLOSED_RUNTIME_CAPTURED_REQUIRES_REVIEW' -and $closeResult.forced_termination -is [bool] -and -not $closeResult.forced_termination -and $closeResult.configuration_changed -is [bool] -and -not $closeResult.configuration_changed) 'capture-close-result-status'
    $data='C:\Users\user\AppData\Roaming\SmartFactoryLogger\logs\test_data';$configPath='C:\Users\user\AppData\Roaming\SmartFactoryLogger\config.ini'
    $config=Open-CaptureInput $configPath 4MB;$held.Add($config)
    Require-Runtime ((Get-CaptureHash $config) -ceq $request.config_sha256 -and $closeResult.files.'config.ini'.sha256 -ceq $request.config_sha256) 'capture-config-pin'
    $metadataName=$request.csv_name.Replace('.csv','.metadata.json');$metadataStream=Open-CaptureInput (Join-Path $data $metadataName) 4MB;$held.Add($metadataStream)
    Require-Runtime ((Get-CaptureHash $metadataStream) -ceq $closeResult.files.$metadataName.sha256 -and $metadataStream.Length -eq $closeResult.files.$metadataName.bytes) 'capture-metadata-pin'
    $finalStream=Open-CaptureInput (Join-Path $data 'spot_image_fact_manifest.final.json') 4MB;$held.Add($finalStream)
    $imageFinal=Read-CaptureJson $finalStream;$catalogStream=$null;$catalog=$null;$catalogSha=''
    if($null -ne $imageFinal.PSObject.Properties['segments']){
        $catalogStream=Open-CaptureInput (Join-Path $data 'spot_image_fact.parts.json') 4MB;$held.Add($catalogStream)
        $catalogSha=Get-CaptureHash $catalogStream;$catalog=Read-CaptureJson $catalogStream
    }
    $selection=Get-CaptureSelection (Read-CaptureJson $metadataStream) $request $data $imageFinal $catalog $catalogSha
    $opened=@{};$total=$config.Length
    foreach($spec in $selection.specs){
        $s=switch -CaseSensitive ($spec.role){'metadata'{$metadataStream}'image_final'{$finalStream}'image_catalog'{$catalogStream}default{Open-CaptureInput (Join-Path $data $spec.name) $spec.limit $spec.role}}
        if($spec.role -cnotin @('metadata','image_final','image_catalog')){$held.Add($s)}
        if($null -ne $spec.expected_bytes){Require-Runtime ($s.Length -eq $spec.expected_bytes) ('capture-ledger-length:'+$spec.role)}
        $opened[$spec.role]=$s;$total+=$s.Length
    }
    $factory=Plain-Runtime ([Environment]::GetFolderPath('Desktop')+'\SmartFactory')
    Require-Runtime ($factory -ieq 'C:\Users\user\Desktop\SmartFactory') 'capture-desktop-root'
    Require-Runtime ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($factory)).AvailableFreeSpace -ge $total+64MB) 'capture-space-budget'
    Assert-RuntimeCold (Observe-Runtime)
    $resultRoot=New-RuntimeResult $factory $sid;$phase='selected-copy'
    $files['request.json']=Write-RuntimeBytes ($resultRoot+'\request.json') $requestBytes
    $copied=Copy-CaptureInputs $selection $opened $config $closeResult $imageFinal $resultRoot
    foreach($name in $copied.Keys){$files[$name]=$copied[$name]}
    $null=Get-CaptureImageSelection $data $imageFinal $catalog $catalogSha
    foreach($name in $selection.absent){Require-Runtime (-not [IO.File]::Exists((Join-Path $data $name))) 'capture-optional-appeared'}
    foreach($name in $selection.retention_absent){$path=Join-Path $data $name;Require-Runtime (-not [IO.File]::Exists($path) -and -not [IO.Directory]::Exists($path)) 'capture-retention-input-appeared'}
    foreach($path in @($configPath)+@($selection.specs|ForEach-Object{Join-Path $data $_.name})){
        $streams=@(Get-Item -LiteralPath (Plain-Runtime $path) -Stream * -ErrorAction Stop)
        Require-Runtime ($streams.Count -eq 1 -and $streams[0].Stream -ceq ':$DATA') 'capture-named-stream-appeared'
    }
    Assert-RuntimeCold (Observe-Runtime)
    $receipt=Write-RuntimeJson ($resultRoot+'\result.json') ([ordered]@{schema='sfl-closed-fact-capture-result-v1';status='CLOSED_SELECTED_INPUTS_CAPTURED_REQUIRES_QA';captured_utc=[DateTimeOffset]::UtcNow.ToString('o');source_root=$data;configuration_source=$configPath;request_sha256=$ExpectedRequestSha256;close_result_sha256=$request.close_result_sha256;files=$files;roles=$selection.specs;absent_optional_inputs=$selection.absent;absent_retention_inputs=$selection.retention_absent;input_locks_held_through_copy=$true;default_streams_only=$true;selected_named_streams=0;source_content_changed=$false;full_backup_created=$false;actual_content_qa='NOT_EVALUATED';full_data_gate='NOT_EVALUATED';release_gate='HOLD';promotion_allowed=$false})
    Write-Host ('RESULT_PATH='+$resultRoot);Write-Host ('RESULT_SHA256='+$receipt.sha256);exit 0
}catch{
    if($resultRoot){$receipt=Write-RuntimeJson ($resultRoot+'\hold.json') ([ordered]@{status='HOLD';phase=$phase;error=$_.Exception.Message;files=$files;partial_files_may_exist=$true;source_content_changed=$false;full_backup_created=$false;release_gate='HOLD'});Write-Host ('RESULT_PATH='+$resultRoot);Write-Host ('HOLD_SHA256='+$receipt.sha256)}
    Write-Host ('CAPTURE_HOLD='+$_.Exception.Message);exit 1
}finally{foreach($s in $held){$s.Dispose()}}
