"""Classify one caller reply, and detect the language of the reply.

No audio, no Pipecat, no LLM. Matching is whole words and phrases with
punctuation removed. Devanagari is kept, so Hindi transcripts work.

Hard exits (DND, VOICEMAIL, WRONG_PERSON, NOT_INTERESTED, NO) stay rule-only
and keep precedence. Soft labels never hang up by themselves.
"""

import re

_PUNCT = re.compile(r"[^\w\s\u0900-\u097F]")
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")

# hi/hey/namaste advance the spine. Bare "hello" is HEAR_CHECK (exact list below).
# haanji is YES_WEAK, not a greeting.
GREETINGS = {
    "hi", "hey", "hello there", "hi there", "hey there",
    "namaste", "नमस्ते",
}
# Exact short utterances only (norm equals one of these).
HEAR_CHECK_EXACT = frozenset(
    {
        "hello",
        "hello hello",
        "हलो",
        "हेलो",
        "can you hear me",
        "are you there",
        "still there",
        "sun rahe ho",
        "awaaz aa rahi hai",
    }
)

_NO_PROBLEM = ("no problem", "no worries", "not a problem", "koi baat nahi")

VOICEMAIL = (
    "leave a message", "leave your message", "after the tone", "at the tone",
    "press 1", "press one", "not available", "voicemail", "voice mail", "mailbox",
    "message chhod", "beep ke baad", "sandesh chhod", "संदेश छोड़", "बीप के बाद",
)
DND = (
    "dont call", "do not call", "stop calling", "remove my number", "take me off",
    "dobara call mat", "call mat karo", "call mat karna", "mat karo call",
    "number hata do",
    "फोन मत करो", "कॉल मत करो", "नंबर हटा दो", "दोबारा कॉल मत",
)
OBJECT = (
    "dont like", "do not like", "not like this", "not like it", "not comfortable",
    "how dare", "पसंद नहीं",
)
# Brief pause on the line — not "call me later" (that stays BUSY).
HOLD = (
    "wait", "wait wait", "wait a second", "wait a sec", "wait one second",
    "just a second", "just a sec", "just wait", "just wait a second",
    "hold on", "hold on a second", "hold please", "hang on", "hang on a second",
    "one second", "one moment", "one sec", "give me a second", "give me a moment",
    "give me one second", "sekund", "ek second", "ek sec", "thoda wait",
    "wait karo", "ruko", "rukna", "ruk jao", "ek minute", "one minute",
    "रुको", "एक सेकंड",
)
BUSY = (
    "busy", "in a meeting", "driving", "not a good time", "bad time",
    "call later", "call me later", "call back", "call me back",
    "baad mein call", "baad me call", "busy hoon", "meeting mein hoon",
    "abhi time nahi", "thodi der baad", "abhi busy", "thoda busy",
    "baad mein baat", "baad me baat", "call karna baad mein",
    "बिज़ी", "व्यस्त", "अभी नहीं", "बाद में", "थोड़ी देर बाद",
)
# Explicit wrong-number only. "not the right person" is NOT_DECISION_MAKER.
WRONG_PERSON = (
    "wrong number", "no such person", "nobody here by that name", "no one by that name",
    "no one here by that name", "galat number", "wrong number hai", "number galat hai",
    "गलत नंबर",
)
NOT_INTERESTED = (
    "not interested", "no need", "we are fine", "were fine",
    "zaroorat nahi", "interested nahi", "dilchaspi nahi", "दिलचस्पी नहीं", "रुचि नहीं",
)
NO = (
    "no", "nope", "nah", "no thanks", "no thank you", "not really", "bye", "goodbye",
    "good bye", "bye bye",
    "nahi", "nahin", "nahi chahiye", "rehne do", "नहीं", "नहीं चाहिए",
)
SEND_INFO = (
    "send me details", "send details", "send me the details", "send me info",
    "send info", "email me", "mail me", "send an email", "send me an email",
    "whatsapp me",
    "send brochure", "send me a brochure", "details bhej do", "details bhejo",
    "mail kar do", "mail karo", "whatsapp kar do", "brochure bhej do", "bhej do",
    "whatsapp pe bhejo", "email pe bhejo", "message bhej do", "info bhej do",
    "details bhej dena", "mail pe bhejna", "send the details", "email the details",
    "डिटेल्स भेज दो", "व्हाट्सएप भेज दो",
)
NUMBER_SOURCE = (
    "where did you get my number", "where did you get this number",
    "where did you get", "how did you get my number", "how did you get this number",
    "how do you have my number", "how do you have this number",
    "who gave you my number", "mera number kahan se mila", "number kahan se mila",
    "number kisne diya", "mera number kaise mila", "number kaise mila", "kahan se mila",
    "number kahan se aaya", "number kahan se aaya hai",
)
# Soft: not a hard wrong-number hangup.
NOT_DECISION_MAKER = (
    "not the right person", "im not the right person", "i am not the right person",
    "i m not the right person", "wrong person", "not decision maker",
    "i dont handle this", "i do not handle this", "talk to someone else",
    "speak to my manager", "main sahi person nahi", "main decision nahi leta",
    "decision maker nahi", "kisi aur se baat karo", "main nahi hoon jo",
    "ye mere area ka nahi", "i am not the one", "not my department",
)
PRICE = (
    "how much", "cost", "costs", "pricing", "price", "prices", "charges", "charge",
    "rate", "rates", "budget", "kitna", "kitna lagega", "kitne ka", "price kya hai",
    "paisa", "कितना", "कितने",
)
TECH = (
    "technology", "technologies", "tech stack", "which ai model", "which model",
    "kaunsi technology", "kaunsi tech", "kis par bana hai", "kis technology",
    "kya technology",
)
INDUSTRY_FIT = (
    "does it work for", "will it work for", "for my industry", "for my business",
    "for restaurants", "for real estate", "mere industry", "hamare business ke liye",
    "kya ye mere business", "industry ke liye",
)
# Broader hear phrases matched with _has after substantive labels.
HEAR_CHECK = (
    "can you hear me", "are you there", "are you still there",
    "still there", "can you hear me now",
    "sun rahe ho", "awaaz aa rahi hai",
    "sunai de raha", "sunai de rahi", "sun pa rahe", "sun pa rahi",
    "क्या आप सुन रहे हैं",
)
# IS_AI: asking if the speaker is AI/bot (maps to is_this_ai clip).
IS_AI = (
    "are you a robot", "are you ai", "are you an ai", "is this ai", "is this an ai",
    "is it ai", "are you on ai", "are you all ai", "is it an ai",
    "am i talking to a bot", "am i talking to a robot", "am i talking to ai",
    "is this a recording", "is this recorded", "are you real", "human or ai",
    "bot ho", "robot ho", "ai ho", "ye recording hai", "ye ai hai", "kya ye ai hai",
    "aap ai ho", "kya aap ai ho", "kya ye bot hai", "is this a robot",
    "क्या आप रोबोट", "क्या ये एआई", "क्या ये एआई है", "क्या आप एआई हो",
)
_AI_QUESTION_GAP = re.compile(
    r"\b(?:is|are)\s+(?:you|this|it|u)\b.{0,15}\b(?:ai|a\.?i\.?|bot|robot|human|real|machine)\b"
    r"|\b(?:ai|bot|robot)\s+(?:ho|hai)\b"
)
# Quality/trust objection — not "are you AI".
TRUST_QUALITY = (
    "you sound like a robot", "sounds like a robot", "you sound fake", "sounds fake",
    "sounds scripted", "you sound scripted", "this sounds automated", "robotic voice",
    "awaz robot jaisi", "lagta hai recording", "quality theek nahi",
)
HUMAN_REQUEST = (
    "talk to a human", "speak to a human", "talk to a person", "speak to a person",
    "real person", "human please", "transfer to a human", "transfer to a person",
    "i want a human", "connect me to a person", "agent se baat", "insaan se baat",
    "human se baat", "kisi insan se", "actual person",
)
WHO = (
    "who is this", "who is calling", "who are you", "who is it", "which company",
    "what company", "what is this about", "what is this", "what is it about",
    "why are you calling", "kaun bol raha hai", "kaun bol rahe", "kaun",
    "kis liye call kiya", "kis liye", "kya baat hai", "kaunsi company", "कौन",
)
IDENTITY = (
    "whos calling", "who is calling me", "where are you calling from",
    "where are you calling", "where you calling from", "calling from where",
    "what company is this", "what company are you", "what is your company",
    "which company is this", "from which company", "what do you do",
    "aap kaun bol rahe hain", "aap kaun bol rahe ho", "aap kaun hain", "aap kaun ho",
    "kaun bol rahe ho", "kaun bol rahe hain", "kahan se bol rahe ho",
    "kahan se bol rahe hain", "kaha se bol rahe ho", "kaha se bol rahe hain",
    "kahan se call kar rahe ho", "kahan se call kiya", "aap kahan se bol rahe ho",
    "kis company se", "kis company se bol rahe ho", "kis company",
    "आप कौन बोल रहे हैं", "आप कौन बोल रहे हो",
    "कहाँ से बोल रहे हो", "कहां से बोल रहे हो", "किस कंपनी से",
)
_WHO_GAP = re.compile(
    r"\bwho\b(?:\s+\w+){0,5}\s+(?:are you|is this|is calling|is it|r you)\b"
)
_WHO_SHORT = re.compile(r"\bwhos\s+this\b|\bwho\s+this\b|\bhello\s+whos\b")
YES_EXPLICIT = (
    "yes", "yeah", "yep", "yup", "sure", "go ahead", "please do", "transfer me",
    "connect me", "transfer kar do", "connect kar do", "kar do", "kar dijiye",
    "haan", "han", "haa", "haan ji", "haan kar do", "bilkul", "zaroor",
    "ji haan", "ji han", "theek hai kar do", "thik hai kar do",
    "theek connect karo", "thik connect karo",
    "haan bolo", "haan connect", "ji bilkul", "pakka", "done",
    "हाँ", "हां", "जी हाँ", "जी हां", "कर दो", "ठीक है कर दो", "बिल्कुल", "पक्का",
)
YES_WEAK = (
    "ok", "okay", "alright", "fine", "hmm", "hm", "uh huh", "right", "ji",
    "ha", "haa", "han", "haan", "haanji", "accha", "achha", "acha",
    "theek hai", "thik hai", "bolo", "boliye", "bataiye", "batao",
    "ओके", "हम्म", "ठीक है", "जी", "अच्छा", "बोलो", "बोलिए",
)
# Exact norms for short replies (STT often emits these alone).
_YES_EXPLICIT_EXACT = frozenset(
    {
        "yes", "yeah", "yep", "yup", "bilkul", "zaroor", "pakka", "done",
        "हाँ", "हां",
    }
)
_YES_WEAK_EXACT = frozenset(
    {
        "ok", "okay", "alright", "fine", "hmm", "hm", "right", "ji",
        "ha", "haa", "han", "haan", "haanji", "accha", "achha", "acha",
        "theek hai", "thik hai",
        "ओके", "हम्म", "ठीक है", "जी", "अच्छा",
    }
)
WHAT_DOES_IT_DO = (
    "what will it do", "what does it do", "what will this do", "what does this do",
    "what it does", "what will the assistant do", "ye kya karta hai", "kya karta hai",
    "kya karega", "what can it do",
    "what are you selling", "what do you sell", "what you selling", "what u selling",
    "what is this product", "what service", "what services",
    "tell me in detail", "explain in detail", "tell me more about",
    "what is it about", "what is this about", "what are you offering",
)
HOW_IT_WORKS = (
    "how does it work", "how will it work", "how it works", "how do you work",
    "kaise kaam karta hai", "kaise kaam karega", "kaise kaam karti hai",
    "kaise chalata hai", "process kya hai",
)
ALREADY_HAVE = (
    "already have one", "already have", "we already have", "i already have",
    "humare paas hai", "hamare paas hai", "already using", "pehle se hai",
    "already got one", "paas pehle se",
)
IN_HOUSE = (
    "we do it in house", "in house team", "our own team", "we handle it ourselves",
    "in-house", "inhouse", "khud karte hain", "apni team hai", "hum khud",
)
MAYBE = (
    "maybe", "let me think", "i need to think", "not sure", "shayad",
    "sochta hoon", "sochna padega", "sochunga",
)
INTERESTED = (
    "interested", "i am interested", "tell me more", "sounds interesting",
    "interesting", "interest hai", "mujhe interest hai", "dilchaspi hai",
    "दिलचस्पी है",
)

HINDI_WORDS = {
    "haan", "han", "haa", "haanji", "nahi", "nahin", "kya", "kar", "karo", "kare",
    "dobara", "mat", "bolo", "boliye", "bataiye", "batao", "theek", "thik", "achha",
    "acha", "abhi", "baad", "mein", "hai", "hoon", "hun", "ji", "kaam", "sakta",
    "kaise", "kahan", "kaun", "kis", "liye", "mera", "meri", "mujhe", "bhej", "shayad",
    "sochta", "sochna", "chahiye", "rehne", "galat", "hata", "zaroorat", "sunai",
    "awaaz", "paas", "kisne", "bilkul", "aap", "koi", "baat", "bhi",
}
_NEUTRAL = {
    "yes", "ok", "okay", "hello", "hi", "hey", "hmm", "yeah", "yep", "sure",
    "alright", "uh", "huh", "no",
}


def normalise(text: str) -> str:
    text = text.lower().replace("'", "").replace("\u2019", "")
    text = text.replace("\u0964", " ").replace("\u0965", " ")
    text = _PUNCT.sub(" ", text)
    return " ".join(text.split())


def _has(padded: str, phrases: tuple[str, ...]) -> bool:
    return any(f" {phrase} " in padded for phrase in phrases)


def _is_hold(norm: str, padded: str) -> bool:
    """True for brief on-line pauses (wait/hold), including repeated 'wait'."""
    if _has(padded, HOLD):
        return True
    words = norm.split()
    return bool(words) and all(w == "wait" for w in words)


def classify(text: str) -> str:
    """Return one intent label for a caller reply.

    Hard exits first. Soft labels never imply hangup. Collisions:
    - wrong number wording -> WRONG_PERSON; "not the right person" -> NOT_DECISION_MAKER
    - "already have … no thanks" -> NO (hard) before ALREADY_HAVE
    - "are you a robot" -> IS_AI; "you sound like a robot" -> TRUST_QUALITY
    """
    norm = normalise(text)
    if not norm:
        return "UNCLEAR"
    if norm in GREETINGS:
        return "GREETING"

    padded = f" {norm} "
    if _has(padded, DND):
        return "DND"
    if _has(padded, OBJECT):
        return "OBJECT"
    if _has(padded, VOICEMAIL):
        return "VOICEMAIL"
    # Hold before busy: "wait a second" is a pause, not call-later.
    if _is_hold(norm, padded):
        return "HOLD"
    if _has(padded, BUSY):
        return "BUSY"
    if _has(padded, WRONG_PERSON):
        return "WRONG_PERSON"

    stripped = padded
    for phrase in _NO_PROBLEM:
        stripped = stripped.replace(f" {phrase} ", " ")
    if not stripped.strip():
        return "YES_WEAK"
    if _has(stripped, NOT_INTERESTED):
        return "NOT_INTERESTED"
    if _has(stripped, NO):
        return "NO"

    if _has(padded, SEND_INFO):
        return "SEND_INFO"
    if _has(padded, NUMBER_SOURCE):
        return "NUMBER_SOURCE"
    if _has(padded, NOT_DECISION_MAKER):
        return "NOT_DECISION_MAKER"
    if _has(padded, HUMAN_REQUEST):
        return "HUMAN_REQUEST"
    if _has(padded, PRICE):
        return "PRICE"
    if _has(padded, TECH):
        return "TECH"
    if _has(padded, INDUSTRY_FIT):
        return "INDUSTRY_FIT"
    if _has(padded, TRUST_QUALITY):
        return "TRUST_QUALITY"
    if _has(padded, IS_AI) or _AI_QUESTION_GAP.search(norm):
        return "IS_AI"
    if _has(padded, WHO) or _WHO_GAP.search(norm) or _WHO_SHORT.search(norm):
        return "WHO"
    if _has(padded, IDENTITY):
        return "IDENTITY"
    # MAYBE before YES: "not sure" contains the YES_EXPLICIT token "sure".
    if _has(padded, MAYBE):
        return "MAYBE"
    # Product / process questions before weak ack tokens ("okay okay, what are you selling?").
    if _has(padded, HOW_IT_WORKS):
        return "HOW_IT_WORKS"
    if _has(padded, WHAT_DOES_IT_DO):
        return "WHAT_DOES_IT_DO"
    # Exact single-token yes (incl. Hinglish ha/ji) before multi-word phrases.
    if norm in _YES_EXPLICIT_EXACT:
        return "YES_EXPLICIT"
    if norm in _YES_WEAK_EXACT:
        return "YES_WEAK"
    if _has(padded, YES_EXPLICIT):
        return "YES_EXPLICIT"
    if _has(padded, YES_WEAK):
        return "YES_WEAK"
    if _has(padded, ALREADY_HAVE):
        return "ALREADY_HAVE"
    if _has(padded, IN_HOUSE):
        return "IN_HOUSE"
    if _has(padded, INTERESTED):
        return "INTERESTED"
    # HEAR after substantive labels so "hello who is this" -> WHO, "yes hello" -> YES.
    if norm in HEAR_CHECK_EXACT or _has(padded, HEAR_CHECK):
        return "HEAR_CHECK"
    return "UNCLEAR"


def detect_language(text: str, current: str) -> str:
    """Return "hi" or "en" for this reply, or keep `current` when it is neutral."""
    if _DEVANAGARI.search(text):
        return "hi"
    words = normalise(text).split()
    if any(word in HINDI_WORDS for word in words):
        return "hi"
    if any(word.isalpha() and word not in _NEUTRAL for word in words):
        return "en"
    return current
