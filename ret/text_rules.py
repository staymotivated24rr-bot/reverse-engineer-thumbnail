"""Philority output captions: English text only.

Latin-script validation is deliberately not a language classifier. The editor
must check the actual English wording and ensure any sourced artwork includes
no unwanted non-English overlay text.
"""
import unicodedata

def validate_english_caption(text):
    if not isinstance(text,str) or not text.strip():
        raise ValueError("Thumbnail caption must be nonempty English text")
    letters=[c for c in text if c.isalpha()]
    if not letters or any("LATIN" not in unicodedata.name(c,"") for c in letters):
        raise ValueError("Thumbnail output accepts English/Latin-script captions only; translate other-language text into English")
    common_punctuation={"‘","’","“","”","–","—","…"}
    for c in text:
        if c in common_punctuation or c in (" ","\n","\t") or 32<=ord(c)<=126:
            continue
        if c.isalpha() and "LATIN" in unicodedata.name(c,""):
            continue
        raise ValueError("Thumbnail captions cannot contain non-English-script digits, marks, control characters, or other unsupported text")
    return text
