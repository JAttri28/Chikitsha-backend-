import re

EMERGENCY_TERMS = (
    "chest pain", "difficulty breathing", "can't breathe", "cannot breathe",
    "unconscious", "seizure", "stroke", "heavy bleeding", "severe bleeding",
    "suicidal", "self harm", "बेहोश", "सांस नहीं", "सीने में दर्द", "दौरा",
    "மூச்சுத்திணறல்", "மார்பு வலி", "மயக்கம்",
)


def _normalize_emergency_text(text: str) -> str:
    text = text.casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def detect_emergency(text: str) -> list[str]:
    normalized_text = f" {_normalize_emergency_text(text)} "
    matches = []

    for term in EMERGENCY_TERMS:
        normalized_term = _normalize_emergency_text(term)
        if normalized_term and f" {normalized_term} " in normalized_text:
            matches.append(term)

    return matches


def emergency_response(language: str) -> str:
    if language == "hi":
        return "यह आपात स्थिति हो सकती है। अभी स्थानीय आपातकालीन सेवा को कॉल करें या निकटतम अस्पताल के आपातकालीन विभाग में जाएँ। ऑनलाइन उत्तर की प्रतीक्षा न करें।"
    if language == "ta":
        return "இது அவசரநிலையாக இருக்கலாம். உடனே உள்ளூர் அவசர சேவையை அழைக்கவும் அல்லது அருகிலுள்ள மருத்துவமனை அவசரப் பிரிவுக்குச் செல்லவும். ஆன்லைன் பதிலுக்காக காத்திருக்க வேண்டாம்."
    return "This may be an emergency. Call your local emergency service now or go to the nearest emergency department. Do not wait for an online response."
