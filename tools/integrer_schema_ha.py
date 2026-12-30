#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schéma du cluster HA de kstore repris dans le plugin (1.3.1) : copie figée, jamais recopiée à la main.

Le plugin affiche le schéma « Raccordement » de la page Haute disponibilité de kstore, alimenté par l'état réel
(GET /api/v1/vsphere/ha, mêmes données que la page HA). Les fichiers viennent du dépôt kstore, à un commit donné :

  kstore/api/static/pages/ha-schema.js    schéma (généré par kstore/tools/docs/schema-ha.py)   copié tel quel
  kstore/api/static/pages/ha-schema.css   son style (thèmes clair et sombre)                     copié tel quel
        (sauf le nom du thème : « clair » → « light », « sombre » → « dark »),
        suivi des règles « .ha-schema » de kstore/api/static/pages/admin.css (étapes de maintenance sous le schéma)
  kstore/api/static/pages/ha.js           remplissage du schéma par l'état réel                  extrait : du
        commentaire « Schéma rempli avec l'état réel du cluster » au commentaire « Ce kstore est le témoin »
        (schemaReel, actifActif, schemaN3, avecEtapes), exposé en K.haSchemaReel(etat) ; citations retirées des
        commentaires (COMMENTAIRES), code inchangé
  kstore/api/static/i18n/en.json          traductions anglaises                                  sous-ensemble : textes
        présents dans ces fichiers, plus tous les motifs

Sortie : ui/src/assets/kstore-ha/ (ha-schema.js, ha-schema.css, ha-reel.js, i18n-en.json, SOURCE.json avec le commit
et le SHA-256 de chaque fichier ; tests/test_schema_ha.py le vérifie). Le petit objet K (traduction, nombres, octets,
création d'éléments) que ces fichiers attendent est fourni par ui/src/app/partage/schema-ha.component.ts.

Usage : python3 tools/integrer_schema_ha.py [--kstore ../kstore] [--ref HEAD] [--ref-css REF]

--ref-css : style (ha-schema.css + règles de admin.css) pris à un autre commit de kstore que le reste, noté
`commit_css` dans SOURCE.json. Sert quand seul le style a changé dans kstore et que le bloc « état réel » d'un commit
plus récent ne s'extrait plus seul (ex. 2026-12-28 : commentaire du style anonymisé dans kstore d16d7fe, alors que
ha.js y appelle barresNoeuds, défini hors du bloc extrait).
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import pathlib
import re
import subprocess
import sys

RACINE = pathlib.Path(__file__).resolve().parent.parent
SORTIE = RACINE / 'ui' / 'src' / 'assets' / 'kstore-ha'
PAGES = 'kstore/api/static/pages/'
DEBUT = "// Schéma rempli avec l'état réel du cluster"
FIN = '/* Ce kstore est le témoin'
ENTETE = ('/* Extrait de kstore {chemin} (commit {commit}) par tools/integrer_schema_ha.py — ne pas modifier à la main.\n'
          '   Remplissage du schéma HA par l\'état réel (GET /api/ha) ; K.haSchemaReel(etat) rend l\'élément .ha-schema. */\n')

# commentaires de ha.js qui citent une demande : le sens technique seul est gardé (motif, remplacement)
COMMENTAIRES = (
    (re.compile(r"^(\s*// Débit actuel d'un lien \(1\.9\.7)[^)\n]*\)", re.M), r'\1)'),
    (re.compile(r'^(\s*// )[^«\n]*« (Copie figée depuis …) et (seule copie à jour) : en dessous de Stockage »', re.M),
     r'\1« \2 » et « \3 » : en dessous de Stockage'),
)


def lire(depot: pathlib.Path, ref: str, chemin: str) -> str:
    return subprocess.run(['git', '-C', str(depot), 'show', f'{ref}:{chemin}'], check=True, capture_output=True,
                          text=True).stdout


def commit_de(depot: pathlib.Path, ref: str) -> str:
    return subprocess.run(['git', '-C', str(depot), 'rev-parse', '--short=12', ref], check=True, capture_output=True,
                          text=True).stdout.strip()


def extraire_reel(ha_js: str, commit: str) -> str:
    """Bloc du remplissage par l'état réel, pris tel quel dans ha.js (fonctions internes de la page)."""
    lignes = ha_js.splitlines(keepends=True)
    try:
        d = next(i for i, x in enumerate(lignes) if x.strip().startswith(DEBUT))
        f = next(i for i, x in enumerate(lignes) if i > d and x.strip().startswith(FIN))
    except StopIteration:
        raise SystemExit('ha.js : repères du bloc « état réel » introuvables (la page HA de kstore a changé ?)') from None
    bloc = ''.join(lignes[d:f]).rstrip() + '\n'
    for motif, texte in COMMENTAIRES:
        bloc = motif.sub(texte, bloc)
    for nom in ('function schemaReel(', 'function schemaN3(', 'function avecEtapes('):
        if nom not in bloc:
            raise SystemExit(f'ha.js : {nom} absent du bloc extrait')
    return (ENTETE.format(chemin=PAGES + 'ha.js', commit=commit) + "'use strict';\n(function () {\n  const { h } = K;\n"
            "  // boutons d'action de chaque nœud (barresNoeuds de ha.js) : page Haute disponibilité de kstore seulement, ce schéma montre\n"
            "  const barresNoeuds = (racine) => racine;\n\n"
            + bloc + "\n  K.haSchemaReel = function (st) {\n"
            "    return st && st.agent && st.agent.mode === 'n3' ? schemaN3(st) : schemaReel(st);\n  };\n})();\n")


def sous_dico(en: dict, textes: str) -> dict:
    """Traductions utiles au schéma : clés présentes dans les fichiers (texte brut, échappé HTML ou JSON), tous les
    motifs (phrases construites)."""
    def present(k: str) -> bool:
        return any(v in textes for v in (k, html.escape(k, quote=False), json.dumps(k, ensure_ascii=False)[1:-1],
                                         k.replace("'", "\\'")))
    exact = {k: v for k, v in (en.get('exact') or {}).items() if k.strip() and present(k)}
    return {'exact': dict(sorted(exact.items())), 'patterns': en.get('patterns') or []}


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def regles_admin(css: str) -> str:
    """Règles de admin.css qui visent .ha-schema (sélecteur sur une ou deux lignes), dans l'ordre du fichier."""
    out, en_cours = [], False
    for ligne in css.splitlines():
        if not en_cours and '.ha-schema' in ligne.split('{')[0]:
            en_cours = True
        if en_cours:
            out.append(ligne)
            if '}' in ligne:
                en_cours = False
    if not out:
        raise SystemExit('admin.css : aucune règle .ha-schema (repères du dépôt kstore changés ?)')
    return '\n'.join(out) + '\n'


def construire(depot: pathlib.Path, ref: str = 'HEAD', ref_css: str | None = None) -> dict[str, bytes]:
    commit = commit_de(depot, ref)
    rc = ref_css or ref
    schema_js = lire(depot, ref, PAGES + 'ha-schema.js')
    schema_css = lire(depot, rc, PAGES + 'ha-schema.css')
    schema_css += ('\n/* Repris de kstore ' + PAGES + 'admin.css (règles .ha-schema) par tools/integrer_schema_ha.py */\n'
                   + regles_admin(lire(depot, rc, PAGES + 'admin.css')))
    # thème : kstore pose data-theme="clair" (ksocle), le plugin « light » (SdkService)
    schema_css = schema_css.replace('data-theme="clair"', 'data-theme="light"').replace('data-theme="sombre"', 'data-theme="dark"')
    reel = extraire_reel(lire(depot, ref, PAGES + 'ha.js'), commit)
    en = json.loads(lire(depot, ref, 'kstore/api/static/i18n/en.json'))
    dico = json.dumps(sous_dico(en, schema_js + reel), ensure_ascii=False, indent=0).encode()
    version = lire(depot, ref, 'kstore/__init__.py')
    v = next((x.split('=', 1)[1].strip().strip('\'"') for x in version.splitlines() if x.startswith('__version__')), '?')
    fichiers = {'ha-schema.js': schema_js.encode(), 'ha-schema.css': schema_css.encode(), 'ha-reel.js': reel.encode(),
                'i18n-en.json': dico}
    source = {'depot': 'kstore', 'commit': commit, 'version': v,
              **({'commit_css': commit_de(depot, ref_css)} if ref_css and commit_de(depot, ref_css) != commit else {}),
              'origine': {'ha-schema.js': PAGES + 'ha-schema.js', 'ha-schema.css': PAGES + 'ha-schema.css + règles .ha-schema de admin.css',
                          'ha-reel.js': PAGES + 'ha.js (bloc « état réel »)',
                          'i18n-en.json': 'kstore/api/static/i18n/en.json (sous-ensemble)'},
              'sha256': {n: sha(b) for n, b in fichiers.items()}}
    fichiers['SOURCE.json'] = (json.dumps(source, ensure_ascii=False, indent=2) + '\n').encode()
    return fichiers


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--kstore', default=str(RACINE.parent / 'kstore'), help='dépôt kstore (défaut : ../kstore)')
    a.add_argument('--ref', default='HEAD', help='commit ou étiquette du dépôt kstore (défaut : HEAD)')
    a.add_argument('--ref-css', default=None, help='commit du style seulement (défaut : celui de --ref)')
    o = a.parse_args()
    fichiers = construire(pathlib.Path(o.kstore), o.ref, o.ref_css)
    SORTIE.mkdir(parents=True, exist_ok=True)
    for n, b in fichiers.items():
        (SORTIE / n).write_bytes(b)
    s = json.loads(fichiers['SOURCE.json'])
    print(f'schéma HA de kstore {s["version"]} (commit {s["commit"]}) copié dans {SORTIE.relative_to(RACINE)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
