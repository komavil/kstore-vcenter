# SPDX-License-Identifier: AGPL-3.0-or-later
"""Commandes lancées par le moteur root de l'appliance (ksocle.appliance) sous le compte du service : secours de l'administration
(ksocle.admin.ctl), et celles du plugin, qui rendent une ligne JSON :

  listes            vCenter et systèmes kstore de la base
  listes-remettre   listes d'une version signée (entrée standard) remises dans la base
  vcenter-initial   enregistrement demandé au déploiement (entrée standard, mot de passe compris)"""
import json
import os
import sys

from . import config


def _entree() -> dict:
    d = json.loads(sys.stdin.read(1 << 20))
    if not isinstance(d, dict):
        raise ValueError('objet JSON attendu')
    return d


def _vcenter_initial(d: dict) -> dict:
    from . import listes, vcattente
    etat = vcattente.premier_demarrage(d['vcenter'], d['utilisateur'], d['mot_de_passe'], d.get('empreinte') or '', d['adresse'],
                                       int(config.reglages()['port']), journal=lambda t: print(t, file=sys.stderr, flush=True))
    return {'etat': etat, **listes.courantes()}


def main(argv: list[str]) -> int:
    from . import administration
    administration.variables()
    if argv[:1] in (['listes'], ['listes-remettre'], ['vcenter-initial']):
        os.umask(0o077)
        from . import listes
        if argv[0] == 'listes':
            r = listes.courantes() if os.path.isfile(config.DB) else {'vcenters': [], 'systemes': []}
        else:
            r = listes.remettre(_entree()) if argv[0] == 'listes-remettre' else _vcenter_initial(_entree())
        print(json.dumps(r, ensure_ascii=False))
        return 0
    from ksocle.admin.ctl import secours

    from . import __version__
    return secours(administration.NOM, '', base='kvcp.sqlite', donnees=config.VAR, argv=argv, version=__version__,
                   ouvrir=destination_configuration)


def destination_configuration():
    """Destination de la sauvegarde de l'application, pour la copie de la configuration signée."""
    from . import appbackup as ab
    r = ab.reglages()
    return ab.Destination(r['destination'], ab._secrets().get('mot_de_passe', ''), delai=100) if r['destination'].get('hote') else None


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
