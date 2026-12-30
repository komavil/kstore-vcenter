/* Extrait de kstore kstore/api/static/pages/ha.js (commit 992ec3562fd1) par tools/integrer_schema_ha.py — ne pas modifier à la main.
   Remplissage du schéma HA par l'état réel (GET /api/ha) ; K.haSchemaReel(etat) rend l'élément .ha-schema. */
'use strict';
(function () {
  const { h } = K;
  // boutons d'action de chaque nœud (barresNoeuds de ha.js) : page Haute disponibilité de kstore seulement, ce schéma montre
  const barresNoeuds = (racine) => racine;

  // Schéma rempli avec l'état réel du cluster : il remplace les cartes « Ce nœud / Partenaire / Réplication DRBD » (nœud
  // actif réel, pas celui de l'exemple)
  const sansPrefixe = (ip) => String(ip || '').split('/')[0];
  const reseau = (cidr) => {
    const [ip, pl] = String(cidr || '').split('/'); const n = parseInt(pl, 10);
    const o = ip.split('.').map(Number); if (o.length !== 4 || isNaN(n)) return '';
    const v = ((o[0] << 24) | (o[1] << 16) | (o[2] << 8) | o[3]) >>> 0, m = n ? (0xffffffff << (32 - n)) >>> 0 : 0, r = (v & m) >>> 0;
    return [r >>> 24, (r >>> 16) & 255, (r >>> 8) & 255, r & 255].join('.') + '/' + n;
  };
  // la carte porteuse est déjà dans le nom affiché juste avant (« ens192.1030 »)
  const vlan = (ifc) => /\./.test(ifc || '') ? 'VLAN ' + ifc.split('.').pop() : K.t('sans VLAN');
  // DUnknown (lien de réplication coupé : maintenance, pair injoignable) : état DRBD brut remplacé par « inconnue »
  const copie = (dk) => dk === 'UpToDate' ? K.t('à jour') : (!dk || dk === 'DUnknown' ? K.t('inconnue') : dk);
  const heure = (t) => {
    if (!t) return '';
    const d = new Date(t * 1000), z = (x) => String(x).padStart(2, '0'), auj = new Date().toDateString() === d.toDateString();
    return K.t('depuis {h}', { h: (auj ? '' : z(d.getDate()) + '/' + z(d.getMonth() + 1) + ' ') + z(d.getHours()) + ':' + z(d.getMinutes()) });
  };

  // Débit actuel d'un lien (1.9.7) : octets reçus + envoyés par
  // seconde entre deux relevés du démon HA (kstore/debits.py) ; Go/s à partir de 1 Go/s, sinon Mo/s
  const debit = (o) => o >= 1e9 ? K.num(o / 1e9, 2) + ' ' + K.t('Go/s') : K.num(o / 1e6, o < 1e7 ? 1 : 0) + ' ' + K.t('Mo/s');
  // débit d'un rôle (mgmt, storage, replication) sur UN nœud, calculé par l'API sur les compteurs de ce nœud et la carte
  // qui porte ce rôle chez lui (kstore/debits.py par_noeud) : jamais un nom de carte repris de l'autre nœud
  const debitDe = (st, nom, role) => { const x = ((st.debits_liens || {})[nom] || {})[role]; return x ? x.o : null; };
  const avecDebit = (txt, o) => (o === undefined || o === null ? txt : txt + ' · ' + debit(o));

  function schemaReel(st) {
    const a = st.agent, d = st.daemon || {}, p = d.peer || {}, dr = a.drbd || {}, vip = sansPrefixe(a.vip);
    const moi = { nom: a.node, role: a.role, maint: a.maintenance, vivant: true, mgmt: a.mgmt_ip, mgmtIf: a.mgmt_iface,
      st: sansPrefixe(a.st_ip), stIf: a.iface, rep: a.local_ip, repIf: a.rep_iface, disk: dr.disk, since: a.since, maintSince: a.maint_since, liens: a.liens, roles: a.roles || {} };
    const lui = { nom: a.peer, role: p.role, maint: p.maint, vivant: !!d.peer_alive, mgmt: a.peer_mgmt, mgmtIf: p.mgmt_iface,
      st: sansPrefixe(p.st_ip), stIf: p.iface, rep: a.peer_ip, repIf: p.rep_iface, disk: dr.peer_disk, since: p.since, maintSince: p.msince, liens: d.peer_alive ? p.liens : null, roles: p.roles || {} };
    // maintenance coupée (2026-12-24) : réplication et lien HA coupés volontairement — le nœud n'est pas « injoignable »
    const coupe = a.coupe_lien ? moi : (a.pairs_coupes || []).includes(a.peer) ? lui : null;
    if (coupe) { coupe.maint = true; coupe.coupe = true; if (coupe === lui) { lui.vivant = true; lui.role = 'passive'; } else lui.vivant = true; }
    const actif = moi.role === 'active' ? moi : lui.role === 'active' ? lui : moi, autre = actif === moi ? lui : moi;
    // nœuds fixes sur les deux schémas : le premier par nom à gauche (« a »), l'autre à droite — une bascule ne les
    // déplace pas, seuls l'actif, les liens et les états changent (2026-12-20)
    const [A, B] = moi.nom <= lui.nom ? [moi, lui] : [lui, moi];
    // cartes supplémentaires d'un rôle (page Réseau) : affichées à côté de la carte principale (2026-12-20)
    const autres = (n, r, prim) => (n.roles[r] || []).filter((e) => e.iface && e.iface !== prim);
    // bond de réplication (créé par kstore) : ses ports sont les deux câbles du schéma ; sinon 2e interface de réplication
    const membresRep = (n) => ((n.roles.replication || []).find((e) => e.iface === n.repIf) || {}).membres || [];
    const rep2 = (n) => { const m = membresRep(n); return m.length > 1 ? { iface: m[1].iface, ip: n.rep, up: m[1].up, bond: true } : autres(n, 'replication', n.repIf)[0]; };
    const deuxRep = !!(rep2(A) && rep2(B));
    const cote = (n) => (n === A ? 'a' : 'b');
    let etat = 'ok', souci = null;
    if (!lui.vivant) { etat = 'panne'; souci = lui; }
    else if (moi.maint) { etat = 'maint'; souci = moi; }
    else if (lui.maint) { etat = 'maint'; souci = lui; }
    const secours = souci || autre;
    const seen = d.seen || {}, vu = (x) => x === null || x === undefined ? K.t('jamais') : x + ' s';
    // chemins de surveillance : battement reçu depuis moins de 5 s ; liens coupés (câble, interface) en rouge
    const okR = seen.repl !== null && seen.repl !== undefined && seen.repl < 5, okM = seen.mgmt !== null && seen.mgmt !== undefined && seen.mgmt < 5;
    const hbEtat = okR && okM ? 'ok' : okR || okM ? 'partiel' : 'ko', cpEtat = dr.cs === 'Connected' || /Sync|WFBitMap/.test(dr.cs || '') ? 'ok' : 'ko';   // resynchro : lien rétabli
    // « Ses données » d'après la connexion DRBD, pas seulement l'état du disque : lien de réplication coupé, le passif
    // se croit encore « UpToDate » alors qu'il ne reçoit plus rien (2026-12-20)
    const cible = /SyncTarget|WFBitMapT|PausedSyncT/.test(dr.cs || '') ? moi : /SyncSource|WFBitMapS|PausedSyncS/.test(dr.cs || '') ? lui : null;
    const donnees = (n) => {
      if (coupe) return n === coupe ? ['Copie figée pendant la maintenance', 'warn-t'] : ['Seule copie à jour', 'warn-t'];
      if (!n.vivant) return ['Injoignable', 'ko-t'];
      if (cible) return n === cible ? [K.t('Resynchronisation {p}', { p: dr.sync !== undefined ? dr.sync + ' %' : K.t('en cours') }), 'warn-t'] : ['Envoie les changements', ''];
      if (dr.cs === 'Connected') return n.disk === 'UpToDate' ? ['Copie à jour', ''] : [K.t('Copie {d}', { d: n.disk || K.t('inconnue') }), 'warn-t'];
      return n === actif ? ['Seule copie à jour', 'warn-t'] : ['Copie en retard', 'ko-t'];
    };
    const t = {
      vip, 'vers-a': K.t('pointe vers {n}', { n: actif.nom }), 'vers-b': K.t('pointe vers {n}', { n: actif.nom }), 'c-nom-a': A.nom, 'c-nom-b': B.nom,
      'c-don-a': donnees(A)[0], 'c-don-b': donnees(B)[0],
      'c-depuis-a': heure(A.since), 'c-depuis-b': heure(B.since),
      hb: coupe ? 'Lien HA coupé volontairement (maintenance)' : !lui.vivant ? K.t('Plus de nouvelles de {n}', { n: lui.nom }) : etat === 'maint' ? 'Surveillance en pause : maintenance'
        : hbEtat === 'partiel' ? K.t('Un seul chemin : {x}', { x: K.t(okR ? 'management coupé' : 'réplication coupée') })
          : K.t('Vus il y a {r} (réplication) · {m} (management)', { r: vu(seen.repl), m: vu(seen.mgmt) }),
      cp1: coupe ? 'Réplication coupée (maintenance)' : dr.sync !== undefined ? K.t('Resynchronisation {p}', { p: dr.sync + ' %' })
        : dr.cs === 'Connected' ? K.t('Copie en temps réel ({cs})', { cs: dr.cs }) : K.t('Copie arrêtée ({cs})', { cs: dr.cs || K.t('DRBD arrêté') }),
      // deux lignes courtes : la place entre les deux nœuds est de 212 px (tools/docs/schema-ha.py)
      cp2: dr.oos_kib ? K.t('{n} à recopier', { n: K.bytes(dr.oos_kib * 1024) }) + (dr.sync !== undefined && dr.finish ? ' · ' + dr.finish : '')
        : p.hash ? (p.hash === a.state_hash ? 'configuration identique' : 'configuration en cours de copie') : '',
      'c-st': reseau(a.vip), 'c-mg': a.mgmt_net || [A.mgmt, B.mgmt].join(' · '), acces: K.t('accès via {ip}', { ip: vip }),
      'l-rep': deuxRep && rep2(A).bond ? A.repIf + ' ↔ ' + B.repIf + ' (active-backup)'
        : deuxRep ? (A.repIf || '?') + ' ↔ ' + (B.repIf || '?') + ' · ' + rep2(A).iface + ' ↔ ' + rep2(B).iface
        : K.t('réplication {a} ↔ {b}', { a: A.repIf || '?', b: B.repIf || '?' }),
      surv: K.t('Surveillance par deux chemins : la réplication ({r}) et le management ({m}).', { r: moi.repIf || '?', m: moi.mgmtIf || '?' }),
      't-setup': 'Raccordement', 't-setup2': 'cluster ' + a.cluster,
    };
    const c = { 'c-don-a': 'donnee ' + donnees(A)[1], 'c-don-b': 'donnee ' + donnees(B)[1] }, down = [];
    // même information sur le schéma du raccordement, en deux lignes (2026-12-20)
    if (lui.vivant && etat !== 'maint' && hbEtat !== 'partiel') { t['hb-r'] = K.t('Vus il y a {r} (réplication)', { r: vu(seen.repl) }); t['hb-m'] = vu(seen.mgmt) + ' (management)'; }
    else if (lui.vivant && etat !== 'maint') { t['hb-r'] = 'Un seul chemin'; t['hb-m'] = okR ? 'management coupé' : 'réplication coupée'; }
    else { t['hb-r'] = t.hb; t['hb-m'] = ''; }
    // raccordement (schéma unique, 1.9.7) : état des données d'un nœud seulement s'il sort de l'ordinaire ; « copie à
    // jour » est déjà dit par la ligne du disque de données HA
    // « Copie figée depuis … » et « seule copie à jour » : en dessous de Stockage ; le « depuis » va avec la copie figée
    [['a', A], ['b', B]].forEach(([x, n]) => {
      const [dt, dc] = donnees(n);
      // resynchronisation (déjà au milieu, avec le pourcentage) et nœud injoignable (déjà son état) : pas répétés
      // heure d'entrée en maintenance (maint_since, 1.9.8) ; « since » est l'heure du dernier changement de rôle (bascule),
      // pas celle de la maintenance : sans maint_since (pair plus ancien), pas d'heure plutôt qu'une heure fausse
      t['s-don-' + x] = !dc || cible || !n.vivant ? '' : coupe && n === coupe && heure(coupe.maintSince) ? dt + ' ' + heure(coupe.maintSince) : dt;
      c['s-don-' + x] = 'sous ' + dc;
    });
    if (hbEtat !== 'ok' && !coupe) { c.hb = 'et ko'; c['hb-r'] = 'et ko'; c['hb-m'] = 'et ko'; }
    if (coupe) { c.hb = 'et'; c['hb-r'] = 'et'; c['hb-m'] = 'et'; t['hb-r'] = 'Lien HA coupé'; t['hb-m'] = 'volontairement'; }
    if (cpEtat === 'ko') { c.cp1 = coupe ? 'et' : 'et ko'; t['l-rep'] = coupe ? 'réplication coupée volontairement' : 'réplication coupée'; c['l-rep'] = coupe ? 'et' : 'et ko'; }
    [['a', A], ['b', B]].forEach(([x, n]) => {
      const [rl, rc] = !n.vivant ? ['Injoignable', 'ko'] : n.maint ? ['Maintenance', 'warn'] : n.role === 'active' ? ['Actif', 'ok'] : ['Secours', 'on'];
      const porte = n === actif;
      t['c-etat-' + x] = rl; c['c-etat-' + x] = 'etat ' + rc; c['c-pt-' + x] = 'pt ' + rc;
      t['s-pillt-' + x] = porte ? 'adresse flottante' : 'reprise si bascule';
      c['s-pill-' + x] = porte ? 'pill st' : 'pill attente'; c['s-pillip-' + x] = porte ? 'pill-ip' : 'pill-ip off';
      c['s-pillt-' + x] = porte ? 'pill-t' : 'pill-t off';
      Object.assign(t, {
        ['s-nom-' + x]: n.nom, ['s-role-' + x]: rl, ['s-mi-' + x]: n.mgmtIf || '?', ['s-mv-' + x]: vlan(n.mgmtIf), ['s-mip-' + x]: n.mgmt || '?',
        ['s-si-' + x]: n.stIf || '?', ['s-sv-' + x]: vlan(n.stIf), ['s-sip-' + x]: n.st || '?',
        ['s-ri-' + x]: n.repIf || '?', ['s-rs-' + x]: '', ['s-rip-' + x]: n.rep || '?',
        ['s-rn-' + x]: K.t('vers {ip}, port {p}', { ip: (n === moi ? lui : moi).rep || '?', p: a.port_drbd }),
        ['s-dk-' + x]: K.t('Disque de données HA : copie {c}', { c: copie(n.disk) }),
        ['l-mi-' + x]: n.mgmtIf || '?', ['l-si-' + x]: n.stIf || '?', ['l-mv-' + x]: n.mgmtIf || '?', ['l-sv-' + x]: n.stIf || '?',
        ['l-r0-' + x]: n.repIf || '?', ['l-r1-' + x]: '',
      });
      c['s-pt-' + x] = 'pt ' + rc; c['s-role-' + x] = 'etat ' + rc;
      const L = n.liens || {};
      if (L.mgmt === false) { down.push('mg-' + x); t['s-mv-' + x] = 'lien coupé'; c['s-mv-' + x] = 'sous ko-t'; c['l-mi-' + x] = 'et ko'; c['l-mv-' + x] = 'et ko'; }
      if (L.st === false) { down.push('st-' + x); t['s-sv-' + x] = 'lien coupé'; c['s-sv-' + x] = 'sous ko-t'; c['l-si-' + x] = 'et ko'; c['l-sv-' + x] = 'et ko'; }
      if (L.rep === false) { down.push('rp', 'rp-' + x); t['s-rn-' + x] = 'lien coupé'; c['s-rn-' + x] = 'sous ko-t'; c['l-r0-' + x] = 'et ko'; }
      // cartes supplémentaires : management, stockage, réplication
      const joint = (prim, ip, ex) => [[prim || '?', ip || '?'], ...ex.map((e) => [e.iface, e.ip || '?'])];
      [['mgmt', n.mgmtIf, n.mgmt, 'mi', 'mip', 'mv', ['l-mi-', 'l-mv-']], ['storage', n.stIf, n.st, 'si', 'sip', 'sv', ['l-si-', 'l-sv-']]]
        .forEach(([r, prim, ip, ki, kip, kv, kl]) => {
          const ex = autres(n, r, prim);
          if (!ex.length) return;
          const j = joint(prim, ip, ex);
          t['s-' + ki + '-' + x] = j.map((e) => e[0]).join(' + '); t['s-' + kip + '-' + x] = j.map((e) => e[1]).join(' · ');
          kl.forEach((k) => { t[k + x] = j.map((e) => e[0]).join(' · '); });
          const hs = ex.filter((e) => e.up === false);
          if (hs.length) { t['s-' + kv + '-' + x] = K.t('{i} coupé', { i: hs.map((e) => e.iface).join(', ') }); c['s-' + kv + '-' + x] = 'sous ko-t'; }
        });
      const r2 = rep2(n);
      if (r2 && r2.bond) {
        // DRBD 8.4 n'a qu'un chemin : les ports sont agrégés sous lui (bond active-backup)
        const m = membresRep(n);
        t['s-ri-' + x] = n.repIf + ' = ' + m.map((e) => e.iface).join(' + '); t['s-rip-' + x] = n.rep || '?';
        if (t['s-rn-' + x] !== 'lien coupé') t['s-rn-' + x] = K.t('port {p} · agrégat active-backup', { p: a.port_drbd });
        t['l-r0-' + x] = m[0].iface;
        if (deuxRep) t['l-r1-' + x] = m[1].iface;
        const hs = m.filter((e) => e.up === false);
        if (m[0].up === false) { c['l-r0-' + x] = 'et ko'; }
        if (m[1].up === false) { down.push('rp2', 'rp2-' + x); c['l-r1-' + x] = 'et ko'; }
        if (hs.length && L.rep !== false) { t['s-rn-' + x] = K.t('{i} coupé, réplication par {j}', { i: hs.map((e) => e.iface).join(', '), j: m.filter((e) => e.up !== false).map((e) => e.iface).join(', ') }); c['s-rn-' + x] = 'sous warn-t'; }
      } else if (r2) {
        t['s-ri-' + x] = (n.repIf || '?') + ' + ' + r2.iface; t['s-rip-' + x] = (n.rep || '?') + ' · ' + (r2.ip || '?');
        if (deuxRep) t['l-r1-' + x] = r2.iface;
        if (r2.up === false) { down.push('rp2', 'rp2-' + x); c['l-r1-' + x] = 'et ko'; t['s-rn-' + x] = K.t('{i} : lien coupé', { i: r2.iface }); c['s-rn-' + x] = 'sous ko-t'; }
      }
    });
    if (cpEtat === 'ko' && !down.includes('rp')) down.push('rp');
    const v = (moi.stIf || '').includes('.') && moi.stIf.split('.')[0] === moi.mgmtIf ? 'vst'
      : (moi.mgmtIf || '').includes('.') && moi.mgmtIf.split('.')[0] === moi.stIf ? 'vmg' : 'port';
    const expl = coupe
      ? ['warn', K.t('Maintenance de {n}', { n: coupe.nom }), K.t('{n} en maintenance — réplication et lien HA coupés volontairement. {a} sert l\'adresse {ip} seul et retient ce qui change ; à la sortie : lien HA d\'abord, resynchronisation ensuite, puis seulement remise en service de {n}.',
        { n: coupe.nom, a: (coupe === moi ? lui : moi).nom, ip: vip }) + ' ' + K.t('Aucune bascule ni alerte à son sujet jusqu\'à sa sortie de maintenance.')]
      : etat === 'panne'
      ? ['ko', K.t('{n} injoignable', { n: lui.nom }), K.t('Plus de nouvelles de {n} ni par la réplication ni par le management.', { n: lui.nom }) + ' '
        + K.t(moi.role === 'active' ? '{m} sert l\'adresse {ip}.' : '{m} prend le relais après 10 s sans nouvelles.', { m: moi.nom, ip: vip })]
      : etat === 'maint'
        ? ['warn', K.t('Maintenance de {n}', { n: souci.nom }), K.t('{a} sert l\'adresse {ip} et retient ce qui change ; au retour de {s}, seules les données modifiées lui sont recopiées.',
          { a: actif.nom, ip: vip, s: souci.nom })]
        : cpEtat === 'ko' ? ['warn', 'Réplication coupée', K.t('{a} sert l\'adresse {ip} et retient ce qui change ; {s} n\'est plus à jour et ne peut pas prendre le relais tant que la réplication n\'est pas revenue (resynchronisation automatique au retour).',
          { a: actif.nom, ip: vip, s: secours.nom })]
        : hbEtat === 'partiel' ? ['warn', 'Surveillance par un seul chemin', K.t('Les deux serveurs se voient encore par {x} ; rebranchez {y} pour retrouver la double surveillance.',
          { x: K.t(okR ? 'la réplication' : 'le management'), y: K.t(okR ? 'le management' : 'la réplication') })]
        : ['ok', 'Tout va bien', K.t('{a} est actif et sert l\'adresse {ip}. Chaque écriture est copiée sur {s} avant d\'être confirmée ; {s2} est prêt à prendre le relais.',
          { a: actif.nom, ip: vip, s: secours.nom, s2: secours.nom })];
    // débit actuel de chaque lien (1.9.7) : carte de chaque nœud (ce nœud : daemon.debits, l'autre : son battement)
    // (ce nœud : ses compteurs ; l'autre : ceux de son battement), management et stockage sur l'étiquette de leur câble
    [['a', A], ['b', B]].forEach(([x, n]) => {
      [['l-mi-', 'mgmt'], ['l-mv-', 'mgmt'], ['l-si-', 'storage'], ['l-sv-', 'storage']]
        .forEach(([k, r]) => { if (t[k + x] && c[k + x] !== 'et ko') t[k + x] = avecDebit(t[k + x], debitDe(st, n.nom, r)); });
    });
    // lien HA et réplication, au milieu : les battements passent par la carte de réplication (et le management), donc
    // un seul débit, celui de la carte de réplication de ce nœud ; rien quand le lien est coupé
    // maquette : « ens256 · 405 Mo/s » au-dessus ; coupé : « ens256 · 0 Mo/s » et « — coupé (maintenance) » en rouge
    t['l-rep-d'] = '';
    if (coupe) {
      t['l-rep-d'] = (moi.repIf || '?') + ' · ' + debit(0); c['l-rep-d'] = 'et ko';
      t['l-rep'] = '— ' + K.t('coupé (maintenance)'); c['l-rep'] = 'et ko';
    } else if (cpEtat === 'ok') {
      const o = debitDe(st, moi.nom, 'replication');
      if (o !== null && o !== undefined) { t['l-rep-d'] = (moi.repIf || '?') + ' · ' + debit(o); c['l-rep-d'] = 'et rp'; }
    }
    const live = { etat, var: v, rep1: !/^bond/.test(moi.repIf || '') && !deuxRep, expl, t, c, actif: cote(actif), souci: souci ? cote(souci) : '', hb: hbEtat, cp: cpEtat, down };
    // icône « ouvrir l'interface » à côté du nom de chaque nœud (2026-12-20)
    live.h = {};
    [A, B].forEach((n) => { if (n.mgmt) live.h['c-nom-' + cote(n)] = live.h['s-nom-' + cote(n)] = 'https://' + n.mgmt + '/'; });
    if (a.mode === 'aa') actifActif(st, live, { moi, lui, A, B, cote, etat, souci, coupe });
    const sch = K.haSchema(live);
    barresNoeuds(sch, st, { [A.nom]: 'a', [B.nom]: 'b' });
    return avecEtapes(sch, st);
  }

  /* Actif / actif avec témoin : deux adresses (A = ressource kha, B = khb), chacune vers le nœud qui sert ses données,
     état de la copie de chaque ensemble, témoin (2026-12-20). Nœuds toujours fixes : 01a à gauche, 01b à droite. */
  const NOM_RES = { kha: 'A', khb: 'B' };
  function actifActif(st, live, o) {
    const a = st.agent, d = st.daemon || {}, p = d.peer || {}, R = a.ressources || {}, { moi, lui, A, B, cote } = o, t = live.t, c = live.c;
    const tient = (n, r) => (n === moi ? (R[r] || {}).role === 'active' : n.vivant && !n.coupe && ((p.res || {})[r] || {}).role === 'active');
    const porteur = (r) => [A, B].find((n) => tient(n, r)) || null;
    const vipA = sansPrefixe(a.vip), vipB = sansPrefixe(a.vip_b);
    // adresse de gauche = ressource dont le nœud préféré est 01a (gauche) : pas de liens croisés (2026-12-20)
    const rg = (R.kha || {}).pref === B.nom ? 'khb' : 'kha', rd = rg === 'kha' ? 'khb' : 'kha';
    const vipDe = (r) => (r === 'kha' ? vipA : vipB);
    const pa = porteur(rg), pb = porteur(rd);
    live.mode = 'aa'; live.pa = pa ? cote(pa) : ''; live.pb = pb ? cote(pb) : '';
    live.actif = live.pa || live.pb || 'a';
    const cs = (r) => ((R[r] || {}).drbd || {}).cs, dk = (r, n) => ((R[r] || {}).drbd || {})[n === moi ? 'disk' : 'peer_disk'];
    const toutCopie = ['kha', 'khb'].every((r) => cs(r) === 'Connected');
    const sync = ['kha', 'khb'].map((r) => [r, (R[r] || {}).drbd || {}]).filter(([, x]) => x.sync !== undefined);
    t.vip = vipDe(rg); t['vip-b'] = vipDe(rd);
    t['nom-pa'] = K.t('Adresse du stockage {l}', { l: NOM_RES[rg] }); t['nom-pb'] = K.t('Adresse du stockage {l}', { l: NOM_RES[rd] });
    t['vers-pa'] = pa ? K.t('pointe vers {n}', { n: pa.nom }) : 'personne ne la sert';
    t['vers-pb'] = pb ? K.t('pointe vers {n}', { n: pb.nom }) : 'personne ne la sert';
    c['vers-pa'] = pa ? 'cible' : 'cible ko-t'; c['vers-pb'] = pb ? 'cible' : 'cible ko-t';
    t.cp1 = sync.length ? K.t('Resynchronisation {p}', { p: sync.map(([r, x]) => NOM_RES[r] + ' ' + x.sync + ' %').join(', ') })
      : toutCopie ? 'A et B copiées en temps réel' : K.t('Copie arrêtée : {l}', { l: ['kha', 'khb'].filter((r) => cs(r) !== 'Connected').map((r) => NOM_RES[r]).join(' ' + K.t('et') + ' ') });
    t.cp2 = toutCopie && !sync.length ? 'sur les deux serveurs' : ['kha', 'khb'].map((r) => NOM_RES[r] + ' ' + (cs(r) || K.t('arrêtée'))).join(' · ');
    c.cp1 = toutCopie || sync.length ? 'et' : 'et ko';
    if (!toutCopie) live.cp = 'ko';
    const sert = (n) => ['kha', 'khb'].filter((r) => tient(n, r)).map((r) => NOM_RES[r]);
    [['a', A], ['b', B]].forEach(([x, n]) => {
      const s_ = sert(n);
      const [rl, rc] = !n.vivant ? ['Injoignable', 'ko'] : n.maint ? ['Maintenance', 'warn'] : s_.length ? [s_.length > 1 ? 'Actif pour A et B' : 'Actif', 'ok'] : ['En attente', 'on'];
      t['c-sert-' + x] = rl; c['c-sert-' + x] = 'etat ' + rc; c['c-pt-' + x] = 'pt ' + rc;
      t['s-role-' + x] = rl; c['s-role-' + x] = 'etat ' + rc; c['s-pt-' + x] = 'pt ' + rc;
      const aj = ['kha', 'khb'].map((r) => [r, dk(r, n)]);
      const don = !n.vivant ? ['Injoignable', 'ko-t']
        : aj.every(([r, v]) => v === 'UpToDate' && cs(r) === 'Connected') ? ['A et B à jour', '']
          : [aj.map(([r, v]) => NOM_RES[r] + ' ' + (v === 'UpToDate' ? K.t(cs(r) === 'Connected' || tient(n, r) ? 'à jour' : 'en retard') : (v || '?'))).join(' · '), 'warn-t'];
      t['c-don-' + x] = don[0]; c['c-don-' + x] = 'donnee ' + don[1];
      const vips = [tient(n, 'kha') ? vipA : null, tient(n, 'khb') ? vipB : null].filter(Boolean);
      t['s-pillv-' + x] = vips.length ? vips.join(' · ') : 'aucune adresse';
      t['s-pillab-' + x] = s_.length ? (s_.length > 1 ? '' : K.t('adresse {l}', { l: s_[0] })) : 'reprise si besoin';
      c['s-pill-' + x] = vips.length ? 'pill st' : 'pill attente';
      c['s-pillip-' + x] = vips.length ? 'pill-ip' : 'pill-ip off'; c['s-pillt-' + x] = vips.length ? 'pill-t' : 'pill-t off';
      t['s-dk-' + x] = K.t('Disques HA : {d}', { d: K.t(don[0]) });
    });
    t.acces = 'accès via A ou B';
    // témoin : vu par ce nœud, et ce qu'il dit du partenaire
    const tm = d.temoin || {}, tmMoi = !!tm.ok, tmLui = tm.pair !== null && tm.pair !== undefined && tm.pair < 5;
    live.tm = [tmMoi ? null : cote(moi), tmLui ? null : cote(lui)].filter(Boolean);
    if (!tmMoi && !tmLui) live.tm.push('ko');
    t['tm-ip'] = (a.temoin || '?') + (tmMoi ? '' : ' — ' + K.t('injoignable'));
    c['tm-ip'] = tmMoi ? 'sous' : 'sous ko-t';
    t.tm = !tmMoi ? K.t('injoignable depuis {n}', { n: moi.nom }) : !tmLui ? K.t('ne voit plus {n}', { n: lui.nom }) : 'voit les deux serveurs';
    c.tm = tmMoi && tmLui ? 'sous' : 'sous ko-t';
    t.tm2 = K.t('il départage {a} et {b} si l\'un ne répond plus', { a: A.nom, b: B.nom });
    const qui = (r) => { const n = porteur(r); return n ? n.nom : K.t('personne'); };
    live.expl = o.coupe
      ? ['warn', K.t('Maintenance de {n}', { n: o.coupe.nom }), K.t('{n} en maintenance — réplication et lien HA coupés volontairement. {o} sert {r} seul et retient ce qui change ; à la sortie : lien HA d\'abord, resynchronisation ensuite, puis retour des données de {n}.',
        { n: o.coupe.nom, o: (o.coupe === moi ? lui : moi).nom, r: sert(o.coupe === moi ? lui : moi).join(' ' + K.t('et') + ' ') || '—' }) + ' ' + K.t('Aucune bascule ni alerte à son sujet jusqu\'à sa sortie de maintenance.')]
      : !lui.vivant
      ? ['ko', K.t('{n} injoignable', { n: lui.nom }), K.t('Plus de nouvelles de {n} ni par la réplication ni par le management.', { n: lui.nom }) + ' '
        + (tmMoi ? (tmLui ? K.t('Le témoin voit encore {l} : {m} ne prend rien (simple coupure de liens).', { l: lui.nom, m: moi.nom })
          : K.t('Le témoin ne le voit plus non plus : {m} reprend ses données après 20 s.', { m: moi.nom })) : K.t('Le témoin ne répond pas non plus : {m} se met en retrait pour ne rien servir en double.', { m: moi.nom }))
        + ' ' + K.t('A → {a}, B → {b}.', { a: qui('kha'), b: qui('khb') })]
      : o.etat === 'maint'
        ? ['warn', K.t('Maintenance de {n}', { n: o.souci.nom }), K.t('{o} sert {r}. Au retour de {n}, seules les données modifiées lui sont recopiées, puis ses données lui reviennent toutes seules.',
          { o: (o.souci === moi ? lui : moi).nom, r: sert(o.souci === moi ? lui : moi).join(' ' + K.t('et') + ' '), n: o.souci.nom })]
        : !toutCopie ? ['warn', 'Réplication coupée', K.t('Chaque nœud garde ce qu\'il sert (A → {a}, B → {b}) et retient ce qui change ; le témoin empêche tout vol de données tant que les deux nœuds sont vivants. Resynchronisation automatique au retour du lien.',
          { a: qui('kha'), b: qui('khb') })]
        : !tmMoi || !tmLui ? ['warn', 'Témoin injoignable', K.t('Rien ne bouge : A → {a}, B → {b}. Sans témoin, une panne d\'un nœud ne serait pas reprise automatiquement.', { a: qui('kha'), b: qui('khb') })]
        : ['ok', 'Tout va bien', K.t('{x} et {y} servent chacun leurs données : A ({va}) → {a}, B ({vb}) → {b}. Chaque écriture est copiée sur l\'autre nœud avant d\'être confirmée ; le témoin {t} voit les deux.',
          { x: A.nom, y: B.nom, va: vipA, a: qui('kha'), vb: vipB, b: qui('khb'), t: a.temoin || '' })];
  }

  /* 3 nœuds sans témoin (2026-12-20) : nœuds fixes dans l'ordre de l'anneau (nœud 1 à gauche), adresse A/B/C vers le
     nœud qui la sert réellement, état de chaque copie, liens coupés, cadres des nœuds en maintenance / injoignables. */
  const RES3 = [['kha', 'A'], ['khb', 'B'], ['khc', 'C']];
  function schemaN3(st) {
    const a = st.agent, d = st.daemon || {}, P = d.peers || {}, vivants = d.peers_alive || {}, seen = d.seen || {};
    const X = ['a', 'b', 'c'];
    const N = (a.nodes || []).map((n, i) => {
      const moi = n.name === a.node, p = P[n.name] || {};
      const res = moi ? Object.fromEntries(Object.entries(a.ressources || {}).map(([r, x]) => [r, { role: x.role, disk: (x.drbd || {}).disk, cs: (x.drbd || {}).cs,
        pdsk: (x.drbd || {}).peer_disk, sync: (x.drbd || {}).sync }])) : (p.res || {});
      const cp = moi ? !!a.coupe_lien : (a.pairs_coupes || []).includes(n.name);
      return { x: X[i], i, nom: n.name, moi, coupe: cp, vivant: moi || cp || !!vivants[n.name], maint: cp || (moi ? a.maintenance : !!p.maint), res: cp && !moi ? {} : res,
        mgmt: n.mgmt_ip, rep: n.rep_ip, roles: (moi ? a.roles : p.roles) || {}, mgmtIf: moi ? a.mgmt_iface : p.mgmt_iface,
        stIf: moi ? a.iface : p.iface, st: sansPrefixe(moi ? a.st_ip : p.st_ip), repIf: moi ? a.rep_iface : p.rep_iface };
    });
    const tient = (n, r) => n.vivant && (n.res[r] || {}).role === 'active';
    const porteur = (r) => N.find((n) => tient(n, r)) || null;
    // état de la copie d'une ressource : vu par un nœud vivant qui la porte (le serveur d'abord)
    const vue = (r) => { const n = porteur(r) || N.find((m) => m.vivant && m.res[r]); return n ? n.res[r] : {}; };
    const t = {}, c = {}, p3 = [], cp3 = [], sync3 = [], s3 = [], down3 = [];
    RES3.forEach(([r, L]) => {
      const n = porteur(r), v = vue(r);
      t['n3-vip-' + L] = sansPrefixe((a.vips || {})[r]);
      t['n3-vers-' + L] = n ? K.t('pointe vers {n}', { n: n.nom }) : 'personne ne la sert';
      c['n3-vers-' + L] = n ? 'cible' : 'cible ko-t';
      if (n) p3.push(L + '-' + n.x);
      if (/Sync/.test(v.cs || '')) { sync3.push(L); t['n3-cp-' + L] = K.t('resynchro {l}', { l: L + (v.sync !== undefined ? ' ' + v.sync + ' %' : '') }); }
      else if (v.cs === 'Connected') t['n3-cp-' + L] = K.t('copie {l}', { l: L });
      else { cp3.push(L); t['n3-cp-' + L] = K.t('copie {l} coupée', { l: L }); }
    });
    const etatCopie = (n, r) => {
      const x = n.res[r] || {};
      if (!x.disk) return '?';
      // copie intacte sans pair joignable : ni prouvée à jour ni en retard (un nœud seul ne peut pas le savoir)
      if (x.disk === 'UpToDate') return x.cs === 'Connected' || tient(n, r) ? 'à jour' : 'non confirmée';
      if (/Inconsistent/.test(x.disk) && /Sync/.test(x.cs || '')) return 'en resynchro' + (x.sync !== undefined ? ' ' + x.sync + ' %' : '');
      return x.disk === 'Outdated' ? 'en retard' : x.disk;
    };
    N.forEach((n) => {
      const own = RES3[n.i], cp = RES3[(n.i + 2) % 3];
      const sert = RES3.filter(([r]) => tient(n, r)).map(([, L]) => L);
      const [rl, rc] = !n.vivant ? ['Injoignable', 'ko'] : n.maint ? ['Maintenance', 'warn'] : sert.length ? [sert.length > 1 ? K.t('Actif pour {l}', { l: sert.join(' ' + K.t('et') + ' ') }) : 'Actif', 'ok'] : ['En attente', 'on'];
      if (!n.vivant) s3.push(n.x + '-panne'); else if (n.maint) s3.push(n.x + '-maint');
      t['c3-nom-' + n.x] = n.nom; t['c3-etat-' + n.x] = rl; c['c3-etat-' + n.x] = 'etat ' + rc; c['c3-pt-' + n.x] = 'pt ' + rc;
      t['s3-nom-' + n.x] = n.nom; t['s3-role-' + n.x] = rl; c['s3-role-' + n.x] = 'etat ' + rc; c['s3-pt-' + n.x] = 'pt ' + rc;
      const e1 = etatCopie(n, own[0]), e2 = etatCopie(n, cp[0]);
      // texte court (cadre du nœud) : le pourcentage de resynchro est déjà sur le lien ; même état → une seule fois
      const court = (e) => e.replace(/ [0-9.]+ %$/, ''), k1 = court(e1), k2 = court(e2);
      const don = !n.vivant ? K.t('Injoignable') : k1 === 'non confirmée' && k2 === 'non confirmée' ? K.t('{o}, copie de {c} à confirmer', { o: own[1], c: cp[1] })
        : k1 === k2 ? K.t('{o} et copie {c} {e}', { o: own[1], c: cp[1], e: K.t(k1) })
        : K.t('{o} {e1} · copie {c} {e2}', { o: own[1], e1: K.t(k1), c: cp[1], e2: K.t(k2) });
      const ok = n.vivant && /à jour/.test(etatCopie(n, own[0])) && /à jour/.test(etatCopie(n, cp[0]));
      t['c3-don-' + n.x] = don; c['c3-don-' + n.x] = 'donnee ' + (n.vivant ? (ok ? '' : 'warn-t') : 'ko-t');
      t['s3-dk-' + n.x] = n.vivant ? K.t('Disques HA : {d}', { d: don }) : 'Disques HA : injoignable'; c['s3-dk-' + n.x] = 'sous ' + (ok ? '' : n.vivant ? 'warn-t' : 'ko-t');
      t['s3-mi-' + n.x] = n.mgmtIf || '?'; t['s3-mip-' + n.x] = n.mgmt || '?'; t['l3-mi-' + n.x] = avecDebit(n.mgmtIf || '?', debitDe(st, n.nom, 'mgmt'));
      t['s3-ri-' + n.x] = n.repIf || '?'; t['s3-rip-' + n.x] = n.rep || '?'; t['l3-ri-' + n.x] = avecDebit(n.repIf || '?', debitDe(st, n.nom, 'replication'));
      const vl = (i) => (String(i || '').includes('.') ? 'VLAN ' + i.split('.')[1] : '');
      t['s3-sv-' + n.x] = vl(n.stIf) || (n.stIf && n.stIf === n.mgmtIf ? 'même port' : n.mgmtIf && n.mgmtIf.includes('.') ? 'sans VLAN' : 'port séparé');
      t['s3-mv-' + n.x] = vl(n.mgmtIf);
      t['s3-si-' + n.x] = n.stIf || '?'; t['s3-sip-' + n.x] = n.st || '?'; t['l3-si-' + n.x] = avecDebit(n.stIf || '?', debitDe(st, n.nom, 'storage'));
      const vips = RES3.filter(([r]) => tient(n, r)).map(([r]) => sansPrefixe(a.vips[r]));
      t['s3-pillv-' + n.x] = vips.length ? vips.join(' · ') : 'aucune adresse';
      t['s3-pillt-' + n.x] = sert.length === 1 ? K.t('adresse {l}', { l: sert[0] }) : sert.length ? '' : 'reprise si besoin';
      c['s3-pill-' + n.x] = vips.length ? 'pill st' : 'pill attente';
      c['s3-pillip-' + n.x] = vips.length ? 'pill-ip' : 'pill-ip off'; c['s3-pillt-' + n.x] = vips.length ? 'pill-t' : 'pill-t off';
      // liens coupés : interface d'un rôle arrêtée (câble débranché) ; nœud injoignable : tous ses liens
      const bas = (role) => !n.vivant || (n.roles[role] || []).some((e) => e.up === false);
      [['mg', 'mgmt'], ['rp', 'replication'], ['st', 'storage']].forEach(([k, role]) => { if (bas(role)) down3.push(k + '-' + n.x); });
    });
    const moi = N.find((n) => n.moi) || N[0];
    const vu = (x) => (x === null || x === undefined ? K.t('jamais') : x + ' s');
    t['n3-surv'] = K.t('{m} voit {l}', { m: moi.nom, l: N.filter((n) => !n.moi).map((n) => K.t('{n} il y a {r} (réplication) · {g} (management)',
      { n: n.nom, r: vu((seen[n.nom] || {}).repl), g: vu((seen[n.nom] || {}).mgmt) })).join(' ; ') });
    t['n3-quorum'] = K.t('Majorité : {n} nœud(s) sur 3 se voient ; un nœud seul gèle ses écritures et lâche ses adresses.', { n: 1 + N.filter((n) => !n.moi && n.vivant).length });
    // schémas réunis (1.9.7) : progression des resynchronisations sous le raccordement (vide sinon)
    t['n3-sync'] = sync3.map((L) => t['n3-cp-' + L]).join(' · ');
    t['c3-mg'] = a.mgmt_net || '';
    t['c3-rp-net'] = a.rep_net || '';
    t['c3-rp'] = 'non routé';
    t['c3-st'] = reseau(a.vip);
    t['surv3'] = K.t('Surveillance par deux chemins entre les trois nœuds : la réplication ({r}) et le management ({m}).', { r: moi.repIf || '?', m: moi.mgmtIf || '?' });
    t['t-setup'] = 'Raccordement'; t['t-setup2'] = 'cluster ' + a.cluster;
    const morts = N.filter((n) => !n.vivant), maints = N.filter((n) => n.vivant && n.maint);
    const qui = RES3.map(([r, L]) => L + ' → ' + ((porteur(r) || {}).nom || K.t('personne'))).join(', ');
    const expl = morts.length > 1 ? ['ko', 'Deux nœuds injoignables', K.t('{m} est seul : sans majorité il ne sert rien (écritures gelées, adresses lâchées) plutôt que de risquer des données divergentes. Il reprend dès qu\'un autre nœud revient.', { m: moi.nom }) + ' ' + qui + '.']
      : morts.length ? ['ko', K.t('{n} injoignable', { n: morts[0].nom }), K.t('Plus de nouvelles de {n} ni par la réplication ni par le management.', { n: morts[0].nom }) + ' '
        + K.t('Les deux autres nœuds ont la majorité : son voisin reprend ses données s\'il en a la copie à jour.') + ' ' + qui + '.']
      : maints.length ? ['warn', K.t('Maintenance de {n}', { n: maints.map((n) => n.nom).join(' ' + K.t('et') + ' ') }), K.t('Ses données sont servies par son voisin. Au retour, seules les données modifiées lui sont recopiées, puis ses données lui reviennent toutes seules.') + ' ' + qui + '.']
      : cp3.length ? ['warn', K.t('Copie coupée : {l}', { l: cp3.join(', ') }), K.t('Chaque nœud garde ce qu\'il sert ({q}) et retient ce qui change ; resynchronisation automatique au retour du lien.', { q: qui })]
      : sync3.length ? ['warn', K.t('Resynchronisation {p}', { p: sync3.join(', ') }), K.t('Les copies se remettent à jour ; tant qu\'une copie n\'est pas à jour, son nœud ne peut pas reprendre ces données.') + ' ' + qui + '.']
      : ['ok', 'Tout va bien', K.t('Chaque nœud sert ses données ({l}). Chaque écriture est copiée sur le nœud voisin avant d\'être confirmée ; les trois se surveillent.',
        { l: RES3.map(([r, L]) => L + ' ' + sansPrefixe(a.vips[r]) + ' → ' + ((porteur(r) || {}).nom || '?')).join(', ') })];
    // raccordement : stockage en VLAN sur le port du management (vst), management en VLAN sur le port du stockage
    // (vmg), sinon ports séparés ; d'après les interfaces de ce nœud (« lien.numéro » = VLAN créé par kstore)
    const lien = (i) => String(i || '').split('.')[0];
    const varN3 = a.iface === a.mgmt_iface ? 'vst'
      : a.iface && a.iface.includes('.') && lien(a.iface) === lien(a.mgmt_iface) ? 'vst'
      : a.mgmt_iface && a.mgmt_iface.includes('.') && lien(a.mgmt_iface) === lien(a.iface) ? 'vmg' : 'port';
    const hl = {};
    N.forEach((n) => { if (n.mgmt) hl['c3-nom-' + n.x] = hl['s3-nom-' + n.x] = 'https://' + n.mgmt + '/'; });
    const nc = N.filter((n) => n.coupe);
    const expl2 = nc.length ? ['warn', K.t('Maintenance de {n}', { n: nc.map((n) => n.nom).join(' ' + K.t('et') + ' ') }),
      K.t('{n} en maintenance — réplication et lien HA coupés volontairement. Ses données sont servies par son voisin ; à la sortie : lien HA d\'abord, resynchronisation ensuite, puis retour de ses données.', { n: nc.map((n) => n.nom).join(' ' + K.t('et') + ' ') }) + ' ' + qui + '. ' + K.t('Aucune bascule ni alerte à son sujet jusqu\'à sa sortie de maintenance.')] : expl;
    const sch = K.haSchema({ etat: 'ok', mode: 'n3', var: varN3, expl: expl2, t, c, p3, cp3, sync3, s3, down3, actif: 'a', hb: 'ok', cp: 'ok', h: hl });
    barresNoeuds(sch, st, Object.fromEntries(N.map((n) => [n.nom, n.x])));
    return avecEtapes(sch, st);
  }

  /* Étapes de la dernière entrée / sortie de maintenance (demande du 2026-12-24) : affichées sous les deux
     schémas tant que la procédure tourne, a échoué ou que le nœud est en maintenance. */
  const ETAPE = {
    entree: { bascule: 'Bascule des données vers l\'autre nœud', replication: 'Réplication coupée proprement', lien: 'Lien HA coupé proprement' },
    sortie: { lien: 'Lien HA rétabli et cohérence vérifiée', synchro: 'Resynchronisation jusqu\'à UpToDate/UpToDate', activation: 'Nœud remis en service' },
    arret: { services: 'Services du cluster arrêtés' },
    reprise: { reprise: 'Cluster remis en service par ce nœud' },
  };
  const SENS = { entree: 'Entrée en maintenance', sortie: 'Sortie de maintenance', arret: 'Arrêt du cluster', reprise: 'Remise en service du cluster' };
  const ETAT_ETAPE = { attente: ['à faire', 'off'], encours: ['en cours', 'warn'], fait: ['fait', 'ok'], echec: ['échec', 'ko'] };
  function avecEtapes(el, st) {
    const a = st.agent, pr = (st.daemon || {}).proc || {};
    if (!pr.sens || !(pr.etapes || []).length) return el;
    const recent = !pr.fin || pr.erreur || a.maintenance || Date.now() / 1000 - pr.fin < 120;
    if (!recent) return el;
    const hm = (t) => (t ? new Date(t * 1000).toLocaleTimeString(K.locale()) : '');
    const bloc = () => h('div', { class: 'ha-etapes' + (pr.erreur ? ' ko' : pr.fin ? ' ok' : ' warn') },
      h('b', {}, K.t(SENS[pr.sens] || pr.sens) + ' — ' + a.node + (pr.fin ? (pr.erreur ? ' — ' + K.t('échec') : ' — ' + K.t('terminée')) : ' — ' + K.t('en cours'))),
      h('ol', {}, ...(pr.etapes || []).map((e) => {
        const [lib, cl] = ETAT_ETAPE[e.etat] || [e.etat, 'off'];
        return h('li', { class: 'et-' + cl }, h('span', { class: 'pt-' + cl }),
          h('span', { class: 'et-lib' }, K.t(((ETAPE[pr.sens] || {})[e.id]) || e.id)),
          h('span', { class: 'et-etat' }, K.t(lib) + (e.t ? ' · ' + hm(e.t) : '')),
          e.detail ? h('span', { class: 'et-detail mono' }, e.detail) : null);
      })));
    el.querySelectorAll('.explication').forEach((b) => b.parentNode.insertBefore(bloc(), b));
    return el;
  }

  K.haSchemaReel = function (st) {
    return st && st.agent && st.agent.mode === 'n3' ? schemaN3(st) : schemaReel(st);
  };
})();
