$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Khoi dong Fashion AI-Ops Backend (FastAPI :8000)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\backend'; & '.\.venv\Scripts\uvicorn.exe' app.main:app --host 127.0.0.1 --port 8000 --reload"

Write-Host "Khoi dong Fashion AI-Ops Frontend (Next.js :3000)..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\frontend'; npm run dev"

Write-Host "Truy cap giao dien tai: http://localhost:3000" -ForegroundColor Yellow
Write-Host "Tai lieu API (Swagger): http://127.0.0.1:8000/docs" -ForegroundColor Yellow
