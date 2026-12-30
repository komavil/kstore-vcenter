# SPDX-License-Identifier: AGPL-3.0-or-later
"""Session administrateur kstore ouverte par le plugin au nom d'un utilisateur du vSphere Client (1.3.1).

Les actions de nœud et de cluster de kstore (mode maintenance, mise à jour d'un nœud, « Mettre à jour le cluster »)
sont refusées au jeton d'API « vsphere » du plugin : kstore les réserve à une session administrateur, avec une
ré-authentification (code TOTP frais, ou mot de passe pour un compte sans double authentification ou Active
Directory) pour celles qui redémarrent ou réécrivent un nœud (revue de sécurité kastel 0.6.0, N2-1). Le plugin ne les
contourne pas : l'utilisateur se connecte à kstore avec son propre compte (comme sur la page de connexion de kstore),
puis confirme chaque action comme dans kstore.

- Connexion : POST /api/login/local {username, password, totp} sur une adresse du système (TLS épinglé), puis
  GET /api/me (nom, rôle, jeton CSRF, type de ré-authentification) ; rôle administrateur exigé.
- La session (cookie kstore_session signé par kstore, jeton CSRF) est gardée **en mémoire seulement**, par
  utilisateur vSphere, vCenter et système (le même nom sur un autre vCenter est une autre personne), 25 min sans usage
  au plus (kstore la ferme à 30 min) ; jamais écrite sur disque, perdue au redémarrage du service. Le mot de passe et le code ne sont gardés nulle part.
- Déconnexion : POST /api/logout puis oubli.
"""
from __future__ import annotations

import http.cookies
import threading
import time

from . import store, systemes
from .kstore import ErreurKstore, Kstore

INACTIVITE = 25 * 60
COOKIE = 'kstore_session'

_sessions: dict[tuple[str, str, str], dict] = {}
_verrou = threading.Lock()


class ErreurSessionKstore(Exception):
    def __init__(self, statut: int, detail: str, code: str = ''):
        super().__init__(detail)
        self.statut, self.detail, self.code = statut, detail, code


def _cle(utilisateur: str, guid: str, sid: str) -> tuple[str, str, str]:
    if not guid:
        raise ValueError('GUID du vCenter attendu')
    return (utilisateur.lower(), guid.lower(), sid)


def _client(sid: str, adresse: str, timeout: float = 30) -> Kstore:
    r = systemes.lire(sid)
    if adresse not in r['adresse'].split(','):
        raise ErreurSessionKstore(400, f'adresse inconnue pour ce système : {adresse}')
    return Kstore(adresse, r['port'], r['empreinte'], None, timeout=timeout)


def cookie_de(entetes: dict) -> str | None:
    """Valeur du cookie de session dans les en-têtes d'une réponse kstore."""
    for k, v in entetes.items():
        if k.lower() == 'set-cookie':
            c = http.cookies.SimpleCookie()
            try:
                c.load(v)
            except http.cookies.CookieError:
                continue
            if COOKIE in c and c[COOKIE].value:
                return c[COOKIE].value
    return None


def adresse_de_connexion(sid: str, preferee: str | None = None) -> str:
    """Adresse où ouvrir la session : celle demandée, sinon le nœud actif (client du jeton), sinon la première."""
    r = systemes.lire(sid)
    adr = r['adresse'].split(',')
    if preferee in adr:
        return preferee
    try:
        return systemes.client(sid).adresse
    except Exception:  # noqa: BLE001
        return adr[0]


def ouvrir(utilisateur: str, guid: str, sid: str, compte: str, mot_de_passe: str, code: str = '',
           adresse: str | None = None) -> dict:
    if not compte or not mot_de_passe:
        raise ErreurSessionKstore(400, 'compte et mot de passe kstore attendus', 'kstore.session.identifiants')
    a = adresse_de_connexion(sid, adresse)
    k = _client(sid, a)
    st, j, h = k.requete('POST', '/api/login/local', {'username': compte, 'password': mot_de_passe,
                                                      'totp': code or ''})
    if st == 401 and isinstance(j, dict) and j.get('key') == 'auth.totp_requis':
        raise ErreurSessionKstore(401, 'code TOTP du compte kstore attendu', 'kstore.session.totp_requis')
    if st >= 400:
        store.audit(utilisateur, 'kstore.session', f'{compte}@{a}', 'echec', {'statut': st})
        raise ErreurSessionKstore(401 if st in (401, 403) else 502,
                                  f'connexion à kstore ({a}) refusée ({st})', 'kstore.session.refus')
    ck = cookie_de(h)
    if not ck:
        raise ErreurSessionKstore(502, f'kstore ({a}) n\'a pas ouvert de session', 'kstore.session.refus')
    st, me, h2 = k.requete('GET', '/api/me', entetes={'Cookie': f'{COOKIE}={ck}'})
    if st >= 400 or not isinstance(me, dict):
        raise ErreurSessionKstore(502, f'kstore ({a}) : session illisible ({st})', 'kstore.session.refus')
    if me.get('role') != 'admin':
        _fermer_distant(k, ck, me.get('csrf') or '')
        raise ErreurSessionKstore(403, f'le compte kstore « {compte} » n\'est pas administrateur',
                                  'kstore.session.droits')
    s = {'adresse': a, 'cookie': cookie_de(h2) or ck, 'csrf': me.get('csrf') or '', 'compte': me.get('name') or compte,
         'totp': bool(me.get('totp', True)), 'methode': me.get('method_label') or me.get('method') or '',
         'ouverte': time.time(), 'vu': time.time()}
    with _verrou:
        _sessions[_cle(utilisateur, guid, sid)] = s
    store.audit(utilisateur, 'kstore.session', f'{s["compte"]}@{a}', 'ok')
    return publique(s)


def publique(s: dict | None) -> dict:
    """Vue rendue à l'interface (jamais le cookie ni le jeton CSRF)."""
    if not s:
        return {'ouverte': False}
    return {'ouverte': True, 'compte': s['compte'], 'adresse': s['adresse'], 'totp': s['totp'],
            'methode': s['methode'], 'depuis': s['ouverte']}


def lire(utilisateur: str, guid: str, sid: str) -> dict | None:
    with _verrou:
        s = _sessions.get(_cle(utilisateur, guid, sid))
        if s and time.time() - s['vu'] > INACTIVITE:
            _sessions.pop(_cle(utilisateur, guid, sid), None)
            s = None
    return s


def etat(utilisateur: str, guid: str, sid: str) -> dict:
    return publique(lire(utilisateur, guid, sid))


def requete(utilisateur: str, guid: str, sid: str, methode: str, chemin: str, corps=None, timeout: float = 120) -> dict:
    """Requête de l'utilisateur sur kstore avec sa session (cookie + jeton CSRF). 401 de kstore : session oubliée
    (expirée côté kstore), sauf refus de ré-authentification (code faux) qui la laisse ouverte."""
    s = lire(utilisateur, guid, sid)
    if not s:
        raise ErreurSessionKstore(401, 'connexion à kstore requise', 'kstore.session.absente')
    k = _client(sid, s['adresse'], timeout)
    h = {'Cookie': f'{COOKIE}={s["cookie"]}'}
    if methode not in ('GET', 'HEAD'):
        h['X-CSRF-Token'] = s['csrf']
    try:
        st, j, rh = k._requete(s['adresse'], methode, chemin, corps, h)
    except OSError as e:
        raise ErreurSessionKstore(502, f'kstore ({s["adresse"]}) injoignable : {e}', 'kstore.session.injoignable') from None
    nouveau = cookie_de(rh)
    with _verrou:
        s['vu'] = time.time()
        if nouveau:
            s['cookie'] = nouveau
    if st >= 400:
        d = j.get('detail') if isinstance(j, dict) else j
        cle = j.get('key') if isinstance(j, dict) else None
        if st == 401 and cle != 'auth.reauth' and not (isinstance(d, str) and 'ré-authentification' in d):
            fermer(utilisateur, guid, sid, distant=False)
            raise ErreurSessionKstore(401, 'session kstore expirée : se reconnecter', 'kstore.session.expiree')
        if st == 401 or (st == 403 and cle == 'auth.jeton_refuse'):
            raise ErreurSessionKstore(401, 'confirmation refusée par kstore (code ou mot de passe)',
                                      'kstore.session.reauth')
        if isinstance(d, list):
            d = '; '.join(str(x.get('msg', x)) if isinstance(x, dict) else str(x) for x in d)
        raise ErreurKstore(st, str(d or cle or 'erreur'))
    return j


def _fermer_distant(k: Kstore, cookie: str, csrf: str) -> None:
    try:
        k._requete(k.adresse, 'POST', '/api/logout', {}, {'Cookie': f'{COOKIE}={cookie}', 'X-CSRF-Token': csrf})
    except OSError:
        pass


def fermer(utilisateur: str, guid: str, sid: str, distant: bool = True) -> None:
    with _verrou:
        s = _sessions.pop(_cle(utilisateur, guid, sid), None)
    if s and distant:
        try:
            _fermer_distant(_client(sid, s['adresse'], 10), s['cookie'], s['csrf'])
        except Exception:  # noqa: BLE001 — session de toute façon oubliée ici
            pass
        store.audit(utilisateur, 'kstore.session.fin', f'{s["compte"]}@{s["adresse"]}', 'ok')


def oublier_systeme(sid: str) -> None:
    with _verrou:
        for k in [k for k in _sessions if k[2] == sid]:
            _sessions.pop(k, None)
