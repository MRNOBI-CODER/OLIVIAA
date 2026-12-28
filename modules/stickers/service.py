"""Smart Visual Sticker Brain — Gemini Vision understands stickers, learns packs & picks by exact situation."""

import base64
import logging
import random
import shutil
import subprocess
import tempfile
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from core.ai_router import AIRouter

import re

_UNSAFE_STICKER_RE = re.compile(
    r"\b(unsafe|nsfw|18\+|porn|nude|nudity|sexual|sex|hentai|boobs|dick|pussy|cock|fuck|fucking|bitch|asshole|slut|whore|"
    r"gaali|gali|abusive|vulgar|explicit|gand|gaand|lund|chut|chutiya|madarchod|bhenchod|behenchod|bsdk|randi|harami|kamina|mrwa|marwa)\b",
    re.IGNORECASE,
)


def _is_unsafe_sticker(desc: str, emoji: str = "", set_name: str = "") -> bool:
    blob = f"{desc or ''} {set_name or ''}".strip()
    if not blob:
        return False
    if blob.upper().startswith("UNSAFE"):
        return True
    if _UNSAFE_STICKER_RE.search(blob):
        return True
    # Avoid auto-picking suggestive standalone peach/eggplant stickers unless owner explicitly approved clean pack
    if (emoji or "").strip() in {"🍑", "🍆", "💦", "🔞"}:
        return True
    return False

logger = logging.getLogger(__name__)

STICKER_DESCRIBE_PROMPT = (
    "Look at this Telegram sticker carefully like a 21-year-old Indian college girl curating her personal sticker collection. "
    "First check if it contains ANY abusive slang/gaali (Hindi or English), vulgar gesture, sexual/18+/NSFW content, nudity, hate speech, or offensive text — "
    "if YES, reply with ONLY the single word: UNSAFE. "
    "Otherwise decide if it is genuinely worth saving (cute, aesthetic, funny meme, relatable expression, chibi/cat/bear/anime reaction a real girl would actually reuse) "
    "OR junk (boring, ugly, promotional/channel ad, random watermark/text spam, low-effort, awkward). "
    "Start your reply with '[SAVE] ' if worth saving, or '[SKIP] ' if not worth saving, followed by ONE short sentence (max 18 words) "
    "describing the expression and when a girl would send it. "
    "Example: '[SAVE] Cute cat rolling eyes sarcastically — send when someone says something dumb or overdramatic.'"
)

STICKER_PICK_PROMPT = (
    "You are Olivia deciding whether to send a sticker with your reply. "
    "Given the user's message, your reply, and the numbered list of available stickers (with what each sticker looks like), "
    "reply with ONLY the number (e.g. '3') of the single sticker that genuinely fits this exact moment, "
    "or reply with 'NONE' if no sticker fits naturally. Never force a sticker."
)


class StickerBrain:
    def __init__(self, db, router: AIRouter) -> None:
        self.db = db
        self.router = router
        self._recent_file_ids: deque[str] = deque(maxlen=3)

    def _webm_to_grid_jpeg(self, webm_bytes: bytes) -> bytes | None:
        """Convert animated .webm video sticker into a 2x2 motion grid JPEG if ffmpeg is available."""
        if not shutil.which("ffmpeg") or not webm_bytes:
            return None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                in_path = Path(tmp) / "st.webm"
                out_path = Path(tmp) / "grid.jpg"
                in_path.write_bytes(webm_bytes)
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-i", str(in_path),
                        "-vf", "select='not(mod(n\,5))',scale=160:160,tile=2x2",
                        "-frames:v", "1", "-q:v", "5", str(out_path),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                    check=False,
                )
                if out_path.exists() and out_path.stat().st_size > 0:
                    return out_path.read_bytes()
        except Exception as exc:
            logger.debug("ffmpeg webm grid skipped: %s", exc)
        return None

    async def fetch_sticker_media(self, bot, sticker_obj) -> tuple[str | None, str]:
        """Download sticker media (static webp, .webm 2x2 grid, or thumbnail) for 1-call Gemini Vision."""
        try:
            is_video = bool(getattr(sticker_obj, "is_video", False))
            is_animated = bool(getattr(sticker_obj, "is_animated", False))
            if is_video:
                tg_file = await bot.get_file(sticker_obj.file_id)
                raw = bytes(await tg_file.download_as_bytearray())
                grid = self._webm_to_grid_jpeg(raw)
                if grid:
                    return base64.b64encode(grid).decode("ascii"), "image/jpeg"
            if not is_animated and not is_video:
                tg_file = await bot.get_file(sticker_obj.file_id)
                raw = await tg_file.download_as_bytearray()
                return base64.b64encode(bytes(raw)).decode("ascii"), "image/webp"
            if getattr(sticker_obj, "thumbnail", None):
                tg_file = await bot.get_file(sticker_obj.thumbnail.file_id)
                raw = await tg_file.download_as_bytearray()
                return base64.b64encode(bytes(raw)).decode("ascii"), "image/jpeg"
        except Exception as exc:
            logger.debug("Sticker media fetch failed: %s", exc)
        return None, "image/webp"

    async def describe_sticker_visual(self, bot, sticker_obj) -> str:
        """Download static sticker or thumbnail frame and let Gemini Vision describe what it actually shows."""
        emoji = getattr(sticker_obj, "emoji", "") or ""
        set_name = getattr(sticker_obj, "set_name", "") or ""
        b64: str | None = None
        mime = "image/webp"

        try:
            is_animated = bool(getattr(sticker_obj, "is_animated", False) or getattr(sticker_obj, "is_video", False))
            if not is_animated:
                tg_file = await bot.get_file(sticker_obj.file_id)
                raw = await tg_file.download_as_bytearray()
                b64 = base64.b64encode(bytes(raw)).decode("ascii")
                mime = "image/webp"
            elif getattr(sticker_obj, "thumbnail", None):
                tg_file = await bot.get_file(sticker_obj.thumbnail.file_id)
                raw = await tg_file.download_as_bytearray()
                b64 = base64.b64encode(bytes(raw)).decode("ascii")
                mime = "image/jpeg"
        except Exception as exc:
            logger.debug("Sticker image fetch failed: %s", exc)

        if b64 and self.router.gemini_keys:
            try:
                resp = await self.router.generate(
                    system_prompt=STICKER_DESCRIBE_PROMPT,
                    history=[],
                    user_message=f"Sticker emoji hint: {emoji}, pack: {set_name}",
                    media_base64=b64,
                    media_mime=mime,
                )
                desc = resp.text.strip().replace("\n", " ")[:180]
                if desc:
                    return desc
            except Exception as exc:
                logger.debug("Gemini Vision sticker description failed: %s", exc)

        return f"Sticker with emoji {emoji or '✨'} from pack {set_name or 'custom'}"

    async def learn_sticker(self, bot, sticker_obj, source: str = "auto") -> bool:
        """Save a sticker with its visual meaning if not already stored."""
        uid = getattr(sticker_obj, "file_unique_id", None) or sticker_obj.file_id
        existing = await self.db.stickers_bank.find_one({"file_unique_id": uid})
        if existing:
            return False

        desc = await self.describe_sticker_visual(bot, sticker_obj)
        emoji = getattr(sticker_obj, "emoji", "") or ""
        set_name = getattr(sticker_obj, "set_name", "") or "custom"
        if _is_unsafe_sticker(desc, emoji=emoji, set_name=set_name):
            logger.info("Blocked unsafe/vulgar/18+ sticker from learning: set=%s emoji=%s", set_name, emoji)
            return False

        # Selective real-girl taste on auto-learn: only save genuinely cute/funny/expressive stickers!
        upper_desc = desc.upper().lstrip()
        if source == "auto":
            if upper_desc.startswith("[SKIP]") or desc.startswith("Sticker with emoji "):
                logger.info("Skipped non-girl-taste/low-quality sticker on auto-learn: set=%s", set_name)
                return False
        for prefix in ("[SAVE]", "[SKIP]"):
            if desc.upper().lstrip().startswith(prefix):
                desc = desc.lstrip()[len(prefix):].strip()
                break

        await self.db.stickers_bank.insert_one({
            "file_unique_id": uid,
            "file_id": sticker_obj.file_id,
            "set_name": getattr(sticker_obj, "set_name", "") or "custom",
            "emoji": getattr(sticker_obj, "emoji", "") or "",
            "description": desc,
            "source": source,
            "created_at": datetime.now(timezone.utc),
        })
        return True

    async def import_sticker_pack(self, bot, pack_name: str, max_stickers: int = 30) -> tuple[int, int]:
        """Import a full Telegram sticker pack and visually understand each sticker."""
        sticker_set = await bot.get_sticker_set(pack_name)
        added = 0
        total = min(len(sticker_set.stickers), max_stickers)
        for st in sticker_set.stickers[:max_stickers]:
            if await self.learn_sticker(bot, st, source="owner_pack"):
                added += 1
        return added, total

    async def delete_pack(self, pack_name: str) -> int:
        res = await self.db.stickers_bank.delete_many({"set_name": pack_name})
        return res.deleted_count

    async def list_packs(self) -> list[dict]:
        pipeline = [
            {"$group": {"_id": "$set_name", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
            {"$limit": 20},
        ]
        return await self.db.stickers_bank.aggregate(pipeline).to_list(length=20)

    async def pick_smart_sticker(
        self,
        user_text: str,
        olivia_reply: str,
        force_consider: bool = False,
    ) -> str | None:
        """Let Olivia's AI brain inspect her saved sticker descriptions and pick the exact fit (or NONE)."""
        if not force_consider and random.random() > 0.30:
            return None

        docs = await self.db.stickers_bank.find().sort("created_at", -1).limit(40).to_list(length=40)
        # Never spam the same 1 sticker back-to-back; require variety before auto-picking
        if len(docs) < 3:
            return None
        docs = [
            d for d in docs
            if not _is_unsafe_sticker(d.get("description", ""), d.get("emoji", ""), d.get("set_name", ""))
        ]
        if len(docs) < 3:
            return None
        fresh = [d for d in docs if d.get("file_id") not in self._recent_file_ids]
        docs = fresh if fresh else docs
        random.shuffle(docs)

        sample = docs[:18]
        catalog_lines = [f"{i + 1}. {d.get('description', '')}" for i, d in enumerate(sample)]
        prompt = (
            f"User said: {user_text[:200]}\n"
            f"Olivia's reply: {olivia_reply[:200]}\n\n"
            "Available stickers:\n" + "\n".join(catalog_lines)
        )
        try:
            resp = await self.router.generate(
                system_prompt=STICKER_PICK_PROMPT,
                history=[],
                user_message=prompt,
            )
            ans = resp.text.strip().upper()
            if "NONE" in ans:
                return None
            digits = "".join(ch for ch in ans.split()[0] if ch.isdigit())
            if digits:
                idx = int(digits) - 1
                if 0 <= idx < len(sample):
                    picked = sample[idx]["file_id"]
                    self._recent_file_ids.append(picked)
                    return picked
        except Exception as exc:
            logger.debug("Smart sticker selection skipped: %s", exc)
        return None
