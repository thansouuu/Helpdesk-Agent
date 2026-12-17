"""Nạp Agent Skill theo từng tầng (dựa trên s3_01 của giảng viên).

Tầng 1: chỉ name + description của mọi skill (rẻ).  Tầng 2: nội dung SKILL.md, chỉ nạp khi
intent cần.  Tầng 3: scripts/ chỉ chạy khi một bước trong workflow yêu cầu (bước kiểm).
"""
import os
import re
import subprocess
import sys
from pathlib import Path

SKILLS = Path(__file__).resolve().parent / "skills"


def _read(path: Path):
    text = path.read_text(encoding="utf-8")
    meta = dict(re.findall(r"^(name|description|intents|verify_after|verify_args): (.+)$", text.split("---", 2)[1], re.M))
    return meta, text.split("---", 2)[2].strip()


def catalog() -> dict:
    """Tầng 1: {name: {description, intents, path}}."""
    out = {}
    for p in sorted(SKILLS.glob("*/SKILL.md")):
        meta, _ = _read(p)
        out[meta["name"]] = {"description": meta["description"],
                             "intents": [i.strip() for i in meta.get("intents", "").split(",") if i.strip()],
                             "verify_after": meta.get("verify_after"),
                             "verify_args": [a.strip() for a in meta.get("verify_args", "").split(",") if a.strip()],
                             "path": p}
    return out


def for_intent(intent: str):
    """Tên skill phụ trách intent này, hoặc None."""
    return next((n for n, s in catalog().items() if intent in s["intents"]), None)


def load(name: str) -> str:
    """Tầng 2: thân SKILL.md."""
    return _read(catalog()[name]["path"])[1]


def post_checks() -> dict:
    """{tên_tool: (tên_skill, [tên trường lấy từ kết quả Tool làm tham số cho script kiểm])}."""
    return {s["verify_after"]: (n, s["verify_args"]) for n, s in catalog().items() if s["verify_after"]}


def verify(name: str, *args, env=None) -> str:
    """Tầng 3: chạy scripts/verify_*.py của skill, trả 'OK' hoặc 'FAIL: ...'."""
    script = next((catalog()[name]["path"].parent / "scripts").glob("verify_*.py"))
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(script), *map(str, args)],   # -X utf8: in tiếng Việt ổn trên console Windows
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                       env={**os.environ, **(env or {})})
    return (r.stdout or "").strip() or f"FAIL: {(r.stderr or '').strip()[:120]}"
