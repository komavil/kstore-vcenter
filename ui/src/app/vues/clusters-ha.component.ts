import { Component, Input, OnDestroy, OnInit } from '@angular/core';
import { ApiService } from '../services/api.service';
import { I18nService, texteErreur } from '../services/i18n.service';
import { SdkService } from '../services/sdk.service';

/** Onglet « Clusters HA » de la vue globale (1.3.1) : pour chaque cluster HA kstore enregistré, le schéma tel que la
 *  page Haute disponibilité de kstore l'affiche (état réel), les nœuds (version, mode maintenance, mise à jour, nom du
 *  nœud sur chaque bouton) et « Mettre à jour le cluster » de kstore (progression nœud par nœud, journal), avec le
 *  contrôle des chemins ESXi par le plugin entre deux nœuds. Lecture : jeton « vsphere » du système ; actions :
 *  session administrateur kstore ouverte par l'utilisateur (fenêtre action/ha). Actualisé toutes les 10 s pendant une
 *  procédure (maintenance, mise à jour). */
@Component({
  selector: 'kvcp-clusters-ha',
  template: `
<div class="alert alert-danger" role="alert" *ngIf="erreur">
  <div class="alert-items"><div class="alert-item static">
    <div class="alert-icon-wrapper"><cds-icon class="alert-icon" shape="exclamation-circle"></cds-icon></div>
    <span class="alert-text">{{ erreur }}</span>
  </div></div>
</div>
<p *ngIf="charge === false && !clusters.length">{{ 'Aucun cluster HA kstore enregistré. Un cluster s\\'ajoute dans l\\'onglet Systèmes par les adresses de ses deux nœuds.' | t }}</p>
<div class="kvcp-actions" *ngIf="clusters.length">
  <form clrForm clrLayout="horizontal" class="kvcp-ha-choix">
    <clr-select-container>
      <label>{{ 'Cluster HA' | t }}</label>
      <select clrSelect [(ngModel)]="sid" name="sid" (ngModelChange)="lire()">
        <option *ngFor="let c of clusters" [value]="c.id">{{ c.nom }}{{ c.cluster && c.cluster !== c.nom ? ' (' + c.cluster + ')' : '' }}</option>
      </select>
    </clr-select-container>
  </form>
  <button class="btn btn-sm btn-link" (click)="lire()" [disabled]="lecture"><cds-icon shape="refresh"></cds-icon> {{ 'Actualiser' | t }}</button>
  <ng-container *ngIf="e">
    <button class="btn btn-sm btn-link" *ngIf="!e.session?.ouverte" (click)="ouvrir('connexion')" [disabled]="!droits">
      <cds-icon shape="lock"></cds-icon> {{ 'Se connecter à kstore...' | t }}</button>
    <ng-container *ngIf="e.session?.ouverte">
      <span class="kvcp-ha-session"><cds-icon shape="check-circle" status="success"></cds-icon>
        {{ 'Connecté à kstore : {0} sur {1}' | t: e.session.compte : e.session.adresse }}</span>
      <button class="btn btn-sm btn-link" (click)="deconnecter()"><cds-icon shape="times"></cds-icon> {{ 'Se déconnecter de kstore' | t }}</button>
    </ng-container>
  </ng-container>
</div>
<span class="spinner spinner-inline" *ngIf="lecture && !e"></span>

<ng-container *ngIf="e">
  <kvcp-schema-ha [etat]="e.ha"></kvcp-schema-ha>

  <h4>{{ 'Nœuds' | t }}</h4>
  <clr-datagrid>
    <clr-dg-column>{{ 'Nœud' | t }}</clr-dg-column>
    <clr-dg-column>{{ 'Adresse' | t }}</clr-dg-column>
    <clr-dg-column>{{ 'Version' | t }}</clr-dg-column>
    <clr-dg-column>{{ 'Sert les données' | t }}</clr-dg-column>
    <clr-dg-column>{{ 'Mode maintenance' | t }}</clr-dg-column>
    <clr-dg-column>{{ 'Actions' | t }}</clr-dg-column>
    <clr-dg-row *ngFor="let n of e.noeuds">
      <clr-dg-cell><cds-icon shape="storage"></cds-icon> {{ n.node }}</clr-dg-cell>
      <clr-dg-cell>{{ n.adresse || '—' }}</clr-dg-cell>
      <clr-dg-cell>{{ n.version || '—' }}</clr-dg-cell>
      <clr-dg-cell>{{ (n.sert ? 'Oui' : 'Non') | t }}</clr-dg-cell>
      <clr-dg-cell>
        <ng-container *ngIf="n.maintenance"><cds-icon shape="exclamation-triangle" status="warning"></cds-icon> {{ 'En maintenance' | t }}</ng-container>
        <ng-container *ngIf="!n.maintenance">{{ 'Non' | t }}</ng-container>
      </clr-dg-cell>
      <clr-dg-cell class="kvcp-ha-boutons">
        <button class="btn btn-sm btn-outline" *ngIf="!n.maintenance" (click)="ouvrir('maintenance_on', n.node)"
                [disabled]="!droits || !n.entree_possible || enCours()" [title]="n.raison || ''">
          {{ 'Mettre en maintenance {0}' | t: n.node }}</button>
        <button class="btn btn-sm btn-outline" *ngIf="n.maintenance" (click)="ouvrir('maintenance_off', n.node)"
                [disabled]="!droits || enCours()">{{ 'Sortir de maintenance {0}' | t: n.node }}</button>
        <button class="btn btn-sm btn-outline" (click)="ouvrir('maj_noeud', n.node)"
                [disabled]="!droits || !n.mise_a_jour_possible || enCours()" [title]="n.raison_maj || ''">
          {{ 'Mettre à jour {0}' | t: n.node }}</button>
      </clr-dg-cell>
    </clr-dg-row>
  </clr-datagrid>
  <p class="kvcp-ha-note">{{ 'Un seul nœud en maintenance à la fois ; seul le nœud en maintenance, qui ne sert pas les données, peut être mis à jour.' | t }}</p>

  <h4>{{ 'Mettre à jour le cluster' | t }}</h4>
  <div class="kvcp-actions">
    <button class="btn btn-sm btn-link" (click)="ouvrir('essai')" [disabled]="!droits || enCours()">
      <cds-icon shape="check-circle"></cds-icon> {{ 'Essai à blanc...' | t }}</button>
    <button class="btn btn-sm btn-link" (click)="ouvrir('lancer')" [disabled]="!droits || enCours() || plan?.etat === 'arrete'">
      <cds-icon shape="upload"></cds-icon> {{ 'Mettre à jour le cluster {0}...' | t: e.cluster }}</button>
    <button class="btn btn-sm btn-link" (click)="ouvrir('arreter')" [disabled]="!droits || !enCours() || plan?.arret_demande">
      <cds-icon shape="times"></cds-icon> {{ 'Arrêter après le nœud en cours' | t }}</button>
    <button class="btn btn-sm btn-link" (click)="ouvrir('acquitter')" [disabled]="!droits || plan?.etat !== 'arrete'">
      <cds-icon shape="check-circle"></cds-icon> {{ 'Acquitter l\\'arrêt' | t }}</button>
    <button class="btn btn-sm btn-link" (click)="ouvrir('suivre')" [disabled]="!droits || !suiviPerdu()">
      <cds-icon shape="history"></cds-icon> {{ 'Reprendre le contrôle des chemins' | t }}</button>
  </div>
  <div class="alert alert-sm" role="alert" *ngIf="e.maj_cluster?.erreur" [class.alert-warning]="true">
    <div class="alert-items"><div class="alert-item static">
      <div class="alert-icon-wrapper"><cds-icon class="alert-icon" shape="exclamation-triangle"></cds-icon></div>
      <span class="alert-text">{{ e.maj_cluster.erreur }}</span>
    </div></div>
  </div>
  <p *ngIf="!plan">{{ 'Aucune mise à jour du cluster en cours ni récente.' | t }}</p>
  <ng-container *ngIf="plan">
    <div class="kvcp-nv">
      <span class="k">{{ 'État' | t }}</span><span>{{ libelleEtatPlan(plan.etat) }}{{ plan.arret_demande && enCours() ? ' — ' + ('arrêt demandé après le nœud en cours' | t) : '' }}</span>
      <span class="k">{{ 'Version' | t }}</span><span>{{ plan.depart || '?' }} → {{ plan.cible || '?' }}</span>
      <span class="k">{{ 'Ordre des nœuds' | t }}</span><span>{{ (plan.ordre || []).join(' → ') }}</span>
      <span class="k">{{ 'Lancée par' | t }}</span><span>{{ plan.par }} — {{ plan.cree | date_vc }}</span>
      <span class="k">{{ 'Chemins ESXi' | t }}</span>
      <span>{{ (plan.attente_vsphere ? 'contrôlés par le plugin vCenter entre deux nœuds' : 'non contrôlés (mise à jour lancée depuis kstore)') | t }}{{ e.pilote ? ' — ' + ('suivi : opération {0}' | t: e.pilote) : '' }}</span>
      <span class="k" *ngIf="plan.erreur">{{ 'Erreur' | t }}</span><span *ngIf="plan.erreur" class="kvcp-ha-ko">{{ plan.erreur }}</span>
    </div>
    <table class="table table-compact kvcp-ha-progression">
      <thead><tr><th class="left">{{ 'Étape' | t }}</th><th *ngFor="let n of plan.ordre">{{ n }} — {{ libelleEtatNoeud(plan.noeuds[n]?.etat) }}</th></tr></thead>
      <tbody>
        <tr *ngFor="let et of etapes()">
          <td class="left">{{ libelleEtape(et) }}</td>
          <td *ngFor="let n of plan.ordre" [class]="'kvcp-et-' + (plan.noeuds[n]?.etapes?.[et]?.etat || 'attente')"
              [title]="plan.noeuds[n]?.etapes?.[et]?.detail || ''">
            {{ libelleEtatEtape(plan.noeuds[n]?.etapes?.[et]?.etat) }}{{ plan.noeuds[n]?.etapes?.[et]?.t ? ' · ' + heure(plan.noeuds[n].etapes[et].t) : '' }}
          </td>
        </tr>
      </tbody>
    </table>
    <h5>{{ 'Journal' | t }}</h5>
    <div class="kvcp-ha-journal">
      <div *ngFor="let j of journal()" [class.kvcp-ha-ko]="j.niveau === 'erreur' || j.niveau === 'error'">
        <span class="kvcp-mono">{{ heure(j.t) }}</span> <b>{{ j.n }}</b> {{ j.msg }}
      </div>
      <div *ngIf="!(plan.journal || []).length">—</div>
    </div>
  </ng-container>
</ng-container>`,
  styles: [`
.kvcp-ha-choix { display: inline-block; margin-right: 12px; }
.kvcp-ha-session { margin: 0 6px 0 12px; }
.kvcp-ha-boutons .btn { margin: 0 6px 4px 0; }
.kvcp-ha-note { font-size: 12px; }
.kvcp-ha-progression td, .kvcp-ha-progression th { white-space: nowrap; }
.kvcp-et-fait { color: var(--cds-alias-status-success-shade, #318700); }
.kvcp-et-encours { color: var(--cds-alias-status-warning-dark, #b06c00); font-weight: 600; }
.kvcp-et-echec { color: var(--cds-alias-status-danger, #e12200); font-weight: 600; }
.kvcp-ha-ko { color: var(--cds-alias-status-danger, #e12200); }
.kvcp-ha-journal { max-height: 320px; overflow-y: auto; font-size: 12px; line-height: 18px; padding: 6px 8px;
  border: 1px solid var(--cds-alias-object-border-color, #ccc); }
`],
})
export class ClustersHaComponent implements OnInit, OnDestroy {
  @Input() droits = false;
  clusters: any[] = [];
  sid = '';
  e: any = null;
  erreur = '';
  charge: boolean | null = null;
  lecture = false;
  private minuteur: any = null;

  constructor(private api: ApiService, private sdk: SdkService, public i18n: I18nService) {}

  get plan(): any { return this.e?.maj_cluster?.plan || null; }

  async ngOnInit() {
    this.charge = true;
    try {
      this.clusters = await this.api.get('/ha');
      this.sid = this.clusters[0]?.id || '';
      if (this.sid) { await this.lire(); }
    } catch (x: any) { this.erreur = texteErreur(this.i18n, x.donnees, x.message); }
    this.charge = false;
  }

  ngOnDestroy() { clearTimeout(this.minuteur); }

  async lire() {
    clearTimeout(this.minuteur);
    if (!this.sid) { return; }
    this.lecture = true;
    try {
      const e = await this.api.get('/ha/' + this.sid);
      this.e = e;
      this.erreur = '';
    } catch (x: any) { this.erreur = texteErreur(this.i18n, x.donnees, x.message); }
    this.lecture = false;
    // procédure en cours (maintenance, mise à jour du cluster) : relu toutes les 10 s
    if (this.enCours() || this.procedure()) { this.minuteur = setTimeout(() => this.lire(), 10000); }
  }

  enCours(): boolean { return ['planifie', 'en_cours'].includes(this.plan?.etat); }

  /** Entrée ou sortie de maintenance en cours (étapes sous le schéma, rendues par kstore). */
  procedure(): boolean {
    const p = this.e?.ha?.daemon?.proc;
    return !!p && !!p.sens && !p.fin;
  }

  suiviPerdu(): boolean { return this.plan?.etat === 'en_cours' && !!this.plan?.attente_vsphere && !this.e?.pilote; }

  etapes(): string[] {
    const tout: string[] = this.e?.maj_cluster?.etapes || [];
    return this.plan?.attente_vsphere ? tout : tout.filter(x => x !== 'chemins_esxi');
  }

  journal(): any[] { return [...(this.plan?.journal || [])].reverse().slice(0, 200); }

  heure(t: number): string { return t ? new Date(t * 1000).toLocaleTimeString(this.i18n.langue === 'fr' ? 'fr-FR' : 'en-GB') : ''; }

  libelleEtape(id: string): string {
    // libellés de kstore (majcluster.LIBELLES), traduits par le plugin
    return this.i18n.t(this.e?.maj_cluster?.libelles?.[id] || id);
  }

  libelleEtatPlan(e: string): string {
    const L: any = { planifie: 'planifiée', en_cours: 'en cours', fini: 'terminée', arrete: 'arrêtée', annule: 'annulée' };
    return this.i18n.t(L[e] || e || '—');
  }

  libelleEtatNoeud(e: string): string {
    const L: any = { attente: 'en attente', en_cours: 'en cours', fait: 'fait', echec: 'échec' };
    return this.i18n.t(L[e] || e || '—');
  }

  libelleEtatEtape(e: string): string {
    const L: any = { attente: 'en attente', encours: 'en cours', fait: 'fait', echec: 'échec', sans_objet: 'sans objet' };
    return this.i18n.t(L[e] || e || '—');
  }

  ouvrir(mode: string, node?: string) {
    const s = this.clusters.find(c => c.id === this.sid) || {};
    const t = (x: string, ...p: any[]) => this.i18n.t(x, ...p);
    const titres: any = {
      connexion: t('Connexion à kstore'), maintenance_on: t('Mettre en maintenance {0}', node),
      maintenance_off: t('Sortir de maintenance {0}', node), maj_noeud: t('Mettre à jour {0}', node),
      essai: t('Essai à blanc de la mise à jour du cluster {0}', this.e?.cluster),
      lancer: t('Mettre à jour le cluster {0}', this.e?.cluster),
      arreter: t('Arrêter la mise à jour du cluster {0}', this.e?.cluster),
      acquitter: t('Acquitter l\'arrêt de la mise à jour du cluster {0}', this.e?.cluster),
      suivre: t('Reprendre le contrôle des chemins du cluster {0}', this.e?.cluster),
    };
    const haut = mode === 'essai' ? 600 : mode === 'connexion' ? 480 : 440;
    this.sdk.ouvrir('action/ha', titres[mode], 720, haut, null,
      { mode, sid: this.sid, nom: s.nom, cluster: this.e?.cluster, node }, () => this.lire());
  }

  async deconnecter() {
    try { await this.api.delete('/ha/' + this.sid + '/session'); } catch (x: any) { this.erreur = x.message; }
    this.lire();
  }
}
