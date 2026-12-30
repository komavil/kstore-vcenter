# SPDX-License-Identifier: AGPL-3.0-or-later
"""vCenter enregistrés et systèmes kstore déclarés, dans la configuration signée (root).

Ils vivent dans la base du service. Une base modifiée hors de l'interface (disque de données monté ailleurs) enverrait le plugin
vers un autre serveur : la version signée porte leur adresse et l'empreinte épinglée de leur certificat, jamais un mot de passe ni
un jeton. Le service transmet chaque changement ; root ne le signe que si la base était, juste avant, celle de la version
signée. Une différence n'est jamais corrigée seule : elle est signalée, une personne garde l'état en service ou remet la version
signée (page Système immuable)."""
from __future__ import annotations

import json
import re

from ksocle.appliance import moteur as m
from ksocle.appliance.formats import FormatJson

GUID = re.compile(r'[0-9A-Fa-f][0-9A-Fa-f-]{7,63}')
SID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
HOTE = re.compile(r'[A-Za-z0-9\[][A-Za-z0-9.:\[\]_-]{0,252}')
EMPREINTE = re.compile(r'[0-9A-F]{2}(:[0-9A-F]{2}){31}')
NOM_LIBRE = re.compile(r'[^\x00-\x1f\x7f]{0,200}')
MAXI = {'vcenters': 64, 'systemes': 256}
CTL = ['/usr/bin/python3', '-P', '-s', '-m', 'kvcp.ctl']
PEM_MAX = 64 << 10


# ============================================================================================== validation
def _port(v, quoi: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 65535:
        raise ValueError(f'{quoi} : port 1 à 65535')
    return v


def _vcenter(x) -> dict:
    if not isinstance(x, dict) or set(x) - {'guid', 'hote', 'port', 'empreinte'}:
        raise ValueError('vcenters : entrée {guid, hote, port, empreinte} attendue')
    g, h, e = str(x.get('guid') or ''), str(x.get('hote') or ''), str(x.get('empreinte') or '').upper()
    if not GUID.fullmatch(g) or not HOTE.fullmatch(h) or not EMPREINTE.fullmatch(e):
        raise ValueError(f'vcenters : entrée invalide ({g[:64]})')
    return {'guid': g, 'hote': h, 'port': _port(x.get('port'), 'vcenters'), 'empreinte': e}


def _systeme(x) -> dict:
    if not isinstance(x, dict) or set(x) - {'id', 'nom', 'adresse', 'port', 'empreinte'}:
        raise ValueError('systemes : entrée {id, nom, adresse, port, empreinte} attendue')
    i, n, a = str(x.get('id') or ''), str(x.get('nom') or ''), str(x.get('adresse') or '')
    e = str(x.get('empreinte') or '').upper()
    adresses, empreintes = [y for y in a.split(',') if y], [y for y in e.split(',') if y]
    if (not SID.fullmatch(i) or not NOM_LIBRE.fullmatch(n) or not 1 <= len(adresses) <= 8 or any(not HOTE.fullmatch(y) for y in adresses)
            or not 1 <= len(empreintes) <= 16 or any(not EMPREINTE.fullmatch(y) for y in empreintes)):
        raise ValueError(f'systemes : entrée invalide ({i[:64]})')
    return {'id': i, 'nom': n, 'adresse': a, 'port': _port(x.get('port'), 'systemes'), 'empreinte': e}


def valider(d: dict) -> dict:
    """{vcenters, systemes} validées et triées ; ValueError à la première entrée refusée ou en double."""
    out = {}
    for nom, une, cle in (('vcenters', _vcenter, 'guid'), ('systemes', _systeme, 'id')):
        v = d.get(nom)
        v = [] if v is None else v
        if not isinstance(v, list) or len(v) > MAXI[nom]:
            raise ValueError(f'{nom} : liste de {MAXI[nom]} entrées au plus attendue')
        r = sorted((une(x) for x in v), key=lambda x: x[cle])
        if len({x[cle] for x in r}) != len(r):
            raise ValueError(f'{nom} : entrée en double')
        out[nom] = r
    return out


def filtrer(d: dict) -> tuple[dict, list[str]]:
    """Listes du service, entrée par entrée : une entrée hors format est écartée et nommée, jamais un blocage du reste."""
    out, ecartees = {}, []
    for nom, une, cle, lieu in (('vcenters', _vcenter, 'guid', 'hote'), ('systemes', _systeme, 'id', 'adresse')):
        gardees: dict[str, dict] = {}
        for x in d.get(nom) if isinstance(d.get(nom), list) else []:
            quoi = str(x.get(lieu) if isinstance(x, dict) else x)[:80]
            try:
                x = une(x)
                if x[cle] in gardees:
                    raise ValueError('en double')
                if len(gardees) >= MAXI[nom]:
                    raise ValueError(f'au-delà de {MAXI[nom]}')
                gardees[x[cle]] = x
            except ValueError as e:
                ecartees.append(f'{quoi} : {e}')
        out[nom] = [gardees[k] for k in sorted(gardees)]
    return out, ecartees


def listes(d: dict | None) -> dict:
    return {k: (d or {}).get(k) or [] for k in MAXI}


# ============================================================================================== base du service, lue et écrite sous son compte
def _ctl(cmd: str, entree: dict | None = None, delai: float = 25, reseau: bool = False) -> dict:
    p = m.en_compte([*CTL, cmd], delai, json.dumps(entree) if entree is not None else None, env=m.env_ctl(), reseau=reseau)
    if p.returncode:
        raise RuntimeError((p.stderr or '').strip()[-300:] or f'{cmd} : code {p.returncode}')
    try:
        r = json.loads((p.stdout or '').strip().split('\n')[-1])
    except ValueError:
        r = None
    if not isinstance(r, dict):
        raise RuntimeError(f'{cmd} : réponse illisible')
    return r


class FormatPlugin(FormatJson):
    """Identité, syslog, langue (communs), vCenter et systèmes kstore. Un retour à une ancienne version ne rend jamais un vCenter ni un
    système retiré depuis (`REVENIR` du format commun)."""

    def valider(self, d) -> dict:
        return {**super().valider(d), **valider(d if isinstance(d, dict) else {})}

    def reels(self, signee: dict | None) -> dict:
        return self.valider({**super().reels(signee), **filtrer(_ctl('listes'))[0]})

    def appliquer(self, d: dict) -> dict:
        """Réglages communs, puis la base si elle diffère : entrée en trop retirée, modifiée remise. Entrée absente : jamais recréée, son
        jeton n'est pas dans la version signée."""
        rep, manque = {}, []
        if filtrer(_ctl('listes'))[0] != listes(d):
            r = _ctl('listes-remettre', listes(d))
            rep['listes'], manque = r.get('ecarts') or [], r.get('manquants') or []
        rep.update(super().appliquer(d))
        if manque:
            raise RuntimeError('absents de la base, à déclarer de nouveau ou à retirer de la configuration (« Garder ») : ' + ', '.join(map(str, manque))[:300])
        return rep


# ============================================================================================== actions du moteur root
def _comparer(ici: dict) -> tuple[object, bool]:
    from ksocle.appliance import cycle
    s = cycle.signee()
    return s, s.config is not None and listes(s.config) == ici


def _signer(d: dict, motif: str, auteur: str) -> dict:
    from ksocle.appliance import cycle
    d = m.FORMAT.valider(d)
    r = cycle._enregistrer(d, motif, auteur)
    m.ecrire_json(m.SYSTEME, d)
    return r


def _ecartees(l: list[str]) -> None:
    if l:
        m.alerte('socle-config-invalide', 'warning', 'entrées écartées de la configuration signée : ' + ' ; '.join(l)[:1500],
                 'entries left out of the signed configuration: ' + '; '.join(l)[:1500])


def enregistrer(a: dict) -> dict:
    """Changement fait dans l'interface. `avant` : listes que le service avait lues, conformes à la version signée ; sinon la base a
    bougé hors de l'interface, et signer validerait cette différence."""
    avant, _ = filtrer(a.get('avant') if isinstance(a.get('avant'), dict) else {})
    apres, ecartees = filtrer(a.get('listes') if isinstance(a.get('listes'), dict) else {})
    s, conforme = _comparer(avant)
    if s.config is None:
        raise m.Refus('aucune configuration signée valable : vCenter et systèmes non enregistrés')
    if not conforme:
        raise m.Refus('vCenter ou systèmes différents de la configuration signée : choisir d\'abord de les garder ou de remettre la version signée')
    _ecartees(ecartees)
    if apres == avant:
        return {'n': s.n, 'inchange': True}
    r = _signer({**s.config, **apres}, str(a.get('motif') or 'vCenter ou systèmes changés')[:200], m._auteur(a.get('auteur')))
    return {'n': r.get('n')}


def _openssl(cmd: list[str], entree: str) -> str:
    p = m._run(['openssl', *cmd], 20, entree)
    if p.returncode or not p.stdout:
        raise m.Refus('certificat ou clé illisible')
    return p.stdout


def certificat_reprendre(a: dict) -> dict:
    """Certificat et clé d'une sauvegarde de cette appliance : vCenter épingle son empreinte, un autre certificat couperait le plugin.
    Contrôlés ici, écrits par root ; le service les lit à sa relance."""
    crt, cle = a.get('certificat'), a.get('cle')
    if not all(isinstance(x, str) and 0 < len(x) <= PEM_MAX for x in (crt, cle)):
        raise ValueError('certificat et clé PEM attendus')
    if _openssl(['x509', '-pubkey', '-noout'], crt) != _openssl(['pkey', '-pubout'], cle):
        raise m.Refus('la clé ne correspond pas au certificat')
    c, k = f'{m.TLS}/cert.pem', f'{m.TLS}/key.pem'
    change = m.ecrire_sur(k, cle, 0o640, m.GID)
    change |= m.ecrire_sur(c, crt, 0o644, m.GID)
    if change:
        m.journal('certificat HTTPS repris d\'une sauvegarde')
    return {'change': change}


def op(action: str, a: dict, confirmer):
    if action == 'listes_comparer':
        s, conforme = _comparer(filtrer(a.get('listes') if isinstance(a.get('listes'), dict) else {})[0])
        return {'etat': s.etat, 'n': s.n, 'conforme': conforme}
    if action == 'listes_enregistrer':
        return enregistrer(a)
    if action == 'certificat_reprendre':
        return certificat_reprendre(a)
    return None


# ============================================================================================== déploiement
def enregistrement_initial(p: dict, adresse: str | None) -> None:
    """Propriétés vcenter* : enregistrement du plugin, une fois. Empreinte absente ou différente, vCenter injoignable : gardé en attente
    de confirmation dans l'interface. Le mot de passe passe par l'entrée standard, jamais en argument."""
    g = lambda k: str(p.get(f'{m.NOM}.{k}') or '').strip()       # noqa: E731
    if not g('vcenter'):
        return
    if not g('vcenter_user') or not g('vcenter_password'):
        raise ValueError('enregistrement dans vCenter : compte et mot de passe requis')
    if not adresse:
        raise RuntimeError('enregistrement dans vCenter : adresse de l\'appliance inconnue, à faire dans l\'interface')
    from ksocle.appliance import cycle
    r = _ctl('vcenter-initial', {'vcenter': g('vcenter'), 'utilisateur': g('vcenter_user'), 'mot_de_passe': g('vcenter_password'),
                                 'empreinte': g('vcenter_thumbprint'), 'adresse': adresse}, 120, reseau=True)
    m.journal(f'enregistrement dans vCenter : {r.get("etat")}')
    apres, ecartees = filtrer(r)
    _ecartees(ecartees)
    s = cycle.signee()
    if s.config is not None and listes(s.config) != apres:
        _signer({**s.config, **apres}, 'plugin enregistré dans vCenter au déploiement', m.NOM)
