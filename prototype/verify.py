"""国税庁 적격청구서발행사업자 공표사이트 등록번호 조회.

공식 API 엔드포인트:
    https://web-api.invoice-kohyo.nta.go.jp/

본격 사용 전 利用申込 필요. 신청 후 ID·API key 발급.
이 모듈은 일단 인터페이스만 정의하고 실제 호출은 스텁으로 두며,
필요 시 환경변수 INVOICE_API_TOKEN 으로 활성화.
"""

from __future__ import annotations

import os

import httpx

NTA_API_BASE = "https://web-api.invoice-kohyo.nta.go.jp/v1"


class VerificationResult:
    def __init__(
        self,
        registration_number: str,
        verified: bool,
        registered_name: str | None = None,
        registration_date: str | None = None,
        raw_response: dict | None = None,
        error: str | None = None,
    ) -> None:
        self.registration_number = registration_number
        self.verified = verified
        self.registered_name = registered_name
        self.registration_date = registration_date
        self.raw_response = raw_response
        self.error = error


def verify_registration_number(
    registration_number: str,
    *,
    timeout: float = 5.0,
) -> VerificationResult:
    """국세청 공표사이트에 등록번호 존재 여부 조회.

    INVOICE_API_TOKEN 환경변수가 없으면 스텁 동작(verified=False, error 기록).
    """
    token = os.environ.get("INVOICE_API_TOKEN")
    if not token:
        return VerificationResult(
            registration_number=registration_number,
            verified=False,
            error="INVOICE_API_TOKEN not set — verification skipped (stub mode)",
        )

    url = f"{NTA_API_BASE}/num"
    params = {
        "id": token,
        "number": registration_number,
        "type": "21",  # JSON 응답
        "history": "0",
    }
    try:
        r = httpx.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        return VerificationResult(
            registration_number=registration_number,
            verified=False,
            error=f"API call failed: {e}",
        )

    announcements = data.get("announcement", []) or []
    if not announcements:
        return VerificationResult(
            registration_number=registration_number,
            verified=False,
            raw_response=data,
            error="No matching registration found",
        )

    first = announcements[0]
    return VerificationResult(
        registration_number=registration_number,
        verified=True,
        registered_name=first.get("name") or first.get("name_kj"),
        registration_date=first.get("registratedDate"),
        raw_response=data,
    )
