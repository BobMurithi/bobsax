@echo off
title BobSave - Starting Services
color 0a

echo ==========================================
echo  BobSave - Starting Flask App & Tunnel
echo ==========================================
echo.

REM Start Flask app in background
start "FlaskApp" cmd /k "cd /d %~dp0 python -c \"import os; os.environ['OPENAI_API_KEY']='test'; exec(open('app.py').read())\""

timeout /t 3 >nul

echo.
echo Starting Cloudflare Tunnel...
echo.

REM Start Cloudflare Tunnel in background
start "CloudflareTunnel" cmd /k "cloudflared tunnel run bobsave"

echo.
echo ==========================================
echo  ⏳ Both services starting...
echo  Please wait 3-5 minutes for tunnel to stabilize
echo.
echo  🌐 Visit: https://bobsave.co.ke
echo.
echo  Keep THIS window open to maintain the services.
echo.
echo ==========================================
pause >nul