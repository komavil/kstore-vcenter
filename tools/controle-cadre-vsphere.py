#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contrôle au navigateur de la CSP de l'interface du plugin (/kvcp/ui/), sans vCenter ni appliance.

Un faux vCenter sur 127.0.0.1 sert une page qui met le plugin dans un cadre, une bibliothèque /api/ui/htmlClientSdk.js réduite et
le plugin derrière un préfixe, comme le proxy de vCenter. Chaque vue est affichée avec la CSP puis sans elle : même texte, même
image, feuille de style appliquée, aucune violation signalée par le navigateur. Une page d'une autre origine qui encadre la même adresse, et une
qui encadre l'adresse de l'appliance, doivent rester vides. En signalement seul (CSP_BLOQUANTE faux), rien n'est bloqué. L'interface construite (server/kvcp/static/ui) est nécessaire.

Ce que ce contrôle ne prouve pas : le vrai vSphere Client et sa vraie bibliothèque SDK.

Usage : <venv avec fastapi, uvicorn et playwright>/bin/python tools/controle-cadre-vsphere.py [dossier de captures]"""
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import urllib.parse
from types import SimpleNamespace

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='kvcp-cadre-')
for d in ('etc', 'var'):
    os.makedirs(os.path.join(TMP, d))
    os.environ['KVCP_' + d.upper()] = os.path.join(TMP, d)
sys.path.insert(0, os.path.join(RACINE, 'server'))

import uvicorn  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from kvcp import app as appli, ova, store, vcsession  # noqa: E402

SORTIE = sys.argv[1] if len(sys.argv) > 1 else None
GUID = '5f0c3a9e-7b12-4d6e-9a41-2c8e6d1f0b37'
PREFIXE = '/plugins/kstore'
VUES = ['global', 'global>Clusters HA', 'carte', 'surveiller', 'pratiques', 'ds-carte', 'datastore', 'vm', 'action/systeme', 'action/creer',
        'action/deployer', 'action/cluster', 'action/pratiques', 'action/politique', 'action/ha']
SDK = """window.htmlClientSdk = (function () {
  var pret = false, rien = function () {};
  return { initialize: function (f) { pret = true; setTimeout(f, 0); }, isInitialized: function () { return pret; },
    app: { getTheme: function () { return { name: 'light' }; }, getClientLocale: function () { return 'fr-FR'; },
      getContextObjects: function () { return [{ id: 'urn:vmomi:ClusterComputeResource:domain-c1:%s' }]; },
      getSessionInfo: function (f) { f({ sessionToken: 'exemple' }); }, getPluginBackendInfo: function (f) { f({ backendServersPerVc: { '%s': [] } }); },
      navigateTo: rien, formatDateTime: function (t) { return String(t); } },
    event: { onThemeChanged: rien, onGlobalRefresh: rien }, modal: { close: rien, setOptions: rien, open: rien, getCustomData: function () { return null; } } };
})();""" % (GUID, GUID)
ECOUTE = """window.__csp = []; document.addEventListener('securitypolicyviolation',
  e => window.__csp.push(e.effectiveDirective + ' ' + e.blockedURI + ' ' + e.sourceFile));"""
sans_csp = False
echecs = []


def verifie(ok, msg):
    if not ok:
        echecs.append(msg)
        print('ÉCHEC', msg, flush=True)


async def repondre(send, corps, mime, statut=200):
    await send({'type': 'http.response.start', 'status': statut, 'headers': [(b'content-type', mime.encode())]})
    await send({'type': 'http.response.body', 'body': corps.encode()})


async def vcenter(scope, receive, send):
    """Page du vSphere Client, bibliothèque du SDK et proxy vers le plugin."""
    if scope['type'] != 'http':
        return
    c = scope['path']
    if c.startswith(PREFIXE + '/'):
        async def filtrer(m):
            if sans_csp and m['type'] == 'http.response.start':
                m = {**m, 'headers': [h for h in m['headers'] if h[0].lower() != b'content-security-policy']}
            await send(m)
        ch = c[len(PREFIXE):]
        await appli.plugin({**scope, 'path': ch, 'raw_path': ch.encode()}, receive, filtrer)
    elif c == '/api/ui/htmlClientSdk.js':
        await repondre(send, SDK, 'text/javascript')
    elif c == '/':
        cible = urllib.parse.unquote(scope['query_string'].decode())
        await repondre(send, f'<!doctype html><title>cadre</title><iframe style="width:1180px;height:760px" src="{cible}"></iframe>', 'text/html')
    else:
        await repondre(send, '', 'text/plain', 404)


async def appliance(scope, receive, send):
    if scope['type'] == 'http':
        await appli.app(scope, receive, send)


def servir(app):
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    srv = uvicorn.Server(uvicorn.Config(app, log_level='critical', lifespan='off'))
    threading.Thread(target=srv.run, kwargs={'sockets': [s]}, daemon=True).start()
    return f'http://127.0.0.1:{s.getsockname()[1]}'


def preparer():
    """Session vCenter simulée ; un kstore enregistré, injoignable : les vues affichent leurs propres états."""
    si = SimpleNamespace(content=SimpleNamespace(rootFolder=None, about=SimpleNamespace(version='8.0.3')))
    appli.plugin.dependency_overrides[appli.ctx] = lambda: appli.Ctx(si, 'EXEMPLE\\exploitant', GUID, 'exemple')
    vcsession.privileges = lambda si, e, privs: {p: True for p in privs}
    def hors_ligne(*a, **k):
        raise ova.ErreurOva('hors ligne')
    ova.derniere_version = hors_ligne
    noeuds = [{'node': n, 'local': n == '01a', 'maintenance': False, 'sert': n == '01a', 'entree_possible': True, 'raison': '',
               'version': '1.9.12', 'mise_a_jour_possible': False, 'raison_maj': ''} for n in ('01a', '01b')]
    appli.ha.clusters = lambda: [{'id': 's1', 'nom': 'cl-exemple', 'cluster': 'cl-exemple', 'adresse': '192.0.2.11,192.0.2.12', 'version': '1.9.12'}]
    appli.ha.etat = lambda sid, u, g: {
        'systeme': sid, 'cluster': 'cl-exemple', 'noeuds': noeuds, 'maj_cluster': {}, 'pilote': None, 'session': {'ouverte': False},
        'ha': {'agent': {'enabled': True, 'cluster': 'cl-exemple', 'node': '01a', 'peer': '01b'}, 'noeuds': noeuds, 'vise': {}}}
    appli._ha_systeme = lambda sid: {}
    store.x('INSERT INTO systeme(id, nom, adresse, port, empreinte, jeton) VALUES(?,?,?,?,?,?)',
            ('s1', 'kstore-01a', '127.0.0.1', 1, 'AB:' * 31 + 'AB', 'x'))


def cadre(page, base, cible):
    page.goto(f'{base}/?{urllib.parse.quote(cible, safe="")}', wait_until='networkidle')
    return next((f for f in page.frames if f is not page.main_frame), None)


def texte(page, f):
    """Texte de la vue une fois stable (cinq lectures identiques), nombres neutralisés."""
    vu, n = None, 0
    for _ in range(60):
        t = f.evaluate('document.body.innerText')
        n = n + 1 if t == vu else 0
        vu = t
        if n >= 5:
            break
        page.wait_for_timeout(100)
    return re.sub(r'\d+', '#', vu)


def voir(ctx, vc, vue, sans):
    """(texte, erreurs JavaScript, image) d'une vue dans le cadre du faux vCenter ; contrôles propres à la CSP quand elle est là."""
    global sans_csp
    sans_csp = sans
    page = ctx.new_page()
    erreurs = []
    page.on('pageerror', lambda e: erreurs.append(str(e)))
    chemin, _, onglet = vue.partition('>')
    f = cadre(page, vc, f'{PREFIXE}/kvcp/ui/index.html#/{chemin}')
    if onglet:
        f.get_by_role('tab', name=onglet).click()
        f.wait_for_selector('.ha-schema')
    t = texte(page, f)
    image = page.screenshot(animations='disabled')
    if not sans:
        v = f.evaluate('window.__csp')
        verifie(not v, f'{vue} : violation de la CSP {v[:3]}')
        verifie(f.evaluate("document.querySelector('link[href=\"styles.css\"]').media") == 'all', f'{vue} : styles.css non appliquée')
        verifie(len(f.evaluate("document.querySelector('kvcp-racine').innerText").strip()) > 10, f'{vue} : vue vide')
        if SORTIE:
            with open(os.path.join(SORTIE, 'cadre-' + re.sub(r'\W+', '-', vue) + '.png'), 'wb') as g:
                g.write(image)
    page.close()
    return t, sorted(erreurs), image


def main():
    global sans_csp
    preparer()
    appli.CSP_BLOQUANTE = True                       # la politique telle qu'elle sera après l'essai dans un vrai vSphere Client
    vc, autre, app_directe = servir(vcenter), servir(vcenter), servir(appliance)
    with sync_playwright() as p:
        nav = p.chromium.launch()
        ctx = nav.new_context(viewport={'width': 1240, 'height': 800}, locale='fr-FR')
        ctx.add_init_script(ECOUTE)
        for vue in VUES:
            for _ in range(3):                      # machine chargée : une vue lue trop tôt est relue, un vrai écart reste
                vu = [voir(ctx, vc, vue, sans) for sans in (False, True)]
                if vu[0] == vu[1]:
                    break
            for i, quoi in enumerate(('texte différent', 'erreurs JavaScript différentes', 'image différente')):
                verifie(vu[0][i] == vu[1][i], f'{vue} : {quoi} avec et sans la CSP')
        sans_csp = False
        for nom, base, cible in (('page d\'une autre origine', autre, f'{vc}{PREFIXE}/kvcp/ui/index.html'),
                                 ('adresse de l\'appliance encadrée', vc, f'{app_directe}/kvcp/ui/index.html')):
            page = ctx.new_page()
            f = cadre(page, base, cible)
            verifie(f is None or f.url.startswith('chrome-error:'), f'{nom} : page affichée ({f.url if f else ""})')
            page.close()
        # signalement seul (réglage livré) : même la page d'une autre origine s'affiche, et le navigateur la signale
        appli.CSP_BLOQUANTE = False
        page = ctx.new_page()
        notes = []
        page.on('console', lambda m: notes.append(m.text))
        f = cadre(page, autre, f'{vc}{PREFIXE}/kvcp/ui/index.html')
        verifie(f is not None and not f.url.startswith('chrome-error:'), 'signalement seul : page bloquée')
        verifie(any('frame-ancestors' in x and 'eport' in x for x in notes), f'signalement seul : écart non signalé {notes[:3]}')
        page.close()
        nav.close()
    print(f'{len(VUES)} vues, {len(echecs)} écart(s)', flush=True)
    return 1 if echecs else 0


if __name__ == '__main__':
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    os._exit(code)
