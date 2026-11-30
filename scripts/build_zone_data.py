"""Génère les contours simplifiés (régions, départements, communes) affichés par la
carte de sélection de zone (composant `zone_picker`). À relancer à chaque nouvelle
édition d'Admin Express COG :

    .venv/Scripts/python.exe scripts/build_zone_data.py

Ces contours servent uniquement à l'affichage et au clic sur la carte. L'extraction,
elle, découpe toujours avec la géométrie exacte (`territoire.resolve`).

`shapely.coverage_simplify` simplifie l'ensemble des polygones d'un niveau en une
seule passe en gardant les frontières partagées identiques : pas de trous ni de
chevauchements entre voisins, contrairement à une simplification polygone par polygone.

Format compact (décodé par `zone_picker/frontend/main.js`) : chaque entité est
`[code, nom, type, anneaux]`, où chaque anneau est une liste d'entiers
`[x0, y0, dx1, dy1, ...]` (coordonnées × SCALE, puis écarts au point précédent) —
même principe que la quantification TopoJSON, environ deux fois plus léger qu'un
GeoJSON en décimales.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pyogrio
import shapely
from shapely.geometry import mapping

from bdtopo_extract import territoire

OUT = Path(__file__).resolve().parents[1] / "src" / "bdtopo_extract" / "zone_picker" / "frontend" / "data"

SCALE = 10_000  # 4 décimales (~10 m)

# Tolérance de simplification en degrés, calée sur le zoom auquel chaque niveau est
# cliquable sur la carte (régions < 7, départements < 9.5, communes au-delà).
LEVELS = {
    "region": 0.012,
    "departement": 0.004,
    "commune": 0.0025,
}


def _encode_ring(ring) -> list[int]:
    out, px, py = [], 0, 0
    for x, y in ring:
        ix, iy = round(x * SCALE), round(y * SCALE)
        out += [ix - px, iy - py]
        px, py = ix, iy
    return out


def _encode(geom) -> tuple[str, list]:
    g = mapping(geom)
    if g["type"] == "Polygon":
        return "P", [_encode_ring(r) for r in g["coordinates"]]
    return "M", [[_encode_ring(r) for r in poly] for poly in g["coordinates"]]


def _features(gdf, tolerance, extra=None):
    simplified = shapely.coverage_simplify(gdf.geometry.values, tolerance)
    feats = []
    for row, geom in zip(gdf.itertuples(), simplified):
        if geom is None or geom.is_empty:
            continue
        gtype, rings = _encode(geom)
        feat = [row.code_insee, row.nom_officiel, gtype, rings]
        if extra:
            feat.append(extra(row))
        feats.append(feat)
    return feats


def _dump(path: Path, feats):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(feats, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    if OUT.exists():
        shutil.rmtree(OUT)

    for kind in ("region", "departement"):
        gdf = pyogrio.read_dataframe(territoire._local_cache_path(kind), columns=["code_insee", "nom_officiel"])
        _dump(OUT / f"{kind}s.json", _features(gdf, LEVELS[kind]))
        print(kind, len(gdf))

    gdf = pyogrio.read_dataframe(
        territoire._local_cache_path("commune"),
        columns=["code_insee", "nom_officiel", "code_insee_du_departement"],
    )
    feats = _features(gdf, LEVELS["commune"], extra=lambda r: r.code_insee_du_departement)
    by_dep: dict[str, list] = {}
    for f in feats:
        by_dep.setdefault(f[4], []).append(f[:4])
    for dep, dep_feats in by_dep.items():
        _dump(OUT / "communes" / f"{dep}.json", dep_feats)

    # Index de recherche (code, nom, département) : permet de chercher une commune et de
    # savoir quel fichier départemental charger, sans charger toutes les géométries.
    index = sorted([f[0], f[1], f[4]] for f in feats)
    _dump(OUT / "communes_index.json", index)
    print("commune", len(feats), "départements", len(by_dep))

    total = sum(p.stat().st_size for p in OUT.rglob("*.json"))
    biggest = max(OUT.joinpath("communes").glob("*.json"), key=lambda p: p.stat().st_size)
    print(f"total {total / 1e6:.1f} Mo ; plus gros fichier communes : {biggest.name} {biggest.stat().st_size / 1e3:.0f} Ko")
    for name in ("regions.json", "departements.json", "communes_index.json"):
        print(name, f"{(OUT / name).stat().st_size / 1e3:.0f} Ko")


if __name__ == "__main__":
    main()
