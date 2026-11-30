#!/bin/bash
# Sets up ns-3.45 with this code and builds it.
#
#   ./setup.sh                  fetch ns-3.45 into ./ns-3.45, install, configure, build
#   ./setup.sh <ns-3.45 dir>    use an existing ns-3.45 tree instead
#   ./setup.sh ... --no-build   install only (configure and build yourself)
#
# Installing means: copy src/satellite, contrib/satellite_network, scratch/,
# scripts/, analysis/ and run_loss_decay.sh into the ns-3.45 tree and apply
# patches/ns-3.45-mpi-moving-nodes.patch to its MPI module (once; running the
# script again only updates the copied files). The build uses the configuration
# the results were produced with:
#   ./ns3 configure --build-profile=optimized --enable-mpi --enable-modules=satellite_network
# Requirements: git, patch, a C++20 compiler, CMake, Python 3, MPI (e.g. OpenMPI).

set -eu
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NS3_DIR=""
BUILD=1
for arg in "$@"; do
    case "$arg" in
        --no-build) BUILD=0 ;;
        -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
        *) NS3_DIR="$arg" ;;
    esac
done
NS3_DIR="${NS3_DIR:-$HERE/ns-3.45}"
PATCH="$HERE/patches/ns-3.45-mpi-moving-nodes.patch"

if [ ! -x "$NS3_DIR/ns3" ]; then
    echo "fetching ns-3.45 into $NS3_DIR"
    git clone --quiet --depth 1 --branch ns-3.45 https://gitlab.com/nsnam/ns-3-dev.git "$NS3_DIR"
fi
NS3_DIR="$(cd "$NS3_DIR" && pwd)"
if [ "$(tr -d '[:space:]' < "$NS3_DIR/VERSION")" != "3.45" ]; then
    echo "$NS3_DIR is not ns-3.45 (VERSION: $(cat "$NS3_DIR/VERSION"))"
    exit 1
fi
if [ "$NS3_DIR" = "$HERE" ]; then
    echo "give an ns-3.45 tree other than this folder"
    exit 1
fi

# MPI module: lookahead for moving nodes (applied once)
if patch -d "$NS3_DIR" -p1 -R --dry-run -s -f < "$PATCH" > /dev/null 2>&1; then
    echo "MPI patch already applied"
else
    patch -d "$NS3_DIR" -p1 -N -s < "$PATCH"
    echo "MPI patch applied"
fi

# modules, main program, scripts
mkdir -p "$NS3_DIR/scratch"
for item in src/satellite contrib/satellite_network; do
    rm -rf "${NS3_DIR:?}/$item"
    cp -R "$HERE/$item" "$NS3_DIR/$item"
done
cp "$HERE/scratch/storage_in_space.cc" "$NS3_DIR/scratch/"
rm -rf "$NS3_DIR/scratch/satellite-simulation-data"
cp -R "$HERE/scratch/satellite-simulation-data" "$NS3_DIR/scratch/"
for item in scripts analysis; do
    rm -rf "${NS3_DIR:?}/$item"
    cp -R "$HERE/$item" "$NS3_DIR/$item"
done
cp "$HERE/run_loss_decay.sh" "$NS3_DIR/"
chmod +x "$NS3_DIR/run_loss_decay.sh" "$NS3_DIR"/scripts/*.sh
echo "installed into $NS3_DIR"

if [ "$BUILD" = 1 ]; then
    cd "$NS3_DIR"
    ./ns3 configure --build-profile=optimized --enable-mpi --enable-modules=satellite_network
    ./ns3 build storage_in_space
    echo
    echo "done. Run from $NS3_DIR, e.g.:"
    echo "  ./ns3 run \"scratch/storage_in_space --constellation=iridium --simDur=1\""
    echo "  scripts/run_iridium_main.sh 2"
fi
