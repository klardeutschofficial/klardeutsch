import asyncio
import json
import subprocess
import sys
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

VOICE_AR = "ar-SA-HamedNeural"  # صوت عربي واضح وسلس


def shape_ar(text: str) -> str:
    if not text:
        return ""
    if HAS_ARABIC_LIBS:
        reshaped = arabic_reshaper.reshape(text)
        return get_display(reshaped)
    return text


def find_font(size: int, bold: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf" if bold else "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def wrap_text(text: str, max_chars: int = 32):
    words = text.split()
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

    font_brand = find_font(64, bold=True)
    font_badge = find_font(40, bold=True)
    font_title = find_font(54, bold=True)
    font_body = find_font(44, bold=False)
    font_small = find_font(34, bold=False)

    # شريط علوي بألوان العلم الألماني
    draw.rectangle([0, 0, WIDTH, 28], fill=(0, 0, 0))
    draw.rectangle([0, 28, WIDTH, 56], fill=RED)
    draw.rectangle([0, 56, WIDTH, 84], fill=GOLD)

    # الشعار
    draw.text((WIDTH // 2, 165), "KlarDeutsch", fill=GOLD, font=font_brand, anchor="mm")

    # شارة المستوى
    level = str(lesson_data.get("level", "A1")).upper()
    draw.rounded_rectangle([WIDTH // 2 - 110, 225, WIDTH // 2 + 110, 295], radius=35, fill=RED)
    draw.text((WIDTH // 2, 260), f"{level}", fill=WHITE, font=font_badge, anchor="mm")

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
        y += 40
        for line in wrap_text(hook, max_chars=30)[:3]:
            draw.text((WIDTH // 2, y), shape_ar(line), fill=WHITE, font=font_body, anchor="mm")
            y += 66

    # أهم 4 كلمات من الدرس
    vocab = lesson_data.get("vocabulary", [])[:4]
    if vocab:
        y += 60
        for v in vocab:
            de = v.get("de", "")
            ar = v.get("ar", "")
            draw.rounded_rectangle([120, y - 35, WIDTH - 120, y + 75], radius=22, fill=BG_COLOR)
            draw.text((WIDTH // 2, y - 2), de, fill=GOLD, font=find_font(42, bold=True), anchor="mm")
            draw.text((WIDTH // 2, y + 44), shape_ar(ar), fill=MUTED, font=font_small, anchor="mm")
            y += 130

    # دعوة لاتخاذ إجراء في الأسفل
    lesson_id = lesson_data.get("lessonId", "")
    draw.text((WIDTH // 2, 1650), shape_ar("اختبر نفسك الآن على الموقع!"), fill=WHITE, font=font_body, anchor="mm")
    draw.text((WIDTH // 2, 1735), f"klardeutsch/?lesson={lesson_id}", fill=GOLD, font=font_small, anchor="mm")

    img.save(out_png)
    print(f"Saved slide: {out_png}")


async def generate_audio(text: str, out_mp3: Path):
    communicate = edge_tts.Communicate(text=text, voice=VOICE_AR, rate="+5%")
    await communicate.save(str(out_mp3))
    print(f"Saved audio: {out_mp3}")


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

    shorts = lesson_data.get("shortsScript", {})
    narration = " ".join(filter(None, [
        shorts.get("hook", ""),
        shorts.get("script", ""),
    ])).strip()

    if not narration:
        raise ValueError(f"No shortsScript found in {lesson_path}")

    out_dir = Path("shorts")
    out_dir.mkdir(exist_ok=True)
    out_png = out_dir / f"{lesson_id}.png"
    out_mp3 = out_dir / f"{lesson_id}.mp3"
    out_mp4 = out_dir / f"{lesson_id}.mp4"

    create_slide(lesson_data, out_png)
    asyncio.run(generate_audio(narration, out_mp3))
    build_video(out_png, out_mp3, out_mp4)


if __name__ == "__main__":
    main()
