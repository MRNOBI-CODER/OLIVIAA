"""OLIVIA ARCADE — Original Signature & Classic Games Engine (Ego Networks).

Pure-Python, zero-load, in-memory multiplayer & solo games:
1. Undercover Impostor (3-8 players, 60s lobby, multi-round elimination, open player controls)
2. Roast Battle Arena (1v1 bet, live group vote + Olivia AI judge, guaranteed Draw/Cancel refunds)
3. Olivia Hotseat — Desi KBC (10-level ladder + 3 lifelines: 50:50, Poll, Ask Olivia)
4. WordSeek (5-letter Wordle — Free Mode & Paid High-Stakes Challenge Mode)
5. Crimson Red-Light Vault (6-step high-tension multiplier vault dash with Cash Out)
6. OLIVIA UNO (2-6 players, full 108-card deck, Skip/Reverse/+2/Wild/+4, private hand peek & quick-play)
7. OLIVIA Ludo (2-4 players, 28-tile race track, safe stars, capture & bonus roll on 6)
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass, field

# ===================== 1. UNDERCOVER IMPOSTOR =====================

UNDERCOVER_PAIRS: list[tuple[str, str]] = [
    ("Chai", "Coffee"),
    ("Biryani", "Pulao"),
    ("Samosa", "Kachori"),
    ("Golgappa", "Chaat"),
    ("Momos", "Spring Roll"),
    ("Pizza", "Burger"),
    ("Maggi", "Pasta"),
    ("Gulab Jamun", "Rasgulla"),
    ("Lassi", "Milkshake"),
    ("Cricket", "Football"),
    ("IPL", "World Cup"),
    ("Virat Kohli", "Rohit Sharma"),
    ("MS Dhoni", "Sachin Tendulkar"),
    ("BGMI", "Free Fire"),
    ("Instagram", "Snapchat"),
    ("WhatsApp", "Telegram"),
    ("YouTube", "Netflix"),
    ("Spotify", "JioSaavn"),
    ("Gojo", "Sukuna"),
    ("Naruto", "Sasuke"),
    ("Luffy", "Zoro"),
    ("Goku", "Vegeta"),
    ("Tanjiro", "Zenitsu"),
    ("iPhone", "Samsung"),
    ("Laptop", "Tablet"),
    ("Hostel", "PG"),
    ("Exam", "Viva"),
    ("Crush", "Best Friend"),
    ("Shaadi", "Engagement"),
    ("Diwali", "Holi"),
    ("Goa", "Manali"),
    ("Train", "Metro"),
    ("Bike", "Scooty"),
    ("Doctor", "Lawyer"),
    ("Police", "Detective"),
    ("Guitar", "Piano"),
    ("Gym", "Yoga"),
    ("Horror Movie", "Comedy Movie"),
    ("Summer", "Winter"),
    ("Rain", "Snow"),
]


@dataclass
class UndercoverGame:
    chat_id: int
    creator_id: int
    players: dict[int, str] = field(default_factory=dict)  # uid -> name
    alive: set[int] = field(default_factory=set)
    eliminated: list[int] = field(default_factory=list)
    phase: str = "lobby"  # lobby | clue | vote | done
    round_num: int = 1
    civilian_word: str = ""
    impostor_word: str = ""
    impostor_id: int = 0
    votes: dict[int, int] = field(default_factory=dict)  # voter_uid -> target_uid
    started_at: float = field(default_factory=time.monotonic)
    lobby_seconds: int = 60
    lobby_msg_id: int = 0


class UndercoverManager:
    def __init__(self) -> None:
        self._games: dict[int, UndercoverGame] = {}

    def get(self, chat_id: int) -> UndercoverGame | None:
        g = self._games.get(chat_id)
        if g and (g.phase == "done" or (time.monotonic() - g.started_at) > 900):
            self._games.pop(chat_id, None)
            return None
        return g

    def create(self, chat_id: int, uid: int, name: str) -> tuple[bool, str, UndercoverGame | None]:
        if self.get(chat_id):
            return False, "An Undercover game is already running in this group!", None
        g = UndercoverGame(
            chat_id=chat_id,
            creator_id=uid,
            players={uid: name or "Player"},
            alive={uid},
        )
        self._games[chat_id] = g
        return True, "Lobby created.", g

    def join(self, chat_id: int, uid: int, name: str) -> tuple[bool, str, UndercoverGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "lobby":
            return False, "No open Undercover lobby right now.", None
        if uid in g.players:
            return False, "You are already in the lobby!", g
        if len(g.players) >= 8:
            return False, "Lobby is full (8/8 players)!", g
        g.players[uid] = name or "Player"
        g.alive.add(uid)
        return True, "Joined!", g

    def leave(self, chat_id: int, uid: int) -> tuple[bool, str, UndercoverGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "lobby":
            return False, "You can only leave during the lobby phase.", None
        if uid not in g.players:
            return False, "You are not in this lobby.", g
        g.players.pop(uid, None)
        g.alive.discard(uid)
        if not g.players:
            self._games.pop(chat_id, None)
            return True, "Lobby closed (no players left).", None
        return True, "Left the lobby.", g

    def start(self, chat_id: int, rng: random.Random | None = None) -> tuple[bool, str, UndercoverGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "lobby":
            return False, "No open lobby to start.", None
        if len(g.players) < 3:
            return False, "Need at least 3 players to start Undercover!", g
        r = rng or random
        w1, w2 = r.choice(UNDERCOVER_PAIRS)
        if r.random() < 0.5:
            w1, w2 = w2, w1
        g.civilian_word = w1
        g.impostor_word = w2
        g.impostor_id = r.choice(list(g.players.keys()))
        g.alive = set(g.players.keys())
        g.eliminated.clear()
        g.round_num = 1
        g.phase = "clue"
        g.votes.clear()
        return True, "Started!", g

    def word_for(self, chat_id: int, uid: int) -> str | None:
        g = self.get(chat_id)
        if not g or g.phase not in ("clue", "vote") or uid not in g.players:
            return None
        return g.impostor_word if uid == g.impostor_id else g.civilian_word

    def open_vote(self, chat_id: int) -> UndercoverGame | None:
        g = self.get(chat_id)
        if not g or g.phase != "clue":
            return None
        g.phase = "vote"
        g.votes.clear()
        return g

    def cast_vote(self, chat_id: int, voter_id: int, target_id: int) -> tuple[bool, str, UndercoverGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "vote":
            return False, "Voting is not open right now.", None
        if voter_id not in g.alive:
            return False, "Only active (alive) players in this match can vote!", g
        if voter_id == target_id:
            return False, "You cannot vote for yourself!", g
        if target_id not in g.alive:
            return False, "That player is already eliminated or not in this match.", g
        g.votes[voter_id] = target_id
        return True, f"Vote locked for {g.players[target_id]}!", g

    def resolve_round(self, chat_id: int) -> dict | None:
        """Tally current round votes. Supports multi-round elimination!

        Returns dict with status:
        - 'civilians_win': impostor caught & eliminated (game ended)
        - 'impostor_win': innocent eliminated and <=2 alive (game ended)
        - 'continue': innocent eliminated and >=3 still alive (next round starts)
        - 'tie': tied or zero votes (next round starts, nobody eliminated)
        """
        g = self.get(chat_id)
        if not g:
            return None
        counts: dict[int, int] = {}
        for t in g.votes.values():
            counts[t] = counts.get(t, 0) + 1
        accused_id = 0
        if counts:
            max_v = max(counts.values())
            top = [uid for uid, c in counts.items() if c == max_v]
            if len(top) == 1:
                accused_id = top[0]

        base = {
            "accused_id": accused_id,
            "accused_name": g.players.get(accused_id, "") if accused_id else "",
            "impostor_id": g.impostor_id,
            "impostor_name": g.players.get(g.impostor_id, "Player"),
            "civilian_word": g.civilian_word,
            "impostor_word": g.impostor_word,
            "players": dict(g.players),
            "counts": counts,
            "round_num": g.round_num,
        }

        if accused_id == 0:
            g.round_num += 1
            g.phase = "clue"
            g.votes.clear()
            base["status"] = "tie"
            base["game"] = g
            return base

        if accused_id == g.impostor_id:
            g.phase = "done"
            self._games.pop(chat_id, None)
            base["status"] = "civilians_win"
            base["caught"] = True
            return base

        # Innocent player eliminated
        g.alive.discard(accused_id)
        g.eliminated.append(accused_id)
        if len(g.alive) <= 2:
            g.phase = "done"
            self._games.pop(chat_id, None)
            base["status"] = "impostor_win"
            base["caught"] = False
            return base

        g.round_num += 1
        g.phase = "clue"
        g.votes.clear()
        base["status"] = "continue"
        base["game"] = g
        return base

    def finish(self, chat_id: int) -> dict | None:
        """Backward-compatible single-shot tally helper."""
        res = self.resolve_round(chat_id)
        if not res:
            return None
        if res["status"] in ("tie", "continue"):
            g = self._games.pop(chat_id, None)
            if g:
                g.phase = "done"
            res["caught"] = False
        return res

    def cancel(self, chat_id: int) -> bool:
        return self._games.pop(chat_id, None) is not None


# ===================== 2. ROAST BATTLE ARENA =====================

@dataclass
class RoastBattle:
    chat_id: int
    challenger_id: int
    challenger_name: str
    opponent_id: int
    opponent_name: str
    bet_cents: int
    phase: str = "invite"  # invite | active | voting | done
    staked_a: bool = False
    staked_b: bool = False
    lines_a: list[str] = field(default_factory=list)
    lines_b: list[str] = field(default_factory=list)
    votes: dict[int, str] = field(default_factory=dict)  # voter_uid -> "a" | "b"
    started_at: float = field(default_factory=time.monotonic)


class RoastBattleManager:
    def __init__(self) -> None:
        self._battles: dict[int, RoastBattle] = {}

    def get(self, chat_id: int) -> RoastBattle | None:
        b = self._battles.get(chat_id)
        if b and (b.phase == "done" or (time.monotonic() - b.started_at) > 600):
            self._battles.pop(chat_id, None)
            return None
        return b

    def create(self, chat_id: int, a_id: int, a_name: str, b_id: int, b_name: str, bet_cents: int) -> tuple[bool, str, RoastBattle | None]:
        if self.get(chat_id):
            return False, "A Roast Battle is already active in this group!", None
        b = RoastBattle(
            chat_id=chat_id,
            challenger_id=a_id,
            challenger_name=a_name or "Fighter A",
            opponent_id=b_id,
            opponent_name=b_name or "Fighter B",
            bet_cents=bet_cents,
        )
        self._battles[chat_id] = b
        return True, "Challenge created.", b

    def accept(self, chat_id: int) -> RoastBattle | None:
        b = self.get(chat_id)
        if not b or b.phase != "invite":
            return None
        b.phase = "active"
        return b

    def add_roast_line(self, chat_id: int, uid: int, text: str) -> tuple[bool, bool, RoastBattle | None]:
        """Returns (accepted_line, ready_for_vote, battle)."""
        b = self.get(chat_id)
        if not b or b.phase != "active":
            return False, False, None
        clean = (text or "").strip()[:240]
        if len(clean) < 4:
            return False, False, b
        if uid == b.challenger_id and len(b.lines_a) < 2:
            b.lines_a.append(clean)
        elif uid == b.opponent_id and len(b.lines_b) < 2:
            b.lines_b.append(clean)
        else:
            return False, False, b
        ready = len(b.lines_a) >= 2 and len(b.lines_b) >= 2
        if ready:
            b.phase = "voting"
        return True, ready, b

    def vote(self, chat_id: int, voter_id: int, side: str) -> tuple[bool, str, RoastBattle | None]:
        b = self.get(chat_id)
        if not b or b.phase != "voting":
            return False, "Voting is not open right now.", None
        if voter_id in (b.challenger_id, b.opponent_id):
            return False, "Fighters cannot vote in their own battle!", b
        if side not in ("a", "b"):
            return False, "Invalid vote.", b
        b.votes[voter_id] = side
        return True, "Vote counted!", b

    def finish(self, chat_id: int) -> dict | None:
        b = self._battles.pop(chat_id, None)
        if not b:
            return None
        b.phase = "done"
        va = sum(1 for v in b.votes.values() if v == "a")
        vb = sum(1 for v in b.votes.values() if v == "b")
        winner = "tie" if va == vb else ("a" if va > vb else "b")
        return {
            "battle": b,
            "votes_a": va,
            "votes_b": vb,
            "winner": winner,
            "pot_cents": b.bet_cents * 2,
        }

    def cancel(self, chat_id: int) -> RoastBattle | None:
        return self._battles.pop(chat_id, None)


# ===================== 3. OLIVIA HOTSEAT — DESI KBC =====================

KBC_LADDER_CENTS: list[int] = [
    10_000,     # Q1: $100
    20_000,     # Q2: $200
    40_000,     # Q3: $400
    75_000,     # Q4: $750
    120_000,    # Q5: $1,200
    200_000,    # Q6: $2,000
    350_000,    # Q7: $3,500
    500_000,    # Q8: $5,000
    750_000,    # Q9: $7,500
    1_000_000,  # Q10: $10,000 JACKPOT
]

KBC_QUESTIONS: list[tuple[str, str, tuple[str, str, str, str], int, str]] = [
    ("Cricket", "Which Indian captain led India to the 2011 ODI World Cup victory?", ("Virat Kohli", "MS Dhoni", "Rohit Sharma", "Sourav Ganguly"), 1, "Helicopter shot wala legend yaad kar!"),
    ("Bollywood", "In '3 Idiots', what was Rancho's real full name?", ("Phunsukh Wangdu", "Chatur Ramalingam", "Raju Rastogi", "Farhan Qureshi"), 0, "Ladakh mein school kholne wala scientist!"),
    ("Anime", "What is the name of Naruto's signature spinning chakra attack?", ("Chidori", "Kamehameha", "Rasengan", "Getsuga Tensho"), 2, "Minato aur Jiraiya ne sikhaya tha blue ball wala move!"),
    ("India GK", "Which city is famously known as the 'Pink City' of India?", ("Udaipur", "Jodhpur", "Jaipur", "Bikaner"), 2, "Rajasthan ki capital hai!"),
    ("Tech", "What does 'HTTP' stand for on the web?", ("HyperText Transfer Protocol", "High Tech Text Process", "Hyper Terminal Transport Path", "Host Transfer Tool Protocol"), 0, "Browser URL ke shuru mein likha hota hai!"),
    ("Bollywood", "Which iconic movie features the dialogue 'Mogambo khush hua'?", ("Sholay", "Mr. India", "Don", "Deewaar"), 1, "Anil Kapoor ki invisible watch wali film!"),
    ("Anime", "In Jujutsu Kaisen, what is Satoru Gojo's Domain Expansion called?", ("Malevolent Shrine", "Infinite Void", "Chimera Shadow Garden", "Idle Death Gamble"), 1, "Dimag mein unlimited info bhar jaati hai!"),
    ("Cricket", "Who is the first cricketer in history to score 100 international centuries?", ("Ricky Ponting", "Virat Kohli", "Sachin Tendulkar", "Jacques Kallis"), 2, "God of Cricket!"),
    ("India GK", "Which river is the longest river flowing entirely within India?", ("Ganga", "Godavari", "Yamuna", "Narmada"), 0, "Haridwar aur Patna isi ke kinare hain!"),
    ("Memes & Pop", "Which song made 'Arijit Singh' a household name from Aashiqui 2?", ("Channa Mereya", "Tum Hi Ho", "Kesariya", "Agar Tum Saath Ho"), 1, "2013 ka sabse iconic romantic anthem!"),
    ("Anime", "In One Piece, what Devil Fruit did Monkey D. Luffy eat?", ("Mera Mera no Mi", "Ope Ope no Mi", "Gomu Gomu no Mi", "Yami Yami no Mi"), 2, "Rubber body wali power!"),
    ("Science", "Which planet in our solar system is known as the Red Planet?", ("Venus", "Mars", "Jupiter", "Saturn"), 1, "Elon Musk wahaan jaana chahta hai!"),
    ("Bollywood", "Who directed the blockbuster movie 'Bahubali'?", ("Sanjay Leela Bhansali", "S. S. Rajamouli", "Karan Johar", "Rohit Shetty"), 1, "RRR bhi inhone hi banayi thi!"),
    ("Cricket", "How many players are on the field from ONE cricket team during play?", ("9", "10", "11", "12"), 2, "Playing XI bolte hain na!"),
    ("Anime", "Who is the protagonist of 'Solo Leveling'?", ("Cha Hae-In", "Sung Jinwoo", "Igris", "Go Gunhee"), 1, "'Arise!' bolne wala Shadow Monarch!"),
    ("India GK", "Which state in India is home to the ancient Nalanda University ruins?", ("Uttar Pradesh", "Bihar", "Jharkhand", "West Bengal"), 1, "Mere apne home state ki baat ho rahi hai!"),
    ("Gaming", "In BGMI/PUBG, what is the maximum number of players in a classic Erangel match?", ("50", "80", "100", "120"), 2, "Winner Winner Chicken Dinner out of 100!"),
    ("Anime", "In Demon Slayer, what is Tanjiro's sister's name?", ("Shinobu", "Mitsuri", "Nezuko", "Kanao"), 2, "Box ke andar rehti hai aur bamboo lagati hai!"),
    ("Science", "What is the chemical symbol for Gold?", ("Gd", "Ag", "Au", "Go"), 2, "Latin word 'Aurum' se aata hai!"),
    ("Bollywood", "Which Indian film won the Oscar for Best Original Song ('Naatu Naatu')?", ("Lagaan", "RRR", "Dangal", "Jawan"), 1, "Ram Charan aur Jr NTR ka crazy dance!"),
    ("Cricket", "Which IPL franchise has the motto 'Ee Sala Cup Namde'?", ("CSK", "MI", "RCB", "KKR"), 2, "Bengaluru ki sabse loyal fan army!"),
    ("Anime", "In Death Note, what is the Shinigami Ryuk's favorite food?", ("Bananas", "Apples", "Grapes", "Oranges"), 1, "Red crunchy fruit jo Light usko deta tha!"),
    ("Tech", "Who is the founder of Telegram?", ("Mark Zuckerberg", "Pavel Durov", "Evan Spiegel", "Jack Dorsey"), 1, "Privacy king aur TON ke peeche ka dimaag!"),
    ("India GK", "What is the national animal of India?", ("Asiatic Lion", "Bengal Tiger", "Indian Elephant", "Snow Leopard"), 1, "Royal striped beast!"),
    ("Anime", "In Attack on Titan, who is known as 'Humanity's Strongest Soldier'?", ("Eren Yeager", "Erwin Smith", "Levi Ackerman", "Reiner Braun"), 2, "Clean-freak Captain Ackerman!"),
    ("Science", "Which gas do plants primarily absorb from the atmosphere for photosynthesis?", ("Oxygen", "Nitrogen", "Carbon Dioxide", "Hydrogen"), 2, "CO2 yaad hai na school se!"),
    ("Bollywood", "In 'Hera Pheri', who played the legendary role of Baburao Ganpatrao Apte?", ("Akshay Kumar", "Suniel Shetty", "Paresh Rawal", "Johnny Lever"), 2, "'Utha le re baba!' wale icon!"),
    ("Cricket", "Which bowler took all 10 wickets in a single Test innings for India?", ("Harbhajan Singh", "Anil Kumble", "Ravichandran Ashwin", "Jasprit Bumrah"), 1, "1999 mein Delhi mein Pakistan ke against!"),
    ("Anime", "In Blue Lock, who is the lazy genius famous for insane ball trapping?", ("Yoichi Isagi", "Seishiro Nagi", "Rin Itoshi", "Meguru Bachira"), 1, "White hair, hamesha 'what a hassle' bolta hai!"),
    ("Geography", "Which is the smallest country in the world by land area?", ("Monaco", "Maldives", "Vatican City", "San Marino"), 2, "Rome ke andar ek tiny independent country!"),
]


@dataclass
class KBCGame:
    user_id: int
    chat_id: int
    question_indices: list[int]
    level: int = 0  # 0..9
    used_5050: bool = False
    used_poll: bool = False
    used_olivia: bool = False
    hidden_opts: set[int] = field(default_factory=set)
    started_at: float = field(default_factory=time.monotonic)


class KBCManager:
    def __init__(self) -> None:
        self._sessions: dict[int, KBCGame] = {}  # user_id -> KBCGame

    def get(self, user_id: int) -> KBCGame | None:
        g = self._sessions.get(user_id)
        if g and (time.monotonic() - g.started_at) > 900:
            self._sessions.pop(user_id, None)
            return None
        return g

    def start(self, user_id: int, chat_id: int, rng: random.Random | None = None) -> KBCGame:
        r = rng or random
        idxs = r.sample(range(len(KBC_QUESTIONS)), min(10, len(KBC_QUESTIONS)))
        g = KBCGame(user_id=user_id, chat_id=chat_id, question_indices=idxs)
        self._sessions[user_id] = g
        return g

    def current_question(self, g: KBCGame) -> tuple[str, str, tuple[str, str, str, str], int, str]:
        return KBC_QUESTIONS[g.question_indices[g.level]]

    def earned_cents(self, g: KBCGame) -> int:
        return KBC_LADDER_CENTS[g.level - 1] if g.level > 0 else 0

    def end(self, user_id: int) -> KBCGame | None:
        return self._sessions.pop(user_id, None)


# ===================== 4. WORDSEEK (FREE + PAID CHALLENGE) =====================

WORDSEEK_WORDS: list[str] = [
    "APPLE", "BRAVE", "CROWN", "DREAM", "FLAME", "GHOST", "HEART", "JOKER", "KNIFE", "LIGHT",
    "MAGIC", "NIGHT", "OCEAN", "PEACE", "QUEEN", "RIVER", "STORM", "TIGER", "UNITY", "VOICE",
    "WORLD", "YOUTH", "ZEBRA", "ANGEL", "BLAZE", "CHARM", "DANCE", "EAGLE", "FROST", "GLORY",
    "HONEY", "IVORY", "JEWEL", "KARMA", "LEMON", "MANGO", "NOBLE", "OLIVE", "PEARL", "QUEST",
    "ROYAL", "SHINE", "TRUST", "URBAN", "VENOM", "WATCH", "AMBER", "BLOOM", "CLOUD", "DRIFT",
    "EMBER", "FAITH", "GRACE", "HAVEN", "INDEX", "JOLLY", "KINGS", "LUCKY", "MERCY", "NEXUS",
    "ORBIT", "PRIDE", "QUART", "REBEL", "SPARK", "TITAN", "ULTRA", "VIVID", "WRATH", "ARROW",
    "BEAST", "CHESS", "DEVIL", "ELITE", "FORCE", "GIANT", "HYPER", "IDEAL", "JUMBO", "KNOCK",
    "LASER", "METAL", "NINJA", "OMEGA", "POWER", "QUICK", "RADAR", "SWORD", "TOWER", "VALOR",
    "WINGS", "ALPHA", "CYBER", "FROZE", "GUARD", "HEIST", "JOKES", "LEVEL", "MONEY", "PARTY",
]


def evaluate_wordseek(secret: str, guess: str) -> str:
    """Standard Wordle 🟩🟨⬜ evaluation handling duplicate letters accurately."""
    secret = secret.upper()
    guess = guess.upper()
    res = ["⬜"] * 5
    remaining: dict[str, int] = {}
    for i in range(5):
        if guess[i] == secret[i]:
            res[i] = "🟩"
        else:
            remaining[secret[i]] = remaining.get(secret[i], 0) + 1
    for i in range(5):
        if res[i] == "⬜" and remaining.get(guess[i], 0) > 0:
            res[i] = "🟨"
            remaining[guess[i]] -= 1
    return "".join(res)


@dataclass
class WordSeekGame:
    chat_id: int
    secret: str
    mode: str = "free"  # "free" | "paid"
    owner_id: int = 0
    owner_name: str = ""
    bet_cents: int = 0
    guesses: list[tuple[str, str, str]] = field(default_factory=list)  # (word, grid, guesser_name)
    max_tries: int = 6
    started_at: float = field(default_factory=time.monotonic)

    @property
    def reward_cents(self) -> int:
        if self.mode == "paid" and self.bet_cents > 0:
            return int(round(self.bet_cents * 2.5))
        return 15_000  # $150 in Free Mode


class WordSeekManager:
    def __init__(self) -> None:
        self._games: dict[int, WordSeekGame] = {}

    def get(self, chat_id: int) -> WordSeekGame | None:
        g = self._games.get(chat_id)
        if g and (time.monotonic() - g.started_at) > 600:
            self._games.pop(chat_id, None)
            return None
        return g

    def start(
        self,
        chat_id: int,
        mode: str = "free",
        owner_id: int = 0,
        owner_name: str = "",
        bet_cents: int = 0,
        rng: random.Random | None = None,
    ) -> tuple[bool, WordSeekGame]:
        existing = self.get(chat_id)
        if existing:
            return False, existing
        r = rng or random
        g = WordSeekGame(
            chat_id=chat_id,
            secret=r.choice(WORDSEEK_WORDS),
            mode=mode,
            owner_id=owner_id,
            owner_name=owner_name,
            bet_cents=bet_cents,
        )
        self._games[chat_id] = g
        return True, g

    def submit(self, chat_id: int, word: str, guesser_name: str, guesser_id: int = 0) -> tuple[str, WordSeekGame | None]:
        """Returns status: 'ignored' | 'not_owner' | 'dup' | 'playing' | 'won' | 'lost'."""
        g = self.get(chat_id)
        if not g:
            return "ignored", None
        w = (word or "").strip().upper()
        if len(w) != 5 or not w.isalpha():
            return "ignored", g
        if g.mode == "paid" and g.owner_id and guesser_id and guesser_id != g.owner_id:
            return "not_owner", g
        if any(prev[0] == w for prev in g.guesses):
            return "dup", g
        grid = evaluate_wordseek(g.secret, w)
        g.guesses.append((w, grid, guesser_name or "Player"))
        if w == g.secret:
            self._games.pop(chat_id, None)
            return "won", g
        if len(g.guesses) >= g.max_tries:
            self._games.pop(chat_id, None)
            return "lost", g
        return "playing", g

    def cancel(self, chat_id: int) -> WordSeekGame | None:
        return self._games.pop(chat_id, None)


# ===================== 5. CRIMSON RED-LIGHT VAULT =====================

REDLIGHT_STEPS: list[tuple[float, float]] = [
    (1.4, 0.80),
    (2.0, 0.72),
    (3.0, 0.65),
    (4.5, 0.58),
    (7.0, 0.50),
    (10.0, 0.45),
]


@dataclass
class RedLightRun:
    user_id: int
    chat_id: int
    bet_cents: int
    step: int = 0  # 0..6
    started_at: float = field(default_factory=time.monotonic)

    @property
    def current_multiplier(self) -> float:
        return REDLIGHT_STEPS[self.step - 1][0] if self.step > 0 else 1.0

    @property
    def payout_cents(self) -> int:
        return int(round(self.bet_cents * self.current_multiplier))


class RedLightManager:
    def __init__(self) -> None:
        self._runs: dict[int, RedLightRun] = {}

    def get(self, user_id: int) -> RedLightRun | None:
        r = self._runs.get(user_id)
        if r and (time.monotonic() - r.started_at) > 300:
            self._runs.pop(user_id, None)
            return None
        return r

    def start(self, user_id: int, chat_id: int, bet_cents: int) -> RedLightRun:
        run = RedLightRun(user_id=user_id, chat_id=chat_id, bet_cents=bet_cents)
        self._runs[user_id] = run
        return run

    def dash(self, user_id: int, rng: random.Random | None = None) -> tuple[str, RedLightRun | None]:
        """Returns ('none' | 'caught' | 'safe' | 'jackpot', run)."""
        run = self.get(user_id)
        if not run:
            return "none", None
        _, survive_prob = REDLIGHT_STEPS[run.step]
        if (rng or random).random() <= survive_prob:
            run.step += 1
            if run.step >= len(REDLIGHT_STEPS):
                self._runs.pop(user_id, None)
                return "jackpot", run
            return "safe", run
        self._runs.pop(user_id, None)
        return "caught", run

    def cashout(self, user_id: int) -> RedLightRun | None:
        return self._runs.pop(user_id, None)


# ===================== 6. OLIVIA UNO (2-6 PLAYERS) =====================

UNO_COLORS = ("R", "B", "G", "Y")
UNO_COLOR_EMOJI = {"R": "🔴", "B": "🔵", "G": "🟢", "Y": "🟡", "W": "🌈"}
UNO_COLOR_NAME = {"R": "Red", "B": "Blue", "G": "Green", "Y": "Yellow", "W": "Wild"}


def _build_uno_deck(rng: random.Random | None = None) -> list[tuple[str, str]]:
    deck: list[tuple[str, str]] = []
    for c in UNO_COLORS:
        deck.append((c, "0"))
        for v in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "Skip", "Rev", "+2"):
            deck.append((c, v))
            deck.append((c, v))
    for _ in range(4):
        deck.append(("W", "Wild"))
        deck.append(("W", "+4"))
    (rng or random).shuffle(deck)
    return deck


def fmt_uno_card(card: tuple[str, str]) -> str:
    c, v = card
    if c == "W":
        return f"🌈 {'Wild +4' if v == '+4' else 'Wild'}"
    return f"{UNO_COLOR_EMOJI[c]} {v}"


def uno_card_code(card: tuple[str, str]) -> str:
    c, v = card
    if c == "W":
        return "W4" if v == "+4" else "W"
    return f"{c}{v}"


@dataclass
class UnoGame:
    chat_id: int
    players: dict[int, str] = field(default_factory=dict)  # uid -> name
    order: list[int] = field(default_factory=list)
    hands: dict[int, list[tuple[str, str]]] = field(default_factory=dict)
    deck: list[tuple[str, str]] = field(default_factory=list)
    discard: list[tuple[str, str]] = field(default_factory=list)
    active_color: str = "R"
    turn_idx: int = 0
    direction: int = 1  # 1 = CW, -1 = CCW
    phase: str = "lobby"  # lobby | active | done
    last_action: str = ""
    uno_called: set[int] = field(default_factory=set)
    started_at: float = field(default_factory=time.monotonic)
    lobby_msg_id: int = 0

    @property
    def current_uid(self) -> int:
        return self.order[self.turn_idx % len(self.order)] if self.order else 0

    @property
    def top_card(self) -> tuple[str, str]:
        return self.discard[-1] if self.discard else ("R", "0")


class UnoManager:
    def __init__(self) -> None:
        self._games: dict[int, UnoGame] = {}

    def get(self, chat_id: int) -> UnoGame | None:
        g = self._games.get(chat_id)
        if g and (g.phase == "done" or (time.monotonic() - g.started_at) > 1200):
            self._games.pop(chat_id, None)
            return None
        return g

    def create(self, chat_id: int, uid: int, name: str) -> tuple[bool, str, UnoGame | None]:
        if self.get(chat_id):
            return False, "An UNO match is already running in this group!", None
        g = UnoGame(chat_id=chat_id, players={uid: name or "Player"})
        self._games[chat_id] = g
        return True, "UNO Lobby created!", g

    def join(self, chat_id: int, uid: int, name: str) -> tuple[bool, str, UnoGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "lobby":
            return False, "No open UNO lobby right now.", None
        if uid in g.players:
            return False, "You are already in this UNO lobby!", g
        if len(g.players) >= 6:
            return False, "UNO lobby is full (6/6 players)!", g
        g.players[uid] = name or "Player"
        return True, "Joined UNO!", g

    def start(self, chat_id: int, rng: random.Random | None = None) -> tuple[bool, str, UnoGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "lobby":
            return False, "No open UNO lobby to start.", None
        if len(g.players) < 2:
            return False, "Need at least 2 players to start UNO!", g
        r = rng or random
        g.deck = _build_uno_deck(r)
        g.order = list(g.players.keys())
        r.shuffle(g.order)
        g.hands = {uid: [g.deck.pop() for _ in range(7)] for uid in g.order}
        # Pick a non-wild number card as starting top card
        first_idx = next((i for i, (c, v) in enumerate(g.deck) if c != "W" and v.isdigit()), 0)
        top = g.deck.pop(first_idx)
        g.discard = [top]
        g.active_color = top[0] if top[0] != "W" else "R"
        g.turn_idx = 0
        g.direction = 1
        g.phase = "active"
        g.last_action = f"Match started! Top card: {fmt_uno_card(top)}"
        return True, "UNO Started!", g

    def _refill_deck(self, g: UnoGame) -> None:
        if len(g.deck) < 6 and len(g.discard) > 2:
            top = g.discard[-1]
            rest = g.discard[:-1]
            random.shuffle(rest)
            g.deck.extend(rest)
            g.discard = [top]

    def can_play(self, g: UnoGame, card: tuple[str, str]) -> bool:
        c, v = card
        if c == "W":
            return True
        top_c, top_v = g.top_card
        return c == g.active_color or v == top_v

    def playable_indices(self, g: UnoGame, uid: int) -> list[int]:
        hand = g.hands.get(uid, [])
        return [i for i, card in enumerate(hand) if self.can_play(g, card)]

    def draw_card(self, chat_id: int, uid: int) -> tuple[bool, str, UnoGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "active":
            return False, "No active UNO match.", None
        if uid != g.current_uid:
            return False, "It is not your turn!", g
        self._refill_deck(g)
        if not g.deck:
            g.deck = _build_uno_deck()
        drawn = g.deck.pop()
        g.hands[uid].append(drawn)
        g.uno_called.discard(uid)
        g.turn_idx = (g.turn_idx + g.direction) % len(g.order)
        g.last_action = f"{g.players[uid]} drew a card."
        return True, f"You drew {fmt_uno_card(drawn)}!", g

    def play_card(self, chat_id: int, uid: int, idx: int, chosen_color: str = "") -> tuple[str, str, UnoGame | None]:
        """Returns (status: 'err' | 'played' | 'won', msg, game)."""
        g = self.get(chat_id)
        if not g or g.phase != "active":
            return "err", "No active UNO match.", None
        if uid != g.current_uid:
            return "err", "Wait for your turn!", g
        hand = g.hands.get(uid, [])
        if idx < 0 or idx >= len(hand):
            return "err", "Invalid card.", g
        card = hand[idx]
        if not self.can_play(g, card):
            return "err", f"{fmt_uno_card(card)} cannot be played on {UNO_COLOR_EMOJI[g.active_color]} {g.top_card[1]}!", g

        hand.pop(idx)
        g.discard.append(card)
        c, v = card
        if c == "W":
            cc = (chosen_color or "").upper()[:1]
            if cc not in UNO_COLORS:
                # Pick player's most frequent color in hand
                counts = {col: sum(1 for hc, _ in hand if hc == col) for col in UNO_COLORS}
                cc = max(counts, key=lambda k: counts[k])
            g.active_color = cc
        else:
            g.active_color = c

        pname = g.players[uid]
        if len(hand) == 0:
            g.phase = "done"
            g.last_action = f"{pname} played {fmt_uno_card(card)} and WON UNO!"
            self._games.pop(chat_id, None)
            return "won", g.last_action, g

        step = 1
        extra = ""
        if v == "Rev":
            if len(g.order) == 2:
                step = 2
                extra = " (2P Skip!)"
            else:
                g.direction *= -1
                extra = " (Direction Reversed!)"
        elif v == "Skip":
            step = 2
            extra = " (Next player skipped!)"
        elif v == "+2":
            nxt = g.order[(g.turn_idx + g.direction) % len(g.order)]
            self._refill_deck(g)
            for _ in range(2):
                if g.deck:
                    g.hands[nxt].append(g.deck.pop())
            g.uno_called.discard(nxt)
            step = 2
            extra = f" ({g.players[nxt]} draws +2 & skipped!)"
        elif v == "+4":
            nxt = g.order[(g.turn_idx + g.direction) % len(g.order)]
            self._refill_deck(g)
            for _ in range(4):
                if g.deck:
                    g.hands[nxt].append(g.deck.pop())
            g.uno_called.discard(nxt)
            step = 2
            extra = f" (Color → {UNO_COLOR_EMOJI[g.active_color]} {UNO_COLOR_NAME[g.active_color]}, {g.players[nxt]} draws +4!)"
        elif v == "Wild":
            extra = f" (Color → {UNO_COLOR_EMOJI[g.active_color]} {UNO_COLOR_NAME[g.active_color]})"

        if len(hand) == 1:
            extra += " 🔥 UNO!"

        g.turn_idx = (g.turn_idx + g.direction * step) % len(g.order)
        g.last_action = f"{pname} played {fmt_uno_card(card)}{extra}"
        return "played", g.last_action, g

    def parse_and_play(self, chat_id: int, uid: int, text: str) -> tuple[str, str, UnoGame | None]:
        """Parse chat shortcut like 'R7', 'B+2', 'GSkip', 'W Red', 'W4 Blue'."""
        g = self.get(chat_id)
        if not g or g.phase != "active" or uid != g.current_uid:
            return "ignored", "", None
        raw = (text or "").strip().upper()
        if len(raw) > 20:
            return "ignored", "", g
        # Match Wild or W4
        m_wild = re.match(r"^(W4|WILD\s*\+4|\+4|W|WILD)(?:\s+(R|RED|B|BLUE|G|GREEN|Y|YELLOW))?$", raw)
        hand = g.hands.get(uid, [])
        if m_wild:
            want_val = "+4" if "4" in m_wild.group(1) else "Wild"
            col = (m_wild.group(2) or "")[:1]
            for i, (hc, hv) in enumerate(hand):
                if hc == "W" and hv == want_val:
                    return self.play_card(chat_id, uid, i, col)
            return "err", f"You don't have a {want_val} card!", g

        m_col = re.match(r"^(R|RED|B|BLUE|G|GREEN|Y|YELLOW)\s*([0-9]|SKIP|REV|REVERSE|\+2)$", raw)
        if not m_col:
            return "ignored", "", g
        c = m_col.group(1)[0]
        v_raw = m_col.group(2)
        v = "Skip" if v_raw == "SKIP" else ("Rev" if v_raw in ("REV", "REVERSE") else v_raw)
        for i, (hc, hv) in enumerate(hand):
            if hc == c and hv == v:
                return self.play_card(chat_id, uid, i)
        return "err", f"You don't have {fmt_uno_card((c, v))} in your hand!", g

    def cancel(self, chat_id: int) -> bool:
        return self._games.pop(chat_id, None) is not None


# ===================== 7. OLIVIA LUDO (2-4 PLAYERS) =====================

LUDO_COLORS = ("🔴", "🔵", "🟢", "🟡")
LUDO_TRACK_LEN = 28
LUDO_SAFE_TILES = {0, 7, 14, 21, 28}


@dataclass
class LudoGame:
    chat_id: int
    players: dict[int, str] = field(default_factory=dict)  # uid -> name
    order: list[int] = field(default_factory=list)
    colors: dict[int, str] = field(default_factory=dict)
    positions: dict[int, int] = field(default_factory=dict)  # uid -> 0..28
    turn_idx: int = 0
    phase: str = "lobby"  # lobby | active | done
    last_action: str = ""
    started_at: float = field(default_factory=time.monotonic)
    lobby_msg_id: int = 0

    @property
    def current_uid(self) -> int:
        return self.order[self.turn_idx % len(self.order)] if self.order else 0


class LudoManager:
    def __init__(self) -> None:
        self._games: dict[int, LudoGame] = {}

    def get(self, chat_id: int) -> LudoGame | None:
        g = self._games.get(chat_id)
        if g and (g.phase == "done" or (time.monotonic() - g.started_at) > 1200):
            self._games.pop(chat_id, None)
            return None
        return g

    def create(self, chat_id: int, uid: int, name: str) -> tuple[bool, str, LudoGame | None]:
        if self.get(chat_id):
            return False, "A Ludo match is already running in this group!", None
        g = LudoGame(chat_id=chat_id, players={uid: name or "Player"})
        self._games[chat_id] = g
        return True, "Ludo Lobby created!", g

    def join(self, chat_id: int, uid: int, name: str) -> tuple[bool, str, LudoGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "lobby":
            return False, "No open Ludo lobby right now.", None
        if uid in g.players:
            return False, "You are already in this Ludo lobby!", g
        if len(g.players) >= 4:
            return False, "Ludo lobby is full (4/4 players)!", g
        g.players[uid] = name or "Player"
        return True, "Joined Ludo!", g

    def start(self, chat_id: int, rng: random.Random | None = None) -> tuple[bool, str, LudoGame | None]:
        g = self.get(chat_id)
        if not g or g.phase != "lobby":
            return False, "No open Ludo lobby to start.", None
        if len(g.players) < 2:
            return False, "Need at least 2 players to start Ludo!", g
        r = rng or random
        g.order = list(g.players.keys())
        r.shuffle(g.order)
        for i, uid in enumerate(g.order):
            g.colors[uid] = LUDO_COLORS[i % len(LUDO_COLORS)]
            g.positions[uid] = 0
        g.turn_idx = 0
        g.phase = "active"
        g.last_action = "Race to Tile 28 🏠! Roll 6 for bonus turn & land on rivals to capture!"
        return True, "Ludo Started!", g

    def roll(self, chat_id: int, uid: int, rng: random.Random | None = None) -> tuple[str, int, str, LudoGame | None]:
        """Returns (status: 'err' | 'rolled' | 'won', dice, msg, game)."""
        g = self.get(chat_id)
        if not g or g.phase != "active":
            return "err", 0, "No active Ludo match.", None
        if uid != g.current_uid:
            return "err", 0, "Wait for your turn!", g

        dice = (rng or random).randint(1, 6)
        cur = g.positions[uid]
        pname = g.players[uid]
        col = g.colors[uid]
        bonus = dice == 6
        note = ""

        if cur + dice > LUDO_TRACK_LEN:
            note = f"{col} {pname} rolled 🎲 {dice} — needs exact {LUDO_TRACK_LEN - cur} to finish!"
        else:
            new_pos = cur + dice
            g.positions[uid] = new_pos
            if new_pos == LUDO_TRACK_LEN:
                g.phase = "done"
                g.last_action = f"{col} {pname} rolled 🎲 {dice} and reached 🏠 HOME!"
                self._games.pop(chat_id, None)
                return "won", dice, g.last_action, g

            captured: list[str] = []
            if new_pos not in LUDO_SAFE_TILES:
                for other_uid, opos in list(g.positions.items()):
                    if other_uid != uid and opos == new_pos:
                        g.positions[other_uid] = 0
                        captured.append(f"{g.colors[other_uid]} {g.players[other_uid]}")
                        bonus = True
            if captured:
                note = f"{col} {pname} rolled 🎲 {dice} → Tile {new_pos} & ⚔️ CAPTURED {', '.join(captured)}! (+Bonus Roll!)"
            elif new_pos in LUDO_SAFE_TILES:
                note = f"{col} {pname} rolled 🎲 {dice} → Tile {new_pos} ⭐ Safe Zone!"
            else:
                note = f"{col} {pname} rolled 🎲 {dice} → Tile {new_pos}/{LUDO_TRACK_LEN}"
            if dice == 6 and not captured:
                note += " 🔥 Bonus Roll!"

        if not bonus:
            g.turn_idx = (g.turn_idx + 1) % len(g.order)
        g.last_action = note
        return "rolled", dice, note, g

    def cancel(self, chat_id: int) -> bool:
        return self._games.pop(chat_id, None) is not None
