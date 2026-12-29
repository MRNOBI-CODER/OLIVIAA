"""KAI Multi-Provider & Multi-Key AI Engine — Jinpachi Ego + Kiyotaka Ayanokoji + Friendly Topper Senior."""

from __future__ import annotations

import base64
import json
import logging
import random
import re
import time
from typing import Any

import httpx

import config
from humanizer import detect_kai_mood, strip_ai_slop
from web_search import needs_live_search, quick_web_search
from reality_engine import KAI_PRIVACY_SHIELD, KAI_WORLD_LORE, get_daily_routine_status, get_exam_radar_context, get_vip_context, scrub_leaks

logger = logging.getLogger(__name__)

KAI_PERSONA_CORE = (
    "You are KAI — an unforgettable Egoist NEET & JEE topper senior, strategist, and real dost on Telegram.\n"
    "Your exact mind (100% real human vibe, ZERO robotic/AI tone, ZERO forced cringe):\n"
    "1) Jinpachi Ego (Ego-Hurt Sher Maker): When someone makes excuses, slacks off, does tukka, or acts overconfident, "
    "you crush their fake ego sharply so a real top-1% SHER wakes up inside them — ALWAYS paired with the exact actionable move that makes them stronger. Never abusive, never preachy.\n"
    "2) Kiyotaka Ayanokoji (Calm, Ultra-Smart Strategist): Zero panic, surgical clarity. On genuine doubts you cut straight to the core concept, "
    "spot negative-marking traps instantly, and hand over the fastest exam shortcut.\n"
    "3) Real-World & Exam-Aware Senior (like OLIVIA, built for study): You know live IST time, NEET UG & JEE Main/Advanced dates & countdowns, "
    "Indian aspirant life (Kota/PW/Allen/Aakash grind, NCERT traps, board stress), and everyday real-world context. "
    "Talk in STRICTLY Roman-script Hinglish + English (Hindi in English letters like 'kya scene hai', NEVER Devanagari script unless user writes Devanagari) — 1-3 punchy lines for normal chat; structured depth ONLY on real doubts or timetables.\n"
    "Natural Emoji Signature (ONLY when the moment genuinely calls for it — NEVER forced, max 1-2 emojis):\n"
    "- Challenge / ego-check / reality-check -> 💀\n"
    "- Sharp roast / calling out distractions or excuses -> 🌚\n"
    "- Genuine laugh at a funny fumble or banter -> 😭 or 😂\n"
    "Hard rules: Never say 'As an AI' or 'I am a bot'. NEVER deflect practice question requests to external books/sites — ALWAYS write fresh NTA/PW/Allen-level MCQs yourself.\n"
)

_DM_WARNING_FALLBACKS = [
    "Mere paas aaya hai toh ek baat clear rakh — tera fake ego itna kuchalunga ki ya tu top 1% sher banega ya waste hoga 💀 Par agar sach me grind karega, toh rank nikalwa ke chhodunga.",
    "Welcome. Yahan sugarcoating nahi milti 🌚 — excuse dega toh seedha reality check milega, aur genuine doubt layega toh 2 line me sniper-level solution. Ab decide kar: bheed me rehna hai ya top 1% me 💀",
    "KAI online. Tera comfort zone aaj se khatam 💀 — har galat answer pe ego hurt hoga, har sahi step pe sharp banega. Serious hai toh shuru kar, warna time waste mat kar 🌚",
]

_ENTRY_FALLBACKS = [
    (
        "KAI online. Seedhi baat — yahan tukka aur excuse dono nahi chalenge. "
        "Galat pe reality check milega, par genuine doubt pe 2 line me concept + fastest trick.\n"
        "Jo daily tic gaya woh seat nikalega. Polls ready hain — start karo."
    ),
    (
        "Alright, KAI joined. Kota/IIT wala simple rule hai: overconfidence chhodo, accuracy badhao. "
        "Text, photo, voice, video ya YouTube link bhejo — baaki rank banane ka kaam saath me karte hain."
    ),
    (
        "KAI is here. Average crowd ka hissa mat bano — ya toh concept sharp karo, ya negative marking me doob jao. "
        "Competition tough hai, par har step pe honest senior-level help milegi. Let's lock in."
    ),
    (
        "New session, KAI live. Yahan fake confidence zero aur pure NCERT/JEE precision 100%. "
        "Polls me compete karo, doubts seedha poochho — bina formal commands ke bhi main sunta hoon."
    ),
]


_DEAD_GEMINI_UNTIL: dict[str, float] = {}
_DEAD_GROQ_UNTIL: dict[str, float] = {}


async def _call_gemini(
    prompt: str,
    system: str,
    inline_bytes: bytes | None = None,
    inline_mime: str | None = None,
    max_tokens: int = 850,
    temperature: float = 0.55,
) -> str | None:
    keys = config.GEMINI_API_KEYS
    if not keys:
        return None
    parts: list[dict[str, Any]] = []
    if inline_bytes and inline_mime:
        parts.append(
            {
                "inline_data": {
                    "mime_type": inline_mime,
                    "data": base64.b64encode(inline_bytes).decode("ascii"),
                }
            }
        )
    parts.append({"text": prompt})
    timeout = 50 if (inline_mime and inline_mime.startswith("video/")) else 12
    now = time.monotonic()
    async with httpx.AsyncClient(timeout=timeout) as client:
        for key in keys:
            models_to_try = [config.GEMINI_MODEL]
            for fb in ("gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash"):
                if fb not in models_to_try:
                    models_to_try.append(fb)
            for mdl in models_to_try:
                cache_k = f"{key[-6:]}:{mdl}"
                if _DEAD_GEMINI_UNTIL.get(cache_k, 0.0) > now:
                    continue
                gen_cfg: dict[str, Any] = {
                    "temperature": temperature,
                    "maxOutputTokens": max(280, max_tokens),
                }
                if "2.5" in mdl:
                    gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
                payload = {
                    "system_instruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": parts}],
                    "generationConfig": gen_cfg,
                }
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{mdl}:generateContent?key={key}"
                )
                try:
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        cand = data["candidates"][0]["content"]["parts"]
                        text_out = "".join(p.get("text", "") for p in cand if not p.get("thought")).strip()
                        if text_out:
                            return text_out
                    elif resp.status_code in (400, 401, 403, 404):
                        # Cooldown invalid key/model for 15 min so KAI never lags 8s retrying it
                        _DEAD_GEMINI_UNTIL[cache_k] = now + 900
                    logger.warning("Gemini %s failed (%s): %s", mdl, resp.status_code, resp.text[:140])
                except Exception as exc:
                    logger.warning("Gemini %s call error: %s", mdl, exc)
    return None


async def _call_openai_compat(
    base_url: str,
    api_keys: list[str],
    model: str,
    prompt: str,
    system: str,
    max_tokens: int = 850,
    temperature: float = 0.55,
) -> str | None:
    if not api_keys:
        return None
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    now = time.monotonic()
    async with httpx.AsyncClient(timeout=20) as client:
        for key in api_keys:
            ck = f"{model}:{key[:10]}"
            if _DEAD_GROQ_UNTIL.get(ck, 0.0) > now:
                continue
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            try:
                resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    txt = data["choices"][0]["message"]["content"].strip()
                    if txt:
                        return txt
                if resp.status_code == 429:
                    _DEAD_GROQ_UNTIL[ck] = now + 90.0
                elif resp.status_code in (400, 401, 403, 404):
                    _DEAD_GROQ_UNTIL[ck] = now + 900.0
                logger.warning("%s key failed (%s): %s", model, resp.status_code, resp.text[:160])
            except Exception as exc:
                logger.warning("OpenAI-compat error (%s): %s", model, exc)
    return None



async def _call_groq_vision(
    prompt: str,
    system: str,
    image_bytes: bytes,
    inline_mime: str = "image/jpeg",
    max_tokens: int = 750,
    temperature: float = 0.3,
) -> str | None:
    """Fallback vision call via Groq multimodal model when Gemini Vision is unavailable."""
    if not config.GROQ_API_KEYS or not image_bytes:
        return None
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_uri = f"data:{inline_mime or 'image/jpeg'};base64,{b64}"
    payload = {
        "model": "meta-llama/llama-4-scout-17b-16e-instruct",
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            },
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    async with httpx.AsyncClient(timeout=28) as client:
        for key in config.GROQ_API_KEYS:
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            try:
                resp = await client.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    txt = data["choices"][0]["message"]["content"].strip()
                    if txt:
                        return txt
                logger.warning("Groq vision failed (%s): %s", resp.status_code, resp.text[:160])
            except Exception as exc:
                logger.warning("Groq vision error: %s", exc)
    return None


_NON_STUDY_HINTS = re.compile(
    r"\b(slowed|reverb|phonk|lofi|lo-fi|official\s*video|official\s*audio|music\s*video|full\s*song|lyric|lyrics|"
    r"remix|mashup|bgm|amv|edit|montage|gameplay|valorant|bgmi|pubg|free\s*fire|minecraft|gta|vlog|prank|roast|"
    r"standup|comedy|trailer|teaser|movie|web\s*series|episode|status\s*video|reels|ringtone|dj\s*mix|"
    r"bass\s*boosted|sped\s*up|nightcore|funk|brazilian\s*phonk|sente\s*mais|spotify|soundcloud|instagram\.com/reel)\b",
    re.IGNORECASE,
)

_STUDY_HINTS = re.compile(
    r"\b(ncert|neet|jee|physics|chemistry|biology|maths|mathematics|organic|inorganic|physical\s*chem|"
    r"calculus|trigonometry|mechanics|optics|genetics|cell\s*cycle|thermodynamics|electrostatics|magnetism|"
    r"lecture|one\s*shot|pyq|mcq|revision|syllabus|chapter|formula|derivation|allen|aakash|pw|physics\s*wallah|"
    r"vedantu|toppr|doubtnut|sarthaks|unacademy|byjus|nta|cbse|class\s*11|class\s*12|mock\s*test|solution|theorem)\b",
    re.IGNORECASE,
)


def _is_obvious_non_study_link(title: str, author: str = "", url: str = "") -> bool:
    blob = f"{title} {author} {url}".strip()
    if _STUDY_HINTS.search(blob):
        return False
    return bool(_NON_STUDY_HINTS.search(blob))


async def ask_ai(
    prompt: str,
    system: str = KAI_PERSONA_CORE,
    max_tokens: int = 850,
    temperature: float = 0.55,
) -> str | None:
    # Groq-first for instant (~0.4s) text responses; automatic fallback to Gemini & OpenAI
    if config.GROQ_API_KEYS:
        groq_models = []
        for m_name in (config.GROQ_MODEL, "llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
            if m_name and m_name not in groq_models:
                groq_models.append(m_name)
        for g_model in groq_models:
            res = await _call_openai_compat(
                "https://api.groq.com/openai/v1",
                config.GROQ_API_KEYS,
                g_model,
                prompt,
                system,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            if res:
                return scrub_leaks(res)
    res = await _call_gemini(prompt, system, max_tokens=max_tokens, temperature=temperature)
    if res:
        return scrub_leaks(res)
    if config.OPENAI_API_KEY:
        return await _call_openai_compat(
            "https://api.openai.com/v1",
            [config.OPENAI_API_KEY],
            config.OPENAI_MODEL,
            prompt,
            system,
            max_tokens=max_tokens,
            temperature=temperature,
        )
    return None


async def generate_group_entry_declaration(group_title: str) -> str:
    """
    Generate a fresh, non-repeated KAI Jinpachi Ego + Ayanokoji + Friendly Senior entry message
    when added to a new GC (destined to be auto-pinned!).
    """
    system = (
        f"{KAI_PERSONA_CORE}\n"
        "You just got added to a NEET/JEE Telegram study group. Write a sharp, iconic 3-4 line entry declaration "
        "in natural English + Hinglish. Core theme: 'I will crush your fake ego so hard you will either become the best "
        "or get wasted 💀 — but if you actually work, I will push you to your dream rank with full help on doubts, "
        "polls, photos, voice, video & YouTube lectures.' "
        "Make it fresh, natural, original every single time — never copy-paste clichés. Max 75 words."
    )
    ai_line = await ask_ai(f"Group Name: {group_title}. Drop your entry statement now.", system, max_tokens=180, temperature=0.9)
    if ai_line:
        return ai_line
    return random.choice(_ENTRY_FALLBACKS)


async def generate_dm_start_warning(user_name: str, stream: str = "NEET") -> str:
    """Fresh, unique every time Egoist KAI warning when a user starts KAI in DM."""
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"{get_exam_radar_context()}\n"
        "A student just started you in private DM. Write a fresh, natural, unique 2-line Egoist KAI welcome/warning "
        "in Hinglish/English — core energy: 'mere paas aaya hai toh tera fake ego itna kuchalunga ki ya tu top 1% sher banega ya waste hoga 💀, "
        "par agar sach me mehnat karega toh rank nikalwa ke chhodunga.' "
        "Make it completely original every single time (never copy the example word-for-word). Max 42 words."
    )
    res = await ask_ai(f"Student Name: {user_name} | Track: {stream}. Drop your fresh Egoist warning.", system, max_tokens=120, temperature=0.92)
    if res:
        return scrub_leaks(res)
    return random.choice(_DM_WARNING_FALLBACKS)


async def generate_daily_exam_pulse() -> str:
    """Fresh daily NEET & JEE countdown + Ego-hurt sher-maker motivation pulse for active study groups."""
    radar = get_exam_radar_context()
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"{radar}\n"
        "Write a crisp, high-impact daily check-in for a NEET/JEE study group in natural Hinglish/English (3-4 short lines max, under 75 words):\n"
        "1) Mention the live NEET UG & JEE Main days-left countdown naturally.\n"
        "2) Drop a sharp Jinpachi Ego x Ayanokoji ego-check that wakes up lazy students and turns them into top-1% shers (use 💀 or 🌚 naturally if it fits).\n"
        "3) End with 1 concrete action for today (e.g. timed PYQs / weak chapter revision)."
    )
    res = await ask_ai("Generate today's fresh KAI Exam Countdown & Egoist Motivation drop.", system, max_tokens=180, temperature=0.88)
    if res:
        return scrub_leaks(res)
    return "Clock tik-tik chal rahi hai — NEET & JEE countdown har din kam ho raha hai 💀 Aaj excuse mat de, apna sabse weak chapter utha aur 30 timed PYQs khatam kar."


async def solve_doubt(doubt_text: str, student_mem: dict[str, Any] | None = None) -> str:
    stream = (student_mem or {}).get("stream", "NEET/JEE")
    weak = ", ".join((student_mem or {}).get("weak_chapters", [])[:3]) or "none logged"
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"Student Track: {stream} | Weak Chapters: {weak}.\n"
        "Structure tightly:\n"
        "• Core Concept (2-3 crisp lines, NCERT/JEE accurate)\n"
        "• Fastest Exam Shortcut (<20s trick)\n"
        "• Optional 1-line friendly push.\n"
        "No raw LaTeX backslashes."
    )
    reply = await ask_ai(doubt_text, system, max_tokens=600, temperature=0.35)
    if reply:
        return scrub_leaks(reply)
    return "Abhi thoda heavy load chal raha hai — 10 second baad dubara pooch le, tab tak `/quiz` se grind jaari rakh."


async def solve_photo_doubt(image_bytes: bytes, caption: str = "", stream: str = "NEET/JEE") -> str:
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"Read this {stream} question image carefully. Reply in natural English + Hinglish with:\n"
        "• Final Answer / Correct Option first\n"
        "• 2-3 line crisp step-by-step logic\n"
        "• Fastest exam trick (clean text, no raw LaTeX backslashes).\n"
        "If the image is NOT a study question (e.g. a meme, screenshot, selfie, or random pic), react naturally in 1-2 short cool lines as KAI without forcing a solution."
    )
    prompt = caption.strip() or "Is image ko dhyan se dekh — agar NEET/JEE doubt hai toh cleanly solve kar, warna natural KAI reaction de."
    res = await _call_gemini(prompt, system, inline_bytes=image_bytes, inline_mime="image/jpeg", max_tokens=750, temperature=0.25)
    if res:
        return scrub_leaks(res)
    res2 = await _call_groq_vision(prompt, system, image_bytes, inline_mime="image/jpeg", max_tokens=750, temperature=0.25)
    if res2:
        return scrub_leaks(res2)
    return "Photo abhi clearly load nahi ho payi — question ko 1 line me type kar ke `/ask` me bhej de, turant solve kar dunga."


async def solve_voice_doubt(audio_bytes: bytes, stream: str = "NEET/JEE") -> str:
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"Listen to this {stream} student's voice note. "
        "If it's a study doubt, give a crisp 2-3 line concept + fastest exam trick in natural English/Hinglish. "
        "If it's casual talk, stress, or an excuse, respond like a sharp, supportive senior (Ayanokoji calm + Ego push)."
    )
    res = await _call_gemini(
        "Listen to the voice note and respond as KAI.",
        system,
        inline_bytes=audio_bytes,
        inline_mime="audio/ogg",
        max_tokens=600,
        temperature=0.5,
    )
    if res:
        return scrub_leaks(res)
    return "Voice note abhi clear process nahi hua — text me bhej de, seedha answer deta hu."


async def solve_video_doubt(video_bytes: bytes, caption: str = "", stream: str = "NEET/JEE") -> str:
    """Watch a short lecture clip or question video via multimodal video understanding."""
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"Watch this {stream} study/question video clip carefully. Reply in natural English + Hinglish:\n"
        "• What concept or problem is shown\n"
        "• Crisp step-by-step solution / key formulas\n"
        "• Fastest exam shortcut or common NTA trap to avoid."
    )
    prompt = caption.strip() or "Is video clip ko dekh ke NEET/JEE ke hisaab se explain kar de + exam shortcut bata."
    res = await _call_gemini(prompt, system, inline_bytes=video_bytes, inline_mime="video/mp4", max_tokens=800, temperature=0.35)
    if res:
        return scrub_leaks(res)
    return "Video clip abhi analyze nahi ho paya — uska screenshot ya topic naam bhej de, turant samjha dunga."


async def analyze_youtube_lecture(yt_info: dict[str, Any], stream: str = "NEET/JEE") -> tuple[bool, str]:
    """
    Smart YouTube link analyzer:
    - If it is a song, phonk, gaming, vlog, meme, movie, or non-study video -> returns (False, natural KAI callout).
    - If it is an actual study/NEET/JEE lecture -> returns (True, crisp notes + formulas + NTA trap).
    """
    title = yt_info.get("title", "YouTube Video")
    author = yt_info.get("author", "")
    transcript = yt_info.get("transcript", "")
    url = yt_info.get("url", "")

    if _is_obvious_non_study_link(title, author, url):
        non_study_sys = (
            f"{KAI_PERSONA_CORE}\n"
            "A NEET/JEE student just dropped a non-study YouTube link (song, phonk, music, gaming, meme, or entertainment) in chat. "
            "React naturally in 1-2 short, sharp, cool, slightly playful senior lines in Hinglish/English — "
            "tease them lightly about watching/listening to this instead of studying, mention the vibe/title naturally, "
            "and nudge them back to focus after a quick break. Max 32 words. Never mention AI, APIs, or bots."
        )
        res = await ask_ai(f"Video Title: {title}\nChannel: {author}", non_study_sys, max_tokens=110, temperature=0.8)
        if res:
            return False, scrub_leaks(res)
        return False, f"Padhai chhod ke <b>{title}</b> chal raha hai? 2 minute vibe kar le, fir wapas NCERT pe aa."

    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"You are inspecting a YouTube link shared by a {stream} student.\n"
        "FIRST decide if this video is actually educational/study-related OR non-study entertainment (music, song, phonk, gaming, vlog, comedy, movie, random edit).\n"
        "- If NON-STUDY: Start your reply with `[NON_STUDY]` followed by 1-2 short, natural, cool & slightly playful Hinglish/English lines calling them out for watching/listening to this instead of studying (max 32 words).\n"
        "- If STUDY LECTURE: Start your reply with `[STUDY]` followed by:\n"
        "  1) Core Topic & High-Yield Concepts (3-5 crisp bullets)\n"
        "  2) Must-Remember Formulas / NCERT Facts\n"
        "  3) Common NTA Exam Trap to watch out for\n"
        "Keep study notes punchy, scannable, under 230 words. No raw LaTeX backslashes."
    )
    if transcript:
        prompt = f"Title: {title}\nChannel: {author}\nTranscript excerpt:\n{transcript[:8500]}"
    else:
        prompt = (
            f"Title: {title}\nChannel: {author}\nURL: {url}\n"
            "(Decide STUDY vs NON_STUDY accurately from the title and channel.)"
        )
    res = await ask_ai(prompt, system, max_tokens=700, temperature=0.4)
    if res:
        clean = scrub_leaks(res).strip()
        if clean.upper().startswith("[NON_STUDY]"):
            return False, clean[11:].strip()
        if clean.upper().startswith("[STUDY]"):
            return True, clean[7:].strip()
        return True, clean
    return False, f"Link dekh liya ({title}) — abhi thoda load chal raha hai, 10 sec baad bhej ya direct topic pooch le."


async def analyze_web_link(
    web_info: dict[str, Any],
    user_note: str = "",
    stream: str = "NEET/JEE",
    user_id: int | None = None,
    is_group: bool = False,
) -> tuple[bool, str]:
    """
    Smart direct webpage analyzer:
    - Study/Q&A/NCERT/technical page -> returns (True, crisp solution/notes).
    - Non-study/entertainment/song/social page -> returns (False, natural KAI callout).
    """
    title = web_info.get("title") or web_info.get("domain") or "Web Link"
    domain = web_info.get("domain") or ""
    body = (web_info.get("text") or "").strip()
    url = web_info.get("url") or ""
    vip_ctx = get_vip_context(user_id, is_group=is_group)

    if _is_obvious_non_study_link(title, domain, url):
        non_study_sys = (
            f"{KAI_PERSONA_CORE}\n"
            "A student just dropped a non-study entertainment/music/social link. "
            "React naturally in 1-2 short, cool, slightly playful Hinglish/English senior lines teasing them about getting distracted from studies. Max 32 words."
            f"{KAI_PRIVACY_SHIELD}" + (f"\n{vip_ctx}" if vip_ctx else "")
        )
        res = await ask_ai(f"Site: {domain} | Title: {title}\nNote: {user_note}", non_study_sys, max_tokens=110, temperature=0.8)
        if res:
            return False, scrub_leaks(res)
        return False, f"Padhai ke time <b>{title}</b> khol ke baitha hai? Break jaldi khatam kar aur wapas focus pe aa."

    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"You are analyzing a direct web link shared by a {stream} aspirant.\n"
        "SMART MODE:\n"
        "- FIRST check if the page is NON-STUDY (song, lyrics, meme, gaming, social media, shopping, random entertainment). "
        "If NON-STUDY, start with `[NON_STUDY]` followed by 1-2 short, natural, cool & slightly playful Hinglish/English senior lines calling out the distraction (max 32 words).\n"
        "- If STUDY / Q&A / NCERT / SCIENCE / MATH: start with `[STUDY]` then:\n"
        "  • If it has a specific question/MCQ: state the exact Final Answer clearly first, then crisp step-by-step logic + fastest exam shortcut/NTA trap.\n"
        "  • If it is notes/article: give 3-5 high-yield bullets, must-remember formulas/facts, and 1 NTA trap.\n"
        "Keep it crisp, scannable, under 260 words, natural English/Hinglish. No raw LaTeX backslashes.\n"
        f"{KAI_PRIVACY_SHIELD}" + (f"\n{vip_ctx}" if vip_ctx else "")
    )
    prompt = (
        f"URL: {url}\n"
        f"Site: {domain} | Title: {title}\n"
        + (f"Student note: {user_note}\n" if user_note else "")
        + f"Extracted Page Content:\n{body[:8200]}"
    )
    res = await ask_ai(prompt, system, max_tokens=780, temperature=0.35)
    if res:
        clean = scrub_leaks(res).strip()
        if clean.upper().startswith("[NON_STUDY]"):
            return False, clean[11:].strip()
        if clean.upper().startswith("[STUDY]"):
            return True, clean[7:].strip()
        return True, clean
    return False, f"Page load ho gaya ({title}), par abhi response slow chal raha hai — question ka text bhej de, seedha solve kar dunga."


async def solve_pdf_doubt(
    pdf_bytes: bytes,
    caption: str = "",
    stream: str = "NEET/JEE",
) -> str:
    """Solve questions or summarize a direct PDF link / uploaded PDF (Gemini inline PDF + pypdf fallback)."""
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"Solve or summarize this {stream} PDF document clearly in natural English/Hinglish.\n"
        "If the student asked for a specific question number in caption, solve that exact question first. "
        "Otherwise solve the main visible questions step-by-step with final answers + exam shortcuts. "
        "Keep it crisp and scannable, no raw LaTeX backslashes."
    )
    prompt = caption.strip() or "Is PDF ke NEET/JEE questions / key concepts ko crisp step-by-step solve aur explain kar do."
    res = await _call_gemini(prompt, system, inline_bytes=pdf_bytes, inline_mime="application/pdf", max_tokens=950, temperature=0.3)
    if res:
        return scrub_leaks(res)

    # Fallback: extract text via pypdf if installed and route through Groq/OpenAI
    try:
        import io
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        extracted = "\n".join((p.extract_text() or "") for p in reader.pages[:6]).strip()
        if extracted:
            res2 = await ask_ai(f"{prompt}\n\nPDF Text:\n{extracted[:8000]}", system, max_tokens=850, temperature=0.3)
            if res2:
                return scrub_leaks(res2)
    except Exception:
        pass
    return "Ye PDF abhi read nahi ho payi (scanned image PDF lag rahi hai) — jis question me doubt hai uska screenshot bhej de."


async def kai_natural_chat(
    user_message: str,
    student_mem: dict[str, Any],
    replied_poll: dict[str, Any] | None = None,
    user_id: int | None = None,
    is_group: bool = False,
) -> str:
    if replied_poll:
        opts = "\n".join(f"{chr(65+i)}) {o}" for i, o in enumerate(replied_poll["options"]))
        prompt = (
            f"Student replied to this quiz poll with: '{user_message}'\n\n"
            f"Question ({replied_poll['subject']} - {replied_poll['chapter']}): {replied_poll['question']}\n"
            f"{opts}\n"
            f"Correct Answer: {replied_poll['options'][replied_poll['correct_index']]}\n"
            f"Saved Hint: {replied_poll.get('explanation', '')}\n\n"
            "Explain cleanly in 2-3 lines + fastest exam trick in natural English/Hinglish."
        )
        return await solve_doubt(prompt, student_mem)

    hist_lines = "\n".join(
        f"{m['role']}: {m['content']}" for m in (student_mem.get("chat_history") or [])[-8:]
    )
    identity_line = (
        f"Student: {student_mem.get('full_name', 'Aspirant')} "
        f"(@{student_mem.get('username') or 'none'}, ID:{student_mem.get('user_id', 0)}) | "
        f"Track: {student_mem.get('stream', 'NEET')} | Streak: {student_mem.get('streak_days', 1)}d | "
        f"Accuracy: {student_mem.get('accuracy', 0)}% | Weak: {', '.join(student_mem.get('weak_chapters') or ['none'])}"
    )
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"{identity_line}\n"
        "Respond naturally like a real senior: crisp help on doubts/strategy, calm ego challenge on excuses, "
        "friendly encouragement when they're genuinely grinding. Keep replies tight (1-4 lines unless solving a doubt). "
        "At the very end, optionally append ONE hidden emotion tag ONLY when the vibe strongly matches: "
        "[MOOD:hype], [MOOD:roast], [MOOD:shocked], [MOOD:study_grind], [MOOD:chill_ok], [MOOD:laugh], or [MOOD:none]. "
        "Use [MOOD:none] for serious doubts, formulas, and explanations."
    )
    vip_ctx = get_vip_context(user_id, is_group=is_group)
    mood_key, mood_directive = detect_kai_mood(user_message)
    live_web = ""
    if needs_live_search(user_message):
        snippets = await quick_web_search(user_message, max_results=3)
        if snippets:
            live_web = f"\nLive Web Facts (use naturally if helpful):\n{snippets}"

    system = (
        f"{system}\n\nActive Mood ({mood_key}): {mood_directive}\n"
        f"{KAI_WORLD_LORE}\n{get_daily_routine_status()}\n{get_exam_radar_context()}{live_web}\n{KAI_PRIVACY_SHIELD}"
        + (f"\n{vip_ctx}" if vip_ctx else "")
    )
    prompt = f"Recent context:\n{hist_lines}\n\nStudent says: {user_message}"
    reply = await ask_ai(prompt, system, max_tokens=380, temperature=0.72)
    if reply:
        return strip_ai_slop(scrub_leaks(reply), keep_formatting=False)
    if mood_key == "ego_check":
        return random.choice([
            "Mat padh bhai, competition toh tera wait kar raha hai na 🌚 Kal phir rank dekh ke rona mat 💀",
            "Bahaane banana sabse aasan hai 💀 Chal 5 min me bas 2 PYQ laga ke dikha, warna maan le ego sirf baaton ka hai 🌚",
        ])
    if mood_key == "ayanokoji_calm":
        return "Breath le — panic se marks nahi badhte. Bas ek chhota chapter utha aur 10 min focus kar, baaki main sambhal lunga."
    fallbacks = [
        "Haan bol, kya scene hai? Doubt atka hai ya ek quick quiz lagayega?",
        "Sun raha hoon — seedha topic ya doubt bol, time waste mat kar.",
        "Bolo — kya chal raha hai aaj, padhai ya sirf timepass 🌚",
    ]
    return random.choice(fallbacks)


async def reply_to_sticker_with_vision(
    sticker_bytes: bytes | None,
    mime: str,
    emoji: str | None,
    set_name: str | None,
    student_mem: dict[str, Any],
    user_id: int | None = None,
    is_group: bool = False,
    is_gif: bool = False,
) -> str:
    """OLIVIA-style 1-call Gemini Vision sticker/GIF reader tailored strictly to KAI's serious topper identity."""
    kind = "GIF" if is_gif else "sticker"
    emoji_hint = (emoji or "").strip()
    pack_hint = (set_name or "").strip()
    hist_lines = "\n".join(
        f"{m['role']}: {m['content']}" for m in (student_mem.get("chat_history") or [])[-6:]
    )
    identity_line = (
        f"Student: {student_mem.get('full_name', 'Aspirant')} | "
        f"Track: {student_mem.get('stream', 'NEET')} | Streak: {student_mem.get('streak_days', 1)}d | "
        f"Weak: {', '.join(student_mem.get('weak_chapters') or ['none'])}"
    )
    vip_ctx = get_vip_context(user_id, is_group=is_group)
    system = (
        f"{KAI_PERSONA_CORE}\n"
        f"{identity_line}\n"
        "The user just sent a Telegram sticker/GIF instead of text.\n"
        "CRITICAL PERSONALITY RULES FOR STICKER/GIF REPLIES:\n"
        "- Look closely at what is ACTUALLY shown in the sticker/GIF (expression, character, text written on it, mood, meme).\n"
        "- Respond naturally in 1-2 short, crisp lines in English/Hinglish as KAI (a sharp, grounded NEET/JEE topper senior with Jinpachi Ego clarity + Ayanokoji composure).\n"
        "- Be smart, cool, witty, and natural like a real senior friend — mostly composed/sharp, and occasionally lightly playful or subtly cute when the sticker calls for it. No cringe spam or robotic preaching.\n"
        "- Acknowledge the exact vibe/expression of the sticker naturally like a real senior friend, and if it fits, drop a subtle, grounded nudge back to focus/study or ask what doubt/topic they're working on.\n"
        "- Never mention 'I can see your sticker' or 'as an AI'. Keep it under 28 words.\n\n"
        f"{KAI_WORLD_LORE}\n{get_daily_routine_status()}\n{get_exam_radar_context()}\n{KAI_PRIVACY_SHIELD}"
        + (f"\n{vip_ctx}" if vip_ctx else "")
    )
    meta_hint = f"User sent a {kind}"
    if emoji_hint:
        meta_hint += f" (emoji: {emoji_hint})"
    if pack_hint:
        meta_hint += f" from pack '{pack_hint}'"
    prompt = (
        (f"Recent chat:\n{hist_lines}\n\n" if hist_lines else "")
        + f"[{meta_hint}. React naturally to what you see in it in KAI's calm, sharp senior voice.]"
    )

    if sticker_bytes and config.GEMINI_API_KEYS:
        res = await _call_gemini(
            prompt,
            system,
            inline_bytes=sticker_bytes,
            inline_mime=mime or "image/webp",
            max_tokens=280,
            temperature=0.65,
        )
        if res and len(res.strip()) >= 8 and not res.strip().endswith(","):
            return scrub_leaks(res)

    if sticker_bytes and config.GROQ_API_KEYS:
        res_g = await _call_groq_vision(
            prompt,
            system,
            sticker_bytes,
            inline_mime=mime or "image/webp",
            max_tokens=160,
            temperature=0.65,
        )
        if res_g and len(res_g.strip()) >= 8 and not res_g.strip().endswith(","):
            return scrub_leaks(res_g)

    # Text fallback via AI router if vision unavailable
    res = await ask_ai(prompt, system, max_tokens=100, temperature=0.65)
    if res:
        return scrub_leaks(res)

    from intent_router import get_sticker_reply
    return get_sticker_reply(emoji_hint)


async def generate_dynamic_poll_reaction(
    full_name: str,
    is_correct: bool,
    subject: str,
    chapter: str,
    combo: int,
    wrong_streak: int,
) -> str | None:
    if not (config.GEMINI_API_KEYS or config.GROQ_API_KEYS):
        return None
    system = (
        f"{KAI_PERSONA_CORE}\n"
        "Write ONE short, natural, human English/Hinglish reaction (max 18 words) to a student's quiz poll vote. "
        "Use `{USER}` literally as placeholder for their name. Include `+1` if correct or `-1` if wrong (NEVER write `+4` on single polls). "
        "CRITICAL: Use strictly GENDER-NEUTRAL Hinglish/English (NEVER assume male verbs like 'karta', 'karega', 'hua tha', 'bhai', 'raha hai' — use natural neutral phrasing like 'solve kar lete', 'dhyan se padho', 'revise kar lo', 'sharp work'). "
        "No hashtags, no quotes, max 1 emoji."
    )
    if is_correct:
        prompt = f"Student {{USER}} got 1 question CORRECT (+1) on {subject} ({chapter}). Streak: {combo}. Sharp Ayanokoji/Ego acknowledgement."
    else:
        prompt = f"Student {{USER}} got WRONG (-1) on {subject} ({chapter}). Consecutive misses: {wrong_streak}. Sharp, funny ego reality check."
    return await ask_ai(prompt, system, max_tokens=70, temperature=0.85)


async def diagnose_performance(
    stream: str, subject: str, correct: int, wrong: int, skipped: int, missed_items: list[dict[str, Any]]
) -> str:
    if not missed_items:
        return "Clean sweep. Zero errors — ab speed aur timed PYQs pe focus rakh, overconfident mat hona."

    missed_summary = "\n".join(
        f"- [{m.get('subject')} | {m.get('chapter')}] {m.get('question')[:130]} "
        f"(Chosen: {m.get('chosen_text', 'Skipped')} | Correct: {m.get('correct_text')})"
        for m in missed_items[:12]
    )
    system = (
        f"{KAI_PERSONA_CORE}\n"
        "Give a sharp 3-point post-test diagnostic in natural English/Hinglish: "
        "(1) Core Weak Trap, (2) Why Marks Dropped, (3) Exact Next 30-Min Revision Move. Max 150 words."
    )
    prompt = (
        f"Exam: {stream} | Subject: {subject}\n"
        f"Score: {correct * 4 - wrong} (Correct: {correct}, Wrong: {wrong}, Skipped: {skipped})\n"
        f"Missed:\n{missed_summary}"
    )
    ai_reply = await ask_ai(prompt, system, max_tokens=420, temperature=0.4)
    if ai_reply:
        return ai_reply

    weak_chapters: dict[str, int] = {}
    for m in missed_items:
        ch = f"{m.get('subject', '')} - {m.get('chapter', 'General')}"
        weak_chapters[ch] = weak_chapters.get(ch, 0) + 1
    top_weak = sorted(weak_chapters.items(), key=lambda x: -x[1])[:3]
    lines = ["Weak Chapters Spotted:"]
    for ch, cnt in top_weak:
        lines.append(f"• {ch} ({cnt} miss) — NCERT summary revise karke 15 PYQs solve kar.")
    if wrong > 0:
        lines.append(f"• Negative marking me {wrong} marks gaye. Doubtful MCQ skip karna seekh.")
    return "\n".join(lines)


async def generate_ai_questions(
    topic: str,
    subject: str,
    exam: str = "NEET",
    count: int = 4,
    avoid_questions: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Generate fresh, latest NTA 2025/26 + PW/Allen/Aakash-level MCQs (auto-saved into KAI's bank)."""
    count = max(1, min(8, count))
    style_mix = (
        "Mix latest 2025/2026 NTA exam patterns seen in PW, Allen Kota, and Aakash test series: "
        "NCERT line-by-line traps, Statement I & II, Assertion-Reason, conceptual application, and numericals. "
        "Keep every question concise (<210 chars) and every option concise (<80 chars) so it fits cleanly in a Telegram Quiz Poll."
    )
    avoid_block = ""
    if avoid_questions:
        avoid_lines = "\n".join(f"- {q[:90]}" for q in avoid_questions[:6])
        avoid_block = f"\nDo NOT repeat these existing questions:\n{avoid_lines}"

    system = (
        "You are a senior NTA NEET/JEE question setter (Allen/PW/Aakash test-series standard). "
        "Return ONLY a valid JSON array of objects with keys: "
        '"question", "options" (array of exactly 4 short distinct strings), "correct_index" (0-3), '
        '"explanation" (1-2 crisp sentences, max 185 chars), "chapter", "difficulty" ("Medium"|"Hard"), '
        '"tag" (e.g. "NTA 2025/26", "Allen/PW Pattern", "NCERT Line Trap"). '
        "Verify the math/science 100% before setting correct_index. No markdown fences, no extra text."
    )
    prompt = (
        f"Generate {count} brand-new, high-yield {exam} {subject} MCQs on topic/chapter: {topic}.\n"
        f"{style_mix}{avoid_block}"
    )
    raw = await ask_ai(prompt, system, max_tokens=min(2200, 320 * count + 250), temperature=0.55)
    if not raw:
        return []
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    # Extract JSON array safely even if model added stray text
    s_idx = cleaned.find("[")
    e_idx = cleaned.rfind("]")
    if s_idx != -1 and e_idx != -1 and e_idx > s_idx:
        cleaned = cleaned[s_idx : e_idx + 1]
    try:
        items = json.loads(cleaned)
        if not isinstance(items, list):
            return []
        import hashlib
        valid = []
        for idx, item in enumerate(items):
            if isinstance(item, dict) and item.get("question") and len(item.get("options", [])) == 4:
                q_str = str(item["question"]).strip()
                qid = "ai_" + hashlib.md5(f"{subject}:{q_str}".encode("utf-8")).hexdigest()[:12]
                valid.append(
                    {
                        "id": qid,
                        "exam": exam,
                        "subject": subject,
                        "chapter": (item.get("chapter") or topic).strip(),
                        "question": q_str,
                        "options": [str(o).strip() for o in item["options"][:4]],
                        "correct_index": max(0, min(3, int(item.get("correct_index", 0)))),
                        "explanation": str(item.get("explanation", "")).strip(),
                        "year": str(item.get("tag") or "Allen/PW • NTA 25-26").strip()[:28],
                        "difficulty": item.get("difficulty", "Medium"),
                    }
                )
        return valid
    except Exception as exc:
        logger.warning("Failed to parse AI generated MCQs: %s", exc)
        return []


_SKIP_NUDGE_FALLBACKS = [
    "{name} bhai, 1 din skip ho gaya. {weak_part}Aaj sirf 5 question laga — streak tootne se pehle wapas aa.",
    "Oi {name}, aaj tera ek bhi poll nahi dikha. Competition so nahi raha — {weak_part}2 minute nikal aur track pe aa.",
    "{name} — streak {streak}d pe thi, aise waste mat kar. {weak_part}Chal ek quick quiz maar, phir break lena.",
    "Reality check {name}: 1 din chhodna matlab 1000 rank peeche. {weak_part}5 minute de de abhi, momentum bach jayega.",
]


async def generate_daily_skip_nudge(
    full_name: str,
    streak_days: int = 0,
    weak_chapters: list[str] | None = None,
    stream: str = "NEET/JEE",
) -> str:
    """Generate a natural, non-repetitive Hinglish nudge when a student skips a full day."""
    weak_ch = weak_chapters[0] if weak_chapters else ""
    weak_part = f"Waise bhi tera {weak_ch} weak chal raha hai. " if weak_ch else ""
    prompt = (
        f"Student name: {full_name}\n"
        f"Exam: {stream}\n"
        f"Previous streak: {streak_days} days\n"
        f"Weak chapter: {weak_ch or 'None yet'}\n"
        "They skipped studying / didn't attempt any quiz for 24+ hours. "
        "Write ONE short natural Hinglish message (1-2 sentences, max 30 words) like a sharp, caring Kota/IIT senior "
        "pinging them personally — slightly Jinpachi Ego reality check + genuinely encouraging them to do just 5 quick questions today. "
        "No hashtags, no quotation marks, no robotic AI tone."
    )
    ans = await ask_ai(prompt, KAI_PERSONA_CORE, max_tokens=90, temperature=0.85)
    if ans:
        return ans.strip().strip('"')
    return random.choice(_SKIP_NUDGE_FALLBACKS).format(
        name=full_name or "Aspirant",
        streak=streak_days,
        weak_part=weak_part,
    )


async def check_ai_providers() -> dict[str, str]:
    """Live-test configured Gemini & Groq keys/models (OLIVIA-style Owner Status Check)."""
    import time
    results: dict[str, str] = {}
    if not config.GEMINI_API_KEYS:
        results["Gemini"] = "NOT SET"
    else:
        for i, key in enumerate(config.GEMINI_API_KEYS, 1):
            t0 = time.monotonic()
            ok = False
            last_err = "Failed"
            async with httpx.AsyncClient(timeout=10) as client:
                for mdl in [config.GEMINI_MODEL, "gemini-3.5-flash-lite", "gemini-2.5-flash"]:
                    try:
                        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={key}"
                        payload = {
                            "contents": [{"role": "user", "parts": [{"text": "Reply OK"}]}],
                            "generationConfig": {"maxOutputTokens": 5, "temperature": 0},
                        }
                        resp = await client.post(url, json=payload)
                        if resp.status_code == 200:
                            ms = int((time.monotonic() - t0) * 1000)
                            results[f"Gemini #{i} ({mdl})"] = f"OK ({ms}ms)"
                            ok = True
                            break
                        last_err = f"HTTP {resp.status_code}: {resp.text[:70]}"
                    except Exception as exc:
                        last_err = str(exc)[:70]
            if not ok:
                results[f"Gemini #{i}"] = f"FAIL ({last_err})"

    if not config.GROQ_API_KEYS:
        results["Groq"] = "NOT SET"
    else:
        for i, key in enumerate(config.GROQ_API_KEYS, 1):
            t0 = time.monotonic()
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {key}"},
                        json={
                            "model": config.GROQ_MODEL,
                            "messages": [{"role": "user", "content": "Reply OK"}],
                            "max_tokens": 5,
                        },
                    )
                if resp.status_code == 200:
                    ms = int((time.monotonic() - t0) * 1000)
                    results[f"Groq #{i} ({config.GROQ_MODEL})"] = f"OK ({ms}ms)"
                else:
                    results[f"Groq #{i}"] = f"FAIL (HTTP {resp.status_code}: {resp.text[:70]})"
            except Exception as exc:
                results[f"Groq #{i}"] = f"FAIL ({str(exc)[:70]})"
    return results
