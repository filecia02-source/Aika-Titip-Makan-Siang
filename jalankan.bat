@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Bot Titip Siang
python -c "import discord, dotenv, aiohttp, tzdata" 2>nul || python -m pip install --user -r requirements.txt
set ulang=0
echo Menyalakan bot... (tutup jendela ini untuk mematikan)

:nyala
python bot.py
rem 0 = dimatikan, 2 = ada yang harus dibetulkan dulu. Selain itu crash: nyalakan lagi.
if %errorlevel%==0 goto selesai
if %errorlevel%==2 goto selesai
set /a ulang+=1
set jeda=10
rem Crash terus-terusan: lebih jarang, supaya Discord tidak memblokir bot.
if %ulang% gtr 5 set jeda=120
echo [%date% %time:~0,8%] Bot crash, dinyalakan lagi %jeda% detik lagi. Rinciannya di data\bot.log
set /a hitung=jeda+1
ping -n %hitung% 127.0.0.1 >nul
goto nyala

:selesai
pause
