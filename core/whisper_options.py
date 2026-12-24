"""Models and languages offered by the CLI and the GUI, and what each model can do."""

_SIZES = ['tiny', 'tiny.en', 'base', 'base.en', 'small', 'small.en', 'medium', 'medium.en',
          'large', 'large-v2', 'large-v3', 'large-v3-turbo']

# OpenAI Whisper and whisper.cpp have no distil models.
WHISPER_MODELS = _SIZES + ['turbo']
WHISPER_CPP_MODELS = WHISPER_MODELS
# Names from faster_whisper.utils (1.2.1).
FASTER_WHISPER_MODELS = WHISPER_MODELS + [
    'distil-small.en', 'distil-medium.en', 'distil-large-v2', 'distil-large-v3', 'distil-large-v3.5']

MODEL_SIZES = {  # approximate download
    'tiny': '75 MB', 'base': '145 MB', 'small': '485 MB', 'medium': '1.5 GB',
    'large': '3 GB', 'large-v2': '3 GB', 'large-v3': '3 GB',
    'large-v3-turbo': '1.6 GB', 'turbo': '1.6 GB',
    'distil-small': '335 MB', 'distil-medium': '790 MB',
    'distil-large-v2': '1.5 GB', 'distil-large-v3': '1.5 GB', 'distil-large-v3.5': '1.5 GB',
}

LANGUAGES = {
    "en": "English", "zh": "Chinese", "de": "German", "es": "Spanish", "ru": "Russian", "ko": "Korean",
    "fr": "French", "ja": "Japanese", "pt": "Portuguese", "tr": "Turkish", "pl": "Polish", "ca": "Catalan",
    "nl": "Dutch", "ar": "Arabic", "sv": "Swedish", "it": "Italian", "id": "Indonesian", "hi": "Hindi",
    "fi": "Finnish", "vi": "Vietnamese", "he": "Hebrew", "uk": "Ukrainian", "el": "Greek", "ms": "Malay",
    "cs": "Czech", "ro": "Romanian", "da": "Danish", "hu": "Hungarian", "ta": "Tamil", "no": "Norwegian",
    "th": "Thai", "ur": "Urdu", "hr": "Croatian", "bg": "Bulgarian", "lt": "Lithuanian", "la": "Latin",
    "mi": "Maori", "ml": "Malayalam", "cy": "Welsh", "sk": "Slovak", "te": "Telugu", "fa": "Persian",
    "lv": "Latvian", "bn": "Bengali", "sr": "Serbian", "az": "Azerbaijani", "sl": "Slovenian", "kn": "Kannada",
    "et": "Estonian", "mk": "Macedonian", "br": "Breton", "eu": "Basque", "is": "Icelandic", "hy": "Armenian",
    "ne": "Nepali", "mn": "Mongolian", "bs": "Bosnian", "kk": "Kazakh", "sq": "Albanian", "sw": "Swahili",
    "gl": "Galician", "mr": "Marathi", "pa": "Punjabi", "si": "Sinhala", "km": "Khmer", "sn": "Shona",
    "yo": "Yoruba", "so": "Somali", "af": "Afrikaans", "oc": "Occitan", "ka": "Georgian", "be": "Belarusian",
    "tg": "Tajik", "sd": "Sindhi", "gu": "Gujarati", "am": "Amharic", "yi": "Yiddish", "lo": "Lao",
    "uz": "Uzbek", "fo": "Faroese", "ht": "Haitian Creole", "ps": "Pashto", "tk": "Turkmen", "nn": "Nynorsk",
    "mt": "Maltese", "sa": "Sanskrit", "lb": "Luxembourgish", "my": "Myanmar", "bo": "Tibetan", "tl": "Tagalog",
    "mg": "Malagasy", "as": "Assamese", "tt": "Tatar", "haw": "Hawaiian", "ln": "Lingala", "ha": "Hausa",
    "ba": "Bashkir", "jw": "Javanese", "su": "Sundanese", "yue": "Cantonese",
}
COMMON_LANGUAGES = ['en', 'es', 'fr', 'de', 'it', 'pt', 'ru', 'ja', 'ko']

# Other names OpenAI Whisper accepts, plus the ISO code for Javanese.
_ALIASES = {
    "burmese": "my", "valencian": "ca", "flemish": "nl", "haitian": "ht", "letzeburgesch": "lb",
    "pushto": "ps", "panjabi": "pa", "moldavian": "ro", "moldovan": "ro", "sinhalese": "si",
    "castilian": "es", "mandarin": "zh", "jv": "jw", "auto-detect": "auto",
}
_BY_NAME = {name.lower(): code for code, name in LANGUAGES.items()}


def language_label(code):
    return "Auto-detect" if code == "auto" else f"{LANGUAGES[code]} ({code})"


def resolve_language(value):
    """Turn a code, a name or a menu label into a Whisper code, 'auto', or None if unknown."""
    text = str(value or "").strip().lower()
    if text.endswith(")") and " (" in text:
        text = text[text.rindex(" (") + 2:-1]
    if text == "auto" or text in LANGUAGES:
        return text
    return _ALIASES.get(text) or _BY_NAME.get(text)


def is_english_only(model):
    return model.endswith(".en") or model.startswith("distil-")


def is_turbo(model):
    return model in ("turbo", "large-v3-turbo")


def model_problem(model, task, language):
    """Why this combination can't give what was asked for, or None. Language is a code, 'auto' or None."""
    if is_english_only(model) and language not in (None, "auto", "en"):
        return (f"The {model} model only understands English. For {LANGUAGES.get(language, language)}, "
                "choose a multilingual model such as medium or large-v3.")
    if language == "yue" and model not in ("large", "large-v3") and not is_turbo(model):
        return "Cantonese needs the large-v3 or large-v3-turbo model. Choose Chinese for other models."
    if task == "translate" and is_turbo(model) and language != "en":
        return (f"The {model} model can't translate: its captions would stay in the original language. "
                "Choose a model such as medium or large-v3, or set the task to transcribe.")
    return None


def model_note(model, task):
    """A limit worth knowing about a combination that still runs, or None."""
    if not is_english_only(model):
        return None
    note = f"The {model} model only understands English."
    if task == "translate":
        note += (" It can't translate other languages. Choose a multilingual model such as medium or "
                 "large-v3 to translate.")
    return note


def decode_task(model, task, language):
    """English speech needs no translation, and these models weren't trained on the translate task."""
    if task == "translate" and (is_english_only(model) or (is_turbo(model) and language == "en")):
        return "transcribe"
    return task
