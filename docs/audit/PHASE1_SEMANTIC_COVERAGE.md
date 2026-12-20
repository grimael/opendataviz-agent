# Phase 1 — Couverture de la couche sémantique FR/EN

Document de référence généré depuis `semantic/aliases.py` et le warehouse local
(`data/warehouse.duckdb`, lu en lecture seule). Aucun schéma ni aucune donnée n'a été modifié.

## Synthèse

- **Indicateurs :** 124 (96 World Bank + 28 secondaires), 100 % couverts par `INDICATOR_ALIASES` (124 clés).
- **Pays :** 54, 100 % couverts par `COUNTRY_ALIASES` (54 clés).
- **Pôles :** 10, 100 % couverts par `POLE_ALIASES` (10 clés).
- **Résolution vérifiée sur le warehouse réel :**
  - code, `short_name` : 124/124 indicateurs résolus vers eux-mêmes ; ISO3, ISO2, nom officiel : 54/54 pays résolus vers eux-mêmes.
  - nom officiel : 121/124 indicateurs résolus vers eux-mêmes ; 3 indicateurs secondaires partagent leur libellé avec l'indicateur World Bank primaire et sont résolus vers ce primaire (règle déterministe ci-dessous) :
    - `who_whosis_000001` (« Life expectancy at birth ») → `life_expectancy` (primaire World Bank)
    - `itu_int_users` (« Internet users (% of population) ») → `internet_users` (primaire World Bank)
    - `imf_lur` (« Unemployment rate ») → `unemployment` (primaire World Bank)
  - Tous les alias indicateurs et pays ont été testés un par un contre le catalogue réel : chaque alias pointe vers un indicateur/pays existant.

## Ambiguïtés documentées

- **Pays — `Congo`** : alias volontairement partagé par `COG` (Congo-Brazzaville) et `COD` (Congo-Kinshasa). `resolve_country` retourne `status="ambiguous"` et les deux candidats. Les formes qualifiées (`Congo-Brazzaville`, `Congo-Kinshasa`, `RDC`, `DR Congo`) sont univoques.
- **Indicateurs — `CO2` / `CO₂`** : alias volontairement partagé par `co2_emissions_pc` et `co2_emissions_total`. `resolve_indicator` retourne les deux candidats. Les libellés qualifiés (« CO2 par habitant », « émissions de CO2 ») sont univoques.
- **Conflits libellé/alias entre sources** : lorsqu'un libellé ou alias est partagé entre un indicateur World Bank primaire et un indicateur secondaire (`Life expectancy at birth`, `Internet users (% of population)`, `Unemployment rate`), le primaire World Bank l'emporte. Seul un partage entre deux indicateurs World Bank (`CO2`) reste ambigu.
- Aucune autre collision normalisée (accents/casse/ponctuation retirés) dans les tables d'alias ; vérifié par `tests/test_semantic.py::test_only_documented_alias_collisions_are_ambiguous`.

## Règles de résolution

1. Normalisation NFKD : accents supprimés, casse repliée, ponctuation/espaces réduits à des espaces simples (`Côte d’Ivoire` = `Cote d'Ivoire` = `cote d ivoire`).
2. Indicateurs (`resolve_indicator`) : code exact, puis `short_name` exact, puis libellé officiel + alias FR/EN en correspondance de jetons entiers ; à défaut, balayage de texte avec phrases les plus longues prioritaires (`PIB par habitant` masque `PIB`).
3. Pays (`resolve_country`) : ISO3, ISO2, nom officiel, puis alias FR/EN ; à défaut balayage en jetons entiers, sans jamais matcher `Niger` dans `Nigeria`.
4. Texte libre (`find_indicators`, `find_countries`) : balayage par jetons entiers, phrases les plus longues d'abord, positions masquées, résultats ordonnés par apparition ; les alias ambigus retournent tous leurs candidats.
5. Pôles (`resolve_poles`) : alias FR/EN + noms canoniques `POLES`.

## API publique (`semantic/`)

- `resolve_indicator(conn, text)` → `IndicatorResolution(query, status, candidates, matched_on)` ; `status` ∈ `matched` / `ambiguous` / `not_found`.
- `resolve_country(conn, text)` → `CountryResolution` ; mêmes statuts et candidats.
- `find_indicators(conn, text)`, `find_countries(conn, text)`.
- `resolve_poles(text)`.
- `indicator_metadata(conn, indicator)` : code, `short_name`, nom, pôle, unité, source, années disponibles, observations, imputés, taux d'imputation.
- `load_catalog(conn)` : catalogue dérivé de `dim_indicator`, `dim_country`, `dim_date`, `fact_indicators` (cache invalidé par chemin/taille/date de modification du fichier DuckDB). Aucun schéma ni table ajouté.

## Alias indicateurs vérifiés (124)

| `short_name` | Code | Pôle | Alias FR/EN |
|---|---|---|---|
| `agri_land` | `AG.LND.AGRI.ZS` | Agriculture | `terres agricoles`, `terres agricoles (%)`, `agricultural land` |
| `agriculture_value_added` | `NV.AGR.TOTL.ZS` | Agriculture | `valeur ajoutée agricole`, `valeur ajoutee agricole`, `agriculture value added`, `part de l'agriculture`, `part de l'agriculture dans le PIB`, `part de l'agriculture dans le pib` |
| `cereal_yield` | `AG.YLD.CREL.KG` | Agriculture | `rendement céréalier`, `rendement cerealier`, `rendement des céréales`, `rendement des cereales`, `cereal yield` |
| `fertilizer_consumption` | `AG.CON.FERT.ZS` | Agriculture | `engrais`, `consommation d'engrais`, `fertilizer consumption` |
| `food_production_index` | `AG.PRD.FOOD.XD` | Agriculture | `indice de production alimentaire`, `production alimentaire`, `food production index` |
| `irrigated_land` | `AG.LND.IRIG.AG.ZS` | Agriculture | `terres irriguées`, `terres irriguees`, `agricultural irrigated land`, `irrigated land` |
| `age_dependency_ratio` | `SP.POP.DPND` | Demography | `ratio de dépendance`, `ratio de dependance`, `age dependency ratio`, `dépendance démographique`, `dependance demographique` |
| `birth_rate` | `SP.DYN.CBRT.IN` | Demography | `natalité`, `natalite`, `taux de natalité`, `taux de natalite`, `birth rate` |
| `population_0_14` | `SP.POP.0014.TO.ZS` | Demography | `population de moins de 15 ans`, `population 0-14 ans`, `population ages 0-14`, `jeunes de moins de 15 ans` |
| `population_65_plus` | `SP.POP.65UP.TO.ZS` | Demography | `population de plus de 65 ans`, `population âgée`, `population agee`, `personnes âgées`, `personnes agees`, `population ages 65+` |
| `population_growth` | `SP.POP.GROW` | Demography | `croissance démographique`, `croissance demographique`, `croissance de la population`, `population growth` |
| `urban_population` | `SP.URB.TOTL.IN.ZS` | Demography | `population urbaine`, `urban population`, `urbanisation` |
| `capital_formation` | `NE.GDI.FTOT.ZS` | Economy | `formation brute de capital fixe`, `investissement`, `investissement fixe`, `capital formation`, `gross fixed capital formation` |
| `comtrade_total_export` | `COMTRADE_TOTAL_EXPORT` | Economy | `exportations totales de marchandises`, `exportations de marchandises`, `total merchandise exports`, `Comtrade total exports` |
| `comtrade_total_import` | `COMTRADE_TOTAL_IMPORT` | Economy | `importations totales de marchandises`, `importations de marchandises`, `total merchandise imports`, `Comtrade total imports` |
| `comtrade_trade_balance` | `COMTRADE_TRADE_BALANCE` | Economy | `balance commerciale`, `solde commercial`, `trade balance`, `Comtrade trade balance` |
| `exchange_rate` | `PA.NUS.FCRF` | Economy | `taux de change`, `exchange rate` |
| `exports_gdp` | `NE.EXP.GNFS.ZS` | Economy | `exportations`, `exports`, `exportations de biens et services`, `exports of goods and services` |
| `external_debt` | `DT.DOD.DECT.GN.ZS` | Economy | `dette extérieure`, `dette exterieure`, `external debt` |
| `fdi_inflows` | `BX.KLT.DINV.WD.GD.ZS` | Economy | `IDE`, `investissements directs étrangers`, `investissements directs etrangers`, `FDI`, `foreign direct investment`, `investissement direct étranger`, `investissement direct etranger` |
| `gdp` | `NY.GDP.MKTP.CD` | Economy | `PIB`, `GDP`, `produit intérieur brut`, `produit interieur brut`, `gross domestic product`, `PIB nominal`, `nominal GDP` |
| `gdp_growth` | `NY.GDP.MKTP.KD.ZG` | Economy | `croissance`, `growth`, `croissance du PIB`, `croissance economique`, `croissance économique`, `GDP growth`, `economic growth`, `taux de croissance`, `taux de croissance du PIB`, `croissance du produit interieur brut` |
| `gdp_per_capita_ppp` | `NY.GDP.PCAP.PP.CD` | Economy | `PIB par habitant`, `PIB par tête`, `PIB par tete`, `PIB/habitant`, `PIB habitant`, `GDP per capita`, `GDP per capita PPP`, `PIB par habitant PPP` |
| `gini_index` | `SI.POV.GINI` | Economy | `Gini`, `coefficient de Gini`, `indice de Gini`, `inégalités`, `inegalites`, `inégalités de revenu`, `inegalites de revenu`, `Gini index` |
| `government_debt` | `GC.DOD.TOTL.GD.ZS` | Economy | `dette`, `dette publique`, `dette de l'État`, `dette de l'etat`, `dette de l'etat`, `government debt`, `public debt`, `central government debt`, `dette du gouvernement central` |
| `gross_savings` | `NY.GNS.ICTR.ZS` | Economy | `épargne`, `epargne`, `épargne brute`, `epargne brute`, `taux d'épargne`, `taux d'epargne`, `gross savings` |
| `ilostat_eap_dwap_sex_age_rt` | `ILOSTAT_EAP_DWAP_SEX_AGE_RT` | Economy | `taux d'activité OIT`, `taux d'activite OIT`, `force de travail OIT`, `ILO labour force participation rate` |
| `ilostat_emp_temp_sex_age_ste_nb` | `ILOSTAT_EMP_TEMP_SEX_AGE_STE_NB` | Economy | `emploi informel`, `taux d'emploi informel`, `taux d'emploi informel OIT`, `ILO informal employment rate` |
| `ilostat_une_deap_sex_age_rt` | `ILOSTAT_UNE_DEAP_SEX_AGE_RT` | Economy | `taux de chômage OIT`, `taux de chomage OIT`, `ILO unemployment rate by sex and age` |
| `ilostat_yth_neet_sex_rt` | `ILOSTAT_YTH_NEET_SEX_RT` | Economy | `NEET`, `jeunes ni en emploi ni en formation`, `jeunes NEET`, `youth NEET rate`, `ILO youth NEET` |
| `imf_bca_ngdpd` | `IMF_BCA_NGDPD` | Economy | `solde du compte courant`, `balance courante`, `compte courant`, `current account balance`, `IMF current account balance` |
| `imf_ggxwdg_ngdp` | `IMF_GGXWDG_NGDP` | Economy | `dette publique brute FMI`, `dette brute des administrations publiques`, `IMF general government gross debt`, `general government gross debt IMF` |
| `imf_lur` | `IMF_LUR` | Economy | `taux de chômage FMI`, `taux de chomage FMI`, `IMF unemployment rate`, `LUR` |
| `imf_ngdp_rpch` | `IMF_NGDP_RPCH` | Economy | `croissance réelle du PIB`, `croissance reelle du pib`, `real GDP growth`, `IMF real GDP growth` |
| `imf_ngdpd` | `IMF_NGDPD` | Economy | `PIB FMI`, `PIB nominal FMI`, `IMF GDP`, `gross domestic product current prices IMF` |
| `imf_ngdpdpc` | `IMF_NGDPDPC` | Economy | `PIB par habitant FMI`, `PIB par tête FMI`, `PIB par tete FMI`, `IMF GDP per capita`, `GDP per capita current prices IMF` |
| `imf_pcpipch` | `IMF_PCPIPCH` | Economy | `inflation FMI`, `inflation moyenne FMI`, `IMF inflation`, `average consumer prices IMF` |
| `imports_gdp` | `NE.IMP.GNFS.ZS` | Economy | `importations`, `imports`, `importations de biens et services`, `imports of goods and services` |
| `inflation` | `FP.CPI.TOTL.ZG` | Economy | `inflation`, `inflation CPI`, `consumer prices`, `prix à la consommation`, `prix a la consommation`, `indice des prix à la consommation`, `indice des prix a la consommation` |
| `population` | `SP.POP.TOTL` | Economy | `population`, `habitants`, `population totale`, `total population`, `nombre d'habitants` |
| `unemployment` | `SL.UEM.TOTL.ZS` | Economy | `chômage`, `chomage`, `taux de chômage`, `taux de chomage`, `unemployment`, `unemployment rate`, `taux de chômage (% de la population active)` |
| `compulsory_education_years` | `SE.COM.DURS` | Education | `scolarité obligatoire`, `scolarite obligatoire`, `durée de la scolarité obligatoire`, `compulsory education` |
| `education_expenditure_gdp` | `SE.XPD.TOTL.GD.ZS` | Education | `dépenses d'éducation`, `depenses d'education`, `dépense d'éducation`, `depense d'education`, `education expenditure`, `dépenses publiques d'éducation`, `depenses publiques d'education` |
| `education_expenditure_per_student` | `SE.XPD.PRIM.PC.ZS` | Education | `dépenses par élève`, `depenses par eleve`, `dépenses par étudiant`, `depenses par etudiant`, `education expenditure per student` |
| `gender_parity_index` | `SE.ENR.PRSC.FM.ZS` | Education | `parité`, `parite`, `indice de parité`, `indice de parite`, `gender parity`, `gender parity index` |
| `literacy_rate` | `SE.ADT.LITR.ZS` | Education | `alphabétisation`, `alphabetisation`, `taux d'alphabétisation`, `taux d'alphabetisation`, `littératie`, `litteratie`, `literacy`, `literacy rate` |
| `lower_secondary_completion` | `SE.SEC.CMPT.LO.ZS` | Education | `achèvement du premier cycle du secondaire`, `achevement du premier cycle du secondaire`, `lower secondary completion` |
| `preprimary_enrollment` | `SE.PRE.ENRR` | Education | `préscolaire`, `prescolaire`, `pré-scolaire`, `prescolaire`, `éducation préscolaire`, `education prescolaire`, `préscolarisation`, `prescolarisation`, `preprimary enrollment`, `pre-primary enrollment` |
| `primary_completion` | `SE.PRM.CMPT.ZS` | Education | `achèvement primaire`, `achevement primaire`, `taux d'achèvement primaire`, `taux d'achevement primaire`, `primary completion` |
| `primary_enrollment` | `SE.PRM.ENRR` | Education | `scolarisation primaire`, `taux de scolarisation primaire`, `école primaire`, `ecole primaire`, `primary enrollment`, `primary enrolment` |
| `primary_enrollment_net` | `SE.PRM.NENR` | Education | `scolarisation primaire nette`, `taux net de scolarisation primaire`, `primary enrollment net`, `net primary enrollment` |
| `pupil_teacher_ratio` | `SE.PRM.ENRL.TC.ZS` | Education | `ratio élèves-enseignant`, `ratio eleves-enseignant`, `ratio eleves-enseignants`, `élèves par enseignant`, `eleves par enseignant`, `pupil teacher ratio` |
| `secondary_enrollment` | `SE.SEC.ENRR` | Education | `scolarisation secondaire`, `taux de scolarisation secondaire`, `secondary enrollment`, `secondary enrolment` |
| `secondary_progression` | `SE.SEC.PROG.ZS` | Education | `progression vers le secondaire`, `passage au secondaire`, `secondary progression` |
| `tertiary_enrollment` | `SE.TER.ENRR` | Education | `enseignement supérieur`, `enseignement superieur`, `scolarisation universitaire`, `tertiary enrollment`, `tertiary enrolment`, `university enrollment` |
| `unesco_lr_ag15t24` | `UNESCO_LR_AG15T24` | Education | `alphabétisation des jeunes UNESCO`, `alphabetisation des jeunes UNESCO`, `UNESCO youth literacy rate` |
| `unesco_ner_1` | `UNESCO_NER_1` | Education | `scolarisation primaire nette UNESCO`, `taux net de scolarisation primaire UNESCO`, `UNESCO net enrolment rate primary` |
| `youth_literacy_rate` | `SE.ADT.1524.LT.ZS` | Education | `alphabétisation des jeunes`, `alphabetisation des jeunes`, `youth literacy`, `youth literacy rate` |
| `co2_emissions_pc` | `EN.GHG.CO2.PC.CE.AR5` | Environment | `CO2`, `CO₂`, `CO2 par habitant`, `émissions de CO2 par habitant`, `emissions de co2 par habitant`, `co2 emissions per capita` |
| `co2_emissions_total` | `EN.GHG.CO2.MT.CE.AR5` | Environment | `CO2`, `CO₂`, `émissions de CO2`, `emissions de co2`, `CO2 emissions`, `CO2 total`, `émissions totales de CO2`, `emissions totales de co2` |
| `forest_area` | `AG.LND.FRST.ZS` | Environment | `forêt`, `foret`, `forêts`, `forets`, `couverture forestière`, `couverture forestiere`, `forest area`, `forest` |
| `freshwater_withdrawals` | `ER.H2O.FWTL.ZS` | Environment | `prélèvements d'eau douce`, `prelevements d'eau douce`, `eau douce`, `freshwater withdrawals` |
| `pm25_exposure` | `EN.ATM.PM25.MC.M3` | Environment | `pollution de l'air`, `pollution de l'air aux particules fines`, `PM2.5`, `PM25`, `air pollution`, `particules fines` |
| `renewable_electricity` | `EG.ELC.RNEW.ZS` | Environment | `électricité renouvelable`, `electricite renouvelable`, `renewable electricity` |
| `cpia_budget` | `IQ.CPA.FINQ.XQ` | Governance | `CPIA gestion budgétaire`, `CPIA gestion budgetaire`, `cpia budget`, `CPIA qualité de la gestion budgétaire` |
| `cpia_property_rights` | `IQ.CPA.PROP.XQ` | Governance | `CPIA droits de propriété`, `CPIA droits de propriete`, `cpia property rights` |
| `cpia_public_sector` | `IQ.CPA.PUBS.XQ` | Governance | `CPIA gestion publique`, `CPIA secteur public`, `cpia public sector` |
| `cpia_transparency` | `IQ.CPA.TRAN.XQ` | Governance | `CPIA transparence`, `cpia transparency` |
| `new_business_density` | `IC.BUS.NDNS.ZS` | Governance | `densité de nouvelles entreprises`, `densite de nouvelles entreprises`, `new business density`, `création d'entreprises`, `creation d'entreprises` |
| `tax_revenue` | `GC.TAX.TOTL.GD.ZS` | Governance | `recettes fiscales`, `impôts`, `impots`, `tax revenue`, `taxes`, `pression fiscale` |
| `child_stunting` | `SH.STA.STNT.ZS` | Health | `retard de croissance`, `stunting`, `malnutrition chronique`, `child stunting` |
| `faostat_fs` | `FAOSTAT_FS` | Health | `sous-alimentation FAO`, `sous alimentation FAO`, `prévalence de la sous-alimentation`, `FAO prevalence of undernourishment` |
| `fertility_rate` | `SP.DYN.TFRT.IN` | Health | `fécondité`, `fecondite`, `taux de fécondité`, `taux de fecondite`, `indice de fécondité`, `indice de fecondite`, `fertility rate` |
| `health_expenditure_capita` | `SH.XPD.CHEX.PC.CD` | Health | `dépenses de santé par habitant`, `depenses de sante par habitant`, `health expenditure per capita` |
| `health_expenditure_gdp` | `SH.XPD.CHEX.GD.ZS` | Health | `dépenses de santé`, `depenses de sante`, `dépense de santé`, `depense de sante`, `health expenditure`, `dépenses de santé en % du PIB`, `depenses de sante en % du pib` |
| `hiv_prevalence` | `SH.DYN.AIDS.ZS` | Health | `VIH`, `HIV`, `prévalence du VIH`, `prevalence du vih`, `hiv prevalence` |
| `hospital_beds` | `SH.MED.BEDS.ZS` | Health | `lits d'hôpitaux`, `lits d'hopitaux`, `lits d'hopitaux`, `lits hospitaliers`, `hospital beds` |
| `immunization_dpt` | `SH.IMM.IDPT` | Health | `vaccination DPT`, `vaccin DPT`, `immunisation DPT`, `dpt immunization`, `vaccination diphtérie-tétanos-coqueluche` |
| `immunization_measles` | `SH.IMM.MEAS` | Health | `rougeole`, `vaccination rougeole`, `measles`, `measles immunization` |
| `infant_mortality` | `SP.DYN.IMRT.IN` | Health | `mortalité infantile`, `mortalite infantile`, `infant mortality` |
| `life_expectancy` | `SP.DYN.LE00.IN` | Health | `espérance de vie`, `esperance de vie`, `longévité`, `longevite`, `life expectancy` |
| `maternal_mortality` | `SH.STA.MMRT` | Health | `mortalité maternelle`, `mortalite maternelle`, `maternal mortality` |
| `physicians_density` | `SH.MED.PHYS.ZS` | Health | `médecins`, `medecins`, `densité médicale`, `densite medicale`, `physicians`, `doctors` |
| `tuberculosis_incidence` | `SH.TBS.INCD` | Health | `tuberculose`, `taux de tuberculose`, `tuberculosis`, `tuberculosis incidence` |
| `under5_mortality` | `SH.DYN.MORT` | Health | `mortalité des moins de 5 ans`, `mortalite des moins de 5 ans`, `mortalité infanto-juvénile`, `mortalite infanto-juvenile`, `under-5 mortality`, `under 5 mortality`, `under-five mortality` |
| `undernourishment` | `SN.ITK.DEFC.ZS` | Health | `sous-alimentation`, `sous alimentation`, `undernutrition`, `undernourishment`, `faim` |
| `unicef_cme_mry0` | `UNICEF_CME_MRY0` | Health | `mortalité infantile UNICEF`, `mortalite infantile UNICEF`, `UNICEF infant mortality` |
| `unicef_cme_mry0t4` | `UNICEF_CME_MRY0T4` | Health | `mortalité des moins de 5 ans UNICEF`, `mortalite des moins de 5 ans UNICEF`, `mortalité infanto-juvénile UNICEF`, `UNICEF under-five mortality` |
| `unicef_nt_snt_st_mod` | `UNICEF_NT_SNT_ST_MOD` | Health | `retard de croissance UNICEF`, `malnutrition chronique UNICEF`, `UNICEF stunting prevalence` |
| `unicef_ws_ppl_w-sm` | `UNICEF_WS_PPL_W-SM` | Health | `eau potable gérée en toute sécurité UNICEF`, `eau potable geree en toute securite UNICEF`, `UNICEF safely managed drinking water` |
| `who_ghed_che_gdp_sha2011` | `WHO_GHED_CHE_GDP_SHA2011` | Health | `dépenses de santé OMS`, `depenses de sante OMS`, `WHO current health expenditure`, `health expenditure WHO` |
| `who_hiv_0000000001` | `WHO_HIV_0000000001` | Health | `personnes vivant avec le VIH`, `personnes vivant avec le vih`, `prévalence du VIH OMS`, `prevalence du vih OMS`, `WHO people living with HIV` |
| `who_malaria_est_deaths` | `WHO_MALARIA_EST_DEATHS` | Health | `décès du paludisme`, `deces du paludisme`, `morts du paludisme`, `décès paludisme`, `deces paludisme`, `WHO malaria deaths`, `malaria deaths` |
| `who_whosis_000001` | `WHO_WHOSIS_000001` | Health | `espérance de vie OMS`, `esperance de vie OMS`, `OMS espérance de vie`, `WHO life expectancy` |
| `afdb_iati_activity_starts` | `AFDB_IATI_ACTIVITY_STARTS` | Infrastructure | `activités BAD`, `activites BAD`, `projets BAD`, `AfDB activities`, `AfDB IATI activities` |
| `air_passengers` | `IS.AIR.PSGR` | Infrastructure | `trafic aérien`, `trafic aerien`, `transport aérien`, `transport aerien`, `passagers aériens`, `passagers aeriens`, `air passengers`, `air transport` |
| `basic_sanitation_access` | `SH.STA.BASS.ZS` | Infrastructure | `assainissement`, `assainissement de base`, `basic sanitation`, `sanitation`, `services d'assainissement de base` |
| `basic_water_access` | `SH.H2O.BASW.ZS` | Infrastructure | `eau`, `eau potable`, `accès à l'eau`, `acces a l'eau`, `accès à l'eau potable`, `acces a l'eau potable`, `drinking water`, `basic water`, `water access`, `basic water access` |
| `broadband_subscriptions` | `IT.NET.BBND.P2` | Infrastructure | `haut débit`, `haut debit`, `internet haut débit`, `internet haut debit`, `broadband`, `fixed broadband`, `broadband subscriptions` |
| `electricity_access` | `EG.ELC.ACCS.ZS` | Infrastructure | `électricité`, `electricite`, `accès à l'électricité`, `acces a l'electricite`, `electricity access`, `access to electricity` |
| `electricity_access_rural` | `EG.ELC.ACCS.RU.ZS` | Infrastructure | `électricité rurale`, `electricite rurale`, `accès à l'électricité en milieu rural`, `rural electricity`, `electricity access rural` |
| `electricity_access_urban` | `EG.ELC.ACCS.UR.ZS` | Infrastructure | `électricité urbaine`, `electricite urbaine`, `accès à l'électricité en milieu urbain`, `urban electricity`, `electricity access urban` |
| `electricity_consumption` | `EG.USE.ELEC.KH.PC` | Infrastructure | `consommation d'électricité`, `consommation d'electricite`, `electric power consumption`, `electricity consumption` |
| `fixed_telephone` | `IT.MLT.MAIN.P2` | Infrastructure | `téléphone fixe`, `telephone fixe`, `téléphonie fixe`, `telephonie fixe`, `fixed telephone`, `fixed telephone subscriptions` |
| `internet_users` | `IT.NET.USER.ZS` | Infrastructure | `internet`, `internet users`, `utilisateurs d'internet`, `accès à internet`, `acces a internet`, `internet users (% de la population)` |
| `itu_bbd_sub` | `ITU_BBD_SUB` | Infrastructure | `abonnements haut débit fixe UIT`, `abonnements haut debit fixe UIT`, `haut débit fixe UIT`, `haut debit fixe UIT`, `ITU fixed broadband subscriptions` |
| `itu_int_users` | `ITU_INT_USERS` | Infrastructure | `internet UIT`, `utilisateurs d'internet UIT`, `utilisateurs d'internet UIT`, `ITU internet users` |
| `mobile_subscriptions` | `IT.CEL.SETS.P2` | Infrastructure | `téléphone mobile`, `telephone mobile`, `téléphonie mobile`, `telephonie mobile`, `mobile`, `mobile cellular`, `mobile subscriptions`, `abonnements mobiles` |
| `motor_vehicles` | `IS.VEH.NVEH.P3` | Infrastructure | `véhicules`, `vehicules`, `parc automobile`, `motor vehicles` |
| `paved_roads` | `IS.ROD.PAVE.ZS` | Infrastructure | `routes bitumées`, `routes bitumees`, `routes pavées`, `routes pavees`, `paved roads` |
| `renewable_energy` | `EG.FEC.RNEW.ZS` | Infrastructure | `énergie renouvelable`, `energie renouvelable`, `énergies renouvelables`, `energies renouvelables`, `renewable energy` |
| `safe_water_access` | `SH.H2O.SMDW.ZS` | Infrastructure | `eau potable gérée en toute sécurité`, `eau potable geree en toute securite`, `safely managed water`, `safely managed drinking water`, `eau gérée en toute sécurité` |
| `employment_agriculture` | `SL.AGR.EMPL.ZS` | Labour | `emploi agricole`, `emploi dans l'agriculture`, `employment in agriculture`, `agricultural employment` |
| `employment_industry` | `SL.IND.EMPL.ZS` | Labour | `emploi industriel`, `emploi dans l'industrie`, `employment in industry`, `industrial employment` |
| `employment_ratio` | `SL.EMP.TOTL.SP.ZS` | Labour | `taux d'emploi`, `emploi`, `employment ratio`, `employment to population ratio` |
| `employment_services` | `SL.SRV.EMPL.ZS` | Labour | `emploi dans les services`, `emploi tertiaire`, `employment in services`, `services employment` |
| `labor_force_participation` | `SL.TLF.CACT.ZS` | Labour | `participation à la population active`, `participation a la population active`, `taux d'activité`, `taux d'activite`, `labor force participation`, `labour force participation`, `population active` |
| `youth_unemployment` | `SL.UEM.1524.ZS` | Labour | `chômage des jeunes`, `chomage des jeunes`, `youth unemployment` |
| `goods_exports` | `BX.GSR.GNFS.CD` | Trade | `exportations de biens`, `goods exports` |
| `goods_imports` | `BM.GSR.GNFS.CD` | Trade | `importations de biens`, `goods imports` |
| `industry_value_added` | `NV.IND.TOTL.ZS` | Trade | `valeur ajoutée industrielle`, `valeur ajoutee industrielle`, `industry value added` |
| `manufacturing_value_added` | `NV.IND.MANF.ZS` | Trade | `industrie manufacturière`, `industrie manufacturiere`, `manufacturing`, `manufacturing value added` |
| `services_value_added` | `NV.SRV.TOTL.ZS` | Trade | `valeur ajoutée des services`, `valeur ajoutee des services`, `services value added`, `services` |
| `trade_gdp` | `NE.TRD.GNFS.ZS` | Trade | `commerce`, `trade`, `part du commerce`, `trade openness`, `ouverture commerciale`, `commerce (% du PIB)` |

## Alias pays vérifiés (54)

| ISO3 | ISO2 | Nom officiel | Région | Alias FR/EN |
|---|---|---|---|---|
| `AGO` | `AO` | Angola | Central Africa | `Angola` |
| `BDI` | `BI` | Burundi | East Africa | `Burundi` |
| `BEN` | `BJ` | Benin | West Africa | `Bénin`, `Benin` |
| `BFA` | `BF` | Burkina Faso | West Africa | `Burkina Faso`, `Burkina` |
| `BWA` | `BW` | Botswana | Southern Africa | `Botswana` |
| `CAF` | `CF` | Central African Republic | Central Africa | `République centrafricaine`, `Republique centrafricaine`, `Centrafrique`, `RCA` |
| `CIV` | `CI` | Côte d'Ivoire | West Africa | `Côte d'Ivoire`, `Cote d'Ivoire`, `Côte d’Ivoire`, `Cote d’Ivoire`, `Ivory Coast` |
| `CMR` | `CM` | Cameroon | Central Africa | `Cameroun` |
| `COD` | `CD` | Congo, Dem. Rep. | Central Africa | `Congo`, `Congo-Kinshasa`, `Congo Kinshasa`, `République démocratique du Congo`, `Republique democratique du Congo`, `Democratic Republic of the Congo`, `RD Congo`, `RDC`, `DR Congo`, `DRC`, `Congo, Dem. Rep.`, `Congo Dem Rep` |
| `COG` | `CG` | Congo, Rep. | Central Africa | `Congo`, `Congo-Brazzaville`, `Congo Brazzaville`, `République du Congo`, `Republique du Congo`, `Republic of the Congo`, `Congo, Rep.`, `Congo Rep` |
| `COM` | `KM` | Comoros | East Africa | `Comores` |
| `CPV` | `CV` | Cabo Verde | West Africa | `Cap-Vert`, `Cap Vert`, `Cape Verde`, `Cabo Verde` |
| `DJI` | `DJ` | Djibouti | East Africa | `Djibouti` |
| `DZA` | `DZ` | Algeria | North Africa | `Algérie`, `Algerie` |
| `EGY` | `EG` | Egypt | North Africa | `Égypte`, `Egypte` |
| `ERI` | `ER` | Eritrea | East Africa | `Érythrée`, `Erythree` |
| `ETH` | `ET` | Ethiopia | East Africa | `Éthiopie`, `Ethiopie` |
| `GAB` | `GA` | Gabon | Central Africa | `Gabon` |
| `GHA` | `GH` | Ghana | West Africa | `Ghana` |
| `GIN` | `GN` | Guinea | West Africa | `Guinée`, `Guinee` |
| `GMB` | `GM` | Gambia | West Africa | `Gambie`, `The Gambia` |
| `GNB` | `GW` | Guinea-Bissau | West Africa | `Guinée-Bissau`, `Guinee-Bissau`, `Guinée Bissau`, `Guinee Bissau` |
| `GNQ` | `GQ` | Equatorial Guinea | Central Africa | `Guinée équatoriale`, `Guinee equatoriale`, `Guinée Equatoriale`, `Equatorial Guinea` |
| `KEN` | `KE` | Kenya | East Africa | `Kenya` |
| `LBR` | `LR` | Liberia | West Africa | `Libéria`, `Liberia` |
| `LBY` | `LY` | Libya | North Africa | `Libye` |
| `LSO` | `LS` | Lesotho | Southern Africa | `Lesotho` |
| `MAR` | `MA` | Morocco | North Africa | `Maroc` |
| `MDG` | `MG` | Madagascar | East Africa | `Madagascar` |
| `MLI` | `ML` | Mali | West Africa | `Mali` |
| `MOZ` | `MZ` | Mozambique | East Africa | `Mozambique` |
| `MRT` | `MR` | Mauritania | West Africa | `Mauritanie` |
| `MUS` | `MU` | Mauritius | East Africa | `Maurice`, `Île Maurice`, `Ile Maurice` |
| `MWI` | `MW` | Malawi | East Africa | `Malawi` |
| `NAM` | `NA` | Namibia | Southern Africa | `Namibie` |
| `NER` | `NE` | Niger | West Africa | `Niger` |
| `NGA` | `NG` | Nigeria | West Africa | `Nigeria` |
| `RWA` | `RW` | Rwanda | East Africa | `Rwanda` |
| `SDN` | `SD` | Sudan | East Africa | `Soudan` |
| `SEN` | `SN` | Senegal | West Africa | `Sénégal`, `Senegal` |
| `SLE` | `SL` | Sierra Leone | West Africa | `Sierra Leone` |
| `SOM` | `SO` | Somalia | East Africa | `Somalie` |
| `SSD` | `SS` | South Sudan | East Africa | `Soudan du Sud`, `South Sudan` |
| `STP` | `ST` | São Tomé and Príncipe | Central Africa | `Sao Tomé-et-Principe`, `São Tomé-et-Príncipe`, `Sao Tome-et-Principe`, `Sao Tome et Principe`, `Sao Tome and Principe`, `São Tomé and Príncipe`, `Sao Tome`, `São Tomé` |
| `SWZ` | `SZ` | Eswatini | Southern Africa | `Eswatini`, `Swaziland` |
| `SYC` | `SC` | Seychelles | East Africa | `Seychelles` |
| `TCD` | `TD` | Chad | Central Africa | `Tchad` |
| `TGO` | `TG` | Togo | West Africa | `Togo` |
| `TUN` | `TN` | Tunisia | North Africa | `Tunisie` |
| `TZA` | `TZ` | Tanzania | East Africa | `Tanzanie` |
| `UGA` | `UG` | Uganda | East Africa | `Ouganda` |
| `ZAF` | `ZA` | South Africa | Southern Africa | `Afrique du Sud`, `South Africa` |
| `ZMB` | `ZM` | Zambia | East Africa | `Zambie` |
| `ZWE` | `ZW` | Zimbabwe | East Africa | `Zimbabwe` |

## Alias pôles vérifiés (10)

| Pôle canonique | Alias FR/EN |
|---|---|
| `Economy` | `Economy`, `Économie`, `Economie`, `economie`, `économique`, `economique` |
| `Health` | `Health`, `Santé`, `Sante`, `sante`, `santé publique`, `sante publique` |
| `Education` | `Education`, `Éducation`, `Education`, `educatif`, `éducationnel`, `educationnel` |
| `Infrastructure` | `Infrastructure`, `Infrastructures`, `infrastructures` |
| `Agriculture` | `Agriculture`, `Agricole`, `agricole` |
| `Labour` | `Labour`, `Labor`, `Travail`, `Emploi`, `emploi`, `marche du travail`, `marché du travail` |
| `Environment` | `Environment`, `Environnement`, `Climat`, `climat` |
| `Governance` | `Governance`, `Gouvernance`, `gouvernance` |
| `Demography` | `Demography`, `Démographie`, `Demographie`, `demographie`, `Population` |
| `Trade` | `Trade`, `Commerce`, `Échanges`, `Echanges`, `echanges`, `commerce international` |

## Vérifications exécutées

- `pytest tests/test_semantic.py -q` : 13 passed.
- `pytest -q` : 241 passed, 1 skipped (skip préexistant `tests/test_orchestration.py`, Dagster absent).
- `ruff check .` : OK.
- Non-régression différentielle des 18 outils : sorties identiques entre `HEAD` (avant Phase 1) et l'implémentation actuelle sur 18 requêtes existantes (une connexion à threads=1 ; la variation flottante de `get_regional_aggregate` en parallèle DuckDB est préexistante).
