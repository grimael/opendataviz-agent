"""Configuration for the Phase 1 ingestion layer."""

from dataclasses import dataclass
from pathlib import Path

from pipeline.config import WB_BASE_URL


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
INGEST_DB_PATH = DATA_DIR / "ingest.duckdb"
DLT_PIPELINES_DIR = DATA_DIR / ".dlt"

DLT_VERSION = "1.32.0"
RAW_MANIFEST_SCHEMA_VERSION = 1

IMF_BASE_URL = "https://api.imf.org/external/sdmx/2.1"
UNICEF_BASE_URL = "https://sdmx.data.unicef.org/ws/public/sdmxapi/rest"
ILOSTAT_BASE_URL = "https://sdmx.ilo.org/rest"
FAOSTAT_BASE_URL = "https://fenixservices.fao.org/faostat/api/v1/en"
WHO_BASE_URL = "https://ghoapi.azureedge.net/api"
ITU_BASE_URL = "https://data.itu.int/api/v1"
UNESCO_BASE_URL = "https://api.uis.unesco.org/api/public/data"
COMTRADE_BASE_URL = "https://comtradeapi.un.org/public/v1"
AFDB_BASE_URL = "https://d-portal.iatistandard.org"


@dataclass(frozen=True)
class LicenseConfig:
    """License metadata attached to every raw vintage."""

    name: str
    url: str


@dataclass(frozen=True)
class SourceConfig:
    """Configuration shared by datasets from one publisher."""

    key: str
    name: str
    base_url: str
    license: LicenseConfig


@dataclass(frozen=True)
class DatasetConfig:
    """Configuration for one ingested dataset."""

    key: str
    name: str
    source_key: str
    endpoint_template: str
    raw_path: Path


@dataclass(frozen=True)
class IndicatorConfig:
    """Configuration for one source indicator."""

    code: str
    name: str
    unit: str


WORLD_BANK_LICENSE = LicenseConfig(
    name="Creative Commons Attribution 4.0 International",
    url="https://datacatalog.worldbank.org/public-licenses",
)

WORLD_BANK = SourceConfig(
    key="worldbank",
    name="World Bank",
    base_url=WB_BASE_URL,
    license=WORLD_BANK_LICENSE,
)

WORLD_BANK_WDI = DatasetConfig(
    key="wdi",
    name="World Development Indicators",
    source_key=WORLD_BANK.key,
    endpoint_template=(
        f"{WB_BASE_URL}/country/{{countries}}/indicator/{{indicator}}"
    ),
    raw_path=RAW_DATA_DIR / WORLD_BANK.key / "wdi",
)

IMF_LICENSE = LicenseConfig(
    name="International Monetary Fund Copyright and Usage Terms",
    url="https://www.imf.org/external/terms.htm",
)

IMF = SourceConfig(
    key="imf",
    name="International Monetary Fund",
    base_url=IMF_BASE_URL,
    license=IMF_LICENSE,
)

IMF_WEO = DatasetConfig(
    key="weo",
    name="World Economic Outlook",
    source_key=IMF.key,
    endpoint_template=(
        f"{IMF_BASE_URL}/data/WEO/.{{indicator}}.A"
    ),
    raw_path=RAW_DATA_DIR / IMF.key / "weo",
)

IMF_WEO_INDICATORS = (
    IndicatorConfig(
        code="NGDP_RPCH",
        name="Real GDP growth",
        unit="%",
    ),
    IndicatorConfig(
        code="NGDPD",
        name="Gross domestic product, current prices",
        unit="USD billions",
    ),
    IndicatorConfig(
        code="NGDPDPC",
        name="Gross domestic product per capita, current prices",
        unit="USD",
    ),
    IndicatorConfig(
        code="PCPIPCH",
        name="Inflation, average consumer prices",
        unit="%",
    ),
    IndicatorConfig(
        code="LUR",
        name="Unemployment rate",
        unit="%",
    ),
    IndicatorConfig(
        code="GGXWDG_NGDP",
        name="General government gross debt",
        unit="% GDP",
    ),
    IndicatorConfig(
        code="BCA_NGDPD",
        name="Current account balance",
        unit="% GDP",
    ),
)

IMF_WEO_INDICATORS_BY_CODE = {
    indicator.code: indicator
    for indicator in IMF_WEO_INDICATORS
}

UNICEF_LICENSE = LicenseConfig(
    name="Creative Commons Attribution 3.0 IGO",
    url="https://data.unicef.org/legal/",
)

UNICEF = SourceConfig(
    key="unicef",
    name="United Nations Children's Fund",
    base_url=UNICEF_BASE_URL,
    license=UNICEF_LICENSE,
)

UNICEF_GLOBAL_DATA = DatasetConfig(
    key="global_data",
    name="UNICEF Global Databases",
    source_key=UNICEF.key,
    endpoint_template=(
        f"{UNICEF_BASE_URL}/data/UNICEF,GLOBAL_DATAFLOW,1.0/.{{indicator}}."
    ),
    raw_path=RAW_DATA_DIR / UNICEF.key / "global_data",
)

UNICEF_INDICATORS = (
    IndicatorConfig(
        code="CME_MRY0T4",
        name="Under-five mortality rate",
        unit="deaths per 1,000 live births",
    ),
    IndicatorConfig(
        code="CME_MRY0",
        name="Infant mortality rate",
        unit="deaths per 1,000 live births",
    ),
    IndicatorConfig(
        code="NT_SNT_ST_MOD",
        name="Stunting prevalence, moderate and severe",
        unit="%",
    ),
    IndicatorConfig(
        code="WS_PPL_W-SM",
        name="Proportion of population using safely managed drinking water services",
        unit="%",
    ),
)

UNICEF_INDICATORS_BY_CODE = {
    indicator.code: indicator
    for indicator in UNICEF_INDICATORS
}

ILOSTAT_LICENSE = LicenseConfig(
    name="Creative Commons Attribution 4.0 International",
    url="https://ilostat.ilo.org/about/licence-and-citation/",
)

ILOSTAT = SourceConfig(
    key="ilostat",
    name="International Labour Organization",
    base_url=ILOSTAT_BASE_URL,
    license=ILOSTAT_LICENSE,
)

ILOSTAT_DATA = DatasetConfig(
    key="labour_data",
    name="ILOSTAT Labour Statistics",
    source_key=ILOSTAT.key,
    endpoint_template=(
        f"{ILOSTAT_BASE_URL}/data/ILO,DF_{{indicator}},1.0/.A"
    ),
    raw_path=RAW_DATA_DIR / ILOSTAT.key / "labour_data",
)

ILOSTAT_INDICATORS = (
    IndicatorConfig(
        code="UNE_DEAP_SEX_AGE_RT",
        name="Unemployment rate by sex and age",
        unit="%",
    ),
    IndicatorConfig(
        code="EMP_TEMP_SEX_AGE_STE_NB",
        name="Informal employment rate",
        unit="%",
    ),
    IndicatorConfig(
        code="EAP_DWAP_SEX_AGE_RT",
        name="Labour force participation rate",
        unit="%",
    ),
    IndicatorConfig(
        code="YTH_NEET_SEX_RT",
        name="Youth not in education, employment or training (NEET)",
        unit="%",
    ),
)

ILOSTAT_INDICATORS_BY_CODE = {
    indicator.code: indicator
    for indicator in ILOSTAT_INDICATORS
}

FAOSTAT_LICENSE = LicenseConfig(
    name="Creative Commons Attribution-NonCommercial-ShareAlike 3.0 IGO",
    url="https://www.fao.org/contact-us/terms/en/",
)

FAOSTAT = SourceConfig(
    key="faostat",
    name="Food and Agriculture Organization",
    base_url=FAOSTAT_BASE_URL,
    license=FAOSTAT_LICENSE,
)

FAOSTAT_DATA = DatasetConfig(
    key="agri_food",
    name="FAOSTAT Agriculture and Food Security",
    source_key=FAOSTAT.key,
    endpoint_template=(
        f"{FAOSTAT_BASE_URL}/data/{{indicator}}"
    ),
    raw_path=RAW_DATA_DIR / FAOSTAT.key / "agri_food",
)

FAOSTAT_INDICATORS = (
    IndicatorConfig(
        code="FS",
        name="Prevalence of undernourishment",
        unit="%",
    ),
    IndicatorConfig(
        code="QCL",
        name="Crops and livestock production value",
        unit="USD 1000",
    ),
    IndicatorConfig(
        code="CP",
        name="Consumer Price Indices (Food CPI)",
        unit="Index 2015=100",
    ),
    IndicatorConfig(
        code="RL",
        name="Agricultural land use and forest area",
        unit="1000 ha",
    ),
)

FAOSTAT_INDICATORS_BY_CODE = {
    indicator.code: indicator
    for indicator in FAOSTAT_INDICATORS
}

# --- 6. WHO GHO (Global Health Observatory) ---
WHO_LICENSE = LicenseConfig(
    name="Creative Commons Attribution-NonCommercial-ShareAlike 3.0 IGO",
    url="https://www.who.int/about/policies/publishing/copyright",
)
WHO = SourceConfig(
    key="who",
    name="World Health Organization",
    base_url=WHO_BASE_URL,
    license=WHO_LICENSE,
)
WHO_GHO = DatasetConfig(
    key="gho",
    name="Global Health Observatory",
    source_key=WHO.key,
    endpoint_template=f"{WHO_BASE_URL}/{{indicator}}",
    raw_path=RAW_DATA_DIR / WHO.key / "gho",
)
WHO_INDICATORS = (
    IndicatorConfig(code="WHOSIS_000001", name="Life expectancy at birth", unit="years"),
    IndicatorConfig(code="MALARIA_EST_DEATHS", name="Estimated malaria deaths", unit="deaths"),
    IndicatorConfig(code="HIV_0000000001", name="Estimated number of people living with HIV", unit="people"),
    IndicatorConfig(code="GHED_CHE_GDP_SHA2011", name="Current health expenditure", unit="% GDP"),
)
WHO_INDICATORS_BY_CODE = {i.code: i for i in WHO_INDICATORS}

# --- 7. ITU (International Telecommunication Union) ---
ITU_LICENSE = LicenseConfig(
    name="ITU Terms and Conditions of Use",
    url="https://www.itu.int/en/ITU-D/Statistics/Pages/stat/default.aspx",
)
ITU = SourceConfig(
    key="itu",
    name="International Telecommunication Union",
    base_url=ITU_BASE_URL,
    license=ITU_LICENSE,
)
ITU_DATA = DatasetConfig(
    key="telecom",
    name="ITU Telecommunications & ICT Indicators",
    source_key=ITU.key,
    endpoint_template=f"{ITU_BASE_URL}/data/{{indicator}}",
    raw_path=RAW_DATA_DIR / ITU.key / "telecom",
)
ITU_INDICATORS = (
    IndicatorConfig(code="INT_USERS", name="Internet users (% of population)", unit="%"),
    IndicatorConfig(code="MOB_SUB", name="Mobile-cellular telephone subscriptions", unit="per 100 inhab"),
    IndicatorConfig(code="BBD_SUB", name="Fixed-broadband subscriptions", unit="per 100 inhab"),
)
ITU_INDICATORS_BY_CODE = {i.code: i for i in ITU_INDICATORS}

# --- 8. UNESCO Institute for Statistics (UIS) ---
UNESCO_LICENSE = LicenseConfig(
    name="Creative Commons Attribution-ShareAlike 3.0 IGO",
    url="http://uis.unesco.org/en/terms-use",
)
UNESCO = SourceConfig(
    key="unesco",
    name="UNESCO Institute for Statistics",
    base_url=UNESCO_BASE_URL,
    license=UNESCO_LICENSE,
)
UNESCO_DATA = DatasetConfig(
    key="education",
    name="UNESCO Education Statistics",
    source_key=UNESCO.key,
    endpoint_template=f"{UNESCO_BASE_URL}/indicators",
    raw_path=RAW_DATA_DIR / UNESCO.key / "education",
)
UNESCO_INDICATORS = (
    IndicatorConfig(code="LR_AG15T24", name="Youth literacy rate (15-24 years)", unit="%"),
    IndicatorConfig(code="NER_1", name="Net enrolment rate, primary education", unit="%"),
    IndicatorConfig(code="GENDER_PARITY_PRIM", name="Gender parity index for gross enrolment ratio in primary", unit="ratio"),
)
UNESCO_INDICATORS_BY_CODE = {i.code: i for i in UNESCO_INDICATORS}

# --- 9. UN COMTRADE ---
COMTRADE_LICENSE = LicenseConfig(
    name="UN Comtrade Data Policy",
    url="https://comtradeplus.un.org/TermsOfUse",
)
COMTRADE = SourceConfig(
    key="comtrade",
    name="United Nations Commodity Trade Statistics",
    base_url=COMTRADE_BASE_URL,
    license=COMTRADE_LICENSE,
)
COMTRADE_DATA = DatasetConfig(
    key="trade",
    name="UN Comtrade Merchandise Trade",
    source_key=COMTRADE.key,
    endpoint_template=f"{COMTRADE_BASE_URL}/preview/C/A/HS",
    raw_path=RAW_DATA_DIR / COMTRADE.key / "trade",
)
COMTRADE_INDICATORS = (
    IndicatorConfig(code="TOTAL_EXPORT", name="Total Merchandise Exports", unit="USD"),
    IndicatorConfig(code="TOTAL_IMPORT", name="Total Merchandise Imports", unit="USD"),
    IndicatorConfig(code="TRADE_BALANCE", name="Trade Balance", unit="USD"),
)
COMTRADE_INDICATORS_BY_CODE = {i.code: i for i in COMTRADE_INDICATORS}

# --- 10. AfDB (African Development Bank) ---
AFDB_LICENSE = LicenseConfig(
    name="AfDB Open Data Terms of Use",
    url="https://www.afdb.org/en/terms-conditions",
)
AFDB = SourceConfig(
    key="afdb",
    name="African Development Bank",
    base_url=AFDB_BASE_URL,
    license=AFDB_LICENSE,
)
AFDB_DATA = DatasetConfig(
    key="socio_economic",
    name="AfDB Socio-Economic Indicators",
    source_key=AFDB.key,
    endpoint_template=f"{AFDB_BASE_URL}/q",
    raw_path=RAW_DATA_DIR / AFDB.key / "socio_economic",
)
AFDB_INDICATORS = (
    IndicatorConfig(code="IATI_ACTIVITY_STARTS", name="AfDB-reported IATI activities started", unit="activities"),
    IndicatorConfig(code="INFR_INDEX", name="Africa Infrastructure Development Index (AIDI)", unit="index"),
    IndicatorConfig(code="INTRA_AFR_TRADE", name="Intra-African Trade Share", unit="%"),
    IndicatorConfig(code="ELEC_ACCESS", name="Electricity Access Rate", unit="%"),
)
AFDB_INDICATORS_BY_CODE = {i.code: i for i in AFDB_INDICATORS}

SOURCES = {
    WORLD_BANK.key: WORLD_BANK,
    IMF.key: IMF,
    UNICEF.key: UNICEF,
    ILOSTAT.key: ILOSTAT,
    FAOSTAT.key: FAOSTAT,
    WHO.key: WHO,
    ITU.key: ITU,
    UNESCO.key: UNESCO,
    COMTRADE.key: COMTRADE,
    AFDB.key: AFDB,
}

DATASETS = {
    f"{WORLD_BANK.key}.{WORLD_BANK_WDI.key}": WORLD_BANK_WDI,
    f"{IMF.key}.{IMF_WEO.key}": IMF_WEO,
    f"{UNICEF.key}.{UNICEF_GLOBAL_DATA.key}": UNICEF_GLOBAL_DATA,
    f"{ILOSTAT.key}.{ILOSTAT_DATA.key}": ILOSTAT_DATA,
    f"{FAOSTAT.key}.{FAOSTAT_DATA.key}": FAOSTAT_DATA,
    f"{WHO.key}.{WHO_GHO.key}": WHO_GHO,
    f"{ITU.key}.{ITU_DATA.key}": ITU_DATA,
    f"{UNESCO.key}.{UNESCO_DATA.key}": UNESCO_DATA,
    f"{COMTRADE.key}.{COMTRADE_DATA.key}": COMTRADE_DATA,
    f"{AFDB.key}.{AFDB_DATA.key}": AFDB_DATA,
}
