"""English lexical analyzer used by the production BM25 index."""

import re

try:
    from nltk.stem.snowball import SnowballStemmer
except ImportError:
    class SnowballStemmer:  # type: ignore[no-redef]
        def __init__(self, lang: str) -> None:
            pass
        def stem(self, word: str) -> str:
            return word

try:
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
except ImportError:
    ENGLISH_STOP_WORDS = frozenset({"a", "an", "the", "and", "or", "in", "on", "at", "to", "for", "of", "with", "is", "it", "this", "that"})



DEFAULT_ENGLISH_ANALYZER_ID = "multilingual_zh_jieba_bigram_en_snowball_identifiers_v3"
TOKEN_PATTERN = re.compile(r"[a-z]+(?:'[a-z]+)?|\d+(?:\.\d+)?")
CJK_PATTERN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
THOUSANDS_SEPARATOR = re.compile(r"(?<=\d),(?=\d)")


def technical_identifiers(text: str) -> set[str]:
    candidates = re.findall(r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]*(?:[_./-][A-Za-z0-9]+)*(?![A-Za-z0-9_])", str(text))
    return {term.casefold() for term in candidates if any(c.isdigit() for c in term)}


class EnglishAnalyzer:
    """Normalize English text into BM25 terms."""

    analyzer_id = DEFAULT_ENGLISH_ANALYZER_ID

    def __init__(self) -> None:
        self._stemmer = SnowballStemmer("english")
        self._stop_words = frozenset(ENGLISH_STOP_WORDS)

    def analyze(self, text: str) -> list[str]:
        source = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(text)).replace("_", "-")
        normalized = THOUSANDS_SEPARATOR.sub(
            "",
            source.lower().replace("’", "'"),
        )
        terms: list[str] = []
        for token in TOKEN_PATTERN.findall(normalized):
            if token.endswith("'s"):
                token = token[:-2]
            if not token or token in self._stop_words:
                continue
            terms.append(
                self._stemmer.stem(token)
                if token[0].isalpha()
                else token
            )
        for span in CJK_PATTERN.findall(normalized):
            try:
                import jieba
                words = [word.strip() for word in jieba.cut(span, cut_all=False) if word.strip()]
            except ImportError:
                words = []
            terms.extend(word for word in words if len(word) > 1)
            terms.extend(span[index:index + 2] for index in range(max(0, len(span) - 1)))
        terms.extend("identifier:" + term for term in sorted(technical_identifiers(text)))
        return terms

    def __call__(self, text: str) -> list[str]:
        return self.analyze(text)
