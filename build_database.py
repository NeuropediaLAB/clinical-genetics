#!/usr/bin/env python3
"""
Parsea los archivos .md de ambos libros y crea una base de datos SQLite
con todas las entradas organizadas jerárquicamente.

Correcciones aplicadas:
1. Oxford: ignora encabezados/pies de página como "XXX" solos al inicio de contenido.
2. Limpia números de página aislados del inicio del contenido.
3. Filtra términos de glossario que no son temas reales.
4. Bibliografía incluida en el mismo registro del tema.
"""

import re
import sqlite3
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def create_database(db_path):
    conn = sqlite3.connect(db_path)
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS books (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        source_file TEXT NOT NULL
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        parent_id INTEGER,
        category TEXT,
        chapter TEXT,
        section TEXT,
        content TEXT,
        page_ref TEXT,
        source_page INTEGER,
        bibliography TEXT,
        FOREIGN KEY (book_id) REFERENCES books(id),
        FOREIGN KEY (parent_id) REFERENCES entries(id)
    )''')

    c.execute('''CREATE INDEX IF NOT EXISTS idx_entries_title ON entries(title)''')
    c.execute('''CREATE INDEX IF NOT EXISTS idx_entries_category ON entries(category)''')
    c.execute('''CREATE INDEX IF NOT EXISTS idx_entries_parent ON entries(parent_id)''')
    c.execute('''CREATE INDEX IF NOT EXISTS idx_entries_book ON entries(book_id)''')
    
    c.execute('DROP TABLE IF EXISTS entries_fts')
    c.execute('''CREATE VIRTUAL TABLE entries_fts USING fts5(
        title, content, bibliography,
        content=entries,
        content_rowid=id
    )''')

    conn.commit()
    return conn


def clean_text(text):
    if not text:
        return ""
    text = re.sub(r'(\w)-\n\s*(\w)', r'\1\2', text)
    text = re.sub(r'[ \t\u00a0]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    lines = [line.rstrip() for line in text.split('\n')]
    return '\n'.join(lines).strip()


def insert_entry(conn, book_id, title, parent_id, category, chapter, section, content, page_ref, source_page, bibliography="", min_content=15):
    content = clean_text(content) if content else ""
    if not content or len(content) < min_content:
        return None
    bibliography = clean_text(bibliography) if bibliography else ""

    c = conn.cursor()
    c.execute('''INSERT INTO entries (book_id, title, parent_id, category, chapter, section, content, page_ref, source_page, bibliography)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
              (book_id, title, parent_id, category, chapter, section, content, page_ref, source_page, bibliography))
    entry_id = c.lastrowid
    
    try:
        c.execute('INSERT INTO entries_fts (rowid, title, content, bibliography) VALUES (?, ?, ?, ?)',
                  (entry_id, title, content, bibliography))
    except Exception:
        pass
    
    conn.commit()
    return entry_id


# ═══════════════════════════════════════════════════════════
# PARSER: Oxford Clinical Genetics and Genomics
# ═══════════════════════════════════════════════════════════

CHAPTER_MAP_OXFORD = {
    "1": ("Introduction", "Introduction"),
    "2": ("Clinical approach", "Clinical approach"),
    "3": ("Common consultations", "Common consultations"),
    "4": ("Cancer", "Cancer"),
    "5": ("Chromosomes", "Chromosomes"),
    "6": ("Pregnancy and fertility", "Pregnancy and fertility"),
}

CHAPTER_START_PAGES = {
    1: 1,
    2: 53,
    3: 333,
    4: 541,
    5: 623,
    6: 703,
}


def get_chapter_for_book_page(book_page):
    best_chapter = "2"
    for ch_num, start_page in sorted(CHAPTER_START_PAGES.items(), key=lambda x: x[1], reverse=True):
        if book_page >= start_page:
            best_chapter = str(ch_num)
            break
    return best_chapter


def is_glossary_term(title_raw):
    """Determina si un título es un término de glosario y no un tema real.
    
    SOLO filtra términos genuinos de glosario:
    - Palabras individuales muy cortas (< 4 letras)
    - Siglas de 1-3 letras tipo "DNA", "RNA", "PCR"
    - Términos con caracteres no estándar en posición extraña
    
    NO filtra temas médicos reales aunque tengan palabras cortas.
    """
    words = title_raw.split()
    
    # Si el título tiene menos de 3 palabras y es corto, probablemente es glossary
    if len(words) <= 2 and len(title_raw) < 12:
        return True
    
    # Todas las palabras son siglas de 1-3 letras mayúsculas
    if len(words) >= 2 and all(len(w) <= 3 and w.isupper() for w in words):
        return True
    
    # Una sola palabra muy corta (< 4 letras)
    if len(words) == 1 and len(words[0]) < 4:
        return True
    
    return False


def parse_oxford(conn, md_path):
    print("=" * 60)
    print("PARSEANDO: Oxford Clinical Genetics and Genomics")
    print("=" * 60)

    with open(md_path, 'r', encoding='utf-8') as f:
        content = f.read()

    pages = content.split('\n--- Page ')
    print(f"  Páginas totales: {len(pages)}")

    c = conn.cursor()
    c.execute("SELECT id FROM books WHERE source_file = ?", ("oxford_clinical_genetics_genomics.md",))
    row = c.fetchone()
    if not row:
        c.execute("INSERT INTO books (name, source_file) VALUES (?, ?)",
                  ("Oxford Desk Reference: Clinical Genetics and Genomics (2nd Ed.)",
                   "oxford_clinical_genetics_genomics.md"))
        book_id = c.lastrowid
    else:
        book_id = row[0]

    chapter_parents = {}
    for num, (name, cat) in CHAPTER_MAP_OXFORD.items():
        c.execute('''INSERT INTO entries (book_id, title, parent_id, category, chapter, section, content, page_ref, source_page)
                     VALUES (?, ?, NULL, ?, '', '', '', ?, 0)''',
                  (book_id, f"Chapter {num}: {name}", f"Chapter {num}", f"ch_{num}_toc"))
        chapter_parents[num] = c.lastrowid
        print(f"  Cap. {num}: {name} -> id={chapter_parents[num]}")
    conn.commit()

    title_pattern = re.compile(r'^(\d{3})\s+(?:[–—]\s+)?([A-Z][A-ZÀ-Ž\s\-–—\'\.\u2013\u2014]{8,100})$')
    
    skip_terms = ['table ', 'figure ', 'plate ', 'copyright', 'references',
                 'expert adviser', 'brief contents', 'detailed contents', 
                 'system-based', 'appendix']
    
    title_markers = []
    
    for page_idx, page in enumerate(pages):
        lines = page.split('\n')
        for line_idx, line in enumerate(lines):
            stripped = line.strip()
            match = title_pattern.match(stripped)
            if match:
                book_page = int(match.group(1))
                title_raw = match.group(2).strip()
                
                if any(term in title_raw.lower() for term in skip_terms):
                    continue
                
                # Ignorar si la línea anterior es solo un número pequeño (encabezado de página)
                if line_idx > 0:
                    prev_line = lines[line_idx - 1].strip()
                    if re.match(r'^\d{1,3}$', prev_line):
                        continue
                
                # Ignorar términos de glosario (palabras cortas, siglas)
                if is_glossary_term(title_raw):
                    continue
                
                title_markers.append((page_idx, line_idx, book_page, title_raw))
    
    print(f"\n  Encontrados {len(title_markers)} marcadores de título válidos")
    
    seen_titles = set()
    entries_created = 0
    entries_by_chapter = {k: 0 for k in CHAPTER_MAP_OXFORD.keys()}
    
    for i, (start_page_idx, start_line_idx, book_page, title_raw) in enumerate(title_markers):
        title_normalized = title_raw.title()
        
        if i + 1 < len(title_markers):
            end_page_idx, end_line_idx, _, _ = title_markers[i + 1]
        else:
            end_page_idx = len(pages) - 1
            end_line_idx = 99999
        
        content_lines = []
        current_page_idx = start_page_idx
        current_line_idx = start_line_idx + 1
        
        while current_page_idx <= end_page_idx:
            page_lines = pages[current_page_idx].split('\n')
            
            line_start = current_line_idx if current_page_idx == start_page_idx else 0
            line_end = min(end_line_idx, len(page_lines)) if current_page_idx == end_page_idx else len(page_lines)
            
            for li in range(line_start, line_end):
                line = page_lines[li].strip()
                if not line:
                    continue
                
                if title_pattern.match(line):
                    break
                
                content_lines.append(line)
            
            current_page_idx += 1
        
        full_content = '\n'.join(content_lines)
        
        if not full_content or len(full_content) < 30:
            continue
        
        # Separar bibliografía del contenido principal
        bibliography = ""
        main_content = full_content
        
        ref_match = re.search(r'(References?\n.*?)(?=Expert adviser|See also|Support group|Copyright|\Z)', full_content, re.DOTALL | re.IGNORECASE)
        if ref_match:
            ref_text = ref_match.group(1).strip()
            ref_lines = [l.strip() for l in ref_text.split('\n') if l.strip()]
            if len(ref_lines) >= 2:
                bib_lines = []
                for rl in ref_lines:
                    if rl.startswith(('Expert adviser:', 'See also:', 'Support group:')):
                        break
                    if not rl.startswith('Copyright'):
                        bib_lines.append(rl)
                if len(bib_lines) >= 2:
                    bibliography = '\n'.join(bib_lines)
                    main_content = full_content[:ref_match.start()].strip()
        
        # Limpiar números de página aislados al inicio del contenido
        # Ejemplo: "100\nPrenatal diagnosis..." → "Prenatal diagnosis..."
        # El primer elemento puede ser el número de página repetido
        temp_lines = main_content.split('\n')
        cleaned_lines = []
        
        # Remover primera línea si es solo un número de 3 dígitos
        first_line = temp_lines[0].strip() if temp_lines else ""
        if re.match(r'^\d{3}$', first_line):
            # Esta es un número de página del libro, saltarla
            remaining_lines = temp_lines[1:]
        else:
            remaining_lines = temp_lines
        
        for cl in remaining_lines:
            cleaned_lines.append(cl)
        
        main_content = '\n'.join(cleaned_lines).strip()
        
        # Re-verificar mínimo después de limpieza
        if not main_content or len(main_content) < 30:
            continue
        
        chapter_num = get_chapter_for_book_page(book_page)
        
        if title_normalized in seen_titles:
            continue
        
        seen_titles.add(title_normalized)
        
        category = CHAPTER_MAP_OXFORD.get(chapter_num, ('General', ''))[0]
        
        eid = insert_entry(conn, book_id, title_normalized, chapter_parents.get(chapter_num, chapter_parents["2"]),
                          category, f"Chapter {chapter_num}", "",
                          main_content[:20000], f"oxford_p{book_page}", book_page, bibliography)
        if eid:
            entries_created += 1
            ch_key = str(chapter_num)
            entries_by_chapter[ch_key] = entries_by_chapter.get(ch_key, 0) + 1
    
    print(f"  Total Oxford entries creadas: {entries_created}")
    for ch in sorted(entries_by_chapter.keys(), key=lambda x: int(x)):
        print(f"    Chapter {ch}: {entries_by_chapter[ch]} entradas")
    
    return entries_created


# ═══════════════════════════════════════════════════════════
# PARSER: The Bedside Dysmorphologist
# ═══════════════════════════════════════════════════════════

CHAPTER_MAP_BEDSIDE = {
    "1": ("The Skull", "Skull Features"),
    "2": ("The Face", "Face Features"),
    "3": ("The Eye and Related Structures", "Eye Features"),
    "4": ("The Ear", "Ear Features"),
    "5": ("The Mouth and Oral Cavity", "Mouth Features"),
    "6": ("The Neck", "Neck Features"),
    "7": ("The Chest", "Chest Features"),
    "8": ("The Abdomen and Perineum", "Abdomen Features"),
    "9": ("The Hands", "Hand Features"),
    "10": ("The Feet", "Foot Features"),
    "11": ("The Limbs", "Limb Features"),
    "12": ("The Nails, Hair, and Skin", "Skin Features"),
}

SECTION_BOUNDS = {
    1: (0, 9),
    2: (9, 22),
    3: (22, 39),
    4: (39, 47),
    5: (47, 57),
    6: (57, 66),
    7: (66, 74),
    8: (74, 83),
    9: (83, 95),
    10: (95, 103),
    11: (103, 113),
    12: (113, 130),
}


def parse_bedside_dysmorphologist(conn, md_path):
    print("\n" + "=" * 60)
    print("PARSEANDO: The Bedside Dysmorphologist")
    print("=" * 60)

    with open(md_path, 'r', encoding='utf-8') as f:
        content = f.read()

    pages = content.split('\n--- Page ')
    print(f"  Páginas totales: {len(pages)}")

    c = conn.cursor()
    c.execute("SELECT id FROM books WHERE source_file = ?", ("the_bedside_dysmorphologist.md",))
    row = c.fetchone()
    if not row:
        c.execute("INSERT INTO books (name, source_file) VALUES (?, ?)",
                  ("The Bedside Dysmorphologist - William Reardon (2008)",
                   "the_bedside_dysmorphologist.md"))
        book_id = c.lastrowid
    else:
        book_id = row[0]

    chapter_parents = {}
    for num, (name, area) in CHAPTER_MAP_BEDSIDE.items():
        c.execute('''INSERT INTO entries (book_id, title, parent_id, category, chapter, section, content, page_ref, source_page)
                     VALUES (?, ?, NULL, ?, '', '', '', ?, 0)''',
                  (book_id, f"Chapter {num}: {name}", f"Chapter {num}", f"ch_{num}_toc"))
        chapter_parents[num] = c.lastrowid
        print(f"  Cap. {num}: {name} -> id={chapter_parents[num]}")
    conn.commit()

    full_text = '\n'.join(pages)
    
    rec_pattern = re.compile(r'Recognizing the Sign\s+(.+?)$', re.MULTILINE | re.IGNORECASE)
    
    seen_titles = set()
    entries_created = 0
    entries_by_chapter = {k: 0 for k in CHAPTER_MAP_BEDSIDE.keys()}
    
    all_matches = list(rec_pattern.finditer(full_text))
    print(f"\n  Matches encontrados: {len(all_matches)}")
    
    section_count = 0
    
    for i, match in enumerate(all_matches):
        recognized_text = match.group(1).strip()
        
        before_text = full_text[:match.start()]
        before_lines = before_text.split('\n')
        
        header = None
        for bl in reversed(before_lines):
            bl = bl.strip()
            if bl and not bl.startswith('Figure') and not bl.startswith('Copyright') and \
               not bl.startswith('---') and not bl.startswith('Chapter') and \
               len(bl) > 3 and len(bl) < 100 and not bl.startswith('Page'):
                header = bl
                break
        
        if not header or header in seen_titles:
            continue
        
        skip_prefixes = ['Figure', 'Table', 'Plate', 'Copyright', 'Published', 'Page', 'Chapter', 'Contents', 'Preface', 'Acknowledgments']
        if any(header.startswith(w) for w in skip_prefixes):
            continue
        
        after_text = full_text[match.end():]
        
        if i + 1 < len(all_matches):
            next_start = all_matches[i + 1].start()
            block_content = after_text[:next_start - match.start()]
        else:
            block_content = after_text
        
        content_parts = []
        for line in block_content.split('\n'):
            line = line.strip()
            if line and not line.startswith('Figure') and not line.startswith('Copyright') and \
               not line.startswith('---') and not line.startswith('Page'):
                content_parts.append(line)
        
        full_content = '\n'.join(content_parts)
        
        bibliography = ""
        main_content = full_content
        
        ref_match = re.search(r'(References?\n.*?)(?=\Z)', full_content, re.DOTALL | re.IGNORECASE)
        if ref_match:
            ref_text = ref_match.group(1).strip()
            if len(ref_text) > 30:
                ref_lines = [l.strip() for l in ref_text.split('\n') if l.strip()]
                if len(ref_lines) >= 2:
                    bib_lines = []
                    for rl in ref_lines:
                        if not rl.startswith('Copyright'):
                            bib_lines.append(rl)
                    if len(bib_lines) >= 2:
                        bibliography = '\n'.join(bib_lines)
                        main_content = full_content[:ref_match.start()].strip()
        
        if not main_content or len(main_content) < 50:
            continue
        
        chapter_num = None
        for ch_num, (start, end) in SECTION_BOUNDS.items():
            if start <= section_count < end:
                chapter_num = str(ch_num)
                break
        
        if not chapter_num:
            chapter_num = "1"
        
        area_name = CHAPTER_MAP_BEDSIDE.get(chapter_num, ('Unknown', 'Unknown'))[1]
        
        seen_titles.add(header)
        eid = insert_entry(conn, book_id, header, chapter_parents.get(chapter_num),
                          area_name, f"Chapter {chapter_num}", "",
                          main_content[:20000], f"bedside_p{section_count + 1}", section_count + 1, bibliography)
        if eid:
            entries_created += 1
            ch_int = int(chapter_num)
            entries_by_chapter[ch_int] = entries_by_chapter.get(ch_int, 0) + 1
        
        section_count += 1
    
    print(f"  Secciones detectadas: {section_count}")
    print(f"  Total Bedside Dysmorphologist entries: {entries_created}")
    for ch in sorted(entries_by_chapter.keys(), key=lambda x: int(x)):
        print(f"    Chapter {ch}: {entries_by_chapter[ch]} entradas")
    
    return entries_created


# ═══════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════

def main():
    db_path = os.path.join(BASE_DIR, 'genetics_reference.db')
    
    if os.path.exists(db_path):
        os.remove(db_path)
        print("Old database removed.")
    
    print("Creating database...")
    conn = create_database(db_path)
    
    oxford_md = os.path.join(BASE_DIR, 'oxford_clinical_genetics_genomics.md')
    bedside_md = os.path.join(BASE_DIR, 'the_bedside_dysmorphologist.md')
    
    if os.path.exists(oxford_md):
        parse_oxford(conn, oxford_md)
    else:
        print(f"Warning: {oxford_md} not found, skipping Oxford parsing.")
    
    if os.path.exists(bedside_md):
        parse_bedside_dysmorphologist(conn, bedside_md)
    else:
        print(f"Warning: {bedside_md} not found, skipping Bedside Dysmorphologist parsing.")
    
    # Summary
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM entries")
    total = c.fetchone()[0]
    
    c.execute("SELECT b.name, COUNT(e.id) FROM entries e JOIN books b ON e.book_id = b.id GROUP BY b.id")
    for row in c.fetchall():
        print(f"\n  {row[0][:60]}: {row[1]} entries")
    
    c.execute("SELECT DISTINCT category FROM entries ORDER BY category")
    categories = [row[0] for row in c.fetchall()]
    print(f"\n  Categories: {len(categories)}")
    for cat in categories[:30]:
        count_c = conn.cursor()
        count_c.execute("SELECT COUNT(*) FROM entries WHERE category = ?", (cat,))
        print(f"    - {cat}: {count_c.fetchone()[0]}")
    
    # Verify parent-child relationships
    c.execute("SELECT COUNT(*) FROM entries WHERE parent_id IS NOT NULL")
    with_parent = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM entries WHERE parent_id IS NULL")
    without_parent = c.fetchone()[0]
    print(f"\n  Hierarchical check:")
    print(f"    With parent_id: {with_parent}")
    print(f"    Root entries: {without_parent}")
    
    # Check children distribution for Oxford chapters
    print("\n  Oxford chapter children:")
    c.execute("""SELECT e.title, COUNT(e2.id) as cnt 
                 FROM entries e 
                 LEFT JOIN entries e2 ON e2.parent_id = e.id 
                 WHERE e.book_id = 1 AND e.parent_id IS NULL
                 GROUP BY e.id 
                 ORDER BY cnt DESC""")
    for row in c.fetchall():
        print(f"    {row[0]}: {row[1]} children")
    
    # Check Bedside chapter children
    print("\n  Bedside chapter children:")
    c.execute("""SELECT e.title, COUNT(e2.id) as cnt 
                 FROM entries e 
                 LEFT JOIN entries e2 ON e2.parent_id = e.id 
                 WHERE e.book_id = 2 AND e.parent_id IS NULL
                 GROUP BY e.id 
                 ORDER BY cnt DESC""")
    for row in c.fetchall():
        print(f"    {row[0]}: {row[1]} children")
    
    # Content stats
    c.execute("SELECT MIN(LENGTH(content)), MAX(LENGTH(content)), AVG(LENGTH(content)), COUNT(*) FROM entries WHERE LENGTH(content) > 0")
    stats = c.fetchone()
    if stats[0] is not None:
        print(f"\n  Content lengths: min={stats[0]}, max={stats[1]}, avg={stats[2]:.0f}, with_content={stats[3]}")
    else:
        print("\n  No entries with content yet.")
    
    # Bibliography stats
    c.execute("SELECT COUNT(*) FROM entries WHERE LENGTH(bibliography) > 0")
    with_bib = c.fetchone()[0]
    print(f"  Entries with bibliography: {with_bib}")
    
    # FTS count
    try:
        c.execute("SELECT COUNT(*) FROM entries_fts")
        fts_count = c.fetchone()[0]
        print(f"  FTS entries: {fts_count}")
    except Exception as e:
        print(f"  FTS: Error - {e}")
    
    # Show some sample entries
    print("\n  Sample Oxford entries (first 10 by page):")
    c.execute("""SELECT e.id, e.title, e.page_ref, e.chapter, e.content, LENGTH(e.bibliography) as blen
                 FROM entries e WHERE e.book_id = 1 AND e.parent_id IS NOT NULL 
                 ORDER BY CAST(SUBSTR(e.page_ref, 8) AS INTEGER) LIMIT 10""")
    for row in c.fetchall():
        clen = len(row[4]) if row[4] else 0
        print(f"    [{row[0]}] {row[1]} (pg:{row[2]}, ch:{row[3]})")
        print(f"         content={clen} chars, bib={row[5]} chars")
        preview = row[4][:150] if row[4] else 'N/A'
        print(f"         preview: {preview}...")
    
    print("\n  Sample Bedside entries (first 5):")
    c.execute("""SELECT e.id, e.title, e.page_ref, e.chapter, e.content, LENGTH(e.bibliography) as blen
                 FROM entries e WHERE e.book_id = 2 AND e.parent_id IS NOT NULL 
                 ORDER BY CAST(SUBSTR(e.page_ref, 8) AS INTEGER) LIMIT 5""")
    for row in c.fetchall():
        clen = len(row[4]) if row[4] else 0
        print(f"    [{row[0]}] {row[1]} (pg:{row[2]}, ch:{row[3]})")
        print(f"         content={clen} chars, bib={row[5]} chars")
        preview = row[4][:150] if row[4] else 'N/A'
        print(f"         preview: {preview}...")
    
    # Check for very short content entries (should be minimal now)
    print("\n  Entries with VERY SHORT content (< 200 chars):")
    c.execute("""SELECT e.title, e.book_id, e.category, LENGTH(e.content) 
                 FROM entries e 
                 WHERE LENGTH(e.content) > 0 AND LENGTH(e.content) < 200
                 ORDER BY LENGTH(e.content) LIMIT 10""")
    for row in c.fetchall():
        book_name = "Oxford" if row[1] == 1 else "Bedside"
        print(f"    [{book_name}] \"{row[0]}\" ({row[3]} chars) - {row[2]}")
    
    # Full example entries
    print("\n  === FULL EXAMPLE: Oxford entry ===")
    c.execute("""SELECT e.title, e.content, e.bibliography, LENGTH(e.content) as clen, LENGTH(e.bibliography) as blen
                 FROM entries e WHERE e.book_id = 1 AND e.parent_id IS NOT NULL 
                 ORDER BY CAST(SUBSTR(e.page_ref, 8) AS INTEGER) LIMIT 1""")
    row = c.fetchone()
    if row:
        print(f"Title: {row[0]}")
        print(f"Content length: {row[3]} chars")
        print(f"Bibliography length: {row[4]} chars")
        print(f"First 600 chars of content:")
        print(row[1][:600])
        if row[4] > 0:
            print(f"\nBibliography:")
            print(row[2][:600])
    
    print("\n  === FULL EXAMPLE: Bedside entry ===")
    c.execute("""SELECT e.title, e.content, e.bibliography, LENGTH(e.content) as clen, LENGTH(e.bibliography) as blen
                 FROM entries e WHERE e.book_id = 2 AND e.parent_id IS NOT NULL 
                 ORDER BY CAST(SUBSTR(e.page_ref, 8) AS INTEGER) LIMIT 1""")
    row = c.fetchone()
    if row:
        print(f"Title: {row[0]}")
        print(f"Content length: {row[3]} chars")
        print(f"Bibliography length: {row[4]} chars")
        print(f"First 600 chars of content:")
        print(row[1][:600])
        if row[4] > 0:
            print(f"\nBibliography:")
            print(row[2][:600])
    
    # Verify no page numbers at start of content
    print("\n  Checking for page numbers at content start...")
    c.execute("""SELECT e.id, e.title, substr(e.content, 1, 50)
                 FROM entries e WHERE e.book_id = 1 AND e.parent_id IS NOT NULL
                 LIMIT 20""")
    bad_pages = 0
    for row in c.fetchall():
        content_preview = row[2]
        if re.match(r'^\d{3}\n', content_preview):
            bad_pages += 1
            print(f"    ISSUE [{row[0]}] {row[1]}: starts with page number: '{content_preview[:30]}'")
    if bad_pages == 0:
        print("    OK - No page numbers at content start")
    
    conn.close()
    # Restore semantic paragraphs/headings from PDF typography, not the
    # line-wrapped legacy Markdown, after every database regeneration.
    import subprocess
    import sys
    subprocess.run([sys.executable, os.path.join(BASE_DIR, 'structured_entries.py'), '--apply'], check=True)
    print(f"\n{'='*60}")
    print(f"Database created: {db_path}")
    print(f"Total entries: {total}")
    print(f"{'='*60}")


if __name__ == '__main__':
    main()
