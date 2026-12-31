# Install homr with NVIDIA GPU support in its own environment (.venv-homr).
# Its GPU packages clash with packages in .venv. Needs uv on PATH.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv-homr'
$python = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path $python)) {
    uv venv --python 3.12 $venv
    if ($LASTEXITCODE) { throw 'uv venv failed' }
}
uv pip install --python $python 'homr[cuda]==1.0.0'
if ($LASTEXITCODE) { throw 'installing homr failed' }

# Download the model files now instead of on the first conversion.
& (Join-Path $venv 'Scripts\homr.exe') --init
if ($LASTEXITCODE) { throw 'downloading the homr models failed' }
