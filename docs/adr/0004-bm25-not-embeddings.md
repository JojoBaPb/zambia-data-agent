# 0004: BM25 keyword search, not embeddings

## Context
"Why" questions need the bulletin text. About 10,800 passages from 59 bulletins.

## Decision
Rank passages with BM25, written in plain Python, over an index in `data/bulletins.duckdb`.
Every passage keeps its bulletin month and page for citations.

## Consequences
- No extra service, API key or cost; the formula fits on a screen and is tested.
- It matches words, not meanings ("fuels" vs "petrol"). If that hurts the evaluation's "why"
  questions, embeddings are the next step.
- Indexing is slow (13 minutes for 65 PDFs) but happens once; searching is instant.
