#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
root="$(realpath "${1:-../..}")"
case "$root" in *\"*) exit 2;; esac
export DESK_NIX_ROOT="$root" DESK_SRC="$PWD"
offline=()
if [[ ${OFFLINE:-0} == 1 ]]; then offline=(--offline); fi
nix --extra-experimental-features 'nix-command flakes' build "${offline[@]}" --impure --out-link .dev --expr '
  let f = builtins.getFlake ("path:" + builtins.getEnv "DESK_NIX_ROOT");
  in import (builtins.toPath (builtins.getEnv "DESK_SRC" + "/dev.nix")) {
    pkgs = f.inputs.nixpkgs.legacyPackages.x86_64-linux;
  }'
