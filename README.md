# fastapi-startkit-lens

Observability and debugging dashboard for `fastapi-startkit` applications.

## Features

- Request, exception, SQL query, outgoing HTTP, background job, and log watchers
- Grouped exception tracking with stack frames and resolution/ignore state
- Request timelines, query N+1 detection, and dashboard percentiles (p95)
- Configurable payload/header/query redaction and prune retention
- Built-in Vue + Tailwind dashboard served at `/lens`

## Installation

```bash
uv add fastapi-startkit-lens
```

Register `LensServiceProvider` in your application providers and mount `lens_router()` on your FastAPI app.

Publish migrations and assets:

```bash
uv run python artisan vendor:publish --tag=lens-migrations
uv run python artisan vendor:publish --tag=lens-assets
uv run python artisan db:migrate
```

## Development

```bash
uv sync
npm install
npm run build
uv run pytest -q -n auto
```
