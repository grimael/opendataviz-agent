"""LangGraph copilot grounded on the ODIP warehouse.

The graph is deliberately deterministic in this slice: it classifies the
question, collects warehouse facts, then composes an answer with explicit
citations. An LLM can be added as a later node without changing the tool
layer or the API contract.
"""

from __future__ import annotations

import re
from typing import Any, TypedDict

import duckdb
from langgraph.graph import END, START, StateGraph
from pipeline.export import indicator_source

from .intelligence import compute_country_intelligence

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
    ("afdb", "Banque africaine de développement — IATI", "https://d-portal.iatistandard.org/ctrack.html?reporting_ref=XM-DAC-46002#view=main"),
):
    CITATIONS[key] = {"label": label, "kind": "dataset", "url": url}

INDICATOR_KEYWORDS: list[tuple[str, list[str]]] = [
    ("gdp_per_capita_ppp", ["pib par habitant", "pib/habitant", "pib par tête"]),
    ("gdp_growth", ["croissance", "growth"]),
    ("gdp", ["pib", "gdp", "produit intérieur brut"]),
    ("inflation", ["inflation", "prix"]),
    ("unemployment", ["chômage", "chomage", "emploi"]),
    ("life_expectancy", ["espérance de vie", "esperance de vie", "longévité"]),
    ("literacy_rate", ["alphabétisation", "alphabetisation", "littératie"]),
    ("internet_users", ["internet"]),
    ("government_debt", ["dette"]),
    ("population", ["population", "habitants"]),
    ("electricity_access", ["électricité", "electricite"]),
]

PROJECTION_WORDS = ["projection", "prévision", "prevision", "2029", "futur", "horizon"]
PROFILE_WORDS = ["profil", "score", "digital twin", "intelligence", "situation", "bilan"]


class CopilotState(TypedDict, total=False):
    conn: Any
    question: str
    country_hint: str | None
    intent: str
    countries: list[str]
    indicator: str | None
    context: dict[str, Any]
    citations: list[dict[str, str]]
    tools: list[str]
    answer: str


def _country_rows(conn: duckdb.DuckDBPyConnection) -> list[tuple[str, str]]:
    return conn.execute(
        "SELECT iso3_code, country_name FROM dim_country ORDER BY length(country_name) DESC"
    ).fetchall()


def _match_countries(conn: duckdb.DuckDBPyConnection, question: str) -> list[str]:
    lowered = question.lower()
    remaining = lowered
    matches: list[str] = []
    # Longest names first, then mask the matched span so "Niger" cannot match
    # inside "Nigeria" (or "Congo" inside "DR Congo").
    for iso3, name in _country_rows(conn):
        pattern = rf"(?<!\w){re.escape(name.lower())}(?!\w)"
        if re.search(pattern, remaining):
            matches.append(iso3)
            remaining = remaining.replace(name.lower(), " ")
    for iso3, _ in _country_rows(conn):
        pattern = rf"(?<!\w){re.escape(iso3.lower())}(?!\w)"
        if re.search(pattern, remaining):
            matches.append(iso3)
    return matches


def _match_indicator(question: str) -> str | None:
    lowered = question.lower()
    for short, keywords in INDICATOR_KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            return short
    return None


def classify(state: CopilotState) -> dict[str, Any]:
    conn = state["conn"]
    question = state["question"]
    lowered = question.lower()
    countries = _match_countries(conn, question)
    if state.get("country_hint"):
        hint = state["country_hint"].upper()
        if hint not in countries:
            countries.insert(0, hint)

    catalogue = conn.execute("""
        SELECT indicator_code, indicator_name, short_name FROM dim_indicator
        ORDER BY LENGTH(indicator_name) DESC, indicator_code
    """).fetchall()
    indicator = next((
        short for code, name, short in catalogue
        if any(re.search(rf"(?<!\w){re.escape(term.lower())}(?!\w)", lowered)
               for term in (code, name, short))
    ), None) or _match_indicator(question)
    is_projection = any(word in lowered for word in PROJECTION_WORDS)
    is_profile = any(word in lowered for word in PROFILE_WORDS)

    if len(countries) >= 2:
        intent = "compare"
    elif is_projection:
        intent = "projection"
    elif is_profile:
        intent = "profile"
    elif indicator and countries:
        intent = "indicator"
    elif indicator:
        intent = "ranking"
    elif countries:
        intent = "profile"
    else:
        intent = "help"

    return {
        "intent": intent,
        "countries": countries[:3],
        "indicator": indicator,
    }


def _latest_indicator_rows(
    conn: duckdb.DuckDBPyConnection,
    short: str,
    iso3: str | None = None,
) -> list[tuple[str, str, float, int, bool, str]]:
    params: list[Any] = [short]
    country_filter = ""
    if iso3:
        country_filter = "AND dc.iso3_code = ?"
        params.append(iso3)
    return conn.execute(
        f"""
        WITH latest AS (
            SELECT
                dc.iso3_code,
                dc.country_name,
                di.unit,
                f.value,
                COALESCE(f.is_imputed, FALSE) AS is_imputed,
                dd.year,
                ROW_NUMBER() OVER (
                    PARTITION BY dc.iso3_code, di.short_name
                    ORDER BY dd.year DESC
                ) AS rn
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.short_name = ? AND f.value IS NOT NULL {country_filter}
        )
        SELECT iso3_code, country_name, value, year, is_imputed, unit
        FROM latest
        WHERE rn = 1
        ORDER BY value DESC
        """,
        params,
    ).fetchall()


def _projection_rows(
    conn: duckdb.DuckDBPyConnection,
    short: str,
    iso3: str | None = None,
) -> list[tuple[str, str, int, float, str, float | None]]:
    params: list[Any] = [short]
    country_filter = ""
    if iso3:
        country_filter = "AND dc.iso3_code = ?"
        params.append(iso3)
    return conn.execute(
        f"""
        SELECT dc.iso3_code, dc.country_name, p.year, p.projected_value,
               p.method, p.mase
        FROM projections p
        JOIN dim_indicator di ON p.indicator_key = di.indicator_key
        JOIN dim_country dc ON p.country_key = dc.country_key
        WHERE di.short_name = ? AND p.is_reliable = TRUE {country_filter}
        ORDER BY dc.country_name, p.year DESC
        """,
        params,
    ).fetchall()


def _fmt(value: float) -> str:
    """French number formatting with adaptive precision."""
    if abs(value) >= 1000:
        rendered = f"{value:,.0f}"
    elif abs(value) >= 10:
        rendered = f"{value:,.1f}"
    else:
        rendered = f"{value:,.2f}"
    return rendered.replace(",", " ").replace(".", ",")


def _indicator_label(conn: duckdb.DuckDBPyConnection, short: str) -> str:
    row = conn.execute(
        "SELECT indicator_name FROM dim_indicator WHERE short_name = ? LIMIT 1",
        [short],
    ).fetchone()
    return row[0] if row else short


def collect(state: CopilotState) -> dict[str, Any]:
    conn = state["conn"]
    intent = state["intent"]
    countries = state.get("countries", [])
    indicator = state.get("indicator") or "gdp"
    context: dict[str, Any] = {}
    citations: list[dict[str, str]] = []
    tools: list[str] = []

    if intent == "profile" and countries:
        payload = compute_country_intelligence(conn, countries[0])
        context["profile"] = payload
        tools.append("country_intelligence")
        citations.append(CITATIONS["worldbank"])

    elif intent == "indicator" and countries:
        rows = _latest_indicator_rows(conn, indicator, countries[0])
        context["values"] = rows
        context["indicator"] = indicator
        tools.append("latest_indicator")

    elif intent == "compare" and countries:
        rows = []
        for iso3 in countries:
            rows.extend(_latest_indicator_rows(conn, indicator, iso3))
        context["values"] = rows
        context["indicator"] = indicator
        context["profiles"] = [
            compute_country_intelligence(conn, iso3) for iso3 in countries
        ]
        tools.extend(["latest_indicator", "country_intelligence"])

    elif intent == "projection" and countries:
        rows = _projection_rows(conn, indicator, countries[0])
        context["projections"] = rows
        context["indicator"] = indicator
        tools.append("projections")
        citations.append(CITATIONS["projections"])

    elif intent == "ranking":
        rows = _latest_indicator_rows(conn, indicator)
        context["values"] = rows[:8]
        context["indicator"] = indicator
        tools.append("latest_indicator")

    if context.get("values"):
        match = conn.execute(
            "SELECT indicator_code FROM dim_indicator WHERE short_name = ?", [indicator]
        ).fetchone()
        if match:
            citations.append(CITATIONS.get(indicator_source(match[0]), CITATIONS["warehouse"]))

    return {"context": context, "citations": citations, "tools": tools}


def _profile_answer(conn: duckdb.DuckDBPyConnection, payload: dict[str, Any]) -> str:
    scores = payload.get("scores", [])
    score_text = ", ".join(
        f"{score['label']} {round(score['score'])}/100"
        for score in scores
        if score.get("score") is not None
    )
    headline = payload.get("headline", {})
    parts = []
    for short in ("gdp", "gdp_growth", "life_expectancy", "internet_users", "government_debt"):
        point = headline.get(short)
        if not point:
            continue
        label = _indicator_label(conn, short)
        nature = "estimé" if point["is_imputed"] else "observé"
        parts.append(f"{label} : {_fmt(point['value'])} ({point['year']}, {nature})")

    coverage = payload.get("coverage", {})
    lines = [
        f"{payload['name']} ({payload['iso3']}) — {payload.get('region') or 'région inconnue'}, "
        f"{payload.get('income_level') or 'revenu inconnu'}.",
        f"Couverture : {coverage.get('observed_pct', 0)} % des indicateurs observés.",
    ]
    if score_text:
        lines.append(f"Scores continentaux : {score_text}.")
    if parts:
        lines.append("Dernières valeurs : " + "; ".join(parts) + ".")
    projections = payload.get("projections", [])
    if projections:
        top = projections[0]
        lines.append(
            f"Projection fiable : {_indicator_label(conn, top['indicator'])} "
            f"à {_fmt(top['value'])} en {top['year']} (MASE {top['mase']})."
        )
    return " ".join(lines)


def answer(state: CopilotState) -> dict[str, Any]:
    conn = state["conn"]
    intent = state["intent"]
    context = state.get("context", {})
    indicator = context.get("indicator") or state.get("indicator") or "gdp"
    label = _indicator_label(conn, indicator)

    if intent == "help" or not context:
        text = (
            "Je réponds à partir de l'entrepôt ODIP. Exemples de questions : "
            "« Quel est le PIB du Kenya ? », « Compare le Kenya et le Nigeria », "
            "« Quelles sont les projections de croissance du Sénégal ? », "
            "« Donne-moi le profil du Ghana »."
        )
    elif intent == "profile":
        text = _profile_answer(conn, context["profile"])
    elif intent == "indicator":
        rows = context.get("values", [])
        if rows:
            iso3, name, value, year, imputed, unit = rows[0]
            nature = "valeur estimée" if imputed else "valeur observée"
            text = (
                f"{name} ({iso3}) : {_fmt(value)} {unit} pour {label} "
                f"en {year} ({nature})."
            )
        else:
            text = f"Aucune valeur disponible pour {label} et ce pays."
    elif intent == "compare":
        rows = context.get("values", [])
        if rows:
            values = "; ".join(
                f"{name} {_fmt(value)} ({year})" for _, name, value, year, _, _ in rows
            )
            text = f"Comparaison — {label} : {values}."
        else:
            text = f"Aucune comparaison disponible pour {label}."
        profiles = context.get("profiles", [])
        if profiles:
            scores = "; ".join(
                f"{p['name']} : "
                + ", ".join(
                    f"{s['label']} {round(s['score'])}"
                    for s in p.get("scores", [])
                    if s.get("score") is not None
                )
                for p in profiles
            )
            text += f" Scores : {scores}."
    elif intent == "projection":
        rows = context.get("projections", [])
        if rows:
            _, name, year, value, method, mase = rows[0]
            text = (
                f"{name} : {label} projeté à {_fmt(value)} en {year} "
                f"(méthode {method}, MASE {mase})."
            )
        else:
            text = f"Aucune projection fiable disponible pour {label}."
    elif intent == "ranking":
        rows = context.get("values", [])
        if rows:
            top = "; ".join(
                f"{index}. {name} {_fmt(value)}" for index, (_, name, value, _, _, _) in enumerate(rows, start=1)
            )
            text = f"Classement — {label} : {top}."
        else:
            text = f"Aucune donnée pour {label}."
    else:
        text = "Je n'ai pas pu construire de réponse à partir des données disponibles."

    return {"answer": text}


def build_graph():
    graph = StateGraph(CopilotState)
    graph.add_node("classify", classify)
    graph.add_node("collect", collect)
    graph.add_node("answer", answer)
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "collect")
    graph.add_edge("collect", "answer")
    graph.add_edge("answer", END)
    return graph.compile()


GRAPH = build_graph()


def run_copilot(
    conn: duckdb.DuckDBPyConnection,
    question: str,
    country_iso3: str | None = None,
) -> dict[str, Any]:
    result = GRAPH.invoke(
        {
            "conn": conn,
            "question": question,
            "country_hint": country_iso3,
        }
    )
    return {
        "answer": result.get("answer", ""),
        "citations": result.get("citations", []),
        "tools_used": result.get("tools", []),
        "intent": result.get("intent", "help"),
        "mode": "deterministic",
    }
