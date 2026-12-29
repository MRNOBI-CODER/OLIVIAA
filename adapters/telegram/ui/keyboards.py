"""Reusable inline keyboard builders (V8.5 Ultimate + Bot API 9.4 Colored Buttons).

Every button maps to a real callback handler.
Color styles (Telegram Bot API 9.4, 100% free on updated Telegram clients):
- "primary" -> Blue (main CTA, navigation highlights, Owner tools)
- "success" -> Green (Confirm, Accept, Claim, Buy, Join, ON toggles)
- "danger"  -> Red (Delete, Reset, Reject, Cancel, Wanted/Dare, OFF/Maintenance ON toggles)
- None      -> Default neutral button (Back, Refresh, secondary tabs)
"""

import inspect
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from adapters.telegram.ui.security import make_cb
from modules.game.service import DEFAULT_CATALOG


class _StyledButton(InlineKeyboardButton):
    """InlineKeyboardButton subclass guaranteeing Bot API 9.4 `style` in JSON on ALL PTB versions."""

    __slots__ = ("_btn_style",)

    def __init__(self, text: str, *args: Any, style: str | None = None, **kwargs: Any) -> None:
        btn_style = style if style in ("primary", "success", "danger") else None
        if btn_style:
            extra = dict(kwargs.get("api_kwargs") or {})
            extra["style"] = btn_style
            kwargs["api_kwargs"] = extra
        super().__init__(text, *args, **kwargs)
        object.__setattr__(self, "_btn_style", btn_style)

    def to_dict(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        data = super().to_dict(*args, **kwargs)
        if self._btn_style:
            data["style"] = self._btn_style
        return data


_HAS_NATIVE_STYLE = "style" in inspect.signature(InlineKeyboardButton.__init__).parameters


def _btn(
    text: str,
    *,
    callback_data: str | None = None,
    url: str | None = None,
    web_app: WebAppInfo | None = None,
    style: str | None = None,
) -> InlineKeyboardButton:
    """Build an InlineKeyboardButton with optional Bot API 9.4 color style ("primary", "success", "danger")."""
    kwargs: dict[str, Any] = {}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    if web_app is not None:
        kwargs["web_app"] = web_app
    if style in ("primary", "success", "danger"):
        if _HAS_NATIVE_STYLE:
            kwargs["style"] = style
            return InlineKeyboardButton(text, **kwargs)
        return _StyledButton(text, style=style, **kwargs)
    return InlineKeyboardButton(text, **kwargs)


def main_menu_kb(user_id: int, is_admin: bool = False, is_owner: bool = False, bot_username: str = "") -> InlineKeyboardMarkup:
    """Clean Nova-inspired public start layout. Owner Panel & Memory are strictly hidden from public UI."""
    rows = [
        [_btn("♡ 𝐂ʜᴀᴛ 𝐖ɪᴛʜ 𝐎ʟɪᴠɪᴀ", callback_data=make_cb(user_id, "chat"), style="primary")],
        [
            _btn("🎮 𝐏ʟᴀʏ", callback_data=make_cb(user_id, "game"), style="success"),
            _btn("✿ 𝐏ʀᴏғɪʟᴇ", callback_data=make_cb(user_id, "profile")),
            _btn("❔ 𝐌ᴏʀᴇ", callback_data=make_cb(user_id, "help", "chat")),
        ],
    ]
    home_row = [_btn("🏠 𝐌ʏ 𝐇ᴏᴍᴇ", url="https://t.me/OLIVIAxHOME")]
    if bot_username:
        home_row.append(_btn("➕ 𝐀ᴅᴅ ᴛᴏ 𝐆ʀᴏᴜᴘ", url=f"https://t.me/{bot_username}?startgroup=true", style="primary"))
    rows.append(home_row)
    return InlineKeyboardMarkup(rows)


def owner_kb(user_id: int, maintenance: bool, global_voice: bool = False) -> InlineKeyboardMarkup:
    maint_label = "🔴 𝐌ᴀɪɴᴛ: ON" if maintenance else "🟢 𝐌ᴀɪɴᴛ: OFF"
    voice_label = "🎙 𝐆ʟᴏʙᴀʟ 𝐕ᴏɪᴄᴇ: ON" if global_voice else "🔇 𝐆ʟᴏʙᴀʟ 𝐕ᴏɪᴄᴇ: OFF"
    return InlineKeyboardMarkup([
        [
            _btn("🖼 𝐂ʜᴀɴɢᴇ 𝐈ᴍᴀɢᴇs", callback_data=make_cb(user_id, "owner", "media"), style="primary"),
            _btn("🎭 𝐒ᴛɪᴄᴋᴇʀ 𝐏ᴀᴄᴋs", callback_data=make_cb(user_id, "owner", "stickers"), style="primary"),
        ],
        [
            _btn("🛒 𝐒ʜᴏᴘ & 𝐈ᴛᴇᴍꜱ", callback_data=make_cb(user_id, "owner", "shop"), style="primary"),
            _btn("🎛 𝐆ʟᴏʙᴀʟ 𝐂ᴏɴᴛʀᴏʟs", callback_data=make_cb(user_id, "owner", "controls"), style="primary"),
        ],
        [
            _btn(voice_label, callback_data=make_cb(user_id, "owner_voice_tog"), style="success" if global_voice else None),
            _btn("📢 𝐁ʀᴏᴀᴅᴄᴀsᴛ", callback_data=make_cb(user_id, "owner", "bcast")),
        ],
        [
            _btn("📊 𝐁ᴏᴛ 𝐒ᴛᴀᴛs", callback_data=make_cb(user_id, "owner", "stats")),
            _btn("🧪 𝐓ᴇsᴛ 𝐀𝐈", callback_data=make_cb(user_id, "admin_testai"), style="success"),
        ],
        [
            _btn("🧩 𝐀𝐈 𝐊ᴇʏs", callback_data=make_cb(user_id, "admin", "providers")),
            _btn("👥 𝐆ʀᴏᴜᴘs", callback_data=make_cb(user_id, "admin", "groups")),
        ],
        [
            _btn("💰 𝐄ᴄᴏ 𝐋ᴏɢs", callback_data=make_cb(user_id, "admin", "ecologs")),
            _btn("🛡 𝐀ᴅᴍɪɴs", callback_data=make_cb(user_id, "owner", "admins")),
        ],
        [
            _btn("📡 𝐋ᴏɢɢᴇʀ 𝐒ᴇᴛᴜᴘ", callback_data=make_cb(user_id, "owner", "logger"), style="primary"),
            _btn("📋 𝐀ʟʟ 𝐂ᴏᴍᴍᴀɴᴅs", callback_data=make_cb(user_id, "owner", "cmds")),
        ],
        [
            _btn(maint_label, callback_data=make_cb(user_id, "admin_maint"), style="danger" if maintenance else "success"),
        ],
        [_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))],
    ])


def owner_controls_kb(
    user_id: int,
    chat_on: bool,
    game_on: bool,
    quiz_on: bool,
    voice_on: bool,
    maintenance: bool,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn(f"💬 𝐆ʟᴏʙᴀʟ 𝐂ʜᴀᴛ: {'ON' if chat_on else 'OFF'}", callback_data=make_cb(user_id, "owner_tog_chat"), style="success" if chat_on else "danger")],
        [_btn(f"🎮 𝐆ʟᴏʙᴀʟ 𝐆ᴀᴍᴇ: {'ON' if game_on else 'OFF'}", callback_data=make_cb(user_id, "owner_tog_game"), style="success" if game_on else "danger")],
        [_btn(f"🎌 𝐆ʟᴏʙᴀʟ 𝐀ᴜᴛᴏ-𝐐ᴜɪᴢ: {'ON' if quiz_on else 'OFF'}", callback_data=make_cb(user_id, "owner_tog_quiz"), style="success" if quiz_on else "danger")],
        [_btn(f"🎙 𝐆ʟᴏʙᴀʟ 𝐕ᴏɪᴄᴇ: {'ON' if voice_on else 'OFF'}", callback_data=make_cb(user_id, "owner_voice_tog"), style="success" if voice_on else "danger")],
        [_btn(f"{'🔴' if maintenance else '🟢'} 𝐌ᴀɪɴᴛᴇɴᴀɴᴄᴇ: {'ON' if maintenance else 'OFF'}", callback_data=make_cb(user_id, "admin_maint"), style="danger" if maintenance else "success")],
        [_btn("◀ 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home"))],
    ])


def owner_stickers_kb(user_id: int, auto_learn: bool) -> InlineKeyboardMarkup:
    al_label = "✅ 𝐀ᴜᴛᴏ-𝐋ᴇᴀʀɴ: ON" if auto_learn else "⚪ 𝐀ᴜᴛᴏ-𝐋ᴇᴀʀɴ: OFF"
    return InlineKeyboardMarkup([
        [_btn("➕ 𝐀ᴅᴅ 𝐒ᴛɪᴄᴋᴇʀ 𝐏ᴀᴄᴋ", callback_data=make_cb(user_id, "os_add"), style="primary")],
        [_btn(al_label, callback_data=make_cb(user_id, "os_autolearn"), style="success" if auto_learn else "danger")],
        [_btn("◀ 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home"))],
    ])


def owner_logger_kb(user_id: int, has_id: bool, has_pic: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _btn("🆔 𝐒ᴇᴛ 𝐋ᴏɢɢᴇʀ 𝐈𝐃", callback_data=make_cb(user_id, "ol_set_id"), style="primary"),
            _btn("🖼 𝐒ᴇᴛ 𝐋ᴏɢɢᴇʀ 𝐏ɪᴄ", callback_data=make_cb(user_id, "om_pick", "logger_media"), style="primary"),
        ],
        [
            _btn("🧪 𝐓ᴇsᴛ 𝐋ᴏɢɢᴇʀ", callback_data=make_cb(user_id, "ol_test"), style="success" if has_id else None),
            _btn("🗑 𝐑ᴇᴍᴏᴠᴇ 𝐏ɪᴄ", callback_data=make_cb(user_id, "ol_clr_pic"), style="danger" if has_pic else None),
        ],
        [
            _btn("🚫 𝐃ɪsᴀʙʟᴇ 𝐋ᴏɢɢᴇʀ", callback_data=make_cb(user_id, "ol_clr_id"), style="danger" if has_id else None),
        ],
        [_btn("◀ 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home"))],
    ])


def owner_media_kb(user_id: int, slots: dict) -> InlineKeyboardMarkup:
    def _slot_btn(slot: str, label: str) -> InlineKeyboardButton:
        has_media = bool(slots.get(slot))
        mark = "✅" if has_media else "➕"
        return _btn(f"{mark} {label}", callback_data=make_cb(user_id, "om_pick", slot), style="success" if has_media else None)

    return InlineKeyboardMarkup([
        [
            _slot_btn("start_media", "𝐒ᴛᴀʀᴛ"),
            _slot_btn("welcome_media", "𝐖ᴇʟᴄᴏᴍᴇ"),
        ],
        [
            _slot_btn("profile_media", "𝐏ʀᴏғɪʟᴇ"),
            _slot_btn("game_media", "𝐆ᴀᴍᴇ"),
        ],
        [
            _slot_btn("help_media", "𝐇ᴇʟᴘ"),
            _slot_btn("leaderboard_media", "𝐋ᴇᴀᴅᴇʀʙᴏᴀʀᴅ"),
        ],
        [
            _slot_btn("marry_media", "𝐌ᴀʀʀʏ"),
            _slot_btn("divorce_media", "𝐃ɪᴠᴏʀᴄᴇ"),
        ],
        [
            _slot_btn("hug_media", "𝐇ᴜɢ"),
            _slot_btn("kiss_media", "𝐊ɪss"),
        ],
        [
            _slot_btn("heist_media", "𝐇ᴇɪsᴛ 𝐏ɪᴄ"),
            _slot_btn("logger_media", "𝐋ᴏɢɢᴇʀ 𝐏ɪᴄ"),
        ],
        [
            _slot_btn("bounty_media", "𝐁ᴏᴜɴᴛʏ 𝐏ɪᴄ"),
        ],
        [
            _btn("🗑 𝐑ᴇsᴇᴛ 𝐀ʟʟ", callback_data=make_cb(user_id, "om_reset_all"), style="danger"),
        ],
        [_btn("◀ 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home"))],
    ])


def marry_kb(target_id: int, proposer_id: int) -> InlineKeyboardMarkup:
    """Strictly locked so ONLY target user B can Accept or Reject the marriage proposal."""
    return InlineKeyboardMarkup([
        [
            _btn("💍 𝐀ᴄᴄᴇᴘᴛ", callback_data=make_cb(target_id, "marry_acc", str(proposer_id)), style="success"),
            _btn("💔 𝐑ᴇᴊᴇᴄᴛ", callback_data=make_cb(target_id, "marry_rej", str(proposer_id)), style="danger"),
        ]
    ])


def profile_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _btn("🎮 𝐆ᴀᴍᴇ 𝐏ʀᴏғɪʟᴇ", callback_data=make_cb(user_id, "game_prof"), style="primary"),
        ],
        [
            _btn("🔄 𝐑ᴇғʀᴇsʜ", callback_data=make_cb(user_id, "profile")),
            _btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home")),
        ],
    ])


def settings_kb(user_id: int, settings_doc: dict) -> InlineKeyboardMarkup:
    lang = settings_doc.get("language", "hinglish")
    style = settings_doc.get("response_style", "natural")
    voice_on = bool(settings_doc.get("voice_replies", False))
    pro_on = not bool(settings_doc.get("proactive_opt_out", False))
    fol_on = bool(settings_doc.get("followup_enabled", True))
    return InlineKeyboardMarkup([
        [_btn(f"🌐 𝐋ᴀɴɢ: {lang.title()}", callback_data=make_cb(user_id, "set_lang"), style="primary")],
        [_btn(f"💬 𝐒ᴛʏʟᴇ: {style.title()}", callback_data=make_cb(user_id, "set_style"), style="primary")],
        [_btn(f"🎙 𝐕ᴏɪᴄᴇ 𝐑ᴇᴘʟɪᴇs: {'ON' if voice_on else 'OFF'}", callback_data=make_cb(user_id, "tog_voice"), style="success" if voice_on else "danger")],
        [_btn(f"🔔 𝐏ʀᴏᴀᴄᴛɪᴠᴇ 𝐃𝐌: {'ON' if pro_on else 'OFF'}", callback_data=make_cb(user_id, "tog_pro"), style="success" if pro_on else "danger")],
        [_btn(f"💭 𝐅ᴏʟʟᴏᴡ-𝐔ᴘs: {'ON' if fol_on else 'OFF'}", callback_data=make_cb(user_id, "tog_fol"), style="success" if fol_on else "danger")],
        [_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))],
    ])


def memory_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _btn("👤 𝐏ᴇʀsᴏɴᴀʟ", callback_data=make_cb(user_id, "mem", "profile")),
            _btn("❤️ 𝐑ᴇʟᴀᴛɪᴏɴs", callback_data=make_cb(user_id, "mem", "relationship")),
        ],
        [
            _btn("📌 𝐄ᴠᴇɴᴛs", callback_data=make_cb(user_id, "mem", "event")),
            _btn("🤝 𝐏ʀᴏᴍɪsᴇs", callback_data=make_cb(user_id, "mem", "promise")),
        ],
        [
            _btn("💭 𝐔ɴғɪɴɪsʜᴇᴅ", callback_data=make_cb(user_id, "mem", "unfinished")),
            _btn("🗑 𝐃ᴇʟᴇᴛᴇ 𝐀ʟʟ", callback_data=make_cb(user_id, "mem_del_ask"), style="danger"),
        ],
        [_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))],
    ])


def confirm_kb(user_id: int, yes_action: str, back_action: str, arg: str = "") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _btn("✅ 𝐂ᴏɴғɪʀᴍ", callback_data=make_cb(user_id, yes_action, arg), style="success"),
            _btn("❌ 𝐂ᴀɴᴄᴇʟ", callback_data=make_cb(user_id, back_action), style="danger"),
        ]
    ])


def game_center_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _btn("🕹️ 𝐀ʀᴄᴀᴅᴇ 𝐆ᴀᴍᴇs (/games)", callback_data="arc:hub", style="primary"),
        ],
        [
            _btn("🎁 𝐃ᴀɪʟʏ 𝐁ᴏɴᴜs", callback_data=make_cb(user_id, "g_daily"), style="success"),
            _btn("💼 𝐖ᴏʀᴋ", callback_data=make_cb(user_id, "g_work"), style="success"),
        ],
        [
            _btn("🎌 𝐀ɴɪᴍᴇ 𝐐ᴜɪᴢ", callback_data=make_cb(user_id, "quiz_new"), style="primary"),
            _btn("🏦 𝐁ᴀɴᴋ", callback_data=make_cb(user_id, "bank"), style="primary"),
        ],
        [
            _btn("🛒 𝐒ʜᴏᴘ", callback_data=make_cb(user_id, "shop", "protection")),
            _btn("🎒 𝐈ɴᴠᴇɴᴛᴏʀʏ", callback_data=make_cb(user_id, "inventory")),
        ],
        [
            _btn("🚘 𝐆ᴀʀᴀɢᴇ", callback_data=make_cb(user_id, "garage")),
            _btn("🎯 𝐁ᴏᴜɴᴛʏ", callback_data=make_cb(user_id, "bounty")),
        ],
        [
            _btn("🚨 𝐀ᴜᴛᴏ 𝐖ᴀɴᴛᴇᴅ", callback_data=make_cb(user_id, "wanted_info"), style="danger"),
            _btn("🏆 𝐋ᴇᴀᴅᴇʀʙᴏᴀʀᴅ", callback_data=make_cb(user_id, "rank", "wealth")),
        ],
        [
            _btn("🎁 𝐕ᴀᴜʟᴛ", callback_data=make_cb(user_id, "vault")),
            _btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home")),
        ],
    ])


def bank_open_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("✅ 𝐈 𝐀ɢʀᴇᴇ & 𝐎ᴘᴇɴ 𝐅ʀᴇᴇ 𝐁ᴀɴᴋ", callback_data=make_cb(user_id, "bank_open_yes"), style="success")],
        [_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))],
    ])


def tod_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _btn("🔥 𝐓ʀᴜᴛʜ", callback_data=make_cb(user_id, "tod_truth"), style="primary"),
            _btn("⚡ 𝐃ᴀʀᴇ", callback_data=make_cb(user_id, "tod_dare"), style="danger"),
        ]
    ])


def quiz_kb(
    user_id: int,
    q_idx: int,
    options: tuple[str, str, str, str],
    is_group_auto: bool = False,
) -> InlineKeyboardMarkup:
    labels = ["A", "B", "C", "D"]
    cb_uid = 0 if is_group_auto else user_id
    cb_act = "quiz_gans" if is_group_auto else "quiz_ans"
    rows = [
        [_btn(f"{labels[i]}. {opt}", callback_data=make_cb(cb_uid, cb_act, f"{q_idx}_{i}"))]
        for i, opt in enumerate(options)
    ]
    if not is_group_auto:
        rows.append([_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))])
    return InlineKeyboardMarkup(rows)


def bank_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _btn("📥 𝐃ᴇᴘ +$100", callback_data=make_cb(user_id, "b_dep", "10000"), style="success"),
            _btn("📤 𝐖ɪᴛʜ +$100", callback_data=make_cb(user_id, "b_wit", "10000"), style="primary"),
        ],
        [
            _btn("📜 𝐇ɪsᴛᴏʀʏ", callback_data=make_cb(user_id, "b_hist")),
            _btn("🔄 𝐑ᴇғʀᴇsʜ", callback_data=make_cb(user_id, "bank")),
        ],
        [_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))],
    ])


def shop_kb(user_id: int, category: str, items: list[dict[str, Any]] | None = None) -> InlineKeyboardMarkup:
    cat_rows = [
        [
            _btn("🛡 𝐏ʀᴏᴛᴇᴄᴛ", callback_data=make_cb(user_id, "shop", "protection"), style="primary" if category == "protection" else None),
            _btn("🏍 𝐁ɪᴋᴇꜱ", callback_data=make_cb(user_id, "shop", "bikes"), style="primary" if category == "bikes" else None),
        ],
        [
            _btn("🚘 𝐂ᴀʀꜱ", callback_data=make_cb(user_id, "shop", "cars"), style="primary" if category == "cars" else None),
            _btn("🎁 𝐆ɪғᴛꜱ", callback_data=make_cb(user_id, "shop", "gifts"), style="primary" if category == "gifts" else None),
        ],
    ]
    if items is None:
        items = [
            {"item_id": k, **v}
            for k, v in DEFAULT_CATALOG.items()
            if v["category"] == category
        ]
    item_rows = []
    for it in items:
        pic_badge = "🖼 " if it.get("media_file_id") else ""
        price = it["price_cents"] / 100
        price_str = f"${price:,.0f}" if price.is_integer() else f"${price:,.2f}"
        item_rows.append([
            _btn(
                f"🛒 {pic_badge}{it['name']} — {price_str}",
                callback_data=make_cb(user_id, "buy_ask", it["item_id"]),
                style="success",
            )
        ])
    return InlineKeyboardMarkup([*cat_rows, *item_rows, [_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))]])


def ranking_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            _btn("💰 𝐖ᴇᴀʟᴛʜ", callback_data=make_cb(user_id, "rank", "wealth"), style="success"),
            _btn("🔫 𝐊ɪʟʟs", callback_data=make_cb(user_id, "rank", "kills"), style="danger"),
        ],
        [
            _btn("☠ 𝐖ᴀɴᴛᴇᴅ", callback_data=make_cb(user_id, "rank", "wanted"), style="danger"),
            _btn("🚘 𝐂ᴏʟʟᴇᴄᴛᴏʀs", callback_data=make_cb(user_id, "rank", "vehicles"), style="primary"),
        ],
        [_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))],
    ])


def help_kb(user_id: int, is_group: bool = False, auto_quiz_on: bool = True) -> InlineKeyboardMarkup:
    rows = [
        [
            _btn("♡ 𝐂ʜᴀᴛ", callback_data=make_cb(user_id, "help", "chat"), style="primary"),
            _btn("🎮 𝐆ᴀᴍᴇ", callback_data=make_cb(user_id, "help", "game"), style="success"),
        ],
        [
            _btn("💍 𝐒ᴏᴄɪᴀʟ", callback_data=make_cb(user_id, "help", "social")),
            _btn("🛡 𝐌ᴏᴅ & 𝐓ᴏᴏʟs", callback_data=make_cb(user_id, "help", "mod")),
        ],
        [
            _btn("♡ 𝐀ʙᴏᴜᴛ", callback_data=make_cb(user_id, "about")),
        ],
    ]
    if is_group:
        q_label = "🎌 𝐀ᴜᴛᴏ 𝐐ᴜɪᴢ: ON" if auto_quiz_on else "🎌 𝐀ᴜᴛᴏ 𝐐ᴜɪᴢ: OFF"
        rows.append([_btn(q_label, callback_data=make_cb(0, "help_quiz_tog"), style="success" if auto_quiz_on else "danger")])
    rows.append([_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))])
    return InlineKeyboardMarkup(rows)


def heist_join_kb(chat_id: int, can_launch: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [_btn("🤝 𝐉ᴏɪɴ 𝐇ᴇɪsᴛ ($100)", callback_data=make_cb(0, "heist_join", str(chat_id)), style="success")]
    ]
    if can_launch:
        rows.append([_btn("🚀 𝐒ᴛᴀʀᴛ 𝐍ᴏᴡ (𝐋ᴇᴀᴅᴇʀ)", callback_data=make_cb(0, "heist_go", str(chat_id)), style="primary")])
    return InlineKeyboardMarkup(rows)


def admin_kb(user_id: int, is_owner: bool, maintenance: bool) -> InlineKeyboardMarkup:
    maint_label = "🔴 𝐌ᴀɪɴᴛ: ON" if maintenance else "🟢 𝐌ᴀɪɴᴛ: OFF"
    rows = [
        [
            _btn("📊 𝐎ᴠᴇʀᴠɪᴇᴡ", callback_data=make_cb(user_id, "admin", "overview")),
            _btn("🧩 𝐏ʀᴏᴠɪᴅᴇʀs", callback_data=make_cb(user_id, "admin", "providers")),
        ],
        [
            _btn("🧪 𝐓ᴇsᴛ 𝐀𝐈", callback_data=make_cb(user_id, "admin_testai"), style="success"),
            _btn("👥 𝐆ʀᴏᴜᴘs", callback_data=make_cb(user_id, "admin", "groups")),
        ],
        [
            _btn("💰 𝐄ᴄᴏ 𝐋ᴏɢs", callback_data=make_cb(user_id, "admin", "ecologs")),
        ],
    ]
    if is_owner:
        rows.append([
            _btn("👑 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home"), style="primary"),
            _btn(maint_label, callback_data=make_cb(user_id, "admin_maint"), style="danger" if maintenance else "success"),
        ])
    rows.append([_btn("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))])
    return InlineKeyboardMarkup(rows)


def group_welcome_kb(bot_username: str) -> InlineKeyboardMarkup:
    url = f"https://t.me/{bot_username}?start=from_group" if bot_username else "https://t.me/"
    return InlineKeyboardMarkup([
        [_btn("♡ 𝐎ᴘᴇɴ 𝐏ʀɪᴠᴀᴛᴇ 𝐂ʜᴀᴛ", url=url, style="primary")],
        [
            _btn("🎮 𝐆ᴀᴍᴇ", callback_data=make_cb(0, "grp_game"), style="success"),
            _btn("❔ 𝐇ᴇʟᴘ", callback_data=make_cb(0, "grp_help")),
        ],
    ])
