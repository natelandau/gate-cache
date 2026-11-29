"""Tests for naming the tool a run's command runs."""

from pathlib import Path

import pytest

from gate_cache.stats.tools import ToolMapping, load_tool_mappings, tool_of
from tests.conftest import write_config

Dirs = tuple[Path, Path]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("typos --config .typos.toml", "typos"),
        ("uv run --project .. --only-group typos typos --config ../.typos.toml .", "typos"),
        ("uv run --group docs zensical build --strict --clean", "zensical"),
        ("uv run --python=3.13 pytest", "pytest"),
        ("uvx --with ruff-lsp ruff check", "ruff"),
        ("ruff format --check src", "ruff"),
        ("pnpm eslint --max-warnings 0 .", "eslint"),
        ("pnpm run check", "pnpm"),
        ("pnpm exec vitest run", "vitest"),
        ("npx @biomejs/biome check", "biome"),
        ("npx eslint@9 .", "eslint"),
        ("env PREK_SKIP=ty,pytest prek run --all-files", "prek"),
        ("FOO=1 pytest", "pytest"),
        ("python -m pytest tests", "pytest"),
        ("python3.13 -m mypy src", "mypy"),
        ("poetry run pytest", "pytest"),
        ("./node_modules/.bin/eslint .", "eslint"),
        ("npm --prefix frontend run test", "npm"),
        ("just _test", "just"),
        ("make lint", "make"),
        ("scripts/xcodebuild.sh test", "xcodebuild.sh"),
        ("bash -c 'just _sources | xargs swift format lint --strict'", "bash"),
        ("bash -c 'unbalanced", "bash"),
        ("uv run", "uv"),
        ("env FOO=1", "env"),
        ("Pytest -q", "pytest"),
        ("npx -y eslint .", "eslint"),
        ("npx --yes prettier --check .", "prettier"),
        ("npx -p typescript tsc", "tsc"),
        ("npx --bogus", "npx"),
        ("env -u CI pytest", "pytest"),
        ("uv run --env-file cfg pytest", "pytest"),
        (".venv/bin/python -m pytest", "pytest"),
        ("/usr/bin/env pytest", "pytest"),
        ("pnpm check", "pnpm"),
        ("pnpm typecheck", "pnpm"),
        ("bun x vitest", "vitest"),
        ("uv run --index-url https://example.com/simple pytest", "pytest"),
        ("uvx --from mkdocs-material mkdocs build", "mkdocs"),
        ("pipx run --spec black black .", "black"),
        ("npm exec eslint .", "eslint"),
        ("pnpm test:unit", "pnpm"),
        ("hatch run test:cov", "hatch"),
        ("uv run pnpm lint:ci", "pnpm"),
        ("python -u -X dev -m pytest", "pytest"),
        ("python -c 'import sys'", "python"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_tool_of(command: str | None, expected: str | None) -> None:
    """Launchers unwrap to the tool they start; wrappers keep their own name."""
    assert tool_of(command) == expected


MAPPINGS = (
    ToolMapping(("just", "_test"), "swift test"),
    ToolMapping(("just",), "Just"),
    ToolMapping(("npm", "--prefix", "frontend", "run", "test"), "vitest"),
)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("just _test", "swift test"),
        ("just _test --verbose", "swift test"),
        ("just _testing", "Just"),
        ("just lint", "Just"),
        ("npm --prefix frontend run test", "vitest"),
        ("uv run pytest", "pytest"),
    ],
)
def test_tool_of_mappings(command: str, expected: str) -> None:
    """The longest mapping whose words start the command names the tool, as written."""
    assert tool_of(command, MAPPINGS) == expected


def test_load_tool_mappings_reads_table(stats_dirs: Dirs) -> None:
    """Each `[tools]` entry maps the words that start a command to a tool name."""
    write_config(stats_dirs[0], '[tools]\n"just _test" = " swift test "\n"make" = "make"\n')
    assert load_tool_mappings() == (
        ToolMapping(("just", "_test"), "swift test"),
        ToolMapping(("make",), "make"),
    )


def test_load_tool_mappings_missing(stats_dirs: Dirs) -> None:
    """No config file means no mappings."""
    assert load_tool_mappings() == ()


@pytest.mark.parametrize(
    ("text", "kept", "named"),
    [
        ('tools = "x"\n', (), "table"),
        ('[tools]\n"just" = 3\n"make" = "make"\n', (ToolMapping(("make",), "make"),), '"just"'),
        ('[tools]\n"just" = ""\n', (), '"just"'),
        ('[tools]\n"  " = "x"\n', (), '"  "'),
    ],
)
def test_load_tool_mappings_skips_bad_entries(
    stats_dirs: Dirs,
    capsys: pytest.CaptureFixture[str],
    text: str,
    kept: tuple[ToolMapping, ...],
    named: str,
) -> None:
    """A bad entry is skipped with a warning that shows a valid one; valid entries stay."""
    write_config(stats_dirs[0], text)
    assert load_tool_mappings() == kept
    err = capsys.readouterr().err
    assert named in err
    assert '"<command start>" = "<tool name>"' in err
