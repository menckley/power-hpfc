# power-hpfc

> **Notice détaillée** — chaque calcul, chaque paramètre et les dépendances entre les dépôts : [docs/NOTICE.md](docs/NOTICE.md)

Hourly Price Forward Curve (HPFC) du marché français de l'électricité, construite
chaque jour à partir des settlements EEX et de l'historique day-ahead ENTSO-E.

## Organisation

- `src/marketdata/` : modules de données **réutilisables** (ENTSO-E, EEX, stockage Parquet).
- `src/hpfc/` : librairie HPFC (calendrier, contraintes, forme, calibration, archive, pipeline).
- `config/FR.yaml` : paramètres du marché et du modèle.
- `tests/` : tests automatiques (`python -m pytest`).
- `app/` : application web Streamlit (pricer, historique des pricings, courbes, précision).
- `data/` : archive (settlements, options, spot, €STR, courbes, précision), alimentée par le run quotidien. Elle
  **n'est pas dans ce dépôt** : c'est un clone du dépôt privé `menckley/power-hpfc-data` (voir « Données »).

## Architecture

| Dépôt | Visibilité | Contenu |
|---|---|---|
| `power-hpfc` | public | code : données de marché, HPFC, précision, application web |
| `power-hpfc-data` | **privé** | archive `data/` écrite chaque jour par le workflow de ce dépôt |
| `pricer` | public | pricing des deals, lit l'archive par le paquet `hpfc` ; journal des pricings |
| `settlements-eex` (+ `settlements-eex-data`, privé) | public | e-mail quotidien des settlements EEX, autonome |

Les données EEX restent privées : leur rediffusion est soumise aux conditions de licence d'EEX. Le détail des
dépendances est dans la [notice](docs/NOTICE.md#1-les-trois-dépôts-et-leurs-dépendances).

## Données

- **Workflow** (`.github/workflows/daily.yml`) : récupère le code, puis le dépôt de données dans `data/` avec le
  secret `DATA_REPO_TOKEN` (jeton GitHub *fine-grained*, **Contents : Read and write** sur
  `menckley/power-hpfc-data`), construit et archive, puis pousse le commit du jour dans le dépôt de données.
- **En local** : cloner le dépôt de données dans `data/` (ignoré par git dans ce dépôt) :

  ```bash
  git clone https://github.com/menckley/power-hpfc-data.git data
  ```

- **Application en ligne** : `app/data_sync.py` télécharge l'archive du dernier commit du dépôt de données (secret
  Streamlit `DATA_REPO_TOKEN`, Contents en lecture suffit) et la retélécharge à chaque nouveau commit, vérifié toutes
  les 5 minutes.

## Commandes

La clé ENTSO-E est lue dans la variable d'environnement `ENTSOE_API_KEY`.

```bash
python -m hpfc.cli run                                   # courbe de la dernière séance EEX
python -m hpfc.cli run --date 2026-10-05                 # courbe d'une séance précise
python -m hpfc.cli backfill                              # séances encore disponibles (~45 jours)
python -m hpfc.cli list                                  # courbes archivées
python -m hpfc.cli curve --date 2026-10-05 --out c.csv   # extraction d'une courbe
python -m hpfc.cli settlements --contract Cal-27 --profile Base --out cal27.csv
python -m hpfc.cli accuracy                              # précision des courbes face au day-ahead réalisé
python -m hpfc.cli options                               # archive les settlements d'options EEX (~45 jours)
python -m hpfc.cli estr                                  # complète le journal des €STR de la BCE
```

En Python :

```python
from hpfc.archive import load_curve, load_settlements, load_spot
curve = load_curve("FR", "2026-10-05")
cal27 = load_settlements("FR", contract="Cal-27", profile="Base")
```

## Settlements d'options EEX

Chaque jour, le workflow archive aussi les settlements des **options EEX sur les futures Base France**
(`python -m hpfc.cli options`) dans `data/eex/options/market=FR/session=AAAA-MM-JJ/options.parquet` : une ligne
par (série, strike) avec le settlement du call et du put, les volumes et les open interests. L'API EEX ne garde
qu'environ 45 jours : la première exécution récupère tout ce qui est encore disponible, les suivantes complètent.

| Série | Code EEX | Maturités négociables |
|---|---|---|
| Mois | O7FM | 9 prochains mois |
| Trimestre | O7FQ | 6 prochains trimestres |
| Année | O7FY | 4 prochaines années |

- Codes et format vérifiés sur des réponses réelles le 27/10/2026 ; options sur futures Base uniquement (pas
  d'options Peak sur EEX).
- Une séance n'est archivée que si elle n'est pas plus récente que la dernière séance de futures archivée (futures
  et options sont publiés ensemble) ; une requête en échec n'écrit rien ; une séance archivée n'est pas réécrite.
- **Volumes et open interest nuls** à la date du relevé : ces settlements sont des valorisations EEX, pas des prix
  traités. Contrôles relevés sur le Cal-27 du 26/10/2026 : parité call − put = F − K exacte (sans actualisation,
  F = 121,35), calls décroissants et convexes au millième près ; volatilité implicite ≈ 31 % à la monnaie, très
  forte pente vers les bas strikes (149 % à K = 42) ; aucun strike au-dessus du future.

En Python :

```python
from hpfc.archive import load_options
cal27 = load_options("FR", name="Cal-27")             # toutes les séances archivées
```

## Journal des €STR (BCE)

Chaque jour, le workflow complète `data/ecb/estr.csv` (colonnes `date`, `estr_pct`) avec les €STR publiés par la BCE
depuis la dernière date archivée (`python -m hpfc.cli estr` ; au premier lancement, tout l'historique depuis le
02/10/2019). Les valeurs archivées ne sont jamais réécrites ; une valeur révisée par la BCE arrête la commande pour
vérification. API en panne (504…) : trois nouveaux essais, puis échec de l'étape sans bloquer le workflow ; le run
suivant rattrape les jours manquants.

Le pricer interroge d'abord l'API de la BCE ; si elle est indisponible, il prend le dernier €STR de ce journal
antérieur ou égal à la date de pricing et l'indique dans le résultat.

## Précision de la HPFC

Chaque jour, après la courbe, le workflow lance `python -m hpfc.cli accuracy` : toutes les courbes archivées
sont comparées au spot day-ahead ENTSO-E réellement fixé, pour chaque jour déjà livré et entièrement archivé.
Erreur = HPFC − day-ahead (positive : la courbe était trop haute).

| Fichier | Contenu |
|---|---|
| `data/accuracy/market=FR/daily.parquet` | une ligne par (courbe, jour livré) : horizon en jours, Base / Peak / Offpeak prévus et réalisés, MAE et RMSE horaires, corrélation du profil horaire du jour |
| `data/accuracy/market=FR/summary.csv` | par horizon (D+1, D+2-7, D+8-30, D+31-90, D+91-365, au-delà) : biais, MAE, RMSE et MAPE Base, MAE Peak et Offpeak, MAE et RMSE horaires, corrélation du profil |

- Rien n'est extrapolé : un jour incomplet d'un côté ou de l'autre n'est pas compté. Tant qu'aucun jour n'est
  livré, la commande l'indique et n'écrit rien (le workflow continue).
- Le calcul est refait en entier à chaque lancement, à partir de l'archive seule : il est reproductible.
- Lecture : sur les premiers jours, le niveau de la courbe est ancré sur les settlements EEX Day / Weekend /
  Week ; plus loin sur les mois, trimestres et années. L'erreur de niveau mesure donc d'abord l'écart entre le
  marché à terme et le day-ahead ; la forme horaire (MAE horaire, corrélation du profil) est l'apport propre de
  la HPFC.
- Les horizons longs ne se remplissent qu'avec le temps (une courbe à D+91 n'est mesurable qu'après 3 mois) :
  le nombre d'observations est affiché à côté de chaque statistique.
- Usage dans le pricer : quand l'historique sera assez long, ces erreurs remplaceront, horizon par horizon,
  l'approximation par persistance de la prime de déviation day-ahead.

Page **HPFC accuracy** de l'application :
- **vue d'un jour** : prix horaires prévus (courbe choisie : D-1, D-7…) face au day-ahead réalisé, précision du
  modèle (MAE horaire ÷ prix moyen du jour, échelle de lecture propre à la page : < 10 % very good, 10-20 % good,
  20-35 % fair, > 35 % poor), corrélation de forme, volatilité du marché (écart-type des prix horaires du jour,
  comparé à sa médiane des 30 jours précédents) ;
- tableau par horizon sur la période choisie (tout, 365, 90, 30 derniers jours), Base prévue face au réalisé à un
  horizon donné, dispersion des erreurs par horizon, export CSV.

À D+1, l'erreur de niveau est nulle par construction (le contrat EEX Day est réglé sur l'enchère day-ahead et la
courbe est calée dessus) : seule la forme horaire est mesurée.

## Application web

```bash
streamlit run app/streamlit_app.py      # en local, s'ouvre dans le navigateur
```

En ligne : Streamlit Community Cloud, dépôt `power-hpfc`, branche `main`,
fichier principal `app/streamlit_app.py` (dépendances : `app/requirements.txt`).
L'application lit `data/`, téléchargé depuis le dépôt privé de données (`app/data_sync.py`) : chaque courbe
poussée par le workflow quotidien y apparaît en moins de 5 minutes.

### Dépendances verrouillées

Les versions exactes sont figées dans `uv.lock` (source de vérité). `requirements-ci.txt` (CI et run quotidien)
et `app/requirements.txt` (Streamlit Cloud) en sont dérivés ; ne pas les éditer à la main. Après un changement
de `pyproject.toml` ou une mise à jour Dependabot :

```bash
pip install uv==0.13.9
uv lock            # ou : uv lock --upgrade pour tout mettre à jour
uv export --frozen --no-hashes --no-emit-project --extra dev --extra app -o requirements-ci.txt
uv export --frozen --no-hashes --no-emit-project --extra app -o app/requirements.txt
```

La CI vérifie que ces fichiers sont synchronisés et lance `pip-audit`.

| Page | Contenu |
|---|---|
| **Pricer** (accueil) | Pricing d'un deal avec le paquet du dépôt `pricer` (téléchargé avec le secret `PRICER_TOKEN`, rechargé moins de 5 minutes après un push qui modifie `src/` ou `config/` de `pricer`) ; archivage automatique dans le journal de `pricer` |
| **Pricing history** | Tous les pricings du journal, détail de chacun, export de tous les pricings en CSV ou Excel (journal, construction du prix, scénarios, couverture, avertissements) |
| **HPFC curves** | Extraction des courbes archivées |
| **HPFC accuracy** | Précision des courbes face au day-ahead réalisé |

Secrets de l'application (Streamlit Cloud → Settings → Secrets, jamais dans un dépôt) :

- `PRICER_TOKEN` : jeton GitHub *fine-grained* sur `menckley/pricer`, **Contents : Read and write** (téléchargement
  du code du pricer et écriture du journal des pricings) ;
- `DATA_REPO_TOKEN` : jeton GitHub *fine-grained* sur `menckley/power-hpfc-data`, **Contents : Read** (un seul jeton
  couvrant les deux dépôts convient aussi, mis dans `PRICER_TOKEN`).

En local : `.streamlit/secrets.toml` (ignoré par git), ou paquet `pricer` installé en mode éditable et `data/`
cloné.

## Règle de données

Aucune donnée n'est inventée : toute donnée manquante ou incohérente lève
`DataNotFoundError` et arrête le traitement.

## Feuille de route

La feuille de route du pricer (options, TBx, flexibilité, produits structurés…) est dans le README du dépôt `pricer`.

### Précision de la HPFC
1. **Référence naïve** à côté de la HPFC (persistance : moyenne des 30 derniers jours corrigée de la saisonnalité,
   et « même jour la semaine dernière ») et **score de compétence** = 1 − erreur HPFC ÷ erreur naïve : dit si la
   courbe apporte quelque chose, pas seulement de combien elle se trompe.
2. Erreur de forme **par heure de la journée** et **par saison** (où le profil se trompe : creux solaire, pointe du
   soir, week-ends, fériés).
3. Erreur de niveau par **horizon en mois** (Peak, Offpeak), au format attendu par la prime de déviation du pricer.
4. Rapport hebdomadaire (résumé de la semaine écrite dans `data/accuracy/`) et alerte si l'erreur dérive.
5. Comparaison au **quart d'heure** depuis le 01/10/2025.

### Modèle HPFC
6. Forme : tendance de la **cannibalisation solaire** (creux de midi qui se creuse d'année en année), ponts et
   fériés, heures à prix négatifs.
7. Météo gratuite (Open-Meteo) pour la forme des premiers jours (température, ensoleillement, vent).
8. Lissage de la calibration (contrainte de régularité entre mois) et courbe au **pas de 15 minutes**.
9. **Autres marchés** (Allemagne, Belgique, Espagne…) : nouveau `config/<marché>.yaml`, mêmes modules.

### Données et exploitation
10. **Alerte en cas d'échec du workflow** (notification GitHub ou e-mail) et contrôle qualité quotidien (séance
    complète, spot complet, écarts aux settlements).
11. Fusion avec `settlements-eex` (settlements et GO) dans l'application, puis une seule plateforme.
12. **Taille de l'archive** : environ 0,8 Mo par courbe, soit 200 à 300 Mo par an ; la taille conseillée d'un dépôt
    GitHub (de l'ordre de 1 Go, à vérifier) serait atteinte en 3 à 4 ans. À prévoir : ne garder en entier que les
    courbes récentes (les plus anciennes réduites aux jours déjà livrés, seuls utiles à la précision) ou un
    stockage externe.

## Reprise après une pause

- `git pull --rebase` dans `data/` : le workflow pousse un commit chaque jour dans le dépôt de données.
- Onglet **Actions** du dépôt : vérifier que les runs quotidiens sont verts (courbe et précision).
- Vérifier que les secrets n'ont pas expiré : `ENTSOE_API_KEY` et `DATA_REPO_TOKEN` (secrets GitHub du dépôt),
  `PRICER_TOKEN` et `DATA_REPO_TOKEN` (secrets Streamlit).
- Page **HPFC accuracy** : l'historique s'est allongé pendant la pause, regarder les horizons D+91 et au-delà.

## Exploitation

### Contrôle de fraîcheur

Le workflow « Fraîcheur de l'archive » échoue si la collecte quotidienne n'a pas réussi depuis 36 h, ou si le dépôt
de données n'a reçu aucun commit depuis 6 jours. Un jour sans nouvelle séance EEX (dimanche, lundi, férié), un run
réussi ne produit aucun commit : c'est normal.

### Reprise après l'échec du run quotidien

1. Onglet **Actions** → run en échec → lire l'étape fautive (tableau des étapes dans la
   [notice](docs/NOTICE.md#2-le-run-quotidien-github-actions)). Les étapes €STR, options et précision sont
   rattrapées d'elles-mêmes au run suivant.
2. Après correction (clé expirée, API en panne…), relancer à la main : **Actions → workflow quotidien → Run workflow**.
3. Si plusieurs séances manquent, les rattraper depuis un clone local avec `data/` à jour
   (`git -C data pull --rebase`, `ENTSOE_API_KEY` exportée) :

   ```bash
   python -m hpfc.cli backfill                       # séances EEX encore disponibles et non archivées
   python -m hpfc.cli options && python -m hpfc.cli accuracy
   git -C data add -A && git -C data commit -m "Rattrapage HPFC" && git -C data push
   ```

   **Limite** : EEX ne garde qu'environ 45 jours de settlements. Une séance plus ancienne ne peut plus être
   reconstruite : au-delà, le trou est définitif. Ne pas laisser un échec dépasser ce délai.

### Rotation des secrets

| Secret | Où | Droits | Rotation |
|---|---|---|---|
| `ENTSOE_API_KEY` | GitHub : Settings → Secrets and variables → Actions | clé de l'API ENTSO-E | générer une nouvelle clé sur la plateforme ENTSO-E, remplacer le secret, relancer le workflow |
| `DATA_REPO_TOKEN` (workflow) | GitHub : Settings → Secrets and variables → Actions | *fine-grained*, **Contents : Read and write** sur `menckley/power-hpfc-data` | créer un nouveau jeton (GitHub → Settings → Developer settings), remplacer le secret, révoquer l'ancien |
| `DATA_REPO_TOKEN` (app) | Streamlit Cloud : Settings → Secrets | *fine-grained*, **Contents : Read** sur `menckley/power-hpfc-data` | idem ; secret distinct de celui du workflow, à remplacer séparément |
| `PRICER_TOKEN` | Streamlit Cloud : Settings → Secrets | *fine-grained*, **Contents : Read and write** sur `menckley/pricer` | idem |

Un jeton *fine-grained* expire à la date choisie à sa création : la noter et renouveler avant. Un jeton expiré
fait échouer l'étape 0 du workflow (récupération de `data/`) ou, côté application, le téléchargement des données.
Ne jamais écrire un secret dans un dépôt, une issue ou un log.

### Installation locale de l'application

```bash
git clone https://github.com/menckley/power-hpfc-data.git data   # nécessite un accès au dépôt privé
pip install -e ".[app]"
streamlit run app/streamlit_app.py
```

La page Pricer a besoin du paquet `pricer` (installé en mode éditable) ou de `PRICER_TOKEN` dans
`.streamlit/secrets.toml` (ignoré par git). Les autres pages ne lisent que `data/`.

### Contribuer

Voir [CONTRIBUTING.md](CONTRIBUTING.md) (tests, ruff, CI).

## Licence

Code sous licence [MIT](LICENSE). Les données de marché ne sont pas incluses (dépôt privé).
