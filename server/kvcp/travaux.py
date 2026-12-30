# SPDX-License-Identifier: AGPL-3.0-or-later
"""Travaux en cours du plugin, annoncés au moteur root de l'appliance (ksocle.appliance.travaux : annonce, pause pendant une mise en
service). Ce module n'ajoute que ce qui est propre au plugin : la réservation du service par une restauration, qui remplace la base
puis redémarre, et ses refus en français et en anglais. Travaux et durées : travaux.json, lu aussi par le moteur root."""
from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from pathlib import Path

from ksocle.admin.messages import Refus
from ksocle.appliance import travaux as _commun

with open(os.path.join(os.path.dirname(__file__), 'travaux.json'), encoding='utf-8') as _f:
    TRAVAUX = json.load(_f)
CODE = 'travaux.pause'
en_pause = _commun.en_pause
_verrou = threading.Lock()
_ouverts: dict[int, 'Travail'] = {}
_reserve_fin = 0.0                # horloge monotone : aucun travail accepté avant (restauration)


class EnPause(RuntimeError):
    """Refus clair (HTTP 503) pendant une mise en service."""
    detail = 'mise en service d\'une mise à jour en cours : réessayer dans quelques minutes'
    detail_en = 'an update is being put into service: try again in a few minutes'

    def __init__(self):
        super().__init__(self.detail)


class EnRestauration(EnPause):
    """Même refus pendant une restauration : ce qui commencerait maintenant serait coupé par le redémarrage du service."""
    detail = 'restauration d\'une sauvegarde en cours, le service va redémarrer : réessayer dans quelques minutes'
    detail_en = 'a backup is being restored and the service is about to restart: try again in a few minutes'


class Travail:
    """Travail accepté ; appelé, il se termine."""

    def __init__(self, nom: str):
        self.nom, self.vu, self.annonce = nom, time.monotonic(), None

    def __call__(self) -> None:
        _ouverts.pop(id(self), None)
        if self.annonce is not None:
            self.annonce()


def demarrer(donnees: str) -> None:
    """À appeler une fois au démarrage du service : les restes d'un arrêt brutal sont effacés."""
    _commun.demarrer(Path(donnees), 'kstore-vcenter')


def ouvrir(nom: str, suite: bool = False) -> Travail:
    """Annonce un travail ; rend ce qui le termine. `suite` : prolonge un travail déjà accepté, jamais refusée."""
    t = Travail(nom)
    with _verrou:
        if not suite and time.monotonic() < _reserve_fin:
            raise EnRestauration()
        _ouverts[id(t)] = t
    try:
        t.annonce = _commun.ouvrir(nom, suite)
    except Refus:
        t()
        raise EnPause() from None
    except BaseException:
        t()
        raise
    return t


def rajeunir(t) -> None:
    """Le travail avance : la durée prévue repart de maintenant."""
    if isinstance(t, Travail):
        t.vu = time.monotonic()
        if t.annonce is not None:
            t.annonce.avance()


def reserver(sauf: str) -> list[str]:
    """Le service seul pour une restauration, qui remplace la base puis le redémarre : rend les travaux qui l'empêchent (autres que
    `sauf`), ou [] ; dans ce cas plus aucun travail n'est accepté jusqu'à liberer(). Contrôle et réservation d'un seul tenant.
    Travail plus vieux que sa durée prévue : tenu pour bloqué, comme par le moteur root."""
    global _reserve_fin
    with _verrou:
        t = time.monotonic()
        autres = sorted({x.nom for x in _ouverts.values() if x.nom != sauf and t - x.vu <= TRAVAUX[x.nom]['duree']})
        if not autres:
            _reserve_fin = float('inf')
        return autres


def liberer(dans: float = 0) -> None:
    """Fin de la réservation, tout de suite ou dans `dans` secondes (redémarrage demandé : s'il n'arrive pas, le service reprend)."""
    global _reserve_fin
    with _verrou:
        _reserve_fin = time.monotonic() + dans if dans else 0.0


@contextlib.contextmanager
def en_cours(nom: str, suite: bool = False):
    fermer = ouvrir(nom, suite)
    try:
        yield
    finally:
        fermer()
