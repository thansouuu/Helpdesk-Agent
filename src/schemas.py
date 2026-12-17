"""Schema Pydantic cho phân loại ý định (tính năng 1).

Mô hình trả về JSON, ta validate bằng `IntentResult`. Sai schema thì báo lỗi
để agent thử lại thay vì tin dữ liệu sai.
"""
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from config import ORDER_ID_PATTERN

Intent = Literal["order_status", "stock_check", "return_exchange", "shipping_info", "promotion", "other"]


class IntentResult(BaseModel):
    intent: Intent = Field(description="Loại yêu cầu của khách; không rõ thì dùng 'other'")
    order_id: Optional[str] = Field(default=None, description="Mã đơn dạng BN1234, null nếu khách không nêu")
    phone: Optional[str] = Field(default=None, description="Số điện thoại VN 10 số bắt đầu bằng 0, null nếu không có")

    @field_validator("order_id")
    @classmethod
    def _order_id_format(cls, v):
        if v is None:
            return v
        v = v.strip().upper()
        if not re.fullmatch(ORDER_ID_PATTERN, v):
            raise ValueError("order_id phải có dạng BN + 4 chữ số, ví dụ BN1024")
        return v

    @field_validator("phone")
    @classmethod
    def _phone_format(cls, v):
        if v is None:
            return v
        digits = re.sub(r"[\s.\-]", "", v)
        if digits.startswith("+84"):
            digits = "0" + digits[3:]
        if not re.fullmatch(r"0\d{9}", digits):
            raise ValueError("phone phải là số điện thoại VN 10 số bắt đầu bằng 0")
        return digits
