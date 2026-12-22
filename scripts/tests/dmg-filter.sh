#!/bin/sh
set -eu

filter=$1/home/.chezmoitemplates/script/dmg-to-tar.zsh
zsh -n "$filter"
body=$(cat "$filter")
sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT
export PATH="$sandbox:$PATH" LOG="$sandbox/mounts"
cat >"$sandbox/diskutil" <<'EOF'
#!/bin/sh
set -eu
if [ "$1" = eject ]; then
    echo eject >>"$LOG"
    case "${FAIL:-}" in
        *eject*) exit 1 ;;
    esac
    exit 0
fi
[ "$1 $2" = 'image attach' ] && [ "$5" = --mountPoint ] || exit 1
echo attach >>"$LOG"
[ "${FAIL:-}" != attach ] || exit 1
mkdir "$6"
case "${FAIL:-}" in
    tar|tar-eject) exit 0 ;;
esac
mkdir "$6/Test App.app"
cp "$7" "$6/Test App.app/data"
ln -s data "$6/Test App.app/link"
EOF
chmod +x "$sandbox/diskutil"

convert() {
    printf '%s' "$1" | FAIL="${2:-}" zsh -fc "$body" dmg-filter "$sandbox/cache" 'Test App.app' >"$sandbox/out.tar"
}
convert first
convert first
[ "$(wc -l <"$LOG" | tr -d ' ')" = 2 ]
mkdir "$sandbox/out"
tar -xf "$sandbox/out.tar" -C "$sandbox/out"
[ "$(readlink "$sandbox/out/Test App.app/link")" = data ]
[ "$(tar -xOf "$sandbox/out.tar" 'Test App.app/data')" = first ]
printf broken >"$sandbox/cache/Test App.app/bundle.tar"
convert first
[ "$(tar -xOf "$sandbox/out.tar" 'Test App.app/data')" = first ]
if convert second attach 2>/dev/null; then exit 1; fi
if convert second tar 2>/dev/null; then exit 1; fi
[ "$(tail -1 "$LOG")" = eject ]
if convert second tar-eject 2>/dev/null; then exit 1; fi
[ -z "$(find "$sandbox/cache" -type d -name 'tmp.*')" ]
convert second
[ "$(tar -xOf "$sandbox/out.tar" 'Test App.app/data')" = second ]
[ -z "$(find "$sandbox/cache" -type d -name 'tmp.*')" ]
mv "$sandbox/cache" "$sandbox/old"
touch "$sandbox/cache"
convert third
[ "$(tar -xOf "$sandbox/out.tar" 'Test App.app/data')" = third ]
echo 'ok DMG filter cache hit, symlinks, corruption, failure, refresh and uncached fallback'
