"""Task 6 - language identification for English + Hindi + Spanish + French.

Handles:
 * Devanagari Hindi and transliterated (romanised) Hindi / Hinglish
 * mixed-language messages (per-token tagging -> share per language)
 * confidence scores (low confidence -> the bot asks for clarification)
Languages are configurable; a language without a word list is simply skipped.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

WORDS = {
    "en": set("""the a an is are was were be my your i you we it this that what when where why how can could would should
please order refund return cancel delivery deliver delivered payment paid charged money item product not no yes
hello hi thanks thank help want need have has did does do of to for from with and or but on in at still where's
arrived received track tracking status wrong broken damaged warranty account password address change want get
also again today tomorrow yesterday sorry meant actually my me it's isn't don't course courses certificate
internship learn learning access bootcamp video login""".split()),
    "hi": set("""mera meri mere mujhe mujh hai hain tha thi the kya kab kahan kaise kyun nahi nahin haan ji aap tum
tumhara aapka karo karna karni kar kiya chahiye chahta chahti paisa paise wapas vapas abhi tak gaya gayi raha rahi
bhai yaar kitne kitna din bhi aur lekin par se ko ka ki ke mein me hoga hogi milega mila mili dena dedo de do
batao bataiye theek thik accha achha galat kharab jaldi please order refund sikhna sikhni kitne milega
padhai karna""".split()),
    "es": set("""el la los las un una es son está estan estoy mi mis tu su que qué cuando cuándo donde dónde como cómo
por para con sin pedido reembolso devolución devolver cancelar entrega envío pago cobro dinero producto no sí si hola
gracias ayuda quiero necesito tengo ha llegado todavía aún también y o pero de del al en hoy mañana ayer perdón
quise decir cuántos días garantía cuenta dirección cambiar curso certificado prácticas acceso aprender
puedo""".split()),
    "fr": set("""le la les un une est sont je j'ai ma mon mes votre vous nous que quand où comment pourquoi pour avec
sans commande remboursement retour annuler livraison paiement argent produit non oui bonjour salut merci aide veux
besoin ai pas reçu encore aussi et ou mais de du des au en aujourd'hui demain hier pardon voulais dire combien jours
garantie compte adresse changer c'est n'est cours certificat stage accès apprendre puis-je""".split()),
}
# words shared by several languages carry little evidence
_SHARED = {w for lang, ws in WORDS.items() for w in ws if sum(w in o for o in WORDS.values()) > 1}
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
TOKEN = re.compile(r"[\wऀ-ॿ']+")
ENTITY_LIKE = re.compile(r"^(ord-?\d+|\d+|[a-z]+-\d+.*|e\d{3})$", re.IGNORECASE)


@dataclass
class LanguageResult:
    language: str               # primary language code
    confidence: float
    mixed: bool = False
    languages: dict = field(default_factory=dict)    # share per language
    transliterated: bool = False                     # romanised Hindi

    @property
    def script(self) -> str:
        return "latin" if self.transliterated or self.language != "hi" else "devanagari"


def detect_language(text: str, supported: list[str] | None = None) -> LanguageResult:
    supported = supported or ["en", "hi", "es", "fr"]
    tokens = [t.lower() for t in TOKEN.findall(text or "") if not ENTITY_LIKE.match(t)]
    counts = {lang: 0.0 for lang in supported}
    tagged = 0
    deva = 0
    for tok in tokens:
        if DEVANAGARI.search(tok):
            if "hi" in counts:
                counts["hi"] += 1.0
                deva += 1
                tagged += 1
            continue
        hits = [lang for lang in supported if tok in WORDS.get(lang, ())]
        if not hits:
            continue
        weight = 0.4 if tok in _SHARED else 1.0
        for lang in hits:
            counts[lang] += weight / len(hits)
        tagged += 1
    total = sum(counts.values())
    if total == 0:
        return LanguageResult(supported[0], 0.0, False, {})
    shares = {k: round(v / total, 3) for k, v in counts.items() if v > 0}
    primary = max(shares, key=shares.get)
    evidence = min(1.0, tagged / 3)            # one or two words is weak evidence
    confidence = round(shares[primary] * evidence, 3)
    mixed = sum(1 for v in shares.values() if v >= 0.25) > 1
    translit = primary == "hi" and deva == 0
    return LanguageResult(primary, confidence, mixed, shares, translit)
