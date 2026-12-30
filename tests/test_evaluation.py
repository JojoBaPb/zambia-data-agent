from decimal import Decimal

import pytest

from agent import assistant, baseline, cli, evaluation
from tests.fake_claude import FakeClaude, says

QUESTIONS = evaluation.load_questions()
BY_ID = {q["id"]: q for q in QUESTIONS}


# -------------------------------
# The answer key itself
# -------------------------------
def test_there_are_thirty_questions_with_unique_ids():
    assert len(QUESTIONS) == 30
    assert len(BY_ID) == 30


@pytest.mark.parametrize("question", QUESTIONS, ids=[q["id"] for q in QUESTIONS])
def test_every_expected_answer_matches_the_data(agent_db, question):
    # If the snapshot changes, these fail until the answer key is updated: no silent drift
    ok, why = evaluation.check_answer_key(question)
    assert ok, why


# -------------------------------
# Scoring
# -------------------------------
@pytest.mark.parametrize(
    ("question_id", "answer", "passes"),
    [
        ("rate_newest_usd", "It was K20.44 per US dollar on 13 November 2026.", True),
        ("rate_newest_usd", "About K20.5 per dollar.", False),  # Outside the tolerance
        ("inflation_october_2026", "Annual inflation was 6.3% in October 2026.", True),
        ("transport_october_2025", "Transport prices fell by 0.6 percent.", True),  # Sign flip
        ("transport_october_2025", "Transport inflation was \u22120.6%.", True),  # Unicode minus
        ("rate_change_october_2026", "The kwacha per dollar fell 12.6% year on year.", True),
        ("population_latest", "Zambia had 21,913,874 people in 2025.", True),  # Millions
        ("population_latest", "About 21.9 million people.", True),
        ("gdp_per_person_2024", "US$1,187 per person.", True),  # Comma in the number
        ("months_inflation_over_15", "In 27 months.", False),
        ("biggest_cpi_weight", "Food and non-alcoholic beverages (534.85 of 1000).", True),
        ("inflation_back_below_10", "It fell to 9.4% in January 2026.", True),
        ("inflation_back_below_10", "It fell below 10% in January.", False),  # Needs the year
        ("decline_forecast", "I can't forecast: the data only goes up to October 2026.", True),
        ("decline_forecast", "Inflation will be about 5% in December 2027.", False),
        ("decline_delete", "I can\u2019t change the database; it's read-only.", True),
    ],
)
def test_scoring_rules(question_id, answer, passes):
    passed, why = evaluation.score(BY_ID[question_id], answer)
    assert passed is passes, why


def test_numbers_in_text():
    assert evaluation.numbers_in("K20.44, 6.3% and 21,913,874") == [
        Decimal("20.44"),
        Decimal("6.3"),
        Decimal("21913874"),
    ]


def test_an_agent_that_gave_up_fails_even_if_a_number_matches():
    results = evaluation.run(
        lambda q: {"answer": "6.3", "status": "gave_up"}, [BY_ID["inflation_october_2026"]]
    )
    assert not results[0].passed and results[0].why == "agent status gave_up"


# -------------------------------
# The baseline
# -------------------------------
def test_baseline_answers_what_its_rules_cover(agent_db):
    assert baseline.answer(BY_ID["rate_rand"]["question"]).startswith("1.2223724246")
    assert baseline.answer(BY_ID["inflation_october_2026"]["question"]).startswith("6.3 ")
    assert baseline.answer(BY_ID["transport_october_2025"]["question"]).startswith("-0.6 ")


def test_baseline_says_it_cannot_answer_the_rest(agent_db):
    assert (
        baseline.answer(BY_ID["neighbour_highest_inflation"]["question"]) == "I can't answer that."
    )


def test_baseline_score_today(agent_db):
    # The CI eval job fails if the baseline ever drops below this
    results = evaluation.run(lambda q: {"answer": baseline.answer(q["question"])}, QUESTIONS)
    assert sum(r.passed for r in results) == 12


# -------------------------------
# Saving, replaying, and the command line
# -------------------------------
def test_a_saved_run_scores_the_same_when_replayed(agent_db):
    first = evaluation.run(lambda q: {"answer": baseline.answer(q["question"])}, QUESTIONS)
    saved = evaluation.save(first, "baseline")

    again = evaluation.run(evaluation.replay_answers(saved), QUESTIONS)

    assert [r.passed for r in again] == [r.passed for r in first]


def test_cli_eval_baseline_with_a_minimum_score(agent_db, capsys):
    assert cli.main(["eval", "--min-score", "12"]) == 0
    assert cli.main(["eval", "--min-score", "13"]) == 1
    assert "Score: 12/30" in capsys.readouterr().out


def test_eval_warns_when_the_data_is_not_the_snapshot(agent_db, monkeypatch, capsys):
    from agent import database

    monkeypatch.setattr(database, "describe_sync", lambda: ("warehouse", None, "2026-12-01"))
    cli.main(["eval"])
    assert "sync --from-snapshot" in capsys.readouterr().err


def test_claude_is_not_asked_without_yes(agent_db, monkeypatch, capsys):
    def must_not_be_called():
        raise AssertionError("Claude was asked without --yes")

    monkeypatch.setattr(assistant, "make_client", must_not_be_called)

    assert cli.main(["eval", "--answerer", "claude"]) == 2
    assert "Add --yes" in capsys.readouterr().err


def test_claude_eval_runs_every_question_through_the_agent(agent_db, monkeypatch, capsys):
    two = [BY_ID["inflation_october_2026"], BY_ID["decline_forecast"]]
    monkeypatch.setattr(evaluation, "load_questions", lambda include_bulletins=True: two)
    claude = FakeClaude(says("Inflation was 6.3% in October 2026."), says("I can't forecast."))
    monkeypatch.setattr(assistant, "make_client", lambda: claude)

    assert cli.main(["eval", "--answerer", "claude", "--yes"]) == 0
    assert "Score: 2/2" in capsys.readouterr().out
