"""Recognize directly reported financial rows, without estimating their values."""
import re

_LINES = {
    'revenue': (r'(?:total\s+)?(?:net\s+)?revenues?', r'net\s+sales'),
    'operating_income': (r'operating\s+income', r'income\s+from\s+operations'),
    'net_income': (r'net\s+(?:income|earnings)(?:\s+attributable\s+to\s+(?=[A-Za-z0-9&. -]*[A-Za-z])[A-Za-z0-9&. -]+?)?',),
    'current_assets': (r'(?:total\s+)?current\s+assets',),
    'current_liabilities': (r'(?:total\s+)?current\s+liabilities',),
    'total_assets': (r'total\s+assets',),
    'ppe': (r'(?:net\s+)?PP\s*&\s*E', r'property[\s,]*(?:plant[\s,]*(?:and|&)?[\s,]*)?(?:and\s+)?equipment(?:[\s,]*net)?'),
    'equity': (r'(?:total\s+)?stockholders[\s\u2019\']*equity', r'(?:total\s+)?shareholders[\s\u2019\']*equity'),
    'capital_expenditure': (r'capital\s+expenditures?',),
}


def financial_line_coverage(query, text):
    requested=[aliases for aliases in _LINES.values() if any(re.search(r'\b'+alias+r'\b',query,re.I) for alias in aliases)]
    return len(financial_line_hits(query,text))/len(requested) if requested else 0.0


def _reported(aliases,text):
    # Match a row label at line/cell start, followed by an actual scalar.
    # "Deferred revenues" and prose about revenue percentages are not the
    # reported income-statement revenue row.
    return any(re.search(r'(?:^|[\n|])[\s#*]*'+alias+r'\b[\s|*:$,\u00a0]*(?:\(?[-+]?\d)',text,re.I|re.M) for alias in aliases)


def financial_line_hits(query, text):
    return {name for name,aliases in _LINES.items()
            if any(re.search(r'\b'+alias+r'\b',query,re.I) for alias in aliases)
            and _reported(aliases,text)}


def direct_financial_passages(query, candidates):
    """Protect one passage containing all of at least two requested line items.

    A prose mention is insufficient: the label must be immediately followed by
    an original scalar. This prevents rounded narrative totals displacing exact
    reported rows. It neither computes an answer nor changes retrieval scores.
    """
    requested=[aliases for aliases in _LINES.values() if any(re.search(r'\b'+alias+r'\b',query,re.I) for alias in aliases)]
    if len(requested)<2:return []
    return [row for row in candidates if all(_reported(aliases,str(row.get('chunk_text',''))) for aliases in requested)][:1]


def group_statement_passages(query, candidates):
    """Promote an already retrieved Group statement for an explicit Group metric.

    Segment tables also mention the parent group. Only original worksheet or
    section headings identify the statement scope; body mentions do not.
    This ranks authorized candidates and never creates a document filter.
    """
    if not re.search(r'\bgroup\b',query,re.I) or not re.search(r'\b(?:profit|income|revenue|assets|liabilities)\b',query,re.I):
        return []
    rows=[]
    positive=re.split(r'\b(?:rather than|instead of|not|as opposed to)\b',query,maxsplit=1,flags=re.I)[0]
    for row in candidates:
        heading=str(row.get('heading',''))
        if not re.search(r'^(?:Worksheet:\s*)?Group\s+(?:income statement|balance sheet|cash flows?|results)\b',heading,re.I):
            continue
        if re.search(r'\breported\b',positive,re.I) and not re.search(r'\bconstant[ -]+currency\b',positive,re.I):
            if re.search(r'\bconstant[ -]+currency\b',str(row.get('local_section','')),re.I):
                continue
        text=str(row.get('chunk_text',''))+'\n'+str(row.get('parent_text',''))
        if re.search(r'profit\s+before\s+tax',query,re.I) and not re.search(r'profit(?:\s*/\s*\(?loss\)?)?\s+before\s+tax',text,re.I):
            continue
        rows.append(row)
    return rows[:1]


def table_label_coverage(query, block):
    """Reward exact short original cell labels, not long unrelated prose cells."""
    normalize=lambda text:' '.join(re.findall(r'[A-Za-z]+',str(text))).casefold()
    question=' '+normalize(query)+' '
    labels=set()
    for cells in [block.get('headers') or [],*(block.get('rows') or [])]:
        for cell in cells:
            raw=str(cell).strip()
            if len(raw)>80:continue
            label=normalize(raw)
            if len(label.split())<2:continue
            if ' '+label+' ' in question:labels.add(label)
    return min(1.0,len(labels)/2)
