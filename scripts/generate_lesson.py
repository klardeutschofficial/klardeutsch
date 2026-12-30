import json
import os
import re
import time
import urllib.request
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
SPREADSHEET_ID = os.environ["SPREADSHEET_ID"]
GOOGLE_CREDENTIALS = json.loads(os.environ["GOOGLE_CREDENTIALS"])

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def get_sheet():
    creds = Credentials.from_service_account_info(
        GOOGLE_CREDENTIALS, scopes=SCOPES
    )
    client = gspread.authorize(creds)
    return client.open_by_key(SPREADSHEET_ID).sheet1


def get_available_models() -> list[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    models = []
    for m in data.get("models", []):
        if "generateContent" in m.get("supportedGenerationMethods", []):
            name = m["name"].replace("models/", "")
            if "tts" not in name and "image" not in name:
                models.append(name)

    preferred = []
    for key in ("flash-lite", "flash", "gemini"):
        for name in models:
            if key in name and name not in preferred:
                preferred.append(name)

    print("Available models (ordered):", preferred)
    if not preferred:
        raise RuntimeError("No compatible Gemini models found for this API key.")
    return preferred


def call_gemini(lesson_id: str, level: str, topic: str) -> dict:
    models = get_available_models()
    is_exam = lesson_id.lower().endswith("exam")

    if is_exam:
        task_instruction = f"""Create a comprehensive {level} final exam (Abschlussprüfung) for the "KlarDeutsch" YouTube channel.
- lessonId: "{lesson_id}"
- level: "{level}"
- topic: "{topic}"

Include:
- 6 key review vocabulary items/phrases for this level.
- 20 comprehensive quiz questions covering vocabulary, grammar, and short reading comprehension for level {level}.
- A motivating shortsScript challenging viewers to test their {level} level on the website."""
    else:
        task_instruction = f"""Create a {level} German lesson and interactive quiz for the "KlarDeutsch" YouTube channel.
- lessonId: "{lesson_id}"
- level: "{level}"
- topic: "{topic}"

Include 6 vocabulary items and 5 quiz questions."""

    prompt = f"""You are an expert German teacher for the "KlarDeutsch" YouTube channel.
{task_instruction}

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
    "description": "وصف قصير للفيديو مع رابط الموقع التفاعلي https://klardeutschofficial.github.io/klardeutsch/?lesson={lesson_id}",
    "hashtags": "#تعلم_الألمانية #KlarDeutsch #الألمانية_للمبتدئين #{level}"
  }}
}}"""

    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }).encode("utf-8")

    last_error = None
    for model_name in models[:5]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
        for attempt in range(1, 3):
            try:
                print(f"Trying model: {model_name} (attempt {attempt})")
                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))

                raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                cleaned = re.sub(r"```json|```", "", raw_text).strip()
                lesson = json.loads(cleaned)

                quiz = lesson.get("quiz", [])
                expected_min = 15 if is_exam else 5
                if not isinstance(quiz, list) or len(quiz) < expected_min:
                    raise ValueError(
                        f"Quiz too short: got {len(quiz)} questions, expected at least {expected_min}."
                    )
                return lesson
            except Exception as e:
                last_error = e
                print(f"Failed with {model_name} (attempt {attempt}): {e}")
                time.sleep(5)

    raise RuntimeError(f"All Gemini models failed. Last error: {last_error}")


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

    lesson_id = str(target_record["lessonId"]).strip()
    level = str(target_record["level"]).strip()
    topic = str(target_record["topic"]).strip()
    print(f"Generating lesson: {lesson_id} ({topic})")

    lesson_data = call_gemini(lesson_id, level, topic)

    lessons_dir = Path("lessons")
    lessons_dir.mkdir(exist_ok=True)
    output_file = lessons_dir / f"{lesson_id}.json"
    output_file.write_text(
        json.dumps(lesson_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    shorts = lesson_data.get("shortsScript", {})
    shorts_text = (
        f"العنوان: {shorts.get('title', '')}\n\n"
        f"الخطّاف: {shorts.get('hook', '')}\n\n"
        f"السكربت:\n{shorts.get('script', '')}\n\n"
        f"الوصف:\n{shorts.get('description', '')}\n{shorts.get('hashtags', '')}"
    )

    sheet.update_cell(target_row_index, 4, "done")
    sheet.update_cell(target_row_index, 6, shorts_text)
    print(f"Saved {output_file} and updated row {target_row_index} to done.")


if __name__ == "__main__":
    main()
