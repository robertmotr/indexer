#!/bin/bash
mkdir -p index/clangd/example_project
./llvm-project/build/bin/clangd-indexer --executor=all-TUs examples/example_project/build/compile_commands.json > index/clangd/example_project/example_project.idx
./llvm-project/build/bin/clangd-index-server index/clangd/example_project/example_project.idx "$PWD"/examples/example_project --server-address=127.0.0.1:50051 --log=verbose