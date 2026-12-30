"""
Bulletin search. ZamStats' PDFs aren't copied into this repository, so these tests write
small bulletin-like PDFs with fpdf2: the same page header, and text in the bulletin's style.
"""

import pytest
from fpdf import FPDF

from agent import assistant, bulletins
from agent.config import settings
from tests.fake_claude import Block, FakeClaude, Reply, says

OCTOBER = [
    "INFLATION\nAnnual Inflation Rate for October 2026 at 6.3 percent\n"
    "Annual inflation for October 2026 was recorded at 6.3 percent from 6.1 percent in\n"
    "September 2026. This development was mainly attributed to price movements in\n"
    "non-food items such as fuels (paraffin, diesel, petrol).",
    "EXPORTS\nTotal exports in September 2026 were mainly copper cathodes and copper anodes.\n"
    "The trade balance improved compared with August 2026.",
]
SEPTEMBER = [
    "INFLATION\nAnnual Inflation Rate for September 2026 at 6.1 percent\n"
    "This was mainly attributed to price movements in food items such as maize grain\n"
    "and roller mealie meal.",
]


def make_bulletin(path, month: str, pages: list[str]):
    pdf = FPDF()
    pdf.set_font("Helvetica", size=10)
    for number, text in enumerate(pages, start=1):
        pdf.add_page()
        header = f"Volume 283 - The Monthly - {month}\nQuality Statistics {number}"
        pdf.multi_cell(0, 5, header, new_x="LMARGIN", new_y="NEXT")
        pdf.multi_cell(0, 5, text, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(path))


@pytest.fixture
def bulletin_folder(tmp_path):
    folder = tmp_path / "zamstats"
    folder.mkdir()
    make_bulletin(folder / "a1.pdf", "October 2026", OCTOBER)
    make_bulletin(folder / "b2.pdf", "September 2026", SEPTEMBER)
    return folder


# -------------------------------
# Building the index
# -------------------------------
def test_chunk_page_never_cuts_a_line():
    text = "\n".join(f"line number {i} " + "x" * 50 for i in range(30))
    chunks = bulletins.chunk_page(text, size=200)

    assert all(len(c) <= 200 + 70 for c in chunks)
    assert " ".join(chunks).count("line number") == 30


def test_indexing_reads_every_page_with_its_month(bulletin_folder):
    counts = bulletins.index_bulletins(bulletin_folder)

    assert (counts["bulletins"], counts["skipped"]) == (2, 0)
    assert counts["chunks"] >= 3


def test_a_pdf_without_the_bulletin_header_is_skipped(bulletin_folder):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    pdf.multi_cell(0, 5, "Census report 2022")
    pdf.output(str(bulletin_folder / "c3.pdf"))

    assert bulletins.index_bulletins(bulletin_folder)["skipped"] == 1


def test_no_pdfs_is_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="no bulletin PDFs"):
        bulletins.index_bulletins(tmp_path)


# -------------------------------
# Searching
# -------------------------------
def test_the_best_match_comes_first_with_its_citation(bulletin_folder):
    bulletins.index_bulletins(bulletin_folder)

    text = bulletins.search("why did inflation rise in October 2026 fuel")

    first = text.split("\n\n")[0]
    assert first.startswith("[ZamStats, The Monthly, October 2026, page 1]")
    assert "paraffin, diesel, petrol" in first


def test_rare_words_find_the_right_passage(bulletin_folder):
    bulletins.index_bulletins(bulletin_folder)

    assert "September 2026, page 1" in bulletins.search("mealie meal").split("\n\n")[0]
    assert "page 2" in bulletins.search("copper cathodes").split("\n\n")[0]


def test_no_match_says_so(bulletin_folder):
    bulletins.index_bulletins(bulletin_folder)
    assert (
        bulletins.search("cryptocurrency")
        == "No bulletin text matched those words. Try other words."
    )


def test_no_index_yet_says_how_to_build_it():
    assert "index-bulletins" in bulletins.search("inflation")


def test_bm25_scores_a_rare_word_above_a_common_one():
    index = bulletins.Index(
        [
            bulletins.Chunk("A", 1, "inflation inflation prices"),
            bulletins.Chunk("B", 1, "inflation paraffin"),
            bulletins.Chunk("C", 1, "inflation rose"),
        ]
    )
    best = index.search("paraffin inflation")[0][1]
    assert best.bulletin == "B"


# -------------------------------
# The tool in the agent
# -------------------------------
def test_claude_can_search_the_bulletins(agent_db, bulletin_folder):
    bulletins.index_bulletins(bulletin_folder)
    search_call = Reply(
        [
            Block(
                "tool_use",
                id="toolu_s",
                name="search_bulletins",
                input={"query": "October 2026 fuel"},
            )
        ],
        "tool_use",
    )
    claude = FakeClaude(
        search_call, says("Fuel prices (ZamStats, The Monthly, October 2026, page 1).")
    )

    answer = assistant.ask("Why did inflation rise in October 2026?", create=claude)

    (result,) = claude.tool_results(2)
    assert "paraffin, diesel, petrol" in result["content"] and not result["is_error"]
    assert answer.steps[0].tool == "search_bulletins"


def test_the_instructions_ask_for_citations(agent_db):
    assert "cite the bulletin and page" in " ".join(assistant.INSTRUCTIONS.split())
    assert settings.bulletins_db_path.name == "bulletins.duckdb"
