"""Visual Anime Quiz Engine — 250+ Ultra-Popular Anime Characters (including Blue Lock / Nagi!) with Live Jikan/MAL Photos + 4 Options."""

import logging
import random
from collections import deque
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

QUIZ_REWARD_CENTS = 15000  # $150 per correct answer
_image_cache: dict[str, str] = {}
_image_bytes_cache: dict[str, bytes] = {}
_recent_by_chat: dict[int, deque[int]] = {}


@dataclass(frozen=True)
class QuizQuestion:
    idx: int
    anime: str
    character_query: str
    question: str
    options: tuple[str, str, str, str]
    correct: int  # 0..3


_RAW_CHARACTERS: list[tuple[str, str, str]] = [
    ('Blue Lock', 'Seishiro Nagi', 'Blue Lock ka sabse lazy genius jiska ball trapping insane hai, ye kaun hai?'),
    ('Blue Lock', 'Yoichi Isagi', 'Blue Lock ka egoist striker jo Meta Vision use karta hai, is character ka naam kya hai?'),
    ('Blue Lock', 'Meguru Bachira', 'Dribbling ka monster aur Isagi ka best friend Blue Lock mein kaun hai?'),
    ('Blue Lock', 'Rin Itoshi', 'Blue Lock ka #1 ranked genius striker aur Sae ka chhota bhai kaun hai?'),
    ('Blue Lock', 'Sae Itoshi', 'New Generation World XI ka Japanese midfielder Blue Lock mein kaun hai?'),
    ('Blue Lock', 'Hyoma Chigiri', 'Red Panther ke naam se famous super-fast Blue Lock winger kaun hai?'),
    ('Blue Lock', 'Shoei Barou', "Khud ko 'King' bolne wala Blue Lock ka ruthless striker kaun hai?"),
    ('Blue Lock', 'Reo Mikage', 'Nagi ka best friend aur Chameleon copy skill wala player kaun hai?'),
    ('Blue Lock', 'Rensuke Kunigami', 'Wild Card se wapas aaya Hero striker Blue Lock mein kaun hai?'),
    ('Blue Lock', 'Michael Kaiser', 'Bastard Munchen ka German prodigy aur Kaiser Impact marne wala kaun hai?'),
    ('Blue Lock', 'Ryusei Shidou', 'Penalty box ka wild explosive striker Blue Lock mein kaun hai?'),
    ('Blue Lock', 'Jinpachi Ego', 'Blue Lock project ka mastermind coach kaun hai is photo mein?'),
    ('Blue Lock', 'Gin Gagamaru', 'Blue Lock XI ka acrobatic goalkeeper kaun hai?'),
    ('Blue Lock', 'Tabito Karasu', 'Assassin ke naam se famous Blue Lock midfielder kaun hai?'),
    ('Blue Lock', 'Kenyu Yukimiya', '1-on-1 Emperor aur Street Dribbler Blue Lock mein kaun hai?'),
    ('Naruto', 'Naruto Uzumaki', 'Is photo mein ye ninja kaun hai jo Hokage banna chahta tha?'),
    ('Naruto', 'Sasuke Uchiha', 'Sharingan aur Rinnegan wala Naruto ka sabse bada rival kaun hai?'),
    ('Naruto', 'Itachi Uchiha', 'Akatsuki ka ye legendary Uchiha ninja kaun hai?'),
    ('Naruto', 'Kakashi Hatake', 'Copy Ninja ke naam se famous mask wala sensei kaun hai?'),
    ('Naruto', 'Madara Uchiha', 'Ghost of the Uchiha aur Fourth Great Ninja War ka legend kaun hai?'),
    ('Naruto', 'Obito Uchiha', 'Tobi ke mask ke peeche chhupa Uchiha kaun tha?'),
    ('Naruto', 'Minato Namikaze', 'Yellow Flash of the Leaf aur Fourth Hokage kaun hai?'),
    ('Naruto', 'Jiraiya', 'Toad Sage aur Naruto ka legendary mentor kaun hai?'),
    ('Naruto', 'Hinata Hyuga', 'Byakugan user aur Naruto se pyaar karne wali kunoichi kaun hai?'),
    ('Naruto', 'Sakura Haruno', 'Team 7 ki medical ninja aur super strength wali kunoichi kaun hai?'),
    ('Naruto', 'Shikamaru Nara', 'Shadow Possession Jutsu chalane wala genius strategist kaun hai?'),
    ('Naruto', 'Gaara', 'Hidden Sand Village ka Fifth Kazekage kaun hai?'),
    ('Naruto', 'Rock Lee', 'Sirf Taijutsu se ladne wala Eight Gates ninja kaun hai?'),
    ('Naruto', 'Might Guy', 'Green Beast of Konoha jisne Madara ko takkar di, ye kaun hai?'),
    ('Naruto', 'Pain', 'Akatsuki ka leader jo Rinnegan aur Almighty Push use karta hai?'),
    ('Naruto', 'Tsunade', 'Fifth Hokage aur legendary Sannin medical ninja kaun hai?'),
    ('Naruto', 'Orochimaru', 'Snake Sannin aur forbidden jutsus ka master kaun hai?'),
    ('Naruto', 'Hashirama Senju', 'God of Shinobi aur First Hokage kaun hai?'),
    ('Naruto', 'Tobirama Senju', 'Flying Raijin aur Shadow Clone banane wala Second Hokage kaun hai?'),
    ('Naruto', 'Neji Hyuga', 'Hyuga clan ka prodigy aur Eight Trigrams master kaun hai?'),
    ('Naruto', 'Shisui Uchiha', 'Kotoamatsukami aur Body Flicker ka legendary Uchiha kaun hai?'),
    ('Naruto', 'Deidara', "'Art is an Explosion!' bolne wala Akatsuki member kaun hai?"),
    ('Naruto', 'Kisame Hoshigaki', 'Samehada sword pakadne wala Akatsuki shark ninja kaun hai?'),
    ('Naruto', 'Konan', 'Paper Jutsu chalane wali Akatsuki kunoichi kaun hai?'),
    ('Naruto', 'Killer Bee', 'Eight-Tails Jinchuriki jo rap karta rehta hai, ye kaun hai?'),
    ('Jujutsu Kaisen', 'Satoru Gojo', 'Limitless aur Six Eyes wala ye iconic sorcerer kaun hai?'),
    ('Jujutsu Kaisen', 'Ryomen Sukuna', 'King of Curses ke naam se famous ye character kaun hai?'),
    ('Jujutsu Kaisen', 'Yuji Itadori', 'Sukuna ki fingers khane wala Jujutsu High student kaun hai?'),
    ('Jujutsu Kaisen', 'Megumi Fushiguro', 'Ten Shadows Technique aur Mahoraga summon karne wala kaun hai?'),
    ('Jujutsu Kaisen', 'Nobara Kugisaki', 'Straw Doll Technique aur hammer-nails chalane wali sorcerer kaun hai?'),
    ('Jujutsu Kaisen', 'Toji Fushiguro', 'Zero cursed energy wala Sorcerer Killer kaun hai?'),
    ('Jujutsu Kaisen', 'Yuta Okkotsu', 'Rika ke saath Special Grade Jujutsu Sorcerer kaun hai?'),
    ('Jujutsu Kaisen', 'Suguru Geto', 'Cursed Spirit Manipulation chalane wala Gojo ka purana best friend kaun hai?'),
    ('Jujutsu Kaisen', 'Kento Nanami', '7:3 Ratio Technique aur overtime se nafrat karne wala sorcerer kaun hai?'),
    ('Jujutsu Kaisen', 'Maki Zenin', 'Zenin clan ki Heavenly Restriction wali badass warrior kaun hai?'),
    ('Jujutsu Kaisen', 'Aoi Todo', "Boogie Woogie technique aur 'My Besto Friendo' bolne wala kaun hai?"),
    ('Jujutsu Kaisen', 'Mahito', 'Idle Transfiguration chalane wala patch-face curse kaun hai?'),
    ('Jujutsu Kaisen', 'Choso', 'Blood Manipulation aur Yuji ka loyal bada bhai kaun hai?'),
    ('Jujutsu Kaisen', 'Toge Inumaki', "'Salmon, Tuna, Bonito Flakes' bolne wala Cursed Speech user kaun hai?"),
    ('Jujutsu Kaisen', 'Kenjaku', 'Maathe pe stitches wala mastermind sorcerer JJK mein kaun hai?'),
    ('Jujutsu Kaisen', 'Jogo', 'Volcano head wala Special Grade Disaster Curse kaun hai?'),
    ('Jujutsu Kaisen', 'Kinji Hakari', 'Idle Death Gamble domain chalane wala gambler sorcerer kaun hai?'),
    ('Jujutsu Kaisen', 'Mei Mei', 'Money-minded Grade 1 sorcerer jo crows control karti hai?'),
    ('One Piece', 'Monkey D. Luffy', 'Straw Hat Pirates ka captain kaun hai is picture mein?'),
    ('One Piece', 'Roronoa Zoro', 'Three-Sword Style (Santoryu) wala ye swordsman kaun hai?'),
    ('One Piece', 'Sanji', 'Straw Hat Pirates ka Black Leg chef kaun hai?'),
    ('One Piece', 'Nami', 'Straw Hat crew ki navigator jisko paise bahut pasand hain?'),
    ('One Piece', 'Nico Robin', 'Hana Hana no Mi user aur Straw Hat archaeologist kaun hai?'),
    ('One Piece', 'Tony Tony Chopper', 'Straw Hat crew ka cute reindeer doctor kaun hai?'),
    ('One Piece', 'Usopp', 'Sniper King aur Straw Hat crew ka marksman kaun hai?'),
    ('One Piece', 'Franky', "'SUPER!' bolne wala cyborg shipwright kaun hai?"),
    ('One Piece', 'Brook', "'Yohohoho!' hasne wala skeleton musician kaun hai?"),
    ('One Piece', 'Jinbe', 'First Son of the Sea aur Fish-Man Karate master kaun hai?'),
    ('One Piece', 'Shanks', 'Red-Haired Pirates ka Yonko captain jisne Luffy ko hat di?'),
    ('One Piece', 'Portgas D. Ace', 'Fire Fist aur Luffy ka bada bhai kaun hai?'),
    ('One Piece', 'Trafalgar Law', 'Ope Ope no Mi chalane wala Heart Pirates captain kaun hai?'),
    ('One Piece', 'Dracule Mihawk', "World's Greatest Swordsman aur Yoru blade holder kaun hai?"),
    ('One Piece', 'Boa Hancock', 'Pirate Empress aur Kuja Pirates ki captain kaun hai?'),
    ('One Piece', 'Sabo', 'Revolutionary Army ka Chief of Staff aur Flame-Flame user kaun hai?'),
    ('One Piece', 'Edward Newgate', "Whitebeard ke naam se famous World's Strongest Man kaun tha?"),
    ('One Piece', 'Gol D. Roger', 'One Piece treasure chhodne wala Pirate King kaun tha?'),
    ('One Piece', 'Kaido', 'King of the Beasts aur Wano ka dragon Yonko kaun tha?'),
    ('One Piece', 'Donquixote Doflamingo', 'Pink feather coat pehenne wala Dressrosa ka villain kaun hai?'),
    ('One Piece', 'Charlotte Katakuri', 'Future Sight aur Mochi Mochi no Mi master kaun hai?'),
    ('One Piece', 'Marshall D. Teach', 'Blackbeard ke naam se famous do Devil Fruits wala Yonko kaun hai?'),
    ('One Piece', 'Yamato', 'Kaido ka beta jo Oden banna chahta hai, ye kaun hai?'),
    ('One Piece', 'Crocodile', 'Sand-Sand Fruit user aur Baroque Works boss kaun hai?'),
    ('One Piece', 'Buggy', 'Chop-Chop Fruit user jo luck se Emperor ban gaya?'),
    ('Demon Slayer', 'Tanjiro Kamado', 'Water & Sun Breathing chalane wala Demon Slayer kaun hai?'),
    ('Demon Slayer', 'Nezuko Kamado', 'Bamboo muzzle pehenne wali cute demon sister kaun hai?'),
    ('Demon Slayer', 'Zenitsu Agatsuma', 'Thunder Breathing First Form chalane wala swordsman kaun hai?'),
    ('Demon Slayer', 'Inosuke Hashibira', 'Boar mask pehenne wala Beast Breathing slayer kaun hai?'),
    ('Demon Slayer', 'Kyojuro Rengoku', "'Set your heart ablaze!' bolne wala Flame Hashira kaun hai?"),
    ('Demon Slayer', 'Giyu Tomioka', 'Calm aur quiet Water Hashira kaun hai is photo mein?'),
    ('Demon Slayer', 'Shinobu Kocho', 'Insect Hashira jo wisteria poison use karti hai?'),
    ('Demon Slayer', 'Tengen Uzui', 'Flashy Sound Hashira jiski 3 wives hain, ye kaun hai?'),
    ('Demon Slayer', 'Muichiro Tokito', 'Youngest prodigy Mist Hashira kaun hai?'),
    ('Demon Slayer', 'Mitsuri Kanroji', 'Love Hashira jiski pink-green hair aur flexible sword hai?'),
    ('Demon Slayer', 'Sanemi Shinazugawa', 'Aggressive Wind Hashira kaun hai?'),
    ('Demon Slayer', 'Obanai Iguro', 'Snake Hashira jiske gale mein Kaburamaru saanp rehta hai?'),
    ('Demon Slayer', 'Gyomei Himejima', 'Sabse strong blind Stone Hashira kaun hai?'),
    ('Demon Slayer', 'Muzan Kibutsuji', 'Demon King aur saare demons ka creator kaun hai?'),
    ('Demon Slayer', 'Akaza', 'Upper Moon Three martial artist demon kaun hai?'),
    ('Demon Slayer', 'Kokushibo', 'Six eyes wala Upper Moon One samurai demon kaun hai?'),
    ('Demon Slayer', 'Doma', 'Upper Moon Two jo golden fans aur ice blood art use karta hai?'),
    ('Demon Slayer', 'Yoriichi Tsugikuni', 'Sun Breathing ka creator aur sabse strongest Demon Slayer kaun tha?'),
    ('Demon Slayer', 'Kanao Tsuyuri', 'Flower Breathing chalane wali Shinobu ki tsuguko kaun hai?'),
    ('Demon Slayer', 'Genya Shinazugawa', 'Shotgun chalane aur demons kha kar power lene wala slayer kaun hai?'),
    ('Dragon Ball', 'Son Goku', 'Earth ka sabse famous Saiyan warrior kaun hai?'),
    ('Dragon Ball', 'Vegeta', 'Prince of All Saiyans ke naam se jaana jaane wala warrior kaun hai?'),
    ('Dragon Ball', 'Son Gohan', 'Goku ka bada beta jisne Cell ko haraya, ye kaun hai?'),
    ('Dragon Ball', 'Piccolo', 'Namekian warrior aur Gohan ka mentor kaun hai?'),
    ('Dragon Ball', 'Future Trunks', 'Future se sword leke aaya Vegeta ka beta kaun hai?'),
    ('Dragon Ball', 'Frieza', 'Universe ka sabse iconic galactic tyrant villain kaun hai?'),
    ('Dragon Ball', 'Broly', 'Legendary Super Saiyan jiska gussa unstoppable hai?'),
    ('Dragon Ball', 'Beerus', 'Universe 7 ka God of Destruction cat deity kaun hai?'),
    ('Dragon Ball', 'Whis', 'Beerus ka Angel attendant aur Ultra Instinct teacher kaun hai?'),
    ('Dragon Ball', 'Majin Buu', 'Pink bubblegum jaisa powerful villain Dragon Ball Z mein kaun hai?'),
    ('Dragon Ball', 'Cell', 'Dr. Gero ka bio-android jo Perfect form leta hai?'),
    ('Dragon Ball', 'Jiren', 'Tournament of Power mein Universe 11 ka strongest warrior kaun tha?'),
    ('Dragon Ball', 'Bulma', 'Capsule Corp ki genius scientist aur Vegeta ki wife kaun hai?'),
    ('Dragon Ball', 'Krillin', 'Goku ka childhood best friend aur Destructo Disc user kaun hai?'),
    ('Dragon Ball', 'Master Roshi', 'Kamehameha wave ka creator Turtle Hermit kaun hai?'),
    ('Dragon Ball', 'Android 18', 'Krillin ki wife aur badass blonde cyborg kaun hai?'),
    ('Dragon Ball', 'Goku Black', 'Super Saiyan Rose form chalane wala dark villain kaun hai?'),
    ('Attack on Titan', 'Eren Yeager', 'Attack Titan aur Founding Titan ka holder kaun hai?'),
    ('Attack on Titan', 'Levi Ackerman', "Humanity's Strongest Soldier kaun hai is photo mein?"),
    ('Attack on Titan', 'Mikasa Ackerman', 'Red scarf pehenne wali badass Ackerman warrior kaun hai?'),
    ('Attack on Titan', 'Armin Arlert', 'Colossal Titan ka holder aur genius strategist kaun hai?'),
    ('Attack on Titan', 'Erwin Smith', "'Shinzou wo Sasageyo!' bolne wala Survey Corps Commander kaun tha?"),
    ('Attack on Titan', 'Hange Zoe', 'Titans par research karne wali Survey Corps Commander kaun thi?'),
    ('Attack on Titan', 'Reiner Braun', 'Armored Titan ka holder Marley warrior kaun hai?'),
    ('Attack on Titan', 'Zeke Yeager', 'Beast Titan aur Eren ka half-brother kaun hai?'),
    ('Attack on Titan', 'Annie Leonhart', 'Female Titan ki holder aur martial arts expert kaun hai?'),
    ('Attack on Titan', 'Sasha Braus', 'Potato Girl ke naam se famous Survey Corps sniper kaun thi?'),
    ('Attack on Titan', 'Jean Kirstein', 'Survey Corps ka realistic leader aur Mikasa ka admirer kaun hai?'),
    ('Attack on Titan', 'Historia Reiss', 'Paradis Island ki true Queen kaun bani?'),
    ('Death Note', 'Light Yagami', "Death Note pakadne wala genius 'Kira' kaun hai?"),
    ('Death Note', 'L Lawliet', 'Kira ko pakadne wala world-famous detective kaun hai?'),
    ('Death Note', 'Ryuk', 'Seb (apples) pasand karne wala Shinigami kaun hai?'),
    ('Death Note', 'Misa Amane', 'Second Kira aur Light ki obsessed model kaun hai?'),
    ('Death Note', 'Near', 'L ka successor jo white hair aur toys ke saath rehta hai?'),
    ('Death Note', 'Mello', 'Chocolate khane wala L ka hot-headed successor kaun hai?'),
    ('Bleach', 'Ichigo Kurosaki', 'Zangetsu chalane wala Substitute Soul Reaper kaun hai?'),
    ('Bleach', 'Sosuke Aizen', "'All according to my plan' wala mastermind villain kaun hai?"),
    ('Bleach', 'Byakuya Kuchiki', 'Senbonzakura chalane wala Squad 6 Captain kaun hai?'),
    ('Bleach', 'Kenpachi Zaraki', 'Ladai ka deewana Squad 11 Captain kaun hai?'),
    ('Bleach', 'Rukia Kuchiki', 'Ichigo ko Soul Reaper powers dene wali shinigami kaun hai?'),
    ('Bleach', 'Kisuke Urahara', 'Green-white striped hat pehenne wala genius shopkeeper kaun hai?'),
    ('Bleach', 'Toshiro Hitsugaya', 'Ice Dragon Zanpakuto chalane wala young Captain kaun hai?'),
    ('Bleach', 'Yoruichi Shihoin', 'Flash Goddess jo black cat ban sakti hai, ye kaun hai?'),
    ('Bleach', 'Ulquiorra Cifer', 'Espada #4 aur emotionless Arrancar villain kaun hai?'),
    ('Bleach', 'Grimmjow Jaegerjaquez', 'Blue hair wala aggressive Espada #6 kaun hai?'),
    ('Bleach', 'Orihime Inoue', 'Shun Shun Rikka healing powers wali Ichigo ki friend kaun hai?'),
    ('Bleach', 'Uryu Ishida', 'Bow chalane wala Quincy prodigy kaun hai?'),
    ('Bleach', 'Renji Abarai', 'Zabimaru chalane wala red-haired Soul Reaper kaun hai?'),
    ('Bleach', 'Shunsui Kyoraku', 'Pink kimono pehenne wala laid-back Captain Commander kaun hai?'),
    ('Bleach', 'Yhwach', 'Quincy King aur Thousand-Year Blood War ka main villain kaun hai?'),
    ('Chainsaw Man', 'Denji', 'Chainsaw Devil Pochita ke saath fuse hua ladka kaun hai?'),
    ('Chainsaw Man', 'Makima', 'Control Devil aur Public Safety ki mysterious leader kaun hai?'),
    ('Chainsaw Man', 'Power', 'Blood Fiend jo khud ko President bolti hai, ye kaun hai?'),
    ('Chainsaw Man', 'Aki Hayakawa', 'Fox Devil aur Future Devil contract wala Devil Hunter kaun hai?'),
    ('Chainsaw Man', 'Pochita', 'Cute orange Chainsaw Devil dog kaun hai?'),
    ('Chainsaw Man', 'Reze', 'Bomb Devil hybrid aur cafe girl kaun hai?'),
    ('Chainsaw Man', 'Kishibe', 'Public Safety ka strongest veteran Devil Hunter kaun hai?'),
    ('Chainsaw Man', 'Himeno', 'Eyepatch pehenne wali Ghost Devil hunter kaun thi?'),
    ('Solo Leveling', 'Sung Jinwoo', 'Shadow Monarch banne wala S-Rank hunter kaun hai?'),
    ('Solo Leveling', 'Cha Hae-In', 'Hunters Guild ki Vice-Master S-Rank swordswoman kaun hai?'),
    ('Solo Leveling', 'Igris', 'Red-plumed knight jo Jinwoo ka loyal Shadow commander bana?'),
    ('Solo Leveling', 'Beru', 'Jeju Island ka Ant King jo Jinwoo ka funny Shadow bana?'),
    ('Solo Leveling', 'Go Gunhee', 'Korean Hunters Association ka legendary Chairman kaun tha?'),
    ('Solo Leveling', 'Thomas Andre', "America ka National Level Hunter 'Goliath' kaun hai?"),
    ('Spy x Family', 'Anya Forger', 'Peanuts pasand karne wali telepath bacchi kaun hai?'),
    ('Spy x Family', 'Loid Forger', 'Agent Twilight ke naam se famous master spy kaun hai?'),
    ('Spy x Family', 'Yor Forger', 'Thorn Princess ke naam se famous deadly assassin mom kaun hai?'),
    ('Spy x Family', 'Damian Desmond', 'Eden Academy ka student jo Anya ko secretly pasand karta hai?'),
    ('Spy x Family', 'Bond Forger', 'Future dekhne wala Forger family ka bada white dog kaun hai?'),
    ('My Hero Academia', 'Izuku Midoriya', 'One For All quirk inherit karne wala young hero Deku kaun hai?'),
    ('My Hero Academia', 'Katsuki Bakugo', 'Explosion quirk wala aggressive rival kaun hai?'),
    ('My Hero Academia', 'Shoto Todoroki', 'Half-Cold Half-Hot quirk wala UA student kaun hai?'),
    ('My Hero Academia', 'All Might', 'Symbol of Peace aur #1 Pro Hero kaun tha?'),
    ('My Hero Academia', 'Ochaco Uraraka', 'Zero Gravity quirk wali cheerful heroine kaun hai?'),
    ('My Hero Academia', 'Shota Aizawa', 'Eraser Head ke naam se famous Class 1-A teacher kaun hai?'),
    ('My Hero Academia', 'Tomura Shigaraki', 'Decay quirk chalane wala League of Villains leader kaun hai?'),
    ('My Hero Academia', 'Dabi', 'Blue flames chalane wala Todoroki family villain kaun hai?'),
    ('My Hero Academia', 'Himiko Toga', 'Blood transform quirk wali League of Villains ladki kaun hai?'),
    ('My Hero Academia', 'Hawks', 'Red wings wala super-fast #2 Pro Hero kaun hai?'),
    ('My Hero Academia', 'Endeavor', 'Hellflame quirk wala #1 Pro Hero kaun hai?'),
    ('My Hero Academia', 'Mirio Togata', 'Permeation quirk wala Big Three hero Lemillion kaun hai?'),
    ('One Punch Man', 'Saitama', 'Ek hi punch mein kisi bhi monster ko khatam karne wala hero kaun hai?'),
    ('One Punch Man', 'Genos', 'Demon Cyborg aur Saitama ka loyal disciple kaun hai?'),
    ('One Punch Man', 'Garou', 'Hero Hunter jo martial arts master hai, ye kaun hai?'),
    ('One Punch Man', 'Tatsumaki', 'Terrible Tornado ke naam se famous S-Class psychic heroine kaun hai?'),
    ('One Punch Man', 'Fubuki', 'Blizzard of Hell aur B-Class #1 psychic heroine kaun hai?'),
    ('One Punch Man', 'King', 'King Engine ke naam se darane wala lucky gamer hero kaun hai?'),
    ('One Punch Man', 'Bang', 'Silver Fang aur Water Stream Rock Smashing Fist master kaun hai?'),
    ('Tokyo Revengers', 'Manjiro Sano', "Tokyo Manji Gang ka invincible leader 'Mikey' kaun hai?"),
    ('Tokyo Revengers', 'Ken Ryuguji', "Dragon tattoo wala Toman Vice-President 'Draken' kaun hai?"),
    ('Tokyo Revengers', 'Takemichi Hanagaki', 'Time leap karke sabko bachane wala Crybaby Hero kaun hai?'),
    ('Tokyo Revengers', 'Keisuke Baji', 'First Division Captain jisne Toman ke liye jaan di?'),
    ('Tokyo Revengers', 'Chifuyu Matsuno', 'Baji aur Takemichi ka sabse loyal partner kaun hai?'),
    ('Tokyo Revengers', 'Kazutora Hanemiya', 'Valhalla ka founding member jiske gale pe tiger tattoo hai?'),
    ('Tokyo Revengers', 'Izana Kurokawa', 'Tenjiku gang ka leader aur Mikey ka step-brother kaun tha?'),
    ('Hunter x Hunter', 'Killua Zoldyck', 'Zoldyck assassin family ka Godspeed user kaun hai?'),
    ('Hunter x Hunter', 'Gon Freecss', 'Apne dad Ging ko dhoondhne nikla young Hunter kaun hai?'),
    ('Hunter x Hunter', 'Kurapika', 'Scarlet Eyes aur chains chalane wala Kurta survivor kaun hai?'),
    ('Hunter x Hunter', 'Hisoka Morow', 'Bungee Gum chalane wala creepy magician fighter kaun hai?'),
    ('Hunter x Hunter', 'Chrollo Lucilfer', 'Phantom Troupe ka leader jo Nen abilities chura leta hai?'),
    ('Hunter x Hunter', 'Meruem', 'Chimera Ant King jo Gungi khelna seekhta hai?'),
    ('Hunter x Hunter', 'Isaac Netero', 'Hunter Association ka legendary 12th Chairman kaun tha?'),
    ('Hunter x Hunter', 'Leorio Paradinight', 'Doctor banne ka sapna rakhne wala Gon ka friend kaun hai?'),
    ('Haikyuu!!', 'Shoyo Hinata', 'Karasuno ka chhota decoy jo bahut ooncha jump karta hai?'),
    ('Haikyuu!!', 'Tobio Kageyama', "'King of the Court' ke naam se famous genius setter kaun hai?"),
    ('Haikyuu!!', 'Toru Oikawa', 'Aoba Johsai ka charismatic captain aur killer server kaun hai?'),
    ('Haikyuu!!', 'Kenma Kozume', 'Nekoma ka video-gamer brain setter kaun hai?'),
    ('Haikyuu!!', 'Yu Nishinoya', 'Karasuno ka Rolling Thunder guardian libero kaun hai?'),
    ('Haikyuu!!', 'Kei Tsukishima', 'Chashme wala tall sarcastic Karasuno middle blocker kaun hai?'),
    ('Haikyuu!!', 'Kotaro Bokuto', "'Hey Hey Hey!' chillane wala Fukurodani ace kaun hai?"),
    ('Haikyuu!!', 'Tetsuro Kuroo', 'Nekoma volleyball team ka captain aur blocker kaun hai?'),
    ('Black Clover', 'Asta', 'Zero magic ke baad bhi Anti-Magic sword chalane wala kaun hai?'),
    ('Black Clover', 'Yuno Grinberryall', 'Four-leaf clover aur Wind Magic prodigy kaun hai?'),
    ('Black Clover', 'Yami Sukehiro', "Black Bulls ka Dark Magic captain jo 'Surpass your limits' bolta hai?"),
    ('Black Clover', 'Noelle Silva', 'Water Magic royalty jo Black Bulls ki star bani?'),
    ('Black Clover', 'Julius Novachrono', 'Time Magic chalane wala Wizard King kaun hai?'),
    ('Black Clover', 'Mereoleona Vermillion', 'Fire Magic ki unstoppable badass captain kaun hai?'),
    ('Tokyo Ghoul', 'Ken Kaneki', 'Half-ghoul banne wala iconic white-hair mask character kaun hai?'),
    ('Tokyo Ghoul', 'Touka Kirishima', 'Anteiku cafe mein kaam karne wali Rabbit ghoul kaun hai?'),
    ('Tokyo Ghoul', 'Juuzou Suzuya', 'Stitches aur Jason scythe chalane wala CCG investigator kaun hai?'),
    ('Tokyo Ghoul', 'Kishou Arima', 'CCG ka undefeated Reaper investigator kaun tha?'),
    ('Classroom of the Elite', 'Kiyotaka Ayanokoji', 'White Room ka emotionless genius mastermind kaun hai?'),
    ('Classroom of the Elite', 'Suzune Horikita', 'Class D ki strict leader jo Class A pahunchna chahti hai?'),
    ('Classroom of the Elite', 'Kei Karuizawa', 'Class D ki popular girl jo Ayanokoji ki secret partner bani?'),
    ('Classroom of the Elite', 'Kakeru Ryuen', 'Class C ka ruthless tyrant leader kaun hai?'),
    ('Classroom of the Elite', 'Arisu Sakayanagi', 'Cane pakadne wali Class A ki genius leader kaun hai?'),
    ('Dandadan', 'Momo Ayase', 'Aliens mein believe nahi par ghosts mein believe karne wali psychic ladki kaun hai?'),
    ('Dandadan', 'Ken Takakura', 'Okarun ke naam se famous Turbo Granny powers wala ladka kaun hai?'),
    ('Oshi no Ko', 'Ai Hoshino', 'B-Komachi ki legendary star-eyes idol kaun thi?'),
    ('Oshi no Ko', 'Aqua Hoshino', 'Ai ki death ka badla lene wala star-eye actor kaun hai?'),
    ('Oshi no Ko', 'Ruby Hoshino', 'Apni mom jaisi idol banne ka sapna rakhne wali ladki kaun hai?'),
    ('Kaiju No. 8', 'Kafka Hibino', '32 saal ki umar mein Kaiju No. 8 banne wala Defense Force hero kaun hai?'),
    ('Mashle', 'Mash Burnedead', 'Cream puffs khane aur sirf muscles se magic todne wala kaun hai?'),
    ('Frieren', 'Frieren', 'Hazar saal jeene wali elf mage jo insaano ko samajhna chahti hai?'),
    ('Frieren', 'Fern', 'Frieren ki strict apprentice mage kaun hai?'),
    ('Vinland Saga', 'Thorfinn', "Askeladd se badla lene nikla Viking warrior jo 'I have no enemies' bola?"),
    ('Vinland Saga', 'Askeladd', 'Cunning Viking mercenary leader jo Thorfinn ka mentor jaisa bana?'),
    ('Vinland Saga', 'Thorkell', 'Ladai se pyaar karne wala giant Viking warrior kaun hai?'),
    ('Fullmetal Alchemist', 'Edward Elric', 'Fullmetal Alchemist ke title se jaana jaane wala prodigy kaun hai?'),
    ('Fullmetal Alchemist', 'Roy Mustang', 'Flame Alchemist aur snap karke aag lagane wala Colonel kaun hai?'),
    ('Fullmetal Alchemist', 'Alphonse Elric', 'Giant metal armor ke andar band Edward ka chhota bhai kaun hai?'),
    ("JoJo's Bizarre Adventure", 'Jotaro Kujo', "Star Platinum aur 'Yare Yare Daze' bolne wala JoJo kaun hai?"),
    ("JoJo's Bizarre Adventure", 'Dio Brando', "Za Warudo aur 'Kono Dio Da!' wala iconic vampire villain kaun hai?"),
    ("JoJo's Bizarre Adventure", 'Giorno Giovanna', "'I have a dream' bolne wala Golden Wind protagonist kaun hai?"),
    ("JoJo's Bizarre Adventure", 'Joseph Joestar', 'Next line predict karne wala funny JoJo kaun hai?'),
    ('Code Geass', 'Lelouch Lamperouge', 'Geass power aur Zero mask wala genius rebel kaun hai?'),
    ('Code Geass', 'C.C.', 'Pizza pasand karne wali immortal green-hair witch kaun hai?'),
    ('Sword Art Online', 'Kirito', 'Black Swordsman jo dual blades chalata hai, ye kaun hai?'),
    ('Sword Art Online', 'Asuna Yuuki', 'Lightning Flash aur Knights of the Blood Vice-Commander kaun hai?'),
    ('Fairy Tail', 'Natsu Dragneel', 'Fire Dragon Slayer aur Fairy Tail guild ka hot-headed mage kaun hai?'),
    ('Fairy Tail', 'Erza Scarlet', 'Titania ke naam se famous Requip armor queen kaun hai?'),
    ('Fairy Tail', 'Gray Fullbuster', 'Ice-Make mage jo bar-bar kapde utaar deta hai?'),
    ('Fairy Tail', 'Lucy Heartfilia', 'Celestial Spirit keys use karne wali Fairy Tail mage kaun hai?'),
    ('Mob Psycho 100', 'Shigeo Kageyama', 'Mob ke naam se famous 100% emotion psychic boy kaun hai?'),
    ('Mob Psycho 100', 'Arataka Reigen', 'Greatest Psychic of the 21st Century (con artist mentor) kaun hai?'),
    ('Bungo Stray Dogs', 'Osamu Dazai', 'No Longer Human ability wala Armed Detective Agency member kaun hai?'),
    ('Bungo Stray Dogs', 'Chuuya Nakahara', 'Gravity control karne wala Port Mafia executive kaun hai?'),
    ('Re:Zero', 'Subaru Natsuki', 'Return by Death power ke saath isekai world mein aaya ladka kaun hai?'),
    ('Re:Zero', 'Rem', 'Blue hair wali loyal Oni maid Re:Zero mein kaun hai?'),
    ('Re:Zero', 'Emilia', 'Silver hair wali half-elf royal candidate kaun hai?'),
    ('Kaguya-sama', 'Kaguya Shinomiya', 'Shuchiin Academy ki rich Vice-President jo love war khelti hai?'),
    ('Kaguya-sama', 'Miyuki Shirogane', 'Student Council President jo Kaguya se confess karwana chahta hai?'),
    ('Kaguya-sama', 'Chika Fujiwara', 'Pink hair wali chaotic cute Secretary jo dance viral hui thi?'),
    ('Horimiya', 'Izumi Miyamura', 'School ke bahar tattoos aur piercings rakhne wala sweet ladka kaun hai?'),
    ('Horimiya', 'Kyoko Hori', 'Popular school girl jo ghar pe simple homemaker hai?'),
    ('Steins;Gate', 'Rintaro Okabe', "'El Psy Kongroo' bolne wala Mad Scientist kaun hai?"),
    ('Steins;Gate', 'Kurisu Makise', "Genius neuroscientist jisko Okabe 'Christina' bulata hai?"),
    ('Cowboy Bebop', 'Spike Spiegel', "'See you space cowboy...' wala iconic bounty hunter kaun hai?"),
    ('Berserk', 'Guts', 'Giant Dragonslayer sword chalane wala Black Swordsman kaun hai?'),
    ('Berserk', 'Griffith', 'Band of the Hawk ka white-haired ambitious leader kaun hai?'),
    ('Gintama', 'Gintoki Sakata', 'Silver hair aur wooden sword rakhne wala Yorozuya boss kaun hai?'),
    ('Cyberpunk Edgerunners', 'David Martinez', 'Sandevistan implant lagane wala Night City edgerunner kaun hai?'),
    ('Cyberpunk Edgerunners', 'Lucy', 'Moon par jaane ka sapna dekhne wali netrunner kaun hai?'),
    ('My Dress-Up Darling', 'Marin Kitagawa', 'Cosplay se pyaar karne wali energetic gyaru girl kaun hai?'),
    ('Rascal Does Not Dream', 'Mai Sakurajima', 'Bunny girl outfit mein library mein dikhne wali famous actress kaun hai?'),
    ('Violet Evergarden', 'Violet Evergarden', "'I love you' ka matlab samajhne nikli Auto Memory Doll kaun hai?"),
    ('Darling in the Franxx', 'Zero Two', "Red horns wali 'Darling!' bolne wali iconic anime girl kaun hai?"),
    ('Akame ga Kill', 'Esdeath', 'Ice powers wali ruthless Empire General kaun hai?'),
    ('The Eminence in Shadow', 'Cid Kagenou', 'Shadow Garden ka dramatic mastermind leader kaun hai?'),
    ('That Time I Got Reincarnated as a Slime', 'Rimuru Tempest', 'Slime bankar Tempest nation banane wala overpowered hero kaun hai?'),
    ('Overlord', 'Ainz Ooal Gown', 'Nazarick ka undead skeletal Sorcerer King kaun hai?'),
    ('Mushoku Tensei', 'Rudeus Greyrat', 'Isekai world mein reborn hua powerful mage kaun hai?'),
    ('Seven Deadly Sins', 'Meliodas', "Dragon's Sin of Wrath aur Boar Hat tavern owner kaun hai?"),
    ('Seven Deadly Sins', 'Escanor', "Lion's Sin of Pride jo dopahar mein sabse strong ho jaata hai?"),
    ('Seven Deadly Sins', 'Ban', "Fox's Sin of Greed aur immortal bandit kaun hai?"),
    ('Fire Force', 'Shinra Kusakabe', "Devil's Footprints se tez udne wala Fire Soldier kaun hai?"),
    ('Fire Force', 'Benimaru Shinmon', 'Company 7 ka strongest Fire Force Captain kaun hai?'),
    ('Dr. Stone', 'Senku Ishigami', 'Stone world ko science se rebuild karne wala genius kaun hai?'),
    ('Assassination Classroom', 'Koro-sensei', 'Mach 20 speed wala yellow octopus teacher kaun hai?'),
    ('Assassination Classroom', 'Karma Akabane', 'Red hair wala smart aur mischievous Class 3-E student kaun hai?'),
    ('Pokemon', 'Ash Ketchum', 'Pikachu ke saath Pokemon World Champion banne wala trainer kaun hai?'),
    ('Pokemon', 'Pikachu', 'Thunderbolt chalane wala duniya ka sabse famous electric Pokemon kaun hai?'),
    ('Doraemon', 'Doraemon', '22nd century se aaya blue robotic cat jiske paas 4D pocket hai?'),
    ('Shinchan', 'Shinnosuke Nohara', 'Action Kamen fan aur sabse shaitaan 5 saal ka baccha kaun hai?'),
    ('Your Name', 'Taki Tachibana', 'Mitsuha ke saath body swap karne wala Tokyo ladka kaun hai?'),
    ('Your Name', 'Mitsuha Miyamizu', 'Itomori town ki ladki jo Taki ke saath body swap karti hai?'),
    ('A Silent Voice', 'Shoya Ishida', 'Apni bachpan ki galtiyon ki maafi maangne wala ladka kaun hai?'),
    ('Your Lie in April', 'Kaori Miyazono', 'Violin bajakar Kousei ki zindagi badalne wali ladki kaun thi?'),
    ('Jujutsu Kaisen', 'Shoko Ieiri', 'Reverse Cursed Technique se heal karne wali Jujutsu doctor kaun hai?'),
    ('Naruto', 'Kushina Uzumaki', 'Red Hot-Blooded Habanero aur Naruto ki mom kaun thi?'),
    ('Naruto', 'Kaguya Otsutsuki', 'Chakra ki origin aur Rabbit Goddess kaun thi?'),
    ('One Piece', 'Vinsmoke Reiju', 'Poison Pink ke naam se jaani jaane wali Sanji ki behan kaun hai?'),
    ('One Piece', 'Koby', 'Alvida ke ship se Marine Hero banne wala Luffy ka friend kaun hai?'),
    ('Dragon Ball', 'Vegito', 'Potara earrings se bana Goku aur Vegeta ka fusion kaun hai?'),
    ('Dragon Ball', 'Gogeta', 'Fusion Dance se bana Goku aur Vegeta ka warrior kaun hai?'),
    ('Demon Slayer', 'Kagaya Ubuyashiki', 'Demon Slayer Corps ka calm Master (Oyakata-sama) kaun tha?'),
    ('Attack on Titan', 'Ymir Fritz', '2000 saal pehle pehli Titan banne wali Founder kaun thi?'),
    ('Bleach', 'Zaraki Yachiru', 'Kenpachi ke kandhe pe baithne wali cute pink-hair lieutenant kaun thi?'),
]


def _build_questions() -> list[QuizQuestion]:
    by_anime: dict[str, list[str]] = {}
    all_names: list[str] = []
    for anime, name, _ in _RAW_CHARACTERS:
        by_anime.setdefault(anime, []).append(name)
        all_names.append(name)

    built: list[QuizQuestion] = []
    for idx, (anime, name, qtxt) in enumerate(_RAW_CHARACTERS):
        rng = random.Random(202600 + idx)
        same_pool = [n for n in by_anime.get(anime, []) if n != name]
        distractors: list[str] = []
        if len(same_pool) >= 3:
            distractors = rng.sample(same_pool, 3)
        else:
            distractors = list(same_pool)
            others = [n for n in all_names if n != name and n not in distractors]
            distractors.extend(rng.sample(others, 3 - len(distractors)))
        opts = [name, *distractors]
        rng.shuffle(opts)
        correct = opts.index(name)
        built.append(
            QuizQuestion(
                idx=idx,
                anime=anime,
                character_query=name,
                question=qtxt,
                options=(opts[0], opts[1], opts[2], opts[3]),
                correct=correct,
            )
        )
    return built


QUESTIONS: list[QuizQuestion] = _build_questions()


def pick_random_question(chat_id: int = 0) -> QuizQuestion:
    """Pick a fresh non-repeating question (avoids repeating the last 60 asked in the same chat)."""
    recent = _recent_by_chat.setdefault(chat_id, deque(maxlen=60))
    pool = [q for q in QUESTIONS if q.idx not in recent] or QUESTIONS
    chosen = random.choice(pool)
    recent.append(chosen.idx)
    return chosen


def get_question(idx: int) -> QuizQuestion | None:
    if 0 <= idx < len(QUESTIONS):
        return QUESTIONS[idx]
    return None


async def _resolve_candidate_urls(q: QuizQuestion, timeout: float = 8.0) -> list[str]:
    """Collect candidate image URLs from AniList Character, Jikan/MAL, and AniList Anime Cover."""
    key = q.character_query.lower()
    urls: list[str] = []
    cached = _image_cache.get(key)
    if cached:
        urls.append(cached)

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; OliviaBot/2.0)",
        "Accept": "application/json",
    }

    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=True) as client:
        # 1. Primary: AniList GraphQL Character search (fast, reliable, no strict rate limits)
        try:
            gql = "query ($search: String) { Character(search: $search) { image { large medium } } }"
            resp = await client.post(
                "https://graphql.anilist.co",
                json={"query": gql, "variables": {"search": q.character_query}},
            )
            if resp.status_code == 200:
                char = ((resp.json().get("data") or {}).get("Character") or {})
                img_obj = char.get("image") or {}
                for u in (img_obj.get("large"), img_obj.get("medium")):
                    if u and "default.jpg" not in u and u not in urls:
                        urls.append(u)
        except Exception as exc:
            logger.debug("AniList character fetch skipped for %s: %s", q.character_query, exc)

        # 2. Fallback: Jikan (MyAnimeList) character search
        if not urls:
            try:
                resp = await client.get(
                    "https://api.jikan.moe/v4/characters",
                    params={"q": q.character_query, "limit": 1},
                )
                if resp.status_code == 200:
                    items = resp.json().get("data") or []
                    if items:
                        imgs = items[0].get("images") or {}
                        for fmt in ("jpg", "webp"):
                            u = (imgs.get(fmt) or {}).get("image_url") or ""
                            if u and "questionmark" not in u and u not in urls:
                                urls.append(u)
            except Exception as exc:
                logger.debug("Jikan character fetch skipped for %s: %s", q.character_query, exc)

        # 3. Last-resort fallback: AniList Anime Cover Art so a visual ALWAYS appears
        if not urls and q.anime:
            try:
                gql = "query ($search: String) { Media(search: $search, type: ANIME) { coverImage { extraLarge large } } }"
                resp = await client.post(
                    "https://graphql.anilist.co",
                    json={"query": gql, "variables": {"search": q.anime}},
                )
                if resp.status_code == 200:
                    media = ((resp.json().get("data") or {}).get("Media") or {})
                    cov = media.get("coverImage") or {}
                    for u in (cov.get("extraLarge"), cov.get("large")):
                        if u and u not in urls:
                            urls.append(u)
            except Exception as exc:
                logger.debug("AniList anime cover fetch skipped for %s: %s", q.anime, exc)

    if urls:
        _image_cache[key] = urls[0]
    return urls


async def fetch_quiz_image_url(q: QuizQuestion, timeout: float = 8.0) -> str:
    """Fetch official high-res anime character photo URL (AniList primary -> Jikan -> Anime cover fallback)."""
    urls = await _resolve_candidate_urls(q, timeout=timeout)
    return urls[0] if urls else ""


async def fetch_quiz_image_bytes(q: QuizQuestion, timeout: float = 10.0) -> bytes | None:
    """Download actual image bytes for direct Telegram upload (bypasses Telegram URL hotlink/CDN blocks)."""
    key = q.character_query.lower()
    cached = _image_bytes_cache.get(key)
    if cached:
        return cached

    urls = await _resolve_candidate_urls(q, timeout=timeout)
    if not urls:
        return None

    img_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    async with httpx.AsyncClient(timeout=timeout, headers=img_headers, follow_redirects=True) as client:
        for url in urls:
            try:
                resp = await client.get(url)
                if resp.status_code == 200 and len(resp.content) > 1000:
                    ctype = (resp.headers.get("content-type") or "").lower()
                    data = resp.content
                    is_img = (
                        ctype.startswith("image/")
                        or data[:2] == b"\xff\xd8"
                        or data[:4] == b"\x89PNG"
                        or data[:4] == b"RIFF"
                    )
                    if is_img:
                        if len(_image_bytes_cache) >= 80:
                            _image_bytes_cache.clear()
                        _image_bytes_cache[key] = data
                        return data
            except Exception as exc:
                logger.debug("Quiz image download failed for %s (%s): %s", q.character_query, url, exc)
    return None
