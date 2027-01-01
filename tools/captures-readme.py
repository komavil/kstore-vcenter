#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Captures de la page d'accueil du dépôt (docs/screenshots/) : vue globale du plugin dans un faux vCenter local, données
inventées (adresses de documentation), français et anglais, thème sombre. Aucun vCenter, aucun kstore.

Usage : <venv avec fastapi, uvicorn et playwright>/bin/python tools/captures-readme.py"""
import importlib.util
import json
import os
import sys
import time

sys.argv = sys.argv[:1]
ICI = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('cadre', os.path.join(ICI, 'controle-cadre-vsphere.py'))
cadre = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cadre)
SORTIE = os.path.join(os.path.dirname(ICI), 'docs', 'screenshots')
T = 2 ** 40
SYSTEMES = [('s1', 'kstore-01', '192.0.2.11,192.0.2.12', 15, 9.6, {'cluster': 'cl-paris', 'role': 'actif', 'replication': 'UpToDate'}, []),
            ('s2', 'kstore-02', '192.0.2.21', 7.5, 4.9, None, []),
            ('s3', 'kstore-backup', '198.51.100.31', 30, 2.1, None, [{'niveau': 'warning', 'message': 'Pool presque plein', 'message_en': 'Pool almost full'}])]
DS = [('ds-prod-nfs', 'NFS', 8, 3.1, 'kstore-01', 'pool-ssd', 42), ('ds-prod-vmfs', 'VMFS', 4, 1.7, 'kstore-01', 'pool-ssd', 18),
      ('ds-infra', 'NFS', 2, 1.2, 'kstore-02', 'pool-ssd', 9), ('ds-archive', 'NFS', 24, 1.6, 'kstore-backup', 'pool-hdd', 3)]


def main():
    from playwright.sync_api import sync_playwright
    cadre.preparer()
    cadre.store.x('DELETE FROM systeme')
    for i, nom, adresse, total, libre, ha, alertes in SYSTEMES:
        cadre.store.x('INSERT INTO systeme(id, nom, adresse, port, empreinte, jeton, version, vu_le, etat, ajoute_par, ajoute_le) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                      (i, nom, adresse, 443, 'AB:' * 31 + 'AB', 'x', '0.0.1-alpha', time.time(), json.dumps({'systeme': {
                          'capacite': {'total_octets': int(total * T), 'libre_octets': int(libre * T)}, 'ha': ha, 'alertes': alertes}}), 'exemple', time.time()))
    datastores = [{'id': f'urn:vmomi:Datastore:datastore-{n}:{cadre.GUID}', 'nom': nom, 'type': t, 'capacite': int(c * T), 'libre': int(f * T),
                   'kstore': {'nom_systeme': s, 'volume': f'{p}/{nom}'}, 'hotes': ['h1', 'h2', 'h3'], 'vms': v} for n, (nom, t, c, f, s, p, v) in enumerate(DS, 11)]
    os.makedirs(SORTIE, exist_ok=True)
    base = cadre.SDK
    vc = cadre.servir(cadre.vcenter)
    with sync_playwright() as p:
        nav = p.chromium.launch()
        for langue, region in (('en', 'en-US'), ('fr', 'fr-FR')):
            cadre.SDK = (base.replace("name: 'light'", "name: 'dark'").replace("return 'fr-FR'", f"return '{region}'")
                         .replace('return String(t)', f"return new Date(t).toLocaleString('{region}', {{dateStyle: 'short', timeStyle: 'short'}})"))
            page = nav.new_context(viewport={'width': 1196, 'height': 480}, locale=region, color_scheme='dark').new_page()
            page.on('pageerror', lambda e: sys.exit(f'JavaScript : {e}'))
            page.route('**/kvcp/api/datastores*', lambda r: r.fulfill(json=datastores))
            f = cadre.cadre(page, vc, f'{cadre.PREFIXE}/kvcp/ui/index.html#/global')
            page.add_style_tag(content='body{margin:0}iframe{border:0;width:1196px!important;height:480px!important}')
            for nom, onglet in (('systems', None), ('datastores', 'Datastores')):
                if onglet:
                    f.get_by_role('tab', name=onglet).click()
                    f.get_by_text('ds-prod-nfs').first.wait_for()
                cadre.texte(page, f)
                page.mouse.move(600, 470)
                page.screenshot(path=os.path.join(SORTIE, f'{nom}-{langue}-dark.png'), animations='disabled')
        nav.close()


if __name__ == '__main__':
    main()
    os._exit(0)
