@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Запускаем Discord-бота и локальный сайт...
start "Discord Bot" cmd /k "python -u main.py"
timeout /t 3 /nobreak >nul
echo Открываем публичный HTTPS-туннель (Cloudflare)...
cloudflared tunnel --url http://localhost:8080
pause
