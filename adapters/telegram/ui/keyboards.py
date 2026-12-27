"""Reusable inline keyboard builders (V6 Ultimate). Every button maps to a real callback handler."""

from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from adapters.telegram.ui.security import make_cb
from modules.game.service import DEFAULT_CATALOG


def main_menu_kb(user_id: int, is_admin: bool = False, is_owner: bool = False, bot_username: str = "") -> InlineKeyboardMarkup:
    """Clean Nova-inspired public start layout. Owner Panel & Memory are strictly hidden from public UI."""
    rows = [
        [InlineKeyboardButton("♡ 𝐂ʜᴀᴛ 𝐖ɪᴛʜ 𝐎ʟɪᴠɪᴀ", callback_data=make_cb(user_id, "chat"))],
        [
            InlineKeyboardButton("🎮 𝐏ʟᴀʏ", callback_data=make_cb(user_id, "game")),
            InlineKeyboardButton("✿ 𝐏ʀᴏғɪʟᴇ", callback_data=make_cb(user_id, "profile")),
            InlineKeyboardButton("❔ 𝐌ᴏʀᴇ", callback_data=make_cb(user_id, "help", "chat")),
        ],
    ]
    home_row = [InlineKeyboardButton("🏠 𝐌ʏ 𝐇ᴏᴍᴇ", url="https://t.me/OLIVIAxHOME")]
    if bot_username:
        home_row.append(InlineKeyboardButton("➕ 𝐀ᴅᴅ ᴛᴏ 𝐆ʀᴏᴜᴘ", url=f"https://t.me/{bot_username}?startgroup=true"))
    rows.append(home_row)
    return InlineKeyboardMarkup(rows)


def owner_kb(user_id: int, maintenance: bool, global_voice: bool = False) -> InlineKeyboardMarkup:
    maint_label = "🔴 𝐌ᴀɪɴᴛ: ON" if maintenance else "🟢 𝐌ᴀɪɴᴛ: OFF"
    voice_label = "🎙 𝐆ʟᴏʙᴀʟ 𝐕ᴏɪᴄᴇ: ON" if global_voice else "🔇 𝐆ʟᴏʙᴀʟ 𝐕ᴏɪᴄᴇ: OFF"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🖼 𝐂ʜᴀɴɢᴇ 𝐈ᴍᴀɢᴇs", callback_data=make_cb(user_id, "owner", "media")),
            InlineKeyboardButton("🎭 𝐒ᴛɪᴄᴋᴇʀ 𝐏ᴀᴄᴋs", callback_data=make_cb(user_id, "owner", "stickers")),
        ],
        [
            InlineKeyboardButton("🛒 𝐒ʜᴏᴘ & 𝐈ᴛᴇᴍꜱ", callback_data=make_cb(user_id, "owner", "shop")),
            InlineKeyboardButton("🎛 𝐆ʟᴏʙᴀʟ 𝐂ᴏɴᴛʀᴏʟs", callback_data=make_cb(user_id, "owner", "controls")),
        ],
        [
            InlineKeyboardButton(voice_label, callback_data=make_cb(user_id, "owner_voice_tog")),
            InlineKeyboardButton("📢 𝐁ʀᴏᴀᴅᴄᴀsᴛ", callback_data=make_cb(user_id, "owner", "bcast")),
        ],
        [
            InlineKeyboardButton("📊 𝐁ᴏᴛ 𝐒ᴛᴀᴛs", callback_data=make_cb(user_id, "owner", "stats")),
            InlineKeyboardButton("🧪 𝐓ᴇsᴛ 𝐀𝐈", callback_data=make_cb(user_id, "admin_testai")),
        ],
        [
            InlineKeyboardButton("🧩 𝐀𝐈 𝐊ᴇʏs", callback_data=make_cb(user_id, "admin", "providers")),
            InlineKeyboardButton("👥 𝐆ʀᴏᴜᴘs", callback_data=make_cb(user_id, "admin", "groups")),
        ],
        [
            InlineKeyboardButton("💰 𝐄ᴄᴏ 𝐋ᴏɢs", callback_data=make_cb(user_id, "admin", "ecologs")),
            InlineKeyboardButton("🛡 𝐀ᴅᴍɪɴs", callback_data=make_cb(user_id, "owner", "admins")),
        ],
        [
            InlineKeyboardButton("📋 𝐀ʟʟ 𝐂ᴏᴍᴍᴀɴᴅs", callback_data=make_cb(user_id, "owner", "cmds")),
            InlineKeyboardButton(maint_label, callback_data=make_cb(user_id, "admin_maint")),
        ],
        [InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))],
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
        [InlineKeyboardButton(f"💬 𝐆ʟᴏʙᴀʟ 𝐂ʜᴀᴛ: {'ON' if chat_on else 'OFF'}", callback_data=make_cb(user_id, "owner_tog_chat"))],
        [InlineKeyboardButton(f"🎮 𝐆ʟᴏʙᴀʟ 𝐆ᴀᴍᴇ: {'ON' if game_on else 'OFF'}", callback_data=make_cb(user_id, "owner_tog_game"))],
        [InlineKeyboardButton(f"🎌 𝐆ʟᴏʙᴀʟ 𝐀ᴜᴛᴏ-𝐐ᴜɪᴢ: {'ON' if quiz_on else 'OFF'}", callback_data=make_cb(user_id, "owner_tog_quiz"))],
        [InlineKeyboardButton(f"🎙 𝐆ʟᴏʙᴀʟ 𝐕ᴏɪᴄᴇ: {'ON' if voice_on else 'OFF'}", callback_data=make_cb(user_id, "owner_voice_tog"))],
        [InlineKeyboardButton(f"{'🔴' if maintenance else '🟢'} 𝐌ᴀɪɴᴛᴇɴᴀɴᴄᴇ: {'ON' if maintenance else 'OFF'}", callback_data=make_cb(user_id, "admin_maint"))],
        [InlineKeyboardButton("◀ 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home"))],
    ])


def owner_stickers_kb(user_id: int, auto_learn: bool) -> InlineKeyboardMarkup:
    al_label = "✅ 𝐀ᴜᴛᴏ-𝐋ᴇᴀʀɴ: ON" if auto_learn else "⚪ 𝐀ᴜᴛᴏ-𝐋ᴇᴀʀɴ: OFF"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ 𝐀ᴅᴅ 𝐒ᴛɪᴄᴋᴇʀ 𝐏ᴀᴄᴋ", callback_data=make_cb(user_id, "os_add"))],
        [InlineKeyboardButton(al_label, callback_data=make_cb(user_id, "os_autolearn"))],
        [InlineKeyboardButton("◀ 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home"))],
    ])


def owner_media_kb(user_id: int, slots: dict) -> InlineKeyboardMarkup:
    def _tag(slot: str, label: str) -> str:
        mark = "✅" if slots.get(slot) else "➕"
        return f"{mark} {label}"

    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(_tag("start_media", "𝐒ᴛᴀʀᴛ"), callback_data=make_cb(user_id, "om_pick", "start_media")),
            InlineKeyboardButton(_tag("welcome_media", "𝐖ᴇʟᴄᴏᴍᴇ"), callback_data=make_cb(user_id, "om_pick", "welcome_media")),
        ],
        [
            InlineKeyboardButton(_tag("profile_media", "𝐏ʀᴏғɪʟᴇ"), callback_data=make_cb(user_id, "om_pick", "profile_media")),
            InlineKeyboardButton(_tag("game_media", "𝐆ᴀᴍᴇ"), callback_data=make_cb(user_id, "om_pick", "game_media")),
        ],
        [
            InlineKeyboardButton(_tag("help_media", "𝐇ᴇʟᴘ"), callback_data=make_cb(user_id, "om_pick", "help_media")),
            InlineKeyboardButton(_tag("leaderboard_media", "𝐋ᴇᴀᴅᴇʀʙᴏᴀʀᴅ"), callback_data=make_cb(user_id, "om_pick", "leaderboard_media")),
        ],
        [
            InlineKeyboardButton(_tag("marry_media", "𝐌ᴀʀʀʏ"), callback_data=make_cb(user_id, "om_pick", "marry_media")),
            InlineKeyboardButton(_tag("hug_media", "𝐇ᴜɢ"), callback_data=make_cb(user_id, "om_pick", "hug_media")),
        ],
        [
            InlineKeyboardButton(_tag("kiss_media", "𝐊ɪss"), callback_data=make_cb(user_id, "om_pick", "kiss_media")),
            InlineKeyboardButton("🗑 𝐑ᴇsᴇᴛ 𝐀ʟʟ", callback_data=make_cb(user_id, "om_reset_all")),
        ],
        [InlineKeyboardButton("◀ 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home"))],
    ])


def marry_kb(target_id: int, proposer_id: int) -> InlineKeyboardMarkup:
    """Strictly locked so ONLY target user B can Accept or Reject the marriage proposal."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💍 𝐀ᴄᴄᴇᴘᴛ", callback_data=make_cb(target_id, "marry_acc", str(proposer_id))),
            InlineKeyboardButton("💔 𝐑ᴇᴊᴇᴄᴛ", callback_data=make_cb(target_id, "marry_rej", str(proposer_id))),
        ]
    ])


def profile_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎮 𝐆ᴀᴍᴇ 𝐏ʀᴏғɪʟᴇ", callback_data=make_cb(user_id, "game_prof")),
            InlineKeyboardButton("⚙ 𝐒ᴇᴛᴛɪɴɢs", callback_data=make_cb(user_id, "settings")),
        ],
        [
            InlineKeyboardButton("🔄 𝐑ᴇғʀᴇsʜ", callback_data=make_cb(user_id, "profile")),
            InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home")),
        ],
    ])


def settings_kb(user_id: int, settings_doc: dict) -> InlineKeyboardMarkup:
    lang = settings_doc.get("language", "hinglish")
    style = settings_doc.get("response_style", "natural")
    voice = "ON" if settings_doc.get("voice_replies", False) else "OFF"
    proactive = "ON" if not settings_doc.get("proactive_opt_out", False) else "OFF"
    followup = "ON" if settings_doc.get("followup_enabled", True) else "OFF"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🌐 𝐋ᴀɴɢ: {lang.title()}", callback_data=make_cb(user_id, "set_lang"))],
        [InlineKeyboardButton(f"💬 𝐒ᴛʏʟᴇ: {style.title()}", callback_data=make_cb(user_id, "set_style"))],
        [InlineKeyboardButton(f"🎙 𝐕ᴏɪᴄᴇ 𝐑ᴇᴘʟɪᴇs: {voice}", callback_data=make_cb(user_id, "tog_voice"))],
        [InlineKeyboardButton(f"🔔 𝐏ʀᴏᴀᴄᴛɪᴠᴇ 𝐃𝐌: {proactive}", callback_data=make_cb(user_id, "tog_pro"))],
        [InlineKeyboardButton(f"💭 𝐅ᴏʟʟᴏᴡ-𝐔ᴘs: {followup}", callback_data=make_cb(user_id, "tog_fol"))],
        [InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))],
    ])


def memory_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("👤 𝐏ᴇʀsᴏɴᴀʟ", callback_data=make_cb(user_id, "mem", "profile")),
            InlineKeyboardButton("❤️ 𝐑ᴇʟᴀᴛɪᴏɴs", callback_data=make_cb(user_id, "mem", "relationship")),
        ],
        [
            InlineKeyboardButton("📌 𝐄ᴠᴇɴᴛs", callback_data=make_cb(user_id, "mem", "event")),
            InlineKeyboardButton("🤝 𝐏ʀᴏᴍɪsᴇs", callback_data=make_cb(user_id, "mem", "promise")),
        ],
        [
            InlineKeyboardButton("💭 𝐔ɴғɪɴɪsʜᴇᴅ", callback_data=make_cb(user_id, "mem", "unfinished")),
            InlineKeyboardButton("🗑 𝐃ᴇʟᴇᴛᴇ 𝐀ʟʟ", callback_data=make_cb(user_id, "mem_del_ask")),
        ],
        [InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))],
    ])


def confirm_kb(user_id: int, yes_action: str, back_action: str, arg: str = "") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ 𝐂ᴏɴғɪʀᴍ", callback_data=make_cb(user_id, yes_action, arg)),
            InlineKeyboardButton("❌ 𝐂ᴀɴᴄᴇʟ", callback_data=make_cb(user_id, back_action)),
        ]
    ])


def game_center_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎁 𝐃ᴀɪʟʏ 𝐁ᴏɴᴜs", callback_data=make_cb(user_id, "g_daily")),
            InlineKeyboardButton("💼 𝐖ᴏʀᴋ", callback_data=make_cb(user_id, "g_work")),
        ],
        [
            InlineKeyboardButton("🎌 𝐀ɴɪᴍᴇ 𝐐ᴜɪᴢ", callback_data=make_cb(user_id, "quiz_new")),
            InlineKeyboardButton("🏦 𝐁ᴀɴᴋ", callback_data=make_cb(user_id, "bank")),
        ],
        [
            InlineKeyboardButton("🛒 𝐒ʜᴏᴘ", callback_data=make_cb(user_id, "shop", "protection")),
            InlineKeyboardButton("🎒 𝐈ɴᴠᴇɴᴛᴏʀʏ", callback_data=make_cb(user_id, "inventory")),
        ],
        [
            InlineKeyboardButton("🚘 𝐆ᴀʀᴀɢᴇ", callback_data=make_cb(user_id, "garage")),
            InlineKeyboardButton("🎯 𝐁ᴏᴜɴᴛʏ", callback_data=make_cb(user_id, "bounty")),
        ],
        [
            InlineKeyboardButton("🚨 𝐀ᴜᴛᴏ 𝐖ᴀɴᴛᴇᴅ", callback_data=make_cb(user_id, "wanted_info")),
            InlineKeyboardButton("🏆 𝐋ᴇᴀᴅᴇʀʙᴏᴀʀᴅ", callback_data=make_cb(user_id, "rank", "wealth")),
        ],
        [
            InlineKeyboardButton("🎁 𝐕ᴀᴜʟᴛ", callback_data=make_cb(user_id, "vault")),
            InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home")),
        ],
    ])


def bank_open_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ 𝐈 𝐀ɢʀᴇᴇ & 𝐎ᴘᴇɴ 𝐅ʀᴇᴇ 𝐁ᴀɴᴋ", callback_data=make_cb(user_id, "bank_open_yes"))],
        [InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))],
    ])


def tod_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔥 𝐓ʀᴜᴛʜ", callback_data=make_cb(user_id, "tod_truth")),
            InlineKeyboardButton("⚡ 𝐃ᴀʀᴇ", callback_data=make_cb(user_id, "tod_dare")),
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
        [InlineKeyboardButton(f"{labels[i]}. {opt}", callback_data=make_cb(cb_uid, cb_act, f"{q_idx}_{i}"))]
        for i, opt in enumerate(options)
    ]
    if not is_group_auto:
        rows.append([InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))])
    return InlineKeyboardMarkup(rows)


def bank_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📥 𝐃ᴇᴘ +$100", callback_data=make_cb(user_id, "b_dep", "10000")),
            InlineKeyboardButton("📤 𝐖ɪᴛʜ +$100", callback_data=make_cb(user_id, "b_wit", "10000")),
        ],
        [
            InlineKeyboardButton("📜 𝐇ɪsᴛᴏʀʏ", callback_data=make_cb(user_id, "b_hist")),
            InlineKeyboardButton("🔄 𝐑ᴇғʀᴇsʜ", callback_data=make_cb(user_id, "bank")),
        ],
        [InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))],
    ])


def shop_kb(user_id: int, category: str, items: list[dict[str, Any]] | None = None) -> InlineKeyboardMarkup:
    cat_rows = [
        [
            InlineKeyboardButton("🛡 𝐏ʀᴏᴛᴇᴄᴛ", callback_data=make_cb(user_id, "shop", "protection")),
            InlineKeyboardButton("🏍 𝐁ɪᴋᴇꜱ", callback_data=make_cb(user_id, "shop", "bikes")),
        ],
        [
            InlineKeyboardButton("🚘 𝐂ᴀʀꜱ", callback_data=make_cb(user_id, "shop", "cars")),
            InlineKeyboardButton("🎁 𝐆ɪғᴛꜱ", callback_data=make_cb(user_id, "shop", "gifts")),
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
            InlineKeyboardButton(
                f"🛒 {pic_badge}{it['name']} — {price_str}",
                callback_data=make_cb(user_id, "buy_ask", it["item_id"]),
            )
        ])
    return InlineKeyboardMarkup([*cat_rows, *item_rows, [InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))]])


def ranking_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💰 𝐖ᴇᴀʟᴛʜ", callback_data=make_cb(user_id, "rank", "wealth")),
            InlineKeyboardButton("🔫 𝐊ɪʟʟs", callback_data=make_cb(user_id, "rank", "kills")),
        ],
        [
            InlineKeyboardButton("☠ 𝐖ᴀɴᴛᴇᴅ", callback_data=make_cb(user_id, "rank", "wanted")),
            InlineKeyboardButton("🚘 𝐂ᴏʟʟᴇᴄᴛᴏʀs", callback_data=make_cb(user_id, "rank", "vehicles")),
        ],
        [InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "game"))],
    ])


def help_kb(user_id: int, is_group: bool = False, auto_quiz_on: bool = True) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton("♡ 𝐂ʜᴀᴛ", callback_data=make_cb(user_id, "help", "chat")),
            InlineKeyboardButton("🎮 𝐆ᴀᴍᴇ", callback_data=make_cb(user_id, "help", "game")),
        ],
        [
            InlineKeyboardButton("💍 𝐒ᴏᴄɪᴀʟ", callback_data=make_cb(user_id, "help", "social")),
            InlineKeyboardButton("🛡 𝐌ᴏᴅ & 𝐓ᴏᴏʟs", callback_data=make_cb(user_id, "help", "mod")),
        ],
        [
            InlineKeyboardButton("⚙ 𝐒ᴇᴛᴛɪɴɢs", callback_data=make_cb(user_id, "settings")),
            InlineKeyboardButton("♡ 𝐀ʙᴏᴜᴛ", callback_data=make_cb(user_id, "about")),
        ],
    ]
    if is_group:
        q_label = "🎌 𝐀ᴜᴛᴏ 𝐐ᴜɪᴢ: ON" if auto_quiz_on else "🎌 𝐀ᴜᴛᴏ 𝐐ᴜɪᴢ: OFF"
        rows.append([InlineKeyboardButton(q_label, callback_data=make_cb(0, "help_quiz_tog"))])
    rows.append([InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))])
    return InlineKeyboardMarkup(rows)


def heist_join_kb(chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🤝 𝐉ᴏɪɴ 𝐇ᴇɪsᴛ ($100)", callback_data=make_cb(0, "heist_join", str(chat_id)))]
    ])


def admin_kb(user_id: int, is_owner: bool, maintenance: bool) -> InlineKeyboardMarkup:
    maint_label = "🔴 𝐌ᴀɪɴᴛ: ON" if maintenance else "🟢 𝐌ᴀɪɴᴛ: OFF"
    rows = [
        [
            InlineKeyboardButton("📊 𝐎ᴠᴇʀᴠɪᴇᴡ", callback_data=make_cb(user_id, "admin", "overview")),
            InlineKeyboardButton("🧩 𝐏ʀᴏᴠɪᴅᴇʀs", callback_data=make_cb(user_id, "admin", "providers")),
        ],
        [
            InlineKeyboardButton("🧪 𝐓ᴇsᴛ 𝐀𝐈", callback_data=make_cb(user_id, "admin_testai")),
            InlineKeyboardButton("👥 𝐆ʀᴏᴜᴘs", callback_data=make_cb(user_id, "admin", "groups")),
        ],
        [
            InlineKeyboardButton("💰 𝐄ᴄᴏ 𝐋ᴏɢs", callback_data=make_cb(user_id, "admin", "ecologs")),
        ],
    ]
    if is_owner:
        rows.append([
            InlineKeyboardButton("👑 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ", callback_data=make_cb(user_id, "owner", "home")),
            InlineKeyboardButton(maint_label, callback_data=make_cb(user_id, "admin_maint")),
        ])
    rows.append([InlineKeyboardButton("◀ 𝐁ᴀᴄᴋ", callback_data=make_cb(user_id, "home"))])
    return InlineKeyboardMarkup(rows)


def group_welcome_kb(bot_username: str) -> InlineKeyboardMarkup:
    url = f"https://t.me/{bot_username}?start=from_group" if bot_username else "https://t.me/"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("♡ 𝐎ᴘᴇɴ 𝐏ʀɪᴠᴀᴛᴇ 𝐂ʜᴀᴛ", url=url)],
        [
            InlineKeyboardButton("🎮 𝐆ᴀᴍᴇ", callback_data=make_cb(0, "grp_game")),
            InlineKeyboardButton("❔ 𝐇ᴇʟᴘ", callback_data=make_cb(0, "grp_help")),
        ],
    ])
