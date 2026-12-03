# Little Plate

A web app for parents of babies and young children (4 months – 5 years). Upload photos of what your child ate in a day, and it:

1. recognises the foods and estimates portions and nutrients (Claude vision),
2. adds milk (breast milk, formula, cow's milk) entered by the parent,
3. compares the day's total with **EFSA Dietary Reference Values** for the child's age,
4. suggests what to offer tomorrow.

Parents can keep a history per child and share any analysis as a read-only link.

## Stack

- Python 3.12, FastAPI, Jinja2 templates (server-rendered, no JS build step)
- PostgreSQL (SQLAlchemy); photos stored in the database, resized and EXIF-stripped
- Anthropic API for photo recognition and advice
- Runs as one container (`Dockerfile`), hosted on [Oddy](https://oddy.dev)

## Configuration

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` or `POSTGRES_HOST`/`POSTGRES_USER`/`POSTGRES_PASSWORD`/`POSTGRES_DB` | yes | Postgres connection |
| `OPENROUTER_API_KEY` or `ANTHROPIC_API_KEY` | yes | secret; OpenRouter is used when its key is set |
| `SECRET_KEY` | yes | secret; signs login cookies |
| `ANTHROPIC_MODEL` | no | default `anthropic/claude-sonnet-5` via OpenRouter, `claude-sonnet-5-5` direct |
| `COOKIE_SECURE` | no | `true` (default) in production; `false` for local http |
| `APP_NAME` | no | default `Little Plate` |

## Run locally

```bash
pip install -r requirements.txt
export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/babynutrition
export SECRET_KEY=dev COOKIE_SECURE=false ANTHROPIC_API_KEY=...
uvicorn app.main:app --reload --port 8080
```

## Where things are

- `app/nutrition.py` – EFSA reference values per age band, milk composition, comparison logic
- `app/ai.py` – prompts and tool schemas for Claude
- `app/main.py` – routes (auth, children, analyses, sharing, account)
- `app/templates/`, `app/static/style.css` – UI

## Disclaimer

Estimates from photos, not medical advice. Reference values are EFSA population values for healthy children.
