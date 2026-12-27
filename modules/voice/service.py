"""Voice module — Groq Whisper STT + ElevenLabs ultra-natural TTS (primary) + edge-tts fallback."""

import io
import logging
import re

import httpx

logger = logging.getLogger(__name__)

EMOJI_STRIP = re.compile(r"[^\w\s.,!?'\-\u0900-\u097F]+", re.UNICODE)


async def transcribe_voice_groq(
    audio_bytes: bytes,
    groq_api_key: str,
    filename: str = "voice.ogg",
    timeout: float = 25.0,
) -> str:
    if not groq_api_key or not audio_bytes:
        return ""
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {groq_api_key}"}
    files = {"file": (filename, audio_bytes, "audio/ogg")}
    data = {"model": "whisper-large-v3-turbo", "response_format": "json"}
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers=headers, files=files, data=data)
        if resp.status_code >= 400:
            raise RuntimeError(f"Groq Whisper HTTP {resp.status_code}: {resp.text[:180]}")
        return (resp.json().get("text") or "").strip()


async def _synthesize_elevenlabs(text: str, api_key: str, voice_id: str, timeout: float = 25.0) -> bytes | None:
    if not api_key or not voice_id:
        return None
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    headers = {"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"}
    payload = {
        "text": text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.45, "similarity_boost": 0.78, "style": 0.35},
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 200 and resp.content:
                return resp.content
            logger.warning("ElevenLabs HTTP %s: %s", resp.status_code, resp.text[:140])
    except Exception as exc:
        logger.warning("ElevenLabs TTS failed: %s", exc)
    return None


async def synthesize_voice_bytes(
    text: str,
    voice_name: str = "en-IN-NeerjaNeural",
    elevenlabs_api_key: str = "",
    elevenlabs_voice_id: str = "",
) -> bytes | None:
    """Synthesize natural Indian female speech — ElevenLabs primary, edge-tts free fallback."""
    stripped = re.sub(r"[*_`~]+", "", text or "")
    clean = EMOJI_STRIP.sub(" ", stripped).strip()
    clean = re.sub(r"\s{2,}", " ", clean)
    if not clean:
        return None
    if len(clean) > 420:
        clean = clean[:420]

    if elevenlabs_api_key and elevenlabs_voice_id:
        el_bytes = await _synthesize_elevenlabs(clean, elevenlabs_api_key, elevenlabs_voice_id)
        if el_bytes:
            return el_bytes

    try:
        import edge_tts

        communicate = edge_tts.Communicate(clean, voice=voice_name, rate="+4%", pitch="+2Hz")
        buf = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                buf.write(chunk["data"])
        data = buf.getvalue()
        return data if data else None
    except Exception as exc:
        logger.warning("edge-tts synthesis failed: %s", exc)
        return None
