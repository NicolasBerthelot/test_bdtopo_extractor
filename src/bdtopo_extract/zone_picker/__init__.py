"""Étape « Choisir la zone » : carte Leaflet cliquable (région / département /
commune selon le zoom), rectangle, recherche et validation.

Reprend le parcours du prototype IGN « BD France » (ignf.github.io/prototype_BDFrance,
page Carte-Acces). Composant Streamlit bidirectionnel sans étape de build : le
frontend (HTML/JS statiques dans `frontend/`) dialogue avec Streamlit par le
protocole postMessage des composants v1.
"""
from __future__ import annotations

from pathlib import Path

import streamlit.components.v1 as components

_component = components.declare_component("zone_picker", path=str(Path(__file__).parent / "frontend"))

EMPTY_ZONE = {"picked": [], "validated": False}


def zone_picker(initial: dict, highlight: bool, key: str) -> dict:
    """Affiche l'étape zone et renvoie `{"picked": [...], "validated": bool}`.

    `initial` ne sert qu'au montage du composant (restaure la sélection si l'iframe
    est recréée) : ensuite, l'état vit dans le navigateur et remonte à chaque action.
    Chaque élément de `picked` vaut `{"key", "type", "code", "nom"}` pour une région,
    un département ou une commune, `{"type": "rect", "bb": {xmin, ymin, xmax, ymax}}`
    pour un rectangle, ou `{"type": "france"}`.
    """
    value = _component(initial=initial, highlight=highlight, key=key, default=None)
    return value or initial
