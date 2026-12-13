@echo off
REM scripts\run_merkez_export.bat
REM Reis'in Windows Task Scheduler'inin haftada bir (Cuma aksami) cagiracagi
REM sarmalayici. Tek basina calistirmak icin de kullanilabilir (cift tikla
REM veya PowerShell'den ".\scripts\run_merkez_export.bat").
REM
REM Adim adim: once repoyu gunceller (bot auto-commit'leriyle cakismamak
REM icin), sonra export_merkez_weekly_prices.py'yi calistirir (o script
REM kendi icinde git add/commit/push yapar). Her calistirma
REM %USERPROFILE%\merkez_export_log.txt dosyasina EKLENEREK (append)
REM loglanir -- Task Scheduler gozden kacarsa buradan kontrol edilebilir.

setlocal
set REPO_DIR=C:\Users\erhan\cta-erhan-terminal
set LOG_FILE=%USERPROFILE%\merkez_export_log.txt

echo ============================================================ >> "%LOG_FILE%"
echo %date% %time% - calistirma basladi >> "%LOG_FILE%"

cd /d "%REPO_DIR%"
git pull origin main >> "%LOG_FILE%" 2>&1

python scripts\export_merkez_weekly_prices.py >> "%LOG_FILE%" 2>&1

echo %date% %time% - calistirma bitti (exit kodu: %ERRORLEVEL%) >> "%LOG_FILE%"
endlocal
