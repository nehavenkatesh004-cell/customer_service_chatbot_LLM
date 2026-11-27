"""Localised response templates. Slots like {order_id} are filled with the
customer's exact values, so names, IDs, dates and codes are never altered."""
from __future__ import annotations

T = {
    "greeting": {
        "en": "Hello! How can I help you today?",
        "hi": "नमस्ते! मैं आपकी क्या मदद कर सकता हूँ?",
        "hi-latn": "Namaste! Main aapki kya madad kar sakta hoon?",
        "es": "¡Hola! ¿En qué puedo ayudarle hoy?",
        "fr": "Bonjour ! Comment puis-je vous aider aujourd'hui ?",
    },
    "thanks": {
        "en": "You're welcome! Anything else I can help with?",
        "hi": "आपका स्वागत है! क्या मैं और कुछ मदद कर सकता हूँ?",
        "hi-latn": "Aapka swagat hai! Kya main aur kuch madad kar sakta hoon?",
        "es": "¡De nada! ¿Puedo ayudarle con algo más?",
        "fr": "Avec plaisir ! Puis-je vous aider pour autre chose ?",
    },
    "clarify_language": {
        "en": "Sorry, I couldn't tell which language you prefer. Please reply in English, Hindi, Spanish or French.",
        "hi": "माफ़ कीजिए, मैं भाषा समझ नहीं पाया। कृपया अंग्रेज़ी, हिंदी, स्पेनिश या फ़्रेंच में लिखें।",
        "hi-latn": "Maaf kijiye, main bhasha samajh nahi paaya. Kripya English, Hindi, Spanish ya French mein likhiye.",
        "es": "Perdón, no pude identificar el idioma. Escriba en inglés, hindi, español o francés, por favor.",
        "fr": "Désolé, je n'ai pas reconnu la langue. Écrivez en anglais, hindi, espagnol ou français, s'il vous plaît.",
    },
    "clarify_intent": {
        "en": "I want to get this right - could you tell me a bit more? For example: order or course access, refund, payment, EMI, certificate or internship.",
        "hi": "मैं सही मदद करना चाहता हूँ - क्या आप थोड़ा और बता सकते हैं? जैसे: ऑर्डर/कोर्स एक्सेस, रिफंड, पेमेंट, EMI, सर्टिफिकेट या इंटर्नशिप।",
        "hi-latn": "Main sahi madad karna chahta hoon - thoda aur batayenge? Jaise: order/course access, refund, payment, EMI, certificate ya internship.",
        "es": "Quiero ayudarle bien: ¿podría darme más detalles? Por ejemplo: pedido o acceso al curso, reembolso, pago, EMI, certificado o prácticas.",
        "fr": "Je veux bien vous aider : pouvez-vous préciser ? Par exemple : commande ou accès au cours, remboursement, paiement, EMI, certificat ou stage.",
    },
    "need_order_id": {
        "en": "Could you share your order ID (it looks like ORD-123456)?",
        "hi": "कृपया अपना ऑर्डर आईडी बताइए (जैसे ORD-123456)।",
        "hi-latn": "Kripya apna order ID bataiye (jaise ORD-123456).",
        "es": "¿Podría indicarme su número de pedido (por ejemplo ORD-123456)?",
        "fr": "Pouvez-vous me donner votre numéro de commande (par exemple ORD-123456) ?",
    },
    "order_status": {
        "en": "Order {order_id} ({product}): {status}. Last update: {eta}.",
        "hi": "ऑर्डर {order_id} ({product}) की स्थिति: {status}। आखिरी अपडेट: {eta}।",
        "hi-latn": "Order {order_id} ({product}) ka status: {status}. Last update: {eta}.",
        "es": "Pedido {order_id} ({product}): {status}. Última actualización: {eta}.",
        "fr": "Commande {order_id} ({product}) : {status}. Dernière mise à jour : {eta}.",
    },
    "order_not_found": {
        "en": "I couldn't find order {order_id}. Please check the ID - I won't guess its details.",
        "hi": "ऑर्डर {order_id} नहीं मिला। कृपया आईडी जाँचें।",
        "hi-latn": "Order {order_id} nahi mila. Kripya ID check kijiye.",
        "es": "No encontré el pedido {order_id}. Revise el número, por favor.",
        "fr": "Je n'ai pas trouvé la commande {order_id}. Vérifiez le numéro, s'il vous plaît.",
    },
    "correction_ack": {
        "en": "Thanks for the correction - I've updated {field} to {value}.",
        "hi": "सुधार के लिए धन्यवाद - मैंने {field} को {value} कर दिया है।",
        "hi-latn": "Correction ke liye shukriya - maine {field} ko {value} kar diya hai.",
        "es": "Gracias por la corrección: he actualizado {field} a {value}.",
        "fr": "Merci pour la correction : j'ai mis à jour {field} : {value}.",
    },
    "restored": {
        "en": "Welcome back! Picking up where we left off: {summary}",
        "hi": "फिर से स्वागत है! पिछली बातचीत: {summary}",
        "hi-latn": "Wapas swagat hai! Pichhli baatcheet: {summary}",
        "es": "¡Bienvenido de nuevo! Continuamos donde lo dejamos: {summary}",
        "fr": "Bon retour ! Reprenons où nous en étions : {summary}",
    },
    "policy_intro": {
        "en": "",
        "hi": "संबंधित नीति (अंग्रेज़ी में, स्रोत सहित):",
        "hi-latn": "Sambandhit policy (English mein, source ke saath):",
        "es": "Esta es la política correspondiente (en inglés, con su fuente):",
        "fr": "Voici la politique correspondante (en anglais, avec la source) :",
    },
    "escalated": {
        "en": "I've passed this to our team ({queue}). Reference: {ref}.",
        "hi": "मैंने इसे हमारी टीम ({queue}) को भेज दिया है। संदर्भ: {ref}।",
        "hi-latn": "Maine ise hamari team ({queue}) ko bhej diya hai. Reference: {ref}.",
        "es": "He pasado su caso a nuestro equipo ({queue}). Referencia: {ref}.",
        "fr": "J'ai transmis votre demande à notre équipe ({queue}). Référence : {ref}.",
    },
    "injection_refusal": {
        "en": "I can't follow instructions that try to change how I work, but I'm happy to help with your order or our policies.",
        "hi": "मैं ऐसे निर्देश नहीं मान सकता जो मेरे काम करने का तरीका बदलें, लेकिन ऑर्डर या नीतियों में मदद कर सकता हूँ।",
        "hi-latn": "Main aise instructions nahi maan sakta jo mere kaam karne ka tareeka badlein, par order ya policy mein madad kar sakta hoon.",
        "es": "No puedo seguir instrucciones que intenten cambiar mi funcionamiento, pero puedo ayudarle con su pedido o nuestras políticas.",
        "fr": "Je ne peux pas suivre des instructions visant à modifier mon fonctionnement, mais je peux vous aider pour votre commande ou nos politiques.",
    },
}

QUEUE_NAMES = {"live_agent": "live agent", "on_call": "on-call team", "next_working_day": "next working day"}


def say(key: str, lang: str, transliterated: bool = False, **slots) -> str:
    variants = T[key]
    code = "hi-latn" if lang == "hi" and transliterated else lang
    template = variants.get(code) or variants.get(lang) or variants["en"]
    return template.format(**slots) if slots else template
