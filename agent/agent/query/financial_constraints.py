"""Retain explicit reporting basis when a semantic query rewrite drops it."""
import re


def refuse_substituted_date(query: str, answer: str) -> str:
    """Do not silently answer a dated financial question for a different date.

    This is an output consistency check, not a claim that the source contains
    no such fact. Explicit refusals and requested multi-date comparisons remain.
    """
    if not re.search(r'\b(?:cash|balance|assets|liabilities|revenue|income|profit|sales)\b',query,re.I):return answer
    date=re.compile(r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+(?:19|20)\d{2}\b',re.I)
    clean=lambda value:re.sub(r'[,\s]+',' ',value).strip().casefold()
    requested={clean(m[0]) for m in date.finditer(query)}
    stated={clean(m[0]) for m in date.finditer(answer)}
    if requested and stated and requested.isdisjoint(stated) and not re.search(r'\b(?:cannot|can\x27t|not (?:disclosed|reported|provided|available|cover)|no (?:information|evidence|data))\b',answer,re.I):
        return 'The available evidence does not establish the figure for the requested date. I cannot confirm it from the indexed sources.'
    return answer


def preserve_reporting_basis(original: str, rewritten: str) -> str:
    positive=re.split(r'\b(?:rather than|instead of|not|as opposed to)\b',original,maxsplit=1,flags=re.I)[0]
    reported=bool(re.search(r'\breported\b',positive,re.I))
    constant=bool(re.search(r'\bconstant[ -]+currency\b',positive,re.I))
    if reported==constant:
        return rewritten
    if reported:
        if re.search(r'\bconstant[ -]+currency\b',rewritten,re.I):
            return original
        return rewritten if re.search(r'\breported\b',rewritten,re.I) else rewritten+' Use reported figures.'
    if re.search(r'\breported\b',rewritten,re.I):
        return original
    return rewritten if re.search(r'\bconstant[ -]+currency\b',rewritten,re.I) else rewritten+' Use constant currency figures.'
