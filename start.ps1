$ErrorActionPreference = "Stop"

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "Python غير مثبت أو غير مضاف إلى PATH." -ForegroundColor Red
    Write-Host "ثبّت Python 3.11 أو أحدث من python.org ثم أعد تشغيل الملف."
    Read-Host "اضغط Enter للإغلاق"
    exit 1
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "تجهيز بيئة التشغيل لأول مرة..." -ForegroundColor Cyan
    python -m venv .venv
    & ".venv\Scripts\python.exe" -m pip install -r requirements.txt
}

Write-Host "تشغيل مِداد على http://127.0.0.1:5000" -ForegroundColor Green
Start-Process "http://127.0.0.1:5000"
& ".venv\Scripts\python.exe" run.py
