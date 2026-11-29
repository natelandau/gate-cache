"""Name the tool a run's command runs, so the dashboard can group runs by tool."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING

from gate_cache import config as core_config

if TYPE_CHECKING:
    import sqlite3

# The launcher lists are a best guess at common ones. A command they miss reads as its
# first word, and the `[tools]` config table names the tool behind anything else.
_ONE_WORD_LAUNCHERS = frozenset({"env", "uvx", "npx", "bunx"})
_TWO_WORD_LAUNCHERS = frozenset(
    {
        ("uv", "run"),
        ("poetry", "run"),
        ("pipx", "run"),
        ("hatch", "run"),
        ("pdm", "run"),
        ("npm", "exec"),
        ("pnpm", "exec"),
        ("pnpm", "dlx"),
        ("yarn", "dlx"),
        ("yarn", "exec"),
        ("bun", "x"),
    }
)
# A launcher's own options come before the tool. These take the next word as a value.
_OPTIONS_WITH_VALUE = frozenset(
    {
        "--env-file",
        "--unset",
        "--chdir",
        "--split-string",
        "-u",
        "-C",
        "-S",
        "--project",
        "--directory",
        "--group",
        "--only-group",
        "--with",
        "--with-editable",
        "--with-requirements",
        "--from",
        "--spec",
        "--python",
        "--package",
        "--extra",
        "--index",
        "--index-url",
        "--extra-index-url",
        "--default-index",
        "--find-links",
        "--config-file",
        "--cache-dir",
        "--call",
        "-c",
        "-f",
        "-p",
        "-w",
    }
)
# A package manager followed by one of its own subcommands runs a script; any other word
# is a binary it starts, as in `pnpm eslint`, unless it reads as a `name:task` script.
_PACKAGE_MANAGERS = frozenset({"pnpm", "yarn", "bun"})
_PACKAGE_MANAGER_COMMANDS = frozenset(
    {
        "run",
        "test",
        "install",
        "add",
        "exec",
        "dlx",
        "x",
        "ci",
        "build",
        "start",
        "lint",
        "check",
        "typecheck",
        "format",
    }
)
_PYTHON = re.compile(r"python(3(\.\d+)?)?")
_PYTHON_OPTIONS_WITH_VALUE = frozenset({"-W", "-X"})
_ENV_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*")


@dataclass(frozen=True)
class ToolMapping:
    """A `[tools]` config entry: commands that start with `words` run `tool`."""

    words: tuple[str, ...]
    tool: str


# The SQL function `register_tool_function` adds, for queries that group runs by tool.
TOOL_FUNCTION = "tool_of"
_VALID_ENTRY = '"<command start>" = "<tool name>"'


def load_tool_mappings() -> tuple[ToolMapping, ...]:
    """Return the `[tools]` config entries, warning once about each one that is not valid.

    Returns:
        The valid entries, in file order.
    """
    table = core_config.top_level_value("tools")
    where = core_config.table_location(None)
    if table is None:
        return ()
    if not isinstance(table, dict):
        core_config.warn_once(
            f"warning: ignoring tools in {where}; expected a [tools] table"
            f" of {_VALID_ENTRY} entries"
        )
        return ()
    mappings: list[ToolMapping] = []
    for key, value in table.items():
        words = tuple(_split_words(key))
        if words and isinstance(value, str) and value.strip():
            mappings.append(ToolMapping(words=words, tool=value.strip()))
        else:
            core_config.warn_once(
                f'warning: ignoring [tools] entry "{key}" in {where}; expected {_VALID_ENTRY}'
            )
    return tuple(mappings)


def _split_words(command: str) -> list[str]:
    """Split a command into shell words, or on whitespace when its quoting is broken."""
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _skip_launcher(words: list[str]) -> int:
    """Return how many leading words are one launcher and its options, or 0 when none."""
    first = _program_name(words[0])
    if _ENV_ASSIGNMENT.fullmatch(words[0]):
        return 1
    if first in _ONE_WORD_LAUNCHERS:
        skip = 1
    elif len(words) > 1 and (first, words[1]) in _TWO_WORD_LAUNCHERS:
        skip = 2
    elif _PYTHON.fullmatch(first):
        return _python_module_start(words)
    elif (
        len(words) > 1
        and first in _PACKAGE_MANAGERS
        and not words[1].startswith("-")
        and words[1] not in _PACKAGE_MANAGER_COMMANDS
        and not _is_script_name(words[1])
    ):
        return 1
    else:
        return 0
    while skip < len(words) and words[skip].startswith("-"):
        skip += 2 if words[skip] in _OPTIONS_WITH_VALUE else 1
    return skip


def _python_module_start(words: list[str]) -> int:
    """Return how many words `python [options] -m` takes, or 0 when it runs no module."""
    index = 1
    while index < len(words) and words[index].startswith("-"):
        if words[index] == "-m":
            return index + 1
        index += 2 if words[index] in _PYTHON_OPTIONS_WITH_VALUE else 1
    return 0


def _is_script_name(word: str) -> bool:
    """Return whether a word names a project script such as `test:unit`, not a program."""
    return ":" in word


def _program_name(word: str) -> str:
    """Return a program's name without its directory or `@version`, lowercased."""
    name = word.rsplit("/", 1)[-1]
    if "@" in name[1:]:
        name = name[: name.index("@", 1)]
    return name.lower()


def tool_of(command: str | None, mappings: tuple[ToolMapping, ...] = ()) -> str | None:
    """Return the tool a command runs, for grouping runs by tool.

    A `[tools]` mapping whose words start the command wins, the longest first, and its
    name is kept as written. Otherwise common launchers such as `uv run` or `npx` are
    unwrapped and the first word left names the tool. A wrapper such as `just` or `npm`
    names itself, since the tool it starts is not in the command.

    Args:
        command: The command line, or None when none was recorded.
        mappings: The `[tools]` config entries.

    Returns:
        The tool name, or None when the command is blank.
    """
    words = _split_words(command or "")
    if not words:
        return None
    matches = [m for m in mappings if tuple(words[: len(m.words)]) == m.words]
    if matches:
        return max(matches, key=lambda m: len(m.words)).tool
    rest = words
    launcher = words[0]
    while rest and (skip := _skip_launcher(rest)):
        if not _ENV_ASSIGNMENT.fullmatch(rest[0]):
            launcher = rest[0]
        rest = rest[skip:]
    # An option the launcher lists do not know, or a script such as `hatch run test:cov`,
    # is not a tool; name the innermost launcher instead.
    if rest and not rest[0].startswith("-") and not _is_script_name(rest[0]):
        return _program_name(rest[0])
    return _program_name(launcher)


def register_tool_function(conn: sqlite3.Connection) -> None:
    """Add the `tool_of(command)` SQL function to a connection, so a query can group by tool.

    Read the `[tools]` table now, so a config edit applies from the next connection.

    Args:
        conn: The connection to add the function to.
    """
    mappings = load_tool_mappings()
    # A query calls the function once per run, and runs repeat a few commands many times.
    tools: dict[str | None, str | None] = {}

    def cached_tool_of(command: str | None) -> str | None:
        if command not in tools:
            tools[command] = tool_of(command=command, mappings=mappings)
        return tools[command]

    conn.create_function(TOOL_FUNCTION, 1, cached_tool_of, deterministic=True)
