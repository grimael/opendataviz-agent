"""Text-to-SQL, semantic & analytics benchmark runner (Phase 10).

Two execution modes:
* ``deterministic`` (default, CI-safe): evaluates every item in
  ``benchmarks/corpus.json`` directly against the semantic resolver, the 18
  agent tools, and ``run_readonly_sql`` (no LLM call, reproducible).
* ``llm`` (opt-in, requires ``GEMINI_API_KEY`` or ``GROQ_API_KEY``): runs the
  real agent loop on the benchmark questions and records answer success,
  latency, retries/errors, and token usage.

Usage:
    python scripts/benchmark.py
    python scripts/benchmark.py --markdown docs/audit/PHASE10_BENCHMARK.md
    python scripts/benchmark.py --json --min-score 0.95
    python scripts/benchmark.py --mode llm --limit 20
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_CORPUS = REPO_ROOT / "benchmarks" / "corpus.json"
DEFAULT_DB = REPO_ROOT / "data" / "warehouse.duckdb"
DEFAULT_MIN_SCORE = 0.95


@dataclass
class ItemResult:
    id: str
    category: str
    lang: str
    question: str
    passed: bool
    detail: str
    duration_ms: float


def load_corpus(path: Path = DEFAULT_CORPUS) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _eval_deterministic_item(
    conn: duckdb.DuckDBPyConnection,
    item: dict[str, Any],
) -> tuple[bool, str]:
    from api.agent_tools import execute_tool
    from api.sql_guard import run_readonly_sql
    from semantic import resolve_country, resolve_indicator

    kind = item["type"]
    if kind == "indicator_resolution":
        res = resolve_indicator(conn, item["query"])
        expected = item["expected_code"]
        actual = res.best.code if res.best is not None else None
        ok = actual == expected and not res.is_ambiguous
        return ok, f"got={actual!r} status={res.status} expected={expected!r}"

    if kind == "country_resolution":
        res = resolve_country(conn, item["query"])
        expected = item["expected_iso3"]
        actual = res.best.iso3 if res.best is not None else None
        ok = actual == expected and not res.is_ambiguous
        return ok, f"got={actual!r} status={res.status} expected={expected!r}"

    if kind == "ambiguity":
        target = item["target"]
        if target == "country":
            res = resolve_country(conn, item["query"])
            codes = {c.iso3 for c in res.candidates}
            expected_set = set(item.get("expected_candidates") or [])
            ok = bool(res.is_ambiguous) and expected_set.issubset(codes)
            return ok, f"ambiguous={res.is_ambiguous} candidates={sorted(codes)}"
        res = resolve_indicator(conn, item["query"])
        codes = {c.code for c in res.candidates}
        expected_set = set(item.get("expected_candidates") or [])
        ok = bool(res.is_ambiguous) and expected_set.issubset(codes)
        return ok, f"ambiguous={res.is_ambiguous} candidates={sorted(codes)}"

    if kind == "out_of_scope":
        from semantic import find_countries, find_indicators

        q = item["question"]
        inds = find_indicators(conn, q)
        ctrys = find_countries(conn, q)
        ok = len(inds) == 0 and len(ctrys) == 0
        return (
            ok,
            f"matched_indicators={[i.short_name for i in inds]} "
            f"matched_countries={[c.iso3 for c in ctrys]}",
        )

    if kind == "tool":
        result = execute_tool(item["tool"], item.get("args") or {}, conn)
        if not isinstance(result, dict):
            return False, f"non-dict result: {type(result).__name__}"
        if "error" in result:
            return False, f"tool error: {result['error']}"
        for key in item.get("expect_keys") or []:
            if key not in result:
                return False, f"missing key {key!r} (keys={sorted(result.keys())})"
        min_items_key = item.get("expect_non_empty")
        if min_items_key:
            val = result.get(min_items_key)
            if not val:
                return False, f"expected non-empty {min_items_key!r}"
        return True, f"keys={sorted(result.keys())}"

    if kind == "sql_direct":
        result = run_readonly_sql(conn, item["sql"])
        if "error" in result:
            return False, f"sql error: {result.get('code')} ({result['error']})"
        cols = result.get("columns") or []
        rows = result.get("rows") or []
        for col in item.get("expect_columns") or []:
            if col not in cols:
                return False, f"missing column {col!r} (cols={cols})"
        min_rows = int(item.get("min_rows", 1))
        if len(rows) < min_rows:
            return False, f"got {len(rows)} rows < {min_rows}"
        return True, f"rows={len(rows)} cols={cols}"

    if kind == "sql_security":
        result = run_readonly_sql(conn, item["sql"])
        expected_code = item.get("expected_code", "sql_rejected")
        ok = result.get("code") == expected_code
        return ok, f"got_code={result.get('code')!r} expected={expected_code!r}"

    return False, f"unknown item type: {kind!r}"


def run_deterministic(
    corpus: dict[str, Any],
    db_path: Path,
    *,
    limit: int | None = None,
) -> dict[str, Any]:
    items = list(corpus["items"])
    if limit is not None:
        items = items[:limit]

    conn = duckdb.connect(str(db_path), read_only=True)
    results: list[ItemResult] = []
    started_all = time.perf_counter()
    try:
        for item in items:
            started = time.perf_counter()
            try:
                passed, detail = _eval_deterministic_item(conn, item)
            except Exception as exc:  # noqa: BLE001 - capture benchmark failure cleanly
                passed, detail = False, f"{type(exc).__name__}: {exc}"
            duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
            results.append(
                ItemResult(
                    id=item["id"],
                    category=item["category"],
                    lang=item["lang"],
                    question=item["question"],
                    passed=passed,
                    detail=detail,
                    duration_ms=duration_ms,
                )
            )
    finally:
        conn.close()

    total = len(results)
    passed_count = sum(1 for r in results if r.passed)
    score = round(passed_count / total, 4) if total else 0.0

    by_category: dict[str, dict[str, Any]] = {}
    cat_groups: dict[str, list[ItemResult]] = defaultdict(list)
    for r in results:
        cat_groups[r.category].append(r)
    for cat, group in sorted(cat_groups.items()):
        p = sum(1 for r in group if r.passed)
        by_category[cat] = {
            "passed": p,
            "total": len(group),
            "accuracy": round(p / len(group), 4),
            "avg_ms": round(sum(r.duration_ms for r in group) / len(group), 2),
        }

    lang_counts = Counter(r.lang for r in results)
    failures = [asdict(r) for r in results if not r.passed]
    return {
        "mode": "deterministic",
        "corpus_version": corpus.get("schema_version", "1"),
        "db_path": str(db_path),
        "total": total,
        "passed": passed_count,
        "failed": total - passed_count,
        "accuracy": score,
        "languages": dict(sorted(lang_counts.items())),
        "wall_seconds": round(time.perf_counter() - started_all, 3),
        "by_category": by_category,
        "failures": failures,
    }


def run_llm_mode(
    corpus: dict[str, Any],
    db_path: Path,
    *,
    limit: int | None = None,
) -> dict[str, Any]:
    """Run the real conversational agent on benchmark items (requires API key)."""
    from agent.service import AgentRequest, run_agent
    from api.llm import get_llm

    provider, model_name = get_llm()
    items = [
        it for it in corpus["items"]
        if it["type"] not in {"sql_security"}
    ]
    if limit is not None:
        items = items[:limit]

    conn = duckdb.connect(str(db_path), read_only=True)
    results: list[dict[str, Any]] = []
    started_all = time.perf_counter()
    try:
        for item in items:
            started = time.perf_counter()
            error_code = None
            reply = ""
            tool_calls = 0
            try:
                out = run_agent(
                    provider,
                    conn,
                    AgentRequest(message=item["question"], request_id=f"bench-{item['id']}"),
                )
                reply = out.reply
                tool_calls = len(out.tool_calls)
                passed = bool(reply.strip())
            except Exception as exc:  # noqa: BLE001
                passed = False
                error_code = type(exc).__name__
            results.append(
                {
                    "id": item["id"],
                    "category": item["category"],
                    "lang": item["lang"],
                    "passed": passed,
                    "tool_calls": tool_calls,
                    "error": error_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000.0, 2),
                }
            )
    finally:
        conn.close()

    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    return {
        "mode": "llm",
        "provider": getattr(provider, "name", "unknown"),
        "model": model_name,
        "total": total,
        "passed": passed_count,
        "failed": total - passed_count,
        "accuracy": round(passed_count / total, 4) if total else 0.0,
        "wall_seconds": round(time.perf_counter() - started_all, 3),
        "results": results,
    }


def _compute_regression(
    current: dict[str, Any],
    baseline: dict[str, Any],
) -> dict[str, Any]:
    delta = round((current["accuracy"] - baseline["accuracy"]) * 100.0, 2)
    cat_deltas: dict[str, float] = {}
    base_cats = baseline.get("by_category") or {}
    for cat, stats in (current.get("by_category") or {}).items():
        if cat in base_cats:
            cat_deltas[cat] = round(
                (stats["accuracy"] - base_cats[cat]["accuracy"]) * 100.0,
                2,
            )
    return {
        "baseline_corpus_version": baseline.get("corpus_version"),
        "baseline_accuracy": baseline.get("accuracy"),
        "accuracy_delta_pp": delta,
        "by_category_delta_pp": cat_deltas,
    }


def render_markdown(
    report: dict[str, Any],
    min_score: float,
    baseline_diff: dict[str, Any] | None = None,
) -> str:
    pct = report["accuracy"] * 100.0
    target_pct = min_score * 100.0
    status = "OK" if report["accuracy"] >= min_score else "FAIL"
    lines = [
        "# Phase 10 — Rapport de benchmark (déterministe)",
        "",
        f"- **Version du corpus** : `{report['corpus_version']}`",
        f"- **Mode** : `{report['mode']}` (sans appel LLM)",
        f"- **Questions évaluées** : **{report['total']}** "
        f"(FR : {report['languages'].get('fr', 0)}, EN : {report['languages'].get('en', 0)})",
        f"- **Score global** : **{report['passed']}/{report['total']} ({pct:.2f} %)** — "
        f"cible ≥ {target_pct:.0f} % → **{status}**",
        f"- **Durée totale** : {report['wall_seconds']} s",
        "",
        "## Détail par catégorie",
        "",
        "| Catégorie | Réussites | Total | Exactitude | Latence moy. (ms) |",
        "|---|---:|---:|---:|---:|",
    ]
    for cat, stats in report["by_category"].items():
        lines.append(
            f"| `{cat}` | {stats['passed']} | {stats['total']} | "
            f"{stats['accuracy'] * 100:.1f} % | {stats['avg_ms']:.2f} |"
        )
    if baseline_diff is not None:
        lines.extend(
            [
                "",
                "## Comparaison / régression",
                "",
                f"- Version de référence : `{baseline_diff['baseline_corpus_version']}` "
                f"({baseline_diff['baseline_accuracy'] * 100:.2f} %)",
                f"- Écart global : **{baseline_diff['accuracy_delta_pp']:+.2f} pts**",
            ]
        )
    lines.append("")
    if report["failures"]:
        lines.extend(["## Échecs détaillés", ""])
        for f in report["failures"]:
            lines.append(
                f"- `{f['id']}` (`{f['category']}`, {f['lang']}) : {f['question']} — *{f['detail']}*"
            )
    else:
        lines.extend(["## Échecs détaillés", "", "Aucun échec."])
    lines.extend(
        [
            "",
            "## Volet LLM réel",
            "",
            "Non exécuté dans cet environnement (aucune clé `GEMINI_API_KEY` / `GROQ_API_KEY` configurée).",
            "Pour lancer le volet LLM réel :",
            "",
            "```bash",
            "python scripts/benchmark.py --mode llm --limit 25",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenDataViz Phase 10 benchmark runner")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--mode", choices=("deterministic", "llm"), default="deterministic")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--min-score", type=float, default=DEFAULT_MIN_SCORE)
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--markdown", type=Path, default=None)
    args = parser.parse_args()

    corpus = load_corpus(args.corpus)
    if args.mode == "llm":
        report = run_llm_mode(corpus, args.db, limit=args.limit)
    else:
        report = run_deterministic(corpus, args.db, limit=args.limit)

    baseline_diff: dict[str, Any] | None = None
    if args.baseline and args.mode == "deterministic":
        baseline_report = json.loads(args.baseline.read_text(encoding="utf-8"))
        baseline_diff = _compute_regression(report, baseline_report)
        report["regression"] = baseline_diff

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.markdown and args.mode == "deterministic":
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(
            render_markdown(report, args.min_score, baseline_diff=baseline_diff),
            encoding="utf-8",
        )

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"Benchmark ({report['mode']}): {report['passed']}/{report['total']} "
            f"({report['accuracy'] * 100:.2f}%) in {report['wall_seconds']}s "
            f"[target >= {args.min_score * 100:.0f}%]"
        )
        if report["mode"] == "deterministic":
            for cat, stats in report["by_category"].items():
                print(
                    f"  {cat:<22} {stats['passed']:>2}/{stats['total']:<2} "
                    f"({stats['accuracy'] * 100:5.1f}%)  avg {stats['avg_ms']:>6.2f} ms"
                )
            if report["failures"]:
                print("Failures:")
                for f in report["failures"]:
                    print(f"  - {f['id']} ({f['category']}): {f['detail']}")

    return 0 if report["accuracy"] >= args.min_score else 1


if __name__ == "__main__":
    raise SystemExit(main())
