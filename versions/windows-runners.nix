# General x86_64 build; do not require x86-64-v3 or WOW64-only machines.
# Wine Stable/Staging, GE and UMU are separately pinned by flake.lock and package overlays.
let updates = builtins.fromJSON (builtins.readFile ./updates.json); in
{
  wineland = {
    version = "11.0-20261226";
    sha256 = "07727158a06286d0475ffe0fe5ed72b2216eeaaa1d4f4fbbfd9e7fc9a44546de";
  } // (updates.proton-wineland or {});
}
