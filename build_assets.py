from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent
BG = "#F7F5F0"
INK = "#1D2843"
MUTED = "#4E5B71"


def build_assets():
    with Image.open(ROOT / "封面.jpg") as file:
        cover = ImageOps.exif_transpose(file).convert("RGB")

    icon = ImageOps.fit(cover, (256, 256), Image.Resampling.LANCZOS, centering=(0.67, 0.42))
    mask = Image.new("L", icon.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 255, 255), radius=50, fill=255)
    icon.putalpha(mask)
    icon.save(ROOT / "app_icon.png")
    icon.save(ROOT / "app_icon.ico", sizes=[(i, i) for i in (16, 24, 32, 48, 64, 128, 256)])

    splash = Image.new("RGB", (530, 294), BG)
    splash.paste(cover, (5, 5))
    draw = ImageDraw.Draw(splash)
    title_font = ImageFont.truetype("msyhbd.ttc", 35)
    text_font = ImageFont.truetype("msyh.ttc", 16)
    credit_font = ImageFont.truetype("segoeui.ttf", 13)
    draw.text((320, 92), "体育强鲸", font=title_font, fill=INK)
    draw.text((322, 150), "正在启动…", font=text_font, fill=MUTED)
    draw.text((322, 249), "Maded by Jsuperster", font=credit_font, fill=MUTED)
    splash.save(ROOT / "splash.png")

    wizard = Image.new("RGB", (164, 314), BG)
    wizard.paste(ImageOps.fit(cover, (164, 167), Image.Resampling.LANCZOS), (0, 57))
    draw = ImageDraw.Draw(wizard)
    draw.text((82, 250), "体育强鲸", font=ImageFont.truetype("msyhbd.ttc", 21),
              anchor="mm", fill=INK)
    draw.text((82, 279), "Maded by Jsuperster", font=credit_font, anchor="mm", fill=MUTED)
    (ROOT / "build").mkdir(exist_ok=True)
    wizard.save(ROOT / "build" / "wizard_cover.bmp")


if __name__ == "__main__":
    build_assets()
