"""Lazy, bounded local OCR adapter; missing engine is an explicit outcome."""
import csv
import io
import shutil
import subprocess
import hashlib
import json
from pathlib import Path
import sys
from difflib import SequenceMatcher


class TesseractOCR:
    name = 'tesseract-tsv'

    def __init__(self, language='eng', executable=None):
        self.language = language
        self.executable = executable or shutil.which('tesseract')

    def available(self):
        return bool(self.executable)

    def recognize(self, png, timeout):
        if not self.available():
            raise FileNotFoundError('ocr_backend_unavailable')
        result = subprocess.run([self.executable, 'stdin', 'stdout', '-l', self.language, 'tsv'],
                                input=png, capture_output=True, timeout=timeout, check=True)
        lines = {}
        for row in csv.DictReader(io.StringIO(result.stdout.decode('utf-8')), delimiter='\t'):
            if row.get('level') != '5' or not row.get('text', '').strip():
                continue
            confidence = float(row['conf']) / 100
            if confidence < .5:
                continue
            key = tuple(row[k] for k in ('block_num', 'par_num', 'line_num'))
            lines.setdefault(key, []).append((row['text'], tuple(int(row[k]) for k in ('left', 'top', 'width', 'height')), confidence))
        result = []
        for words in lines.values():
            x0 = min(w[1][0] for w in words)
            y0 = min(w[1][1] for w in words)
            x1 = max(w[1][0]+w[1][2] for w in words)
            y1 = max(w[1][1]+w[1][3] for w in words)
            result.append(dict(text=' '.join(w[0] for w in words), bbox=(x0, y0, x1-x0, y1-y0),
                               confidence=sum(w[2] for w in words)/len(words)))
        return result


class PyMuPDFOCR:
    name = 'pymupdf-tesseract-subprocess'

    def __init__(self, tessdata, language='eng'):
        self.tessdata = Path(tessdata).resolve()
        self.language = language
        self.model_fingerprint = None

    def available(self):
        names = self.language.split('+')
        if any(not n or not all(ch.isalnum() or ch == '_' for ch in n) for n in names):
            return False
        paths = [self.tessdata/(name+'.traineddata') for name in names]
        if not all(p.is_file() for p in paths):
            return False
        self.model_fingerprint = hashlib.sha256(b''.join(hashlib.sha256(p.read_bytes()).digest() for p in paths)).hexdigest()
        return True

    def recognize(self, png, timeout):
        if not self.available():
            raise FileNotFoundError('ocr_traineddata_unavailable')
        result = subprocess.run([sys.executable, str(Path(__file__).with_name('ocr_worker.py')),
                                 '--tessdata', str(self.tessdata), '--language', self.language],
                                input=png, capture_output=True, timeout=timeout, check=True)
        records=[line[len('M2_OCR_RESULT:'):] for line in result.stdout.decode('utf-8').splitlines() if line.startswith('M2_OCR_RESULT:')]
        if len(records)!=1:raise ValueError('ocr_worker_protocol_error')
        return json.loads(records[0])


def overlap(left, right):
    x0, y0, x1, y1 = left
    a, b, c, d = right
    area = max(0, min(x1, c)-max(x0, a)) * max(0, min(y1, d)-max(y0, b))
    return area / max(1e-12, min((x1-x0)*(y1-y0), (c-a)*(d-b)))


def duplicate(text, bbox, native):
    normalized = lambda t: ''.join(t.lower().split())
    return any(overlap(bbox, region) > .5 and
               (normalized(text) in normalized(body) or SequenceMatcher(None, normalized(text), normalized(body)).ratio() > .85)
               for body, region in native if normalized(body))
