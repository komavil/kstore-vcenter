# SPDX-License-Identifier: AGPL-3.0-or-later
"""Page d'administration sur la coquille commune (ksocle) : menu d'aide du logo, connexion, Accès et sécurité, thème et langue
viennent de la copie figée, servie telle quelle ; l'interface du vSphere Client (ui/) n'en charge rien."""
import pathlib
import re

import kvcp  # noqa: F401  (ksocle figé dans kvcp/_vendor)
import ksocle

RACINE = pathlib.Path(__file__).resolve().parent.parent
ADMIN = RACINE / 'server' / 'kvcp' / 'static' / 'admin'
SRC = RACINE / 'ui' / 'src'
WEB = pathlib.Path(ksocle.chemin_web())


def test_fichiers_communs_servis_depuis_la_copie_figee(connecter):
    c = connecter()
    html = c.get('/').text
    liens = re.findall(r'(?:src|href)="/static/([^"]+)"', html)
    assert [x for x in liens if x.endswith('.js')][-1] == 'app.js'
    ordre = ['socle/langue.js', 'socle/noyau.js', 'socle/i18n.js', 'socle/aide.js', 'socle/setup.js', 'socle/socle.js', 'socle/coquille.js',
             'app.js']
    assert [liens.index(x) for x in ordre] == sorted(liens.index(x) for x in ordre)
    for x in liens:
        r = c.get('/static/' + x)
        assert r.status_code == 200, x
        source = ADMIN / x if (ADMIN / x).is_file() else WEB / x
        assert r.content == source.read_bytes(), x
    assert not (ADMIN / 'socle').exists() and not (ADMIN / 'ports-view.js').exists(), 'aucune copie à la main'
    assert c.get('/static/..%2F..%2Fstore.py').status_code == 404


def test_pages_propres_declarees_et_traduites():
    js = (ADMIN / 'app.js').read_text(encoding='utf-8')
    for r in ('vcenter', 'appbackup', 'ports'):
        assert re.search(r"ecran\('" + r + "'", js), r
    html = (ADMIN / 'index.html').read_text(encoding='utf-8')              # Système immuable : écran de ksocle
    assert 'appliance/immuable.js' in html and 'innerHTML = e.' not in js


def test_interface_du_vsphere_client_sans_administration():
    html = (SRC / 'index.html').read_text(encoding='utf-8')
    assert 'socle' not in html and 'ports' not in html
    assert '_vendor' not in (RACINE / 'ui' / 'angular.json').read_text(encoding='utf-8')
    for f in SRC.rglob('*.ts'):
        assert '/admin/api' not in f.read_text(encoding='utf-8'), f
