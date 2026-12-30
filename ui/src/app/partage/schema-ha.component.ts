import { Component, ElementRef, Input, OnChanges, OnDestroy, ViewChild } from '@angular/core';
import { I18nService } from '../services/i18n.service';

/** Schéma du cluster HA tel que la page Haute disponibilité de kstore l'affiche, alimenté par l'état réel
 *  (GET /api/v1/vsphere/ha du système, mêmes données que la page HA de kstore). Le rendu n'est pas recopié : les
 *  fichiers de kstore sont repris tels quels dans assets/kstore-ha/ par tools/integrer_schema_ha.py (commit et
 *  SHA-256 dans SOURCE.json, vérifiés par tests/test_schema_ha.py) :
 *  - ha-schema.js / ha-schema.css : schéma généré par kstore (K.haSchema) et son style, thèmes clair et sombre ;
 *  - ha-reel.js : remplissage par l'état réel (K.haSchemaReel), extrait de la page HA de kstore ;
 *  - i18n-en.json : traductions anglaises de kstore pour ces textes.
 *  Ce composant fournit le petit objet K que ces fichiers attendent (langue, traduction avec le même algorithme que
 *  kstore — textes exacts puis motifs —, nombres, octets, création d'éléments) et pose html[data-theme] (SdkService)
 *  pour le thème clair. */
declare global { interface Window { K?: any } }

let chargement: Promise<void> | null = null;

function url(c: string): string { return new URL('assets/kstore-ha/' + c, document.baseURI).toString(); }

/** Objet K minimal, même comportement que kstore/api/static/app.js pour ce que le schéma utilise. */
function creerK(langue: string, dico: any): any {
  const exact: Record<string, string> = (dico && dico.exact) || {};
  const motifs: [RegExp, string][] = ((dico && dico.patterns) || []).map(([src, out]: [string, string]) => {
    try { return [new RegExp('^(?:' + src + ')$'), out]; } catch { return null; }
  }).filter(Boolean);
  const cache = new Map<string, string>();
  const traduit = (c: string, prof: number): string | null => {
    if (Object.prototype.hasOwnProperty.call(exact, c)) { return exact[c]; }
    if (prof > 3 || !/[A-Za-zÀ-ÿ]/.test(c)) { return null; }
    for (const [re, out] of motifs) {
      const m = re.exec(c);
      if (m) {
        return out.replace(/\{(\d+)\}/g, (_: string, i: string) => {
          const g = m[+i]; if (g === undefined) { return ''; }
          const t = traduit(g.trim(), prof + 1); return t === null ? g : g.replace(g.trim(), t);
        });
      }
    }
    return null;
  };
  const K: any = { lang: langue };
  K.t = (s: any, vars?: any) => {
    if (typeof s !== 'string') { return s; }
    let r = s;
    if (K.lang !== 'fr' && s) {
      if (cache.has(s)) { r = cache.get(s) as string; } else {
        const c = s.trim(); const t = c ? traduit(c, 0) : null;
        r = t === null ? s : s.replace(c, () => t);
        if (cache.size > 5000) { cache.clear(); }
        cache.set(s, r);
      }
    }
    if (vars) { r = r.replace(/\{(\w+)\}/g, (m: string, k: string) => (vars[k] === undefined ? m : String(vars[k]))); }
    return r;
  };
  K.locale = () => (K.lang === 'en' ? 'en-GB' : 'fr-FR');
  K.num = (n: number, d = 0) => Number(n).toFixed(d).replace('.', K.lang === 'fr' ? ',' : '.');
  K.UNITS = { fr: ['o', 'Kio', 'Mio', 'Gio', 'Tio', 'Pio'], en: ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'] };
  K.bytes = (n: any) => {
    if (n === null || n === undefined || isNaN(n)) { return '—'; }
    const u = K.UNITS[K.lang] || K.UNITS.fr; let i = 0; n = Number(n);
    while (Math.abs(n) >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return K.num(n, i ? (n < 10 ? 2 : 1) : 0) + ' ' + u[i];
  };
  K.h = (tag: string, attrs: any, ...kids: any[]) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) { continue; }
      if (k === 'class') { el.className = String(v); }
      else if (k === 'text') { el.textContent = K.t(v); }
      else if (k === 'title' || k === 'aria-label' || k === 'alt') { el.setAttribute(k, K.t(String(v))); }
      else if (k.startsWith('on') && typeof v === 'function') { el.addEventListener(k.slice(2), v as any); }
      else if (k === 'dataset') { Object.assign(el.dataset, v); }
      else if (k === 'vars') { for (const [n, x] of Object.entries(v as any)) { el.style.setProperty(n, String(x)); } }
      else if (v === true) { el.setAttribute(k, ''); }
      else { el.setAttribute(k, String(v)); }
    }
    for (const c of kids.flat(Infinity)) {
      if (c === null || c === undefined || c === false) { continue; }
      el.append(c instanceof Node ? c : document.createTextNode(typeof c === 'string' ? K.t(c) : String(c)));
    }
    return el;
  };
  return K;
}

function script(nom: string): Promise<void> {
  return new Promise<void>((ok, ko) => {
    const s = document.createElement('script');
    s.src = url(nom);
    s.onload = () => ok();
    s.onerror = () => ko(new Error(nom));
    document.head.appendChild(s);
  });
}

/** Charge une seule fois le dictionnaire, le style et les deux scripts de kstore (fichiers statiques du paquet). */
function charger(langue: string): Promise<void> {
  if (window.K?.haSchemaReel) { return Promise.resolve(); }
  chargement = chargement || (async () => {
    const dico = langue === 'fr' ? {} : await (await fetch(url('i18n-en.json'))).json();
    window.K = creerK(langue, dico);
    const l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = url('ha-schema.css');
    document.head.appendChild(l);
    await script('ha-schema.js');
    await script('ha-reel.js');
  })().catch(e => { chargement = null; throw e; });
  return chargement;
}

@Component({
  selector: 'kvcp-schema-ha',
  template: `
<div class="alert alert-danger" role="alert" *ngIf="erreur">
  <div class="alert-items"><div class="alert-item static">
    <div class="alert-icon-wrapper"><cds-icon class="alert-icon" shape="exclamation-circle"></cds-icon></div>
    <span class="alert-text">{{ 'Schéma du cluster indisponible :' | t }} {{ erreur }}</span>
  </div></div>
</div>
<div #vue class="kvcp-schema-ha"></div>`,
  styles: [':host { display: block; } .kvcp-schema-ha { margin-top: 12px; overflow-x: auto; }'],
})
export class SchemaHaComponent implements OnChanges, OnDestroy {
  @Input() etat: any = null;
  @ViewChild('vue', { static: true }) vue!: ElementRef<HTMLElement>;
  erreur = '';

  constructor(private i18n: I18nService) {}

  async ngOnChanges() {
    if (!this.etat) { return; }
    try {
      await charger(this.i18n.langue);
      const el: HTMLElement = window.K.haSchemaReel(this.etat);
      this.vue.nativeElement.replaceChildren(el);
      this.erreur = '';
    } catch (e: any) { this.erreur = String(e?.message || e); }
  }

  ngOnDestroy() { this.vue.nativeElement.replaceChildren(); }
}
