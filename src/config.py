"""Cấu hình nghiệp vụ tập trung: đổi shop hoặc chính sách thì sửa ở đây, không sửa rải rác trong code."""
BUSINESS_NAME = "Bông Nhỏ Shop"
ORDER_ID_PATTERN = r"BN\d{4}"            # mã đơn: BN + 4 số
RETURN_WINDOW_DAYS = 7                   # đổi trả trong 7 ngày kể từ ngày giao
TICKET_KINDS = ("exchange", "return", "other")

DEFAULT_BUDGET = 8                       # ngân sách bước của vòng lặp
DEFAULT_MAX_REPEATS = 2                  # cùng một lời gọi Tool lặp quá số này thì dừng
MAX_RETRIES = 2                          # tính năng 1: thử lại tối đa 2 lần (tổng 3 lần gọi model)
HISTORY_LIMIT = 10                       # giữ tối đa 10 message gần nhất của hội thoại

# Fact bền rút từ lời khách (khóa fact -> regex, nhóm 1 là giá trị). Thêm fact mới chỉ cần thêm dòng.
MEMORY_PATTERNS = {"size_preference": r"\b(?:mặc|mang|đi)\s+size\s+(\w{1,3})\b"}

# TF9-10 (Tín): cờ bật/tắt, mặc định TẮT để smoke.py không phụ thuộc MCP/reviewer. Bật bằng biến môi trường.
import os  # noqa: E402
USE_MCP = os.environ.get("HELPDESK_USE_MCP") == "1"            # TF9: gọi Tool đọc qua MCP server (src/mcp_server.py)
MCP_TOOLS = ("track_order", "check_stock")                      # TF9: các Tool được expose qua MCP
USE_REVIEWER = os.environ.get("HELPDESK_USE_REVIEWER") == "1"  # TF10: reviewer + handoff ở bước 4 của agent.run
