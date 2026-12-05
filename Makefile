# Shortcuts. `make` is not installed on Windows by default: there, run the command after each
# target directly (from the repo root, with the virtual environment's python).
PYTHON ?= python

.PHONY: eval test up down

# Offline evaluation of parsing, skill extraction and ranking -> eval/REPORT.md
eval:
	$(PYTHON) scripts/eval.py

# Offline unit tests
test:
	cd backend && $(PYTHON) -m pytest -q

up:
	docker compose up -d --build

down:
	docker compose down
