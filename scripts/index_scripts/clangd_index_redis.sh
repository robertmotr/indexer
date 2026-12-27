#!/bin/bash
mkdir -p index/clangd/redis
./llvm-project/build/bin/clangd-indexer --executor=all-TUs examples/redis/compile_commands.json > index/clangd/redis/redis.idx
./llvm-project/build/bin/clangd-index-server index/clangd/redis/redis.idx "$PWD"/examples/redis --server-address=127.0.0.1:50051 --log=verbose
