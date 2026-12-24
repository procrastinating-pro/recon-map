#!/bin/sh
# Bez argumentów: wszystko naraz (recon-map start). Inne polecenia: recon-map --help
[ $# -gt 0 ] || set -- start
PYTHONPATH=/usr/lib/recon-map${PYTHONPATH:+:$PYTHONPATH} exec /usr/bin/python3 -m wotmap "$@"
