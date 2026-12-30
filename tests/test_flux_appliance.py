# SPDX-License-Identifier: AGPL-3.0-or-later
"""Flux GitHub de l'appliance (.github/workflows/appliance.yml) : ce qui ne doit jamais changer sans être vu."""
import re
import subprocess
from pathlib import Path

import pytest

yaml = pytest.importorskip('yaml')
F = Path(__file__).resolve().parents[1] / '.github' / 'workflows' / 'appliance.yml'
T = F.read_text()
Y = yaml.safe_load(T)


def test_lance_a_la_main_seulement():
    assert set(Y[True]) == {'workflow_dispatch'}            # clé YAML « on » = True
    assert Y['permissions'] == {'contents': 'read'}


def test_actions_epinglees():
    for u in re.findall(r'uses: (\S+)', T):
        assert re.fullmatch(r'[\w./-]+@[0-9a-f]{40}', u), u


def test_secrets_seulement_dans_l_environnement_protege():
    for nom, t in Y['jobs'].items():
        if 'secrets.' in str(t):
            assert t['environment'] == 'publication' and '--privileged' not in str(t), nom
        else:
            assert 'environment' not in t, nom
    assert [n for n, t in Y['jobs'].items() if 'secrets.' in str(t)] == ['signer', 'brouillon']
    assert [n for n, t in Y['jobs'].items() if t.get('permissions')] == ['brouillon']


def test_publication_en_brouillon_et_rien_d_autre():
    lignes = [x for x in T.splitlines() if 'gh release create' in x]
    assert len(lignes) == 1 and '--draft' in lignes[0]
    assert 'release upload' not in T and 'git push' not in T and 'release edit' not in T


def test_interface_compilee_sans_secret_avec_le_node_du_dockerfile():
    e = str(Y['jobs']['interface'])
    assert 'Dockerfile' in e and '@sha256:' in e and 'npm ci' in e and 'secrets.' not in e
    assert '--interface /w/dist/interface' in str(Y['jobs']['construire'])
    d = (F.parents[2] / 'Dockerfile').read_text()
    assert re.search(r'^FROM node:\S+@sha256:[0-9a-f]{64} AS ui$', d, re.M)


def test_scripts_du_flux_valides():
    for nom, t in Y['jobs'].items():
        for e in t['steps']:
            if 'run' in e:
                assert '${{' not in e['run'], f'{nom} : valeur du flux injectée dans un script (passer par env)'
                r = subprocess.run(['bash', '-n'], input=e['run'], text=True, capture_output=True)
                assert r.returncode == 0, r.stderr
