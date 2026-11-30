"""Interface graphique Streamlit pour bdtopo-extract.

Parcours en étapes repris du prototype IGN « BD France » (ignf.github.io/prototype_BDFrance,
page Carte-Acces) : 1. zone (carte cliquable), 2. données (thèmes, classes, filtres),
3. format, puis récapitulatif et extraction. L'extraction est ici réelle (le prototype
la simule). Couche de présentation pure : la logique vit dans catalog / territoire /
extract et est réutilisée telle quelle.
"""
from __future__ import annotations

import html
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

import streamlit as st

from bdtopo_extract import catalog, docs, dsfr_theme, extract, fields, map_ui, territoire, themes
from bdtopo_extract.territoire import fold
from bdtopo_extract.zone_picker import EMPTY_ZONE, zone_picker

FORMATS = {
    "gpkg": "GeoPackage — un seul fichier, toutes les classes",
    "shp": "Shapefile — archive zip, un fichier par classe",
    "geojson": "GeoJSON — archive zip, un fichier par classe",
}
FORMAT_SHORT = {"gpkg": "GeoPackage", "shp": "Shapefile (zip)", "geojson": "GeoJSON (zip)"}
CRS_OPTIONS = {
    "": "Celui de la donnée source",
    "EPSG:2154": "Lambert-93 (EPSG:2154)",
    "EPSG:4326": "WGS 84 — longitude / latitude (EPSG:4326)",
    "EPSG:3857": "Web Mercator (EPSG:3857)",
}
CRS_SHORT = {"": "coordonnées de la source", "EPSG:2154": "Lambert-93", "EPSG:4326": "WGS 84", "EPSG:3857": "Web Mercator"}

# Au-delà, une liste de pastilles devient illisible (ex. 646 gestionnaires de routes) :
# on bascule sur une liste déroulante avec recherche.
MAX_PILLS = 40
DESC_MAX = 190

# Streamlit Community Cloud tue le processus au-delà d'~1 Go de RAM : mesuré, ~5 Ko par
# entité lue (bâtiments) + le fichier produit, gardé en mémoire pour le téléchargement.
# 100 000 entités (les bâtiments de Bordeaux en entier) restent sous ~600 Mo de pic.
MAX_FEATURES = 100_000

# Aperçu carte post-extraction : plafonné pour rester léger (rendu navigateur ET
# session_state — un gros territoire peut produire des centaines de milliers d'entités,
# on ne veut jamais garder ça en mémoire au-delà de l'échantillon affiché).
PREVIEW_MAX_PER_LAYER = 300
PREVIEW_MAX_TOTAL = 3000


def _build_preview(results: dict) -> dict:
    """Échantillon léger et simplifié du résultat, pour l'aperçu carte uniquement —
    jamais le contenu complet. Reprojection systématique en WGS84 (la carte l'exige,
    indépendamment du CRS de sortie éventuellement choisi par l'utilisateur)."""
    preview = {}
    budget = PREVIEW_MAX_TOTAL
    for name, gdf in results.items():
        if budget <= 0 or len(gdf) == 0:
            continue
        n = min(PREVIEW_MAX_PER_LAYER, budget, len(gdf))
        sample = gdf.iloc[:n][["geometry"]].copy()
        if sample.crs is not None and sample.crs.to_epsg() != 4326:
            sample = sample.to_crs(4326)

        xmin, ymin, xmax, ymax = sample.total_bounds
        diag = ((xmax - xmin) ** 2 + (ymax - ymin) ** 2) ** 0.5
        tolerance = min(max(diag / 1500, 0.00003), 0.01)
        sample["geometry"] = sample.geometry.simplify(tolerance, preserve_topology=True)

        preview[name] = sample
        budget -= n
    return preview


def plural(n: int, one: str, many: str) -> str:
    return f"{n} {many if n > 1 else one}"


def fmt_int(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def esc(s) -> str:
    return html.escape(str(s or ""))


def _short(text: str, limit: int = DESC_MAX) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def _edition_label(edition: str) -> str:
    # Le nom du dossier a changé selon les éditions (BDTOPO_3-5_TOUSTHEMES_… puis
    # BDTOPO_TOUSTHEMES_3-5_…) : on ne s'appuie que sur la version et la date.
    m = re.search(r"_(\d+)-(\d+)_.*_(\d{4})-(\d{2})-(\d{2})", edition or "")
    if not m:
        return edition or ""
    return f"BD Topo {m[1]}.{m[2]} — édition du {m[5]}/{m[4]}/{m[3]}"


def _zip_dir_bytes(dir_path: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in dir_path.iterdir():
            zf.write(f, arcname=f.name)
    return buf.getvalue()


@st.cache_data(show_spinner="Chargement du catalogue BD Topo...")
def _get_bdtopo_layers():
    return catalog.get_catalog("bdtopo")


@st.cache_data(show_spinner=False)
def _get_edition():
    return catalog.get_edition("bdtopo")


@st.cache_data(show_spinner=False)
def _get_docs():
    return docs.get_docs()


@st.cache_data(show_spinner=False)
def _get_fields():
    return fields.get_fields()


st.set_page_config(page_title="BD Topo Extract", layout="wide")
dsfr_theme.inject()

ss = st.session_state
ss.setdefault("zone", dict(EMPTY_ZONE))
ss.setdefault("tried", False)

layers_catalog = _get_bdtopo_layers()
docs_map = _get_docs()
fields_map = _get_fields()
theme_groups = themes.group(layers_catalog)

CLASSES = {}
for tid, _, ids in theme_groups:
    for cid in ids:
        d = docs_map.get(cid, {})
        CLASSES[cid] = {
            "n": d.get("display_name") or cid,
            "d": d.get("description") or "",
            "u": d.get("url") or f"https://bdtopoexplorer.ign.fr/{cid}",
            "t": tid,
            "fl": [f for f in fields_map.get(cid, []) if f["kind"] == "numeric" or f.get("values")],
        }
for tid, _, ids in theme_groups:
    ids.sort(key=lambda cid: fold(CLASSES[cid]["n"]))
ALL_IDS = [cid for _, _, ids in theme_groups for cid in ids]


def is_sel(cid: str) -> bool:
    return bool(ss.get(f"cls_{cid}", False))


def filters_of(cid: str) -> list[dict]:
    out = []
    for f in CLASSES[cid]["fl"]:
        fk = f"{cid}__{f['field']}"
        if f["kind"] == "numeric":
            mn, mx = ss.get(f"fmin_{fk}"), ss.get(f"fmax_{fk}")
            if mn is not None or mx is not None:
                out.append({"field": f["field"], "kind": "numeric", "min": mn, "max": mx})
        else:
            vals = ss.get(f"fcat_{fk}") or []
            if vals:
                out.append({"field": f["field"], "kind": "categorical", "values": list(vals)})
    return out


def set_classes(ids: list[str], value: bool):
    for cid in ids:
        ss[f"cls_{cid}"] = value


def toggle_filters(cid: str):
    ss[f"fopen_{cid}"] = not ss.get(f"fopen_{cid}", False)


def step_header(num: str, title: str, ok: bool, anchor: str, extra: str = "") -> str:
    dot = (
        '<svg width="16" height="16" viewBox="0 0 24 24"><path d="M5 12l5 5 9-10" stroke="#fff" '
        'stroke-width="2.6" fill="none" stroke-linecap="round" stroke-linejoin="round"></path></svg>'
        if ok else num
    )
    return (
        f'<div class="step-head" id="{anchor}"><span class="step-dot{" ok" if ok else ""}" aria-hidden="true">{dot}</span>'
        f'<p class="step-title" role="heading" aria-level="2">{title}{extra}</p></div>'
    )


# --- En-tête -----------------------------------------------------------------
st.markdown(
    f"""
    <h1 class="page-title">Extraction BD Topo</h1>
    <div class="intro">
      <p class="intro-lead">Téléchargez uniquement l’information dont vous avez besoin : choisissez votre zone,
      les thèmes et les classes BD Topo, puis récupérez votre extraction.</p>
      <p class="intro-meta"><span class="badge-green">Données IGN</span>{esc(_edition_label(_get_edition()))}</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- Étape 1 : zone -------------------------------------------------------------
zone_ok_before = bool(ss.zone.get("validated")) and bool(ss.zone.get("picked"))
st.markdown('<div id="ex-zone-anchor"></div>', unsafe_allow_html=True)
zone = zone_picker(initial=ss.zone, highlight=ss.tried and not zone_ok_before, key="zone_picker")
ss.zone = zone
picked = [p for p in zone.get("picked", []) if isinstance(p, dict)]
zone_ok = bool(zone.get("validated")) and bool(picked)

# --- Étape 2 : données ------------------------------------------------------------
selected = [cid for cid in ALL_IDS if is_sel(cid)]
data_ok = bool(selected)

with st.container(key="step_donnees"):
    st.markdown(
        step_header("2", "Choisir les données", data_ok, "ex-donnees")
        + '<p class="step-lead">Sélectionnez un thème entier ou seulement les classes utiles. '
        "Vous pouvez ensuite affiner une classe avec des filtres.</p>",
        unsafe_allow_html=True,
    )
    query = st.text_input(
        "Rechercher une classe",
        key="class_query",
        label_visibility="collapsed",
        placeholder="Rechercher une classe (ex. : bâtiment, cours d’eau, haie…)",
    )
    q = fold(query).strip()

    any_visible = False
    with st.container(key="themes_list", gap=None):
        for tid, tlabel, ids in theme_groups:
            visible = [
                cid for cid in ids
                if not q or q in fold(CLASSES[cid]["n"]) or q in fold(tlabel) or q in fold(CLASSES[cid]["d"])
            ]
            if not visible:
                continue
            any_visible = True
            n_sel = sum(is_sel(cid) for cid in visible)
            badge = (
                f":blue-background[**{n_sel} / {len(visible)}**]" if n_sel
                else f":gray-background[{plural(len(visible), 'classe', 'classes')}]"
            )
            with st.expander(f"{tlabel} {badge}", expanded=bool(q), key=f"theme_{tid}"):
                all_on = n_sel == len(visible)
                st.button(
                    "Désélectionner tout le thème" if all_on
                    else f"Sélectionner tout le thème ({plural(len(visible), 'classe', 'classes')})",
                    type="tertiary",
                    key=f"all_{tid}",
                    on_click=set_classes,
                    args=(visible, not all_on),
                )
                for cid in visible:
                    c = CLASSES[cid]
                    with st.container(key=f"cls_row_{cid}", gap="small"):
                        checked = st.checkbox(c["n"], key=f"cls_{cid}", persist_state="page")
                        st.markdown(
                            f'<p class="cls-desc">{esc(_short(c["d"]))} <a href="{esc(c["u"])}" target="_blank" '
                            f'rel="noopener">Documentation<span class="sr"> de la classe {esc(c["n"])} '
                            "(nouvelle fenêtre)</span></a></p>",
                            unsafe_allow_html=True,
                        )
                        if checked and c["fl"]:
                            n_active = len(filters_of(cid))
                            f_open = ss.get(f"fopen_{cid}", False)
                            f_label = (
                                f"Filtres ({n_active} actif{'s' if n_active > 1 else ''})" if n_active
                                else "Affiner avec des filtres"
                            )
                            st.button(
                                f_label,
                                key=f"fbtn_{cid}",
                                type="tertiary",
                                icon=":material/expand_less:" if f_open else ":material/expand_more:",
                                icon_position="right",
                                on_click=toggle_filters,
                                args=(cid,),
                            )
                            if f_open:
                                with st.container(key=f"fbox_{cid}"):
                                    for f in c["fl"]:
                                        fk = f"{cid}__{f['field']}"
                                        if f["kind"] == "numeric":
                                            st.markdown(f'<p class="flt-legend">{esc(f["display_name"])}</p>', unsafe_allow_html=True)
                                            a, b = st.columns(2)
                                            a.number_input("Minimum", value=None, key=f"fmin_{fk}", persist_state="page")
                                            b.number_input("Maximum", value=None, key=f"fmax_{fk}", persist_state="page")
                                        elif len(f["values"]) <= MAX_PILLS:
                                            st.pills(f["display_name"], f["values"], selection_mode="multi",
                                                     key=f"fcat_{fk}", persist_state="page")
                                        else:
                                            st.multiselect(
                                                f["display_name"], f["values"], key=f"fcat_{fk}", persist_state="page",
                                                placeholder=f"{len(f['values'])} valeurs possibles — tapez pour chercher",
                                            )
                                    st.markdown('<p class="ex-hint">Sans filtre, toute la classe est extraite.</p>',
                                                unsafe_allow_html=True)
    if not any_visible:
        st.markdown(f'<p class="ex-hint">Aucune classe ne correspond à « {esc(query)} ».</p>', unsafe_allow_html=True)

    # Panier de sélection
    selected = [cid for cid in ALL_IDS if is_sel(cid)]
    data_ok = bool(selected)
    with st.container(key="panier"):
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center",
                          key="panier_head"):
            st.markdown(
                f'<p class="panier-count">{"Votre sélection : " + plural(len(selected), "classe", "classes") if selected else "Aucune classe sélectionnée"}</p>',
                unsafe_allow_html=True,
            )
            if selected:
                st.button("Tout retirer", type="tertiary", key="clear_sel", on_click=set_classes, args=(ALL_IDS, False))
        if selected:
            with st.container(horizontal=True, gap="small", key="chips"):
                for cid in selected:
                    na = len(filters_of(cid))
                    st.button(
                        CLASSES[cid]["n"] + (f" · {plural(na, 'filtre', 'filtres')}" if na else ""),
                        key=f"chip_{CLASSES[cid]['t']}__{cid}",
                        icon=":material/close:",
                        icon_position="right",
                        help=f"Retirer {CLASSES[cid]['n']}",
                        on_click=set_classes,
                        args=([cid], False),
                    )
        else:
            st.markdown('<p class="panier-empty">Ouvrez un thème ci-dessus pour choisir des classes.</p>',
                        unsafe_allow_html=True)

# --- Étape 3 : format ----------------------------------------------------------
with st.container(key="step_format"):
    st.markdown(
        step_header("3", "Format du fichier", True, "ex-format", ' <span class="step-note">(réglages par défaut adaptés)</span>'),
        unsafe_allow_html=True,
    )
    c1, c2 = st.columns(2)
    fmt = c1.selectbox("Format", list(FORMATS), format_func=FORMATS.get, key="fmt")
    crs = c2.selectbox("Système de coordonnées", list(CRS_OPTIONS), format_func=CRS_OPTIONS.get, key="crs")

# Surlignage des étapes incomplètes après une tentative d'extraction (comme le prototype).
if ss.tried and not data_ok:
    st.markdown('<style>.st-key-step_donnees{box-shadow: inset 4px 0 0 0 #ce0500;}</style>', unsafe_allow_html=True)

# --- Récapitulatif + extraction -------------------------------------------------------
filters = {cid: filters_of(cid) for cid in selected}
n_filters = sum(len(v) for v in filters.values())
n_themes = len({CLASSES[cid]["t"] for cid in selected})


def _zone_label() -> str:
    if not picked:
        return "Aucune zone choisie"
    names = ["un rectangle" if p.get("type") == "rect" else ("Toute la France" if p.get("type") == "france" else str(p.get("nom", "")))
             for p in picked]
    return ", ".join(names) + ("" if zone_ok else " (à valider)")


zone_label = _zone_label()
data_label = (
    f"{plural(len(selected), 'classe', 'classes')} dans {plural(n_themes, 'thème', 'thèmes')}"
    + (f", {plural(n_filters, 'filtre', 'filtres')}" if n_filters else "")
    if selected else "Aucune classe choisie"
)
ready = zone_ok and data_ok
signature = json.dumps([picked, zone_ok, selected, filters, fmt, crs], sort_keys=True, default=str)
result = ss.get("result")
if result and result["sig"] != signature:
    result = None  # sélection modifiée depuis l'extraction : on revient à l'état « à lancer »


def territoire_from_zone():
    """Zone validée -> Territoire (None = France entière, sans découpage). Les éléments
    viennent du navigateur : seuls les types connus sont acceptés, coordonnées castées."""
    if any(p.get("type") == "france" for p in picked):
        return None
    parts = []
    for p in picked:
        kind = p.get("type")
        if kind == "rect":
            bb = p.get("bb") or {}
            parts.append(territoire.from_bbox(float(bb["xmin"]), float(bb["ymin"]), float(bb["xmax"]), float(bb["ymax"])))
        elif kind in ("region", "departement", "commune"):
            parts.append(territoire.resolve_code(kind, str(p.get("code", ""))))
    return territoire.union(parts)


with st.container(key="step_recap"):
    st.markdown(
        f"""
        <p class="step-title" role="heading" aria-level="2">Récapitulatif</p>
        <dl class="recap">
          <dt>Zone</dt><dd class="{'' if zone_ok else 'mute'}">{esc(zone_label)}</dd>
          <dt>Données</dt><dd class="{'' if data_ok else 'mute'}">{esc(data_label)}</dd>
          <dt>Fichier</dt><dd>{FORMAT_SHORT[fmt]} · {CRS_SHORT[crs]}</dd>
        </dl>
        """,
        unsafe_allow_html=True,
    )
    if ss.tried and not ready:
        missing = []
        if not zone_ok:
            missing.append(("#ex-zone-anchor", "Étape 1 : valider la zone sélectionnée" if picked
                            else "Étape 1 : sélectionner puis valider une zone"))
        if not data_ok:
            missing.append(("#ex-donnees", "Étape 2 : au moins une classe de données"))
        items = "".join(f'<li><a href="{h}">{esc(l)}</a></li>' for h, l in missing)
        st.markdown(f'<div class="alert-error" role="alert"><p>Il manque encore :</p><ul>{items}</ul></div>',
                    unsafe_allow_html=True)
    if zone_ok and any(p.get("type") == "france" for p in picked):
        st.markdown(f'<p class="ex-hint">Toute la France, sans découpage : l’outil en ligne s’arrête au-delà de '
                    f"{fmt_int(MAX_FEATURES)} entités par extraction ; ajoutez des filtres pour les classes "
                    "volumineuses.</p>", unsafe_allow_html=True)

    if result is None:
        if st.button("Lancer l’extraction", type="primary", key="run", icon=":material/download:"):
            if not ready:
                ss.tried = True
                st.rerun()
            ss.tried = False
            bar = st.empty()
            status = st.empty()

            def show_progress(pct: float):
                bar.markdown(
                    f'<div class="pbar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{round(pct)}" '
                    f'aria-label="Progression de l’extraction"><div style="width:{pct:.0f}%"></div></div>',
                    unsafe_allow_html=True,
                )

            show_progress(0)
            errors, results = [], {}
            try:
                status.markdown("Préparation de la zone…")
                territoire_obj = territoire_from_zone()
            except Exception as exc:  # noqa: BLE001 - affiché à l'utilisateur
                st.error(f"Zone : {exc}")
                st.stop()
            n = len(selected)
            budget = MAX_FEATURES
            for i, cid in enumerate(selected):
                status.markdown(f"Extraction de **{esc(CLASSES[cid]['n'])}**… ({i + 1} sur {n})")
                try:
                    gdf = extract.extract_layer(
                        layers_catalog[cid], territoire_obj, crs=crs or None, filters=filters[cid],
                        max_features=budget,
                    )
                    results[cid] = gdf
                    budget -= len(gdf)
                except extract.TooManyFeatures as exc:
                    errors.append((
                        CLASSES[cid]["n"],
                        f"{exc} : trop volumineux pour l'outil en ligne (limite de {fmt_int(MAX_FEATURES)} entités "
                        "par extraction). Réduisez la zone ou ajoutez un filtre.",
                    ))
                except Exception as exc:  # noqa: BLE001 - on affiche l'erreur, on continue les autres classes
                    errors.append((CLASSES[cid]["n"], str(exc)))
                show_progress((i + 1) / n * 100)
            status.markdown("Préparation du fichier…")

            data = filename = None
            if results:
                with tempfile.TemporaryDirectory() as tmp:
                    out_path = extract.write_layers(results, Path(tmp), fmt=fmt)
                    if out_path.is_file():
                        data, filename = out_path.read_bytes(), out_path.name
                    else:
                        data, filename = _zip_dir_bytes(out_path), "extraction.zip"
            ss.result = {
                "sig": signature,
                "data": data,
                "filename": filename,
                "total": sum(len(g) for g in results.values()),
                "errors": errors,
                "preview": _build_preview({CLASSES[c]["n"]: g for c, g in results.items()}) if results else None,
                "label": f"{data_label} · {zone_label}.",
            }
            st.rerun()
    else:
        for name, msg in result["errors"]:
            st.error(f"{name} : {msg}")
        if result["data"] is None:
            st.warning("Aucune donnée extraite pour cette sélection.")
        else:
            st.markdown(
                f'<div class="alert-success" role="status"><p class="strong">Votre extraction est prête</p>'
                f'<p>{esc(result["label"])} {plural(result["total"], "entité", "entités")} au total.</p></div>',
                unsafe_allow_html=True,
            )
        with st.container(horizontal=True, gap="small", key="done_actions"):
            if result["data"] is not None:
                st.download_button(
                    f"Télécharger {result['filename']}",
                    data=result["data"],
                    file_name=result["filename"],
                    type="primary",
                    icon=":material/download:",
                    on_click="ignore",
                    key="download",
                )
            if st.button("Modifier ma sélection", key="restart"):
                ss.result = None
                st.rerun()

if result and result.get("preview"):
    preview = result["preview"]
    st.markdown('<p class="step-title preview-title" role="heading" aria-level="2">Aperçu cartographique</p>',
                unsafe_allow_html=True)
    shown = sum(len(g) for g in preview.values())
    if shown < result["total"]:
        st.caption(
            f"Aperçu limité à {shown} entité(s) sur {result['total']} (géométries simplifiées, échantillon "
            "par classe) — le fichier téléchargé contient toutes les entités. Décochez une classe dans la "
            "légende pour l'isoler."
        )
    map_ui.render_extraction_preview(preview, key="extraction_preview_map")

st.markdown(
    '<p class="page-foot">Sources : IGN — BD Topo®, Admin Express COG (Licence Ouverte Etalab 2.0). '
    "Parcours inspiré du prototype BD France de l’IGN ; outil indépendant, non officiel.</p>",
    unsafe_allow_html=True,
)
