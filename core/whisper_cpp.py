"""Small adapter for the two optional whisper.cpp Python bindings."""

import inspect


def load_whisper_cpp(name, use_gpu=True):
    try:
        from pywhispercpp.model import Model
    except ImportError:
        from whispercpp import Whisper
        factory = getattr(Whisper, "from_pretrained", Whisper)
        kwargs = {"use_gpu": use_gpu} if "use_gpu" in inspect.signature(factory).parameters else {}
        return factory(name, **kwargs)
    # pywhispercpp has no unversioned names.
    name = {"large": "large-v3", "turbo": "large-v3-turbo"}.get(name, name)
    return Model(name, n_threads=4 if use_gpu else 8)


def transcribe_whisper_cpp(model, audio, language, translate):
    """Return text and the source language, including for English translations."""
    if hasattr(model, "auto_detect_language"):
        if not language:
            # pywhispercpp returns ((code, probability), scores). Older versions
            # may return just (code, probability) or a plain language code.
            detected = model.auto_detect_language(audio)
            while isinstance(detected, (tuple, list)):
                detected = detected[0] if detected else None
            language = str(detected) if detected else ""

        # The model retains parameters between calls. Explicitly turn translation
        # off for the original-language pass in bilingual mode.
        segments = model.transcribe(audio, language=language, translate=translate)
        text = " ".join(str(getattr(s, "text", s)).strip() for s in segments)
    elif hasattr(getattr(model, "params", None), "with_translate"):
        # whispercpp takes options through Params and returns a string.
        model.params = model.params.with_language(language or "auto").with_translate(translate).build()
        text = model.transcribe(audio)
        if not language:
            language = model.context.lang_id_to_str(model.context.full_lang_id())
    else:
        # Older bindings accept keyword arguments and return text or a mapping.
        result = model.transcribe(audio, language=language or "auto", translate=translate)
        if isinstance(result, dict):
            language = language or result.get("language")
            text = result.get("text", "")
        else:
            text = result
    return {"language": language or "", "text": text.strip()}
