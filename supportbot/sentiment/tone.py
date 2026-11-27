"""Tone adjustment: changes HOW we say things, never WHAT the policy says.

The business answer is passed through untouched; only an opening and closing
line are chosen from the sentiment label and the customer's language.
"""
from __future__ import annotations

TONE = {
    "en": {
        "positive": ("Glad to help!", ""),
        "neutral": ("", ""),
        "negative": ("I'm sorry about this experience.", "I'll make sure this gets sorted."),
        "frustrated": ("I understand how frustrating this is, and I'm sorry you've had to follow up.",
                       "I'm prioritising this for you."),
        "urgent": ("I understand this is urgent - here is what I can do right now.", ""),
        "sarcastic": ("I hear you - this clearly hasn't been the experience you expected, and I'm sorry.",
                      "Let's get this fixed."),
    },
    "hi": {
        "positive": ("मदद करके खुशी हुई!", ""),
        "neutral": ("", ""),
        "negative": ("इस अनुभव के लिए मुझे खेद है।", "मैं इसे ठीक करवाने में मदद करूँगा।"),
        "frustrated": ("मैं समझता हूँ कि यह कितना परेशान करने वाला है, और आपको दोबारा लिखना पड़ा उसके लिए माफ़ी।",
                       "मैं इसे प्राथमिकता दे रहा हूँ।"),
        "urgent": ("मैं समझता हूँ कि यह ज़रूरी है - अभी मैं यह कर सकता हूँ।", ""),
        "sarcastic": ("मैं समझता हूँ - आपका अनुभव उम्मीद के मुताबिक नहीं रहा, इसके लिए खेद है।", "चलिए इसे ठीक करते हैं।"),
    },
    "hi-latn": {
        "positive": ("Madad karke khushi hui!", ""),
        "neutral": ("", ""),
        "negative": ("Is anubhav ke liye mujhe khed hai.", "Main ise theek karwane mein madad karunga."),
        "frustrated": ("Main samajhta hoon ki yeh kitna pareshan karne wala hai, dobara likhna pada uske liye maafi.",
                       "Main ise priority de raha hoon."),
        "urgent": ("Main samajhta hoon ki yeh zaroori hai - abhi main yeh kar sakta hoon.", ""),
        "sarcastic": ("Main samajhta hoon - aapka anubhav ummeed ke mutabik nahi raha, iske liye khed hai.",
                      "Chaliye ise theek karte hain."),
    },
    "es": {
        "positive": ("¡Encantado de ayudar!", ""),
        "neutral": ("", ""),
        "negative": ("Lamento mucho esta experiencia.", "Me aseguraré de que se resuelva."),
        "frustrated": ("Entiendo lo frustrante que es esto y siento que haya tenido que insistir.",
                       "Le doy prioridad a su caso."),
        "urgent": ("Entiendo que es urgente; esto es lo que puedo hacer ahora mismo.", ""),
        "sarcastic": ("Le entiendo: claramente no es la experiencia que esperaba y lo siento.", "Vamos a solucionarlo."),
    },
    "fr": {
        "positive": ("Ravi de vous aider !", ""),
        "neutral": ("", ""),
        "negative": ("Je suis désolé pour cette expérience.", "Je vais m'assurer que cela soit réglé."),
        "frustrated": ("Je comprends à quel point c'est frustrant et je suis désolé que vous ayez dû relancer.",
                       "Je traite votre demande en priorité."),
        "urgent": ("Je comprends que c'est urgent ; voici ce que je peux faire tout de suite.", ""),
        "sarcastic": ("Je vous entends : ce n'est clairement pas l'expérience attendue, et j'en suis désolé.",
                      "Réglons cela."),
    },
}


def adjust_tone(answer: str, label: str, language: str = "en") -> str:
    opening, closing = TONE.get(language, TONE["en"]).get(label, ("", ""))
    parts = [p for p in (opening, answer, closing) if p]
    return "\n\n".join(parts)
