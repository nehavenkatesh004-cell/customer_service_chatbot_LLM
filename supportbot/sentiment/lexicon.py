"""Multilingual sentiment lexicons (English, Hindi, Hinglish, Spanish, French).

Phrases are matched on lower-cased text; single words on tokens. Kept as plain
data so new words or languages can be added without touching the analyser.
"""

POSITIVE = {
    "en": ["good", "great", "excellent", "amazing", "awesome", "thanks", "thank you", "perfect", "happy", "love",
           "nice", "helpful", "wonderful", "fantastic", "brilliant", "satisfied", "resolved", "appreciate", "fast",
           "glad", "superb", "cool"],
    "hi": ["अच्छा", "बढ़िया", "धन्यवाद", "शुक्रिया", "शानदार", "खुश", "बहुत अच्छा", "मस्त"],
    "hinglish": ["accha", "achha", "badhiya", "badiya", "dhanyavaad", "shukriya", "mast", "zabardast", "khush",
                 "bahut accha"],
    "es": ["bueno", "buena", "genial", "excelente", "gracias", "perfecto", "feliz", "encanta", "maravilloso",
           "estupendo", "rápido", "contento", "contenta"],
    "fr": ["bon", "bonne", "super", "excellent", "merci", "parfait", "content", "contente", "génial", "rapide",
           "formidable", "ravi", "ravie"],
}

NEGATIVE = {
    "en": ["bad", "terrible", "awful", "horrible", "worst", "poor", "broken", "damaged", "late", "delay", "delayed",
           "never", "problem", "issue", "wrong", "missing", "not received", "disappointed", "angry", "upset",
           "unhappy", "complaint", "defective", "scam", "fraud", "useless", "pathetic", "failed",
           "cheated", "lost", "stuck", "error", "hate", "annoying", "rude", "not working", "not delivered",
           "not arrived", "hasn't arrived", "has not arrived", "haven't received", "didn't receive", "no response",
           "no reply", "not refunded", "pending"],
    "hi": ["खराब", "बेकार", "गलत", "देरी", "टूटा", "नहीं मिला", "परेशान", "गुस्सा", "धोखा", "शिकायत", "बकवास"],
    "hinglish": ["kharab", "bekaar", "bekar", "galat", "der", "toota", "tuta", "nahi mila", "nahin mila",
                 "pareshan", "gussa", "dhokha", "shikayat", "bakwas", "ghatiya", "faltu"],
    "es": ["malo", "mala", "terrible", "horrible", "pésimo", "pesimo", "roto", "rota", "tarde", "retraso",
           "problema", "nunca", "decepcionado", "decepcionada", "enfadado", "enojado", "queja", "defectuoso",
           "no llegó", "no ha llegado", "estafa", "fraude", "inútil", "error"],
    "fr": ["mauvais", "mauvaise", "terrible", "horrible", "nul", "nulle", "cassé", "cassée", "retard", "problème",
           "jamais", "déçu", "déçue", "énervé", "fâché", "plainte", "défectueux", "pas reçu", "arnaque", "fraude",
           "inutile", "erreur"],
}

FRUSTRATION = {
    "en": ["again", "still", "third time", "second time", "how many times", "fed up", "sick of", "tired of",
           "ridiculous", "unacceptable", "no one", "nobody", "every time", "waste of time", "for days",
           "for weeks", "keep asking", "already told", "what a joke", "seriously", "enough"],
    "hi": ["फिर से", "अभी तक", "कितनी बार", "तंग आ गया", "हद है", "कोई नहीं"],
    "hinglish": ["phir se", "fir se", "abhi tak", "ab tak", "kitni baar", "tang aa gaya", "had hai", "koi nahi",
                 "kab tak"],
    "es": ["otra vez", "todavía", "todavia", "harto", "harta", "cansado de", "inaceptable", "ridículo",
           "nadie", "cuántas veces", "siempre lo mismo"],
    "fr": ["encore", "toujours pas", "marre", "j'en ai marre", "inacceptable", "ridicule", "personne",
           "combien de fois", "ras le bol"],
}

URGENT = {
    "en": ["urgent", "urgently", "asap", "immediately", "right now", "emergency", "today itself", "critical",
           "as soon as possible", "right away", "can't wait", "cannot wait"],
    "hi": ["तुरंत", "जल्दी", "अभी चाहिए", "आपातकाल", "फौरन"],
    "hinglish": ["jaldi", "turant", "abhi ke abhi", "fauran", "urgent hai"],
    "es": ["urgente", "inmediatamente", "ya mismo", "cuanto antes", "emergencia", "ahora mismo"],
    "fr": ["urgent", "urgence", "immédiatement", "tout de suite", "au plus vite", "dès que possible"],
}

NEGATORS = {"not", "no", "never", "nahi", "nahin", "नहीं", "no es", "pas", "ne", "isn't", "wasn't", "don't",
            "didn't", "doesn't", "hardly"}

# phrases that are sarcastic on their own
SARCASM_MARKERS = [
    "yeah right", "thanks for nothing", "oh great", "oh wonderful", "just perfect", "just great", "slow clap",
    "what a surprise", "big surprise", "love how", "love that", "so helpful", "very helpful indeed", "/s",
    "wow just wow", "clap clap", "of course it did", "naturally", "bravo", "kya baat hai", "wah wah",
    "bahut badhiya service", "qué maravilla", "qué bien", "genial, otra vez", "muchas gracias por nada",
    "merci pour rien", "c'est génial", "quelle surprise", "bravo encore", "🙄", "🙃", "😒", "👏",
]

# events that turn a positive word into sarcasm when they co-occur
NEGATIVE_EVENTS = [
    "delay", "delayed", "late", "again", "still", "broken", "damaged", "lost", "never", "cancelled", "waiting",
    "third", "another", "wrong", "not received", "no refund", "charged twice", "hours", "days", "weeks",
    "retraso", "otra vez", "roto", "tarde", "retard", "encore", "cassé", "der", "phir se", "abhi tak", "dobara",
]
