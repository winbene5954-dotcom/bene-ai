#!/usr/bin/env python3
"""bene.ai chat API as a Vercel Python serverless function.

Same behavior as backend/app.py (Render version): proxies to OpenRouter,
API key stays in server environment variables, optional access password.
"""
import base64
import hashlib
import hmac
import json
import time
import os
import urllib.error
import html as html_mod
import re
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

OPENROUTER_API_KEY = (os.environ.get("OPENROUTER_API_KEY", "").split() or [""])[0]
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "openrouter/free").strip() or "openrouter/free"
DEEPSEEK_API_KEY = (os.environ.get("DEEPSEEK_API_KEY", "").split() or [""])[0]
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat"
OPENAI_API_KEY = (os.environ.get("OPENAI_API_KEY", "").split() or [""])[0]
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "openai/gpt-oss-20b:free").strip() or "openai/gpt-oss-20b:free"
PIROUTER_API_KEY = (os.environ.get("PIROUTER_API_KEY", "").split() or [""])[0]
PIROUTER_MODEL = os.environ.get("PIROUTER_MODEL", "openai/gpt-6.3-astra-free").strip() or "openai/gpt-6.3-astra-free"
ONEAI_API_KEY = (os.environ.get("ONEAI_API_KEY", "").split() or [""])[0]
ONEAI_MODEL = os.environ.get("ONEAI_MODEL", "glm-5.3-uncensored").strip() or "glm-5.3-uncensored"
GROQ_API_KEY = (os.environ.get("GROQ_API_KEY", "").split() or [""])[0]
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b"
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY", "").split() or [""])[0]
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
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
    "groq": {"key": GROQ_API_KEY, "model": GROQ_MODEL,
             "url": "https://api.groq.com/openai/v1/chat/completions"},
    "gemini": {"key": GEMINI_API_KEY, "model": GEMINI_MODEL,
               "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"},
}
DEFAULT_PROVIDER = "deepseek" if DEEPSEEK_API_KEY else "openrouter"
ACCESS_PASSWORD = (os.environ.get("BENE_ACCESS_PASSWORD", "").split() or [""])[0]
CLERK_ISSUER = os.environ.get("CLERK_ISSUER", "https://awake-reptile-8460.clerk.accounts.dev").strip().rstrip("/")
DAILY_LIMIT = int(os.environ.get("BENE_DAILY_LIMIT", "50") or "50")
_jwks_cache = {"keys": {}, "at": 0}
_usage = {}

def _b64d(seg):
    return base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))


def web_search(query):
    """Real web search via DuckDuckGo Lite; returns text block or empty string."""
    try:
        url = "https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote(query[:200])
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        page = urllib.request.urlopen(req, timeout=12).read().decode("utf-8", "ignore")
        links = re.findall(r'href="([^"]+)" class=\'result-link\'>(.*?)</a>', page, re.S)
        snips = re.findall(r"class='result-snippet'>(.*?)</td>", page, re.S)
        out = []
        for i, (href, title) in enumerate(links[:6]):
            m = re.search(r"uddg=([^&]+)", href)
            real = urllib.parse.unquote(m.group(1)) if m else href
            t = html_mod.unescape(re.sub(r"<[^>]+>", "", title)).strip()
            sn = html_mod.unescape(re.sub(r"<[^>]+>", "", snips[i])).strip() if i < len(snips) else ""
            out.append(f"[{i+1}] {t}\n{sn}\n{real}")
        return "\n\n".join(out)
    except Exception:
        return ""

def verify_clerk(token):
    """Verify a Clerk session JWT (RS256) against the instance JWKS. Returns user id or None."""
    try:
        head_b, payload_b, sig_b = token.split(".")
        head = json.loads(_b64d(head_b)); payload = json.loads(_b64d(payload_b))
        if head.get("alg") != "RS256" or payload.get("iss") != CLERK_ISSUER:
            return None
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        kid = head.get("kid")
        if kid not in _jwks_cache["keys"] or time.time() - _jwks_cache["at"] > 3600:
            with urllib.request.urlopen(CLERK_ISSUER + "/.well-known/jwks.json", timeout=10) as r:
                jwks = json.loads(r.read().decode("utf-8"))
            _jwks_cache["keys"] = {k["kid"]: k for k in jwks.get("keys", [])}
            _jwks_cache["at"] = time.time()
        jwk = _jwks_cache["keys"].get(kid)
        if not jwk:
            return None
        n = int.from_bytes(_b64d(jwk["n"]), "big"); e = int.from_bytes(_b64d(jwk["e"]), "big")
        sig = int.from_bytes(_b64d(sig_b), "big")
        k = (n.bit_length() + 7) // 8
        em = pow(sig, e, n).to_bytes(k, "big")
        digest = hashlib.sha256(f"{head_b}.{payload_b}".encode()).digest()
        prefix = bytes.fromhex("3031300d060960864801650304020105000420")
        expected = b"\x00\x01" + b"\xff" * (k - len(prefix) - len(digest) - 3) + b"\x00" + prefix + digest
        if not hmac.compare_digest(em, expected):
            return None
        return str(payload.get("sub") or "") or None
    except Exception:
        return None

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
        if CLERK_ISSUER:
            auth = self.headers.get("Authorization", "")
            user_id = verify_clerk(auth[7:].strip()) if auth.startswith("Bearer ") else None
            if not user_id:
                return self.send_json(401, {"error": "请先用邮箱登录后再聊天。"})
            day = time.strftime("%Y-%m-%d", time.gmtime())
            used = _usage.get((day, user_id), 0)
            if used >= DAILY_LIMIT:
                return self.send_json(429, {"error": f"今天的免费次数用完了（每人每天 {DAILY_LIMIT} 次），明天再来。"})
            _usage[(day, user_id)] = used + 1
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
            name = {"deepseek": "DEEPSEEK_API_KEY", "openai": "OPENAI_API_KEY", "pirouter": "PIROUTER_API_KEY", "glm": "ONEAI_API_KEY", "groq": "GROQ_API_KEY", "gemini": "GEMINI_API_KEY"}.get(provider, "OPENROUTER_API_KEY")
            return self.send_json(503, {
                "error": f"还没配置 {name}。请到 Vercel 项目的 Environment Variables 里填上，然后重新部署。"
            })
        want_stream = bool(data.get("stream"))
        system = SYSTEM_PROMPT
        if data.get("think"):
            system += " 用户开启了深度思考：先在心里逐步分析、核对关键事实和多种可能，再给出条理清晰、依据充分的完整回答；复杂问题分步骤说明推理过程。"
        if data.get("search"):
            last = clean[-1]["content"]
            if isinstance(last, list):
                last = " ".join(x.get("text", "") for x in last if x.get("type") == "text")
            results = web_search(str(last))
            if results:
                system += "\n\n以下是刚从网上搜索到的实时结果，回答时优先依据这些信息，并在相关处标注来源编号如 [1]，末尾列出参考链接：\n" + results
            else:
                system += " 用户开启了智能搜索但本次搜索没有拿到结果，请如实说明无法确认最新信息。"
        payload = json.dumps({
            "model": MODEL,
            "messages": [{"role": "system", "content": system}] + clean,
            "stream": want_stream,
            "max_tokens": 4000 if data.get("think") else 2000,
        }).encode("utf-8")
        req = urllib.request.Request(
            API_URL,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {API_KEY}",
                "Content-Type": "application/json",
                "User-Agent": "bene-ai/1.0 (+https://beneai.vercel.app)",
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
        except Exception as e:
            detail = re.sub(r"(gsk_|sk-|AIza)[A-Za-z0-9_\-]+", r"\1***", str(e))[:160]
            return self.send_json(502, {"error": f"连不上模型服务，稍后再试。（{PROVIDER} {type(e).__name__}: {detail}）"})
