#!/bin/bash
set -euo pipefail

# make sure this is installed:
sudo apt install -y \
  cmake \
  ninja-build \
  lld \
  ccache \
  python3 \
  libgrpc++-dev \
  libprotobuf-dev \
  protobuf-compiler \
  protobuf-compiler-grpc \
  jq \
  bear \
  graphviz \
  libxapian-dev \
  libcurl4-openssl-dev \
  python3-flask \
  python3-grpcio \
  golang-go

# to setup go after installation:
echo 'export PATH="$PATH:$HOME/go/bin"' >> ~/.bashrc
source ~/.bashrc

# to install grpcurl: (curl but for gRPC) (used for testing clangd index server) 
go install github.com/fullstorydev/grpcurl/cmd/grpcurl@latest
# to install grpcui: (like postman but for gRPC instead)
go install github.com/fullstorydev/grpcui/cmd/grpcui@latest