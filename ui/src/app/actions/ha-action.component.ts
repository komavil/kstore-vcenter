import { Component, OnInit } from '@angular/core';
import { ApiService } from '../services/api.service';
import { I18nService, texteErreur } from '../services/i18n.service';
import { SdkService } from '../services/sdk.service';
import { Dialogue } from './base';

/** Actions de cluster HA kstore (1.3.1), ouvertes depuis l'onglet Clusters HA :
 *  - connexion à kstore (compte administrateur kstore, mot de passe, code TOTP) : session gardée en mémoire par
 *    l'appliance, jamais sur disque ;
 *  - mode maintenance d'un nœud (entrée / sortie), mise à jour d'un nœud : nom du nœud sur le bouton et dans la
 *    confirmation, à saisir ; mise à jour : code TOTP (ou mot de passe) frais, comme dans kstore ;
 *  - « Mettre à jour le cluster » : nom du cluster + code TOTP frais ; les chemins ESXi sont relevés avant et
 *    contrôlés par le plugin entre deux nœuds ; essai à blanc, arrêt après le nœud en cours, acquittement, reprise du
 *    contrôle des chemins.
 *  Pas de session kstore ouverte : la connexion est demandée d'abord, puis l'action. */
@Component({
  selector: 'kvcp-ha-action',
  template: `
<div class="kvcp-modale">
  <div class="modal-body">
    <div class="alert alert-danger" role="alert" *ngIf="erreur">
      <div class="alert-items"><div class="alert-item static">
        <div class="alert-icon-wrapper"><cds-icon class="alert-icon" shape="exclamation-circle"></cds-icon></div>
        <span class="alert-text">{{ erreur }}</span>
      </div></div>
    </div>

    <ng-container *ngIf="etape === 'connexion'">
      <p>{{ 'Les actions de nœud et de cluster demandent un compte administrateur de kstore, comme sur sa page Haute disponibilité. La session reste dans la mémoire de l\\'appliance du plugin (25 min sans usage au plus) ; le mot de passe et le code ne sont pas gardés.' | t }}</p>
      <form clrForm clrLayout="horizontal" clrLabelSize="4" autocomplete="off">
        <clr-input-container>
          <label>{{ 'Système kstore' | t }}</label>
          <input clrInput [value]="d.nom" name="systeme" disabled />
        </clr-input-container>
        <clr-input-container>
          <label>{{ 'Compte kstore' | t }}</label>
          <input clrInput [(ngModel)]="compte" name="compte" autocomplete="username" />
        </clr-input-container>
        <clr-password-container>
          <label>{{ 'Mot de passe' | t }}</label>
          <input clrPassword [(ngModel)]="motDePasse" name="mdp" autocomplete="current-password" />
        </clr-password-container>
        <clr-input-container>
          <label>{{ 'Code TOTP' | t }}</label>
          <input clrInput [(ngModel)]="code" name="code" inputmode="numeric" maxlength="8" autocomplete="one-time-code" />
          <clr-control-helper>{{ 'Si le compte a la double authentification' | t }}</clr-control-helper>
        </clr-input-container>
      </form>
    </ng-container>

    <ng-container *ngIf="etape === 'action' && !fait">
      <div class="alert" [class.alert-warning]="danger()" [class.alert-info]="!danger()" role="alert">
        <div class="alert-items"><div class="alert-item static">
          <div class="alert-icon-wrapper"><cds-icon class="alert-icon" [attr.shape]="danger() ? 'exclamation-triangle' : 'info-circle'"></cds-icon></div>
          <span class="alert-text">{{ explication() }}</span>
        </div></div>
      </div>
      <form clrForm clrLayout="horizontal" clrLabelSize="4" autocomplete="off" *ngIf="aConfirmer()">
        <clr-input-container>
          <label>{{ libelleConfirm() }}</label>
          <input clrInput [(ngModel)]="confirm" name="confirm" />
          <clr-control-helper>{{ 'Saisir : {0}' | t: cible() }}</clr-control-helper>
        </clr-input-container>
        <clr-select-container *ngIf="d.mode === 'lancer'">
          <label>{{ 'Source de la mise à jour' | t }}</label>
          <select clrSelect [(ngModel)]="source" name="source">
            <option value="github">{{ 'Dépôt de publication (GitHub)' | t }}</option>
            <option value="fichiers">{{ 'Fichiers envoyés sur les nœuds' | t }}</option>
          </select>
        </clr-select-container>
        <clr-password-container *ngIf="reauth()">
          <label>{{ (session?.totp ? 'Code TOTP' : 'Mot de passe') | t }}</label>
          <input clrPassword [(ngModel)]="totp" name="totp" autocomplete="one-time-code" />
          <clr-control-helper>{{ (session?.totp ? 'Nouveau code de l\\'application d\\'authentification du compte {0} (un code ne sert qu\\'une fois)' : 'Mot de passe du compte {0}') | t: session?.compte }}</clr-control-helper>
        </clr-password-container>
      </form>
      <form clrForm clrLayout="horizontal" clrLabelSize="4" *ngIf="d.mode === 'essai'">
        <clr-select-container>
          <label>{{ 'Source de la mise à jour' | t }}</label>
          <select clrSelect [(ngModel)]="source" name="source">
            <option value="github">{{ 'Dépôt de publication (GitHub)' | t }}</option>
            <option value="fichiers">{{ 'Fichiers envoyés sur les nœuds' | t }}</option>
          </select>
        </clr-select-container>
      </form>
    </ng-container>

    <ng-container *ngIf="fait">
      <div class="alert alert-success" role="alert" *ngIf="!essai">
        <div class="alert-items"><div class="alert-item static">
          <div class="alert-icon-wrapper"><cds-icon class="alert-icon" shape="check-circle"></cds-icon></div>
          <span class="alert-text">{{ messageFait() }}</span>
        </div></div>
      </div>
      <ng-container *ngIf="essai">
        <p><b>{{ (essai.ok ? 'Essai à blanc : tous les contrôles passent.' : 'Essai à blanc : la mise à jour serait refusée.') | t }}</b>
          <span *ngIf="essai.plan?.cible"> {{ 'Version cible : {0} ; ordre : {1}.' | t: essai.plan.cible : (essai.plan.ordre || []).join(' → ') }}</span></p>
        <table class="table table-compact">
          <thead><tr><th>{{ 'Contrôle' | t }}</th><th>{{ 'État' | t }}</th><th>{{ 'Détail' | t }}</th></tr></thead>
          <tbody>
            <tr *ngFor="let c of essai.controles">
              <td>{{ libelleControle(c.id) }}</td>
              <td><cds-icon [attr.shape]="c.ok ? 'check-circle' : 'exclamation-circle'" [attr.status]="c.ok ? 'success' : 'danger'"></cds-icon></td>
              <td class="kvcp-ha-detail">{{ c.detail }}</td>
            </tr>
          </tbody>
        </table>
      </ng-container>
    </ng-container>
  </div>
  <div class="modal-footer">
    <ng-container *ngIf="!fait">
      <button type="button" class="btn btn-outline" (click)="sdk.fermer()">{{ 'ANNULER' | t }}</button>
      <button type="button" class="btn btn-primary" *ngIf="etape === 'connexion'" (click)="connecter()"
              [disabled]="occupe || !compte || !motDePasse">{{ 'SE CONNECTER' | t }}</button>
      <button type="button" class="btn" *ngIf="etape === 'action'" [class.btn-primary]="!danger()" [class.btn-danger]="danger()"
              (click)="valider()" [disabled]="occupe || !valide()">{{ bouton() }}</button>
    </ng-container>
    <button type="button" class="btn btn-primary" *ngIf="fait" (click)="sdk.fermer({ fait: true })">{{ 'FERMER' | t }}</button>
  </div>
</div>`,
  styles: ['.kvcp-ha-detail { white-space: normal; overflow-wrap: anywhere; text-align: left; }'],
})
export class HaActionComponent extends Dialogue implements OnInit {
  d: any = {};
  etape: 'connexion' | 'action' = 'action';
  session: any = null;
  compte = '';
  motDePasse = '';
  code = '';
  confirm = '';
  totp = '';
  source = 'github';
  essai: any = null;
  fait = false;

  constructor(api: ApiService, sdk: SdkService, i18n: I18nService) {
    super(api, sdk, i18n);
    this.d = sdk.donneesModale() || {};
  }

  async ngOnInit() {
    try {
      this.session = (await this.api.get('/ha/' + this.d.sid)).session;
    } catch (e: any) { this.erreur = texteErreur(this.i18n, e.donnees, e.message); }
    this.etape = this.d.mode === 'connexion' || !this.session?.ouverte ? 'connexion' : 'action';
  }

  libelleConfirm(): string {
    return this.d.mode === 'lancer' ? this.i18n.t('Confirmez avec le nom du cluster') : this.i18n.t('Confirmez avec le nom du nœud');
  }

  cible(): string { return this.d.mode === 'lancer' ? this.d.cluster : this.d.node; }

  aConfirmer(): boolean { return ['maintenance_on', 'maintenance_off', 'maj_noeud', 'lancer'].includes(this.d.mode); }

  reauth(): boolean { return this.d.mode === 'maj_noeud' || this.d.mode === 'lancer'; }

  danger(): boolean { return ['maintenance_on', 'maj_noeud', 'lancer', 'arreter'].includes(this.d.mode); }

  valide(): boolean {
    if (this.aConfirmer() && this.confirm !== this.cible()) { return false; }
    return !this.reauth() || !!this.totp;
  }

  bouton(): string {
    const t = (s: string, ...p: any[]) => this.i18n.t(s, ...p);
    switch (this.d.mode) {
      case 'maintenance_on': return t('METTRE EN MAINTENANCE {0}', this.d.node);
      case 'maintenance_off': return t('SORTIR DE MAINTENANCE {0}', this.d.node);
      case 'maj_noeud': return t('METTRE À JOUR {0}', this.d.node);
      case 'lancer': return t('METTRE À JOUR LE CLUSTER {0}', this.d.cluster);
      case 'essai': return t('LANCER L\'ESSAI À BLANC');
      case 'arreter': return t('ARRÊTER APRÈS LE NŒUD EN COURS');
      case 'acquitter': return t('ACQUITTER');
      default: return t('REPRENDRE LE CONTRÔLE DES CHEMINS');
    }
  }

  explication(): string {
    const t = (s: string, ...p: any[]) => this.i18n.t(s, ...p);
    switch (this.d.mode) {
      case 'maintenance_on': return t('Mettre {0} en maintenance : s\'il sert les données, elles basculent sur l\'autre nœud, puis la synchronisation est coupée proprement et le lien HA est coupé. Un seul nœud en maintenance à la fois.', this.d.node);
      case 'maintenance_off': return t('Sortir {0} de maintenance : lien HA rétabli, resynchronisation, puis réactivation du nœud.', this.d.node);
      case 'maj_noeud': return t('Mettre à jour {0} : le nœud en maintenance reçoit la nouvelle version et redémarre ; les données restent servies par l\'autre nœud.', this.d.node);
      case 'lancer': return t('Mettre à jour le cluster {0} : kstore met à jour un nœud après l\'autre (maintenance, nouvelle version, redémarrage, contrôle, sortie, resynchronisation, clients). Entre deux nœuds, le plugin contrôle que tous les chemins iSCSI ou NVMe-TCP des ESXi sont revenus et que les datastores sont accessibles ; sans ce verdict, kstore s\'arrête. Les chemins sont relevés maintenant et doivent être complets.', this.d.cluster);
      case 'essai': return t('Essai à blanc : les contrôles préalables de kstore et l\'état des chemins ESXi, sans rien changer.');
      case 'arreter': return t('Arrêter la mise à jour du cluster {0} après le nœud en cours : le nœud en cours finit ses étapes, le suivant n\'est pas commencé.', this.d.cluster);
      case 'acquitter': return t('Acquitter l\'arrêt de la mise à jour du cluster {0}, après avoir vérifié les nœuds : une nouvelle mise à jour pourra être lancée.', this.d.cluster);
      default: return t('Reprendre le contrôle des chemins ESXi de la mise à jour en cours du cluster {0} (suivi perdu, par exemple après un redémarrage de l\'appliance du plugin). Sans relevé d\'avant la mise à jour, le plugin exige que chaque LUN ait au moins un chemin actif et aucun chemin mort.', this.d.cluster);
    }
  }

  messageFait(): string {
    const t = (s: string, ...p: any[]) => this.i18n.t(s, ...p);
    switch (this.d.mode) {
      case 'maintenance_on': return t('{0} entre en maintenance : suivre les étapes sous le schéma.', this.d.node);
      case 'maintenance_off': return t('{0} sort de maintenance : suivre les étapes sous le schéma.', this.d.node);
      case 'maj_noeud': return t('Mise à jour de {0} lancée.', this.d.node);
      case 'lancer': return t('Mise à jour du cluster {0} lancée ; suivi des chemins ESXi : opération du plugin.', this.d.cluster);
      case 'arreter': return t('Arrêt demandé : la mise à jour s\'arrêtera après le nœud en cours.');
      case 'acquitter': return t('Arrêt acquitté.');
      default: return t('Contrôle des chemins repris : opération du plugin.');
    }
  }

  libelleControle(id: string): string {
    return id === 'chemins_esxi' ? this.i18n.t('Chemins ESXi et datastores (plugin vCenter)') : id;
  }

  async connecter() {
    this.occupe = true;
    this.erreur = '';
    try {
      this.session = await this.api.post('/ha/' + this.d.sid + '/session',
        { compte: this.compte, mot_de_passe: this.motDePasse, code: this.code });
      this.motDePasse = '';
      this.code = '';
      if (this.d.mode === 'connexion') { this.fait = true; this.sdk.fermer({ fait: true }); }
      else { this.etape = 'action'; }
    } catch (e: any) { this.erreur = this.texte(e); }
    this.occupe = false;
  }

  private texte(e: any): string {
    switch (e.donnees?.code) {
      case 'kstore.session.totp_requis': return this.i18n.t('Code TOTP du compte kstore attendu.');
      case 'kstore.session.refus': return this.i18n.t('Connexion à kstore refusée : compte, mot de passe ou code TOTP.');
      case 'kstore.session.droits': return this.i18n.t('Ce compte kstore n\'est pas administrateur.');
      case 'kstore.session.expiree':
      case 'kstore.session.absente':
        this.etape = 'connexion';
        return this.i18n.t('Session kstore expirée : se reconnecter.');
      case 'kstore.session.reauth': return this.i18n.t('Confirmation refusée par kstore : code TOTP ou mot de passe.');
    }
    return texteErreur(this.i18n, e.donnees, e.message);
  }

  async valider() {
    const b = '/ha/' + this.d.sid;
    const c = { totp: this.totp, confirm: this.confirm };
    this.occupe = true;
    this.erreur = '';
    try {
      let r: any;
      switch (this.d.mode) {
        case 'maintenance_on':
        case 'maintenance_off':
          r = await this.api.post(b + '/maintenance', { node: this.d.node, on: this.d.mode === 'maintenance_on', confirm: this.confirm }); break;
        case 'maj_noeud': r = await this.api.post(b + '/noeud/maj', { node: this.d.node, ...c }); break;
        case 'lancer': r = await this.api.post(b + '/maj-cluster', { ...c, source: this.source }); break;
        case 'essai': this.essai = await this.api.post(b + '/maj-cluster/essai', { source: this.source }); break;
        case 'arreter': r = await this.api.post(b + '/maj-cluster/arreter'); break;
        case 'acquitter': r = await this.api.post(b + '/maj-cluster/acquitter'); break;
        default: r = await this.api.post(b + '/maj-cluster/suivre');
      }
      this.operation = r?.operation || null;
      this.fait = true;
    } catch (e: any) { this.erreur = this.texte(e); }
    this.totp = '';
    this.occupe = false;
  }
}
