# miniChatroom

极简、免登录、纯文本、用完即焚的自托管 HTTPS WebSocket 聊天室（单文件 Python + `aiohttp`）。

## 特性

- **路径即入口**：通过 `https://<你的域名>/<随机token>/<任意用户名>` 直接进入，无需注册/登录。
- **路径隔离**：访问根路径 `/` 或未命中 token 的任何路径一律返回 `404`。
- **纯文本防注入**：仅支持文本消息，前端纯 `textContent` 渲染（无 XSS）。
- **用完即焚**：聊天记录仅存内存（不落盘），每次重启服务自动清空记录并生成新的 14 位随机 token。

## 一键安装（Ubuntu / Debian）

前提：
1. 将域名添加 `A` 记录指向服务器公网 IP。
2. 服务器防火墙放行 `80` 和 `443` 端口（若 `443` 已被其他服务占用，请参考下方 SNI 分流说明）。

直接运行（将 `chat.example.com` 替换为你的域名）：

```bash
curl -fsSL https://raw.githubusercontent.com/lovelyKoishi/miniChatroom/main/install.sh | sudo bash -s -- chat.example.com
```

如果 `8080` 端口已被占用，可在域名后再传入自定义本地端口（如 `8090`）：

```bash
curl -fsSL https://raw.githubusercontent.com/lovelyKoishi/miniChatroom/main/install.sh | sudo bash -s -- chat.example.com 8090
```

也可以先克隆仓库再安装：

```bash
git clone https://github.com/lovelyKoishi/miniChatroom.git
cd miniChatroom
sudo bash install.sh chat.example.com
```

部署完成后会直接输出当前生效的访问地址。

## 常用运维命令

- **重置聊天室（换新 token + 清空全部聊天记录）**：
  ```bash
  sudo systemctl restart chatroom && sleep 1 && cat /var/lib/chatroom/current_token
  ```
- **查看当前 token 与地址**：
  ```bash
  cat /var/lib/chatroom/current_token
  ```
- **启动 / 关闭服务**：
  ```bash
  sudo systemctl enable --now chatroom
  sudo systemctl disable --now chatroom
  ```
- **查看运行状态**：
  ```bash
  sudo systemctl status chatroom
  ```

## 环境变量（`/etc/chatroom/config.env`）

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `CHAT_SECRET_PATH` | 留空（每次启动随机生成 14 位） | 若想固定路径可手动设置 |
| `CHAT_HOST` | `127.0.0.1` | 监听地址 |
| `CHAT_PORT` | `8080` | 监听端口 |
| `CHAT_MAX_HISTORY` | `200` | 内存中保留的最近消息条数 |
| `CHAT_TOKEN_FILE` | `/var/lib/chatroom/current_token` | 当前 token 输出文件 |
| `CHAT_PUBLIC_ORIGIN` | `https://chat.example.com` | 仅用于打印完整访问地址 |

## 443 端口与其他服务共存（Nginx Stream SNI 分流）

如果服务器的 443 端口已有其他 TLS 服务，可将 Nginx 站点改为 `listen 127.0.0.1:8443 ssl http2;`，安装 `libnginx-mod-stream`，并在 `/etc/nginx/nginx.conf` 中添加 `stream` 块按 SNI 分流：

```nginx
stream {
    map $ssl_preread_server_name $sni_backend {
        chat.example.com 127.0.0.1:8443;
        default          127.0.0.1:10443;
    }

    server {
        listen 443 reuseport;
        listen [::]:443 reuseport;
        ssl_preread on;
        proxy_pass $sni_backend;
        proxy_connect_timeout 10s;
        proxy_timeout 1h;
    }
}
```
