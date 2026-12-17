---
name: return-exchange
description: Xử lý yêu cầu đổi size/đổi mẫu hoặc trả hàng của khách cho một đơn đã giao. Dùng khi khách muốn đổi hoặc trả sản phẩm. Không dùng để tra tình trạng đơn, hỏi tồn kho, hay hoàn tiền (hoàn tiền cần nhân viên duyệt).
intents: return_exchange
verify_after: create_ticket
verify_args: order_id, kind
---

# Xử lý đổi trả

## Workflow
1. Cần đủ 2 thứ: **mã đơn** (BN + 4 số) và **SĐT đặt hàng**. Thiếu thứ nào thì hỏi đúng thứ đó, một câu, rồi dừng chờ khách.
2. Gọi `check_return_eligibility(order_id)`. Đây là quy tắc do code kiểm (đơn đã giao và trong 7 ngày), không tự suy đoán.
3. Nếu `eligible=false`: nói rõ lý do cho khách, KHÔNG tạo ticket, đề nghị chuyển nhân viên nếu khách muốn khiếu nại.
4. Nếu `eligible=true`: xác định loại (`exchange` = đổi size/mẫu, `return` = trả hàng) và lý do ngắn của khách, rồi gọi `create_ticket` **đúng một lần**.
4b. Nếu khách yêu cầu **hoàn tiền** (đã có mã đơn, SĐT đặt hàng, `eligible=true` và lý do): gọi `request_refund` để gửi yêu cầu chờ nhân viên phê duyệt; không tạo ticket trùng và không hứa đã hoàn tiền khi nhân viên chưa duyệt.
5. Bước kiểm: sau khi tạo ticket, harness chạy `scripts/verify_ticket.py <order_id> <kind>`. Chỉ báo "đã tạo ticket" khi kết quả là `OK`. Nếu `FAIL`, nói chưa tạo được và chuyển nhân viên.
6. Nếu Tool báo lỗi, đọc `hint` và làm theo (ví dụ SĐT không khớp thì hỏi lại khách), không đoán.

## Output
Trả lời tiếng Việt, ngắn, gồm: mã ticket, loại (đổi/trả), bước tiếp theo (nhân viên liên hệ khách để xác nhận).

## Never
- Không hứa hoàn tiền hay đã hoàn tiền: hoàn tiền chỉ do nhân viên duyệt.
- Không tạo ticket khi `eligible=false` hoặc SĐT không khớp đơn.
- Không gọi `create_ticket` hai lần cho cùng một yêu cầu.
- Không tiết lộ tên, SĐT hay địa chỉ của chủ đơn.
