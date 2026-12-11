#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sci_figure.py  v1.0.0  —  source-bound scientific schematic builder.

Pipeline:  materials -> evidence (sources) -> figure model (JSON)
           -> layered editable SVG  ->  PDF / PNG exports  ->  checks  ->  result.json

Subcommands
  new       Write a skeleton model.json for a case directory.
  build     model.json -> figure.svg (+ figure.pdf, figure.png) + validation.json
            + export_report.json.  One command does layout, rendering, export and checks.
  validate  Validate an existing model.json (schema, traceability, legend/data mapping).
  export    Convert an existing SVG to PDF/PNG and check the exports.
  result    Compose result.json from model + validation + export report.
  inspect   List layers, groups, text and image elements of an existing SVG.
  edit      Apply targeted, source-preserving edits to an existing SVG and write
            a change record (edit_report.json).

Only the Python standard library is required to render SVG.  Exports use
cairosvg when importable, otherwise a built-in reportlab (PDF) / Pillow (PNG)
backend that re-draws the same primitives.  Nothing is rasterised inside the SVG.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import math
import os
import re
import sys
import struct
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
import zlib

VERSION = "1.1.0"
SCHEMA = "sci-figure-model/v1"
PT = 0.35277778  # mm per point

RELATION_TYPES = {
    # type: {head, dash, meaning}
    "activation":     {"head": "arrow", "dash": None,     "meaning": "positive effect, causal direction from -> to"},
    "inhibition":     {"head": "tbar",  "dash": None,     "meaning": "negative effect (T-bar at the inhibited target), from -> to"},
    "binding":        {"head": "none",  "dash": None,     "meaning": "physical interaction, no direction"},
    "association":    {"head": "none",  "dash": "dotted",  "meaning": "correlation / unspecified link, no direction"},
    "sequence":       {"head": "arrow", "dash": None,      "meaning": "process order (step from happens before step to)"},
    "transformation": {"head": "arrow", "dash": None,      "meaning": "from is converted / transported into to"},
    "regulates":      {"head": "arrow", "dash": "dotted",  "meaning": "direction known, mechanism unspecified"},
    "uncertain":      {"head": "arrow", "dash": "dashed",  "meaning": "proposed / hypothesised, not demonstrated"},
}
NODE_SHAPES = {"protein": "round", "gene": "round", "molecule": "round", "cell": "round",
               "process": "rect", "step": "rect", "sample": "rect", "condition": "diamond",
               "dataset": "rect", "other": "round"}
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#8C6D31", "#5D6D7E"]
STYLE = {"ink": "#1A1A1A", "box_fill": "#FFFFFF", "box_stroke": "#1A1A1A", "box_sw": 0.6,
         "comp_fill": "#F3F3F3", "comp_stroke": "#6B6B6B", "comp_sw": 0.5, "grid": "#D9D9D9",
         "font": "Arial, Helvetica, sans-serif"}


# ----------------------------------------------------------------------------- utils
def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def dump_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)


def read_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


class Fail(Exception):
    pass


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"[\s\u3000\-–—_/,;:()'\"\[\]·.]", "", s)
    return s


# ----------------------------------------------------------------------------- text metrics
_NARROW = set("iljt.,;:'|!()[]/ ")
_WIDE = set("mwMW@%")


def char_w(ch):
    o = ord(ch)
    if o >= 0x2E80:
        return 1.0
    if ch in _NARROW:
        return 0.32
    if ch in _WIDE:
        return 0.85
    if ch.isupper():
        return 0.68
    return 0.56


def text_w(s, size_pt):
    return sum(char_w(c) for c in s) * size_pt * PT


def wrap(text, size_pt, max_w_mm):
    """Greedy wrap: by words when spaces exist, otherwise by characters (CJK)."""
    text = str(text)
    if text_w(text, size_pt) <= max_w_mm:
        return [text]
    tokens = text.split(" ") if " " in text else list(text)
    lines, cur = [], ""
    for tok in tokens:
        cand = tok if not cur else cur + (" " if " " in text else "") + tok
        if text_w(cand, size_pt) <= max_w_mm or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = tok
    if cur:
        lines.append(cur)
    return lines


# ----------------------------------------------------------------------------- primitives
class Canvas:
    """Collects backend-independent drawing primitives (all units mm, font sizes pt)."""

    def __init__(self, width, height, font_family):
        self.w, self.h, self.font = width, height, font_family
        self.layers = []      # list of (id, label, [prims])
        self.cur = None

    def layer(self, lid, label):
        self.cur = []
        self.layers.append((lid, label, self.cur))

    def add(self, **p):
        p.setdefault("id", None)
        self.cur.append(p)

    def rect(self, x, y, w, h, fill="none", stroke=None, sw=0.5, rx=0, dash=None, id=None, data=None):
        self.add(op="rect", x=x, y=y, w=w, h=h, fill=fill, stroke=stroke, sw=sw, rx=rx, dash=dash, id=id, data=data)

    def line(self, x1, y1, x2, y2, stroke="#000", sw=0.5, dash=None, id=None, data=None):
        self.add(op="line", x1=x1, y1=y1, x2=x2, y2=y2, stroke=stroke, sw=sw, dash=dash, id=id, data=data)

    def path(self, d, stroke="#000", sw=0.5, dash=None, fill="none", id=None, data=None):
        self.add(op="path", d=d, stroke=stroke, sw=sw, dash=dash, fill=fill, id=id, data=data)

    def polygon(self, pts, fill="#000", stroke=None, sw=0.3, id=None, data=None):
        self.add(op="polygon", pts=pts, fill=fill, stroke=stroke, sw=sw, id=id, data=data)

    def circle(self, cx, cy, r, fill="none", stroke="#000", sw=0.5, id=None, data=None):
        self.add(op="circle", cx=cx, cy=cy, r=r, fill=fill, stroke=stroke, sw=sw, id=id, data=data)

    def text(self, x, y, text, size, anchor="start", weight="normal", italic=False, fill="#000", id=None,
             rotate=None, data=None):
        self.add(op="text", x=x, y=y, text=text, size=size, anchor=anchor, weight=weight, italic=italic, fill=fill,
                 id=id, rotate=rotate, data=data)


def _dash_attr(dash):
    return {"dotted": "0.3,0.9", "dashed": "2.2,1.4", "longdash": "4,1.5"}.get(dash or "", None)


def write_svg(canvas, path, title, meta):
    NS = "http://www.w3.org/2000/svg"
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<svg xmlns="{NS}" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
             f'width="{canvas.w:.2f}mm" height="{canvas.h:.2f}mm" viewBox="0 0 {canvas.w:.2f} {canvas.h:.2f}" '
             f'version="1.1" font-family="{escape(STYLE["font"])}">',
             f'  <title>{escape(title)}</title>',
             f'  <metadata>{escape(json.dumps(meta, ensure_ascii=False))}</metadata>']
    for lid, label, prims in canvas.layers:
        lines.append(f'  <g id="layer-{lid}" inkscape:groupmode="layer" inkscape:label="{escape(label)}">')
        for p in prims:
            lines.append("    " + svg_prim(p))
        lines.append("  </g>")
    lines.append("</svg>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def svg_prim(p):
    op = p["op"]
    attrs = []
    if p.get("id"):
        attrs.append(f'id="{escape(p["id"])}"')
    if p.get("data"):
        attrs.append(f'data-source="{escape(p["data"])}"')
    stroke = p.get("stroke")
    if stroke:
        attrs.append(f'stroke="{stroke}" stroke-width="{p["sw"]:.3f}" stroke-linecap="butt"')
        d = _dash_attr(p.get("dash"))
        if d:
            attrs.append(f'stroke-dasharray="{d}"')
    if op == "rect":
        rx = f' rx="{p["rx"]:.2f}"' if p.get("rx") else ""
        fill = p.get("fill") or "none"
        return f'<rect x="{p["x"]:.2f}" y="{p["y"]:.2f}" width="{p["w"]:.2f}" height="{p["h"]:.2f}" fill="{fill}"{rx} {" ".join(attrs)}/>'
    if op == "line":
        return (f'<line x1="{p["x1"]:.2f}" y1="{p["y1"]:.2f}" x2="{p["x2"]:.2f}" y2="{p["y2"]:.2f}" '
                f'{" ".join(attrs)}/>')
    if op == "path":
        return f'<path d="{p["d"]}" fill="{p.get("fill") or "none"}" {" ".join(attrs)}/>'
    if op == "polygon":
        pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in p["pts"])
        return f'<polygon points="{pts}" fill="{p["fill"]}" {" ".join(attrs)}/>'
    if op == "circle":
        return (f'<circle cx="{p["cx"]:.2f}" cy="{p["cy"]:.2f}" r="{p["r"]:.2f}" fill="{p.get("fill") or "none"}" '
                f'{" ".join(attrs)}/>')
    if op == "text":
        extra = f' font-size="{p["size"]}" text-anchor="{p["anchor"]}" fill="{p["fill"]}"'
        if p.get("weight") and p["weight"] != "normal":
            extra += f' font-weight="{p["weight"]}"'
        if p.get("italic"):
            extra += ' font-style="italic"'
        if p.get("rotate") is not None:
            extra += f' transform="rotate({p["rotate"]} {p["x"]:.2f} {p["y"]:.2f})"'
        return f'<text x="{p["x"]:.2f}" y="{p["y"]:.2f}"{extra} xml:space="preserve" {" ".join(attrs)}>{escape(str(p["text"]))}</text>'
    raise Fail(f"unknown primitive {op}")


# ----------------------------------------------------------------------------- model
def load_model(path):
    model = read_json(path)
    if model.get("schema") != SCHEMA:
        raise Fail(f"model.schema must be {SCHEMA}")
    for key in ("case_id", "entities", "relations", "sources"):
        if key not in model:
            raise Fail(f"model is missing required field '{key}'")
    model.setdefault("compartments", [])
    model.setdefault("chart", None)
    model.setdefault("notes", [])
    model.setdefault("uncertainty", [])
    model.setdefault("human_confirmed", [])
    model.setdefault("change_records", [])
    model.setdefault("materials", [])
    fig = model.setdefault("figure", {})
    fig.setdefault("id", "Figure 1")
    fig.setdefault("title", "")
    fig.setdefault("width_mm", 183)
    fig.setdefault("height_mm", 110)
    fig.setdefault("font_size_pt", 7)
    fig.setdefault("font_family", STYLE["font"])
    fig.setdefault("show_notes", False)
    fig.setdefault("preset", "generic")
    model["_path"] = os.path.abspath(path)
    return model


def src_ids(model, elem):
    refs = elem.get("source") or elem.get("sources") or []
    if isinstance(refs, str):
        refs = [refs]
    return refs


# ----------------------------------------------------------------------------- validation (model)
def validate_model(model):
    errors, warnings, checks = [], [], []

    ids = [e["id"] for e in model["entities"]]
    if len(ids) != len(set(ids)):
        errors.append("duplicate entity ids")
    byid = {e["id"]: e for e in model["entities"]}
    if not model["entities"]:
        errors.append("no entities")
    cids = [c["id"] for c in model["compartments"]]
    if len(cids) != len(set(cids)):
        errors.append("duplicate compartment ids")
    rids = [r["id"] for r in model["relations"]]
    if len(rids) != len(set(rids)):
        errors.append("duplicate relation ids")

    # sources must have material + locator + quote
    sources = model["sources"]
    if isinstance(sources, list):
        sources = {s.get("id", f"S{i+1}"): s for i, s in enumerate(sources)}
        model["sources"] = sources
    for sid, s in sources.items():
        if not s.get("locator"):
            errors.append(f"source {sid} has no locator (page/section/line)")
        if not s.get("quote"):
            errors.append(f"source {sid} has no verbatim quote")
        if not s.get("material"):
            warnings.append(f"source {sid} has no material reference")
    quotes = [norm(s.get("quote", "")) for s in sources.values()]
    allq = "".join(quotes)

    # entities
    for e in model["entities"]:
        refs = src_ids(model, e)
        if not refs:
            errors.append(f"entity {e['id']} has no source")
        for r in refs:
            if r not in sources:
                errors.append(f"entity {e['id']} cites unknown source {r}")
        if not str(e.get("label", "")).strip():
            errors.append(f"entity {e['id']} has empty label")
        own = "".join(norm(sources[r].get("quote", "")) for r in refs if r in sources)
        if own and norm(e["label"]) not in own:
            warnings.append(f"entity {e['id']} label '{e['label']}' not found verbatim in its cited quote "
                            f"(paraphrase needs human confirmation)")
        if e.get("kind") not in NODE_SHAPES:
            warnings.append(f"entity {e['id']} has unknown kind '{e.get('kind')}' (rendered as box)")

    # compartments: members must exist, must be nested or disjoint
    for c in model["compartments"]:
        if not c.get("label"):
            errors.append(f"compartment {c['id']} has no label")
        for m in c.get("members", []):
            if m not in byid:
                errors.append(f"compartment {c['id']} refers to unknown entity {m}")
        refs = src_ids(model, c)
        if not refs:
            errors.append(f"compartment {c['id']} has no source")
        own = "".join(norm(sources[r].get("quote", "")) for r in refs if r in sources)
        if own and norm(c["label"]) not in own:
            warnings.append(f"compartment {c['id']} label '{c['label']}' not found verbatim in its cited quote")

    # relations
    used_types = set()
    for r in model["relations"]:
        if r.get("from") not in byid or r.get("to") not in byid:
            errors.append(f"relation {r['id']} refers to unknown entity")
        if r.get("from") == r.get("to"):
            warnings.append(f"relation {r['id']} is a self-loop; not drawn")
        t = r.get("type")
        if t == "contains":
            errors.append(f"relation {r['id']} uses type 'contains': containment must be a compartment, not an edge")
        elif t not in RELATION_TYPES:
            errors.append(f"relation {r['id']} has unknown type '{t}'")
        else:
            used_types.add(t)
        refs = src_ids(model, r)
        if not refs:
            errors.append(f"relation {r['id']} has no source")
        for x in refs:
            if x not in sources:
                errors.append(f"relation {r['id']} cites unknown source {x}")
        own = "".join(norm(sources[x].get("quote", "")) for x in refs if x in sources)
        if own and r.get("label") and norm(r["label"]) not in own:
            warnings.append(f"relation {r['id']} label '{r['label']}' not found verbatim in its cited quote")
    # legend <-> relation types.  The legend is generated automatically from the relation
    # types and chart series actually drawn, so it is consistent by construction; explicit
    # legend items in the model are only checked when the author supplied them.
    legend_items = (model.get("legend") or {}).get("items") or []
    legend_types = {i.get("type") for i in legend_items if i.get("type")}
    chart_series_keys = [s.get("key") for s in (model.get("chart") or {}).get("series", [])]
    for t in sorted(used_types - legend_types):
        if legend_items:
            warnings.append(f"relation type '{t}' is drawn but has no entry in the explicit legend list")
    for t in sorted(legend_types - used_types):
        warnings.append(f"legend item for '{t}' but no relation of that type is drawn")
    for it in legend_items:
        if it.get("type") == "series" and it.get("key") not in chart_series_keys:
            errors.append(f"legend series item '{it.get('key')}' matches no chart series")

    # numeric values in labels must be traceable to a quote
    texts = []
    for e in model["entities"]:
        texts.append((e["id"], e["label"], src_ids(model, e)))
    for r in model["relations"]:
        if r.get("label"):
            texts.append((r["id"], r["label"], src_ids(model, r)))
    num_re = re.compile(r"(?<![A-Za-z])\d+(?:\.\d+)?")
    for eid, label, refs in texts:
        own = "".join(sources[x].get("quote", "") for x in refs if x in sources)
        for n in num_re.findall(str(label)):
            if n not in own and n not in allq:
                warnings.append(f"numeric value '{n}' in '{label}' ({eid}) is not found in any source quote")
            elif n not in own:
                warnings.append(f"numeric value '{n}' in '{label}' ({eid}) is only found in a source other than "
                                f"the one cited for this element")

    # chart: data-driven legend mapping
    chart = model.get("chart")
    if chart:
        ctype = chart.get("type")
        if ctype not in ("bar", "line"):
            errors.append("chart.type must be 'bar' or 'line'")
        series = chart.get("series") or []
        if not series:
            errors.append("chart has no series")
        keys = [s.get("key") for s in series]
        if len(keys) != len(set(keys)):
            errors.append("chart series keys are not unique")
        rows = chart.get("rows") or []
        if not rows:
            errors.append("chart has no data rows")
        xk = (chart.get("x") or {}).get("key")
        if not xk:
            errors.append("chart.x.key is missing")
        if not (chart.get("y") or {}).get("label"):
            errors.append("chart.y.label is missing")
        if not (chart.get("y") or {}).get("unit"):
            warnings.append("chart.y.unit is missing (write 'dimensionless' if applicable)")
        for i, row in enumerate(rows):
            if xk and xk not in row:
                errors.append(f"chart row {i} has no x value '{xk}'")
            for s in series:
                v = row.get(s["key"])
                if v is None:
                    warnings.append(f"chart row {i} lacks value for series '{s['key']}'")
                elif not isinstance(v, (int, float)) or isinstance(v, bool):
                    errors.append(f"chart row {i} series '{s['key']}' value is not numeric: {v!r}")
        refs = src_ids(model, chart)
        if not refs:
            errors.append("chart has no source")
        for x in refs:
            if x not in sources:
                errors.append(f"chart cites unknown source {x}")
        cl = chart.get("legend") or {}
        if cl.get("items"):
            if [i.get("key") for i in cl["items"]] != keys:
                errors.append("chart legend keys do not match series keys one-to-one, in order")
        if chart.get("data_table"):
            dt = chart["data_table"]
            if not os.path.isabs(dt):
                dt = os.path.join(os.path.dirname(os.path.abspath(model.get("_path", "."))), dt)
            if not os.path.exists(dt):
                warnings.append(f"chart.data_table '{chart['data_table']}' not found next to the model")

    checks.append({"check": "every entity/relation/compartment/chart cites a source with locator+quote",
                    "result": "pass" if not any("no source" in e for e in errors) else "fail"})
    checks.append({"check": "legend items cover exactly the relation types drawn",
                    "result": "pass" if not any("legend" in w for w in warnings) else "warn"})
    return {"ok": not errors, "errors": errors, "warnings": warnings, "checks": checks}


# ----------------------------------------------------------------------------- layout + render
def _has_cjk(s):
    return any(ord(c) >= 0x2E80 for c in str(s))


def layout_and_render(model, svg_path):
    fig = model["figure"]
    size = fig["font_size_pt"]
    preset = load_preset(fig.get("preset"))
    min_pt = float(preset.get("min_font_pt", 5))
    lh = size * 1.3 * PT  # line height mm

    def S(x):  # clamp every derived font size to the preset minimum
        return max(x, min_pt)

    ents = model["entities"]
    byid = {e["id"]: e for e in ents}
    comps = model["compartments"]
    rels = [r for r in model["relations"] if r.get("from") in byid and r.get("to") in byid and r["from"] != r["to"]]
    chart = model.get("chart")

    # ---- node sizes
    for e in ents:
        lines = wrap(e["label"], size, 32)
        e["_lines"] = lines
        e["_w"] = max(max(text_w(l, size) for l in lines) + 3.2, 12)
        e["_h"] = len(lines) * lh + 3.0

    # ---- adjacency and connected components (undirected)
    adj = {e["id"]: set() for e in ents}
    for r in rels:
        adj[r["from"]].add(r["to"])
        adj[r["to"]].add(r["from"])
    seen_c, components = set(), []
    for e in ents:
        if e["id"] in seen_c:
            continue
        stack, comp = [e["id"]], []
        seen_c.add(e["id"])
        while stack:
            n = stack.pop()
            comp.append(n)
            for m in adj[n]:
                if m not in seen_c:
                    seen_c.add(m)
                    stack.append(m)
        components.append(comp)
    # biggest component first
    components.sort(key=lambda c: -len(c))

    ml, mt, mr = 5.0, 9.5, 4.0
    hgap0, vgap = 16.0, 6.0
    max_label = max((text_w(r["label"], S(size - 0.5)) for r in rels if r.get("label")), default=0)
    hgap = max(hgap0, max_label + 5.0)

    title_lines = wrap(fig["title"], size + 1, fig["width_mm"] - 2 * ml - 10)
    fig["_title_lines"] = title_lines
    legend_items = build_legend(model)
    legend_rows = max(1, math.ceil(sum(text_w(i["label"], S(size - 1)) + 12 for i in legend_items) /
                                  max(fig["width_mm"] - 2 * ml - 6, 30))) if legend_items else 0
    legend_h = legend_rows * 4.2 + (2 if legend_items else 0)
    notes = model.get("notes") if fig.get("show_notes") else []
    notes_h = len(notes) * 3.0

    if chart:
        chart_w = max(fig["width_mm"] * 0.40, 58)
        sch_x0 = ml
        sch_avail_w = fig["width_mm"] - ml - mr - chart_w - 6
    else:
        chart_w = 0
        sch_x0 = ml
        sch_avail_w = fig["width_mm"] - ml - mr
    avail_h = fig["height_mm"] - mt - 4 - legend_h - notes_h

    # ---- per-component layout, components stacked vertically
    def layout_component(comp):
        cset = set(comp)
        c_rels = [r for r in rels if r["from"] in cset and r["to"] in cset]
        preds = {k: set() for k in comp}
        succs = {k: set() for k in comp}
        for r in c_rels:
            preds[r["to"]].add(r["from"])
            succs[r["from"]].add(r["to"])
        layer = {k: 0 for k in comp}
        indeg = {k: len(v) for k, v in preds.items()}
        queue = [k for k, d in indeg.items() if d == 0]
        seen = set(queue)
        while queue:
            n = queue.pop(0)
            for s in succs[n]:
                layer[s] = max(layer[s], layer[n] + 1)
                indeg[s] -= 1
                if indeg[s] == 0 and s not in seen:
                    seen.add(s)
                    queue.append(s)
        remaining = sorted(k for k in indeg if k not in seen)
        while remaining:
            progress = False
            for k in list(remaining):
                if all(p in seen for p in preds[k]):
                    layer[k] = max([layer[p] + 1 for p in preds[k]] or [0])
                    seen.add(k)
                    remaining.remove(k)
                    progress = True
            if not progress:  # a cycle: break it at the node with the most placed predecessors
                k = max(remaining, key=lambda n: (sum(p in seen for p in preds[n]), -len(preds[n])))
                layer[k] = max([layer[p] + 1 for p in preds[k] if p in seen] or [0])
                seen.add(k)
                remaining.remove(k)
        # compartment members are kept adjacent through the barycentre pass below (no forced column)
        group = {}
        for ci, c in enumerate(comps):
            for m in c.get("members", []):
                if m in cset:
                    group[m] = ci
        ncols = max(layer.values()) + 1
        cols = [[] for _ in range(ncols)]
        for k in comp:
            cols[layer[k]].append(byid[k])
        for c in cols:
            c.sort(key=lambda e: (group.get(e["id"], -1), e["id"]))
        pos = {e["id"]: i for li in range(ncols) for i, e in enumerate(cols[li])}
        for _ in range(4):
            snapshot = dict(pos)
            for li in range(ncols):
                def bary(e):
                    nb = list(preds[e["id"]]) + list(succs[e["id"]])
                    vals = [snapshot[n] for n in nb if n in snapshot]
                    return sum(vals) / len(vals) if vals else snapshot[e["id"]]
                bary_cache = {k: bary(byid[k]) for k in comp}
                for c in comps:  # keep compartment members together: use the mean position of the group
                    ms = [m for m in c.get("members", []) if m in bary_cache]
                    if len(ms) > 1:
                        mean = sum(bary_cache[m] for m in ms) / len(ms)
                        for m in ms:
                            bary_cache[m] = mean
                cols[li].sort(key=lambda e: (bary_cache[e["id"]], group.get(e["id"], -1), e["id"]))
                pos.update({e["id"]: i for i, e in enumerate(cols[li])})
        colw = [max((e["_w"] for e in c), default=0) for c in cols]
        need_hg = max((text_w(r["label"], S(size - 0.5)) for r in c_rels if r.get("label")), default=0) + 5.0
        hg = max(hgap0, need_hg)
        if ncols > 1 and sum(colw) + hg * (ncols - 1) > sch_avail_w:
            hg = max(5.0, (sch_avail_w - sum(colw)) / (ncols - 1))  # shrink gaps before overflowing the panel
        width = sum(colw) + hg * max(ncols - 1, 0)
        heights = [sum(e["_h"] for e in c) + vgap * max(len(c) - 1, 0) for c in cols]
        height = max(heights) if heights else 0
        return cols, colw, hg, width, height

    laid = [layout_component(c) for c in components]
    gap_c = 10.0
    # compartments extend 3.6 mm above and 3 mm below their members
    ext = [(vgap + 7.0) if any(set(c.get("members", [])) & set(comp) for c in comps) else 0.0 for comp in components]
    total_h = sum(l[4] + e for l, e in zip(laid, ext)) + gap_c * max(len(laid) - 1, 0)
    y = mt + max((avail_h - total_h) / 2, 2)
    for (cols, colw, hg, width, height), e_ in zip(laid, ext):
        x0 = sch_x0 + max((sch_avail_w - width) / 2, 0)
        col_x, x = [], x0
        for w_ in colw:
            col_x.append(x)
            x += w_ + hg
        for li, c in enumerate(cols):
            total = sum(e["_h"] for e in c) + vgap * max(len(c) - 1, 0)
            yy = y + e_ / 2 + (height - total) / 2
            for e in c:
                e["_x"] = col_x[li] + (colw[li] - e["_w"]) / 2
                e["_y"] = yy
                if isinstance(e.get("pos"), dict) and "x" in e["pos"] and "y" in e["pos"]:
                    e["_x"], e["_y"] = float(e["pos"]["x"]), float(e["pos"]["y"])
                yy += e["_h"] + vgap
        y += height + e_ + gap_c

    # ---- compartments: bounding boxes; must be nested or disjoint
    for c in comps:
        ms = [byid[m] for m in c.get("members", []) if m in byid]
        if ms:
            x0 = min(m["_x"] for m in ms) - 3
            y0 = min(m["_y"] for m in ms) - 3 - vgap - 1.0  # room for the label above the topmost member
            x1 = max(m["_x"] + m["_w"] for m in ms) + 3
            y1 = max(m["_y"] + m["_h"] for m in ms) + 3
        else:
            x0, y0, x1, y1 = ml, mt, ml + 30, mt + 15
        c["_rect"] = [x0, y0, x1, y1]
    comps_sorted = sorted(comps, key=lambda c: -len(c.get("members", [])))
    for i, a in enumerate(comps_sorted):
        for b in comps_sorted[i + 1:]:
            ax0, ay0, ax1, ay1 = a["_rect"]
            bx0, by0, bx1, by1 = b["_rect"]
            inner = (ax0 <= bx0 and ay0 <= by0 and ax1 >= bx1 and ay1 >= by1) or \
                    (bx0 <= ax0 and by0 <= ay0 and bx1 >= ax1 and by1 >= ay1)
            disjoint = ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0
            if not (inner or disjoint):
                model.setdefault("_layout_warnings", []).append(
                    f"compartments {a['id']} and {b['id']} partially overlap; containment must be nested or disjoint "
                    f"(give their members explicit pos values)")

    # ---- draw
    canvas = Canvas(fig["width_mm"], fig["height_mm"], fig["font_family"])
    canvas.layer("canvas", "Canvas")
    canvas.rect(0, 0, fig["width_mm"], fig["height_mm"], fill="#FFFFFF", id="background")

    canvas.layer("compartments", "Compartments")
    for c in sorted(comps, key=lambda c: -((c["_rect"][2] - c["_rect"][0]) * (c["_rect"][3] - c["_rect"][1]))):
        x0, y0, x1, y1 = c["_rect"]
        canvas.rect(x0, y0, x1 - x0, y1 - y0, fill=STYLE["comp_fill"], stroke=STYLE["comp_stroke"], sw=STYLE["comp_sw"],
                    rx=1.2, dash="dashed", id=f"comp-{c['id']}-box", data=",".join(src_ids(model, c)))
        # label: top-left by default; move to another corner if an entity box covers that corner
        tw = text_w(c["label"], size)
        th = size * PT
        members = set(c.get("members", []))
        others = [[e["_x"] - 0.5, e["_y"] - 0.5, e["_x"] + e["_w"] + 0.5, e["_y"] + e["_h"] + 0.5]
                  for e in ents if e["id"] not in members]
        cands = [(x0 + 1.5, y0 + 1.2 + th, "start"), (x1 - 1.5, y0 + 1.2 + th, "end"),
                 (x0 + 1.5, y1 - 1.2, "start"), (x1 - 1.5, y1 - 1.2, "end")]
        lx, ly, anc = cands[0]
        for cx_, cy_, ca_ in cands:
            bx0 = cx_ - (tw if ca_ == "end" else 0)
            box = [bx0, cy_ - th, bx0 + tw, cy_ + th * 0.3]
            if not any(not (box[2] < o[0] or o[2] < box[0] or box[3] < o[1] or o[3] < box[1]) for o in others):
                lx, ly, anc = cx_, cy_, ca_
                break
        canvas.text(lx, ly, c["label"], size, anchor=anc, weight="bold", fill="#333333", id=f"comp-{c['id']}-label")
        c["_label_rect"] = [lx - (tw if anc == "end" else 0), ly - th, lx - (tw if anc == "end" else 0) + tw, ly + th * 0.3]
    layer_of = {}
    for cols, colw, hg, width, height in laid:
        for li, c in enumerate(cols):
            for e in c:
                layer_of[e["id"]] = li
    canvas.layer("relations", "Relations")
    # relation labels must avoid entity boxes and compartment labels
    label_boxes = [[e["_x"], e["_y"], e["_x"] + e["_w"], e["_y"] + e["_h"]] for e in ents]
    for c in comps:
        label_boxes.append(c["_label_rect"])
        # the compartment border itself is an obstacle too: a label must not sit on the dashed frame
        cx0, cy0, cx1, cy1 = c["_rect"]
        label_boxes += [[cx0 - 0.7, cy0 - 0.7, cx1 + 0.7, cy0 + 0.7], [cx0 - 0.7, cy1 - 0.7, cx1 + 0.7, cy1 + 0.7],
                        [cx0 - 0.7, cy0 - 0.7, cx0 + 0.7, cy1 + 0.7], [cx1 - 0.7, cy0 - 0.7, cx1 + 0.7, cy1 + 0.7]]
    for r in rels:
        a, b = byid[r["from"]], byid[r["to"]]
        spec = RELATION_TYPES.get(r.get("type"), RELATION_TYPES["association"])
        stroke = "#1A1A1A"
        sw = 0.7
        lid = r["id"]
        sref = ",".join(src_ids(model, r))
        la, lb = layer_of.get(r["from"], 0), layer_of.get(r["to"], 0)
        acx, acy = a["_x"] + a["_w"] / 2, a["_y"] + a["_h"] / 2
        bcx, bcy = b["_x"] + b["_w"] / 2, b["_y"] + b["_h"] / 2
        head = spec["head"]
        midx = None
        if lb > la:
            sx, sy = a["_x"] + a["_w"], acy
            ex, ey = b["_x"], bcy
            midx = (sx + ex) / 2
            d = f"M{sx:.2f},{sy:.2f} H{midx:.2f} V{ey:.2f} H{ex:.2f}"
            dirx, diry = 1.0, 0.0
            # label sits beside the horizontal segment that enters the target, so it is
            # visually tied to this relation and not to a neighbour sharing the vertical segment
            lab = (midx + 1.0, ey - 0.8, "start")
        elif lb < la:
            sx, sy = acx, a["_y"]
            ex, ey = bcx, b["_y"] + b["_h"]
            topy = min(a["_y"], b["_y"]) - 7
            d = f"M{sx:.2f},{sy:.2f} V{topy:.2f} H{ex:.2f} V{ey:.2f}"
            dirx, diry = 0.0, -1.0
            lab = ((sx + ex) / 2, topy - 1.0, "middle")
        else:
            # same column: if another node sits between them, go around the right side of the column
            between = [o for o in ents if o is not a and o is not b and
                       min(a["_y"], b["_y"]) <= o["_y"] <= max(a["_y"], b["_y"]) and
                       not (a["_x"] + a["_w"] <= o["_x"] or o["_x"] + o["_w"] <= a["_x"])]
            if between:
                sx, sy = a["_x"] + a["_w"], acy
                midx = max(a["_x"] + a["_w"], b["_x"] + b["_w"]) + 5
                ex, ey = b["_x"] + b["_w"], bcy
                d = f"M{sx:.2f},{sy:.2f} H{midx:.2f} V{ey:.2f} H{ex:.2f}"
                dirx, diry = -1.0, 0.0
                lab = (midx + 1.0, (sy + ey) / 2, "start")
            else:
                sx, sy = acx, a["_y"] + a["_h"]
                ex, ey = bcx, b["_y"] + b["_h"]
                boty = max(a["_y"] + a["_h"], b["_y"] + b["_h"]) + 6
                d = f"M{sx:.2f},{sy:.2f} V{boty:.2f} H{ex:.2f} V{ey:.2f}"
                dirx, diry = 0.0, -1.0
                lab = ((sx + ex) / 2, boty + S(size - 0.5) * PT * 0.9, "middle")
        canvas.path(d, stroke=stroke, sw=sw, dash=spec["dash"], id=f"rel-{lid}", data=sref)
        if head == "arrow":
            px, py = -diry, dirx
            bx_, by_ = ex - dirx * 2.4, ey - diry * 2.4
            canvas.polygon([(ex, ey), (bx_ + px * 0.9, by_ + py * 0.9), (bx_ - px * 0.9, by_ - py * 0.9)], fill=stroke,
                           id=f"rel-{lid}-head")
        elif head == "tbar":
            px, py = -diry, dirx
            canvas.line(ex - px * 1.3, ey - py * 1.3, ex + px * 1.3, ey + py * 1.3, stroke=stroke, sw=sw,
                        id=f"rel-{lid}-tbar")
        if r.get("label"):
            lx, ly, anc = lab
            fs_ = S(size - 0.5)
            tw = text_w(r["label"], fs_)
            th = fs_ * PT
            best, best_hits = None, None
            # candidate spots: beside the vertical trunk, on the final horizontal run next to the target,
            # or beside the trunk halfway up/down (for long vertical runs)
            bases = [(lx, ly, anc)]
            if midx is not None:
                bases = [(midx + 1.0, ey - 0.8, "start"), (midx - 1.0, ey - 0.8, "end")]
                if abs(ex - midx) > tw + 4:
                    bases.append((ex - 1.0, ey - 0.8, "end"))
                if abs(ey - sy) > 5 * th:
                    bases += [(midx + 1.0, (sy + ey) / 2, "start"), (midx - 1.0, (sy + ey) / 2, "end")]
            for k in (0, -1, 1, -2, 2, -3, 3, -4, 4):
                for bxx, byy, anc_ in bases:
                    cy_ = byy + k * th * 1.6
                    ax, anchor_ = bxx, anc_
                    x0_ = ax - (tw if anchor_ == "end" else tw / 2 if anchor_ == "middle" else 0) - 0.6
                    box = [x0_, cy_ - th, x0_ + tw + 1.2, cy_ + th * 0.4]
                    if box[0] < 0 or box[2] > fig["width_mm"] or box[1] < mt or box[3] > fig["height_mm"] - legend_h - notes_h:
                        continue
                    hits = sum(1 for o in label_boxes if not (box[2] < o[0] or o[2] < box[0] or box[3] < o[1] or o[3] < box[1]))
                    if best is None or hits < best_hits:
                        best, best_hits = (ax, cy_, anchor_, box), hits
                    if hits == 0:
                        break
                if best_hits == 0:
                    break
            ax, cy_, anchor_, box = best
            label_boxes.append(box)
            canvas.rect(box[0], box[1], box[2] - box[0], box[3] - box[1], fill="#FFFFFF", id=f"rel-{lid}-label-bg")
            canvas.text(ax, cy_, r["label"], fs_, anchor=anchor_, fill="#1A1A1A", italic=True, id=f"rel-{lid}-label")

    canvas.layer("entities", "Entities")
    for e in ents:
        shape = NODE_SHAPES.get(e.get("kind"), "round")
        x, y, w, h = e["_x"], e["_y"], e["_w"], e["_h"]
        fill = e.get("fill") or STYLE["box_fill"]
        stroke = e.get("stroke") or STYLE["box_stroke"]
        sref = ",".join(src_ids(model, e))
        if shape == "diamond":
            canvas.polygon([(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)], fill=fill,
                           stroke=stroke, sw=STYLE["box_sw"], id=f"ent-{e['id']}-box", data=sref)
        else:
            canvas.rect(x, y, w, h, fill=fill, stroke=stroke, sw=STYLE["box_sw"], rx=(2.0 if shape == "round" else 0),
                        id=f"ent-{e['id']}-box", data=sref)
        n = len(e["_lines"])
        for i, line in enumerate(e["_lines"]):
            ty = y + h / 2 + (i - (n - 1) / 2) * lh + size * PT * 0.35
            canvas.text(x + w / 2, ty, line, size, anchor="middle", weight=("bold" if e.get("emphasis") else "normal"),
                        id=(f"ent-{e['id']}-text" if i == 0 else None))
        if e.get("sublabel"):
            canvas.text(x + w / 2, y + h + 2.6, e["sublabel"], S(size - 1.5), anchor="middle", fill="#555555",
                        id=f"ent-{e['id']}-sublabel")

    # ---- chart panel
    if chart:
        canvas.layer("chart", "Chart")
        cx0 = fig["width_mm"] - mr - chart_w
        draw_chart(chart, canvas, cx0, mt, chart_w, avail_h, size, min_pt)

    # ---- legend (auto-built from relation types / series actually drawn)
    canvas.layer("legend", "Legend")
    if legend_items:
        lx, ly = ml, fig["height_mm"] - notes_h - legend_h + 1.5
        for it in legend_items:
            fsl = S(size - 1)
            wtext = text_w(it["label"], fsl)
            draw_legend_symbol(canvas, it, lx, ly, fsl)
            canvas.text(lx + 9, ly + fsl * PT * 0.35, it["label"], fsl, anchor="start", id=None)
            lx += wtext + 15
            if lx > fig["width_mm"] - mr - 20:
                lx = ml
                ly += 4.2
    if notes:
        canvas.layer("notes", "Notes")
        for i, nline in enumerate(notes):
            canvas.text(ml, fig["height_mm"] - notes_h + 2.5 + i * 3.0, nline, S(size - 1.5), anchor="start",
                        fill="#333333")

    # ---- title and panel labels
    canvas.layer("annotations", "Annotations")
    tx = ml
    if fig["id"]:
        canvas.text(tx, 5.5, fig["id"], size + 2, anchor="start", weight="bold", id="figure-id")
        tx += text_w(fig["id"], size + 2) + 2.5
    for i, tl in enumerate(title_lines):
        canvas.text(tx, 5.5 + i * (size + 1) * 1.25 * PT, tl, size + 1, anchor="start", id=("figure-title" if i == 0 else None))
    if chart:
        canvas.text(sch_x0 + 1, mt + size * PT, "a", size + 3, anchor="start", weight="bold", id="panel-a")
        canvas.text(fig["width_mm"] - mr - chart_w + 1, mt + size * PT, "b", size + 3, anchor="start", weight="bold",
                    id="panel-b")

    meta = {"generator": f"sci_figure.py {VERSION}", "model_schema": SCHEMA, "case_id": model["case_id"],
            "generated_at": now_iso(), "preset": fig.get("preset"), "layers": [l for l, _, _ in canvas.layers]}
    write_svg(canvas, svg_path, f"{fig['id']} {fig['title']}".strip(), meta)
    return canvas



def build_legend(model):
    items = []
    used = {r.get("type") for r in model["relations"] if r.get("from") != r.get("to")}
    custom = {i.get("type"): i for i in (model.get("legend") or {}).get("items", []) if i.get("type")}
    for t in RELATION_TYPES:
        if t in used:
            items.append({"type": t, "label": custom.get(t, {}).get("label", t), "color": "#1A1A1A"})
    chart = model.get("chart")
    if chart:
        for i, s in enumerate(chart.get("series", [])):
            items.append({"type": "series", "key": s["key"], "label": s.get("label", s["key"]),
                          "color": s.get("color") or PALETTE[i % len(PALETTE)], "chart_type": chart.get("type")})
    return items


def draw_legend_symbol(canvas, it, x, y, size):
    if it["type"] == "series":
        if it.get("chart_type") == "line":
            canvas.line(x, y - size * PT * 0.35, x + 7, y - size * PT * 0.35, stroke=it["color"], sw=0.9)
            canvas.circle(x + 3.5, y - size * PT * 0.35, 0.9, fill=it["color"], stroke=it["color"], sw=0.3)
        else:
            canvas.rect(x, y - size * PT * 1.2, 4.5, size * PT * 1.2, fill=it["color"], stroke=None, sw=0)
    else:
        spec = RELATION_TYPES[it["type"]]
        yc = y - size * PT * 0.35
        canvas.line(x, yc, x + 7, yc, stroke=it["color"], sw=0.7, dash=spec["dash"])
        if spec["head"] == "arrow":
            canvas.polygon([(x + 7.6, yc), (x + 5.2, yc - 0.9), (x + 5.2, yc + 0.9)], fill=it["color"])
        elif spec["head"] == "tbar":
            canvas.line(x + 7, yc - 1.3, x + 7, yc + 1.3, stroke=it["color"], sw=0.7)
        canvas.line(x + 7.6 if spec["head"] == "arrow" else x + 7, yc, x + 7.6 if spec["head"] == "arrow" else x + 7, yc,
                    stroke=it["color"], sw=0.7)


def _nice_axis(vmax):
    """Return (top, step) so that ticks read as round numbers and 3-6 ticks fit."""
    if vmax <= 0:
        return 1.0, 0.25
    base = 10 ** math.floor(math.log10(vmax))
    for m in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        top = m * base
        if vmax <= top * 0.999:
            break
    else:
        top = 10 * base
    for s in (1, 0.5, 0.4, 0.25, 0.2, 0.125, 0.1):
        step = s * top
        if 3 <= round(top / step) <= 6:
            return top, step
    return top, top / 4


def _tick_label(v):
    s = f"{v:.4g}"
    return s


def draw_chart(chart, canvas, x0, y0, w, h, size, min_pt=5):
    """Bar or line chart driven only by chart.rows; legend is derived from chart.series."""
    rows = chart["rows"]
    series = chart["series"]
    xk = chart["x"]["key"]
    fs = max(size - 1, min_pt)
    fvs = max(fs - 1, min_pt)
    cats = []
    for row in rows:
        v = row.get(xk)
        if v not in cats:
            cats.append(v)
    numeric_x = all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in cats) and \
        chart["x"].get("linear", True)
    if numeric_x:
        cats.sort()
    errk = (chart.get("error") or {}).get("key")
    vmax = 0
    for row in rows:
        for s in series:
            v = row.get(s["key"])
            if isinstance(v, (int, float)):
                e = row.get(f"{s['key']}_{errk}") if errk else None
                vmax = max(vmax, v + (e if isinstance(e, (int, float)) and e > 0 else 0))
    top, step = _nice_axis(vmax if vmax > 0 else 1)
    left, right, top_m, bottom = 17, 2, 6.5, 10
    px0, py0 = x0 + left, y0 + top_m
    pw, ph = w - left - right, h - top_m - bottom
    canvas.line(px0, py0 + ph, px0 + pw, py0 + ph, stroke=STYLE["ink"], sw=0.6)
    canvas.line(px0, py0, px0, py0 + ph, stroke=STYLE["ink"], sw=0.6)

    def ypix(v):
        return py0 + ph - ph * (v / top)

    n = int(round(top / step))
    for i in range(n + 1):
        val = step * i
        yy = ypix(val)
        if i > 0:
            canvas.line(px0, yy, px0 + pw, yy, stroke=STYLE["grid"], sw=0.3, dash="dotted")
        canvas.text(px0 - 1.2, yy + fs * PT * 0.35, _tick_label(val), fs, anchor="end")
        canvas.line(px0 - 1.0, yy, px0, yy, stroke=STYLE["ink"], sw=0.6)
    unit = chart["y"].get("unit", "")
    ylab = chart["y"]["label"] + (f" ({unit})" if unit and unit.lower() != "dimensionless" else "")
    canvas.text(px0 - 12, py0 + ph / 2, ylab, fs, anchor="middle", rotate=-90)

    # x positions: proportional to value for numeric axes, evenly spaced otherwise
    ncat = len(cats)
    if numeric_x:
        xmin, xmax = (min(cats), max(cats)) if ncat else (0, 1)
        if xmax == xmin:
            xmax = xmin + 1
        xpix = {c: px0 + pw * ((c - xmin) / (xmax - xmin)) for c in cats}
        # keep bars inside the axes for categorical spacing
        gw = pw / max(ncat, 1)
    else:
        gw = pw / max(ncat, 1)
        xpix = {c: px0 + gw * (i + 0.5) for i, c in enumerate(cats)}
    for c in cats:
        cx = xpix[c]
        if numeric_x:
            canvas.text(cx, py0 + ph + 3.8, _tick_label(c), fs, anchor="middle")
        else:
            canvas.text(cx, py0 + ph + 3.8, str(c), fs, anchor="middle")
        canvas.line(cx, py0 + ph, cx, py0 + ph + 1.0, stroke=STYLE["ink"], sw=0.6)
    xlabel = chart["x"].get("label", "")
    if xlabel:
        canvas.text(px0 + pw / 2, py0 + ph + 8.0, xlabel, fs, anchor="middle")

    rowmap = {}
    for row in rows:
        rowmap.setdefault(row.get(xk), []).append(row)
    ns = len(series)
    sref = ",".join(src_ids(chart, chart))
    bw = gw * 0.72 / max(ns, 1)
    for si, s in enumerate(series):
        color = s.get("color") or PALETTE[si % len(PALETTE)]
        s["color"] = color
        pts = []
        for i, c in enumerate(cats):
            rs = rowmap.get(c, [])
            if not rs:
                continue
            row = rs[0]
            v = row.get(s["key"])
            if not isinstance(v, (int, float)):
                continue
            yv = ypix(v)
            if chart["type"] == "bar":
                if numeric_x:
                    bx = xpix[c] - gw * 0.36 + bw * si
                else:
                    bx = xpix[c] - gw * 0.36 + bw * si
                canvas.rect(bx, yv, bw * 0.9, py0 + ph - yv, fill=color, stroke=color, sw=0.3,
                            id=f"chart-bar-{i}-{s['key']}", data=sref)
                cx = bx + bw * 0.45
            else:
                cx = xpix[c]
                pts.append((cx, yv))
            if errk:
                e = row.get(f"{s['key']}_{errk}")
                if isinstance(e, (int, float)) and e > 0:
                    canvas.line(cx, ypix(v - e), cx, ypix(v + e), stroke=STYLE["ink"], sw=0.5)
                    canvas.line(cx - 0.8, ypix(v - e), cx + 0.8, ypix(v - e), stroke=STYLE["ink"], sw=0.5)
                    canvas.line(cx - 0.8, ypix(v + e), cx + 0.8, ypix(v + e), stroke=STYLE["ink"], sw=0.5)
            if chart.get("value_labels"):
                canvas.text(cx, ypix(v + (vmax * 0.03 if vmax else 0)) - 0.8, _tick_label(v), fvs, anchor="middle")
        if chart["type"] == "line" and pts:
            for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
                canvas.line(xa, ya, xb, yb, stroke=color, sw=0.9)
            for xa, ya in pts:
                canvas.circle(xa, ya, 0.9, fill=color, stroke=color, sw=0.3)



# ----------------------------------------------------------------------------- export
def _fmt(v):
    return f"{v:.3f}"


def export_backend(canvas_or_svg, out_dir, stem, dpi, pdf=True, png=True, backend="auto"):
    """Convert SVG -> PDF/PNG. Prefers cairosvg (true SVG rendering); otherwise the primitives
    backends (reportlab for PDF, Pillow for PNG) redraw the same primitives; if neither library is
    installed the standard-library backends write a vector PDF with embedded TrueType subsets and a
    rasterised PNG.  backend="stdlib" forces the standard-library backends."""
    report = {"engine": {}, "files": []}
    svg_path = os.path.join(out_dir, stem + ".svg")
    have_cairo = backend == "auto" and importlib.util.find_spec("cairosvg") is not None
    canvas = canvas_or_svg
    if pdf:
        path = os.path.join(out_dir, stem + ".pdf")
        engine = None
        if have_cairo:
            try:
                import cairosvg
                cairosvg.svg2pdf(url=svg_path, write_to=path)
                engine = "cairosvg"
            except Exception as exc:  # noqa
                report.setdefault("engine_errors", []).append(f"cairosvg pdf: {exc}")
        if engine is None and backend == "auto" and importlib.util.find_spec("reportlab") is not None:
            if _pdf_from_primitives(canvas, path):
                engine = "reportlab-backend"
        if engine is None:
            try:
                if _pdf_stdlib(canvas, path):
                    engine = "stdlib-pdf"
            except Exception as exc:  # noqa
                report.setdefault("engine_errors", []).append(f"stdlib pdf: {exc}")
        if engine:
            report["engine"]["pdf"] = engine
            report["files"].append({"path": os.path.basename(path), "kind": "pdf"})
    if png:
        path = os.path.join(out_dir, stem + ".png")
        engine = None
        if have_cairo:
            try:
                import cairosvg
                cairosvg.svg2png(url=svg_path, write_to=path, dpi=dpi)
                engine = "cairosvg"
            except Exception as exc:  # noqa
                report.setdefault("engine_errors", []).append(f"cairosvg png: {exc}")
        if engine is None and backend == "auto" and importlib.util.find_spec("PIL") is not None:
            if _png_from_primitives(canvas, path, dpi):
                engine = "pillow-backend"
        if engine is None:
            try:
                if _png_stdlib(canvas, path, dpi):
                    engine = "stdlib-png"
                    if canvas.png_missing_glyphs:
                        report.setdefault("warnings", []).append(
                            f"no TrueType glyph for: {''.join(canvas.png_missing_glyphs)} (drawn as placeholder boxes)")
            except Exception as exc:  # noqa
                report.setdefault("engine_errors", []).append(f"stdlib png: {exc}")
        if engine:
            report["engine"]["png"] = engine
            report["files"].append({"path": os.path.basename(path), "kind": "png"})
    return report


def _find_cjk_font(bold=False):
    """Locate a TTF/TTC with CJK glyphs (Noto Sans CJK, WenQuanYi, Microsoft YaHei / SimHei / SimSun, PingFang)."""
    env = os.environ.get("SCIFIG_CJK_FONT_FILE")
    cands = [env] if env else []
    names = ["NotoSansCJK-Regular.ttc", "NotoSansCJKsc-Regular.otf", "NotoSansSC-Regular.otf", "wqy-microhei.ttc",
             "wqy-zenhei.ttc", "DroidSansFallbackFull.ttf", "DroidSansFallback.ttf", "msyh.ttc", "msyhbd.ttc",
             "simhei.ttf", "simsun.ttc", "PingFang.ttc"]
    dirs = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts"),
            r"C:\Windows\Fonts", "/System/Library/Fonts", "/System/Library/Fonts/Supplemental"]
    for d in dirs:
        for n in names:
            cands.append(os.path.join(d, n))
            cands.append(os.path.join(d, n.replace(".ttc", "-Bold.ttc")))
    for c in cands:
        if c and os.path.exists(c):
            return c
    # last resort: walk the font directories for any name containing 'CJK' or 'wqy'
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for root_, _, files in os.walk(d):
            for f in files:
                low = f.lower()
                if low.endswith((".ttf", ".ttc", ".otf")) and ("cjk" in low or "wqy" in low or "droidsansfallback" in low
                                                               or low.startswith(("msyh", "simhei", "simsun"))):
                    return os.path.join(root_, f)
    return None


def _find_font(bold=False):
    """Locate a TTF for the fallback backends.  SCIFIG_FONT_FILE overrides."""
    env = os.environ.get("SCIFIG_FONT_FILE" if not bold else "SCIFIG_FONT_FILE_BOLD") or \
        os.environ.get("SCIFIG_FONT_FILE")
    cands = [env] if env else []
    cands += [r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
              "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf"]
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


# ----------------------------------------------------- standard-library export backends
# Used when cairosvg / reportlab / Pillow are not installed, so that a plain Python
# interpreter still produces a vector PDF (with an embedded TrueType subset) and a PNG.
def _be16(b, o=0):
    return int.from_bytes(b[o:o + 2], "big")


def _si16(b, o=0):
    return int.from_bytes(b[o:o + 2], "big", signed=True)


def _u32(b, o=0):
    return int.from_bytes(b[o:o + 4], "big")


def _f2dot14(b, o=0):
    return _si16(b, o) / 16384.0


def _composite_refs(raw):
    """Glyph ids referenced by a composite glyph."""
    refs, pos = [], 10
    while pos + 4 <= len(raw):
        flags, gi = _be16(raw, pos), _be16(raw, pos + 2)
        refs.append(gi)
        size = 4 + (4 if flags & 1 else 2) + (2 if flags & 8 else 4 if flags & 0x40 else 8 if flags & 0x80 else 0)
        pos += size
        if not flags & 0x20:
            break
    return refs


def _remap_composite(raw, index_of):
    """Copy a composite glyph, pointing its components at new glyph ids."""
    out, pos = bytearray(raw[:10]), 10
    while pos + 4 <= len(raw):
        flags = _be16(raw, pos)
        size = 4 + (4 if flags & 1 else 2) + (2 if flags & 8 else 4 if flags & 0x40 else 8 if flags & 0x80 else 0)
        out += struct.pack(">HH", flags, index_of(_be16(raw, pos + 2))) + raw[pos + 4:pos + size]
        pos += size
        if not flags & 0x20:
            break
    return bytes(out)


class _TTF:
    """Minimal TrueType reader: character lookup, advance widths and outlines (for rasterising),
    plus glyph subsetting (for embedding the used glyphs in a PDF)."""

    def __init__(self, path):
        with open(path, "rb") as handle:
            data = handle.read()
        self.path = path
        self.tables = {}
        # A .ttc collection keeps one shared table directory per font; offsets stay file-relative.
        base = _u32(data, 12) if data[:4] == b"ttcf" else 0
        for i in range(_be16(data, base + 4)):
            entry = base + 12 + 16 * i
            tag = data[entry:entry + 4]
            self.tables[tag] = data[_u32(data, entry + 8):_u32(data, entry + 8) + _u32(data, entry + 12)]
        if b"glyf" not in self.tables or b"loca" not in self.tables:
            raise ValueError("not a TrueType-outline font (CFF/OpenType outlines are not supported)")
        head = self.tables[b"head"]
        self.upem = _be16(head, 18) or 1000
        self.num_glyphs = _be16(self.tables[b"maxp"], 4)
        loca = self.tables[b"loca"]
        if _si16(head, 50) == 1:
            self.loca = [_u32(loca, 4 * i) for i in range(self.num_glyphs + 1)]
        else:
            self.loca = [2 * _be16(loca, 2 * i) for i in range(self.num_glyphs + 1)]
        self.glyf = self.tables[b"glyf"]
        hmtx, num_metrics = self.tables[b"hmtx"], _be16(self.tables[b"hhea"], 34)
        self.adv, last = [], 0
        for gid in range(self.num_glyphs):
            if gid < num_metrics:
                last = _be16(hmtx, 4 * gid)
            self.adv.append(last)
        self.cmap = self._parse_cmap(self.tables.get(b"cmap", b""))
        self._outline_cache = {}

    @staticmethod
    def _parse_cmap(cmap):
        if len(cmap) < 4:
            return {}
        best = None
        for i in range(_be16(cmap, 2)):
            rec = cmap[4 + 8 * i:12 + 8 * i]
            pid, eid, off = _be16(rec, 0), _be16(rec, 2), _u32(rec, 4)
            fmt = _be16(cmap, off)
            rank = {(3, 10, 12): 0, (0, 4, 12): 0, (0, 6, 12): 0, (3, 1, 4): 1, (0, 3, 4): 1, (0, 0, 4): 2}
            score = rank.get((pid, eid, fmt))
            if score is not None and (best is None or score < best[0]):
                best = (score, off, fmt)
        if best is None:
            return {}
        _, off, fmt = best
        table = {}
        if fmt == 12:
            for i in range(_u32(cmap, off + 12)):
                start, end, gid = struct.unpack(">III", cmap[off + 16 + 12 * i:off + 28 + 12 * i])
                for ch in range(start, min(end, 0x10FFFF) + 1):
                    table[ch] = gid + ch - start
        elif fmt == 4:
            seg = _be16(cmap, off + 6) // 2
            base = off + 14
            ends = [_be16(cmap, base + 2 * i) for i in range(seg)]
            starts = [_be16(cmap, base + 2 * seg + 2 + 2 * i) for i in range(seg)]
            deltas = [_si16(cmap, base + 4 * seg + 2 + 2 * i) for i in range(seg)]
            ro_base = base + 6 * seg + 2
            for i in range(seg):
                for ch in range(starts[i], min(ends[i], 0xFFFF) + 1):
                    if ch == 0xFFFF:
                        continue
                    ro = _be16(cmap, ro_base + 2 * i)
                    if ro == 0:
                        gid = (ch + deltas[i]) & 0xFFFF
                    else:
                        gid = _be16(cmap, ro_base + 2 * i + ro + 2 * (ch - starts[i]))
                        if gid:
                            gid = (gid + deltas[i]) & 0xFFFF
                    if gid:
                        table[ch] = gid
        return table

    def glyph_raw(self, gid):
        return self.glyf[self.loca[gid]:self.loca[gid + 1]]

    def _simple(self, raw, n_contours):
        ends = [_be16(raw, 10 + 2 * i) for i in range(n_contours)]
        n_pts = ends[-1] + 1
        pos = 10 + 2 * n_contours + 2 + _be16(raw, 10 + 2 * n_contours)
        flags = []
        while len(flags) < n_pts:
            flag = raw[pos]
            pos += 1
            flags.append(flag)
            if flag & 8:
                flags += [flag] * raw[pos]
                pos += 1
        xs, v = [], 0
        for flag in flags:
            if flag & 2:  # X_SHORT_VECTOR: one byte, sign from X_IS_SAME_OR_POSITIVE
                v += raw[pos] if flag & 16 else -raw[pos]
                pos += 1
            elif not flag & 16:  # not short and not "same": a 16-bit signed delta follows
                v += _si16(raw, pos)
                pos += 2
            xs.append(v)
        ys, v = [], 0
        for flag in flags:
            if flag & 4:  # Y_SHORT_VECTOR
                v += raw[pos] if flag & 32 else -raw[pos]
                pos += 1
            elif not flag & 32:
                v += _si16(raw, pos)
                pos += 2
            ys.append(v)
        contours, start = [], 0
        for end in ends:
            contours.append([(xs[i], ys[i], bool(flags[i] & 1)) for i in range(start, end + 1)])
            start = end + 1
        return contours

    def contours(self, gid, depth=0):
        """Glyph outline as a list of closed contours of (x, y, on-curve) points in font units."""
        if gid in self._outline_cache:
            return self._outline_cache[gid]
        raw = self.glyph_raw(gid)
        out = []
        if len(raw) >= 10 and depth < 8:
            n = _si16(raw, 0)
            if n >= 0:
                out = self._simple(raw, n)
            else:
                pos = 10
                while pos + 4 <= len(raw):
                    flags, gi = _be16(raw, pos), _be16(raw, pos + 2)
                    if flags & 1:
                        dx, dy = struct.unpack(">hh", raw[pos + 4:pos + 8])
                    else:
                        dx, dy = struct.unpack(">bb", raw[pos + 4:pos + 6])
                    a, b, c, d = 1.0, 0.0, 0.0, 1.0
                    if flags & 8:
                        a = d = _f2dot14(raw, pos + 4 + (4 if flags & 1 else 2))
                    elif flags & 0x40:
                        a, d = _f2dot14(raw, pos + 4 + (4 if flags & 1 else 2)), _f2dot14(raw, pos + 6 + (4 if flags & 1 else 2))
                    elif flags & 0x80:
                        q = pos + 4 + (4 if flags & 1 else 2)
                        a, b, c, d = (_f2dot14(raw, q), _f2dot14(raw, q + 2), _f2dot14(raw, q + 4), _f2dot14(raw, q + 6))
                    if not flags & 2:  # point-matched component (rare): offsets cannot be resolved here
                        dx = dy = 0
                    for contour in self.contours(gi, depth + 1):
                        out.append([(a * x + c * y + dx, b * x + d * y + dy, on) for x, y, on in contour])
                    pos += 4 + (4 if flags & 1 else 2) + (2 if flags & 8 else 4 if flags & 0x40 else 8 if flags & 0x80 else 0)
                    if not flags & 0x20:
                        break
        self._outline_cache[gid] = out
        return out

    def subset(self, chars):
        """Build a TrueType font containing only the glyphs needed for `chars`.
        Returns (font_bytes, {char: gid_in_subset}); missing characters are absent from the map."""
        order = [0]
        cid = {}
        for ch in sorted(set(chars)):
            if not ch:
                continue
            gid = self.cmap.get(ord(ch))
            if gid and gid < self.num_glyphs:
                if gid not in order:
                    order.append(gid)
                cid[ch] = order.index(gid)
        index_of = 0
        while index_of < len(order):
            raw = self.glyph_raw(order[index_of])
            if len(raw) >= 10 and _si16(raw, 0) < 0:
                for ref in _composite_refs(raw):
                    if ref < self.num_glyphs and ref not in order:
                        order.append(ref)
            index_of += 1
        glyf, loca, widths = bytearray(), [0], []
        for old in order:
            data = self.glyph_raw(old)
            if len(data) >= 10 and _si16(data, 0) < 0:
                data = _remap_composite(data, lambda g, _order=order: _order.index(g) if g in _order else 0)
            glyf += data + b"\0" * (-len(data) % 4)
            loca.append(len(glyf))
            widths.append((self.adv[old], _si16(data, 2) if len(data) >= 10 else 0))
        head = bytearray(self.tables[b"head"])
        struct.pack_into(">I", head, 8, 0)
        struct.pack_into(">h", head, 50, 1)
        hhea = bytearray(self.tables[b"hhea"])
        struct.pack_into(">H", hhea, 34, len(order))
        maxp = bytearray(self.tables[b"maxp"])
        struct.pack_into(">H", maxp, 4, len(order))
        hmtx = b"".join(struct.pack(">Hh", adv, lsb) for adv, lsb in widths)
        post = struct.pack(">IihhIIIII", 0x00030000, 0, -100, 50, 0, 0, 0, 0, 0)
        tables = {b"glyf": bytes(glyf), b"loca": b"".join(struct.pack(">I", v) for v in loca), b"head": bytes(head),
                  b"hhea": bytes(hhea), b"hmtx": hmtx, b"maxp": bytes(maxp), b"post": post}
        for tag in (b"OS/2", b"cvt ", b"fpgm", b"prep"):
            if tag in self.tables:
                tables[tag] = self.tables[tag]
        return _build_sfnt(tables), cid

    def has(self, ch):
        return ord(ch) in self.cmap

    def width(self, text, size_pt):
        """Text width in millimetres."""
        return sum(self.adv[self.cmap.get(ord(c), 0)] for c in text) * size_pt / self.upem * PT


def _build_sfnt(tables):
    """Serialise a table directory and tables into an sfnt font file."""
    tags = sorted(tables)
    padded = {tag: tables[tag] + b"\0" * (-len(tables[tag]) % 4) for tag in tags}
    search_range = 1
    while search_range * 2 <= len(tags):
        search_range *= 2
    header = struct.pack(">IHHHH", 0x00010000, len(tags), search_range * 16, int(math.log2(search_range)),
                         len(tags) * 16 - search_range * 16)
    offset, directory = 12 + 16 * len(tags), bytearray()
    for tag in tags:
        checksum = 0xB1B0AFBA if tag == b"head" else \
            sum(struct.unpack(">%dI" % (len(padded[tag]) // 4), padded[tag])) & 0xFFFFFFFF
        directory += struct.pack(">4sIII", tag, checksum, offset, len(tables[tag]))
        offset += len(padded[tag])
    return header + bytes(directory) + b"".join(padded[tag] for tag in tags)


def _find_any_ttf():
    """Last-resort font lookup for the standard-library backends."""
    for found in (_find_font(False), _find_cjk_font()):
        if found:
            return found
    for d in ("/usr/share/fonts", "/usr/local/share/fonts", "/System/Library/Fonts"):
        if not os.path.isdir(d):
            continue
        for root_, _, files in sorted(os.walk(d)):
            for f in sorted(files):
                if f.lower().endswith(".ttf"):
                    return os.path.join(root_, f)
    return None


def _pdf_bytes(canvas, fonts):
    """Serialise the canvas as a one-page PDF.  PDF coordinates are points with the origin at the
    bottom-left corner, so every y is mirrored: y_pdf = (canvas.h - y_mm) / PT.
    `fonts` maps a font key to [kind, TrueType reader or None, characters used, {char: glyph id}]."""
    k = 1 / PT  # millimetres -> PDF points
    names = {key: "F%d" % (i + 1) for i, key in enumerate(fonts)}
    # Subset every font before drawing: the glyph ids in the text strings must exist at draw time.
    prepared = {key: f[1].subset("".join(sorted(f[2]))) for key, f in fonts.items() if f[1] is not None}
    for key, (_, cid) in prepared.items():
        fonts[key][3] = cid
    ops = []

    def dash(p):
        return {"dotted": (0.3, 0.9), "dashed": (2.2, 1.4)}.get(p.get("dash") or "")

    def col(c):
        return "%.4f %.4f %.4f rg" % _rgb(c)

    def poly(pts, close=True):
        return " ".join("%.3f %.3f %s" % (x * k, (canvas.h - y) * k, "m" if i == 0 else "l")
                        for i, (x, y) in enumerate(pts)) + (" h" if close else "")

    def stroked(p, pts, close=True):
        d = dash(p)
        ops.append("%s %.4f w%s %s S%s" % (col(p.get("stroke")), p["sw"] * k,
                                           " [%.3f %.3f] 0 d" % (d[0] * k, d[1] * k) if d else "",
                                           poly(pts, close), " [] 0 d" if d else ""))

    def rounded(x, y, w, h, r):
        pts = []
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for i in range(7):
                a = math.radians(a0 + i * 15)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return pts

    for lid, label, prims in canvas.layers:
        for p in prims:
            op = p["op"]
            stroke = p.get("stroke") if p.get("stroke") not in (None, "none") else None
            fill = p.get("fill") if p.get("fill") not in (None, "none") else None
            if op == "rect":
                r = min(p.get("rx") or 0, p["w"] / 2, p["h"] / 2)
                pts = rounded(p["x"], p["y"], p["w"], p["h"], r) if r else \
                    [(p["x"], p["y"]), (p["x"] + p["w"], p["y"]), (p["x"] + p["w"], p["y"] + p["h"]), (p["x"], p["y"] + p["h"])]
                if fill:
                    ops.append(col(fill) + " " + poly(pts) + " f")
                if stroke:
                    stroked(p, pts)
            elif op == "line":
                pts = [(p["x1"], p["y1"]), (p["x2"], p["y2"])]
                stroked(p, pts, close=False)
            elif op == "path":
                stroked(p, [(n[0], n[1]) for _, n in _path_segments(p["d"])], close=False)
            elif op == "polygon":
                ops.append(col(fill or stroke) + " " + poly(p["pts"]) + " f")
            elif op == "circle":
                ring = [(p["cx"] + p["r"] * math.cos(2 * math.pi * i / 72), p["cy"] + p["r"] * math.sin(2 * math.pi * i / 72))
                        for i in range(72)]
                if fill:
                    ops.append(col(fill) + " " + poly(ring) + " f")
                if stroke and stroke != fill:
                    inner = p["r"] - p["sw"] / 2
                    ops.append("%s %.4f w %s S" % (col(stroke), p["sw"] * k, poly(
                        [(p["cx"] + inner * math.cos(2 * math.pi * i / 72), p["cy"] + inner * math.sin(2 * math.pi * i / 72))
                         for i in range(72)])))
            elif op == "text":
                txt, size, bold = str(p["text"]), p["size"], p.get("weight") == "bold"
                keys = [_pdf_font_key(ch, fonts, bold) for ch in txt]
                widths = [fonts[key][1].width(ch, size) if fonts[key][1] is not None else size * PT * 0.5
                          for ch, key in zip(txt, keys)]
                width = sum(widths)
                ax = p["x"] - (width / 2 if p["anchor"] == "middle" else width if p["anchor"] == "end" else 0)
                by = p["y"] + size * PT * 0.35  # SVG y is the vertical centre of the text
                if p.get("rotate") is not None:
                    rad = math.radians(p["rotate"])
                    ops.append("q %.5f %.5f %.5f %.5f %.3f %.3f cm" % (
                        math.cos(rad), -math.sin(rad), math.sin(rad), math.cos(rad), p["x"] * k, (canvas.h - p["y"]) * k))
                    ox, oy = p["x"], p["y"]
                else:
                    ox, oy = 0.0, canvas.h  # unrotated text: PDF y grows upwards, so mirror the baseline
                pen, run, run_key, run_x = 0.0, [], None, 0.0
                for ch, key, w in zip(txt, keys, widths):
                    if key != run_key and run:
                        ops.append("BT %s /%s %.3f Tf 1 0 0 1 %.3f %.3f Tm <%s> Tj ET" % (
                            col(p.get("fill")), names[run_key], size, (run_x - ox) * k, (oy - by) * k, "".join(run)))
                        run = []
                    if not run:
                        run_key, run_x = key, ax + pen
                    ttf = fonts[key][1]
                    if ttf is None:
                        run.append("%02X" % _cp1252(ch))
                    elif ttf.has(ch):
                        run.append("%04X" % fonts[key][3].get(ch, 0))
                    else:  # no glyph in any font: draw a small hollow box of the advance width
                        ops.append("%s %.3f w %.3f %.3f %.3f %.3f re S" % (
                            col(p.get("fill")), 0.3 * k, (ax + pen - ox) * k, (oy - by) * k - size * k * 0.1,
                            w * k * 0.75, size * k * 0.72))
                    pen += w
                if run:
                    ops.append("BT %s /%s %.3f Tf 1 0 0 1 %.3f %.3f Tm <%s> Tj ET" % (
                        col(p.get("fill")), names[run_key], size, (run_x - ox) * k, (oy - by) * k, "".join(run)))
                if p.get("rotate") is not None:
                    ops.append("Q")
    content = "\n".join(ops).encode("latin-1", "replace")
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"}
    objects[4] = b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream"
    resources, next_id = [], 5
    for key in fonts:
        kind, ttf, chars = fonts[key][0], fonts[key][1], fonts[key][2]
        fid = next_id
        next_id += 1
        resources.append("/%s %d 0 R" % (names[key], fid))
        if ttf is None:  # no TrueType file found: the viewer's built-in Helvetica
            objects[fid] = b"<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding /WinAnsiEncoding >>" % (
                b"Helvetica-Bold" if kind == "bold" else b"Helvetica")
            continue
        font_bytes, cid = prepared[key]
        did, xid, sid, uid = next_id, next_id + 1, next_id + 2, next_id + 3
        next_id += 4
        name = names[key]
        upem = float(ttf.upem)
        fhead, hhea = ttf.tables[b"head"], ttf.tables[b"hhea"]
        bbox = [v * 1000 / upem for v in (_si16(fhead, 36), _si16(fhead, 38), _si16(fhead, 40), _si16(fhead, 42))]
        fixed = len(cid) > 1 and len({ttf.adv[ttf.cmap[ord(ch)]] for ch in cid}) == 1
        descriptor = (
            "<< /Type /FontDescriptor /FontName /SciFig%s /Flags %d /FontBBox [%.0f %.0f %.0f %.0f] /ItalicAngle 0 "
            "/Ascent %.1f /Descent %.1f /CapHeight %.1f /StemV %.1f /FontFile2 %d 0 R >>" % (
                name, 4 | (1 if fixed else 0), bbox[0], bbox[1], bbox[2], bbox[3],
                _si16(hhea, 4) * 1000 / upem, _si16(hhea, 6) * 1000 / upem,
                max(_si16(hhea, 4), 700) * 1000 / upem, 50 + 60 * (hhea[16] / 255.0), sid)).encode()
        widths = " ".join("%d [%d]" % (cid[ch], round(ttf.adv[ttf.cmap[ord(ch)]] * 1000 / upem)) for ch in sorted(cid))
        lines = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
                 "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
                 "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def", "1 begincodespacerange",
                 "<0000> <FFFF>", "endcodespacerange"]
        items = sorted((cid[ch], ch) for ch in cid)
        for i in range(0, len(items), 100):
            block = items[i:i + 100]
            lines.append("%d beginbfchar" % len(block))
            lines += ["<%04X> <%s>" % (gid, ch.encode("utf-16-be").hex().upper()) for gid, ch in block]
            lines.append("endbfchar")
        lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
        to_unicode = "\n".join(lines).encode("latin-1", "replace")
        objects[fid] = ("<< /Type /Font /Subtype /Type0 /BaseFont /SciFig%s /Encoding /Identity-H "
                        "/DescendantFonts [%d 0 R] /ToUnicode %d 0 R >>" % (name, did, uid)).encode()
        objects[did] = ("<< /Type /Font /Subtype /CIDFontType2 /BaseFont /SciFig%s "
                        "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                        "/FontDescriptor %d 0 R /DW 500 /W [%s] /CIDToGIDMap /Identity >>" % (name, xid, widths)).encode()
        objects[xid] = descriptor
        objects[sid] = b"<< /Length %d /Length1 %d >>\nstream\n" % (len(font_bytes), len(font_bytes)) + font_bytes + b"\nendstream"
        objects[uid] = b"<< /Length %d >>\nstream\n" % len(to_unicode) + to_unicode + b"\nendstream"
    objects[3] = ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] /Resources << /Font << %s >> >> /Contents 4 0 R >>"
                  % (canvas.w * k, canvas.h * k, " ".join(resources))).encode()
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += ("%d 0 obj\n" % number).encode() + objects[number] + b"\nendobj\n"
    xref = len(out)
    count = max(objects) + 1
    out += ("xref\n0 %d\n" % count).encode() + b"0000000000 65535 f \n"
    for number in range(1, count):
        out += ("%010d 00000 n \n" % offsets[number]).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (count, xref)).encode()
    return bytes(out)


def _cp1252(ch):
    """One-byte code for the built-in Helvetica fonts; characters outside cp1252 become '?'."""
    try:
        return ch.encode("cp1252")[0]
    except Exception:  # noqa
        return 63


def _pdf_font_key(ch, fonts, bold):
    """Pick the font that can draw `ch`: the CJK font for CJK text, bold or regular otherwise."""
    key = "cjk" if _has_cjk(ch) and "cjk" in fonts else "bold" if bold else "reg"
    if fonts[key][1] is None or fonts[key][1].has(ch):
        return key
    for alt in ("cjk", "reg", "bold"):
        if alt in fonts and fonts[alt][1] is not None and fonts[alt][1].has(ch):
            return alt
    return key


def _load_ttf(path, target):
    if not path:
        return None
    try:
        return _TTF(path)
    except Exception as exc:  # noqa
        print(f"[export] font {path} not usable for {target}: {exc}", file=sys.stderr)
        return None


def _pdf_stdlib(canvas, path):
    """Write the canvas to `path` as a vector PDF with embedded TrueType subsets (standard library only)."""
    fonts = {"reg": ["reg", _load_ttf(_find_font(False) or _find_any_ttf(), "PDF"), set(), {}],
             "bold": ["bold", _load_ttf(_find_font(True) or _find_font(False) or _find_any_ttf(), "PDF"), set(), {}]}
    cjk = _load_ttf(_find_cjk_font(), "PDF")
    if cjk:
        fonts["cjk"] = ["cjk", cjk, set(), {}]
    for lid, label, prims in canvas.layers:
        for p in prims:
            if p["op"] == "text":
                for ch in str(p["text"]):
                    fonts[_pdf_font_key(ch, fonts, p.get("weight") == "bold")][2].add(ch)
    canvas.fonts_used = sorted({f[1].path for f in fonts.values() if f[1] is not None})
    with open(path, "wb") as handle:
        handle.write(_pdf_bytes(canvas, fonts))
    return True


def _flatten_quad(contour):
    """Turn one TrueType contour (with off-curve control points) into polygon vertices."""
    n = len(contour)
    if n == 0:
        return []
    start = next((i for i, pt in enumerate(contour) if pt[2]), None)
    pts = contour[start:] + contour[:start] if start is not None else \
        [((contour[-1][0] + contour[0][0]) / 2, (contour[-1][1] + contour[0][1]) / 2, True)] + list(contour)
    out = [(pts[0][0], pts[0][1])]
    cur, i = pts[0], 1
    while i < len(pts):
        pt = pts[i]
        if pt[2]:
            out.append((pt[0], pt[1]))
            cur, i = pt, i + 1
            continue
        nxt = pts[i + 1] if i + 1 < len(pts) else pts[0]
        if nxt[2]:
            end, i = nxt, i + 2
        else:
            end, i = ((pt[0] + nxt[0]) / 2, (pt[1] + nxt[1]) / 2, True), i + 1
        for step in range(1, 8):
            t = step / 7.0
            out.append(((1 - t) ** 2 * cur[0] + 2 * (1 - t) * t * pt[0] + t * t * end[0],
                        (1 - t) ** 2 * cur[1] + 2 * (1 - t) * t * pt[1] + t * t * end[1]))
        out.append((end[0], end[1]))
        cur = end
    return out


def _png_stdlib(canvas, path, dpi):
    """Rasterise the canvas to `path` as an RGB PNG using only the standard library."""
    s = dpi / 25.4
    ss = 2
    k = s * ss
    W, H = max(1, round(canvas.w * s)), max(1, round(canvas.h * s))
    W2, H2 = W * ss, H * ss
    buf = bytearray(b"\xff" * (W2 * H2 * 3))
    color_cache = {}

    def rgb(c, default=(0, 0, 0)):
        key = (c, default)
        if key not in color_cache:
            color_cache[key] = bytes(int(round(v * 255)) for v in _rgb(c, default))
        return color_cache[key]

    def fill(pts, color, winding=False):
        # `pts` is one polygon, or (for glyphs) a list of contours filled together so holes stay open
        groups = pts if winding and pts and isinstance(pts[0][0], (list, tuple)) else [pts]
        if sum(len(g) for g in groups) < 3:
            return
        ys = [pt[1] for g in groups for pt in g]
        y0, y1 = max(0, int(math.floor(min(ys)))), min(H2 - 1, int(math.ceil(max(ys))))
        for iy in range(y0, y1 + 1):
            yc = iy + 0.5
            xs = []
            for pts_ in groups:
                n = len(pts_)
                for i in range(n):
                    (x1, y1_), (x2, y2_) = pts_[i], pts_[(i + 1) % n]
                    if (y1_ <= yc < y2_) or (y2_ <= yc < y1_):
                        xs.append((x1 + (yc - y1_) * (x2 - x1) / (y2_ - y1_), 1 if y2_ > y1_ else -1))
            if not xs:
                continue
            xs.sort()
            row = iy * W2 * 3
            if winding:
                wind, xa = 0, None
                for x, direction in xs:
                    if wind == 0:
                        xa = x
                    wind += direction
                    if wind == 0:
                        a, b = max(0, int(math.ceil(xa - 0.5))), min(W2, int(math.ceil(x - 0.5)))
                        if b > a:
                            buf[row + 3 * a:row + 3 * b] = color * (b - a)
            else:
                for i in range(0, len(xs) - 1, 2):
                    a, b = max(0, int(math.ceil(xs[i][0] - 0.5))), min(W2, int(math.ceil(xs[i + 1][0] - 0.5)))
                    if b > a:
                        buf[row + 3 * a:row + 3 * b] = color * (b - a)

    def seg(x1, y1, x2, y2, sw, color):
        L = math.hypot(x2 - x1, y2 - y1)
        if L == 0:
            return
        nx, ny = -(y2 - y1) / L * sw / 2, (x2 - x1) / L * sw / 2
        fill([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], color)

    def polyline(pts, sw, color, dash):
        if not dash:
            for a, b in zip(pts, pts[1:]):
                seg(a[0], a[1], b[0], b[1], sw, color)
            return
        on, off = (0.3, 0.9) if dash == "dotted" else (2.2, 1.4)
        for a, b in zip(pts, pts[1:]):
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            if L == 0:
                continue
            ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
            t = 0.0
            while t < L:
                t2 = min(t + on, L)
                seg(a[0] + ux * t, a[1] + uy * t, a[0] + ux * t2, a[1] + uy * t2, sw, color)
                t = t2 + off

    def rounded(x, y, w, h, r):
        pts = []
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for i in range(9):
                a = math.radians(a0 + i * 90 / 8)
                pts.append(((cx + r * math.cos(a)) * k, (cy + r * math.sin(a)) * k))
        return pts

    def to_px(pts):
        return [(x * k, y * k) for x, y in pts]

    fonts = {}

    def font(ch, bold):
        key = "bold" if bold else "reg"
        if key not in fonts:
            found = _find_font(bold) or _find_any_ttf()
            try:
                fonts[key] = _TTF(found) if found else None
            except Exception as exc:  # noqa
                print(f"[export] font {found} not usable for PNG: {exc}", file=sys.stderr)
                fonts[key] = None
        if fonts[key] is None or not fonts[key].has(ch):
            if "cjk" not in fonts:
                found = _find_cjk_font()
                try:
                    fonts["cjk"] = _TTF(found) if found else None
                except Exception:  # noqa
                    fonts["cjk"] = None
            if fonts["cjk"] is not None and fonts["cjk"].has(ch):
                return fonts["cjk"]
        return fonts[key]

    missing = set()
    for lid, label, prims in canvas.layers:
        for p in prims:
            op = p["op"]
            stroke = p.get("stroke") if p.get("stroke") not in (None, "none") else None
            fill_c = p.get("fill") if p.get("fill") not in (None, "none") else None
            if op == "rect":
                r = min(p.get("rx") or 0, p["w"] / 2, p["h"] / 2)
                pts = rounded(p["x"], p["y"], p["w"], p["h"], r) if r else to_px([(p["x"], p["y"]), (p["x"] + p["w"], p["y"]), (p["x"] + p["w"], p["y"] + p["h"]), (p["x"], p["y"] + p["h"])])
                if fill_c:
                    fill(pts, rgb(fill_c))
                if stroke:
                    if p.get("dash"):  # dotted / dashed border: stroke the four sides instead of filling a ring
                        ring = pts + pts[:1]
                        for a, b in zip(ring, ring[1:]):
                            polyline([a, b], p["sw"] * k, rgb(stroke), p["dash"])
                    else:
                        fill(pts, rgb(stroke))
                        inner = rounded(p["x"] + p["sw"] / 2, p["y"] + p["sw"] / 2, p["w"] - p["sw"], p["h"] - p["sw"], max(r - p["sw"] / 2, 0)) if r else \
                            to_px([(p["x"] + p["sw"] / 2, p["y"] + p["sw"] / 2), (p["x"] + p["w"] - p["sw"] / 2, p["y"] + p["sw"] / 2),
                                   (p["x"] + p["w"] - p["sw"] / 2, p["y"] + p["h"] - p["sw"] / 2), (p["x"] + p["sw"] / 2, p["y"] + p["h"] - p["sw"] / 2)])
                        fill(inner, rgb(fill_c) if fill_c else b"\xff\xff\xff")
            elif op == "line":
                polyline(to_px([(p["x1"], p["y1"]), (p["x2"], p["y2"])]), p["sw"] * k, rgb(stroke), p.get("dash"))
            elif op == "path":
                polyline(to_px([(n[0], n[1]) for _, n in _path_segments(p["d"])]), p["sw"] * k, rgb(stroke), p.get("dash"))
            elif op == "polygon":
                if stroke:
                    fill(to_px(p["pts"]), rgb(stroke))
                if fill_c or not stroke:
                    fill(to_px(p["pts"]), rgb(fill_c) if fill_c else b"\x00\x00\x00")
            elif op == "circle":
                pts = to_px([(p["cx"] + p["r"] * math.cos(2 * math.pi * i / 64), p["cy"] + p["r"] * math.sin(2 * math.pi * i / 64)) for i in range(64)])
                fill(pts, rgb(stroke) if stroke else rgb(fill_c))
                fill(to_px([(p["cx"] + (p["r"] - p["sw"] / 2) * math.cos(2 * math.pi * i / 64), p["cy"] + (p["r"] - p["sw"] / 2) * math.sin(2 * math.pi * i / 64)) for i in range(64)]),
                     rgb(fill_c) if fill_c else b"\xff\xff\xff")
            elif op == "text":
                txt, size = str(p["text"]), p["size"]
                ttf = font(txt[0] if txt else " ", p.get("weight") == "bold")
                scale = size * PT * k / ttf.upem if ttf else size * PT * k / 1000  # font units -> supersampled pixels
                widths = [ttf.adv[ttf.cmap.get(ord(c), 0)] * scale if ttf else size * PT * k * 0.5 for c in txt]
                width = sum(widths)
                x0 = p["x"] * k - (width / 2 if p["anchor"] == "middle" else width if p["anchor"] == "end" else 0)
                y0 = p["y"] * k + size * PT * k * 0.35
                rad = math.radians(p.get("rotate") or 0)
                cos_a, sin_a = math.cos(rad), math.sin(rad)
                pen = 0.0
                color = rgb(p.get("fill"))
                for ch, w in zip(txt, widths):
                    ttf_ch = font(ch, p.get("weight") == "bold")
                    if ttf_ch is None or not ttf_ch.has(ch):
                        missing.add(ch)
                        fill([(x0 + pen, y0 - size * PT * k * 0.7), (x0 + pen + w * 0.8, y0 - size * PT * k * 0.7), (x0 + pen + w * 0.8, y0), (x0 + pen, y0)], color)
                    else:
                        glyph_polys = []
                        for contour in ttf_ch.contours(ttf_ch.cmap[ord(ch)]):
                            pts = []
                            for gx, gy in _flatten_quad(contour):
                                gx, gy = x0 + pen + gx * scale, y0 - gy * scale
                                if p.get("rotate") is not None:
                                    dx, dy = gx - p["x"] * k, gy - p["y"] * k
                                    gx, gy = p["x"] * k + dx * cos_a - dy * sin_a, p["y"] * k + dx * sin_a + dy * cos_a
                                pts.append((gx, gy))
                            if len(pts) > 2:
                                glyph_polys.append(pts)
                        if glyph_polys:
                            fill(glyph_polys, color, winding=True)
                    pen += w
    rows = []
    for oy in range(H):
        top = buf[3 * W2 * 2 * oy:3 * W2 * (2 * oy + 1)]
        bottom = buf[3 * W2 * (2 * oy + 1):3 * W2 * (2 * oy + 2)]
        row = bytearray(3 * W)
        for channel in range(3):
            row[channel::3] = bytes((a + b + c + d) >> 2 for a, b, c, d in zip(top[channel::6], top[channel + 3::6],
                                                                              bottom[channel::6], bottom[channel + 3::6]))
        rows.append(b"\0" + bytes(row))
    ppm = round(dpi / 0.0254)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)))
        handle.write(chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1)))
        handle.write(chunk(b"IDAT", zlib.compress(b"".join(rows), 6)))
        handle.write(chunk(b"IEND", b""))
    canvas.png_missing_glyphs = sorted(missing)
    return True


def _pdf_from_primitives(canvas, path):
    try:
        from reportlab.pdfgen import canvas as rl_canvas
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except Exception as exc:  # noqa
        print(f"[export] reportlab unavailable: {exc}", file=sys.stderr)
        return False
    regular, bold = _find_font(False), _find_font(True)
    if regular:
        try:
            pdfmetrics.registerFont(TTFont("SciFig", regular))
        except Exception as exc:  # noqa
            print(f"[export] font {regular} not usable: {exc}", file=sys.stderr)
            regular = None
    if bold:
        try:
            pdfmetrics.registerFont(TTFont("SciFig-Bold", bold))
        except Exception as exc:  # noqa
            print(f"[export] font {bold} not usable: {exc}", file=sys.stderr)
            bold = None
    cjk_path = _find_cjk_font()
    if cjk_path:
        try:
            pdfmetrics.registerFont(TTFont("SciFigCJK", cjk_path))
        except Exception as exc:  # noqa
            print(f"[export] CJK font {cjk_path} not usable: {exc}", file=sys.stderr)
            cjk_path = None
    canvas.fonts_used = sorted({p for p in (regular, bold, cjk_path) if p})
    c = rl_canvas.Canvas(path, pagesize=(canvas.w * mm, canvas.h * mm))
    c.setTitle("scientific figure")
    for lid, label, prims in canvas.layers:
        for p in prims:
            op = p["op"]
            if op == "rect":
                dash = {"dotted": (0.3, 0.9), "dashed": (2.2, 1.4)}.get(p.get("dash") or "", None)
                if dash:
                    c.setDash(dash[0] * mm, dash[1] * mm)
                else:
                    c.setDash()
                c.setLineWidth(p["sw"] * mm)
                c.setStrokeColorRGB(*_rgb(p.get("stroke")))
                c.setFillColorRGB(*_rgb(p.get("fill")))
                c.roundRect(p["x"] * mm, (canvas.h - p["y"] - p["h"]) * mm, p["w"] * mm, p["h"] * mm,
                            (p.get("rx") or 0) * mm, stroke=1 if p.get("stroke") else 0,
                            fill=1 if p.get("fill") and p["fill"] != "none" else 0)
            elif op == "line":
                dash = {"dotted": (0.3, 0.9), "dashed": (2.2, 1.4)}.get(p.get("dash") or "", None)
                if dash:
                    c.setDash(dash[0] * mm, dash[1] * mm)
                else:
                    c.setDash()
                c.setLineWidth(p["sw"] * mm)
                c.setStrokeColorRGB(*_rgb(p.get("stroke")))
                c.line(p["x1"] * mm, (canvas.h - p["y1"]) * mm, p["x2"] * mm, (canvas.h - p["y2"]) * mm)
            elif op == "path":
                dash = {"dotted": (0.3, 0.9), "dashed": (2.2, 1.4)}.get(p.get("dash") or "", None)
                if dash:
                    c.setDash(dash[0] * mm, dash[1] * mm)
                else:
                    c.setDash()
                c.setLineWidth(p["sw"] * mm)
                c.setStrokeColorRGB(*_rgb(p.get("stroke")))
                pth = c.beginPath()
                for seg, nums in _path_segments(p["d"]):
                    pts = [(nums[i] * mm, (canvas.h - nums[i + 1]) * mm) for i in range(0, len(nums), 2)]
                    if seg == "M":
                        pth.moveTo(*pts[0])
                    else:
                        for q in pts:
                            pth.lineTo(*q)
                c.drawPath(pth, stroke=1, fill=0)
            elif op == "polygon":
                c.setFillColorRGB(*_rgb(p.get("fill")))
                c.setStrokeColorRGB(*_rgb(p.get("stroke")))
                pth = c.beginPath()
                pth.moveTo(p["pts"][0][0] * mm, (canvas.h - p["pts"][0][1]) * mm)
                for x, y in p["pts"][1:]:
                    pth.lineTo(x * mm, (canvas.h - y) * mm)
                pth.close()
                c.drawPath(pth, stroke=1 if p.get("stroke") else 0, fill=1)
            elif op == "circle":
                c.setLineWidth(p["sw"] * mm)
                c.setStrokeColorRGB(*_rgb(p.get("stroke")))
                c.setFillColorRGB(*_rgb(p.get("fill")))
                c.circle(p["cx"] * mm, (canvas.h - p["cy"]) * mm, p["r"] * mm, stroke=1, fill=1)
            elif op == "text":
                size = p["size"]
                registered = set(pdfmetrics.getRegisteredFontNames())
                txt = str(p["text"])
                if _has_cjk(txt) and "SciFigCJK" in registered:
                    font = "SciFigCJK"
                elif p.get("weight") == "bold":
                    font = "SciFig-Bold" if "SciFig-Bold" in registered else "Helvetica-Bold"
                else:
                    font = "SciFig" if "SciFig" in registered else "Helvetica"
                c.setFont(font, size)
                c.setFillColorRGB(*_rgb(p.get("fill")))
                x = p["x"] * mm
                txt = str(p["text"])
                if p.get("rotate") is not None:
                    c.saveState()
                    c.translate(x, (canvas.h - p["y"]) * mm)
                    c.rotate(p["rotate"])
                    if p["anchor"] == "middle":
                        c.drawCentredString(0, -size * 0.35, txt)
                    elif p["anchor"] == "end":
                        c.drawRightString(0, -size * 0.35, txt)
                    else:
                        c.drawString(0, -size * 0.35, txt)
                    c.restoreState()
                elif p["anchor"] == "middle":
                    c.drawCentredString(x, (canvas.h - p["y"]) * mm, txt)
                elif p["anchor"] == "end":
                    c.drawRightString(x, (canvas.h - p["y"]) * mm, txt)
                else:
                    c.drawString(x, (canvas.h - p["y"]) * mm, txt)
    c.showPage()
    c.save()
    return True


def _path_segments(d):
    """Parse 'M x,y H x V y H x' into absolute points."""
    toks = re.findall(r"[MHVZ]|-?\d+\.?\d*", d)
    segs, cur, i = [], None, 0
    while i < len(toks):
        t = toks[i]
        if t == "M":
            cur = (float(toks[i + 1]), float(toks[i + 2]))
            segs.append(("M", [cur[0], cur[1]]))
            i += 3
        elif t == "H":
            cur = (float(toks[i + 1]), cur[1])
            segs.append(("L", [cur[0], cur[1]]))
            i += 2
        elif t == "V":
            cur = (cur[0], float(toks[i + 1]))
            segs.append(("L", [cur[0], cur[1]]))
            i += 2
        else:
            i += 1
    return segs


def _rgb(hexcolor, default=(0, 0, 0)):
    if not hexcolor or hexcolor == "none":
        return default
    if not hexcolor.startswith("#"):
        hexcolor = {"black": "#000000", "white": "#FFFFFF", "red": "#FF0000", "gray": "#808080",
                   "grey": "#808080", "blue": "#0000FF", "green": "#008000"}.get(hexcolor.lower(), "#000000")
    h = hexcolor.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _png_from_primitives(canvas, path, dpi):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:  # noqa
        print(f"[export] Pillow unavailable: {exc}", file=sys.stderr)
        return False
    s = dpi / 25.4
    img = Image.new("RGB", (max(1, round(canvas.w * s)), max(1, round(canvas.h * s))), "white")
    dr = ImageDraw.Draw(img)

    def X(v):
        return v * s

    def Y(v):
        return v * s

    fonts = {}

    def font(sz, bold, cjk=False):
        # sz is in points -> pixels = sz * (25.4/72) mm * (dpi/25.4) px/mm
        key = (max(1, round(sz * PT * s)), bold, cjk)
        if key not in fonts:
            fp = _find_cjk_font() if cjk else _find_font(bold)
            if cjk and not fp:
                fp = _find_font(bold)
            try:
                fonts[key] = ImageFont.truetype(fp, key[0]) if fp else ImageFont.load_default()
            except Exception:  # noqa
                fonts[key] = ImageFont.load_default()
        return fonts[key]

    def dashed_line(x1, y1, x2, y2, fill, width, dash):
        if not dash:
            dr.line([X(x1), Y(y1), X(x2), Y(y2)], fill=fill, width=max(1, int(round(width * s))))
            return
        on, off = (0.3, 0.9) if dash == "dotted" else (2.2, 1.4)
        L = math.hypot(x2 - x1, y2 - y1)
        if L == 0:
            return
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        t = 0.0
        while t < L:
            t2 = min(t + on, L)
            dr.line([X(x1 + ux * t), Y(y1 + uy * t), X(x1 + ux * t2), Y(y1 + uy * t2)], fill=fill,
                    width=max(1, int(round(width * s))))
            t = t2 + off

    def polyline(pts, fill, width, dash):
        for a, b in zip(pts, pts[1:]):
            dashed_line(a[0], a[1], b[0], b[1], fill, width, dash)

    for lid, label, prims in canvas.layers:
        for p in prims:
            op = p["op"]
            stroke = p.get("stroke") if p.get("stroke") not in (None, "none") else None
            fill = p.get("fill") if p.get("fill") not in (None, "none") else None
            if op == "rect":
                box = [X(p["x"]), Y(p["y"]), X(p["x"] + p["w"]), Y(p["y"] + p["h"])]
                if p.get("dash") and stroke:  # dotted / dashed frame: fill first, then stroke a dashed outline
                    r = p.get("rx") or 0
                    if fill:
                        dr.rounded_rectangle(box, radius=r * s, fill=fill, outline=None)
                    ring = []
                    for cx, cy, a0 in ((p["x"] + p["w"] - r, p["y"] + r, -90), (p["x"] + p["w"] - r, p["y"] + p["h"] - r, 0),
                                       (p["x"] + r, p["y"] + p["h"] - r, 90), (p["x"] + r, p["y"] + r, 180)):
                        for i in range(9):
                            a = math.radians(a0 + i * 90 / 8)
                            ring.append((cx + r * math.cos(a), cy + r * math.sin(a)))
                    polyline(ring + ring[:1], stroke, p["sw"], p["dash"])
                    continue
                if p.get("rx"):
                    dr.rounded_rectangle(box, radius=p["rx"] * s, fill=fill, outline=stroke,
                                         width=max(1, int(round(p["sw"] * s))) if stroke else 1)
                else:
                    dr.rectangle(box, fill=fill, outline=stroke, width=max(1, int(round(p["sw"] * s))) if stroke else 1)
            elif op == "line":
                dashed_line(p["x1"], p["y1"], p["x2"], p["y2"], stroke, p["sw"], p.get("dash"))
            elif op == "path":
                pts = []
                for seg, nums in _path_segments(p["d"]):
                    if seg == "M":
                        pts = [(nums[0], nums[1])]
                    else:
                        pts.append((nums[0], nums[1]))
                        polyline(pts, stroke, p["sw"], p.get("dash"))
                        pts = [pts[-1]]
            elif op == "polygon":
                dr.polygon([(X(x), Y(y)) for x, y in p["pts"]], fill=fill, outline=stroke)
            elif op == "circle":
                dr.ellipse([X(p["cx"] - p["r"]), Y(p["cy"] - p["r"]), X(p["cx"] + p["r"]), Y(p["cy"] + p["r"])],
                           fill=fill, outline=stroke)
            elif op == "text":
                f = font(p["size"], p.get("weight") == "bold", _has_cjk(p["text"]))
                txt = str(p["text"])
                tw = dr.textlength(txt, font=f)
                x = X(p["x"]) - (tw / 2 if p["anchor"] == "middle" else tw if p["anchor"] == "end" else 0)
                y = Y(p["y"]) - p["size"] * PT * s * 0.8
                if p.get("rotate") is not None:
                    fh = p["size"] * PT * s
                    tmp = Image.new("RGBA", (int(tw) + 4, int(fh) + 4), (255, 255, 255, 0))
                    ImageDraw.Draw(tmp).text((2, 2), txt, font=f, fill=fill or "black")
                    tmp = tmp.rotate(-p["rotate"], expand=True, resample=Image.BICUBIC)
                    img.paste(tmp, (int(X(p["x"]) - tmp.size[0] / 2), int(Y(p["y"]) - fh * 0.35 - tmp.size[1] / 2)), tmp)
                else:
                    dr.text((x, y), txt, font=f, fill=fill or "black")
    img.save(path, dpi=(dpi, dpi))
    return True


def check_exports(out_dir, stem, canvas, dpi):
    """Measure the exported files against the figure/preset targets."""
    checks, files = [], []
    preset = check_exports.preset if hasattr(check_exports, "preset") else {}
    min_dpi = preset.get("min_dpi", 300)
    min_font = preset.get("min_font_pt", 5)
    min_lw = preset.get("min_line_width_pt", 0.25)
    # SVG checks (editable source)
    svg_path = os.path.join(out_dir, stem + ".svg")
    root = ET.parse(svg_path).getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    texts = root.findall(".//s:text", ns)
    images = root.findall(".//s:image", ns)
    layers = [g.get("id") for g in root.findall("s:g", ns)]
    sizes = [float(t.get("font-size")) for t in texts if t.get("font-size")]
    sws = []
    for el in root.iter():
        v = el.get("stroke-width")
        if v:
            sws.append(float(v))
    files.append({"path": stem + ".svg", "kind": "editable-source", "bytes": os.path.getsize(svg_path),
                  "text_elements": len(texts), "layers": layers,
                  "raster_images": len(images), "min_font_pt": min(sizes) if sizes else None,
                  "min_stroke_pt": min(sws) * 1 / PT if sws else None})
    checks.append({"check": "text kept as editable <text> (not paths)", "result": "pass" if len(texts) > 0 else "fail",
                   "detail": f"{len(texts)} text elements"})
    checks.append({"check": "no raster <image> inside the SVG", "result": "pass" if not images else "fail",
                   "detail": f"{len(images)} image elements"})
    checks.append({"check": "layers present (canvas/compartments/relations/entities/legend/annotations)",
                   "result": "pass" if all(l in layers for l in ("layer-canvas", "layer-relations", "layer-entities",
                                                                  "layer-legend", "layer-annotations")) else "fail",
                   "detail": ",".join(layers)})
    checks.append({"check": f"minimum font size >= {min_font} pt", "result": "pass" if sizes and min(sizes) >= min_font else "fail",
                   "detail": f"min {min(sizes) if sizes else None} pt"})
    checks.append({"check": f"minimum stroke width >= {min_lw} pt", "result": "pass" if sws and min(sws) / PT >= min_lw else "fail",
                   "detail": f"min {min(sws) / PT if sws else None} pt"})
    # PDF
    pdf_path = os.path.join(out_dir, stem + ".pdf")
    if os.path.exists(pdf_path):
        info = {"path": stem + ".pdf", "kind": "export", "bytes": os.path.getsize(pdf_path)}
        try:
            try:
                from pypdf import PdfReader
            except Exception:  # noqa
                raise RuntimeError("pypdf is not installed")
            rd = PdfReader(pdf_path)
            pg = rd.pages[0]
            w_mm = float(pg.mediabox.width) * 25.4 / 72
            h_mm = float(pg.mediabox.height) * 25.4 / 72
            fonts = []
            res = pg.get("/Resources") or {}
            fdict = res.get("/Font") or {}
            for k in fdict.keys():
                f = fdict[k].get_object()
                desc = f.get("/FontDescriptor")
                emb = bool(desc and any(x in desc for x in ("/FontFile", "/FontFile2", "/FontFile3")))
                embedded_type = "embedded" if emb else "standard-14 (not embedded, viewer-supplied)"
                if not emb and "/DescendantFonts" in f:
                    embedded_type = "embedded"  # Type0 font: the descriptor sits on the descendant font
                    try:
                        df = f["/DescendantFonts"][0].get_object()
                        ddesc = df.get("/FontDescriptor")
                        embedded_type = "embedded" if ddesc and any(
                            x in ddesc for x in ("/FontFile", "/FontFile2", "/FontFile3")) else "unknown"
                    except Exception:  # noqa
                        embedded_type = "unknown"
                fonts.append({"font": str(f.get("/BaseFont")), "embedding": embedded_type})
        except Exception as exc:  # noqa
            # Standard-library inspection of the PDF source (page box and embedded font programs)
            with open(pdf_path, "rb") as handle:
                raw = handle.read()
            box = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", raw)
            if box:
                w_mm = float(box.group(3)) * 25.4 / 72
                h_mm = float(box.group(4)) * 25.4 / 72
                names = sorted(set(m.decode("latin-1") for m in re.findall(rb"/BaseFont\s*/([A-Za-z0-9+\-]+)", raw)))
                embedded = [n for n in names if not n.startswith("Helvetica") and not n.startswith("Courier")]
                fonts = [{"font": "/" + n, "embedding": "embedded" if n in embedded else "standard-14 (not embedded, viewer-supplied)"}
                         for n in names]
                if not fonts:
                    fonts = [{"font": "(no text)", "embedding": "embedded" if b"/FontFile2" in raw else "none"}]
                info["inspected_with"] = "pypdf" if "PdfReader" in dir() else "stdlib"
            else:
                info["error"] = f"pdf inspection failed: {exc}"
                w_mm, h_mm, fonts = 0.0, 0.0, []
        info.update({"page_mm": [round(w_mm, 2), round(h_mm, 2)], "fonts": fonts,
                     "color_space": "RGB (DeviceRGB)", "vector": True})
        files.append(info)
        checks.append({"check": "PDF page size equals canvas size (mm)",
                           "result": "pass" if abs(w_mm - canvas.w) < 1 and abs(h_mm - canvas.h) < 1 else "fail",
                           "detail": f"{w_mm:.1f}x{h_mm:.1f} mm vs {canvas.w:.1f}x{canvas.h:.1f} mm"})
        checks.append({"check": "PDF fonts embedded (standard-14 viewer fonts are acceptable but not embedded)",
                       "result": "pass" if fonts and all(f["embedding"] != "unknown" for f in fonts) else "warn",
                       "detail": "; ".join(f"{f['font']}: {f['embedding']}" for f in fonts) or "no font info"})
        checks.append({"check": "colour space is RGB; convert to CMYK only if the journal requires it",
                       "result": "pass", "detail": "DeviceRGB"})
    else:
        checks.append({"check": "PDF export exists", "result": "fail", "detail": f"{stem}.pdf was not written"})
    # PNG
    png_path = os.path.join(out_dir, stem + ".png")
    if os.path.exists(png_path):
        try:
            try:
                from PIL import Image
                im = Image.open(png_path)
                pixels = list(im.size)
            except Exception:  # noqa
                with open(png_path, "rb") as handle:
                    header = handle.read(24)
                if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
                    raise RuntimeError("not a PNG file")
                pixels = [struct.unpack(">II", header[16:24])[0], struct.unpack(">II", header[16:24])[1]]
            eff = pixels[0] / (canvas.w / 25.4)
            files.append({"path": stem + ".png", "kind": "export", "pixels": pixels, "effective_dpi": round(eff),
                          "bytes": os.path.getsize(png_path)})
            checks.append({"check": f"PNG effective resolution >= {min_dpi} dpi", "result": "pass" if eff >= min_dpi * 0.99 else "fail",
                           "detail": f"{eff:.0f} dpi, {pixels[0]}x{pixels[1]} px"})
        except Exception as exc:  # noqa
            checks.append({"check": "PNG inspectable", "result": "warn", "detail": str(exc)})
    else:
        checks.append({"check": "PNG export exists", "result": "fail", "detail": f"{stem}.png was not written"})
    return {"ok": all(c["result"] != "fail" for c in checks), "checks": checks, "files": files}


# ----------------------------------------------------------------------------- SVG inspection / editing
def inspect_svg(path):
    root = ET.parse(path).getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    out = {"file": path, "size": root.get("width"), "viewBox": root.get("viewBox"), "groups": [], "texts": [],
           "images": len(root.findall(".//s:image", ns))}
    for g in root.findall(".//s:g", ns):
        if g.get("id"):
            out["groups"].append({"id": g.get("id"), "label": g.get("{http://www.inkscape.org/namespaces/inkscape}label"),
                                  "children": len(list(g))})
    for t in root.findall(".//s:text", ns):
        out["texts"].append({"id": t.get("id"), "text": "".join(t.itertext()), "font_size": t.get("font-size")})
    return out


def edit_svg(svg_in, svg_out, ops):
    """ops: list of dicts {op: set_text|set_attr|delete|set_source, ...}. Everything else is preserved."""
    tree = ET.parse(svg_in)
    root = tree.getroot()
    changes = []
    idx = {}
    for el in root.iter():
        if el.get("id"):
            idx[el.get("id")] = el

    def record(kind, target, before, after, source=None, reason=None):
        changes.append({"change_id": f"CH{len(changes) + 1}", "op": kind, "target": target, "before": before,
                        "after": after, "source": source, "reason": reason, "at": now_iso()})

    def fit_text(el, text):
        """Keep an edited entity label inside its box: shrink the font when the new text is wider
        than the box (never below the 5 pt journal minimum); report what could not be fitted."""
        eid = el.get("id") or ""
        box = idx.get(eid.replace("-text", "-box")) if eid.endswith("-text") else None
        if box is None or box.tag.split("}")[-1] != "rect" or not el.get("font-size"):
            return None
        fs = float(el.get("font-size"))
        avail = float(box.get("width")) - 3.2
        if avail <= 0 or text_w(text, fs) <= avail:
            return None
        new_fs = max(5.0, math.floor(fs * avail / text_w(text, fs) * 10) / 10)
        if text_w(text, new_fs) <= avail + 0.05:
            el.set("font-size", "%.2f" % new_fs)
            return f"font-size {fs:g} -> {new_fs:g} pt so the new label fits its box"
        return "the new label is wider than its box even at 5 pt; use a shorter label or rebuild from model.json"

    for op in ops:
        kind = op.get("op")
        reason = op.get("reason")
        source = op.get("source")
        if kind == "set_text":
            el = idx.get(op["id"])
            if el is None:
                raise Fail(f"set_text: no element with id {op['id']}")
            before = "".join(el.itertext())
            for ch in list(el):
                el.remove(ch)
            el.text = op["text"]
            if source:
                el.set("data-source", source)
            note = fit_text(el, op["text"])
            record("set_text", op["id"], before, op["text"], source, " ; ".join(x for x in (reason, note) if x))
        elif kind == "replace_text":
            hits = [t for t in root.iter("{http://www.w3.org/2000/svg}text") if "".join(t.itertext()).strip() == op["old"].strip()]
            if not hits:
                raise Fail(f"replace_text: no text element equals {op['old']!r}")
            for el in hits:
                before = "".join(el.itertext())
                for ch in list(el):
                    el.remove(ch)
                el.text = op["new"]
                note = fit_text(el, op["new"])
                record("replace_text", el.get("id") or "(no id)", before, op["new"], source,
                       " ; ".join(x for x in (reason, note) if x))
        elif kind == "set_attr":
            el = idx.get(op["id"])
            if el is None:
                raise Fail(f"set_attr: no element with id {op['id']}")
            before = el.get(op["attr"])
            if op["value"] is None:
                el.attrib.pop(op["attr"], None)
            else:
                el.set(op["attr"], str(op["value"]))
            record("set_attr", op["id"], before, op["value"], source, reason)
        elif kind == "set_source":
            el = idx.get(op["id"])
            if el is None:
                raise Fail(f"set_source: no element with id {op['id']}")
            before = el.get("data-source")
            el.set("data-source", op["source"])
            record("set_source", op["id"], before, op["source"], op["source"], reason)
        elif kind == "delete":
            el = idx.get(op["id"])
            if el is None:
                raise Fail(f"delete: no element with id {op['id']}")
            parent = {c: p for p in root.iter() for c in p}.get(el)
            if parent is None:
                raise Fail(f"delete: {op['id']} has no parent")
            parent.remove(el)
            record("delete", op["id"], "present", "removed", source, reason)
        else:
            raise Fail(f"unknown edit op {kind}")
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("inkscape", "http://www.inkscape.org/namespaces/inkscape")
    tree.write(svg_out, encoding="utf-8", xml_declaration=True)
    return changes


# ----------------------------------------------------------------------------- result.json
def contract_fields(contract):
    """Field names demanded by an output_contract, whatever shape the case.json uses."""
    def name_of(item):
        if isinstance(item, str):
            return item.strip()
        if isinstance(item, dict):
            for key in ("name", "key", "field", "path", "id"):
                if item.get(key):
                    return str(item[key]).strip()
        return ""
    if isinstance(contract, str):
        return [contract.strip()] if contract.strip() else []
    if isinstance(contract, list):
        return [n for n in (name_of(i) for i in contract) if n]
    if isinstance(contract, dict):
        for key in ("required", "required_fields", "fields", "keys", "properties", "result", "result_json"):
            if contract.get(key):
                inner = contract_fields(contract[key])
                if inner:
                    return inner
        return [k for k in contract if not str(k).startswith("_")]
    return []


def _norm_key(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _has_path(obj, path):
    cur = obj
    for part in str(path).split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return True


def apply_output_contract(result, case, out_dir):
    """Make result.json contain every field named by case.json's output_contract.
    Existing content is reused under its contract name; anything the run cannot truthfully produce is
    left as null and listed in provenance.output_contract (never invented)."""
    if not isinstance(case, dict) or "output_contract" not in case:
        return result
    fields = contract_fields(case.get("output_contract"))
    if not fields:
        return result
    mr = result.get("main_result", {})
    artifacts = [{"path": f, "bytes": os.path.getsize(os.path.join(out_dir, f))}
                 for f in sorted(os.listdir(out_dir)) if os.path.isfile(os.path.join(out_dir, f))]
    alias = {
        "caseid": ("top", "case_id"), "status": ("top", "status"), "statusnote": ("top", "status_note"),
        "input": ("top", "input"), "sources": ("top", "sources"), "evidence": ("top", "evidence"),
        "provenance": ("top", "provenance"), "validation": ("top", "validation"),
        "exportchecks": ("top", "export_checks"), "uncertainty": ("top", "uncertainty"),
        "changerecords": ("top", "change_records"), "editrecords": ("top", "change_records"),
        "humanconfirmation": ("top", "human_confirmation"),
        "mainresult": ("top", "main_result"), "figure": ("mr", "figure"),
        "editablesource": ("mr", "editable_source"), "sourcefile": ("mr", "editable_source"),
        "svg": ("mr", "editable_source"), "exports": ("mr", "exports"), "exportfiles": ("mr", "exports"),
        "model": ("mr", "model"), "datamapping": ("new", "data_mapping"),
        "artifacts": ("new", "artifacts"), "files": ("new", "artifacts"), "outputs": ("new", "artifacts"),
        "outputfiles": ("new", "artifacts"), "editableartifact": ("new", "artifacts"),
    }
    filled = {}
    for name in fields:
        if _has_path(result, name):
            filled[name] = "present"
            continue
        key = _norm_key(name)
        target = alias.get(key)
        value = None
        how = None
        if target and target[0] == "top" and target[1] in result:
            value, how = result[target[1]], "alias of " + target[1]
        elif target and target[0] == "mr" and target[1] in mr:
            value, how = mr[target[1]], "alias of main_result." + target[1]
        elif target and target[0] == "new" and target[1] == "artifacts":
            value, how = artifacts, "files written to the output directory"
        elif target and target[0] == "new" and target[1] == "data_mapping" and "data_mapping" in result:
            value, how = result["data_mapping"], "alias of data_mapping"
        result[name] = value
        filled[name] = how or "null: this run cannot produce this field (see status_note / uncertainty)"
    result.setdefault("provenance", {})["output_contract"] = {"fields": fields, "filled": filled}
    return result


def data_mapping_of(model):
    """Table column -> series -> legend item mapping, so the legend can be checked against the data table."""
    chart = model.get("chart")
    if not chart:
        return None
    rows = chart.get("rows", []) or []
    series = []
    for i, s in enumerate(chart.get("series", [])):
        vals = [r.get(s["key"]) for r in rows]
        series.append({"legend_label": s.get("label", s["key"]), "column": s.get("column", s["key"]),
                        "color": s.get("color") or PALETTE[i % len(PALETTE)],
                        "n_values": sum(1 for v in vals if v is not None and v != "")})
    legend_series = [it for it in build_legend(model) if it["type"] == "series"]
    return {"data_table": chart.get("data_table"), "x": chart.get("x"), "y": chart.get("y"), "n_rows": len(rows),
            "series": series, "legend_items": len(legend_series),
            "legend_matches_series": len(legend_series) == len(chart.get("series", []))}


def compose_result(model, out_dir, stem, validation, export_report, export_checks, status, note, case=None):
    fig = model["figure"]
    sources = model["sources"]
    evidence = []
    for e in model["entities"]:
        evidence.append({"element": e["id"], "kind": "entity", "label": e["label"], "sources": src_ids(model, e)})
    for r in model["relations"]:
        evidence.append({"element": r["id"], "kind": "relation", "type": r.get("type"), "from": r.get("from"),
                         "to": r.get("to"), "label": r.get("label"), "sources": src_ids(model, r)})
    for c in model["compartments"]:
        evidence.append({"element": c["id"], "kind": "compartment", "label": c["label"], "members": c.get("members"),
                         "sources": src_ids(model, c)})
    if model.get("chart"):
        ch = model["chart"]
        evidence.append({"element": "chart", "kind": "chart", "type": ch.get("type"), "x": ch.get("x"),
                          "y": ch.get("y"), "series": [s.get("key") for s in ch.get("series", [])],
                          "n_rows": len(ch.get("rows", [])), "data_table": ch.get("data_table"),
                          "sources": src_ids(model, ch)})
    files = export_report.get("files", []) if export_report else []
    exports = []
    for f in files:
        chk = next((c for c in export_checks["files"] if c["path"] == f["path"]), {})
        exports.append({"path": f["path"], "format": f["kind"], "engine": export_report["engine"].get(f["kind"]),
                       "bytes": chk.get("bytes"), "page_mm": chk.get("page_mm"), "pixels": chk.get("pixels"),
                       "effective_dpi": chk.get("effective_dpi"), "fonts": chk.get("fonts"),
                       "color_space": chk.get("color_space")})
    result = {
        "schema": "sci-figure-result/v1",
        "case_id": model["case_id"],
        "status": status,
        "status_note": note,
        "input": {"case_json": model.get("input", {}).get("case_json"), "task_md": model.get("input", {}).get("task_md"),
                  "materials": model.get("materials", [])},
        "main_result": {
            "figure": {"id": fig["id"], "title": fig["title"], "width_mm": fig["width_mm"], "height_mm": fig["height_mm"],
                       "preset": fig.get("preset")},
            "editable_source": {"path": stem + ".svg", "format": "svg", "text_editable": True,
                                "layers": [l for l in export_checks["files"][0]["layers"]] if export_checks["files"] else [],
                                "raster_images": export_checks["files"][0]["raster_images"] if export_checks["files"] else None},
            "exports": exports,
            "model": {"path": "model.json", "sha256": sha256_file(os.path.join(out_dir, "model.json")),
                      "schema": model["schema"]},
        },
        "sources": sources,
        "evidence": evidence,
        "provenance": {"generator": f"sci_figure.py {VERSION}", "generated_at": now_iso(),
                       "layout": "deterministic longest-path layering + barycentre ordering",
                       "export_engine": export_report.get("engine", {}) if export_report else {}},
        "validation": {"ok": validation["ok"], "errors": validation["errors"], "warnings": validation["warnings"],
                       "layout_warnings": model.get("_layout_warnings", [])},
        "export_checks": export_checks["checks"],
        "data_mapping": data_mapping_of(model),
        "uncertainty": model.get("uncertainty", []),
        "change_records": model.get("change_records", []),
        "human_confirmation": model.get("human_confirmed", []),
    }
    if isinstance(case, dict):
        # the result must carry the case's own identifier, whatever the working model was called
        if case.get("case_id") and case["case_id"] != result["case_id"]:
            result["provenance"]["case_id_source"] = f"case.json (working model used {result['case_id']!r})"
        result["case_id"] = case.get("case_id") or result["case_id"]
        result = apply_output_contract(result, case, out_dir)
    return result


# ----------------------------------------------------------------------------- commands
def cmd_new(args):
    out = args.out
    mat_dir = args.materials
    materials = []
    if mat_dir and os.path.isdir(mat_dir):
        for name in sorted(os.listdir(mat_dir)):
            p = os.path.join(mat_dir, name)
            if os.path.isfile(p):
                materials.append({"id": f"M{len(materials) + 1}", "path": os.path.relpath(p, os.path.dirname(out) or "."),
                                  "type": os.path.splitext(name)[1].lstrip(".").lower(), "note": ""})
    skeleton = {
        "schema": SCHEMA, "case_id": args.case_id,
        "input": {"case_json": args.input_case, "task_md": args.input_task},
        "materials": materials,
        "figure": {"id": "Figure 1", "title": "", "width_mm": 183, "height_mm": 110, "font_size_pt": 7,
                   "preset": "generic"},
        "sources": {"S1": {"material": "M1", "locator": "page / section / line", "quote": "verbatim sentence from the material"}},
        "entities": [{"id": "E1", "label": "entity label exactly as in the source", "kind": "protein", "source": ["S1"]}],
        "compartments": [],
        "relations": [],
        "chart": None,
        "legend": {"items": []},
        "notes": [], "uncertainty": [], "human_confirmed": [], "change_records": []
    }
    dump_json(out, skeleton)
    print(f"wrote {out} ({len(materials)} materials listed)")
    return 0


def cmd_validate(args):
    model = load_model(args.model)
    v = validate_model(model)
    dump_json(args.out or os.path.join(os.path.dirname(os.path.abspath(args.model)), "validation.json"), v)
    print(json.dumps(v, ensure_ascii=False, indent=2))
    return 0 if v["ok"] else 1


def cmd_build(args):
    model_path = os.path.abspath(args.model)
    model = load_model(model_path)
    model.setdefault("input", {})
    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    # keep the model next to the outputs (the editable "data" of the figure)
    dump_json(os.path.join(out_dir, "model.json"), model)
    v = validate_model(model)
    dump_json(os.path.join(out_dir, "validation.json"), v)
    if not v["ok"] and not args.force:
        print("VALIDATION FAILED (fix model.json or pass --force):", file=sys.stderr)
        for e in v["errors"]:
            print(f"  - {e}", file=sys.stderr)
        return 1
    stem = args.stem
    svg_path = os.path.join(out_dir, stem + ".svg")
    canvas = layout_and_render(model, svg_path)
    export = {}
    checks = {"ok": False, "checks": [{"check": "exports", "result": "fail", "detail": "not run"}], "files": []}
    if not args.no_export:
        export = export_backend(canvas, out_dir, stem, args.dpi, pdf=not args.no_pdf, png=not args.no_png, backend=args.backend)
        check_exports.preset = load_preset(model["figure"].get("preset"))
        checks = check_exports(out_dir, stem, canvas, args.dpi)
    dump_json(os.path.join(out_dir, "export_report.json"), {"engine": export.get("engine", {}),
                                                             "engine_errors": export.get("engine_errors", []),
                                                             "files": export.get("files", []), "dpi": args.dpi})
    dump_json(os.path.join(out_dir, "export_checks.json"), checks)
    status = "complete" if (v["ok"] and checks["ok"]) else ("partial" if os.path.exists(svg_path) else "failed")
    note = "" if status == "complete" else "see validation.json / export_checks.json"
    result = compose_result(model, out_dir, stem, v, export, checks, status, note, load_case(args.case, model))
    dump_json(os.path.join(out_dir, "result.json"), result)
    print(f"status={status}")
    for name, how in (result.get("provenance", {}).get("output_contract") or {}).get("filled", {}).items():
        if how.startswith("null"):
            print(f"  output_contract field {name!r} could not be produced by this run: {how}")
    print(f"  {svg_path}")
    for f in export.get("files", []):
        print(f"  {os.path.join(out_dir, f['path'])}")
    for w in v["warnings"]:
        print(f"  warning: {w}")
    for c in checks["checks"]:
        print(f"  [{'pass' if c['result'] == 'pass' else c['result']}] {c['check']}: {c.get('detail', '')}")
    return 0 if status == "complete" else 2


def load_case(path, model=None):
    """Read case.json: the path given with --case, else the case path recorded in the model (usually /input/case.json).
    Returns None when no readable case file exists; that is not an error for the build itself."""
    for candidate in (path, (model or {}).get("input", {}).get("case_json"), (model or {}).get("input", {}).get("case"),
                      "/input/case.json"):
        if candidate and os.path.isfile(candidate):
            try:
                data = read_json(candidate)
                return data if isinstance(data, dict) else None
            except Exception as exc:  # noqa
                print(f"[case] {candidate} could not be read: {exc}", file=sys.stderr)
                return None
    return None


def load_preset(name):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "presets", "journal-presets.json")
    try:
        presets = read_json(path)
        return presets.get(name, presets.get("generic", {}))
    except Exception:  # noqa
        return {}


def cmd_export(args):
    canvas_w, canvas_h = svg_size(args.svg)
    from types import SimpleNamespace
    canvas = SimpleNamespace(w=canvas_w, h=canvas_h, layers=parse_svg_prims(args.svg))
    out_dir = os.path.dirname(os.path.abspath(args.svg))
    stem = os.path.splitext(os.path.basename(args.svg))[0]
    rep = export_backend(canvas, out_dir, stem, args.dpi, backend=args.backend)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


def svg_size(path):
    root = ET.parse(path).getroot()
    def mm(v):
        m = re.match(r"([\d.]+)\s*(mm|pt|px|in)?", v or "")
        n = float(m.group(1)); u = m.group(2) or "px"
        return n * {"mm": 1, "pt": PT, "px": 25.4 / 96, "in": 25.4}[u]
    return mm(root.get("width")), mm(root.get("height"))


def parse_svg_prims(path):
    """Re-read the primitives written by write_svg (for the fallback export backends)."""
    ns = {"s": "http://www.w3.org/2000/svg"}
    root = ET.parse(path).getroot()
    layers = []
    for g in root.findall("s:g", ns):
        prims = []
        for el in g:
            tag = el.tag.split("}")[1]
            dash = el.get("stroke-dasharray")
            dash = {"0.3,0.9": "dotted", "2.2,1.4": "dashed"}.get(dash, dash)
            base = {"id": el.get("id"), "data": el.get("data-source"), "stroke": el.get("stroke"),
                    "sw": float(el.get("stroke-width", 0.5)), "dash": dash, "fill": el.get("fill")}
            if tag == "rect":
                prims.append(dict(base, op="rect", x=float(el.get("x")), y=float(el.get("y")), w=float(el.get("width")),
                                 h=float(el.get("height")), rx=float(el.get("rx", 0))))
            elif tag == "line":
                prims.append(dict(base, op="line", x1=float(el.get("x1")), y1=float(el.get("y1")), x2=float(el.get("x2")),
                                 y2=float(el.get("y2"))))
            elif tag == "path":
                prims.append(dict(base, op="path", d=el.get("d")))
            elif tag == "polygon":
                pts = [tuple(float(v) for v in p.split(",")) for p in el.get("points").split()]
                prims.append(dict(base, op="polygon", pts=pts))
            elif tag == "circle":
                prims.append(dict(base, op="circle", cx=float(el.get("cx")), cy=float(el.get("cy")), r=float(el.get("r"))))
            elif tag == "text":
                rot = None
                m = re.search(r"rotate\(([-\d.]+)", el.get("transform") or "")
                if m:
                    rot = float(m.group(1))
                prims.append(dict(base, op="text", x=float(el.get("x")), y=float(el.get("y")), text="".join(el.itertext()),
                                  size=float(el.get("font-size")), anchor=el.get("text-anchor", "start"),
                                  weight=el.get("font-weight", "normal"), italic=el.get("font-style") == "italic",
                                  rotate=rot))
        layers.append((g.get("id"), g.get("{http://www.inkscape.org/namespaces/inkscape}label"), prims))
    return layers


def _edit_records(out_dir):
    """Change records taken from edit_report.json (edit workflow)."""
    path = os.path.join(out_dir, "edit_report.json")
    if not os.path.exists(path):
        return []
    try:
        return [{"element": ch.get("target"), "change": f"{ch.get('op')}: {ch.get('before')!r} -> {ch.get('after')!r}",
                 "reason": ch.get("reason"), "source": ch.get("source"), "at": ch.get("at")}
                for ch in read_json(path).get("changes", [])]
    except Exception as exc:  # noqa
        print(f"[result] edit_report.json not merged: {exc}", file=sys.stderr)
        return []


def cmd_result(args):
    from types import SimpleNamespace
    if args.model:
        model = load_model(args.model)
        out_dir = args.out_dir or os.path.dirname(os.path.abspath(args.model))
    else:
        if not args.svg:
            raise Fail("result needs --model (model.json) or --svg (edited SVG)")
        model, out_dir = None, args.out_dir or os.path.dirname(os.path.abspath(args.svg))
    case = load_case(args.case, model)
    er = read_json(os.path.join(out_dir, "export_report.json")) if os.path.exists(os.path.join(out_dir, "export_report.json")) else {}
    ec_path = os.path.join(out_dir, "export_checks.json")
    edits = _edit_records(out_dir)
    if model is not None:
        v = read_json(os.path.join(out_dir, "validation.json")) if os.path.exists(os.path.join(out_dir, "validation.json")) \
            else validate_model(model)
        ec = read_json(ec_path) if os.path.exists(ec_path) else {"ok": False, "checks": [], "files": []}
        status = args.status or ("complete" if (v["ok"] and ec["ok"]) else "partial")
        res = compose_result(model, out_dir, args.stem, v, er, ec, status, args.note, case)
        known = {(c.get("op"), c.get("target"), str(c.get("after"))) for c in model.get("change_records", [])}
        res["change_records"] = list(res.get("change_records", [])) + [e for e in edits
                                                                        if (e["element"], str(e["change"])) not in known]
        dump_json(os.path.join(out_dir, "result.json"), res)
        print(f"wrote result.json status={status}")
        return 0
    # ---- edit-only run: there is no model.json, the edited SVG is the source of truth
    svg_path = os.path.abspath(args.svg)
    stem = args.stem if args.stem != "figure" else os.path.splitext(os.path.basename(svg_path))[0]
    w, h = svg_size(svg_path)
    check_exports.preset = load_preset("generic")
    if er.get("files") and os.path.exists(os.path.join(out_dir, stem + ".svg")) and \
            all(os.path.exists(os.path.join(out_dir, f["path"])) for f in er["files"]):
        ec = check_exports(out_dir, stem, SimpleNamespace(w=w, h=h, layers=parse_svg_prims(svg_path)), er.get("dpi", 300))
        dump_json(ec_path, ec)
    else:
        ec = read_json(ec_path) if os.path.exists(ec_path) else {"ok": False, "checks": [
            {"check": "exports", "result": "fail", "detail": "run `export --svg <edited svg>` first"}], "files": []}
    status = args.status or ("complete" if (ec["ok"] and er.get("files")) else "partial")
    root = ET.parse(svg_path).getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    layers = [g.get("id") for g in root.findall("s:g", ns)]
    texts = root.findall(".//s:text", ns)
    exports = []
    for f in er.get("files", []):
        chk = next((c for c in ec["files"] if c["path"] == f["path"]), {})
        exports.append({"path": f["path"], "format": f["kind"], "engine": er.get("engine", {}).get(f["kind"]),
                        "bytes": chk.get("bytes"), "page_mm": chk.get("page_mm"), "pixels": chk.get("pixels"),
                        "effective_dpi": chk.get("effective_dpi"), "fonts": chk.get("fonts"),
                        "color_space": chk.get("color_space")})
    res = {
        "schema": "sci-figure-result/v1",
        "case_id": (case or {}).get("case_id") or stem,
        "status": status,
        "status_note": args.note or "source-preserving edit of an existing SVG; this run has no model.json, "
                                         "the edited SVG is the editable source",
        "input": {"case_json": (case or {}).get("input", {}).get("case_json") if isinstance(case, dict) else None,
                  "task_md": None, "materials": []},
        "main_result": {
            "figure": {"id": stem, "title": root.get("{http://www.inkscape.org/namespaces/inkscape}label") or root.get("id")
                       or "figure", "width_mm": round(w, 2), "height_mm": round(h, 2), "preset": "generic"},
            "editable_source": {"path": os.path.relpath(svg_path, out_dir), "format": "svg", "text_editable": bool(texts),
                                "layers": layers, "raster_images": len(root.findall(".//s:image", ns))},
            "exports": exports,
        },
        "sources": {},
        "evidence": [{"element": el.get("id"), "kind": el.tag.split("}")[-1], "label": "".join(el.itertext()).strip()
                      if el.tag.endswith("}text") else None, "sources": [s for s in (el.get("data-source") or "").split(",") if s]}
                     for el in root.iter() if el.get("id") and el.get("data-source")],
        "provenance": {"generator": f"sci_figure.py {VERSION}", "generated_at": now_iso(),
                       "layout": "unchanged (targeted edit of the existing SVG)", "export_engine": er.get("engine", {}),
                       "source_note": "source ids refer to the sources listed in the original figure model; the quotes and "
                                      "locators behind each edit are in edit_report.json"},
        "validation": {"ok": True, "errors": [], "warnings": [], "layout_warnings": []},
        "export_checks": ec["checks"],
        "uncertainty": [],
        "change_records": edits,
        "human_confirmation": [],
    }
    res = apply_output_contract(res, case, out_dir) if case else res
    dump_json(os.path.join(out_dir, "result.json"), res)
    print(f"wrote result.json status={status} (from the edited SVG)")
    return 0


def cmd_inspect(args):
    print(json.dumps(inspect_svg(args.svg), ensure_ascii=False, indent=2))
    return 0


def cmd_edit(args):
    ops = read_json(args.ops) if args.ops else json.loads(args.ops_json)
    changes = edit_svg(args.svg, args.out, ops)
    rep = {"input_svg": args.svg, "output_svg": args.out, "edits_applied": len(changes), "changes": changes,
           "at": now_iso()}
    dump_json(args.report or os.path.join(os.path.dirname(os.path.abspath(args.out)), "edit_report.json"), rep)
    print(f"applied {len(changes)} edits -> {args.out}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sci_figure.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new", help="write a skeleton model.json")
    p.add_argument("--out", required=True)
    p.add_argument("--case-id", required=True)
    p.add_argument("--materials", help="directory of source materials to list")
    p.add_argument("--input-case", default="/input/case.json")
    p.add_argument("--input-task", default="/input/task.md")
    p.set_defaults(fn=cmd_new)
    p = sub.add_parser("validate", help="validate a model.json")
    p.add_argument("--model", required=True)
    p.add_argument("--out")
    p.set_defaults(fn=cmd_validate)
    p = sub.add_parser("build", help="model.json -> SVG + PDF + PNG + checks + result.json")
    p.add_argument("--model", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--stem", default="figure")
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--force", action="store_true", help="render even if validation has errors")
    p.add_argument("--no-export", action="store_true")
    p.add_argument("--no-pdf", action="store_true")
    p.add_argument("--no-png", action="store_true")
    p.add_argument("--backend", choices=["auto", "stdlib"], default="auto",
                   help="auto: cairosvg, then reportlab/Pillow, then the standard library; stdlib: force the standard library")
    p.add_argument("--case", help="case.json of this run (default: the case path recorded in the model, e.g. /input/case.json); "
                                   "its output_contract fields are added to result.json")
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("export", help="convert an existing SVG (same folder) to PDF/PNG")
    p.add_argument("--svg", required=True)
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--backend", choices=["auto", "stdlib"], default="auto",
                   help="auto: cairosvg, then reportlab/Pillow, then the standard library; stdlib: force the standard library")
    p.set_defaults(fn=cmd_export)
    p = sub.add_parser("result", help="compose result.json from model.json or from an edited SVG")
    p.add_argument("--model", help="model.json written by build/new (figure built from a model)")
    p.add_argument("--svg", help="edited SVG (edit-only run without a model)")
    p.add_argument("--stem", default="figure")
    p.add_argument("--status", choices=["complete", "partial", "failed"])
    p.add_argument("--note", default="")
    p.add_argument("--case", help="case.json of this run; its output_contract fields are added to result.json")
    p.add_argument("--out-dir", help="directory holding the outputs (default: the model's or SVG's directory)")
    p.set_defaults(fn=cmd_result)
    p = sub.add_parser("inspect", help="list layers/text of an SVG")
    p.add_argument("--svg", required=True)
    p.set_defaults(fn=cmd_inspect)
    p = sub.add_parser("edit", help="apply targeted edits to an SVG")
    p.add_argument("--svg", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--ops", help="JSON file with a list of edit operations")
    p.add_argument("--ops-json", help="JSON string with a list of edit operations")
    p.add_argument("--report")
    p.set_defaults(fn=cmd_edit)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except Fail as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
