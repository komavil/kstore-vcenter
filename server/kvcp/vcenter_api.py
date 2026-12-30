# SPDX-License-Identifier: AGPL-3.0-or-later
"""Enregistrement du plugin dans un ou plusieurs vCenter et état de l'appliance (page d'administration) : /api/v1/vcenter/* et
/api/v1/status. Session, rôle, jeton CSRF et journal d'audit : kvcp/administration.py."""
from __future__ import annotations

import hashlib
import ssl

from fastapi import APIRouter, Body, Depends, HTTPException

from . import __version__, config, store, tlspin, vcattente, vcregister, version_ksocle
from .administration import Erreur, acteur, travail

routeur = APIRouter(prefix='/api/v1')
QUI = Depends(acteur)


@routeur.get('/status')
def etat(_: str = QUI):
    r = config.reglages()
    emp = None
    try:
        with open(config.TLS_CERT) as f:
            emp = tlspin.formater(hashlib.sha256(ssl.PEM_cert_to_DER_cert(f.read())).digest())
    except OSError:
        pass
    return {'version': __version__, 'ksocle': version_ksocle(), 'adresse': r.get('adresse'), 'port': r.get('port'), 'empreinte': emp,
            'vcenters': store.q('SELECT guid, hote, nom, enregistre_le, version_plugin FROM vcenter'),
            'systemes': store.q('SELECT COUNT(*) AS n FROM systeme')[0]['n'],
            'attente': _attente(), 'sauvegarde': _sauvegarde_resume()}


def _sauvegarde_resume() -> dict:
    """Onglet Appliance : dernière sauvegarde de l'application réussie, échec en cours, planification."""
    from . import appbackup
    e = appbackup.etat()
    return {k: e[k] for k in ('derniere_reussite', 'dernier_echec', 'en_echec', 'prochaine', 'phrase_definie')} | \
        {'actif': e['reglages']['actif']}


def _liste(x) -> str:
    return ', '.join(str(v) for v in x or ())


def textes(d: dict) -> tuple[str, str]:
    """Détail structuré d'une erreur vCenter ({code, message, …}) → phrase française et anglaise."""
    c, m = d.get('code'), str(d.get('message') or '')
    if c == 'vcenter.droits':
        v = (d.get('compte') or '?', _liste(d.get('privileges')) or '?', _liste(d.get('requis')))
        return ('Le compte vCenter « {} » n\'a pas le privilège {}. Il lui faut le rôle Administrateur, ou un rôle avec les privilèges '
                '{}, attribué à la racine du vCenter avec « Propager vers les enfants ».'.format(*v),
                'The vCenter account "{}" does not have the {} privilege. It needs the Administrator role, or a role with the {} '
                'privileges, assigned on the vCenter root with "Propagate to children".'.format(*v))
    if c == 'vcenter.identifiants':
        return 'Identifiants vCenter refusés.', 'vCenter credentials rejected.'
    if c == 'vcenter.injoignable':
        v = (d.get('cible') or 'vCenter', d.get('raison') or '')
        return '{} injoignable : {}'.format(*v), '{} unreachable: {}'.format(*v)
    if c == 'vcenter.empreinte':
        e = d.get('empreinte') or '?'
        return (f'Le certificat présenté par vCenter a changé ({e}) : relire le certificat.',
                f'The certificate presented by vCenter has changed ({e}): read the certificate again.')
    if c == 'vcenter.adresse':
        return ('Adresse du vCenter invalide : nom DNS ou IP, port facultatif (https:// accepté).',
                'Invalid vCenter address: DNS name or IP, optional port (https:// accepted).')
    if c == 'vcenter.attente':
        return 'Aucun enregistrement en attente.', 'No pending registration.'
    if c == 'vcenter.appliance':
        return 'Adresse de l\'appliance vue par vCenter requise.', 'The appliance address as seen by vCenter is required.'
    if c == 'vcenter.port':
        return 'Port de l\'appliance invalide : nombre de 1 à 65535.', 'Invalid appliance port: number from 1 to 65535.'
    return m, ANGLAIS.get(m, m)


ANGLAIS = {'certificat du vCenter non lu : le relire d\'abord': 'vCenter certificate not read: read it first',
           'l\'empreinte confirmée n\'est pas celle du certificat affiché : relire le certificat':
               'the confirmed fingerprint is not the one of the certificate shown: read the certificate again'}


def _erreur(statut: int, d: dict) -> Erreur:
    fr, en = textes(d)
    return Erreur(statut, d['code'], fr, en, **{k: v for k, v in d.items() if k not in ('code', 'message')})


def _attente() -> dict | None:
    """Enregistrement en attente ; dernière erreur rendue dans les deux langues."""
    a = vcattente.lire()
    if a and a.get('erreur'):
        a['erreur'] = {**a['erreur'], **dict(zip(('message', 'message_en'), textes(a['erreur'])))}
    return a


def _hote(body: dict) -> tuple[str, int]:
    """Adresse du vCenter saisie → (hôte, port) ; https://, chemin et :port acceptés (vcattente.normaliser_hote)."""
    try:
        return vcattente.normaliser_hote(str(body.get('hote', '')))
    except ValueError:
        raise _erreur(400, {'code': 'vcenter.adresse'}) from None


def _http(e: Exception, compte: str = '') -> Erreur:
    """Erreur vCenter → réponse HTTP avec un code stable et une phrase dans la langue de la page."""
    if isinstance(e, HTTPException):
        return e
    d = vcregister.detail_erreur(e, compte)
    statut = {'vcenter.droits': 403, 'vcenter.injoignable': 502, 'vcenter.empreinte': 409}.get(d['code'], 400)
    if isinstance(e, vcregister.ErreurEnregistrement) and str(e) == 'identifiants vCenter refusés':
        d['code'], statut = 'vcenter.identifiants', 401
    return _erreur(statut, d)


@routeur.post('/vcenter/sonder')
def vcenter_sonder(body: dict = Body(...), qui: str = QUI):
    hote, port = _hote(body)
    try:
        emp, pem = tlspin.lire_certificat(hote, port)
    except OSError as e:
        raise _erreur(502, {'code': 'vcenter.injoignable', 'cible': f'{hote}:{port}', 'raison': str(e)}) from None
    return {'hote': hote, 'port': port, 'empreinte': emp, 'certificat': pem,
            'details': vcattente.details_certificat(pem)}


def _connecter(body: dict):
    hote, port = _hote(body)
    try:
        return vcregister.connecter(hote, str(body.get('utilisateur', '')), str(body.get('mot_de_passe', '')),
                                    str(body.get('empreinte', '')), port)
    except Exception as e:  # noqa: BLE001 — identifiants, droits, empreinte refusée, réseau
        raise _http(e, str(body.get('utilisateur', ''))) from None


# enregistrement préparé au déploiement de l'OVA (propriétés kstore-vcenter.vcenter*) : voir vcattente
@routeur.get('/vcenter/attente')
def attente_lire(qui: str = QUI):
    return {'attente': _attente()}


@routeur.post('/vcenter/attente/relire')
def attente_relire(qui: str = QUI):
    try:
        vcattente.relire()
        return {'attente': _attente()}
    except LookupError:
        raise _erreur(404, {'code': 'vcenter.attente'}) from None


@routeur.post('/vcenter/attente/refuser')
def attente_refuser(qui: str = QUI):
    try:
        vcattente.refuser(qui)
        return {'attente': _attente()}
    except LookupError:
        raise _erreur(404, {'code': 'vcenter.attente'}) from None


@routeur.post('/vcenter/attente/confirmer', dependencies=[travail('vcenter')])
def attente_confirmer(body: dict = Body(...), qui: str = QUI):
    reg = config.reglages()
    adresse = str(reg.get('adresse') or '').strip()
    if not adresse:
        raise _erreur(400, {'code': 'vcenter.appliance'})
    a = vcattente.lire()
    try:
        r = vcattente.confirmer(str(body.get('empreinte', '')), adresse, int(reg.get('port') or 443),
                                qui)
    except LookupError:
        raise _erreur(404, {'code': 'vcenter.attente'}) from None
    except Exception as e:  # noqa: BLE001
        raise _http(e, (a or {}).get('utilisateur', '')) from None
    return r


@routeur.post('/vcenter/enregistrer', dependencies=[travail('vcenter')])
def vcenter_enregistrer(body: dict = Body(...), qui: str = QUI):
    adresse = str(body.get('adresse') or config.reglages().get('adresse') or '').strip()
    try:
        port = int(body.get('port') or config.reglages().get('port') or 8443)
        if not 1 <= port <= 65535:
            raise ValueError
    except (TypeError, ValueError):
        raise _erreur(400, {'code': 'vcenter.port'}) from None
    if not adresse:
        raise _erreur(400, {'code': 'vcenter.appliance'})
    hote, port_vc = _hote(body)
    si = _connecter(body)
    try:
        r = vcregister.enregistrer(si, adresse, port, qui, hote, str(body.get('empreinte', '')),
                                   port_vc=port_vc, compte=str(body.get('utilisateur', '')))
    except Exception as e:  # noqa: BLE001
        raise _http(e, str(body.get('utilisateur', ''))) from None
    finally:
        from pyVim.connect import Disconnect
        Disconnect(si)
    reg = config.reglages()
    reg.update({'adresse': adresse, 'port': port})
    config.ecrire_reglages(reg)
    return r


@routeur.post('/vcenter/retirer', dependencies=[travail('vcenter')])
def vcenter_retirer(body: dict = Body(...), qui: str = QUI):
    si = _connecter(body)
    try:
        return vcregister.desenregistrer(si, qui)
    except Exception as e:  # noqa: BLE001
        raise _http(e, str(body.get('utilisateur', ''))) from None
    finally:
        from pyVim.connect import Disconnect
        Disconnect(si)


@routeur.post('/vcenter/etat')
def vcenter_etat(body: dict = Body(...), qui: str = QUI):
    si = _connecter(body)
    try:
        return vcregister.etat(si)
    except Exception as e:  # noqa: BLE001
        raise _http(e, str(body.get('utilisateur', ''))) from None
    finally:
        from pyVim.connect import Disconnect
        Disconnect(si)
