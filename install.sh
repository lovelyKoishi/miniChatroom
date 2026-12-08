#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "请使用 root 或 sudo 运行: sudo bash install.sh <domain>"
  exit 1
fi

DOMAIN="${1:-}"
if [[ -z "${DOMAIN}" ]]; then
  read -rp "请输入聊天室域名 (例如 chat.example.com): " DOMAIN
fi

if [[ -z "${DOMAIN}" ]]; then
  echo "域名不能为空"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[1/5] 安装依赖 (nginx, certbot, python3-aiohttp)..."
apt-get update -qq
apt-get install -y -qq nginx certbot python3-aiohttp

echo "[2/5] 安装聊天室服务到 /opt/chatroom..."
mkdir -p /opt/chatroom /etc/chatroom /var/lib/chatroom
install -m 755 "${SCRIPT_DIR}/chat_server.py" /opt/chatroom/chat_server.py
chown -R www-data:www-data /var/lib/chatroom

cat > /etc/chatroom/config.env <<EOF
CHAT_HOST=127.0.0.1
CHAT_PORT=8080
CHAT_TOKEN_FILE=/var/lib/chatroom/current_token
CHAT_PUBLIC_ORIGIN=https://${DOMAIN}
CHAT_MAX_HISTORY=200
EOF
chmod 600 /etc/chatroom/config.env

cat > /etc/systemd/system/chatroom.service <<'EOF'
[Unit]
Description=Minimal Text-Only WebSocket Chatroom
After=network.target

[Service]
Type=simple
User=www-data
Group=www-data
EnvironmentFile=/etc/chatroom/config.env
ExecStart=/usr/bin/python3 /opt/chatroom/chat_server.py
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now chatroom.service

echo "[3/5] 配置 Nginx (80 端口 ACME 验证)..."
mkdir -p /var/www/html
cat > "/etc/nginx/sites-available/${DOMAIN}" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN};
    server_tokens off;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/html;
    }

    location / {
        return 301 https://\$host\$request_uri;
    }
}
EOF
ln -sf "/etc/nginx/sites-available/${DOMAIN}" "/etc/nginx/sites-enabled/${DOMAIN}"
nginx -t
systemctl reload nginx

echo "[4/5] 申请 Let's Encrypt HTTPS 证书..."
certbot certonly --webroot -w /var/www/html -d "${DOMAIN}" \
  --non-interactive --agree-tos --register-unsafely-without-email

mkdir -p /etc/letsencrypt/renewal-hooks/deploy
cat > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh <<'EOF'
#!/bin/sh
systemctl reload nginx
EOF
chmod +x /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh

echo "[5/5] 启用 HTTPS 反向代理..."
cat > "/etc/nginx/sites-available/${DOMAIN}" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN};
    server_tokens off;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/html;
    }

    location / {
        return 301 https://\$host\$request_uri;
    }
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name ${DOMAIN};
    server_tokens off;
    access_log off;

    ssl_certificate /etc/letsencrypt/live/${DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${DOMAIN}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 1d;

    add_header Referrer-Policy "no-referrer" always;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }
}
EOF

nginx -t
systemctl reload nginx
sleep 1

echo ""
echo "部署完成！当前访问地址："
cat /var/lib/chatroom/current_token
echo ""
echo "重置房间（生成新 token 并清空记录）："
echo "  sudo systemctl restart chatroom && sleep 1 && cat /var/lib/chatroom/current_token"
