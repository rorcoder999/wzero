# W-ZERO task runner.
#
# `make` is not installed on the current Windows dev machine; tasks.ps1 mirrors
# every target below and is the one to use there. Keep the two in step -- this
# file stays canonical because CI runs on Linux.

PYTHON ?= python

.PHONY: help venv install test testv doctest cov lint clean

help:
	@echo "make install  - create .venv and install runtime + dev dependencies"
	@echo "make test     - run the test suite (quiet)"
	@echo "make testv    - run the test suite (verbose, shows skip reasons)"
	@echo "make doctest  - run the doctests embedded in core/"
	@echo "make cov      - run tests with coverage, enforcing the 90% gate"
	@echo "make lint     - ruff check + format check"
	@echo "make clean    - remove caches and build artefacts"

venv:
	$(PYTHON) -m venv .venv

install: venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/python -m pip install -e ".[dev]"

test:
	$(PYTHON) -m pytest

testv:
	$(PYTHON) -m pytest -v -ra

doctest:
	$(PYTHON) -m pytest --doctest-modules core -q

cov:
	$(PYTHON) -m pytest --cov=core --cov-report=term-missing --cov-report=html

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

clean:
	rm -rf .pytest_cache htmlcov .coverage
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
