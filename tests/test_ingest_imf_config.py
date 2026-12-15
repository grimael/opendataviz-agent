"""Configuration tests for IMF WEO ingestion."""

from ingest.config import (
    DATASETS,
    IMF,
    IMF_BASE_URL,
    IMF_WEO,
    IMF_WEO_INDICATORS,
    IMF_WEO_INDICATORS_BY_CODE,
    RAW_DATA_DIR,
    SOURCES,
)


EXPECTED_CODES = {
    "NGDP_RPCH",
    "NGDPD",
    "NGDPDPC",
    "PCPIPCH",
    "LUR",
    "GGXWDG_NGDP",
    "BCA_NGDPD",
}


def test_imf_weo_configuration():
    assert IMF.key == "imf"
    assert IMF.base_url == (
        "https://api.imf.org/external/sdmx/2.1"
    )
    assert IMF_BASE_URL == IMF.base_url
    assert IMF_WEO.key == "weo"
    assert IMF_WEO.source_key == IMF.key
    assert IMF_WEO.raw_path == RAW_DATA_DIR / "imf" / "weo"
    assert IMF_WEO.endpoint_template.endswith(
        "/data/WEO/.{indicator}.A"
    )
    assert SOURCES["imf"] is IMF
    assert DATASETS["imf.weo"] is IMF_WEO


def test_imf_weo_has_seven_named_and_unitised_indicators():
    assert len(IMF_WEO_INDICATORS) == 7
    assert set(IMF_WEO_INDICATORS_BY_CODE) == EXPECTED_CODES

    for indicator in IMF_WEO_INDICATORS:
        assert indicator.code
        assert indicator.name
        assert indicator.unit
        assert (
            IMF_WEO_INDICATORS_BY_CODE[indicator.code]
            is indicator
        )
