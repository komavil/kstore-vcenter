# SPDX-License-Identifier: AGPL-3.0-or-later
"""vCenter enregistrés et systèmes kstore déclarés, dans la configuration signée de l'appliance : côté service.

Chaque changement de ces tables est transmis au moteur root, qui en fait une version signée (appliance/kstore_vcenter_socle/listes.py).
Au démarrage, la base est seulement comparée : différente, elle n'est ni corrigée ni signée ; l'écart est montré sur la page Système
immuable, où une personne garde l'état en service ou remet la version signée."""
from __future__ import annotations

import os
import re
import threading

from fastapi import HTTPException
from ksocle.appliance.page import Moteur, refus

from . import store

PERIODE = 300
MOTEUR = Moteur(os.environ.get('KSTORE_VCENTER_SOCLE_SOCK', ''))


def _differe() -> HTTPException:
    return refus(409, 'vCenter ou systèmes différents de la configuration signée : sur la page Système immuable, les garder ou remettre la '
                 'version signée, puis recommencer', 'vCenters or systems differ from the signed configuration: on the Immutable system '
                 'page, keep them or restore the signed version, then try again')


def nom_systeme(n) -> str:
    """Nom venu de kstore, tel que la version signée l'accepte : sans caractère de contrôle, 200 au plus."""
    return re.sub(r'[\x00-\x1f\x7f]', '', str(n or ''))[:200]


def courantes() -> dict:
    """Listes de la base, sans secret."""
    return {'vcenters': [{**r, 'empreinte': (r['empreinte'] or '').upper()} for r in store.q('SELECT guid, hote, port, empreinte FROM vcenter ORDER BY guid')],
            'systemes': [{**r, 'nom': nom_systeme(r['nom']), 'empreinte': r['empreinte'] or ''}
                         for r in store.q('SELECT id, nom, adresse, port, empreinte FROM systeme ORDER BY id')]}


def remettre(v: dict) -> dict:
    """Listes d'une version signée remises dans la base (choix d'une personne) : entrée en trop retirée, un système avec ses politiques ;
    adresse, port, nom et empreinte remis. Entrée absente : jamais recréée, son jeton n'est pas dans la version signée."""
    from . import systemes
    ici, ecarts, manquants = courantes(), [], []
    for nom, cle, lieu in (('vcenters', 'guid', 'hote'), ('systemes', 'id', 'adresse')):
        voulus, presents = {x[cle]: x for x in v[nom]}, {x[cle]: x for x in ici[nom]}
        for k in presents.keys() - voulus.keys():
            if nom == 'vcenters':
                store.x('DELETE FROM vcenter WHERE guid=?', (k,))
            else:
                systemes.retirer(k, 'socle')
            ecarts.append(f'{presents[k][lieu]} retiré')
        manquants += [voulus[k][lieu] for k in sorted(voulus.keys() - presents.keys())]
        for k, x in voulus.items():
            if k not in presents or presents[k] == x:
                continue
            if nom == 'vcenters':
                store.x('UPDATE vcenter SET hote=?, port=?, empreinte=? WHERE guid=?', (x['hote'], x['port'], x['empreinte'], k))
            else:
                store.x('UPDATE systeme SET nom=?, adresse=?, port=?, empreinte=? WHERE id=?', (x['nom'], x['adresse'], x['port'], x['empreinte'], k))
            ecarts.append(f'{x[lieu]} remis')
    if ecarts:
        store.audit('socle', 'socle.config.reappliquee', '', 'ok', {'ecarts': ecarts})
    return {'ecarts': ecarts, 'manquants': manquants}


class Enregistreur:
    """`connues` : dernières listes conformes à la version signée ; None tant que la base en diffère ou n'a pas pu être comparée."""

    def __init__(self):
        self.connues: dict | None = None
        self.verrou = threading.RLock()
        self.reveil = threading.Event()

    def comparer(self) -> bool:
        with self.verrou:
            ici = courantes()
            r = MOTEUR.appeler('listes_comparer', listes=ici)
            self.connues = ici if r.get('conforme') else None
            return self.connues is not None

    def enregistrer(self, motif: str, auteur: str = 'kstore-vcenter') -> dict:
        """Version signée des listes courantes ; HTTPException si le moteur refuse ou ne répond pas."""
        with self.verrou:
            ici = courantes()
            if self.connues is None and not self.comparer():
                raise _differe()
            if ici == self.connues:
                return {'inchange': True}
            r = MOTEUR.appeler('listes_enregistrer', avant=self.connues, listes=ici, motif=motif[:200], auteur=auteur[:64])
            self.connues = ici
        if not r.get('inchange'):
            store.audit(auteur, 'socle.config.version', str(r.get('n')), 'ok', {'motif': motif[:200]})
        return r

    def signaler(self) -> None:
        """Rappel de la base après un changement : signé tout de suite, un redémarrage juste après ne perd rien ; sinon repris par le fil."""
        try:
            self.enregistrer('vCenter ou systèmes changés dans l\'interface')
        except HTTPException as e:
            print(f'kstore-vcenter : configuration signée non enregistrée : {e.detail}', flush=True)
            self.reveil.set()

    def tour(self) -> None:
        try:
            if self.connues is None:
                self.comparer()
            else:
                self.enregistrer('vCenter ou systèmes changés dans l\'interface')
        except HTTPException as e:
            if e.status_code == 409:                    # version signée changée sans le service (console, page) : relue au tour suivant
                self.connues = None
            print(f'kstore-vcenter : configuration signée : {e.detail}', flush=True)

    def boucle(self) -> None:
        while True:
            self.reveil.wait(PERIODE if self.connues is not None else 15)
            self.reveil.clear()
            try:
                self.tour()
            except Exception as e:  # noqa: BLE001 - base verrouillée… : le fil réessaie
                print(f'kstore-vcenter : configuration signée : {type(e).__name__}: {e}', flush=True)


ENREGISTREUR = Enregistreur()
_fil: threading.Thread | None = None


def demarrer() -> None:
    """Démarrage du service : comparaison seulement, jamais une version. Hors appliance : rien."""
    global _fil
    if not MOTEUR.chemin or _fil is not None:
        return
    ENREGISTREUR.tour()
    store.rappels.append(ENREGISTREUR.signaler)
    _fil = threading.Thread(target=ENREGISTREUR.boucle, daemon=True, name='kvcp-listes')
    _fil.start()


def fils() -> list:
    return [_fil] if _fil is not None else []


def restauration_permise() -> None:
    """Avant de remplacer la base : HTTPException si elle diffère déjà de la version signée."""
    if MOTEUR.chemin and not ENREGISTREUR.comparer():
        raise _differe()


def apres_restauration(nom: str, auteur: str) -> dict:
    """Base remplacée par celle d'une sauvegarde : version signée tout de suite. {'config_signee_erreur'} : la restauration est annulée."""
    if not MOTEUR.chemin:
        return {}
    try:
        return {'config_signee': ENREGISTREUR.enregistrer(f'restauration de {os.path.basename(nom)[:120]}', auteur).get('n')}
    except HTTPException as e:
        return {'config_signee_erreur': str(e.detail)[:300]}
