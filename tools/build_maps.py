#!/usr/bin/env python3
"""
Build the place-level map under the home-page schematic from the thesis repository.

Writes the block between ``<!-- MAPS:BEGIN -->`` and ``<!-- MAPS:END -->`` in index.html and
the hover data to ``assets/data/legion-places.json``.

One dot per 1910 municipality of Bohemia, Moravia and Silesia that sent at least one
legionnaire or had one of the paper's three associations, every dot the same size (sizing
them by the number of legionnaires made the map harder to read; the counts are in the hover).
Five views: legionnaires per 1,000 inhabitants; the theatre and the Sokol unit coloured by
their year; the Czech cooperative (the paper's definitions, Section 3); and, by district, the
share of legionnaires recorded with an affiliation of the national core (the paper's measure
in the second exit, Section 6). A place without the view's measure is a grey dot drawn under
the coloured ones.

Sources, all in the thesis repository (default ``!!!CERGE/.Thesis/Legions``):

* ``data/final/covariates/birthplace_municipality_cz.parquet``: the 1910 register's
  municipalities, population, language, theatre (``muni_theatre_ever_certain``, as
  ``\\NMuniTheatre``) and cooperatives (the rule of ``utils.panels.identity.coop_columns``)
* ``data/final/covariates/sokol_municipality.parquet``: a Sokol unit standing before the war,
  founded in or before 1913 (as ``\\NMuniSokolWar``)
* ``data/final/persons/legionnaires_clean.parquet``: legionnaires, deserters and the
  affiliation each stated (the ``pol_*`` flags) by ``birth_municipality_settlement_id``, all
  fronts. The national core is the rule of ``utils.estimation.second_exit_national.groups``:
  a Sokol member or a man of the National Social or a national-liberal party, unless
  socialist (``coup_cohort.SOCIALIST``)
* ``data/final/geo/settlements_1910_geo.parquet``: the municipality's point

Geometry. The 1910 boundary shapefile the docs site draws from is not needed: the district
outlines are kept in ``tools/districts.json`` (taken once from the district map this map
replaced), and points are put on them with the docs site's projection (EPSG:3035, then
``(x - x0) * s``, ``(y1 - y) * s``), whose three numbers were fitted once on the 138 census
districts that are one political district each (median residual 1.3 units, about 1.3 km).

Caching. The data file's address and the stylesheet's link in index.html carry a hash of
their content, so a browser never pairs a new page with an old cached file.

Usage::

    python tools/build_maps.py [path/to/Legions]
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

SITE = Path(__file__).resolve().parents[1]
LEGIONS = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    SITE.parents[1] / "!!!CERGE" / ".Thesis" / "Legions"
DISTRICTS = SITE / "tools" / "districts.json"

#: EPSG:3035 metres → map units, fitted against the district outlines (see the docstring)
PROJ_S, PROJ_X, PROJ_Y = 9.73844812e-04, -4356.21832, 3030.59445
#: the one dot size used for every place, in map units (about 1 km)
DOT = 1.45
COOP_THRESHOLD = 0.05            # utils.recheck.coop_language.THRESHOLD
TABS = ["Legionnaires", "Theatre", "Sokol", "Czech cooperative", "National core"]
NAVY = "#003657"
#: the colour scales: (lower bound of each bin, label, colour); a place falls in the last bin
#: whose bound it reaches. Legionnaires per 1,000 inhabitants darken with the rate; the
#: associations' years go from dark (early) to light (late), at the paper's milestones for
#: the theatre (1848, the law on association of 1867). The light ends are kept well off the
#: cream page and off the grey of the empty places.
RATE_BINS = [(0, "under 5", "#9cb7cc"), (5, "5–10", "#6f97b6"), (10, "10–15", "#46769c"),
             (15, "15–20", "#24557c"), (20, "20–30", "#003657"), (30, "30 and more", "#040b32")]
THEATRE_BINS = [(0, "by 1848", "#040b32"), (1849, "1849–67", "#003657"), (1868, "1868–89", "#2f6690"),
                (1890, "1890–1904", "#5b8db3"), (1905, "1905–13", "#8fb3cf")]
SOKOL_BINS = [(0, "1862–89", "#5e1019"), (1890, "1890–97", "#ae2f3c"), (1898, "1898–1904", "#d22d40"),
              (1905, "1905–09", "#e3697a"), (1910, "1910–13", "#eb97a2")]
#: the national core's share of a district's legionnaires, per cent; a district with fewer
#: legionnaires than CORE_MIN is grey (a share of a handful of men says little)
CORE_BINS = [(0, "under 5%", "#c9d8e4"), (5, "5\u201310%", "#9cb7cc"), (10, "10\u201315%", "#6f97b6"),
             (15, "15\u201320%", "#46769c"), (20, "20\u201325%", "#24557c"), (25, "25% and more", "#040b32")]
CORE_MIN = 50
#: a place with fewer inhabitants is drawn faded in the Legionnaires view: there one or two
#: men make a rate as high as a real hotspot's (the author, 17 Dec 2026: "Fade small places")
SMALL_POP = 300
#: the cities named on the map, for orientation (the author, 17 Dec 2026: "Five city labels"):
#: settlement id -> (label, which side of the point the label sits on)
CITIES = {"praha:1": ("Praha", "end"), "brno:1": ("Brno", "start"), "plzen:1": ("Plzeň", "end"),
          "moravska-ostrava:1": ("Ostrava", "end"), "olomouc:1": ("Olomouc", "start")}
LABEL_SIZE = 17                  # map units at the full view; the script keeps it constant on screen
SOCIALIST = ("pol_soc_dem", "pol_dtj", "pol_odbory", "pol_anarchist")      # coup_cohort.SOCIALIST
NATIONAL = ("pol_sokol", "pol_nar_soc", "pol_nar_dem")
#: words kept in lower case inside a place name ("Babice u Rosic", "Nové Město pod Smrkem")
SMALL_WORDS = {"u", "v", "ve", "na", "nad", "pod", "při", "za", "ze", "z", "k", "ku",
               "s", "se", "o", "mezi", "před", "bei", "an", "der", "am", "im", "in"}


def bin_of(v, bins) -> int | None:
    """1-based bin of *v* (the last whose lower bound it reaches); None for a missing value
    or one below the first bound."""
    if v is None or pd.isna(v):
        return None
    hits = [i for i, (lo, _l, _c) in enumerate(bins, 1) if v >= lo]
    return max(hits) if hits else None


def czech_coop(m: pd.DataFrame) -> pd.Series:
    """The paper's Czech cooperative: printed as Czech, or printed with no language where
    under 5% spoke another language than the majority's, and the majority is Czech."""
    n = lambda c: pd.to_numeric(m[c], errors="coerce").fillna(0)           # noqa: E731
    sp = pd.DataFrame({k: n(f"muni_lang_{k}") for k in ("czech", "german", "polish")})
    tot = sp.sum(axis=1)
    major = sp.idxmax(axis=1).where(tot > 0)
    homog = (1 - sp.max(axis=1) / tot.where(tot > 0)) < COOP_THRESHOLD
    czech = n("muni_n_coop_lang_czech") + n("muni_n_coop_lang_not_stated").where(
        homog & major.eq("czech"), 0)
    return czech > 0


def load() -> pd.DataFrame:
    sys.path.insert(0, str(LEGIONS))
    from utils.parsing.spatial import laea_forward          # noqa: E402

    m = pd.read_parquet(LEGIONS / "data/final/covariates/birthplace_municipality_cz.parquet")
    m = m.set_index("municipality_settlement_id")
    out = pd.DataFrame(index=m.index)
    out["okres"] = m["okres_id"]
    out["pop"] = m["muni_pop_total"]
    out["czech"] = m["muni_lang_czech_share"]
    out["theatre"] = m["muni_theatre_ever_certain"].fillna(False).astype(bool)
    out["theatre_year"] = m["muni_theatre_first_year_certain"]
    out["coop"] = czech_coop(m)

    sk = pd.read_parquet(LEGIONS / "data/final/covariates/sokol_municipality.parquet") \
        .set_index("municipality_settlement_id")
    sk = sk[sk["sokol_prewar"].fillna(False).astype(bool) & (sk["sokol_year"] <= 1913)]
    out["sokol"] = out.index.isin(sk.index)
    out["sokol_year"] = sk["sokol_year"].reindex(out.index)

    leg = pd.read_parquet(LEGIONS / "data/final/persons/legionnaires_clean.parquet",
                          columns=["birth_municipality_settlement_id", "deserted", "pol_recorded",
                                   *SOCIALIST, *NATIONAL])
    yes = lambda c: leg[c].astype("boolean").fillna(False).to_numpy(bool)   # noqa: E731
    leg["d"] = yes("deserted")
    leg["rec"] = yes("pol_recorded")
    leg["soc"] = leg["rec"] & np.logical_or.reduce([yes(c) for c in SOCIALIST])
    leg["core"] = leg["rec"] & ~leg["soc"] & np.logical_or.reduce([yes(c) for c in NATIONAL])
    g = leg.groupby("birth_municipality_settlement_id").agg(
        n=("d", "size"), d=("d", "sum"), rec=("rec", "sum"), soc=("soc", "sum"), core=("core", "sum"))
    for c in ("n", "d", "rec", "soc", "core"):
        out[c] = g[c].reindex(out.index).fillna(0).astype(int)

    geo = pd.read_parquet(LEGIONS / "data/final/geo/settlements_1910_geo.parquet",
                          columns=["settlement_id", "cs_name", "lat", "lon"]) \
        .drop_duplicates("settlement_id").set_index("settlement_id")
    out["name"] = geo["cs_name"].reindex(out.index).fillna(pd.Series(out.index, out.index))
    lat, lon = geo["lat"].reindex(out.index), geo["lon"].reindex(out.index)
    ok = lat.notna() & lon.notna()
    x, y = laea_forward(lon[ok].to_numpy(float), lat[ok].to_numpy(float))
    out.loc[ok, "x"] = x * PROJ_S + PROJ_X
    out.loc[ok, "y"] = -y * PROJ_S + PROJ_Y

    dist = pd.read_parquet(LEGIONS / "data/final/geo/districts_1910.parquet",
                           columns=["okres_code", "okres_cs"]).drop_duplicates("okres_code")
    code = dist["okres_code"].str.split("-").map(lambda p: int(p[0]) * 1000 + int(p[1]))
    out["okres_cs"] = out["okres"].map(dict(zip(code, dist["okres_cs"])))
    out.attrs["okres_names"] = dict(zip(code, dist["okres_cs"]))

    print(f"register municipalities {len(out):,}: theatre {out.theatre.sum():,}, "
          f"Sokol {out.sokol.sum():,}, Czech cooperative {out.coop.sum():,}; "
          f"legionnaires {out.n.sum():,} in {(out.n > 0).sum():,} places, "
          f"deserters {out.d.sum():,} in {(out.d > 0).sum():,}; no point {(~ok).sum():,}")
    return out


def title(s: str) -> str:
    """ABERTAMY → Abertamy; BABICE U ROSIC → Babice u Rosic."""
    parts = re.split(r"(\s+)", str(s).lower())
    return "".join(w if k > 0 and w in SMALL_WORDS
                   else re.sub(r"[^\W\d_]+", lambda m: m.group(0).capitalize(), w)
                   for k, w in enumerate(parts))


def write_atomic(path: Path, text: str) -> None:
    """Write through a temporary file and a rename, so a crash never leaves half a file."""
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    # Dropbox (or an editor) can hold the target for a moment on Windows: retry briefly
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def outlines(index_html: str) -> tuple[dict[int, str], str]:
    """The district outlines by district id (okres_id) and the frontier, from
    tools/districts.json. If that file is missing it is made once from the outlines inside
    index.html (this script's block, or the district map's before it), so the page is never
    the only copy."""
    if DISTRICTS.exists():
        d = json.loads(DISTRICTS.read_text(encoding="utf-8"))
        shapes, frame = {int(k): v for k, v in d["districts"].items()}, d["frame"]
    else:
        b = re.search(r"<!-- MAPS:BEGIN.*?<!-- MAPS:END -->", index_html, flags=re.S).group(0)
        g = re.search(r'<g class="pm-shares"[^>]*>(.*?)</g>', b, flags=re.S)
        f = re.search(r'<path class="pm-frame"[^>]*?\sd="([^"]+)"', b)
        if g and f:
            shapes = {int(k): v for k, v in re.findall(r'<path[^>]*?data-id="(\d+)"[^>]*?\sd="([^"]+)"', g.group(1))}
            frame = f.group(1)
        else:
            found = dict(re.findall(r'<path id="mp(\w+)" d="([^"]+)"', b))
            frame = found.pop("frame", None)
            shapes = {int(k): v for k, v in found.items()}
        if frame is None:
            raise SystemExit("no tools/districts.json and no outlines in index.html to take it from")
        write_atomic(DISTRICTS, json.dumps({"frame": frame, "districts": {str(k): v for k, v in shapes.items()}},
                                           separators=(",", ":")))
        print(f"wrote {DISTRICTS.name} from index.html")
    if len(shapes) < 100:                     # 148 census districts; fewer means a bad read
        raise SystemExit(f"only {len(shapes)} district outlines: check {DISTRICTS.name}")
    return shapes, frame


def district_of(p: pd.DataFrame, shapes: dict[int, str]) -> pd.Series:
    """Each place's district among the outlines: its own okres where that has an outline;
    a statutory town (Brno, Plzeň, ...), whose okres has none, goes to the outline its point
    falls in."""
    from matplotlib.path import Path as MPath
    own = p["okres"].where(p["okres"].isin(shapes.keys()))
    rest = own.isna() & p["x"].notna()
    if rest.any():
        pts = p.loc[rest, ["x", "y"]].to_numpy(float)
        hit = pd.Series(np.nan, index=p.index[rest])
        for k, d in shapes.items():
            for ring in re.split(r"(?=M)", d):
                xy = [tuple(map(float, q.split(","))) for q in re.findall(r"-?[\d.]+,-?[\d.]+", ring)]
                if len(xy) < 3:
                    continue
                inside = MPath(xy).contains_points(pts)
                hit[inside & hit.isna().to_numpy()] = k
        own[rest] = hit
    return own


def classes(r: dict) -> str:
    """The circle's classes: its bin in each view (l, t, s), c for a Czech cooperative,
    z for a place without legionnaires. A theatre or Sokol without a year gets tu / su."""
    c = []
    if r["n"] > 0 and not pd.isna(r["pop"]) and r["pop"] > 0:
        c.append(f"l{bin_of(r['n'] / r['pop'] * 1000, RATE_BINS)}")
        if r["pop"] < SMALL_POP:
            c.append("sm")
    if r["theatre"]:
        b = bin_of(r["theatre_year"], THEATRE_BINS)
        c.append(f"t{b}" if b else "tu")
    if r["sokol"]:
        b = bin_of(r["sokol_year"], SOKOL_BINS)
        c.append(f"s{b}" if b else "su")
    if r["coop"]:
        c.append("c")
    if r["n"] == 0:
        c.append("z")
    return " ".join(c)


def main() -> None:
    p = load()
    names = p.attrs["okres_names"]
    keep = p["x"].notna() & ((p["n"] > 0) | p["theatre"] | p["sokol"] | p["coop"])
    unplaced = int((p["x"].isna() & (p["n"] > 0)).sum()), int(p.loc[p["x"].isna(), "n"].sum())
    full = p                                  # every placed and unplaced place, for the district counts
    p = p[keep].copy()
    p["cls"] = [classes(r) for r in p.to_dict("records")]
    # drawing order for the first view: the places without a rate under the coloured ones;
    # the script reorders the two layers for the other views
    p["coloured"] = p["cls"].str.contains(r"(?:^| )l\d") & ~p["cls"].str.contains(r"(?:^| )sm(?: |$)")
    p = p.sort_values(["coloured", "name"])
    p["i"] = range(len(p))

    idx = SITE / "index.html"
    s = idx.open(encoding="utf-8", newline="").read()
    old = re.search(r"<!-- MAPS:BEGIN.*?<!-- MAPS:END -->", s, flags=re.S)
    if not old:
        raise SystemExit("index.html has no MAPS:BEGIN / MAPS:END markers")
    shapes, frame = outlines(s)
    full = full.assign(dist=district_of(full, shapes))
    dg = full.groupby("dist")[["n", "rec", "core", "soc"]].sum()
    dids = sorted(shapes)
    drows, dcls = [], []
    for k in dids:
        n, rec, core, soc = (int(dg.at[k, c]) if k in dg.index else 0 for c in ("n", "rec", "core", "soc"))
        drows.append([str(names.get(k, "")), n, rec, core, soc])
        dcls.append(f"k{bin_of(core / n * 100, CORE_BINS)}" if n >= CORE_MIN else "kx")
    n_core_all = int(full["core"].sum()); n_rec_all = int(full["rec"].sum())
    xy = np.array([tuple(map(float, q.split(","))) for q in re.findall(r"-?[\d.]+,-?[\d.]+", frame)])
    (x0, y0), (x1, y1) = xy.min(0) - 2, xy.max(0) + 2
    vb = f"{x0:g} {y0:g} {x1 - x0:g} {y1 - y0:g}"

    # the fills of each view, here and not in site.css, since the bins are set here
    edge, edge_red = "rgba(4,11,50,.3)", "rgba(94,16,25,.35)"
    rules = [f".v0 .pm-places .l{i}{{fill:{col};stroke:{edge}}}" for i, (*_x, col) in enumerate(RATE_BINS, 1)]
    rules += [".v0 .pm-places .sm{fill-opacity:.4;stroke-opacity:.35}"]
    rules += [f".v1 .pm-places .t{i}{{fill:{col};stroke:{edge}}}" for i, (*_x, col) in enumerate(THEATRE_BINS, 1)]
    rules += [f".v1 .pm-places .tu{{fill:{NAVY};stroke:{edge}}}"]
    rules += [f".v2 .pm-places .s{i}{{fill:{col};stroke:{edge_red}}}" for i, (*_x, col) in enumerate(SOKOL_BINS, 1)]
    rules += [f".v2 .pm-places .su{{fill:#ae2f3c;stroke:{edge_red}}}"]
    rules += [f".v3 .pm-places .c{{fill:{NAVY};stroke:{edge}}}"]
    rules += [f".v4 .pm-shares .k{i}{{fill:{col}}}" for i, (*_x, col) in enumerate(CORE_BINS, 1)]
    style = "<style>" + "".join(rules) + "</style>"

    def ramp(v: int, bins, unit: str) -> str:
        return (f'<span class="pm-sw pm-ramp{" off" if v else ""}" data-v="{v}"><span class="pm-unit">{unit}</span>'
                + "".join(f'<span class="pm-step"><i style="background:{col}"></i>{lab}</span>'
                          for _lo, lab, col in bins) + "</span>")
    keys_html = (ramp(0, RATE_BINS, "Colour: legionnaires per 1,000 inhabitants")
                 + f'<span class="pm-sw pm-sw--faint" data-v="0"><i></i>faded: under {SMALL_POP} inhabitants, where one or two men make a high rate</span>'
                 + ramp(1, THEATRE_BINS, "Colour: Czech amateur theatre first recorded")
                 + ramp(2, SOKOL_BINS, "Colour: Sokol unit founded")
                 + '<span class="pm-sw pm-sw--on off" data-v="3"><i></i>had a Czech cooperative in 1910</span>'
                 + '<span class="pm-sw pm-sw--off off" data-v="1 2 3"><i></i>no association before the war</span>'
                 + ramp(4, CORE_BINS, "Colour: share of the district's legionnaires recorded in the national core")
                 + f'<span class="pm-sw pm-sw--few off" data-v="4"><i></i>fewer than {CORE_MIN} legionnaires</span>')
    labels = [f"Map of the Czech lands, one dot per 1910 municipality, {t}" for t in (
        "coloured by legionnaires per 1,000 inhabitants",
        "coloured by the year a Czech amateur theatre was first recorded",
        "coloured by the year a Sokol unit was founded",
        "marking the places with a Czech cooperative in 1910",
        "with each district coloured by the share of its legionnaires recorded in the national core")]

    circles = "".join(f'<circle cx="{r.x:.1f}" cy="{r.y:.1f}" r="{DOT:.2f}"'
                      + (f' class="{r.cls}"' if r.cls else "") + "/>" for r in p.itertuples())
    found = [k for k in CITIES if k in p.index]
    if len(found) != len(CITIES):
        raise SystemExit(f"cities without a point: {sorted(set(CITIES) - set(found))}")
    labels_svg = "".join(
        f'<text x="{p.at[k, "x"] + (-4 if a == "end" else 4):.1f}" y="{p.at[k, "y"] - 3:.1f}" '
        f'text-anchor="{a}">{name}</text>' for k, (name, a) in CITIES.items())
    shares = "".join(f'<path class="{c}" data-id="{k}" d="{shapes[k]}"/>' for k, c in zip(dids, dcls))

    # hover data, by circle index: name, okres, pop, Czech %, theatre year (0 = recorded,
    # year unknown; null = none), Sokol year, Czech coop 0/1, legionnaires
    def yr(flag, v):
        return None if not flag else (0 if pd.isna(v) else int(v))
    rows = [[title(r.name), "" if pd.isna(r.okres_cs) else str(r.okres_cs),
             None if pd.isna(r.pop) else int(r.pop),
             None if pd.isna(r.czech) else round(float(r.czech) * 100),
             yr(r.theatre, r.theatre_year), yr(r.sokol, r.sokol_year), int(r.coop),
             int(r.n)] for r in p.itertuples()]
    data = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    data_url = f"/assets/data/legion-places.json?v={short_hash(data)}"

    tabs = "".join(f'<button type="button" class="map-tab" data-v="{i}" '
                   f'aria-pressed="{"true" if i == 0 else "false"}">{t}</button>'
                   for i, t in enumerate(TABS))

    # the note's shares are over the same placed legionnaires as its headline count
    n_places, n_leg = len(p), int(p["n"].sum())
    n_core, n_rec = int(p["core"].sum()), int(p["rec"].sum())
    script = (SITE / "tools" / "map.js").read_text(encoding="utf-8").strip("\n")
    block = f"""<!-- MAPS:BEGIN — generated by tools/build_maps.py; edit the script, not this block -->
          <figure class="maps-figure">
            <p class="chart-title">Where the legionnaires came from</p>
            <p class="chart-sub">Czech lands, {n_places:,} municipalities of 1910</p>
            <div class="map-tabs" role="group" aria-label="Map view" hidden>{tabs}</div>
            <div class="map-wrap">
              <svg class="map placemap v0" viewBox="{vb}" data-vb="{vb}" data-src="{data_url}" data-n="{n_places}"
                   data-labels='{json.dumps(labels, ensure_ascii=False)}'
                   data-districts='{json.dumps(drows, ensure_ascii=False, separators=(",", ":"))}'
                   role="img" aria-label="{labels[0]}">{style}
                <g class="pm-shares" fill="none" stroke="#d8d4ca" stroke-width="0.3">{shares}</g><path class="pm-frame" d="{frame}" fill="none" stroke="#6b6b6b" stroke-width="0.6"/>
                <g class="pm-places" fill="#d4d1c8">{circles}</g>
                <g class="pm-labels" font-size="{LABEL_SIZE}" aria-hidden="true">{labels_svg}</g>
                <circle class="pm-hl off" r="0"/></svg>
              <div class="map-zoom" hidden><button type="button" data-z="in" aria-label="Zoom in">+</button><button type="button" data-z="out" aria-label="Zoom out">&minus;</button><button type="button" data-z="reset" aria-label="Reset the view">&#8634;</button></div>
              <p class="map-hint" aria-hidden="true"></p>
            </div>
            <div class="pm-legend">
              <span class="pm-key"><span class="pm-sw pm-dotnote" data-v="0 1 2 3"><span class="pm-unit">Each dot is a municipality of 1910</span></span>
                {keys_html}</span>
            </div>
            <figcaption class="chart-readout maps-readout">
              <span class="chart-when">Hover a place</span>
              <span class="chart-vals"></span>
            </figcaption>
            <span class="pm-sr" aria-live="polite"></span>
            <p class="maps-note">{n_leg:,} legionnaires of all fronts linked to their municipality of birth; {unplaced[1]:,} more
              were born in {unplaced[0]:,} municipalities without a point.
              Associations as defined in the paper. National core: a Sokol member or a man of
              the National Social or a national-liberal party, as the Legions' register records his affiliation (one in
              {round(n_leg / n_core):d} legionnaires; {n_rec / n_leg:.0%} have any affiliation recorded).
              <span class="pm-howto" hidden>Zoom with the buttons, Ctrl + scroll or a pinch; drag to move.</span>
              <a href="https://tomashaufer3.github.io/legions-docs/#descriptives" target="_blank" rel="noopener">More
              maps in the project documentation</a>.</p>
          </figure>

          <script>
{script}
          </script>
          <!-- MAPS:END -->"""

    if "\r\n" in s:
        block = block.replace("\n", "\r\n")
    new = s[:old.start()] + block + s[old.end():]
    # the stylesheet's address carries a hash of its content, so a new map never meets an
    # old cached site.css
    css = (SITE / "assets" / "css" / "site.css").read_text(encoding="utf-8")
    new, k = re.subn(r'href="/assets/css/site\.css(?:\?v=\w+)?"',
                     f'href="/assets/css/site.css?v={short_hash(css)}"', new)
    if k != 1:
        raise SystemExit(f"expected one site.css link in index.html, found {k}")
    data_dir = SITE / "assets" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    # both files are complete before either replaces its old version; the data go first,
    # and the page's length check catches the moment between the two
    write_atomic(data_dir / "legion-places.json", data)
    write_atomic(idx, new)
    print(f"{int(p['cls'].str.contains(r'(?:^| )sm(?: |$)').sum()):,} places faded (under {SMALL_POP} inhabitants); "
          f"{n_places:,} places, {len(shapes)} districts ({dcls.count('kx')} with fewer than {CORE_MIN} legionnaires; "
          f"national core {n_core_all:,} of {int(full['n'].sum()):,}, unassigned "
          f"{int(full.loc[full['dist'].isna(), 'n'].sum()):,}), "
          f"block {len(block) / 1000:.0f} kB, data {len(data.encode()) / 1000:.0f} kB; "
          f"not placed: {unplaced[0]:,} places, {unplaced[1]:,} legionnaires")


if __name__ == "__main__":
    main()
