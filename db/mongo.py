from datetime import datetime, timedelta, timezone

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING, IndexModel

MEDIA_SLOTS = (
    "start_media",
    "welcome_media",
    "profile_media",
    "game_media",
    "help_media",
    "leaderboard_media",
    "marry_media",
    "divorce_media",
    "hug_media",
    "kiss_media",
    "heist_media",
    "logger_media",
    "bounty_media",
)


def ensure_utc(dt: datetime | None) -> datetime | None:
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class MongoManager:
    def __init__(self, uri: str, db_name: str) -> None:
        client_kwargs: dict = {"serverSelectionTimeoutMS": 10000, "tz_aware": True}
        if uri.strip().startswith("mongodb+srv://") or "tls=true" in uri.lower():
            try:
                import certifi
                client_kwargs["tlsCAFile"] = certifi.where()
            except ImportError:
                pass
        self.client = AsyncIOMotorClient(uri, **client_kwargs)
        self.db: AsyncIOMotorDatabase = self.client[db_name]

    async def init_indexes(self) -> None:
        await self.db.messages_buffer.create_indexes([
            IndexModel([("chat_id", ASCENDING), ("created_at", DESCENDING)]),
            IndexModel([("created_at", ASCENDING)], expireAfterSeconds=60 * 60 * 24 * 7),
        ])
        await self.db.memories.create_indexes([
            IndexModel([
                ("user_id", ASCENDING),
                ("scope", ASCENDING),
                ("chat_id", ASCENDING),
                ("visibility", ASCENDING),
            ]),
            IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0),
        ])
        await self.db.conversation_checkpoints.create_indexes([
            IndexModel([("user_id", ASCENDING), ("scope", ASCENDING), ("chat_id", ASCENDING)], unique=True),
        ])
        await self.db.mood_states.create_indexes([
            IndexModel([("chat_id", ASCENDING)], unique=True),
        ])
        await self.db.worker_leases.create_indexes([
            IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0),
        ])
        await self.db.groups.create_indexes([
            IndexModel([("chat_id", ASCENDING)], unique=True),
        ])
        await self.db.stickers_bank.create_indexes([
            IndexModel([("file_unique_id", ASCENDING)], unique=True),
            IndexModel([("set_name", ASCENDING)]),
        ])

    async def acquire_or_renew_lease(
        self,
        lease_name: str,
        worker_id: str,
        ttl_seconds: int = 60,
        force_takeover: bool = False,
    ) -> bool:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=ttl_seconds)
        doc = await self.db.worker_leases.find_one({"_id": lease_name})
        doc_exp = ensure_utc(doc.get("expires_at")) if doc else None
        if (
            force_takeover
            or doc is None
            or doc.get("worker_id") == worker_id
            or (doc_exp is not None and doc_exp <= now)
        ):
            await self.db.worker_leases.update_one(
                {"_id": lease_name},
                {"$set": {"worker_id": worker_id, "updated_at": now, "expires_at": expires}},
                upsert=True,
            )
            return True
        return False

    async def release_lease(self, lease_name: str, worker_id: str) -> None:
        await self.db.worker_leases.delete_one({"_id": lease_name, "worker_id": worker_id})

    # ---------- Dynamic Owner Config (Media Banners, Global Flags & Extra Admins) ----------

    async def get_feature_flag(self, key: str, default: bool = False) -> bool:
        doc = await self.db.bot_config.find_one({"_id": "feature_flags"})
        if not doc:
            return default
        val = (doc.get("flags") or {}).get(key)
        return default if val is None else bool(val)

    async def set_feature_flag(self, key: str, value: bool) -> None:
        await self.db.bot_config.update_one(
            {"_id": "feature_flags"},
            {"$set": {f"flags.{key}": bool(value), "updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    async def get_media_slot(self, slot: str) -> dict | None:
        doc = await self.db.bot_config.find_one({"_id": "media_slots"})
        if not doc:
            return None
        val = (doc.get("slots") or {}).get(slot)
        return val if isinstance(val, dict) and val.get("file_id") else None

    async def get_all_media_slots(self) -> dict[str, dict]:
        doc = await self.db.bot_config.find_one({"_id": "media_slots"})
        return dict((doc or {}).get("slots") or {})

    async def set_media_slot(self, slot: str, file_id: str, media_type: str = "photo") -> None:
        await self.db.bot_config.update_one(
            {"_id": "media_slots"},
            {"$set": {f"slots.{slot}": {"file_id": file_id, "media_type": media_type}, "updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    async def reset_media_slot(self, slot: str) -> None:
        await self.db.bot_config.update_one(
            {"_id": "media_slots"},
            {"$unset": {f"slots.{slot}": ""}, "$set": {"updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    async def get_logger_chat_id(self, default: int = 0) -> int:
        doc = await self.db.bot_config.find_one({"_id": "logger_config"})
        if not doc or doc.get("chat_id") is None:
            return int(default or 0)
        return int(doc.get("chat_id") or 0)

    async def set_logger_chat_id(self, chat_id: int) -> None:
        await self.db.bot_config.update_one(
            {"_id": "logger_config"},
            {"$set": {"chat_id": int(chat_id), "updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    async def reset_logger_chat_id(self) -> None:
        await self.db.bot_config.update_one(
            {"_id": "logger_config"},
            {"$set": {"chat_id": 0, "updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    async def get_extra_admins(self) -> set[int]:
        doc = await self.db.bot_config.find_one({"_id": "extra_admins"})
        return {int(x) for x in (doc or {}).get("ids", [])}

    async def add_extra_admin(self, user_id: int) -> None:
        await self.db.bot_config.update_one(
            {"_id": "extra_admins"},
            {"$addToSet": {"ids": int(user_id)}, "$set": {"updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    async def remove_extra_admin(self, user_id: int) -> None:
        await self.db.bot_config.update_one(
            {"_id": "extra_admins"},
            {"$pull": {"ids": int(user_id)}, "$set": {"updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )

    async def ping(self) -> bool:
        try:
            res = await self.client.admin.command("ping")
            return res.get("ok") == 1.0
        except Exception:
            return False

    def close(self) -> None:
        self.client.close()
