import os
from typing import List, Dict, Tuple

# 簡易 token 估算（平均 1 token ≈ 4 字元）
def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def build_context(
    system_prompt: str,
    summary: str,
    full_messages: List[Dict[str, str]],
    recent_overrides: List[Tuple[str, str]],
    max_window_tokens: int = 4096,
) -> List[Dict[str, str]]:
    msgs: List[Dict[str, str]] = []

    sys_content = system_prompt.strip()
    if summary.strip():
        sys_content += f"\n\n【對話摘要】\n{summary.strip()}"
    msgs.append({"role": "system", "content": sys_content})

    budget = max_window_tokens - estimate_tokens(sys_content)

    # 先嘗試使用 Redis 最近快取（較新 → 較舊）
    recent_msgs: List[Dict[str, str]] = []
    for role, content in recent_overrides:
        t = estimate_tokens(content)
        if t <= budget:
            recent_msgs.append({"role": role, "content": content})
            budget -= t
        else:
            break

    # 若還有空間，再從完整歷史（最末端往前）補齊
    if budget > 0:
        for m in reversed(full_messages):
            t = estimate_tokens(m["content"]) + 4
            if t <= budget:
                recent_msgs.insert(0, m)
                budget -= t
            else:
                break

    return msgs + recent_msgs


def need_summarize(total_text: str) -> bool:
    trig = int(os.getenv("SUMMARY_TRIGGER_TOKENS", "3000"))
    return estimate_tokens(total_text) >= trig


def make_summary_prompt(history_text: str) -> List[Dict[str, str]]:
    max_chars = int(os.getenv("SUMMARY_MAX_CHARS", "1600"))
    return [
        {"role": "system", "content": "你是摘要助手，請用繁體中文，條列重點，保留事實、任務、承諾與關鍵參數。"},
        {"role": "user", "content": f"請把以下對話濃縮為要點（最多 {max_chars} 字）：\n\n{history_text}"},
    ]