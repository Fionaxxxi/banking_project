"""Private OCR subprocess. Bounded parent process controls bytes and timeout."""
import argparse
import json
import sys
import fitz


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tessdata', required=True)
    parser.add_argument('--language', default='eng')
    args = parser.parse_args()
    png = sys.stdin.buffer.read(32_000_001)
    if len(png) > 32_000_000:
        raise ValueError('ocr_input_byte_limit')
    pix = fitz.Pixmap(png)
    if pix.width * pix.height > 12_000_000:
        raise ValueError('ocr_input_pixel_limit')
    data = pix.pdfocr_tobytes(language=args.language, tessdata=args.tessdata)
    lines = {}
    with fitz.open(stream=data, filetype='pdf') as document:
        page = document[0]
        for x0, y0, x1, y1, text, block, line, word in page.get_text('words'):
            lines.setdefault((block, line), []).append((text, x0, y0, x1, y1))
        result = []
        for words in lines.values():
            x0 = min(w[1] for w in words)/page.rect.width*pix.width
            y0 = min(w[2] for w in words)/page.rect.height*pix.height
            x1 = max(w[3] for w in words)/page.rect.width*pix.width
            y1 = max(w[4] for w in words)/page.rect.height*pix.height
            tokens=[dict(text=w[0],bbox=[w[1]/page.rect.width*pix.width,w[2]/page.rect.height*pix.height,
                    (w[3]-w[1])/page.rect.width*pix.width,(w[4]-w[2])/page.rect.height*pix.height]) for w in words]
            result.append(dict(text=' '.join(w[0] for w in words), bbox=[x0, y0, x1-x0, y1-y0], confidence=None,tokens=tokens))
    print('M2_OCR_RESULT:'+json.dumps(result))


if __name__ == '__main__':
    main()
