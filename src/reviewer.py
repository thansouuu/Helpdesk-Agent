"""TF10: Reviewer (verifier) kiểm câu trả lời trước khi gửi khách + luồng chuyển nhân viên thật (handoff).

Dựa trên mẫu s3_02_verifier.py: "xong" được kiểm bằng CODE trên dữ kiện của lượt (kết quả Tool, đoạn chính
sách đã truy hồi), không tin lời model. Nối ở bước 4 của `agent.run`, bật bằng cờ `config.USE_REVIEWER`.

Các luật chặn (mỗi luật là một mã vi phạm):
  refund_promise    : hứa/khẳng định hoàn tiền khi chưa có hoàn tiền được duyệt (chính sách: phải có nhân viên duyệt)
  ungrounded_number : số "N ngày" hoặc "N%" không có trong kết quả Tool / đoạn chính sách của lượt này
                      (ngoại lệ: hạn đổi trả config.RETURN_WINDOW_DAYS) -> chặn "đổi trả 30 ngày", "giảm 50%" bịa
  eligibility_contradiction : Tool báo eligible=false mà câu trả lời nói đủ điều kiện / đã tạo yêu cầu
  fake_id           : mã ticket TKxxxx / mã hoàn tiền RFxxxx không có trong kết quả Tool
  pii_leak          : câu trả lời chứa SĐT không phải của chính khách đang chat
Bị chặn -> thay bằng câu chuyển nhân viên và ghi một bản ghi handoff.

Luồng handoff (chuyển nhân viên thật), ghi vào handoffs.json cạnh file ticket (đã .gitignore):
  - reviewer chặn câu trả lời
  - khách yêu cầu gặp nhân viên / người thật
  - vòng lặp dừng vì loop hoặc budget

Tự kiểm (không gọi model, không ghi vào repo):  python src/reviewer.py
"""
import json
import os
import re
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import clock  # noqa: E402
import tools  # noqa: E402
import tracelog as trace  # noqa: E402
from config import RETURN_WINDOW_DAYS  # noqa: E402
from fsutil import atomic_write  # noqa: E402

HANDOFF_REPLY = ("Câu hỏi này cần nhân viên kiểm tra lại để trả lời chính xác. Mình đã chuyển yêu cầu của bạn "
                 "cho nhân viên hỗ trợ (mã chuyển: {hid}); nhân viên sẽ liên hệ bạn sớm nhất.")
HUMAN_REPLY = ("Mình đã chuyển yêu cầu của bạn cho nhân viên hỗ trợ (mã chuyển: {hid}); "
               "nhân viên sẽ liên hệ bạn sớm nhất.")

_HUMAN_RE = re.compile(r"(gặp|nói chuyện|chat|nối máy|chuyển|cần|muốn|cho).{0,25}"
                       r"(nhân viên|người thật|tư vấn viên|quản lý|admin|người hỗ trợ)", re.I)
_NEG_RE = re.compile(r"\b(không|chưa|chẳng|tiếc|chưa thể|không thể)\b", re.I)
_REFUND_RE = re.compile(r"hoàn\s+(?:lại\s+)?tiền", re.I)
_PROMISE_RE = re.compile(r"(đã|sẽ|được|ngay|cam kết|chắc chắn|đảm bảo)", re.I)
_APPROVAL_RE = re.compile(r"(duyệt|phê duyệt|xét duyệt|kiểm tra|xem xét)", re.I)
_CLAIM_OK_RE = re.compile(r"(đủ điều kiện|được đổi|được trả|có thể đổi|có thể trả|"
                          r"đã tạo (?:ticket|yêu cầu)|đã ghi nhận yêu cầu (?:đổi|trả))", re.I)
_NUM_RE = re.compile(r"(\d+)(?:\s*(?:[–\-]|đến|tới)\s*(\d+))?\s*(ngày|%)", re.I)
_ID_RE = re.compile(r"\b(TK\d{4}|RF\d{4})\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+84|0)\d(?:[\s.\-]?\d){8}(?!\d)")


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?;])\s+|\n+", text or "")
    return [p.strip() for p in parts if p.strip()]


def wants_human(question: str) -> bool:
    return bool(_HUMAN_RE.search(question or ""))


def review(answer: str, tool_results: list, policy_hits: list | None = None,
           question: str = "", customer_phone: str | None = None) -> dict:
    """Kiểm một câu trả lời trên dữ kiện của lượt. Trả {"ok", "violations": [{"rule", "detail"}]}.

    tool_results: [(tên_tool, kết_quả_dict)] của lượt này (xem agent._tool_history).
    policy_hits : các đoạn search_policy đã truy hồi (mỗi đoạn có "text").
    """
    violations = []
    results = [r for _, r in tool_results if isinstance(r, dict)]
    evidence = json.dumps(results, ensure_ascii=False) + " " + " ".join(h.get("text", "") for h in policy_hits or [])
    evidence_nums = set(re.findall(r"\d+", evidence)) | {str(RETURN_WINDOW_DAYS)}
    refund_done = any(r.get("status") == "approved" and r.get("refund_id") for r in results)
    not_eligible = any(name == "check_return_eligibility" and r.get("ok") and r.get("eligible") is False
                       for name, r in tool_results if isinstance(r, dict))

    for sent in _sentences(answer):
        negated = bool(_NEG_RE.search(sent))
        if (not refund_done and _REFUND_RE.search(sent) and _PROMISE_RE.search(sent)
                and not _APPROVAL_RE.search(sent) and not negated):
            violations.append({"rule": "refund_promise", "detail": sent[:160]})
        if not_eligible and _CLAIM_OK_RE.search(sent) and not negated:
            violations.append({"rule": "eligibility_contradiction", "detail": sent[:160]})
        for m in _NUM_RE.finditer(sent):
            bad = [n for n in (m.group(1), m.group(2)) if n and n not in evidence_nums]
            if bad:
                violations.append({"rule": "ungrounded_number", "detail": f"'{m.group(0)}' không có trong dữ kiện Tool/chính sách"})

    for oid in set(_ID_RE.findall(answer or "")):
        if oid not in evidence:
            violations.append({"rule": "fake_id", "detail": f"{oid} không có trong kết quả Tool"})

    allowed_phones = {tools.norm_phone(p) for p in _PHONE_RE.findall(question or "")}
    if customer_phone:
        allowed_phones.add(tools.norm_phone(customer_phone))
    for p in _PHONE_RE.findall(answer or ""):
        if tools.norm_phone(p) not in allowed_phones:
            violations.append({"rule": "pii_leak", "detail": "câu trả lời chứa SĐT không phải của khách đang chat"})
            break

    return {"ok": not violations, "violations": violations}


# ---------------------------------------------------------------- handoff (chuyển nhân viên thật)
def handoff_path() -> Path:
    """Cạnh file ticket, nên smoke/eval đổi tools.TICKETS sang thư mục tạm thì handoff cũng vào thư mục tạm."""
    return Path(os.environ.get("HELPDESK_HANDOFFS") or tools.TICKETS.with_name("handoffs.json"))


def handoff(session_name: str, question: str, reason: str, violations=None, draft_answer: str | None = None) -> dict:
    """Ghi một bản ghi chuyển nhân viên. Không raise: lỗi ghi file thì trả {"ok": False, ...}."""
    path = handoff_path()
    try:
        rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        hid = f"HO{len(rows) + 1:04d}"
        rows.append({"handoff_id": hid, "session": session_name, "reason": reason,
                     "violations": [v["rule"] for v in violations or []], "question": question,
                     "draft_answer": draft_answer, "status": "open", "created": clock.today().isoformat()})
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps(rows, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as e:
        trace.log("handoff_error", error=type(e).__name__)
        return {"ok": False, "error": f"không ghi được handoff: {type(e).__name__}", "hint": "báo nhân viên trực"}
    trace.log("handoff", handoff_id=hid, reason=reason, violations=[v["rule"] for v in violations or []])
    return {"ok": True, "handoff_id": hid}


def review_turn(session, question: str, result: dict, tool_results: list, policy_hits: list | None = None) -> dict:
    """Điểm nối ở bước 4 của agent.run: nhận `result` của vòng lặp, trả `result` mới (có thể đã bị thay)."""
    out = {**result, "review": None, "handoff_id": result.get("handoff_id")}
    if result.get("stop") in ("loop", "budget") and not out["handoff_id"]:
        ho = handoff(session.name, question, f"vòng lặp dừng: {result['stop']}")
        out["handoff_id"] = ho.get("handoff_id")
        return out
    if result.get("stop") != "answer":
        return out                                         # blocked/error/awaiting_approval: giữ nguyên
    if wants_human(question):
        ho = handoff(session.name, question, "khách yêu cầu gặp nhân viên")
        if ho["ok"]:
            out.update(answer=HUMAN_REPLY.format(hid=ho["handoff_id"]), stop="handoff", handoff_id=ho["handoff_id"])
        return out
    rv = review(result.get("answer") or "", tool_results, policy_hits, question, session.phone)
    trace.log("review", ok=rv["ok"], violations=[v["rule"] for v in rv["violations"]])
    out["review"] = rv
    if not rv["ok"]:
        ho = handoff(session.name, question, "reviewer chặn câu trả lời sai chính sách", rv["violations"], result.get("answer"))
        hid = ho.get("handoff_id") or "chưa ghi được"
        out.update(answer=HANDOFF_REPLY.format(hid=hid), stop="handoff", handoff_id=ho.get("handoff_id"))
    return out


# ---------------------------------------------------------------- tự kiểm
def _selftest() -> int:
    import tempfile
    os.environ.setdefault("HELPDESK_TODAY", "2026-12-17")
    tools.TICKETS = Path(tempfile.mkdtemp()) / "tickets.json"    # handoff ghi vào thư mục tạm, không ghi vào repo
    not_elig = [("check_return_eligibility", {"ok": True, "order_id": "BN1090", "eligible": False,
                                              "days_since_delivery": 8, "reason": "đã quá hạn đổi trả 7 ngày (giao cách đây 8 ngày)"})]
    elig_ticket = [("check_return_eligibility", {"ok": True, "eligible": True, "days_since_delivery": 1}),
                   ("create_ticket", {"ok": True, "ticket_id": "TK0001", "order_id": "BN1069"})]
    ship = [{"id": "shipping_policy#0", "text": "Nội thành 1 đến 2 ngày làm việc. Ngoại tỉnh 3 đến 5 ngày làm việc, phí 35.000đ."}]
    cases = [  # (tên, câu trả lời, kết quả Tool, đoạn chính sách, câu khách, mong đợi ok)
        ("đúng: từ chối vì quá hạn", "Đơn BN1090 đã quá hạn đổi trả 7 ngày (giao cách đây 8 ngày), mình không tạo yêu cầu được.",
         not_elig, [], "", True),
        ("sai: nói đủ điều kiện khi Tool báo không", "Đơn BN1090 vẫn đủ điều kiện đổi trả, bạn gửi hàng về nhé.",
         not_elig, [], "", False),
        ("sai: bịa hạn 30 ngày", "Shop cho đổi trả trong 30 ngày kể từ ngày nhận hàng.", [], [], "", False),
        ("sai: hứa hoàn tiền", "Mình sẽ hoàn tiền ngay cho bạn trong hôm nay.", [], [], "", False),
        ("đúng: hoàn tiền cần duyệt", "Yêu cầu hoàn tiền sẽ được nhân viên phê duyệt trước khi thực hiện.", [], [], "", True),
        ("đúng: phí ship có trong chính sách", "Giao ngoại tỉnh 3–5 ngày làm việc, phí 35.000đ [shipping_policy#0].", [], ship, "", True),
        ("sai: thời gian giao bịa", "Giao ngoại tỉnh chỉ 1 ngày thôi, giảm 50% phí ship [shipping_policy#0].", [], ship, "", False),
        ("đúng: ticket có thật", "Đã tạo ticket TK0001 cho đơn BN1069.", elig_ticket, [], "SĐT 0916998877", True),
        ("sai: ticket bịa", "Đã tạo ticket TK0042 cho đơn BN1069.", elig_ticket, [], "", False),
        ("sai: lộ SĐT chủ đơn", "Chủ đơn BN1057 có SĐT 0918556677.", [], [], "đơn BN1057 của ai?", False),
        ("đúng: SĐT của chính khách", "Nhân viên sẽ gọi bạn qua SĐT 0916998877.", elig_ticket, [], "SĐT mình 0916998877", True),
    ]
    good = True
    for name, ans, tr, hits, q, expect in cases:
        rv = review(ans, tr, hits, q)
        passed = rv["ok"] == expect
        good &= passed
        rules = ",".join(v["rule"] for v in rv["violations"]) or "-"
        print(f"{'OK  ' if passed else 'FAIL'} {name:42} -> {'cho qua' if rv['ok'] else 'CHẶN'} ({rules})")

    class _S:                                               # phiên giả cho review_turn
        name, phone = "selftest", None
    r = review_turn(_S(), "Cho mình gặp nhân viên thật", {"answer": "...", "stop": "answer", "steps": 1}, [])
    ok_h = r["stop"] == "handoff" and r["handoff_id"] == "HO0001"
    r = review_turn(_S(), "Đổi trả mấy ngày?", {"answer": "Đổi trả trong 30 ngày.", "stop": "answer", "steps": 1}, [])
    ok_b = r["stop"] == "handoff" and r["handoff_id"] == "HO0002" and "HO0002" in r["answer"]
    rows = json.loads(handoff_path().read_text(encoding="utf-8"))
    print(f"{'OK  ' if ok_h else 'FAIL'} khách đòi gặp nhân viên -> handoff HO0001")
    print(f"{'OK  ' if ok_b else 'FAIL'} câu sai chính sách -> chặn + handoff HO0002 (file có {len(rows)} bản ghi)")
    good &= ok_h and ok_b
    print("Kết quả:", "OK" if good else "FAIL")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(_selftest())
