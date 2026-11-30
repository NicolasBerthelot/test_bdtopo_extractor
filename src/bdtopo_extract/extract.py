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
import pandas as pd
import pyogrio
import shapely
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
        # Par défaut DuckDB s'accorde 80 % de la RAM de la machine hôte et un thread par
        # cœur : dans un conteneur limité (~1 Go sur Streamlit Community Cloud), il
        # dépasse la limite sans le savoir et le processus est tué. Mesuré : pic divisé
        # par ~1,6 sur un département filtré, sans perte de temps notable.
        con.execute("SET memory_limit = '256MB'; SET threads = 2; SET preserve_insertion_order = false;")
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


class TooManyFeatures(ValueError):
    """La zone demandée dépasse le nombre d'entités autorisé pour une extraction."""


def _read_via_duckdb(
    layer: catalog.LayerSource,
    bbox: tuple[float, float, float, float] | None,
    filters: list[dict],
    limit: int | None = None,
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
    schema = _parquet_columns(layer.parquet_url)
    where_sql = _where_sql(layout, schema, bbox, filters)

    geom = _quote_ident(layout.geometry)
    bbox_col = layout.bbox["xmin"][0]
    excluded = ", ".join(_quote_ident(c) for c in (layout.geometry, bbox_col) if c in schema)
    if layout.encoding.upper() == "WKB":
        geom_sql = f"ST_AsWKB({geom})" if layout.geometry_is_native else geom
    else:
        geom_sql = geom
    limit_sql = f"LIMIT {int(limit)}" if limit is not None else ""
    query = f"SELECT * EXCLUDE ({excluded}), {geom_sql} AS __geom FROM read_parquet({url}) {where_sql} {limit_sql}"
    df = _duckdb_connection().cursor().execute(query).fetchdf()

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


@lru_cache(maxsize=None)
def _parquet_columns(url: str) -> frozenset[str]:
    rows = _duckdb_connection().cursor().execute(f"DESCRIBE SELECT * FROM read_parquet({_sql_literal(url)})").fetchall()
    return frozenset(r[0] for r in rows)


def _bbox_columns(layout: _GeoParquetLayout) -> dict[str, str]:
    return {k: ".".join(_quote_ident(p) for p in path) for k, path in layout.bbox.items()}


def _where_sql(
    layout: _GeoParquetLayout,
    schema: frozenset[str],
    bbox: tuple[float, float, float, float] | None,
    filters: list[dict],
    extra: list[str] | None = None,
) -> str:
    clauses = []
    if bbox is not None:
        xmin, ymin, xmax, ymax = bbox
        col = _bbox_columns(layout)
        clauses.append(
            f"{col['xmin']} <= {xmax!r} AND {col['xmax']} >= {xmin!r} "
            f"AND {col['ymin']} <= {ymax!r} AND {col['ymax']} >= {ymin!r}"
        )
    # Un champ absent de cette édition est ignoré, comme dans apply_filters.
    clauses.extend(_filter_sql_clauses([f for f in filters if f["field"] in schema]))
    clauses.extend(extra or [])
    return f"WHERE {' AND '.join(clauses)}" if clauses else ""


def estimate_count(layer: catalog.LayerSource, territoire: Territoire | None, filters: list[dict]) -> int | None:
    """Nombre approximatif d'entités qu'une extraction renverra, sans lire les géométries :
    on compte, dans la variante GeoParquet, les entités (filtres compris) dont le centre de
    la bbox tombe dans le territoire. Mesuré : à moins de 3 % du résultat réel, en
    quelques secondes même sur un département. None si la couche ne le permet pas."""
    if not layer.parquet_url:
        return None
    layout = _geoparquet_layout(layer.parquet_url)
    if layout is None:
        return None
    extra = []
    if territoire is not None:
        col = _bbox_columns(layout)
        # Contour simplifié (~50 m) : suffisant pour une estimation, et une requête courte.
        wkt = shapely.to_wkt(territoire.geometry.simplify(0.0005), rounding_precision=5)
        extra.append(
            f"ST_Intersects(ST_GeomFromText({_sql_literal(wkt)}), "
            f"ST_Point(({col['xmin']} + {col['xmax']}) / 2, ({col['ymin']} + {col['ymax']}) / 2))"
        )
    bbox = territoire.bbox if territoire is not None else None
    where_sql = _where_sql(layout, _parquet_columns(layer.parquet_url), bbox, filters or [], extra)
    query = f"SELECT count(*) FROM read_parquet({_sql_literal(layer.parquet_url)}) {where_sql}"
    return _duckdb_connection().cursor().execute(query).fetchone()[0]


def _too_many(max_features: int, estimate: int | None = None) -> str:
    if estimate is not None:
        return f"environ {estimate:_} entités dans la zone".replace("_", " ")
    return f"plus de {max_features:_} entités dans la zone".replace("_", " ")


def _read_flatgeobuf(
    layer: catalog.LayerSource, territoire: Territoire | None, filters: list[dict], max_features: int | None
) -> gpd.GeoDataFrame:
    """Lecture FlatGeobuf par lots (index spatial sur l'emprise du territoire), chaque lot
    étant filtré et découpé aussitôt : la mémoire suit la taille du résultat, pas celle
    de l'emprise (qui déborde largement d'une commune ou d'un département)."""
    bbox = territoire.bbox if territoire is not None else None
    parts, kept = [], 0
    with pyogrio.open_arrow(layer.vsi_path, bbox=bbox, batch_size=20_000, use_pyarrow=True) as (meta, reader):
        geom_col = meta["geometry_name"] or "wkb_geometry"
        for batch in reader:
            df = batch.to_pandas()
            wkb = df.pop(geom_col)
            # GDAL 3.12 : quand aucune entité ne tombe dans l'emprise, le flux Arrow
            # FlatGeobuf renvoie un lot factice de lignes sans géométrie (vérifié : la
            # lecture classique renvoie bien 0 ligne). On écarte les géométries vides.
            has_geom = wkb.map(bool)
            if not has_geom.all():
                df, wkb = df[has_geom], wkb[has_geom]
            geoms = gpd.GeoSeries.from_wkb(wkb, crs=meta["crs"])
            part = gpd.GeoDataFrame(df, geometry=geoms)
            if filters:
                part = apply_filters(part, filters)
            if territoire is not None and len(part):
                part = gpd.clip(part, territoire.geometry)
            kept += len(part)
            if max_features is not None and kept > max_features:
                raise TooManyFeatures(_too_many(max_features))
            if len(part):
                parts.append(part)
        if not parts:
            return gpd.GeoDataFrame(geometry=gpd.GeoSeries([], crs=meta["crs"]))
    return gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=parts[0].crs)


def extract_layer(
    layer: catalog.LayerSource,
    territoire: Territoire | None,
    crs: str | None = None,
    filters: list[dict] | None = None,
    max_features: int | None = None,
) -> gpd.GeoDataFrame:
    """Lit en flux une couche BD Topo, filtrée sur le territoire demandé et, si fournis,
    des filtres attributaires (cf. fields.py / extract.apply_filters).

    territoire=None => France entière, pas de filtre spatial (peut être très volumineux).
    Si des filtres attributaires sont fournis et que la couche a une variante GeoParquet,
    la lecture passe par DuckDB (élagage par bloc y compris attributaire, beaucoup plus
    rapide sur un grand territoire + filtre sélectif) ; sinon, lecture FlatGeobuf par lots
    puis filtre appliqué en mémoire (apply_filters).

    max_features plafonne le nombre d'entités du résultat : une estimation préalable
    (estimate_count) refuse tout de suite les zones nettement trop grandes, et la
    lecture s'interrompt au-delà dans les cas limites, plutôt que de charger un volume
    qui ferait dépasser la mémoire disponible (TooManyFeatures).
    """
    bbox = territoire.bbox if territoire is not None else None
    filters = filters or []

    t0 = time.time()
    if max_features is not None:
        estimate = estimate_count(layer, territoire, filters)
        if estimate is not None and estimate > max_features:
            raise TooManyFeatures(_too_many(max_features, estimate))

    gdf = None
    if filters and layer.parquet_url:
        # L'emprise déborde du territoire : on tolère jusqu'à 2x le plafond avant découpage.
        read_limit = 2 * max_features + 1 if max_features is not None else None
        gdf = _read_via_duckdb(layer, bbox, filters, read_limit)
        if gdf is not None:
            if read_limit is not None and len(gdf) >= read_limit:
                raise TooManyFeatures(_too_many(max_features))
            if territoire is not None and len(gdf):
                gdf = gpd.clip(gdf, territoire.geometry)
    if gdf is None:
        gdf = _read_flatgeobuf(layer, territoire, filters, max_features)
    if max_features is not None and len(gdf) > max_features:
        raise TooManyFeatures(_too_many(max_features))
    elapsed = time.time() - t0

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
