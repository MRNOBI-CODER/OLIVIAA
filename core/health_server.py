"""Zero-dependency async HTTP health & status server for Render / Koyeb / Heroku / VPS."""

import asyncio
import json
import logging
import time
from typing import Callable, Awaitable

logger = logging.getLogger(__name__)


class HealthServer:
    def __init__(self, port: int = 8080, status_provider: Callable[[], Awaitable[dict]] | None = None) -> None:
        self.port = port
        self.status_provider = status_provider
        self._started_at = time.monotonic()
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        try:
            self._server = await asyncio.start_server(self._handle_client, "0.0.0.0", self.port)
            logger.info("Health server listening on 0.0.0.0:%s (/health, /status)", self.port)
        except OSError as exc:
            logger.warning("Health server could not bind port %s: %s", self.port, exc)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await asyncio.wait_for(reader.read(1024), timeout=3.0)
            first_line = raw.decode("utf-8", errors="ignore").splitlines()[0] if raw else "GET / HTTP/1.1"
            path = first_line.split(" ")[1] if len(first_line.split(" ")) >= 2 else "/"

            uptime_sec = int(time.monotonic() - self._started_at)
            payload: dict = {
                "service": "OLIVIA V4 Ultimate (𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ)",
                "status": "ok",
                "uptime_seconds": uptime_sec,
            }
            if path.startswith("/status") and self.status_provider:
                try:
                    extra = await self.status_provider()
                    payload.update(extra)
                except Exception as exc:
                    payload["status_error"] = str(exc)[:120]

            body = json.dumps(payload).encode("utf-8")
            response = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {len(body)}\r\n".encode("ascii")
                + b"Connection: close\r\n\r\n"
                + body
            )
            writer.write(response)
            await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
