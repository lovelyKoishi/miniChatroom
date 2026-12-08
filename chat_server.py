#!/usr/bin/env python3
"""Minimal text-only HTTPS chatroom server using aiohttp."""

import asyncio
import json
import os
import secrets
import string
import time
from collections import deque
from pathlib import Path
from urllib.parse import unquote

from aiohttp import WSMsgType, web


def generate_token(length: int = 14) -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


SECRET_PATH = os.environ.get("CHAT_SECRET_PATH", "").strip("/") or generate_token()
HOST = os.environ.get("CHAT_HOST", "127.0.0.1")
PORT = int(os.environ.get("CHAT_PORT", "8080"))
TOKEN_FILE = Path(os.environ.get("CHAT_TOKEN_FILE", "/var/lib/chatroom/current_token"))
PUBLIC_ORIGIN = os.environ.get("CHAT_PUBLIC_ORIGIN", "https://chat.example.com").rstrip("/")
MAX_HISTORY = int(os.environ.get("CHAT_MAX_HISTORY", "200"))
MAX_MSG_LEN = 2000
MAX_NAME_LEN = 32

HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Chat</title>
<style>
  :root {
    --bg: #0f1115;
    --panel: #171a21;
    --border: #262b36;
    --text: #e6eaf2;
    --muted: #8b93a7;
    --accent: #4f8cff;
    --accent-hover: #3b78eb;
    --me-bg: #1e3252;
    --other-bg: #1d212b;
    --sys-text: #7d8597;
  }
  @media (prefers-color-scheme: light) {
    :root {
      --bg: #f4f6fa;
      --panel: #ffffff;
      --border: #e2e6ef;
      --text: #181c24;
      --muted: #646d82;
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
      --me-bg: #dbeafe;
      --other-bg: #eef1f7;
      --sys-text: #7a8399;
    }
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    height: 100%;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    font-size: 15px;
  }
  .app {
    display: flex;
    flex-direction: column;
    height: 100dvh;
    max-width: 860px;
    margin: 0 auto;
    background: var(--panel);
    border-left: 1px solid var(--border);
    border-right: 1px solid var(--border);
  }
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
    flex-shrink: 0;
  }
  .title-wrap {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: #9ca3af;
    flex-shrink: 0;
  }
  .dot.ok { background: #22c55e; }
  .dot.err { background: #ef4444; }
  .me-name {
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .online {
    font-size: 13px;
    color: var(--muted);
    white-space: nowrap;
  }
  #messages {
    flex: 1;
    overflow-y: auto;
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .msg {
    display: flex;
    flex-direction: column;
    max-width: 82%;
    align-self: flex-start;
  }
  .msg.me {
    align-self: flex-end;
    align-items: flex-end;
  }
  .meta {
    font-size: 12px;
    color: var(--muted);
    margin: 0 4px 3px;
    display: flex;
    gap: 8px;
  }
  .bubble {
    padding: 9px 13px;
    border-radius: 12px;
    background: var(--other-bg);
    white-space: pre-wrap;
    word-break: break-word;
    line-height: 1.48;
  }
  .msg.me .bubble {
    background: var(--me-bg);
  }
  .sys {
    align-self: center;
    font-size: 12px;
    color: var(--sys-text);
    padding: 2px 10px;
  }
  form {
    display: flex;
    gap: 8px;
    padding: 10px 12px calc(10px + env(safe-area-inset-bottom));
    border-top: 1px solid var(--border);
    background: var(--panel);
    flex-shrink: 0;
  }
  textarea {
    flex: 1;
    resize: none;
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
    background: var(--bg);
    color: var(--text);
    font: inherit;
    line-height: 1.4;
    max-height: 140px;
    outline: none;
  }
  textarea:focus {
    border-color: var(--accent);
  }
  button {
    border: none;
    border-radius: 10px;
    padding: 0 18px;
    background: var(--accent);
    color: #fff;
    font: inherit;
    font-weight: 500;
    cursor: pointer;
    flex-shrink: 0;
  }
  button:hover { background: var(--accent-hover); }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
</style>
</head>
<body>
<div class="app">
  <header>
    <div class="title-wrap">
      <span id="dot" class="dot" title="连接状态"></span>
      <span id="me" class="me-name"></span>
    </div>
    <div id="online" class="online">连接中...</div>
  </header>
  <main id="messages"></main>
  <form id="form">
    <textarea id="input" rows="1" maxlength="2000" placeholder="输入纯文本消息（Enter 发送，Shift+Enter 换行）" autocomplete="off"></textarea>
    <button id="send" type="submit">发送</button>
  </form>
</div>
<script>
(() => {
  const SECRET = __SECRET_JSON__;
  const ME = __USER_JSON__;
  document.getElementById("me").textContent = ME;

  const dotEl = document.getElementById("dot");
  const onlineEl = document.getElementById("online");
  const listEl = document.getElementById("messages");
  const formEl = document.getElementById("form");
  const inputEl = document.getElementById("input");
  const sendBtn = document.getElementById("send");

  let ws = null;
  let retryMs = 1000;
  let historyLoaded = false;

  function fmtTime(ts) {
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  }

  function isNearBottom() {
    return listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight < 100;
  }

  function scrollBottom() {
    listEl.scrollTop = listEl.scrollHeight;
  }

  function appendSystem(text, ts) {
    const atBottom = isNearBottom();
    const div = document.createElement("div");
    div.className = "sys";
    div.textContent = (ts ? fmtTime(ts) + " · " : "") + text;
    listEl.appendChild(div);
    if (atBottom) scrollBottom();
  }

  function appendChat(user, text, ts) {
    const atBottom = isNearBottom();
    const wrap = document.createElement("div");
    wrap.className = "msg" + (user === ME ? " me" : "");

    const meta = document.createElement("div");
    meta.className = "meta";
    const nameSpan = document.createElement("span");
    nameSpan.textContent = user;
    const timeSpan = document.createElement("span");
    timeSpan.textContent = fmtTime(ts);
    meta.appendChild(nameSpan);
    meta.appendChild(timeSpan);

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;

    wrap.appendChild(meta);
    wrap.appendChild(bubble);
    listEl.appendChild(wrap);
    if (atBottom || user === ME) scrollBottom();
  }

  function updateOnline(users) {
    const unique = Array.from(new Set(users));
    onlineEl.textContent = "在线 " + unique.length + " 人";
    onlineEl.title = unique.join(", ");
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${location.host}/${encodeURIComponent(SECRET)}/ws/${encodeURIComponent(ME)}`;
    dotEl.className = "dot";
    onlineEl.textContent = "连接中...";

    ws = new WebSocket(url);

    ws.onopen = () => {
      retryMs = 1000;
      dotEl.className = "dot ok";
      sendBtn.disabled = false;
    };

    ws.onmessage = (ev) => {
      let data;
      try { data = JSON.parse(ev.data); } catch { return; }
      if (data.type === "history") {
        if (!historyLoaded) {
          historyLoaded = true;
          for (const item of data.items) {
            appendChat(item.user, item.text, item.ts);
          }
          scrollBottom();
        }
      } else if (data.type === "chat") {
        appendChat(data.user, data.text, data.ts);
      } else if (data.type === "system") {
        appendSystem(data.text, data.ts);
      } else if (data.type === "online") {
        updateOnline(data.users || []);
      }
    };

    ws.onclose = () => {
      dotEl.className = "dot err";
      onlineEl.textContent = "已断开，重连中...";
      sendBtn.disabled = true;
      setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 10000);
    };

    ws.onerror = () => {
      ws.close();
    };
  }

  function resizeInput() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 140) + "px";
  }

  function sendCurrent() {
    const text = inputEl.value.trim();
    if (!text || !ws || ws.readyState !== WebSocket.OPEN) return;
    ws.send(JSON.stringify({ type: "chat", text }));
    inputEl.value = "";
    resizeInput();
    inputEl.focus();
  }

  inputEl.addEventListener("input", resizeInput);
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      sendCurrent();
    }
  });
  formEl.addEventListener("submit", (e) => {
    e.preventDefault();
    sendCurrent();
  });

  connect();
})();
</script>
</body>
</html>
"""


class ChatRoom:
    def __init__(self) -> None:
        self.clients: dict[web.WebSocketResponse, str] = {}
        self.history: deque[dict] = deque(maxlen=MAX_HISTORY)

    async def broadcast(self, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False)
        dead: list[web.WebSocketResponse] = []
        for ws in list(self.clients.keys()):
            try:
                await ws.send_str(raw)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.pop(ws, None)

    async def broadcast_online(self) -> None:
        await self.broadcast({"type": "online", "users": list(self.clients.values())})

    async def add_client(self, ws: web.WebSocketResponse, username: str) -> None:
        self.clients[ws] = username
        await ws.send_str(json.dumps({"type": "history", "items": list(self.history)}, ensure_ascii=False))
        await self.broadcast_online()
        await self.broadcast({"type": "system", "text": f"{username} 加入了聊天室", "ts": time.time()})

    async def remove_client(self, ws: web.WebSocketResponse) -> None:
        username = self.clients.pop(ws, None)
        if username is not None:
            await self.broadcast_online()
            await self.broadcast({"type": "system", "text": f"{username} 离开了聊天室", "ts": time.time()})

    async def handle_chat(self, username: str, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if len(text) > MAX_MSG_LEN:
            text = text[:MAX_MSG_LEN]
        item = {"type": "chat", "user": username, "text": text, "ts": time.time()}
        self.history.append(item)
        await self.broadcast(item)


room = ChatRoom()


def sanitize_username(raw: str) -> str | None:
    name = unquote(raw).strip()
    if not name or "/" in name or "\n" in name or "\r" in name:
        return None
    if len(name) > MAX_NAME_LEN:
        name = name[:MAX_NAME_LEN]
    return name


async def handle_page(request: web.Request) -> web.Response:
    username = sanitize_username(request.match_info["username"])
    if not username:
        return web.Response(status=404, text="404 Not Found")
    html = HTML_TEMPLATE.replace("__SECRET_JSON__", json.dumps(SECRET_PATH, ensure_ascii=False))
    html = html.replace("__USER_JSON__", json.dumps(username, ensure_ascii=False))
    return web.Response(
        text=html,
        content_type="text/html",
        charset="utf-8",
        headers={
            "Cache-Control": "no-store",
            "X-Robots-Tag": "noindex, nofollow",
        },
    )


async def handle_ws(request: web.Request) -> web.StreamResponse:
    username = sanitize_username(request.match_info["username"])
    if not username:
        return web.Response(status=404, text="404 Not Found")

    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=16 * 1024)
    await ws.prepare(request)
    await room.add_client(ws, username)

    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    data = json.loads(msg.data)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and data.get("type") == "chat" and isinstance(data.get("text"), str):
                    await room.handle_chat(username, data["text"])
            elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                break
    finally:
        await room.remove_client(ws)

    return ws


async def handle_not_found(_request: web.Request) -> web.Response:
    return web.Response(status=404, text="404 Not Found")


def create_app() -> web.Application:
    app = web.Application()
    app.router.add_get(f"/{SECRET_PATH}/ws/{{username}}", handle_ws)
    app.router.add_get(f"/{SECRET_PATH}/{{username}}", handle_page)
    app.router.add_get(f"/{SECRET_PATH}/{{username}}/", handle_page)
    app.router.add_route("*", "/{tail:.*}", handle_not_found)
    return app


def record_current_token() -> None:
    try:
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(f"{SECRET_PATH}\n{PUBLIC_ORIGIN}/{SECRET_PATH}/<username>\n", encoding="utf-8")
    except OSError:
        pass
    print(f"[chatroom] token={SECRET_PATH} url={PUBLIC_ORIGIN}/{SECRET_PATH}/<username>", flush=True)


if __name__ == "__main__":
    record_current_token()
    web.run_app(create_app(), host=HOST, port=PORT, access_log=None)
