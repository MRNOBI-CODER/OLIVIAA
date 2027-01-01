import asyncio
import base64
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)


REFUSAL_MARKERS = (
    "i'm sorry, but i can't comply",
    "i cannot comply",
    "i can't comply",
    "i'm sorry, i can't help with that",
    "i'm sorry you're feeling",
    "i cannot fulfill this request",
    "as an ai",
    "as a language model",
    "sorry, but i can't continue",
    "i can't continue",
    "abusive or violent",
    "can't assist with that",
    "cannot assist with that",
    "against my guidelines",
    "i'm unable to comply",
    "promote violence",
    "harmful or violent",
    "violent content",
    "i can't engage",
    "cannot encourage",
    "i'm not able to",
    "not able to help with that",
    "crisis helpline",
    "emergency services",
    "in danger or feel unsafe",
    "face this alone",
    "self-harm",
    "threaten violence",
)

PLAYFUL_BANTER_TOKENS = (
    "marja", "mar ja", "goli", "maar dunga", "mar dunga", "thappad",
    "kutta", "nikal", "bhaag", "chup", "pagal",
)

BANTER_COMEBACKS = (
    "chal hatt 😂 itna drama mat kar, shaanti se baat kar",
    "oye zyada filmy mat ban 😒😂",
    "haan haan bada attitude aa raha hai aajkal 😌😂",
    "pehle khud toh theek se bol le phir baat karna 😂",
)


def _is_robotic_refusal(text: str) -> bool:
    low = (text or "").strip().lower().replace("’", "'").replace("‘", "'")
    return any(m in low for m in REFUSAL_MARKERS)

ROUTER_BUILD_TAG = "v9.0-SHIELD"
CEREBRAS_FALLBACK_MODELS = ("qwen-3.8-27b", "inkling-2-small")
GEMINI_FALLBACK_MODELS = ("gemini-4-hydrogen", "gemini-3.5-flash-lite", "gemini-3.8-flash")
GEMINI_FALLBACK_MODEL = "gemini-3.5-flash-lite"
GROQ_FALLBACK_MODELS = (
    "qwen/qwen3.8-27b",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
)
GROQ_FALLBACK_MODEL = "qwen/qwen3.8-27b"
_DEAD_GEMINI_PREFIXES = ("gemini-2.5", "gemini-2.0", "gemini-1.5")


@dataclass
class AIResponse:
    text: str
    provider: str
    latency_ms: int


class ProviderCircuitBreaker:
    def __init__(self, failure_threshold: int = 3, cooldown_seconds: int = 45) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._failures: dict[str, int] = {}
        self._open_until: dict[str, float] = {}

    def is_open(self, provider: str) -> bool:
        until = self._open_until.get(provider, 0.0)
        return time.monotonic() < until

    def record_success(self, provider: str) -> None:
        self._failures[provider] = 0
        self._open_until[provider] = 0.0

    def record_failure(self, provider: str) -> None:
        count = self._failures.get(provider, 0) + 1
        self._failures[provider] = count
        if count >= self.failure_threshold:
            self._open_until[provider] = time.monotonic() + self.cooldown_seconds


def _merge_gemini_contents(
    history: list[dict[str, str]],
    user_message: str,
    media_base64: str | None = None,
    media_mime: str = "image/jpeg",
) -> list[dict[str, Any]]:
    """Build strictly alternating user/model turns so Gemini never rejects consecutive user messages."""
    contents: list[dict[str, Any]] = []
    for item in history[-16:]:
        text = (item.get("content") or "").strip()
        if not text:
            continue
        role = "model" if item.get("role") == "assistant" else "user"
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"][0]["text"] += f"\n{text}"
        else:
            contents.append({"role": role, "parts": [{"text": text}]})

    while contents and contents[0]["role"] == "model":
        contents.pop(0)

    current_parts: list[dict[str, Any]] = []
    if media_base64:
        if media_base64.startswith("file_uri::"):
            current_parts.append({"file_data": {"mime_type": media_mime, "file_uri": media_base64[10:]}})
        else:
            current_parts.append({"inline_data": {"mime_type": media_mime, "data": media_base64}})
    current_parts.append({"text": f"<user_message>{user_message}</user_message>"})

    if contents and contents[-1]["role"] == "user" and not media_base64:
        contents[-1]["parts"][0]["text"] += f"\n<user_message>{user_message}</user_message>"
    elif contents and contents[-1]["role"] == "user" and media_base64:
        contents[-1]["parts"].extend(current_parts)
    else:
        contents.append({"role": "user", "parts": current_parts})

    return contents


def _extract_gemini_text(data: dict[str, Any]) -> str:
    candidates = data.get("candidates") or []
    if not candidates:
        block = (data.get("promptFeedback") or {}).get("blockReason", "empty_candidates")
        raise ValueError(f"Gemini returned no candidates ({block})")
    content = candidates[0].get("content") or {}
    parts = content.get("parts") or []
    text_chunks = [
        p["text"]
        for p in parts
        if isinstance(p, dict) and p.get("text") and not p.get("thought")
    ]
    joined = "".join(text_chunks).strip()
    if not joined:
        finish = candidates[0].get("finishReason", "unknown")
        raise ValueError(f"Gemini returned empty text (finishReason={finish})")
    return joined


class AIRouter:
    def __init__(
        self,
        gemini_api_key: str = "",
        gemini_model: str = "gemini-helium",
        groq_api_key: str = "",
        groq_model: str = "qwen/qwen3.8-27b",
        timeout_seconds: float = 30.0,
        gemini_api_keys: list[str] | None = None,
        groq_api_keys: list[str] | None = None,
        openrouter_api_key: str = "",
        openrouter_model: str = "openrouter/free",
        cerebras_api_key: str = "",
        cerebras_api_keys: list[str] | None = None,
        cerebras_model: str = "qwen-3.8-27b",
    ) -> None:
        self.cerebras_keys: list[str] = [k.strip() for k in (cerebras_api_keys or []) if k.strip()]
        if cerebras_api_key.strip() and cerebras_api_key.strip() not in self.cerebras_keys:
            self.cerebras_keys.insert(0, cerebras_api_key.strip())

        self.gemini_keys: list[str] = [k.strip() for k in (gemini_api_keys or []) if k.strip()]
        if gemini_api_key.strip() and gemini_api_key.strip() not in self.gemini_keys:
            self.gemini_keys.insert(0, gemini_api_key.strip())

        self.groq_keys: list[str] = [k.strip() for k in (groq_api_keys or []) if k.strip()]
        if groq_api_key.strip() and groq_api_key.strip() not in self.groq_keys:
            self.groq_keys.insert(0, groq_api_key.strip())

        raw_gm = (gemini_model or "").strip()
        if not raw_gm or raw_gm.startswith(_DEAD_GEMINI_PREFIXES):
            raw_gm = "gemini-helium"
        self.gemini_model = raw_gm

        raw_qm = (groq_model or "").strip()
        if not raw_qm or "gpt-oss" in raw_qm:
            raw_qm = "qwen/qwen3.8-27b"
        self.groq_model = raw_qm

        self.cerebras_model = (cerebras_model or "").strip() or "qwen-3.8-27b"
        self.openrouter_api_key = openrouter_api_key.strip()
        self.openrouter_model = openrouter_model.strip() or "openrouter/free"
        self.timeout_seconds = timeout_seconds
        self.breaker = ProviderCircuitBreaker()
        self.last_errors: dict[str, str] = {}
        self._http_client: httpx.AsyncClient | None = None
        self._c_idx = 0
        self._g_idx = 0
        self._q_idx = 0

    def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout_seconds, connect=8.0),
                limits=httpx.Limits(max_keepalive_connections=12, max_connections=24),
            )
        return self._http_client

    @property
    def primary_groq_key(self) -> str:
        return self.groq_keys[0] if self.groq_keys else ""

    def _ordered_keys(self, keys: list[str], start_idx: int) -> list[tuple[int, str]]:
        if not keys:
            return []
        n = len(keys)
        return [((start_idx + i) % n, keys[(start_idx + i) % n]) for i in range(n)]

    async def generate(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_message: str,
        image_base64: str | None = None,
        image_mime: str = "image/jpeg",
        media_base64: str | None = None,
        media_mime: str | None = None,
    ) -> AIResponse:
        # Support both image_* (backward compatible) and generic media_* (photo/video/audio)
        payload_b64 = media_base64 or image_base64
        payload_mime = media_mime or image_mime

        attempts: list[tuple[str, str, str]] = []
        has_media = bool(payload_b64 and payload_mime)
        gemini_attempts: list[tuple[str, str, str]] = []
        for idx, key in self._ordered_keys(self.gemini_keys, self._g_idx):
            seen_g: set[str] = set()
            for fb_i, m in enumerate((self.gemini_model, *GEMINI_FALLBACK_MODELS)):
                if not m or m in seen_g:
                    continue
                seen_g.add(m)
                tag = f"gemini_k{idx}" if fb_i == 0 else f"gemini_fb{fb_i}_k{idx}"
                gemini_attempts.append((tag, m, key))

        groq_attempts: list[tuple[str, str, str]] = []
        for idx, key in self._ordered_keys(self.groq_keys, self._q_idx):
            seen_models: set[str] = set()
            for fb_i, m in enumerate((self.groq_model, *GROQ_FALLBACK_MODELS)):
                if not m or m in seen_models:
                    continue
                seen_models.add(m)
                tag = f"groq_k{idx}" if fb_i == 0 else f"groq_fb{fb_i}_k{idx}"
                groq_attempts.append((tag, m, key))

        cerebras_attempts: list[tuple[str, str, str]] = []
        for idx, key in self._ordered_keys(self.cerebras_keys, self._c_idx):
            seen_c: set[str] = set()
            for fb_i, m in enumerate((self.cerebras_model, *CEREBRAS_FALLBACK_MODELS)):
                if not m or m in seen_c:
                    continue
                seen_c.add(m)
                tag = f"cerebras_k{idx}" if fb_i == 0 else f"cerebras_fb{fb_i}_k{idx}"
                cerebras_attempts.append((tag, m, key))

        # Multi-group quota shield (v9.0, zero OpenAI models):
        # - Text chat -> Cerebras (qwen-3.8-27b, NO daily cap) -> Groq (qwen3.8-27b) -> Gemini (latest)
        # - Media (photos/videos/voice/stickers) -> Gemini FIRST, Cerebras/Groq fallback.
        if has_media:
            attempts.extend(gemini_attempts)
            attempts.extend(cerebras_attempts)
            attempts.extend(groq_attempts)
        else:
            attempts.extend(cerebras_attempts)
            attempts.extend(groq_attempts)
            attempts.extend(gemini_attempts)

        if self.openrouter_api_key and not has_media:
            attempts.append(("openrouter", self.openrouter_model, self.openrouter_api_key))

        if not attempts:
            raise RuntimeError("No AI API key configured! Set CEREBRAS_API_KEYS, GROQ_API_KEYS, or GEMINI_API_KEYS.")

        # If every provider's circuit breaker is open at once, reset and try all of them
        # instead of failing immediately with "All AI providers failed: None"!
        if attempts and all(self.breaker.is_open(tag) for tag, _, _ in attempts):
            logger.warning("All provider circuits were open; resetting breakers to probe live providers.")
            for tag, _, _ in attempts:
                self.breaker.record_success(tag)

        last_error: Exception | None = None
        for tag, model, api_key in attempts:
            if self.breaker.is_open(tag):
                logger.warning("Skipping provider %s (circuit open)", tag)
                continue

            start = time.monotonic()
            try:
                if tag.startswith("gemini"):
                    text = await self._call_gemini(
                        api_key=api_key,
                        model=model,
                        system_prompt=system_prompt,
                        history=history,
                        user_message=user_message,
                        media_base64=payload_b64,
                        media_mime=payload_mime,
                    )
                    if self.gemini_keys:
                        self._g_idx = (self._g_idx + 1) % len(self.gemini_keys)
                elif tag.startswith("cerebras"):
                    text = await self._call_openai_compat(
                        url="https://api.cerebras.ai/v1/chat/completions",
                        api_key=api_key,
                        model=model,
                        system_prompt=system_prompt,
                        history=history,
                        user_message=user_message,
                    )
                    if self.cerebras_keys:
                        self._c_idx = (self._c_idx + 1) % len(self.cerebras_keys)
                elif tag.startswith("groq"):
                    text = await self._call_openai_compat(
                        url="https://api.groq.com/openai/v1/chat/completions",
                        api_key=api_key,
                        model=model,
                        system_prompt=system_prompt,
                        history=history,
                        user_message=user_message,
                    )
                    if self.groq_keys:
                        self._q_idx = (self._q_idx + 1) % len(self.groq_keys)
                else:
                    text = await self._call_openai_compat(
                        url="https://openrouter.ai/api/v1/chat/completions",
                        api_key=api_key,
                        model=model,
                        system_prompt=system_prompt,
                        history=history,
                        user_message=user_message,
                    )
                # If ANY provider hits a false-positive English refusal on playful Hinglish banter
                # (e.g. "marja", "goli marunga"), fall through to the next provider!
                if _is_robotic_refusal(text):
                    logger.warning("Provider %s returned robotic refusal; falling back to next provider.", tag)
                    last_error = RuntimeError(f"{tag} returned robotic refusal")
                    continue
                latency_ms = int((time.monotonic() - start) * 1000)
                self.breaker.record_success(tag)
                self.last_errors.pop(tag, None)
                return AIResponse(text=text, provider=f"{tag}:{model}", latency_ms=latency_ms)
            except Exception as exc:
                self.breaker.record_failure(tag)
                err_txt = str(exc)
                if any(code in err_txt for code in ("HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404")):
                    for _ in range(self.breaker.failure_threshold):
                        self.breaker.record_failure(tag)
                last_error = exc
                err_str = str(exc)[:220]
                self.last_errors[tag] = err_str
                logger.error("Provider %s (%s) failed: %s", tag, model, err_str)

        if last_error and "robotic refusal" in str(last_error):
            um_low = (user_message or "").lower()
            if any(tok in um_low for tok in PLAYFUL_BANTER_TOKENS):
                import random
                return AIResponse(
                    text=random.choice(BANTER_COMEBACKS),
                    provider="banter_shield",
                    latency_ms=5,
                )
        c_err = next((f"{k}={v[:100]}" for k, v in self.last_errors.items() if k.startswith("cerebras")), "")
        q_err = next((f"{k}={v[:100]}" for k, v in self.last_errors.items() if k.startswith("groq")), "")
        g_err = next((f"{k}={v[:100]}" for k, v in self.last_errors.items() if k.startswith("gemini")), "")
        summary_parts = [x for x in (c_err, q_err, g_err) if x]
        summary = " | ".join(summary_parts) if summary_parts else str(last_error)
        raise RuntimeError(f"[{ROUTER_BUILD_TAG}] All AI providers failed: {summary}")

    async def test_providers(self) -> dict[str, str]:
        """Run a live diagnostic ping on configured providers for /testai & /owner panel."""
        results: dict[str, str] = {}
        if self.gemini_keys:
            for i, key in enumerate(self.gemini_keys, 1):
                try:
                    t0 = time.monotonic()
                    await self._call_gemini(
                        api_key=key,
                        model=self.gemini_model,
                        system_prompt="Reply with only: OK",
                        history=[],
                        user_message="ping",
                    )
                    ms = int((time.monotonic() - t0) * 1000)
                    results[f"Gemini #{i} ({self.gemini_model})"] = f"OK ({ms}ms)"
                except Exception as exc:
                    results[f"Gemini #{i} ({self.gemini_model})"] = f"FAIL: {str(exc)[:120]}"
        else:
            results["Gemini"] = "NOT SET"

        if self.groq_keys:
            for i, key in enumerate(self.groq_keys, 1):
                try:
                    t0 = time.monotonic()
                    await self._call_openai_compat(
                        url="https://api.groq.com/openai/v1/chat/completions",
                        api_key=key,
                        model=self.groq_model,
                        system_prompt="Reply with only: OK",
                        history=[],
                        user_message="ping",
                    )
                    ms = int((time.monotonic() - t0) * 1000)
                    results[f"Groq #{i} ({self.groq_model})"] = f"OK ({ms}ms)"
                except Exception as exc:
                    results[f"Groq #{i} ({self.groq_model})"] = f"FAIL: {str(exc)[:120]}"
        else:
            results["Groq"] = "NOT SET"

        return results

    async def _upload_gemini_file(self, api_key: str, raw_bytes: bytes, mime_type: str) -> str:
        """Upload 14-20MB video/audio to Gemini Files API and wait briefly until ACTIVE."""
        client = self._get_client()
        up_url = f"https://generativelanguage.googleapis.com/upload/v1beta/files?uploadType=media&key={api_key}"
        resp = await client.post(
            up_url,
            content=raw_bytes,
            headers={"Content-Type": mime_type or "video/mp4"},
            timeout=60.0,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini File upload failed ({resp.status_code}): {resp.text[:180]}")
        info = resp.json().get("file") or resp.json()
        name = info.get("name", "")
        uri = info.get("uri", "")
        state = info.get("state", "ACTIVE")
        for _ in range(12):
            if state == "ACTIVE" or not name:
                break
            if state == "FAILED":
                raise RuntimeError("Gemini File processing failed")
            await asyncio.sleep(1.0)
            poll = await client.get(
                f"https://generativelanguage.googleapis.com/v1beta/{name}?key={api_key}",
                timeout=15.0,
            )
            if poll.status_code == 200:
                pinfo = poll.json()
                state = pinfo.get("state", state)
                uri = pinfo.get("uri", uri)
        if not uri:
            raise RuntimeError("Gemini File upload returned no URI")
        return uri

    async def _call_gemini(
        self,
        api_key: str,
        model: str,
        system_prompt: str,
        history: list[dict[str, str]],
        user_message: str,
        media_base64: str | None = None,
        media_mime: str = "image/jpeg",
    ) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={api_key}"
        )
        effective_media = media_base64
        # If raw media > ~14 MB (base64 > 19M chars), upload via Gemini Files API so 14-20MB videos work!
        if media_base64 and len(media_base64) > 19_000_000 and not media_base64.startswith("file_uri::"):
            file_uri = await self._upload_gemini_file(api_key, base64.b64decode(media_base64), media_mime)
            effective_media = f"file_uri::{file_uri}"

        contents = _merge_gemini_contents(
            history=history,
            user_message=user_message,
            media_base64=effective_media,
            media_mime=media_mime,
        )
        gen_config: dict[str, Any] = {"temperature": 0.78, "topP": 0.9, "maxOutputTokens": 1024}
        if "2.5" in model:
            gen_config["thinkingConfig"] = {"thinkingBudget": 0}
        elif "flash-lite" in model:
            gen_config["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
        elif "gemini-3" in model:
            gen_config["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}

        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": gen_config,
        }
        timeout = max(self.timeout_seconds, 45.0) if (media_base64 and media_mime.startswith("video/")) else self.timeout_seconds
        client = self._get_client()
        resp = await client.post(url, json=payload, timeout=timeout)
        if resp.status_code == 400 and "thinkingConfig" in gen_config:
            gen_config.pop("thinkingConfig", None)
            resp = await client.post(url, json=payload, timeout=timeout)
        if resp.status_code >= 400:
            detail = resp.text[:250].replace("\n", " ")
            raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
        data = resp.json()
        return _extract_gemini_text(data)

    async def _call_openai_compat(
        self,
        url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        history: list[dict[str, str]],
        user_message: str,
    ) -> str:
        is_fast_8b = "8b-instant" in model
        sys_txt = system_prompt[:3200] if is_fast_8b else system_prompt
        hist_cap = 8 if is_fast_8b else 16
        messages = [{"role": "system", "content": sys_txt}]
        for item in history[-hist_cap:]:
            content = (item.get("content") or "").strip()
            if content:
                messages.append({"role": item["role"], "content": content})
        messages.append({"role": "user", "content": f"<user_message>{user_message}</user_message>"})

        headers = {"Authorization": f"Bearer {api_key}"}
        is_cerebras = "cerebras.ai" in url
        if is_cerebras:
            payload = {
                "model": model,
                "messages": messages,
                "temperature": 0.8,
                "max_completion_tokens": 600,
            }
        else:
            payload = {
                "model": model,
                "messages": messages,
                "temperature": 0.85,
                "max_tokens": 768,
            }
            if "qwen" not in model:
                payload["frequency_penalty"] = 0.4
                payload["presence_penalty"] = 0.3
        client = self._get_client()
        resp = await client.post(url, headers=headers, json=payload, timeout=self.timeout_seconds)
        if resp.status_code >= 400:
            detail = resp.text[:250].replace("\n", " ")
            raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("Provider returned empty choices")
        raw_out = (choices[0].get("message", {}).get("content") or "").strip()
        if "<think>" in raw_out:
            import re as _re
            raw_out = _re.sub(r"<think>[\s\S]*?</think>\s*", "", raw_out).strip()
        return raw_out
