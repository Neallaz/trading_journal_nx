# Contributing

Thanks for helping! Bug reports, ideas and pull requests are welcome.

## Setup
```bash
git clone <your fork>
cd trading-journal-pro
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python dashboard.py --demo --open                       # try it with synthetic data
pytest -q && ruff check .
```

## Ground rules
- **Never commit personal data**: your trade CSVs, `data/`, `.env`, `.access_token`. Use `--demo` data for screenshots and bug reports.
- The front end is plain JavaScript without a build step - keep it that way (no bundlers) so anyone can edit it.
- UI text is English. Keep new features offline-capable (nothing should require an account or a third-party service).
- Add a test for logic you change (`tests/`). UI changes: describe how you checked them on a phone-sized and a laptop-sized window.
- Security-sensitive changes (`app/security.py`, file import/restore code): see `SECURITY.md`.

## Where things are
`app/journal/importer.py` (CSV parsing) · `app/market_data/` (candles) · `app/analysis/structures.py` (swings, FVG, OB) ·
`app/dashboard/server.py` + `extras.py` (API) · `app/dashboard/static/` (UI) · `app/security.py` (token / host check) · `app/demo.py` (demo data).
