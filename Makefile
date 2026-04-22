# IPL 2026 — Project Commands
# Usage: make <target>

PYTHON ?= python3
PORT   ?= 8000

.PHONY: scrape dry-run serve lint test clean match espn browser cricapi

## Full scrape (auto: ESPN → Browser → CricAPI → HTML fallback)
scrape:
	$(PYTHON) ipl_2026_scraper.py

## Dry run: fetch + validate without writing files
dry-run:
	$(PYTHON) ipl_2026_scraper.py --dry-run

## Scrape using ESPN source only
espn:
	$(PYTHON) ipl_2026_scraper.py --source espn

## Scrape using headless browser (Playwright network intercept)
browser:
	$(PYTHON) ipl_2026_scraper.py --source browser

## Scrape using CricAPI source only
cricapi:
	$(PYTHON) ipl_2026_scraper.py --source cricapi

## Scrape a single match: make match ID=<match_id>
match:
	$(PYTHON) ipl_2026_scraper.py --match $(ID)

## Start local dev server
serve:
	$(PYTHON) -m http.server $(PORT)

## Lint: check Python + JS syntax
lint:
	$(PYTHON) -m py_compile ipl_2026_scraper.py
	$(PYTHON) -m py_compile scraper/pipeline.py
	$(PYTHON) -m py_compile scraper/fetch/espn.py
	$(PYTHON) -m py_compile scraper/fetch/cricapi.py
	$(PYTHON) -m py_compile scraper/fetch/browser.py
	$(PYTHON) -m py_compile scraper/normalize/ball.py
	$(PYTHON) -m py_compile scraper/store/json_writer.py
	node --check app.js

## Run tests (pytest)
test:
	$(PYTHON) -m pytest tests/ -v

## Clean generated files (keeps raw cache)
clean:
	rm -f ipl_2026_ball_by_ball.csv
	rm -f data/season.json
	rm -rf data/snapshots/
	rm -rf logs/

## Install cron job
cron:
	./install_ipl26_cron.sh

## Help: list available targets
help:
	@echo ""
	@echo "  make scrape     — Auto fallback (ESPN → Browser → CricAPI → HTML)"
	@echo "  make espn       — Force ESPN source only"
	@echo "  make browser    — Force headless browser (Playwright)"
	@echo "  make cricapi    — Force CricAPI source only"
	@echo "  make dry-run    — Fetch + validate (no writes)"
	@echo "  make match ID=x — Scrape single match"
	@echo "  make serve      — Dev server on :8000"
	@echo "  make lint       — Check all Python + JS syntax"
	@echo "  make test       — Run pytest suite"
	@echo "  make clean      — Remove generated files"
	@echo "  make cron       — Install daily cron job"
	@echo ""
