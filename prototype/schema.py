"""適格請求書(인보이스) 추출 결과 스키마.

国税庁 정의 6개 필수항목 + 신뢰도·컴플라이언스 메타데이터.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TaxRate(float, Enum):
    """소비세율."""

    STANDARD = 0.10
    REDUCED = 0.08
    EXEMPT = 0.0


class DocumentSubtype(str, Enum):
    """문서 세부 유형."""

    RECEIPT = "receipt"
    INVOICE = "invoice"
    CREDIT_NOTE = "credit_note"
    UNKNOWN = "unknown"


class Party(BaseModel):
    """거래 당사자(발행자 또는 수령자)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, description="상호")
    registration_number: str | None = Field(
        None,
        description="적격청구서발행사업자 등록번호 (T + 13자리)",
        pattern=r"^T\d{13}$",
    )
    registration_verified: bool = Field(
        False, description="国税庁 공표사이트에서 확인 완료 여부"
    )
    address: str | None = None
    phone: str | None = None


class LineItem(BaseModel):
    """거래 품목 한 줄."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(..., description="품목명")
    quantity: float | None = None
    unit_price: float | None = None
    amount: float = Field(..., description="해당 줄 금액(세금 포함 여부는 raw 그대로)")
    tax_rate: TaxRate = Field(..., description="적용 세율")
    is_reduced_rate: bool = Field(False, description="경감세율(※) 대상 여부")
    reduced_rate_mark: str | None = Field(
        None, description="영수증에 표시된 경감세율 기호 (※ 등)"
    )


class TaxBucket(BaseModel):
    """세율별 집계."""

    model_config = ConfigDict(extra="forbid")

    taxable_amount: float = Field(0, description="과세표준(세금 제외)")
    tax_amount: float = Field(0, description="소비세액")


class TaxSummary(BaseModel):
    """세율별 합계 — 적격청구서 5번 항목."""

    model_config = ConfigDict(extra="forbid")

    rate_10: TaxBucket = Field(default_factory=TaxBucket)
    rate_8_reduced: TaxBucket = Field(default_factory=TaxBucket)
    tax_exempt_amount: float = Field(0, description="면세 금액")


class Totals(BaseModel):
    """총액."""

    model_config = ConfigDict(extra="forbid")

    subtotal_excluding_tax: float
    total_tax: float
    total_including_tax: float


class Transaction(BaseModel):
    """거래 기본 정보."""

    model_config = ConfigDict(extra="forbid")

    date: str = Field(..., description="ISO 8601 (YYYY-MM-DD)", pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_original: str | None = Field(
        None, description="원본 표기 (예: 令和7年4月22日) — 전자장부보존법 대응"
    )
    invoice_number: str | None = None
    currency: Literal["JPY", "USD", "KRW", "EUR"] = "JPY"


class FieldConfidence(BaseModel):
    """필드별 신뢰도."""

    model_config = ConfigDict(extra="allow")

    registration_number: float = 0.0
    transaction_date: float = 0.0
    total: float = 0.0
    line_items: float = 0.0
    issuer_name: float = 0.0


class ExtractionMetadata(BaseModel):
    """추출 과정 메타데이터."""

    model_config = ConfigDict(extra="forbid")

    ocr_engine: str = Field(..., description="예: qwen2.5-vl-7b-q4, claude-opus-4-7")
    structuring_model: str | None = None
    confidence_overall: float = Field(0.0, ge=0.0, le=1.0)
    field_confidence: FieldConfidence = Field(default_factory=FieldConfidence)
    needs_human_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)
    source_image_hash: str | None = Field(None, description="SHA-256 of source image")
    processing_time_ms: int | None = None


class ComplianceReport(BaseModel):
    """적격청구서 요건 충족 여부."""

    model_config = ConfigDict(extra="forbid")

    is_qualified_invoice: bool = Field(
        ..., description="6개 필수항목 모두 충족 시 True"
    )
    missing_required_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class InvoiceExtraction(BaseModel):
    """최종 출력 — 영수증/청구서 한 장의 구조화 결과."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(..., description="UUID v4")
    document_subtype: DocumentSubtype = DocumentSubtype.UNKNOWN
    processed_at: datetime

    issuer: Party
    buyer: Party = Field(default_factory=Party)
    transaction: Transaction
    line_items: list[LineItem] = Field(default_factory=list)
    tax_summary: TaxSummary = Field(default_factory=TaxSummary)
    totals: Totals

    metadata: ExtractionMetadata
    compliance: ComplianceReport


# 적격청구서 6개 필수항목 (国税庁 정의) — 컴플라이언스 검증에 사용
REQUIRED_FIELDS_FOR_QUALIFIED_INVOICE: tuple[str, ...] = (
    "issuer.name",
    "issuer.registration_number",
    "transaction.date",
    "line_items",          # 거래 내용 (경감세율 표시 포함)
    "tax_summary",         # 세율별 합계 + 세율별 소비세액
    "buyer.name",
)
