"""Configuration and constants for the OpenDataViz Pipeline."""

import os
from datetime import date
from pathlib import Path

# --- Paths ---
PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "warehouse.duckdb"

# Where the export step writes the published JSON. The dashboard is now a
# separate repository: point this at its ``public/data`` folder (or at any
# staging directory, as the daily workflow does) with the DASHBOARD_DATA_DIR
# environment variable. Defaults to a local folder so the agent runs alone.
DASHBOARD_DATA_DIR = Path(
    os.getenv("DASHBOARD_DATA_DIR", str(DATA_DIR / "export"))
)

# Ensure directories exist
DATA_DIR.mkdir(exist_ok=True)
DASHBOARD_DATA_DIR.mkdir(parents=True, exist_ok=True)

# --- World Bank API ---
WB_BASE_URL = "https://api.worldbank.org/v2"
WB_FORMAT = "json"
WB_START_YEAR = 2000


def get_wb_date_range(
    today: date | None = None,
    end_year: int | None = None,
) -> str:
    """Return the World Bank extraction range."""
    if end_year is None:
        configured_end = os.getenv("WB_END_YEAR")
        if configured_end is not None:
            end_year = int(configured_end)
        else:
            end_year = (today or date.today()).year - 1

    if end_year < WB_START_YEAR:
        raise ValueError(
            f"WB_END_YEAR must be >= {WB_START_YEAR}, got {end_year}"
        )

    return f"{WB_START_YEAR}:{end_year}"


WB_END_YEAR = int(
    os.getenv("WB_END_YEAR", str(date.today().year - 1))
)
WB_DATE_RANGE = get_wb_date_range(end_year=WB_END_YEAR)
WB_PER_PAGE = 10000  # Max to avoid pagination

# --- Indicators ---
# Organized into 10 poles. The historical 4 poles (Economy, Health, Education,
# Infrastructure) each hold 15 World Bank indicators; the 6 cross-cutting poles
# added later (Agriculture, Labour, Environment, Governance, Demography, Trade)
# each hold 6 World Bank indicators -> 96 catalogued here.
# Secondary sources (IMF, FAO, ILO, WHO, ITU, UNESCO, UNICEF, AfDB, Comtrade)
# are merged into the 4 historical poles by pipeline/multi_source.py.
INDICATORS = {
    # ── Economy (15) ──────────────────────────────────────────────
    "NY.GDP.MKTP.CD": {"name": "GDP (current US$)", "category": "Economy", "unit": "US$", "short": "gdp"},
    "NY.GDP.MKTP.KD.ZG": {"name": "GDP Growth (annual %)", "category": "Economy", "unit": "%", "short": "gdp_growth"},
    "NY.GDP.PCAP.PP.CD": {"name": "GDP per Capita, PPP (current international $)", "category": "Economy", "unit": "Int'l $", "short": "gdp_per_capita_ppp"},
    "SP.POP.TOTL": {"name": "Population", "category": "Economy", "unit": "count", "short": "population"},
    "FP.CPI.TOTL.ZG": {"name": "Inflation (CPI, annual %)", "category": "Economy", "unit": "%", "short": "inflation"},
    "SL.UEM.TOTL.ZS": {"name": "Unemployment (% of labor force)", "category": "Economy", "unit": "%", "short": "unemployment"},
    "BX.KLT.DINV.WD.GD.ZS": {"name": "FDI Inflows (% of GDP)", "category": "Economy", "unit": "%", "short": "fdi_inflows"},
    "SI.POV.GINI": {"name": "GINI Index", "category": "Economy", "unit": "index", "short": "gini_index"},
    "NE.EXP.GNFS.ZS": {"name": "Exports of Goods and Services (% of GDP)", "category": "Economy", "unit": "%", "short": "exports_gdp"},
    "NE.IMP.GNFS.ZS": {"name": "Imports of Goods and Services (% of GDP)", "category": "Economy", "unit": "%", "short": "imports_gdp"},
    "DT.DOD.DECT.GN.ZS": {"name": "External Debt Stocks (% of GNI)", "category": "Economy", "unit": "%", "short": "external_debt"},
    "NY.GNS.ICTR.ZS": {"name": "Gross Savings (% of GDP)", "category": "Economy", "unit": "%", "short": "gross_savings"},
    "NE.GDI.FTOT.ZS": {"name": "Gross Fixed Capital Formation (% of GDP)", "category": "Economy", "unit": "%", "short": "capital_formation"},
    "PA.NUS.FCRF": {"name": "Official Exchange Rate (LCU per US$)", "category": "Economy", "unit": "LCU/US$", "short": "exchange_rate"},
    "GC.DOD.TOTL.GD.ZS": {"name": "Central Government Debt, Total (% of GDP)", "category": "Economy", "unit": "%", "short": "government_debt"},

    # ── Health (15) ───────────────────────────────────────────────
    "SP.DYN.LE00.IN": {"name": "Life Expectancy at Birth", "category": "Health", "unit": "years", "short": "life_expectancy"},
    "SH.XPD.CHEX.GD.ZS": {"name": "Current Health Expenditure (% of GDP)", "category": "Health", "unit": "%", "short": "health_expenditure_gdp"},
    "SH.MED.PHYS.ZS": {"name": "Physicians (per 1,000 people)", "category": "Health", "unit": "per 1,000", "short": "physicians_density"},
    "SP.DYN.IMRT.IN": {"name": "Infant Mortality Rate (per 1,000 live births)", "category": "Health", "unit": "per 1,000", "short": "infant_mortality"},
    "SH.DYN.AIDS.ZS": {"name": "HIV Prevalence (% ages 15-49)", "category": "Health", "unit": "%", "short": "hiv_prevalence"},
    "SH.IMM.IDPT": {"name": "Immunization, DPT (% of children ages 12-23 months)", "category": "Health", "unit": "%", "short": "immunization_dpt"},
    "SH.MED.BEDS.ZS": {"name": "Hospital Beds (per 1,000 people)", "category": "Health", "unit": "per 1,000", "short": "hospital_beds"},
    "SH.XPD.CHEX.PC.CD": {"name": "Health Expenditure per Capita (current US$)", "category": "Health", "unit": "US$", "short": "health_expenditure_capita"},
    "SH.DYN.MORT": {"name": "Under-5 Mortality Rate (per 1,000 live births)", "category": "Health", "unit": "per 1,000", "short": "under5_mortality"},
    "SH.STA.MMRT": {"name": "Maternal Mortality Ratio (per 100,000 live births)", "category": "Health", "unit": "per 100,000", "short": "maternal_mortality"},
    "SP.DYN.TFRT.IN": {"name": "Fertility Rate, Total (births per woman)", "category": "Health", "unit": "births/woman", "short": "fertility_rate"},
    "SH.IMM.MEAS": {"name": "Immunization, Measles (% of children ages 12-23 months)", "category": "Health", "unit": "%", "short": "immunization_measles"},
    "SH.TBS.INCD": {"name": "Incidence of Tuberculosis (per 100,000 people)", "category": "Health", "unit": "per 100,000", "short": "tuberculosis_incidence"},
    "SH.STA.STNT.ZS": {"name": "Prevalence of Stunting, Children Under 5 (%)", "category": "Health", "unit": "%", "short": "child_stunting"},
    "SN.ITK.DEFC.ZS": {"name": "Prevalence of Undernourishment (% of population)", "category": "Health", "unit": "%", "short": "undernourishment"},

    # ── Education (15) ────────────────────────────────────────────
    "SE.ADT.LITR.ZS": {"name": "Literacy Rate (adult %)", "category": "Education", "unit": "%", "short": "literacy_rate"},
    "SE.PRM.ENRR": {"name": "School Enrollment, Primary (% gross)", "category": "Education", "unit": "%", "short": "primary_enrollment"},
    "SE.SEC.ENRR": {"name": "School Enrollment, Secondary (% gross)", "category": "Education", "unit": "%", "short": "secondary_enrollment"},
    "SE.XPD.TOTL.GD.ZS": {"name": "Government Expenditure on Education (% of GDP)", "category": "Education", "unit": "%", "short": "education_expenditure_gdp"},
    "SE.PRM.ENRL.TC.ZS": {"name": "Pupil-Teacher Ratio, Primary", "category": "Education", "unit": "ratio", "short": "pupil_teacher_ratio"},
    "SE.XPD.PRIM.PC.ZS": {"name": "Expenditure per Student, Primary (% of GDP per capita)", "category": "Education", "unit": "%", "short": "education_expenditure_per_student"},
    "SE.TER.ENRR": {"name": "School Enrollment, Tertiary (% gross)", "category": "Education", "unit": "%", "short": "tertiary_enrollment"},
    "SE.PRM.CMPT.ZS": {"name": "Primary Completion Rate (%)", "category": "Education", "unit": "%", "short": "primary_completion"},
    "SE.SEC.CMPT.LO.ZS": {"name": "Lower Secondary Completion Rate (%)", "category": "Education", "unit": "%", "short": "lower_secondary_completion"},
    "SE.ADT.1524.LT.ZS": {"name": "Youth Literacy Rate (% ages 15-24)", "category": "Education", "unit": "%", "short": "youth_literacy_rate"},
    "SE.PRM.NENR": {"name": "School Enrollment, Primary (% net)", "category": "Education", "unit": "%", "short": "primary_enrollment_net"},
    "SE.ENR.PRSC.FM.ZS": {"name": "Gender Parity Index, Primary and Secondary Enrollment", "category": "Education", "unit": "index", "short": "gender_parity_index"},
    "SE.PRE.ENRR": {"name": "School Enrollment, Pre-Primary (% gross)", "category": "Education", "unit": "%", "short": "preprimary_enrollment"},
    "SE.COM.DURS": {"name": "Compulsory Education, Duration (years)", "category": "Education", "unit": "years", "short": "compulsory_education_years"},
    "SE.SEC.PROG.ZS": {"name": "Progression to Secondary School (%)", "category": "Education", "unit": "%", "short": "secondary_progression"},

    # ── Infrastructure (15) ──────────────────────────────────────────
    "IT.NET.USER.ZS": {"name": "Internet Users (% of population)", "category": "Infrastructure", "unit": "%", "short": "internet_users"},
    "EG.ELC.ACCS.ZS": {"name": "Access to Electricity (%)", "category": "Infrastructure", "unit": "%", "short": "electricity_access"},
    "SH.H2O.BASW.ZS": {"name": "Basic Drinking Water Services (% of population)", "category": "Infrastructure", "unit": "%", "short": "basic_water_access"},
    "SH.STA.BASS.ZS": {"name": "Basic Sanitation Services (% of population)", "category": "Infrastructure", "unit": "%", "short": "basic_sanitation_access"},
    "IT.MLT.MAIN.P2": {"name": "Fixed Telephone Subscriptions (per 100 people)", "category": "Infrastructure", "unit": "per 100", "short": "fixed_telephone"},
    "IS.ROD.PAVE.ZS": {"name": "Paved Roads (% of total roads)", "category": "Infrastructure", "unit": "%", "short": "paved_roads"},
    "EG.USE.ELEC.KH.PC": {"name": "Electric Power Consumption (kWh per capita)", "category": "Infrastructure", "unit": "kWh", "short": "electricity_consumption"},
    "IT.CEL.SETS.P2": {"name": "Mobile Cellular Subscriptions (per 100 people)", "category": "Infrastructure", "unit": "per 100", "short": "mobile_subscriptions"},
    "IT.NET.BBND.P2": {"name": "Fixed Broadband Subscriptions (per 100 people)", "category": "Infrastructure", "unit": "per 100", "short": "broadband_subscriptions"},
    "EG.ELC.ACCS.RU.ZS": {"name": "Access to Electricity, Rural (%)", "category": "Infrastructure", "unit": "%", "short": "electricity_access_rural"},
    "EG.ELC.ACCS.UR.ZS": {"name": "Access to Electricity, Urban (%)", "category": "Infrastructure", "unit": "%", "short": "electricity_access_urban"},
    "EG.FEC.RNEW.ZS": {"name": "Renewable Energy Consumption (% of total final energy)", "category": "Infrastructure", "unit": "%", "short": "renewable_energy"},
    "IS.VEH.NVEH.P3": {"name": "Motor Vehicles (per 1,000 people)", "category": "Infrastructure", "unit": "per 1,000", "short": "motor_vehicles"},
    "IS.AIR.PSGR": {"name": "Air Transport, Passengers Carried", "category": "Infrastructure", "unit": "count", "short": "air_passengers"},
    "SH.H2O.SMDW.ZS": {"name": "Safely Managed Drinking Water Services (% of population)", "category": "Infrastructure", "unit": "%", "short": "safe_water_access"},

    # ── Agriculture (6) ───────────────────────────────────────────
    "AG.LND.AGRI.ZS": {"name": "Agricultural Land (% of land area)", "category": "Agriculture", "unit": "%", "short": "agri_land"},
    "AG.PRD.FOOD.XD": {"name": "Food Production Index (2014-2016 = 100)", "category": "Agriculture", "unit": "index", "short": "food_production_index"},
    "AG.YLD.CREL.KG": {"name": "Cereal Yield (kg per hectare)", "category": "Agriculture", "unit": "kg/ha", "short": "cereal_yield"},
    "AG.CON.FERT.ZS": {"name": "Fertilizer Consumption (kg per hectare of arable land)", "category": "Agriculture", "unit": "kg/ha", "short": "fertilizer_consumption"},
    "AG.LND.IRIG.AG.ZS": {"name": "Agricultural Irrigated Land (% of total agricultural land)", "category": "Agriculture", "unit": "%", "short": "irrigated_land"},
    "NV.AGR.TOTL.ZS": {"name": "Agriculture, Forestry and Fishing Value Added (% of GDP)", "category": "Agriculture", "unit": "%", "short": "agriculture_value_added"},

    # ── Labour (6) ────────────────────────────────────────────────
    "SL.TLF.CACT.ZS": {"name": "Labor Force Participation Rate (% ages 15+)", "category": "Labour", "unit": "%", "short": "labor_force_participation"},
    "SL.UEM.1524.ZS": {"name": "Youth Unemployment (% of labor force ages 15-24)", "category": "Labour", "unit": "%", "short": "youth_unemployment"},
    "SL.EMP.TOTL.SP.ZS": {"name": "Employment to Population Ratio, 15+ (%)", "category": "Labour", "unit": "%", "short": "employment_ratio"},
    "SL.AGR.EMPL.ZS": {"name": "Employment in Agriculture (% of total employment)", "category": "Labour", "unit": "%", "short": "employment_agriculture"},
    "SL.IND.EMPL.ZS": {"name": "Employment in Industry (% of total employment)", "category": "Labour", "unit": "%", "short": "employment_industry"},
    "SL.SRV.EMPL.ZS": {"name": "Employment in Services (% of total employment)", "category": "Labour", "unit": "%", "short": "employment_services"},

    # ── Environment (6) ───────────────────────────────────────────
    "EN.GHG.CO2.PC.CE.AR5": {"name": "CO2 Emissions per Capita (t CO2e)", "category": "Environment", "unit": "t CO2e", "short": "co2_emissions_pc"},
    "EN.GHG.CO2.MT.CE.AR5": {"name": "CO2 Emissions, Total (Mt CO2e)", "category": "Environment", "unit": "Mt CO2e", "short": "co2_emissions_total"},
    "AG.LND.FRST.ZS": {"name": "Forest Area (% of land area)", "category": "Environment", "unit": "%", "short": "forest_area"},
    "ER.H2O.FWTL.ZS": {"name": "Annual Freshwater Withdrawals (% of internal resources)", "category": "Environment", "unit": "%", "short": "freshwater_withdrawals"},
    "EN.ATM.PM25.MC.M3": {"name": "PM2.5 Air Pollution, Mean Annual Exposure (µg/m³)", "category": "Environment", "unit": "µg/m³", "short": "pm25_exposure"},
    "EG.ELC.RNEW.ZS": {"name": "Renewable Electricity Output (% of total electricity output)", "category": "Environment", "unit": "%", "short": "renewable_electricity"},

    # ── Governance (6) ────────────────────────────────────────────
    "IQ.CPA.PUBS.XQ": {"name": "CPIA Public Sector Management and Institutions Rating", "category": "Governance", "unit": "1-6", "short": "cpia_public_sector"},
    "IQ.CPA.PROP.XQ": {"name": "CPIA Property Rights and Rule-Based Governance Rating", "category": "Governance", "unit": "1-6", "short": "cpia_property_rights"},
    "IQ.CPA.TRAN.XQ": {"name": "CPIA Transparency, Accountability and Corruption Rating", "category": "Governance", "unit": "1-6", "short": "cpia_transparency"},
    "IQ.CPA.FINQ.XQ": {"name": "CPIA Quality of Budgetary and Financial Management Rating", "category": "Governance", "unit": "1-6", "short": "cpia_budget"},
    "GC.TAX.TOTL.GD.ZS": {"name": "Tax Revenue (% of GDP)", "category": "Governance", "unit": "%", "short": "tax_revenue"},
    "IC.BUS.NDNS.ZS": {"name": "New Business Density (registrations per 1,000 people ages 15-64)", "category": "Governance", "unit": "per 1,000", "short": "new_business_density"},

    # ── Demography (6) ────────────────────────────────────────────
    "SP.POP.GROW": {"name": "Population Growth (annual %)", "category": "Demography", "unit": "%", "short": "population_growth"},
    "SP.URB.TOTL.IN.ZS": {"name": "Urban Population (% of total population)", "category": "Demography", "unit": "%", "short": "urban_population"},
    "SP.POP.0014.TO.ZS": {"name": "Population Ages 0-14 (% of total population)", "category": "Demography", "unit": "%", "short": "population_0_14"},
    "SP.POP.65UP.TO.ZS": {"name": "Population Ages 65+ (% of total population)", "category": "Demography", "unit": "%", "short": "population_65_plus"},
    "SP.POP.DPND": {"name": "Age Dependency Ratio (% of working-age population)", "category": "Demography", "unit": "%", "short": "age_dependency_ratio"},
    "SP.DYN.CBRT.IN": {"name": "Birth Rate, Crude (per 1,000 people)", "category": "Demography", "unit": "per 1,000", "short": "birth_rate"},

    # ── Trade (6) ─────────────────────────────────────────────────
    "NE.TRD.GNFS.ZS": {"name": "Trade (% of GDP)", "category": "Trade", "unit": "%", "short": "trade_gdp"},
    "NV.IND.MANF.ZS": {"name": "Manufacturing Value Added (% of GDP)", "category": "Trade", "unit": "%", "short": "manufacturing_value_added"},
    "NV.IND.TOTL.ZS": {"name": "Industry Value Added (% of GDP)", "category": "Trade", "unit": "%", "short": "industry_value_added"},
    "BX.GSR.GNFS.CD": {"name": "Exports of Goods and Services (BoP, current US$)", "category": "Trade", "unit": "US$", "short": "goods_exports"},
    "BM.GSR.GNFS.CD": {"name": "Imports of Goods and Services (BoP, current US$)", "category": "Trade", "unit": "US$", "short": "goods_imports"},
    "NV.SRV.TOTL.ZS": {"name": "Services Value Added (% of GDP)", "category": "Trade", "unit": "%", "short": "services_value_added"},
}

# Pole grouping — the order here drives dashboards, exports and the API.
POLES = [
    "Economy",
    "Health",
    "Education",
    "Infrastructure",
    "Agriculture",
    "Labour",
    "Environment",
    "Governance",
    "Demography",
    "Trade",
]

# Short code → indicator code mapping
SHORT_TO_CODE = {v["short"]: k for k, v in INDICATORS.items()}

# Secondary-source indicators that must be present in every published dataset.
# The connectors configure a few more codes that are not implemented by their
# public helper (for example AfDB's AIDI/trade indices); those are intentionally
# not part of the dashboard contract. Keeping the contract explicit lets the
# pipeline refuse to publish a dataset where one of these silently disappeared.
PUBLISHED_SECONDARY_INDICATORS = {
    "imf": (
        "NGDP_RPCH", "NGDPD", "NGDPDPC", "PCPIPCH", "LUR",
        "GGXWDG_NGDP", "BCA_NGDPD",
    ),
    "unicef": ("CME_MRY0T4", "CME_MRY0", "NT_SNT_ST_MOD", "WS_PPL_W-SM"),
    "ilostat": (
        "UNE_DEAP_SEX_AGE_RT", "EMP_TEMP_SEX_AGE_STE_NB",
        "EAP_DWAP_SEX_AGE_RT", "YTH_NEET_SEX_RT",
    ),
    "faostat": ("FS",),
    "who": (
        "WHOSIS_000001", "MALARIA_EST_DEATHS",
        "HIV_0000000001", "GHED_CHE_GDP_SHA2011",
    ),
    "itu": ("INT_USERS", "BBD_SUB"),
    "unesco": ("LR_AG15T24", "NER_1"),
    "comtrade": ("TOTAL_EXPORT", "TOTAL_IMPORT", "TRADE_BALANCE"),
    "afdb": ("IATI_ACTIVITY_STARTS",),
}


def secondary_short_name(source: str, code: str) -> str:
    """Return the exported short_name of a secondary-source indicator."""
    return f"{source.lower()}_{code.lower()}"


def expected_published_short_names() -> set[str]:
    """All indicator short names the dashboard dataset must contain."""
    expected = {meta["short"] for meta in INDICATORS.values()}
    expected.update(
        secondary_short_name(source, code)
        for source, codes in PUBLISHED_SECONDARY_INDICATORS.items()
        for code in codes
    )
    return expected

# --- African Countries ---
# Sub-Saharan Africa (SSF) + North Africa
# We fetch by region SSF plus individual North African countries
NORTH_AFRICA_CODES = ["DZA", "EGY", "LBY", "MAR", "MRT", "TUN"]

# All 54 African countries (ISO3 codes)
AFRICAN_COUNTRIES = {
    "DZA": {"name": "Algeria", "region": "North Africa", "iso2": "DZ"},
    "AGO": {"name": "Angola", "region": "Central Africa", "iso2": "AO"},
    "BEN": {"name": "Benin", "region": "West Africa", "iso2": "BJ"},
    "BWA": {"name": "Botswana", "region": "Southern Africa", "iso2": "BW"},
    "BFA": {"name": "Burkina Faso", "region": "West Africa", "iso2": "BF"},
    "BDI": {"name": "Burundi", "region": "East Africa", "iso2": "BI"},
    "CPV": {"name": "Cabo Verde", "region": "West Africa", "iso2": "CV"},
    "CMR": {"name": "Cameroon", "region": "Central Africa", "iso2": "CM"},
    "CAF": {"name": "Central African Republic", "region": "Central Africa", "iso2": "CF"},
    "TCD": {"name": "Chad", "region": "Central Africa", "iso2": "TD"},
    "COM": {"name": "Comoros", "region": "East Africa", "iso2": "KM"},
    "COG": {"name": "Congo, Rep.", "region": "Central Africa", "iso2": "CG"},
    "COD": {"name": "Congo, Dem. Rep.", "region": "Central Africa", "iso2": "CD"},
    "CIV": {"name": "Côte d'Ivoire", "region": "West Africa", "iso2": "CI"},
    "DJI": {"name": "Djibouti", "region": "East Africa", "iso2": "DJ"},
    "EGY": {"name": "Egypt", "region": "North Africa", "iso2": "EG"},
    "GNQ": {"name": "Equatorial Guinea", "region": "Central Africa", "iso2": "GQ"},
    "ERI": {"name": "Eritrea", "region": "East Africa", "iso2": "ER"},
    "SWZ": {"name": "Eswatini", "region": "Southern Africa", "iso2": "SZ"},
    "ETH": {"name": "Ethiopia", "region": "East Africa", "iso2": "ET"},
    "GAB": {"name": "Gabon", "region": "Central Africa", "iso2": "GA"},
    "GMB": {"name": "Gambia", "region": "West Africa", "iso2": "GM"},
    "GHA": {"name": "Ghana", "region": "West Africa", "iso2": "GH"},
    "GIN": {"name": "Guinea", "region": "West Africa", "iso2": "GN"},
    "GNB": {"name": "Guinea-Bissau", "region": "West Africa", "iso2": "GW"},
    "KEN": {"name": "Kenya", "region": "East Africa", "iso2": "KE"},
    "LSO": {"name": "Lesotho", "region": "Southern Africa", "iso2": "LS"},
    "LBR": {"name": "Liberia", "region": "West Africa", "iso2": "LR"},
    "LBY": {"name": "Libya", "region": "North Africa", "iso2": "LY"},
    "MDG": {"name": "Madagascar", "region": "East Africa", "iso2": "MG"},
    "MWI": {"name": "Malawi", "region": "East Africa", "iso2": "MW"},
    "MLI": {"name": "Mali", "region": "West Africa", "iso2": "ML"},
    "MRT": {"name": "Mauritania", "region": "West Africa", "iso2": "MR"},
    "MUS": {"name": "Mauritius", "region": "East Africa", "iso2": "MU"},
    "MAR": {"name": "Morocco", "region": "North Africa", "iso2": "MA"},
    "MOZ": {"name": "Mozambique", "region": "East Africa", "iso2": "MZ"},
    "NAM": {"name": "Namibia", "region": "Southern Africa", "iso2": "NA"},
    "NER": {"name": "Niger", "region": "West Africa", "iso2": "NE"},
    "NGA": {"name": "Nigeria", "region": "West Africa", "iso2": "NG"},
    "RWA": {"name": "Rwanda", "region": "East Africa", "iso2": "RW"},
    "STP": {"name": "São Tomé and Príncipe", "region": "Central Africa", "iso2": "ST"},
    "SEN": {"name": "Senegal", "region": "West Africa", "iso2": "SN"},
    "SYC": {"name": "Seychelles", "region": "East Africa", "iso2": "SC"},
    "SLE": {"name": "Sierra Leone", "region": "West Africa", "iso2": "SL"},
    "SOM": {"name": "Somalia", "region": "East Africa", "iso2": "SO"},
    "ZAF": {"name": "South Africa", "region": "Southern Africa", "iso2": "ZA"},
    "SSD": {"name": "South Sudan", "region": "East Africa", "iso2": "SS"},
    "SDN": {"name": "Sudan", "region": "East Africa", "iso2": "SD"},
    "TZA": {"name": "Tanzania", "region": "East Africa", "iso2": "TZ"},
    "TGO": {"name": "Togo", "region": "West Africa", "iso2": "TG"},
    "TUN": {"name": "Tunisia", "region": "North Africa", "iso2": "TN"},
    "UGA": {"name": "Uganda", "region": "East Africa", "iso2": "UG"},
    "ZMB": {"name": "Zambia", "region": "East Africa", "iso2": "ZM"},
    "ZWE": {"name": "Zimbabwe", "region": "East Africa", "iso2": "ZW"},
}

# --- Data Quality Thresholds ---
DQ_THRESHOLDS = {
    # Economy
    "NY.GDP.MKTP.CD": {"min": 1e6, "max": 1e13},
    "NY.GDP.MKTP.KD.ZG": {"min": -50, "max": 100},
    "NY.GDP.PCAP.PP.CD": {"min": 200, "max": 200000},
    "SP.POP.TOTL": {"min": 10000, "max": 3e9},
    "FP.CPI.TOTL.ZG": {"min": -30, "max": 10000},
    "SL.UEM.TOTL.ZS": {"min": 0, "max": 80},
    "BX.KLT.DINV.WD.GD.ZS": {"min": -100, "max": 500},
    "SI.POV.GINI": {"min": 20, "max": 75},
    "NE.EXP.GNFS.ZS": {"min": 0, "max": 150},
    "NE.IMP.GNFS.ZS": {"min": 0, "max": 150},
    "DT.DOD.DECT.GN.ZS": {"min": 0, "max": 300},
    "NY.GNS.ICTR.ZS": {"min": -50, "max": 80},
    "NE.GDI.FTOT.ZS": {"min": 0, "max": 80},
    "PA.NUS.FCRF": {"min": 0, "max": 1e7},
    "GC.DOD.TOTL.GD.ZS": {"min": 0, "max": 300},

    # Health
    "SP.DYN.LE00.IN": {"min": 25, "max": 95},
    "SH.XPD.CHEX.GD.ZS": {"min": 0, "max": 30},
    "SH.MED.PHYS.ZS": {"min": 0, "max": 20},
    "SP.DYN.IMRT.IN": {"min": 0, "max": 200},
    "SH.DYN.AIDS.ZS": {"min": 0, "max": 40},
    "SH.IMM.IDPT": {"min": 0, "max": 100},
    "SH.MED.BEDS.ZS": {"min": 0, "max": 20},
    "SH.XPD.CHEX.PC.CD": {"min": 0, "max": 20000},
    "SH.DYN.MORT": {"min": 0, "max": 300},
    "SH.STA.MMRT": {"min": 0, "max": 3000},
    "SP.DYN.TFRT.IN": {"min": 0.5, "max": 10},
    "SH.IMM.MEAS": {"min": 0, "max": 100},
    "SH.TBS.INCD": {"min": 0, "max": 1500},
    "SH.STA.STNT.ZS": {"min": 0, "max": 80},
    "SN.ITK.DEFC.ZS": {"min": 0, "max": 80},

    # Education
    "SE.ADT.LITR.ZS": {"min": 0, "max": 100},
    "SE.PRM.ENRR": {"min": 0, "max": 200},
    "SE.SEC.ENRR": {"min": 0, "max": 200},
    "SE.XPD.TOTL.GD.ZS": {"min": 0, "max": 20},
    "SE.PRM.ENRL.TC.ZS": {"min": 5, "max": 150},
    "SE.XPD.PRIM.PC.ZS": {"min": 0, "max": 200},
    "SE.TER.ENRR": {"min": 0, "max": 150},
    "SE.PRM.CMPT.ZS": {"min": 0, "max": 150},
    "SE.SEC.CMPT.LO.ZS": {"min": 0, "max": 150},
    "SE.ADT.1524.LT.ZS": {"min": 0, "max": 100},
    "SE.PRM.NENR": {"min": 0, "max": 100},
    "SE.ENR.PRSC.FM.ZS": {"min": 0, "max": 2},
    "SE.PRE.ENRR": {"min": 0, "max": 150},
    "SE.COM.DURS": {"min": 0, "max": 15},
    "SE.SEC.PROG.ZS": {"min": 0, "max": 100},

    # Infrastructure
    "IT.NET.USER.ZS": {"min": 0, "max": 100},
    "EG.ELC.ACCS.ZS": {"min": 0, "max": 100},
    "SH.H2O.BASW.ZS": {"min": 0, "max": 100},
    "SH.STA.BASS.ZS": {"min": 0, "max": 100},
    "IT.MLT.MAIN.P2": {"min": 0, "max": 80},
    "IS.ROD.PAVE.ZS": {"min": 0, "max": 100},
    "EG.USE.ELEC.KH.PC": {"min": 0, "max": 20000},
    "IT.CEL.SETS.P2": {"min": 0, "max": 250},
    "IT.NET.BBND.P2": {"min": 0, "max": 60},
    "EG.ELC.ACCS.RU.ZS": {"min": 0, "max": 100},
    "EG.ELC.ACCS.UR.ZS": {"min": 0, "max": 100},
    "EG.FEC.RNEW.ZS": {"min": 0, "max": 100},
    "IS.VEH.NVEH.P3": {"min": 0, "max": 1000},
    "IS.AIR.PSGR": {"min": 0, "max": 1e9},
    "SH.H2O.SMDW.ZS": {"min": 0, "max": 100},

    # Agriculture
    "AG.LND.AGRI.ZS": {"min": 0, "max": 100},
    "AG.PRD.FOOD.XD": {"min": 0, "max": 1000},
    "AG.YLD.CREL.KG": {"min": 0, "max": 100000},
    "AG.CON.FERT.ZS": {"min": 0, "max": 5000},
    "AG.LND.IRIG.AG.ZS": {"min": 0, "max": 100},
    "NV.AGR.TOTL.ZS": {"min": 0, "max": 100},

    # Labour
    "SL.TLF.CACT.ZS": {"min": 0, "max": 100},
    "SL.UEM.1524.ZS": {"min": 0, "max": 100},
    "SL.EMP.TOTL.SP.ZS": {"min": 0, "max": 100},
    "SL.AGR.EMPL.ZS": {"min": 0, "max": 100},
    "SL.IND.EMPL.ZS": {"min": 0, "max": 100},
    "SL.SRV.EMPL.ZS": {"min": 0, "max": 100},

    # Environment
    "EN.GHG.CO2.PC.CE.AR5": {"min": 0, "max": 100},
    "EN.GHG.CO2.MT.CE.AR5": {"min": 0, "max": 10000},
    "AG.LND.FRST.ZS": {"min": 0, "max": 100},
    "ER.H2O.FWTL.ZS": {"min": 0, "max": 10000},
    "EN.ATM.PM25.MC.M3": {"min": 0, "max": 500},
    "EG.ELC.RNEW.ZS": {"min": 0, "max": 100},

    # Governance
    "IQ.CPA.PUBS.XQ": {"min": 1, "max": 6},
    "IQ.CPA.PROP.XQ": {"min": 1, "max": 6},
    "IQ.CPA.TRAN.XQ": {"min": 1, "max": 6},
    "IQ.CPA.FINQ.XQ": {"min": 1, "max": 6},
    "GC.TAX.TOTL.GD.ZS": {"min": 0, "max": 100},
    "IC.BUS.NDNS.ZS": {"min": 0, "max": 500},

    # Demography
    "SP.POP.GROW": {"min": -10, "max": 15},
    "SP.URB.TOTL.IN.ZS": {"min": 0, "max": 100},
    "SP.POP.0014.TO.ZS": {"min": 0, "max": 60},
    "SP.POP.65UP.TO.ZS": {"min": 0, "max": 50},
    "SP.POP.DPND": {"min": 0, "max": 150},
    "SP.DYN.CBRT.IN": {"min": 0, "max": 70},

    # Trade
    "NE.TRD.GNFS.ZS": {"min": 0, "max": 300},
    "NV.IND.MANF.ZS": {"min": 0, "max": 100},
    "NV.IND.TOTL.ZS": {"min": 0, "max": 100},
    "BX.GSR.GNFS.CD": {"min": 0, "max": 1e12},
    "BM.GSR.GNFS.CD": {"min": 0, "max": 1e12},
    "NV.SRV.TOTL.ZS": {"min": 0, "max": 100},
}
