#!/usr/bin/env python3
"""bene.ai chat API as a Vercel Python serverless function.

Same behavior as backend/app.py (Render version): proxies to OpenRouter,
API key stays in server environment variables, optional access password.
"""
import hmac
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "openrouter/free").strip() or "openrouter/free"
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat"
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "openai/gpt-oss-20b:free").strip() or "openai/gpt-oss-20b:free"
PIROUTER_API_KEY = os.environ.get("PIROUTER_API_KEY", "").strip()
PIROUTER_MODEL = os.environ.get("PIROUTER_MODEL", "openai/gpt-6.3-astra-free").strip() or "openai/gpt-6.3-astra-free"
ONEAI_API_KEY = os.environ.get("ONEAI_API_KEY", "").strip()
ONEAI_MODEL = os.environ.get("ONEAI_MODEL", "glm-5.3-uncensored").strip() or "glm-5.3-uncensored"
PROVIDERS = {
    "deepseek": {"key": DEEPSEEK_API_KEY, "model": DEEPSEEK_MODEL,
                 "url": "https://api.deepseek.com/chat/completions"},
    # ChatGPT option runs OpenAI's open-weight gpt-oss-20b free via OpenRouter.
    "openai": {"key": OPENROUTER_API_KEY, "model": OPENAI_MODEL,
               "url": "https://openrouter.ai/api/v1/chat/completions"},
    "pirouter": {"key": PIROUTER_API_KEY, "model": PIROUTER_MODEL,
                 "url": "https://api.pirouter.ai/v1/chat/completions"},
    "glm": {"key": ONEAI_API_KEY, "model": ONEAI_MODEL,
            "url": "https://api.outrun.to/v1/chat/completions"},
    "openrouter": {"key": OPENROUTER_API_KEY, "model": OPENROUTER_MODEL,
                   "url": "https://openrouter.ai/api/v1/chat/completions"},
}
DEFAULT_PROVIDER = "deepseek" if DEEPSEEK_API_KEY else "openrouter"
ACCESS_PASSWORD = os.environ.get("BENE_ACCESS_PASSWORD", "").strip()

SYSTEM_PROMPT = (
    "你是 bene.ai，winbene 的个人 AI 助手。介绍自己时请说完整："
    "“我是 bene.ai，winbene 的个人 AI 助手。”不要把名字或句子说一半。"
    "用中文回答，简洁、直接、先给结论。不知道就说不知道，不要编造。"
)


class handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        return self.send_json(200, {
            "ok": True,
            "service": "bene-ai",
            "provider": DEFAULT_PROVIDER,
            "model": PROVIDERS[DEFAULT_PROVIDER]["model"],
            "key_configured": bool(PROVIDERS[DEFAULT_PROVIDER]["key"]),
            "providers": {k: {"model": v["model"], "configured": bool(v["key"])}
                          for k, v in PROVIDERS.items()},
            "password_required": bool(ACCESS_PASSWORD),
        })

    def do_POST(self):
        if ACCESS_PASSWORD and not hmac.compare_digest(
            self.headers.get("X-Bene-Password", ""), ACCESS_PASSWORD
        ):
            return self.send_json(401, {"error": "访问密码不对，请重新输入。"})
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 3_000_000)
            data = json.loads(self.rfile.read(length) or b"{}")
            messages = data.get("messages", [])
            if not isinstance(messages, list) or not messages:
                raise ValueError("empty")
            clean = []
            for m in messages[-20:]:
                role = m.get("role")
                raw = m.get("content", "")
                if isinstance(raw, list):
                    parts = []
                    for part in raw[:6]:
                        if not isinstance(part, dict):
                            continue
                        if part.get("type") == "text":
                            t = str(part.get("text", ""))[:16000].strip()
                            if t:
                                parts.append({"type": "text", "text": t})
                        elif part.get("type") == "image_url":
                            url = str((part.get("image_url") or {}).get("url", ""))
                            if url.startswith("data:image/") and len(url) < 1_500_000:
                                parts.append({"type": "image_url",
                                              "image_url": {"url": url}})
                    content = parts
                else:
                    content = str(raw)[:16000].strip()
                if role in ("user", "assistant") and content:
                    clean.append({"role": role, "content": content})
            if not clean or clean[-1]["role"] != "user":
                raise ValueError("empty")
        except Exception:
            return self.send_json(400, {"error": "消息格式不对，请刷新页面重试。"})

        provider = str(data.get("provider", "")).strip().lower()
        if provider not in PROVIDERS:
            provider = DEFAULT_PROVIDER
        cfg = PROVIDERS[provider]
        API_KEY, MODEL, API_URL, PROVIDER = cfg["key"], cfg["model"], cfg["url"], provider
        if not API_KEY:
            name = {"deepseek": "DEEPSEEK_API_KEY", "openai": "OPENAI_API_KEY", "pirouter": "PIROUTER_API_KEY", "glm": "ONEAI_API_KEY"}.get(provider, "OPENROUTER_API_KEY")
            return self.send_json(503, {
                "error": f"还没配置 {name}。请到 Vercel 项目的 Environment Variables 里填上，然后重新部署。"
            })
        want_stream = bool(data.get("stream"))
        payload = json.dumps({
            "model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + clean,
            "stream": want_stream,
            "max_tokens": 2000,
        }).encode("utf-8")
        req = urllib.request.Request(
            API_URL,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {API_KEY}",
                "Content-Type": "application/json",
                "X-Title": "bene.ai",
            },
        )
        try:
            if want_stream:
                with urllib.request.urlopen(req, timeout=55) as resp:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    while True:
                        chunk = resp.read(1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                return
            with urllib.request.urlopen(req, timeout=55) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            reply = result["choices"][0]["message"]["content"]
            return self.send_json(200, {"reply": reply, "model": result.get("model", MODEL)})
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
            except Exception:
                detail = ""
            if e.code == 429:
                msg = ("免费模型额度暂时用完了（每天 50 次、每分钟 20 次），稍后再试。"
                       if PROVIDER == "openrouter" else "请求太频繁或额度/余额不足，稍后再试。")
            elif e.code == 402:
                msg = "余额不足，请到对应平台充值后再试。"
            elif e.code in (401, 403):
                msg = "API Key 无效，请到 Vercel 的 Environment Variables 里检查 Key。"
            else:
                msg = f"模型服务暂时不可用（HTTP {e.code}），稍后再试。"
            return self.send_json(502, {"error": msg + (f"（{detail[:200]}）" if detail else "")})
        except Exception:
            return self.send_json(502, {"error": "连不上模型服务，稍后再试。"})
