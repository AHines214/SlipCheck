#!/usr/bin/env bash
set -euo pipefail
umask 077
base="$(cd -- "$(dirname -- "$0")" && pwd)"
if [[ "${1:-}" == import && $# == 2 && "$2" != /* ]]; then set -- import "$PWD/$2"; fi
cd "$base"
if ! python3 -c 'import sqlite3,sys;sys.exit(sys.version_info < (3,10))'; then
  echo 'Install Python 3.10 or newer with sqlite3. See README.md.' >&2
  exit 1
fi
case "${1:-demo}" in
  check)
    python3 -V
    if ! command -v tesseract >/dev/null || ! tesseract --list-langs 2>/dev/null | grep -qx eng; then
      echo 'Optional English screenshot OCR unavailable. Text input works.'
    fi
    python3 -c 'import players;players.bootstrap()'
    python3 -m unittest
    python3 app.py --demo --replay
    ;;
  demo) exec python3 app.py --demo ;;
  research) exec python3 research.py ;;
  refresh) exec python3 app.py --refresh ;;
  start) exec python3 app.py ;;
  replay) exec python3 app.py --replay ;;
  import)
    [[ $# == 2 && -f "$2" && ! "$2" -ef fixture.csv ]] || { echo 'Provide a real game CSV. The demo fixture is reserved.' >&2; exit 2; }
    exec python3 app.py --import "$2" ;;
  *) echo 'Usage: bash run.sh [check|demo|start|research|refresh|replay|import file.csv]' >&2; exit 2 ;;
esac
