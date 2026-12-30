# SPDX-License-Identifier: AGPL-3.0-or-later
"""API de la sauvegarde de l'application (page « Sauvegarde de l'application ») : /api/v1/appbackup/*, convention commune des
applis. Administrateurs seulement, jamais un jeton d'API : le fichier porte les secrets. Module : kvcp/appbackup.py."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import FileResponse

from . import appbackup as ab, store
from .administration import Erreur, acteur, preuve, travail

routeur = APIRouter(prefix='/api/v1/appbackup')
QUI = Depends(acteur)


def _h(e: ab.ErreurSauvegarde) -> Erreur:
    statut = {'phrase': 403, 'fichier': 404, 'en_cours': 409, 'operations': 409, 'taille': 413, 'destination': 502,
              'outil': 501}.get(e.code, 400)
    return Erreur(statut, 'appbackup.' + e.code, e.message('fr'), e.message('en'))


@routeur.get('')
def etat(qui: str = QUI):
    return ab.etat()


def _prouver(request: Request, body: dict) -> None:
    """Preuve d'identité dans « reauth_password » : « mot_de_passe » est ici celui du partage de sauvegarde."""
    preuve(request, {'reauth': body.get('reauth_password')})


@routeur.put('/reglages')
def reglages(request: Request, body: dict = Body(...), qui: str = QUI):
    """Phrase de passe, destination ou son mot de passe changés, planification coupée, moins de copies gardées : une session volée ne suffit pas."""
    try:
        if ab.reglages_sensibles(body):
            _prouver(request, body)
        return ab.enregistrer_reglages(body, qui)
    except ab.ErreurSauvegarde as e:
        raise _h(e) from None


@routeur.post('/tester')
def tester(body: dict = Body(default={}), qui: str = QUI):
    try:
        return ab.tester(body, qui)
    except ab.ErreurSauvegarde as e:
        raise _h(e) from None


@routeur.post('/lancer')
def lancer(request: Request, body: dict = Body(default={}), qui: str = QUI):
    """Avec la phrase déjà réglée : sans autre preuve. Avec une phrase donnée : son auteur pourrait ouvrir le fichier, preuve exigée."""
    phrase = body.get('phrase') or None
    try:
        if phrase:
            ab.verifier_phrase(phrase)
            _prouver(request, body)
        res = ab.lancer(qui, manuel=True, phrase=phrase)
    except ab.ErreurSauvegarde as e:
        raise _h(e) from None
    return res


@routeur.get('/fichiers/{dossier}/{nom}')
def telecharger(dossier: str, nom: str, qui: str = QUI):
    try:
        p = ab.chemin_fichier(f'{dossier}/{nom}')
    except ab.ErreurSauvegarde as e:
        raise _h(e) from None
    store.audit(qui, 'appbackup.telechargement', f'{dossier}/{nom}')
    return FileResponse(p, media_type='application/octet-stream', filename=nom)


@routeur.post('/deposer', dependencies=[travail('depot')])
async def deposer(request: Request, qui: str = QUI):
    donnees = bytearray()
    async for b in request.stream():
        donnees += b
        if len(donnees) > ab.TAILLE_MAX:
            raise _h(ab.ErreurSauvegarde('taille'))
    try:
        return ab.deposer(bytes(donnees))
    except ab.ErreurSauvegarde as e:
        raise _h(e) from None


@routeur.post('/destination/fichiers')
def dest_fichiers(body: dict = Body(default={}), qui: str = QUI):
    try:
        d = ab.destination(body)
        return {'destination': d.decrire(), 'fichiers': d.lister()}
    except ab.ErreurSauvegarde as e:
        raise _h(e) from None


@routeur.post('/destination/recuperer', dependencies=[travail('depot')])
def dest_recuperer(body: dict = Body(...), qui: str = QUI):
    try:
        return ab.recuperer(str(body.get('nom', '')), body)
    except ab.ErreurSauvegarde as e:
        raise _h(e) from None


@routeur.post('/apercu')
def apercu(body: dict = Body(...), qui: str = QUI):
    try:
        return ab.controler(str(body.get('fichier', '')), str(body.get('phrase', '')))
    except ab.ErreurSauvegarde as e:
        raise _h(e) from None


@routeur.post('/restaurer')
def restaurer(request: Request, body: dict = Body(...), qui: str = QUI):
    """Remplace tout l'état : nouvelle preuve d'identité exigée."""
    preuve(request, body)
    try:
        return ab.restaurer(str(body.get('fichier', '')), str(body.get('phrase', '')), qui)
    except ab.ErreurSauvegarde as e:
        store.audit(qui, 'appbackup.restauration', str(body.get('fichier', '')), 'refusé', {'erreur': e.message('fr')})
        raise _h(e) from None
