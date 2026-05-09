#!/bin/bash
set -e
echo "╔══════════════════════════════════════════╗"
echo "║   VotaIgreja v2 - Sistema de Eleições   ║"
echo "╚══════════════════════════════════════════╝"

if [ ! -d "venv" ]; then
    echo "Criando ambiente virtual..."
    python3 -m venv venv
fi
source venv/bin/activate
echo "Instalando dependências..."
pip install -q -r requirements.txt
mkdir -p uploads/{candidates,elections,avatars} logs

# ── Descobrir IP local ────────────────────────────────────────────────────────
LOCAL_IP=""
if command -v ip &>/dev/null; then
    LOCAL_IP=$(ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}')
elif command -v hostname &>/dev/null; then
    LOCAL_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
fi

# ── Abrir porta 5000 no firewall (Linux) ────────────────────────────────────
if command -v ufw &>/dev/null; then
    if ufw status 2>/dev/null | grep -q "Status: active"; then
        echo "Abrindo porta 5000 no UFW (firewall)..."
        sudo ufw allow 5000/tcp >/dev/null 2>&1 || echo "[AVISO] Execute com sudo para liberar o firewall."
    fi
elif command -v firewall-cmd &>/dev/null; then
    echo "Abrindo porta 5000 no firewalld..."
    sudo firewall-cmd --add-port=5000/tcp --permanent >/dev/null 2>&1 || true
    sudo firewall-cmd --reload >/dev/null 2>&1 || true
fi

echo ""
echo "╔══════════════════════════════════════════════════════════╗"
echo "║  ACESSO AO SISTEMA                                       ║"
echo "╠══════════════════════════════════════════════════════════╣"
echo "║  Nesta máquina:  http://localhost:5000                   ║"
if [ -n "$LOCAL_IP" ]; then
    echo "║  Rede local:     http://$LOCAL_IP:5000"
    echo "║  (use este endereço em celulares e outros computadores) ║"
fi
echo "╠══════════════════════════════════════════════════════════╣"
echo "║  Login padrão:  admin  /  Admin@123                      ║"
echo "║  Altere a senha no primeiro acesso!                       ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""

if [ "$1" == "prod" ]; then
    echo "Modo produção (Gunicorn)"
    gunicorn -c gunicorn.conf.py wsgi:app
else
    echo "Pressione Ctrl+C para encerrar o servidor."
    python app.py
fi
