"""Structural/numeric checks are explicit; semantic entailment stays a review task."""
import re


def verify(report, evidence):
    rows = {e.evidence_id:e for e in evidence}
    versions = {s['document_version_id'] for e in evidence for s in
                (e.metadata.get('dependencies') or ([e.metadata['source']] if e.metadata.get('source') else []))}
    checks = []
    for line in report.splitlines():
        if not line.strip() or line.lstrip().startswith(('#','>','|')):
            continue
        ids = re.findall(r'\[(?:Evidence|证据) ([^\]]+)\]',line)
        if not ids:
            if re.search(r'(?<!\w)[+-]?\d',line) and re.search(r'(?:USD|EUR|GBP|[$€£]|\bpercent\b|million|billion|\d\s*%)',line,re.I):
                checks.append({'claim':line[:2000],'evidence_ids':[], 'unknown_citations':[],
                    'unsupported_values_or_units':[], 'source_bound':False,
                    'structural_status':'failed','semantic_status':'pending_review'})
            continue
        prose = re.sub(r'\[(?:Evidence|证据) [^\]]+\]','',line).strip(' -*')
        unknown = [i for i in ids if i not in rows]
        originals = [rows[i] for i in ids if i in rows]
        quotes = ' '.join(e.excerpt for e in originals)
        def normalize(s):
            s = re.sub(r'\bpercent\b','%',s,flags=re.I)
            s = re.sub(r'\s*%','%',s)
            return re.sub(r'\s+',' ',s).casefold().replace(',','')
        # URI identifiers and citation IDs are not financial values.
        content = re.split(r'\((?:Source|来源)[:：]',prose)[0]
        content = re.sub(r'(?:https?://|/api/)\S+','',content)
        invalid_counts=[]
        for pattern,expected in [(r'\b(\d+)\s+(?:distinct\s+)?(?:pieces of evidence|evidence (?:components|fragments|items))',len(rows)),
                                  (r'\b(\d+)\s+(?:distinct\s+)?(?:original source\s+|original\s+|source\s+)?document versions',len(versions))]:
            def replace_count(match):
                if int(match.group(1))!=expected:invalid_counts.append(match.group(0))
                return re.sub(r'^\d+','',match.group(0))
            content=re.sub(pattern,replace_count,content,flags=re.I)
        values = re.findall(r'(?<![\w])(?:(?:USD|EUR|GBP|[$€£])\s*)?[+-]?\d[\d,]*(?:\.\d+)?\s*(?:%|billion|million|thousand|bps)?',content,re.I)
        missing = [v.strip() for v in values if not re.search(r'(?<![\d.+-])'+re.escape(normalize(v.strip()))+r'(?!\d|\.\d)',normalize(quotes))]
        missing.extend(invalid_counts)
        bound = all(e.metadata.get('source') or e.metadata.get('dependencies') for e in originals)
        checks.append({'claim':prose[:2000],'evidence_ids':ids,'unknown_citations':unknown,
                       'unsupported_values_or_units':missing,'source_bound':bool(originals) and bound,
                       'structural_status':'failed' if unknown or missing or not bound else 'passed',
                       'semantic_status':'pending_review'})
    return checks
