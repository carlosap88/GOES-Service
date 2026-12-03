param([string]$Python = 'py')

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Join-Path $PSScriptRoot '..')
try {
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el entorno Python.' }

    $venvPython = Join-Path $PWD.Path '.venv\Scripts\python.exe'
    & $venvPython -m pip install -e '.[all]'
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias.' }

    & $venvPython -m goes_service --config config/settings.example.yaml config-check
    if ($LASTEXITCODE -ne 0) { throw 'La configuracion de ejemplo no es valida.' }

    Write-Host 'Ejecute: .\.venv\Scripts\goes-service.exe --config config/settings.example.yaml doctor'
} finally {
    Pop-Location
}
