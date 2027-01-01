# SPDX-License-Identifier: AGPL-3.0-or-later
"""Appliance immuable kstore-vcenter : ce qui lui est propre. Le moteur root (configuration signée, premier démarrage, page
« Système immuable », mises en service, console) est commun : ksocle.appliance, jamais recopié ici.

Propre au plugin : les vCenter et les systèmes kstore déclarés, sans aucun secret, font partie de la configuration signée
(listes.py), l'enregistrement dans vCenter demandé au déploiement, et le certificat HTTPS repris d'une sauvegarde (vCenter
épingle son empreinte)."""
import json
import os

from ksocle.appliance import Travail, declarer

NOM = 'kstore-vcenter'
ICI = os.path.dirname(os.path.abspath(__file__))


def _travaux() -> dict:
    """Une seule table pour le moteur root et le service : posée à côté de ce fichier par la construction, prise dans les sources ailleurs."""
    for p in (os.path.join(ICI, 'travaux.json'), os.path.join(ICI, '..', '..', 'server', 'kvcp', 'travaux.json')):
        if os.path.isfile(p):
            with open(p, encoding='utf-8') as f:
                return {n: Travail(**t) for n, t in json.load(f).items()}
    raise FileNotFoundError('travaux.json')


def _format():
    from .listes import FormatPlugin
    return FormatPlugin(NOM)


def _op(action: str, a: dict, confirmer):
    from . import listes
    return listes.op(action, a, confirmer)


def _deploiement(proprietes: dict, adresse: str | None) -> None:
    from . import listes
    listes.enregistrement_initial(proprietes, adresse)


declarer(
    nom=NOM, uid=950, depot='komavil/kstore-vcenter', paquet='kvcp', sante='/health',
    # vSphere Client (/kvcp/…) : le plugin reste servi quand l'administration est coupée sur une faille
    coupure_garder=('/kvcp',),
    # « cluster » attend une heure programmée, parfois longtemps : « maj_cluster » commence avec la mise à jour elle-même
    travaux=_travaux(), intouchables=('restauration', 'deploiement', 'maj_cluster'), format=_format, deploiement=_deploiement,
    actions=('listes_comparer', 'listes_enregistrer'), op=_op,
    tables_reglages=('kvcp.sqlite:reglage',),
    setup_plus=(
        {'cle': 'vcenter', 'motif': r'^(?:https://)?[A-Za-z0-9.:\[\]-]{1,253}/?$', 'secret': False},
        {'cle': 'vcenter_thumbprint', 'motif': r'^(?:[0-9A-Fa-f]{2}:?){31}[0-9A-Fa-f]{2}$', 'secret': False},
        {'cle': 'vcenter_user', 'motif': r'^[^\x00-\x1f]{1,255}$', 'secret': False},
        {'cle': 'vcenter_password', 'motif': r'^[^\x00-\x1f]{1,255}$', 'secret': True}),
    assouplir={'ExecPaths': ('/usr/bin/python3 /usr/bin/python3.13 /usr/bin/env /usr/bin/dpkg-query /usr/bin/smbclient /usr/bin/ssh '
                             '/usr/bin/sftp /usr/bin/sshpass /usr/bin/ssh-keyscan /usr/lib /lib -/lib64',
                             'sauvegarde de l\'application : smbclient (SMB), ssh, sftp, sshpass et ssh-keyscan (SFTP) ; env : commandes '
                             'du moteur root sous le compte du service')})
