# Contributing to TraceLens

Thanks for your interest in TraceLens! TraceLens is an MCP server that analyzes
distributed traces from Jaeger and Grafana Tempo to surface critical-path
bottlenecks. Contributions are welcome — bug reports, feature ideas, docs,
test cases, and code.

## Getting started

1. **Fork** the repo and clone your fork.
2. Install [uv](https://github.com/astral-sh/uv) (the project's package manager).
3. Sync the dev dependencies:

   ```bash
   uv sync --group dev
   ```

4. Run the test suite:

   ```bash
   uv run pytest
   ```

5. Run the linter (if configured):

   ```bash
   uv run ruff check .
   ```

## Reporting issues

- Open a [GitHub issue](https://github.com/HarshPanchal18/TraceLens/issues).
- For bugs, include: backend type (Jaeger / Tempo), trace payload shape, the
  MCP tool called, and the error or unexpected output.
- For security issues, **do not** open a public issue — see `SECURITY.md`.

## Pull requests

1. Create a feature branch from `main`: `git checkout -b feature/your-change`.
2. Make your change, add or update tests, and run `uv run pytest`.
3. Keep commits focused and describe the "why" in the commit message.
4. Open a PR against `main`. A maintainer will review and may request changes.

### Code style

TraceLens uses [Ruff](https://docs.astral.sh/ruff/) for linting and
formatting. Before opening a PR, run:

```bash
uv run ruff check .
uv run ruff format --check
```

Fix any findings, then re-run `uv run pytest` to confirm nothing broke.

## Development tips

- **Local MCP dev:** `make run-dev` runs the server with the [MCP Inspector](https://github.com/modelcontextprotocol/inspector).
- **Jaeger:** `make run-jaeger` (Docker).
- **Tempo:** `make run-tempo` (Docker).
- **Emit sample trace:** `uv run python -m trace_lens.emit_tracer`.

## License

By contributing, you agree your contributions are licensed under the [MIT
License](LICENSE).
