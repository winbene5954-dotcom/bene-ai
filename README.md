# bene.ai

winbene 的个人 AI 平台。零成本组合：Render 免费方案 + GitHub + OpenRouter 免费模型自动路由（`openrouter/free`）。

## 结构

- `backend/app.py` — 零依赖 Python 后端，托管前端并代理 OpenRouter，API Key 只存在服务端
- `frontend/index.html` — 聊天页面
- `render.yaml` — Render Blueprint，部署时自动按免费方案创建服务

## 部署（Render）

1. 在 Render 选择 New → Blueprint，连接 GitHub 仓库 `bene-ai`
2. 部署时填两个环境变量（不要发到聊天里）：
   - `OPENROUTER_API_KEY`：在 openrouter.ai 的 Keys 页面创建
   - `BENE_ACCESS_PASSWORD`：自己设一个访问密码，防止别人刷掉你的免费额度
3. 部署完成后访问 Render 给的 `https://bene-ai.onrender.com`（名字被占用时 Render 会给相近的地址）

## 免费额度提醒

- OpenRouter 免费模型：每天 50 次、每分钟 20 次（累计买过 $10 额度后每天 1000 次）
- Render 免费服务 15 分钟没人访问会休眠，下次打开要等约 1 分钟唤醒

## 本地运行

```bash
OPENROUTER_API_KEY=你的key BENE_ACCESS_PASSWORD=你的密码 python backend/app.py
# 打开 http://localhost:10000
```
