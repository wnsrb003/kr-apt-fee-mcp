.PHONY: install test lint fmt run sample smoke clean

install:
	uv sync

test:
	uv run pytest -q

lint:
	uv run ruff check src tests scripts

fmt:
	uv run ruff check --fix src tests scripts && uv run ruff format src tests scripts

run:
	uv run python -m kr_apt_fee_mcp.server

sample:
	KR_APT_DATA_MODE=sample uv run python -m kr_apt_fee_mcp.server

smoke:
	uv run python scripts/smoke_live.py

samples:
	uv run python scripts/build_samples.py

clean:
	rm -rf .pytest_cache .ruff_cache dist build
