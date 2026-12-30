"""Schéma du cluster HA repris de kstore (1.3.1) : copie figée intègre (SHA-256 de SOURCE.json), identique à ce que
tools/integrer_schema_ha.py tire du dépôt kstore au commit noté (quand le dépôt est à côté), rien d'écrit à la main."""
import hashlib
import importlib.util
import json
import pathlib
import re
import subprocess

import pytest

RACINE = pathlib.Path(__file__).resolve().parent.parent
DOSSIER = RACINE / 'ui' / 'src' / 'assets' / 'kstore-ha'
KSTORE = RACINE.parent / 'kstore'


def outil():
    spec = importlib.util.spec_from_file_location('integrer_schema_ha', RACINE / 'tools' / 'integrer_schema_ha.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def source():
    return json.loads((DOSSIER / 'SOURCE.json').read_text())


def test_copie_integre():
    s = source()
    assert s['depot'] == 'kstore' and s['commit']
    assert set(s['sha256']) == {'ha-schema.js', 'ha-schema.css', 'ha-reel.js', 'i18n-en.json'}
    for n, h in s['sha256'].items():
        assert hashlib.sha256((DOSSIER / n).read_bytes()).hexdigest() == h, n


def test_contenu_attendu_par_le_composant():
    reel = (DOSSIER / 'ha-reel.js').read_text()
    assert 'K.haSchemaReel = function (st)' in reel and 'function schemaReel(st)' in reel
    assert 'function schemaN3(st)' in reel and 'const { h } = K;' in reel
    assert 'K.haSchema = function (live)' in (DOSSIER / 'ha-schema.js').read_text()
    css = (DOSSIER / 'ha-schema.css').read_text()
    assert 'html[data-theme="light"] .ha-schema' in css or ':root[data-theme="light"] .ha-schema' in css
    assert not re.search(r'data-theme="(?!light|dark)', css)     # thème : valeurs posées par SdkService
    d = json.loads((DOSSIER / 'i18n-en.json').read_text())
    assert d['exact'] and d['patterns'] and d['exact'].get('Tout va bien')


def test_aucune_fonction_restee_dans_la_page_de_kstore():
    """Le bloc extrait n'appelle que ce qu'il définit ou ce que le composant fournit (K) : sinon le schéma ne s'affiche pas."""
    reel = re.sub(r"//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`", ' ', (DOSSIER / 'ha-reel.js').read_text(), flags=re.S)
    definies = set(re.findall(r'(?:function|const|let)\s+(\w+)', reel)) | {'h'}
    definies |= set(re.findall(r'(\w+)\s*=\s*\(?[\w, ]*\)?\s*=>', reel))
    connues = {'if', 'for', 'while', 'switch', 'return', 'catch', 'function', 'String', 'Number', 'parseInt', 'isNaN', 'Date', 'Object',
               'Math', 'Set', 'Map', 'Boolean', 'Array', 'getComputedStyle'}
    assert set(re.findall(r'(?<![.\w$])([A-Za-z_]\w*)\s*\(', reel)) - definies - connues == set()


def test_extraction_refuse_un_bloc_introuvable():
    with pytest.raises(SystemExit, match='repères'):
        outil().extraire_reel('rien ici', 'abc')


def test_sous_dictionnaire():
    d = outil().sous_dico({'exact': {'Tout va bien': 'All good', 'Absent': 'Missing', "l'adresse": 'the address'},
                           'patterns': [['a(.*)', 'b{1}']]}, "x Tout va bien y K.t('… l\\'adresse …')")
    assert d['exact'] == {'Tout va bien': 'All good', "l'adresse": 'the address'} and d['patterns'] == [['a(.*)', 'b{1}']]


@pytest.mark.skipif(not (KSTORE / '.git').exists(), reason='dépôt kstore absent à côté de celui-ci')
def test_identique_au_depot_kstore():
    s = source()
    for c in filter(None, (s['commit'], s.get('commit_css'))):
        try:
            subprocess.run(['git', '-C', str(KSTORE), 'cat-file', '-e', c], check=True, capture_output=True)
        except subprocess.CalledProcessError:
            pytest.skip(f'commit {c} absent du dépôt kstore local')
    f = outil().construire(KSTORE, s['commit'], s.get('commit_css'))
    for n in s['sha256']:
        assert f[n] == (DOSSIER / n).read_bytes(), n
