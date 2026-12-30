# SPDX-License-Identifier: AGPL-3.0-or-later
"""Administration de l'appliance sur le socle commun (ksocle.admin) : comptes locaux et double authentification, jetons d'API,
OIDC et Active Directory, sessions, journal d'audit, alertes, syslog, page Sécurité, coupure automatique, assistants.

Une appli FastAPI à part, servie à la racine du même port HTTPS que le plugin : `/kvcp/…` (vSphere Client) n'y passe jamais
(kvcp/app.py). Les tables socle_* sont dans la base du plugin, les secrets dans <état>/secrets. Ce module :
- branche le socle sur le plugin (`Administration`) et sert les pages ;
- garde ou reprend les accès quand une sauvegarde .kbak est restaurée."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from ksocle.admin import Appli, Socle, scelles as scelles_socle
from ksocle.admin.stockage import SCHEMA
from ksocle.appliance.sante import relancee
from ksocle.assistant import Assistant, Etape

from . import __version__, config, listes, store, travaux

log = logging.getLogger('kvcp.administration')
NOM = 'kstore-vcenter'
PREFIXE = NOM.upper() + '_'
VARIABLES = ('COUPURE_PORTS', 'COUPURE_ADRESSES', 'ADMIN_USER', 'ADMIN_PASSWORD_FILE', 'ADMIN_TOTP', 'LANGUE', 'AIDE_BASE', 'AIDE_MASQUER', 'SBOM', 'VEX')
PAGES = ('access', 'setup', 'security', 'alerts', 'logs', 'audit', 'about', 'ports')
STATIQUE = os.path.join(os.path.dirname(__file__), 'static', 'admin')
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
DEPOT = 'https://github.com/komavil/kstore-vcenter'


# ---------------------------------------------------------------------------------------------- appli
def variables() -> None:
    """ksocle.admin lit <APPLI>_X, et un tiret n'est pas permis dans un nom de variable d'une unité systemd ou d'un fichier compose :
    KSTORE_VCENTER_X (appliance) ou KVCP_X (conteneur) est recopiée sous le nom qu'il attend."""
    for k in [k for k in os.environ if k.startswith(PREFIXE)]:
        del os.environ[k]
    if config.APPLIANCE:
        prefixe = 'KSTORE_VCENTER_'
        voulues = [k[len(prefixe):] for k in os.environ if k.startswith(prefixe)]
    else:
        prefixe, voulues = 'KVCP_', VARIABLES
    for k in voulues:
        if prefixe + k in os.environ:
            os.environ[PREFIXE + k] = os.environ[prefixe + k]
    os.environ[PREFIXE + 'DONNEES'] = config.VAR


def appli() -> Appli:
    variables()
    a = Appli.depuis_env(NOM, __version__, base=Path(config.DB))
    a.pages = PAGES + (() if config.APPLIANCE else ('updates',))
    a.depot_maj = '' if config.APPLIANCE else config.KVCP_REPO       # appliance : mise à jour par image, page Système immuable
    if not config.APPLIANCE:
        a.admin_user = os.environ.get('KVCP_ADMIN_USER') or 'admin'
    a.hote = str(config.reglages().get('adresse') or '')
    a.confirmer_acces = True             # identité redemandée pour ouvrir un accès, changer ou lire une sauvegarde
    return a


def demarrage_noyau() -> str:
    with open('/proc/sys/kernel/random/boot_id') as f:
        return f.read().strip()


# problèmes de la page Alertes : gabarits (français, anglais)
TITRES = {'socle': ('{titre} : {message}', '{titre_en}: {message_en}'),
          'sauvegarde': ('Sauvegarde de l\'application en échec : {message}', 'Application backup failed: {message_en}'),
          'attente': ('Enregistrement dans vCenter à confirmer : {hote}', 'vCenter registration to confirm: {hote}')}


def alertes_systeme() -> dict:
    """Alertes du système immuable, gardées par root ; {} hors appliance ou si le moteur ne répond pas."""
    if not listes.MOTEUR.actif():
        return {}
    try:
        return listes.MOTEUR.appeler('alertes') or {}
    except HTTPException:
        return {}


class Administration(Socle):
    """Socle commun branché sur le plugin."""

    def __init__(self):
        from . import vcattente
        neuve = self._machine_redemarree()
        store.conn()                              # tables du plugin créées avant celles du socle
        super().__init__(appli(), TITRES)
        store.brancher(self.audit)
        self.alertes.verifier, self.alertes.rapport_texte = self.problemes, self.rapport
        self.journaux.paquet_supplement = self.paquet
        # jetons d'API : lecture de l'état seulement ; ce qui écrit demande une personne
        ecr = ('POST', 'PUT', 'PATCH', 'DELETE')
        self.humains += [(ecr, '/api/v1/vcenter', False)]
        from . import appbackup
        communes = Assistant.communes(
            'acces', 'oidc', 'sauvegarde', 'alertes', 'syslog', *(('maj',) if config.APPLIANCE else ()),
            routes={'acces': '#/access', 'oidc': '#/access?onglet=oidc', 'sauvegarde': '#/appbackup', 'alertes': '#/alerts',
                    'syslog': '#/logs', 'maj': '#/immuable'},
            verifier={'oidc': lambda: bool(self.acces.methodes()['oidc']),
                      'sauvegarde': lambda: bool(appbackup.reglages()['actif']),
                      'alertes': lambda: bool(self.alertes.cfg().get('actif')),
                      'syslog': lambda: bool(self.journaux.cfg().get('enabled')),
                      'maj': lambda: bool((self.securite.socle() or {}).get('publiee'))})
        self.etapes_assistant([Etape('vcenter', {'fr': 'Enregistrement dans vCenter', 'en': 'vCenter registration'},
                                     route='#/vcenter',
                                     aide={'fr': 'Le plugin apparaît dans le vSphere Client des vCenter où il est enregistré.',
                                           'en': 'The plug-in appears in the vSphere Client of the vCenters where it is registered.'},
                                     verifier=lambda: bool(store.q('SELECT 1 FROM vcenter LIMIT 1'))),
                               *communes])
        self._attente = vcattente
        self._renouveler = neuve
        if self.garde is None:
            self.acces.initialiser()
        else:
            suite = self.garde.apres

            def apres():
                if suite is not None:
                    suite()
                self._renouveler_code()
            self.garde.apres = apres
            if self.garde.etat == 'prete':
                self._renouveler_code()
                self.garde.valider(abandonner=False)

    @staticmethod
    def _machine_redemarree() -> bool:
        """Première ouverture depuis le démarrage de la machine (identifiant tiré par le noyau à chaque démarrage). Une relance du
        service seul garde le code affiché."""
        if not os.environ.get(PREFIXE + 'SCEAU_SOCK'):
            return False
        n = demarrage_noyau()
        try:
            neuf = store.reglage('demarrage') != n
        except (ValueError, TypeError):
            neuf = True                         # valeur abîmée : machine redémarrée, la valeur est réécrite
        if neuf:
            store.regler('demarrage', n)
        return neuf

    def _renouveler_code(self) -> None:
        """Code d'enrôlement changé à chaque démarrage de la machine tant qu'aucun administrateur n'existe : celui du disque de
        données a pu être lu machine éteinte."""
        if self._renouveler and self.acces.besoin_enrolement():
            self.acces.code_enrolement(nouveau=True)
        self._renouveler = False

    # ------------------------------------------------------------------------------------------ branchements
    def problemes(self) -> list[dict]:
        out = []
        for code, a in alertes_systeme().items():
            m, t = str(a.get('message') or '')[:500], str(a.get('titre') or code)
            out.append({'cle': f'socle-{code}-{a.get("ts")}', 'niveau': 'error' if a.get('niveau') == 'danger' else 'warn',
                        'code': 'socle', 'params': {'titre': t, 'titre_en': str(a.get('titre_en') or t), 'message': m,
                                                    'message_en': str(a.get('message_en') or m)[:500]}})
        from . import appbackup
        e = appbackup.etat()
        if e['en_echec']:
            x = e['dernier_echec']
            out.append({'cle': f'sauvegarde-{int(x["t"])}', 'niveau': 'error', 'code': 'sauvegarde',
                        'params': {'message': str(x.get('erreur') or '')[:500],
                                   'message_en': str(x.get('erreur_en') or x.get('erreur') or '')[:500]}})
        a = self._attente.lire()
        if a:
            out.append({'cle': f'attente-{a["hote"]}:{a["port"]}', 'niveau': 'warn', 'code': 'attente',
                        'params': {'hote': a['hote']}})
        return out

    def rapport(self, langue: str) -> tuple[str, str]:
        en, hote = langue == 'en', self.appli.hote or NOM
        pbs = self.alertes.problemes()
        n = {t: store.q(f'SELECT COUNT(*) AS n FROM {t}')[0]['n'] for t in ('vcenter', 'systeme', 'politique')}     # noqa: S608
        lignes = [f'kstore vCenter Plugin {__version__} - {hote}',
                  f'{"Registered vCenters" if en else "vCenter enregistrés"} : {n["vcenter"]}',
                  f'{"kstore systems" if en else "Systèmes kstore"} : {n["systeme"]}',
                  f'{"Snapshot policies" if en else "Politiques de snapshots"} : {n["politique"]}',
                  f'{"Current problems" if en else "Problèmes en cours"} : {len(pbs)}']
        lignes += [f'- {p["titre_en" if en else "titre_fr"]}' for p in pbs[:50]]
        return f'[{NOM} {hote}] {"Report" if en else "Rapport"} {time.strftime("%Y-%m-%d")}', '\n'.join(lignes) + '\n'

    def paquet(self) -> dict[str, str]:
        """Paquet de support : état sans secret ni jeton."""
        def j(v):
            return json.dumps(v, ensure_ascii=False, indent=1)
        return {'plugin.json': j({'version': __version__, 'reglages': config.reglages(),
                                  'vcenters': store.q('SELECT guid, hote, port, version_plugin FROM vcenter'),
                                  'systemes': store.q('SELECT id, nom, adresse, port, version, vu_le, etat FROM systeme')}),
                'operations.json': j(store.q('SELECT type, objet, etat, etape, erreur, cree_le, fin_le FROM operation '
                                             'ORDER BY cree_le DESC LIMIT 200')),
                'alertes.json': j(alertes_systeme())}

    def apres_restauration(self, generation: int) -> str | None:
        """Sauvegarde .kbak remise dans la base en service : sessions fermées, accès scellés. Rend l'erreur si la copie de la
        machine n'a pas pu être écrite (la restauration est alors annulée)."""
        if self.acces.generation() < generation:        # aucune session d'avant la restauration ne redevient valable
            self.stock.poser('session_gen', generation)
        self.acces.fermer_sessions()
        with self.acces._verrou:
            self.acces._setup.clear()
        if self.acces.besoin_enrolement():
            self.acces.code_enrolement()
        else:
            self.acces.effacer_secret('enroll-code')
        self.journaux.syslog.configurer(self.journaux.cfg())
        if self.garde is None:
            return None
        try:
            self.garde.adopter()
            return None
        except Exception as e:  # noqa: BLE001 - rapporté à l'administrateur
            with contextlib.suppress(Exception):
                self.garde.alerter('acces-restauration', 'danger', f'ceux d\'avant la restauration sont gardés ({e}).',
                                   f'those from before the restore are kept ({e}).')
            return str(e)[:300]


# ---------------------------------------------------------------------------------------------- sauvegarde .kbak
def _tables_socle(c: sqlite3.Connection) -> list[tuple[str, str]]:
    return c.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name LIKE 'socle\\_%' ESCAPE '\\'").fetchall()


def porte_des_acces(base: bytes, dossier: str) -> bool:
    """La base d'une sauvegarde porte-t-elle de quoi administrer (administration commune, avec un administrateur local ou une
    connexion centralisée active) ?"""
    p = os.path.join(dossier, 'acces.db')
    with open(p, 'wb') as f:
        f.write(base)
    try:
        with contextlib.closing(sqlite3.connect(f'file:{p}?mode=ro', uri=True)) as c:
            if not {'socle_comptes', 'socle_reglages'} <= {n for n, _ in _tables_socle(c)}:
                return False
            if c.execute("SELECT 1 FROM socle_comptes WHERE role='admin' LIMIT 1").fetchone():
                return True
            for (v,) in c.execute("SELECT valeur FROM socle_reglages WHERE cle IN ('oidc', 'ad')"):
                with contextlib.suppress(ValueError, AttributeError):
                    if json.loads(v).get('actif'):
                        return True
            return False
    except sqlite3.DatabaseError:
        return False
    finally:
        with contextlib.suppress(OSError):
            os.unlink(p)


GARDES = ('socle_comptes', 'socle_jetons', 'socle_reglages')


def relever_acces() -> dict[str, tuple[list[str], list[tuple]]]:
    """Comptes, jetons et réglages d'administration de cette machine, avant que sa base soit remplacée."""
    c = store.conn()
    out = {}
    for t, _ in _tables_socle(c):
        if t in GARDES:
            cur = c.cursor()
            cur.row_factory = None
            cur.execute(f'SELECT * FROM {t}')                      # noqa: S608 - noms constants
            out[t] = ([d[0] for d in cur.description], cur.fetchall())
    return out


def reprendre_acces(gardes: dict | None) -> None:
    """Après le remplacement de la base : tables du socle créées si la sauvegarde ne les a pas ; `gardes` : accès de cette machine,
    remis par-dessus."""
    c = store.conn()
    c.executescript(SCHEMA)
    if gardes:
        c.execute('BEGIN IMMEDIATE')
        try:
            for t, (colonnes, lignes) in gardes.items():
                c.execute(f'DELETE FROM {t}')                      # noqa: S608
                c.executemany(f'INSERT INTO {t}({", ".join(colonnes)}) VALUES({", ".join("?" * len(colonnes))})', lignes)  # noqa: S608
            c.execute('COMMIT')
        except BaseException:
            c.execute('ROLLBACK')
            raise


def generation() -> int:
    """Génération des sessions en cours (0 : aucune administration ouverte)."""
    return _courante.acces.generation() if _courante is not None else 0


def apres_restauration(avant: int) -> str | None:
    return _courante.apres_restauration(avant) if _courante is not None else None


# ---------------------------------------------------------------------------------------------- appli web
def _session(request: Request) -> object:
    i = getattr(request.state, 'identite', None)
    if i is None:
        raise HTTPException(401, 'session requise')
    return i


async def acteur(request: Request) -> str:
    """Dépendance des routes du plugin : utilisateur de la session, noté dans le journal d'audit avec sa méthode et son
    adresse (le rôle a été contrôlé par le socle)."""
    i = _session(request)
    store.CONTEXTE.set({'methode': i.methode, 'adresse': request.client.host if request.client else ''})
    return i.utilisateur


def preuve(request: Request, b: dict) -> None:
    """Geste sensible : preuve d'identité redemandée par le socle (mot de passe, code de double authentification, nouvelle connexion
    OIDC ; jeton d'API refusé)."""
    secret = next((str(b[k]) for k in ('mot_de_passe', 'code', 'reauth') if b.get(k)), '')
    _courante.acces.reauth(_session(request), secret, request.cookies, request.client.host if request.client else '')


def travail(nom: str):
    """Dépendance d'une route : travail annoncé au moteur root pendant l'appel, refusé (503) pendant la mise en service d'une mise à
    jour (kvcp/travaux.py)."""
    def annonce():
        with travaux.en_cours(nom):
            yield
    return Depends(annonce)


def anglais(request: Request) -> bool:
    from ksocle.admin.messages import langue_requete
    return langue_requete(request.headers, 'fr') == 'en'


class Erreur(HTTPException):
    """Refus d'une route du plugin : texte français et anglais, code stable, champs en plus pour l'interface."""

    def __init__(self, statut: int, code: str, fr: str, en: str, **champs):
        super().__init__(statut, fr)
        self.code, self.fr, self.en, self.champs = code, fr, en, champs


def creer(socle: Administration) -> FastAPI:
    import ksocle
    from ksocle.appliance.page import installer as installer_immuable
    from ksocle.cache import installer_cache

    from . import appbackup_api, vcenter_api
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    installer_cache(api, prefixes=('/static/',), pages=('/',))
    api.state.socle = socle

    @api.exception_handler(Erreur)
    async def _erreur(request: Request, e: Erreur):
        return JSONResponse({**e.champs, 'detail': e.en if anglais(request) else e.fr, 'key': e.code}, e.status_code)

    @api.exception_handler(travaux.EnPause)
    async def _pause(request: Request, e: travaux.EnPause):
        return JSONResponse({'detail': e.detail_en if anglais(request) else e.detail, 'key': travaux.CODE}, 503,
                            headers={'Retry-After': '120'})

    @api.exception_handler(HTTPException)
    async def _http(request: Request, e: HTTPException):
        return JSONResponse({'detail': str(e.detail), 'key': 'error'}, e.status_code, headers=e.headers)

    @api.middleware('http')
    async def entetes(request: Request, suite):
        rep = await suite(request)
        rep.headers['X-Frame-Options'] = 'DENY'
        rep.headers['X-Content-Type-Options'] = 'nosniff'
        rep.headers['Referrer-Policy'] = 'no-referrer'
        rep.headers['Strict-Transport-Security'] = 'max-age=31536000'
        rep.headers.setdefault('Content-Security-Policy', CSP)
        if request.url.path.startswith('/api/'):
            rep.headers['Cache-Control'] = 'no-store'
        return rep

    @api.get('/')
    async def page():
        return FileResponse(os.path.join(STATIQUE, 'index.html'), headers={'Cache-Control': 'no-cache'})

    @api.get('/static/{f:path}')
    async def statique(f: str):
        for base in (STATIQUE, str(ksocle.chemin_web())):       # fichiers du plugin, puis fichiers communs de ksocle
            p = os.path.realpath(os.path.join(base, f))
            if p.startswith(os.path.realpath(base) + os.sep) and os.path.isfile(p):
                return FileResponse(p, headers={'Cache-Control': 'no-cache'})
        return PlainTextResponse('introuvable / not found', status_code=404)

    @api.get('/favicon.ico')
    async def favicon():
        return FileResponse(os.path.join(STATIQUE, 'favicon.svg'), media_type='image/svg+xml')

    @api.get('/admin', include_in_schema=False)
    @api.get('/admin/', include_in_schema=False)
    async def ancienne_page():
        from fastapi.responses import RedirectResponse
        return RedirectResponse('/', 302)

    @api.get('/api/v1/about')
    def about():
        v = f'v{__version__}'
        return {**socle.maj.a_propos(), 'url_depot': DEPOT, 'url_releases': f'{DEPOT}/releases',
                'url_licence': f'{DEPOT}/blob/{v}/LICENSE', 'maj': socle.maj.resume(), 'aide': socle.aide}
    api.include_router(vcenter_api.routeur)
    api.include_router(appbackup_api.routeur)
    installer_immuable(api, socle, NOM)          # page Système immuable (absente du conteneur)
    socle.installer(api)
    return api


# ---------------------------------------------------------------------------------------------- service
_courante: Administration | None = None
_app: FastAPI | None = None
_verrou = threading.Lock()
_erreur = ''
_essai = 0.0
REESSAI_S = 10


def courante() -> Administration | None:
    return _courante


def ouvrir() -> FastAPI | None:
    """Application d'administration, créée une fois. None : elle n'a pas pu l'être (journal, `/health`) ; le plugin du vSphere
    Client fonctionne quand même, nouvel essai toutes les 10 s."""
    global _courante, _app, _erreur, _essai
    if _app is not None:
        return _app
    with _verrou:
        if _app is not None or (_erreur and time.monotonic() - _essai < REESSAI_S):
            return _app
        _essai = time.monotonic()
        try:
            variables()
            if str(Path(config.DB)) not in scelles_socle._assainies:       # avant toute ouverture de la base, une fois
                scelles_socle.assainir_au_demarrage(NOM, Path(config.DB))
            s = Administration()
            _app = creer(s)
            _courante, _erreur = s, ''
        except Exception as e:  # noqa: BLE001 - jamais au prix du plugin
            log.exception('administration non ouverte')
            store.brancher(None)
            _erreur = f'{type(e).__name__}: {e}'[:500]
        return _app


def fermer() -> None:
    """Arrêt du service (et entre deux tests)."""
    global _courante, _app, _erreur
    with _verrou:
        if _courante is not None:
            store.brancher(None)
            with contextlib.suppress(Exception):
                _courante.stock.fermer()
        _courante, _app, _erreur = None, None, ''


def etat() -> str:
    """Champ « administration » de /health : ok, attente (accès pas encore vérifiés), coupee, erreur."""
    if _courante is None:
        return 'erreur' if _erreur else 'attente'
    if _courante.coupure.moteur.coupee():
        return 'coupee'
    g = _courante.garde
    return 'attente' if g is not None and g.etat == 'attente' else 'ok'


async def boucles() -> None:
    """Contrôles périodiques du socle : alertes, failles connues, coupure (et mises à jour en conteneur)."""
    while _courante is None:
        await asyncio.sleep(REESSAI_S)
        await asyncio.to_thread(ouvrir)
    s = _courante
    taches = [relancee(s.alertes.boucle), relancee(s.securite.boucle), relancee(s.coupure.boucle)]
    if s.appli.page('updates'):
        taches.append(relancee(s.maj.boucle))
    await asyncio.gather(*taches)


async def refus(scope, receive, send) -> None:
    """Administration non ouverte : 503, sans détail (journal du service)."""
    en = next((v.decode('latin-1') for k, v in scope.get('headers') or () if k == b'accept-language'), '').lower().startswith('en')
    r = JSONResponse({'detail': 'Administration unavailable: see the service log.' if en else
                      'Administration indisponible : voir le journal du service.', 'key': 'administration.erreur'}, 503,
                     headers={'Retry-After': str(REESSAI_S), 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
    await r(scope, receive, send)
