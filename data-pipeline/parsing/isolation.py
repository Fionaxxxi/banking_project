"""Hard process deadlines for native parsers and each PDF page."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from models.document import Document
from parsing.contracts import ParseResult


class ParseProcessError(ValueError):
    def __init__(self,code):
        self.code=code
        super().__init__(code)


def parse_isolated(path, request, previews, tessdata=None):
    with tempfile.TemporaryDirectory(prefix='parse-control-') as directory:
        root = Path(directory)
        (root/'request.json').write_text(request.model_dump_json(), encoding='utf-8')
        args = [sys.executable, str(Path(__file__).with_name('worker.py')), '--source', str(path),
                '--request', str(root/'request.json'), '--output', str(root/'output.json'),
                '--previews', str(previews)]
        if tessdata:
            args += ['--tessdata', str(tessdata)]
        try:
            subprocess.run(args, check=True, capture_output=True, timeout=request.budget.timeout_seconds+2)
        except subprocess.TimeoutExpired as exc:
            raise ParseProcessError('parse_timeout') from exc
        except subprocess.CalledProcessError as exc:
            raise ParseProcessError('parser_process_failed') from exc
        data = json.loads((root/'output.json').read_text(encoding='utf-8'))
        if data.get('error_code'):raise ParseProcessError(data['error_code'])
        return Document.model_validate(data['document']), ParseResult.model_validate(data['result'])


def extract_page(path, request, previews, page_number, timeout, tessdata=None):
    with tempfile.TemporaryDirectory(prefix='parse-page-') as directory:
        root = Path(directory)
        (root/'request.json').write_text(request.model_dump_json(), encoding='utf-8')
        args = [sys.executable, str(Path(__file__).with_name('worker.py')), '--source', str(path),
                '--request', str(root/'request.json'), '--output', str(root/'output.json'),
                '--previews', str(previews), '--page', str(page_number)]
        if tessdata:
            args += ['--tessdata', str(tessdata)]
        subprocess.run(args, check=True, capture_output=True, timeout=timeout)
        data=json.loads((root/'output.json').read_text(encoding='utf-8'))
        if data.get('error_code'):raise ParseProcessError(data['error_code'])
        return data
