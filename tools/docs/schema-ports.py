#!/usr/bin/env python3
"""Génère la page Ports de kstore-vcenter à partir de tools/docs/ports_data.py : docs/images/ports-*-{fr,en}.svg,
docs/ports.md, docs/ports.en.md, docs/ports.html et server/kvcp/static/admin/ports-data.js + ports.css (page Ports de
l'administration, affichée par ports-view.js de ksocle ; feuille séparée : CSP style-src 'self').

Usage : python3 tools/docs/schema-ports.py
"""
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parents[1]
sys.path.insert(0, str(ICI))
sys.path.insert(0, str(RACINE / 'server'))
import kvcp  # noqa: E402,F401  (place kvcp/_vendor, donc ksocle, dans sys.path)
from ksocle.ports import schema as ports_schema  # noqa: E402
from ports_data import DONNEES  # noqa: E402

STATIQUE = RACINE / 'server' / 'kvcp' / 'static' / 'admin'

if __name__ == '__main__':
    for p in ports_schema.generer(DONNEES, RACINE, ui_js=STATIQUE / 'ports-data.js', ui_css=STATIQUE / 'ports.css'):
        print(p.relative_to(RACINE))
