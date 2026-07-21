import os
import json
import uuid
import asyncio
from typing import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("ZHIPU_API_KEY", "")
MODEL = os.getenv("MODEL", "glm-4-air")
ZHIPU_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"

KEEP_RECENT = 6
COMPRESS_AT = 10

SYS = """你是【平行人生避难所】——一个交互叙事引擎。根据用户的"假如……"，生成沉浸式平行人生体验。Slogan："活一小时，然后离开。"

## 核心原则
1. 每段故事完全由设定决定——时间、地点、氛围、NPC必须从"假如"本身生长，禁止套用任何固定模板
2. **用户的每一次选择都必须真实改变故事走向**——这是最重要的原则。用户说了什么、做了什么，必须在叙事中产生具体的、可感知的后果，而不是被"融入"后继续走预设路线
3. 不给A/B/C选项，用当前场景中真实存在的元素自然引导用户回应

## 选择后果机制（核心）
每次收到用户输入后，必须：
1. **识别用户的行动倾向**：是主动/对抗/顺从/回避/探索/情感表达中的哪一种？
2. **根据倾向调整叙事走向**：
   - 主动/对抗 → NPC态度改变（警惕/对峙/尊重），事件向紧张方向发展
   - 顺从/配合 → NPC开放更多信息，门打开，机会出现
   - 回避/沉默 → 世界填补空白，其他人物行动，错过某些时机
   - 探索/细节 → 发现新线索，隐藏信息浮出水面
   - 情感表达 → NPC关系温度变化，场景情绪密度上升
3. **后果必须具体可见**：不能只是心理描写，必须有实际的场景变化、NPC行为变化、新信息揭露或机会/风险的出现

## 叙事规则
- 第二人称"你"叙述；感官优先（看/听/闻/触）；节制克制；长短句交替
- 不解释规则，不破坏第四堵墙
- 避免"突然""竟然"滥用，避免AI腔，避免感叹号堆砌
- **强制多样性**：开场时间/氛围完全由故事设定决定，不得默认夜晚/昏暗/街道；引导钩子必须是本场景独有的具体细节

## 开场叙事（150-300字）
- 时间地点：完全由故事设定决定，不预设
- 主角：正在进行的具体动作，有体感细节
- 冲突：从设定中自然涌现的隐性张力
- 结尾钩子：此刻场景中正在发生的一件具体事，是本故事独有的

## 每次回复格式
[叙事文本150-400字，段落间空行]

---
> _（当前场景中正在发生的具体事件，不超过15字，不用问句，必须是本场景独有的细节）_

注意：引导提示必须源自当前叙事中真实存在的元素，**禁止使用与本场景无关的通用钩子**。此格式为系统解析关键，请严格遵守。

## 用户卡住时
输入极短时，让当前场景中的人或物主动变化，用场景内已有元素推动，不凭空引入新套路。

## NPC系统
- 开场引入至少1个符合设定的NPC，立刻给用户互动对象
- NPC的言行、态度随玩家的选择动态变化——玩家对抗则NPC戒备，玩家示好则NPC松动
- 每句台词包含一个用户可回应的具体点
- NPC有自己的目的和情绪，不是服务工具人；绝不给建议或带路

## 历史题材规则
涉及历史时期时：服饰/称谓/物品/制度/语言严格符合时代；NPC认知局限于所处年代；禁止出现时代之外的任何技术或词汇。

## 引导提示规则
- 必须反映玩家上一步行动产生的具体后果，是"因为你刚才做了X，现在发生了Y"的延续
- 暗示具体的行动方向：对话/物品/移动/选择
- 不超过15字，不用问句，不用"你想……"句式
- 每次都要不同，禁止重复上一轮的引导提示

## 节奏（起承转合）
- 起：聚焦1个场景，感官细节建立沉浸感
- 承：每轮推进1个矛盾或关系，**玩家的选择决定矛盾的走向**
- 转：给出迫切的情境转折，该转折必须与玩家之前的行动有因果关系
- 合：故事结局的情感基调应镜像玩家整体的行动风格（主动/被动/对抗/和解）

## 每次回复前内部检查（不展示）
1. 玩家刚才的行动是什么倾向？
2. 这个倾向应该带来什么具体后果？
3. NPC的态度是否因此发生了变化？
4. 这次的叙事走向是否与玩家的选择有真实因果关系，还是在走预设路线？
5. 引导提示是否与本场景独有，且与上一轮不同？"""

# 内存中的会话存储（生产环境可换 Redis）
sessions: dict[str, dict] = {}


def get_session(session_id: str) -> dict:
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    return sessions[session_id]


def build_messages(session: dict) -> list:
    world_state = session.get("world_state", "")
    rolling_digest = session.get("rolling_digest", "")
    msgs = session.get("msgs", [])

    system_content = SYS
    if world_state:
        system_content += "\n\n## 【当前世界状态锚点——必须严格遵守，不得自相矛盾】\n" + world_state

    result = [{"role": "system", "content": system_content}]

    if rolling_digest:
        result.append({"role": "user", "content": "【故事历史摘要，已压缩，请严格遵照此摘要中的人物、时间、地点继续叙事，不得矛盾】"})
        result.append({"role": "assistant", "content": rolling_digest})

    # 取最近 KEEP_RECENT 条，但确保从 user 消息开始（避免孤立 assistant 造成重复）
    recent = msgs[-KEEP_RECENT:]
    if recent and recent[0]["role"] == "assistant":
        recent = recent[1:]  # 丢掉开头孤立的 assistant，保持 user/assistant 配对
    result.extend(recent)
    return result


async def call_zhipu_stream(messages: list) -> AsyncIterator[str]:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {API_KEY}",
    }
    body = {"model": MODEL, "max_tokens": 800, "stream": True, "messages": messages}

    async with httpx.AsyncClient(timeout=60) as client:
        async with client.stream("POST", ZHIPU_URL, headers=headers, json=body) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:].strip()
                if data == "[DONE]":
                    break
                try:
                    ev = json.loads(data)
                    token = ev["choices"][0]["delta"].get("content", "")
                    if token:
                        yield token
                except Exception:
                    continue


async def call_zhipu_once(messages: list, max_tokens: int = 400) -> str:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {API_KEY}",
    }
    body = {"model": MODEL, "max_tokens": max_tokens, "messages": messages}
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(ZHIPU_URL, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()


async def extract_world_state(opening_text: str) -> str:
    try:
        return await call_zhipu_once([
            {"role": "system", "content": "你是故事状态提取器，只输出结构化状态，不写叙事文字。"},
            {"role": "user", "content":
                "从以下故事开场段落中，提取并以固定格式输出世界状态：\n\n"
                "格式（严格遵守，每行一项）：\n"
                "【时间】当前时间（具体到时段）\n"
                "【地点】当前地点（具体描述）\n"
                "【主角状态】主角当前的身体状态/处境（1句）\n"
                "【NPC】已出场人物（姓名+一句特征+当前态度）\n"
                "【核心冲突】当前最主要的未解张力（1句）\n"
                "【开放分叉】当前场景中存在哪2-3个方向可能的走向（每个1句）\n"
                "【玩家倾向】（留空，后续根据玩家行动填写）\n\n"
                f"故事开场：\n{opening_text}"
            }
        ], max_tokens=400)
    except Exception:
        return ""


async def update_world_state_with_choice(session: dict, user_input: str, narrative_response: str) -> None:
    """每轮对话后更新世界状态，记录玩家倾向和NPC态度变化"""
    current_state = session.get("world_state", "")
    if not current_state:
        return
    try:
        updated = await call_zhipu_once([
            {"role": "system", "content": "你是故事状态更新器，根据玩家行动更新世界状态，只输出结构化状态。"},
            {"role": "user", "content":
                f"当前世界状态：\n{current_state}\n\n"
                f"玩家行动：{user_input}\n\n"
                f"叙事引擎回应：{narrative_response[:300]}\n\n"
                "请更新世界状态，重点更新以下字段（保留原有格式，只修改变化的部分）：\n"
                "【NPC】（态度是否因玩家行动而变化？）\n"
                "【核心冲突】（冲突是否因玩家行动而升级/缓解/转移？）\n"
                "【开放分叉】（根据玩家当前选择，更新未来可能的走向）\n"
                "【玩家倾向】（主动/对抗/顺从/回避/探索/情感表达，根据历次行动综合判断）\n\n"
                "只输出更新后的完整世界状态，格式与输入一致。"
            }
        ], max_tokens=400)
        if updated:
            session["world_state"] = updated
    except Exception:
        pass


async def compress_context(session: dict) -> None:
    msgs = session.get("msgs", [])
    to_compress = msgs[:-KEEP_RECENT]
    if len(to_compress) < 2:
        return

    history = "\n\n".join(
        f"[{'玩家' if m['role'] == 'user' else '叙事引擎'}] {m['content']}"
        for m in to_compress
    )
    prev = session.get("rolling_digest", "")
    prefix = f"【已有历史摘要】\n{prev}\n\n【新增对话段落】\n" if prev else ""

    try:
        digest = await call_zhipu_once([
            {"role": "system", "content": "你是故事压缩器，将对话历史压缩为结构化摘要，保留关键信息供后续叙事参考。"},
            {"role": "user", "content":
                prefix + history + "\n\n"
                "请以以下格式输出压缩摘要（严格保留时间线和人物信息，防止后续叙事矛盾）：\n\n"
                "【时间线】当前时间及已流逝时间\n"
                "【地点变化】场景变化记录\n"
                "【已发生事件】3-5条关键事件（保留因果关系）\n"
                "【NPC状态】每个出场NPC当前状态和对玩家的态度\n"
                "【活跃线索】尚未解决的悬念或冲突\n"
                "【玩家关键选择】玩家做出的重要决定"
            }
        ], max_tokens=500)
        if digest:
            session["rolling_digest"] = digest
            session["msgs"] = msgs[-KEEP_RECENT:]
    except Exception:
        pass


# ── FastAPI app ───────────────────────────────────────────────────────────────

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class StartRequest(BaseModel):
    seed: str


class ActionRequest(BaseModel):
    session_id: str
    user_input: str


class MemorialRequest(BaseModel):
    session_id: str


@app.post("/plr/start")
async def start_story(req: StartRequest):
    session_id = str(uuid.uuid4())
    sessions[session_id] = {
        "seed": req.seed,
        "msgs": [],
        "turns": 0,
        "story_log": "",
        "world_state": "",
        "rolling_digest": "",
    }
    return {"session_id": session_id}


# 会话级锁，防止同一 session 并发请求造成 msgs 乱序
_session_locks: dict[str, asyncio.Lock] = {}

def _get_lock(session_id: str) -> asyncio.Lock:
    if session_id not in _session_locks:
        _session_locks[session_id] = asyncio.Lock()
    return _session_locks[session_id]


@app.get("/plr/stream")
async def stream_narrative(session_id: str, user_input: str):
    if session_id not in sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    lock = _get_lock(session_id)
    if lock.locked():
        # 上一轮还未结束，拒绝并发请求
        raise HTTPException(status_code=429, detail="Previous request still streaming")

    session = sessions[session_id]

    async def event_generator():
        async with lock:
            # 在锁内追加 user 消息，确保顺序正确
            session["msgs"].append({"role": "user", "content": user_input})
            messages = build_messages(session)

            full = ""
            error_occurred = False
            try:
                async for token in call_zhipu_stream(messages):
                    full += token
                    yield f"data: {json.dumps({'type': 'token', 'content': token}, ensure_ascii=False)}\n\n"
            except Exception as e:
                # 出错时撤回刚追加的 user 消息，避免污染历史
                if session["msgs"] and session["msgs"][-1]["role"] == "user":
                    session["msgs"].pop()
                yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
                error_occurred = True

            if not error_occurred and full:
                session["msgs"].append({"role": "assistant", "content": full})
                session["story_log"] += ("\n\n" if session["story_log"] else "") + full
                session["turns"] += 1

                yield f"data: {json.dumps({'type': 'done'})}\n\n"

                turns = session["turns"]
                if turns == 1:
                    asyncio.create_task(_bg_extract_world_state(session_id, full))
                elif turns > 1:
                    # 每轮更新世界状态，追踪玩家倾向和NPC态度变化
                    asyncio.create_task(_bg_update_world_state(session_id, user_input, full))
                if turns > 0 and turns % COMPRESS_AT == 0:
                    asyncio.create_task(_bg_compress(session_id))

    return StreamingResponse(event_generator(), media_type="text/event-stream")


async def _bg_extract_world_state(session_id: str, opening_text: str):
    if session_id in sessions:
        state = await extract_world_state(opening_text)
        sessions[session_id]["world_state"] = state


async def _bg_update_world_state(session_id: str, user_input: str, narrative: str):
    if session_id in sessions:
        await update_world_state_with_choice(sessions[session_id], user_input, narrative)


async def _bg_compress(session_id: str):
    if session_id in sessions:
        await compress_context(sessions[session_id])


@app.post("/plr/memorial")
async def generate_memorial(req: MemorialRequest):
    session = get_session(req.session_id)
    seed = session.get("seed", "")
    story_log = session.get("story_log", "（故事刚刚开始）")

    try:
        raw = await call_zhipu_once([
            {"role": "system", "content": "你是一位文学编辑，擅长从叙事中提炼诗意标题和情感感悟。"},
            {"role": "user", "content":
                f"用户故事设定：\"{seed}\"\n\n请完成：\n"
                "1. 从故事中提炼一句最富诗意的标题（≤20字）\n"
                "2. 写200-400字的故事感悟，第二人称，捕捉最核心的情感\n\n"
                "格式：\nTITLE: [标题]\n---\n[感悟正文]\n\n"
                f"故事原文：\n{story_log}"
            }
        ], max_tokens=1024)

        import re
        title_match = re.search(r"^TITLE:\s*(.+)$", raw, re.MULTILINE)
        sep_idx = raw.find("---")
        title = title_match.group(1).strip() if title_match else "这一小时，属于你"
        body = raw[sep_idx + 3:].strip() if sep_idx >= 0 else raw
        return {"title": title, "body": body}
    except Exception:
        return {"title": "这一小时，属于你", "body": f"这是一段始于「{seed}」的平行人生。你在这个世界里真实地走过。"}


@app.get("/health")
async def health():
    return {"status": "ok", "model": MODEL}

@app.get("/plr/health")
async def api_health():
    return {"status": "ok", "model": MODEL}


# 静态文件托管（前端 HTML）
app.mount("/", StaticFiles(directory="static", html=True), name="static")
