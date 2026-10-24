"""Read original Office files independently from the ingestion parser."""
import json
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET
import openpyxl

ROOT = Path(__file__).resolve().parents[2]
records = json.loads((ROOT / 'datasets/finance_en_v1/manifest.json').read_text(encoding='utf-8'))['records']
for row in records:
    if row['format'] == 'docx' and 'bali' not in row['id']:
        print('\n' + row['id'])
        xml = ET.fromstring(zipfile.ZipFile(ROOT / row['path']).read('word/document.xml'))
        paragraphs = xml.findall('./{*}body/{*}p')
        shown = 0
        for i, p in enumerate(paragraphs, 1):
            text = ''.join(n.text or '' for n in p.findall('.//{*}t'))
            if len(text) > 150:
                print(f'{i}: {text[:1500]}')
                shown += len(text)
                if shown > 5500:
                    break
    elif row['format'] == 'xlsx':
        print('\n' + row['id'])
        wb = openpyxl.load_workbook(ROOT / row['path'], read_only=True, data_only=True)
        print([(s.title, s.max_row, s.max_column) for s in wb.worksheets])
        for i, values in enumerate(wb.worksheets[0].iter_rows(values_only=True), 1):
            if i > 12:
                break
            print(i, [(openpyxl.utils.get_column_letter(c), v) for c, v in enumerate(values, 1) if v is not None][:15])
        wb.close()
