"""Generate a multi-resolution .ico icon for Qwen4 Local Antigravity."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_ICO = ROOT_DIR / "assets" / "qwen4_local.ico"


def main() -> int:
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark IDE-style background (#0F172A) with a subtle border (#334155)
    pad = 24
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=104,
        fill=(15, 23, 42, 255),
        outline=(51, 65, 85, 255),
        width=10,
    )

    # Anillo geometrico azul/violeta
    ring_pad = 66
    draw.arc(
        [ring_pad, ring_pad, size - ring_pad, size - ring_pad],
        start=210,
        end=40,
        fill=(59, 130, 246, 255),
        width=18,
    )
    draw.arc(
        [ring_pad, ring_pad, size - ring_pad, size - ring_pad],
        start=45,
        end=205,
        fill=(139, 92, 246, 255),
        width=18,
    )

    # Marca central "Q4"
    font = None
    for font_path in (
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/consolab.ttf",
    ):
        try:
            font = ImageFont.truetype(font_path, 204)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()

    text = "Q4"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (size - tw) / 2 - bbox[0]
    ty = (size - th) / 2 - bbox[1] - 6
    draw.text((tx, ty), text, fill=(241, 245, 249, 255), font=font)

    # Glowing cyan dot in the upper-right corner of the ring
    draw.ellipse([360, 96, 404, 140], fill=(56, 189, 248, 255))

    OUT_ICO.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        OUT_ICO,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f"Icono generado: {OUT_ICO}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
