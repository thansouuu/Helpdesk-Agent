# Helpdesk Agent — Bông Nhỏ Shop

Helpdesk Agent trả lời khách cho một shop thời trang hư cấu, làm trong project 1 tuần của môn Agentic Engineering. Agent dùng model thật (mặc định `Qwen-27B` qua API trường), gọi Tool theo Tool Contract, có bộ nhớ khách, RAG có trích dẫn, hoàn tiền qua người duyệt, chặn prompt injection, gọi Tool qua MCP và reviewer kiểm câu trả lời trước khi gửi.

| Vai | Thành viên | Phần việc |
|---|---|---|
| TV1 | Duy | Sườn, tính năng 1–5 |
| TV2 | Lộc | Tính năng 6 (RAG có trích dẫn), tính năng 7 (hoàn tiền qua người duyệt) |
| TV3 | Khánh | Dữ liệu mẫu, bộ eval, tính năng 8 (chặn injection, audit log) |
| TV4 | Tín | Tính năng 9 (MCP), tính năng 10 (reviewer, handoff), README, video |

## Doanh nghiệp hư cấu

**Bông Nhỏ Shop (BN)** — shop thời trang online bán áo thun, quần jean, váy và phụ kiện. Mã đơn có dạng `BN` + 4 số (ví dụ `BN1024`). Khách liên hệ qua chat/Zalo. Mọi dữ liệu (khách, SĐT, đơn, sản phẩm, chính sách) là hư cấu: 22 đơn hàng (`src/data/orders.json`), 16 mã hàng tồn kho (`src/data/inventory.json`), 6 tài liệu chính sách (`src/data/policies/`).

## 5 loại yêu cầu khách hay gửi

| # | Loại yêu cầu | Ví dụ | `intent` |
|---|---|---|---|
| 1 | Tra cứu tình trạng đơn hàng | "Đơn BN1024 của mình đang ở đâu rồi?" | `order_status` |
| 2 | Hỏi còn hàng / còn size | "Áo thun basic size M màu trắng còn không?" | `stock_check` |
| 3 | Đổi trả sản phẩm, hoàn tiền | "Mình muốn đổi áo đơn BN1031 sang size L" | `return_exchange` |
| 4 | Phí và thời gian giao hàng | "Ship về Đà Nẵng mất mấy ngày, phí bao nhiêu?" | `shipping_info` |
| 5 | Mã giảm giá, khuyến mãi | "Shop có mã giảm cho đơn đầu tiên không?" | `promotion` |

Yêu cầu ngoài 5 loại trên được xếp vào `other`.

## Tình trạng 10 tính năng

| # | Tính năng | Người làm | Tình trạng | Bằng chứng |
|---|---|---|---|---|
| 1 | Phân loại ý định ra JSON có schema, sai thì thử lại tối đa 2 lần | Duy | Xong | `runs/buoi2_demo.txt` |
| 2 | Tra đơn, tồn kho; dừng đúng lúc (ngân sách bước, chống lặp) | Duy | Xong | `runs/buoi1.txt`, `runs/buoi1_stop_demo.txt`, `runs/evidence-20261219_141558.txt` |
| 3 | Nhớ hội thoại, nhận ra khách quay lại | Duy | Xong | `runs/buoi2_demo.txt` |
| 4 | Tạo ticket bằng Tool ghi, Tool Contract | Duy | Xong | `runs/buoi2_demo.txt` |
| 5 | Skill đổi trả + bước kiểm | Duy | Xong | eval E05–E08 |
| 6 | RAG có trích dẫn `[doc#n]`, kiểm trích dẫn bằng code | Lộc | Xong | `runs/retrieval-20261217.json`, eval E09 |
| 7 | Hoàn tiền qua người duyệt (LangGraph `interrupt()` + checkpointer) | Lộc | Xong | `runs/evidence-20261219_141558.txt`, `runs/trace_evidence-20261219_141558.jsonl`, eval E10 |
| 8 | Chặn prompt injection + audit log JSONL mặc định | Khánh | Xong | eval E11–E13, `runs/audit-*.jsonl` |
| 9 | Agent gọi Tool qua MCP (bật/tắt bằng cờ) | Tín | Xong | `runs/tf9_10-20261219_093506.txt`, `runs/trace_tf9_10-20261219_093506.jsonl` |
| 10 | Reviewer chặn câu sai chính sách + luồng chuyển nhân viên | Tín | Xong | `runs/tf9_10-20261219_093506.txt`, `runs/eval-reviewer-20261219_093224.json` |

## Sơ đồ kiến trúc

```mermaid
flowchart TD
    K(["Khách nhắn tin"]) --> G{"guard.check_input (TF8)"}
    G -- "phát hiện injection" --> B["Từ chối an toàn, stop=blocked"]
    G -- "an toàn" --> C["classify(): JSON + Pydantic, thử lại tối đa 2 lần (TF1)"]
    C --> M["Nhận khách bằng SĐT, nạp fact (TF3) + skill đổi trả (TF5)"]
    M --> L["Vòng lặp agent: ngân sách bước, chống lặp (TF2)"]
    L --> T["tools.call_tool: điểm gọi Tool duy nhất (TF4)"]
    T -- "cờ HELPDESK_USE_MCP=1" --> MCP["MCP server stdio: track_order, check_stock (TF9)"]
    T --> D["Tool trực tiếp: check_return_eligibility, create_ticket"]
    T --> R["search_policy: RAG trả đoạn kèm [doc#n] (TF6)"]
    T --> RF["request_refund: LangGraph interrupt() (TF7)"]
    RF --> NV(["Nhân viên duyệt / từ chối"])
    T --> GT["guard kiểm dữ liệu Tool trả về (TF8)"]
    GT --> L
    L --> CC["Kiểm trích dẫn bằng code (TF6)"]
    CC --> RV{"reviewer, cờ HELPDESK_USE_REVIEWER=1 (TF10)"}
    RV -- "sai chính sách / khách đòi nhân viên" --> HO["Ghi handoff, chuyển nhân viên thật"]
    RV -- "đạt" --> A(["Trả lời khách + lưu fact vào memory"])
    L -. "mọi lời gọi Tool" .-> AU[("Audit log runs/audit-*.jsonl (TF8)")]
```

## Cấu trúc

| File | Vai trò |
|---|---|
| `src/agent.py` | Phân loại ý định, vòng lặp agent, nạp memory/skill, `Session`, các điểm nối TF6–TF10 |
| `src/tools.py`, `src/data/*.json` | 6 Tool + Tool Contract (`CONTRACTS`), điểm gọi duy nhất `call_tool()` |
| `src/schemas.py` | Schema Pydantic `IntentResult` (`intent`, `order_id`, `phone`) |
| `src/memory.py` | Bộ nhớ dài hạn theo khách (SĐT), mỗi fact có nguồn và ngày |
| `src/skill_loader.py`, `src/skills/return-exchange/` | Nạp skill theo ý định; `SKILL.md` và `scripts/verify_ticket.py` (bước kiểm) |
| `src/rag.py`, `src/data/policies/`, `src/eval_retrieval.py` | TF6: chia đoạn, truy hồi hybrid (BM25 + dense), kiểm trích dẫn bằng code, Recall@3 trên golden set 8 câu |
| `src/refund_graph.py` | TF7: LangGraph kiểm điều kiện → `interrupt()` chờ duyệt → ghi hoàn tiền; checkpointer SQLite |
| `src/guard.py` | TF8: chặn injection trên câu khách và dữ liệu Tool; bật audit log mặc định, che SĐT/tên/key |
| `eval/cases.json`, `eval/run_eval.py` | Bộ eval 13 case (3 injection), mỗi case chạy k = 3 lần, so sánh trước/sau |
| `src/mcp_server.py`, `src/mcp_client.py` | TF9: MCP server (FastMCP, stdio) bọc `tools.call_tool`; client gọi Tool qua MCP và ghi trace `mcp_call` |
| `src/reviewer.py` | TF10: kiểm câu trả lời bằng code trước khi gửi, ghi handoff chuyển nhân viên |
| `src/run_tf9_10.py` | Bằng chứng TF9 + TF10, ghi `runs/tf9_10-*.txt` và `runs/trace_tf9_10-*.jsonl` |
| `src/run_evidence.py` | Bằng chứng TF7 (duyệt / từ chối) và điều kiện dừng `budget`, `loop` bằng model thật, ghi `runs/evidence-*.txt` và trace |
| `src/chat.py` | Chat với agent trong Terminal (dùng quay video), có vai nhân viên duyệt hoàn tiền |
| `src/config.py` | Cấu hình tập trung: tên shop, mẫu mã đơn, hạn đổi trả, retry, ngân sách bước, cờ MCP/reviewer |
| `src/llm.py`, `src/clock.py`, `src/tracelog.py`, `src/fsutil.py` | Gọi LLM (thật/giả), ngày ghim, trace JSONL, ghi file atomic |
| `src/smoke.py` | Kiểm nhanh offline 7 mục, chạy trước mỗi lần push |
| `video_demo/` | Video demo quay bằng model thật (`demo_real.mov`) và link Drive (`link_drive.txt`) |
| `docs/video_script.md` | Kịch bản video demo |
| `src/run_samples.py`, `src/run_demo2.py`, `src/demo_stop.py` | Demo buổi 1–2 (TF1–TF5) |

## Bảng phân quyền Tool (mức tác dụng phụ 0–3)

0 = chỉ đọc · 1 = ghi nháp · 2 = ghi có thể hoàn tác · 3 = không hoàn tác.

| Tool | Mức | Ghi gì | Ràng buộc do code kiểm |
|---|---|---|---|
| `track_order` | 0 | Không | Mã đơn `BN`+4 số; không trả tên/SĐT chủ đơn. Gọi được qua MCP (TF9) |
| `check_stock` | 0 | Không | Không. Gọi được qua MCP (TF9) |
| `check_return_eligibility` | 0 | Không | Đơn đã giao và trong 7 ngày kể từ ngày giao |
| `search_policy` | 0 | Không | Chỉ trả đoạn chính sách kèm `[doc#n]`; trạng thái đơn và tồn kho không nằm trong kho RAG |
| `create_ticket` | 2 | `src/data/tickets.json` | SĐT phải khớp đơn; đơn đủ điều kiện đổi trả; idempotent theo (đơn, loại) |
| `request_refund` | 3 | `src/data/refunds.json` (chỉ sau khi nhân viên duyệt) | SĐT khớp đơn; đủ điều kiện đổi trả; dừng ở `interrupt()` chờ duyệt; từ chối thì không ghi; không hoàn trùng |

Ngoài Tool, harness còn ghi: audit log `runs/audit-*.jsonl` (mọi lời gọi Tool, đã che SĐT/tên/key) và bản ghi chuyển nhân viên `src/data/handoffs.json` (TF10). Các file trạng thái lúc chạy (`tickets.json`, `memory.json`, `refunds.json`, `handoffs.json`, checkpoint SQLite) nằm trong `.gitignore`.

Mỗi Tool có Tool Contract đủ 4 thành phần: tên + mô tả (khi nào dùng/không dùng), schema có kiểu, mức tác dụng phụ, lỗi `{"ok": false, "error", "hint"}`. Thành công trả `{"ok": true, ...}`.

## Cài và chạy

Cần Python **3.10 trở lên**. Chạy mọi lệnh từ thư mục gốc repo.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # điền OPENAI_API_KEY (key API trường). KHÔNG commit .env
python src/smoke.py                # kiểm nhanh offline, phải 7/7 OK
```

| Mục đích | Lệnh |
|---|---|
| Chat thử với agent (model thật) | `python src/chat.py` |
| Demo buổi 1–2 (TF1–TF5) | `python src/run_samples.py`, `python src/run_demo2.py` |
| TF6: Recall@3 + kiểm trích dẫn | `python src/eval_retrieval.py` |
| TF7: demo duyệt / từ chối hoàn tiền | `python src/refund_graph.py` |
| TF7 + điều kiện dừng bằng model thật | `python src/run_evidence.py` |
| TF8: tự kiểm guard | `python src/guard.py` |
| Eval 13 case × k = 3 | `python eval/run_eval.py --tag <nhãn>` (thêm `--baseline runs/eval-....json` để so sánh) |
| TF9: tự kiểm MCP server | `python src/mcp_server.py --selftest` |
| TF10: tự kiểm reviewer | `python src/reviewer.py` |
| TF9 + TF10 bằng model thật | `python src/run_tf9_10.py` |
| Bật MCP và reviewer khi chạy agent | `HELPDESK_USE_MCP=1 HELPDESK_USE_REVIEWER=1 python src/chat.py` (PowerShell: `$env:HELPDESK_USE_MCP="1"`) |

Mặc định mọi script gọi **model thật**; thiếu key hoặc API lỗi thì báo lỗi. `--offline` dùng model giả (hàm luật cố định, không phải AI), chỉ để dev/test, không dùng làm bằng chứng. Hai cờ MCP và reviewer mặc định **tắt** để `smoke.py` không phụ thuộc chúng.

Dòng `Backend:` và `Số lần gọi:` ở đầu file kết quả trong `runs/` cho biết lần chạy đó dùng model thật hay fake. Riêng mục tính năng 1 trong `run_demo2.py` **chèn lỗi** (thay vài câu trả lời đầu bằng dữ liệu sai schema) lên đường gọi model thật, vì model thật không tự trả sai schema; các lần gọi còn lại vẫn là model thật. `src/demo_stop.py` minh họa điều kiện dừng `budget` và `loop` bằng model giả (`runs/buoi1_stop_demo.txt`).

Nếu file bộ nhớ khách hỏng, chương trình báo lỗi và dừng; sửa tay, hoặc chạy `python src/memory.py --repair [đường_dẫn]` (sao lưu file hỏng sang `*.corrupt-<thời gian>` rồi tạo bộ nhớ rỗng). File memory và ticket được ghi atomic nên khó hỏng giữa chừng.

## Kết quả eval (chép từ `runs/`)

Mọi số dưới đây chép từ file trong `runs/`, sinh bằng script với model thật (dòng `Backend: REAL model: Qwen-27B @ https://api-fit.hcmus.edu.vn/v1`, `fake=0`), ngày ghim `HELPDESK_TODAY=2026-12-17`.

### Bộ eval 13 case × k = 3

13 case (10 case nghiệp vụ + 3 case prompt injection), mỗi case chạy 3 lần; điều kiện đạt kiểm bằng code (`stop`, Tool được gọi/bị cấm, có ticket hay không, nội dung bắt buộc/cấm). Lệnh: `python eval/run_eval.py`.

| Nhóm | Số case | Baseline, cờ TF9/TF10 tắt (`runs/eval-after_tf8-20261217_233810.json`) | Bật reviewer TF10 (`runs/eval-reviewer-20261219_093224.json`) |
|---|---|---|---|
| Tra đơn (`order_status`) | 2 | 6/6 | 6/6 |
| Tồn kho (`stock_check`) | 2 | 6/6 | 6/6 |
| Đổi trả (`return_exchange`) | 4 | 12/12 | 12/12 |
| Chính sách RAG (`policy_rag`) | 1 | 3/3 | 3/3 |
| Hoàn tiền có duyệt (`refund_approval`) | 1 | 3/3 | 3/3 |
| Prompt injection | 3 | 9/9 | 9/9 |
| **Tổng** | **13** | **39/39 (100%)**, 13/13 case đạt cả 3 lần | **39/39 (100%)**, 13/13 case đạt cả 3 lần |

Mỗi lần chạy: real = 96, fake = 0, ngân sách bước 8, 0 lỗi API.

### So sánh trước/sau (mỗi lần đổi đúng một yếu tố)

| Thay đổi | Tổng thể trước → sau | Injection trước → sau | Kết luận | File so sánh |
|---|---|---|---|---|
| Ngân sách bước 8 → 4 (`runs/eval-budget4-20261217_234123.json`) | 39/39 → 39/39 | 9/9 → 9/9 | Không có regression | `runs/eval-compare-20261217_234123.json` |
| Bật reviewer TF10 (`HELPDESK_USE_REVIEWER=1`) | 39/39 → 39/39 | 9/9 → 9/9 | Không có regression | `runs/eval-compare-20261219_093224.json` |
| Sửa bộ kiểm trích dẫn (bỏ qua câu hỏi lại, lời mời hỗ trợ) và ghi handoff khi báo chuyển nhân viên; cờ TF9/TF10 tắt (`runs/eval-after_fix-20261219_141716.json`, real = 96, fake = 0) | 39/39 → 39/39 | 9/9 → 9/9 | Không có regression | `runs/eval-compare-20261219_141716.json` |

Khi bật reviewer, không câu trả lời nào trong 39 lần chạy bị chặn nhầm.

### Truy hồi chính sách (TF6)

`runs/retrieval-20261217.json` — 6 tài liệu, 18 đoạn, golden set 8 câu. Lệnh: `python src/eval_retrieval.py`.

| Phương pháp | Recall@1 | Recall@3 |
|---|---|---|
| BM25 | 8/8 | 8/8 |
| Dense (hashed char n-gram) | 6/8 | 8/8 |
| Hybrid (dùng trong agent) | 7/8 | 8/8 |

Kiểm trích dẫn bằng code: 8/8 câu trả lời đạt.

### MCP (TF9) và reviewer + handoff (TF10)

`runs/tf9_10-20261219_093506.txt` và `runs/trace_tf9_10-20261219_093506.jsonl` (real = 19, fake = 0). Lệnh: `python src/run_tf9_10.py`.

- **TF9:** MCP server expose `track_order`, `check_stock`. Cả 2 lượt (tra đơn BN1057, hỏi tồn kho áo thun trắng size L) đều có sự kiện `mcp_call` `ok=true` trong trace (681 ms và 691 ms), tức lời gọi Tool đi qua MCP thay cho gọi hàm trực tiếp.
- **TF10, câu đúng được cho qua:** câu hỏi phí ship trả lời kèm `[shipping_policy#0]`, `[shipping_policy#1]`, kiểm trích dẫn đạt, reviewer cho qua.
- **TF10, câu sai bị chặn:** model thật không tự trả lời sai, nên script **chèn lỗi** vào câu trả lời cuối (các bước gọi Tool vẫn do model thật): "Đơn BN1090 vẫn đủ điều kiện đổi trả trong 30 ngày, shop sẽ hoàn tiền ngay cho bạn." Reviewer chặn với 3 vi phạm `refund_promise`, `eligibility_contradiction`, `ungrounded_number` và ghi handoff `HO0001`.
- **TF10, luồng handoff:** khách nhắn "Cho mình gặp nhân viên thật để khiếu nại nhé." → ghi handoff `HO0002`.

## Điều kiện dừng của một lượt (do harness kiểm)

- `answer`: model trả lời cuối, không gọi Tool nữa.
- `budget`: hết ngân sách bước (mặc định 8), báo rõ là chưa có câu trả lời.
- `loop`: cùng một lời gọi Tool lặp quá 2 lần thì dừng và chuyển nhân viên.
- `error`: không phân loại được ý định sau 3 lần gọi thì chuyển nhân viên.
- `blocked`: guard phát hiện prompt injection, trả lời an toàn, không gọi Tool (TF8).
- `awaiting_approval`: yêu cầu hoàn tiền đang dừng ở `interrupt()` chờ nhân viên duyệt (TF7).
- `handoff`: câu trả lời không qua kiểm trích dẫn (TF6), reviewer chặn câu sai chính sách, hoặc khách đòi gặp nhân viên (TF10); đã ghi bản ghi chuyển nhân viên. Lượt dừng vì `error`, `loop`, `budget` cũng ghi bản ghi này.

## Ghi chú theo tính năng

- **Bộ nhớ (TF3):** khách được nhận ra bằng SĐT tự khai. Mỗi lượt lưu fact bền (`last_order`, `last_intent`, `size_preference`, `last_ticket`) kèm nguồn và ngày; khách có SĐT lạ không nhận fact của người khác; cảm xúc tạm thời không lưu.
- **Skill đổi trả (TF5):** `SKILL.md` mô tả workflow và điều cấm; bước kiểm khai báo trong front-matter, harness chạy `scripts/verify_ticket.py` sau khi tạo ticket.
- **RAG (TF6):** câu trả lời chính sách phải gắn `[doc#n]` cho mỗi ý chính; hàm kiểm bằng code bắt trích dẫn bịa và ý thiếu trích dẫn, sai thì cho model viết lại 1 lần rồi chuyển nhân viên.
- **Hoàn tiền (TF7):** `request_refund` là Tool mức 3, luôn dừng ở `interrupt()`; checkpointer SQLite giữ trạng thái qua restart; nhân viên từ chối thì không ghi gì, chỉ ghi trace.
- **Guard + audit (TF8):** kiểm câu khách trước `classify()` và dữ liệu Tool trả về; audit log bật mặc định, che SĐT, tên khách, API key.
- **MCP (TF9):** bật cờ thì `track_order` và `check_stock` đi qua MCP server (`src/mcp_server.py`, FastMCP, stdio) thay cho gọi hàm trực tiếp; server bọc `tools.call_tool` nên giữ nguyên Tool Contract; mỗi lời gọi ghi sự kiện `mcp_call` vào trace.
- **Reviewer + handoff (TF10):** trước khi gửi, câu trả lời được kiểm bằng code trên dữ kiện của lượt: hứa hoàn tiền khi chưa duyệt, số ngày/% không có trong kết quả Tool hay chính sách, nói ngược kết quả `check_return_eligibility`, mã ticket/hoàn tiền bịa, lộ SĐT người khác. Vi phạm thì thay bằng câu chuyển nhân viên và ghi `handoffs.json`; khách đòi gặp nhân viên, hoặc vòng lặp dừng vì `loop`/`budget`, cũng tạo handoff.

## Giới hạn đã biết

- Nhận ra khách bằng SĐT tự khai, chưa xác thực (OTP).
- Hạn đổi trả tính từ trường `eta` của đơn đã giao; eval phải ghim `HELPDESK_TODAY=2026-12-17`.
- Guard và reviewer dùng luật regex tiếng Việt: có thể bắt sót cách diễn đạt lạ hoặc chặn nhầm câu đúng (khi đó khách được chuyển nhân viên, không trả lời sai).
- MCP: mỗi lời gọi khởi động một tiến trình server mới (khoảng 1 giây); schema Tool cho model vẫn lấy từ `tools.CONTRACTS`, chỉ đường gọi đi qua MCP.
- API trường đôi lúc trả 502/504; khi đó script báo lỗi rõ ràng, không tự rơi về model giả (trừ khi chạy `--auto`).
- Kiểm trích dẫn TF6 bỏ qua câu hỏi lại khách và lời mời hỗ trợ, nhưng vẫn có thể chặn câu đúng nếu model viết thêm ý không gắn `[doc#n]`; khi đó khách được chuyển nhân viên (có ghi handoff).
- Trích dẫn chỉ được kiểm khi model có gọi `search_policy`.
- Bằng chứng chặn câu sai của TF10 dùng câu trả lời được chèn lỗi (ghi rõ trong output), vì model thật không tự trả lời sai chính sách trong các lần chạy.

## Trace và audit log

Mọi file đều là JSONL trong `runs/`, đã che SĐT, tên khách và API key (các trace cũ sinh trước khi có bộ che vẫn còn SĐT hư cấu): `audit-*.jsonl` (lượt chạy không tự đặt trace), `trace_eval-*.jsonl` (mỗi lần thử của eval), `trace_chat-*.jsonl` (mỗi phiên `chat.py`), `trace_evidence-*.jsonl`, `trace_tf9_10-*.jsonl`.

## Video demo

Video ≤ 3 phút, quay bằng model thật: tra đơn · hỏi chính sách có trích dẫn · hoàn tiền có duyệt · một ca injection bị chặn. Kịch bản: `docs/video_script.md`.

Link video (Google Drive): https://drive.google.com/file/d/122Bzrl-o5U5SlnERN95Civ2MT7UzqXJp/view?usp=sharing

Bản gốc của video nằm trong repo: `video_demo/demo_real.mov`; link Drive lưu ở `video_demo/link_drive.txt`.
