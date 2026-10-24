"""Extractive first release: models nominate identities; only exact original spans publish.

No paraphrase or model-asserted relationship is promoted to a factual claim.
Ambiguous names remain separate rather than being merged on frequency alone.
"""
import hashlib
import json
import re
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

PROMPT_VERSION = 'wiki-extractive-v1'
ONTOLOGY_VERSION = 'concept-entity-topic-v1'


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Candidate(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    page_type: Literal['concept', 'entity']
    name: str = Field(min_length=2, max_length=120)
    qualifier: str = Field(default='', max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=5)
    evidence_id: str = Field(min_length=1, max_length=200)
    support_quote: str = Field(min_length=20, max_length=1500)


def bind(candidate, evidence):
    item = Candidate.model_validate(candidate)
    source = evidence.get(item.evidence_id)
    if not source:
        raise ValueError('unknown_evidence')
    text = source['text']
    start = text.find(item.support_quote)
    if start < 0:
        raise ValueError('quote_not_exact')
    # The title, qualifier and every alias are information too: bind all of them.
    if any(word not in item.support_quote for word in [item.name, item.qualifier, *item.aliases] if word):
        raise ValueError('unbound_identity_or_alias')
    if item.name.lower() in {'bank', 'report', 'company', 'table', 'financial'}:
        raise ValueError('generic_low_value_candidate')
    # A model-supplied date is not an authoritative global entity identifier.
    # Conservatively retain document-local identities even when qualifiers match.
    scope_key = [source['source'].get('knowledge_base_id'), source['source']['document_id'], item.qualifier.casefold()]
    identity = fingerprint([item.page_type, item.name.casefold(), scope_key])[:24]
    return dict(**item.model_dump(), identity_id=identity, offset_start=start,
                offset_end=start + len(item.support_quote), source=source['source'],
                verification='supported_exact_extract', claim_type='source_extract',
                time_scope='As stated in the cited original; no current-validity inference',
                dependencies=[source['source']])


def compile_pages(candidates, evidence, config):
    bound, skipped, repairs = [], [], []
    for index, candidate in enumerate(candidates):
        try:
            bound.append(bind(candidate, evidence))
        except (ValueError, TypeError) as exc:
            # One bounded deterministic repair: discard aliases absent from the
            # same quote. Never rewrite claims, names, quotes or evidence scope.
            if isinstance(candidate, dict) and isinstance(candidate.get('aliases'), list) and isinstance(candidate.get('support_quote'), str):
                fixed = dict(candidate, aliases=[a for a in candidate['aliases'] if isinstance(a,str) and a in candidate['support_quote']])
                if fixed != candidate:
                    try:
                        bound.append(bind(fixed,evidence))
                        repairs.append(dict(candidate_index=index,round=1,action='remove_unbound_aliases'))
                        continue
                    except (ValueError,TypeError):pass
            # Invalid proposals are recorded, never silently repaired with new sources.
            skipped.append(dict(candidate_index=index, reason=str(exc).split('\n')[0][:160]))
    groups = {}
    for item in bound:
        groups.setdefault(item['identity_id'], []).append(item)
    pages = []
    for identity, claims in sorted(groups.items()):
        sources = {fingerprint(c['source']): c['source'] for c in claims}
        first = claims[0]
        page = dict(page_id='wp-' + identity, page_type=first['page_type'], title=first['name'],
                    qualifier=first['qualifier'], aliases=sorted({a for c in claims for a in c['aliases']}),
                    claims=[dict(claim_id=fingerprint([c['evidence_id'], c['offset_start'], c['support_quote']])[:24],
                                 text=c['support_quote'], claim_type=c['claim_type'], subject_id=identity,
                                 time_scope=c['time_scope'], evidence_refs=[dict(evidence_id=c['evidence_id'],
                                     start=c['offset_start'], end=c['offset_end'])],
                                 verification=c['verification'], dependencies=c['dependencies']) for c in claims],
                    navigation_links=[], source_dependencies=list(sources.values()),
                    citation_authority=False, evidence_kind='wiki_navigation', review_status='reviewing')
        page['input_hash'] = fingerprint([page, config])
        pages.append(page)
    if not pages:
        raise ValueError('no_supported_pages')
    # One flat directory prevents cycles and speculative cross-scope relationships.
    dependencies = {fingerprint(s): s for p in pages for s in p['source_dependencies']}
    topic = dict(page_id='wp-index', page_type='topic_index', title='Source-backed index', aliases=[],
                 claims=[], navigation_links=[dict(page_id=p['page_id'], label=p['title'],
                     link_type='navigation', dependencies=p['source_dependencies']) for p in pages],
                 source_dependencies=list(dependencies.values()), citation_authority=False,
                 evidence_kind='wiki_navigation', review_status='reviewing')
    topic['input_hash'] = fingerprint([topic, config])
    pages.append(topic)
    aliases = {}
    for p in pages:
        for term in [p['title'], *p['aliases']]:
            aliases.setdefault(term.casefold(), set()).add(p['page_id'])
    return dict(pages=pages, candidates=bound, skipped=skipped,
                ambiguous_aliases={k: sorted(v) for k, v in aliases.items() if len(v) > 1},
                repairs=repairs, repair_rounds=1 if repairs else 0, repair_limit=1, ontology_version=ONTOLOGY_VERSION)


def parse_proposals(content):
    content = content.strip()
    if content.startswith('```'):
        content = re.sub(r'^```(?:json)?\s*|\s*```$', '', content)
    obj = json.loads(content)
    if not isinstance(obj, dict) or set(obj) != {'candidates'} or not isinstance(obj['candidates'], list) or len(obj['candidates']) > 20:
        raise ValueError('invalid_candidate_envelope')
    return obj['candidates']
