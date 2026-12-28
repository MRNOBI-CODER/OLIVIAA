"""Global Multiplayer Game Service — Exact 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪 rules with dynamic Owner-editable Shop, Bikes, Cars, Gifts & atomic MongoDB ledger."""

import random
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

# Default seed catalog (loaded into MongoDB `shop_catalog` so Owner can add/remove items & attach Pics/GIFs live!)
DEFAULT_CATALOG: dict[str, dict[str, Any]] = {
    # Protection
    "prot_24h": {"name": "24h Shield", "category": "protection", "price_cents": 15000, "desc": "24 hours robbery/kill shield.", "media_file_id": "", "media_type": "photo"},
    "prot_48h": {"name": "48h Shield", "category": "protection", "price_cents": 20000, "desc": "48 hours robbery/kill shield.", "media_file_id": "", "media_type": "photo"},
    "revive": {"name": "Revive Kit", "category": "protection", "price_cents": 29900, "desc": "Instant revive if down.", "media_file_id": "", "media_type": "photo"},
    # Bikes (separate category, giftable!)
    "bike_bullet": {"name": "Royal Enfield Classic 350", "category": "bikes", "price_cents": 120000, "desc": "Iconic Patna street cruiser bike.", "media_file_id": "", "media_type": "photo"},
    "bike_duke": {"name": "KTM Duke 390", "category": "bikes", "price_cents": 220000, "desc": "Aggressive streetfighter bike.", "media_file_id": "", "media_type": "photo"},
    "bike_h2r": {"name": "Kawasaki Ninja H2R", "category": "bikes", "price_cents": 650000, "desc": "Supercharged track monster bike.", "media_file_id": "", "media_type": "photo"},
    "bike_hayabusa": {"name": "Suzuki Hayabusa", "category": "bikes", "price_cents": 800000, "desc": "Legendary Dhoom hyperbike.", "media_file_id": "", "media_type": "photo"},
    # Cars (separate category, giftable!)
    "car_thar": {"name": "Mahindra Thar Classic", "category": "cars", "price_cents": 450000, "desc": "Desi off-road king SUV.", "media_file_id": "", "media_type": "photo"},
    "car_fortuner": {"name": "Fortuner Legender", "category": "cars", "price_cents": 680000, "desc": "Full VIP road presence SUV.", "media_file_id": "", "media_type": "photo"},
    "car_supra": {"name": "Toyota Supra MK4", "category": "cars", "price_cents": 950000, "desc": "Rare JDM legend sports car.", "media_file_id": "", "media_type": "photo"},
    "car_lambo": {"name": "Lamborghini Aventador", "category": "cars", "price_cents": 1800000, "desc": "Ultimate V12 supercar flex.", "media_file_id": "", "media_type": "photo"},
    # Gifts & Items (giftable via /gift!)
    "gift_rose": {"name": "Midnight Rose", "category": "gifts", "price_cents": 10000, "desc": "Romantic giftable rose.", "media_file_id": "", "media_type": "photo"},
    "gift_choco": {"name": "Luxury Chocolate Box", "category": "gifts", "price_cents": 15000, "desc": "Sweet gift for friends.", "media_file_id": "", "media_type": "photo"},
    "gift_charm": {"name": "Luck Charm", "category": "gifts", "price_cents": 25000, "desc": "Lucky collectible charm.", "media_file_id": "", "media_type": "photo"},
    "gift_teddy": {"name": "Giant Teddy Bear", "category": "gifts", "price_cents": 30000, "desc": "Cute giftable plush teddy.", "media_file_id": "", "media_type": "photo"},
    "gift_ring": {"name": "Diamond Ring", "category": "gifts", "price_cents": 150000, "desc": "Luxury flex gift item.", "media_file_id": "", "media_type": "photo"},
    "gift_iphone": {"name": "iPhone 16 Pro Max", "category": "gifts", "price_cents": 250000, "desc": "Premium gift for special ones.", "media_file_id": "", "media_type": "photo"},
}

# Backward-compatible alias
CATALOG = DEFAULT_CATALOG

STARTING_WALLET_CENTS = 50000      # $500.00 starting cash in Wallet
BANK_FREE_LIMIT_CENTS = 500000     # $5,000.00 free locker limit
BANK_MONTHLY_FEE_CENTS = 19900     # $199/month above $5,000
ROB_TAX_BPS = 980                  # 9.80% tax on /rob AND /give
GIVE_TAX_BPS = 980                 # 9.80% tax on /give
MAX_VEHICLES = 15                  # Max bikes + cars in garage
BOUNTY_MIN_CENTS = 100000          # $1,000.00 minimum user bounty (from Wallet)
BOUNTY_EXPIRY_HOURS = 24           # 24h valid; auto-refunded to creator if unclaimed!
LOTTERY_TICKET_CENTS = 5000        # $50.00
DAILY_BASE_CENTS = 20000           # $200.00
WORK_COOLDOWN_MINUTES = 30
AUTO_WANTED_MIN_CRIMES = 3         # Min (kills + robs) to become top Auto-Wanted
AUTO_WANTED_MIN_CENTS = 100000     # $1,000.00
AUTO_WANTED_MAX_CENTS = 500000     # $5,000.00

WORK_SCENARIOS = [
    "Completed a part-time cafe shift and earned generous tips",
    "College notes bech kar solid kamai hui",
    "Freelance Telegram bot bug fix kiya",
    "Moot court competition mein prize jeeta",
    "Weekend gaming tournament mein clutch karke jeeta",
]

FUNNY_BANK_TERMS = (
    "🏦 <b>𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪 𝐁ᴀɴᴋ — 𝐀ᴄᴄᴏᴜɴᴛ 𝐎ᴘᴇɴɪɴɢ</b>\n"
    "━━━━━━━━━━━━━━━━━━━━━━\n"
    "📜 <b>𝐓ᴇʀᴍs &amp; 𝐂ᴏɴᴅɪᴛɪᴏɴs:</b>\n"
    "• <b>100% Free Opening</b> — Zero hidden charges.\n"
    "• <b>Vault Protection</b> — Bank funds are 100% safe from robberies, even without a Shield.\n"
    "• <b>Wallet Risk</b> — Cash kept in your Wallet can be robbed unless protected.\n"
    "• <b>Storage Limit</b> — Up to <b>$5,000</b> is FREE ($199/mo VIP vault fee above $5,000).\n"
    "• <b>Finality</b> — All deposits &amp; transfers are final once confirmed.\n"
    "━━━━━━━━━━━━━━━━━━━━━━\n"
    "✍️ <i>Signed &amp; Approved by:</i>\n"
    "𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪  |  <a href=\"https://t.me/EGOxCORE\">👑 𝐅ᴏᴜɴᴅᴇʀ</a>"
)


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def calc_rob_tax_cents(amount_cents: int, bps: int = ROB_TAX_BPS) -> int:
    """Half-up integer rounding for 9.8% tax on /rob and /give."""
    if amount_cents <= 0:
        return 0
    return (amount_cents * bps + 5000) // 10000


def calc_kill_reward_cents(new_streak: int) -> int:
    """Exact user kill reward rules:
    - 1st kill (streak 1): random auto reward between $100 and $200 ($100-$200)
    - 2nd kill (streak 2): fixed $200
    - 3rd kill (streak 3): fixed $250
    - 4th kill (streak 4): fixed $300
    - 5th+ kill (streak >= 5): capped at $350 (max 5 kills tak +$50 badhega)
    """
    if new_streak <= 1:
        return random.randint(100, 200) * 100
    capped_streak = min(new_streak, 5)
    return 20000 + (capped_streak - 2) * 5000


def calc_auto_wanted_prize_cents(crime_score: int, kill_streak: int = 0) -> int:
    """Smart Auto-Wanted prize scaling cleanly between $1,000 and $5,000."""
    base = AUTO_WANTED_MIN_CENTS + max(0, crime_score - AUTO_WANTED_MIN_CRIMES) * 35000 + max(0, kill_streak) * 20000
    jitter = random.randint(0, 400) * 100
    return max(AUTO_WANTED_MIN_CENTS, min(AUTO_WANTED_MAX_CENTS, base + jitter))


def is_protected(account: dict[str, Any], now: datetime | None = None) -> bool:
    prot = account.get("protected_until")
    cur = _utc(now) if now else datetime.now(timezone.utc)
    if isinstance(prot, datetime):
        return _utc(prot) > cur
    return False


class GameService:
    def __init__(self, db) -> None:
        self.db = db

    # ---------- Dynamic Owner-Editable Shop Catalog ----------

    async def ensure_catalog_seeded(self) -> None:
        cnt = await self.db.shop_catalog.count_documents({})
        if cnt > 0:
            return
        now = datetime.now(timezone.utc)
        docs = [{"item_id": k, **v, "created_at": now} for k, v in DEFAULT_CATALOG.items()]
        if docs:
            await self.db.shop_catalog.insert_many(docs)

    async def list_catalog(self, category: str | None = None) -> list[dict[str, Any]]:
        await self.ensure_catalog_seeded()
        q = {"category": category} if category else {}
        return await self.db.shop_catalog.find(q).sort("price_cents", 1).to_list(length=60)

    async def get_catalog_item(self, item_id: str) -> dict[str, Any] | None:
        await self.ensure_catalog_seeded()
        doc = await self.db.shop_catalog.find_one({"item_id": item_id})
        if doc:
            return doc
        if item_id in DEFAULT_CATALOG:
            return {"item_id": item_id, **DEFAULT_CATALOG[item_id]}
        return None

    async def add_catalog_item(
        self,
        category: str,
        name: str,
        price_cents: int,
        desc: str = "",
        media_file_id: str = "",
        media_type: str = "photo",
    ) -> tuple[bool, str, str]:
        cat_map = {"bike": "bikes", "bikes": "bikes", "car": "cars", "cars": "cars", "gift": "gifts", "gifts": "gifts", "item": "gifts", "protection": "protection"}
        norm_cat = cat_map.get(category.lower().strip())
        if not norm_cat:
            return False, "Invalid category. Allowed: `bikes`, `cars`, `gifts`, or `protection`.", ""
        if price_cents <= 0:
            return False, "Price positive honi chahiye.", ""
        await self.ensure_catalog_seeded()
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:20] or "item"
        prefix = {"bikes": "bike", "cars": "car", "gifts": "gift", "protection": "prot"}[norm_cat]
        item_id = f"{prefix}_{slug}"
        now = datetime.now(timezone.utc)
        await self.db.shop_catalog.update_one(
            {"item_id": item_id},
            {
                "$set": {
                    "item_id": item_id,
                    "name": name.strip()[:40],
                    "category": norm_cat,
                    "price_cents": price_cents,
                    "desc": desc.strip() or f"Custom {norm_cat[:-1] if norm_cat.endswith('s') else norm_cat} by 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ.",
                    "media_file_id": media_file_id,
                    "media_type": media_type,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )
        return True, f"✅ `{name}` ({norm_cat}) — ${price_cents / 100:,.2f} added to Shop. ID: `{item_id}`", item_id

    async def delete_catalog_item(self, item_id: str) -> tuple[bool, str]:
        await self.ensure_catalog_seeded()
        res = await self.db.shop_catalog.delete_one({"item_id": item_id})
        if res.deleted_count == 0:
            return False, f"Item `{item_id}` was not found in the Shop."
        return True, f"🗑 Item `{item_id}` shop se hata diya!"

    async def set_catalog_item_media(self, item_id: str, file_id: str, media_type: str = "photo") -> tuple[bool, str]:
        await self.ensure_catalog_seeded()
        res = await self.db.shop_catalog.update_one(
            {"item_id": item_id},
            {"$set": {"media_file_id": file_id, "media_type": media_type, "updated_at": datetime.now(timezone.utc)}},
        )
        if res.matched_count == 0:
            return False, f"Item `{item_id}` not found."
        return True, f"🖼 Custom {media_type} for `{item_id}` updated live."

    # ---------- Accounts & Safe Bank ----------

    async def get_or_create_account(self, user_id: int, first_name: str = "") -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        set_fields: dict[str, Any] = {"updated_at": now}
        if first_name:
            set_fields["name"] = first_name
        await self.db.game_accounts.update_one(
            {"user_id": user_id},
            {
                "$setOnInsert": {
                    "user_id": user_id,
                    "wallet_cents": STARTING_WALLET_CENTS,
                    "bank_cents": 0,
                    "bank_opened": False,
                    "bank_opened_at": None,
                    "last_bank_fee_at": None,
                    "kills": 0,
                    "robs": 0,
                    "crime_score": 0,
                    "kill_streak": 0,
                    "deaths": 0,
                    "wanted": False,
                    "auto_wanted": False,
                    "auto_wanted_prize_cents": 0,
                    "is_dead": False,
                    "protected_until": None,
                    "last_rob_at": None,
                    "last_daily_at": None,
                    "daily_streak": 0,
                    "last_work_at": None,
                    "quiz_wins": 0,
                    "inventory": {},
                    "vehicles": [],
                    "gift_vault": {},
                    "created_at": now,
                },
                "$set": set_fields,
            },
            upsert=True,
        )
        acc = await self.db.game_accounts.find_one({"user_id": user_id})
        await self._maybe_apply_monthly_bank_fee(acc, now)
        return await self.db.game_accounts.find_one({"user_id": user_id})

    async def _maybe_apply_monthly_bank_fee(self, acc: dict[str, Any] | None, now: datetime) -> None:
        if not acc or not acc.get("bank_opened"):
            return
        bank_cents = int(acc.get("bank_cents", 0))
        if bank_cents <= BANK_FREE_LIMIT_CENTS:
            return
        last_fee = acc.get("last_bank_fee_at") or acc.get("bank_opened_at")
        if not isinstance(last_fee, datetime):
            await self.db.game_accounts.update_one({"user_id": acc["user_id"]}, {"$set": {"last_bank_fee_at": now}})
            return
        if now - _utc(last_fee) >= timedelta(days=30):
            res = await self.db.game_accounts.find_one_and_update(
                {"user_id": acc["user_id"], "bank_cents": {"$gt": BANK_FREE_LIMIT_CENTS}},
                {"$inc": {"bank_cents": -BANK_MONTHLY_FEE_CENTS}, "$set": {"last_bank_fee_at": now}},
            )
            if res:
                await self._log_tx(acc["user_id"], "bank_monthly_fee", -BANK_MONTHLY_FEE_CENTS, "Monthly VIP fee (>$5,000)")

    async def open_bank_account(self, user_id: int, first_name: str = "") -> tuple[bool, str]:
        now = datetime.now(timezone.utc)
        acc = await self.get_or_create_account(user_id, first_name)
        if acc.get("bank_opened"):
            return False, "Your 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ Bank account is already active."
        await self.db.game_accounts.update_one(
            {"user_id": user_id},
            {"$set": {"bank_opened": True, "bank_opened_at": now, "last_bank_fee_at": now}},
        )
        await self._log_tx(user_id, "bank_open", 0, "Opened 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ Bank account")
        return True, "🎉 Congratulations! Your 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ Bank account is now open for FREE. Your vault funds are 100% secure."

    async def _log_tx(self, user_id: int, kind: str, amount_cents: int, note: str) -> None:
        await self.db.game_ledger.insert_one({
            "idempotency_key": str(uuid4()),
            "user_id": user_id,
            "kind": kind,
            "amount_cents": amount_cents,
            "note": note,
            "created_at": datetime.now(timezone.utc),
        })

    # ---------- Auto-Wanted ----------

    async def _check_and_promote_auto_wanted(self, user_id: int) -> dict[str, Any] | None:
        acc = await self.db.game_accounts.find_one({"user_id": user_id})
        if not acc:
            return None
        score = int(acc.get("crime_score", 0))
        if score < AUTO_WANTED_MIN_CRIMES or acc.get("auto_wanted"):
            return None

        current = await self.db.game_accounts.find_one({"auto_wanted": True})
        if current and int(current.get("crime_score", 0)) >= score:
            return None

        if current:
            await self.db.game_accounts.update_one(
                {"user_id": current["user_id"]},
                {"$set": {"auto_wanted": False, "auto_wanted_prize_cents": 0}},
            )

        prize = calc_auto_wanted_prize_cents(score, int(acc.get("kill_streak", 0)))
        await self.db.game_accounts.update_one(
            {"user_id": user_id},
            {"$set": {"wanted": True, "auto_wanted": True, "auto_wanted_prize_cents": prize}},
        )
        return {
            "user_id": user_id,
            "name": acc.get("name") or f"User {user_id}",
            "kills": int(acc.get("kills", 0)),
            "robs": int(acc.get("robs", 0)),
            "crime_score": score,
            "prize_cents": prize,
        }

    async def _claim_auto_wanted_if_active(self, claimant_id: int, target_id: int) -> int:
        claimed = await self.db.game_accounts.find_one_and_update(
            {"user_id": target_id, "auto_wanted": True},
            {"$set": {"auto_wanted": False, "wanted": False, "auto_wanted_prize_cents": 0}},
        )
        if not claimed:
            return 0
        prize = int(claimed.get("auto_wanted_prize_cents", 0))
        if prize > 0:
            await self.db.game_accounts.update_one(
                {"user_id": claimant_id},
                {"$inc": {"wallet_cents": prize}},
            )
            await self._log_tx(claimant_id, "auto_wanted_claim", prize, f"Claimed AUTO WANTED on {target_id}")
        return prize

    # ---------- Daily, Work, Quiz, Bank Transfers ----------

    async def claim_daily(self, user_id: int, first_name: str = "") -> tuple[bool, str]:
        now = datetime.now(timezone.utc)
        acc = await self.get_or_create_account(user_id, first_name)
        last = acc.get("last_daily_at")
        streak = int(acc.get("daily_streak", 0))
        if isinstance(last, datetime):
            diff = now - _utc(last)
            if diff < timedelta(hours=24):
                rem = timedelta(hours=24) - diff
                hrs, rem_s = divmod(int(rem.total_seconds()), 3600)
                mins = rem_s // 60
                return False, f"Daily bonus already claimed. Next claim available in {hrs}h {mins}m."
            streak = streak + 1 if diff <= timedelta(hours=48) else 1
        else:
            streak = 1

        bonus = min(30000, (streak - 1) * 5000)
        reward = DAILY_BASE_CENTS + bonus
        await self.db.game_accounts.update_one(
            {"user_id": user_id},
            {"$inc": {"wallet_cents": reward}, "$set": {"last_daily_at": now, "daily_streak": streak}},
        )
        await self._log_tx(user_id, "daily", reward, f"Daily bonus (streak {streak})")
        return True, f"Daily Bonus Claimed! +${reward / 100:,.2f} added to Wallet (Streak: {streak}d)."

    async def do_work(self, user_id: int, first_name: str = "") -> tuple[bool, str]:
        now = datetime.now(timezone.utc)
        acc = await self.get_or_create_account(user_id, first_name)
        last = acc.get("last_work_at")
        if isinstance(last, datetime):
            diff = now - _utc(last)
            if diff < timedelta(minutes=WORK_COOLDOWN_MINUTES):
                rem_m = max(1, int((timedelta(minutes=WORK_COOLDOWN_MINUTES) - diff).total_seconds() // 60))
                return False, f"Cooldown active — you can use /work again in {rem_m} min."
        earned = random.randint(60, 180) * 100
        scenario = random.choice(WORK_SCENARIOS)
        await self.db.game_accounts.update_one(
            {"user_id": user_id},
            {"$inc": {"wallet_cents": earned}, "$set": {"last_work_at": now}},
        )
        await self._log_tx(user_id, "work", earned, scenario)
        return True, f"{scenario} — +${earned / 100:,.2f} Wallet mein mil gaye!"

    async def reward_quiz(self, user_id: int, reward_cents: int, first_name: str = "") -> None:
        await self.get_or_create_account(user_id, first_name)
        await self.db.game_accounts.update_one(
            {"user_id": user_id},
            {"$inc": {"wallet_cents": reward_cents, "quiz_wins": 1}},
        )
        await self._log_tx(user_id, "anime_quiz", reward_cents, "Correct Anime Quiz answer")

    async def deposit(self, user_id: int, amount_cents: int) -> tuple[bool, str]:
        if amount_cents <= 0:
            return False, "Amount positive hona chahiye."
        acc = await self.get_or_create_account(user_id)
        if not acc.get("bank_opened"):
            return False, "Please open your FREE 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ Bank account first using `/bank`."
        res = await self.db.game_accounts.find_one_and_update(
            {"user_id": user_id, "wallet_cents": {"$gte": amount_cents}},
            {"$inc": {"wallet_cents": -amount_cents, "bank_cents": amount_cents}},
        )
        if not res:
            return False, "Insufficient Wallet balance."
        await self._log_tx(user_id, "deposit", amount_cents, "Wallet -> Bank")
        return True, f"Deposited ${amount_cents / 100:,.2f} into Bank (100% safe!)."

    async def withdraw(self, user_id: int, amount_cents: int) -> tuple[bool, str]:
        if amount_cents <= 0:
            return False, "Amount positive hona chahiye."
        acc = await self.get_or_create_account(user_id)
        if not acc.get("bank_opened"):
            return False, "Please open your FREE 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ Bank account first using `/bank`."
        res = await self.db.game_accounts.find_one_and_update(
            {"user_id": user_id, "bank_cents": {"$gte": amount_cents}},
            {"$inc": {"bank_cents": -amount_cents, "wallet_cents": amount_cents}},
        )
        if not res:
            return False, "Insufficient Bank balance."
        await self._log_tx(user_id, "withdraw", amount_cents, "Bank -> Wallet")
        return True, f"Withdrew ${amount_cents / 100:,.2f} to Wallet."

    async def give_money(self, sender_id: int, receiver_id: int, amount_cents: int) -> tuple[bool, str]:
        """Transfer Wallet money with exact 9.8% tax."""
        if sender_id == receiver_id:
            return False, "You cannot transfer funds to yourself."
        if amount_cents <= 0:
            return False, "Amount positive hona chahiye."
        await self.get_or_create_account(sender_id)
        await self.get_or_create_account(receiver_id)
        debited = await self.db.game_accounts.find_one_and_update(
            {"user_id": sender_id, "wallet_cents": {"$gte": amount_cents}},
            {"$inc": {"wallet_cents": -amount_cents}},
        )
        if not debited:
            return False, "Insufficient Wallet balance. Withdraw from your Bank first."
        tax = calc_rob_tax_cents(amount_cents, GIVE_TAX_BPS)
        net_received = max(1, amount_cents - tax)
        await self.db.game_accounts.update_one(
            {"user_id": receiver_id},
            {"$inc": {"wallet_cents": net_received}},
        )
        await self._log_tx(sender_id, "give_out", -amount_cents, f"Sent to {receiver_id} (tax ${tax / 100:.2f})")
        await self._log_tx(receiver_id, "give_in", net_received, f"Received from {sender_id}")
        return (
            True,
            f"💸 Sent ${amount_cents / 100:,.2f} to user {receiver_id}!\n"
            f"Tax (9.8%): ${tax / 100:,.2f} | Recipient Received: ${net_received / 100:,.2f}",
        )

    # ---------- Combat: Exact /rob <amount> (No RNG!) & /kill (No Cooldown!) ----------

    async def rob_user(
        self,
        attacker_id: int,
        target_id: int,
        requested_cents: int | None = None,
        attacker_name: str = "",
        cooldown_minutes: int = 10,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Rob exact requested amount (or full wallet if omitted). Works down to $0.01!
        NO random success rate: fails ONLY if target has Shield protection. 9.8% tax applies."""
        if attacker_id == target_id:
            return False, "You cannot rob yourself.", None
        now = datetime.now(timezone.utc)
        attacker = await self.get_or_create_account(attacker_id, attacker_name)
        target = await self.get_or_create_account(target_id)

        if attacker.get("is_dead"):
            return False, "Pehle /revive kar le!", None
        if is_protected(target, now):
            return False, "🛡 Robbery Failed! Target is currently protected by an active Shield.", None

        last_rob = attacker.get("last_rob_at")
        if isinstance(last_rob, datetime):
            if now - _utc(last_rob) < timedelta(minutes=cooldown_minutes):
                return False, f"Cooldown active! {cooldown_minutes} min wait kar.", None

        if requested_cents is None or requested_cents < 15_000:
            return False, "⚠️ Minimum rob amount is $150.00 (no max limit).", None

        target_wallet = int(target.get("wallet_cents", 0))
        if target_wallet < 15_000:
            return False, "Target's wallet has less than $150.00 (Bank funds are always 100% safe!).", None

        steal_raw = min(target_wallet, requested_cents)
        tax = calc_rob_tax_cents(steal_raw, ROB_TAX_BPS)
        net_gain = max(0, steal_raw - tax)

        debited = await self.db.game_accounts.find_one_and_update(
            {"user_id": target_id, "wallet_cents": {"$gte": steal_raw}},
            {"$inc": {"wallet_cents": -steal_raw}},
        )
        if not debited:
            return False, "Target balance changed during transaction. Please try again.", None

        await self.db.game_accounts.update_one(
            {"user_id": attacker_id},
            {"$inc": {"wallet_cents": net_gain, "robs": 1, "crime_score": 1}, "$set": {"last_rob_at": now}},
        )
        await self._log_tx(attacker_id, "rob_gain", net_gain, f"Robbed {target_id} (tax ${tax / 100:.2f})")
        await self._log_tx(target_id, "rob_loss", -steal_raw, f"Robbed by {attacker_id}")

        wanted_prize = await self._claim_auto_wanted_if_active(attacker_id, target_id)
        wanted_event = await self._check_and_promote_auto_wanted(attacker_id)

        extra = f"\n🚨 AUTO-WANTED BOUNTY CLAIMED! +${wanted_prize / 100:,.2f} bonus!" if wanted_prize > 0 else ""
        return (
            True,
            f"💸 Robbed ${steal_raw / 100:,.2f}!\nTax (9.8%): ${tax / 100:,.2f} | Net Gain: ${net_gain / 100:,.2f}.{extra}",
            wanted_event,
        )

    async def kill_user(
        self,
        killer_id: int,
        target_id: int,
        killer_name: str = "",
    ) -> tuple[bool, str, dict[str, Any] | None]:
        """Kill with ZERO cooldown! Fails ONLY if target has Shield.
        1st kill: $100-$200 random; 2nd: $200; 3rd: $250; 4th: $300; 5th+: $350 cap."""
        if killer_id == target_id:
            return False, "You cannot target yourself.", None
        now = datetime.now(timezone.utc)
        killer = await self.get_or_create_account(killer_id, killer_name)
        target = await self.get_or_create_account(target_id)

        if killer.get("is_dead"):
            return False, "Pehle /revive kar le!", None
        if target.get("is_dead"):
            return False, "Target is already down.", None
        if is_protected(target, now):
            return False, "🛡 Attack Failed! Target is protected by an active Shield.", None

        new_streak = int(killer.get("kill_streak", 0)) + 1
        reward = calc_kill_reward_cents(new_streak)

        await self.db.game_accounts.update_one(
            {"user_id": target_id},
            {"$set": {"is_dead": True, "kill_streak": 0}, "$inc": {"deaths": 1}},
        )
        await self.db.game_accounts.update_one(
            {"user_id": killer_id},
            {"$inc": {"kills": 1, "crime_score": 1, "wallet_cents": reward}, "$set": {"kill_streak": new_streak}},
        )
        await self._log_tx(killer_id, "kill_reward", reward, f"Killed {target_id} (streak {new_streak})")

        # 1) Claim active non-expired bounties on target
        bounty_total = 0
        active_bounties = await self.db.bounties.find({
            "target_id": target_id,
            "status": "active",
            "expires_at": {"$gt": now},
        }).to_list(length=20)
        for b in active_bounties:
            amt = int(b["amount_cents"])
            claimed_b = await self.db.bounties.find_one_and_update(
                {"_id": b["_id"], "status": "active"},
                {"$set": {"status": "claimed", "claimed_by": killer_id, "claimed_at": now}},
            )
            if claimed_b:
                bounty_total += amt
        if bounty_total > 0:
            await self.db.game_accounts.update_one({"user_id": killer_id}, {"$inc": {"wallet_cents": bounty_total}})
            await self._log_tx(killer_id, "bounty_claim", bounty_total, f"Claimed bounty on {target_id}")

        # 2) Claim AUTO WANTED prize if target was Auto-Wanted
        wanted_prize = await self._claim_auto_wanted_if_active(killer_id, target_id)
        wanted_event = await self._check_and_promote_auto_wanted(killer_id)

        extras = []
        if bounty_total > 0:
            extras.append(f"🎯 Bounty: +${bounty_total / 100:,.2f}")
        if wanted_prize > 0:
            extras.append(f"🚨 AUTO WANTED PRIZE: +${wanted_prize / 100:,.2f}")
        extra_str = ("\n" + " | ".join(extras)) if extras else ""
        return True, f"🔥 Kill confirmed! Streak: {new_streak}x | Reward: ${reward / 100:,.2f}{extra_str}", wanted_event

    # ---------- Bounty (24h Valid + Automatic Refund!) ----------

    async def create_bounty(self, creator_id: int, target_id: int, amount_cents: int) -> tuple[bool, str]:
        if creator_id == target_id:
            return False, "You cannot place a bounty on yourself."
        if amount_cents < BOUNTY_MIN_CENTS:
            return False, f"Minimum bounty amount is ${BOUNTY_MIN_CENTS / 100:,.2f}."
        await self.get_or_create_account(creator_id)
        await self.get_or_create_account(target_id)
        debited = await self.db.game_accounts.find_one_and_update(
            {"user_id": creator_id, "wallet_cents": {"$gte": amount_cents}},
            {"$inc": {"wallet_cents": -amount_cents}},
        )
        if not debited:
            return False, "Insufficient Wallet funds. Bounties are deducted from your Wallet — withdraw from Bank first."
        now = datetime.now(timezone.utc)
        await self.db.bounties.insert_one({
            "creator_id": creator_id,
            "target_id": target_id,
            "amount_cents": amount_cents,
            "status": "active",
            "created_at": now,
            "expires_at": now + timedelta(hours=BOUNTY_EXPIRY_HOURS),
        })
        await self._log_tx(creator_id, "bounty_set", -amount_cents, f"24h Bounty on {target_id}")
        return (
            True,
            f"🎯 Bounty of ${amount_cents / 100:,.2f} placed on user `{target_id}` (valid 24h).\n"
            "If unclaimed after 24 hours, the full amount is refunded to your Wallet.",
        )

    async def refund_expired_bounties(self) -> list[dict[str, Any]]:
        """Atomically refund any active bounties past their 24h expiry back to creator's Wallet."""
        now = datetime.now(timezone.utc)
        expired = await self.db.bounties.find({"status": "active", "expires_at": {"$lte": now}}).to_list(length=50)
        refunded: list[dict[str, Any]] = []
        for b in expired:
            locked = await self.db.bounties.find_one_and_update(
                {"_id": b["_id"], "status": "active"},
                {"$set": {"status": "expired_refunded", "refunded_at": now}},
            )
            if not locked:
                continue
            cid = int(b["creator_id"])
            amt = int(b["amount_cents"])
            await self.db.game_accounts.update_one({"user_id": cid}, {"$inc": {"wallet_cents": amt}})
            await self._log_tx(cid, "bounty_refund", amt, f"24h expired bounty refund (target {b['target_id']})")
            refunded.append({"creator_id": cid, "target_id": b["target_id"], "amount_cents": amt})
        return refunded

    # ---------- Lottery, Buying & Gifting (Bikes, Cars & Gifts!) ----------

    async def buy_lottery_ticket(self, user_id: int) -> tuple[bool, str]:
        await self.get_or_create_account(user_id)
        debited = await self.db.game_accounts.find_one_and_update(
            {"user_id": user_id, "wallet_cents": {"$gte": LOTTERY_TICKET_CENTS}},
            {"$inc": {"wallet_cents": -LOTTERY_TICKET_CENTS}},
        )
        if not debited:
            return False, f"Ticket price is ${LOTTERY_TICKET_CENTS / 100:,.2f} — insufficient Wallet balance."
        await self._log_tx(user_id, "lottery_buy", -LOTTERY_TICKET_CENTS, "Bought lottery ticket")
        if random.random() < 0.15:
            win = LOTTERY_TICKET_CENTS * 5
            await self.db.game_accounts.update_one({"user_id": user_id}, {"$inc": {"wallet_cents": win}})
            await self._log_tx(user_id, "lottery_win", win, "Lottery winner")
            return True, f"🎉 JACKPOT! You won ${win / 100:,.2f}!"
        return True, "Ticket purchased — better luck next draw!"

    async def buy_item(self, user_id: int, item_id: str) -> tuple[bool, str, dict[str, Any] | None]:
        item = await self.get_catalog_item(item_id)
        if not item:
            return False, "Item not found.", None
        acc = await self.get_or_create_account(user_id)
        price = int(item["price_cents"])
        cat = item["category"]

        if cat in ("bikes", "cars") and len(acc.get("vehicles", [])) >= MAX_VEHICLES:
            return False, f"Your Garage is full (max {MAX_VEHICLES} vehicles).", item

        update_ops: dict[str, Any] = {}
        now = datetime.now(timezone.utc)

        if item_id == "prot_24h":
            update_ops["$set"] = {"protected_until": now + timedelta(hours=24)}
        elif item_id == "prot_48h":
            update_ops["$set"] = {"protected_until": now + timedelta(hours=48)}
        elif item_id == "revive":
            update_ops["$set"] = {"is_dead": False}
        elif cat in ("bikes", "cars"):
            update_ops["$push"] = {
                "vehicles": {
                    "id": item_id,
                    "name": item["name"],
                    "category": cat,
                    "bought_at": now,
                }
            }
        else:
            update_ops["$inc"] = {f"inventory.{item_id}": 1}

        wallet_ops = {k: (dict(v) if isinstance(v, dict) else v) for k, v in update_ops.items()}
        wallet_ops.setdefault("$inc", {})["wallet_cents"] = -price
        res = await self.db.game_accounts.find_one_and_update(
            {"user_id": user_id, "wallet_cents": {"$gte": price}},
            wallet_ops,
        )
        if not res and acc.get("bank_opened"):
            bank_ops = {k: (dict(v) if isinstance(v, dict) else v) for k, v in update_ops.items()}
            bank_ops.setdefault("$inc", {})["bank_cents"] = -price
            res = await self.db.game_accounts.find_one_and_update(
                {"user_id": user_id, "bank_cents": {"$gte": price}},
                bank_ops,
            )
        if not res:
            return False, f"Insufficient balance. Price: ${price / 100:,.2f}", item
        await self._log_tx(user_id, "shop_buy", -price, f"Bought {item['name']}")
        return True, f"🎉 Purchased {item['name']} (ID: `{item_id}`) for ${price / 100:,.2f}!", item

    async def sell_vehicle(self, user_id: int, item_id: str) -> tuple[bool, str]:
        """Resell a Bike or Car from user's Garage back to Shop for 65% cash into Wallet."""
        acc = await self.get_or_create_account(user_id)
        vehs = list(acc.get("vehicles", []))
        idx = next((i for i, v in enumerate(vehs) if v.get("id") == item_id), None)
        if idx is None:
            return False, f"Vehicle `{item_id}` not found in your Garage. Check exact IDs via `/garage`."
        sold = vehs.pop(idx)
        item = await self.get_catalog_item(item_id)
        base_price = int(item["price_cents"]) if item else 100000
        refund_cents = int(round(base_price * 0.65))
        await self.db.game_accounts.update_one(
            {"user_id": user_id},
            {"$set": {"vehicles": vehs}, "$inc": {"wallet_cents": refund_cents}},
        )
        await self._log_tx(user_id, "vehicle_sell", refund_cents, f"Sold {sold['name']} ({item_id})")
        return True, f"💸 Sold {sold['name']} (ID: `{item_id}`) for ${refund_cents / 100:,.2f}. Funds credited to your Wallet."

    async def gift_item_or_vehicle(self, sender_id: int, target_id: int, item_id: str) -> tuple[bool, str, dict[str, Any] | None]:
        """Gift any Gift Item, Bike, OR Car from sender's Inventory or Garage to target!"""
        if sender_id == target_id:
            return False, "You cannot gift an item to yourself.", None
        item = await self.get_catalog_item(item_id)
        if not item:
            return False, f"Item `{item_id}` not found. Check IDs via `/inventory` or `/garage`.", None

        cat = item["category"]
        if cat in ("bikes", "cars"):
            sender_acc = await self.get_or_create_account(sender_id)
            vehs = list(sender_acc.get("vehicles", []))
            idx = next((i for i, v in enumerate(vehs) if v.get("id") == item_id), None)
            if idx is None:
                return False, f"You do not own {item['name']} in your Garage. Purchase it in `/shop` first.", item
            target_acc = await self.get_or_create_account(target_id)
            if len(target_acc.get("vehicles", [])) >= MAX_VEHICLES:
                return False, "Recipient's Garage is full.", item
            gifted_veh = vehs.pop(idx)
            await self.db.game_accounts.update_one({"user_id": sender_id}, {"$set": {"vehicles": vehs}})
            await self.db.game_accounts.update_one(
                {"user_id": target_id},
                {"$push": {"vehicles": gifted_veh}, "$inc": {f"gift_vault.{item_id}": 1}},
            )
            return True, f"🎁 {item['name']} user {target_id} ke Garage & Gift Vault mein gift kar diya! ❤️", item

        res = await self.db.game_accounts.find_one_and_update(
            {"user_id": sender_id, f"inventory.{item_id}": {"$gte": 1}},
            {"$inc": {f"inventory.{item_id}": -1}},
        )
        if not res:
            return False, f"You do not have {item['name']} in your Inventory. Purchase it in `/shop` first.", item
        await self.get_or_create_account(target_id)
        await self.db.game_accounts.update_one(
            {"user_id": target_id},
            {"$inc": {f"gift_vault.{item_id}": 1}},
        )
        return True, f"🎁 Delivered {item['name']} to user `{target_id}`'s Gift Vault.", item

    async def get_current_auto_wanted(self) -> dict[str, Any] | None:
        return await self.db.game_accounts.find_one({"auto_wanted": True})

    async def get_rankings(self, kind: str = "wealth", limit: int = 10) -> list[dict[str, Any]]:
        if kind == "kills":
            return await self.db.game_accounts.find().sort("kills", -1).limit(limit).to_list(length=limit)
        if kind == "wanted":
            return await self.db.game_accounts.find({"crime_score": {"$gt": 0}}).sort("crime_score", -1).limit(limit).to_list(length=limit)
        if kind == "vehicles":
            docs = await self.db.game_accounts.find().to_list(length=200)
            docs.sort(key=lambda d: len(d.get("vehicles", [])), reverse=True)
            return docs[:limit]
        docs = await self.db.game_accounts.find().to_list(length=200)
        docs.sort(key=lambda d: d.get("wallet_cents", 0) + d.get("bank_cents", 0), reverse=True)
        return docs[:limit]

    async def recent_transactions(self, user_id: int, limit: int = 8) -> list[dict[str, Any]]:
        return (
            await self.db.game_ledger.find({"user_id": user_id})
            .sort("created_at", -1)
            .limit(limit)
            .to_list(length=limit)
        )
