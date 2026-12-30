"""
Searching the words in ZamStats' monthly bulletins, for questions the tables can't answer.

The tables say inflation was 6.3% in October 2026. Only the bulletin says WHY ("mainly
attributed to price movements in non-food items such as fuels"). So:

1. `python -m agent index-bulletins` reads every page of the PDFs the pipeline downloaded,
   cuts the text into short pieces ("chunks") and saves them in data/bulletins.duckdb.
2. Claude's search_bulletins tool finds the chunks that best match its search words, using
   BM25: the classic way search engines rank text (rare words that appear often in a chunk
   count most). Plain Python, no search server, no extra service.
3. Every result says which bulletin and page it came from, so the answer can cite it.

The bulletins stay on your computer: nothing from them is stored in this repository.
"""

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import duckdb
import pdfplumber

from agent.config import settings

log = logging.getLogger("agent.bulletins")

CHUNK_CHARS = 700  # About a paragraph: small enough to be precise, big enough to make sense
WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
STOPWORDS = set(
    "a an and are as at be by for from has have in is it its of on or that the this to was were "
    "which with during between than this these those".split()
)
MONTHS = ("January February March April May June July August September October November "
          "December").split()  # fmt: skip
# Every page header says e.g. "Volume 283 - The Monthly • October 2026"
HEADER = re.compile(r"The\s+Monthly\W+(" + "|".join(MONTHS) + r")\s+(\d{4})", re.IGNORECASE)


@dataclass
class Chunk:
    bulletin: str  # e.g. "October 2026"
    page: int
    text: str

    def citation(self) -> str:
        return f"ZamStats, The Monthly, {self.bulletin}, page {self.page}"


# -------------------------------
# 1. Building the index
# -------------------------------
def chunk_page(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Groups a page's lines into pieces of about `size` characters (never cutting a line)."""
    chunks, current = [], ""
    for line in (line.strip() for line in text.splitlines()):
        if not line:
            continue
        if current and len(current) + len(line) > size:
            chunks.append(current)
            current = ""
        current = f"{current} {line}".strip()
    if current:
        chunks.append(current)
    return chunks


def bulletin_month(pdf: pdfplumber.PDF) -> str | None:
    """Reads 'October 2026' from the first pages' header (trust the content, not the file name)."""
    for page in pdf.pages[:3]:
        found = HEADER.search(page.extract_text() or "")
        if found:
            return f"{found[1].capitalize()} {found[2]}"
    return None


def index_bulletins(folder: Path | None = None) -> dict[str, int]:
    """Reads every PDF in the folder into data/bulletins.duckdb. Returns counts."""
    folder = Path(folder or settings.bulletins_dir)
    pdfs = sorted(folder.glob("*.pdf"))
    if not pdfs:
        raise FileNotFoundError(f"no bulletin PDFs in {folder}")

    rows, skipped = [], 0
    for path in pdfs:
        with pdfplumber.open(path) as pdf:
            month = bulletin_month(pdf)
            if month is None:
                skipped += 1  # Not a monthly bulletin we recognise: leave it out
                log.warning("skipped %s: no 'The Monthly <month> <year>' header", path.name)
                continue
            for number, page in enumerate(pdf.pages, start=1):
                for text in chunk_page(page.extract_text() or ""):
                    rows.append((month, number, text))

    target = settings.bulletins_db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(target)) as con:
        con.execute("CREATE OR REPLACE TABLE chunks (bulletin VARCHAR, page INTEGER, text VARCHAR)")
        con.executemany("INSERT INTO chunks VALUES (?, ?, ?)", rows)
    load_index.cache_clear()
    bulletins = len({r[0] for r in rows})
    log.info("indexed %d chunks from %d bulletins (%d skipped)", len(rows), bulletins, skipped)
    return {"bulletins": bulletins, "chunks": len(rows), "skipped": skipped}


# -------------------------------
# 2. Searching it (BM25)
# -------------------------------
def words(text: str) -> list[str]:
    return [w for w in WORD.findall(text.lower()) if w not in STOPWORDS]


class Index:
    """BM25 over the chunks. Built once in memory (a few thousand chunks: instant)."""

    K1 = 1.5  # How fast extra repeats of a word stop adding to the score
    B = 0.75  # How much long chunks are penalised

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.counts = [Counter(words(c.text)) for c in chunks]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.average_length = sum(self.lengths) / max(len(chunks), 1)
        appears_in = Counter(word for c in self.counts for word in c)
        n = len(chunks)
        # Rare words matter more ("paraffin" tells you more than "percent")
        self.idf = {w: math.log(1 + (n - df + 0.5) / (df + 0.5)) for w, df in appears_in.items()}

    def search(self, query: str, top: int = 5) -> list[tuple[float, Chunk]]:
        terms = set(words(query))
        scored = []
        for chunk, counts, length in zip(self.chunks, self.counts, self.lengths, strict=True):
            score = 0.0
            for term in terms & counts.keys():
                tf = counts[term]
                norm = tf + self.K1 * (1 - self.B + self.B * length / self.average_length)
                score += self.idf[term] * tf * (self.K1 + 1) / norm
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[:top]


@lru_cache(maxsize=1)
def load_index(path: str) -> Index:
    with duckdb.connect(path, read_only=True) as con:
        rows = con.execute("SELECT bulletin, page, text FROM chunks").fetchall()
    return Index([Chunk(*row) for row in rows])


def search(query: str, top: int = 5) -> str:
    """Runs the search_bulletins tool: the best chunks as text, each with its citation."""
    if not settings.bulletins_db_path.exists():
        return "No bulletins are indexed. (Run: python -m agent index-bulletins)"
    results = load_index(str(settings.bulletins_db_path)).search(query, top)
    if not results:
        return "No bulletin text matched those words. Try other words."
    return "\n\n".join(f"[{chunk.citation()}]\n{chunk.text}" for _, chunk in results)
