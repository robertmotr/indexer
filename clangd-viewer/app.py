"""Minimal doc/code viewer that uses clangd-index-server as its only backend.

    python app.py --project-root ../example_project [--server 127.0.0.1:50051]

Pages:   /            home: types, functions, files
         /search?q=   full search results
         /sym/<id>    doc page: docs, graphs, members, references
         /src/<path>  code view with clickable, hoverable symbols
API:     /api/search?q=   autocomplete (JSON)
"""
import argparse
import html
import os
import re
import time
from collections import Counter, defaultdict
from contextlib import contextmanager

from flask import Flask, abort, g, jsonify, render_template, request

from index_client import (BASE_OF, FUNC_KINDS, OVERRIDDEN_BY, REFERENCE,
                          TYPE_KINDS, IndexClient)

app = Flask(__name__)
client = None
ROOT = None
SYMBOLS = {}                  # id -> symbol dict, every symbol in the project
TOKENS = defaultdict(list)    # path -> [(line, col, end_col, id)] for code view
BASES = defaultdict(list)     # class id -> ids of its direct base classes
USES = defaultdict(Counter)   # container id -> {id it references: count}
XREFS_MAX_NODES = 60


# ---------------------------------------------------------------- startup

def load_index():
    """Fetch every symbol, then every symbol's refs, to know what's clickable.

    The API has no "everything in file X" query, so this costs one Refs call
    per symbol. That's the main thing that won't scale (see README).
    """
    start = step = time.perf_counter()

    def report(what):
        nonlocal step
        now = time.perf_counter()
        print(f"  {what}: {(now - step) * 1000:.0f} ms")
        step = now

    for s in client.fuzzy_find("", limit=10000):      # empty query = all
        SYMBOLS[s["id"]] = s
    report(f"FuzzyFind all: {len(SYMBOLS)} symbols")
    for sym_id in SYMBOLS:
        for r in client.refs(sym_id):
            l = r["loc"]
            TOKENS[l["path"]].append((l["line"], l["col"], l["end_col"], sym_id))
            # ContainedRefs only returns calls, so keep every use here for
            # the "xrefs from" graph.
            if r["container"] and r["kind"] & REFERENCE:
                USES[r["container"]][sym_id] += 1
    for spans in TOKENS.values():
        spans.sort()
    report(f"Refs x{len(SYMBOLS)}: {sum(map(len, TOKENS.values()))} spans "
           f"in {len(TOKENS)} files")
    # The server can't answer ReverseRelations for base-of (Dex only stores
    # the reverse of overridden-by, and asserts on anything else), so fetch
    # every base-of edge in one call and flip it here.
    classes = [i for i, s in SYMBOLS.items() if s["kind"] in TYPE_KINDS]
    if classes:
        for base, sub in client.relation_edges(classes, BASE_OF):
            BASES[sub].append(base)
    report(f"Relations base-of for {len(classes)} types: "
           f"{sum(map(len, BASES.values()))} edges")
    print(f"Loaded {len(SYMBOLS)} symbols, "
          f"{sum(map(len, TOKENS.values()))} clickable spans in "
          f"{len(TOKENS)} files with {len(client.calls)} RPCs in "
          f"{(time.perf_counter() - start) * 1000:.0f} ms")


def sym(sym_id):
    """Symbol by ID: from the startup cache, else ask the server."""
    if sym_id not in SYMBOLS:
        SYMBOLS.update(client.lookup([sym_id]))
    return SYMBOLS.get(sym_id)


def bases(s):
    """Direct base classes of s, from the startup cache."""
    return [b for b in map(sym, BASES[s["id"]]) if b]


# ---------------------------------------------------------------- timing

@app.before_request
def reset_call_log():
    client.calls.clear()
    g.start = time.perf_counter()
    g.phases = []     # (step, ms, rpc count, rpc ms, note)


@contextmanager
def phase(name):
    """Time one step of building a page, and the RPCs made during it.

    Yields a dict; set its "note" to say how big the step's result was.
    """
    start, first = time.perf_counter(), len(client.calls)
    info = {"note": ""}
    yield info
    rpcs = client.calls[first:]
    g.phases.append((name, (time.perf_counter() - start) * 1000, len(rpcs),
                     sum(ms for _, ms, _ in rpcs), info["note"]))


def graph_size(text):
    """'N nodes, M edges' for Mermaid text made by the graph builders."""
    if not text:
        return "empty"
    lines = [l.strip() for l in text.splitlines()]
    nodes = sum(l.startswith("click ") for l in lines)
    edges = sum(any(a in l for a in ("-->", ".->", "<|--")) for l in lines)
    return f"{nodes} nodes, {edges} edges"


@app.context_processor
def call_log():
    # Runs as the template starts rendering, so this is the handler's time.
    g.handler_ms = (time.perf_counter() - g.start) * 1000
    return {"calls": client.calls, "phases": g.phases,
            "handler_ms": g.handler_ms,
            "total_ms": sum(ms for _, ms, _ in client.calls)}


@app.after_request
def add_render_time(resp):
    """Fill in the template and total times, which the footer can't know."""
    if "handler_ms" not in g or resp.mimetype != "text/html":
        return resp
    total = (time.perf_counter() - g.start) * 1000
    render = total - g.handler_ms
    body = resp.get_data(as_text=True)
    body = body.replace("__RENDER_MS__", f"{render:.1f}")
    body = body.replace("__SERVER_MS__", f"{total:.1f}")
    resp.set_data(body)
    resp.headers["Server-Timing"] = (f"handler;dur={g.handler_ms:.1f}, "
                                     f"render;dur={render:.1f}")
    return resp


# ---------------------------------------------------------------- docs

def parse_doc(text):
    """Split a doc comment into description, \\param list and \\return."""
    desc, params, returns = [], [], ""
    for line in text.splitlines():
        m = re.match(r"\s*[\\@]param(?:\[\w+\])?\s+(\w+)\s*(.*)", line)
        if m:
            params.append(m.groups())
            continue
        m = re.match(r"\s*[\\@]returns?\s+(.*)", line)
        if m:
            returns = m.group(1)
            continue
        desc.append(re.sub(r"^\s*[\\@]brief\s+", "", line))
    return "\n".join(desc).strip(), params, returns


def hover_text(s):
    head = f"{s['kind']} {s['qname']}{s['signature']}"
    if s["return_type"]:
        head += f" -> {s['return_type']}"
    return head + ("\n\n" + s["doc"][:300] if s["doc"] else "")


# ---------------------------------------------------------------- graphs

def esc(text):
    return text.replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")


class Flowchart:
    """Builds Mermaid flowchart text; nodes link to their doc pages."""

    def __init__(self, direction, focus):
        self.lines = [f"flowchart {direction}"]
        self.ids, self.edges = {}, set()
        self.node(focus)
        self.lines.append(f"  style {self.ids[focus['id']]} stroke-width:3px")

    def node(self, s):
        if s["id"] not in self.ids:
            n = self.ids[s["id"]] = f"n{len(self.ids)}"
            self.lines.append(f'  {n}["{esc(s["qname"])}"]')
            self.lines.append(f'  click {n} "/sym/{s["id"]}"')
        return self.ids[s["id"]]

    def edge(self, a, b, arrow="-->"):
        e = f"  {self.node(a)} {arrow} {self.node(b)}"
        if e not in self.edges:
            self.edges.add(e)
            self.lines.append(e)

    def text(self):
        return "\n".join(self.lines) if self.edges else None


def inheritance_graph(s, depth=3):
    g = Flowchart("BT", s)        # bottom-to-top: base classes end up on top

    def up(x, d):
        for base in bases(x):
            g.edge(x, base)
            if d > 1:
                up(base, d - 1)

    def down(x, d):
        for sub in client.relations(x["id"], BASE_OF):
            g.edge(sub, x)
            if d > 1:
                down(sub, d - 1)

    up(s, depth)
    down(s, depth)
    return g.text()


def callers(s):
    """Functions whose bodies mention s (the containers of s's references)."""
    out = {}
    for r in client.refs(s["id"], kinds=REFERENCE):
        c = sym(r["container"]) if r["container"] else None
        if c and c["kind"] in FUNC_KINDS:
            out[c["id"]] = c
    return out.values()


def callees(s):
    """Functions referenced inside s's body, plus overriders of virtual ones."""
    direct, maybe = {}, {}
    for r in client.contained_refs(s["id"]):
        c = sym(r["symbol"])
        if c and c["kind"] in FUNC_KINDS:
            direct[c["id"]] = c
    for c in list(direct.values()):
        if c["kind"] == "method":
            for o in client.relations(c["id"], OVERRIDDEN_BY):
                maybe[o["id"]] = o
    return direct.values(), maybe.values()


def call_graph(s, reverse, depth=2):
    """Breadth-first walk, one RPC round per function, `depth` levels deep.

    Why this feels fast: depth=2 means only the direct callers/callees and
    theirs get fetched. Cost is one Refs (or ContainedRefs) per frontier node,
    plus one unbatched Lookup per container sym() hasn't seen, so it grows
    like fan-out ** depth. Raise depth on a popular LLVM function and this,
    and the single-threaded server, stall. Each Refs reply is also silently
    capped at --limit-results (has_more is ignored).
    """
    g = Flowchart("LR", s)
    frontier, seen = [s], {s["id"]}
    for _ in range(depth):
        nxt = []
        for f in frontier:
            if reverse:
                for c in callers(f):
                    g.edge(c, f)
                    nxt.append(c)
            else:
                direct, maybe = callees(f)
                for c in direct:
                    g.edge(f, c)
                    nxt.append(c)
                for c in maybe:
                    g.edge(f, c, "-. may call .->")
        frontier = [x for x in nxt if x["id"] not in seen]
        seen.update(x["id"] for x in frontier)
    return g.text()


def xrefs_graph(s, direction, depth):
    """IDA-style xrefs graph: every kind of reference, not just calls.

    "to": who mentions s, then who mentions them... (live Refs, grouped by
    containing symbol). "from": what s mentions, and so on (the startup
    cache, since ContainedRefs only knows calls). Edges are labelled with
    how many references they stand for. Returns (mermaid text, node cap hit).
    """
    g = Flowchart("LR", s)
    kind = {s["id"]: s["kind"]}
    frontier, seen, capped = [s], {s["id"]}, False
    for _ in range(depth):
        nxt = []
        for x in frontier:
            if direction == "to":
                counts = Counter(r["container"] for r in
                                 client.refs(x["id"], kinds=REFERENCE)
                                 if r["container"])
                missing = [c for c in counts if c not in SYMBOLS]
                if missing:                  # one batched Lookup per node
                    SYMBOLS.update(client.lookup(missing))
            else:
                counts = USES.get(x["id"], {})
            for other_id, n in counts.items():
                other = SYMBOLS.get(other_id)
                if not other or other_id == x["id"]:   # skip self-references
                    continue
                if other_id not in g.ids and len(g.ids) >= XREFS_MAX_NODES:
                    capped = True
                    continue
                kind[other_id] = other["kind"]
                a, b = (other, x) if direction == "to" else (x, other)
                g.edge(a, b, f"-->|{n}|")
                if other_id not in seen:
                    seen.add(other_id)
                    nxt.append(other)
        frontier = nxt
    if not g.edges:
        return None, capped
    groups = defaultdict(list)
    for i, n in g.ids.items():
        groups["func" if kind[i] in FUNC_KINDS else
               "type" if kind[i] in TYPE_KINDS else "data"].append(n)
    g.lines += ["  classDef func stroke:#0969da",
                "  classDef type stroke:#8250df",
                "  classDef data stroke:#1a7f37"]
    g.lines += [f"  class {','.join(ns)} {c}" for c, ns in groups.items()]
    return g.text(), capped


def members(s):
    return client.fuzzy_find("", scopes=[s["qname"] + "::"], limit=1000)


SCOPE_KINDS = {"namespace", "class", "struct", "union", "enum"}


def resolve_scopes(qualifier):
    """Full scopes a typed qualifier can mean: "Circle::" -> ["geo::Circle::"].

    The index only looks a scope up by its full name, so find the namespaces
    and types named like the qualifier's last part and keep those whose
    qualified name ends with what was typed.
    """
    last = qualifier[:-2].rpartition("::")[2]
    # Ask for far more than needed: the server applies the limit first and
    # only then drops symbols outside the project root.
    found = client.fuzzy_find(last, limit=1000) if last else []
    scopes = {s["qname"] + "::" for s in found
              if s["name"] == last and s["kind"] in SCOPE_KINDS}
    return sorted(s for s in scopes if ("::" + s).endswith("::" + qualifier))


def search_symbols(q, limit):
    """FuzzyFind for the search box, accepting qualified names like geo::Sha.

    The index matches unqualified names only, and "::" in a query aborts a
    server built with assertions (see IndexClient.fuzzy_find). So split the
    query: the part after the last "::" is the name to search for, and the
    part before it says which scopes to search in. "Circle::area" finds
    geo::Circle::area, and "geo::" lists what is in geo. A leading "::"
    means that exact scope: "::main" is the global main.
    """
    qualifier, sep, name = q.rpartition("::")
    if not sep:
        return client.fuzzy_find(q, limit=limit)
    qualifier += sep
    if qualifier.startswith("::"):
        scopes = [qualifier[2:]]
    else:
        scopes = resolve_scopes(qualifier)
    return client.fuzzy_find(name, scopes=scopes, limit=limit) if scopes else []


def class_diagram(s):
    """Mermaid class diagram: s, its direct bases and subclasses, members."""
    supers = bases(s)
    subs = client.relations(s["id"], BASE_OF)
    lines, ids = ["classDiagram"], {}
    for c in [s] + supers + subs:
        if c["id"] in ids:
            continue
        n = ids[c["id"]] = f"c{len(ids)}"
        lines.append(f'  class {n}["{esc(c["qname"])}"]')
        lines.append(f'  click {n} href "/sym/{c["id"]}"')
        for m in members(c):
            if not re.fullmatch(r"\w+", m["name"]) or m["kind"] in ("constructor", "destructor"):
                continue
            suffix = "()" if m["kind"] in FUNC_KINDS else ""
            lines.append(f"  {n} : {m['name']}{suffix}")
    for b in supers:
        lines.append(f"  {ids[b['id']]} <|-- {ids[s['id']]}")
    for c in subs:
        lines.append(f"  {ids[s['id']]} <|-- {ids[c['id']]}")
    return "\n".join(lines)


# ---------------------------------------------------------------- source

_lines_cache = {}


def source_lines(path):
    full = os.path.realpath(os.path.join(ROOT, path))
    if not full.startswith(ROOT + os.sep) or not os.path.isfile(full):
        return None
    if full not in _lines_cache:
        with open(full, encoding="utf-8", errors="replace") as f:
            _lines_cache[full] = f.read().splitlines()
    return _lines_cache[full]


def render_line(text, spans):
    """HTML for one source line, with symbol spans turned into links."""
    out, pos = [], 0
    for col, end_col, sym_id in spans:
        start, end = col - 1, end_col - 1
        if start < pos or end > len(text) or end <= start:
            continue                                 # overlapping or bogus
        s = SYMBOLS.get(sym_id)
        if not s:
            continue
        css = ("type" if s["kind"] in TYPE_KINDS else
               "func" if s["kind"] in FUNC_KINDS else "other")
        out.append(html.escape(text[pos:start]))
        out.append(f'<a class="sym {css}" href="/sym/{sym_id}" '
                   f'title="{html.escape(hover_text(s))}">'
                   f"{html.escape(text[start:end])}</a>")
        pos = end
    out.append(html.escape(text[pos:]))
    return "".join(out)


# ---------------------------------------------------------------- routes

@app.route("/")
def home():
    with phase("sort startup cache") as p:
        syms = sorted(SYMBOLS.values(), key=lambda s: s["qname"])
        types = [s for s in syms if s["kind"] in TYPE_KINDS]
        funcs = [s for s in syms if s["kind"] == "function"]
        p["note"] = f"{len(types)} types, {len(funcs)} functions, {len(TOKENS)} files"
    return render_template("home.html", types=types, funcs=funcs,
                           files=sorted(TOKENS))


@app.route("/api/search")
def api_search():
    q = request.args.get("q", "").strip()
    results = search_symbols(q, limit=15) if q else []
    return jsonify([{"id": s["id"], "qname": s["qname"], "kind": s["kind"]}
                    for s in results])


@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    with phase("search") as p:
        results = search_symbols(q, limit=100) if q else []
        p["note"] = f"{len(results)} results"
    return render_template("search.html", q=q, results=results)


@app.route("/sym/<sym_id>")
def doc_page(sym_id):
    with phase("symbol"):
        s = sym(sym_id)
    if not s:
        abort(404)
    desc, params, returns = parse_doc(s["doc"])
    page = {"s": s, "desc": desc, "params": params, "returns": returns}
    if s["kind"] in TYPE_KINDS or s["kind"] == "namespace":
        with phase("members") as p:
            page["members"] = members(s)
            p["note"] = f"{len(page['members'])} members"
    graphs = []
    if s["kind"] in ("class", "struct"):
        graphs += [("inheritance", "inheritance graph", lambda: inheritance_graph(s)),
                   ("class_diagram", "class diagram", lambda: class_diagram(s))]
    if s["kind"] in FUNC_KINDS:
        graphs += [("callers_graph", "called-by graph", lambda: call_graph(s, reverse=True)),
                   ("callees_graph", "calls graph", lambda: call_graph(s, reverse=False))]
    for key, name, build in graphs:
        with phase(name) as p:
            page[key] = build()
            p["note"] = graph_size(page[key])
    if s["kind"] in FUNC_KINDS:
        with phase("overrides") as p:
            page["overrides"] = client.relations(sym_id, OVERRIDDEN_BY, reverse=True)
            page["overridden_by"] = client.relations(sym_id, OVERRIDDEN_BY)
            p["note"] = (f"{len(page['overrides'])} overridden, "
                         f"{len(page['overridden_by'])} overriders")
    with phase("references") as p:
        refs = []
        for r in client.refs(sym_id, kinds=REFERENCE):
            lines = source_lines(r["loc"]["path"]) or []
            line_no = r["loc"]["line"]
            refs.append({**r, "in": sym(r["container"]) if r["container"] else None,
                         "text": lines[line_no - 1].strip() if line_no <= len(lines) else ""})
        p["note"] = (f"{len(refs)} refs in "
                     f"{len({r['loc']['path'] for r in refs})} files")
    page["refs"] = refs
    return render_template("doc.html", **page)


@app.route("/xrefs/<sym_id>")
def xrefs(sym_id):
    with phase("symbol"):
        s = sym(sym_id)
    if not s:
        abort(404)
    direction = "from" if request.args.get("dir") == "from" else "to"
    depth = max(1, min(request.args.get("depth", 2, type=int), 6))
    with phase(f"xrefs {direction}, depth {depth}") as p:
        graph, capped = xrefs_graph(s, direction, depth)
        p["note"] = graph_size(graph) + (" (node cap hit)" if capped else "")
    return render_template("xrefs.html", s=s, dir=direction, depth=depth,
                           graph=graph, capped=capped,
                           max_nodes=XREFS_MAX_NODES)


@app.route("/src/<path:path>")
def source(path):
    with phase("read file") as p:
        lines = source_lines(path)
        p["note"] = f"{len(lines or [])} lines"
    if lines is None:
        abort(404)
    with phase("link symbols") as p:
        by_line = defaultdict(list)
        for line, col, end_col, sym_id in TOKENS.get(path, []):
            by_line[line].append((col, end_col, sym_id))
        rendered = [render_line(t, by_line[i + 1]) for i, t in enumerate(lines)]
        p["note"] = f"{len(TOKENS.get(path, []))} spans"
    return render_template("source.html", path=path, lines=rendered)


def main():
    global client, ROOT
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", required=True,
                    help="the same project root clangd-index-server was given")
    ap.add_argument("--server", default="127.0.0.1:50051")
    ap.add_argument("--port", type=int, default=5000)
    args = ap.parse_args()
    ROOT = os.path.realpath(args.project_root)
    client = IndexClient(args.server)
    load_index()
    # threaded=False: one request at a time keeps the per-page RPC log simple.
    app.run(port=args.port, threaded=False)


if __name__ == "__main__":
    main()
