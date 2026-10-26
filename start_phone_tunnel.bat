@echo off
title Vyapar Saarthi - Mobile HTTPS Tunnel
echo ======================================================
echo   Starting Vyapar Saarthi with HTTPS Tunnel for Phone
echo ======================================================
call .\venv\Scripts\activate
python run.py --tunnel
pause
