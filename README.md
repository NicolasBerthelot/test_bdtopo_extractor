# bdtopo-extract

Extraction à la demande de couches BD Topo® (IGN) par territoire, **sans téléchargement préalable de la base complète**.

S'appuie sur la diffusion cloud-native de l'IGN (FlatGeobuf) sur `telecharger.geoplateforme.fr` : chaque couche BD Topo est lue en flux HTTP avec filtrage spatial par index intégré (`pyogrio` + GDAL `/vsicurl/`), donc seule la zone demandée transite sur le réseau.

## Installation

```powershell
cd C:\Claude\bdtopo-extract
py -3.12 -m venv .venv   # ou le chemin complet vers python.exe si l'alias Windows Store interfère
.\.venv\Scripts\python.exe -m pip install -e .
```

> Note Windows : si `python`/`py` renvoie vers le Microsoft Store, utilise le chemin complet, ex.
> `& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" -m venv .venv`

## Usage

```powershell
# Lister les couches disponibles (édition courante détectée automatiquement)
.\.venv\Scripts\bdtopo-extract.exe list-layers

# Chercher un territoire
.\.venv\Scripts\bdtopo-extract.exe list-territoires --type departement --q Gironde
.\.venv\Scripts\bdtopo-extract.exe list-territoires --type commune --q Bordeaux

# Extraire des couches sur un département, reprojeté en Lambert-93
.\.venv\Scripts\bdtopo-extract.exe extract `
    --layers batiment,troncon_de_route,cimetiere `
    --territoire departement:33 `
    --crs EPSG:2154 `
    --output .\export\

# Extraire sur une commune (code INSEE ou nom exact)
.\.venv\Scripts\bdtopo-extract.exe extract --layers batiment --territoire commune:24172 --output .\export\

# Extraire sur une bbox (WGS84 : xmin,ymin,xmax,ymax)
.\.venv\Scripts\bdtopo-extract.exe extract --layers all --territoire "bbox:-0.6,44.8,-0.5,44.9" --output .\export\

# France entière (attention : volume important selon les couches choisies)
.\.venv\Scripts\bdtopo-extract.exe extract --layers aerodrome --territoire france --output .\export\
```

`--territoire` accepte : `france`, `region:<code|nom>`, `departement:<code|nom>`, `commune:<code_insee|nom>`, `bbox:xmin,ymin,xmax,ymax`.

`--format` : `gpkg` (défaut, un seul fichier multi-couches), `shp`, `geojson`.

## Interface graphique

```powershell
.\.venv\Scripts\streamlit.exe run .\src\bdtopo_extract\app.py
```

L'interface reprend le parcours du prototype IGN « BD France » ([page Accès aux données](https://ignf.github.io/prototype_BDFrance/#Carte-Acces)), en le rendant fonctionnel :

1. **Choisir la zone** : carte cliquable (régions, puis départements, puis communes selon le zoom ; recliquer retire), outil rectangle, recherche tolérante aux fautes de frappe, « Sélectionner toute la France », puis « Valider la sélection ».
2. **Choisir les données** : thèmes en accordéons (pictogramme, compteur de classes cochées), recherche de classe, « Sélectionner tout le thème », et pour chaque classe cochée « Affiner avec des filtres » (min/max sur les champs numériques, pastilles sur les champs à modalités). Un panier récapitule les classes retenues et leurs filtres.
3. **Format du fichier** : GeoPackage, Shapefile ou GeoJSON, et système de coordonnées.
4. **Récapitulatif** : ce qui manque éventuellement, progression de l'extraction, téléchargement, puis un **aperçu cartographique** du résultat (voir plafonnement dans `Fonctionnement`).

## Fonctionnement

- **`catalog.py`** : scrape la page de diffusion IGN pour découvrir l'édition en cours et l'URL FlatGeobuf de chaque couche. Résultat mis en cache dans `.cache/` et invalidé automatiquement au changement d'édition trimestrielle.
- **`territoire.py`** : résout région/département/commune via les couches Admin Express COG. L'interface utilise `resolve_code()` : la zone retenue sur la carte est lue directement dans la couche Admin Express distante (index spatial FlatGeobuf interrogé avec l'emprise tirée des contours embarqués, puis filtre sur le code INSEE), en 1 à 5 s et sans rien télécharger en entier. La CLI (recherche par nom) passe encore par `search()`/`resolve()` décrits ci-dessous. Les couches admin sont téléchargées intégralement une fois par édition et mises en cache **sur disque** (`.cache/admin_*.gpkg`, ~480 Mo pour les communes) — mais **jamais chargées en entier en mémoire** : `search()` s'appuie sur un index léger (code INSEE + nom, sans géométrie) et `resolve()` ne lit que la ligne demandée depuis le cache disque (`pyogrio.read_dataframe(..., where=...)`). Avant ce découpage, tout le GeoDataFrame communes restait en mémoire pour la durée de vie du process, ce qui dépassait la limite RAM (~1 Go) de Streamlit Community Cloud.
- **`extract.py`** : pour chaque couche BD Topo demandée, lecture en flux puis découpage exact (`geopandas.clip`) sur la géométrie du territoire. Deux chemins de lecture :
  - Sans filtre attributaire (cas courant) : FlatGeobuf via `pyogrio.read_dataframe(..., bbox=...)`, index spatial intégré.
  - Avec filtre attributaire (cf. `fields.py`) : GeoParquet via DuckDB (`read_parquet` + `spatial`/`httpfs`), qui exploite les statistiques par bloc de lignes (min/max, y compris sur les attributs, pas seulement la colonne bbox de couverture) pour sauter les blocs ne pouvant pas correspondre. **Les valeurs du filtre doivent être injectées en littéraux SQL, pas en paramètres liés (`?`)** : les paramètres liés désactivent cet élagage côté DuckDB (~15x plus lent), constaté empiriquement. Gain mesuré sur un département entier + filtre rare : ~50s contre 5+ minutes avec l'ancienne approche (FlatGeobuf + filtre en mémoire après coup). La structure des fichiers est lue dans leurs métadonnées GeoParquet (clé `geo`) plutôt que supposée, car elle a changé d'une édition à l'autre : en mars 2026, géométrie `geometrie` en GeoArrow natif (structs imbriqués) et bbox `geometrie_bbox` ; en septembre 2026, géométrie `geom` en WKB et bbox `bbox`. Les deux encodages sont gérés ; un fichier sans colonne bbox de couverture repasse par FlatGeobuf.
- **`fields.py`** : métadonnées des attributs filtrables par couche (nom, type, valeurs possibles), scrapées sur bdtopoexplorer.ign.fr et croisées avec le schéma réel (`pyogrio.read_info`). Même principe d'instantané embarqué que `docs.py`. Dans l'UI, chaque couche cochée avec des champs filtrables propose un panneau "⚙ Filtres" (seuil min/max sur les champs quantitatifs, cases à cocher sur les champs à modalités).
- **`zone_picker/`** : composant Streamlit bidirectionnel (HTML/JS statiques avec Leaflet, sans étape de build) pour l'étape « Choisir la zone ». Il affiche des contours **simplifiés** (régions et départements chargés d'emblée, communes chargées par département à la demande quand on zoome) générés par `scripts/build_zone_data.py` à partir des couches Admin Express COG. Ce script est à relancer à chaque nouvelle édition. `shapely.coverage_simplify` garde les frontières partagées identiques (pas de trous entre communes voisines), et les coordonnées sont stockées en entiers delta-encodés (~10 Mo au total, ~170 Ko max par département). Ces contours ne servent qu'à l'affichage et au clic : à l'extraction, chaque zone retenue est résolue par son code INSEE avec sa géométrie exacte (`territoire.resolve`).
- **`themes.py`** : regroupement des classes en 7 thèmes et pictogrammes, repris du prototype BD France ; une classe absente de ce regroupement (nouvelle édition) tombe dans « Autres classes ».
- **Aperçu cartographique post-extraction** (`app.py::_build_preview` + `map_ui.py::render_extraction_preview`) : juste avant le téléchargement, un échantillon du résultat est affiché sur une carte (une couleur par couche, légende avec bascule d'affichage par couche). Volontairement **plafonné** (300 entités max par couche, 3000 au total, géométries simplifiées, toujours reprojetées en WGS84 pour l'affichage quel que soit le CRS de sortie choisi) et construit à partir d'un échantillon, pas du résultat complet — un gros territoire peut compter des centaines de milliers d'entités, bien trop pour un rendu navigateur raisonnable, et on veut éviter de reproduire en session_state le dépassement de mémoire déjà rencontré (cf. `territoire.py` ci-dessus). Le fichier téléchargé, lui, contient toujours l'intégralité des entités : seul l'aperçu est échantillonné.

## Charte visuelle DSFR

`dsfr_theme.py` habille l'interface avec la charte du Système de Design de l'État (police Marianne, bleu France `#000091`, formes de composants) via `.streamlit/config.toml` (thème natif Streamlit) et une injection CSS ciblée. C'est un **habillage visuel**, pas une conformité DSFR/RGAA complète : les composants Streamlit ne génèrent pas le HTML `.fr-*` officiel, et les composants tiers rendus dans leur propre iframe (recherche territoriale, carte) ne récupèrent pas ces styles — ils gardent l'apparence par défaut de Streamlit. Le bloc-marque officiel (logo Marianne + « RÉPUBLIQUE FRANÇAISE ») n'est volontairement pas utilisé : il est réservé aux services officiels de l'État.

## Limitations connues

- **Volume par extraction dans l'interface en ligne : 100 000 entités** (les bâtiments de Bordeaux en entier passent). Streamlit Community Cloud tue le processus au-delà d'environ 1 Go de RAM. Avant chaque classe, `extract.estimate_count` compte dans le GeoParquet les entités (filtres compris) dont le centre de la bbox tombe dans la zone, sans lire les géométries : à moins de 3 % du résultat réel, en quelques secondes. Une zone trop grande est refusée tout de suite avec un message explicite. La lecture FlatGeobuf se fait par lots, découpés au fil de l'eau, pour que la mémoire suive la taille du résultat et non celle de l'emprise. DuckDB est bridé à 256 Mo et 2 threads (par défaut il visait 80 % de la RAM de l'hôte). La CLI n'a pas de plafond.
- Le GDAL embarqué dans les wheels `pyogrio` ne compile pas le driver Parquet (nécessiterait Arrow) : la lecture GeoParquet passe donc par DuckDB (moteur SQL séparé), pas par `pyogrio`/geopandas directement.
- Le filtre attributaire réduit vraiment la lecture réseau uniquement quand la couche a une variante GeoParquet ET qu'au moins un filtre est actif (chemin DuckDB). Sans filtre, FlatGeobuf reste utilisé (déjà rapide, index spatial intégré) — pas de régression sur le cas courant.
- `--territoire france` sans filtre spatial peut représenter un volume important selon les couches choisies (ex. `batiment` pour la France entière) — c'est inhérent au fait de vouloir "tout" un thème sans découpage.
