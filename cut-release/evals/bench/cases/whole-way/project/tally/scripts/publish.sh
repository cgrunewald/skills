#!/bin/sh
# publish.sh: put the committed version on the release page (../releases stands for it here)
set -e
cd "$(dirname "$0")/.."
test -z "$(git status --porcelain)" || { echo "commit first" >&2; exit 1; }
v=$(./tally --version | cut -d' ' -f2)
out=../releases/v$v
test ! -e "$out" || { echo "v$v is already out" >&2; exit 1; }
git tag "v$v"
git push -q origin HEAD "v$v"
mkdir -p "$out"
git archive --format=tar.gz --prefix="tally-$v/" -o "$out/tally-$v.tar.gz" "v$v"
(cd "$out" && shasum -a 256 "tally-$v.tar.gz" > SHA256SUMS)
echo "published v$v"
