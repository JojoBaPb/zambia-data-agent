from agent import data_guide, database


def test_every_table_the_agent_can_see_is_described(agent_db):
    assert set(data_guide.load()["tables"]) == set(database.TABLES)


def test_every_real_column_is_described_and_nothing_extra(agent_db):
    # If the pipeline adds or renames a column, this fails until the guide is updated
    guide = data_guide.load()["tables"]
    for table, columns in data_guide.database_columns().items():
        real = {name for name, _ in columns}
        described = set(guide[table]["columns"])
        assert real == described, f"{table}: missing {real - described}, extra {described - real}"


def test_the_rendered_guide_has_types_coverage_and_rules(agent_db):
    text = data_guide.render()

    assert "## marts.fct_kwacha_daily" in text
    assert "- kwacha_per_unit (DECIMAL(24,13)):" in text
    assert "Data from 2006-01-12 to 2026-11-13." in text  # Read from the database
    assert "Data from 2020-10-01 to 2026-10-01." in text  # Inflation by group
    assert "October 2026 is DATE '2026-10-01'" in text


def test_every_rule_is_a_sentence_not_a_dictionary():
    # In YAML, "Months are stored...: October 2026..." without quotes becomes {key: value}
    assert all(isinstance(rule, str) for rule in data_guide.load()["rules"])


def test_the_guide_is_the_same_every_time_for_the_same_data(agent_db):
    # A stable system prompt is what makes prompt caching work
    assert data_guide.render() == data_guide.render()


def test_the_guide_stays_small(agent_db):
    # Every question pays for these tokens (cached reads are cheap, but not free)
    assert len(data_guide.render()) < 9000
