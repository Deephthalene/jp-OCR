# jp-OCR — 日本適格請求書 OCR エンジン

일본 적격청구서(인보이스) 제도 대응 OCR·구조화 엔진. 영수증/청구서 이미지를 받아 国税庁 정의 6개 필수항목을 포함한 구조화된 JSON으로 변환합니다.

> **저장소:** https://github.com/Deephthalene/jp-OCR.git
>
> **위치:** 최종 SaaS 제품의 **OCR 처리 서버(워커)** 컴포넌트.
> 프론트엔드·인증·결제·멀티테넌시 등은 별도 레포에서 다룹니다.

---

## 🎯 이 레포가 다루는 범위

```
[사용자 SaaS 화면]                    ← 별도 (다른 레포)
        │ 이미지 업로드
        ▼
[API Gateway / 인증·과금]             ← 별도
        │
        ▼
[작업 큐 (RabbitMQ / Redis Queue)]    ← 별도
        │
        ▼
┌──────────────────────────────┐
│  ★ jp-OCR (이 레포) ★        │
│  - Vision LLM 호출            │
│  - JSON 스키마 강제           │
│  - 元号·全角 후처리           │
│  - 国税庁 등록번호 검증       │
│  → 구조화된 JSON 반환         │
└──────────────────────────────┘
        │
        ▼
[DB 저장 / 회계 시스템 연동]          ← 별도
```

이 모듈은 **단일 책임**: 영수증 이미지 → 검증된 구조화 데이터.

---

## 🏗️ 아키텍처

```
영수증 이미지
    ↓
extractor.py    Vision LLM (Ollama Qwen2.5-VL or Claude API)
    ↓ raw JSON
postprocess.py  元号 변환, 全角 정규화, 컴플라이언스 검증
    ↓ InvoiceExtraction (Pydantic)
verify.py       国税庁 등록번호 조회 (선택)
    ↓
최종 JSON
```

### 백엔드 — 로컬 전용
- **OllamaExtractor**: 로컬 GPU (Qwen2.5-VL-7B Q4). RTX 5070 12GB 타겟.
- 외부 API 호출 없음. 모든 이미지·텍스트가 GPU 안에서만 처리됨 → **データ国内完結** 보장.

---

## 🚀 환경 세팅 (RTX 5070 12GB 기준)

### 1. Python 환경

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Ollama 설치 + 모델 다운로드

[Ollama 다운로드](https://ollama.com/download/windows) → 설치 후:

```powershell
ollama pull qwen2.5vl:7b
ollama serve   # 백그라운드로 11434 포트에서 대기
```

GPU 인식 확인:
```powershell
ollama ps
# NAME             SIZE    PROCESSOR
# qwen2.5vl:7b     ~6 GB   100% GPU
```

### 3. (선택) 国税庁 인보이스 Web-API 토큰

[적격청구서발행사업자 公表サイト Web-API 利用申込](https://www.invoice-kohyo.nta.go.jp/web-api/)

```powershell
$env:INVOICE_API_TOKEN = "발급받은_토큰"
```

---

## 🧪 사용법

### CLI

```powershell
# 기본
python -m prototype.cli extract samples\receipt_001.jpg

# 등록번호 国税庁 조회 포함
python -m prototype.cli extract samples\receipt_001.jpg --verify

# 결과 저장
python -m prototype.cli extract samples\receipt_001.jpg --output output\001.json

# 모델 override (예: Q8 양자화 버전)
python -m prototype.cli extract samples\receipt_001.jpg --model qwen2.5vl:7b-q8_0
```

### 출력 스키마 확인

```powershell
python -m prototype.cli schema > schema.json
```

### Python 모듈로 직접 사용

```python
from pathlib import Path
from prototype.extractor import get_extractor
from prototype.postprocess import postprocess

extractor = get_extractor("ollama")
result = extractor.extract(Path("samples/receipt_001.jpg"))
invoice = postprocess(
    result.raw_json,
    engine_name=result.engine_name,
    image_hash=result.image_hash,
    elapsed_ms=result.elapsed_ms,
)
print(invoice.model_dump_json(indent=2))
```

---

## 📋 출력 스키마 (요약)

国税庁 적격청구서 6개 필수항목 + 신뢰도·컴플라이언스 메타데이터.

| 필드 | 설명 |
|---|---|
| `issuer.name` / `issuer.registration_number` | ① 발행자 상호 + 등록번호 (T+13자리) |
| `transaction.date` / `date_original` | ② 거래 연월일 (서기 + 원문 元号 보존) |
| `line_items[]` | ③ 거래 내용 + 경감세율 표시 |
| `tax_summary.rate_10` / `rate_8_reduced` | ④⑤ 세율별 합계 + 세율별 소비세액 |
| `buyer.name` | ⑥ 수령자 상호 |
| `compliance.is_qualified_invoice` | 6항목 모두 충족 시 True |
| `metadata.field_confidence` | 필드별 신뢰도 (사람 검토 우선순위) |

전체 스키마는 `prototype/schema.py` 또는 `python -m prototype.cli schema` 참고.

---

## 🗺️ 로드맵

| Phase | 내용 | 상태 |
|---|---|---|
| **0** | 스키마·프롬프트·CLI 골격 | ✅ 완료 |
| **1** | 샘플 영수증 50~100장 수집·라벨링 | 🔄 진행 |
| **2** | Qwen2.5-VL 정확도 측정 + 프롬프트 튜닝 | ⏳ |
| **3** | FastAPI 래핑 (워커 서비스화) | ⏳ |
| **4** | RabbitMQ/Redis Queue 통합 | ⏳ |
| **5** | 国税庁 Web-API 통합 (실 등록 후) | ⏳ |
| **6** | さくらのクラウド GPU 인스턴스 배포 | ⏳ |
| **7** | 자체 데이터로 Qwen2.5-VL Fine-tuning | ⏳ |

---

## 📂 폴더 구조

```
jp-OCR/
├── .gitignore
├── README.md
├── requirements.txt
├── prototype/
│   ├── __init__.py
│   ├── schema.py        # Pydantic 출력 스키마
│   ├── prompts.py       # 일본어 Vision LLM 프롬프트
│   ├── extractor.py     # Ollama / Claude 백엔드
│   ├── postprocess.py   # 元号·全角 보정, 컴플라이언스 검증
│   ├── verify.py        # 国税庁 등록번호 조회
│   └── cli.py           # CLI 진입점
└── samples/             # 영수증 샘플 (git 제외 — 개인정보)
    └── .gitkeep
```

---

## ⚠️ 주의

- `samples/` 폴더는 `.gitignore`에 포함되어 있습니다. 영수증에는 개인정보·거래정보가 있을 수 있으므로 절대 커밋하지 마세요.
- 환경변수(`INVOICE_API_TOKEN`)는 `.env` 파일로도 관리 가능하며 `.env`는 `.gitignore`에 포함되어 있습니다.
- **데이터 주권**: 이 엔진은 외부 API를 호출하지 않습니다. 영수증 이미지가 회사 외부 서버로 절대 나가지 않습니다 (国税庁 Web-API 토큰 사용 시에만 등록번호 13자리만 전송).
