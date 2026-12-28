"""Live Telegram PFP Composite Card Engine (Marriage, Divorce, Leaderboard #1 Champion) + HTML Mentions.

Composites real Telegram profile photos into pixel-exact circular frames on Owner-configured templates
(via /owner -> Change Images -> Marry / Divorce / Leaderboard). Works gracefully even if Pillow is absent
or a user's PFP is hidden (renders a sleek dark crimson-gold monogram badge instead).
"""

from __future__ import annotations

import asyncio
import html
import io
import logging
from typing import Any

logger = logging.getLogger(__name__)

# Pixel-measured normalized circle slots: (cx_ratio, cy_ratio, radius_over_height)
TEMPLATE_SLOTS: dict[str, list[tuple[float, float, float]]] = {
    "marry": [
        (0.2033, 0.5000, 0.2585),  # Left circle (Proposer / Partner A)
        (0.7964, 0.5011, 0.2585),  # Right circle (Partner B)
    ],
    "divorce": [
        (0.1986, 0.5032, 0.2520),  # Left circle (User A)
        (0.8014, 0.5032, 0.2520),  # Right circle (User B)
    ],
    "leaderboard": [
        (0.4994, 0.5680, 0.2285),  # Center #1 Champion circle
    ],
}

# In-memory cache of downloaded template bytes keyed by Telegram file_id (fast <50ms renders)
_TEMPLATE_CACHE: dict[str, bytes] = {}


def mention_html(user_id: int | str, name: str = "User") -> str:
    """Clickable Telegram mention that works for EVERY user — even users WITHOUT an @username."""
    safe = html.escape((name or "User").strip() or "User")
    return f'<a href="tg://user?id={user_id}">{safe}</a>'


async def _fetch_file_bytes(bot: Any, file_id: str) -> bytes | None:
    if not file_id:
        return None
    if file_id in _TEMPLATE_CACHE:
        return _TEMPLATE_CACHE[file_id]
    try:
        tg_file = await bot.get_file(file_id)
        raw = bytes(await tg_file.download_as_bytearray())
        if raw:
            if len(_TEMPLATE_CACHE) > 20:
                _TEMPLATE_CACHE.clear()
            _TEMPLATE_CACHE[file_id] = raw
            return raw
    except Exception as exc:
        logger.debug("Template download failed (%s): %s", file_id, exc)
    return None


async def _fetch_user_pfp_bytes(bot: Any, user_id: int) -> bytes | None:
    if not user_id or user_id <= 0:
        return None
    try:
        photos = await bot.get_user_profile_photos(user_id=user_id, limit=1)
        if photos and photos.photos and photos.photos[0]:
            best = photos.photos[0][-1]
            tg_file = await bot.get_file(best.file_id)
            return bytes(await tg_file.download_as_bytearray())
    except Exception as exc:
        logger.debug("PFP fetch skipped for user %s: %s", user_id, exc)
    return None


def _make_monogram_avatar(name: str, diameter: int):
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGBA", (diameter, diameter), (24, 12, 18, 255))
    draw = ImageDraw.Draw(img)
    # Subtle dark crimson inner glow
    for step in range(12, 0, -1):
        pad = int(diameter * (1 - step / 14) / 2)
        r_col = 28 + step * 7
        g_col = 10 + step * 2
        b_col = 16 + step * 3
        draw.ellipse((pad, pad, diameter - pad, diameter - pad), fill=(r_col, g_col, b_col, 255))

    initial = ((name or "U").strip()[:1] or "U").upper()
    font = None
    font_size = max(24, int(diameter * 0.44))
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/system/fonts/Roboto-Bold.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    ):
        try:
            font = ImageFont.truetype(path, font_size)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), initial, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (diameter - tw) // 2 - bbox[0]
    ty = (diameter - th) // 2 - bbox[1]
    draw.text((tx, ty), initial, fill=(245, 215, 145, 255), font=font)
    return img


def _crop_circle_avatar(pfp_bytes: bytes | None, fallback_name: str, diameter: int):
    from PIL import Image, ImageDraw

    if pfp_bytes:
        try:
            src = Image.open(io.BytesIO(pfp_bytes)).convert("RGBA")
            sw, sh = src.size
            side = min(sw, sh)
            left = (sw - side) // 2
            top = (sh - side) // 2
            src = src.crop((left, top, left + side, top + side))
            src = src.resize((diameter, diameter), Image.Resampling.LANCZOS)
        except Exception:
            src = _make_monogram_avatar(fallback_name, diameter)
    else:
        src = _make_monogram_avatar(fallback_name, diameter)

    # 4x supersampled anti-aliased circular mask for razor-sharp edges
    ss = diameter * 4
    mask_hi = Image.new("L", (ss, ss), 0)
    ImageDraw.Draw(mask_hi).ellipse((0, 0, ss - 1, ss - 1), fill=255)
    mask = mask_hi.resize((diameter, diameter), Image.Resampling.LANCZOS)

    out = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    out.paste(src, (0, 0), mask)
    return out


def composite_template_bytes(
    template_bytes: bytes,
    kind: str,
    avatars: list[tuple[bytes | None, str]],
) -> bytes | None:
    """Pure synchronous Pillow composite: pastes circular avatars onto the template slots and returns JPEG bytes."""
    try:
        from PIL import Image
    except ImportError:
        logger.debug("Pillow not installed; skipping PFP composite card.")
        return None

    slots = TEMPLATE_SLOTS.get(kind)
    if not slots:
        return None

    try:
        base = Image.open(io.BytesIO(template_bytes)).convert("RGBA")
        w, h = base.size
        for (cx_r, cy_r, r_r), (pfp_b, name) in zip(slots, avatars):
            radius = max(16, int(round(h * r_r)))
            diameter = radius * 2
            cx = int(round(w * cx_r))
            cy = int(round(h * cy_r))
            circle = _crop_circle_avatar(pfp_b, name, diameter)
            base.alpha_composite(circle, (cx - radius, cy - radius))

        out_buf = io.BytesIO()
        base.convert("RGB").save(out_buf, format="JPEG", quality=92, optimize=True)
        return out_buf.getvalue()
    except Exception as exc:
        logger.warning("Template composite failed for %s: %s", kind, exc)
        return None


async def render_couple_card(
    bot: Any,
    mongo: Any,
    kind: str,
    user_a_id: int,
    user_a_name: str,
    user_b_id: int,
    user_b_name: str,
) -> bytes | None:
    """Render live Marriage or Divorce card with BOTH users' Telegram PFPs on the Owner's template."""
    slot_name = "divorce_media" if kind == "divorce" else "marry_media"
    slot = await mongo.get_media_slot(slot_name)
    if not slot or slot.get("media_type") != "photo" or not slot.get("file_id"):
        return None

    tmpl_bytes, pfp_a, pfp_b = await asyncio.gather(
        _fetch_file_bytes(bot, slot["file_id"]),
        _fetch_user_pfp_bytes(bot, user_a_id),
        _fetch_user_pfp_bytes(bot, user_b_id),
    )
    if not tmpl_bytes:
        return None

    return await asyncio.to_thread(
        composite_template_bytes,
        tmpl_bytes,
        kind,
        [(pfp_a, user_a_name), (pfp_b, user_b_name)],
    )


async def render_leaderboard_card(
    bot: Any,
    mongo: Any,
    top_user_id: int,
    top_user_name: str,
) -> bytes | None:
    """Render live Leaderboard card with the #1 Top Player's Telegram PFP inside the golden crown circle."""
    slot = await mongo.get_media_slot("leaderboard_media")
    if not slot or slot.get("media_type") != "photo" or not slot.get("file_id"):
        return None

    tmpl_bytes, pfp_top = await asyncio.gather(
        _fetch_file_bytes(bot, slot["file_id"]),
        _fetch_user_pfp_bytes(bot, top_user_id),
    )
    if not tmpl_bytes:
        return None

    return await asyncio.to_thread(
        composite_template_bytes,
        tmpl_bytes,
        "leaderboard",
        [(pfp_top, top_user_name)],
    )
