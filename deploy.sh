#!/usr/bin/env bash
# deploy.sh — First-time VPS setup for LRS System on Ubuntu 22.04
#
# Run once on a fresh DigitalOcean Droplet ($6/month, 1vCPU / 1GB RAM):
#   ssh root@YOUR_DROPLET_IP
#   git clone <your-repo> lrs-system
#   cd lrs-system
#   chmod +x deploy.sh
#   ./deploy.sh
#
# After setup, the server runs automatically on restart via Docker.

set -euo pipefail

echo "======================================================"
echo " LRS System — VPS Deployment Setup"
echo " Ubuntu 22.04 | Docker + Docker Compose"
echo "======================================================"

# ── 1. System packages ────────────────────────────────────────────────

echo ""
echo "[1/6] Installing system packages..."
apt-get update -qq
apt-get install -y -qq \
    curl \
    git \
    ca-certificates \
    gnupg \
    lsb-release \
    ufw

# ── 2. Docker ─────────────────────────────────────────────────────────

echo ""
echo "[2/6] Installing Docker..."

if ! command -v docker &> /dev/null; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
        | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg

    echo \
        "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
        https://download.docker.com/linux/ubuntu \
        $(lsb_release -cs) stable" \
        | tee /etc/apt/sources.list.d/docker.list > /dev/null

    apt-get update -qq
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin
    echo "Docker installed."
else
    echo "Docker already installed — skipping."
fi

# ── 3. Firewall ───────────────────────────────────────────────────────

echo ""
echo "[3/6] Configuring firewall..."
ufw --force reset
ufw default deny incoming
ufw default allow outgoing
ufw allow ssh
ufw allow 8000/tcp   # LRS API
ufw --force enable
echo "Firewall configured. SSH + port 8000 open."

# ── 4. Environment file ───────────────────────────────────────────────

echo ""
echo "[4/6] Checking .env file..."

if [ ! -f ".env" ]; then
    if [ -f ".env.template" ]; then
        cp .env.template .env
        echo ""
        echo "  ⚠️  .env created from template. You MUST edit it before starting:"
        echo ""
        echo "      nano .env"
        echo ""
        echo "  Required:"
        echo "    ANTHROPIC_API_KEY=sk-ant-..."
        echo "    LRS_API_KEY=<generate with: python3 -c \"import secrets; print(secrets.token_hex(32))\">"
        echo ""
        read -r -p "  Press ENTER after you have saved .env to continue..." _
    else
        echo "ERROR: No .env or .env.template found. Cannot continue."
        exit 1
    fi
else
    echo ".env already exists — using it."
fi

# ── 5. Build and start ────────────────────────────────────────────────

echo ""
echo "[5/6] Building Docker image and starting services..."
docker compose build --no-cache
docker compose up -d
echo "Services started."

# ── 6. Health check ───────────────────────────────────────────────────

echo ""
echo "[6/6] Waiting for server to be ready..."
for i in $(seq 1 12); do
    if curl -sf http://localhost:8000/health > /dev/null 2>&1; then
        echo ""
        echo "======================================================"
        echo " LRS System is running!"
        echo "======================================================"
        echo ""
        echo "  Health endpoint : http://localhost:8000/health"
        echo ""
        echo "  To check logs   : docker compose logs -f"
        echo "  To stop         : docker compose down"
        echo "  To restart      : docker compose restart"
        echo ""
        echo "  TradingView webhook URL (add to your alert):"
        echo "    http://$(curl -sf ifconfig.me 2>/dev/null || echo YOUR_DROPLET_IP):8000/candle"
        echo ""
        curl -sf http://localhost:8000/health | python3 -m json.tool
        exit 0
    fi
    echo "  Waiting... ($i/12)"
    sleep 5
done

echo ""
echo "ERROR: Server did not become healthy in 60 seconds."
echo "Check logs with: docker compose logs"
exit 1
