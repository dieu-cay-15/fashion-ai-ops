# Script sao lưu tự động PostgreSQL hàng ngày cho Fashion AI-Ops Pilot v2 (giữ lại 14 ngày gần nhất)
# Có thể đăng ký chạy tự động 02:00 sáng hàng ngày qua Windows Task Scheduler:
#   schtasks /create /tn "FashionAIOps_DailyBackup" /tr "powershell -ExecutionPolicy Bypass -File c:\Users\Administrator\gia\fashion-ai-ops\scripts\backup_pg.ps1" /sc daily /st 02:00

$ErrorActionPreference = "Stop"
$backupDir = "c:\Users\Administrator\gia\fashion-ai-ops\backups"
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$outFile = Join-Path $backupDir "fashion_ai_ops_$stamp.sql"

Write-Host "[Backup] Dang sao luu PostgreSQL (container fashion_ops_postgres)..." -ForegroundColor Cyan
docker exec fashion_ops_postgres pg_dump -U fashion_ops -d fashion_ai_ops > $outFile

if ((Test-Path $outFile) -and ((Get-Item $outFile).Length -gt 0)) {
    Compress-Archive -Path $outFile -DestinationPath "$outFile.zip" -Force
    Remove-Item $outFile -Force
    Write-Host "[Backup] Thanh cong: $outFile.zip" -ForegroundColor Green
} else {
    Write-Error "Backup that bai hoac file rong!"
}

# Xóa bản backup cũ hơn 14 ngày
Get-ChildItem -Path $backupDir -Filter "*.zip" | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-14) } | Remove-Item -Force
Write-Host "[Backup] Hoan tat don dep ban sao luu cu hon 14 ngay." -ForegroundColor Yellow
