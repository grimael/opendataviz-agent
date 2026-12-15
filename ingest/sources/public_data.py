"""Utilities for the public statistical APIs and bulk downloads."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping
from csv import DictReader
from datetime import date, timedelta
from io import BytesIO, StringIO, TextIOWrapper
from zipfile import ZipFile

import httpx
import pycountry

from ingest.config import AFDB
from pipeline.config import AFRICAN_COUNTRIES


AFRICAN_M49 = {
    int(country.numeric): country.alpha_3
    for country in pycountry.countries
    if country.alpha_3 in AFRICAN_COUNTRIES
}


def observation(source, code, name, unit, iso3, year, value):
    if iso3 not in AFRICAN_COUNTRIES:
        return None
    try:
        year, value = int(year), float(value)
    except (TypeError, ValueError):
        return None
    if not 1900 <= year <= 2100 or not math.isfinite(value):
        return None
    return {
        "country_iso3": iso3,
        "country_name": AFRICAN_COUNTRIES[iso3]["name"],
        "indicator_code": code,
        "indicator_name": name,
        "year": year,
        "value": value,
        "unit": unit,
        "frequency": "A",
        "is_forecast": False,
        "source": source,
    }


def faostat_rows(meta):
    if meta.code != "FS":
        return []
    url = "https://bulks-faostat.fao.org/production/Food_Security_Data_E_All_Data_(Normalized).zip"
    response = httpx.get(url, timeout=60, follow_redirects=True)
    response.raise_for_status()
    rows = []
    with ZipFile(BytesIO(response.content)) as archive:
        with archive.open("Food_Security_Data_E_All_Data_(Normalized).csv") as member:
            for item in DictReader(TextIOWrapper(member, encoding="latin-1")):
                if item["Item Code"] != "210041" or item["Unit"] != "%":
                    continue
                area = item["Area Code (M49)"].lstrip("'")
                period = item["Year"].split("-")
                if not area.isdigit() or len(period) != 2:
                    continue
                # FAOSTAT publishes a three-year average, represented by its midpoint.
                year = (int(period[0]) + int(period[1])) // 2
                row = observation("faostat", meta.code, meta.name + " (three-year average)",
                                  meta.unit, AFRICAN_M49.get(int(area)), year, item["Value"])
                if row:
                    rows.append(row)
    return rows


def ilostat_rows(meta):
    series = {
        "UNE_DEAP_SEX_AGE_RT": "UNE_DEAP_SEX_AGE_RT",
        "EMP_TEMP_SEX_AGE_STE_NB": "EMP_NIFL_SEX_RT",
        "EAP_DWAP_SEX_AGE_RT": "EAP_DWAP_SEX_AGE_RT",
        "YTH_NEET_SEX_RT": "EIP_NEET_SEX_RT",
    }[meta.code]
    response = httpx.get("https://rplumber.ilo.org/data/indicator/",
                         params={"id": f"{series}_A"}, timeout=90)
    response.raise_for_status()
    by_key = {}
    for item in DictReader(StringIO(response.content.decode("utf-8-sig"))):
        if item.get("sex") != "SEX_T" or item.get("classif1") not in {
            None, "", "AGE_YTHADULT_YGE15", "AGE_AGGREGATE_YGE15"
        }:
            continue
        row = observation("ilostat", meta.code, meta.name, meta.unit, item.get("ref_area"),
                          item.get("time"), item.get("obs_value"))
        if row:
            key = row["country_iso3"], row["year"]
            source = item.get("source") or ""
            rank = (not source.startswith("XA:"), source)
            if key not in by_key or rank < by_key[key][0]:
                by_key[key] = rank, row
    return [row for _, row in by_key.values()]


def itu_rows(meta):
    series = {"INT_USERS": "IT_USE_ii99", "BBD_SUB": "IT_NET_BBND"}.get(meta.code)
    if not series:
        return []
    url = "https://unstats.un.org/SDGAPI/v1/sdg/Series/Data"
    rows = {}
    params = [("seriesCode", series), ("pageSize", "1000")]
    params.extend(("areaCode", str(code)) for code in AFRICAN_M49)
    with httpx.Client(timeout=60) as client:
        for page in range(1, 100):
            response = client.get(url, params=[*params, ("page", str(page))])
            response.raise_for_status()
            payload = response.json()
            for item in payload["data"]:
                dimensions: Mapping = item.get("dimensions", {})
                if (dimensions.get("Sex", "BOTHSEX") != "BOTHSEX"
                        or dimensions.get("Reporting Type", "G") != "G"
                        or dimensions.get("Type of speed", "ANYS") != "ANYS"
                        or (meta.code == "BBD_SUB" and item.get("attributes", {}).get("Units") != "PER_100_POP")):
                    continue
                iso3 = AFRICAN_M49.get(int(item["geoAreaCode"]))
                row = observation("itu", meta.code, meta.name, meta.unit, iso3,
                                  item["timePeriodStart"], item["value"])
                if row:
                    rows.setdefault((iso3, row["year"]), row)
            if page >= payload["totalPages"]:
                return list(rows.values())
    raise ValueError("SDG API pagination did not complete")


def afdb_rows(meta, fetch):
    """Count distinct AfDB-published activities by recipient country and start year."""
    payload = fetch(f"{AFDB.base_url}/q", {
        "reporting_ref": "XM-DAC-46002",
        "from": "act,country",
        "select": "aid,country_code,day_start",
        "limit": 20000,
    })
    records = payload["rows"]
    if len(records) >= 20000:
        raise ValueError("IATI activity query reached its row limit")
    countries = {country["iso2"]: iso3 for iso3, country in AFRICAN_COUNTRIES.items()}
    activities = defaultdict(set)
    for item in records:
        iso3 = countries.get(item.get("country_code"))
        if iso3 and item.get("aid") and isinstance(item.get("day_start"), int):
            year = (date(1970, 1, 1) + timedelta(days=item["day_start"])).year
            activities[iso3, year].add(item["aid"])
    return [
        row for (iso3, year), ids in sorted(activities.items())
        if (row := observation(AFDB.key, meta.code, meta.name, meta.unit, iso3, year, len(ids)))
    ]
