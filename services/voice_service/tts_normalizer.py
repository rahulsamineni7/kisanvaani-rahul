"""Text normalization for Sarvam Bulbul TTS across en, hi, mr, te, ta.
Inherited from ccallnew/tts_normalizer.py and extended for agricultural units & currency.
"""

import re


def normalize_for_tts(text: str, lang_code: str = "en-IN") -> str:
    if not text:
        return ""

    # Strip markdown formatting so TTS never speaks asterisks, backticks, or headers
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"[*_`#>]+", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)

    # Expand honorifics (from ccallnew)
    text = re.sub(r"\bDr\.(?=\s|[A-Z]|$)", "Doctor ", text)
    text = re.sub(r"\bDr\b", "Doctor", text)
    text = re.sub(r"डॉ\.(?=\s|[\u0900-\u097F]|$)", "डॉक्टर ", text)
    text = re.sub(r"डा\.(?=\s|[\u0900-\u097F]|$)", "डॉक्टर ", text)
    text = re.sub(r"డా\.(?=\s|[\u0C00-\u0C7F]|$)", "డాక్టర్ ", text)

    # Expand agricultural / cooperative currency & unit abbreviations
    lc = (lang_code or "en-IN").lower()
    if "hi" in lc or "mr" in lc:
        text = re.sub(r"Rs\.?\s*/\s*quintal", "रुपये प्रति क्विंटल", text, flags=re.IGNORECASE)
        text = re.sub(r"(?:Rs\.?|₹)\s*([\d,]+)", r"\1 रुपये", text, flags=re.IGNORECASE)
        text = re.sub(r"\bml/acre\b", "मिलीलीटर प्रति एकड़", text, flags=re.IGNORECASE)
        text = re.sub(r"\bg/acre\b", "ग्राम प्रति एकड़", text, flags=re.IGNORECASE)
    elif "te" in lc:
        text = re.sub(r"Rs\.?\s*/\s*quintal", "రూపాయలు ప్రతి క్వింటాల్", text, flags=re.IGNORECASE)
        text = re.sub(r"(?:Rs\.?|₹)\s*([\d,]+)", r"\1 రూపాయలు", text, flags=re.IGNORECASE)
    elif "ta" in lc:
        text = re.sub(r"Rs\.?\s*/\s*quintal", "ரூபாய் ஒரு குவிண்டால்", text, flags=re.IGNORECASE)
        text = re.sub(r"(?:Rs\.?|₹)\s*([\d,]+)", r"\1 ரூபாய்", text, flags=re.IGNORECASE)
    else:
        text = re.sub(r"Rs\.?\s*/\s*quintal", "rupees per quintal", text, flags=re.IGNORECASE)
        text = re.sub(r"(?:Rs\.?|₹)\s*([\d,]+)", r"\1 rupees", text, flags=re.IGNORECASE)

    # Remove parenthetical punctuation & collapse whitespace
    text = text.replace("(", " ").replace(")", " ")
    return re.sub(r"\s+", " ", text).strip()
