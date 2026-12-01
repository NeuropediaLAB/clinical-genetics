#!/usr/bin/env python3
"""Recover entry formatting from the original, text-layer PDFs.

The old Markdown files contain PDF line wraps and discard typography. We use
PDF font metadata and text blocks instead, while keeping the existing database
untouched. Figures and tables should still be checked against the linked PDF.
"""
import argparse
import json
import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path


OXFORD_PDF = '[Oxford Desk Reference Series] Helen Valerie Firth, Jane Alison Hurst - Oxford Desk Reference_ Clinical Genetics and Genomics (2017, Oxford University Press).pdf'
BEDSIDE_PDF = 'The Bedside Dysmorphologist.pdf'


def normalize_title(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text).casefold() if c.isalnum())


def clean(text):
    return re.sub(r'\s+', ' ', text.replace('\u200b', '').replace('\ufeff', '')).strip()


def join_lines(lines):
    result = ''
    for line in lines:
        line = clean(line)
        if not line:
            continue
        if result.endswith('\u00ad'):
            result = result[:-1] + line
        elif result.endswith('-'):
            result += line
        else:
            result += (' ' if result else '') + line
    return result


def is_title(line, book):
    spans = line['spans']
    if book == 1:
        return line['bbox'][1] > 55 and any('BoldConden' in s['font'] and abs(s['size'] - 13.5) < .1 for s in spans)
    return any(s['font'] == 'AdvP4C2CCD' and 11.8 < s['size'] < 13.1 for s in spans)


def line_text(line):
    return ''.join(s['text'] for s in line['spans'])


def title_text(lines, book):
    parts = []
    for line in lines:
        if is_title(line, book):
            parts.append(''.join(s['text'] for s in line['spans'] if book != 2 or s['font'] != 'AdvP48CC1F'))
    return join_lines(parts)


def get_type(line, book):
    spans = [s for s in line['spans'] if s['text'].strip()]
    if not spans:
        return 'empty', 0
    first = spans[0]
    text = clean(line_text(line))
    if book == 1:
        font = first['font']
        size = first['size']
        if size < 5:
            return 'empty', 0
        if size < 7.5:
            return 'source_text', 0
        if 'GillSansMTStd-Bold' in font and size >= 8.3:
            return 'heading', 2
        if 'MediumItal' in font and size >= 7.8:
            return 'heading', 3
    else:
        if first['font'] == 'AdvP472BA2':
            return 'heading', 2
    if re.match(r'^(?:[•●▪◦]|\(\d+\))\s*', text):
        return 'list_item', 0
    return 'paragraph', 0


def block_texts(block, book):
    """Turn PDF visual lines into semantic blocks, retaining section headings."""
    output = []
    pending = []
    pending_kind = None
    pending_level = None
    def flush():
        nonlocal pending, pending_kind, pending_level
        if pending:
            text = join_lines(pending)
            if text:
                item = {'type': pending_kind, 'text': text}
                if pending_kind == 'heading':
                    item['level'] = pending_level
                elif pending_kind == 'list_item':
                    item['depth'] = pending_level
                output.append(item)
        pending = []
        pending_kind = None
        pending_level = None

    for line in block.get('lines', []):
        kind, level = get_type(line, book)
        if kind in ('empty', 'small'):
            continue
        if kind == 'heading':
            if book == 2:
                flush()
                # Bold heading and body can share a single PDF line.
                title = ''.join(s['text'] for s in line['spans'] if s['font'] == 'AdvP472BA2')
                body = ''.join(s['text'] for s in line['spans'] if s['font'] != 'AdvP472BA2')
                title = clean(title)
                if title:
                    output.append({'type': 'heading', 'level': level, 'text': title})
                if clean(body):
                    pending_kind = 'paragraph'
                    pending.append(body)
            else:
                heading_spans = []
                body_spans = []
                seen_body = False
                for span in line['spans']:
                    if 'Book' in span['font'] and not 'BookItalic' in span['font']:
                        seen_body = True
                    (body_spans if seen_body else heading_spans).append(span['text'])
                if pending_kind != 'heading' or pending_level != level:
                    flush()
                    pending_kind = 'heading'
                    pending_level = level
                pending.append(''.join(heading_spans))
                if clean(''.join(body_spans)):
                    flush()
                    pending_kind = 'paragraph'
                    pending.append(''.join(body_spans))
        elif kind == 'source_text':
            if pending_kind != 'source_text':
                flush()
                pending_kind = 'source_text'
            pending.append(line_text(line))
        elif kind == 'list_item':
            flush()
            pending_kind = 'list_item'
            # Oxford's two columns have a 194pt offset; indented numbered
            # items begin about 7pt to the right of their parent bullet.
            x = line['bbox'][0]
            if x > 200:
                x -= 194.17
            pending_level = max(0, min(3, round((x - 55.27) / 7))) if book == 1 else 0
            pending.append(re.sub(r'^(?:[•●▪◦])\s*', '', line_text(line)))
        else:
            if pending_kind in ('heading', 'source_text'):
                flush()
            if not pending:
                pending_kind = 'paragraph'
            pending.append(line_text(line))
    flush()
    return output


def scan_pdf(path, book):
    import pymupdf
    document = pymupdf.open(path)
    topics = []
    current = None
    # The actual Oxford textbook starts at PDF page 58; Bedside starts at 13.
    start, end = (57, len(document)) if book == 1 else (12, 286)
    if book == 1:
        # The final appendix entry must not absorb the alphabetical index.
        index_pages = [page for level, title, page in document.get_toc() if title == 'Index']
        if index_pages:
            end = min(end, index_pages[0] - 1)
    for page_index in range(start, end):
        page = document[page_index]
        for block in page.get_text('dict')['blocks']:
            if 'lines' not in block:
                continue
            x0, y0, x1, y1 = block['bbox']
            if y0 < 55 and book == 1:
                continue
            if book == 2 and (y0 > 535 or x0 < 30):
                continue
            lines = block['lines']
            if any(is_title(line, book) for line in lines):
                title = title_text(lines, book)
                if title:
                    current = {'title': title, 'pdf_start': page_index + 1,
                               'pdf_end': page_index + 1, 'blocks': []}
                    topics.append(current)
                continue
            if current is None:
                continue
            blocks = block_texts(block, book)
            if not blocks:
                continue
            current['pdf_end'] = page_index + 1
            # Visual blocks at a column or page break may continue a paragraph.
            for item in blocks:
                # A figure/caption can intervene in a paragraph which resumes
                # in the next column or page. It is not a paragraph boundary.
                prev = next((b for b in reversed(current['blocks']) if b['type'] != 'source_text'), None)
                if (prev and prev['type'] in ('paragraph', 'list_item')
                        and item['type'] == 'paragraph'
                        and not re.search(r'[.!?。:;]$', prev['text'])
                        and item['text'][:1].islower()):
                    prev['text'] = join_lines([prev['text'], item['text']])
                else:
                    current['blocks'].append(item)
    document.close()
    return topics


def best_topic(row, topics):
    title = normalize_title(row['title'])
    exact = [t for t in topics if normalize_title(t['title']) == title]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        # Some titles occur in more than one chapter. Compare actual body text.
        legacy = normalize_title(row['content'][:300])
        return max(exact, key=lambda t: SequenceMatcher(None, legacy,
                   normalize_title(' '.join(b['text'] for b in t['blocks'])[:1200])).ratio())
    # Several database titles were cut short by the previous import. Require a
    # unique source title containing the entire old title, not a fuzzy guess.
    candidates = [t for t in topics if normalize_title(t['title']).startswith(title)]
    if len(candidates) == 1:
        return candidates[0]
    if len(title) >= 8:
        candidates = [t for t in topics if normalize_title(t['title']).endswith(title)]
        if len(candidates) == 1:
            return candidates[0]
    raise ValueError(f"Cannot uniquely match entry {row['id']}: {row['title']!r}")


def build_structure(root):
    import pymupdf
    root = Path(root)
    with sqlite3.connect(root / 'genetics_reference.db') as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('SELECT id, book_id, title, content FROM entries WHERE parent_id IS NOT NULL ORDER BY id').fetchall()
    docs = {1: scan_pdf(root / OXFORD_PDF, 1), 2: scan_pdf(root / BEDSIDE_PDF, 2)}
    with pymupdf.open(root / BEDSIDE_PDF) as bedside:
        chapters = [(page, int(title.split()[1])) for level, title, page in bedside.get_toc()
                    if title.startswith('Chapter ')]
    result = {}
    for row in rows:
        topic = best_topic(row, docs[row['book_id']])
        if not topic['blocks']:
            raise ValueError(f"No content for entry {row['id']}: {row['title']}")
        result[str(row['id'])] = {'title': topic['title'], 'book_id': row['book_id'],
                                  'pdf_start': topic['pdf_start'], 'pdf_end': topic['pdf_end'],
                                  'blocks': topic['blocks']}
        if row['book_id'] == 2:
            result[str(row['id'])]['chapter_number'] = max(number for page, number in chapters if page <= topic['pdf_start'])
    return result


def apply_structure(root, data, backup=True):
    """Apply recovered text/search metadata atomically, preserving original IDs."""
    from datetime import datetime
    from build_database import CHAPTER_MAP_BEDSIDE
    root = Path(root)
    db = sqlite3.connect(root / 'genetics_reference.db')
    old_ids = {str(row[0]) for row in db.execute('SELECT id FROM entries WHERE parent_id IS NOT NULL')}
    if set(data) != old_ids:
        db.close()
        raise ValueError('Structured content does not exactly match the entry IDs')
    if backup:
        folder = root / 'backups'
        folder.mkdir(exist_ok=True)
        path = folder / ('genetics_reference.before_format_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.db')
        with sqlite3.connect(path) as destination:
            db.backup(destination)
        print(f'Database backup: {path}')
    roots = {int(re.search(r'Chapter (\d+)', title)[1]): eid
             for eid, title in db.execute('SELECT id,title FROM entries WHERE book_id=2 AND parent_id IS NULL')}
    changed_parents = 0
    try:
        with db:
            for eid, entry in data.items():
                text = '\n\n'.join(b['text'] for b in entry['blocks'])
                page = f"PDF {entry['pdf_start']}–{entry['pdf_end']}"
                db.execute('UPDATE entries SET title=?, content=?, page_ref=?, source_page=? WHERE id=? AND book_id=?',
                           (entry['title'], text, page, entry['pdf_start'], int(eid), entry['book_id']))
                if entry['book_id'] == 2:
                    chapter = entry['chapter_number']
                    parent_id = roots[chapter]
                    old_parent = db.execute('SELECT parent_id FROM entries WHERE id=?', (eid,)).fetchone()[0]
                    changed_parents += old_parent != parent_id
                    db.execute('UPDATE entries SET parent_id=?,chapter=?,category=? WHERE id=?',
                               (parent_id, f'Chapter {chapter}', CHAPTER_MAP_BEDSIDE[str(chapter)][1], eid))
            db.execute("INSERT INTO entries_fts(entries_fts) VALUES('rebuild')")
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('SQLite integrity check failed')
    finally:
        db.close()
    print(f'Updated {len(data)} entries; corrected {changed_parents} chapter assignments; rebuilt FTS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='structured_entries.json')
    parser.add_argument('--apply', action='store_true', help='Update text, titles, chapters and full-text index after backing up the database')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    data = build_structure(root)
    target = root / args.output
    temporary = target.with_suffix(target.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temporary.replace(target)
    print(f'{len(data)} entries extracted to {target}')
    if args.apply:
        apply_structure(root, data)


if __name__ == '__main__':
    main()
