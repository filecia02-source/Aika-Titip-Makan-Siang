@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Bot Titip Siang
python -c "import discord, dotenv, aiohttp, tzdata" 2>nul || python -m pip install --user -r requirements.txt
echo Menyalakan bot... (tutup jendela ini untuk mematikan)
python bot.py
pause
