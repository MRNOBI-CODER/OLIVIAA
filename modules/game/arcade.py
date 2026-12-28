"""OLIVIA ARCADE — Original Signature Games Engine (Ego Networks).

Includes:
1. Undercover Impostor (3-8 player social deduction party game)
2. Roast Battle Arena (1v1 bet + live group vote + Olivia AI judge)
3. Olivia Hotseat — Desi KBC (10-level ladder + 3 lifelines: 50:50, Poll, Ask Olivia)
4. WordSeek (5-letter Wordle with color feedback in chat)
5. Crimson Red-Light Vault (high-tension step-multiplier vault dash with Cash Out)
"""

from __future__ import annotations

import random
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
    phase: str = "lobby"  # lobby | clue | vote | done
    civilian_word: str = ""
    impostor_word: str = ""
    impostor_id: int = 0
    votes: dict[int, int] = field(default_factory=dict)  # voter_uid -> target_uid
    started_at: float = field(default_factory=time.monotonic)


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
        g = UndercoverGame(chat_id=chat_id, creator_id=uid, players={uid: name or "Player"})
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
        return True, "Joined!", g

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
        if voter_id not in g.players:
            return False, "Only players in this match can vote!", g
        if voter_id == target_id:
            return False, "You cannot vote for yourself!", g
        if target_id not in g.players:
            return False, "Invalid player selected.", g
        g.votes[voter_id] = target_id
        return True, f"Vote recorded for {g.players[target_id]}!", g

    def finish(self, chat_id: int) -> dict | None:
        g = self._games.pop(chat_id, None)
        if not g:
            return None
        g.phase = "done"
        counts: dict[int, int] = {}
        for t in g.votes.values():
            counts[t] = counts.get(t, 0) + 1
        accused_id = 0
        if counts:
            max_v = max(counts.values())
            top = [uid for uid, c in counts.items() if c == max_v]
            if len(top) == 1:
                accused_id = top[0]
        caught = accused_id == g.impostor_id and accused_id != 0
        return {
            "caught": caught,
            "accused_id": accused_id,
            "impostor_id": g.impostor_id,
            "impostor_name": g.players.get(g.impostor_id, "Player"),
            "civilian_word": g.civilian_word,
            "impostor_word": g.impostor_word,
            "players": dict(g.players),
            "counts": counts,
        }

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


# ===================== 4. WORDSEEK (5-LETTER WORDLE) =====================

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
    guesses: list[tuple[str, str, str]] = field(default_factory=list)  # (word, grid, guesser_name)
    max_tries: int = 6
    started_at: float = field(default_factory=time.monotonic)


class WordSeekManager:
    def __init__(self) -> None:
        self._games: dict[int, WordSeekGame] = {}

    def get(self, chat_id: int) -> WordSeekGame | None:
        g = self._games.get(chat_id)
        if g and (time.monotonic() - g.started_at) > 600:
            self._games.pop(chat_id, None)
            return None
        return g

    def start(self, chat_id: int, rng: random.Random | None = None) -> tuple[bool, WordSeekGame]:
        existing = self.get(chat_id)
        if existing:
            return False, existing
        r = rng or random
        g = WordSeekGame(chat_id=chat_id, secret=r.choice(WORDSEEK_WORDS))
        self._games[chat_id] = g
        return True, g

    def submit(self, chat_id: int, word: str, guesser_name: str) -> tuple[str, WordSeekGame | None]:
        """Returns status: 'ignored' | 'dup' | 'playing' | 'won' | 'lost'."""
        g = self.get(chat_id)
        if not g:
            return "ignored", None
        w = (word or "").strip().upper()
        if len(w) != 5 or not w.isalpha():
            return "ignored", g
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

    def cancel(self, chat_id: int) -> bool:
        return self._games.pop(chat_id, None) is not None


# ===================== 5. CRIMSON RED-LIGHT VAULT =====================

REDLIGHT_STEPS: list[tuple[float, float]] = [
    # (multiplier, survive_probability)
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
