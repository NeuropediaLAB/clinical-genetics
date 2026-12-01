#!/usr/bin/env python3
"""Servidor HTTP para la base de datos genética + endpoints API jerárquica."""

import json
import sqlite3
import os
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote
from functools import lru_cache

from structured_entries import OXFORD_PDF, BEDSIDE_PDF, normalize_title

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get('DATA_DIR', BASE_DIR)
PUBLIC_DIR = os.environ.get('PUBLIC_DIR', BASE_DIR)
DB_PATH = os.path.join(DATA_DIR, 'genetics_reference.db')
STRUCTURE_PATH = os.path.join(DATA_DIR, 'structured_entries.json')
PUBLIC_FILES = {'index.html', OXFORD_PDF, BEDSIDE_PDF}


@lru_cache(maxsize=1)
def _read_structure(mtime_ns):
    with open(STRUCTURE_PATH, encoding='utf-8') as source:
        return json.load(source)


def get_structure(entry):
    try:
        structured = _read_structure(os.stat(STRUCTURE_PATH).st_mtime_ns).get(str(entry['id']))
    except (OSError, ValueError):
        return None
    if not structured or structured['book_id'] != entry['book_id']:
        return None
    original = normalize_title(entry['title'])
    recovered = normalize_title(structured['title'])
    if not (original == recovered or recovered.startswith(original) or recovered.endswith(original)):
        return None
    return structured


class APIHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        # Serve only the UI and source PDFs, never database/code/backups.
        from urllib.parse import unquote
        requested = unquote(urlparse(self.path).path)
        if requested not in {'/', *('/' + name for name in PUBLIC_FILES)}:
            self.send_error(404, 'File not found')
            return None
        return super().send_head()

    
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        
        # API endpoints
        if path == '/api/books':
            self._json_response(self._get_books())
        elif path == '/api/stats':
            self._json_response(self._get_stats())
        elif path.startswith('/api/book/') and path.endswith('/chapters'):
            parts = [p for p in path.split('/') if p]
            # /api/book/1/chapters -> parts = ['api', 'book', '1', 'chapters']
            book_id = int(parts[2])
            self._json_response(self._get_book_chapters(book_id))
        elif path.startswith('/api/chapter/') and path.endswith('/entries'):
            parts = [p for p in path.split('/') if p]
            # /api/chapter/2/entries -> parts = ['api', 'chapter', '2', 'entries']
            chapter_id = int(parts[2])
            self._json_response(self._get_chapter_entries(chapter_id))
        elif path.endswith('/children') and path.startswith('/api/entry/'):
            parts = [p for p in path.split('/') if p]
            # /api/entry/7/children -> parts = ['api', 'entry', '7', 'children']
            entry_id = int(parts[2])
            self._json_response(self._get_entry_children(entry_id))
        elif path.startswith('/api/entry/'):
            parts = [p for p in path.split('/') if p]
            # /api/entry/7 -> parts = ['api', 'entry', '7']
            entry_id = int(parts[2])
            self._json_response(self._get_entry(entry_id))
        elif path == '/api/search':
            params = parse_qs(parsed.query)
            query = params.get('q', [''])[0]
            page = int(params.get('page', ['1'])[0])
            limit = int(params.get('limit', ['20'])[0])
            self._json_response(self._search(query, page, limit))
        else:
            # Serve static files
            if path == '/' or path == '/index.html':
                path = '/index.html'
            return super().do_GET()
    
    def _get_db(self):
        conn = sqlite3.connect(Path(DB_PATH).resolve().as_uri() + '?mode=rw', uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn
    
    def _json_response(self, data):
        self.send_response(200)
        self.send_header('Content-type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False, default=str).encode('utf-8'))
    
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
    
    # ─── Book endpoints ───
    
    def _get_books(self):
        conn = self._get_db()
        c = conn.cursor()
        c.execute("""
            SELECT b.id, b.name, b.source_file,
                   COUNT(DISTINCT e.id) as total_entries,
                   COUNT(DISTINCT CASE WHEN e.parent_id IS NULL THEN e.id END) as root_count
            FROM books b
            LEFT JOIN entries e ON e.book_id = b.id
            GROUP BY b.id
            ORDER BY b.id
        """)
        books = [dict(row) for row in c.fetchall()]
        conn.close()
        return {"books": books}
    
    def _get_book_chapters(self, book_id):
        """Get top-level chapters for a book (parent_id IS NULL)."""
        conn = self._get_db()
        c = conn.cursor()
        c.execute("""
            SELECT e.id, e.title, e.category, e.chapter,
                   COUNT(e2.id) as children_count
            FROM entries e
            LEFT JOIN entries e2 ON e2.parent_id = e.id
            WHERE e.book_id = ? AND e.parent_id IS NULL
            GROUP BY e.id
            ORDER BY e.chapter COLLATE NOCASE
        """, (book_id,))
        chapters = [dict(row) for row in c.fetchall()]
        conn.close()
        return {"chapters": chapters}
    
    def _get_chapter_entries(self, chapter_id):
        """Get all entries under a specific chapter."""
        conn = self._get_db()
        c = conn.cursor()
        c.execute("""
            SELECT e.id, e.title, e.category, e.page_ref, 
                   LENGTH(e.content) as content_length
            FROM entries e
            WHERE e.parent_id = ?
            ORDER BY e.title COLLATE NOCASE
        """, (chapter_id,))
        entries = [dict(row) for row in c.fetchall()]
        conn.close()
        return {"entries": entries}
    
    # ─── Entry endpoints ───
    
    def _get_entry(self, entry_id):
        """Get full entry details."""
        conn = self._get_db()
        c = conn.cursor()
        
        # Get entry
        c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,))
        row = c.fetchone()
        
        if not row:
            conn.close()
            return {"error": "Entry not found", "entry": None}
        
        result = dict(row)
        structured = get_structure(result)
        if structured:
            result['structured_content'] = structured['blocks']
            result['title'] = structured['title']
            result['pdf_start'] = structured['pdf_start']
            result['pdf_end'] = structured['pdf_end']
            pdf_name = OXFORD_PDF if result['book_id'] == 1 else BEDSIDE_PDF
            result['source_url'] = '/' + quote(pdf_name) + '#page=' + str(structured['pdf_start'])
        else:
            result['structured_content'] = None
        
        # Get children count
        c.execute("SELECT COUNT(*) as cnt FROM entries WHERE parent_id = ?", (entry_id,))
        result['children_count'] = c.fetchone()['cnt']
        
        # Get parent title (if parent exists)
        if result.get('parent_id'):
            c.execute("SELECT title FROM entries WHERE id = ?", (result['parent_id'],))
            parent_row = c.fetchone()
            result['parent_title'] = parent_row['title'] if parent_row else None
        else:
            result['parent_title'] = None
        
        # Clean up internal fields
        for field in ['source_page']:
            result.pop(field, None)
        
        conn.close()
        return {"entry": result}
    
    def _get_entry_children(self, entry_id):
        """Get direct children of an entry."""
        conn = self._get_db()
        c = conn.cursor()
        c.execute("""
            SELECT e.id, e.title, e.category, e.page_ref,
                   LENGTH(e.content) as content_length
            FROM entries e
            WHERE e.parent_id = ?
            ORDER BY e.title COLLATE NOCASE
        """, (entry_id,))
        children = [dict(row) for row in c.fetchall()]
        conn.close()
        return {"children": children}
    
    # ─── Search endpoint ───
    
    def _search(self, query, page, limit):
        """Search using FTS5 with fallback to LIKE."""
        if not query or len(query.strip()) < 2:
            return {"results": [], "total": 0, "page": page, "limit": limit}
        
        conn = self._get_db()
        c = conn.cursor()
        
        try:
            # Try FTS5 first
            offset = (page - 1) * limit
            
            # Use snippet function for highlighting
            c.execute("""
                SELECT e.id, e.title, e.category, e.chapter, e.page_ref,
                       substr(e.content, 1, 200) as excerpt,
                       b.name as book_name
                FROM entries_fts f
                JOIN entries e ON e.id = f._rowid_
                JOIN books b ON b.id = e.book_id
                WHERE entries_fts MATCH ?
                ORDER BY rank
                LIMIT ? OFFSET ?
            """, (query, limit, offset))
            results = [dict(row) for row in c.fetchall()]
            
            # Get total count
            c.execute("""
                SELECT COUNT(*) as cnt FROM entries_fts 
                WHERE entries_fts MATCH ?
            """, (query,))
            total = c.fetchone()['cnt']
            
        except Exception:
            # Fallback to LIKE search
            offset = (page - 1) * limit
            like_query = f"%{query}%"
            c.execute("""
                SELECT e.id, e.title, e.category, e.chapter, e.page_ref,
                       substr(e.content, 1, 200) as excerpt,
                       b.name as book_name
                FROM entries e
                JOIN books b ON b.id = e.book_id
                WHERE e.title LIKE ? OR e.content LIKE ?
                ORDER BY e.title COLLATE NOCASE
                LIMIT ? OFFSET ?
            """, (like_query, like_query, limit, offset))
            results = [dict(row) for row in c.fetchall()]
            total = len(results) + offset
        
        conn.close()
        return {
            "results": results,
            "total": total,
            "page": page,
            "limit": limit,
            "has_more": total > page * limit
        }
    
    # ─── Stats endpoint ───
    
    def _get_stats(self):
        conn = self._get_db()
        c = conn.cursor()
        
        c.execute("SELECT COUNT(*) FROM entries")
        total_entries = c.fetchone()[0]
        
        c.execute("SELECT COUNT(*) FROM books")
        total_books = c.fetchone()[0]
        
        c.execute("""
            SELECT b.name, COUNT(e.id) as cnt 
            FROM entries e JOIN books b ON e.book_id = b.id 
            GROUP BY b.id
        """)
        book_stats = [dict(row) for row in c.fetchall()]
        
        c.execute("""
            SELECT category, COUNT(*) as cnt FROM entries 
            WHERE category IS NOT NULL AND category != ''
            GROUP BY category ORDER BY cnt DESC LIMIT 15
        """)
        top_categories = [dict(row) for row in c.fetchall()]
        
        c.execute("SELECT MIN(LENGTH(content)), MAX(LENGTH(content)), AVG(LENGTH(content)) FROM entries WHERE LENGTH(content) > 0")
        content_stats = c.fetchone()
        
        c.execute("SELECT COUNT(*) FROM entries_fts")
        fts_count = c.fetchone()[0]
        
        conn.close()
        
        return {
            "total_entries": total_entries,
            "total_books": total_books,
            "fts_entries": fts_count,
            "books": book_stats,
            "top_categories": top_categories,
            "content_stats": {
                "min_len": content_stats[0],
                "max_len": content_stats[1],
                "avg_len": round(content_stats[2]) if content_stats[2] else 0
            }
        }
    
    def log_message(self, format, *args):
        pass  # Suppress request logging


def run_server(port=None):
    port = int(os.environ.get('PORT', '8080')) if port is None else port
    if not os.path.isfile(DB_PATH) or not os.path.isfile(STRUCTURE_PATH):
        raise FileNotFoundError('Database or structured entries missing in DATA_DIR')
    handler = partial(APIHandler, directory=PUBLIC_DIR)
    server = ThreadingHTTPServer((os.environ.get('HOST', '0.0.0.0'), port), handler)
    print(f"🧬 Genetic Reference Server running on http://localhost:{port}")
    print(f"   Database: {DB_PATH}")
    print(f"   Endpoints:")
    print(f"     GET /api/books          - List all books")
    print(f"     GET /api/book/{{id}}/chapters - Get chapters for a book")
    print(f"     GET /api/chapter/{{id}}/entries - Get entries for a chapter")
    print(f"     GET /api/entry/{{id}}   - Get entry details")
    print(f"     GET /api/search?q=...   - Search entries")
    print(f"     GET /api/stats          - Statistics")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n\nServer stopped.")
    finally:
        server.server_close()


if __name__ == '__main__':
    run_server()
