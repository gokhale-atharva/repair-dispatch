param([switch]$Local, [switch]$Open)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if ($Open) {
    try {
        $dispatchHealth = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8501/_stcore/health' -TimeoutSec 2
        if ($dispatchHealth.StatusCode -eq 200) {
            Start-Process 'http://127.0.0.1:8501'
            exit 0
        }
    } catch {
        # Start the local app when no server is listening.
    }
}
$sharedPython = Join-Path $PSScriptRoot '../../work/.venv/Scripts/python.exe'
$projectPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (Test-Path -LiteralPath $projectPython) {
    $dispatchPython = $projectPython
} elseif (Test-Path -LiteralPath $sharedPython) {
    $dispatchPython = $sharedPython
} else {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $projectPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $dispatchPython = $projectPython
}
if ($Local) {
    $env:DISPATCH_LOCAL = '1'
} else {
    docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        docker desktop start --timeout 90
        if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop could not start. Use -Local for offline testing.' }
    }
    docker compose up -d --wait
    if ($LASTEXITCODE -ne 0) {
        throw 'Start Docker Desktop and retry, or launch with -Local for offline testing.'
    }
    if (-not $env:DISPATCH_POSTGRES) {
        $env:DISPATCH_POSTGRES = 'postgresql://dispatch:dispatch@127.0.0.1:55432/dispatch'
    }
    if (-not $env:DISPATCH_MONGO) { $env:DISPATCH_MONGO = 'mongodb://127.0.0.1:57017/' }
}
$dispatchHeadless = if ($Open) { 'false' } else { 'true' }
& $dispatchPython -m streamlit run app.py --server.headless $dispatchHeadless
