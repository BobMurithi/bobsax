@echo off
title BobSave - Cloudflare Tunnel Setup
color 0a

echo ==========================================
echo  BobSave - Launching via Cloudflare Tunnel
echo ==========================================
echo.
echo [1] Starting Flask application...
echo.

REM Start Flask app in a new window
start "FlaskApp" cmd /k "cd /d %~dp0 python -c \"import os; os.environ['OPENAI_API_KEY']='test'; os.environ['SECRET_KEY']='test_key'; exec(open('app.py').read())\""

timeout /t 3 >nul

echo.
echo [2] Starting Cloudflare Tunnel...
echo.

REM Start cloudflared tunnel in a new window
start "CloudflareTunnel" cmd /k "cloudflared tunnel run bobsave"

echo.
echo ==========================================
echo  ✅ Both services are starting...
echo.
echo  🌐 Visit: https://bobsave.co.ke
echo.
echo  ⏳ Keep BOTH windows open for the site to work!
echo.
echo  📱 Press any key to continue or close this manually...
echo.
pause >nul