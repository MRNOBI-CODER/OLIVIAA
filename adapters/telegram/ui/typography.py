"""Exact typography & formatting utilities for OLIVIA UI panels under 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪."""

BRAND_NORMAL = "𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ"
BRAND_SPECIAL = "𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪"

_BOLD_UPPER = {chr(ord("A") + i): chr(0x1D400 + i) for i in range(26)}
_SMALL_CAPS = {
    "a": "ᴀ", "b": "ʙ", "c": "ᴄ", "d": "ᴅ", "e": "ᴇ", "f": "ғ", "g": "ɢ",
    "h": "ʜ", "i": "ɪ", "j": "ᴊ", "k": "ᴋ", "l": "ʟ", "m": "ᴍ", "n": "ɴ",
    "o": "ᴏ", "p": "ᴘ", "q": "ǫ", "r": "ʀ", "s": "ꜱ", "t": "ᴛ", "u": "ᴜ",
    "v": "ᴠ", "w": "ᴡ", "x": "x", "y": "ʏ", "z": "ᴢ",
}


def stylize_ego(text: str) -> str:
    """Convert words into exact Ego Networks style: Bold first letter + Unicode Small-Caps (e.g. '𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ')."""
    out_words: list[str] = []
    for word in text.split(" "):
        if not word:
            out_words.append("")
            continue
        chars: list[str] = []
        first_done = False
        for ch in word:
            if ch.isalpha() and ch.isascii():
                if not first_done:
                    chars.append(_BOLD_UPPER[ch.upper()])
                    first_done = True
                else:
                    chars.append(_SMALL_CAPS.get(ch.lower(), ch))
            else:
                chars.append(ch)
        out_words.append("".join(chars))
    return " ".join(out_words)


TITLES = {
    "hey": stylize_ego("Hey"),
    "olivia": stylize_ego("Olivia"),
    "my_profile": stylize_ego("My Profile"),
    "game_center": stylize_ego("Game Center"),
    "memory": stylize_ego("Memory"),
    "settings": stylize_ego("Settings"),
    "help": stylize_ego("Help"),
    "about": stylize_ego("About Olivia"),
    "privacy": stylize_ego("Privacy"),
    "admin_panel": stylize_ego("Admin Panel"),
    "bank": stylize_ego("Bank"),
    "shop": stylize_ego("Shop"),
    "ranking": stylize_ego("Ranking"),
    "brand": BRAND_NORMAL,
    "brand_special": BRAND_SPECIAL,
}


def title(key: str) -> str:
    return TITLES.get(key, stylize_ego(key.replace("_", " ")))


def fmt_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    dollars = abs(cents) / 100.0
    return f"{sign}${dollars:,.2f}"
