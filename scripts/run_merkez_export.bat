@echo off
REM scripts\run_merkez_export.bat
REM Reis'in Windows Task Scheduler'inin haftada bir (Cuma aksami) cagiracagi
REM sarmalayici. Tek basina calistirmak icin de kullanilabilir (cift tikla
REM veya PowerShell'den ".\scripts\run_merkez_export.bat").
REM
REM Adim adim: once repoyu gunceller (bot auto-commit'leriyle cakismamak
REM icin), sonra MERKEZ'in CANLI snapshot'ini "merkez_live" docker
REM container'indan (named volume icinde, Windows dosya sisteminde duz
REM bir yol olarak GORUNMUYOR -- 2026-12-13 bulgusu) "docker cp" ile
REM disari kopyalar, sonra export_merkez_weekly_prices.py'yi bu taze
REM kopyayi gosteren MERKEZ_SNAPSHOT_PATH ile calistirir (o script kendi
REM icinde git add/commit/push yapar). Her calistirma
REM %USERPROFILE%\merkez_export_log.txt dosyasina EKLENEREK (append)
REM loglanir -- Task Scheduler gozden kacarsa buradan kontrol edilebilir.

setlocal
set REPO_DIR=C:\Users\erhan\cta-erhan-terminal
set LOG_FILE=%USERPROFILE%\merkez_export_log.txt
set MERKEZ_SNAPSHOT_PATH=%TEMP%\merkez_snapshot_live.json

echo ============================================================ >> "%LOG_FILE%"
echo %date% %time% - calistirma basladi >> "%LOG_FILE%"

cd /d "%REPO_DIR%"
git pull origin main >> "%LOG_FILE%" 2>&1

docker cp merkez_live:/app/data/merkez_snapshot.json "%MERKEZ_SNAPSHOT_PATH%" >> "%LOG_FILE%" 2>&1
if errorlevel 1 (
    echo [FATAL] docker cp basarisiz -- merkez_live container calismiyor olabilir, export atlandi. >> "%LOG_FILE%"
    goto son
)

python scripts\export_merkez_weekly_prices.py >> "%LOG_FILE%" 2>&1

:son

echo %date% %time% - calistirma bitti (exit kodu: %ERRORLEVEL%) >> "%LOG_FILE%"
endlocal
