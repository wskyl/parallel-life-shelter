# 平行人生避难所

> 活一小时，然后离开。

一款基于大语言模型的沉浸式交互叙事 Web 应用。用户用一句「假如……」开启一段完全独特、不可复制的平行人生体验——没有选项，没有重来，只有自由文本交互与真实响应的叙事世界。

## 在线体验

**内网地址：** http://5fb59d9914c62a9f.wli.ap.weibo.com/

## 核心特性

- **完全自由文本交互** — 无选项菜单，输入任何话都能被叙事引擎融入故事
- **选择真实影响走向** — 对抗/顺从/探索/回避，每种倾向产生不同的叙事后果
- **四幕剧隐性节律** — 起承转合自动推进，无需用户感知
- **世界状态动态追踪** — 每轮对话后异步更新 NPC 态度、冲突走向、玩家倾向
- **滚动摘要压缩** — 每 10 轮自动压缩早期对话，防止 LLM 遗忘，保持叙事连贯
- **并发安全** — 会话级锁，防止快速操作导致消息顺序错乱
- **纪念页生成** — 故事结束后 AI 提炼诗意标题和情感感悟

## 技术架构

```
前端 (static/index.html)
  └── 单文件 HTML + Tailwind CDN + 原生 JS
      ├── SSE 流式接收叙事内容（打字机效果）
      └── WebSocket-like 会话管理（通过 session_id）

后端 (main.py)
  └── FastAPI + uvicorn
      ├── POST /plr/start      → 创建会话，返回 session_id
      ├── GET  /plr/stream     → SSE 流式叙事生成
      ├── POST /plr/memorial   → 纪念页生成
      └── GET  /health         → 健康检查

LLM
  └── 智谱 GLM-4-Air（OpenAI 兼容接口）
      ├── 主叙事流式生成（streaming）
      ├── 世界状态提取（开场后异步）
      ├── 世界状态更新（每轮异步）
      └── 上下文压缩摘要（每 10 轮异步）
```

## 快速开始

### 环境要求

- Python 3.11+
- pip / uv

### 安装依赖

```bash
pip install -r requirements.txt
```

### 配置

复制环境变量文件并填写：

```bash
cp .env.example .env
```

编辑 `.env`：

```env
ZHIPU_API_KEY=your_api_key_here
MODEL=glm-4-air
```

> API Key 申请：https://open.bigmodel.cn/

### 启动

```bash
uvicorn main:app --host 0.0.0.0 --port 8000
```

访问 http://localhost:8000

## 目录结构

```
plr-dynamic/
├── main.py          # FastAPI 后端（叙事引擎全部逻辑）
├── requirements.txt # Python 依赖
├── .env.example     # 环境变量模板
├── README.md
└── static/
    └── index.html   # 前端单文件应用
```

## 核心模块说明

### `main.py` 关键函数

| 函数 | 说明 |
|------|------|
| `build_messages()` | 构建发送给 LLM 的消息列表，注入世界状态锚点和滚动摘要 |
| `extract_world_state()` | 从开场叙事提取结构化世界状态（时间/地点/NPC/冲突/分叉） |
| `update_world_state_with_choice()` | 每轮对话后更新 NPC 态度、冲突走向、玩家倾向 |
| `compress_context()` | 每 10 轮将早期对话压缩为结构化摘要，防止遗忘 |
| `stream_narrative()` | SSE 流式叙事生成接口，含会话锁防并发 |

### System Prompt 设计要点

- **选择后果机制**：AI 被要求识别用户行动倾向（主动/对抗/顺从/回避/探索/情感），并产生对应的具体叙事后果
- **强制多样性**：禁止默认夜晚/昏暗/街道开场，时间地点完全由用户设定决定
- **NPC 动态变化**：NPC 态度随玩家选择实时更新，不是固定角色
- **历史题材约束**：涉及历史时期时严格遵照史实，NPC 认知局限于所处年代

## 换用其他 LLM

后端使用 OpenAI 兼容接口，修改 `main.py` 中的以下变量即可：

```python
MODEL = "glm-4-air"           # 换成目标模型名
ZHIPU_URL = "https://..."     # 换成目标 API 地址
API_KEY = "your_key"          # 换成对应 Key
```

兼容 OpenAI、Claude（通过代理）、Qwen、DeepSeek 等支持 `/v1/chat/completions` 格式的服务。

## 部署

### 本地开发

```bash
uvicorn main:app --reload --port 8000
```

### 生产部署

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

> 注意：`sessions` 字典存储在内存中，重启后会话丢失。生产环境建议替换为 Redis。

### Docker（可选）

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

## 已知限制

- 会话存储在内存，服务重启后丢失（生产环境需接 Redis）
- 单进程部署，不支持水平扩展（会话锁基于进程内 asyncio.Lock）
- API Key 目前硬编码在 main.py 回退值中，生产环境应通过环境变量注入

## License

MIT
