"""Extraction en streaming d'une couche BD Topo pour un territoire donné,
sans jamais télécharger la couche France entière en local."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import duckdb
import geopandas as gpd
import pyogrio
from shapely.geometry import (
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
)

from . import catalog
from .territoire import Territoire

FORMAT_DRIVERS = {
    "gpkg": "GPKG",
    "shp": "ESRI Shapefile",
    "geojson": "GeoJSON",
}

_DUCKDB_CON: duckdb.DuckDBPyConnection | None = None


def _duckdb_connection() -> duckdb.DuckDBPyConnection:
    global _DUCKDB_CON
    if _DUCKDB_CON is None:
        con = duckdb.connect()
        con.execute("INSTALL spatial; LOAD spatial;")
        con.execute("INSTALL httpfs; LOAD httpfs;")
        _DUCKDB_CON = con
    return _DUCKDB_CON


def _sql_literal(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(float(value))
    return "'" + str(value).replace("'", "''") + "'"


def _filter_sql_clauses(filters: list[dict]) -> list[str]:
    clauses = []
    for f in filters:
        field = f["field"]
        if not field.isidentifier():
            continue  # défense en profondeur ; les noms viennent de fields.py (fiable)
        if f["kind"] == "numeric":
            if f.get("min") is not None:
                clauses.append(f'"{field}" >= {_sql_literal(f["min"])}')
            if f.get("max") is not None:
                clauses.append(f'"{field}" <= {_sql_literal(f["max"])}')
        elif f["kind"] == "categorical" and f.get("values"):
            literals = ", ".join(_sql_literal(v) for v in f["values"])
            clauses.append(f'"{field}" IN ({literals})')
    return clauses


def _pt(p) -> tuple[float, float]:
    return (p["x"], p["y"])  # altitude (z) ignorée : découpage/filtrage restent en 2D


def _ring(ring) -> list[tuple[float, float]]:
    return [_pt(p) for p in ring]


def _polygon(rings) -> Polygon:
    return Polygon(_ring(rings[0]), [_ring(r) for r in rings[1:]])


# Encodages GeoArrow natifs (listes/structs imbriqués) prévus par la spec GeoParquet,
# en plus du WKB par défaut. L'édition BD Topo de mars 2026 les utilisait ; celle de
# septembre 2026 est passée au WKB (colonne `geom`, bbox dans `bbox`).
_GEOARROW_BUILDERS = {
    "point": lambda v: Point(_pt(v)),
    "multipoint": lambda v: MultiPoint([_pt(p) for p in v]),
    "linestring": lambda v: LineString(_ring(v)),
    "multilinestring": lambda v: MultiLineString([_ring(r) for r in v]),
    "polygon": _polygon,
    "multipolygon": lambda v: MultiPolygon([_polygon(rings) for rings in v]),
}


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@dataclass(frozen=True)
class _GeoParquetLayout:
    geometry: str  # nom de la colonne géométrie principale
    encoding: str  # "WKB" ou un encodage GeoArrow (point, polygon, ...)
    geometry_is_native: bool  # DuckDB l'expose en type GEOMETRY (plutôt que BLOB / struct)
    bbox: dict[str, list[str]]  # colonne de couverture : {"xmin": ["bbox", "xmin"], ...}


@lru_cache(maxsize=None)
def _geoparquet_layout(url: str) -> _GeoParquetLayout | None:
    """Structure du fichier d'après ses métadonnées GeoParquet (clé « geo » du pied de
    fichier). None si le fichier n'a pas de colonne bbox de couverture exploitable pour
    élaguer les blocs par emprise : on passera alors par FlatGeobuf."""
    cur = _duckdb_connection().cursor()
    row = cur.execute(
        f"SELECT decode(value) FROM parquet_kv_metadata({_sql_literal(url)}) WHERE decode(key) = 'geo'"
    ).fetchone()
    if row is None:
        return None
    geo = json.loads(row[0])
    column = geo["primary_column"]
    meta = geo["columns"][column]
    covering = meta.get("covering", {}).get("bbox")
    if not covering or not all(k in covering for k in ("xmin", "ymin", "xmax", "ymax")):
        return None
    col_type = cur.execute(
        f"SELECT column_type FROM (DESCRIBE SELECT {_quote_ident(column)} FROM read_parquet({_sql_literal(url)}))"
    ).fetchone()[0]
    return _GeoParquetLayout(
        geometry=column,
        encoding=meta.get("encoding", "WKB"),
        geometry_is_native=col_type.upper().startswith("GEOMETRY"),
        bbox=covering,
    )


def _read_via_duckdb(
    layer: catalog.LayerSource, bbox: tuple[float, float, float, float] | None, filters: list[dict]
) -> gpd.GeoDataFrame | None:
    """Lecture filtrée (spatiale + attributaire) via DuckDB sur la variante GeoParquet.

    Contrairement à FlatGeobuf, GeoParquet stocke des statistiques par bloc de lignes
    (min/max, bbox) que DuckDB exploite pour sauter les blocs qui ne peuvent pas
    correspondre — y compris sur les colonnes d'attributs, pas seulement la géométrie.
    Important : les valeurs doivent être injectées en litéraux SQL (échappés à la main,
    cf. _sql_literal), pas via des paramètres liés (`?`) — testé, les paramètres liés
    désactivent l'élagage par bloc de DuckDB sur ce type de requête (~15x plus lent).

    Les noms de colonnes (géométrie, bbox) et l'encodage viennent des métadonnées du
    fichier : ils ont changé d'une édition à l'autre. Renvoie None si le fichier ne
    permet pas cette lecture (pas de bbox de couverture).
    """
    layout = _geoparquet_layout(layer.parquet_url)
    if layout is None:
        return None

    url = _sql_literal(layer.parquet_url)
    cur = _duckdb_connection().cursor()
    schema = {r[0] for r in cur.execute(f"DESCRIBE SELECT * FROM read_parquet({url})").fetchall()}

    clauses = []
    if bbox is not None:
        xmin, ymin, xmax, ymax = bbox
        col = {k: ".".join(_quote_ident(p) for p in path) for k, path in layout.bbox.items()}
        clauses.append(
            f"{col['xmin']} <= {xmax!r} AND {col['xmax']} >= {xmin!r} "
            f"AND {col['ymin']} <= {ymax!r} AND {col['ymax']} >= {ymin!r}"
        )
    # Un champ absent de cette édition est ignoré, comme dans apply_filters.
    clauses.extend(_filter_sql_clauses([f for f in filters if f["field"] in schema]))
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    geom = _quote_ident(layout.geometry)
    bbox_col = layout.bbox["xmin"][0]
    excluded = ", ".join(_quote_ident(c) for c in (layout.geometry, bbox_col) if c in schema)
    if layout.encoding.upper() == "WKB":
        geom_sql = f"ST_AsWKB({geom})" if layout.geometry_is_native else geom
    else:
        geom_sql = geom
    query = f"SELECT * EXCLUDE ({excluded}), {geom_sql} AS __geom FROM read_parquet({url}) {where_sql}"
    df = cur.execute(query).fetchdf()

    raw = df.pop("__geom")
    if layout.encoding.upper() == "WKB":
        wkb = raw.map(lambda v: bytes(v) if v is not None else None)
        geoms = gpd.GeoSeries.from_wkb(wkb, index=raw.index, crs="EPSG:4326")
    else:
        builder = _GEOARROW_BUILDERS.get(layout.encoding.lower())
        if builder is None:
            raise ValueError(f"Encodage GeoParquet non géré : {layout.encoding!r}")
        geoms = gpd.GeoSeries(raw.apply(builder), crs="EPSG:4326")
    return gpd.GeoDataFrame(df, geometry=geoms)


def extract_layer(
    layer: catalog.LayerSource,
    territoire: Territoire | None,
    crs: str | None = None,
    filters: list[dict] | None = None,
) -> gpd.GeoDataFrame:
    """Lit en flux une couche BD Topo, filtrée sur le territoire demandé et, si fournis,
    des filtres attributaires (cf. fields.py / extract.apply_filters).

    territoire=None => France entière, pas de filtre spatial (peut être très volumineux).
    Si des filtres attributaires sont fournis et que la couche a une variante GeoParquet,
    la lecture passe par DuckDB (élagage par bloc y compris attributaire, beaucoup plus
    rapide sur un grand territoire + filtre sélectif) ; sinon, lecture FlatGeobuf classique
    puis filtre appliqué en mémoire après coup (apply_filters).
    """
    bbox = territoire.bbox if territoire is not None else None
    filters = filters or []

    t0 = time.time()
    gdf = _read_via_duckdb(layer, bbox, filters) if filters and layer.parquet_url else None
    if gdf is None:
        gdf = pyogrio.read_dataframe(layer.vsi_path, bbox=bbox)
        if filters:
            gdf = apply_filters(gdf, filters)
    elapsed = time.time() - t0

    if territoire is not None and len(gdf):
        # Le bbox est un préfiltre rapide (index spatial/par bloc) ; on découpe ensuite
        # exactement sur la géométrie du territoire (polygone administratif ou bbox).
        gdf = gpd.clip(gdf, territoire.geometry)

    if crs and len(gdf):
        gdf = gdf.to_crs(crs)

    gdf.attrs["extract_seconds"] = round(elapsed, 2)
    return gdf


def apply_filters(gdf: gpd.GeoDataFrame, filters: list[dict]) -> gpd.GeoDataFrame:
    """Applique des filtres attributaires (ET logique entre eux) à une couche déjà extraite.

    Chaque filtre est un dict :
      - numérique : {"field": str, "kind": "numeric", "min": float|None, "max": float|None}
      - catégoriel : {"field": str, "kind": "categorical", "values": list[str]}
    Un filtre sans borne/valeur renseignée est ignoré (pas de restriction).
    """
    for f in filters:
        if f["field"] not in gdf.columns:
            continue  # champ absent de cette édition/couche : filtre ignoré, pas d'erreur
        if f["kind"] == "numeric":
            if f.get("min") is not None:
                gdf = gdf[gdf[f["field"]] >= f["min"]]
            if f.get("max") is not None:
                gdf = gdf[gdf[f["field"]] <= f["max"]]
        elif f["kind"] == "categorical":
            values = f.get("values")
            if values:
                gdf = gdf[gdf[f["field"]].isin(values)]
    return gdf


def write_layers(
    layer_results: dict[str, gpd.GeoDataFrame],
    output_dir: Path,
    fmt: str = "gpkg",
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    driver = FORMAT_DRIVERS[fmt]

    if fmt == "gpkg":
        out_path = output_dir / "extraction.gpkg"
        for name, gdf in layer_results.items():
            if len(gdf) == 0:
                continue
            gdf.to_file(out_path, layer=name, driver=driver)
        return out_path

    # Shapefile / GeoJSON : un fichier par couche
    for name, gdf in layer_results.items():
        if len(gdf) == 0:
            continue
        ext = "shp" if fmt == "shp" else "geojson"
        gdf.to_file(output_dir / f"{name}.{ext}", driver=driver)
    return output_dir
