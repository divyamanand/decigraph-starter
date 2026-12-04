#!/usr/bin/env bash
# Import the public keys that the BASE branch lists, and trust them, so `git log --format=%G?` can say "G" on a
# stock CI runner (empty keyring). Usage: import-signing-keys.sh <base-ref> [keys-dir]
#
# The keys are read from the base ref with `git show`, never from the checked-out files: a pull request must not
# be able to add the key that vouches for itself. Each imported key is given ultimate ownertrust, because git
# reports a signature by an untrusted key as "U", and DeciGraph accepts only "G".
set -euo pipefail

base="${1:-}"
dir="${2:-.decisions/keys}"
if [ -z "$base" ]; then
  echo "usage: import-signing-keys.sh <base-ref> [keys-dir]" >&2
  exit 2
fi
dir="${dir%/}"
command -v gpg >/dev/null 2>&1 || { echo "import-signing-keys: gpg is not installed on this runner" >&2; exit 1; }

files=$(git ls-tree -r --name-only "$base" -- "$dir" 2>/dev/null | grep -E '\.(asc|gpg|pgp|pub)$' || true)
if [ -z "$files" ]; then
  echo "import-signing-keys: no public keys (*.asc, *.gpg) under '$dir' on $base. Commit the signers' exported" \
       "public keys there on the base branch (gpg --armor --export <id> > $dir/<name>.asc)." >&2
  exit 1
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
count=0
while IFS= read -r file; do
  git show "$base:$file" > "$work/key"
  # The fingerprint line after each "pub" record is the primary key; subkeys ("sub") are not trusted separately.
  primary=$(gpg --batch --with-colons --import-options show-only --import "$work/key" 2>/dev/null \
            | awk -F: '$1 == "pub" {want=1; next} $1 == "sub" {want=0} $1 == "fpr" && want {print $10; want=0}')
  if [ -z "$primary" ]; then
    echo "import-signing-keys: $file on $base holds no OpenPGP public key" >&2
    exit 1
  fi
  gpg --batch --quiet --import "$work/key"
  for fingerprint in $primary; do
    echo "$fingerprint:6:" | gpg --batch --quiet --import-ownertrust
    echo "import-signing-keys: trusted $fingerprint ($file)"
    count=$((count + 1))
  done
done <<< "$files"
gpg --batch --quiet --check-trustdb >/dev/null 2>&1 || true
echo "import-signing-keys: $count key(s) imported from $base:$dir"
