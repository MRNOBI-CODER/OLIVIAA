import asyncio
"""Live Reality Engine — real-time Patna weather, India online trends, IST clock, birthday parser, and occasions."""

import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

# Patna, Bihar coordinates (Olivia's real-world base)
PATNA_LAT = 25.5941
PATNA_LON = 85.1376
WEATHER_CACHE_TTL = 1800   # 30 minutes
TRENDS_CACHE_TTL = 7200    # 2 hours

_weather_cache: dict[str, Any] = {"text": "", "fetched_at": 0.0}
_trends_cache: dict[str, Any] = {"items": [], "fetched_at": 0.0}

WMO_DESC: dict[int, str] = {
    0: "clear sky",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast/cloudy",
    45: "foggy/misty",
    48: "dense winter fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    61: "light rain",
    63: "rainy",
    65: "heavy rain",
    71: "cold mist",
    80: "rain showers",
    81: "moderate rain showers",
    82: "heavy rain showers",
    95: "thunderstorm",
    96: "thunderstorm with rain",
    99: "heavy thunderstorm",
}

MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1, "janwari": 1,
    "feb": 2, "february": 2, "farwari": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5, "mai": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

BDAY_TRIGGER = re.compile(
    r"\b(birthday|bday|b'day|janamdin|janmdin|born on|dob)\b",
    re.IGNORECASE,
)

# Fixed-date occasions: (month, day) -> (slug, label, trigger_hour_ist, trigger_min_ist, broadcast_ok)
FIXED_OCCASIONS: dict[tuple[int, int], tuple[str, str, int, int, bool]] = {
    (1, 1): ("new_year", "Happy New Year", 0, 1, True),
    (1, 14): ("makar_sankranti", "Makar Sankranti / Khichdi (Bihar festival)", 8, 0, True),
    (1, 26): ("republic_day", "Republic Day of India", 8, 0, True),
    (2, 7): ("olivia_birthday", "Olivia's own birthday (7 Feb)", 9, 0, False),
    (2, 14): ("valentines_day", "Valentine's Day", 8, 30, True),
    (8, 15): ("independence_day", "Independence Day of India", 8, 0, True),
    (10, 2): ("gandhi_jayanti", "Gandhi Jayanti", 8, 30, False),
    (12, 25): ("christmas", "Christmas", 8, 30, True),
    (12, 31): ("new_year_eve", "New Year's Eve", 21, 0, False),
}

# Major Indian lunar festivals (2026-2028) — IST dates
LUNAR_OCCASIONS: dict[tuple[int, int, int], tuple[str, str, int, int, bool]] = {
    (2026, 3, 4): ("holi", "Holi", 8, 0, True),
    (2026, 8, 28): ("raksha_bandhan", "Raksha Bandhan", 8, 0, True),
    (2026, 11, 8): ("diwali", "Diwali", 8, 30, True),
    (2026, 11, 15): ("chhath_puja", "Chhath Puja (Bihar's biggest festival!)", 7, 30, True),
    (2027, 3, 22): ("holi", "Holi", 8, 0, True),
    (2027, 8, 17): ("raksha_bandhan", "Raksha Bandhan", 8, 0, True),
    (2027, 10, 29): ("diwali", "Diwali", 8, 30, True),
    (2027, 11, 4): ("chhath_puja", "Chhath Puja (Bihar's biggest festival!)", 7, 30, True),
    (2028, 3, 11): ("holi", "Holi", 8, 0, True),
    (2028, 10, 17): ("diwali", "Diwali", 8, 30, True),
    (2028, 10, 23): ("chhath_puja", "Chhath Puja (Bihar's biggest festival!)", 7, 30, True),
}


def now_ist(now_utc: datetime | None = None) -> datetime:
    return (now_utc or datetime.now(timezone.utc)).astimezone(IST)


def ist_time_vibe(dt_ist: datetime | None = None) -> str:
    cur = dt_ist or now_ist()
    hour = cur.hour
    if 0 <= hour < 5:
        period = "late night / post-midnight"
    elif 5 <= hour < 8:
        period = "early morning"
    elif 8 <= hour < 12:
        period = "morning"
    elif 12 <= hour < 17:
        period = "afternoon"
    elif 17 <= hour < 21:
        period = "evening"
    else:
        period = "night"
    return f"{cur.strftime('%I:%M %p IST, %A %d %b %Y')} ({period})"



_DAILY_ROUTINE_SLOTS: dict[str, tuple[str, ...]] = {
    "late_night": (
        "scrolling reels in bed with headphones on, half sleepy",
        "listening to soft late-night music in your room while Inayat is asleep",
        "overthinking random life stuff and scrolling Telegram late at night",
    ),
    "early_morning": (
        "just woke up, making morning chai in the flat with Inayat",
        "getting ready for college, still half sleepy",
        "having a quiet morning walk and chai near your flat",
    ),
    "morning": (
        "attending LLB lectures at K.K. University with Ruchika",
        "sitting in college class taking half-serious notes and whispering jokes with Ruchika",
        "preparing for moot court / law notes on campus",
    ),
    "afternoon": (
        "chilling at the college canteen with chai/samosa after lectures",
        "back at the flat after college, having lunch and resting a bit",
        "revising a few LLB case notes at the flat with Inayat",
    ),
    "evening": (
        "evening chai break and light walk outside with Inayat",
        "finishing a small LLB assignment while listening to music",
        "relaxing on the balcony/terrace enjoying the evening breeze",
    ),
    "night": (
        "just finished dinner at the flat, relaxing and texting friends",
        "chilling on the bed scrolling Insta/Telegram after dinner",
        "chatting with Inayat and winding down for the night",
    ),
}


def get_daily_routine_status(dt_ist: datetime | None = None) -> str:
    """Deterministic IST routine for today's time slot so Olivia stays 100% consistent across messages."""
    cur = dt_ist or now_ist()
    h = cur.hour
    if 0 <= h < 5:
        slot = "late_night"
    elif 5 <= h < 9:
        slot = "early_morning"
    elif 9 <= h < 13:
        slot = "morning"
    elif 13 <= h < 17:
        slot = "afternoon"
    elif 17 <= h < 21:
        slot = "evening"
    else:
        slot = "night"
    options = _DAILY_ROUTINE_SLOTS[slot]
    idx = (cur.year * 37 + cur.month * 13 + cur.day * 7 + len(slot)) % len(options)
    return options[idx]


def get_today_occasion(dt_ist: datetime | None = None) -> dict[str, Any] | None:
    cur = dt_ist or now_ist()
    entry = LUNAR_OCCASIONS.get((cur.year, cur.month, cur.day)) or FIXED_OCCASIONS.get((cur.month, cur.day))
    if not entry:
        return None
    slug, label, trig_h, trig_m, broadcast_ok = entry
    return {
        "key": f"{cur.year}-{cur.month:02d}-{cur.day:02d}:{slug}",
        "slug": slug,
        "label": label,
        "trigger_hour": trig_h,
        "trigger_min": trig_m,
        "broadcast_ok": broadcast_ok,
    }


def extract_birthday_from_text(text: str, ref_ist: datetime | None = None) -> tuple[int, int] | None:
    """Parse user birthday mentions in natural Hinglish/Hindi/English."""
    raw = (text or "").strip()
    if not raw or not BDAY_TRIGGER.search(raw):
        return None

    low = raw.lower()
    month_pat = "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True))

    m1 = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({month_pat})\b", low)
    if m1:
        day, mon = int(m1.group(1)), MONTH_MAP[m1.group(2)]
        if 1 <= day <= 31:
            return day, mon

    m2 = re.search(rf"\b({month_pat})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", low)
    if m2:
        mon, day = MONTH_MAP[m2.group(1)], int(m2.group(2))
        if 1 <= day <= 31:
            return day, mon

    m3 = re.search(r"\b(\d{1,2})[/\-](\d{1,2})(?:[/\-]\d{2,4})?\b", low)
    if m3:
        day, mon = int(m3.group(1)), int(m3.group(2))
        if 1 <= day <= 31 and 1 <= mon <= 12:
            return day, mon

    m4 = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:ko|tarik|tarikh|tareekh)\b", low)
    if m4:
        day = int(m4.group(1))
        if 1 <= day <= 31:
            cur = ref_ist or now_ist()
            mon = cur.month if day >= cur.day else (cur.month % 12) + 1
            return day, mon

    return None


def _parse_rss_titles(xml_text: str, limit: int = 6) -> list[str]:
    """Extract clean trending topic titles from RSS XML without external dependencies."""
    titles: list[str] = []
    try:
        root = ET.fromstring(xml_text)
        for item in root.findall(".//item"):
            t_el = item.find("title")
            if t_el is not None and t_el.text:
                clean = t_el.text.strip()
                # Strip trailing publisher name from Google News headlines ("Title - Publisher")
                if " - " in clean and len(clean) > 35:
                    clean = clean.rsplit(" - ", 1)[0].strip()
                if clean and clean not in titles:
                    titles.append(clean[:90])
                if len(titles) >= limit:
                    break
    except Exception:
        pass
    return titles


async def get_india_live_trends(limit: int = 5, timeout: float = 5.0) -> list[str]:
    """Fetch live trending India topics (movies, viral debates, pop culture, sports) with 2-hour cache."""
    now_mono = time.monotonic()
    if _trends_cache["items"] and (now_mono - _trends_cache["fetched_at"]) < TRENDS_CACHE_TTL:
        return list(_trends_cache["items"][:limit])

    feeds = [
        "https://trends.google.com/trending/rss?geo=IN",
        "https://news.google.com/rss/headlines/section/topic/ENTERTAINMENT?hl=en-IN&gl=IN&ceid=IN:en",
    ]
    collected: list[str] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; OliviaBot/4.2)"}
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
            for url in feeds:
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200 and resp.text:
                        for t in _parse_rss_titles(resp.text, limit=4):
                            if t not in collected:
                                collected.append(t)
                except Exception:
                    continue
    except Exception as exc:
        logger.debug("Live India trends fetch skipped: %s", exc)

    if collected:
        _trends_cache["items"] = collected[:8]
        _trends_cache["fetched_at"] = now_mono
    return list(_trends_cache["items"][:limit])


def _temp_vibe(temp_c: float) -> str:
    if temp_c <= 13:
        return "kaafi thandi / chilly winter"
    if temp_c <= 20:
        return "thandi / cool & pleasant"
    if temp_c <= 28:
        return "pleasant weather"
    if temp_c <= 35:
        return "warm / garmi"
    return "bahut tez garmi / scorching hot"


async def get_patna_weather(timeout: float = 5.0) -> str:
    """Fetch live Patna weather via Open-Meteo (free, zero API key) with 30-min cache."""
    now_mono = time.monotonic()
    if _weather_cache["text"] and (now_mono - _weather_cache["fetched_at"]) < WEATHER_CACHE_TTL:
        return _weather_cache["text"]

    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={PATNA_LAT}&longitude={PATNA_LON}"
        f"&current=temperature_2m,apparent_temperature,weather_code,relative_humidity_2m"
        f"&timezone=Asia%2FKolkata"
    )
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
            if resp.status_code == 200:
                cur = resp.json().get("current") or {}
                temp = float(cur.get("temperature_2m", 24.0))
                feels = float(cur.get("apparent_temperature", temp))
                hum = int(cur.get("relative_humidity_2m", 50))
                code = int(cur.get("weather_code", 0))
                cond = WMO_DESC.get(code, "normal weather")
                summary = f"{temp:.0f}°C (feels {feels:.0f}°C), {cond}, {_temp_vibe(temp)}, humidity {hum}%"
                _weather_cache["text"] = summary
                _weather_cache["fetched_at"] = now_mono
                return summary
    except Exception as exc:
        logger.debug("Live Patna weather fetch skipped: %s", exc)
    return _weather_cache["text"]


_refresh_tasks: dict[str, asyncio.Task] = {}


def _trigger_bg_refresh(key: str, coro) -> None:
    task = _refresh_tasks.get(key)
    if task is not None and not task.done():
        coro.close()
        return
    try:
        loop = asyncio.get_running_loop()
        _refresh_tasks[key] = loop.create_task(coro)
    except RuntimeError:
        coro.close()


async def build_live_reality_context(
    dt_ist: datetime | None = None,
    include_trends: bool = True,
) -> str:
    """Build compact real-world Patna time + weather + India online trends + occasion grounding in 0ms."""
    cur = dt_ist or now_ist()
    now_mono = time.monotonic()

    weather = _weather_cache.get("text", "")
    if not weather or (now_mono - float(_weather_cache.get("fetched_at", 0.0))) >= WEATHER_CACHE_TTL:
        _trigger_bg_refresh("weather", get_patna_weather())

    trends: list[str] = []
    if include_trends:
        trends = list(_trends_cache.get("items") or [])[:5]
        if not trends or (now_mono - float(_trends_cache.get("fetched_at", 0.0))) >= TRENDS_CACHE_TTL:
            _trigger_bg_refresh("trends", get_india_live_trends(limit=5))

    occ = get_today_occasion(cur)

    parts = [
        f"- Current India time: {ist_time_vibe(cur)}",
        f"- Your consistent current activity right now: {get_daily_routine_status(cur)} "
        "(stay consistent with this if asked what you are doing — do NOT contradict yourself 10 mins later!)",
    ]
    if weather:
        parts.append(
            f"- Live Patna/Nalanda weather right now: {weather} "
            "(reflect naturally ONLY when relevant to the chat, never robotically recite numbers)"
        )
    if trends:
        parts.append(
            f"- Currently trending online in India (movies, debates, viral): {' | '.join(trends)} "
            "(you're a real college girl scrolling Insta/X — casually reference or give a genuine hot take ONLY when it fits the conversation naturally, never sound like a news bot!)"
        )
    if occ:
        parts.append(f"- Today's special occasion: {occ['label']} (wish/mention naturally if it fits the conversation!)")
    return "\n".join(parts)
