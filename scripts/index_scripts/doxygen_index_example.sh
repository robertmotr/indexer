#!/bin/bash
set -euo pipefail

mkdir -p index/doxygen/example
./doxygen/build/bin/doxygen index/example.Doxyfile
python3 -m http.server 8000 --bind 127.0.0.1 --directory index/doxygen/example/html