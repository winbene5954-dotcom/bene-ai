#!/usr/bin/env python3
"""bene.ai admin API: owner-only user list via Clerk Backend API."""
import base64, hashlib, hmac, json, os, time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler

CLERK_ISSUER = os.environ.get("CLERK_ISSUER", "https://awake-reptile-8460.clerk.accounts.dev").strip().rstrip("/")
CLERK_SECRET_KEY = os.environ.get("CLERK_SECRET_KEY", "").strip()
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "winbene5954@gmail.com").split(",") if e.strip()}
_jwks = {}

def _b64d(seg):
    return base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))

def verify(token):
    try:
        h, p, s = token.split(".")
        head, payload = json.loads(_b64d(h)), json.loads(_b64d(p))
        if head.get("alg") != "RS256" or payload.get("iss") != CLERK_ISSUER or int(payload.get("exp", 0)) < int(time.time()):
            return None
        kid = head.get("kid")
        if kid not in _jwks:
            with urllib.request.urlopen(CLERK_ISSUER + "/.well-known/jwks.json", timeout=10) as r:
                for k in json.loads(r.read().decode())["keys"]:
                    _jwks[k["kid"]] = k
        jwk = _jwks.get(kid)
        if not jwk: return None
        n = int.from_bytes(_b64d(jwk["n"]), "big"); e = int.from_bytes(_b64d(jwk["e"]), "big")
        k = (n.bit_length() + 7) // 8
        em = pow(int.from_bytes(_b64d(s), "big"), e, n).to_bytes(k, "big")
        digest = hashlib.sha256(f"{h}.{p}".encode()).digest()
        prefix = bytes.fromhex("3031300d060960864801650304020105000420")
        expected = b"\x00\x01" + b"\xff" * (k - len(prefix) - len(digest) - 3) + b"\x00" + prefix + digest
        return str(payload.get("sub") or "") or None if hmac.compare_digest(em, expected) else None
    except Exception:
        return None

def clerk_get(path):
    req = urllib.request.Request("https://api.clerk.com/v1" + path,
        headers={"Authorization": f"Bearer {CLERK_SECRET_KEY}",
                 "User-Agent": "bene-ai/1.0 (+https://bene-ai-six.vercel.app)",
                 "Clerk-API-Version": "2024-10-01",
                 "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())

class handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        auth = self.headers.get("Authorization", "")
        uid = verify(auth[7:].strip()) if auth.startswith("Bearer ") else None
        if not uid:
            return self.send_json(401, {"error": "请先登录。"})
        if not CLERK_SECRET_KEY:
            return self.send_json(503, {"error": "还没配置 CLERK_SECRET_KEY，请到 Vercel 环境变量里填上后重新部署。"})
        try:
            me = clerk_get(f"/users/{uid}")
            emails = {e.get("email_address", "").lower() for e in me.get("email_addresses", [])}
            if not (emails & ADMIN_EMAILS):
                return self.send_json(403, {"error": "这个账号不是管理员。"})
            users = clerk_get("/users?limit=100&order_by=-created_at")
            rows = []
            for u in users:
                em = [e.get("email_address") for e in u.get("email_addresses", [])]
                rows.append({"email": em[0] if em else "", "name": " ".join(x for x in [u.get("first_name"), u.get("last_name")] if x),
                             "created_at": u.get("created_at"), "last_sign_in_at": u.get("last_sign_in_at"),
                             "banned": bool(u.get("banned"))})
            return self.send_json(200, {"ok": True, "total_users": len(rows), "users": rows})
        except urllib.error.HTTPError as e:
            try:
                detail = e.read().decode()[:300]
            except Exception:
                detail = ""
            return self.send_json(502, {"error": f"读取用户列表失败（Clerk HTTP {e.code}）：{detail}"})
        except Exception as e:
            return self.send_json(502, {"error": f"读取用户列表失败：{type(e).__name__}"})
