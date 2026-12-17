# Helpdesk Agent — Bông Nhỏ Shop

Helpdesk Agent trả lời khách cho shop thời trang hư cấu. Repo này xây dần qua 5 buổi lab; README này đang ở mốc **sườn + tính năng 1–5** (phần của TV1). Các mục chưa làm ghi ở "Tình trạng".

## Doanh nghiệp hư cấu

**Bông Nhỏ Shop (BN)** — shop thời trang online bán áo thun, quần jean, váy và phụ kiện. Mã đơn có dạng `BN` + 4 số (ví dụ `BN1024`). Khách liên hệ qua chat/Zalo. Mọi dữ liệu (khách, đơn, sản phẩm) là hư cấu.

## 5 loại yêu cầu khách hay gửi

| # | Loại yêu cầu | Ví dụ | `intent` |
|---|---|---|---|
| 1 | Tra cứu tình trạng đơn hàng | "Đơn BN1024 của mình đang ở đâu rồi?" | `order_status` |
| 2 | Hỏi còn hàng / còn size | "Áo thun basic size M màu trắng còn không?" | `stock_check` |
| 3 | Đổi trả sản phẩm | "Mình muốn đổi áo đơn BN1031 sang size L" | `return_exchange` |
| 4 | Phí và thời gian giao hàng | "Ship về Đà Nẵng mất mấy ngày, phí bao nhiêu?" | `shipping_info` |
| 5 | Mã giảm giá, khuyến mãi | "Shop có mã giảm cho đơn đầu tiên không?" | `promotion` |

Yêu cầu ngoài 5 loại trên được xếp vào `other`.

## Tình trạng tính năng

| # | Tính năng | Tình trạng |
|---|---|---|
| 1 | Phân loại ý định ra JSON có schema | Xong. Sai schema thì thử lại tối đa 2 lần (tổng 3 lần gọi) rồi báo lỗi (`stop=error`) |
| 2 | Tra đơn, tồn kho; dừng đúng lúc | Xong (ngân sách bước, bộ phát hiện lặp) |
| 3 | Nhớ hội thoại, nhận ra khách quay lại | Xong (`memory.py`; fact có nguồn và ngày) |
| 4 | Tạo ticket bằng Tool ghi | Xong (`create_ticket`, Tool Contract, lỗi `{ok, error, hint}`) |
| 5 | Skill đổi trả | `SKILL.md` và bước kiểm xong; **bộ eval 10 case chưa có** |
| 6–10 | RAG, hoàn tiền có duyệt, chống injection, MCP, reviewer | Chưa làm |

## Cấu trúc

| File | Vai trò |
|---|---|
| `src/schemas.py` | Schema Pydantic `IntentResult` (`intent`, `order_id`, `phone`) |
| `src/tools.py`, `src/data/*.json` | 4 Tool + Tool Contract (`CONTRACTS`), điểm gọi duy nhất `call_tool()` |
| `src/memory.py` | Bộ nhớ dài hạn theo khách (SĐT), mỗi fact có nguồn và ngày |
| `src/skill_loader.py`, `src/skills/return-exchange/` | Nạp skill theo tầng; `SKILL.md` và `scripts/verify_ticket.py` (bước kiểm) |
| `src/agent.py` | Phân loại ý định, vòng lặp agent, nạp memory/skill, `Session` |
| `src/tracelog.py` | Trace JSONL (bật bằng `tracelog.start(path)`) |
| `src/config.py` | Cấu hình nghiệp vụ tập trung: tên shop, mẫu mã đơn, hạn đổi trả, số lần retry, ngân sách bước, mẫu fact cần nhớ |
| `src/smoke.py` | Kiểm nhanh offline (không ghi vào repo); chạy trước mỗi lần push: `python src/smoke.py` |
| `task.md` | Phân công, quy tắc làm việc trên `main`, lịch và thứ tự cây gậy cho cả nhóm |
| `src/clock.py` | Ngày hiện tại, ghim bằng `HELPDESK_TODAY=YYYY-MM-DD` khi test/eval |
| `src/llm.py` | Gọi LLM, tự rơi về fake khi API lỗi |
| `src/run_samples.py` | 3 câu mẫu của buổi 1, ghi `runs/buoi1.txt` và `runs/trace_buoi1.jsonl` |
| `src/run_demo2.py` | Demo tính năng 1, 3, 4, 5, ghi `runs/buoi2_demo.txt` và `runs/trace_demo2.jsonl` |
| `src/demo_stop.py` | Minh họa `budget` và `loop` bằng model giả, ghi `runs/buoi1_stop_demo.txt` |

## Chạy

```bash
pip install -r requirements.txt
python src/run_samples.py            # mặc định: model thật; thiếu key hoặc API lỗi thì báo lỗi
python src/run_demo2.py              # demo tính năng 1, 3, 4, 5 (model thật)
python src/run_demo2.py --auto       # có key thì gọi model thật, API lỗi thì rơi về fake (có cảnh báo)
python src/run_demo2.py --offline    # luôn dùng fake, chỉ để dev/test, không dùng làm bằng chứng
```

Chạy model thật: sao chép `.env.example` thành `.env` và điền `OPENAI_API_KEY`. Không commit `.env`.

Nếu file bộ nhớ khách hỏng, chương trình báo lỗi và dừng; sửa tay, hoặc chạy `python src/memory.py --repair [đường_dẫn]` (sao lưu file hỏng sang `*.corrupt-<thời gian>` rồi tạo bộ nhớ rỗng). File memory và ticket được ghi atomic nên khó hỏng giữa chừng.

## Bảng phân quyền Tool (mức tác dụng phụ 0–3)

0 = chỉ đọc · 1 = ghi nháp · 2 = ghi có thể hoàn tác · 3 = không hoàn tác (hoàn tiền, thuộc tính năng 7).

| Tool | Mức | Ghi gì | Ràng buộc do code kiểm |
|---|---|---|---|
| `track_order` | 0 | Không | Mã đơn `BN`+4 số; không trả tên/SĐT của khách |
| `check_stock` | 0 | Không | Không |
| `check_return_eligibility` | 0 | Không | Đơn đã giao và trong 7 ngày kể từ ngày giao |
| `create_ticket` | 2 | `data/tickets.json` | SĐT phải khớp đơn; đơn đủ điều kiện đổi trả; idempotent theo (đơn, loại) |

Mỗi Tool có Tool Contract đủ 4 thành phần: tên + mô tả (khi nào dùng/không dùng), schema có kiểu, mức tác dụng phụ, lỗi `{"ok": false, "error", "hint"}`. Thành công trả `{"ok": true, ...}`.

## Điều kiện dừng của vòng lặp (do harness kiểm)

- `answer`: model trả lời cuối, không gọi Tool nữa.
- `budget`: hết ngân sách bước (mặc định 8), báo rõ là chưa có câu trả lời.
- `loop`: cùng một lời gọi Tool lặp quá 2 lần thì dừng và chuyển nhân viên.
- `error`: không phân loại được ý định sau 3 lần gọi thì chuyển nhân viên.

## Bộ nhớ (tính năng 3)

Khách được nhận ra bằng SĐT tự khai trong chat. Mỗi lượt, harness lưu fact bền (`last_order`, `last_intent`, `size_preference`, `last_ticket`), mỗi fact kèm nguồn (`chat <phiên>`) và ngày lưu. Fact mới thay fact cũ cùng khóa. Phiên sau nạp lại fact của đúng SĐT đó vào system prompt, nên khách có thể hỏi "đơn lần trước". Khách có SĐT lạ không nhận fact của ai khác. Cảm xúc tạm thời không lưu.

## Skill đổi trả (tính năng 5)

`src/skills/return-exchange/SKILL.md` mô tả workflow (hỏi mã đơn + SĐT, kiểm điều kiện, tạo ticket đúng một lần) và các điều cấm. Skill được nạp theo ý định `return_exchange`; tin nhắn tiếp theo bị phân loại `other` (ví dụ chỉ nêu SĐT) kế thừa ý định của lượt trước. Bước kiểm khai báo ngay trong front-matter của `SKILL.md` (`verify_after`, `verify_args`): sau khi Tool đó thành công, harness chạy `scripts/verify_ticket.py`; chỉ khi in `OK` mới báo thành công.

## Về model giả (fake) và output

Mặc định mọi script chạy **model thật**. Fake là các hàm luật cố định trong `agent.py`, **không phải AI**, chỉ dùng khi dev/test không có mạng (`--offline`) hoặc khi chủ động chọn `--auto`. Dòng `Backend:` và `Số lần gọi:` ở đầu mỗi file trong `runs/` cho biết lần chạy đó dùng model thật hay fake; các file hiện tại đều `real>0, fake=0`. Riêng mục tính năng 1 trong `run_demo2.py` **chèn lỗi** (thay vài câu trả lời đầu bằng dữ liệu sai schema) lên đường gọi model thật, vì model thật không tự trả sai schema; các lần gọi còn lại vẫn là model thật.

## Giới hạn đã biết

- Nhận ra khách bằng SĐT tự khai, chưa xác thực (OTP).
- Hạn đổi trả tính từ trường `eta` của đơn đã giao; dữ liệu mẫu mới có 3 đơn, 4 mục tồn kho.
- Chưa có eval 10 case, RAG, hoàn tiền có duyệt, chống injection, audit log đầy đủ (mới có trace JSONL cơ bản).
