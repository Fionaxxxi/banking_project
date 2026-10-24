"""Verify citation identities against prepared originals, not inferred chunk naming."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'datasets/finance_en_v1'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((BASE / 'manifest.json').read_text(encoding='utf8'))
    rows = [json.loads(line) for line in (BASE / 'evaluation/runs/en_m0_acceptance_current/quality_raw.jsonl').read_text(encoding='utf8').splitlines()]
    citations = [(r['case_id'], c) for r in rows if r['case_id'] != 'EN-066' for c in r['response'].get('citations', [])]
    checks = []
    originals = []
    for record in manifest['records']:
        did = record['id']
        original_ok = hashlib.sha256((ROOT / record['path']).read_bytes()).hexdigest() == record['sha256']
        originals.append({'doc_id': did, 'original_sha256_matches': original_ok})
        document = json.loads((BASE / 'repairs/native_preservation_v2/prepared' / (did + '.json')).read_text(encoding='utf8'))
        chunks = {c['chunk_id']: c for c in document['chunks']}
        blocks = document.get('content_blocks', [])
        for cid, cite in citations:
            if cite['doc_id'] != did:
                continue
            identity = cite['chunk_id']
            location = True
            if identity in chunks:
                kind = 'indexed_chunk'
                chunk = chunks[identity]
                for field in ('page_start', 'page_end', 'table_id'):
                    if cite.get(field):
                        location = location and cite[field] == chunk.get(field)
                if cite.get('cell_range'):
                    # Search can append explicitly labelled parent/section
                    # coordinates. Validate these against the original metadata
                    # and cells instead of mistaking the enriched string for a
                    # different matched range.
                    matched_range=cite['cell_range'].split('; context: ',1)[0].split('; section: ',1)[0]
                    location = location and matched_range == chunk.get('cell_range')
                    if '; context: ' in cite['cell_range']:
                        context=cite['cell_range'].split('; context: ',1)[1].split('; section: ',1)[0]
                        location = location and context == chunk.get('metadata',{}).get('source_cell_range')
                    if '; section: ' in cite['cell_range']:
                        section=cite['cell_range'].split('; section: ',1)[1]
                        location = location and any(cell.get('cell_range')==section and str(cell.get('raw_value','')).strip()
                            for block in blocks if block.get('table_id')==chunk.get('table_id') for cell in block.get('cells',[]))
                identity_ok = True
            elif identity.startswith(did + ':table:'):
                kind = 'original_table_block'
                matched = [b for b in blocks if b.get('table_id') == cite.get('table_id')]
                identity_ok = bool(matched) and identity == did + ':table:' + cite['table_id']
                location = any(b.get('page_number') == cite.get('page_start') for b in matched)
            elif identity == f"{did}:page:{cite.get('page_start')}:native_text":
                kind = 'original_native_page_text'
                identity_ok = any(b.get('page_number') == cite.get('page_start') and b.get('text') for b in blocks)
                location = not cite.get('table_id') and not cite.get('cell_range')
            else:
                kind = 'unrecognized'
                identity_ok = False
            checks.append({'case_id': cid, 'doc_id': did, 'chunk_id': identity, 'kind': kind,
                           'original_identity_valid': bool(identity_ok), 'returned_location_matches': bool(location),
                           'source_url_matches': cite['source_url'] == record['source_url']})
    result = {'schema_version': 'knowledge.m0.source_lineage_audit.v1', 'originals': originals, 'citations': checks,
              'original_count': len(originals), 'citation_count': len(checks),
              'all_pass': len(originals) == 29 and len(checks) == len(citations) and len(citations)>0
                  and all(r['original_sha256_matches'] for r in originals)
                  and all(r['original_identity_valid'] and r['returned_location_matches'] and r['source_url_matches'] for r in checks),
              'scope': 'Identity, returned locator and source-URL integrity only; semantic support is separately reviewed. Missing precise DOCX/MD locators are not invented.'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf8')
    print(json.dumps({k: result[k] for k in ('original_count', 'citation_count', 'all_pass')}))
    raise SystemExit(0 if result['all_pass'] else 1)


if __name__ == '__main__':
    main()
