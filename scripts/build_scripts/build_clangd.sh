#!/bin/bash

# This should be executed within llvm-project/
cd ../llvm-project/
cmake -S llvm -B build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DLLVM_ENABLE_PROJECTS="clang;clang-tools-extra" \
  -DLLVM_TARGETS_TO_BUILD=X86 \
  -DLLVM_ENABLE_ASSERTIONS=ON \
  -DLLVM_USE_LINKER=lld \
  -DLLVM_CCACHE_BUILD=ON \
  -DLLVM_PARALLEL_LINK_JOBS=2 \
  -DLLVM_INCLUDE_TESTS=OFF \
  -DLLVM_INCLUDE_BENCHMARKS=OFF \
  -DLLVM_INCLUDE_EXAMPLES=OFF \
  -DCLANGD_ENABLE_REMOTE=ON \
  -DENABLE_GRPC_REFLECTION=ON && \
ninja -C build clangd clang-resource-headers clangd-indexer clangd-index-server clangd-index-server-monitor

# to rebuild just run the last ninja command above ^