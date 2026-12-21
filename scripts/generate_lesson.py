import json
import os
import re
import urllib.request
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
SPREADSHEET_ID = os.environ["SPREADSHEET_ID"]
GOOGLE_CREDENTIALS = json.loads(os.environ["GOOGLE_CREDENTIALS"])

SCOPES = [
    "[https://www.googleapis.com/auth/spreadsheets](https://www.googleapis.com/auth/spreadsheets)",
    "[https://www.googleapis.com/auth/drive](https://www.googleapis.com/auth/drive)",
]


def get_sheet():
    creds = Credentials.from_service_account_info(
        GOOGLE_CREDENTIALS, scopes=SCOPES
    )
    client = gspread.authorize(creds)
    return client.open_by_key(SPREADSHEET_ID).sheet1


def get_available_model() -> str:
    url = f"[https://generativelanguage.googleapis.com/v1beta/models?key=](https://generativelanguage.googleapis.com/v1beta/models?key=){GEMINI_API_KEY}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    models = []
    for m in data.get("models", []):
        if "generateContent" in m.get("supportedGenerationMethods", []):
            name = m["name"].replace("models/", "")
            models.append(name)

    print("Available models:", models)
    for preferred in ("flash-lite", "flash", "gemini"):
        for name in models:
            if preferred in name and "tts" not in name and "image" not in name:
                return name
    if models:
        return models[0]
    raise RuntimeError("No compatible Gemini models found for this API key.")


def call_gemini(lesson_id: str, level: str, topic: str) -> dict:
    model_name = get_available_model()
    print(f"Using model: {model_name}")

    prompt = f"""You are an expert German teacher for the "KlarDeutsch" YouTube channel.
Create a {level} German lesson and interactive quiz for the following curriculum item:
- lessonId: "{lesson_id}"
- level: "{level}"
- topic: "{topic}"

Return ONLY a valid JSON object (no markdown fences, no extra text) with this exact structure:
{{
  "lessonId": "{lesson_id}",
  "level": "{level}",
  "title": "العنوان بالعربية | Title in German",
  "videoScript": {{
    "intro": "مقدمة قصيرة بالعربية مع ترحيب لقناة KlarDeutsch"
  }},
  "vocabulary": [
    {{
      "de": "German word or phrase",
      "ar": "المعنى بالعربية",
      "exampleDe": "Simple example sentence in German.",
      "exampleAr": "ترجمة المثال بالعربية."
    }}
  ],
  "quiz": [
    {{
      "question": "سؤال واضح بالعربية يختبر الكلمة أو القاعدة الألمانية",
      "options": ["Option 1", "Option 2", "Option 3", "Option 4"],
      "answerIndex": 0
    }}
  ],
  "shortsScript": {{
    "title": "عنوان جذاب باللغة العربية مع الكلمة الألمانية (أقل من 60 حرفاً)",
    "hook": "جملة خطّافة لأول 3 ثوانٍ تجذب المشاهد",
    "script": "نص الفيديو كاملاً جاهز للقراءة والتصوير (45-60 ثانية، يدمج الشرح العربي مع النطق الألماني الواضح)",
    "description": "وصف قصير للفيديو مع رابط الموقع التفاعلي [https://klardeutschofficial.github.io/klardeutsch/?lesson=](https://klardeutschofficial.github.io/klardeutsch/?lesson=){lesson_id}",
    "hashtags": "#تعلم_الألمانية #KlarDeutsch #الألمانية_للمبتدئين #{level}"
  }}
}}

Include 6 vocabulary items and 5 quiz questions."""

    url = f"[https://generativelanguage.googleapis.com/v1beta/models/](https://generativelanguage.googleapis.com/v1beta/models/){model_name}:generateContent?key={GEMINI_API_KEY}"
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    cleaned = re.sub(r"```json|```", "", raw_text).strip()
    return json.loads(cleaned)


def main():
    sheet = get_sheet()
    rows = sheet.get_all_records()

    target_row_index = None
    target_record = None
    for idx, row in enumerate(rows, start=2):
        if str(row.get("status", "")).strip().lower() == "pending":
            target_row_index = idx
            target_record = row
            break

    if not target_record:
        print("No pending lessons found.")
        return
