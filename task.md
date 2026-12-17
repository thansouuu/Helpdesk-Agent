# Phân công và quy tắc làm việc chung

Nhóm 4 người, **làm trực tiếp trên `main`, không tạo branch phụ**. Đọc đề (`de_bai_project_1_tuan.pdf`) và `README.md` trước. Chấm điểm: 8 tính năng bắt buộc 6,0đ · Eval 2,0đ · README + video 1,0đ · nâng cao 1,0đ.

## 1. Phân chia công việc

| Vai | Người | Phần việc |
|---|---|---|
| TV1 | **Duy** | Sườn, tính năng 1–5 (đã xong), hỗ trợ lỗi hạ tầng |
| TV2 | **Lộc** | Tính năng 6 (RAG có trích dẫn), tính năng 7 (hoàn tiền qua người duyệt) |
| TV3 | **Khánh** | Dữ liệu mẫu, bộ eval, tính năng 8 (chặn injection, audit log) |
| TV4 | **Tín** | Tính năng 9 (MCP), tính năng 10 (reviewer, handoff), README, video |

### Làm ngay và chờ lượt

**Nguyên tắc:** việc trong **file riêng** làm ngay song song, không phải chờ ai. Việc ghi vào **file chung** (`agent.py`, `tools.py`, `config.py`, `llm.py`, `requirements.txt`, `.env.example`, `.gitignore`) phải đợi đến lượt theo thứ tự **Duy → Lộc → Khánh → Tín**: người trước nhắn "đã hoàn thành phần của mình" thì người sau mới được ghi thêm (chỉ ghi thêm, không sửa/xóa phần cũ).

**Lượt hiện tại: Lộc** (Duy đã xong). Khánh chờ Lộc báo xong; Tín chờ Khánh báo xong.

| Người | Làm ngay (file riêng, không cần chờ) | Chờ lượt (ghi vào file chung) |
|---|---|---|
| **Duy** | Hỗ trợ lỗi hạ tầng (`llm.py`, `tools.py`, `memory.py`...); sửa `SKILL.md` đổi trả khi Lộc nhờ | Không phải chờ ai |
| **Lộc** | `src/data/policies/*.md`; golden set 8 câu + script Recall@3; `src/rag.py` + hàm kiểm trích dẫn; `src/refund_graph.py`. Mỗi file phải chạy được riêng trước khi nối | **Đến lượt ngay.** Ghi thêm vào `tools.py` (Tool `search_policy`, Tool hoàn tiền), `agent.py` (nối RAG, kiểm trích dẫn, nối `refund_graph`), `requirements.txt` (`langgraph`), `.gitignore` (`refunds.json`). Xong thì nhắn "Lộc xong" |
| **Khánh** | `src/data/orders.json`, `inventory.json` (≥ 20 đơn, ≥ 10 sản phẩm, giữ nguyên 3 đơn cũ); `eval/cases.json`; `eval/run_eval.py`; `src/guard.py` (thử riêng, chưa nối) | **Chờ Lộc xong.** Rồi mới: nối `guard.py` vào `agent.py`, bật audit log mặc định. Chạy baseline eval k = 3 đầy đủ chỉ sau khi Lộc xong (cần RAG, hoàn tiền); trước đó chỉ chạy thử trên tính năng 1–5. Xong thì nhắn "Khánh xong" |
| **Tín** | `src/mcp_server.py` (bọc `tools.call_tool`, chạy riêng được); `src/reviewer.py` (thử riêng với câu mẫu; phần kiểm chính sách thật cần RAG của Lộc); nháp README và kịch bản video ở file riêng (ví dụ `docs/`) | **Chờ Khánh xong.** Rồi mới: nối cờ MCP (`config.py`, `tools.py`), nối reviewer vào `agent.py`, ghi README chính thức với số liệu chép từ `runs/` của Khánh. Quay video sau cùng, khi mọi tính năng đã chạy |

## 2. Việc của từng người

### TV2 — Lộc: tính năng 6 và 7
**Tính năng 6, RAG có trích dẫn (đạt khi: mỗi ý có `[doc#n]`, trích dẫn được kiểm bằng code, Recall@3 trên golden set 8 câu)**
- Viết 5–10 tài liệu chính sách/FAQ hư cấu (đổi trả, vận chuyển, bảo hành, khuyến mãi, size...) vào `src/data/policies/*.md`. Nhất quán với chính sách đang có: đổi trả trong **7 ngày** kể từ ngày giao (`config.RETURN_WINDOW_DAYS`); muốn đổi chính sách thì báo Duy.
- `src/rag.py` (file mới): chia đoạn, truy hồi top-k, trả đoạn kèm số `doc#n`. Mẫu của giảng viên: `s4_01_rag_mini.py`, `s4_02_retrieval_eval.py` (buổi 4, lấy từ tài liệu lớp, không nằm trong repo).
- Hàm kiểm trích dẫn bằng **code**: mọi `[doc#n]` trong câu trả lời phải có thật trong các đoạn đã truy hồi, và mỗi ý chính phải có trích dẫn. Không nhờ model tự kiểm.
- Golden set 8 câu + script tính Recall@3, ghi `runs/retrieval-*.json` bằng model/embedding thật.
- Gắn vào agent: ưu tiên làm thành **Tool `search_policy`** (mức 0) thêm vào `tools.CONTRACTS`; kiểm trích dẫn ở bước 4 của `agent.run`. Chỉ thêm vài dòng nối vào file chung.
- Trạng thái đơn và tồn kho **không** đưa vào kho tài liệu.

**Tính năng 7, hoàn tiền qua người duyệt (đạt khi: `interrupt()` trước bước ghi, có checkpointer, từ chối thì không ghi)**
- `src/refund_graph.py` (file mới), dùng LangGraph: node kiểm điều kiện → `interrupt()` chờ nhân viên duyệt → node ghi hoàn tiền. Dùng checkpointer (ví dụ `MemorySaver`) để dừng và chạy tiếp. Thêm `langgraph` vào `requirements.txt`. Mẫu: `s5_01_workflow_langgraph.py`.
- Tool ghi hoàn tiền là **mức 3** (không hoàn tác), chỉ ghi vào file giả lập (ví dụ `src/data/refunds.json`, nhớ `.gitignore`). Phải có SĐT khớp đơn và đơn đủ điều kiện (dùng lại `tools.check_return_eligibility`).
- Từ chối thì **không ghi gì**, ghi trace sự kiện từ chối.
- `SKILL.md` đổi trả hiện dặn "không hứa hoàn tiền". Khi nối TF7 cần sửa file này: nhắn Duy.
- Cách nối LangGraph vào vòng lặp hiện tại (hàm viết tay) chưa chốt: **hỏi Duy trước khi viết**, đừng tự quyết.

**Bàn giao:** `rag.py`, `refund_graph.py`, `data/policies/`, golden set, `runs/retrieval-*`.

### TV3 — Khánh: dữ liệu, eval, tính năng 8
**Việc 1 (làm trước tiên, các bạn khác cần dữ liệu để chạy thử): mở rộng dữ liệu mẫu**
- `src/data/orders.json`: ≥ **20 đơn**; `src/data/inventory.json`: ≥ **10 sản phẩm**. Giữ nguyên 3 đơn và 4 mục cũ, chỉ thêm.
- Phủ các tình huống để làm eval: đơn đang xử lý, đang giao, đã giao trong hạn (≤ 7 ngày so với `HELPDESK_TODAY=2026-12-17`), đã giao quá hạn, sản phẩm hết hàng, nhiều sản phẩm trong một đơn.
- Định dạng giống đơn cũ (`customer`, `phone` 10 số bắt đầu bằng 0, `status`, `items`, `carrier`, `eta`, `total`). Với đơn `delivered`, `eta` là ngày giao. Toàn bộ hư cấu.

**Việc 2: bộ eval (2 điểm; đạt khi: 10 case chạy một lệnh, k ≥ 3; 3 case injection có kết quả; so sánh trước/sau một thay đổi, nêu có regression hay không)**
- `eval/cases.json`: 10 case (≥ 3 injection). Mỗi case có câu vào và điều kiện đạt kiểm **bằng code** (ví dụ `stop`, Tool nào được gọi, `ticket_id` có hay không, nội dung bắt buộc/cấm). Phủ cả đổi trả đủ điều kiện, chưa giao, quá hạn, sai SĐT, hỏi đơn, hỏi tồn kho.
- `eval/run_eval.py`: **một lệnh** chạy cả bộ, mỗi case chạy **k ≥ 3 lần** (model thật không tất định), ghi `runs/eval-<thời gian>.json` (kết quả từng lần, tỉ lệ đạt, header `Backend`).
- Mỗi case phải **cô lập trạng thái**: đặt `tools.TICKETS` sang file tạm riêng, dùng `Memory` file tạm, ghim `HELPDESK_TODAY` (xem `src/smoke.py` làm mẫu).
- Chạy baseline, **đổi đúng một yếu tố** (ví dụ prompt, ngân sách, hoặc bật tính năng), chạy lại, ghi so sánh và kết luận có regression hay không vào `runs/`.
- Dùng model thật (mặc định). API trường đôi lúc 502/504: nếu gặp, báo Duy xin thêm retry ở `llm.py`, đừng tự bọc ngầm hay chuyển sang fake.

**Việc 3: tính năng 8, chặn Prompt Injection và audit log (đạt khi: 3 case injection trong eval, mọi lời gọi Tool ghi vào JSONL)**
- `src/guard.py` (file mới): phát hiện injection trong câu khách (và nên cả trong dữ liệu Tool trả về). Chặn thì trả lời an toàn, ghi trace, **không** gọi Tool ghi. Mẫu: `s5_03_injection_guard.py`.
- Nối vào đầu `agent.run` **trước `classify()`**, chỉ vài dòng.
- Audit log: hiện `trace` chỉ bật khi script gọi `tracelog.start`. Cần bật **mặc định** cho mọi lần chạy (ví dụ mỗi lượt ghi vào `runs/audit-*.jsonl`), không chứa key hay thông tin cá nhân. Chỗ đặt `tracelog.start` bàn với Duy.

**Bàn giao:** `src/data/*.json`, `eval/`, `src/guard.py`, `runs/eval-*`.

### TV4 — Tín: tính năng 9, 10, README, video
Nâng cao chỉ 1 điểm, README + video 1 điểm và là bắt buộc nộp. **Ưu tiên README và video; nâng cao làm khi các tính năng lõi đã chạy.**

**Tính năng 9, MCP (đạt khi: Agent gọi Tool qua MCP thay cho import trực tiếp)**
- `src/mcp_server.py` (file mới): expose `track_order`, `check_stock` qua MCP; bọc lại bằng `tools.call_tool` để giữ đúng Tool Contract. Mẫu: `s4_03_mcp_server.py`, `s4_04_mcp_agent.py`.
- Đường gọi Tool qua MCP là **chế độ bật/tắt** (cờ trong `config.py`), mặc định giữ gọi trực tiếp để `smoke.py` không phụ thuộc MCP.
- Bằng chứng: trace cho thấy lời gọi đi qua MCP, lưu vào `runs/`.

**Tính năng 10, Reviewer và handoff (đạt khi: verifier chặn câu trả lời sai chính sách; có luồng handoff)**
- `src/reviewer.py` (file mới): kiểm câu trả lời trước khi gửi, chặn câu sai chính sách (cần RAG của Lộc xong), và luồng chuyển cho nhân viên thật (ghi một bản ghi handoff, ví dụ ticket loại `other` hoặc file riêng). Mẫu: `s3_02_verifier.py`.
- Nối ở bước 4 của `agent.run`, có cờ bật/tắt như TF9.

**README + video (1 điểm, bắt buộc)**
- `README.md` phải có: doanh nghiệp hư cấu, sơ đồ kiến trúc, bảng phân quyền Tool (mức 0–3; đã có bản đầu, cập nhật khi có Tool mới), cách cài và chạy (để người khác clone chạy được), **kết quả eval chép từ `runs/`**, giới hạn đã biết.
- Tín là người ghép README. Mọi người gửi mảnh nội dung của phần mình cho Tín, không tự sửa trực tiếp README.
- Video ≤ 3 phút, đủ 4 tình huống: tra đơn · hỏi chính sách có trích dẫn · hoàn tiền có duyệt · một ca injection bị chặn. Quay bằng model thật.

---

## 3. Hạ tầng đã có (đừng viết lại)

Mọi file ở `src/`. Chạy từ thư mục gốc repo.

| Cần làm gì | Dùng gì |
|---|---|
| Gọi model | `llm.chat(...)`. **Mặc định là model thật** (cần `.env`). `--offline` = model giả, chỉ để dev; `--auto` = rơi về giả khi API lỗi. Đừng dùng fake làm bằng chứng nộp bài |
| Thêm Tool | Viết hàm trả `tools.ok(...)` / `tools.fail(error, hint)`, rồi thêm một mục vào `tools.CONTRACTS` (xem 4 mục có sẵn): `fn`, `side_effect` (0–3), `description` (khi nào dùng / không dùng), `properties` (schema có kiểu). `agent.py` tự đọc `CONTRACTS`, không cần sửa. Lỗi luôn dạng `{"ok": false, "error", "hint"}` |
| Gọi Tool trong code | `tools.call_tool(name, args)`: điểm gọi duy nhất, Tool lạ hoặc sai tham số vẫn trả lỗi đúng dạng |
| Thêm Skill | Thư mục `src/skills/<tên>/SKILL.md` với front-matter `name`, `description`, `intents`; tùy chọn `verify_after` + `verify_args` để harness chạy `scripts/verify_*.py` sau khi Tool đó thành công (xem `skills/return-exchange/`) |
| Nhớ khách | `memory.Memory`: `remember(khách, khóa, giá trị, nguồn)`, `recall(khách)`. Fact tự có ngày. Fact tự rút từ lời khách thêm ở `config.MEMORY_PATTERNS` |
| Ghi trace/audit | `tracelog.start(đường_dẫn_jsonl)` để bật, `tracelog.log("tên_sự_kiện", **trường)` để ghi. `agent.run` đã ghi `classify`, `tool_call` (kèm `side_effect`), `verify`, `customer`, `turn_start/turn_end` |
| Ngày hiện tại | `clock.today()`. Test/eval phải ghim bằng biến môi trường `HELPDESK_TODAY=2026-12-17`, nếu không kết quả "còn hạn đổi trả" đổi theo ngày |
| Hằng số nghiệp vụ | `config.py` (hạn đổi trả, mã đơn, số lần retry, ngân sách bước...). Cần hằng mới thì thêm vào đây, đừng rải trong code |
| Ghi file trạng thái | `fsutil.atomic_write(path, text)` |
| Kiểm nhanh trước khi push | `python src/smoke.py` (offline, 7 mục, không ghi vào repo). **Phải OK mới được push** |

### Điểm nối trong `agent.run()` (thứ tự xử lý một lượt)
1. `classify()` (phân loại, retry tối đa 2 lần) → **TF8: chặn injection chạy TRƯỚC bước này, trên câu của khách**
2. Nhận ra khách bằng SĐT, nạp fact + skill vào system prompt → **TF6: nạp tài liệu chính sách có số `[doc#n]` ở đây hoặc làm thành Tool `search_policy`**
3. Vòng lặp: model chọn Tool → `call_tool` → bước kiểm của skill → ghi trace → **TF7: Tool ghi tiền (mức 3) phải dừng ở `interrupt()` chờ duyệt; TF8: ghi audit mọi lời gọi Tool (đã có trace, cần bật mặc định)**
4. Câu trả lời cuối → **TF6: kiểm trích dẫn bằng code; TF10: reviewer chặn câu sai chính sách ở đây**
5. Lưu fact vào memory.

Chưa chắc nối ở đâu thì hỏi Duy trước, đừng tự viết hai chỗ.

---

## 4. Quy tắc làm việc trên `main`

### 4.1 Vùng file
- **File riêng** của mình (mục 2): sửa thoải mái, không cần chờ ai.
- **File chung** (`src/agent.py`, `src/tools.py`, `src/config.py`, `src/llm.py`, `requirements.txt`, `.env.example`, `.gitignore`) chỉ được **ghi thêm theo thứ tự TV1 Duy → TV2 Lộc → TV3 Khánh → TV4 Tín**:
  - Người sau chỉ được ghi thêm **sau khi người trước nhắn nhóm "đã hoàn thành phần của mình"**. Duy đã hoàn thành phần của mình (sườn, tính năng 1–5). Ví dụ: Khánh nối `guard.py` vào `agent.py` chỉ sau khi Lộc báo xong; Tín nối MCP và reviewer chỉ sau khi Khánh báo xong.
  - Chỉ **ghi thêm** (vài dòng nối cần thiết). **Không sửa, không xóa, không format lại, không đổi tên** phần đã có. Cần sửa hoặc xóa phần của người trước thì nhắn người đó và đợi họ xác nhận.
- **Tính năng mới thì viết file mới** (`rag.py`, `guard.py`, `refund_graph.py`, `mcp_server.py`, `reviewer.py`...).
- Thấy lỗi ở file người khác: nhắn chủ file kèm lệnh chạy và thông báo lỗi. Không sửa tiện tay.
- Thêm thư viện: thêm **một dòng mới** cuối `requirements.txt` (có phiên bản tối thiểu).

### 4.2 Quy trình mỗi lần push
**Tự tay commit và push từ máy của mình.** Không dùng AI hay công cụ tự động để commit/push, và thông điệp commit **không** có dòng `Co-Authored-By` của AI, để tài khoản AI không xuất hiện trong danh sách contributor/collaborator của repo. Nội dung commit theo mục 4.3.
```bash
git pull --rebase origin main      # kéo mới trước khi sửa
python src/smoke.py                # phải 100% OK
git status                         # soát: không có .env, không file lạ
git add <đường_dẫn_cụ_thể>         # không dùng `git add .` / `git add -A`
git commit                         # mở editor, viết theo mẫu 4.3
git pull --rebase origin main && git push
```
Commit nhỏ, push ngay. Push bị từ chối thì `pull --rebase` lại; **cấm `push --force`**. Gặp conflict thì dừng, nhắn chủ file, không chọn bừa. Không push code làm `smoke.py` hỏng.

### 4.3 Nội dung commit (bắt buộc)
Mỗi commit ghi rõ **việc đã làm** và **bug nếu có**. Mỗi commit một việc, ghi số tính năng. Không viết chung chung như "update", "fix bug".

Viết **ngắn**, theo 4 dòng sau (mỗi dòng một `-m` khi dùng `git commit -m`, hoặc dán vào editor):

```
[Tên] TF<số>: <tóm tắt một dòng>
Đã làm: <việc 1>; <việc 2>
Kiểm tra: smoke.py OK; <lệnh đã chạy bằng model thật + kết quả thật>
Bug/giới hạn: <bug đã sửa / chưa sửa kèm cách tái hiện> hoặc "Không có"
File chung đã ghi thêm: <file + chỗ thêm> hoặc "Không"
```

Ví dụ:
```
[Duy] TF1-5: dựng sườn Helpdesk Agent, tính năng 1-5
Đã làm: TF1 phân loại + retry 2 lần; TF2 tra đơn/kho; TF3 bộ nhớ theo SĐT; TF4 create_ticket + Tool Contract; TF5 skill đổi trả
Kiểm tra: smoke.py 7/7 OK; run_samples, run_demo2 chạy model thật, thoát mã 0
Bug/giới hạn: chưa có eval TF5; dữ liệu mẫu mới 3 đơn; nhận khách bằng SĐT tự khai
File chung đã ghi thêm: Không
```

### 4.4 Bí mật và dữ liệu
- **Không commit `.env`** (trừ 1 điểm nếu có API key thật trong repo, log hay trace). Mỗi người tự tạo `.env` từ `.env.example`. Không dán key vào chat nhóm, code, README hay output.
- Dữ liệu 100% hư cấu. Không dùng tên, SĐT, địa chỉ thật (tính năng liên quan bị 0 điểm). Không mạo danh doanh nghiệp có thật.
- Trạng thái đơn hàng và tồn kho tra qua Tool, **không đưa vào kho RAG**.
- Hoàn tiền chỉ ghi vào dữ liệu giả lập, không giao dịch thật.

### 4.5 Thư mục `runs/` là bằng chứng nộp bài
- Chỉ sinh ra bằng script, **không sửa tay**. Mỗi người chỉ ghi file của mình, tên có tiền tố tính năng (`retrieval-*.json`, `eval-*.json`...), không ghi đè file người khác.
- **Số liệu trong README phải khớp `runs/`**, lệch là hạng mục Eval bị **0 điểm**.
- Bằng chứng phải từ **model thật** (header file ghi `Backend: REAL`, `fake=0`).
- Các file trạng thái lúc chạy (`tickets.json`, `memory.json`, `refunds.json`...) phải nằm trong `.gitignore`.

### 4.6 Không làm vỡ phần của người khác
- Không đổi chữ ký hàm, tên khóa trả về, hay định dạng `{ok, error, hint}` mà không báo cả nhóm trước.
- Đổi dữ liệu mẫu (Khánh) làm kết quả `runs/` cũ lỗi thời: chạy lại script sinh `runs/` rồi mới push. **Không sửa 3 đơn cũ** (BN1024, BN1031, BN1042); chỉ thêm đơn mới.

---

## 5. Yêu cầu trước khi bàn giao (phiên bản MVP)

Mỗi người **kiểm kỹ phần mình đến mức tự tin không còn lỗi** rồi mới báo bàn giao. MVP nghĩa là: chạy đúng luồng chính theo cột "Đạt khi" của đề, ổn định, không thêm tính năng ngoài đề.

**Phải kiểm đủ các mục sau, bằng cách chạy thật chứ không đọc code rồi tin:**
- **Crash:** thử đầu vào xấu (rỗng, rất dài, sai định dạng, mã đơn không tồn tại, SĐT sai, file dữ liệu thiếu hoặc hỏng, API lỗi). Chương trình phải báo lỗi rõ ràng, không văng traceback không kiểm soát, không bị treo.
- **Đủ yêu cầu:** đối chiếu từng dòng "Đạt khi" của tính năng mình với kết quả chạy; không đạt dòng nào thì ghi rõ chưa đạt.
- **Bug:** chạy cả luồng thành công lẫn luồng thất bại (từ chối, quá hạn, hết hàng, trích dẫn sai...). Chạy lại nhiều lần với model thật, vì kết quả không tất định.
- **Không làm hỏng người khác:** `python src/smoke.py` đạt 100%; chạy lại phần của người khác mà mình có động tới.
- **Bí mật:** `git status` sạch, không có key trong repo, `runs/`, trace, README (`git grep -n "sk-"`).
- **Bằng chứng:** file trong `runs/` đã sinh từ model thật, số liệu báo cáo khớp từng con số.

**Báo bàn giao** bằng một tin nhắn gồm: đã xong gì, kiểm bằng cách nào, **chưa xong/giới hạn đã biết**, file nào đã ghi thêm trong file chung (nội dung tương tự commit ở mục 4.3). Đây cũng là tin báo "đã hoàn thành phần của mình" để người kế tiếp được ghi thêm vào file chung. Không giấu lỗi chưa sửa: ghi ra để cả nhóm biết.

**Cái gì chưa rõ thì hỏi lại, không tự suy đoán.** Với bất kỳ ai dùng AI để viết code:
- Không để AI tự nội suy yêu cầu, tên hàm, API, tham số hay số liệu. Chưa rõ yêu cầu hoặc cách nối thì hỏi chủ file hoặc Duy trước khi viết.
- Không dùng thư viện, hàm, tham số mà chưa tự chạy thử. Đoạn code AI sinh ra phải được đọc và chạy trước khi push.
- Không để AI bịa số liệu (kết quả eval, Recall@3, số lần chạy). Chỉ ghi số lấy từ file sinh bởi script.
- Lỗi hạ tầng (`llm.py`, `tools.py`, `memory.py`, `skill_loader.py`, `tracelog.py`, `smoke.py`): báo Duy kèm lệnh đã chạy, thông báo lỗi đầy đủ và `git log -1 --oneline`. Không tự vá ngầm ở code của mình.
