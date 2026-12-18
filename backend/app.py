#!/usr/bin/env python3
"""bene.ai - personal AI platform (zero-dependency backend).

Serves the static frontend and proxies chat requests to OpenRouter.
The API key stays on the server (Render environment variable) and is
never sent to the browser.
"""
import hmac
import json
import os
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
PORT = int(os.environ.get("PORT", "10000"))
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "openrouter/free").strip() or "openrouter/free"
ACCESS_PASSWORD = os.environ.get("BENE_ACCESS_PASSWORD", "").strip()

SYSTEM_PROMPT = (
    "你是 bene.ai，winbene 的个人 AI 助手。用中文回答，简洁、直接、"
    "先给结论。不知道就说不知道，不要编造。"
)

# Simple per-IP rate limit: 20 requests / minute (matches OpenRouter free cap).
_hits = defaultdict(deque)


def rate_limited(ip: str) -> bool:
    now = time.time()
    q = _hits[ip]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= 20:
        return True
    q.append(now)
    return False


class Handler(BaseHTTPRequestHandler):
    server_version = "bene-ai/1.0"

    def log_message(self, fmt, *args):  # keep logs quiet, no request bodies
        pass

    # ---------- helpers ----------
    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def authorized(self) -> bool:
        if not ACCESS_PASSWORD:
            return True
        given = self.headers.get("X-Bene-Password", "")
        return hmac.compare_digest(given, ACCESS_PASSWORD)

    # ---------- routes ----------
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            return self.send_json(200, {"ok": True, "service": "bene-ai"})
        if path == "/api/status":
            return self.send_json(200, {
                "ok": True,
                "model": OPENROUTER_MODEL,
                "key_configured": bool(OPENROUTER_API_KEY),
                "password_required": bool(ACCESS_PASSWORD),
            })
        # static frontend (single page)
        if path in ("/", "/index.html"):
            index = FRONTEND / "index.html"
            if index.is_file():
                body = index.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)
                return
        return self.send_json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/chat":
            return self.send_json(404, {"error": "not found"})
        if not self.authorized():
            return self.send_json(401, {"error": "访问密码不对，请重新输入。"})
        if rate_limited(self.client_address[0]):
            return self.send_json(429, {"error": "请求太快了，等一分钟再试。"})
        if not OPENROUTER_API_KEY:
            return self.send_json(503, {
                "error": "还没配置 OPENROUTER_API_KEY。请到 Render 的 Environment 里填上你的 OpenRouter API Key，然后重新部署。"
            })
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 200_000)
            data = json.loads(self.rfile.read(length) or b"{}")
            messages = data.get("messages", [])
            if not isinstance(messages, list) or not messages:
                raise ValueError("empty")
            clean = []
            for m in messages[-20:]:
                role = m.get("role")
                content = str(m.get("content", ""))[:8000].strip()
                if role in ("user", "assistant") and content:
                    clean.append({"role": role, "content": content})
            if not clean or clean[-1]["role"] != "user":
                raise ValueError("empty")
        except Exception:
            return self.send_json(400, {"error": "消息格式不对，请刷新页面重试。"})

        payload = json.dumps({
            "model": OPENROUTER_MODEL,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + clean,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://bene-ai.onrender.com",
                "X-Title": "bene.ai",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            reply = result["choices"][0]["message"]["content"]
            return self.send_json(200, {"reply": reply, "model": result.get("model", OPENROUTER_MODEL)})
        except urllib.error.HTTPError as e:
            if e.code == 429:
                msg = "免费模型额度暂时用完了（每天 50 次、每分钟 20 次），稍后再试。"
            elif e.code in (401, 403):
                msg = "OpenRouter API Key 无效，请到 Render 的 Environment 里检查 OPENROUTER_API_KEY。"
            else:
                msg = f"模型服务暂时不可用（HTTP {e.code}），稍后再试。"
            return self.send_json(502, {"error": msg})
        except Exception:
            return self.send_json(502, {"error": "连不上模型服务，稍后再试。"})


if __name__ == "__main__":
    print(f"bene.ai listening on :{PORT} model={OPENROUTER_MODEL} key={'set' if OPENROUTER_API_KEY else 'missing'}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
