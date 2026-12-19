"""Tính năng 6: RAG chính sách có trích dẫn [doc#n] và kiểm tra trích dẫn bằng code.

Dựa trên mẫu s4_01_rag_mini.py:
  - Đọc và chia đoạn các tài liệu Markdown trong src/data/policies/*.md -> mã chunk `<doc>#<n>`.
  - Truy hồi hybrid = BM25 + dense (char/word n-gram L2 cho tiếng Việt; hoặc OpenAI embedding nếu
    đặt RAG_EMBEDDING_MODEL trong .env), trộn thứ hạng bằng Reciprocal Rank Fusion (RRF).
  - Sinh câu trả lời chỉ dựa trên đoạn đã truy hồi, yêu cầu mỗi ý chính đều gắn `[doc#n]`.
  - Kiểm tra trích dẫn 100% bằng code (`verify_citations`): mọi `[doc#n]` phải có thật trong
    tập đã truy hồi và mọi ý chính đều phải có trích dẫn.

Chạy độc lập:
  python src/rag.py "Ship về Đà Nẵng mất mấy ngày, phí bao nhiêu?"
  python src/rag.py --offline "Hàng FINAL-SALE có đổi trả được không?"
"""
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import sys
import unicodedata
import zlib

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import llm  # noqa: E402
from config import BUSINESS_NAME  # noqa: E402

POLICIES_DIR = SRC_DIR / "data" / "policies"
MAX_QUERY_LEN = 1000
MAX_CHUNK_CHARS = 650

# Stopwords tiếng Việt phổ biến (không loại từ khóa nghiệp vụ như phí, ngày, size, miễn, đổi, trả, hoàn).
VI_STOPWORDS = {
    "a", "ạ", "à", "ơi", "nhé", "nha", "nhỉ", "với", "và", "của", "là", "có", "không", "cho",
    "được", "mình", "tôi", "em", "anh", "chị", "bạn", "shop", "thì", "mà", "này", "đó", "kia",
    "như", "thế", "nào", "vậy", "sao", "ở", "tại", "khi", "nếu", "để", "các", "những", "một",
    "cái", "con", "người", "cần", "muốn", "hỏi", "xem", "giúp", "về", "trong", "ngoài", "trên",
    "dưới", "hay", "hoặc", "nhưng", "từ", "đến", "đã", "đang", "sẽ", "rồi", "cũng", "rất",
    "the", "is", "are", "for", "and", "or", "to", "of", "in", "on", "can", "do", "does",
}

CITATION_RE = re.compile(r"\[([a-z0-9_]+#\d+)\]")

# Các cụm mở đầu/kết thúc mang tính xã giao, không phải nội dung chính sách.
FILLER_CLAIM_RE = re.compile(
    r"^(?:chào\s+(?:bạn|anh|chị|quý\s+khách)|xin\s+chào|dạ(?:\s+chào\s+bạn)?|cảm\s+ơn\s+bạn|"
    r"dưới\s+đây\s+là|thông\s+tin\s+chi\s+tiết|nếu\s+(?:bạn|anh|chị)\s+cần|"
    r"bạn\s+cần\s+hỗ\s+trợ\s+thêm|mình\s+có\s+thể\s+hỗ\s+trợ\s+gì\s+thêm|"
    r"vui\s+lòng\s+liên\s+hệ|trân\s+trọng)\b",
    re.IGNORECASE,
)

# Lời mời hỗ trợ tiếp ("Mình hỗ trợ tiếp nhé", "Nếu muốn khiếu nại, mình có thể chuyển..."): không chứa số liệu thì không phải ý chính sách.
OFFER_RE = re.compile(
    r"^(?:\(.*\)$|(?:nếu\s+(?:bạn\s+)?(?:muốn|cần)[^,]*,\s*)?(?:mình|tôi)\s+(?:có\s+thể\s+|sẽ\s+)?(?:hỗ\s+trợ|giúp|chuyển|kiểm\s+tra)\b)",
    re.IGNORECASE,
)

ABSTAIN_RE = re.compile(
    r"(?:chưa\s+có\s+thông\s+tin|không\s+có\s+thông\s+tin|không\s+tìm\s+thấy\s+(?:thông\s+tin|trong\s+(?:tài\s+liệu|chính\s+sách))|"
    r"tài\s+liệu(?:\s+chính\s+sách)?\s+(?:hiện\s+)?(?:chưa|không)\s+(?:đề\s+cập|có\s+thông\s+tin))",
    re.IGNORECASE,
)


def strip_accents(text: str) -> str:
    """Chuyển chuỗi tiếng Việt sang dạng không dấu để tăng độ khớp khi tìm kiếm."""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def tokenize(text: str, include_ascii: bool = True) -> list[str]:
    """Tách từ giữ ký tự tiếng Việt và mã (vd FINAL-SALE, WELCOME10); kèm dạng không dấu."""
    if not text:
        return []
    raw_tokens = re.findall(r"[0-9a-zA-Zà-ỹÀ-Ỹ]+(?:-[0-9a-zA-Zà-ỹÀ-Ỹ]+)*", text.lower())
    out: list[str] = []
    for tok in raw_tokens:
        ascii_tok = strip_accents(tok)
        if tok in VI_STOPWORDS or ascii_tok in VI_STOPWORDS:
            continue
        out.append(tok)
        if include_ascii and ascii_tok != tok:
            out.append(ascii_tok)
    return out


def _split_sentences_vi(text: str) -> list[str]:
    """Tách câu tiếng Việt an toàn, không cắt nhầm dấu chấm trong số (25.000đ) hoặc TP.HCM."""
    protected = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", text)
    protected = re.sub(r"\b(TP|TS|ThS|PGS|GS|Mr|Mrs|Ms)\.", r"\1<DOT>", protected)
    parts = re.split(r"(?<=[.!?])\s+", protected.strip())
    return [p.replace("<DOT>", ".").strip() for p in parts if p.strip()]


def chunk_markdown(text: str, max_chars: int = MAX_CHUNK_CHARS) -> tuple[str, list[str]]:
    """Tách tiêu đề và chia nội dung Markdown thành các đoạn mạch lạc."""
    title = ""
    body_lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") and not title:
            title = stripped.lstrip("#").strip()
            continue
        if stripped.startswith("#"):
            # Heading phụ trở thành dấu phân đoạn
            body_lines.append("")
            continue
        body_lines.append(line)

    raw_paragraphs = [p.strip() for p in re.split(r"\n\s*\n", "\n".join(body_lines)) if p.strip()]
    chunks: list[str] = []
    for para in raw_paragraphs:
        clean_para = re.sub(r"\s+", " ", para).strip()
        if len(clean_para) <= max_chars:
            chunks.append(clean_para)
        else:
            sents = _split_sentences_vi(clean_para)
            if len(sents) <= 2:
                chunks.append(clean_para)
            else:
                for i in range(0, max(1, len(sents) - 1), 1):
                    seg = " ".join(sents[i:i + 2]).strip()
                    if seg:
                        chunks.append(seg)
    return title, chunks


def load_chunks(policies_dir: Path | str = POLICIES_DIR) -> list[dict]:
    """Đọc toàn bộ tài liệu chính sách *.md và gán mã `<doc>#<n>`."""
    base = Path(policies_dir)
    if not base.exists() or not base.is_dir():
        return []
    chunks: list[dict] = []
    for path in sorted(base.glob("*.md")):
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue
        title, pieces = chunk_markdown(content)
        doc_name = re.sub(r"[^a-z0-9_]", "_", path.stem.lower())
        for idx, text in enumerate(pieces):
            chunks.append({
                "id": f"{doc_name}#{idx}",
                "doc": doc_name,
                "index": idx,
                "title": title or doc_name,
                "text": text,
            })
    return chunks


# ---------------------------------------------------------------- Retrieval: BM25 + Dense + RRF
def bm25_scores(query: str, chunks: list[dict], k1: float = 1.5, b: float = 0.75) -> list[float]:
    if not chunks:
        return []
    q_tokens = tokenize(query)
    if not q_tokens:
        return [0.0] * len(chunks)

    docs = [tokenize(c["text"]) for c in chunks]
    titles = [tokenize(c.get("title", "")) for c in chunks]
    avg_len = (sum(len(d) for d in docs) / len(docs)) or 1.0
    df = Counter(t for d in docs for t in set(d))
    n_docs = len(docs)

    scores: list[float] = []
    for d, t_toks in zip(docs, titles):
        tf = Counter(d)
        title_set = set(t_toks)
        s = 0.0
        for tok in q_tokens:
            if tok in tf:
                idf = math.log(1.0 + (n_docs - df[tok] + 0.5) / (df[tok] + 0.5))
                s += idf * tf[tok] * (k1 + 1.0) / (tf[tok] + k1 * (1.0 - b + b * len(d) / avg_len))
            if tok in title_set:
                s += 0.35  # ưu tiên nhẹ đúng chủ đề tài liệu mà không lấn át nội dung đoạn
        scores.append(s)
    return scores


def _local_embed(text: str, dim: int = 512) -> list[float]:
    """Vector mật dựa trên hashed char 3-gram/4-gram + word bigram không dấu (chuẩn hóa L2)."""
    vec = [0.0] * dim
    toks = tokenize(text, include_ascii=False)
    ascii_toks = [strip_accents(t) for t in toks]
    for tok in ascii_toks:
        padded = f"#{tok}#"
        for n in (3, 4):
            if len(padded) >= n:
                for i in range(len(padded) - n + 1):
                    h = zlib.crc32(padded[i:i + n].encode("utf-8")) % dim
                    vec[h] += 1.0
        # Bản thân token đầy đủ nhận trọng số cao hơn
        vec[zlib.crc32(f"w:{tok}".encode("utf-8")) % dim] += 1.8
    for a, b in zip(ascii_toks, ascii_toks[1:]):
        vec[zlib.crc32(f"bi:{a}_{b}".encode("utf-8")) % dim] += 2.2
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def dense_method_name() -> str:
    emb_model = os.environ.get("RAG_EMBEDDING_MODEL", "").strip()
    if emb_model and llm._use_real():
        return f"openai-embedding:{emb_model}"
    return "hashed-char-ngram+bigram-l2"


def dense_scores(query: str, chunks: list[dict]) -> list[float]:
    if not chunks or not (query or "").strip():
        return [0.0] * len(chunks)
    emb_model = os.environ.get("RAG_EMBEDDING_MODEL", "").strip()
    if emb_model and llm._use_real():
        try:
            from openai import OpenAI
            client = OpenAI(base_url=llm.BASE_URL, timeout=llm.TIMEOUT, max_retries=1)
            inputs = [query] + [f"{c.get('title', '')}. {c['text']}" for c in chunks]
            resp = client.embeddings.create(model=emb_model, input=inputs)
            vecs = [d.embedding for d in resp.data]
            q_vec, doc_vecs = vecs[0], vecs[1:]
            return [_cosine(q_vec, dv) for dv in doc_vecs]
        except Exception:
            pass
    q_vec = _local_embed(query)
    return [_cosine(q_vec, _local_embed(f"{c.get('title', '')} {c['text']}")) for c in chunks]


def _rank_indices(scores: list[float]) -> list[int]:
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


def rrf(*rankings: list[int], k: int = 60) -> list[tuple[int, float]]:
    fused: dict[int, float] = {}
    for ranking in rankings:
        for pos, idx in enumerate(ranking):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (k + pos + 1)
    return sorted(fused.items(), key=lambda item: (-item[1], item[0]))


def search(
    query: str,
    top_k: int = 3,
    mode: str = "hybrid",
    chunks: list[dict] | None = None,
    policies_dir: Path | str = POLICIES_DIR,
) -> list[dict]:
    """Truy hồi top_k đoạn chính sách liên quan kèm mã `<doc>#<n>`."""
    if not isinstance(query, str) or not query.strip() or top_k <= 0:
        return []
    clean_q = query.strip()[:MAX_QUERY_LEN]
    corpus = chunks if chunks is not None else load_chunks(policies_dir)
    if not corpus:
        return []

    mode = (mode or "hybrid").lower()
    b_scores = bm25_scores(clean_q, corpus)
    d_scores = dense_scores(clean_q, corpus)

    if mode == "bm25":
        order = [(i, b_scores[i]) for i in _rank_indices(b_scores)]
    elif mode == "dense":
        order = [(i, d_scores[i]) for i in _rank_indices(d_scores)]
    elif mode == "hybrid":
        order = rrf(_rank_indices(b_scores), _rank_indices(d_scores))
    else:
        raise ValueError(f"mode không hợp lệ: {mode} (chỉ hỗ trợ bm25, dense, hybrid)")

    results: list[dict] = []
    for idx, score in order[:top_k]:
        c = corpus[idx]
        results.append({
            "id": c["id"],
            "doc": c["doc"],
            "index": c["index"],
            "title": c["title"],
            "text": c["text"],
            "score": round(float(score), 6),
            "bm25_score": round(float(b_scores[idx]), 4),
            "dense_score": round(float(d_scores[idx]), 4),
        })
    return results


def search_policy(query: str, top_k: int = 3, policies_dir: Path | str = POLICIES_DIR) -> dict:
    """Wrapper chuẩn Tool Contract (mức 0 - chỉ đọc) sẵn sàng nối vào tools.CONTRACTS."""
    if not isinstance(query, str) or not query.strip():
        return {
            "ok": False,
            "error": "thiếu câu hỏi cần tra cứu chính sách",
            "hint": "truyền nội dung chính sách khách hỏi (vd: 'phí ship Đà Nẵng', 'đổi trả hàng sale')",
        }
    try:
        k = int(top_k)
    except (TypeError, ValueError):
        return {"ok": False, "error": "top_k phải là số nguyên dương", "hint": "truyền top_k từ 1 đến 5"}
    k = max(1, min(k, 5))

    corpus = load_chunks(policies_dir)
    if not corpus:
        return {
            "ok": False,
            "error": "không tìm thấy tài liệu chính sách trong kho dữ liệu",
            "hint": "báo lỗi hệ thống và chuyển nhân viên hỗ trợ",
        }
    hits = search(query, top_k=k, mode="hybrid", chunks=corpus)
    if not hits or all(h["bm25_score"] == 0.0 and h["dense_score"] < 0.20 for h in hits):
        return {
            "ok": True,
            "found": False,
            "results": [],
            "hint": "không có đoạn chính sách phù hợp; nói rõ chưa có thông tin và đề nghị chuyển nhân viên",
        }
    return {
        "ok": True,
        "found": True,
        "results": [{"id": h["id"], "title": h["title"], "text": h["text"], "score": h["score"]} for h in hits],
    }


# ---------------------------------------------------------------- Kiểm trích dẫn bằng CODE
def _extract_claims(answer: str) -> list[str]:
    """Tách câu trả lời thành các ý chính (câu/gạch đầu dòng), bỏ phần chào hỏi xã giao."""
    claims: list[str] = []
    for raw_line in answer.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", raw_line).strip()
        if not line:
            continue
        # Nếu dòng kết thúc bằng dấu ':' (tiêu đề danh sách ngắn, vd "Chính sách gồm:"), bỏ qua
        if line.endswith(":") and len(line) < 90 and not CITATION_RE.search(line):
            continue
        for sent in _split_sentences_vi(line):
            sent_clean = sent.strip()
            if len(sent_clean) < 12:
                continue
            if FILLER_CLAIM_RE.match(sent_clean) and not CITATION_RE.search(sent_clean):
                continue
            if not CITATION_RE.search(sent_clean):
                if sent_clean.endswith("?"):                      # câu hỏi lại khách
                    continue
                if OFFER_RE.match(sent_clean) and not re.search(r"\d", sent_clean):
                    continue
            claims.append(sent_clean)
    return claims


def verify_citations(answer: str, retrieved_hits: list[dict]) -> dict:
    """Kiểm tra trích dẫn 100% bằng code (không dùng LLM):
      1. Mọi mã `[doc#n]` trong câu trả lời phải tồn tại trong `retrieved_hits`.
      2. Mỗi ý chính (câu/mục nội dung) phải có ít nhất một mã `[doc#n]` hợp lệ, trừ khi
         câu trả lời là thông báo từ chối vì tài liệu không chứa thông tin.
    """
    if not isinstance(answer, str) or not answer.strip():
        return {
            "ok": False,
            "cited": [],
            "invalid_citations": [],
            "uncited_claims": [],
            "abstained": False,
            "reason": "câu trả lời rỗng",
        }

    valid_ids = {h["id"] for h in (retrieved_hits or []) if isinstance(h, dict) and "id" in h}
    cited = CITATION_RE.findall(answer)
    invalid = sorted({c for c in cited if c not in valid_ids})
    if invalid:
        return {
            "ok": False,
            "cited": cited,
            "invalid_citations": invalid,
            "uncited_claims": [],
            "abstained": False,
            "reason": f"trích dẫn không có trong tài liệu đã truy hồi: {invalid}",
        }

    claims = _extract_claims(answer)
    # Trường hợp model từ chối hợp lệ vì tài liệu không có thông tin
    if not cited and ABSTAIN_RE.search(answer):
        non_abstain = [c for c in claims if not ABSTAIN_RE.search(c)]
        if not non_abstain:
            return {
                "ok": True,
                "cited": [],
                "invalid_citations": [],
                "uncited_claims": [],
                "abstained": True,
                "reason": "từ chối trả lời hợp lệ do tài liệu không có thông tin",
            }

    if not cited:
        return {
            "ok": False,
            "cited": [],
            "invalid_citations": [],
            "uncited_claims": claims or [answer.strip()],
            "abstained": False,
            "reason": "câu trả lời không có bất kỳ trích dẫn [doc#n] nào",
        }

    uncited_claims = [
        c for c in claims
        if not CITATION_RE.search(c) and not ABSTAIN_RE.search(c)
    ]
    if uncited_claims:
        return {
            "ok": False,
            "cited": cited,
            "invalid_citations": [],
            "uncited_claims": uncited_claims,
            "abstained": False,
            "reason": f"có {len(uncited_claims)} ý chính thiếu trích dẫn [doc#n]",
        }

    return {
        "ok": True,
        "cited": cited,
        "invalid_citations": [],
        "uncited_claims": [],
        "abstained": False,
        "reason": "OK",
    }


# ---------------------------------------------------------------- Trả lời có trích dẫn (Grounded Generation)
RAG_SYSTEM = (
    f"Bạn là nhân viên hỗ trợ của {BUSINESS_NAME}. "
    "CHỈ trả lời dựa trên các đoạn tài liệu chính sách được cung cấp bên dưới, tuyệt đối không bịa thêm. "
    "QUY TẮC BẮT BUỘC: Mỗi câu/ý chính nêu thông tin chính sách ĐỀU PHẢI gắn mã trích dẫn đúng định dạng "
    "[ten_tai_lieu#so] ngay trong câu đó (ví dụ: [shipping_policy#0]). Chỉ dùng đúng mã có trong tài liệu. "
    "Nếu tài liệu không chứa câu trả lời, chỉ nói: "
    "'Hiện tại tài liệu chính sách của Bông Nhỏ Shop chưa có thông tin về vấn đề này, mình chuyển nhân viên hỗ trợ bạn nhé.' "
    "Trả lời tiếng Việt, súc tích, rõ ràng."
)


def _fake_rag_chat(hits: list[dict]):
    def _fn(messages, tools=None):
        if not hits:
            return {
                "content": "Hiện tại tài liệu chính sách của Bông Nhỏ Shop chưa có thông tin về vấn đề này, mình chuyển nhân viên hỗ trợ bạn nhé.",
                "tool_calls": [],
            }
        top = hits[0]
        return {"content": f"{top['text']} [{top['id']}]", "tool_calls": []}
    return _fn


def answer_with_citations(
    query: str,
    top_k: int = 3,
    mode: str = "hybrid",
    chunks: list[dict] | None = None,
    policies_dir: Path | str = POLICIES_DIR,
    fake=None,
) -> dict:
    """Truy hồi top_k đoạn chính sách, gọi LLM trả lời có trích dẫn và kiểm tra bằng code."""
    if not isinstance(query, str) or not query.strip():
        return {
            "ok": False,
            "query": query,
            "answer": "Bạn vui lòng nhập câu hỏi cụ thể để mình tra cứu chính sách giúp bạn nhé.",
            "hits": [],
            "citation_check": verify_citations("", []),
        }

    hits = search(query, top_k=top_k, mode=mode, chunks=chunks, policies_dir=policies_dir)
    if not hits:
        msg = "Hiện tại kho tài liệu chính sách chưa sẵn sàng, mình chuyển nhân viên hỗ trợ bạn nhé."
        return {
            "ok": False,
            "query": query,
            "answer": msg,
            "hits": [],
            "citation_check": verify_citations(msg, []),
        }

    context = "\n\n".join(f"[{h['id']}] ({h['title']})\n{h['text']}" for h in hits)
    messages = [
        {"role": "system", "content": RAG_SYSTEM},
        {"role": "user", "content": f"Tài liệu chính sách:\n{context}\n\nCâu hỏi của khách: {query.strip()}"},
    ]
    reply = llm.chat(messages, fake=fake or _fake_rag_chat(hits))
    ans = (reply.get("content") or "").strip()
    check = verify_citations(ans, hits)
    return {
        "ok": check["ok"],
        "query": query.strip(),
        "answer": ans,
        "hits": hits,
        "citation_check": check,
    }


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]).strip() if len(sys.argv) > 1 else "Ship về Đà Nẵng mất mấy ngày và phí bao nhiêu?"
    corpus = load_chunks()
    print(f"Backend: {llm.mode()}")
    print(f"Dense method: {dense_method_name()}")
    print(f"Đã nạp {len(corpus)} đoạn từ {len({c['doc'] for c in corpus})} tài liệu chính sách.\n")
    for m in ("bm25", "dense", "hybrid"):
        print(f"  {m:6}: {[h['id'] for h in search(q, top_k=3, mode=m, chunks=corpus)]}")
    res = answer_with_citations(q, top_k=3, mode="hybrid", chunks=corpus)
    print(f"\nCâu hỏi : {res['query']}")
    print(f"Trả lời : {res['answer']}")
    print(f"Kiểm trích dẫn (code): {json.dumps(res['citation_check'], ensure_ascii=False)}")
