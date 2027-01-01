# Copy only the unprivileged application, never the project or system installer.
# Called by the derivation with its immutable sources; not an installation UI/API.
set -euo pipefail
src=$1 versions=$2 target=$3
test -f "$src/app.py" && test -f "$src/backend.py"
test -f "$src/resources/package-sources.schema.json"
shopt -s nullglob
for f in "$src"/*.py; do install -Dm644 "$f" "$target/${f##*/}"; done
for tree in ui resources; do
    test -d "$src/$tree"
    if [[ -n $(find "$src/$tree" -type l -print -quit) ]]; then
        echo "Unexpected symlink in packaged $tree" >&2; exit 1
    fi
    while IFS= read -r -d '' f; do
        rel=${f#"$src/"}
        case "$rel" in
            *.py|*.css|*.ui|*.json|*.svg|*.png|*.mo|*.xml|*.txt) install -Dm644 "$f" "$target/$rel" ;;
        esac
    done < <(find "$src/$tree" -type f -print0)
done
for data in legacy-package-baseline.json legacy-package-inputs.json package-types.json; do
    install -Dm644 "$versions/$data" "$target/resources/$data"
done
