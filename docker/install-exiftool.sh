#!/usr/bin/env bash
#
# Install a pinned upstream exiftool, independent of the distro's packaged version.
#
# The import pipeline turns a measured Custom white balance into a reproducible Kelvin
# recipe by reading the FujiFilm WBRed/WBGreen/WBBlue EXIF levels (see
# src/domain/images/custom_wb.py and the "WB Red"/"WB Green"/"WB Blue" entries in
# src/domain/images/queries.py's EXIFTOOL_FIELD_MAP). exiftool only started *naming* those
# tags in 13.33; older builds expose them as unnamed FujiFilm_0x144a/0x144b/0x144c tags, so
# the field map never matches, the levels come back empty, and every Custom-WB image is
# skipped on import. Debian and Ubuntu ship exiftool versions well behind 13.33, which is
# why the same image imports for a developer on a current exiftool but is dropped inside the
# container (issue #102). Pinning a known-good upstream release keeps every deployment —
# container, CI and host setup — on an exiftool new enough to name the tags.
#
# exiftool is pure Perl, so this just unpacks the official CPAN distribution and symlinks the
# script onto PATH. The only runtime requirement is a full `perl`; `curl` and `tar` are
# needed to fetch and unpack it.
set -euo pipefail

# The version actually installed. Bump this to move every deployment at once.
EXIFTOOL_VERSION="${EXIFTOOL_VERSION:-13.68}"
# The floor the import pipeline needs: the first release to name the FujiFilm WB tags.
EXIFTOOL_MINIMUM="13.33"
PREFIX="${EXIFTOOL_PREFIX:-/opt/exiftool}"
BINDIR="${EXIFTOOL_BINDIR:-/usr/local/bin}"

# Sources, tried in order. The GitHub tag archive is the canonical mirror and keeps every
# tagged release forever, which is what a pin needs; CPAN is a fallback that only hosts the
# most recent production releases. Both tarballs put the `exiftool` script and its `lib/`
# directory at the top level, so --strip-components=1 unpacks either one the same way.
urls=(
    "https://github.com/exiftool/exiftool/archive/refs/tags/${EXIFTOOL_VERSION}.tar.gz"
    "https://cpan.org/authors/id/E/EX/EXIFTOOL/Image-ExifTool-${EXIFTOOL_VERSION}.tar.gz"
)

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

downloaded=""
for url in "${urls[@]}"; do
    echo "Fetching exiftool ${EXIFTOOL_VERSION} from ${url}"
    if curl -fsSL "$url" -o "$tmp/exiftool.tar.gz"; then
        downloaded="$url"
        break
    fi
    echo "  ... unavailable there, trying the next source" >&2
done
if [[ -z "$downloaded" ]]; then
    echo "error: could not download exiftool ${EXIFTOOL_VERSION} from any source" >&2
    exit 1
fi
mkdir -p "$PREFIX"
tar -xzf "$tmp/exiftool.tar.gz" -C "$PREFIX" --strip-components=1
ln -sf "$PREFIX/exiftool" "$BINDIR/exiftool"

installed="$("$BINDIR/exiftool" -ver)"
# Guard against a pin that is too old to name the FujiFilm WB tags. sort -V orders by
# version, so 13.9 correctly precedes 13.33; -C fails when MINIMUM is not <= installed.
if ! printf '%s\n%s\n' "$EXIFTOOL_MINIMUM" "$installed" | sort -V -C; then
    echo "error: exiftool $installed is older than the required $EXIFTOOL_MINIMUM" >&2
    exit 1
fi
echo "Installed exiftool ${installed}"
