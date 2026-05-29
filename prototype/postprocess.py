"""Vision LLM 추출 결과의 후처리.

LLM이 놓치거나 형식이 어긋난 부분을 결정론적 규칙으로 보정:
- 元号(令和·平成·昭和·大正·明治) → 서기 변환
- 全角 숫자/영문 → 半角 정규화
- 등록번호 형식 검증·정규화
- 컴플라이언스 체크 (적격청구서 6항목)
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

import jaconv

from .schema import (
    REQUIRED_FIELDS_FOR_QUALIFIED_INVOICE,
    ComplianceReport,
    DocumentSubtype,
    ExtractionMetadata,
    FieldConfidence,
    InvoiceExtraction,
    Party,
    TaxBucket,
    TaxRate,
    TaxSummary,
    Totals,
    Transaction,
)

# ─── 元号 변환 ─────────────────────────────────────────────────────────

# 元号: (원호명, 서력 시작년도)
ERA_MAP: dict[str, int] = {
    "令和": 2019,  # 令和元年 = 2019
    "平成": 1989,
    "昭和": 1926,
    "大正": 1912,
    "明治": 1868,
    "R": 2019,
    "H": 1989,
    "S": 1926,
    "T": 1912,
    "M": 1868,
}

# "令和7年4月22日" 또는 "R7.4.22" 등
ERA_DATE_PATTERN = re.compile(
    r"(令和|平成|昭和|大正|明治|R|H|S|T|M)\s*"
    r"(\d{1,2}|元)\s*[年.\-/]\s*"
    r"(\d{1,2})\s*[月.\-/]\s*"
    r"(\d{1,2})"
)

# "2025/4/22", "2025-04-22", "2025年4月22日"
WESTERN_DATE_PATTERN = re.compile(
    r"(\d{4})\s*[年.\-/]\s*(\d{1,2})\s*[月.\-/]\s*(\d{1,2})"
)


def convert_era_to_western(date_str: str) -> str | None:
    """元号 표기 → ISO 8601 (YYYY-MM-DD). 실패 시 None."""
    if not date_str:
        return None

    normalized = jaconv.z2h(date_str, kana=False, digit=True, ascii=True)

    m = ERA_DATE_PATTERN.search(normalized)
    if m:
        era, year_str, month, day = m.groups()
        year_num = 1 if year_str == "元" else int(year_str)
        western_year = ERA_MAP[era] + year_num - 1
        return f"{western_year:04d}-{int(month):02d}-{int(day):02d}"

    m = WESTERN_DATE_PATTERN.search(normalized)
    if m:
        y, mo, d = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"

    return None


# ─── 全角/半角 정규화 ────────────────────────────────────────────────

def normalize_zenkaku(text: str | None) -> str | None:
    """全角 숫자·영문·기호 → 半角. 가나는 유지."""
    if text is None:
        return None
    return jaconv.z2h(text, kana=False, digit=True, ascii=True)


# ─── 등록번호 검증 ──────────────────────────────────────────────────

REGISTRATION_NUMBER_PATTERN = re.compile(r"^T\d{13}$")


def normalize_registration_number(raw: str | None) -> str | None:
    """공백·하이픈 제거 후 형식 검증. 형식 안 맞으면 None."""
    if not raw:
        return None
    cleaned = normalize_zenkaku(raw) or ""
    cleaned = re.sub(r"[\s\-]", "", cleaned)
    cleaned = cleaned.upper()
    if REGISTRATION_NUMBER_PATTERN.match(cleaned):
        return cleaned
    return None


# ─── 메인: raw JSON → InvoiceExtraction ────────────────────────────

def postprocess(raw: dict, *, engine_name: str, image_hash: str, elapsed_ms: int) -> InvoiceExtraction:
    """LLM의 raw JSON을 검증·보정해서 InvoiceExtraction 인스턴스로 변환.

    LLM 출력이 스키마에서 약간 어긋나도 여기서 메꿔준다.
    """
    issuer_raw = raw.get("issuer", {}) or {}
    issuer = Party(
        name=normalize_zenkaku(issuer_raw.get("name")),
        registration_number=normalize_registration_number(issuer_raw.get("registration_number")),
        registration_verified=False,  # verify.py 가 나중에 채움
        address=normalize_zenkaku(issuer_raw.get("address")),
        phone=normalize_zenkaku(issuer_raw.get("phone")),
    )

    buyer_raw = raw.get("buyer", {}) or {}
    buyer = Party(
        name=normalize_zenkaku(buyer_raw.get("name")),
        registration_number=normalize_registration_number(buyer_raw.get("registration_number")),
        address=normalize_zenkaku(buyer_raw.get("address")),
        phone=normalize_zenkaku(buyer_raw.get("phone")),
    )

    tx_raw = raw.get("transaction", {}) or {}
    date_raw = tx_raw.get("date_original") or tx_raw.get("date") or ""
    converted = convert_era_to_western(date_raw) or tx_raw.get("date") or "1970-01-01"
    transaction = Transaction(
        date=converted,
        date_original=date_raw or None,
        invoice_number=normalize_zenkaku(tx_raw.get("invoice_number")),
        currency=tx_raw.get("currency", "JPY"),
    )

    line_items = []
    for item in raw.get("line_items", []) or []:
        try:
            rate_val = float(item.get("tax_rate", 0.10))
            rate = TaxRate(rate_val) if rate_val in (0.10, 0.08, 0.0) else TaxRate.STANDARD
            line_items.append({
                "description": normalize_zenkaku(item.get("description", "")) or "",
                "quantity": item.get("quantity"),
                "unit_price": item.get("unit_price"),
                "amount": float(item.get("amount", 0)),
                "tax_rate": rate,
                "is_reduced_rate": bool(item.get("is_reduced_rate", rate == TaxRate.REDUCED)),
                "reduced_rate_mark": item.get("reduced_rate_mark"),
            })
        except (ValueError, TypeError):
            continue

    tax_summary_raw = raw.get("tax_summary", {}) or {}
    tax_summary = TaxSummary(
        rate_10=TaxBucket(**(tax_summary_raw.get("rate_10") or {})),
        rate_8_reduced=TaxBucket(**(tax_summary_raw.get("rate_8_reduced") or {})),
        tax_exempt_amount=float(tax_summary_raw.get("tax_exempt_amount", 0) or 0),
    )

    totals_raw = raw.get("totals") or {}
    totals = Totals(
        subtotal_excluding_tax=float(totals_raw.get("subtotal_excluding_tax", 0) or 0),
        total_tax=float(totals_raw.get("total_tax", 0) or 0),
        total_including_tax=float(totals_raw.get("total_including_tax", 0) or 0),
    )

    # 메타데이터
    meta_raw = raw.get("metadata", {}) or {}
    conf_raw = meta_raw.get("field_confidence", {}) or {}
    metadata = ExtractionMetadata(
        ocr_engine=engine_name,
        structuring_model=meta_raw.get("structuring_model"),
        confidence_overall=float(meta_raw.get("confidence_overall", 0.0) or 0.0),
        field_confidence=FieldConfidence(**conf_raw) if conf_raw else FieldConfidence(),
        needs_human_review=bool(meta_raw.get("needs_human_review", False)),
        review_reasons=list(meta_raw.get("review_reasons", []) or []),
        source_image_hash=image_hash,
        processing_time_ms=elapsed_ms,
    )

    # 컴플라이언스 검증
    compliance = _check_compliance(issuer, buyer, transaction, line_items, tax_summary)

    subtype_raw = raw.get("document_subtype", "unknown")
    try:
        subtype = DocumentSubtype(subtype_raw)
    except ValueError:
        subtype = DocumentSubtype.UNKNOWN

    return InvoiceExtraction(
        document_id=raw.get("document_id") or str(uuid.uuid4()),
        document_subtype=subtype,
        processed_at=datetime.now(tz=timezone.utc),
        issuer=issuer,
        buyer=buyer,
        transaction=transaction,
        line_items=line_items,
        tax_summary=tax_summary,
        totals=totals,
        metadata=metadata,
        compliance=compliance,
    )


def _check_compliance(
    issuer: Party,
    buyer: Party,
    transaction: Transaction,
    line_items: list,
    tax_summary: TaxSummary,
) -> ComplianceReport:
    """적격청구서 6항목 충족 여부 판정."""
    missing: list[str] = []
    warnings: list[str] = []

    if not issuer.name:
        missing.append("issuer.name")
    if not issuer.registration_number:
        missing.append("issuer.registration_number")
    if not transaction.date or transaction.date == "1970-01-01":
        missing.append("transaction.date")
    if not line_items:
        missing.append("line_items")
    if (
        tax_summary.rate_10.taxable_amount == 0
        and tax_summary.rate_8_reduced.taxable_amount == 0
        and tax_summary.tax_exempt_amount == 0
    ):
        missing.append("tax_summary")
    if not buyer.name:
        # 영수증(레시트)에서는 수령자 정보 생략 가능하므로 경고만
        warnings.append("buyer.name absent (allowed for retail receipts)")

    is_qualified = not missing
    return ComplianceReport(
        is_qualified_invoice=is_qualified,
        missing_required_fields=missing,
        warnings=warnings,
    )
