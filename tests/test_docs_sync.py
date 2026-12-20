"""Automated documentation <-> code consistency checks (Phase 9).

Catches drift between the running API/agent surface and the operator docs:
* environment variables read in ``api/`` and ``agent/`` must appear in ``.env.example``;
* HTTP routes exposed by FastAPI must be listed in ``README.md``;
* tool names declared in ``TOOL_SCHEMAS`` must be listed in ``README.md``;
* the retired legacy dashboard origin must not reappear in active config.
"""

from __future__ import annotations

import pathlib
import re

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

# Platform-provided env vars that are intentionally not set in .env.example.
PLATFORM_ENV_VARS = frozenset({"RENDER"})

_ENV_CALL_RE = re.compile(
    r"""(?:os\.(?:getenv|environ(?:\.get)?)|_env_[a-z_]+|_flag|_int_env|[a-z_]*env[a-z_]*)\s*\(\s*["']([A-Z][A-Z0-9_]+)["']"""
)
_ENV_SUBSCRIPT_RE = re.compile(r"""os\.environ\s*\[\s*["']([A-Z][A-Z0-9_]+)["']\s*\]""")
_ENV_EXAMPLE_RE = re.compile(r"(?m)^#?\s*([A-Z][A-Z0-9_]+)=")


def _code_env_vars(*dirs: str) -> set[str]:
    found: set[str] = set()
    for directory in dirs:
        base = REPO_ROOT / directory
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            if "tests" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for pattern in (_ENV_CALL_RE, _ENV_SUBSCRIPT_RE):
                found.update(pattern.findall(text))
    return found


def test_api_and_agent_env_vars_are_documented_in_env_example():
    used = _code_env_vars("api", "agent") - PLATFORM_ENV_VARS
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    documented = set(_ENV_EXAMPLE_RE.findall(env_example))
    missing = sorted(used - documented)
    assert not missing, f"Env vars used in api/ or agent/ but missing from .env.example: {missing}"


def test_env_example_has_no_dead_legacy_origin_value():
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for line in env_example.splitlines():
        if line.startswith("ALLOWED_ORIGINS="):
            assert "opendataviz-dashboard.onrender.com" not in line


def test_readme_documents_all_http_routes():
    pytest.importorskip("fastapi")
    from api.main import app

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    schema = app.openapi()
    expected_paths = set(schema["paths"].keys()) | {
        "/health/live",
        "/health/ready",
        "/metrics",
    }
    missing = sorted(path for path in expected_paths if f"`{path}`" not in readme)
    assert not missing, f"Routes missing from README.md: {missing}"


def test_readme_documents_all_agent_tools():
    from api.agent_tools import TOOL_SCHEMAS

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    names = {schema["function"]["name"] for schema in TOOL_SCHEMAS}
    missing = sorted(name for name in names if f"`{name}`" not in readme)
    assert not missing, f"Agent tools missing from README.md: {missing}"
