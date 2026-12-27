# clangd viewer (MVP)

A tiny Doxygen-style doc and code viewer whose only backend is
`clangd-index-server`. It exists to answer one question: can clangd's index be
the glue for a doc tool, and where does it stop scaling?

```
browser ──HTTP──▶ app.py (Flask) ──gRPC──▶ clangd-index-server ──▶ testing.idx
```

Features:
- **Search bar** with autocomplete (`FuzzyFind`) and a kind badge per result
  (class, constructor, method, field…). Qualified names work: `geo::Shape`,
  `Shape::area`, and `::main` for the global scope only.
- **Doc page** per symbol: documentation with parameters and return value,
  where it's declared and defined, members, inheritance graph, class diagram,
  "called by" and "calls" graphs (virtual calls fan out as "may call"),
  overrides, and every reference with its line of code.
- **Code view** where every project symbol is a link to its doc page, with a
  hover tooltip showing kind, signature and the start of its docs.
- **Cost footer** on every page: how many index RPCs it took, and how long.

## Files

| File | What it is |
|---|---|
| `index_client.py` | One method per gRPC call, results turned into plain dicts |
| `app.py` | Startup cache, graph builders, page routes |
| `templates/` | Jinja HTML for each page |
| `static/search.js` | Autocomplete for the search bar |
| `static/style.css` | Styling (light and dark) |

Graphs are drawn in the browser by [Mermaid](https://mermaid.js.org), loaded
from a CDN, so the viewer needs internet access.

## Setup

These commands assume this layout; adjust paths if yours differs:

```
~/Desktop/clangd-experiments/
├── llvm-project/      your LLVM checkout and build
├── example_project/   the shapes example project (build/compile_commands.json)
├── testing.idx        the index, written by run_indexer.sh
├── run_indexer.sh
├── run_index_server.sh
└── clangd-viewer/     this folder
```

### 1. Patch the indexer so class members keep their doc comments (once)

Stock `clangd-indexer` drops documentation for anything that isn't
namespace-level, so `Shape::area` would show "No documentation". In
`llvm-project/clang-tools-extra/clangd/index/IndexAction.cpp`, in
`createStaticIndexingAction`, change

```cpp
  Opts.StoreAllDocumentation = false;
```

to `true`. Then rebuild the indexer and re-index the example project:

```bash
cd ~/Desktop/clangd-experiments
ninja -C llvm-project/build clangd-indexer
./run_indexer.sh
```

`run_indexer.sh` runs `clangd-indexer` on
`example_project/build/compile_commands.json` and writes `testing.idx` in
`clangd-experiments/`. If `example_project/build` doesn't exist yet, run
`example_project/build.sh` first (from inside `example_project/`) to generate it.

The same function is used by clangd's background index, so a clangd built
from this checkout will also store member docs. That's harmless.

### 2. Install the Python dependencies (once)

```bash
cd ~/Desktop/clangd-experiments/clangd-viewer
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Generate the gRPC client code from clangd's `.proto` files (once)

```bash
mkdir -p gen
python -m grpc_tools.protoc \
  -I ../llvm-project/clang-tools-extra/clangd/index/remote \
  --python_out=gen --grpc_python_out=gen \
  Index.proto Service.proto
```

This writes four `*_pb2*.py` files into `gen/`. Redo this step if you update
LLVM and the `.proto` files change.

**Without a venv (Debian/Ubuntu):** instead of steps 2 and 3, install the
distro packages and use the system `protoc`. apt has no `grpcio-tools`, but
`protoc` plus the gRPC plugin do the same job, and their versions match the
distro's Python runtime:

```bash
sudo apt install python3-flask python3-grpcio protobuf-compiler protobuf-compiler-grpc
mkdir -p gen
protoc \
  -I ../llvm-project/clang-tools-extra/clangd/index/remote \
  --python_out=gen --grpc_python_out=gen \
  --plugin=protoc-gen-grpc_python=/usr/bin/grpc_python_plugin \
  Index.proto Service.proto
```

Then skip `source .venv/bin/activate` in step 5.

### 4. Start the index server (terminal 1)

```bash
cd ~/Desktop/clangd-experiments
./run_index_server.sh
```

This serves `testing.idx` with `example_project/` as the project root on
`127.0.0.1:50051`.

### 5. Start the viewer (terminal 2)

```bash
cd ~/Desktop/clangd-experiments/clangd-viewer
source .venv/bin/activate
python app.py --project-root ../example_project
```

It prints one line like `Loaded N symbols, M clickable spans ...`, then serves
<http://127.0.0.1:5000>. `--project-root` must be the same folder you gave the
index server, because the viewer reads source files from there.

## Which RPC powers what

| Feature | RPCs |
|---|---|
| Search and autocomplete | `FuzzyFind`; a qualified name is split into scope and name first, because the index rejects `::` in a query |
| Doc page header | the startup cache, or `Lookup` |
| Members | `FuzzyFind` with scope `Class::` and an empty query |
| Inheritance graph | subclasses: `Relations` base-of; bases: the startup cache. Up to 3 levels each way |
| Class diagram | the above, plus members of each class |
| Called by | `Refs`, keeping each reference's containing function, 2 levels |
| Calls | `ContainedRefs`, plus `Relations` overridden-by for virtual calls, 2 levels |
| Referenced in | `Refs` |
| Code view links and hovers | the startup cache: all symbols via `FuzzyFind`, then `Refs` per symbol |
| Base classes | the startup cache: one `Relations` base-of call for every type, flipped |

## Limits, and what they say about scaling

- **Startup costs one `Refs` RPC per symbol.** The API can't answer "every
  reference in this file", and a `Refs` request with many IDs doesn't say which
  ID each result belongs to. So the viewer asks about each symbol separately.
  That's fine here, but it's the clearest ceiling: a project with 500k symbols
  means 500k round trips before the code view works. A real tool should read
  the `.idx` directly, or add a per-file query to the server.
- **"What does X inherit from?" has no RPC.** `ReverseRelations` only works
  for overridden-by. Dex only stores that one in reverse, and a server built
  with assertions crashes if asked for base-of. So the viewer fetches every
  base-of edge at startup and flips them itself.
- **Startup is also capped at 10,000 symbols.** The server limits every reply
  to 10,000 results by default (`--limit-results`).
- **Doc pages cost a handful of RPCs each,** shown in the footer. Call graphs
  are walked one RPC per function per level, so they grow with the graph's
  breadth.
- **Members have docs but no signatures.** clangd only computes signatures for
  namespace-level symbols. Showing method signatures needs a deeper patch in
  `SymbolCollector.cpp`, or your own AST pass.
- **Standard-library symbols are invisible.** The server only sends symbols
  inside the project root.
- **Search ranking is the server's raw `FuzzyFind`,** not the extra rescoring an
  editor applies on top.
- **No include graph and no syntax highlighting** in this MVP.
- **Columns:** clangd counts columns in UTF-16 code units, the viewer in Python
  characters. They agree for ASCII source.
- **The web server handles one request at a time** (`threaded=False`), to keep
  the per-page RPC log simple.
