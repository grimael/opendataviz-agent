"""Tests for the multi-source completeness contract."""

import pytest

from pipeline import multi_source
from pipeline.config import PUBLISHED_SECONDARY_INDICATORS

_SOURCE_MODULES = {
    "imf": ("ingest.sources.imf_weo", "imf_weo_resource"),
    "unicef": ("ingest.sources.unicef", "unicef_observations_resource"),
    "ilostat": ("ingest.sources.ilostat", "ilostat_observations_resource"),
    "faostat": ("ingest.sources.faostat", "faostat_observations_resource"),
    "who": ("ingest.sources.who", "who_observations_resource"),
    "itu": ("ingest.sources.itu", "itu_observations_resource"),
    "unesco": ("ingest.sources.unesco", "unesco_observations_resource"),
    "comtrade": ("ingest.sources.comtrade", "comtrade_observations_resource"),
    "afdb": ("ingest.sources.afdb", "afdb_observations_resource"),
}


def _install_fakes(monkeypatch, overrides=None):
    overrides = overrides or {}
    import importlib

    for source, (module_name, attr) in _SOURCE_MODULES.items():
        module = importlib.import_module(module_name)

        def make_gen(source=source):
            def gen(*args, **kwargs):
                yield [
                    {
                        "source": source,
                        "indicator_code": code,
                        "country_iso3": "KEN",
                        "country_name": "Kenya",
                        "indicator_name": code,
                        "year": 2024,
                        "value": 1.0,
                        "unit": "%",
                    }
                    for code in PUBLISHED_SECONDARY_INDICATORS[source]
                ]

            return gen

        monkeypatch.setattr(module, attr, overrides.get(source, make_gen()))


def test_collect_source_rows_accepts_complete_contract(monkeypatch):
    _install_fakes(monkeypatch)
    rows = multi_source._collect_source_rows()
    assert len(rows) == 28


def test_collect_source_rows_rejects_missing_expected_indicator(monkeypatch):
    def partial_unesco(*args, **kwargs):
        yield [
            {
                "source": "unesco",
                "indicator_code": "LR_AG15T24",
                "country_iso3": "KEN",
                "year": 2024,
                "value": 80.0,
            }
        ]

    _install_fakes(monkeypatch, {"unesco": partial_unesco})
    with pytest.raises(RuntimeError, match="unesco_ner_1"):
        multi_source._collect_source_rows()


def test_collect_source_rows_rejects_failed_source(monkeypatch):
    def broken_who(*args, **kwargs):
        raise RuntimeError("WHO timeout")
        yield  # pragma: no cover

    _install_fakes(monkeypatch, {"who": broken_who})
    with pytest.raises(RuntimeError, match="who: WHO timeout"):
        multi_source._collect_source_rows()
