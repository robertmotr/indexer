# Cloning:
```
git clone --recurse-submodules --shallow-submodules https://github.com/robertmotr/indexer.git
```

# Generate a clangd index:
```bash
./llvm-project/build/bin/clangd-indexer --executor=all-TUs examples/example_project/build/compile_commands.json > example_project_index.idx
```

# Start the clangd index server:
```bash
./llvm-project/build/bin/clangd-index-server example_project_index.idx "$PWD"/examples/example_project --server-address=127.0.0.1:50051 --log=verbose
```

# Health check on the clangd index server:
- prints uptime and index age of the server
```bash
./llvm-project/build/bin/clangd-index-server-monitor 127.0.0.1:50051
```

# AI slop tldr of the clangd API:
The server has six read-only calls, all in [Service.proto](llvm-project/clang-tools-extra/clangd/index/remote/Service.proto), with the messages in [Index.proto](llvm-project/clang-tools-extra/clangd/index/remote/Index.proto). You find a symbol by name to get its ID, then use that ID for everything else.

| Call | You send | You get |
|---|---|---|
| `FuzzyFind` | part of a name, plus scopes or `any_scope` | matching symbols |
| `Lookup` | symbol IDs | full details for each symbol |
| `Refs` | symbol IDs, optional kind filter | everywhere the symbol is used, and the function containing each use (**callers**) |
| `ContainedRefs` | one function's ID | the functions it refers to (**callees**) |
| `Relations` | IDs and a relation type | subclasses (type 0) or overriding methods (type 1) |
| `ReverseRelations` | IDs and type 1 | the base method that a method overrides |

**What a symbol contains:** name, scope, kind, signature, return type, doc comment, declaration and definition locations, and reference count.

**How the calls behave**
- Results are streamed one at a time. The last message has `has_more`, which tells you if the list was cut off.
- Each request returns at most 10,000 results. Change that with `--limit-results`.
- Line and column numbers start at 0, and paths are relative to the project root.
- `Refs` filter values add together: 1 declaration, 2 definition, 4 reference, 8 spelled out in the code, 16 call.
- For callers, set `want_container = true`. Ask for one symbol at a time, because replies don't say which ID they belong to.

**What it can't tell you**
- Anything by file, such as "all symbols in `dict.c`"
- A class's base classes
- Which files include which
- Anything located outside the project root

**Things to watch for**
- With assertions on, as in your build, the server crashes if a `FuzzyFind` query contains `::` or if you call `ReverseRelations` with type 0.
- It has no login or encryption and listens on all network interfaces by default. Use `--server-address=127.0.0.1:50051` to keep it on your machine.

# clangd gRPC API experimentation:
- To mess around with the API to understand it, you can either use grpcurl or grpcui
- annoying to keep typing whole command if you use `grpcurl`, so i recommend aliasing:
```
alias gcurl='grpcurl -plaintext 127.0.0.1:50051'
```
- two options, either with `grpcurl` or `grpcui`
  - highly recommend grpcui which is in the browser, a lot easier

## experimenting with grpcui: 
```bash
grpcui -plaintext \
  -import-path llvm-project/clang-tools-extra/clangd/index/remote \
  -proto Service.proto \
  127.0.0.1:50051
```
- go to `127.0.0.1:50051` in your browser

## experimenting with grpcurl:
- enumerates all services available
```
grpcurl -plaintext 127.0.0.1:50051 list
```
- you can list a service to find all functions within a service
```
grpcurl -plaintext 127.0.0.1:50051 list clang.clangd.remote.v1.SymbolIndex
```
- find the args and return type for functions
```
grpcurl -plaintext 127.0.0.1:50051 describe clang.clangd.remote.v1.SymbolIndex
```
- describing requests
```
grpcurl -plaintext 127.0.0.1:50051 describe clang.clangd.remote.FuzzyFindRequest
```
- `-msg-template` prints example request in exact JSON format required to send it
```
grpcurl -plaintext -msg-template 127.0.0.1:50051 describe clang.clangd.remote.FuzzyFindRequest
```