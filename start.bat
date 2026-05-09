@echo off
chcp 65001 >nul
title VotaIgreja

cd /d "%~dp0"

echo.
echo  ==========================================
echo    VotaIgreja v3 - Sistema de Eleicoes
echo  ==========================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERRO] Python nao encontrado. Instale em python.org
    pause
    exit /b 1
)

if not exist venv (
    echo Criando ambiente virtual...
    python -m venv venv
)

call venv\Scripts\activate.bat

echo Instalando dependencias...
pip install -q -r requirements.txt

if not exist uploads mkdir uploads
if not exist logs mkdir logs
if not exist uploads\candidates mkdir uploads\candidates
if not exist uploads\elections mkdir uploads\elections
if not exist uploads\avatars mkdir uploads\avatars

echo Configurando firewall...
netsh advfirewall firewall show rule name="VotaIgreja-5000" >nul 2>&1
if errorlevel 1 (
    netsh advfirewall firewall add rule name="VotaIgreja-5000" dir=in action=allow protocol=TCP localport=5000 >nul 2>&1
    if errorlevel 1 (
        echo [AVISO] Execute como Administrador para liberar o firewall.
    ) else (
        echo [OK] Porta 5000 liberada no Firewall.
    )
) else (
    echo [OK] Porta 5000 ja liberada no Firewall.
)

set LOCAL_IP=
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /i "IPv4" ^| findstr /v "127.0.0.1"') do (
    set LOCAL_IP=%%a
    goto found
)
:found
set LOCAL_IP=%LOCAL_IP: =%

echo.
echo  ==========================================
echo   ACESSO AO SISTEMA
echo  ==========================================
echo   Nesta maquina : http://localhost:5000
if defined LOCAL_IP (
    echo   Rede local    : http://%LOCAL_IP%:5000
    echo   Use o endereco acima em celulares e outros PCs
)
echo  ------------------------------------------
echo   Login: admin  /  Senha: Admin@123
echo   Altere a senha no primeiro acesso!
echo  ==========================================
echo.
echo  Pressione Ctrl+C para encerrar o servidor.
echo.

python app.py
pause
