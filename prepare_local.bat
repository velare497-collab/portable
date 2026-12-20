@echo off
rem Варіант Б: вшити pygame у папку libs (потрібен встановлений Python 3 та інтернет, один раз).
cd /d "%~dp0"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% -m pip install pygame --target libs --upgrade || (echo Не вдалося. & pause & exit /b 1)
echo Готово: pygame лежить у папці libs. Запуск: %PY% car_game.py
pause
