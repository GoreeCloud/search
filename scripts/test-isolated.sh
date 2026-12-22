#!/usr/bin/env bash
# First-party qualification recipe; supplied wheelhouse is read-only and hash-pinned.
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
wheelhouse="$(realpath -- "${1:?supply the verified local wheelhouse}")"
test -d "$wheelhouse"
bwrap --unshare-all --die-with-parent --clearenv --setenv PATH /usr/bin:/bin \
 --setenv HOME /tmp --setenv PYTHONDONTWRITEBYTECODE 1 --ro-bind /usr /usr \
 --ro-bind /lib /lib --ro-bind /lib64 /lib64 --symlink usr/bin /bin \
 --proc /proc --dev /dev --tmpfs /tmp --ro-bind "$root" /src \
 --ro-bind "$wheelhouse" /wheels --chdir /src /usr/bin/bash -c '
set -eu
python3 -m pip --isolated install --disable-pip-version-check --no-index --no-cache-dir --no-compile --target /tmp/site --find-links /wheels --require-hashes -r /src/engines/trafilatura/requirements-cp312-linux-x86_64.lock -r /src/crawling/requirements-cp312-linux-x86_64.lock
export PYTHONPATH=/src/engines/trafilatura:/src:/tmp/site
python3 -c "import socket; s=socket.socket(); s.settimeout(1); assert s.connect_ex((\"1.1.1.1\",443))!=0; print(\"Network isolation verified\")"
python3 -m unittest discover -s tests -v'
