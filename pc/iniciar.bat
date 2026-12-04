@echo off
rem Abre o programa da mesa ajustavel (camera + MQTT).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Ambiente nao instalado: rode instalar.bat primeiro.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" main.py %*
if errorlevel 1 (
  echo.
  echo O programa terminou com erro. Veja a mensagem acima.
  pause
)
