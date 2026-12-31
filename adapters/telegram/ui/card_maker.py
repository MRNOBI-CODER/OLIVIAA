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
    "bounty": [
        (0.5000, 0.5000, 0.2400),  # Center Target PFP circle (PFP-only, zero text on image)
    ],
}

# In-memory cache of downloaded template bytes keyed by Telegram file_id (fast <50ms renders)
_TEMPLATE_CACHE: dict[str, bytes] = {}
_PFP_CACHE: dict[int, bytes] = {}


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


async def _fetch_user_pfp_bytes(bot: Any, user_id: int, use_cache: bool = False) -> bytes | None:
    if not user_id or user_id <= 0:
        return None
    if use_cache and user_id in _PFP_CACHE:
        return _PFP_CACHE[user_id]
    try:
        photos = await bot.get_user_profile_photos(user_id=user_id, limit=1)
        if photos and photos.photos and photos.photos[0]:
            best = photos.photos[0][-1]
            tg_file = await bot.get_file(best.file_id)
            raw = bytes(await tg_file.download_as_bytearray())
            if raw:
                if len(_PFP_CACHE) > 60:
                    _PFP_CACHE.clear()
                _PFP_CACHE[user_id] = raw
            return raw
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


async def render_bounty_template_card(
    bot: Any,
    mongo: Any,
    target_id: int,
    target_name: str,
) -> bytes | None:
    """Render live Global Bounty Card: composites ONLY the target's circular PFP onto the Owner's `bounty_media`
    template (zero text drawn on image). If `bounty_media` is unset, falls back cleanly to raw target PFP bytes.
    """
    slot = await mongo.get_media_slot("bounty_media")
    has_template = bool(slot and slot.get("media_type") == "photo" and slot.get("file_id"))

    if has_template:
        tmpl_bytes, pfp_target = await asyncio.gather(
            _fetch_file_bytes(bot, slot["file_id"]),
            _fetch_user_pfp_bytes(bot, target_id),
        )
        if tmpl_bytes:
            rendered = await asyncio.to_thread(
                composite_template_bytes,
                tmpl_bytes,
                "bounty",
                [(pfp_target, target_name)],
            )
            if rendered:
                return rendered
        return pfp_target

    return await _fetch_user_pfp_bytes(bot, target_id)


def _load_font(size: int, bold: bool = False):
    from PIL import ImageFont

    candidates = (
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/system/fonts/Roboto-Bold.ttf",
            "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        )
        if bold
        else (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/system/fonts/Roboto-Regular.ttf",
            "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans.ttf",
        )
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def render_bounty_card_bytes(
    pfp_bytes: bytes | None,
    target_name: str,
    username: str,
    user_id: int,
    amount_str: str,
    placer_name: str,
) -> bytes | None:
    """Render an aesthetic Obsidian-Crimson-Gold Global Bounty Contract card (1000x520 JPEG)."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None

    try:
        W, H = 1000, 520
        bg = Image.new("RGBA", (W, H), (14, 10, 14, 255))
        draw = ImageDraw.Draw(bg)

        # Subtle crimson ambient radial glow on left behind avatar
        for r in range(250, 20, -10):
            alpha = int(28 * (1 - r / 250))
            draw.ellipse((195 - r, 255 - r, 195 + r, 255 + r), fill=(165, 22, 48, alpha))

        # Subtle outer obsidian card & fine gold inner frame
        draw.rounded_rectangle((18, 18, W - 18, H - 18), radius=24, outline=(212, 175, 95, 160), width=2)
        draw.rounded_rectangle((26, 26, W - 26, H - 26), radius=20, outline=(150, 24, 48, 110), width=1)

        # Top crimson accent bar
        draw.rectangle((48, 26, W - 48, 30), fill=(185, 28, 56, 255))

        # Left circular avatar + crimson-gold ring
        diam = 236
        cx, cy = 195, 245
        draw.ellipse((cx - diam // 2 - 8, cy - diam // 2 - 8, cx + diam // 2 + 8, cy + diam // 2 + 8), outline=(218, 180, 98, 255), width=4)
        draw.ellipse((cx - diam // 2 - 3, cy - diam // 2 - 3, cx + diam // 2 + 3, cy + diam // 2 + 3), outline=(185, 28, 56, 255), width=3)
        avatar = _crop_circle_avatar(pfp_bytes, target_name, diam)
        bg.alpha_composite(avatar, (cx - diam // 2, cy - diam // 2))

        # WANTED pill under avatar
        pill_w, pill_h = 154, 34
        px1, py1 = cx - pill_w // 2, cy + diam // 2 + 22
        draw.rounded_rectangle((px1, py1, px1 + pill_w, py1 + pill_h), radius=17, fill=(165, 22, 48, 255), outline=(218, 180, 98, 220), width=1)
        f_pill = _load_font(17, bold=True)
        pb = draw.textbbox((0, 0), "MOST WANTED", font=f_pill)
        draw.text((cx - (pb[2] - pb[0]) // 2, py1 + 7), "MOST WANTED", fill=(255, 245, 230, 255), font=f_pill)

        # Right side typography
        rx = 365
        f_kicker = _load_font(18, bold=True)
        f_name = _load_font(44, bold=True)
        f_meta = _load_font(22, bold=False)
        f_lbl = _load_font(17, bold=True)
        f_amt = _load_font(48, bold=True)
        f_foot = _load_font(18, bold=False)

        draw.text((rx, 62), "EGO NETWORKS   |   GLOBAL BOUNTY CONTRACT", fill=(218, 180, 98, 255), font=f_kicker)
        draw.line((rx, 94, W - 56, 94), fill=(90, 58, 68, 180), width=1)

        clean_name = ((target_name or "Target").strip() or "Target")[:22]
        draw.text((rx, 114), clean_name, fill=(248, 244, 246, 255), font=f_name)

        uname_str = f"@{username.lstrip('@')}" if username else "No Username"
        draw.text((rx, 174), f"{uname_str}   •   ID: {user_id}", fill=(182, 170, 178, 255), font=f_meta)

        # Gold Reward Panel
        box_y1, box_y2 = 228, 358
        draw.rounded_rectangle((rx, box_y1, W - 56, box_y2), radius=16, fill=(28, 16, 22, 255), outline=(218, 180, 98, 200), width=2)
        draw.text((rx + 24, box_y1 + 18), "BOUNTY REWARD (WALLET PAYOUT)", fill=(218, 180, 98, 220), font=f_lbl)
        draw.text((rx + 24, box_y1 + 52), amount_str, fill=(252, 222, 138, 255), font=f_amt)

        # Footer metadata
        draw.line((rx, 396, W - 56, 396), fill=(72, 46, 56, 160), width=1)
        clean_placer = ((placer_name or "Anonymous").strip() or "Anonymous")[:22]
        draw.text((rx, 416), f"Contract by: {clean_placer}   •   Valid: 24 Hours", fill=(205, 195, 200, 255), font=f_foot)
        draw.text((rx, 446), "Eliminate target via /kill to claim full bounty reward.", fill=(158, 145, 152, 255), font=f_foot)

        out = io.BytesIO()
        bg.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
        return out.getvalue()
    except Exception as exc:
        logger.warning("Bounty card render failed: %s", exc)
        return None


async def render_bounty_card(
    bot: Any,
    target_id: int,
    target_name: str,
    username: str,
    amount_str: str,
    placer_name: str,
) -> bytes | None:
    pfp_bytes = await _fetch_user_pfp_bytes(bot, target_id)
    return await asyncio.to_thread(
        render_bounty_card_bytes,
        pfp_bytes,
        target_name,
        username,
        target_id,
        amount_str,
        placer_name,
    )


def render_showroom_card_bytes(
    photo_bytes: bytes,
    item_name: str,
    category: str = "COLLECTION",
    price_str: str = "",
    sell_str: str = "",
) -> bytes | None:
    """Auto-fit ANY Bike/Car/Item image into a sleek 16:9 Crimson-Gold Ego Networks Showroom Card (1000x560)."""
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        return None

    try:
        W, H = 1000, 560
        src = Image.open(io.BytesIO(photo_bytes)).convert("RGBA")
        sw, sh = src.size

        # 1. Blurred ambient cover backdrop so ANY aspect ratio fits cleanly with zero black bars
        scale_bg = max(W / sw, H / sh)
        bg = src.resize((int(sw * scale_bg), int(sh * scale_bg)), Image.Resampling.LANCZOS)
        left = (bg.width - W) // 2
        top = (bg.height - H) // 2
        bg = bg.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(radius=22))

        # Darken backdrop for luxury contrast
        dark_overlay = Image.new("RGBA", (W, H), (10, 8, 12, 170))
        bg = Image.alpha_composite(bg, dark_overlay)

        # 2. Auto-fit foreground photo cleanly inside upper showroom stage (no stretching, no cut-off)
        stage_x1, stage_y1, stage_x2, stage_y2 = 44, 44, W - 44, 424
        stage_w, stage_h = stage_x2 - stage_x1, stage_y2 - stage_y1
        fit_scale = min(stage_w / sw, stage_h / sh)
        fw, fh = max(1, int(sw * fit_scale)), max(1, int(sh * fit_scale))
        fg = src.resize((fw, fh), Image.Resampling.LANCZOS)

        # Rounded mask for fitted image
        mask = Image.new("L", (fw, fh), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, fw - 1, fh - 1), radius=18, fill=255)
        fx = stage_x1 + (stage_w - fw) // 2
        fy = stage_y1 + (stage_h - fh) // 2
        bg.paste(fg, (fx, fy), mask)

        draw = ImageDraw.Draw(bg)
        # Fine gold border around fitted image & outer frame
        draw.rounded_rectangle((fx, fy, fx + fw, fy + fh), radius=18, outline=(218, 180, 98, 200), width=2)
        draw.rounded_rectangle((16, 16, W - 16, H - 16), radius=22, outline=(218, 180, 98, 160), width=2)

        # Category pill (top-left)
        cat_lbl = (category or "COLLECTION").upper()[:16]
        f_cat = _load_font(16, bold=True)
        cb = draw.textbbox((0, 0), cat_lbl, font=f_cat)
        cw = (cb[2] - cb[0]) + 32
        draw.rounded_rectangle((36, 30, 36 + cw, 62), radius=16, fill=(165, 22, 48, 240), outline=(218, 180, 98, 220), width=1)
        draw.text((52, 37), cat_lbl, fill=(255, 246, 232, 255), font=f_cat)

        # Bottom obsidian info bar
        draw.rounded_rectangle((34, 438, W - 34, H - 30), radius=16, fill=(16, 11, 16, 235), outline=(92, 62, 72, 180), width=1)
        f_title = _load_font(30, bold=True)
        f_sub = _load_font(20, bold=False)
        f_brand = _load_font(16, bold=True)

        draw.text((58, 454), (item_name or "Showroom Item")[:32], fill=(248, 244, 246, 255), font=f_title)
        meta_parts = []
        if price_str:
            meta_parts.append(f"Value: {price_str}")
        if sell_str:
            meta_parts.append(f"Resell (65%): {sell_str}")
        if meta_parts:
            draw.text((58, 494), "   •   ".join(meta_parts), fill=(224, 190, 112, 255), font=f_sub)

        brand_txt = "EGO NETWORKS"
        bb = draw.textbbox((0, 0), brand_txt, font=f_brand)
        draw.text((W - 58 - (bb[2] - bb[0]), 474), brand_txt, fill=(170, 152, 160, 210), font=f_brand)

        out = io.BytesIO()
        bg.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
        return out.getvalue()
    except Exception as exc:
        logger.warning("Showroom card render failed: %s", exc)
        return None


async def render_showroom_card(
    bot: Any,
    file_id: str,
    item_name: str,
    category: str = "COLLECTION",
    price_str: str = "",
    sell_str: str = "",
) -> bytes | None:
    raw = await _fetch_file_bytes(bot, file_id)
    if not raw:
        return None
    return await asyncio.to_thread(render_showroom_card_bytes, raw, item_name, category, price_str, sell_str)


def render_ttt_board_bytes(
    board: list[str],
    x_name: str,
    o_name: str,
    score_x: int = 0,
    score_o: int = 0,
    turn: str = "X",
    winner: str = "",
    win_line: tuple[int, int, int] | None = None,
    mode_label: str = "HARD AI",
    x_pfp: bytes | None = None,
    o_pfp: bytes | None = None,
    leaderboard: list[tuple[str, int]] | None = None,
) -> bytes | None:
    """Render live 1000x620 Obsidian-Crimson-Gold Tic-Tac-Toe Board Image (upgraded Axiom-style live HUD)."""
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        return None

    try:
        W, H = 1000, 620
        bg = Image.new("RGBA", (W, H), (17, 11, 20, 255))
        draw = ImageDraw.Draw(bg)

        # Outer luxury frame (clean dark obsidian canvas, zero corner bleed)
        draw.rounded_rectangle((14, 14, W - 14, H - 14), radius=24, fill=(22, 14, 26, 255), outline=(128, 82, 102, 185), width=2)

        # ---- LEFT SIDE: 3x3 BOARD ----
        bx0, by0 = 36, 42
        board_sz = 536
        draw.rounded_rectangle(
            (bx0, by0, bx0 + board_sz, by0 + board_sz),
            radius=22,
            fill=(28, 18, 34, 255),
            outline=(92, 56, 78, 180),
            width=2,
        )

        pad = 22
        gap = 16
        cell_sz = (board_sz - pad * 2 - gap * 2) // 3

        # Separate glow layer for neon X, O, and winning strike-through
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)

        cell_centers: list[tuple[int, int]] = []
        win_set = set(win_line) if win_line else set()

        for idx in range(9):
            r, c = divmod(idx, 3)
            cx1 = bx0 + pad + c * (cell_sz + gap)
            cy1 = by0 + pad + r * (cell_sz + gap)
            cx2 = cx1 + cell_sz
            cy2 = cy1 + cell_sz
            mx, my = (cx1 + cx2) // 2, (cy1 + cy2) // 2
            cell_centers.append((mx, my))

            mark = board[idx] if idx < len(board) else ""
            if idx in win_set:
                tile_fill = (52, 34, 44, 255)
                tile_out = (232, 192, 104, 240)
            elif mark == "X":
                tile_fill = (44, 22, 34, 255)
                tile_out = (175, 42, 72, 175)
            elif mark == "O":
                tile_fill = (20, 40, 36, 255)
                tile_out = (34, 175, 124, 175)
            else:
                tile_fill = (38, 25, 46, 255)
                tile_out = (74, 48, 86, 150)

            draw.rounded_rectangle((cx1, cy1, cx2, cy2), radius=18, fill=tile_fill, outline=tile_out, width=2)

            if mark == "X":
                off = int(cell_sz * 0.27)
                # Glow stroke
                gdraw.line((mx - off, my - off, mx + off, my + off), fill=(255, 58, 96, 210), width=18)
                gdraw.line((mx + off, my - off, mx - off, my + off), fill=(255, 58, 96, 210), width=18)
                # Crisp foreground X
                draw.line((mx - off, my - off, mx + off, my + off), fill=(255, 78, 112, 255), width=13)
                draw.line((mx + off, my - off, mx - off, my + off), fill=(255, 78, 112, 255), width=13)
                # Rounded end caps
                for ex, ey in ((mx - off, my - off), (mx + off, my + off), (mx + off, my - off), (mx - off, my + off)):
                    draw.ellipse((ex - 6, ey - 6, ex + 6, ey + 6), fill=(255, 110, 138, 255))
            elif mark == "O":
                rad = int(cell_sz * 0.30)
                gdraw.ellipse((mx - rad, my - rad, mx + rad, my + rad), outline=(28, 232, 154, 200), width=17)
                draw.ellipse((mx - rad, my - rad, mx + rad, my + rad), outline=(44, 238, 166, 255), width=12)

        # Winning gold neon strike-through line
        if win_line and len(win_line) == 3:
            p1 = cell_centers[win_line[0]]
            p2 = cell_centers[win_line[2]]
            gdraw.line((p1[0], p1[1], p2[0], p2[1]), fill=(250, 210, 108, 230), width=16)
            draw.line((p1[0], p1[1], p2[0], p2[1]), fill=(255, 234, 165, 255), width=8)

        # Composite blurred neon glow cleanly
        glow_blur = glow.filter(ImageFilter.GaussianBlur(radius=9))
        bg = Image.alpha_composite(bg, glow_blur)
        draw = ImageDraw.Draw(bg)

        # Re-draw crisp symbols on top of glow so edges stay razor-sharp
        for idx in range(9):
            mark = board[idx] if idx < len(board) else ""
            mx, my = cell_centers[idx]
            if mark == "X":
                off = int(cell_sz * 0.27)
                draw.line((mx - off, my - off, mx + off, my + off), fill=(255, 86, 118, 255), width=12)
                draw.line((mx + off, my - off, mx - off, my + off), fill=(255, 86, 118, 255), width=12)
            elif mark == "O":
                rad = int(cell_sz * 0.30)
                draw.ellipse((mx - rad, my - rad, mx + rad, my + rad), outline=(54, 242, 172, 255), width=12)
        if win_line and len(win_line) == 3:
            p1, p2 = cell_centers[win_line[0]], cell_centers[win_line[2]]
            draw.line((p1[0], p1[1], p2[0], p2[1]), fill=(255, 236, 170, 255), width=7)

        # ---- RIGHT SIDE: LIVE HUD PANEL ----
        rx1, rx2 = 594, W - 34
        f_title = _load_font(22, bold=True)
        f_pill = _load_font(14, bold=True)
        f_pname = _load_font(20, bold=True)
        f_psub = _load_font(14, bold=False)
        f_score = _load_font(28, bold=True)
        f_status = _load_font(20, bold=True)
        f_lb_hdr = _load_font(14, bold=True)
        f_lb = _load_font(16, bold=False)
        f_foot = _load_font(14, bold=False)

        draw.text((rx1, 44), "OLIVIA TIC-TAC-TOE", fill=(246, 238, 242, 255), font=f_title)
        # Mode pill
        pill_txt = (mode_label or "HARD AI").upper()[:12]
        pb = draw.textbbox((0, 0), pill_txt, font=f_pill)
        pw = (pb[2] - pb[0]) + 22
        draw.rounded_rectangle((rx2 - pw, 44, rx2, 70), radius=13, fill=(140, 24, 52, 240), outline=(218, 180, 98, 200), width=1)
        draw.text((rx2 - pw + 11, 49), pill_txt, fill=(255, 245, 230, 255), font=f_pill)

        # Player X Card
        def _draw_player_card(y1: int, name: str, mark: str, score: int, active: bool, pfp_b: bytes | None):
            y2 = y1 + 84
            accent = (255, 78, 112, 255) if mark == "X" else (44, 238, 166, 255)
            border = accent if active else (84, 56, 76, 165)
            fill = (42, 22, 34, 245) if (active and mark == "X") else (22, 42, 38, 245) if (active and mark == "O") else (32, 21, 38, 235)
            draw.rounded_rectangle((rx1, y1, rx2, y2), radius=16, fill=fill, outline=border, width=2 if active else 1)

            av_d = 54
            av = _crop_circle_avatar(pfp_b, name, av_d)
            bg.alpha_composite(av, (rx1 + 14, y1 + 15))
            draw.ellipse((rx1 + 13, y1 + 14, rx1 + 15 + av_d, y1 + 16 + av_d), outline=accent, width=2)

            clean_n = ((name or "Player").strip() or "Player")[:16]
            draw.text((rx1 + 80, y1 + 17), clean_n, fill=(248, 244, 246, 255), font=f_pname)
            sub = f"Playing {mark}" + ("  •  Active" if active else "")
            draw.text((rx1 + 80, y1 + 48), sub, fill=accent if active else (175, 162, 174, 255), font=f_psub)

            s_txt = str(score)
            sb = draw.textbbox((0, 0), s_txt, font=f_score)
            draw.text((rx2 - 22 - (sb[2] - sb[0]), y1 + 24), s_txt, fill=(250, 224, 146, 255), font=f_score)

        _draw_player_card(92, x_name, "X", score_x, active=(not winner and turn == "X"), pfp_b=x_pfp)
        _draw_player_card(188, o_name, "O", score_o, active=(not winner and turn == "O"), pfp_b=o_pfp)

        # Status Banner
        sy1, sy2 = 288, 344
        if winner == "X":
            st_txt = f"{(x_name or 'X')[:16]} Wins!"
            st_col = (255, 108, 134, 255)
            st_bg = (68, 20, 34, 255)
        elif winner == "O":
            st_txt = f"{(o_name or 'O')[:16]} Wins!"
            st_col = (68, 244, 180, 255)
            st_bg = (18, 56, 46, 255)
        elif winner == "draw":
            st_txt = "It's a Draw!"
            st_col = (248, 218, 136, 255)
            st_bg = (52, 38, 24, 255)
        elif turn == "X":
            st_txt = f"{(x_name or 'X')[:16]}'s Turn (X)"
            st_col = (255, 118, 142, 255)
            st_bg = (48, 20, 32, 255)
        else:
            st_txt = f"{(o_name or 'O')[:16]}'s Turn (O)"
            st_col = (72, 242, 180, 255)
            st_bg = (18, 46, 40, 255)

        draw.rounded_rectangle((rx1, sy1, rx2, sy2), radius=14, fill=st_bg, outline=st_col, width=1)
        stb = draw.textbbox((0, 0), st_txt, font=f_status)
        draw.text((rx1 + ((rx2 - rx1) - (stb[2] - stb[0])) // 2, sy1 + 15), st_txt, fill=st_col, font=f_status)

        # Mini Leaderboard Box
        ly1, ly2 = 362, 534
        draw.rounded_rectangle((rx1, ly1, rx2, ly2), radius=16, fill=(26, 17, 32, 240), outline=(82, 54, 74, 150), width=1)
        draw.text((rx1 + 16, ly1 + 14), "TOP PLAYERS", fill=(218, 180, 98, 235), font=f_lb_hdr)
        draw.line((rx1 + 16, ly1 + 38, rx2 - 16, ly1 + 38), fill=(72, 48, 66, 160), width=1)

        lb_rows = (leaderboard or [])[:3]
        if not lb_rows:
            draw.text((rx1 + 16, ly1 + 58), "Win matches to claim #1!", fill=(158, 145, 158, 220), font=f_lb)
        else:
            medals = ("#1", "#2", "#3")
            for i, (lname, lwins) in enumerate(lb_rows):
                ry = ly1 + 50 + i * 38
                m_col = (250, 214, 118, 255) if i == 0 else (210, 210, 220, 255) if i == 1 else (205, 148, 108, 255)
                draw.text((rx1 + 16, ry), medals[i], fill=m_col, font=f_lb_hdr)
                draw.text((rx1 + 52, ry - 1), (lname or "Player")[:16], fill=(238, 232, 238, 255), font=f_lb)
                w_str = f"{lwins}W"
                wb = draw.textbbox((0, 0), w_str, font=f_lb_hdr)
                draw.text((rx2 - 18 - (wb[2] - wb[0]), ry), w_str, fill=(218, 180, 98, 240), font=f_lb_hdr)

        # Clean footer
        foot = "Ego Networks  •  @OLIVIAxHOME"
        fb = draw.textbbox((0, 0), foot, font=f_foot)
        draw.text((rx1 + ((rx2 - rx1) - (fb[2] - fb[0])) // 2, 552), foot, fill=(148, 134, 148, 210), font=f_foot)

        out = io.BytesIO()
        bg.convert("RGB").save(out, format="JPEG", quality=90, optimize=True)
        return out.getvalue()
    except Exception as exc:
        logger.warning("TTT board render failed: %s", exc)
        return None


async def render_ttt_board(
    bot: Any,
    board: list[str],
    x_id: int,
    x_name: str,
    o_id: int,
    o_name: str,
    score_x: int = 0,
    score_o: int = 0,
    turn: str = "X",
    winner: str = "",
    win_line: tuple[int, int, int] | None = None,
    mode_label: str = "HARD AI",
    leaderboard: list[tuple[str, int]] | None = None,
) -> bytes | None:
    x_pfp, o_pfp = await asyncio.gather(
        _fetch_user_pfp_bytes(bot, x_id, use_cache=True) if x_id > 0 else asyncio.sleep(0, result=None),
        _fetch_user_pfp_bytes(bot, o_id, use_cache=True) if o_id > 0 else asyncio.sleep(0, result=None),
    )
    return await asyncio.to_thread(
        render_ttt_board_bytes,
        board,
        x_name,
        o_name,
        score_x,
        score_o,
        turn,
        winner,
        win_line,
        mode_label,
        x_pfp,
        o_pfp,
        leaderboard,
    )


# ===================== LUXURY ARCADE GAME BANNER RENDERER =====================

_GAME_BANNER_CACHE: dict[str, bytes] = {}

_GAME_BANNER_META: dict[str, dict[str, Any]] = {
    "uno": {
        "title": "UNO ROYALE",
        "ribbon": "Play with Friends!",
        "bg1": (10, 12, 34),
        "bg2": (36, 12, 62),
        "accent": (255, 196, 46),
        "accent2": (255, 56, 100),
    },
    "ludo": {
        "title": "LUDO IMPERIAL",
        "ribbon": "2-4P Royal Board!",
        "bg1": (10, 22, 38),
        "bg2": (18, 48, 56),
        "accent": (64, 232, 148),
        "accent2": (255, 204, 51),
    },
    "chess": {
        "title": "CHESS ARENA",
        "ribbon": "Grandmaster PvP & AI",
        "bg1": (14, 14, 22),
        "bg2": (44, 34, 18),
        "accent": (246, 201, 96),
        "accent2": (186, 134, 48),
    },
    "carrom": {
        "title": "CARROM PRO",
        "ribbon": "Strike & Pocket Queen!",
        "bg1": (28, 15, 10),
        "bg2": (58, 30, 16),
        "accent": (255, 184, 77),
        "accent2": (235, 64, 82),
    },
    "mines": {
        "title": "MINES VIP",
        "ribbon": "Dodge Bombs • Win 18x!",
        "bg1": (8, 20, 26),
        "bg2": (14, 46, 48),
        "accent": (46, 240, 168),
        "accent2": (255, 72, 98),
    },
    "crash": {
        "title": "CRASH ROCKET",
        "ribbon": "Cash Out Before Boom!",
        "bg1": (18, 10, 30),
        "bg2": (56, 14, 42),
        "accent": (255, 92, 118),
        "accent2": (255, 198, 64),
    },
    "snakes": {
        "title": "SNAKES & LADDERS",
        "ribbon": "Neon 10x10 Race!",
        "bg1": (8, 24, 22),
        "bg2": (20, 54, 36),
        "accent": (94, 242, 128),
        "accent2": (255, 210, 70),
    },
    "g2048": {
        "title": "2048 NEON",
        "ribbon": "Merge Tiles to 2048!",
        "bg1": (16, 12, 34),
        "bg2": (48, 22, 68),
        "accent": (255, 178, 56),
        "accent2": (168, 98, 255),
    },
    "fasttap": {
        "title": "FAST TAP DUEL",
        "ribbon": "10s Reflex Battle!",
        "bg1": (26, 10, 22),
        "bg2": (64, 16, 36),
        "accent": (255, 86, 112),
        "accent2": (255, 214, 68),
    },
    "arena": {
        "title": "OLIVIA ARENA",
        "ribbon": "9 Mini App Games • Zero Lag",
        "bg1": (12, 12, 32),
        "bg2": (44, 16, 62),
        "accent": (255, 196, 70),
        "accent2": (118, 136, 255),
    },
}


def _load_banner_font(size: int, bold: bool = True):
    from PIL import ImageFont

    candidates = (
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/system/fonts/Roboto-Bold.ttf",
        )
        if bold
        else (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/system/fonts/Roboto-Regular.ttf",
        )
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _draw_rotated_card(
    canvas,
    cx: int,
    cy: int,
    w: int,
    h: int,
    angle: float,
    fill_rgb: tuple[int, int, int],
    label: str,
    is_wild: bool = False,
) -> None:
    from PIL import Image, ImageDraw

    pad = 40
    card = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    x0, y0, x1, y1 = pad, pad, pad + w, pad + h
    # Drop shadow
    d.rounded_rectangle((x0 + 6, y0 + 10, x1 + 6, y1 + 10), radius=24, fill=(0, 0, 0, 145))
    # Outer crisp white border
    d.rounded_rectangle((x0, y0, x1, y1), radius=24, fill=(250, 250, 255, 255))
    # Inner colored body
    d.rounded_rectangle((x0 + 10, y0 + 10, x1 - 10, y1 - 10), radius=18, fill=(*fill_rgb, 255))
    # Tilted glossy inner oval
    oval_rgb = tuple(min(255, int(c * 0.78 + 56)) for c in fill_rgb)
    d.ellipse((x0 + 18, y0 + 28, x1 - 18, y1 - 28), fill=(*oval_rgb, 255), outline=(255, 255, 255, 230), width=5)

    if is_wild:
        # 4-color glowing wild quadrants behind +4
        mx, my = (x0 + x1) // 2, (y0 + y1) // 2
        d.rounded_rectangle((mx - 48, my - 56, mx - 2, my - 2), radius=12, fill=(235, 52, 68, 255))
        d.rounded_rectangle((mx + 2, my - 56, mx + 48, my - 2), radius=12, fill=(42, 134, 248, 255))
        d.rounded_rectangle((mx - 48, my + 2, mx - 2, my + 56), radius=12, fill=(250, 196, 36, 255))
        d.rounded_rectangle((mx + 2, my + 2, mx + 48, my + 56), radius=12, fill=(44, 196, 98, 255))
        d.ellipse((mx - 44, my - 44, mx + 44, my + 44), fill=(18, 18, 28, 225), outline=(255, 255, 255, 235), width=4)

    f_big = _load_banner_font(56 if len(label) <= 2 else 44, bold=True)
    f_sm = _load_banner_font(24, bold=True)
    bbox = d.textbbox((0, 0), label, font=f_big)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (x0 + x1 - tw) // 2 - bbox[0]
    ty = (y0 + y1 - th) // 2 - bbox[1]
    d.text((tx + 3, ty + 4), label, fill=(0, 0, 0, 175), font=f_big)
    d.text((tx, ty), label, fill=(255, 255, 255, 255), font=f_big)
    d.text((x0 + 18, y0 + 14), label, fill=(255, 255, 255, 230), font=f_sm)

    rot = card.rotate(angle, resample=Image.BICUBIC, expand=True)
    canvas.alpha_composite(rot, (cx - rot.width // 2, cy - rot.height // 2))


def render_game_banner(game_key: str) -> bytes | None:
    """Render a crisp, glowing 640x360 luxury arcade banner PNG (cached in RAM, <1ms after first hit)."""
    key = (game_key or "arena").lower().strip()
    if key not in _GAME_BANNER_META:
        key = "arena"
    if key in _GAME_BANNER_CACHE:
        return _GAME_BANNER_CACHE[key]

    try:
        import math
        from PIL import Image, ImageDraw, ImageFilter

        meta = _GAME_BANNER_META[key]
        W, H = 1280, 720  # 2x supersampled for razor-sharp LANCZOS output at 640x360
        img = Image.new("RGBA", (W, H), (*meta["bg1"], 255))
        draw = ImageDraw.Draw(img)

        # 1. Vertical gradient background
        r1, g1, b1 = meta["bg1"]
        r2, g2, b2 = meta["bg2"]
        for y in range(0, H, 2):
            t = y / H
            col = (int(r1 + (r2 - r1) * t), int(g1 + (g2 - g1) * t), int(b1 + (b2 - b1) * t), 255)
            draw.rectangle((0, y, W, y + 2), fill=col)

        # 2. Subtle neon cyber grid
        grid_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grid_layer)
        ac1 = meta["accent"]
        ac2 = meta["accent2"]
        for gx in range(0, W, 64):
            gd.line((gx, 0, gx, H), fill=(*ac1, 20), width=1)
        for gy in range(0, H, 64):
            gd.line((0, gy, W, gy), fill=(*ac1, 20), width=1)
        img.alpha_composite(grid_layer)

        # 3. Radial neon center aura
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gl = ImageDraw.Draw(glow)
        gl.ellipse((220, 110, W - 220, H - 70), fill=(*ac2, 78))
        gl.ellipse((360, 170, W - 360, H - 140), fill=(*ac1, 70))
        glow = glow.filter(ImageFilter.GaussianBlur(75))
        img.alpha_composite(glow)

        # 4. Sparkle bokeh dots
        sp = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sp)
        pts = [
            (130, 170, 6), (210, 490, 8), (1090, 190, 7), (1140, 470, 6),
            (310, 140, 4), (960, 145, 5), (175, 320, 5), (1060, 340, 5),
            (290, 570, 6), (990, 560, 6), (430, 120, 4), (850, 125, 4),
        ]
        for px, py, pr in pts:
            sd.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(255, 255, 255, 190))
            sd.line((px - pr * 3, py, px + pr * 3, py), fill=(*ac1, 160), width=2)
            sd.line((px, py - pr * 3, px, py + pr * 3), fill=(*ac1, 160), width=2)
        img.alpha_composite(sp)

        # 5. Game-specific centerpiece artwork
        art = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ad = ImageDraw.Draw(art)
        cx, cy = W // 2, 405

        if key == "uno":
            _draw_rotated_card(art, cx - 220, cy + 28, 150, 224, 24, (32, 118, 242), "9")
            _draw_rotated_card(art, cx - 115, cy + 8, 156, 232, 12, (232, 44, 62), "7")
            _draw_rotated_card(art, cx + 220, cy + 28, 150, 224, -24, (242, 188, 28), "⇄")
            _draw_rotated_card(art, cx + 115, cy + 8, 156, 232, -12, (36, 188, 92), "4")
            _draw_rotated_card(art, cx, cy - 10, 174, 256, 0, (18, 20, 32), "+4", is_wild=True)
        elif key == "ludo":
            # 4-color glowing royal Ludo board + 3D die
            bx0, by0, bs = cx - 150, cy - 142, 300
            ad.rounded_rectangle((bx0 - 10, by0 - 10, bx0 + bs + 10, by0 + bs + 10), radius=34, fill=(255, 255, 255, 235))
            ad.rounded_rectangle((bx0, by0, bx0 + bs, by0 + bs), radius=26, fill=(20, 24, 40, 255))
            qsz = 112
            quads = [
                (bx0 + 12, by0 + 12, (235, 52, 72)),
                (bx0 + bs - qsz - 12, by0 + 12, (40, 198, 102)),
                (bx0 + 12, by0 + bs - qsz - 12, (42, 134, 248)),
                (bx0 + bs - qsz - 12, by0 + bs - qsz - 12, (248, 194, 34)),
            ]
            for qx, qy, qcol in quads:
                ad.rounded_rectangle((qx, qy, qx + qsz, qy + qsz), radius=18, fill=(*qcol, 255))
                ad.rounded_rectangle((qx + 18, qy + 18, qx + qsz - 18, qy + qsz - 18), radius=12, fill=(255, 255, 255, 230))
                for dx in (34, 68):
                    for dy in (34, 68):
                        ad.ellipse((qx + dx - 9, qy + dy - 9, qx + dx + 9, qy + dy + 9), fill=(*qcol, 255))
            # Center gold home crown
            ad.polygon([(cx, cy - 34), (cx + 34, cy), (cx, cy + 34), (cx - 34, cy)], fill=(255, 212, 72, 255))
            # Big glossy 6-pip die on right
            dx0, dy0, ds = cx + 120, cy - 40, 120
            ad.rounded_rectangle((dx0 + 6, dy0 + 10, dx0 + ds + 6, dy0 + ds + 10), radius=24, fill=(0, 0, 0, 150))
            ad.rounded_rectangle((dx0, dy0, dx0 + ds, dy0 + ds), radius=24, fill=(252, 252, 255, 255), outline=(255, 206, 66, 255), width=5)
            for px in (dx0 + 34, dx0 + ds - 34):
                for py in (dy0 + 28, dy0 + ds // 2, dy0 + ds - 28):
                    ad.ellipse((px - 11, py - 11, px + 11, py + 11), fill=(225, 42, 68, 255))
        elif key == "chess":
            # Obsidian & gold 4x4 showcase board + golden King/Queen crowns
            bx0, by0, cs = cx - 200, cy - 125, 100
            ad.rounded_rectangle((bx0 - 12, by0 - 12, bx0 + 400 + 12, by0 + 250 + 12), radius=26, fill=(246, 201, 96, 235))
            for r in range(3):
                for c in range(4):
                    col = (242, 212, 138, 255) if (r + c) % 2 == 0 else (26, 28, 42, 255)
                    ad.rectangle((bx0 + c * 100, by0 + r * 83, bx0 + (c + 1) * 100, by0 + (r + 1) * 83), fill=col)
            # Stylized golden crown center
            ad.polygon([
                (cx - 110, cy + 50), (cx - 130, cy - 55), (cx - 55, cy - 5),
                (cx, cy - 95), (cx + 55, cy - 5), (cx + 130, cy - 55), (cx + 110, cy + 50)
            ], fill=(255, 214, 86, 255), outline=(44, 28, 8, 255), width=6)
            ad.rounded_rectangle((cx - 115, cy + 44, cx + 115, cy + 78), radius=14, fill=(242, 182, 46, 255), outline=(44, 28, 8, 255), width=5)
        elif key == "carrom":
            # Teak & brass Carrom board + red Queen & striker
            bs = 300
            bx0, by0 = cx - bs // 2, cy - bs // 2
            ad.rounded_rectangle((bx0 - 16, by0 - 16, bx0 + bs + 16, by0 + bs + 16), radius=34, fill=(116, 62, 28, 255), outline=(255, 198, 88, 255), width=6)
            ad.rounded_rectangle((bx0, by0, bx0 + bs, by0 + bs), radius=20, fill=(244, 224, 184, 255))
            for px in (bx0 + 22, bx0 + bs - 22):
                for py in (by0 + 22, by0 + bs - 22):
                    ad.ellipse((px - 18, py - 18, px + 18, py + 18), fill=(26, 18, 14, 255))
            ad.ellipse((cx - 64, cy - 64, cx + 64, cy + 64), outline=(196, 48, 62, 220), width=5)
            # Red Queen center coin + white/black coins
            ad.ellipse((cx - 24, cy - 24, cx + 24, cy + 24), fill=(232, 38, 68, 255), outline=(255, 220, 120, 255), width=4)
            for ang in range(0, 360, 60):
                rad = math.radians(ang)
                kx, ky = int(cx + math.cos(rad) * 46), int(cy + math.sin(rad) * 46)
                ccol = (32, 34, 44, 255) if (ang // 60) % 2 == 0 else (248, 244, 232, 255)
                ad.ellipse((kx - 18, ky - 18, kx + 18, ky + 18), fill=ccol, outline=(180, 150, 96, 255), width=3)
            ad.ellipse((cx - 26, cy + 92, cx + 26, cy + 144), fill=(255, 212, 76, 255), outline=(40, 24, 10, 255), width=4)
        elif key == "mines":
            # 4x3 obsidian vault tiles with glowing emerald gems & crimson mine
            tw, th, gap = 104, 86, 16
            gx0 = cx - (4 * tw + 3 * gap) // 2
            gy0 = cy - (3 * th + 2 * gap) // 2
            gems = {(0, 1), (1, 0), (1, 2), (2, 1), (2, 3), (0, 3)}
            bomb = (1, 3)
            for r in range(3):
                for c in range(4):
                    x = gx0 + c * (tw + gap)
                    y = gy0 + r * (th + gap)
                    if (r, c) in gems:
                        ad.rounded_rectangle((x, y, x + tw, y + th), radius=18, fill=(18, 68, 56, 255), outline=(56, 246, 174, 255), width=4)
                        mx, my = x + tw // 2, y + th // 2
                        ad.polygon([(mx, my - 26), (mx + 26, my), (mx, my + 26), (mx - 26, my)], fill=(64, 252, 184, 255), outline=(220, 255, 242, 255), width=3)
                    elif (r, c) == bomb:
                        ad.rounded_rectangle((x, y, x + tw, y + th), radius=18, fill=(78, 18, 32, 255), outline=(255, 72, 98, 255), width=4)
                        mx, my = x + tw // 2, y + th // 2
                        ad.ellipse((mx - 22, my - 22, mx + 22, my + 22), fill=(255, 68, 92, 255))
                    else:
                        ad.rounded_rectangle((x, y, x + tw, y + th), radius=18, fill=(24, 34, 48, 235), outline=(66, 98, 128, 180), width=3)
        elif key == "crash":
            # Glowing exponential curve + multiplier badge
            pts_curve = [(cx - 260 + i * 26, cy + 120 - int((i ** 2) * 0.68)) for i in range(21)]
            ad.line(pts_curve, fill=(255, 92, 118, 255), width=14, joint="curve")
            ad.line(pts_curve, fill=(255, 214, 96, 255), width=5, joint="curve")
            ex, ey = pts_curve[-1]
            ad.ellipse((ex - 26, ey - 26, ex + 26, ey + 26), fill=(255, 214, 88, 255), outline=(255, 255, 255, 255), width=5)
            f_mult = _load_banner_font(96, bold=True)
            mtxt = "12.48x"
            mb = ad.textbbox((0, 0), mtxt, font=f_mult)
            ad.text((cx - (mb[2] - mb[0]) // 2 - 40, cy - 85), mtxt, fill=(255, 255, 255, 255), font=f_mult)
        elif key == "snakes":
            # Glowing neon 5x3 board + golden ladder + green serpent wave
            bx0, by0, cw, ch = cx - 225, cy - 120, 90, 80
            for r in range(3):
                for c in range(5):
                    col = (24, 58, 42, 240) if (r + c) % 2 == 0 else (16, 36, 34, 240)
                    ad.rounded_rectangle((bx0 + c * cw + 4, by0 + r * ch + 4, bx0 + (c + 1) * cw - 4, by0 + (r + 1) * ch - 4), radius=12, fill=col, outline=(72, 218, 132, 130), width=2)
            # Golden ladder
            ad.line((cx - 140, cy + 100, cx - 50, cy - 105), fill=(255, 212, 74, 255), width=10)
            ad.line((cx - 88, cy + 100, cx + 2, cy - 105), fill=(255, 212, 74, 255), width=10)
            for k in range(1, 6):
                t = k / 6
                ad.line((int(cx - 140 + 90 * t), int(cy + 100 - 205 * t), int(cx - 88 + 90 * t), int(cy + 100 - 205 * t)), fill=(255, 232, 138, 255), width=7)
            # Neon serpent curve
            spts = [(cx + 45, cy - 95), (cx + 150, cy - 45), (cx + 75, cy + 15), (cx + 175, cy + 95)]
            ad.line(spts, fill=(64, 246, 132, 255), width=20, joint="curve")
            ad.ellipse((cx + 25, cy - 115, cx + 65, cy - 75), fill=(92, 255, 148, 255))
        elif key == "g2048":
            tiles = [
                ("2048", (246, 182, 38)), ("1024", (236, 118, 48)), ("512", (232, 68, 96)),
                ("256", (158, 76, 242)), ("128", (56, 136, 246)), ("64", (38, 194, 152)),
            ]
            tw, th, gap = 148, 112, 18
            gx0 = cx - (3 * tw + 2 * gap) // 2
            gy0 = cy - (2 * th + gap) // 2
            f_t = _load_banner_font(44, bold=True)
            for idx, (lbl, col) in enumerate(tiles):
                r, c = divmod(idx, 3)
                x, y = gx0 + c * (tw + gap), gy0 + r * (th + gap)
                ad.rounded_rectangle((x, y, x + tw, y + th), radius=20, fill=(*col, 255), outline=(255, 255, 255, 190), width=4)
                tb = ad.textbbox((0, 0), lbl, font=f_t)
                ad.text((x + (tw - (tb[2] - tb[0])) // 2 - tb[0], y + (th - (tb[3] - tb[1])) // 2 - tb[1]), lbl, fill=(255, 255, 255, 255), font=f_t)
        elif key == "fasttap":
            # Concentric neon pulse rings + lightning bolt
            for rad, col in ((145, (255, 72, 108, 110)), (108, (255, 136, 76, 160)), (72, (255, 212, 72, 235))):
                ad.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=col, width=10)
            ad.polygon([(cx + 12, cy - 110), (cx - 58, cy + 8), (cx - 4, cy + 8), (cx - 24, cy + 110), (cx + 62, cy - 12), (cx + 6, cy - 12)], fill=(255, 224, 88, 255), outline=(255, 255, 255, 255), width=4)
        else:
            # Arena 9-Game Hub centerpiece: fanned mini cards + glowing crown
            _draw_rotated_card(art, cx - 180, cy + 18, 140, 206, 20, (232, 44, 62), "UNO")
            _draw_rotated_card(art, cx + 180, cy + 18, 140, 206, -20, (36, 188, 92), "6")
            _draw_rotated_card(art, cx, cy - 6, 164, 240, 0, (24, 26, 46), "9+", is_wild=True)

        img.alpha_composite(art)

        # 6. Top-left "GAME" frosted pill badge (Nova-style) + top-right "OLIVIA ARENA" tag
        bd = ImageDraw.Draw(img)
        f_badge = _load_banner_font(30, bold=True)
        bd.rounded_rectangle((36, 32, 178, 86), radius=16, fill=(14, 16, 30, 195), outline=(255, 255, 255, 95), width=2)
        bd.text((58, 42), "GAME", fill=(255, 255, 255, 245), font=f_badge)

        f_tag = _load_banner_font(24, bold=True)
        tag_txt = "OLIVIA ARENA"
        tb = bd.textbbox((0, 0), tag_txt, font=f_tag)
        tw_tag = tb[2] - tb[0]
        bd.rounded_rectangle((W - tw_tag - 76, 34, W - 36, 84), radius=16, fill=(14, 16, 30, 180), outline=(*ac1, 170), width=2)
        bd.text((W - tw_tag - 56, 45), tag_txt, fill=(*ac1, 255), font=f_tag)

        # 7. Bold 3D Glowing Title at Top-Center
        title_txt = meta["title"]
        f_title = _load_banner_font(90 if len(title_txt) <= 13 else 74, bold=True)
        ttb = bd.textbbox((0, 0), title_txt, font=f_title)
        ttw = ttb[2] - ttb[0]
        ttx = (W - ttw) // 2 - ttb[0]
        tty = 104
        # Glow behind title
        tglow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        tgd = ImageDraw.Draw(tglow)
        tgd.text((ttx, tty), title_txt, fill=(*ac1, 220), font=f_title)
        tglow = tglow.filter(ImageFilter.GaussianBlur(14))
        img.alpha_composite(tglow)
        bd = ImageDraw.Draw(img)
        # 3D dark extrusion + bright gold/white face
        bd.text((ttx + 4, tty + 6), title_txt, fill=(0, 0, 0, 220), font=f_title)
        bd.text((ttx, tty), title_txt, fill=(255, 246, 214, 255), font=f_title)

        # 8. Bottom glowing ribbon pill ("Play with Friends!")
        rib_txt = meta["ribbon"]
        f_rib = _load_banner_font(38, bold=True)
        rb = bd.textbbox((0, 0), rib_txt, font=f_rib)
        rtw, rth = rb[2] - rb[0], rb[3] - rb[1]
        rx0, ry0 = (W - rtw) // 2 - 48, H - 116
        rx1, ry1 = (W + rtw) // 2 + 48, H - 40
        bd.rounded_rectangle((rx0 + 4, ry0 + 6, rx1 + 4, ry1 + 6), radius=38, fill=(0, 0, 0, 165))
        bd.rounded_rectangle((rx0, ry0, rx1, ry1), radius=38, fill=(18, 22, 48, 235), outline=(*ac1, 240), width=4)
        bd.text(((W - rtw) // 2 - rb[0], ry0 + (ry1 - ry0 - rth) // 2 - rb[1] - 2), rib_txt, fill=(255, 255, 255, 255), font=f_rib)

        # Subtle outer frame
        bd.rounded_rectangle((6, 6, W - 6, H - 6), radius=24, outline=(*ac1, 110), width=4)

        out_img = img.convert("RGB").resize((640, 360), Image.LANCZOS)
        buf = io.BytesIO()
        out_img.save(buf, format="PNG", optimize=True)
        raw = buf.getvalue()
        _GAME_BANNER_CACHE[key] = raw
        return raw
    except Exception as exc:
        logger.debug("render_game_banner(%s) failed: %s", key, exc)
        return None
