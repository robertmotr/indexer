# Local patch: gRPC reflection for `clangd-index-server`

**Date:** 2026-10-25
**File changed:** `llvm-project/clang-tools-extra/clangd/index/remote/server/Server.cpp`
**Build:** `CLANGD_ENABLE_REMOTE=ON`, `ENABLE_GRPC_REFLECTION=ON`, Ubuntu system gRPC 1.51 / protobuf 3.21

## Symptom

`grpcurl list` showed `clang.clangd.remote.v1.SymbolIndex`, but asking for its
methods failed:

```
$ grpcurl -plaintext 127.0.0.1:50051 list clang.clangd.remote.v1.SymbolIndex
Failed to list methods ...: Symbol not found: clang.clangd.remote.v1.SymbolIndex
```

Describing messages (`clang.clangd.remote.FuzzyFindRequest`) and the `Monitor`
service worked fine. Queries themselves also worked when grpcurl was given the
`.proto` files directly with `-import-path ... -proto Service.proto`.

## Root cause

- The API is defined in two `.proto` files. `Index.proto` has the messages;
  `Service.proto` has only the service (the six method names), no messages.
- The code generated for each `.proto` contains a "descriptor table" (a
  machine-readable copy of that file's definitions) that registers itself with
  protobuf when the program starts. gRPC reflection answers `describe` / `list
  <service>` by looking in that registry.
- LLVM compiles `Service.pb.cc` into the static library
  `libclangdRemoteIndexServiceProto.a`. A linker only copies an object file out
  of a static library if something references a symbol inside it.
- Nothing does: the server uses the messages (in `Index.pb.cc`) and the gRPC
  stubs (in `Service.grpc.pb.cc`, which register methods by name strings), but
  never anything in `Service.pb.cc`. So the linker silently dropped it, its
  table never registered, and reflection couldn't find the service.
- Plain `list` still worked because gRPC keeps its own list of service names.

Evidence: `nm` showed `descriptor_table_Service_2eproto` inside the `.a` but not
in the final `clangd-index-server` binary, while the `Index` and
`MonitoringService` tables were present in both.

## Fix

Added at the top of `main()` in `Server.cpp`:

```cpp
  // Force Service.pb.cc.o out of libclangdRemoteIndexServiceProto.a and into
  // the binary, so the SymbolIndex service registers for gRPC reflection.
  static const void *volatile KeepServiceDescriptors =
      &descriptor_table_Service_2eproto;
  (void)KeepServiceDescriptors;
```

Taking the table's address creates a reference to a symbol in `Service.pb.cc.o`,
so the linker must include that file, and its startup registration runs.
`volatile` stops the compiler from optimizing the unused pointer (and therefore
the reference) away.

Rebuild: `ninja -C llvm-project/build clangd-index-server`, then restart the server.

## Verifying

```
nm llvm-project/build/bin/clangd-index-server | grep descriptor_table_Service_2eproto   # now prints a "D" line
grpcurl -plaintext 127.0.0.1:50051 list clang.clangd.remote.v1.SymbolIndex           # lists 6 methods
```

## Notes

- This is a workaround, not an upstream fix. It depends on a protobuf-internal
  symbol name, which newer protobuf versions could change.
- A cleaner upstream fix: link `clangdRemoteIndexServiceProto` with
  whole-archive semantics in the remote index `CMakeLists.txt`.
- The patch is only needed for reflection. Without it, everything still works
  if grpcurl is pointed at the `.proto` files with `-import-path` / `-proto`.
- Undo: `git -C llvm-project checkout -- clang-tools-extra/clangd/index/remote/server/Server.cpp`.
  Reapply after pulling a newer LLVM if git reports a conflict there.