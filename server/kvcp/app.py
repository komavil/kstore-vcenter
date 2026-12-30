"""Serveur du plugin (HTTPS) : manifeste plugin.json, interface (iframe du vSphere Client), API du plugin.

Deux applications sur le même port, jamais mêlées : `/kvcp/…` et `/health` (celle-ci, appelée par le vSphere Client et par la BMC
d'un serveur en installation) et tout le reste (page d'administration de l'appliance, kvcp/administration.py, avec les comptes, la
barrière et la coupure du socle commun). Une administration coupée ou en erreur n'arrête pas le plugin."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import os
import re
import sqlite3
import time
import types

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse as JSONResponseNeutre
from pyVmomi import vim, vmodl
from starlette.requests import ClientDisconnect

from . import (__version__, version_ksocle, administration, appbackup, config, deploy, dynamique, esxcli,
               ha, kstore, kstore_session, listes, manifest, operations, ova, planif, bmc, physique, provision, qr, reseau,
               store, systemes, textes, tlspin, travaux, vcops, vcsession)
from ksocle.admin.messages import langue_requete  # noqa: E402
from ksocle.appliance import sante  # noqa: E402
from ksocle.cache import installer_cache  # noqa: E402



@contextlib.asynccontextmanager
async def _vie(_: FastAPI):
    await asyncio.to_thread(_demarrage)
    taches = asyncio.create_task(administration.boucles())
    app.state.taches = [taches]
    app.state.fils = [f for f in (planif._fil, appbackup._fil, *listes.fils()) if f is not None]
    try:
        yield
    finally:
        app.state.taches, app.state.fils = [], []
        taches.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await taches


# champs écrits en français par le service (refus, étapes et journal des opérations, contrôles)
CHAMPS_TEXTE = frozenset({'detail', 'erreur', 'etape', 'm', 'raison', 'raison_maj'})


class JSONResponse(JSONResponseNeutre):
    """Réponse de l'API du plugin : textes du service dans la langue du vSphere Client (kvcp/textes.py)."""

    def render(self, content) -> bytes:
        return super().render(textes.reponse(content, CHAMPS_TEXTE))


plugin = FastAPI(lifespan=_vie, title='kstore vCenter Plugin', version=__version__, docs_url=None, redoc_url=None, openapi_url=None,
                 default_response_class=JSONResponse)
STATIC = os.path.join(os.path.dirname(__file__), 'static')
UI = os.path.join(STATIC, 'ui')
BASE = '/kvcp'

PRIV_SYSTEMES = 'KstoreVcenter.Systemes'
PRIV_PROVISION = 'KstoreVcenter.Provisionner'
PRIV_DEPLOYER = 'KstoreVcenter.Deployer'


# Cache-Control: no-cache sur l'interface : après une mise à jour par image, le navigateur revalide chaque fichier
installer_cache(plugin, prefixes=(BASE + '/ui/',), pages=(BASE + '/ui/index.html',))


def _demarrage():
    travaux.demarrer(config.VAR)     # restes d'un arrêt brutal effacés : ils retiendraient les mises à jour
    administration.ouvrir()          # accès comparés à leur copie scellée avant toute connexion
    listes.demarrer()                # appliance : vCenter et systèmes comparés à la configuration signée, puis rappels
    ova.nettoyer()
    operations.reprise_au_demarrage()
    planif.demarrer()
    appbackup.demarrer()


@plugin.middleware('http')
async def entetes(request: Request, call_next):
    textes.LANGUE.set(langue_requete(request.headers, 'fr'))
    resp = await call_next(request)
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    resp.headers['Strict-Transport-Security'] = 'max-age=31536000'
    if request.url.path.startswith(BASE + '/api'):
        resp.headers['Cache-Control'] = 'no-store'
    return resp


# ----------------------------------------------------------------------------------------------- erreurs
@plugin.exception_handler(HTTPException)
async def _refus(_, e):
    return JSONResponse({'detail': e.detail}, e.status_code, headers=e.headers)


@plugin.exception_handler(travaux.EnPause)
async def _e0(_, e):
    """Mise en service d'une mise à jour : refus avec son code, que l'interface dit dans la langue du vSphere Client."""
    return JSONResponse({'detail': e.detail, 'detail_en': e.detail_en, 'code': travaux.CODE}, 503, headers={'Retry-After': '120'})


@plugin.exception_handler(vcsession.ErreurSession)
async def _e1(_, e):
    return JSONResponse({'detail': e.detail}, e.statut)


@plugin.exception_handler(systemes.ErreurSysteme)
async def _e2(_, e):
    return JSONResponse({'detail': e.detail, **e.donnees}, e.statut)


@plugin.exception_handler(provision.Refus)
async def _e3(_, e):
    return JSONResponse({'detail': e.detail, **e.donnees}, e.statut)


@plugin.exception_handler(kstore.ErreurKstore)
async def _e4(_, e):
    return JSONResponse({'detail': f'kstore : {e.detail}'}, 502 if e.statut >= 500 else e.statut)


@plugin.exception_handler(vcops.ErreurVc)
async def _e5(_, e):
    return JSONResponse({'detail': str(e)}, 400)


@plugin.exception_handler(vmodl.MethodFault)
async def _e6(_, e):
    statut = 403 if isinstance(e, vim.fault.NoPermission) else 400
    return JSONResponse({'detail': f'vCenter : {e.msg or type(e).__name__}'}, statut)


@plugin.exception_handler(ha.ErreurHa)
async def _e13(_, e):
    return JSONResponse({'detail': e.detail, **e.donnees}, e.statut)


@plugin.exception_handler(kstore_session.ErreurSessionKstore)
async def _e14(_, e):
    return JSONResponse({'detail': e.detail, 'code': e.code}, e.statut)


@plugin.exception_handler(deploy.ErreurDeploiement)
async def _e7(_, e):
    return JSONResponse({'detail': str(e)}, 400)


@plugin.exception_handler(ova.ErreurOva)
async def _e8(_, e):
    return JSONResponse({'detail': str(e)}, e.statut)


@plugin.exception_handler(planif.ErreurPolitique)
async def _e9(_, e):
    return JSONResponse({'detail': e.detail}, 400)


@plugin.exception_handler(esxcli.ErreurEsxcli)
async def _e10(_, e):
    return JSONResponse({'detail': str(e)}, 400)


@plugin.exception_handler(bmc.ErreurBmc)
async def _e11(_, e):
    return JSONResponse({'detail': e.detail, 'message_id': e.message_id}, e.statut if 400 <= e.statut < 600 else 400)


@plugin.exception_handler(physique.ErreurPhysique)
async def _e12(_, e):
    return JSONResponse({'detail': str(e)}, 400)


@plugin.get(BASE + '/media/{jeton}.iso')
def media_iso(jeton: str):
    """ISO kstore d'un serveur physique en cours d'installation, lue par sa BMC (média virtuel). Pas de session
    vSphere (la BMC n'en a pas) : jeton aléatoire de 256 bits, propre à l'opération, révoqué à la fin ; requêtes Range
    servies par FileResponse."""
    if not re.fullmatch(r'[A-Za-z0-9_-]{40,64}', jeton):
        raise HTTPException(404)
    p = physique.media(jeton)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, media_type='application/x-iso9660-image', filename='kstore.iso')


# ----------------------------------------------------------------------------------------------- manifeste, UI
@plugin.get(BASE + '/plugin.json')
def plugin_json():
    return JSONResponse(manifest.manifeste(), headers={'Cache-Control': 'no-cache'})


# Le vSphere Client charge l'interface par le proxy de vCenter : la page a l'origine du vCenter, quel que soit le nom ou l'adresse
# saisi dans le navigateur ; 'self' couvre donc le cadre, l'API du plugin et la bibliothèque /api/ui/htmlClientSdk.js. Seul script
# en ligne de l'interface construite : l'attribut onload de sa feuille de style, permis par son empreinte.
STYLE_ONLOAD = "this.media='all'"
# Faux : le navigateur signale les écarts dans sa console et ne bloque rien. À passer à True après un essai sans aucune violation
# dans un vrai vSphere Client (docs/securite/1.3.1-administration-commune.md, « À essayer sur VM »).
CSP_BLOQUANTE = False
CSP_UI = ("default-src 'self'; script-src 'self' 'unsafe-hashes' 'sha256-"
          + base64.b64encode(hashlib.sha256(STYLE_ONLOAD.encode()).digest()).decode()
          + "'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'self'")


def csp_ui() -> str:
    """CSP de l'interface (bloquante selon CSP_BLOQUANTE) : cadre du vCenter qui la sert ou d'un vCenter enregistré, aucun autre."""
    try:
        vcs = store.q('SELECT hote, port FROM vcenter ORDER BY hote, port')
    except sqlite3.Error:
        vcs = []                                    # base illisible : 'self' suffit à l'affichage par le proxy de vCenter
    return ' '.join([CSP_UI] + [f'https://{v["hote"]}:{int(v["port"])}' for v in vcs
                                if re.fullmatch(r'[A-Za-z0-9.-]{1,253}', v['hote'] or '')])


@plugin.get(BASE + '/ui/{chemin:path}')
def ui(chemin: str):
    p = os.path.realpath(os.path.join(UI, chemin or 'index.html'))
    if not p.startswith(os.path.realpath(UI) + os.sep) or not os.path.isfile(p):
        p = os.path.join(UI, 'index.html')
    if not os.path.isfile(p):
        raise HTTPException(404, 'interface non construite')
    # no-cache partout (revalidation par ETag) : les fichiers de l'interface ne changent pas de nom d'une version à
    # l'autre (outputHashing none) ; après une mise à jour par image, l'ancien JS ne doit pas rester une heure
    h = {'Cache-Control': 'no-cache', 'Content-Security-Policy' + ('' if CSP_BLOQUANTE else '-Report-Only'): csp_ui()}
    return FileResponse(p, headers=h)


@plugin.get(BASE + '/assets/{nom}')
def assets(nom: str):
    p = os.path.join(STATIC, 'assets', os.path.basename(nom))
    if not os.path.isfile(p):
        raise HTTPException(404)
    return FileResponse(p)


@plugin.get('/health')
def route_sante():
    """Base lisible et tâches de fond vivantes, sinon 503. Appliance : 503 aussi tant que l'administration n'est pas ouverte et ses accès
    pas comparés à leur copie scellée (une mise à jour dans cet état est annulée) ; le plugin, lui, répond quand même."""
    if config.APPLIANCE:
        administration.ouvrir()
    adm, socle = administration.etat(), administration.courante()
    if config.APPLIANCE and adm in ('attente', 'erreur'):
        return JSONResponseNeutre({'version': __version__, 'administration': adm}, status_code=503, headers={'Retry-After': '10'})
    lectures = [lambda: store.q('SELECT 1 FROM reglage LIMIT 1')] + ([lambda: socle.stock.reglage('oidc')] if socle else [])
    return sante.reponse({'version': __version__, 'ksocle': version_ksocle(), 'administration': adm}, lectures, app.state.taches,
                         app.state.fils, socle.garde if socle else None)


# ----------------------------------------------------------------------------------------------- contexte vSphere
class Ctx:
    def __init__(self, si, utilisateur: str, guid: str, jeton: str = ''):
        self.si, self.utilisateur, self.guid, self.jeton = si, utilisateur, guid, jeton

    @property
    def racine(self):
        return self.si.content.rootFolder

    def objet(self, urn: str):
        t, moid, g = vcops.analyser_urn(urn)
        if g.lower() != self.guid.lower():
            raise HTTPException(400, 'objet d\'un autre vCenter que celui de la session')
        return vcops.objet(self.si, urn)

    def exiger(self, entite, privs):
        vcsession.exiger(self.si, entite, privs)


def ctx(x_kvcp_session: str = Header(default=''), x_kvcp_vc: str = Header(default='')) -> Ctx:
    if not re.fullmatch(r'[0-9A-Fa-f-]{36}', x_kvcp_vc or ''):
        raise HTTPException(400, 'GUID du vCenter absent')
    si, nom = vcsession.session(x_kvcp_session, x_kvcp_vc)
    return Ctx(si, nom, x_kvcp_vc, x_kvcp_session)


def travail(nom: str):
    """Dépendance d'une route qui écrit sur vCenter ou kstore sans passer par une opération : annoncée au moteur root pendant
    l'appel, refusée pendant la mise en service d'une mise à jour (kvcp/travaux.py). Session contrôlée d'abord."""
    def annonce(_: Ctx = Depends(ctx)):
        with travaux.en_cours(nom):
            yield
    return Depends(annonce)


@plugin.get(BASE + '/api/contexte')
def contexte(c: Ctx = Depends(ctx)):
    privs = vcsession.privileges(c.si, c.racine, [PRIV_SYSTEMES, PRIV_PROVISION, PRIV_DEPLOYER])
    return {'utilisateur': c.utilisateur, 'vcenter': c.guid, 'version': __version__, 'ksocle': version_ksocle(), 'privileges': privs,
            'vcenter_version': c.si.content.about.version}


# ----------------------------------------------------------------------------------------------- systèmes kstore
@plugin.get(BASE + '/api/systemes')
def systemes_liste(rafraichir: int = 0, c: Ctx = Depends(ctx)):
    if rafraichir:
        return [systemes.rafraichir(s['id'], c.utilisateur) for s in systemes.lister()]
    return systemes.lister()


@plugin.post(BASE + '/api/systemes/sonder')
def systemes_sonder(body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    return systemes.sonder(str(body.get('adresse', '')), int(body.get('port') or 443))


@plugin.post(BASE + '/api/systemes')
def systemes_ajout(body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    return systemes.ajouter(str(body.get('adresse', '')), int(body.get('port') or 443), str(body.get('jeton', '')),
                            str(body.get('empreinte', '')), c.utilisateur)


@plugin.post(BASE + '/api/systemes/{sid}/rafraichir')
def systemes_rafraichir(sid: str, c: Ctx = Depends(ctx)):
    return systemes.rafraichir(sid, c.utilisateur)


@plugin.put(BASE + '/api/systemes/{sid}/jeton')
def systemes_jeton(sid: str, body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    return systemes.changer_jeton(sid, str(body.get('jeton', '')), c.utilisateur)


@plugin.delete(BASE + '/api/systemes/{sid}')
def systemes_retrait(sid: str, c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    systemes.retirer(sid, c.utilisateur)
    kstore_session.oublier_systeme(sid)
    dynamique.oublier(sid)
    return {'ok': True}


@plugin.get(BASE + '/api/systemes/{sid}/datastores')
def systemes_datastores(sid: str, c: Ctx = Depends(ctx)):
    return systemes.client(sid, c.utilisateur).datastores()


# ----------------------------------------------------------------------------------------------- vues contextuelles
def _datastores_de(o) -> list:
    if isinstance(o, vim.Datastore):
        return [o]
    if isinstance(o, (vim.ComputeResource, vim.HostSystem)):
        vus = {}
        for h in vcops.hotes_de(o):
            for d in h.datastore:
                vus[d._moId] = d
        return list(vus.values())
    if isinstance(o, vim.Datacenter):
        return list(o.datastore)
    raise HTTPException(400, 'objet non pris en charge')


@plugin.get(BASE + '/api/vue')
def vue(objet: str, c: Ctx = Depends(ctx)):
    o = c.objet(objet)
    ds = provision.correspondance(c.si, c.guid, _datastores_de(o), c.utilisateur)
    out = {'objet': {'id': objet, 'nom': o.name, 'type': o._wsdlName}, 'datastores': ds,
           'systemes': systemes.lister()}
    if isinstance(o, (vim.ComputeResource, vim.HostSystem)):
        out['hotes'] = [vcops.infos_hote(h, c.guid) for h in vcops.hotes_de(o)]
    if isinstance(o, vim.Datastore):
        d = ds[0]
        out['vms'] = vcops.vms_sur(o)
        out['vms_allumees'] = provision.vms_allumees(o)
        if d['kstore']:
            k = systemes.client(d['kstore']['systeme'], c.utilisateur)
            out['snapshots'] = k.snapshots(d['kstore']['nom'])
        cl = {vcops.cluster_de(m.key) for m in o.host} - {None}
        out['clusters'] = [{'id': vcops.urn(x, c.guid), 'nom': x.name} for x in cl]
    return out


@plugin.get(BASE + '/api/datastores')
def datastores_tous(c: Ctx = Depends(ctx)):
    v = c.si.content.viewManager.CreateContainerView(c.racine, [vim.Datastore], True)
    try:
        liste = list(v.view)
    finally:
        v.Destroy()
    return [d for d in provision.correspondance(c.si, c.guid, liste, c.utilisateur) if d['kstore']]


# ----------------------------------------------------------------------------------------------- provisionnement
def _lancer(type_, objet, c: Ctx, fn):
    return {'operation': operations.lancer(type_, objet, c.utilisateur, c.guid, fn)}


@plugin.post(BASE + '/api/datastores')
def datastore_creer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    cible = c.objet(str(body.get('cible', '')))
    c.exiger(cible, [PRIV_PROVISION, 'Host.Config.Storage'])
    sid = str(body.get('systeme', ''))
    systemes.lire(sid)
    nom = str(body.get('nom', ''))
    return _lancer('datastore.creer', nom, c, lambda op: provision.creer(
        op, c.si, cible, sid, nom, str(body.get('protocole', '')), int(body.get('taille_gio') or 0),
        str(body.get('support', '')), bool(body.get('fin', True)), body.get('serveur') or None, c.utilisateur))


@plugin.post(BASE + '/api/datastores/agrandir')
def datastore_agrandir(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds = c.objet(str(body.get('datastore', '')))
    c.exiger(ds, [PRIV_PROVISION, 'Datastore.Config'])
    t = int(body.get('taille_gio') or 0)
    return _lancer('datastore.agrandir', ds.name, c, lambda op: provision.agrandir(op, c.si, c.guid, ds, t,
                                                                                    c.utilisateur))


@plugin.post(BASE + '/api/datastores/presenter')
def datastore_presenter(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds = c.objet(str(body.get('datastore', '')))
    cible = c.objet(str(body.get('cible', '')))
    c.exiger(cible, [PRIV_PROVISION, 'Host.Config.Storage'])
    return _lancer('datastore.presenter', ds.name, c, lambda op: provision.presenter(op, c.si, c.guid, ds, cible,
                                                                                      c.utilisateur))


@plugin.post(BASE + '/api/datastores/supprimer')
def datastore_supprimer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds = c.objet(str(body.get('datastore', '')))
    c.exiger(ds, [PRIV_PROVISION, 'Datastore.Delete'])
    vms = vcops.vms_sur(ds)
    if vms:     # refus immédiat, avant toute opération
        raise provision.Refus(409, f'{ds.name} contient {len(vms)} VM ou modèle(s) : suppression refusée',
                              {'vms': vms})
    conf = str(body.get('confirmer', ''))
    return _lancer('datastore.supprimer', ds.name, c, lambda op: provision.supprimer(op, c.si, c.guid, ds, conf,
                                                                                      c.utilisateur))


@plugin.get(BASE + '/api/datastores/snapshots')
def snapshots_liste(datastore: str, c: Ctx = Depends(ctx)):
    ds = c.objet(datastore)
    _, kd = provision.trouver(c.si, c.guid, ds, c.utilisateur)
    return systemes.client(kd['systeme'], c.utilisateur).snapshots(kd['nom'])


@plugin.post(BASE + '/api/datastores/snapshots')
def snapshots_prendre(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds = c.objet(str(body.get('datastore', '')))
    c.exiger(ds, [PRIV_PROVISION])
    _, kd = provision.trouver(c.si, c.guid, ds, c.utilisateur)
    k = systemes.client(kd['systeme'], c.utilisateur)
    nom = body.get('nom') or None
    if nom and not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,40}', nom):
        raise HTTPException(400, 'nom de snapshot : minuscules, chiffres, « _ », « . » et « - »')
    def prendre(op):
        op.etape(f'kstore : snapshot de {kd["volume"]}', 20)
        r = k.attendre(k.prendre_snapshot(kd['nom'], nom), op.log)
        if r.get('nom'):                          # création synchrone : snapshot rendu directement
            op.log(f'snapshot {r["nom"]} créé sur {kd["volume"]}')
        return r
    return _lancer('snapshot.prendre', ds.name, c, prendre)


@plugin.post(BASE + '/api/datastores/snapshots/supprimer')
def snapshots_supprimer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds = c.objet(str(body.get('datastore', '')))
    c.exiger(ds, [PRIV_PROVISION])
    _, kd = provision.trouver(c.si, c.guid, ds, c.utilisateur)
    k = systemes.client(kd['systeme'], c.utilisateur)
    snap = str(body.get('snapshot', ''))
    def supprimer(op):
        op.etape(f'kstore : suppression du snapshot {snap} de {kd["volume"]}', 20)
        r = k.attendre(k.supprimer_snapshot(kd['nom'], snap), op.log)
        op.log(f'snapshot {snap} supprimé')
        return r
    return _lancer('snapshot.supprimer', f'{ds.name}@{snap}', c, supprimer)


@plugin.post(BASE + '/api/datastores/snapshots/restaurer')
def snapshots_restaurer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds = c.objet(str(body.get('datastore', '')))
    c.exiger(ds, [PRIV_PROVISION])
    on = provision.vms_allumees(ds)
    if on:
        raise provision.Refus(409, f'{len(on)} VM allumée(s) sur {ds.name} : les éteindre avant de restaurer',
                              {'vms': on})
    snap, conf = str(body.get('snapshot', '')), str(body.get('confirmer', ''))
    return _lancer('snapshot.restaurer', f'{ds.name}@{snap}', c,
                   lambda op: provision.restaurer(op, c.si, c.guid, ds, snap, conf, c.utilisateur))


# ----------------------------------------------------------------------------------------------- politiques de snapshots
def _ds_kstore(c: Ctx, urn: str):
    ds = c.objet(urn)
    if not isinstance(ds, vim.Datastore):
        raise HTTPException(400, 'datastore attendu')
    _, kd = provision.trouver(c.si, c.guid, ds, c.utilisateur)
    return ds, kd


@plugin.get(BASE + '/api/politique')
def politique_lire(datastore: str, c: Ctx = Depends(ctx)):
    ds, kd = _ds_kstore(c, datastore)
    p = planif.politique(kd['systeme'], kd['nom'])
    return {'politique': p, 'executions': planif.executions(p['id']) if p else [],
            'auto': sorted(planif.snapshots_auto(kd['systeme'], kd['nom'])),
            'snapshots_possibles': bool(kd.get('snapshots_possibles', True))}


@plugin.put(BASE + '/api/politique')
def politique_enregistrer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds, kd = _ds_kstore(c, str(body.get('datastore', '')))
    c.exiger(ds, [PRIV_PROVISION])
    if not kd.get('snapshots_possibles', True):
        raise HTTPException(422, f'{ds.name} : snapshots kstore impossibles (volume ni fin ni ZFS)')
    return planif.enregistrer(kd['systeme'], kd['nom'], ds.name, body, c.utilisateur)


@plugin.delete(BASE + '/api/politique')
def politique_supprimer(datastore: str, c: Ctx = Depends(ctx)):
    ds, kd = _ds_kstore(c, datastore)
    c.exiger(ds, [PRIV_PROVISION])
    planif.supprimer(kd['systeme'], kd['nom'], c.utilisateur)
    return {'ok': True}


@plugin.post(BASE + '/api/politique/executer', dependencies=[travail('snapshot')])
def politique_executer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    """Exécution immédiate de la politique (snapshot + rétention), hors calendrier."""
    ds, kd = _ds_kstore(c, str(body.get('datastore', '')))
    c.exiger(ds, [PRIV_PROVISION])
    p = planif.politique(kd['systeme'], kd['nom'])
    if not p:
        raise HTTPException(404, f'{ds.name} : aucune politique de snapshots')
    store.audit(c.utilisateur, 'politique.executer', ds.name)
    return planif.executer(p)


# ----------------------------------------------------------------------------------------------- capacité
@plugin.get(BASE + '/api/capacite/reglages')
def capacite_reglages(c: Ctx = Depends(ctx)):
    return planif.reglages_capacite()


@plugin.put(BASE + '/api/capacite/reglages')
def capacite_regler(body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    return planif.regler_capacite(body, c.utilisateur)


@plugin.get(BASE + '/api/capacite/series')
def capacite_series(systeme: str, c: Ctx = Depends(ctx)):
    systemes.lire(systeme)
    return planif.series(systeme)


@plugin.get(BASE + '/api/capacite')
def capacite(systeme: str, type: str = 'systeme', cle: str = '', jours: float = 7, c: Ctx = Depends(ctx)):
    systemes.lire(systeme)
    if type not in ('systeme', 'support', 'datastore'):
        raise HTTPException(400, 'type : systeme, support ou datastore')
    jours = min(max(jours, 0.04), 1825)
    return planif.historique(systeme, type, cle, time.time() - jours * 86400)


@plugin.post(BASE + '/api/capacite/relever')
def capacite_relever(c: Ctx = Depends(ctx)):
    """Relevé immédiat (sans attendre l'intervalle)."""
    c.exiger(c.racine, [PRIV_SYSTEMES])
    return {'points': planif.relever()}


# ----------------------------------------------------------------------------------------------- récupération d'espace
@plugin.get(BASE + '/api/unmap')
def unmap_lire(datastore: str, c: Ctx = Depends(ctx)):
    ds = c.objet(datastore)
    return {'unmap': vcops.unmap_infos(ds), 'bornes': {'min': vcops.UNMAP_MIN, 'max': vcops.UNMAP_MAX}}


@plugin.put(BASE + '/api/unmap', dependencies=[travail('operation')])
def unmap_regler(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds = c.objet(str(body.get('datastore', '')))
    c.exiger(ds, ['Datastore.Config'])
    h = vcops.hote_montant(ds)
    c.exiger(h, ['Host.Config.Storage'])
    v = vcops.regler_unmap(h, ds, body)
    store.audit(c.utilisateur, 'unmap.regler', ds.name, 'ok', v)
    return {'unmap': vcops.unmap_infos(ds)}


@plugin.post(BASE + '/api/unmap/recuperer')
def unmap_recuperer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    ds = c.objet(str(body.get('datastore', '')))
    h = vcops.hote_montant(ds)
    c.exiger(h, ['Host.Config.Storage'])
    if not vcops.unmap_infos(ds):
        raise HTTPException(400, f'{ds.name} : récupération d\'espace réservée aux datastores VMFS')
    try:
        _, kd = provision.trouver(c.si, c.guid, ds, c.utilisateur)
    except provision.Refus:
        kd = None

    def fn(op):
        k = systemes.client(kd['systeme'], c.utilisateur) if kd else None

        def utilise():
            if not k:
                return None
            d = next((x for x in k.datastores().get('datastores') or [] if x['nom'] == kd['nom']), None)
            return d.get('utilise_octets') if d else None
        avant = utilise()
        if avant is not None:
            op.log(f'kstore : {kd["volume"]} utilise {avant} octets dans le pool fin avant la récupération')
        op.etape(f'{h.name} : récupération de l\'espace libre de {ds.name} (UNMAP)', 20)
        t = vcops.recuperer_maintenant(h, ds)
        deploy._attendre_tache(t, f'UNMAP {ds.name}')
        op.etape('relevé de l\'espace côté kstore', 90)
        apres = None
        for _ in range(10):                  # le pool fin met à jour son occupation après les DISCARD
            time.sleep(3)
            apres = utilise()
            if avant is None or apres is None or apres < avant:
                break
        res = {'datastore': ds.name, 'hote': h.name, 'avant_octets': avant, 'apres_octets': apres,
               'recupere_octets': (avant - apres) if (avant is not None and apres is not None) else None}
        if res['recupere_octets'] is not None:
            op.log(f'kstore : {apres} octets utilisés après, {res["recupere_octets"]} octets rendus au pool fin')
        return res
    return _lancer('unmap.recuperer', ds.name, c, fn)


# ----------------------------------------------------------------------------------------------- bonnes pratiques réseau
def _kstore_reseau(c: Ctx) -> tuple[set, set, dict]:
    """LUN (naa), portails iSCSI et MTU par adresse des systèmes kstore enregistrés."""
    naa, portails, mtu = set(), set(), {}
    for s in systemes.lister():
        try:
            k = systemes.client(s['id'], c.utilisateur)
            for d in k.datastores().get('datastores') or []:
                if d.get('iscsi'):
                    naa.add(d['iscsi']['naa'])
                    portails.update(p.rsplit(':', 1)[0] for p in d['iscsi'].get('portails') or [])
            for a in k.systeme().get('adresses') or []:
                if a.get('mtu'):
                    mtu[a['adresse']] = a['mtu']
                if a.get('role') in ('ha', 'storage'):
                    portails.add(a['adresse'])
        except Exception:  # noqa: BLE001 — système injoignable : ignoré dans l'analyse
            continue
    return naa, portails, mtu


@plugin.get(BASE + '/api/reseau')
def reseau_analyser(objet: str, ping: int = 1, c: Ctx = Depends(ctx)):
    o = c.objet(objet)
    naa, portails, mtu = _kstore_reseau(c)
    return [reseau.analyser(c.si, c.guid, h, naa, portails, mtu, bool(ping))
            for h in vcops.hotes_de(o) if h.runtime.connectionState == 'connected']


@plugin.post(BASE + '/api/reseau')
def reseau_appliquer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    o = c.objet(str(body.get('objet', '')))
    choix = body.get('choix') or {}
    hotes = [h for h in vcops.hotes_de(o) if h.runtime.connectionState == 'connected' and h.name in choix]
    if not hotes:
        raise HTTPException(400, 'aucun élément confirmé')
    for h in hotes:
        c.exiger(h, ['Host.Config.Storage', 'Host.Config.Network'])
    naa, portails, _ = _kstore_reseau(c)

    def fn(op):
        out = {}
        for i, h in enumerate(hotes):
            op.etape(f'{h.name} : liaison de ports, politique de chemins, règle SATP', 100 * i // len(hotes))
            faits = reseau.appliquer(c.si, c.guid, h, choix[h.name] or {}, naa, portails)
            op.log(f'{h.name} : ' + (', '.join(faits) if faits else 'déjà conforme'))
            out[h.name] = faits
        return out
    return _lancer('reseau.appliquer', o.name, c, fn)


# ----------------------------------------------------------------------------------------------- vue VM
@plugin.get(BASE + '/api/vm')
def vue_vm(objet: str, c: Ctx = Depends(ctx)):
    vm = c.objet(objet)
    if not isinstance(vm, vim.VirtualMachine):
        raise HTTPException(400, 'machine virtuelle attendue')
    disques = vcops.disques_vm(vm)
    dss = {d['datastore']._moId: d['datastore'] for d in disques if d['datastore'] is not None}
    corr = {x['id']: x for x in provision.correspondance(c.si, c.guid, list(dss.values()), c.utilisateur)}
    infos_sys, snaps = {}, {}
    for x in corr.values():
        kd = x['kstore']
        if not kd:
            continue
        sid = kd['systeme']
        if sid not in infos_sys:
            try:
                k = systemes.client(sid, c.utilisateur)
                si_ = k.systeme()
                ha = si_.get('ha') or {}
                infos_sys[sid] = {'nom': kd['nom_systeme'], 'hostname': si_.get('hostname'),
                                  'version': si_.get('version'), 'ha': ha or None,
                                  'noeud_actif': (ha.get('noeud') if ha.get('role') == 'actif' else ha.get('pair'))
                                  if ha else si_.get('hostname'), 'adresse': k.adresse}
            except Exception as e:  # noqa: BLE001
                infos_sys[sid] = {'nom': kd['nom_systeme'], 'erreur': str(e)}
        try:
            snaps[x['id']] = systemes.client(sid, c.utilisateur).snapshots(kd['nom'])
        except Exception:  # noqa: BLE001
            snaps[x['id']] = None
    out = []
    for d in disques:
        ds = d.pop('datastore')
        x = corr.get(vcops.urn(ds, c.guid)) if ds is not None else None
        kd = x['kstore'] if x else None
        out.append({**d, 'datastore': {'id': x['id'], 'nom': x['nom'], 'type': x['type']} if x else None,
                    'kstore': {'systeme': infos_sys.get(kd['systeme']), 'volume': kd.get('volume'), 'nom': kd['nom'],
                               'protocole': kd.get('protocole'), 'nfs': kd.get('nfs'), 'iscsi': kd.get('iscsi'),
                               'snapshots': snaps.get(x['id'])} if kd else None})
    return {'vm': {'id': objet, 'nom': vm.name, 'etat': str(vm.runtime.powerState)}, 'disques': out}


# ----------------------------------------------------------------------------------------------- bonnes pratiques
@plugin.get(BASE + '/api/pratiques')
def pratiques(objet: str, c: Ctx = Depends(ctx)):
    o = c.objet(objet)
    return [{'hote': vcops.infos_hote(h, c.guid), 'reglages': vcops.analyser_pratiques(h)}
            for h in vcops.hotes_de(o) if h.runtime.connectionState == 'connected']


@plugin.post(BASE + '/api/pratiques')
def pratiques_appliquer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    o = c.objet(str(body.get('objet', '')))
    cles = [str(x) for x in body.get('cles') or []]
    hotes = [h for h in vcops.hotes_de(o) if h.runtime.connectionState == 'connected']
    for h in hotes:
        c.exiger(h, ['Host.Config.AdvancedConfig', 'Host.Config.Storage'])

    def fn(op):
        out = {}
        for i, h in enumerate(hotes):
            op.etape(f'{h.name} : réglages', 100 * i // max(1, len(hotes)))
            faits = vcops.appliquer_pratiques(h, cles)
            op.log(f'{h.name} : ' + (', '.join(faits) if faits else 'déjà conforme'))
            out[h.name] = faits
        return out
    return _lancer('pratiques.appliquer', o.name, c, fn)


# ----------------------------------------------------------------------------------------------- déploiement
@plugin.get(BASE + '/api/deploiement/options')
def deploiement_options(objet: str, c: Ctx = Depends(ctx)):
    o = c.objet(objet)
    hotes = []
    for h in vcops.hotes_de(o):
        if h.runtime.connectionState != 'connected':
            continue
        hotes.append({'id': vcops.urn(h, c.guid), 'nom': h.name, 'maintenance': bool(h.runtime.inMaintenanceMode),
                      'cluster': (vcops.cluster_de(h) or h.parent).name,
                      'datastores': [{'id': vcops.urn(d, c.guid), 'nom': d.name, 'libre': d.summary.freeSpace,
                                      'capacite': d.summary.capacity, 'type': d.summary.type}
                                     for d in h.datastore if d.summary.accessible],
                      'reseaux': [{'id': vcops.urn(n, c.guid), 'nom': n.name} for n in h.network
                                  if not isinstance(n, vim.dvs.DistributedVirtualPortgroup) or
                                  not getattr(n.config, 'uplink', False)]})
    cl = vcops.cluster_de(hotes and vcops.objet(c.si, hotes[0]['id'])) if hotes else None
    return {'hotes': hotes, 'cache': ova.lister_cache(),
            'drs': bool(cl and cl.configurationEx.drsConfig.enabled), 'cluster': cl.name if cl else None}


@plugin.get(BASE + '/api/deploiement/version')
def deploiement_version(iso: int = 0, c: Ctx = Depends(ctx)):
    try:
        return ova.derniere_version(extension='.iso' if iso else '.ova')
    except OSError as e:
        raise HTTPException(502, f'GitHub injoignable depuis l\'appliance : {e}') from None


@plugin.post(BASE + '/api/deploiement/un')
def deploiement_un(body: dict = Body(...), c: Ctx = Depends(ctx)):
    hote = c.objet(str((body.get('noeud') or {}).get('hote', '')))
    c.exiger(hote, [PRIV_DEPLOYER, 'VApp.Import'])
    return _lancer('deploiement.un', (body.get('noeud') or {}).get('nom_vm', ''), c,
                   lambda op: deploy.deployer_un(op, c.si, body, c.utilisateur))


@plugin.post(BASE + '/api/deploiement/cluster')
def deploiement_cluster(body: dict = Body(...), c: Ctx = Depends(ctx)):
    for n in body.get('noeuds') or []:
        c.exiger(c.objet(str(n.get('hote', ''))), [PRIV_DEPLOYER, 'VApp.Import'])
    if len(body.get('noeuds') or []) != 2:
        raise HTTPException(400, 'deux nœuds attendus')
    return _lancer('deploiement.cluster', (body.get('cluster') or {}).get('nom', ''), c,
                   lambda op: deploy.deployer_cluster(op, c.si, body, c.utilisateur))


@plugin.post(BASE + '/api/deploiement/{oid}/finaliser')
def deploiement_finaliser(oid: str, c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    return _lancer('deploiement.finaliser', oid, c, lambda op: deploy.finaliser_ajout(op, oid, c.utilisateur))


@plugin.get(BASE + '/api/deploiement/{oid}/acces')
def deploiement_acces(oid: str, c: Ctx = Depends(ctx)):
    """Secret TOTP du compte kstore-admin d'un kstore déployé (à enrôler dans une application d'authentification)."""
    c.exiger(c.racine, [PRIV_DEPLOYER])
    o = operations.lire(oid)
    if not o or not (o.get('resultat') or {}).get('secret'):
        raise HTTPException(404, 'déploiement inconnu')
    s = deploy.lire_secret_deploiement(oid, o['resultat']['secret'])
    store.audit(c.utilisateur, 'deploiement.acces', oid)
    # QR code SVG généré ici (1.1.5) : l'écran « Accès administrateur » le montre toujours, secret en texte dessous
    hote = str(o['resultat'].get('nom_vm') or o.get('objet') or '')
    uri = qr.otpauth(s['totp'], 'kstore-admin', hote)
    return {'utilisateur': 'kstore-admin', 'totp': s['totp'], 'otpauth': uri, 'qr_svg': qr.svg(uri)}


# ----------------------------------------------------------------------------------------------- serveurs physiques
@plugin.get(BASE + '/api/bmc')
def bmc_liste(c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_DEPLOYER])
    return bmc.lister()


@plugin.get(BASE + '/api/bmc/certificat')
def bmc_certificat(adresse: str, port: int = 443, c: Ctx = Depends(ctx)):
    """Certificat présenté par la BMC (empreinte SHA-256 à comparer à celle affichée par l'iDRAC / l'iLO)."""
    c.exiger(c.racine, [PRIV_DEPLOYER])
    a = bmc.valider_adresse(adresse)
    try:
        emp, pem = tlspin.lire_certificat(a, int(port))
    except OSError as e:
        raise HTTPException(502, f'{a}:{port} injoignable : {e}') from None
    return {'empreinte': emp, 'sujet': tlspin.decrire(pem)}


@plugin.post(BASE + '/api/bmc')
def bmc_enregistrer(body: dict = Body(...), c: Ctx = Depends(ctx)):
    """Enregistre une BMC (identifiants chiffrés, empreinte épinglée) et rend son inventaire."""
    c.exiger(c.racine, [PRIV_DEPLOYER])
    return bmc.enregistrer(str(body.get('adresse', '')), int(body.get('port') or 443), str(body.get('utilisateur', '')),
                           str(body.get('mot_de_passe', '')), str(body.get('empreinte', '')), c.utilisateur)


@plugin.get(BASE + '/api/bmc/{bid}')
def bmc_inventaire(bid: str, c: Ctx = Depends(ctx)):
    """Contrôle préalable : modèle, alimentation, lecteur CD virtuel, licence, disques, cartes."""
    c.exiger(c.racine, [PRIV_DEPLOYER])
    try:
        return {**bmc.publier(bmc.lire(bid)), 'inventaire': bmc.inventaire(bmc.client(bid, 30))}
    except OSError as e:
        raise HTTPException(502, f'BMC injoignable : {e}') from None


@plugin.delete(BASE + '/api/bmc/{bid}')
def bmc_retirer(bid: str, c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_DEPLOYER])
    bmc.retirer(bid, c.utilisateur)
    return {'ok': True}


@plugin.post(BASE + '/api/deploiement/physique/un')
def deploiement_physique_un(body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_DEPLOYER])
    bmc.lire(str((body.get('serveur') or {}).get('bmc', '')))
    return _lancer('deploiement.physique', body.get('hostname', ''), c,
                   lambda op: physique.deployer_un(op, body, c.utilisateur))


@plugin.post(BASE + '/api/deploiement/physique/cluster')
def deploiement_physique_cluster(body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_DEPLOYER])
    if len(body.get('serveurs') or []) != 2:
        raise HTTPException(400, 'deux serveurs attendus')
    for s_ in body['serveurs']:
        bmc.lire(str(s_.get('bmc', '')))
    return _lancer('deploiement.physique.cluster', (body.get('cluster') or {}).get('nom', ''), c,
                   lambda op: physique.deployer_cluster(op, body, c.utilisateur))


@plugin.post(BASE + '/api/ova', dependencies=[travail('depot')])
async def ova_televerser(request: Request, nom: str, c: Ctx = Depends(ctx)):
    """Dépôt d'une OVA dans l'appliance (corps brut, flux) ; SHA-256 calculé et affiché."""
    c.exiger(c.racine, [PRIV_DEPLOYER])
    annonce = request.headers.get('content-length', '')
    try:
        with ova.Reception(nom, int(annonce) if annonce.isdigit() else 0) as f:
            async for b in request.stream():
                f.ecrire(b)
            sha = f.fermer()
            await asyncio.to_thread(_controler_depot, f.tmp, nom)
            f.valider()
    except ClientDisconnect:
        store.audit(c.utilisateur, 'ova.depot', nom, 'échec', {'erreur': 'envoi coupé'})
        raise HTTPException(400, 'envoi coupé') from None
    store.audit(c.utilisateur, 'ova.depot', nom, 'ok', {'sha256': sha, 'taille': f.taille})
    return {'nom': nom, 'taille': f.taille, 'sha256': sha}


def _controler_depot(p: str, nom: str) -> None:
    if nom.endswith('.iso'):
        with open(p, 'rb') as f:
            f.seek(0x8001)
            if f.read(5) != b'CD001':
                raise ova.ErreurOva('fichier ISO illisible (ISO 9660 attendue)')
        return
    try:
        ova.descripteur(p)
    except Exception:  # noqa: BLE001 — fichier quelconque : refus clair
        raise ova.ErreurOva('fichier OVA illisible (archive tar avec un .ovf attendue)') from None


# ----------------------------------------------------------------------------------------------- opérations
@plugin.get(BASE + '/api/operations')
def operations_liste(c: Ctx = Depends(ctx)):
    return operations.lister()


@plugin.get(BASE + '/api/operations/{oid}')
def operation(oid: str, c: Ctx = Depends(ctx)):
    o = operations.lire(oid)
    if not o:
        raise HTTPException(404, 'opération inconnue')
    if o.get('resultat'):
        o['resultat'] = {k: v for k, v in o['resultat'].items() if k != 'secret'}
    return o


# ----------------------------------------------------------------------------------------------- menu dynamique
@plugin.post(BASE + '/api/dynamique/datastore/actions')
def dynamique_datastore(body: dict = Body(default={}), vmware_api_session_id: str = Header(default='')):
    """Filtre des actions Datastore > kstore (vSphere Client SDK, dynamic extensions) : grisées (visible=false) sur un
    datastore qui ne vient pas d'un kstore enregistré ; actives en cas de doute (la fenêtre explique)."""
    ids = [str(x) for x in (body.get('objectIds') or [])][:200]
    try:
        guids = {vcops.analyser_urn(i)[2].lower() for i in ids}
        if not ids or len(guids) != 1:
            return dynamique.tout_actif()
        si, nom = vcsession.session(vmware_api_session_id, guids.pop())
        g = vcops.analyser_urn(ids[0])[2]
        infos = []
        for i in ids:
            o = vcops.objet(si, i)
            if not isinstance(o, vim.Datastore):
                return dynamique.tout_actif()
            infos.append(vcops.datastore_infos(o, g))
        return dynamique.reponse(dynamique.ACTIONS_DATASTORE, dynamique.decider(infos, nom))
    except Exception:  # noqa: BLE001 — session ou vCenter : actions laissées actives, la fenêtre dit ce qu'il en est
        return dynamique.tout_actif()


# ----------------------------------------------------------------------------------------------- cluster HA kstore
def _ha_systeme(sid: str) -> dict:
    r = systemes.lire(sid)
    if ',' not in r['adresse']:
        raise ha.ErreurHa(400, 'ce système kstore n\'est pas enregistré comme cluster HA (adresses de ses nœuds)',
                          {'code': 'kstore.pas_ha'})
    return r


@plugin.get(BASE + '/api/ha')
def ha_liste(c: Ctx = Depends(ctx)):
    return ha.clusters()


@plugin.get(BASE + '/api/ha/{sid}')
def ha_etat(sid: str, c: Ctx = Depends(ctx)):
    _ha_systeme(sid)
    return ha.etat(sid, c.utilisateur, c.guid)


@plugin.post(BASE + '/api/ha/{sid}/session')
def ha_session(sid: str, body: dict = Body(...), c: Ctx = Depends(ctx)):
    """Connexion à kstore avec un compte administrateur kstore (session gardée en mémoire seulement)."""
    c.exiger(c.racine, [PRIV_SYSTEMES])
    _ha_systeme(sid)
    return kstore_session.ouvrir(c.utilisateur, c.guid, sid, str(body.get('compte', ''))[:128],
                                 str(body.get('mot_de_passe', ''))[:512], str(body.get('code', ''))[:16],
                                 str(body.get('adresse') or '') or None)


@plugin.delete(BASE + '/api/ha/{sid}/session')
def ha_session_fin(sid: str, c: Ctx = Depends(ctx)):
    kstore_session.fermer(c.utilisateur, c.guid, sid)
    return {'ouverte': False}


@plugin.post(BASE + '/api/ha/{sid}/maintenance', dependencies=[travail('kstore')])
def ha_maintenance(sid: str, body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    _ha_systeme(sid)
    return ha.maintenance(sid, c.utilisateur, c.guid, str(body.get('node', '')), bool(body.get('on')),
                          str(body.get('confirm', '')))


@plugin.post(BASE + '/api/ha/{sid}/noeud/maj', dependencies=[travail('kstore')])
def ha_noeud_maj(sid: str, body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    _ha_systeme(sid)
    return ha.mettre_a_jour_noeud(sid, c.utilisateur, c.guid, str(body.get('node', '')), str(body.get('confirm', '')),
                                  str(body.get('totp', ''))[:512])


@plugin.post(BASE + '/api/ha/{sid}/maj-cluster/essai')
def ha_majc_essai(sid: str, body: dict = Body(default={}), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    _ha_systeme(sid)
    return ha.essai(sid, c.utilisateur, c.si, c.guid, body.get('source'))


def _suivi(sid: str, c: Ctx, plan_id: str | None, avant: dict) -> str:
    """Opération « ha.maj_cluster » : suit le plan et rend les verdicts des chemins ESXi, avec une session vCenter
    clonée pour elle seule (gardée active par la boucle)."""
    vc = vcsession.vcenter(c.guid)
    si = vcsession.ouvrir(vc, vcsession.ticket(vc, c.jeton))
    nom = systemes.lire(sid)['nom']
    ha.reserver(sid, 'demarrage')
    try:
        oid = operations.lancer('ha.maj_cluster', nom, c.utilisateur, c.guid,
                                lambda op: ha.piloter(op, si, c.guid, sid, c.utilisateur, plan_id, avant),
                                suite=True)               # plan déjà lancé par la même demande : jamais laissé sans suivi
    except Exception:
        ha.liberer(sid)
        raise
    with ha._verrou:
        if ha._pilotes.get(sid) == 'demarrage':
            ha._pilotes[sid] = oid
    return oid


@plugin.post(BASE + '/api/ha/{sid}/maj-cluster', dependencies=[travail('kstore')])
def ha_majc_lancer(sid: str, body: dict = Body(...), c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    _ha_systeme(sid)
    f = body.get('fenetre')
    fenetre = {'debut': f.get('debut'), 'fin': f.get('fin')} if isinstance(f, dict) and f.get('debut') else None
    return ha.lancer(sid, c.utilisateur, c.si, c.guid, str(body.get('confirm', '')), str(body.get('totp', ''))[:512],
                     body.get('source'), fenetre, lambda plan_id, avant: _suivi(sid, c, plan_id, avant))


@plugin.post(BASE + '/api/ha/{sid}/maj-cluster/suivre', dependencies=[travail('kstore')])
def ha_majc_suivre(sid: str, c: Ctx = Depends(ctx)):
    """Reprendre le contrôle des chemins d'une mise à jour lancée par le plugin (suivi perdu : service redémarré)."""
    c.exiger(c.racine, [PRIV_SYSTEMES])
    _ha_systeme(sid)
    p = (ha.etat(sid, c.utilisateur, c.guid).get('maj_cluster') or {}).get('plan') or {}
    if not p.get('attente_vsphere') or p.get('etat') not in ('planifie', 'en_cours'):
        raise ha.ErreurHa(400, 'aucune mise à jour du cluster lancée par le plugin n\'est en cours')
    return {'operation': _suivi(sid, c, p.get('id'), {})}


@plugin.post(BASE + '/api/ha/{sid}/maj-cluster/arreter')
def ha_majc_arreter(sid: str, c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    _ha_systeme(sid)
    return ha.arreter(sid, c.utilisateur, c.guid)


@plugin.post(BASE + '/api/ha/{sid}/maj-cluster/acquitter')
def ha_majc_acquitter(sid: str, c: Ctx = Depends(ctx)):
    c.exiger(c.racine, [PRIV_SYSTEMES])
    _ha_systeme(sid)
    return ha.acquitter(sid, c.utilisateur, c.guid)


# ----------------------------------------------------------------------------------------------- aiguillage
async def app(scope, receive, send) -> None:
    """Application servie (uvicorn). Le chemin comparé est celui que les routes reçoivent, déjà décodé."""
    if scope['type'] != 'lifespan':
        c = scope.get('path') or ''
        if c != '/health' and c != BASE and not c.startswith(BASE + '/'):
            await ((await asyncio.to_thread(administration.ouvrir)) or administration.refus)(scope, receive, send)
            return
    await plugin(scope, receive, send)


app.state = types.SimpleNamespace(taches=[], fils=[])      # boucles et fils sans fin du service, suivis par /health
