.PHONY: test lint fixture

test:
	uv run --group dev pytest -q

lint:
	uv run --group dev ruff check .

fixture:
	uv run python tests/fixtures/make_hue_fixture.py
