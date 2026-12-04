@echo off
rem Instala o lado PC da mesa ajustavel: venv, requirements, IPython, prefixo MQTT e atalho.
setlocal
cd /d "%~dp0"
echo ==========================================
echo  Mesa ajustavel - instalacao (lado PC)
echo ==========================================

set "PY="
py -3.11 -c "" >nul 2>nul && set "PY=py -3.11"
if not defined PY py -3.12 -c "" >nul 2>nul && set "PY=py -3.12"
if not defined PY python -c "" >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python nao encontrado. Instale o Python 3.11 em https://www.python.org/downloads/
  echo e marque "Add python.exe to PATH" no instalador.
  goto fim
)
echo Usando: %PY%
%PY% --version

if not exist ".venv\Scripts\python.exe" (
  echo.
  echo [1/4] Criando ambiente virtual .venv ...
  %PY% -m venv .venv || goto erro
) else (
  echo [1/4] Ambiente virtual .venv ja existe
)

echo.
echo [2/4] Instalando requirements.txt e IPython ...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto erro
".venv\Scripts\python.exe" -m pip install -r requirements.txt ipython || goto erro

echo.
if exist "config.local.yaml" (
  echo [3/4] config.local.yaml ja existe, mantido
) else (
  call :prefixo || goto erro
)

echo.
echo [4/4] Criando atalho na area de trabalho ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0criar_atalho.ps1" || goto erro

echo.
echo Pronto! Use o atalho "Mesa Ajustavel" na area de trabalho (ou iniciar.bat).
goto fim

:prefixo
echo [3/4] Prefixo dos topicos MQTT
echo   Tem que ser IGUAL ao MQTT_TOPIC_PREFIX do esp32\include\secrets.h
echo   (funciona como senha: o broker e publico).
set "PREFIXO="
set /p "PREFIXO=  Prefixo: "
if not defined PREFIXO (
  echo   Prefixo vazio: crie config.local.yaml depois (veja config.local.example.yaml^).
  exit /b 0
)
> "config.local.yaml" echo mqtt:
>> "config.local.yaml" echo   topic_prefix: %PREFIXO%
echo   config.local.yaml criado
exit /b 0

:erro
echo.
echo *** Algo deu errado. Veja a mensagem acima. ***

:fim
echo.
if /i not "%~1"=="/nopause" pause
endlocal
