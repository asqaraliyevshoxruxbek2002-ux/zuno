"""Profil rasmi: tekshirish va qayta yozish."""
import io
import warnings

from PIL import Image, ImageOps

MAX_BYTES = 2_000_000
MAX_SIDE = 4096
SIDE = 320


def normalize(data: bytes) -> bytes | None:
    """Kvadrat JPEG qaytaradi. Qayta yozilgani uchun suratdagi GPS va boshqa
    yashirin ma'lumotlar o'chadi. Rasm bo'lmasa None."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            img = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
            if max(img.size) > MAX_SIDE:
                return None
            img = ImageOps.fit(ImageOps.exif_transpose(img).convert("RGB"), (SIDE, SIDE))
    except Exception:  # Pillow buzuq faylda turli xatolar beradi
        return None
    clean = Image.new("RGB", img.size)
    clean.paste(img)
    out = io.BytesIO()
    clean.save(out, "JPEG", quality=85)
    return out.getvalue()
