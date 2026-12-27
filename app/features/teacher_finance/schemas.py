from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, model_validator


class ContractInput(BaseModel):
    teacher_id: int = Field(gt=0)
    course_id: int = Field(gt=0)
    kind: Literal["owner", "fixed", "percentage"]
    rate: int = Field(strict=True, ge=0, le=10**12)

    @model_validator(mode="after")
    def check_rate(self):
        if (self.kind == "owner") != (self.rate == 0):
            raise ValueError("فقط قرارداد مالک باید نرخ صفر داشته باشد.")
        if self.kind == "percentage" and self.rate > 10000:
            raise ValueError("درصد نمی‌تواند از ۱۰۰ بیشتر باشد.")
        return self


class TeacherPaymentInput(BaseModel):
    amount: int = Field(strict=True, gt=0, le=10**12)
    reference: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=300)
    request_id: UUID


class PaymentInput(TeacherPaymentInput):
    contract_id: int = Field(gt=0)
