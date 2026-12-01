import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from structured_entries import join_lines, normalize_title, build_structure

ROOT = Path(__file__).resolve().parent

class FormattingTests(unittest.TestCase):
    def test_wrapped_lines_and_soft_hyphens(self):
        self.assertEqual(join_lines(['A long para\u00ad', 'graph continues', 'on this line.']),
                         'A long paragraph continues on this line.')
        self.assertEqual(join_lines(['A well-', 'known syndrome.']), 'A well-known syndrome.')
        self.assertEqual(join_lines(['First line', 'continues here.']), 'First line continues here.')

    def test_matching_ignores_typographic_spacing(self):
        self.assertEqual(normalize_title('Cleft lip and\u00a0palate'), normalize_title('Cleft Lip And Palate'))

class OriginalDocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = build_structure(ROOT)

    def test_oxford_clinical_hierarchy_and_paragraphs(self):
        cleft = self.entries['8']
        self.assertEqual(cleft['pdf_start'], 159)
        self.assertEqual(cleft['pdf_end'], 162)
        blocks = cleft['blocks']
        titles = [(b['level'], b['text']) for b in blocks if b['type'] == 'heading']
        self.assertIn((2, 'Clinical approach'), titles)
        self.assertIn((3, 'History: key points'), titles)
        first = next(b['text'] for b in blocks if b['type'] == 'paragraph')
        self.assertTrue(first.startswith('The development of the facial structures requires migration'), first)
        self.assertNotIn('\n', first)
        self.assertTrue(any(b['type'] == 'list_item' for b in blocks))

    def test_bedside_recovers_first_sentence_and_headings(self):
        entry = self.entries['151']
        self.assertEqual(entry['pdf_start'], 14)
        texts = ' '.join(b['text'] for b in entry['blocks'])
        self.assertIn('Plagiocephaly signiﬁes asymmetry of the skull', texts)
        titles = [b['text'] for b in entry['blocks'] if b['type'] == 'heading']
        self.assertIn('Recognizing the Sign', titles)
        self.assertIn('Establishing a Differential Diagnosis', titles)

    def test_paragraph_continues_across_figure_and_page_boundary(self):
        paragraphs = [b['text'] for b in self.entries['8']['blocks'] if b['type'] == 'paragraph']
        self.assertTrue(any('micrognathia is present at the time that palate fusion' in p for p in paragraphs))
        self.assertTrue(any('significant upper airway obstruction may require nasogastric feeding' in b['text']
                            for b in self.entries['8']['blocks'] if b['type'] == 'list_item'))

    def test_wrapped_headings_and_nested_items(self):
        blocks = self.entries['7']['blocks']
        headings = [b['text'] for b in blocks if b['type'] == 'heading']
        self.assertIn('Natural history and further management (preventative measures)', headings)
        self.assertNotIn('(preventative measures)', headings)
        self.assertTrue(any(b.get('depth') == 1 for b in blocks if b['type'] == 'list_item'))

    def test_last_oxford_entry_does_not_absorb_book_index(self):
        last = max((e for e in self.entries.values() if e['book_id'] == 1), key=lambda e: e['pdf_start'])
        self.assertLess(last['pdf_end'], 920)
        self.assertNotIn('Zika virus', ' '.join(b['text'] for b in last['blocks']))

    def test_source_chapter_assignments(self):
        self.assertEqual(self.entries['230']['chapter_number'], 9)
        self.assertEqual(self.entries['213']['chapter_number'], 7)
        self.assertEqual(self.entries['228']['chapter_number'], 8)

    def test_database_migration_preserves_ids_and_rebuilds_search(self):
        from structured_entries import apply_structure
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as directory:
            path = Path(directory)
            with sqlite3.connect(ROOT / 'genetics_reference.db') as original:
                with sqlite3.connect(path / 'genetics_reference.db') as copy:
                    original.backup(copy)
            apply_structure(path, self.entries, backup=False)
            with sqlite3.connect(path / 'genetics_reference.db') as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM entries').fetchone()[0], 280)
                self.assertEqual(db.execute('SELECT parent_id FROM entries WHERE id=230').fetchone()[0], 147)
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                matches = db.execute("SELECT rowid FROM entries_fts WHERE entries_fts MATCH 'Plagiocephaly'").fetchall()
                self.assertIn((151,), matches)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM entries WHERE category='Glossary'").fetchone()[0], 0)

    def test_no_silent_entry_loss(self):
        self.assertEqual(len(self.entries), 262)
        for eid, entry in self.entries.items():
            self.assertGreater(len(entry['blocks']), 0, eid)
            self.assertGreaterEqual(entry['pdf_end'], entry['pdf_start'], eid)

if __name__ == '__main__':
    unittest.main()
