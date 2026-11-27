"""Task 6 - multilingual intent detection.

* keyword lexicons per intent in English, Hindi (Devanagari), Hinglish, Spanish, French
* spelling errors: fuzzy matching (difflib) against the keyword vocabulary
* multiple requests: the message is split into segments, one intent each
* corrections: "sorry, I meant ORD-…", "nahi, ...", "perdón, quise decir", "pardon, je voulais dire"
* to_english(): keyword glossary so non-English questions can search the English knowledge base
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from .entities import extract_entities, protect, restore

INTENTS: dict[str, list[str]] = {
    "order_status": ["order status", "status of my order", "where is my order", "my order", "course access",
                     "access not activated", "not activated", "can't access", "cannot access", "no access",
                     "payment status", "when will i get access", "where is it", "where is", "where's my",
                     "kahan hai", "order kab", "access kab milega", "abhi tak nahi mila", "कहाँ है", "नहीं मिला",
                     "dónde está", "donde esta", "estado de mi pedido", "cuándo llega", "cuando llega",
                     "no tengo acceso", "où est", "ou est", "statut de ma commande", "pas accès", "pas d'accès",
                     "quand arrive",
                     "kab aayega", "kab milega access"],
    "refund": ["refund", "money back", "reimburse", "cancel", "cancellation", "cancel my order", "paisa wapas",
               "paise wapas", "paisa vapas", "refund chahiye", "रिफंड", "पैसे वापस", "रद्द", "reembolso",
               "devolver el dinero", "cancelar", "remboursement", "rembourser", "annuler"],
    "payment_issue": ["charged twice", "double charge", "payment failed", "payment issue", "debited", "deducted",
                      "do baar", "paise kat", "भुगतान", "पैसे कट", "cobrado", "cobro", "pago", "débité",
                      "paiement", "upi", "net banking", "paypal", "payment method", "pay with"],
    "emi": ["emi", "instalment", "installment", "no cost emi", "pay monthly", "किस्त", "kisht", "cuotas",
            "a plazos", "mensualités", "paiement en plusieurs fois"],
    "certificate": ["certificate", "certification", "certified", "सर्टिफिकेट", "certificado", "certificat"],
    "internship": ["internship", "intern", "virtual internship", "mentor session", "इंटर्नशिप", "prácticas",
                   "pasantía", "stage"],
    "course_info": ["course", "bootcamp", "prerequisite", "duration", "lifetime access", "job", "syllabus",
                    "learn", "beginner", "laptop", "dataset", "resume", "discord", "doubt", "tableau",
                    "power pivot", "vlookup", "kya main", "kaun sa course", "कोर्स", "curso", "cours"],
    "technical_issue": ["not working", "error", "not loading", "video", "can't login", "cannot login",
                        "login issue", "bug", "crash", "kaam nahi", "chal nahi", "काम नहीं", "no funciona",
                        "ne fonctionne pas", "ne marche pas"],
    "account_security": ["hacked", "password changed", "password was changed", "unauthorised login",
                         "unauthorized login", "someone logged in", "login from another", "login from an unknown",
                         "account hack", "account compromised", "cuenta hackeada", "compte piraté", "अकाउंट हैक"],
    "account_update": ["change email", "change my email", "update email", "change phone", "update my phone",
                       "change my name on certificate", "email badalna", "ईमेल बदल", "cambiar mi correo",
                       "changer mon e-mail", "changer mon email"],
    "human_agent": ["human", "agent", "real person", "talk to someone", "customer care", "insaan", "agente",
                    "persona real", "conseiller", "un humain"],
    "greeting": ["hello", "hi", "hey", "namaste", "नमस्ते", "hola", "buenos días", "bonjour", "salut"],
    "thanks": ["thanks", "thank you", "dhanyavaad", "shukriya", "धन्यवाद", "gracias", "merci"],
}
# canonical English question used when a short follow-up ("and ORD-123457?") reuses an earlier intent
CANONICAL_QUESTION = {
    "certificate": "How do I get the course certificate?", "refund": "How many days do I have to request a refund?",
    "emi": "Do you offer EMI or instalment payments?", "internship": "Do you provide any virtual internship?",
    "payment_issue": "I was charged twice for one course", "technical_issue": "How do I fix this error?",
}
RAG_INTENTS = {"refund", "payment_issue", "emi", "certificate", "internship", "course_info", "technical_issue",
               "faq"}

SPLITTERS = re.compile(
    r"(?:\s*[;?]\s+|\.\s+|\s+and also\s+|\s+also\s+|\s+plus\s+|,?\s+and\s+(?=(?:i|can|could|please|what|how|when|"
    r"where|my|also)\b)|\s+aur\s+|\s+और\s+|\s+y también\s+|\s+además\s+|\s+et aussi\s+|\s+ainsi que\s+|"
    r",\s+(?=(?:and|also|aur|y|et)\b))", re.IGNORECASE)

CORRECTION = re.compile(
    r"\b(sorry,? i meant|i meant|actually|correction|i mean|not .{1,25} but|wrong (order|id|number)|"
    r"galti se|maaf (kijiye|karna)|matlab|nahi,|nahin,|perdón,? quise decir|quise decir|me equivoqué|en realidad|"
    r"corrijo|pardon,? je voulais dire|je voulais dire|en fait|je me suis trompé|correction)", re.IGNORECASE)

# keyword glossary -> English, used to search the English knowledge base
GLOSSARY = {
    "reembolso": "refund", "remboursement": "refund", "rembourser": "refund", "रिफंड": "refund", "wapas": "refund",
    "vapas": "refund", "devolución": "return", "devolver": "return", "retour": "return", "retourner": "return",
    "garantía": "warranty", "garantia": "warranty", "garantie": "warranty", "वारंटी": "warranty",
    "entrega": "delivery", "envío": "delivery", "livraison": "delivery", "डिलीवरी": "delivery",
    "cancelar": "cancel", "annuler": "cancel", "रद्द": "cancel", "कैंसिल": "cancel",
    "días": "days", "dias": "days", "jours": "days", "din": "days", "दिन": "days",
    "cuántos": "how many", "cuanto": "how much", "cuánto": "how much", "combien": "how many", "kitne": "how many",
    "kitna": "how much", "कितने": "how many", "pedido": "order", "commande": "order", "ऑर्डर": "order",
    "pago": "payment", "paiement": "payment", "dos veces": "twice", "deux fois": "twice", "do baar": "twice",
    "cobro": "charge", "cobrado": "charged", "débité": "charged", "kat": "charged", "frais": "charge",
    "gastos": "charge", "tarifa": "fee", "período": "period", "periodo": "period", "période": "period",
    "politique": "policy", "política": "policy", "niti": "policy", "नीति": "policy", "erreur": "error",
    "error": "error", "producto": "product", "produit": "product", "dinero": "money", "argent": "money",
    "paisa": "money", "paise": "money", "पैसे": "money",
    "certificado": "certificate", "certificat": "certificate", "सर्टिफिकेट": "certificate",
    "prácticas": "internship", "pasantía": "internship", "stage": "internship", "इंटर्नशिप": "internship",
    "curso": "course", "cours": "course", "कोर्स": "course", "cuotas": "emi", "mensualités": "emi", "किस्त": "emi",
    "acceso": "access", "accès": "access", "pedir": "request", "demander": "request", "obtener": "get",
    "obtenir": "get", "kaise": "how", "cómo": "how", "comment": "how", "milega": "get",
}

_VOCAB = sorted({w for words in INTENTS.values() for kw in words for w in kw.split() if len(w) >= 4})


@dataclass
class IntentMatch:
    intent: str
    confidence: float
    segment: str
    entities: dict = field(default_factory=dict)
    corrected_tokens: dict = field(default_factory=dict)


def correct_spelling(text: str, cutoff: float = 0.8) -> tuple[str, dict]:
    """Fix misspelled keywords ("refnd", "cancle", "delivary"); entities are protected first."""
    safe, mapping = protect(text)
    fixes: dict[str, str] = {}

    def fix(m: re.Match) -> str:
        w = m.group(0)
        lw = w.lower()
        if len(lw) < 4 or lw in _VOCAB or not lw.isascii():
            return w
        close = difflib.get_close_matches(lw, _VOCAB, n=1, cutoff=cutoff)
        if close and close[0] != lw:
            fixes[w] = close[0]
            return close[0]
        return w

    fixed = re.sub(r"[^\W\d_]+", fix, safe)
    return restore(fixed, mapping), fixes


def _score(segment: str) -> list[tuple[str, float]]:
    low = f" {segment.lower()} "
    scores = []
    for intent, kws in INTENTS.items():
        s = 0.0
        for kw in kws:
            if re.search(rf"(?<![\wऀ-ॿ]){re.escape(kw)}(?![\wऀ-ॿ])", low):
                s += 1.0 + 0.3 * (len(kw.split()) - 1)
        if intent == "course_info":
            s *= 0.6          # generic course words lose ties against a specific request
        if s:
            scores.append((intent, s))
    return sorted(scores, key=lambda x: -x[1])


def split_requests(text: str) -> list[str]:
    parts = [p.strip(" ,.") for p in SPLITTERS.split(text or "") if p and p.strip(" ,.")]
    return parts or [text]


def detect_intents(text: str, spelling_cutoff: float = 0.8) -> list[IntentMatch]:
    corrected, fixes = correct_spelling(text, spelling_cutoff)
    matches: list[IntentMatch] = []
    for seg in split_requests(corrected):
        ranked = _score(seg)
        ents = extract_entities(seg)
        if not ranked:
            continue
        # greetings/thanks next to a real request are not separate requests
        core = [r for r in ranked if r[0] not in ("greeting", "thanks")]
        ranked = core or ranked
        best, s1 = ranked[0]
        s2 = ranked[1][1] if len(ranked) > 1 else 0.0
        conf = min(1.0, 0.45 + 0.25 * s1) * (1.0 if s1 > s2 else 0.6)
        if any(v in seg.lower().split() for v in fixes.values()):
            conf *= 0.9          # matched only after spelling correction
        if any(m.intent == best for m in matches):
            prev = next(m for m in matches if m.intent == best)
            prev.entities = {**ents, **prev.entities}
            continue
        matches.append(IntentMatch(best, round(conf, 2), seg, ents, fixes))
    if len(matches) > 1:
        matches = [m for m in matches if m.intent not in ("greeting", "thanks")] or matches
    return matches


FOLLOW_UP = re.compile(r"\b(it|that|this one|the other one|same|eso|esto|ça|cela|celle-ci|woh|wo|yeh|uska|iska)\b|^\s*(and|y|et|aur)\b",
                       re.IGNORECASE)


def is_follow_up(text: str) -> bool:
    """Short messages that refer back to the conversation ("and that one?", "where is it?")."""
    return len((text or "").split()) <= 8 and bool(FOLLOW_UP.search(text or ""))


def is_correction(text: str) -> bool:
    return bool(CORRECTION.search(text or ""))


def to_english(text: str, lang: str | None = None) -> str:
    """Keyword-level translation for retrieval (entities are preserved).

    Known words are mapped through GLOSSARY; leftover function words of the source
    language ("tengo", "para", "mera") are dropped so they don't look like unknown topics.
    """
    from .language import WORDS
    safe, mapping = protect(text)
    low = safe.lower()
    for src in sorted(GLOSSARY, key=len, reverse=True):
        low = re.sub(rf"(?<![\w\u0900-\u097F]){re.escape(src)}(?![\w\u0900-\u097F])", GLOSSARY[src], low)
    if lang and lang != "en":
        english = set(WORDS.get("en", ())) | {w for v in GLOSSARY.values() for w in v.split()}
        foreign = set(WORDS.get(lang, ()))
        low = " ".join(w for w in low.split()
                       if w.strip("¿?¡!.,") in english or w.strip("¿?¡!.,") not in foreign or "⟦" in w)
    return restore(low, mapping)
