import os, requests, re, json
from flask import Flask, request, jsonify, render_template
from flask_socketio import SocketIO, emit
from dotenv import load_dotenv
from db import DB, RDS
from model_clients import build_model_client
from memory import (
    build_context, need_summarize, make_summary_prompt,
)
from bs4 import BeautifulSoup
from datetime import datetime, timezone, timedelta

load_dotenv()

app = Flask(__name__, template_folder="templates")
socketio = SocketIO(app, cors_allowed_origins="*")

db = DB()
rds = RDS()
model = build_model_client()

def get_current_date_utc8() -> str:
    try:
        resp = requests.get("http://worldtimeapi.org/api/timezone/Asia/Taipei", timeout=5)
        resp.raise_for_status()
        data = resp.json()
        dt = datetime.fromisoformat(data["datetime"])
        dt8 = dt.astimezone(timezone(timedelta(hours=8)))
        return dt8.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        # fallback：以本機時間強制視為 +8
        return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


SYSTEM_PROMPT = os.getenv("SYSTEM_PROMPT", "你是本地端AI助手。")
MAX_WINDOW_TOKENS = int(os.getenv("MAX_WINDOW_TOKENS", "4096"))
RATE_LIMIT_QPS = int(os.getenv("RATE_LIMIT_QPS", "3"))

# 工具模式設定（.env 可切）
TOOLS_ENABLED = os.getenv("TOOLS_ENABLED", "0") == "1"
WEB_PROVIDER = os.getenv("WEB_SEARCH_PROVIDER", "duckduckgo").lower()
MAX_WEB_RESULTS = int(os.getenv("MAX_WEB_RESULTS", "5"))
MAX_PAGE_CHARS = int(os.getenv("MAX_PAGE_CHARS", "6000"))

@app.get("/")
def index():
    try:
        return render_template("index.html")
    except Exception:
        return jsonify({"ok": True, "hint": "API ready. Try POST /chat"})

@app.get("/health")
def health():
    return jsonify({"ok": True})

@app.post("/conversations")
def create_conversation():
    title = (request.json or {}).get("title") or "新對話"
    cid = db.create_conversation(title)
    return jsonify({"conversation_id": cid, "title": title})

@app.get("/conversations")
def list_conversations():
    return jsonify(db.list_conversations())

@app.get("/history/<int:cid>")
def history(cid: int):
    conv = db.get_conversation(cid)
    if not conv:
        return jsonify({"error": "conversation not found"}), 404
    msgs = db.get_messages(cid)
    return jsonify({"conversation": conv, "messages": msgs})

@app.post("/chat")
def chat():
    if not rds.ratelimit_ok(request.remote_addr or "local", RATE_LIMIT_QPS):
        return jsonify({"error": "rate limit"}), 429

    data = request.json or {}
    raw_cid = data.get("conversation_id")

    try:
        cid = int(raw_cid) if raw_cid is not None else None
    except Exception:
        cid = None
    user_msg = (data.get("message") or "").strip()

    if not user_msg:
        return jsonify({"error": "message required"}), 400

    if not cid:
        cid = db.create_conversation("新對話")
        conv = db.get_conversation(cid)
    else:
        conv = db.get_conversation(cid)
        if not conv:
            new_title = f"對話（外部ID {raw_cid}）" if raw_cid is not None else "新對話"
            cid = db.create_conversation(new_title)
            conv = db.get_conversation(cid)

    db.add_message(cid, "user", user_msg)
    rds.cache_recent(cid, "user", user_msg)

    full_history = db.get_messages(cid)
    full_msgs = [{"role": m["role"], "content": m["content"]} for m in full_history]
    recent_overrides = rds.get_recent(cid)
    today_str = get_current_date_utc8()
    dynamic_system_prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"【現在日期】{today_str}（UTC+08:00）。"
        f"當遇到「明天／後天／昨天」等相對日期時，必須基於這個日期換算成精確的西元日期（YYYY-MM-DD）再回答或查詢。"
    )

    prompt_msgs = build_context(
        system_prompt=dynamic_system_prompt,
        summary=conv.get("summary") or "",
        full_messages=full_msgs,
        recent_overrides=recent_overrides,
        max_window_tokens=MAX_WINDOW_TOKENS,
    )

    try:
        assistant_text = model.chat(prompt_msgs)
    except Exception as e:
        return jsonify({"error": f"model error: {e}"}), 500

    db.add_message(cid, "assistant", assistant_text)
    rds.cache_recent(cid, "assistant", assistant_text)

    joined = "\n\n".join([m["content"] for m in full_msgs])
    if need_summarize(joined):
        try:
            summary_msgs = make_summary_prompt(joined)
            new_summary = model.chat(summary_msgs)
            db.update_summary(cid, new_summary)
            if rds.enabled and rds.r:
                rds.r.delete(f"conv:{cid}:recent")
        except Exception:
            pass

    return jsonify({
        "conversation_id": cid,
        "assistant": assistant_text,
    })

@app.post("/rename")
def rename():
    data = request.json or {}
    cid = data.get("conversation_id")
    title = (data.get("title") or "").strip()
    if not cid or not title:
        return jsonify({"error": "conversation_id and title required"}), 400
    db.rename_conversation(cid, title)
    return jsonify({"ok": True})

def _internet_search(query: str, k: int = MAX_WEB_RESULTS) -> str:
    items = []
    try:
        if WEB_PROVIDER == "duckduckgo":
            resp = requests.get(
                "https://duckduckgo.com/",
                params={"q": query},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=20,
            )
            soup = BeautifulSoup(resp.text, "lxml")
            for a in soup.select("a.result__a, a.result__title, a.result__url"):
                href = a.get("href")
                title = a.get_text(strip=True)
                if href and title and href.startswith("http"):
                    items.append((title, href))
                if len(items) >= k:
                    break
        elif WEB_PROVIDER == "brave":
            key = os.getenv("BRAVE_API_KEY")
            resp = requests.get(
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": query, "count": k},
                headers={"Accept": "application/json", "X-Subscription-Token": key},
                timeout=20,
            )
            data = resp.json()
            for r in (data.get("web", {}).get("results", []) or [])[:k]:
                items.append((r.get("title") or "", r.get("url") or ""))
        elif WEB_PROVIDER == "serpapi":
            key = os.getenv("SERPAPI_API_KEY")
            resp = requests.get(
                "https://serpapi.com/search.json",
                params={"engine": "google", "q": query, "api_key": key, "num": k},
                timeout=20,
            )
            data = resp.json()
            for r in (data.get("organic_results") or [])[:k]:
                items.append((r.get("title") or "", r.get("link") or ""))
    except Exception as e:
        items.append((f"[搜尋發生錯誤: {e}]", ""))
    lines = [f"[結果{idx+1}] {t}\n{u}" for idx, (t, u) in enumerate(items)]
    return "\n\n".join(lines)

def _internet_get(url: str, max_chars: int = MAX_PAGE_CHARS) -> str:
    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        soup = BeautifulSoup(resp.text, "lxml")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = "\n".join(s.strip() for s in soup.get_text("\n").splitlines() if s.strip())
        return text[:max_chars]
    except Exception as e:
        return f"[抓取發生錯誤: {e}]"

def _try_parse_tool(s: str):
    m = re.search(r"```json\s*(\{[\s\S]*?\})\s*```", s)
    code = m.group(1) if m else None
    if not code:
        m = re.search(r"(\{\s*\"tool\"\s*:\s*\".*?\"[\s\S]*?\})", s)
        if m:
            code = m.group(1)
    if not code:
        return None
    try:
        obj = json.loads(code)
        return obj if isinstance(obj, dict) and "tool" in obj else None
    except Exception:
        return None

@socketio.on('connect', namespace='/chat_tool')
def _ws_connect():
    emit('ready', {'ok': True})

@socketio.on('user_message', namespace='/chat_tool')
def _ws_user_message(data):
    try:
        if not rds.ratelimit_ok(request.remote_addr or 'ws', RATE_LIMIT_QPS):
            emit('error', {'error': 'rate limit'})
            return
        cid = data.get('conversation_id')
        user_msg = (data.get('message') or '').strip()
        if not user_msg:
            emit('error', {'error': 'message required'})
            return
        if not cid:
            cid = db.create_conversation('新對話')

        conv = db.get_conversation(cid)
        if not conv:
            emit('error', {'error': 'conversation not found'})
            return

        db.add_message(cid, 'user', user_msg)
        rds.cache_recent(cid, 'user', user_msg)

        full_history = db.get_messages(cid)
        full_msgs = [{"role": m["role"], "content": m["content"]} for m in full_history]
        recent_overrides = rds.get_recent(cid)

        # 每次訊息都即時取得 UTC+08:00 的今天日期，加入到系統提示
        today_str = get_current_date_utc8()
        dynamic_system_prompt = (
            f"{SYSTEM_PROMPT}\n\n"
            f"【現在日期】{today_str}。"
            f"當遇到「明天／後天／昨天」等相對日期時，必須基於這個日期換算成精確的西元日期（YYYY-MM-DD）再回答或查詢。"
        )
        loop_msgs = build_context(
            system_prompt=dynamic_system_prompt,
            summary=conv.get('summary') or '',
            full_messages=full_msgs,
            recent_overrides=recent_overrides,
            max_window_tokens=MAX_WINDOW_TOKENS,
        )

        assistant_text = None
        # 最多 2 輪工具
        for _ in range(2):
            draft = model.chat(loop_msgs)
            tool_req = _try_parse_tool(draft) if TOOLS_ENABLED else None
            if tool_req:
                tool = (tool_req.get('tool') or '').lower()
                if tool == 'web.search' and tool_req.get('query'):
                    results = _internet_search(tool_req['query'])
                    loop_msgs.append({'role': 'assistant', 'content': draft})
                    loop_msgs.append({'role': 'user', 'content': f"[WEB.SEARCH RESULTS]\n{results}"})
                    continue
                if tool == 'web.get' and tool_req.get('url'):
                    content = _internet_get(tool_req['url'])
                    loop_msgs.append({'role': 'assistant', 'content': draft})
                    loop_msgs.append({'role': 'user', 'content': f"[WEB.PAGE CONTENT]\n{content}"})
                    continue
            assistant_text = draft
            break

        if assistant_text is None:
            assistant_text = model.chat(loop_msgs + [{"role": "user", "content": "請彙整上面的搜尋/抓取內容，給出最終答案。"}])

        db.add_message(cid, 'assistant', assistant_text)
        rds.cache_recent(cid, 'assistant', assistant_text)

        joined = "\n\n".join([m["content"] for m in full_msgs])
        if need_summarize(joined):
            try:
                summary_msgs = make_summary_prompt(joined)
                new_summary = model.chat(summary_msgs)
                db.update_summary(cid, new_summary)
                if rds.enabled and rds.r:
                    rds.r.delete(f"conv:{cid}:recent")
            except Exception:
                pass

        emit('assistant', {'conversation_id': cid, 'assistant': assistant_text})
    except Exception as e:
        emit('error', {'error': f'{e}'})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    # 使用 SocketIO 啟動（支援 WebSocket）
    import eventlet
    eventlet.monkey_patch()
    socketio.run(app, host="0.0.0.0", port=port)