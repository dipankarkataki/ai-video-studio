.PHONY: run test lint fix check

run:            ## start the studio on http://127.0.0.1:8000
	./run.sh

test:           ## all tests (AI calls are faked: free, no key needed)
	.venv/bin/pytest

lint:           ## errors, likely bugs and security problems
	.venv/bin/ruff check app tests

fix:            ## auto-fix what the linter can
	.venv/bin/ruff check app tests --fix

check: lint test
