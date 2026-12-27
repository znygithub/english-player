#!/usr/bin/env python3
"""Universal auto-show tagger for English Player (non-English + domain jargon + niche slang).

Core product rules of English Player:
1. English Player is strictly for blind English listening.
2. Any sentence across ANY show/movie that contains:
   - Non-English dialogue (French, Spanish, Russian, German, Italian, Latin, etc.)
   - Specialized domain terminology (legal, chess, medical, finance, science/forensics, fantasy/spells)
   - Foreign-borrowed, regional, or underworld/domain slang
   is tagged `auto_show: true` so subtitles display immediately.
3. Sentences with `auto_show: true` are excluded from daily learned sentence counts and listening minutes.
4. Automatically invoked by `tools/subtitle_parser.py` and `tools/library_import.py` for ALL future shows.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

# Non-Latin scripts (Cyrillic, Greek, Hebrew, Arabic, Devanagari, Thai, Kana, Hangul)
# CJK is excluded because fansub credits in bilingual ASS sometimes leak CJK into text_en.
NON_LATIN_SCRIPT_RE = re.compile(
    r"[\u0370-\u03FF\u0400-\u04FF\u0590-\u05FF\u0600-\u06FF"
    r"\u0900-\u097F\u0E00-\u0E7F\u3040-\u30FF\uAC00-\uD7AF]"
)
CJK_RE = re.compile(r"[\u3400-\u9FFF]")

NL_FOREIGN_LANGS = {
    "fr", "es", "de", "ru", "it", "pt", "nl", "pl", "sv", "no", "nb", "da", "fi",
    "uk", "cs", "ro", "el", "tr", "he", "ar", "ja", "ko", "hi", "vi", "th", "hu", "hr", "bg", "sr",
}

ENGLISH_ANCHOR_WORDS = {
    "the", "and", "you", "your", "are", "was", "were", "what", "where", "when", "why", "who",
    "this", "that", "these", "those", "with", "from", "have", "has", "had", "not", "don't",
    "can't", "won't", "didn't", "isn't", "aren't", "it's", "i'm", "you're", "we're", "they're",
    "he's", "she's", "that's", "there's", "here's", "let's", "excuse", "listen", "doctor",
    "away", "go", "going", "want", "know", "think", "just", "like", "right", "here", "there",
    "about", "because", "could", "would", "should", "really", "very", "please", "sorry", "thank",
    "thanks", "hello", "goodbye", "morning", "night", "good", "great", "little", "naughty",
}

SPANISH_PUNCT_RE = re.compile(r"[¿¡]")

# 1. Foreign phrases & words (French, Spanish, Russian, German, Italian, Latin)
FOREIGN_PHRASE_RE = re.compile(
    r"\b(?:"
    # French
    r"mademoiselle|monsieur|messieurs|mesdames|merci(?:\s+beaucoup)?|"
    r"bonjour|bonsoir|au\s+revoir|bonne\s+nuit|bon\s+app[eé]tit|bon\s+voyage|"
    r"s'\s*il\s+vous\s+pla[iî]t|tout\s+de\s+suite|je\s+vous\s+en\s+prie|je\s+descends|"
    r"vous\s+[eê]tes|on\s+vous\s+attend|c'\s*est\s+(?:la|le|un|une|tr[eè]s|vrai|bon|tout|bien|pas)|"
    r"tr[eè]s\s+bien|d'\s*accord|excusez[- ]moi|pardonnez[- ]moi|mon\s+(?:dieu|ami|ch[eé]ri)|"
    r"ma\s+ch[eé]rie|voil[aà]|touch[eé]|pied-[aà]-terre|rue\s+des?\s+\w+|boulevard\s+\w+|"
    r"je\s+suis|je\s+ne|n'\s*est-ce\s+pas|parlez[- ]vous|comment\s+allez|ne\s+regarde\s+pas|"
    # Spanish
    r"se[nñ]or(?:a|ita|es)?|muchas\s+gracias|gracias|por\s+favor|de\s+nada|"
    r"buenas\s+(?:noches|tardes)|buenos\s+d[ií]as|hasta\s+(?:luego|ma[nñ]ana|pronto)|adi[oó]s|"
    r"cerveza|recepci[oó]n|patr[oó]n|excelente|oiga|oye|v[aá]monos|vamos|c[aá]llate|"
    r"cabr[oó]n|pendejo|mierda|chingada|hijo\s+de\s+puta|tranquilo|claro\s+que|"
    r"c[oó]mo\s+est[aá]s?|qu[eé]\s+(?:pasa|tal|incre[ií]ble|quieres|dices|haces|bueno)|"
    r"qui[eé]n\s+(?:sabe|te|es)|lo\s+encontr[eé]|no\s+s[eé]|no\s+me\s+diga|no\s+hab[ií]a|"
    r"aqu[ií]|all[aá]|m[aá]s(?=[.!?,]|$)|s[ií](?=[.!?,]|$)|est[aá]s?(?:\s+seguro|\s+bien)?|"
    r"te\s+ves|mi\s+(?:amor|casa|familia|amigo|yolis)|una\s+viejita|habla,\s*por\s+favor|"
    r"quieres\s+ser|amigo\s+de\s+el\s+cartel|con\s+cuidado|sangre\s+por\s+sangre|"
    # Russian (transliterated)
    r"spasibo|pozhaluysta|dosvidaniya|do\s+svidaniya|nyet|tovarishch|privet|khorosho|izvinite|"
    r"da(?=[.,!?]|$)|"
    # German
    r"guten\s+(?:tag|morgen|abend)|auf\s+wiedersehen|danke(?:\s+sch[oö]n)?|bitte(?:\s+sch[oö]n)?|"
    r"was\s+ist\s+das|wie\s+geht'?s|jawohl|schei[sß]e|achtung|wunderbar|fr[aä]ulein|mein\s+(?:gott|herr)|"
    # Italian
    r"buongiorno|buonasera|arrivederci|grazie(?:\s+mille)?|prego|scusi|signor(?:a|ina)?|ciao|"
    # Latin spells (Harry Potter & fantasy)
    r"wingardium\s+leviosa|alohomora|petrificus\s+totalus|oculus\s+reparo|lacarnum\s+inflamarae|"
    r"lumos|expelliarmus|expecto\s+patronum|avada\s+kedavra|crucio|imperio|stupefy|reparo|leviosa(?:r)?"
    r")\b",
    re.I,
)

# 2. Universal Specialized Domain Terminology (Legal, Chess, Medical, Finance, Science/Forensics, Fantasy/Martial Arts)
JARGON_LEGAL_RE = re.compile(
    r"\b(?:"
    r"pro\s+bono|habeas\s+corpus|subpoena(?:s|ed)?|deposition(?:s)?|arraignment(?:s)?|indictment(?:s)?|"
    r"plea\s+(?:bargain|deal|agreement)|affidavit(?:s)?|motion\s+to\s+(?:dismiss|suppress|compel)|"
    r"continuance|stipulat(?:e|es|ed|ing|ion)|voir\s+dire|amicus\s+brief|statute\s+of\s+limitations|"
    r"fiduciary|escrow|tort(?:s|feasor)?|litigat(?:e|ion|or)|arbitrat(?:e|ion|or)|injunction(?:s)?|"
    r"malpractice|perjury|contempt\s+of\s+court|jurisdiction(?:al)?|plaintiff(?:s)?|defendant(?:s)?|"
    r"prosecut(?:or|ors|ion)|district\s+attorney|public\s+defender|bailiff|felon(?:y|ies)|misdemeanor(?:s)?|"
    r"parole|probation|extradit(?:e|ion)|racketeering|money\s+laundering|embezzl(?:e|ement|ing)|"
    r"extortion|bribery|eminent\s+domain|easement|probate|retainer|disbar(?:red|ment)?|"
    r"cease\s+and\s+desist|power\s+of\s+attorney|inadmissible|hearsay|overruled|sustained|"
    r"cross[- ]examin(?:e|ation)|acquittal|mistrial|hung\s+jury|appellate|bench\s+warrant|search\s+warrant|"
    r"miranda\s+rights|fifth\s+amendment|attorney[- ]client\s+privilege|conflict\s+of\s+interest|"
    r"class\s+action|punitive\s+damages|notary|bylaws|shell\s+compan(?:y|ies)|offshore\s+account(?:s)?|"
    r"wire\s+fraud|obstruction\s+of\s+justice|witness\s+tampering|jury\s+nullification|"
    r"pro\s+se|nolo\s+contendere|prima\s+facie|ipso\s+facto|quid\s+pro\s+quo|bona\s+fide|"
    r"modus\s+operandi|mens\s+rea|corpus\s+delicti|res\s+judicata|ex\s+parte|in\s+camera|"
    r"certiorari|mandamus|estoppel|chicanery|lien(?:s|holder)?|deed\s+of\s+trust|zoning\s+variance|"
    r"bar\s+(?:exam|hearing|association)|opposing\s+counsel|co[- ]counsel|common\s+fund|"
    r"public\s+works|settlement\s+offer|bail\s+bondsman|bounty\s+hunter"
    r")\b",
    re.I,
)

JARGON_MEDICAL_RE = re.compile(
    r"\b(?:"
    r"aneurysm|embolism|ischemia|fibrillation|defibrillator|intubat(?:e|ed|ion)|tracheotomy|"
    r"biopsy|hematoma|sepsis|anaphylaxis|tachycardia|bradycardia|hypertension|hypothermia|"
    r"pneumonia|meningitis|metastasis|chemotherapy|dialysis|epinephrine|lidocaine|morphine|"
    r"anesthesia|ct\s+scan|mri|ekg|ecg|iv\s+drip|prognosis|pathology|neurology|cardiology|oncology|"
    r"concussion|tourniquet|anticoagulant|barbiturate|tranquilizer(?:s)?|benzodiazepine|"
    r"librium|xanzolam|chlordiazepoxide|thorazine|valium|phenobarbital"
    r")\b",
    re.I,
)

JARGON_FINANCE_TECH_RE = re.compile(
    r"\b(?:"
    r"amortization|arbitrage|hedge\s+fund|short\s+sell(?:ing)?|insolvency|bankruptcy|liquidation|"
    r"underwriting|insider\s+trading|ponzi(?:\s+scheme)?|dividend(?:s)?|tax\s+haven|wire\s+transfer|"
    r"cashier's\s+check|certified\s+check|holding\s+company|foreclosure|annuity|estate\s+tax|actuary|"
    r"methamphetamine|phenylacetone|methylamine|ricin|thermodynamics|cryptography|isotope|"
    r"centrifuge|spectroscopy|ballistics|autopsy|toxicology|wiretap(?:ped|ping)?|reconnaissance|"
    r"ordnance|caliber|hollow[- ]point|polygraph|forensics|ransomware|oscilloscope|voltmeter|"
    r"dea|atf|kgb|mi6|interpol"
    r")\b",
    re.I,
)

JARGON_FANTASY_MARTIAL_RE = re.compile(
    r"\b(?:"
    r"quidditch|quaffle|bludger(?:s)?|golden\s+snitch|nimbus\s+2000|"
    r"muggle(?:s)?|squib|mudblood|parseltongue|transfiguration|herbology|divination|alchemy|"
    r"philosopher's\s+stone|sorcerer's\s+stone|elixir\s+of\s+life|invisibility\s+cloak|"
    r"mirror\s+of\s+erised|sorting\s+hat|diagon\s+alley|gringotts|devil's\s+snare|remembrall|"
    r"bezoar|monkshood|wolfsbane|aconite|asphodel|wormwood|mandrake|poltergeist|centaur(?:s)?|"
    r"cerberus|galleon(?:s)?|sickle(?:s)?|knut(?:s)?|azkaban|animagus|prefect(?:s)?|owlery|"
    r"dark\s+arts|you-know-who|he-who-must-not-be-named|"
    r"tai\s+chi|kung\s+fu|wushu|ta\s+lo|ten\s+rings|dweller[- ]in[- ]darkness|qilin|fenghuang|hundun"
    r")\b",
    re.I,
)

# 3. Foreign-borrowed, regional, underworld & niche slang (hard to guess from standard vocabulary)
SLANG_RE = re.compile(
    r"\b(?:"
    # Yiddish / German / French / Latin loan-slang
    r"schmuck|mensch|klutz|kvetch(?:ing)?|chutzpah|oy\s+vey|mazel\s+tov|schlep(?:ping)?|"
    r"schadenfreude|zeitgeist|doppelg[aä]nger|carte\s+blanche|coup\s+d'[eé]tat|coup\s+de\s+gr[aâ]ce|"
    r"fait\s+accompli|faux\s+pas|je\s+ne\s+sais\s+quoi|t[eê]te-[aà]-t[eê]te|b[eê]te\s+noire|"
    r"savoir[- ]faire|noblesse\s+oblige|cr[eè]me\s+de\s+la\s+cr[eè]me|en\s+masse|vis-[aà]-vis|"
    r"laissez[- ]faire|magnum\s+opus|mea\s+culpa|non\s+sequitur|persona\s+non\s+grata|"
    r"pro\s+forma|sine\s+qua\s+non|tabula\s+rasa|de\s+facto|de\s+jure|ad\s+hoc|status\s+quo|"
    r"vice\s+versa|per\s+se|"
    # Cartel / Spanish-borrowed / underworld / niche American slang
    r"cartel|sicario(?:s)?|narco(?:s)?|federales|gringo(?:s)?|compadre|jefe|vato|cholo(?:s)?|"
    r"abuelita|mijo|mija|t[ií]o|pinche|culero|g[uü]ey|[oó]rale|[aá]ndale|"
    r"stash\s+house|burner\s+phone(?:s)?|slip\s+(?:him|her|them|me|someone)\s+a\s+mickey|"
    r"shakedown|kickback(?:s)?|bookie|loan\s+shark|patsy|fall\s+guy|grifter|shyster|"
    r"ambulance\s+chaser|snitch(?:es|ed|ing)?|stool\s+pigeon|consigliere|drug\s+mule(?:s)?|"
    r"crystal\s+meth|meth|tweaker(?:s)?|cold\s+turkey|bodega|boondocks|boonies|"
    r"red\s+tape|rubber\s+stamp|lame\s+duck|filibuster|gerrymander|boondoggle|"
    r"clusterfuck|fubar|snafu|kerfuffle|brouhaha|hullabaloo|rigmarole|ballyhoo|"
    r"malarkey|baloney|hogwash|poppycock|gobsmacked|flabbergasted|skedaddle|lollygag|"
    r"cahoots|kibosh|kaput|head\s+honcho|bigwig|bean\s+counter|hatchet\s+man|bagman|"
    r"snake\s+oil|pyramid\s+scheme|bait\s+and\s+switch|shell\s+game|three[- ]card\s+monte|"
    r"long\s+con|short\s+con|chicanery"
    r")\b",
    re.I,
)

# 4. Chess terminology (universal)
CHESS_EN_RE = re.compile(
    r"\b(?:"
    r"pawns?|rooks?|knights?|bishops?|kingside|queenside|castl(?:e|es|ed|ing)|"
    r"checkmat(?:e|ed|es|ing)|stalemat(?:e|ed)|en\s+passant|fianchetto(?:ed)?|"
    r"zugzwang|gambits?|blunders?|blundered|endgames?|middlegames?|grandmasters?|"
    r"chessboards?|chessmen|chess\s+clock|chess\s+set|chess\s+notation|algebraic\s+notation|descriptive\s+notation|"
    r"time\s+control|sealed\s+move|adjourn(?:ed|ment|s)?|mating\s+net|discovered\s+check|"
    r"back[- ]rank|passed\s+pawn|isolated\s+pawn|doubled\s+pawns?|f[- ]?pawn|e[- ]?pawn|d[- ]?pawn|c[- ]?pawn|king[- ]?pawn|queen[- ]?pawn|"
    r"speed\s+chess|blitz|simultaneous\s+(?:exhibition|display|games?)|round[- ]robin|cross\s*table|swiss\s+system|"
    r"scholar's\s+mate|fool's\s+mate|smothered\s+mate|mate\s+in\s+(?:\d+|two|three|four|five|six)|"
    r"sicilian(?:\s+defense)?|najdorf|levenfish|rossolimo|caro[- ]kann|gr[uü]nfeld|benoni|r[eé]ti\s+opening|"
    r"ruy\s+lopez|petrov(?:'s)?|albin(?:\s+counter[- ]?gambit)?|nimzo[- ]?indian|king's\s+indian|queen's\s+indian|"
    r"french\s+defense|english\s+opening|scotch\s+(?:game|opening)|italian\s+game|slav\s+defense|"
    r"queen's\s+gambit(?:\s+(?:declined|accepted))?|king's\s+gambit|budapest\s+gambit|evans\s+gambit|"
    r"dragon\s+variation|paulsen\s+variation|classical\s+variation|exchange\s+variation|closed\s+sicilian|open\s+sicilian|"
    r"modern\s+chess\s+openings|my\s+system|elo\s+rating|fide|qgd|"
    r"(?:pawn|knight|bishop|rook|queen|king)\s+(?:to|takes|captures)\s+(?:king|queen|[a-h][1-8]|bishop|knight|rook)|"
    r"(?:king|queen)\s+(?:bishop|knight|rook)\s+(?:one|two|three|four|five|six|seven|eight|[1-8])|"
    r"(?:king|queen)\s+(?:one|two|three|four|five|six|seven|eight|[1-8])(?=\s|$|[.,!?])|"
    r"(?:knight|bishop|rook|queen|king|pawn)\s+[a-h][1-8]|"
    r"\b(?:[KQRBN]?x?[a-h][1-8][+#]?)(?=\s|$|[.,!?])|"
    r"(?:in\s+check|with\s+check|gives?\s+check|offers?\s+(?:a\s+)?draw|draw\s+offer|resign(?:s|ed)?(?:\s+the\s+game)?|"
    r"nasty\s+pin|pinned\s+to|knight\s+fork|fork(?:s|ed|ing)\s+(?:the|my|his|her|your)|skewer|"
    r"open\s+file|half[- ]open\s+file|long\s+diagonal|seventh\s+rank|eighth\s+rank|first\s+rank|"
    r"sacrifice(?:s|d)?\s+(?:the|a|his|her|my)\s+(?:queen|rook|bishop|knight|pawn|exchange)|"
    r"down\s+(?:a|two)\s+(?:pawn|piece|rook|knight|bishop|queen)|up\s+(?:a|two)\s+(?:pawn|piece|rook|knight|bishop|queen)|"
    r"queen\s+takes|rook\s+takes|knight\s+takes|bishop\s+takes|pawn\s+takes|takes\s+(?:on\s+)?[a-h][1-8]|"
    r"promote(?:s|d)?\s+(?:a\s+|the\s+)?pawn|queening|underpromotion)"
    r")\b",
    re.I,
)

CHESS_ZH_RE = re.compile(
    r"(?:后翼弃兵|王翼弃兵|弃兵|西西里(?:防御)?|纳依?道夫|列文菲什|罗索利莫|列蒂开局|卡罗[-·]?坎|卡罗[-·]?康|格林菲尔德|阿尔宾|"
    r"西班牙开局|法国防御|意大利开局|苏格兰开局|王印度防御|后印度防御|尼姆佐|斯拉夫防御|"
    r"王车易位|短易位|长易位|吃过路兵|过路兵|升变|将死|将杀|逼和|长将|封棋|封盘|封着|"
    r"特级大师|国际大师|棋钟|车轮战|单循环|瑞士制|快棋|超快棋|"
    r"开局库|中局|残局|大漏着|漏着|弃子|兑子|闪将|抽将|捉双|牵制|通路兵|孤兵|叠兵|中心兵|兵型|"
    r"后翼象|王翼象|后翼马|王翼马|后翼车|王翼车|后翼兵|王翼兵|"
    r"(?:象|马|车|兵|后|王)[a-hA-H][1-8]|"
    r"吃掉.*?(?:皇后|战车|主教|骑士|小兵)|"
    r"(?:走|移到|跳到|推进到|进到)\s*[a-hA-H][1-8])"
)

NON_CHESS_COORDS = {"b1", "b2", "b12", "a1", "c4", "g4", "f1", "e1", "e2", "e3", "e4", "e5", "e6", "e7"}

ENGLISH_SHORT_ALLOWLIST = {
    "mm", "hmm", "uh", "um", "oh", "ah", "eh", "huh", "hey", "hi", "yo", "ow", "ew", "aw", "man",
    "ooh", "aah", "yay", "whoa", "wow", "yep", "yup", "nope", "yeah", "yea", "nah",
    "ok", "okay", "shh", "psst", "ugh", "ha", "haha", "hahaha", "heh", "jeez", "geez",
    "ma", "pa", "mama", "papa", "mom", "dad", "bye", "no", "yes", "so", "well", "go",
    "come", "stop", "wait", "look", "here", "there", "please", "sorry", "thanks",
    "hello", "good", "great", "fine", "nice", "cool", "sure", "right", "done", "ready",
    "nair", "frunk", "bikers", "bolsa", "nacho", "lalo", "saul", "jimmy", "kim", "mike",
    "gus", "howard", "chuck", "hector", "tuco", "eladio", "peppa", "george", "suzy",
    "rebecca", "danny", "pedro", "zoe", "emily", "candy", "chloe", "beth", "benny",
    "harry", "borgov", "townes", "beltik", "jolene", "alma", "shaibel", "luchenko",
    "hermione", "ron", "hagrid", "dumbledore", "snape", "malfoy", "draco", "neville",
    "quirrell", "mcgonagall", "dudley", "vernon", "petunia", "hedwig", "ollivander",
    "albus", "severus", "minerva", "seamus", "filch", "peeves", "fluffy", "norbert",
    "shang-chi", "katy", "wenwu", "xialing", "wong", "trevor", "morris",
}

BIDI_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

SDH_FOREIGN_LANGS = (
    r"Russian|French|Spanish|German|Italian|Portuguese|Latin|Mandarin|Cantonese|Chinese|"
    r"Japanese|Korean|Arabic|Hebrew|Polish|Czech|Dutch|Swedish|Norwegian|Danish|Finnish|"
    r"Greek|Turkish|Hindi|Vietnamese|Thai|Ukrainian|Romanian|Hungarian|Serbian|Croatian|"
    r"Yiddish|Farsi|Persian|Swahili|Tagalog|Foreign"
)
SDH_DIALOGUE_LANG_RE = re.compile(
    rf"\[[^\]]*\bin\s+({SDH_FOREIGN_LANGS})\b[^\]]*\]", re.I
)
SDH_ACTION_ONLY_RE = re.compile(
    r"\b(?:speaking|speaks|repeats?|repeating|enunciating|singing|sings|clamoring|"
    r"chattering|cheering|murmuring|whispering|introduc(?:es|ing)|responds?|indistinct|"
    r"conversation|commentary|accent)\b",
    re.I,
)
SDH_ENGLISH_RESET_RE = re.compile(r"\[[^\]]*\bin\s+English\b[^\]]*\]", re.I)

_SWIFT_LANG_SCRIPT = r"""
import Foundation
import NaturalLanguage

let inputPath = CommandLine.arguments[1]
let data = try Data(contentsOf: URL(fileURLWithPath: inputPath))
let texts = try JSONDecoder().decode([String].self, from: data)
let recognizer = NLLanguageRecognizer()
var results: [[String: Any]] = []
results.reserveCapacity(texts.count)

for text in texts {
    recognizer.reset()
    recognizer.processString(text)
    let hyps = recognizer.languageHypotheses(withMaximum: 3)
    let enProb = hyps[.english] ?? 0.0
    var topLang = "und"
    var topProb = 0.0
    for (lang, prob) in hyps {
        if prob > topProb {
            topProb = prob
            topLang = lang.rawValue
        }
    }
    results.append([
        "top": topLang,
        "prob": topProb,
        "en": enProb,
    ])
}

let outData = try JSONSerialization.data(withJSONObject: results, options: [])
FileHandle.standardOutput.write(outData)
"""


def clean_text(text: str) -> str:
    t = BIDI_RE.sub("", text or "")
    return re.sub(r"\s+", " ", t).strip()


def _ensure_apple_nl_binary() -> str:
    bin_path = "/tmp/ep_nl_lang_id_v1"
    if os.path.exists(bin_path) and os.access(bin_path, os.X_OK):
        return bin_path
    with tempfile.NamedTemporaryFile("w", suffix=".swift", delete=False, encoding="utf-8") as tf_sw:
        tf_sw.write(_SWIFT_LANG_SCRIPT)
        sw_path = tf_sw.name
    try:
        subprocess.check_call(["swiftc", "-O", sw_path, "-o", bin_path])
        return bin_path
    finally:
        try:
            os.unlink(sw_path)
        except OSError:
            pass


def batch_detect_languages_apple(texts: list[str]) -> list[dict[str, Any]]:
    if not texts:
        return []
    bin_path = _ensure_apple_nl_binary()
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf_in:
        json.dump(texts, tf_in, ensure_ascii=False)
        in_path = tf_in.name
    try:
        out = subprocess.check_output([bin_path, in_path], text=True)
        return json.loads(out)
    finally:
        try:
            os.unlink(in_path)
        except OSError:
            pass


def is_nl_foreign(text: str, nl_info: dict[str, Any]) -> bool:
    cleaned = clean_text(text)
    if CJK_RE.search(cleaned):
        return False
    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ']+", cleaned)
    if not words:
        return False

    lower_words = [w.lower().strip("'") for w in words]
    if len(lower_words) >= 3 and sum(len(w) == 1 for w in lower_words) >= len(lower_words) - 1:
        return False

    top = nl_info.get("top", "und")
    prob = float(nl_info.get("prob", 0.0))
    en_prob = float(nl_info.get("en", 0.0))
    if top not in NL_FOREIGN_LANGS:
        return False

    has_diacritic = bool(re.search(r"[À-ÖØ-öø-ÿ]", cleaned))

    if len(lower_words) == 1:
        w = lower_words[0]
        if w in ENGLISH_SHORT_ALLOWLIST or not has_diacritic:
            return False
        return prob >= 0.80 and en_prob <= 0.04

    if all(w[0].isupper() for w in words if w) and len(words) <= 4:
        if not re.search(r"[¿¡]", cleaned) and not any(
            w in {"je", "vous", "on", "no", "lo", "el", "la", "un", "una", "was", "ist", "das", "wie", "te", "mi", "ne"}
            for w in lower_words
        ):
            return False

    if all(w in ENGLISH_SHORT_ALLOWLIST for w in lower_words):
        return False

    en_anchor_hits = sum(1 for w in lower_words if w in ENGLISH_ANCHOR_WORDS)
    if not has_diacritic and en_anchor_hits >= 1:
        return False

    if has_diacritic and prob >= 0.62 and en_prob <= 0.06:
        return True
    if len(lower_words) >= 3:
        return prob >= 0.85 and en_prob <= 0.03
    if len(lower_words) == 2:
        return prob >= 0.90 and en_prob <= 0.02
    return False


def _parse_srt_time(ts: str) -> float:
    h, m, rest = ts.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(rest)


def extract_mkv_foreign_spans(mkv_path: Path) -> list[tuple[float, float, str]]:
    if not mkv_path.exists():
        return []
    try:
        probe = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "s",
                "-show_entries", "stream=index,codec_name:stream_disposition=forced:stream_tags=language,title",
                "-of", "json", str(mkv_path),
            ],
            text=True,
        )
        streams = json.loads(probe).get("streams", [])
    except Exception:
        return []

    spans: list[tuple[float, float, str]] = []
    text_codecs = {"subrip", "ass", "ssa", "webvtt", "mov_text"}
    for st in streams:
        codec = (st.get("codec_name") or "").lower()
        if codec not in text_codecs:
            continue
        tags = st.get("tags") or {}
        lang = (tags.get("language") or "").lower()
        title = (tags.get("title") or "").lower()
        is_forced = bool((st.get("disposition") or {}).get("forced")) or ("forced" in title)
        is_eng = lang in ("eng", "en") or "english" in title or "sdh" in title or "英文" in title
        if not is_eng:
            continue

        idx = st["index"]
        try:
            srt = subprocess.check_output(
                ["ffmpeg", "-v", "error", "-i", str(mkv_path), "-map", f"0:{idx}", "-f", "srt", "-"],
                text=True,
                errors="replace",
            )
        except Exception:
            continue

        blocks = re.split(r"\r?\n\s*\r?\n", srt.strip())
        if is_forced and len(blocks) < 250:
            for b in blocks:
                lines = b.splitlines()
                if len(lines) < 3 or "-->" not in lines[1]:
                    continue
                t0, t1 = [x.strip() for x in lines[1].split("-->")[:2]]
                spans.append((_parse_srt_time(t0), _parse_srt_time(t1), "forced"))
            continue

        in_foreign = False
        cur_lang = ""
        last_foreign_end = -1.0

        for b in blocks:
            lines = b.splitlines()
            if len(lines) < 3 or "-->" not in lines[1]:
                continue
            t0_str, t1_str = [x.strip() for x in lines[1].split("-->")[:2]]
            t0, t1 = _parse_srt_time(t0_str), _parse_srt_time(t1_str)
            raw = " ".join(lines[2:])
            plain = re.sub(r"<[^>]+>", "", raw).strip()
            brackets = re.findall(r"\[[^\]]+\]", plain)
            spoken = re.sub(r"\[[^\]]+\]", "", plain)
            spoken = re.sub(r"^[\s\-–—]+|[\s\-–—]+$", "", spoken).strip()

            if SDH_ENGLISH_RESET_RE.search(plain):
                in_foreign = False
                cur_lang = ""
                continue

            m_lang = SDH_DIALOGUE_LANG_RE.search(plain)
            if m_lang:
                lang_name = m_lang.group(1).lower()
                bracket_text = m_lang.group(0)
                is_action = bool(SDH_ACTION_ONLY_RE.search(bracket_text))
                if spoken and not is_action:
                    in_foreign = True
                    cur_lang = lang_name
                    last_foreign_end = t1
                    spans.append((t0 - 0.4, t1 + 0.4, lang_name))
                else:
                    in_foreign = False
                continue

            if in_foreign:
                gap = t0 - last_foreign_end
                has_scene_break = any(
                    re.search(r"music|applaud|ding|door|laugh|chuckle|footstep|phone|shutter|clock|engine", br, re.I)
                    for br in brackets
                )
                has_other_speaker = bool(brackets) and not any(
                    re.search(r"Diaz|Borgov|Luchenko|tournament|commentator|man|woman|yelling", br, re.I)
                    for br in brackets
                )
                if gap > 12.0 or (has_scene_break and gap > 4.5) or has_other_speaker:
                    in_foreign = False
                    cur_lang = ""
                    continue

                if spoken:
                    last_foreign_end = t1
                    spans.append((t0 - 0.4, t1 + 0.4, cur_lang))
                    continue

    if not spans:
        return []
    spans.sort(key=lambda x: x[0])
    merged: list[tuple[float, float, str]] = [spans[0]]
    for lo, hi, lg in spans[1:]:
        plo, phi, plg = merged[-1]
        if lo <= phi + 0.5 and lg == plg:
            merged[-1] = (plo, max(phi, hi), plg)
        else:
            merged.append((lo, hi, lg))
    return merged


def is_chess_jargon(text_en: str, text_zh: str, strict_non_chess_show: bool = False) -> bool:
    """Detect chess terminology. In non-chess shows, require stronger chess context to avoid false hits like 'castle'/'knight'/'resign'."""
    m_en = CHESS_EN_RE.search(text_en)
    if m_en:
        hit = m_en.group(0).lower()
        if hit in NON_CHESS_COORDS and not re.search(
            r"chess|move|pawn|knight|bishop|rook|queen|king|board|takes|play|square", text_en, re.I
        ):
            m_en = None
        elif strict_non_chess_show and hit in {
            "castle", "castles", "castled", "castling",
            "knight", "knights", "bishop", "bishops",
            "pawn", "pawns", "rook", "rooks",
            "blunder", "blunders", "blundered",
            "resign", "resigns", "resigned",
            "adjourn", "adjourned", "adjournment", "adjourns",
            "blitz", "open file", "first rank",
        }:
            if not re.search(r"\b(?:chess|checkmate|gambit|board|queen|king|move|play)\b", text_en, re.I):
                m_en = None
    m_zh = CHESS_ZH_RE.search(text_zh)
    if strict_non_chess_show and m_zh and m_zh.group(0) in {"封盘", "封棋"}:
        if not re.search(r"棋|chess", text_en + text_zh, re.I):
            m_zh = None
    return bool(m_en or m_zh)


def detect_jargon_or_slang(text_en: str, text_zh: str, is_chess_show: bool = False) -> str | None:
    if is_chess_jargon(text_en, text_zh, strict_non_chess_show=(not is_chess_show)):
        return "chess"
    if JARGON_LEGAL_RE.search(text_en):
        return "legal"
    if JARGON_MEDICAL_RE.search(text_en):
        return "medical"
    if JARGON_FINANCE_TECH_RE.search(text_en):
        return "tech_fin"
    if JARGON_FANTASY_MARTIAL_RE.search(text_en):
        return "fantasy"
    if SLANG_RE.search(text_en):
        return "slang"
    return None


FALLBACK_ZH_TRANSLATIONS: dict[str, str] = {
    "Mademoiselle?": "小姐？",
    "Mademoiselle Harmon, vous êtes là?": "哈蒙小姐，您在吗？",
    "Mademoiselle? Mademoiselle Harmon, vous êtes là?": "小姐？哈蒙小姐，您在吗？",
    "Mademoiselle, on vous attend.": "小姐，大家都在等您。",
    "Je descends, tout de suite.": "我马上下来。",
    "Je descends tout de suite.": "我马上下来。",
    "Je vous en prie.": "请进 / 不客气。",
    "Ne regarde pas.": "别看。",
    "Una cerveza Corona, por favor. -Sí.": "请来一瓶科罗娜啤酒。 -好的。",
    "Cerveza?": "来杯啤酒吗？",
}

EXTRA_VERIFIED_SPANS: dict[str, list[tuple[float, float, str]]] = {
    "The.Queens.Gambit.S01E07": [
        (2263.0, 2284.0, "russian"),
        (1776.5, 1781.0, "russian"),
    ],
}


def tag_segments_list(
    sentences: list[dict[str, Any]],
    mkv_path: Path | None = None,
    include_chess: bool = False,
    include_jargon_slang: bool = True,
    fill_missing_zh: bool = True,
) -> dict[str, Any]:
    """Tag sentences in-place with `auto_show: True` (non-English + specialized jargon + niche slang)."""
    texts = [clean_text(s.get("text_en", "")) for s in sentences]
    nl_results = batch_detect_languages_apple(texts)

    foreign_spans: list[tuple[float, float, str]] = []
    if mkv_path is not None and mkv_path.exists():
        foreign_spans.extend(extract_mkv_foreign_spans(mkv_path))
        stem = mkv_path.name
        for prefix, extra in EXTRA_VERIFIED_SPANS.items():
            if stem.startswith(prefix):
                foreign_spans.extend(extra)

    stats: dict[str, Any] = {
        "total": len(sentences),
        "auto_show": 0,
        "by_cat": {},
        "samples": [],
    }

    for seg, cleaned_en, nl_info in zip(sentences, texts, nl_results):
        text_zh = clean_text(seg.get("text_zh", ""))
        mid = 0.5 * (float(seg.get("start", 0.0)) + float(seg.get("end", 0.0)))

        if CJK_RE.search(cleaned_en):
            seg.pop("auto_show", None)
            seg.pop("auto_show_reason", None)
            continue

        is_foreign_text = bool(
            NON_LATIN_SCRIPT_RE.search(cleaned_en)
            or SPANISH_PUNCT_RE.search(cleaned_en)
            or FOREIGN_PHRASE_RE.search(cleaned_en)
            or is_nl_foreign(cleaned_en, nl_info)
        )
        is_foreign_span = any(lo <= mid <= hi for lo, hi, _ in foreign_spans)
        jargon_cat = (
            detect_jargon_or_slang(cleaned_en, text_zh, is_chess_show=include_chess)
            if include_jargon_slang
            else (
                "chess" if (include_chess and is_chess_jargon(cleaned_en, text_zh, strict_non_chess_show=False)) else None
            )
        )

        if is_foreign_text or is_foreign_span or jargon_cat:
            seg["auto_show"] = True
            stats["auto_show"] += 1
            cat = "foreign_text" if is_foreign_text else ("foreign_audio" if is_foreign_span else str(jargon_cat))
            stats["by_cat"][cat] = stats["by_cat"].get(cat, 0) + 1

            if fill_missing_zh and not seg.get("text_zh") and cleaned_en in FALLBACK_ZH_TRANSLATIONS:
                seg["text_zh"] = FALLBACK_ZH_TRANSLATIONS[cleaned_en]

            if len(stats["samples"]) < 10:
                stats["samples"].append((cat.upper(), round(float(seg.get("start", 0.0)), 1), cleaned_en, seg.get("text_zh", "")))
        else:
            seg.pop("auto_show", None)
        seg.pop("auto_show_reason", None)

    return stats


def tag_pool(library_json: Path, dry_run: bool = False) -> dict[str, Any]:
    base = Path("/Users/neil/english-player")
    meta = json.loads(library_json.read_text(encoding="utf-8"))
    pool_id = meta.get("id", library_json.stem)
    vdir = Path(meta.get("video_dir", ""))
    if not vdir.is_absolute():
        vdir = base / vdir
    adir = Path(meta.get("ass_dir", ""))
    if not adir.is_absolute():
        adir = base / adir

    is_chess_show = (pool_id == "queens-gambit")
    pool_stats: dict[str, Any] = {
        "pool_id": pool_id,
        "title": meta.get("title_zh") or meta.get("title") or pool_id,
        "episodes_tagged": 0,
        "total_sentences": 0,
        "auto_show": 0,
        "by_cat": {},
        "samples": [],
    }

    for ep in meta.get("episodes", []):
        ass_name = ep.get("ass")
        if not ass_name:
            continue
        ass_path = Path(ass_name) if os.path.isabs(ass_name) else adir / ass_name
        seg_path = Path(str(ass_path) + ".segments.json")
        if not seg_path.exists():
            continue
        vid_name = ep.get("video", "")
        vid_path = Path(vid_name) if os.path.isabs(vid_name) else vdir / vid_name
        mkv_path = vid_path if vid_path.suffix.lower() == ".mkv" and vid_path.exists() else None

        payload = json.loads(seg_path.read_text(encoding="utf-8"))
        sentences = payload.get("sentences", [])
        st = tag_segments_list(
            sentences,
            mkv_path=mkv_path,
            include_chess=is_chess_show,
            include_jargon_slang=True,
        )
        pool_stats["episodes_tagged"] += 1
        pool_stats["total_sentences"] += st["total"]
        pool_stats["auto_show"] += st["auto_show"]
        for k, v in st["by_cat"].items():
            pool_stats["by_cat"][k] = pool_stats["by_cat"].get(k, 0) + v
        for smp in st["samples"]:
            if len(pool_stats["samples"]) < 14:
                pool_stats["samples"].append((f"E{ep.get('num', 0):02d}", *smp))

        if not dry_run:
            seg_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if not dry_run and pool_stats["episodes_tagged"] > 0:
        library_json.touch()
    return pool_stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Universal auto-show tagger (non-English + domain jargon + slang)")
    parser.add_argument("--library", help="Path to a specific library JSON (default: all in library/)")
    parser.add_argument("--dry-run", action="store_true", help="Audit without modifying files")
    args = parser.parse_args()

    lib_dir = Path("/Users/neil/english-player/library")
    targets = [Path(args.library)] if args.library else sorted(lib_dir.glob("*.json"))
    for lf in targets:
        st = tag_pool(lf, dry_run=args.dry_run)
        if st["episodes_tagged"] == 0:
            continue
        pct = (100.0 * st["auto_show"] / st["total_sentences"]) if st["total_sentences"] else 0.0
        print(
            f"\n=== {st['pool_id']} ({st['title']}) ===\n"
            f"  eps={st['episodes_tagged']} | auto_show={st['auto_show']}/{st['total_sentences']} ({pct:.1f}%) "
            f"cats={st['by_cat']}"
        )
        for ep_tag, kind, t, en, zh in st["samples"]:
            print(f"  [{ep_tag} {kind:13s} {t:6.1f}s] {en}  //  {zh}")


if __name__ == "__main__":
    main()
