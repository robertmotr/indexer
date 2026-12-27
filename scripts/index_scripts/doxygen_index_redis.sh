#!/bin/bash
set -euo pipefail

mkdir -p index/doxygen/redis
./doxygen/build/bin/doxygen index/redis.Doxyfile
python3 -m http.server 8000 --bind 127.0.0.1 --directory index/doxygen/redis/html