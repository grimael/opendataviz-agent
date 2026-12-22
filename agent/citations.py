"""Dataset citations collected from tool results for the conversational agent."""

from __future__ import annotations

from typing import Any

CITATIONS: dict[str, dict[str, str]] = {
    "worldbank": {
        "label": "World Bank — WDI",
        "kind": "dataset",
        "url": "https://data.worldbank.org",
    },
    "imf": {
        "label": "IMF — World Economic Outlook",
        "kind": "dataset",
        "url": "https://www.imf.org/en/Publications/WEO",
    },
    "projections": {
        "label": "ODIP — projections backtestées",
        "kind": "model",
        "url": "https://github.com/grimael/opendataviz-pipeline",
    },
    "odip": {
        "label": "ODIP — entrepôt OpenDataViz",
        "kind": "dataset",
        "url": "https://github.com/grimael/opendataviz-pipeline",
    },
    "warehouse": {
        "label": "ODIP — entrepôt analytique",
        "kind": "dataset",
        "url": "https://github.com/grimael/opendataviz-pipeline",
    },
    "documentation": {
        "label": "Documentation du projet OpenDataViz",
        "kind": "guide",
        "url": "https://github.com/grimael/opendataviz-pipeline",
    },
}

for key, label, url in (
    ("unicef", "UNICEF", "https://data.unicef.org/open-data/"),
    ("ilostat", "ILOSTAT", "https://ilostat.ilo.org/data/bulk/"),
    ("faostat", "FAOSTAT", "https://www.fao.org/faostat/"),
    ("who", "OMS — Global Health Observatory", "https://www.who.int/data/gho"),
    ("itu", "UIT — Base mondiale des ODD", "https://unstats.un.org/sdgapi/swagger/"),
    ("unesco", "UNESCO — Institut de statistique", "https://databrowser.uis.unesco.org/"),
    ("comtrade", "UN Comtrade", "https://comtrade.un.org/en/api-docs"),
    (
        "afdb",
        "Banque africaine de développement — IATI",
        "https://d-portal.iatistandard.org/ctrack.html?reporting_ref=XM-DAC-46002#view=main",
    ),
):
    CITATIONS[key] = {"label": label, "kind": "dataset", "url": url}


def citation_keys_from_result(result: object) -> set[str]:
    """Collect provider keys from a tool payload so the UI can show sources."""
    keys: set[str] = set()
    if not isinstance(result, dict):
        return keys

    for field in ("indicator", "indicator_x", "indicator_y"):
        indicator = result.get(field)
        if isinstance(indicator, dict) and indicator.get("code"):
            from pipeline.export import indicator_source

            keys.add(indicator_source(str(indicator["code"])))

    chart = result.get("chart")
    if isinstance(chart, dict) and chart.get("source"):
        keys.add(str(chart["source"]))

    headline = result.get("headline_indicators")
    if isinstance(headline, dict):
        for item in headline.values():
            if isinstance(item, dict) and item.get("source"):
                keys.add(str(item["source"]))

    indicators = result.get("indicators")
    if isinstance(indicators, list):
        for item in indicators:
            if isinstance(item, dict) and item.get("source"):
                keys.add(str(item["source"]))

    external = result.get("external_sources")
    if isinstance(external, list):
        for item in external:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            label = str(item.get("label") or "Source externe").strip()
            keys.add(f"web::{label}::{url}")

    if "projections" in result:
        keys.add("projections")
    if "overall_score" in result:
        keys.add("odip")
    if result.get("results") and result.get("query"):
        keys.add("documentation")

    return keys


def build_citations(keys: set[str]) -> list[dict[str, Any]]:
    citations = []
    for key in sorted(keys):
        if key.startswith("web::"):
            parts = key.split("::", 2)
            if len(parts) == 3 and parts[2]:
                citations.append(
                    {"label": parts[1], "kind": "web", "url": parts[2]}
                )
            continue
        citation = CITATIONS.get(key)
        if citation:
            citations.append(
                {
                    "label": citation["label"],
                    "kind": citation["kind"],
                    "url": citation.get("url"),
                }
            )
    return citations


__all__ = ["CITATIONS", "build_citations", "citation_keys_from_result"]
