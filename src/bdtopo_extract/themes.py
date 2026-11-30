"""Regroupement des classes BD Topo en thèmes, repris du prototype IGN « BD France »
(ignf.github.io/prototype_BDFrance), avec ses pictogrammes (data/icons/*.svg)."""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

ICON_DIR = Path(__file__).parent / "data" / "icons"

# (identifiant, libellé, classes) — dans l'ordre d'affichage du prototype.
THEMES = [
    ("transport", "Transport et réseau", [
        "aerodrome", "canalisation", "equipement_de_transport", "ligne_electrique", "non_communication",
        "piste_d_aerodrome", "point_d_acces", "point_de_repere", "point_du_reseau", "poste_de_transformation",
        "route_numerotee_ou_nommee", "section_de_points_de_repere", "transport_par_cable", "troncon_de_route",
        "troncon_de_voie_ferree", "voie_ferree_nommee", "voie_nommee",
    ]),
    ("hydro", "Hydrographie", [
        "bassin_versant_topographique", "cours_d_eau", "detail_hydrographique", "limite_terre_mer",
        "noeud_hydrographique", "plan_d_eau", "surface_hydrographique", "troncon_hydrographique", "zone_d_estran",
    ]),
    ("admin", "Limites administratives et réglementaires", [
        "arrondissement", "arrondissement_municipal", "canton", "collectivite_territoriale", "commune",
        "commune_associee_ou_deleguee", "condominium", "departement", "epci", "foret_publique", "parc_ou_reserve",
        "region",
    ]),
    ("bati", "Bâtiments, services et activités", [
        "adresse_ban", "batiment", "batiment_rnb_lien_bdtopo", "cimetiere", "construction_lineaire", "construction_ponctuelle",
        "construction_surfacique", "erp", "lien_adresse_vers_bdtopo", "pylone", "reservoir", "terrain_de_sport",
        "zone_d_activite_ou_d_interet", "zone_d_habitation",
    ]),
    ("veget", "Végétation", ["haie", "zone_de_vegetation"]),
    ("tourisme", "Tourisme", ["itineraire_autre", "toponymie"]),
    ("relief", "Relief", ["detail_orographique", "lieu_dit_non_habite", "ligne_orographique"]),
]

# Une nouvelle édition peut ajouter des classes absentes de ce regroupement : elles
# restent proposées, dans ce thème de repli.
FALLBACK = ("autres", "Autres classes")

THEME_OF = {layer: tid for tid, _, layers in THEMES for layer in layers}


def group(layer_names) -> list[tuple[str, str, list[str]]]:
    """Répartit les classes disponibles dans les thèmes (ordre du prototype), en
    ajoutant un thème de repli pour celles qui n'y figurent pas."""
    available = set(layer_names)
    out = [(tid, label, [l for l in layers if l in available]) for tid, label, layers in THEMES]
    others = sorted(available - set(THEME_OF))
    if others:
        out.append((FALLBACK[0], FALLBACK[1], others))
    return [t for t in out if t[2]]


@lru_cache
def icon_data_uri(theme_id: str) -> str:
    path = ICON_DIR / f"{theme_id}.svg"
    if not path.exists():
        path = ICON_DIR / "admin.svg"
    return "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode()
