# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adresse des publications (organisation « komavil ») et numéro de version, dans tout ce qui est publié : l'ancienne adresse
(compte personnel) ne revient ni dans le code, ni dans la documentation, ni dans les réglages par défaut ; la documentation
publique cite la version du code."""
import re
import subprocess
from pathlib import Path

import pytest

ICI = next(p for p in Path(__file__).resolve().parents if (p / 'CHANGELOG.md').is_file())
APPLI = 'kstore-vcenter'
ANCIEN = 'gregoryroche' + 'virt'
# premiers noms des dépôts du socle et de ksocle ; leurs copies dans l'appli ont leur propre contrôle
ANCIENS_NOMS = re.compile(r'\bkomavil/(?:socle-immuable(?!-debian\b)|ksocle(?!-immuable-app\b|-maj\b))')
COPIES = re.compile(r'(^|/)(socle-immuable|_vendor)/')
# mentions légitimes, jamais une adresse de dépôt : relecteur GitHub, adresse d'auteur, clé d'extension vCenter (identifiant
# interne : la changer laisserait l'ancien plugin enregistré à côté du nouveau), ancien dépôt par défaut à migrer (ksocle)
EXCEPTIONS = (rf'@{ANCIEN}\b', rf'\d+\+{ANCIEN}@users\.noreply\.github\.com', rf'io\.github\.{ANCIEN}\.[a-z-]+',
              rf"_ANCIEN_PROPRIETAIRE = '{ANCIEN}'")
# fichiers produits par d'anciennes versions, gardés tels quels : ils servent à prouver qu'ils se restaurent encore
FIGES = re.compile(r'(^|/)(donnees/ancienne-administration/|data/ovf-exporte-)')
DOCS = ('README.md', 'docs/public/README.md')


def _git(*a):
    r = subprocess.run(['git', '-C', str(ICI), *a], capture_output=True, text=True)
    return [x for x in r.stdout.split('\0') if x] if r.returncode == 0 else None


def fichiers():
    """Fichiers publiés : ceux du dépôt, moins .publication-ignore (absent de la copie publique, où tout est publié)."""
    noms = _git('ls-files', '-z')
    if noms is None:
        return [str(p.relative_to(ICI)) for p in ICI.rglob('*') if p.is_file()]
    if (ICI / '.publication-ignore').is_file():
        noms = set(noms) - set(_git('ls-files', '-z', '-ci', '--exclude-from=.publication-ignore'))
    return [n for n in noms if (ICI / n).is_file() and not FIGES.search(n)]


def version():
    f, motif = 'server/kvcp/__init__.py', "'KVCP_VERSION', '([^']+)'"
    return re.search(motif, (ICI / f).read_text(encoding='utf-8'), re.M)[1]


def test_ancienne_adresse_absente():
    trouves = []
    for n in fichiers():
        t = (ICI / n).read_bytes().decode('utf-8', 'ignore')
        if ANCIEN in t:
            t = re.sub('|'.join(EXCEPTIONS), '', t)
            trouves += [f'{n}: {l.strip()[:120]}' for l in t.splitlines() if ANCIEN in l]
    assert trouves == []


def test_anciens_noms_de_depot_absents():
    trouves = [f'{n}: {l.strip()[:120]}' for n in fichiers() if not COPIES.search(n)
               for l in (ICI / n).read_bytes().decode('utf-8', 'ignore').splitlines() if ANCIENS_NOMS.search(l)]
    assert trouves == []


def test_adresse_des_mises_a_jour():
    conf = (ICI / 'appliance/socle/app.conf').read_text(encoding='utf-8')
    assert re.search(r'^SOCLE_GITHUB=(.*)$', conf, re.M)[1] == f'komavil/{APPLI}'


@pytest.mark.parametrize('nom', DOCS)
def test_documentation_a_jour(nom):
    if not (ICI / nom).is_file():
        nom = Path(nom).name            # copie publique : README à la racine
    t = (ICI / nom).read_text(encoding='utf-8')
    assert f'github.com/komavil/{APPLI}/releases/latest' in t and len(t.splitlines()) <= 70


def test_journal_public():
    """Une seule entrée par version publiée ; la première est celle du code."""
    t = (ICI / 'CHANGELOG.md').read_text(encoding='utf-8')
    assert re.findall(r'^## \[?([^\s\]]+)', t, re.M)[0] == version()
