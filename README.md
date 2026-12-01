# Clinical genetics reference

## Run

From this directory:

    python3 server.py

Open http://localhost:8080.

The app uses `genetics_reference.db` plus `structured_entries.json`. The latter
contains semantic text blocks recovered from the two original PDFs using
PyMuPDF font metadata and text-block boundaries. Do not render the legacy
Markdown's visual line wraps as HTML line breaks.

## Docker Compose

From this directory, on a machine with Docker Engine and Compose v2:

```sh
python3 docker/prepare.py
docker compose up -d --build
docker compose ps
docker compose logs --tail=50
```

Open http://localhost:8081. Port 8080 is kept free for the existing native
server. To use another port or bind to the LAN:

```sh
BIND_ADDRESS=0.0.0.0 APP_PORT=8082 docker compose up -d --build
```

The default bind is loopback. The app has no authentication; do not expose it
to the Internet directly. PDFs are included in the private image: do not push
it to a public registry or distribute the books without appropriate rights.

The image only needs Python's standard library at runtime (no pip install).
It runs as UID/GID 10001, with a read-only root filesystem, dropped capabilities,
and a healthcheck on `/api/stats`. Only the UI and PDFs are served as static
files: code, SQLite, JSON and backups are not downloadable over HTTP.

`docker/prepare.py` creates a consistent SQLite seed using the backup API, plus
the current structured JSON. Re-run it before rebuilding after a local data
change. Keep the generated `docker/seed/` in the build context; `docker compose
build` requires it. Backups, Markdown exports and test reports are excluded.

The named volume `clinical-genetics_genetics-data` is initialized only when
empty. Rebuilding/recreating a container does **not** replace existing data;
this intentionally protects changes. The database and structured JSON must
be updated together if migrating an existing volume.

```sh
# Stop while retaining data:
docker compose down
# Restart:
docker compose up -d
# Inspect catalogue inside the container:
docker compose exec app python -c "import json,urllib.request; print(json.load(urllib.request.urlopen('http://localhost:8080/api/stats')))"
```

Do not use `docker compose down -v` unless intentionally deleting persisted
data. For an offline backup, stop the app, copy `/data/` out of its container
with `docker compose cp app:/data/ ./data-backup/`, then start it again.

Test the entrypoint, first-boot initialization, preservation of existing data,
HTTP/search/PDF access and static-file isolation without a Docker daemon:

```sh
python3 docker/prepare.py
python3 -m unittest -v test_docker_runtime
```

This test does not substitute for a real image build and container healthcheck.

## Refresh formatting without changing entry IDs

    python3 structured_entries.py --apply

This writes the structured JSON atomically, backs up SQLite under `backups/`,
updates entry text/titles/source-page references, repairs Bedside chapter links
from its PDF table of contents and rebuilds the full-text search index. All
existing non-root entry IDs must match before an update is allowed.

## Full rebuild

    python3 build_database.py

This recreates the database from the original Markdown and then automatically
runs the PDF structure recovery. The existing catalogue has 262 articles and
18 chapter nodes. This procedure improves those existing articles; it is not a
complete audit of topics absent from the original import. Back up a database
containing manual changes before running a full rebuild.

## Test

    python3 -m unittest -v test_structured_entries

Tests use the actual PDFs, including wrapped paragraphs across figures/pages,
heading levels, nested lists, missing first sentences, chapter assignments,
index exclusion and SQLite/search migration. PyMuPDF is required; the legacy
PDF-to-Markdown extractor additionally uses pypdf.

## Source fidelity

No clinical wording is generated or paraphrased. Paragraphs and headings are
recovered automatically from the PDF text layer. Soft hyphens are removed at
line wraps; ambiguous hard hyphens are left intact rather than guessing the
medical spelling. Figures, table layouts and some typography are not fully
reconstructed in HTML. Their extracted text is kept in expandable source-note
groups, and each article links to its actual starting PDF page. Check the PDF
for layout-sensitive material or before clinical use.
