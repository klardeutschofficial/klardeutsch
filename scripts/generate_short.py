import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import edge_tts
from PIL import Image, ImageDraw, ImageFont

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    HAS_ARABIC_LIBS = True
except ImportError:
    HAS_ARABIC_LIBS = False


WIDTH, HEIGHT = 1080, 1920
BG_COLOR = (15, 23, 42)        # #0F172A
CARD_COLOR = (30, 41, 59)      # #1E293B
GOLD = (255, 206, 0)           # #FFCE00
RED = (230, 0, 0)              # #E60000
WHITE = (255, 255, 255)
MUTED = (203, 213, 225)        # #CBD5E1

# إعدادات قابلة للتبديل مستقبلاً عبر متغيرات البيئة
TTS_PROVIDER = os.environ.get("TTS_PROVIDER", "edge").lower()
VOICE_AR = os.environ.get("VOICE_AR", "ar-SA-HamedNeural")
VOICE_DE = os.environ.get("VOICE_DE", "de-DE-ConradNeural")
RATE_AR = "+0%"
RATE_DE = "-12%"  # أبطأ قليلاً لوضوح مخارج الحروف الألمانية للمبتدئين

ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+")
GERMAN_RE = re.compile(r"[A-Za-zÄÖÜäöüß]+")

# إزالة الإيموجي والرموز التي تظهر كمربعات [] أو تسبب توقفاً غريباً في الصوت
EMOJI_RE = re.compile(
    "["
    "\U0001F600-\U0001F64F"
    "\U0001F300-\U0001F5FF"
    "\U0001F680-\U0001F6FF"
    "\U0001F1E0-\U0001F1FF"
    "\U00002700-\U000027BF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "\u2600-\u26FF"
    "\u200d"
    "\ufe0f"
    "]+",
    flags=re.UNICODE,
)


def clean_display_text(text: str) -> str:
    if not text:
        return ""
    text = EMOJI_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clean_tts_text(text: str) -> str:
    text = clean_display_text(text)
    text = text.replace("|", " ، ").replace("/", " أو ")
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_~`#]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def shape_ar(text: str) -> str:
    text = clean_display_text(text)
    if not text:
        return ""
    if HAS_ARABIC_LIBS and ARABIC_RE.search(text):
        reshaped = arabic_reshaper.reshape(text)
        return get_display(reshaped)
    return text


def find_font(size: int, bold: bool = False, prefer_arabic: bool = False):
    ar_candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf" if bold else "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    latin_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf" if bold else "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    candidates = ar_candidates if prefer_arabic else latin_candidates
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def wrap_text(text: str, max_chars: int = 30):
    words = clean_display_text(text).split()
    lines, current = [], []
    for w in words:
        if sum(len(x) for x in current) + len(current) + len(w) <= max_chars:
            current.append(w)
        else:
            if current:
                lines.append(" ".join(current))
            current = [w]
    if current:
        lines.append(" ".join(current))
    return lines


def create_slide(lesson_data: dict, out_png: Path):
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img)

    font_brand = find_font(64, bold=True, prefer_arabic=False)
    font_badge = find_font(40, bold=True, prefer_arabic=False)
    font_title = find_font(52, bold=True, prefer_arabic=True)
    font_body = find_font(42, bold=False, prefer_arabic=True)
    font_de = find_font(42, bold=True, prefer_arabic=False)
    font_small = find_font(34, bold=False, prefer_arabic=True)
    font_url = find_font(32, bold=False, prefer_arabic=False)

    # شريط علوي بألوان العلم الألماني
    draw.rectangle([0, 0, WIDTH, 28], fill=(0, 0, 0))
    draw.rectangle([0, 28, WIDTH, 56], fill=RED)
    draw.rectangle([0, 56, WIDTH, 84], fill=GOLD)

    # الشعار
    draw.text((WIDTH // 2, 165), "KlarDeutsch", fill=GOLD, font=font_brand, anchor="mm")

    # شارة المستوى
    level = str(lesson_data.get("level", "A1")).upper()
    draw.rounded_rectangle([WIDTH // 2 - 110, 225, WIDTH // 2 + 110, 295], radius=35, fill=RED)
    draw.text((WIDTH // 2, 260), level, fill=WHITE, font=font_badge, anchor="mm")

    # بطاقة المحتوى الرئيسية
    draw.rounded_rectangle([70, 360, WIDTH - 70, 1520], radius=45, fill=CARD_COLOR, outline=GOLD, width=4)

    shorts = lesson_data.get("shortsScript", {})
    title = shorts.get("title") or lesson_data.get("title", "درس ألمانية جديد")
    hook = shorts.get("hook", "")

    # عنوان الفيديو
    y = 470
    for line in wrap_text(title, max_chars=24)[:3]:
        draw.text((WIDTH // 2, y), shape_ar(line), fill=GOLD, font=font_title, anchor="mm")
        y += 80

    # خطّاف قصير
    if hook:
        y += 35
        for line in wrap_text(hook, max_chars=30)[:3]:
            draw.text((WIDTH // 2, y), shape_ar(line), fill=WHITE, font=font_body, anchor="mm")
            y += 64

    # أهم 4 كلمات من الدرس
    vocab = lesson_data.get("vocabulary", [])[:4]
    if vocab:
        y += 55
        for v in vocab:
            de = clean_display_text(v.get("de", ""))
            ar = clean_display_text(v.get("ar", ""))
            draw.rounded_rectangle([120, y - 35, WIDTH - 120, y + 75], radius=22, fill=BG_COLOR)
            draw.text((WIDTH // 2, y - 2), de, fill=GOLD, font=font_de, anchor="mm")
            draw.text((WIDTH // 2, y + 44), shape_ar(ar), fill=MUTED, font=font_small, anchor="mm")
            y += 130

    # دعوة لاتخاذ إجراء في الأسفل
    lesson_id = lesson_data.get("lessonId", "")
    draw.text((WIDTH // 2, 1650), shape_ar("اختبر نفسك الآن على الموقع!"), fill=WHITE, font=font_body, anchor="mm")
    draw.text((WIDTH // 2, 1735), f"klardeutsch/?lesson={lesson_id}", fill=GOLD, font=font_url, anchor="mm")

    img.save(out_png)
    print(f"Saved slide: {out_png}")


def split_bilingual_segments(text: str) -> list[tuple[str, str]]:
    """
    يقسّم النص تلقائياً إلى مقاطع: ('ar', نص عربي) أو ('de', نص ألماني)
    حتى يُقرأ كل جزء بصوته الأصلي بدون تداخل أو تشويه في النطق.
    """
    text = clean_tts_text(text)
    if not text:
        return []

    tokens = text.split()
    segments: list[tuple[str, str]] = []
    current_lang = None
    current_words: list[str] = []

    for tok in tokens:
        has_ar = bool(ARABIC_RE.search(tok))
        has_de = bool(GERMAN_RE.search(tok))

        if has_de and not has_ar:
            lang = "de"
        elif has_ar:
            lang = "ar"
        else:
            lang = current_lang or "ar"

        if current_lang is None:
            current_lang = lang
            current_words.append(tok)
        elif lang == current_lang:
            current_words.append(tok)
        else:
            segments.append((current_lang, " ".join(current_words)))
            current_lang = lang
            current_words = [tok]

    if current_words:
        segments.append((current_lang or "ar", " ".join(current_words)))

    return segments


async def synthesize_edge_segment(lang: str, text: str, out_file: Path):
    voice = VOICE_DE if lang == "de" else VOICE_AR
    rate = RATE_DE if lang == "de" else RATE_AR
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_file))


def generate_bilingual_audio_edge(segments: list[tuple[str, str]], out_mp3: Path):
    if not segments:
        raise ValueError("No valid text segments to synthesize.")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        part_files: list[Path] = []

        # وقفة قصيرة (0.28 ثانية) لفصل الانتقال بين العربية والألمانية بوضوح
        silence_file = tmp_path / "silence.mp3"
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", "anullsrc=r=24000:cl=mono",
                "-t", "0.28",
                "-c:a", "libmp3lame", "-b:a", "128k",
                str(silence_file),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        async def run_all():
            for idx, (lang, text) in enumerate(segments):
                seg_file = tmp_path / f"seg_{idx:03d}_{lang}.mp3"
                await synthesize_edge_segment(lang, text, seg_file)
                if seg_file.exists() and seg_file.stat().st_size > 0:
                    part_files.append(seg_file)
                    if idx < len(segments) - 1:
                        part_files.append(silence_file)

        asyncio.run(run_all())

        if not part_files:
            raise RuntimeError("No audio segments were generated.")

        concat_list = tmp_path / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.as_posix()}'" for p in part_files),
            encoding="utf-8",
        )

        subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "concat", "-safe", "0",
                "-i", str(concat_list),
                "-c:a", "libmp3lame", "-b:a", "192k",
                str(out_mp3),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    print(f"Saved bilingual audio ({len(segments)} segments): {out_mp3}")


def generate_audio(lesson_data: dict, out_mp3: Path):
    shorts = lesson_data.get("shortsScript", {})
    narration = " ".join(filter(None, [
        shorts.get("hook", ""),
        shorts.get("script", ""),
    ])).strip()

    if not narration:
        raise ValueError("No shortsScript found in lesson data.")

    if TTS_PROVIDER == "edge":
        segments = split_bilingual_segments(narration)
        generate_bilingual_audio_edge(segments, out_mp3)
    else:
        raise NotImplementedError(
            f"TTS_PROVIDER='{TTS_PROVIDER}' is not configured yet. Use 'edge' for now."
        )


def build_video(image_path: Path, audio_path: Path, out_mp4: Path):
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(image_path),
        "-i", str(audio_path),
        "-c:v", "libx264",
        "-tune", "stillimage",
        "-c:a", "aac",
        "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-shortest",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True)
    print(f"Saved video: {out_mp4}")


def validate_outputs(audio_path: Path, video_path: Path):
    """بوابة فحص سريعة (QA) للتأكد من سلامة الملفات قبل رفعها."""
    if not audio_path.exists() or audio_path.stat().st_size < 10_000:
        raise RuntimeError("QA Failed: audio file is missing or too small.")
    if not video_path.exists() or video_path.stat().st_size < 50_000:
        raise RuntimeError("QA Failed: video file is missing or too small.")
    print(
        f"QA Passed! Audio: {audio_path.stat().st_size // 1024} KB | "
        f"Video: {video_path.stat().st_size // 1024} KB"
    )


def get_latest_lesson_file(lessons_dir: Path) -> Path:
    files = sorted(
        lessons_dir.glob("*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not files:
        raise FileNotFoundError("No lesson JSON files found in lessons/")
    return files[0]


def main():
    if len(sys.argv) > 1:
        lesson_path = Path(sys.argv[1])
    else:
        lesson_path = get_latest_lesson_file(Path("lessons"))

    print(f"Processing lesson for Short: {lesson_path}")
    lesson_data = json.loads(lesson_path.read_text(encoding="utf-8"))
    lesson_id = lesson_data.get("lessonId", lesson_path.stem)

    out_dir = Path("shorts")
    out_dir.mkdir(exist_ok=True)
    out_png = out_dir / f"{lesson_id}.png"
    out_mp3 = out_dir / f"{lesson_id}.mp3"
    out_mp4 = out_dir / f"{lesson_id}.mp4"

    create_slide(lesson_data, out_png)
    generate_audio(lesson_data, out_mp3)
    build_video(out_png, out_mp3, out_mp4)
    validate_outputs(out_mp3, out_mp4)


if __name__ == "__main__":
    main()
