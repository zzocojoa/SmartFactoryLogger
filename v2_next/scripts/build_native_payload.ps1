param([Parameter(Mandatory = $true)][string]$PythonPath)

$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath (Join-Path $PSScriptRoot '..')).FullName
$python = (Get-Item -LiteralPath $PythonPath).FullName
$crate = Join-Path $root 'backend\native\sfl-payload\Cargo.toml'
$lock = Join-Path $root 'backend\requirements-rust-build.lock'
$toolchain = '1.90.0-x86_64-pc-windows-msvc'
$rustup = (Get-Command rustup.exe -ErrorAction Stop).Source
$wheelDir = Join-Path ([IO.Path]::GetTempPath()) ('sfl-native-wheel-' + [guid]::NewGuid().ToString('N'))
$previousEngine = $env:SFL_PAYLOAD_ENGINE
$previousPython = $env:PYO3_PYTHON
$previousTarget = $env:CARGO_TARGET_DIR

function Invoke-NativeBuildStep([scriptblock]$Command, [string]$Description) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Description failed (exit $LASTEXITCODE)" }
}

Push-Location $root
try {
    Invoke-NativeBuildStep { & $python -c 'import platform, struct, sys; assert sys.version_info[:2] == (3,12) and platform.machine() == ''AMD64'' and struct.calcsize(''P'') == 8 and sys.prefix != sys.base_prefix' } 'CPython 3.12 x64 venv check'
    Invoke-NativeBuildStep { & $rustup toolchain install $toolchain --profile minimal } 'Pinned Rust toolchain setup'
    Invoke-NativeBuildStep { & $python -m pip install --disable-pip-version-check --require-virtualenv --require-hashes --only-binary=:all: -r $lock } 'Pinned maturin installation'
    $env:PYO3_PYTHON = $python
    $env:CARGO_TARGET_DIR = Join-Path $root 'backend\build\native-target'
    Invoke-NativeBuildStep { & $rustup run $toolchain cargo test --locked --manifest-path $crate } 'Rust kernel tests'
    New-Item -ItemType Directory -Path $wheelDir | Out-Null
    Invoke-NativeBuildStep { & $rustup run $toolchain $python -m maturin build --release --locked --manifest-path $crate --interpreter $python --out $wheelDir } 'Native wheel build'
    $wheels = @(Get-ChildItem -LiteralPath $wheelDir -File -Filter 'sfl_payload_native-*-cp312-cp312-win_amd64.whl')
    if ($wheels.Count -ne 1) { throw 'Expected exactly one CPython 3.12 Windows x64 native wheel' }
    Invoke-NativeBuildStep { & $python -m pip install --disable-pip-version-check --require-virtualenv --no-deps --force-reinstall $wheels[0].FullName } 'Native wheel installation'
    $env:SFL_PAYLOAD_ENGINE = 'rust'
    Invoke-NativeBuildStep { & $python -m unittest backend.tests.test_rust_payload_parity } 'Forced Rust payload parity'
} finally {
    $env:SFL_PAYLOAD_ENGINE = $previousEngine
    $env:PYO3_PYTHON = $previousPython
    $env:CARGO_TARGET_DIR = $previousTarget
    Pop-Location
    if (Test-Path -LiteralPath $wheelDir) {
        $resolved = (Get-Item -LiteralPath $wheelDir).FullName
        if ($resolved -eq $wheelDir -and (Split-Path -Parent $resolved) -eq [IO.Path]::GetTempPath().TrimEnd('\')) {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}
