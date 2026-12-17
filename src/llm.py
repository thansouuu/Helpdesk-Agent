"""Lớp gọi LLM cho Helpdesk Agent, có tự động rơi về model giả (fake).

Ba chế độ (chọn bằng tham số dòng lệnh):
  (mặc định) --real : chỉ gọi model thật; thiếu key hoặc API lỗi thì BÁO LỖI, không rơi về fake.
  --auto            : có key thì gọi model thật; API lỗi (502/504/timeout/...) thì tự chuyển sang
                      fake cho phần còn lại của lần chạy (có cảnh báo, và dòng Backend ghi rõ).
  --offline         : luôn dùng fake, không cần mạng hay key (chỉ để dev/test, không dùng làm bằng chứng).

Fake là một hàm luật cố định do agent truyền vào (không phải AI), nên kết quả
lặp lại được. Mọi lần rơi về fake đều được ghi lại trong `STATE` để in ra output.

Cấu hình qua .env (xem .env.example): OPENAI_API_KEY, OPENAI_BASE_URL, DEMO_MODEL.
Mọi lời gọi chat() trả về cùng một dạng:
    {"content": str | None, "tool_calls": [{"id": str, "name": str, "args": dict}]}
"""
import json
import os
import sys
from pathlib import Path


def _load_env(path=Path(__file__).resolve().parents[1] / ".env"):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


_load_env()
for _s in (sys.stdout, sys.stderr):          # console Windows hay dùng cp1258/cp1252, không in được tiếng Việt
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")

if "--offline" in sys.argv:
    sys.argv.remove("--offline")
    MODE = "offline"
elif "--auto" in sys.argv:
    sys.argv.remove("--auto")
    MODE = "auto"
else:
    if "--real" in sys.argv:
        sys.argv.remove("--real")
    MODE = "real"

BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api-fit.hcmus.edu.vn/v1")
MODEL = os.environ.get("DEMO_MODEL", "Qwen-27B")
TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "60"))   # giây; đủ cho model thật, vẫn đủ ngắn để 504 không treo chương trình

# Trạng thái của lần chạy hiện tại, để ghi vào output cho trung thực.
STATE = {"fallback": False, "reason": None, "real_calls": 0, "fake_calls": 0}


def _has_key() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


def _use_real() -> bool:
    if MODE == "offline" or STATE["fallback"]:
        return False
    return MODE == "real" or _has_key()


def mode() -> str:
    """Mô tả backend đang dùng, để in ở đầu output."""
    if STATE["fallback"]:
        return f"FAKE (rơi về do API lỗi: {STATE['reason']})"
    if _use_real():
        return f"REAL model: {MODEL} @ {BASE_URL}"
    if MODE == "offline":
        return "OFFLINE fake model (chọn --offline)"
    return "OFFLINE fake model (không có OPENAI_API_KEY)"


def _real_chat(messages, tools):
    from openai import OpenAI
    client = OpenAI(base_url=BASE_URL, timeout=TIMEOUT, max_retries=1)   # key lấy từ OPENAI_API_KEY
    kw = {"model": MODEL, "messages": messages, "temperature": 0}
    if tools:
        kw["tools"] = tools
    msg = client.chat.completions.create(**kw).choices[0].message
    calls = [{"id": c.id, "name": c.function.name, "args": json.loads(c.function.arguments or "{}")}
             for c in (msg.tool_calls or [])]
    return {"content": msg.content, "tool_calls": calls}


def chat(messages, tools=None, fake=None):
    """Gọi model thật nếu được, lỗi thì rơi về `fake(messages, tools)`."""
    if MODE == "real" and not _has_key():
        raise RuntimeError("Thiếu OPENAI_API_KEY: sao chép .env.example thành .env và điền key "
                           "(hoặc chạy với --offline để dùng model giả khi dev/test).")
    if _use_real():
        try:
            reply = _real_chat(messages, tools)
            STATE["real_calls"] += 1
            return reply
        except Exception as e:                      # 502/504, timeout, mất mạng, key sai, JSON args hỏng...
            if MODE == "real":
                raise
            STATE["fallback"] = True
            STATE["reason"] = f"{type(e).__name__}: {str(e)[:80]}"
            print(f"[llm] API lỗi -> chuyển sang FAKE ({STATE['reason']})", file=sys.stderr)
    STATE["fake_calls"] += 1
    return fake(messages, tools)


def tool_schema(name, description, properties, required=None):
    """Tạo định nghĩa tool theo chuẩn OpenAI."""
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": required or list(properties)}}}


def assistant_msg(reply):
    m = {"role": "assistant", "content": reply["content"]}
    if reply["tool_calls"]:
        m["tool_calls"] = [{"id": c["id"], "type": "function",
                            "function": {"name": c["name"], "arguments": json.dumps(c["args"])}}
                           for c in reply["tool_calls"]]
    return m


def tool_msg(call_id, result):
    return {"role": "tool", "tool_call_id": call_id, "content": json.dumps(result, ensure_ascii=False)}
