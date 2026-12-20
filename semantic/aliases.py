"""Curated FR/EN aliases for countries, indicators and poles.

The warehouse remains the source of truth: aliases only point at canonical
``iso3_code`` / ``short_name`` values that must exist in ``dim_country`` /
``dim_indicator``. When an alias targets an entity missing from the current
database (for example a small test fixture), it is simply ignored at runtime.
Tests in ``tests/test_semantic.py`` check that every key here is a real
published entity.

Deliberate ambiguity: the bare word "Congo" maps to both Congos (COG and COD)
so the resolver can ask for clarification instead of silently picking one.
"""

from __future__ import annotations

# ISO3 -> French/English names and common variants. The English official name,
# ISO3 and ISO2 are always matched from the database itself, so they need not
# be repeated here.
COUNTRY_ALIASES: dict[str, tuple[str, ...]] = {
    "DZA": ("Algérie", "Algerie"),
    "AGO": ("Angola",),
    "BEN": ("Bénin", "Benin"),
    "BWA": ("Botswana",),
    "BFA": ("Burkina Faso", "Burkina"),
    "BDI": ("Burundi",),
    "CPV": ("Cap-Vert", "Cap Vert", "Cape Verde", "Cabo Verde"),
    "CMR": ("Cameroun",),
    "CAF": (
        "République centrafricaine", "Republique centrafricaine",
        "Centrafrique", "RCA",
    ),
    "TCD": ("Tchad",),
    "COM": ("Comores",),
    "COG": (
        "Congo", "Congo-Brazzaville", "Congo Brazzaville",
        "République du Congo", "Republique du Congo",
        "Republic of the Congo", "Congo, Rep.", "Congo Rep",
    ),
    "COD": (
        "Congo", "Congo-Kinshasa", "Congo Kinshasa",
        "République démocratique du Congo", "Republique democratique du Congo",
        "Democratic Republic of the Congo", "RD Congo", "RDC", "DR Congo",
        "DRC", "Congo, Dem. Rep.", "Congo Dem Rep",
    ),
    "CIV": (
        "Côte d'Ivoire", "Cote d'Ivoire", "Côte d’Ivoire", "Cote d’Ivoire",
        "Ivory Coast",
    ),
    "DJI": ("Djibouti",),
    "EGY": ("Égypte", "Egypte"),
    "GNQ": (
        "Guinée équatoriale", "Guinee equatoriale", "Guinée Equatoriale",
        "Equatorial Guinea",
    ),
    "ERI": ("Érythrée", "Erythree"),
    "SWZ": ("Eswatini", "Swaziland"),
    "ETH": ("Éthiopie", "Ethiopie"),
    "GAB": ("Gabon",),
    "GMB": ("Gambie", "The Gambia"),
    "GHA": ("Ghana",),
    "GIN": ("Guinée", "Guinee"),
    "GNB": ("Guinée-Bissau", "Guinee-Bissau", "Guinée Bissau", "Guinee Bissau"),
    "KEN": ("Kenya",),
    "LSO": ("Lesotho",),
    "LBR": ("Libéria", "Liberia"),
    "LBY": ("Libye",),
    "MDG": ("Madagascar",),
    "MWI": ("Malawi",),
    "MLI": ("Mali",),
    "MRT": ("Mauritanie",),
    "MUS": ("Maurice", "Île Maurice", "Ile Maurice"),
    "MAR": ("Maroc",),
    "MOZ": ("Mozambique",),
    "NAM": ("Namibie",),
    "NER": ("Niger",),
    "NGA": ("Nigeria",),
    "RWA": ("Rwanda",),
    "STP": (
        "Sao Tomé-et-Principe", "São Tomé-et-Príncipe",
        "Sao Tome-et-Principe", "Sao Tome et Principe",
        "Sao Tome and Principe", "São Tomé and Príncipe",
        "Sao Tome", "São Tomé",
    ),
    "SEN": ("Sénégal", "Senegal"),
    "SYC": ("Seychelles",),
    "SLE": ("Sierra Leone",),
    "SOM": ("Somalie",),
    "ZAF": ("Afrique du Sud", "South Africa"),
    "SSD": ("Soudan du Sud", "South Sudan"),
    "SDN": ("Soudan",),
    "TZA": ("Tanzanie",),
    "TGO": ("Togo",),
    "TUN": ("Tunisie",),
    "UGA": ("Ouganda",),
    "ZMB": ("Zambie",),
    "ZWE": ("Zimbabwe",),
}

# short_name -> FR/EN aliases. Every key must be a published indicator short
# name (see pipeline.config.expected_published_short_names).
INDICATOR_ALIASES: dict[str, tuple[str, ...]] = {
    # --- Economy -----------------------------------------------------------
    "gdp": (
        "PIB", "GDP", "produit intérieur brut", "produit interieur brut",
        "gross domestic product", "PIB nominal", "nominal GDP",
    ),
    "gdp_growth": (
        "croissance", "growth", "croissance du PIB", "croissance economique",
        "croissance économique", "GDP growth", "economic growth",
        "taux de croissance", "taux de croissance du PIB",
        "croissance du produit interieur brut",
    ),
    "gdp_per_capita_ppp": (
        "PIB par habitant", "PIB par tête", "PIB par tete", "PIB/habitant",
        "PIB habitant", "GDP per capita", "GDP per capita PPP",
        "PIB par habitant PPP",
    ),
    "population": (
        "population", "habitants", "population totale", "total population",
        "nombre d'habitants",
    ),
    "inflation": (
        "inflation", "inflation CPI", "consumer prices",
        "prix à la consommation", "prix a la consommation",
        "indice des prix à la consommation", "indice des prix a la consommation",
    ),
    "unemployment": (
        "chômage", "chomage", "taux de chômage", "taux de chomage",
        "unemployment", "unemployment rate", "taux de chômage (% de la population active)",
    ),
    "fdi_inflows": (
        "IDE", "investissements directs étrangers",
        "investissements directs etrangers", "FDI",
        "foreign direct investment", "investissement direct étranger",
        "investissement direct etranger",
    ),
    "gini_index": (
        "Gini", "coefficient de Gini", "indice de Gini", "inégalités",
        "inegalites", "inégalités de revenu", "inegalites de revenu",
        "Gini index",
    ),
    "gross_savings": (
        "épargne", "epargne", "épargne brute", "epargne brute",
        "taux d'épargne", "taux d'epargne", "gross savings",
    ),
    "capital_formation": (
        "formation brute de capital fixe", "investissement",
        "investissement fixe", "capital formation",
        "gross fixed capital formation",
    ),
    "exchange_rate": ("taux de change", "exchange rate"),
    "government_debt": (
        "dette", "dette publique", "dette de l'État", "dette de l'etat",
        "dette de l'etat", "government debt", "public debt",
        "central government debt", "dette du gouvernement central",
    ),
    "external_debt": ("dette extérieure", "dette exterieure", "external debt"),
    "exports_gdp": (
        "exportations", "exports", "exportations de biens et services",
        "exports of goods and services",
    ),
    "imports_gdp": (
        "importations", "imports", "importations de biens et services",
        "imports of goods and services",
    ),
    # --- Health ------------------------------------------------------------
    "life_expectancy": (
        "espérance de vie", "esperance de vie", "longévité", "longevite",
        "life expectancy",
    ),
    "health_expenditure_gdp": (
        "dépenses de santé", "depenses de sante", "dépense de santé",
        "depense de sante", "health expenditure",
        "dépenses de santé en % du PIB", "depenses de sante en % du pib",
    ),
    "health_expenditure_capita": (
        "dépenses de santé par habitant", "depenses de sante par habitant",
        "health expenditure per capita",
    ),
    "physicians_density": (
        "médecins", "medecins", "densité médicale", "densite medicale",
        "physicians", "doctors",
    ),
    "hospital_beds": (
        "lits d'hôpitaux", "lits d'hopitaux", "lits d'hopitaux",
        "lits hospitaliers", "hospital beds",
    ),
    "infant_mortality": (
        "mortalité infantile", "mortalite infantile", "infant mortality",
    ),
    "under5_mortality": (
        "mortalité des moins de 5 ans", "mortalite des moins de 5 ans",
        "mortalité infanto-juvénile", "mortalite infanto-juvenile",
        "under-5 mortality", "under 5 mortality", "under-five mortality",
    ),
    "maternal_mortality": (
        "mortalité maternelle", "mortalite maternelle", "maternal mortality",
    ),
    "fertility_rate": (
        "fécondité", "fecondite", "taux de fécondité", "taux de fecondite",
        "indice de fécondité", "indice de fecondite", "fertility rate",
    ),
    "birth_rate": (
        "natalité", "natalite", "taux de natalité", "taux de natalite",
        "birth rate",
    ),
    "hiv_prevalence": (
        "VIH", "HIV", "prévalence du VIH", "prevalence du vih",
        "hiv prevalence",
    ),
    "tuberculosis_incidence": (
        "tuberculose", "taux de tuberculose", "tuberculosis",
        "tuberculosis incidence",
    ),
    "child_stunting": (
        "retard de croissance", "stunting", "malnutrition chronique",
        "child stunting",
    ),
    "undernourishment": (
        "sous-alimentation", "sous alimentation", "undernutrition",
        "undernourishment", "faim",
    ),
    "immunization_dpt": (
        "vaccination DPT", "vaccin DPT", "immunisation DPT",
        "dpt immunization", "vaccination diphtérie-tétanos-coqueluche",
    ),
    "immunization_measles": (
        "rougeole", "vaccination rougeole", "measles",
        "measles immunization",
    ),
    # --- Education ---------------------------------------------------------
    "literacy_rate": (
        "alphabétisation", "alphabetisation", "taux d'alphabétisation",
        "taux d'alphabetisation", "littératie", "litteratie", "literacy",
        "literacy rate",
    ),
    "primary_enrollment": (
        "scolarisation primaire", "taux de scolarisation primaire",
        "école primaire", "ecole primaire", "primary enrollment",
        "primary enrolment",
    ),
    "secondary_enrollment": (
        "scolarisation secondaire", "taux de scolarisation secondaire",
        "secondary enrollment", "secondary enrolment",
    ),
    "tertiary_enrollment": (
        "enseignement supérieur", "enseignement superieur",
        "scolarisation universitaire", "tertiary enrollment",
        "tertiary enrolment", "university enrollment",
    ),
    "primary_completion": (
        "achèvement primaire", "achevement primaire",
        "taux d'achèvement primaire", "taux d'achevement primaire",
        "primary completion",
    ),
    "pupil_teacher_ratio": (
        "ratio élèves-enseignant", "ratio eleves-enseignant",
        "ratio eleves-enseignants", "élèves par enseignant",
        "eleves par enseignant", "pupil teacher ratio",
    ),
    "education_expenditure_gdp": (
        "dépenses d'éducation", "depenses d'education", "dépense d'éducation",
        "depense d'education", "education expenditure",
        "dépenses publiques d'éducation", "depenses publiques d'education",
    ),
    "youth_literacy_rate": (
        "alphabétisation des jeunes", "alphabetisation des jeunes",
        "youth literacy", "youth literacy rate",
    ),
    "gender_parity_index": (
        "parité", "parite", "indice de parité", "indice de parite",
        "gender parity", "gender parity index",
    ),
    "compulsory_education_years": (
        "scolarité obligatoire", "scolarite obligatoire",
        "durée de la scolarité obligatoire", "compulsory education",
    ),
    "primary_enrollment_net": (
        "scolarisation primaire nette", "taux net de scolarisation primaire",
        "primary enrollment net", "net primary enrollment",
    ),
    "lower_secondary_completion": (
        "achèvement du premier cycle du secondaire",
        "achevement du premier cycle du secondaire",
        "lower secondary completion",
    ),
    "secondary_progression": (
        "progression vers le secondaire", "passage au secondaire",
        "secondary progression",
    ),
    "preprimary_enrollment": (
        "préscolaire", "prescolaire", "pré-scolaire", "prescolaire",
        "éducation préscolaire", "education prescolaire",
        "préscolarisation", "prescolarisation", "preprimary enrollment",
        "pre-primary enrollment",
    ),
    "education_expenditure_per_student": (
        "dépenses par élève", "depenses par eleve", "dépenses par étudiant",
        "depenses par etudiant", "education expenditure per student",
    ),
    # --- Infrastructure ----------------------------------------------------
    "internet_users": (
        "internet", "internet users", "utilisateurs d'internet",
        "accès à internet", "acces a internet", "internet users (% de la population)",
    ),
    "electricity_access": (
        "électricité", "electricite", "accès à l'électricité",
        "acces a l'electricite", "electricity access", "access to electricity",
    ),
    "electricity_access_rural": (
        "électricité rurale", "electricite rurale", "accès à l'électricité en milieu rural",
        "rural electricity", "electricity access rural",
    ),
    "electricity_access_urban": (
        "électricité urbaine", "electricite urbaine", "accès à l'électricité en milieu urbain",
        "urban electricity", "electricity access urban",
    ),
    "basic_water_access": (
        "eau", "eau potable", "accès à l'eau", "acces a l'eau",
        "accès à l'eau potable", "acces a l'eau potable", "drinking water",
        "basic water", "water access", "basic water access",
    ),
    "safe_water_access": (
        "eau potable gérée en toute sécurité",
        "eau potable geree en toute securite", "safely managed water",
        "safely managed drinking water", "eau gérée en toute sécurité",
    ),
    "basic_sanitation_access": (
        "assainissement", "assainissement de base", "basic sanitation",
        "sanitation", "services d'assainissement de base",
    ),
    "fixed_telephone": (
        "téléphone fixe", "telephone fixe", "téléphonie fixe",
        "telephonie fixe", "fixed telephone", "fixed telephone subscriptions",
    ),
    "mobile_subscriptions": (
        "téléphone mobile", "telephone mobile", "téléphonie mobile",
        "telephonie mobile", "mobile", "mobile cellular",
        "mobile subscriptions", "abonnements mobiles",
    ),
    "broadband_subscriptions": (
        "haut débit", "haut debit", "internet haut débit",
        "internet haut debit", "broadband", "fixed broadband",
        "broadband subscriptions",
    ),
    "paved_roads": (
        "routes bitumées", "routes bitumees", "routes pavées", "routes pavees",
        "paved roads",
    ),
    "air_passengers": (
        "trafic aérien", "trafic aerien", "transport aérien",
        "transport aerien", "passagers aériens", "passagers aeriens",
        "air passengers", "air transport",
    ),
    "motor_vehicles": (
        "véhicules", "vehicules", "parc automobile", "motor vehicles",
    ),
    "renewable_energy": (
        "énergie renouvelable", "energie renouvelable",
        "énergies renouvelables", "energies renouvelables", "renewable energy",
    ),
    "renewable_electricity": (
        "électricité renouvelable", "electricite renouvelable",
        "renewable electricity",
    ),
    # --- Agriculture -------------------------------------------------------
    "agri_land": (
        "terres agricoles", "terres agricoles (%)", "agricultural land",
    ),
    "agriculture_value_added": (
        "valeur ajoutée agricole", "valeur ajoutee agricole",
        "agriculture value added", "part de l'agriculture",
        "part de l'agriculture dans le PIB", "part de l'agriculture dans le pib",
    ),
    "cereal_yield": (
        "rendement céréalier", "rendement cerealier",
        "rendement des céréales", "rendement des cereales", "cereal yield",
    ),
    "food_production_index": (
        "indice de production alimentaire", "production alimentaire",
        "food production index",
    ),
    "fertilizer_consumption": (
        "engrais", "consommation d'engrais", "fertilizer consumption",
    ),
    "irrigated_land": (
        "terres irriguées", "terres irriguees", "agricultural irrigated land",
        "irrigated land",
    ),
    # --- Labour ------------------------------------------------------------
    "labor_force_participation": (
        "participation à la population active", "participation a la population active",
        "taux d'activité", "taux d'activite", "labor force participation",
        "labour force participation", "population active",
    ),
    "youth_unemployment": (
        "chômage des jeunes", "chomage des jeunes", "youth unemployment",
    ),
    "employment_ratio": (
        "taux d'emploi", "emploi", "employment ratio",
        "employment to population ratio",
    ),
    "employment_agriculture": (
        "emploi agricole", "emploi dans l'agriculture",
        "employment in agriculture", "agricultural employment",
    ),
    "employment_industry": (
        "emploi industriel", "emploi dans l'industrie",
        "employment in industry", "industrial employment",
    ),
    "employment_services": (
        "emploi dans les services", "emploi tertiaire",
        "employment in services", "services employment",
    ),
    # --- Environment -------------------------------------------------------
    "co2_emissions_pc": (
        "CO2", "CO₂", "CO2 par habitant", "émissions de CO2 par habitant",
        "emissions de co2 par habitant", "co2 emissions per capita",
    ),
    "co2_emissions_total": (
        "CO2", "CO₂", "émissions de CO2", "emissions de co2", "CO2 emissions",
        "CO2 total", "émissions totales de CO2", "emissions totales de co2",
    ),
    "forest_area": (
        "forêt", "foret", "forêts", "forets", "couverture forestière",
        "couverture forestiere", "forest area", "forest",
    ),
    "freshwater_withdrawals": (
        "prélèvements d'eau douce", "prelevements d'eau douce",
        "eau douce", "freshwater withdrawals",
    ),
    "pm25_exposure": (
        "pollution de l'air", "pollution de l'air aux particules fines",
        "PM2.5", "PM25", "air pollution", "particules fines",
    ),
    # --- Governance --------------------------------------------------------
    "cpia_public_sector": (
        "CPIA gestion publique", "CPIA secteur public", "cpia public sector",
    ),
    "cpia_property_rights": (
        "CPIA droits de propriété", "CPIA droits de propriete",
        "cpia property rights",
    ),
    "cpia_transparency": ("CPIA transparence", "cpia transparency"),
    "cpia_budget": (
        "CPIA gestion budgétaire", "CPIA gestion budgetaire", "cpia budget",
        "CPIA qualité de la gestion budgétaire",
    ),
    "tax_revenue": (
        "recettes fiscales", "impôts", "impots", "tax revenue", "taxes",
        "pression fiscale",
    ),
    "new_business_density": (
        "densité de nouvelles entreprises", "densite de nouvelles entreprises",
        "new business density", "création d'entreprises",
        "creation d'entreprises",
    ),
    # --- Demography --------------------------------------------------------
    "population_growth": (
        "croissance démographique", "croissance demographique",
        "croissance de la population", "population growth",
    ),
    "urban_population": (
        "population urbaine", "urban population", "urbanisation",
    ),
    "population_0_14": (
        "population de moins de 15 ans", "population 0-14 ans",
        "population ages 0-14", "jeunes de moins de 15 ans",
    ),
    "population_65_plus": (
        "population de plus de 65 ans", "population âgée", "population agee",
        "personnes âgées", "personnes agees", "population ages 65+",
    ),
    "age_dependency_ratio": (
        "ratio de dépendance", "ratio de dependance", "age dependency ratio",
        "dépendance démographique", "dependance demographique",
    ),
    # --- Trade -------------------------------------------------------------
    "trade_gdp": (
        "commerce", "trade", "part du commerce", "trade openness",
        "ouverture commerciale", "commerce (% du PIB)",
    ),
    "manufacturing_value_added": (
        "industrie manufacturière", "industrie manufacturiere",
        "manufacturing", "manufacturing value added",
    ),
    "industry_value_added": (
        "valeur ajoutée industrielle", "valeur ajoutee industrielle",
        "industry value added",
    ),
    "goods_exports": ("exportations de biens", "goods exports"),
    "goods_imports": ("importations de biens", "goods imports"),
    "services_value_added": (
        "valeur ajoutée des services", "valeur ajoutee des services",
        "services value added", "services",
    ),
    # --- Secondary sources (IMF, UNICEF, ILOSTAT, FAO, WHO, ITU, UNESCO,
    #     UN Comtrade, AfDB) ---------------------------------------------------
    "electricity_consumption": (
        "consommation d'électricité", "consommation d'electricite",
        "electric power consumption", "electricity consumption",
    ),
    "imf_ngdp_rpch": (
        "croissance réelle du PIB", "croissance reelle du pib",
        "real GDP growth", "IMF real GDP growth",
    ),
    "imf_ngdpd": (
        "PIB FMI", "PIB nominal FMI", "IMF GDP",
        "gross domestic product current prices IMF",
    ),
    "imf_ngdpdpc": (
        "PIB par habitant FMI", "PIB par tête FMI", "PIB par tete FMI",
        "IMF GDP per capita", "GDP per capita current prices IMF",
    ),
    "imf_pcpipch": (
        "inflation FMI", "inflation moyenne FMI", "IMF inflation",
        "average consumer prices IMF",
    ),
    "imf_lur": (
        "taux de chômage FMI", "taux de chomage FMI",
        "IMF unemployment rate", "LUR",
    ),
    "imf_ggxwdg_ngdp": (
        "dette publique brute FMI", "dette brute des administrations publiques",
        "IMF general government gross debt", "general government gross debt IMF",
    ),
    "imf_bca_ngdpd": (
        "solde du compte courant", "balance courante", "compte courant",
        "current account balance", "IMF current account balance",
    ),
    "unicef_cme_mry0t4": (
        "mortalité des moins de 5 ans UNICEF", "mortalite des moins de 5 ans UNICEF",
        "mortalité infanto-juvénile UNICEF", "UNICEF under-five mortality",
    ),
    "unicef_cme_mry0": (
        "mortalité infantile UNICEF", "mortalite infantile UNICEF",
        "UNICEF infant mortality",
    ),
    "unicef_nt_snt_st_mod": (
        "retard de croissance UNICEF", "malnutrition chronique UNICEF",
        "UNICEF stunting prevalence",
    ),
    "unicef_ws_ppl_w-sm": (
        "eau potable gérée en toute sécurité UNICEF",
        "eau potable geree en toute securite UNICEF",
        "UNICEF safely managed drinking water",
    ),
    "ilostat_une_deap_sex_age_rt": (
        "taux de chômage OIT", "taux de chomage OIT",
        "ILO unemployment rate by sex and age",
    ),
    "ilostat_emp_temp_sex_age_ste_nb": (
        "emploi informel", "taux d'emploi informel", "taux d'emploi informel OIT",
        "ILO informal employment rate",
    ),
    "ilostat_eap_dwap_sex_age_rt": (
        "taux d'activité OIT", "taux d'activite OIT", "force de travail OIT",
        "ILO labour force participation rate",
    ),
    "ilostat_yth_neet_sex_rt": (
        "NEET", "jeunes ni en emploi ni en formation", "jeunes NEET",
        "youth NEET rate", "ILO youth NEET",
    ),
    "faostat_fs": (
        "sous-alimentation FAO", "sous alimentation FAO", "prévalence de la sous-alimentation",
        "FAO prevalence of undernourishment",
    ),
    "who_whosis_000001": (
        "espérance de vie OMS", "esperance de vie OMS", "OMS espérance de vie",
        "WHO life expectancy",
    ),
    "who_malaria_est_deaths": (
        "décès du paludisme", "deces du paludisme", "morts du paludisme",
        "décès paludisme", "deces paludisme", "WHO malaria deaths", "malaria deaths",
    ),
    "who_hiv_0000000001": (
        "personnes vivant avec le VIH", "personnes vivant avec le vih",
        "prévalence du VIH OMS", "prevalence du vih OMS", "WHO people living with HIV",
    ),
    "who_ghed_che_gdp_sha2011": (
        "dépenses de santé OMS", "depenses de sante OMS",
        "WHO current health expenditure", "health expenditure WHO",
    ),
    "itu_int_users": (
        "internet UIT", "utilisateurs d'internet UIT", "utilisateurs d'internet UIT",
        "ITU internet users",
    ),
    "itu_bbd_sub": (
        "abonnements haut débit fixe UIT", "abonnements haut debit fixe UIT",
        "haut débit fixe UIT", "haut debit fixe UIT",
        "ITU fixed broadband subscriptions",
    ),
    "unesco_lr_ag15t24": (
        "alphabétisation des jeunes UNESCO", "alphabetisation des jeunes UNESCO",
        "UNESCO youth literacy rate",
    ),
    "unesco_ner_1": (
        "scolarisation primaire nette UNESCO", "taux net de scolarisation primaire UNESCO",
        "UNESCO net enrolment rate primary",
    ),
    "comtrade_total_export": (
        "exportations totales de marchandises", "exportations de marchandises",
        "total merchandise exports", "Comtrade total exports",
    ),
    "comtrade_total_import": (
        "importations totales de marchandises", "importations de marchandises",
        "total merchandise imports", "Comtrade total imports",
    ),
    "comtrade_trade_balance": (
        "balance commerciale", "solde commercial", "trade balance",
        "Comtrade trade balance",
    ),
    "afdb_iati_activity_starts": (
        "activités BAD", "activites BAD", "projets BAD", "AfDB activities",
        "AfDB IATI activities",
    ),
}

# Canonical pole names (pipeline.config.POLES) -> FR/EN aliases.
POLE_ALIASES: dict[str, tuple[str, ...]] = {
    "Economy": ("Economy", "Économie", "Economie", "economie", "économique", "economique"),
    "Health": ("Health", "Santé", "Sante", "sante", "santé publique", "sante publique"),
    "Education": ("Education", "Éducation", "Education", "educatif", "éducationnel", "educationnel"),
    "Infrastructure": ("Infrastructure", "Infrastructures", "infrastructures"),
    "Agriculture": ("Agriculture", "Agricole", "agricole"),
    "Labour": ("Labour", "Labor", "Travail", "Emploi", "emploi", "marche du travail", "marché du travail"),
    "Environment": ("Environment", "Environnement", "Climat", "climat"),
    "Governance": ("Governance", "Gouvernance", "gouvernance"),
    "Demography": ("Demography", "Démographie", "Demographie", "demographie", "Population"),
    "Trade": ("Trade", "Commerce", "Échanges", "Echanges", "echanges", "commerce international"),
}
