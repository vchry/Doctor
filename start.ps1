# One-command launcher for SetupScout (Backend + Frontend)
$ErrorActionPreference = "Stop"

$backend = Start-Process -FilePath ".\.venv\Scripts\uvicorn.exe" `
    -ArgumentList "app.main:app", "--app-dir", "backend", "--host", "127.0.0.1", "--port", "8000" `
    -PassThru

Write-Host "Starting SetupScout backend (PID $($backend.Id)) on http://127.0.0.1:8000..."

$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    if ($backend.HasExited) {
        Write-Warning "Backend process exited early (check if port 8000 is already in use)."
        break
    }
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 1
        if ($resp.status -eq "ok") {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Milliseconds 500
    }
}

if (-not $ready) {
    Write-Warning "Backend /health did not respond in time; Vite proxy may show connection errors until backend is ready."
} else {
    Write-Host "Backend is ready."
}

Push-Location frontend
try {
    npm run dev
} finally {
    Pop-Location
    if ($backend -and !$backend.HasExited) {
        Stop-Process -Id $backend.Id -Force
    }
}
