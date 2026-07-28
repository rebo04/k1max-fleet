@echo off
REM Doble clic para levantar el dashboard del fleet K1 Max en Windows.
REM Created by Arturo Rebolledo
cd /d "%~dp0.."

where py >nul 2>nul
if %errorlevel%==0 (
    set PYCMD=py
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set PYCMD=python
    ) else (
        echo.
        echo  No se encontro Python en esta PC.
        echo  Instalalo desde https://www.python.org/downloads/
        echo  IMPORTANTE: marca la casilla "Add python.exe to PATH" al instalar.
        echo.
        pause
        exit /b 1
    )
)

echo.
echo  Iniciando el dashboard del fleet K1 Max...
echo  Deja esta ventana abierta mientras lo uses. Ctrl+C para detener.
echo.
%PYCMD% dashboard\server.py %*
pause
