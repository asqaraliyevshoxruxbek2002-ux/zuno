"""Joylashuvni yashirish.

Har bir foydalanuvchining o'z maxfiy siljitilgan katakchalar to'ri bor. Aniq nuqta
o'rniga katakcha markazi olinadi. Odam katakcha ichida turganda natija o'zgarmaydi,
shuning uchun ko'p so'rov yuborib o'rtachasini hisoblash aniq joyni bermaydi.
"""
import hashlib
import hmac
import math

from .config import BLUR_RADIUS_M

M_PER_DEG = 111_320
# Katakcha diagonalining yarmi radiusdan kichik: odam doimo doira ichida qoladi.
SIDE_M = BLUR_RADIUS_M * math.sqrt(2) * 0.98


def blur(secret: bytes, user_id: int, lat: float, lon: float) -> tuple[float, float]:
    digest = hmac.new(secret, str(user_id).encode(), hashlib.sha256).digest()
    off_lat = int.from_bytes(digest[:8], "big") / 2**64
    off_lon = int.from_bytes(digest[8:16], "big") / 2**64

    step_lat = SIDE_M / M_PER_DEG
    row = math.floor(lat / step_lat + off_lat)
    c_lat = (row + 0.5 - off_lat) * step_lat

    step_lon = SIDE_M / (M_PER_DEG * max(math.cos(math.radians(c_lat)), 0.01))
    col = math.floor(lon / step_lon + off_lon)
    c_lon = (col + 0.5 - off_lon) * step_lon
    return round(c_lat, 6), round(c_lon, 6)


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 2 * 6_371_000 * math.asin(min(1, math.sqrt(a)))
