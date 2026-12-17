"""Đánh giá Recall@1 / Recall@3 và kiểm tra trích dẫn RAG trên golden set 8 câu (TF6).

Chạy từ thư mục gốc repo:
  python src/eval_retrieval.py            # mặc định: model thật, ghi runs/retrieval-<ngày>.json
  python src/eval_retrieval.py --offline  # chạy offline bằng fake để dev/test (không dùng làm bằng chứng)
"""
from datetime import datetime
import json
from pathlib import Path
import sys

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import llm  # noqa: E402
import rag  # noqa: E402
from fsutil import atomic_write  # noqa: E402

GOLDEN_PATH = SRC_DIR / "data" / "golden_retrieval.json"
RUNS_DIR = ROOT_DIR / "runs"


def run_citation_unit_checks() -> list[dict]:
    """Kiểm chứng hàm verify_citations bằng code với cả ca đạt và ca cố tình sai."""
    sample_hits = [
        {"id": "shipping_policy#0", "text": "Giao tỉnh 3-5 ngày, phí 35.000đ."},
        {"id": "shipping_policy#1", "text": "Miễn phí vận chuyển cho đơn từ 500.000đ."},
    ]
    tests = [
        (
            "hop_le_day_du_trich_dan",
            "Giao hàng về Đà Nẵng mất 3 đến 5 ngày với phí 35.000đ [shipping_policy#0]. "
            "Đơn hàng từ 500.000đ được miễn phí vận chuyển [shipping_policy#1].",
            True,
        ),
        (
            "trich_dan_bia_khong_ton_tai",
            "Giao hàng về Đà Nẵng mất 1 ngày [fake_policy#9].",
            False,
        ),
        (
            "thieu_trich_dan_o_mot_y_chinh",
            "Giao hàng về Đà Nẵng mất 3 đến 5 ngày với phí 35.000đ [shipping_policy#0]. "
            "Đơn hàng từ 500.000đ được miễn phí vận chuyển.",
            False,
        ),
        (
            "khong_co_trich_dan_nao",
            "Phí vận chuyển đi tỉnh là 35.000đ.",
            False,
        ),
        (
            "tu_choi_hop_le_khi_khong_co_thong_tin",
            "Hiện tại tài liệu chính sách của Bông Nhỏ Shop chưa có thông tin về vấn đề này, mình chuyển nhân viên hỗ trợ bạn nhé.",
            True,
        ),
    ]
    out = []
    for name, ans, expected_ok in tests:
        res = rag.verify_citations(ans, sample_hits)
        out.append({
            "test": name,
            "expected_ok": expected_ok,
            "actual_ok": res["ok"],
            "passed": res["ok"] == expected_ok,
            "reason": res["reason"],
        })
    return out


def main():
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    chunks = rag.load_chunks()
    if not chunks:
        raise RuntimeError(f"Không nạp được tài liệu nào từ {rag.POLICIES_DIR}")

    modes = ("bm25", "dense", "hybrid")
    recall_summary: dict[str, dict[str, dict]] = {}
    for k in (1, 3):
        recall_summary[f"recall@{k}"] = {}
        for mode in modes:
            hits_count = 0
            for item in golden:
                top_hits = rag.search(item["question"], top_k=k, mode=mode, chunks=chunks)
                if any(h["id"] == item["gold_chunk"] for h in top_hits):
                    hits_count += 1
            recall_summary[f"recall@{k}"][mode] = {
                "hits": hits_count,
                "total": len(golden),
                "rate": round(hits_count / len(golden), 4),
            }

    # Chạy sinh câu trả lời có trích dẫn trên cả 8 câu bằng model hiện tại (mặc định model thật)
    case_results = []
    citation_ok_count = 0
    for item in golden:
        res = rag.answer_with_citations(item["question"], top_k=3, mode="hybrid", chunks=chunks)
        hit_ids = [h["id"] for h in res["hits"]]
        hit_at_1 = bool(hit_ids and hit_ids[0] == item["gold_chunk"])
        hit_at_3 = item["gold_chunk"] in hit_ids
        if res["citation_check"]["ok"]:
            citation_ok_count += 1
        case_results.append({
            "id": item["id"],
            "question": item["question"],
            "gold_chunk": item["gold_chunk"],
            "retrieved_top3": hit_ids,
            "hit_at_1": hit_at_1,
            "hit_at_3": hit_at_3,
            "answer": res["answer"],
            "citation_check": res["citation_check"],
        })

    unit_checks = run_citation_unit_checks()
    now = datetime.now()
    payload = {
        "feature": "TF6_RAG_citations",
        "timestamp": now.isoformat(timespec="seconds"),
        "backend": llm.mode(),
        "real_calls": llm.STATE["real_calls"],
        "fake_calls": llm.STATE["fake_calls"],
        "dense_method": rag.dense_method_name(),
        "corpus": {
            "num_docs": len({c["doc"] for c in chunks}),
            "num_chunks": len(chunks),
            "docs": sorted({c["doc"] for c in chunks}),
        },
        "golden_size": len(golden),
        "metrics": recall_summary,
        "citation_check_summary": {
            "passed": citation_ok_count,
            "total": len(golden),
            "rate": round(citation_ok_count / len(golden), 4),
        },
        "citation_unit_checks": unit_checks,
        "cases": case_results,
    }

    RUNS_DIR.mkdir(exist_ok=True)
    suffix = "offline" if llm.STATE["fake_calls"] > 0 and llm.STATE["real_calls"] == 0 else now.strftime("%Y%m%d")
    out_path = RUNS_DIR / f"retrieval-{suffix}.json"
    atomic_write(out_path, json.dumps(payload, ensure_ascii=False, indent=2))

    print(f"Backend: {payload['backend']}")
    print(f"Số lần gọi: real={payload['real_calls']}, fake={payload['fake_calls']}")
    print(f"Dense method: {payload['dense_method']}")
    for k in (1, 3):
        row = "  ".join(
            f"{m}={recall_summary[f'recall@{k}'][m]['hits']}/{len(golden)}"
            for m in modes
        )
        print(f"recall@{k}: {row}")
    print(f"Citation check (model thật, kiểm bằng code): {citation_ok_count}/{len(golden)}")
    unit_ok = sum(1 for u in unit_checks if u["passed"])
    print(f"Citation verifier unit checks: {unit_ok}/{len(unit_checks)}")
    print(f"Đã ghi bằng chứng: {out_path}")


if __name__ == "__main__":
    main()
