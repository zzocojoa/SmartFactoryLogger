param(
    [Parameter(Mandatory = $true)][string]$LiteralPath,
    [ValidateRange(1, 16777216)][int]$MaxBytes = 1048576
)

$ErrorActionPreference = 'Stop'
$path = [IO.Path]::GetFullPath($LiteralPath)
if (([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
    throw 'Linked diagnostic result refused'
}

# Read only finished, bounded UTF-8 JSON. A read-only sharing mode excludes
# concurrent writers while the size check, read and conversion are performed.
$stream = [IO.File]::Open($path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
try {
    if ($stream.Length -gt $MaxBytes) {
        throw "Diagnostic result exceeds the $MaxBytes byte limit"
    }
    $bytes = [byte[]]::new([int]$stream.Length)
    $offset = 0
    while ($offset -lt $bytes.Length) {
        $read = $stream.Read($bytes, $offset, $bytes.Length - $offset)
        if ($read -eq 0) { throw 'Short diagnostic result read' }
        $offset += $read
    }
    if ($stream.ReadByte() -ne -1) { throw 'Diagnostic result changed during read' }
    $text = [Text.UTF8Encoding]::new($false, $true).GetString($bytes).TrimStart([char]0xFEFF)
    ConvertFrom-Json -InputObject $text
} finally {
    $stream.Dispose()
}
