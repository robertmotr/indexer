#!/bin/bash
set -euo pipefail
cd doxygen/

cmake -S . -B build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER=clang \
  -DCMAKE_CXX_COMPILER=clang++ \
  -DCMAKE_LINKER_TYPE=LLD \
  -Duse_libc++=OFF \
  -Duse_libclang=ON \
  -Dbuild_search=ON

ninja -C build
./build/bin/doxygen --version