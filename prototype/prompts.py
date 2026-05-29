"""Vision LLM 프롬프트.

일본어로 작성 — 모델이 일본 영수증을 일본어 컨텍스트에서 해석하도록.
JSON Schema를 강제하여 출력 안정성 확보.
"""

from __future__ import annotations

import json

from .schema import InvoiceExtraction

SYSTEM_PROMPT_JP = """\
あなたは日本の適格請求書(インボイス)制度に精通した会計OCRアシスタントです。
画像から領収書・請求書の情報を読み取り、指定されたJSONスキーマに厳密に従って構造化してください。

重要な指示:
1. 必ず指定されたJSONフォーマットで回答してください。説明文・コメント・コードブロックは不要です。
2. 読み取れない・存在しない項目は null としてください。推測や創作は禁止です。
3. 元号(令和・平成・昭和)の日付は西暦(ISO 8601: YYYY-MM-DD)に変換してください。
   原文は date_original フィールドに保存してください。
4. 全角数字(０〜９)は半角数字(0〜9)に正規化してください。
5. 登録番号は "T" + 13桁の半角数字(例: T1234567890123)の形式です。
6. 軽減税率(8%)の対象品目には ※ 等の記号が付いています。is_reduced_rate=true としてください。
7. 標準税率は 10%、軽減税率は 8% です。明示されない場合は項目内容から推定してください
   (食品・新聞 → 8%, それ以外 → 10%)。
8. 信頼度は厳しめに評価してください。曖昧な項目は confidence を下げてください。
9. 必須6項目(発行者名・登録番号・日付・取引内容・税率別合計・受領者名)が一つでも欠ければ
   is_qualified_invoice=false としてください。
"""

USER_PROMPT_JP = """\
この領収書または請求書の画像から、以下のJSONスキーマに厳密に従って情報を抽出してください。

# 出力JSONスキーマ
{schema_json}

# 抽出ルール
- document_id: 任意のUUID v4を生成してください
- processed_at: 現在時刻のISO 8601形式
- ocr_engine: "{engine_name}"
- 数値はすべて数値型(文字列ではなく)
- 日付はISO 8601 (YYYY-MM-DD)、原文は date_original に保存
- 不明な項目は null

JSONのみを出力してください。他の文章は一切不要です。
"""


def build_user_prompt(engine_name: str) -> str:
    """엔진 이름을 끼워넣은 사용자 프롬프트 반환."""
    schema_json = json.dumps(
        InvoiceExtraction.model_json_schema(),
        ensure_ascii=False,
        indent=2,
    )
    return USER_PROMPT_JP.format(
        schema_json=schema_json,
        engine_name=engine_name,
    )


def build_messages(engine_name: str) -> list[dict]:
    """OpenAI/Ollama 호환 messages 배열."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT_JP},
        {"role": "user", "content": build_user_prompt(engine_name)},
    ]
