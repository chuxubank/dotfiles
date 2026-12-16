# chezmoi caches the DMG before filtering. Pin the tar with a hard link and
# check both files so an interrupted refresh is a cache miss.
set -eu
umask 077
cache="$1/$2"
if ! { mkdir -p "$cache" && d=$(mktemp -d "$cache/tmp.XXXXXXXX") } 2>/dev/null; then
    cache=''
    d=$(mktemp -d)
fi
trap 'rm -rf "$d"' EXIT
cd "$d"
cat > image.dmg
if [[ -n $cache && -s ../checksums ]] && ln ../bundle.tar bundle.tar 2>/dev/null &&
    sums=$(shasum -a 256 image.dmg bundle.tar) && [[ $sums == "$(< ../checksums)" ]]; then
    cat bundle.tar
    exit 0
fi
rm -f bundle.tar
diskutil image attach --nobrowse --readOnly --mountPoint "$d/mnt" "$d/image.dmg" >/dev/null
trap 'diskutil eject "$d/mnt" >/dev/null 2>&1 || true; rm -rf "$d"' EXIT
COPYFILE_DISABLE=1 tar -C mnt -cf bundle.tar "$2"
diskutil eject "$d/mnt" >/dev/null
trap 'rm -rf "$d"' EXIT
cat bundle.tar
if [[ -n $cache ]]; then
    shasum -a 256 image.dmg bundle.tar > checksums
    mv -f bundle.tar ../bundle.tar
    mv -f checksums ../checksums
fi
