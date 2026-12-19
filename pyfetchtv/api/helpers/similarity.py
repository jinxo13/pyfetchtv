"""How alike two names are, for finding programmes by name"""
import re

_WORD_SPLIT = re.compile(r'\W+')


def trigrams(text: str) -> set[str]:
    """The three-letter pieces of each word of `text`, lower case, with each word padded by two spaces in front and
    one behind (so a word's start counts for more than its end)"""
    result = set()
    for word in _WORD_SPLIT.split(str(text or '').lower()):
        if word.strip():
            padded = f'  {word} '
            result.update(padded[i:i + 3] for i in range(len(padded) - 2))
    return result


def trigram_similarity(text1: str, text2: str) -> float:
    """From 0.0 (nothing in common) to 1.0 (the same words): the share of their trigrams the two have in common,
    rounded to 6 places. Two texts with no words at all score 0.0."""
    first, second = trigrams(text1), trigrams(text2)
    union = first | second
    if not union:
        return 0.0
    return round(len(first & second) / len(union), 6)
