"""Native Telegram full-screen message effect IDs (python-telegram-bot >= 21.6)."""

EFFECT_FIRE = "5104841245755180586"       # 🔥 Kill streak, Auto-Wanted, Roast
EFFECT_CONFETTI = "5046509860389126442"   # 🎉 /start, Bank open, Jackpot, Quiz win
EFFECT_HEART = "5159385139981059251"      # ❤️ /gift, sweet welcome
EFFECT_THUMBS_UP = "5107584321108051014"  # 👍 Daily bonus / Work win


def effect_kwargs(effect_id: str | None, is_private: bool = True) -> dict:
    """Telegram currently supports message_effect_id in private chats."""
    if effect_id and is_private:
        return {"message_effect_id": effect_id}
    return {}
