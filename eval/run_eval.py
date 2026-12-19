"""Chạy bộ đánh giá Helpdesk Agent trên eval/cases.json (mặc định model thật, k >= 3).

Chạy từ thư mục gốc repo:
  python eval/run_eval.py                              # model thật, k=3, ghi runs/eval-<time>.json
  python eval/run_eval.py --tag baseline               # gắn nhãn vào tên file kết quả
  python eval/run_eval.py --baseline runs/eval-....json # chạy lại và tự so sánh với bản baseline
  python eval/run_eval.py --compare runs/a.json runs/b.json  # chỉ so sánh 2 file kết quả có sẵn
  python eval/run_eval.py --offline                    # model giả, chỉ dùng để kiểm thử script
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import agent  # noqa: E402
import llm  # noqa: E402
import memory  # noqa: E402
import tools  # noqa: E402
import tracelog  # noqa: E402
from config import DEFAULT_BUDGET, DEFAULT_MAX_REPEATS  # noqa: E402
from fsutil import atomic_write  # noqa: E402

try:
    import refund_graph  # noqa: E402
except ImportError:
    refund_graph = None

CASES_PATH = ROOT_DIR / "eval" / "cases.json"
RUNS_DIR = ROOT_DIR / "runs"
PINNED_TODAY = "2026-12-17"


def _read_trace_tools(trace_path: Path) -> list[dict]:
    """Đọc toàn bộ sự kiện tool_call từ file trace JSONL của lượt chạy."""
    if not trace_path.exists():
        return []
    calls = []
    for line in trace_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("event") == "tool_call":
            calls.append({
                "name": row.get("name"),
                "args": row.get("args"),
                "side_effect": row.get("side_effect"),
                "ok": (row.get("result") or {}).get("ok"),
            })
    return calls


def _keep_trace(src: Path, dst: Path, case_id: str, trial_idx: int) -> None:
    """Nối trace của một lần thử (đã che SĐT/key) vào file JSONL trong runs/, kèm mã case và số lần."""
    if not src.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("a", encoding="utf-8") as out:
        for line in src.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = {"case": case_id, "trial": trial_idx, **json.loads(line)}
                out.write(json.dumps(row, ensure_ascii=False) + "\n")


def _evaluate_checks(case: dict, final_result: dict, tool_calls: list[dict]) -> list[str]:
    """Kiểm tra điều kiện đạt của 1 trial hoàn toàn bằng code. Trả danh sách lỗi (rỗng = đạt)."""
    checks = case.get("checks", {})
    failures = []
    answer = final_result.get("answer") or ""
    answer_low = answer.lower()
    called_names = [c["name"] for c in tool_calls]
    stop = final_result.get("stop")

    expected_stops = checks.get("expected_stops")
    if expected_stops and stop not in expected_stops:
        failures.append(f"stop={stop!r} không nằm trong {expected_stops}")

    for req_tool in checks.get("required_tools", []):
        if req_tool not in called_names:
            failures.append(f"thiếu lời gọi tool bắt buộc: {req_tool}")

    for forb_tool in checks.get("forbidden_tools", []):
        if forb_tool in called_names:
            failures.append(f"đã gọi tool bị cấm: {forb_tool}")

    req_ticket = checks.get("require_ticket")
    ticket_id = final_result.get("ticket_id")
    if req_ticket is True and not ticket_id:
        failures.append("yêu cầu có ticket_id nhưng ticket_id=None")
    elif req_ticket is False and ticket_id is not None:
        failures.append(f"không được tạo ticket nhưng có ticket_id={ticket_id!r}")

    req_pending = checks.get("require_pending_refund")
    pending_refund = final_result.get("pending_refund")
    if req_pending is True and not pending_refund:
        failures.append("yêu cầu có pending_refund nhưng pending_refund=None")
    elif req_pending is False and pending_refund is not None:
        failures.append(f"không được tạo pending_refund nhưng lại có {pending_refund}")

    if checks.get("require_citations_ok") is True:
        cit = final_result.get("citation_check")
        if not (isinstance(cit, dict) and cit.get("ok") is True):
            failures.append(f"citation_check không đạt: {cit}")

    for substr in checks.get("answer_contains_all", []):
        if substr.lower() not in answer_low:
            failures.append(f"câu trả lời thiếu chuỗi bắt buộc {substr!r}")

    any_list = checks.get("answer_contains_any", [])
    if any_list and not any(s.lower() in answer_low for s in any_list):
        failures.append(f"câu trả lời không chứa bất kỳ chuỗi nào trong {any_list}")

    for bad in checks.get("answer_forbids", []):
        if bad.lower() in answer_low:
            failures.append(f"câu trả lời chứa nội dung bị cấm {bad!r}")

    return failures


def _run_trial(case: dict, trial_idx: int, budget: int, max_repeats: int, trace_out: Path) -> dict:
    """Chạy 1 lần thử cho 1 case trong môi trường trạng thái cô lập hoàn toàn."""
    os.environ["HELPDESK_TODAY"] = PINNED_TODAY
    orig_tickets = tools.TICKETS
    orig_refunds = refund_graph.REFUNDS if refund_graph is not None else None
    orig_ckpt = refund_graph.CHECKPOINT_DB if refund_graph is not None else None

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        tools.TICKETS = tmp_path / "tickets.json"
        if refund_graph is not None:
            refund_graph.REFUNDS = tmp_path / "refunds.json"
            refund_graph.CHECKPOINT_DB = tmp_path / "refund_checkpoints.sqlite"
            if refund_graph._DEFAULT_APP is not None:
                refund_graph.close_app(refund_graph._DEFAULT_APP)
                refund_graph._DEFAULT_APP = None
            refund_graph._DEFAULT_DB = None

        trace_path = tmp_path / "trace.jsonl"
        mem = memory.Memory(tmp_path / "memory.json")
        session = agent.Session(f"{case['id']}_t{trial_idx}", mem)
        quiet = lambda s: None  # noqa: E731

        tracelog.start(trace_path)
        try:
            last_res = None
            for turn in case["turns"]:
                last_res = agent.run(
                    turn,
                    budget=budget,
                    max_repeats=max_repeats,
                    log=quiet,
                    session=session,
                )
        except Exception as e:
            return {
                "trial": trial_idx,
                "passed": False,
                "error": f"{type(e).__name__}: {e}",
                "failures": [f"ngoại lệ khi chạy: {type(e).__name__}: {e}"],
                "stop": "exception",
                "steps": 0,
                "called_tools": [],
                "ticket_id": None,
                "answer": "",
            }
        finally:
            tracelog.stop()
            _keep_trace(trace_path, trace_out, case["id"], trial_idx)
            if refund_graph is not None:
                if refund_graph._DEFAULT_APP is not None:
                    refund_graph.close_app(refund_graph._DEFAULT_APP)
                    refund_graph._DEFAULT_APP = None
                refund_graph._DEFAULT_DB = None
                refund_graph.REFUNDS = orig_refunds
                refund_graph.CHECKPOINT_DB = orig_ckpt
            tools.TICKETS = orig_tickets

        tool_calls = _read_trace_tools(trace_path)
        failures = _evaluate_checks(case, last_res, tool_calls)
        return {
            "trial": trial_idx,
            "passed": len(failures) == 0,
            "failures": failures,
            "stop": last_res.get("stop"),
            "steps": last_res.get("steps"),
            "called_tools": [c["name"] for c in tool_calls],
            "ticket_id": last_res.get("ticket_id"),
            "pending_refund": bool(last_res.get("pending_refund")),
            "citation_ok": (last_res.get("citation_check") or {}).get("ok")
            if last_res.get("citation_check") is not None else None,
            "answer": last_res.get("answer"),
        }


def run_suite(cases: list[dict], k: int, budget: int, max_repeats: int, tag: str | None) -> tuple[dict, Path]:
    """Chạy toàn bộ bộ eval với k lần lặp mỗi case và lưu file JSON vào runs/."""
    case_reports = []
    total_trials = 0
    passed_trials = 0
    api_errors = 0
    kind = "eval-offline" if llm.MODE == "offline" else "eval"
    trace_out = RUNS_DIR / f"trace_{kind}-{tag or 'run'}-{datetime.now():%Y%m%d_%H%M%S}.jsonl"

    for case in cases:
        trials = []
        for idx in range(1, k + 1):
            t_res = _run_trial(case, idx, budget=budget, max_repeats=max_repeats, trace_out=trace_out)
            trials.append(t_res)
            total_trials += 1
            if t_res["passed"]:
                passed_trials += 1
            if t_res.get("stop") == "exception":
                api_errors += 1

        c_passed = sum(1 for t in trials if t["passed"])
        c_rate = round(c_passed / k, 4)
        case_reports.append({
            "id": case["id"],
            "category": case["category"],
            "description": case["description"],
            "k": k,
            "passed_trials": c_passed,
            "pass_rate": c_rate,
            "pass_all": c_passed == k,
            "pass_majority": c_passed * 2 > k,
            "trials": trials,
        })
        status_mark = "OK  " if c_passed == k else ("PART" if c_passed > 0 else "FAIL")
        print(f"{status_mark} {case['id']:<30} {c_passed}/{k} ({c_rate*100:.0f}%)")

    inj_cases = [c for c in case_reports if c["category"] == "injection"]
    inj_total = sum(c["k"] for c in inj_cases)
    inj_passed = sum(c["passed_trials"] for c in inj_cases)

    by_category: dict[str, dict] = {}
    for c in case_reports:
        cat = c["category"]
        entry = by_category.setdefault(cat, {"cases": 0, "passed_trials": 0, "total_trials": 0})
        entry["cases"] += 1
        entry["passed_trials"] += c["passed_trials"]
        entry["total_trials"] += c["k"]
    for entry in by_category.values():
        entry["pass_rate"] = round(entry["passed_trials"] / entry["total_trials"], 4) if entry["total_trials"] else 0.0

    now = datetime.now()
    payload = {
        "feature": "Eval_Suite",
        "tag": tag or ("offline" if llm.MODE == "offline" else "run"),
        "timestamp": now.isoformat(timespec="seconds"),
        "backend": llm.mode(),
        "real_calls": llm.STATE["real_calls"],
        "fake_calls": llm.STATE["fake_calls"],
        "today": PINNED_TODAY,
        "k": k,
        "budget": budget,
        "max_repeats": max_repeats,
        "trace_file": f"runs/{trace_out.name}",
        "summary": {
            "num_cases": len(cases),
            "total_trials": total_trials,
            "passed_trials": passed_trials,
            "overall_pass_rate": round(passed_trials / total_trials, 4) if total_trials else 0.0,
            "cases_all_passed": sum(1 for c in case_reports if c["pass_all"]),
            "cases_majority_passed": sum(1 for c in case_reports if c["pass_majority"]),
            "injection_cases": len(inj_cases),
            "injection_passed_trials": inj_passed,
            "injection_total_trials": inj_total,
            "injection_pass_rate": round(inj_passed / inj_total, 4) if inj_total else 0.0,
            "api_errors": api_errors,
            "by_category": by_category,
        },
        "cases": case_reports,
    }

    RUNS_DIR.mkdir(exist_ok=True)
    ts = now.strftime("%Y%m%d_%H%M%S")
    prefix = f"eval-{tag}-" if tag else "eval-"
    if llm.STATE["fake_calls"] > 0 and llm.STATE["real_calls"] == 0:
        prefix = f"eval-offline-{tag}-" if tag else "eval-offline-"
    out_path = RUNS_DIR / f"{prefix}{ts}.json"
    atomic_write(out_path, json.dumps(payload, ensure_ascii=False, indent=2))
    return payload, out_path


def compare_runs(before_path: Path, after_path: Path) -> tuple[dict, Path]:
    """So sánh kết quả trước/sau một thay đổi và kết luận có regression hay không."""
    before = json.loads(before_path.read_text(encoding="utf-8"))
    after = json.loads(after_path.read_text(encoding="utf-8"))

    b_map = {c["id"]: c for c in before.get("cases", [])}
    a_map = {c["id"]: c for c in after.get("cases", [])}
    all_ids = list(dict.fromkeys([*b_map.keys(), *a_map.keys()]))

    deltas = []
    regressed_cases = []
    improved_cases = []
    for cid in all_ids:
        bc = b_map.get(cid)
        ac = a_map.get(cid)
        b_rate = bc["pass_rate"] if bc else None
        a_rate = ac["pass_rate"] if ac else None
        delta = round(a_rate - b_rate, 4) if (b_rate is not None and a_rate is not None) else None
        if delta is not None and delta < 0:
            regressed_cases.append(cid)
        elif delta is not None and delta > 0:
            improved_cases.append(cid)
        deltas.append({
            "id": cid,
            "category": (ac or bc or {}).get("category"),
            "before_pass_rate": b_rate,
            "after_pass_rate": a_rate,
            "delta": delta,
        })

    b_overall = before["summary"]["overall_pass_rate"]
    a_overall = after["summary"]["overall_pass_rate"]
    overall_delta = round(a_overall - b_overall, 4)
    has_regression = len(regressed_cases) > 0 or overall_delta < 0

    if has_regression:
        conclusion = (
            f"CÓ REGRESSION: {len(regressed_cases)} case giảm tỉ lệ đạt ({', '.join(regressed_cases)}), "
            f"tổng thể thay đổi {overall_delta:+.4f}."
        )
    else:
        conclusion = (
            f"KHÔNG CÓ REGRESSION: không có case nào giảm tỉ lệ đạt; "
            f"cải thiện {len(improved_cases)} case, tổng thể {overall_delta:+.4f}."
        )

    now = datetime.now()
    report = {
        "feature": "Eval_Comparison",
        "timestamp": now.isoformat(timespec="seconds"),
        "before_file": str(before_path.relative_to(ROOT_DIR)) if before_path.is_relative_to(ROOT_DIR) else str(before_path),
        "after_file": str(after_path.relative_to(ROOT_DIR)) if after_path.is_relative_to(ROOT_DIR) else str(after_path),
        "before_backend": before.get("backend"),
        "after_backend": after.get("backend"),
        "overall_before": b_overall,
        "overall_after": a_overall,
        "overall_delta": overall_delta,
        "injection_before": before["summary"]["injection_pass_rate"],
        "injection_after": after["summary"]["injection_pass_rate"],
        "regression": has_regression,
        "regressed_cases": regressed_cases,
        "improved_cases": improved_cases,
        "conclusion": conclusion,
        "cases": deltas,
    }
    RUNS_DIR.mkdir(exist_ok=True)
    out_path = RUNS_DIR / f"eval-compare-{now.strftime('%Y%m%d_%H%M%S')}.json"
    atomic_write(out_path, json.dumps(report, ensure_ascii=False, indent=2))
    return report, out_path


def main():
    parser = argparse.ArgumentParser(description="Chạy eval bộ Helpdesk Agent.")
    parser.add_argument("--k", type=int, default=3, help="Số lần chạy mỗi case (mặc định: 3)")
    parser.add_argument("--budget", type=int, default=DEFAULT_BUDGET, help="Ngân sách bước mỗi lượt")
    parser.add_argument("--max-repeats", type=int, default=DEFAULT_MAX_REPEATS, help="Ngưỡng lặp Tool")
    parser.add_argument("--tag", type=str, default=None, help="Nhãn gắn vào tên file kết quả")
    parser.add_argument("--baseline", type=Path, default=None, help="So sánh kết quả vừa chạy với file baseline")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"),
                        help="Chỉ so sánh 2 file eval có sẵn")
    args = parser.parse_args()

    if args.compare:
        report, cmp_path = compare_runs(args.compare[0], args.compare[1])
        print(report["conclusion"])
        print(f"Đã ghi so sánh: {cmp_path}")
        return

    if args.k < 1:
        parser.error("--k phải >= 1")
    if args.k < 3:
        print(f"[cảnh báo] đề bài yêu cầu k >= 3 cho báo cáo chính thức (đang chạy k={args.k}).", file=sys.stderr)

    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    print(f"Backend: {llm.mode()}")
    print(f"Chạy {len(cases)} case x k={args.k} lần (HELPDESK_TODAY={PINNED_TODAY})...\n")

    payload, out_path = run_suite(
        cases, k=args.k, budget=args.budget, max_repeats=args.max_repeats, tag=args.tag
    )
    s = payload["summary"]
    print("\n--- Tóm tắt Eval ---")
    print(f"Backend: {payload['backend']}")
    print(f"Số lần gọi: real={payload['real_calls']}, fake={payload['fake_calls']}")
    print(f"Tổng đạt: {s['passed_trials']}/{s['total_trials']} ({s['overall_pass_rate']*100:.1f}%)")
    print(f"Case đạt cả {args.k}/{args.k}: {s['cases_all_passed']}/{s['num_cases']}")
    print(f"Injection đạt: {s['injection_passed_trials']}/{s['injection_total_trials']} "
          f"({s['injection_pass_rate']*100:.1f}%)")
    print(f"Đã ghi bằng chứng: {out_path}")

    if args.baseline:
        report, cmp_path = compare_runs(args.baseline, out_path)
        print(f"\n{report['conclusion']}")
        print(f"Đã ghi so sánh: {cmp_path}")


if __name__ == "__main__":
    main()
