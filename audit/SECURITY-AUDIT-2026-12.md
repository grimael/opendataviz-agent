# Audit de sécurité global — OpenDataViz

**Date :** 9 décembre 2026
**Périmètre :** API FastAPI (`api/`), entrepôt DuckDB en lecture seule, agent LLM, exports, pipeline d’ingestion, dashboard Astro (`dashboard/`), en-têtes de sécurité, conteneur Docker, CI/CD, dépendances.
**Méthode :** revue de code statique, cartographie des surfaces d’attaque, analyse des dépendances (`npm audit`, revue des avis GHSA), tests unitaires des contrôles ajoutés, tests d’intégration locaux (TestClient) sur les en-têtes, la limite de corps, le garde d’origine et le rate limiting.
**Hors périmètre :** sécurité interne de Render/Cloudflare, de la Banque mondiale, de Groq/Gemini, et tests de charge distribués réels.

---

## 1. Synthèse exécutive

L’application est une API **publique en lecture seule** avec trois surfaces coûteuses : l’assistant LLM (`POST /agent/chat`), le copilote (`POST /v1/copilot/ask`) et les exports (`GET /export/*`). Le risque principal n’est donc pas l’exfiltration de données (tout est public) mais la **mise à disposition de ressources payantes et de calcul** : épuisement du quota LLM, saturation DuckDB/pandas, et déni de service par rate limiting mal ciblé.

Trois problèmes étaient **critiques ou élevés** :

1. **Dépendances front vulnérables** : Astro 5.18.2 cumulait des avis critiques (XSS, SSRF, RCE d’optimisation d’image) et `devalue`/`esbuild` des avis élevés. Corrigé par la montée en **Astro 7.4.14** ; `npm audit` renvoie désormais **0 vulnérabilité**.
2. **Rate limiting inopérant derrière le proxy** : `get_remote_address` voyait l’IP du proxy, donc tous les visiteurs partageaient un seul compteur (un attaquant pouvait bloquer tout le monde), ou l’en-tête `X-Forwarded-For` permettait de contourner la limite. Corrigé par une identité de quota consciente du proxy (entrée la plus à droite) et par le refus de créer un compteur neuf avec une clé invalide.
3. **Absence de plafond global et d’authentification optionnelle** : les routes de lecture (`/data`, `/indicators`, `/countries`, `/projections`, `/v1/*`, `/health`) n’étaient pas limitées et chaque requête ouvrait une connexion DuckDB ; aucun mécanisme de clé n’existait pour distinguer un client légitime d’un script. Corrigé par un quota global, des quotas par route, et un mode `API_KEYS` / `REQUIRE_API_KEY`.

Aucune injection SQL, aucun secret versionné et aucune XSS exploitable n’ont été trouvés dans le code applicatif. Les contrôles existants (requêtes paramétrées, échappement du rendu de l’assistant, CORS explicite, DuckDB en lecture seule) ont été conservés.

---

## 2. Tableau des constats

| ID | Sévérité | Constat | Preuve | Correctif |
|---|---|---|---|---|
| **C-01** | **Critique** | Astro 5.18.2 vulnérable : XSS (define:vars, props étalées, slots, View Transitions), SSRF via Host, RCE d’optimisation AVIF ; `devalue` (CPU/mémoire), `esbuild` (lecture de fichiers en dev) | `npm audit` : 13 avis, dont 1 critique `astro <= 7.4.6` | **Astro 7.4.14**, `npm audit` = 0 vulnérabilité ; build 66 pages et `astro check` OK |
| **H-01** | **Élevée** | Rate limiting keyé sur l’IP du proxy : un seul compteur global, ou contournement via `X-Forwarded-For` | `api/limiter.py` `get_remote_address` | Identité proxy-aware (`XFF` droite), en-têtes non fiables rejetés, clé invalide → compteur IP |
| **H-02** | **Élevée** | Routes de lecture sans aucun plafond : chaque requête scanne DuckDB ; un script peut saturer le CPU | `api/routes/*.py`, aucun `@limiter.limit` | Quota global `120/minute` via `GlobalRateLimitMiddleware`, quotas dédiés par route |
| **H-03** | **Élevée** | `/agent/chat` : coût LLM sans plafond de génération, 10 req/min, aucune restriction d’origine | `api/routes/agent.py` | `6/min · 40/h`, `max_tokens=700`, garde d’origine navigateur, clé API pour les scripts |
| **H-04** | **Élevée** | Aucune authentification possible : impossible de révoquer un client abusif ou d’exiger une clé sur un déploiement privé | absence de scheme, OpenAPI déclarait un `bearerAuth` inutilisé | `API_KEYS`, `REQUIRE_API_KEY`, `X-API-Key`/Bearer, comparaison à temps constant, quotas par clé |
| **M-01** | **Moyenne** | Site statique sans CSP ni HSTS ; `X-Frame-Options: SAMEORIGIN` | `dashboard/public/_headers` | CSP, HSTS, `frame-ancestors 'none'`, CORP, Permissions-Policy |
| **M-02** | **Moyenne** | Conteneur API root, sans `--proxy-headers`, sans healthcheck | `api/Dockerfile` | utilisateur `app`, `--proxy-headers`, `HEALTHCHECK`, `--limit-concurrency` |
| **M-03** | **Moyenne** | `/health` divulguait fournisseur et modèle LLM à tout venant | `api/routes/health.py` | divulgation conditionnée à une clé valide, champs `null` sinon |
| **M-04** | **Moyenne** | Exports CSV/XLSX : injection de formules si une source amont produit `=`, `+`, `-`, `@` | `api/routes/export.py` | neutralisation par apostrophe, testée |
| **M-05** | **Moyenne** | Aucun audit de dépendances en CI, pas de Dependabot | `.github/workflows/ci.yml` | job `security` (`pip-audit`, `npm audit`), `dependabot.yml` |
| **B-01** | **Basse** | Dépendances Python en `>=` sans lockfile → dérive supply-chain | `requirements.txt` | Dependabot + `pip-audit` ; lockfile recommandé |
| **B-02** | **Basse** | Harnais QA `public/__qa.html` servi en production | `dashboard/public/__qa.html` | `X-Robots-Tag: noindex`, `Cache-Control: no-store` ; recommandation de le sortir de `public/` |
| **B-03** | **Basse** | Paramètres de liste non bornés (`?country=` répété) | `api/routes/data.py`, `projections.py` | plafond 54 pays, `year_from <= year_to`, longueurs de chemin |
| **B-04** | **Basse** | Messages d’erreur réfléchissant l’entrée (`Unknown indicator`) | `api/utils.py` | contenu JSON, pas de HTML ; longueur limitée ; à garder générique si de nouveaux champs sensibles apparaissent |

---

## 3. Détail des failles critiques et élevées

### C-01 — Chaîne de dépendances front compromise

`npm audit --omit=dev` signalait 13 avis sur `astro 5.18.2`, dont :
- XSS via `define:vars` (analyse incomplète des `</script>`), props étalées, noms de slots, directives `transition:*` ;
- SSRF via Host dans les pages d’erreur pré-rendues ;
- RCE via l’optimisation d’images AVIF ;
- contournement d’autorisation sur `base` ;
- `devalue` : allocation quadratique / amplification CPU ;
- `esbuild` : lecture de fichier arbitraire en serveur de développement Windows.

**Exploitabilité dans ce projet :** limitée mais non nulle. Le site est statique, sans contenu utilisateur, sans MDX, sans Server Islands, et les images distantes ne sont pas optimisées. Les XSS nécessitent des props/slots contrôlés à la compilation. En revanche, `npm install` et le serveur de dev exposent la chaîne d’outils, et une dépendance transitive compromise reste un vecteur direct.

**Correctif :** montée en `astro@7.4.14` (dernière version corrigée), build identique (66 pages), `astro check` 0 erreur. `npm audit` : **0 vulnérabilité**. C’est un changement de majeure imposé par la sécurité : Astro 5 n’a reçu aucun correctif rétroactif.

### H-01 — Rate limiting contournable / global

`slowapi.util.get_remote_address` lit `request.client.host`. Derrière Render, cette valeur est l’IP du proxy : tous les utilisateurs partagent le même compteur, donc un client peut épuiser le quota de tous. À l’inverse, `X-Forwarded-For` est une chaîne où le client peut injecter des adresses à gauche ; utiliser l’entrée de gauche permet de régénérer un compteur à volonté.

**Correctif (`api/security.py`) :**
- lecture de l’entrée **la plus à droite** de `X-Forwarded-For` (celle ajoutée par le proxy de confiance) ;
- validation par `ipaddress.ip_address` (rejet des charges arbitraires) ;
- `TRUST_PROXY_HEADERS=0` pour les déploiements exposés directement ;
- clé API valide → compteur `key:<sha256>` ; clé absente **ou invalide** → compteur IP. Une clé invalide ne crée jamais un compteur neuf.

### H-02 — Absence de quota global

Chaque route ouvrait une connexion DuckDB en lecture seule et pouvait scanner `fact_indicators`. Sans limite, un script pouvait saturer le CPU et la mémoire (surtout `/export/bundle` en XLSX/Parquet).

**Correctif :**
- `GlobalRateLimitMiddleware` + `RATE_LIMIT_DEFAULT=120/minute` sur toutes les routes ;
- quotas dédiés : agent `6/min · 40/h`, copilote `20/min`, export unitaire `20/min`, export groupé `6/min · 40/h` ;
- `Retry-After` et `429` JSON sur chaque réponse ;
- compteurs Redis optionnels (`RATE_LIMIT_STORAGE_URI`) pour éviter la multiplication des quotas par worker.

> **Régression détectée pendant la vérification finale.** Le `SlowAPIMiddleware`
> fourni par `slowapi` résout la limite globale à partir de la fonction de route.
> Avec FastAPI 0.141, les routeurs inclus sont encapsulés dans des
> `_IncludedRouter` que slowapi ne sait pas parcourir : le quota global était
> donc **silencieusement ignoré** sur toutes les routes issues de `include_router`,
> c’est-à-dire l’API réelle. Le middleware a été remplacé par
> `GlobalRateLimitMiddleware`, qui appelle directement le limiteur avec un
> gestionnaire sentinelle (bucket global unique) sans empêcher les décorateurs
> d’appliquer leurs quotas spécifiques. Vérifié : `RATE_LIMIT_DEFAULT=3/minute`
> → `200, 200, 200, 429, 429` avec `Retry-After` et en-têtes `X-RateLimit-*`.

### H-03 — Déni de service par coût LLM

`/agent/chat` acceptait 10 requêtes/minute et n’imposait ni `max_tokens` ni restriction d’origine. Un script pouvait brûler le quota Groq/Gemini en quelques minutes, avec des prompts de 2 000 caractères et 4 tours d’outils.

**Correctif :**
- `6/minute` + `40/heure` par identité ;
- `max_tokens=700` (le prompt système demande déjà des réponses courtes) ;
- garde `require_site_origin` : les navigateurs provenant de `ALLOWED_ORIGINS` (ou de l’origine de l’API pour Swagger) passent ; les scripts doivent présenter une clé valide ; désactivable via `AGENT_SITE_ONLY=0` ;
- corps de requête plafonné à 64 Kio (`MAX_REQUEST_BODY_BYTES`) avant lecture ;
- timeout et `max_retries=1` déjà présents sur le client OpenAI.

> Ce garde d’origine est une **barrière anti-abus**, pas une authentification : un client non-navigateur peut falsifier `Origin`. La véritable barrière pour les scripts est la clé API. Un site public ne peut pas garder un secret dans son bundle JavaScript.

### H-04 — Aucune identité client / révocation

L’OpenAPI déclarait un `bearerAuth` jamais implémenté. Impossible de révoquer un client, de distinguer un partenaire, ou d’exiger une clé sur un déploiement privé.

**Correctif :**
- `API_KEYS` (liste séparée par virgules, clés ≥ 16 caractères) ;
- `X-API-Key` ou `Authorization: Bearer` ;
- comparaison `hmac.compare_digest` ;
- `REQUIRE_API_KEY=1` pour un déploiement privé (toutes les routes API, hors docs/racine) ;
- quotas isolés par clé ;
- OpenAPI : `apiKeyAuth` + `bearerAuth`, sécurité optionnelle, réponses `401/403`, extensions `x-rate-limit`.

---

## 4. Correctifs transverses

### En-têtes et transport

**API** (`api/main.py`) : `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `COOP`, `CORP`, `HSTS`, CSP stricte pour les réponses JSON, CSP compatible Swagger pour `/docs` et `/redoc`. `X-Request-ID` sur chaque réponse. `Cache-Control: no-store` sur l’agent et le copilote.

**Dashboard** (`dashboard/public/_headers`) : CSP complète (`default-src 'self'`, `script-src 'self' 'unsafe-inline'`, `connect-src` limité à l’API, `frame-ancestors 'none'`, `object-src 'none'`, `upgrade-insecure-requests`), HSTS, `X-Frame-Options: DENY`, CORP, Permissions-Policy étendue.

`'unsafe-inline'` reste nécessaire pour les scripts/styles inline générés par Astro. Prochaine étape recommandée : hashes/nonces de build pour le retirer.

### CORS

Liste blanche explicite (`ALLOWED_ORIGINS`), `*` refusé sauf `ALLOW_WILDCARD_CORS=1`, `allow_credentials=False` (aucune cookie), méthodes `GET/POST/OPTIONS`, en-têtes et en-têtes exposés limités, `max_age=600`.

### Conteneur

`api/Dockerfile` : utilisateur non privilégié `app`, `COPY --chown`, `HEALTHCHECK`, `--proxy-headers --forwarded-allow-ips=*`, `--no-server-header`, `--limit-concurrency 200`. Le build continue d’exécuter `pipeline.main all` avant de passer en non-root.

### Front — surface dynamique

Revue de tous les `innerHTML` : l’assistant échappe systématiquement (`escapeHtml`) avant de réintroduire un sous-ensemble Markdown ; les URLs de citation sont validées en `http(s)` ; les autres appels interpolent des données de build ou de l’entrepôt. Aucun `eval`, `Function`, `document.write` ni `dangerouslySetInnerHTML`. Le constructeur de requêtes de la page API & Data n’affiche plus de faux jeton : la clé est saisie par l’utilisateur, stockée dans `sessionStorage`, jamais générée ni affichée en clair.

### CI/CD et supply-chain

- Job `security` : `pip-audit -r requirements.txt` + `npm audit --omit=dev --audit-level=high`.
- Dependabot : pip, npm, GitHub Actions, groupes minor/patch hebdomadaires.
- Aucun secret trouvé dans l’arbre de travail ni dans l’historique Git (`git log -G` sur les motifs Groq/Gemini/OpenAI/AWS) ; `.env` est ignoré, `.env.example` est vide.

---

## 5. Ce qui était déjà solide (vérifié)

- **Injection SQL** : toutes les requêtes API et outils de l’agent sont paramétrées ; les seules concaténations sont des squelettes de `?` pour `IN (...)`. `ORDER BY` provient d’un booléen validé, `LIMIT` d’un `min()`. Aucune valeur de requête n’est interpolée.
- **DuckDB** : connexion par requête, `read_only=True`, fermée immédiatement ; pas de collision avec l’ETL.
- **XSS côté assistant** : échappement préalable, Markdown restreint, protocole des liens validé.
- **Secrets** : aucun `.env` suivi, aucune clé dans l’historique.
- **Exports** : formats et périmètres contraints par `pattern=...` avant tout usage de pandas.
- **Entrées LLM** : message ≤ 2 000 caractères, historique ≤ 12 messages, 4 tours d’outils maximum.
- **Sonde de qualité** : la base est ouverte en lecture seule, les erreurs internes ne sont plus réinjectées dans les réponses.

---

## 6. Risques résiduels et limites honnêtes

1. **Le rate limiting ne remplace pas un anti-DDoS.** Un botnet avec des milliers d’IP réelles peut encore saturer une instance Render gratuite. Pour une exposition publique sérieuse : Cloudflare/WAF, règles de débit par ASN, protection de la facturation LLM (plafond fournisseur), file d’attente.
2. **Compteurs en mémoire par défaut.** Sur plusieurs workers/instances, les quotas sont multipliés. Configurer `RATE_LIMIT_STORAGE_URI=redis://...`.
3. **Garde d’origine non cryptographique.** `Origin` est falsifiable hors navigateur ; la clé API est la vraie barrière pour les scripts.
4. **Clé dans le navigateur si `REQUIRE_API_KEY=1`.** Le dashboard public ne peut pas garder un secret. Dans ce mode, il faut soit une clé publique dédiée et révocable, soit un proxy serveur (BFF) qui détient la clé. Ne jamais embarquer une clé de production à quota élevé.
5. **Pas de scopes par clé.** Une clé donne accès à toutes les routes (sous réserve du mode global). Pour des partenaires, ajouter des scopes (`read`, `export`, `agent`) et un journal d’audit.
6. **Pas de journal d’audit applicatif.** Les logs Render capturent les erreurs, pas les identités de quota ni les accès. Recommandation : log structuré `request_id`, route, statut, identité hashée, latence.
7. **CSP du dashboard avec `'unsafe-inline'`.** Réduit la portée mais n’élimine pas une XSS par contenu injecté dans un script inline. Les données sont statiques et échappées ; une passe nonces/hashes est recommandée.
8. **Swagger UI de l’API** charge ses assets depuis jsDelivr (CDN) ; la CSP l’autorise explicitement. La console du site (`/api-docs/`) utilise `swagger-ui-dist` local et n’a pas cette dépendance.
9. **`public/__qa.html` reste servi.** Non indexé, non caché, mais reste un iframe same-origin. Le sortir de `public/` avant une mise en production publique.
10. **Dépendances Python non verrouillées.** `pip-audit` et Dependabot alertent, mais un lockfile (`uv lock` / `pip-tools`) reste la vraie garantie de reproductibilité.
11. **API Render indisponible** au moment de l’audit : les tests dynamiques ont été faits localement avec `TestClient` et un faux entrepôt absent (503 attendu). « Try it out » devra être revalidé après redéploiement.

---

## 7. Checklist de déploiement sécurisé

```bash
# 1. Secrets et origines
ALLOWED_ORIGINS=https://opendataviz-dashboard.onrender.com
API_KEYS=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
REQUIRE_API_KEY=0            # 0 pour le site public, 1 pour un déploiement privé
AGENT_SITE_ONLY=1
TRUST_PROXY_HEADERS=1        # 0 si l'API est joignable directement
RATE_LIMIT_STORAGE_URI=redis://...   # dès qu'il y a plus d'un worker
ALLOWED_HOSTS=opendataviz-api.onrender.com

# 2. Vérifications
npm --prefix dashboard audit --omit=dev --audit-level=high
pip-audit -r requirements.txt
curl -sI https://opendataviz-api.onrender.com/health | findstr /i "strict-transport content-security x-frame"
curl -s -o NUL -w "%{http_code}" -X POST https://opendataviz-api.onrender.com/agent/chat -H "Content-Type: application/json" -d "{\"message\":\"test\"}"
```

Attendu sans `Origin` ni clé : **403**. Avec l’en-tête `Origin` du dashboard : **200/503** selon l’état de l’entrepôt. Sans clé en mode `REQUIRE_API_KEY=1` : **401**.

---

## 8. Vérifications exécutées

| Contrôle | Résultat |
|---|---|
| `py -3 -m pytest tests -q` (suite complète) | **169 passed, 1 skipped** |
| `py -3 -m pytest tests/test_security.py -q` | **13 passed** |
| `py -3 -m ruff check api tests` | **All checks passed** |
| `py_compile` sur les modules API modifiés | **OK** |
| TestClient : en-têtes, 403 sans origine, 413 corps > 64 Kio | **OK** |
| TestClient : quota global de test 3/min sur une route issue d'un routeur → 200×3 puis 429 + `Retry-After` | **OK** |
| TestClient : en-têtes `X-RateLimit-*` sur les routes décorées (agent, copilote, exports) | **OK** |
| `npx astro check` (Astro 7.4.14) | **0 erreur, 0 avertissement, 10 hints** |
| `npm run build` | **66 pages**, build complet |
| `npm audit --omit=dev --audit-level=high` | **0 vulnérabilité** |
| `git grep` secrets + `git log -G` fournisseurs LLM/clés cloud | **aucun secret** |
