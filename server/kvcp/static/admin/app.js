// SPDX-License-Identifier: AGPL-3.0-or-later
// kstore-vcenter — écrans d'administration propres à l'appliance : état, enregistrement dans vCenter,
// sauvegarde de l'application, ports. Barre, menus, connexion, assistant de premier démarrage, comptes et accès, page Sécurité,
// Setup, alertes, journaux, audit, compte, système immuable et À propos : ksocle (/static/socle/, /ksocle/appliance/), jamais recopiés ici. Les vues du vSphere Client
// (/kvcp/) sont une autre application (ui/).
// $, $$, esc, octets, api, toast, MOI, aLeRole, LANGUE viennent de socle/noyau.js et socle/langue.js.
/* global $, $$, esc, octets, api, MOI, aLeRole, LANGUE, kyTheme, ICA, SOCLE, entetePage, confirmer, dialogue, avecReauth, avecPreuve, toast,
   textes, coquille, estAnnulation, texteRefus, IMMUABLE_CARTES, imCarte, imNote, window */
const langue = LANGUE;
const NOM = 'kstore-vcenter';
const T = {
  fr: {
    accroche: 'Vos datastores kstore, dans le vSphere Client.', sv_reconnecter: 'Se reconnecter',
    fonctions: 'Enregistrement du plugin dans un ou plusieurs vCenter|Système en lecture seule, vérifié à chaque démarrage|Sauvegarde chiffrée de l\'application',
    mdp: 'Mot de passe', enregistrer: 'Enregistrer', port: 'Port', empreinte: 'Empreinte SHA-256 du certificat', autosigne: 'auto-signé',
    taille: 'Taille', source: 'Source', date: 'Date', statut: 'Statut', fichier: 'Fichier', fait: 'Fait.', ports: 'Ports',
    ap_desc: 'Plugin kstore pour le vSphere Client : datastores, snapshots, chemins et clusters HA kstore gérés depuis vCenter.',
    inchange: 'inchangé (laisser vide)', sujet: 'Sujet', emetteur: 'Émetteur', validite: 'Validité',
    telecharger: 'Télécharger', resultat: 'Résultat', appbackup: 'Sauvegarde de l\'application',
    sv_intro: 'La sauvegarde de l\'application (fichier .kbak chiffré) remet l\'appliance exactement dans son état : base complète (systèmes kstore, vCenter enregistrés, BMC, politiques de snapshots, historique, journal d\'audit), clés et secrets, certificat, comptes et accès à l\'administration.',
    sv_etat: 'État', sv_reussie: 'Dernière réussite', sv_prochaine: 'Prochaine sauvegarde planifiée', sv_aucune: 'aucune', sv_lancer: 'Sauvegarder maintenant',
    sv_lancee: 'Sauvegarde créée : {0}', sv_planif: 'Sauvegarde planifiée', sv_actif: 'Activer la sauvegarde planifiée', sv_frequence: 'Fréquence',
    sv_quotidienne: 'quotidienne', sv_hebdomadaire: 'hebdomadaire', sv_jour: 'Jour (hebdomadaire)', sv_j0: 'lundi', sv_j1: 'mardi', sv_j2: 'mercredi', sv_j3: 'jeudi',
    sv_j4: 'vendredi', sv_j5: 'samedi', sv_j6: 'dimanche', sv_heure: 'Heure (heure de l\'appliance)', sv_retention: 'Fichiers gardés sur la destination',
    sv_destination: 'Destination', sv_type: 'Type', d_smb: 'SMB 2/3 (NAS, serveur Windows)', d_nfs: 'NFS v3', d_sftp: 'SFTP', sv_hote: 'Serveur (nom DNS ou IP)',
    sv_partage: 'Partage', sv_export: 'Export NFS', sv_chemin: 'Dossier (facultatif)', sv_util: 'Utilisateur', sv_domaine: 'Domaine (facultatif)',
    sv_mdp: 'Mot de passe de la destination', sv_phrase: 'Phrase de passe des sauvegardes (12 caractères au moins)', sv_phrase2: 'Confirmation de la phrase de passe',
    sv_phrase_aide: 'Gardée chiffrée sur l\'appliance pour les sauvegardes planifiées, jamais réaffichée. À conserver aussi hors de l\'appliance : sans elle, une sauvegarde ne peut pas être restaurée.',
    sv_phrases_diff: 'Les deux phrases de passe diffèrent.', sv_tester: 'Tester la destination',
    sv_test_ok: 'Destination joignable : écriture, relecture, liste et suppression réussies ({0}).', sv_locales: 'Sauvegardes sur l\'appliance',
    sv_distantes: 'Sauvegardes sur la destination', sv_lister: 'Lister', sv_cree: 'Créée le', sv_hote_src: 'Appliance', sv_origine: 'Origine', sv_restaurer: 'Restaurer',
    sv_apercu: 'Contrôler le fichier', sv_envoyer: 'Envoyer un fichier .kbak', sv_restau_titre: 'Restaurer une sauvegarde',
    sv_restau_aide: 'Depuis un fichier .kbak de votre poste, une sauvegarde de l\'appliance ou la destination réglée. L\'état courant est sauvegardé automatiquement avant la restauration, avec la phrase de passe donnée.',
    sv_restau_ok: 'Restauration terminée (sauvegarde du {0}, version {1}, appliance {2}). État précédent sauvegardé : {3}. Le service redémarre.',
    sv_confirmer: 'Restaurer {0} ? L\'état actuel de l\'appliance sera remplacé.',
    sv_elements: 'contrôlée : {0} éléments, {1}, empreintes SHA-256 identiques au manifeste',
    sv_ports: 'Flux sortants vers la destination : SMB 445/TCP, NFS 2049/TCP et 111/TCP (portmapper), SFTP 22/TCP (page Ports).', sv_echec: 'échec', sv_ok: 'réussie',
    sv_planifiee: 'planifiée', sv_manuelle: 'manuelle', sv_locale: 'sur l\'appliance seulement', sv_phrase_definie: 'enregistrée', non: 'Non',
    oui: 'Oui', version: 'Version', noms: 'Noms', hors_validite: 'hors validité',
    accueil: 'État de l\'appliance', appliance: 'Appliance', contenu: 'Contenu', vcenter: 'Enregistrement dans vCenter', vcenters: 'vCenter enregistrés',
    systemes: 'Systèmes kstore', adresse_publiee: 'Adresse publiée vers vCenter', empreinte_cert: 'Empreinte du certificat (SHA-256)',
    derniere_sauvegarde: 'Dernière sauvegarde de l\'application', vc_enregistre_le: 'Enregistré le', vc_version_plugin: 'Version du plugin',
    vc_aucun: 'Le plugin n\'est enregistré dans aucun vCenter.',
    vc_attente: 'Enregistrement préparé au déploiement de l\'OVA, en attente de confirmation : vCenter {0}, compte {1}.', vc_voir_certificat: 'Voir le certificat',
    vc_attente_titre: 'Enregistrer le plugin dans vCenter',
    vc_attente_texte: 'Valeurs saisies au déploiement de l\'OVA : vCenter {0}, compte {1}. Le mot de passe est conservé chiffré dans l\'appliance : rien à ressaisir.',
    vc_attente_differente: 'Enregistrement automatique refusé : l\'empreinte fournie au déploiement ({0}) ne correspond pas au certificat présenté par vCenter. Vérifiez ce certificat avant de lui faire confiance.',
    vc_cert_titre: 'Certificat et vCenter', vc_cert_aide: 'vCenter n\'accepte que le certificat présenté à l\'enregistrement du plugin. Après un changement de certificat, réenregistrer le plugin dans chaque vCenter ; d\'ici là, il ne répond plus dans le vSphere Client.',
    vc_certificat_de: 'Certificat présenté par {0}', vc_question: 'Faire confiance à ce certificat et enregistrer le plugin ?',
    vc_sans_certificat: 'Le certificat du vCenter n\'a pas pu être lu.', vc_relire: 'Relire le certificat',
    vc_aide: 'Le plugin apparaît dans le vSphere Client de chaque vCenter où il est enregistré. Le certificat du vCenter est lu puis comparé : rien n\'est envoyé à un serveur dont l\'empreinte n\'a pas été acceptée.',
    vc_form: 'Enregistrer ou retirer le plugin', vc_adresse: 'Adresse du vCenter', vc_adresse_aide: 'Nom DNS ou IP, port facultatif (https:// accepté).',
    vc_lire: 'Lire le certificat', vc_confiance: 'J\'ai vérifié cette empreinte : faire confiance à ce certificat', vc_utilisateur: 'Utilisateur vCenter',
    vc_adresse_appliance: 'Adresse de l\'appliance vue par vCenter',
    vc_compte_aide: 'Rôle Administrateur, ou rôle dédié avec les privilèges Extension.Register, Extension.Update et Extension.Unregister à la racine du vCenter. Le mot de passe n\'est pas conservé.',
    vc_etat: 'État', vc_retirer: 'Retirer', vc_retirer_confirmer: 'Retirer le plugin de {0} ? Il disparaît du vSphere Client ; les datastores ne sont pas touchés.',
    vc_retire: 'Plugin retiré de {0}.', vc_enregistre: 'Plugin enregistré dans {0} : recharger le vSphere Client (menu ☰ > kstore).',
    vc_mis_a_jour: 'Plugin mis à jour dans {0} : recharger le vSphere Client (menu ☰ > kstore).', vc_present: 'enregistré',
    vc_absent: 'Le plugin n\'est pas enregistré dans ce vCenter.', sv_dernier_echec: 'dernier essai en échec', sv_non_planifiee: 'non planifiée',
    sv_en_echec: 'Dernière sauvegarde en échec ({0}) :', sv_phrase_court: 'Phrase de passe de chiffrement', sv_phrase_absente: 'non choisie',
    sv_restauration: 'Dernière restauration', sv_avant: 'état d\'avant : {0}', sv_uid: 'UID NFS', sv_gid: 'GID NFS',
    sv_nfs_aide: 'L\'export doit accepter les ports source non privilégiés (option insecure). UID et GID : compte présenté au serveur NFS, propriétaire du dossier de destination.',
    sv_avant_restauration: 'avant restauration', sv_historique: 'Historique', sv_choisi: 'Fichier choisi', sv_phrase_fichier: 'Phrase de passe du fichier',
    sv_integrite: 'Intégrité', sv_politiques: 'Politiques de snapshots', sv_audit: 'Entrées du journal d\'audit', sv_cette_appliance: 'cette appliance : {0}',
    sv_identite: 'Adresse différente.',
    sv_identite_suite: 'Le certificat et l\'adresse publiée de cette appliance sont gardés ; réenregistrer ensuite le plugin dans vCenter.',
    sv_remplace: 'La restauration remplace tout l\'état de l\'appliance, puis redémarre le service.',
    sv_remplace_suite: 'Les comptes et accès deviennent ceux de la sauvegarde, si elle en porte.', sv_acces_repris: 'Se connecter avec un compte de la sauvegarde.',
    sv_acces_gardes: 'La sauvegarde ne porte pas d\'accès utilisable : les comptes de cette appliance sont gardés.',
  },
  en: {
    accroche: 'Your kstore datastores, in the vSphere Client.', sv_reconnecter: 'Sign in again',
    fonctions: 'Plug-in registration in one or more vCenters|Read-only system, verified at every boot|Encrypted application backup', mdp: 'Password', enregistrer: 'Save',
    port: 'Port', empreinte: 'Certificate SHA-256 fingerprint', autosigne: 'self-signed', taille: 'Size', source: 'Source',
    date: 'Date', statut: 'Status', fichier: 'File', fait: 'Done.', ports: 'Ports',
    ap_desc: 'kstore plug-in for the vSphere Client: kstore datastores, snapshots, paths and HA clusters managed from vCenter.',
    inchange: 'unchanged (leave empty)', sujet: 'Subject', emetteur: 'Issuer', validite: 'Validity',
    telecharger: 'Download', resultat: 'Result', appbackup: 'Application backup',
    sv_intro: 'The application backup (encrypted .kbak file) puts the appliance back exactly as it was: full database (kstore systems, registered vCenters, BMCs, snapshot policies, history, audit log), keys and secrets, certificate, administration accounts and access.',
    sv_etat: 'Status', sv_reussie: 'Last success', sv_prochaine: 'Next scheduled backup', sv_aucune: 'none', sv_lancer: 'Back up now', sv_lancee: 'Backup created: {0}',
    sv_planif: 'Scheduled backup', sv_actif: 'Enable the scheduled backup', sv_frequence: 'Frequency', sv_quotidienne: 'daily', sv_hebdomadaire: 'weekly',
    sv_jour: 'Day (weekly)', sv_j0: 'Monday', sv_j1: 'Tuesday', sv_j2: 'Wednesday', sv_j3: 'Thursday', sv_j4: 'Friday', sv_j5: 'Saturday', sv_j6: 'Sunday',
    sv_heure: 'Time (appliance time)', sv_retention: 'Files kept on the destination', sv_destination: 'Destination', sv_type: 'Type',
    d_smb: 'SMB 2/3 (NAS, Windows server)', d_nfs: 'NFS v3', d_sftp: 'SFTP', sv_hote: 'Server (DNS name or IP)', sv_partage: 'Share', sv_export: 'NFS export',
    sv_chemin: 'Folder (optional)', sv_util: 'User', sv_domaine: 'Domain (optional)', sv_mdp: 'Destination password',
    sv_phrase: 'Backup passphrase (at least 12 characters)', sv_phrase2: 'Confirm the passphrase',
    sv_phrase_aide: 'Kept encrypted on the appliance for scheduled backups, never shown again. Keep it outside the appliance too: without it, a backup cannot be restored.',
    sv_phrases_diff: 'The two passphrases differ.', sv_tester: 'Test the destination',
    sv_test_ok: 'Destination reachable: write, read back, list and delete succeeded ({0}).', sv_locales: 'Backups on the appliance',
    sv_distantes: 'Backups on the destination', sv_lister: 'List', sv_cree: 'Created', sv_hote_src: 'Appliance', sv_origine: 'Origin', sv_restaurer: 'Restore',
    sv_apercu: 'Check the file', sv_envoyer: 'Upload a .kbak file', sv_restau_titre: 'Restore a backup',
    sv_restau_aide: 'From a .kbak file on your computer, a backup on the appliance or the configured destination. The current state is backed up automatically before the restore, with the passphrase given.',
    sv_restau_ok: 'Restore finished (backup of {0}, version {1}, appliance {2}). Previous state saved: {3}. The service is restarting.',
    sv_confirmer: 'Restore {0}? The current state of the appliance will be replaced.',
    sv_elements: 'checked: {0} items, {1}, SHA-256 checksums identical to the manifest',
    sv_ports: 'Outbound flows to the destination: SMB 445/TCP, NFS 2049/TCP and 111/TCP (portmapper), SFTP 22/TCP (Ports page).', sv_echec: 'failed', sv_ok: 'succeeded',
    sv_planifiee: 'scheduled', sv_manuelle: 'manual', sv_locale: 'on the appliance only', sv_phrase_definie: 'saved', non: 'No',
    oui: 'Yes', version: 'Version', noms: 'Names', hors_validite: 'not valid', accueil: 'Appliance status',
    appliance: 'Appliance', contenu: 'Contents', vcenter: 'vCenter registration', vcenters: 'Registered vCenters', systemes: 'kstore systems',
    adresse_publiee: 'Address published to vCenter', empreinte_cert: 'Certificate fingerprint (SHA-256)', derniere_sauvegarde: 'Last application backup',
    vc_enregistre_le: 'Registered on', vc_version_plugin: 'Plug-in version', vc_aucun: 'The plug-in is not registered in any vCenter.',
    vc_attente: 'Registration prepared when the OVA was deployed, waiting for confirmation: vCenter {0}, account {1}.', vc_voir_certificat: 'View the certificate',
    vc_attente_titre: 'Register the plug-in in vCenter',
    vc_attente_texte: 'Values entered when the OVA was deployed: vCenter {0}, account {1}. The password is kept encrypted in the appliance: nothing to enter again.',
    vc_attente_differente: 'Automatic registration refused: the fingerprint given at deployment ({0}) does not match the certificate presented by vCenter. Check this certificate before trusting it.',
    vc_cert_titre: 'Certificate and vCenter', vc_cert_aide: 'vCenter only accepts the certificate presented when the plug-in was registered. After changing the certificate, register the plug-in again in each vCenter; until then it no longer answers in the vSphere Client.',
    vc_certificat_de: 'Certificate presented by {0}', vc_question: 'Trust this certificate and register the plug-in?',
    vc_sans_certificat: 'The vCenter certificate could not be read.', vc_relire: 'Read the certificate again',
    vc_aide: 'The plug-in appears in the vSphere Client of each vCenter where it is registered. The vCenter certificate is read, then checked: nothing is sent to a server whose fingerprint has not been accepted.',
    vc_form: 'Register or remove the plug-in', vc_adresse: 'vCenter address', vc_adresse_aide: 'DNS name or IP, optional port (https:// accepted).',
    vc_lire: 'Read the certificate', vc_confiance: 'I have checked this fingerprint: trust this certificate', vc_utilisateur: 'vCenter user',
    vc_adresse_appliance: 'Appliance address as seen by vCenter',
    vc_compte_aide: 'Administrator role, or a dedicated role with the Extension.Register, Extension.Update and Extension.Unregister privileges on the vCenter root. The password is not kept.',
    vc_etat: 'Status', vc_retirer: 'Remove', vc_retirer_confirmer: 'Remove the plug-in from {0}? It disappears from the vSphere Client; the datastores are not touched.',
    vc_retire: 'Plug-in removed from {0}.', vc_enregistre: 'Plug-in registered in {0}: reload the vSphere Client (☰ menu > kstore).',
    vc_mis_a_jour: 'Plug-in updated in {0}: reload the vSphere Client (☰ menu > kstore).', vc_present: 'registered',
    vc_absent: 'The plug-in is not registered in this vCenter.', sv_dernier_echec: 'last attempt failed', sv_non_planifiee: 'not scheduled',
    sv_en_echec: 'Last backup failed ({0}):', sv_phrase_court: 'Encryption passphrase', sv_phrase_absente: 'not chosen', sv_restauration: 'Last restore',
    sv_avant: 'previous state: {0}', sv_uid: 'NFS UID', sv_gid: 'NFS GID',
    sv_nfs_aide: 'The export must accept unprivileged source ports (insecure option). UID and GID: account presented to the NFS server, owner of the destination folder.',
    sv_avant_restauration: 'before restore', sv_historique: 'History', sv_choisi: 'Selected file', sv_phrase_fichier: 'File passphrase', sv_integrite: 'Integrity',
    sv_politiques: 'Snapshot policies', sv_audit: 'Audit log entries', sv_cette_appliance: 'this appliance: {0}', sv_identite: 'Different address.',
    sv_identite_suite: 'The certificate and the published address of this appliance are kept; register the plug-in in vCenter again afterwards.',
    sv_remplace: 'The restore replaces the whole state of the appliance, then restarts the service.',
    sv_remplace_suite: 'Accounts and access become those of the backup, if it holds any.', sv_acces_repris: 'Sign in with an account of the backup.',
    sv_acces_gardes: 'The backup holds no usable access: the accounts of this appliance are kept.',
  },
};
const t = (k, ...a) => String(T[langue][k] ?? k).replace(/\{(\d)\}/g, (_, i) => a[i] ?? '');

// appel de l'API : appel('POST', chemin, corps) ; brut : rend la réponse (téléchargement)
const appel = (m, p, c, brut = false) => api(p, { method: m, body: c, brut });
// Geste sensible (socle.js, avecReauth) : mot de passe (ou code, sauf si le moteur root doit le vérifier) demandé, ou nouvelle confirmation
// chez le fournisseur OIDC ; fn(r) reçoit { mot_de_passe } à joindre au corps. Annulé : rien n'est envoyé ni annoncé.
const preuve = x => x.confirmation ? { mot_de_passe: x.confirmation } : {};
const demander = (titre, txt = '') => confirmer(titre, txt || titre, titre);
function deposer(blob, nom) {
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = nom; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}
const telecharger = async (p, nom) => { const r = await essai(() => appel('GET', p, undefined, true)); if (r) deposer(await r.blob(), nom); };
const peut = r => aLeRole(r);
const message = (txt, type = '') => toast(txt, type === 'erreur');
async function essai(fn, ok) {
  try { const r = await fn(); if (ok) message(ok, 'ok'); return r; } catch (e) { if (!estAnnulation(e)) message(texteRefus(e), 'erreur'); return undefined; }
}
const date = ts => ts ? new Date(ts * 1000).toLocaleString(langue === 'fr' ? 'fr-FR' : 'en-GB') : '—';
const dateIso = s => s ? date(Date.parse(s) / 1000) : '—';
const lu = id => $('#' + id).value.trim();
const themeEffectif = () => kyTheme.actuel();
// o : { min, max, ph (texte d'aide dans le champ) } ; type « secret » : mot de passe jamais prérempli
const champ = (id, lib, v = '', type = 'text', o = {}) => `<label for="${id}">${lib}</label><input id="${id}" type="${type === 'secret' ? 'password' : type}" value="${esc(v)}"
  autocomplete="${type === 'secret' ? 'new-password' : 'off'}" min="${o.min ?? ''}" max="${o.max ?? ''}" placeholder="${esc(o.ph ?? '')}">`;
const caseCoche = (id, lib, v) => `<label class="case"><input type="checkbox" id="${id}" ${v ? 'checked' : ''}> ${lib}</label>`;
const badge = (txt, cls = '') => `<span class="badge ${cls}">${esc(txt)}</span>`;
const cv = lignes => `<table class="cv">${lignes.filter(Boolean).map(([k, v]) => `<tr><th>${esc(k)}</th><td>${v === null || v === undefined || v === '' ? '—' : v}</td></tr>`).join('')}</table>`;
const bandeau = (titre, suite = '', cls = 'erreur') => `<div class="message ${cls}"><b>${esc(titre)}</b> ${esc(suite)}</div>`;
const P = {};
// Page quittée pendant une lecture : rien n'est écrit à la place de la suivante.
const partie = () => { const h = location.hash; return () => location.hash !== h; };

// ------------------------------------------------------------------ État de l'appliance
const adresseVc = v => v.hote + (v.port && v.port !== 443 ? ':' + v.port : '');
function listeVcenters(l) {
  return l.length ? `<div class="defile"><table><tr><th>vCenter</th><th>${t('version')}</th><th>GUID</th><th>${t('vc_enregistre_le')}</th><th>${t('vc_version_plugin')}</th></tr>
    ${l.map(v => `<tr><td><b>${esc(adresseVc(v))}</b></td><td>${esc(v.nom || '—')}</td><td class="mono">${esc(v.guid)}</td><td>${date(v.enregistre_le)}</td><td>${esc(v.version_plugin || '—')}</td></tr>`).join('')}</table></div>`
    : `<p>${t('vc_aucun')}</p>`;
}
const attenteVc = (a, bouton) => a ? `<div class="message"><b>${esc(t('vc_attente', adresseVc(a), a.utilisateur))}</b>${bouton ? `<div class="actions">${bouton}</div>` : ''}</div>` : '';
P.accueil = async () => {
  const quittee = partie(), e = await appel('GET', '/api/v1/status'), s = e.sauvegarde || {}, adm = peut('admin');
  if (quittee()) return;
  $('#page').innerHTML = `${entetePage(t('accueil'))}${attenteVc(e.attente, adm ? `<a class="bouton second" href="#/vcenter">${t('vc_voir_certificat')}</a>` : '')}
    <div class="grille"><div class="carte"><h2>${t('appliance')}</h2>${cv([[t('version'), `kstore vCenter Plugin ${esc(e.version)}`], ['ksocle', esc(e.ksocle || '—')],
    [t('adresse_publiee'), `<span class="mono">${esc(e.adresse || '—')}:${esc(e.port || '')}</span>`], [t('empreinte_cert'), `<span class="mono">${esc(e.empreinte || '—')}</span>`]])}</div>
    <div class="carte"><h2>${t('contenu')}</h2>${cv([[t('vcenters'), esc(e.vcenters.length)], [t('systemes'), esc(e.systemes)],
    [t('derniere_sauvegarde'), `${s.derniere_reussite ? date(s.derniere_reussite.t) : t('sv_aucune')} ${s.en_echec ? badge(t('sv_dernier_echec'), 'ko') : ''} ${s.actif ? '' : badge(t('sv_non_planifiee'), 'warn')}`]])}</div></div>
    <div class="carte"><h2>${t('vcenters')}</h2>${listeVcenters(e.vcenters)}${adm ? `<div class="actions"><a class="bouton second" href="#/vcenter">${t('vcenter')}</a></div>` : ''}</div>`;
};

// ------------------------------------------------------------------ Enregistrement dans vCenter
const certificatVc = c => cv([[t('empreinte'), `<span class="mono">${esc(c.empreinte)}</span>`], [t('sujet'), `<span class="mono">${esc(c.sujet)}</span>`],
  [t('emetteur'), `<span class="mono">${esc(c.emetteur)}</span>${c.autosigne ? ' ' + badge(t('autosigne')) : ''}`],
  [t('validite'), `${date(c.debut)} → ${date(c.fin)} ${c.valide ? '' : badge(t('hors_validite'), 'ko')}`], [t('noms'), `<span class="mono">${esc((c.noms || []).join(', ') || '—')}</span>`]]);
const succesVc = (r, hote) => t(r.action === 'mis à jour' ? 'vc_mis_a_jour' : 'vc_enregistre', hote);
// Enregistrement préparé au déploiement de l'OVA : certificat présenté par le vCenter, Oui / Non / Relire.
function fenetreAttente(a, suite) {
  const dl = dialogue({ titre: t('vc_attente_titre'), large: true });
  const dessiner = (att, erreur = '') => {
    const c = att.certificat, e = att.erreur;
    dl.el.innerHTML = `<div class="kv"><p>${esc(t('vc_attente_texte', adresseVc(att), att.utilisateur))}</p>
      ${att.motif === 'differente' ? bandeau(t('vc_attente_differente', att.empreinte_fournie)) : ''}
      ${e ? bandeau(langue === 'en' ? e.message_en || e.message : e.message) : ''}${erreur ? bandeau(erreur) : ''}
      ${c ? `<h3>${esc(t('vc_certificat_de', att.hote))}</h3>${certificatVc(c)}<p><b>${t('vc_question')}</b></p>` : `<p>${t('vc_sans_certificat')}</p>`}
      <div class="actions"><button type="button" class="second" data-r="relire">${t('vc_relire')}</button><button type="button" class="second" data-r="non">${t('non')}</button>
      <button type="button" data-r="oui" ${c ? '' : 'disabled'}>${t('oui')}</button></div></div>`;
    const geste = (nom, fn) => {
      $(`[data-r="${nom}"]`, dl.el).onclick = async () => {
        $$('button', dl.el).forEach(b => { b.disabled = true; });
        try { await fn(); } catch (x) {
          let n = att;
          try { n = (await appel('GET', '/api/v1/vcenter/attente')).attente || att; } catch (y) { n = att; }
          dessiner({ ...n, erreur: null }, texteRefus(x));
        }
      };
    };
    geste('relire', async () => dessiner((await appel('POST', '/api/v1/vcenter/attente/relire', {})).attente));
    geste('non', async () => { await appel('POST', '/api/v1/vcenter/attente/refuser', {}); dl.fermer(); suite(); });
    geste('oui', async () => {
      const r = await appel('POST', '/api/v1/vcenter/attente/confirmer', { empreinte: c.empreinte });
      dl.fermer(); suite(); message(succesVc(r, att.hote), 'ok');
    });
  };
  dessiner(a);
}
P.vcenter = async () => {
  const quittee = partie(), e = await appel('GET', '/api/v1/status');
  if (quittee()) return;
  $('#page').innerHTML = `${entetePage(t('vcenter'))}<p class="aide">${t('vc_aide')}</p>
    ${attenteVc(e.attente, `<button type="button" id="v-att">${t('vc_voir_certificat')}</button>`)}
    <div class="carte"><h2>${t('vcenters')}</h2>${listeVcenters(e.vcenters)}</div>
    <div class="carte"><h2>${t('vc_form')}</h2><form id="v-f">
      ${champ('v-h', t('vc_adresse'), '', 'text', { ph: 'vcenter.exemple.local' })}<p class="aide">${t('vc_adresse_aide')}</p>
      <div class="actions"><button type="button" class="second" id="v-lire">${t('vc_lire')}</button></div><div id="v-cert"></div>
      <div class="ligne-champs"><div>${champ('v-u', t('vc_utilisateur'), '', 'text', { ph: 'administrator@vsphere.local' })}</div><div>${champ('v-p', t('mdp'), '', 'secret')}</div>
      <div>${champ('v-a', t('vc_adresse_appliance'), e.adresse || location.hostname)}</div></div>
      <p class="aide">${t('vc_compte_aide')}</p>
      <div class="actions"><button type="submit" data-vc="enregistrer" disabled>${t('enregistrer')}</button><button type="button" class="second" data-vc="etat" disabled>${t('vc_etat')}</button>
      <button type="button" class="danger" data-vc="retirer" disabled>${t('vc_retirer')}</button></div><div id="v-res"></div></form></div>`;
  let cert = null;
  const boutons = $$('[data-vc]'), pret = () => !!cert && !!$('#v-ok') && $('#v-ok').checked && !!lu('v-u') && !!$('#v-p').value;
  const maj = () => boutons.forEach(b => { b.disabled = !pret(); });
  $('#v-f').addEventListener('input', maj);
  $('#v-h').addEventListener('input', () => { cert = null; $('#v-cert').innerHTML = ''; });
  $('#v-lire').onclick = async ev => {
    const b = ev.currentTarget; b.disabled = true;
    const r = await essai(() => appel('POST', '/api/v1/vcenter/sonder', { hote: lu('v-h') }));
    b.disabled = false; cert = r || null;
    $('#v-cert').innerHTML = r ? `${certificatVc(r.details)}${caseCoche('v-ok', t('vc_confiance'), false)}` : '';
    maj();
  };
  const agir = async action => {
    if (!pret()) return;
    if (action === 'retirer' && !await demander(t('vc_retirer'), t('vc_retirer_confirmer', lu('v-h')))) return;
    boutons.forEach(b => { b.disabled = true; });
    const hote = lu('v-h');
    const r = await essai(() => appel('POST', '/api/v1/vcenter/' + action, { hote, utilisateur: lu('v-u'), mot_de_passe: $('#v-p').value, adresse: lu('v-a'), empreinte: cert.empreinte }));
    maj();
    if (!r) return;
    if (action !== 'etat') { if (!quittee()) await P.vcenter(); message(action === 'retirer' ? t('vc_retire', hote) : succesVc(r, hote), 'ok'); return; }
    $('#v-res').innerHTML = r.enregistre ? cv([[t('statut'), badge(t('vc_present'), 'ok')], [t('version'), esc(r.version)], ['URL', `<span class="mono">${esc(r.url || '—')}</span>`],
      [t('empreinte'), `<span class="mono">${esc(r.empreinte || '—')}</span>`]]) : bandeau(t('vc_absent'), '', '');
  };
  $('#v-f').onsubmit = ev => { ev.preventDefault(); agir('enregistrer'); };
  boutons.filter(b => b.type === 'button').forEach(b => { b.onclick = () => agir(b.dataset.vc); });
  if (e.attente) {
    $('#v-att').onclick = () => fenetreAttente(e.attente, P.vcenter);
    if (e.attente.decision !== 'non' && !attenteVue) { attenteVue = true; fenetreAttente(e.attente, P.vcenter); }
  }
};
// page Système immuable : le certificat s'y change, l'empreinte est épinglée par vCenter
IMMUABLE_CARTES.push({
  si: () => true, brancher() {},
  html: () => imCarte('alerte', t('vc_cert_titre'), `${imNote(t('vc_cert_aide'))}<div class="btn-ligne"><a class="btn" href="#/vcenter">${esc(t('vcenter'))}</a></div>`),
});
let attenteVue = false;                   // fenêtre ouverte d'elle-même une fois par chargement de la page

// ------------------------------------------------------------------ sauvegarde de l'application (.kbak, norme commune)
const luDestination = () => ({ type: lu('sv-ty'), hote: lu('sv-h'), partage: lu('sv-pa'), export: lu('sv-ex'), port: Number(lu('sv-po') || 22),
  uid: Number(lu('sv-uid') || 0), gid: Number(lu('sv-gid') || 0), chemin: lu('sv-ch'), utilisateur: lu('sv-u'), domaine: lu('sv-do') });
const erreurBilingue = h => esc((langue === 'en' ? h.erreur_en || h.message_en : h.erreur || h.message) || h.erreur || h.message || '');
P.appbackup = async () => {
  const quittee = partie(), b = await appel('GET', '/api/v1/appbackup'), r = b.reglages, d = r.destination || {};
  if (quittee()) return;
  const jours = [0, 1, 2, 3, 4, 5, 6].map(j => `<option value="${j}" ${j === r.jour ? 'selected' : ''}>${t('sv_j' + j)}</option>`).join('');
  const locaux = [...b.locales.map(f => ({ ...f, dossier: 'local' })), ...b.avant_restauration.map(f => ({ ...f, dossier: 'avant-restauration' }))];
  $('#page').innerHTML = `${entetePage(t('appbackup'))}<div class="message">${t('sv_intro')}</div>
    ${b.en_echec ? `<div class="message erreur"><b>${esc(t('sv_en_echec', date(b.dernier_echec.t)))}</b> ${erreurBilingue(b.dernier_echec)}</div>` : ''}
    <div class="grille"><div class="carte"><h2>${t('sv_etat')}</h2>${cv([
      [t('sv_reussie'), b.derniere_reussite ? `${date(b.derniere_reussite.t)} — <span class="mono">${esc(b.derniere_reussite.fichier)}</span>` : t('sv_aucune')],
      [t('sv_prochaine'), r.actif ? esc(dateIso(b.prochaine)) : badge(t('sv_non_planifiee'), 'warn')],
      [t('sv_phrase_court'), b.phrase_definie ? badge(t('sv_phrase_definie'), 'ok') : badge(t('sv_phrase_absente'), 'warn')],
      b.restauration ? [t('sv_restauration'), `${date(b.restauration.t)} — ${esc(b.restauration.source)} (${esc(b.restauration.host)}) ; ${esc(t('sv_avant', b.restauration.avant))}`] : null])}
      <div class="actions"><button type="button" id="b-run" ${b.phrase_definie ? '' : 'disabled'}>${t('sv_lancer')}</button></div></div>
    <div class="carte"><h2>${t('sv_planif')}</h2><form id="f-sv">${caseCoche('sv-a', t('sv_actif'), r.actif)}
      <div class="ligne-champs"><div><label for="sv-f">${t('sv_frequence')}</label><select id="sv-f">${['quotidienne', 'hebdomadaire'].map(x => `<option value="${x}" ${x === r.frequence ? 'selected' : ''}>${t('sv_' + x)}</option>`).join('')}</select></div>
      <div><label for="sv-j">${t('sv_jour')}</label><select id="sv-j">${jours}</select></div><div>${champ('sv-hh', t('sv_heure'), r.heure, 'time')}</div>
      <div>${champ('sv-r', t('sv_retention'), r.retention, 'number', { min: 1, max: 365 })}</div></div>
      <h3>${t('sv_destination')}</h3>
      <div class="ligne-champs"><div><label for="sv-ty">${t('sv_type')}</label><select id="sv-ty">${['smb', 'nfs', 'sftp'].map(x => `<option value="${x}" ${x === d.type ? 'selected' : ''}>${t('d_' + x)}</option>`).join('')}</select></div>
        <div>${champ('sv-h', t('sv_hote'), d.hote || '')}</div></div>
      <div class="ligne-champs"><div data-pour="smb">${champ('sv-pa', t('sv_partage'), d.partage || '')}</div><div data-pour="nfs">${champ('sv-ex', t('sv_export'), d.export || '')}</div>
        <div data-pour="nfs">${champ('sv-uid', t('sv_uid'), d.uid || 0, 'number', { min: 0 })}</div><div data-pour="nfs">${champ('sv-gid', t('sv_gid'), d.gid || 0, 'number', { min: 0 })}</div>
        <div data-pour="sftp">${champ('sv-po', t('port'), d.port || 22, 'number')}</div><div>${champ('sv-ch', t('sv_chemin'), d.chemin || '')}</div></div>
      <p class="aide" data-pour="nfs">${t('sv_nfs_aide')}</p>
      <div class="ligne-champs" data-pour="smb sftp"><div>${champ('sv-u', t('sv_util'), d.utilisateur || '')}</div><div data-pour="smb">${champ('sv-do', t('sv_domaine'), d.domaine || '')}</div>
        <div>${champ('sv-m', t('sv_mdp'), '', 'secret', { ph: b.mot_de_passe_defini ? t('inchange') : '' })}</div></div>
      ${champ('sv-p1', t('sv_phrase'), '', 'secret', { ph: b.phrase_definie ? t('inchange') : '' })}${champ('sv-p2', t('sv_phrase2'), '', 'secret')}
      <div class="aide">${t('sv_phrase_aide')}</div><div class="aide">${t('sv_ports')}</div>
      <div class="actions"><button>${t('enregistrer')}</button><button type="button" class="second" id="b-test">${t('sv_tester')}</button></div></form></div></div>
    <div class="carte"><h2>${t('sv_locales')}</h2>${locaux.length ? `<div class="defile"><table><tr><th>${t('fichier')}</th><th>${t('date')}</th><th>${t('version')}</th><th>${t('taille')}</th><th></th></tr>
      ${locaux.map((f, i) => `<tr><td class="mono">${esc(f.nom)} ${f.dossier === 'local' ? '' : badge(t('sv_avant_restauration'))}</td><td>${dateIso(f.created)}</td><td>${esc(f.version || '—')}</td><td>${octets(f.taille)}</td>
      <td><button type="button" class="second" data-tel="${i}">${t('telecharger')}</button> <button type="button" class="second" data-res="${i}">${t('sv_restaurer')}</button></td></tr>`).join('')}</table></div>` : `<p>${t('sv_aucune')}</p>`}</div>
    <div class="carte"><h2>${t('sv_restau_titre')}</h2><p class="aide">${t('sv_restau_aide')}</p>
      <label for="sv-up">${t('sv_envoyer')}</label><input type="file" id="sv-up" accept=".kbak">
      <div class="actions"><button type="button" class="second" id="b-dist" ${d.hote ? '' : 'disabled'}>${t('sv_lister')}</button></div><div id="sv-d"></div><div id="sv-choix"></div></div>
    <div class="carte"><h2>${t('sv_historique')}</h2>${b.historique.length ? `<div class="defile"><table><tr><th>${t('date')}</th><th>${t('resultat')}</th><th>${t('fichier')}</th><th>${t('sv_destination')}</th><th>${t('sv_origine')}</th></tr>
      ${b.historique.map(h => `<tr><td>${date(h.t)}</td><td>${h.ok ? badge(t('sv_ok'), 'ok') : badge(t('sv_echec'), 'ko') + ' ' + erreurBilingue(h)}</td><td class="mono">${esc(h.fichier || '—')}</td>
      <td class="mono">${esc(h.destination || t('sv_locale'))}</td><td>${t(h.manuel ? 'sv_manuelle' : 'sv_planifiee')}</td></tr>`).join('')}</table></div>` : `<p>${t('sv_aucune')}</p>`}</div>`;
  const sel = $('#sv-ty'), pour = () => $$('[data-pour]').forEach(e => { e.hidden = !e.dataset.pour.split(' ').includes(sel.value); });
  sel.onchange = pour; pour();
  const choisir = c => { fichierChoisi(c); $('#sv-choix').scrollIntoView({ behavior: 'smooth', block: 'center' }); };
  $$('[data-tel]').forEach(x => { x.onclick = () => { const f = locaux[x.dataset.tel]; telecharger(`/api/v1/appbackup/fichiers/${f.dossier}/${encodeURIComponent(f.nom)}`, f.nom); }; });
  $$('[data-res]').forEach(x => { x.onclick = () => { const f = locaux[x.dataset.res]; choisir({ ...f, fichier: `${f.dossier}/${f.nom}` }); }; });
  $('#b-run').onclick = async ev => {
    ev.currentTarget.disabled = true;
    const x = await essai(() => appel('POST', '/api/v1/appbackup/lancer', {}));
    if (!quittee()) await P.appbackup();
    if (x) message(x.ok ? t('sv_lancee', x.fichier + (x.destination ? ' → ' + x.destination : '')) : (langue === 'en' ? x.erreur_en || x.erreur : x.erreur), x.ok ? 'ok' : 'erreur');
  };
  const corps = () => { const c = { destination: luDestination() }; if ($('#sv-m').value) c.mot_de_passe = $('#sv-m').value; return c; };
  $('#b-test').onclick = async ev => {
    const bt = ev.currentTarget; bt.disabled = true;
    const x = await essai(() => appel('POST', '/api/v1/appbackup/tester', corps())); bt.disabled = false;
    if (x) message(t('sv_test_ok', x.destination), 'ok');
  };
  $('#f-sv').onsubmit = async ev => {
    ev.preventDefault();
    if ($('#sv-p1').value !== $('#sv-p2').value) return message(t('sv_phrases_diff'), 'erreur');
    const { destination, ...mdp } = corps(), c = { reglages: { actif: $('#sv-a').checked, frequence: lu('sv-f'), jour: Number(lu('sv-j')), heure: lu('sv-hh'), retention: Number(lu('sv-r')), destination }, ...mdp };
    if ($('#sv-p1').value) c.phrase = $('#sv-p1').value;
    if (await essai(() => avecPreuve('/api/v1/appbackup/reglages', 'PUT', c), t('fait')) && !quittee()) P.appbackup();
  };
  $('#sv-up').onchange = async () => {
    const f = $('#sv-up').files[0]; if (!f) return;
    const h = await essai(() => api('/api/v1/appbackup/deposer', { method: 'POST', corpsBrut: f })); if (h) choisir(h);
  };
  $('#b-dist').onclick = async () => {
    const x = await essai(() => appel('POST', '/api/v1/appbackup/destination/fichiers', {})); if (!x) return;
    $('#sv-d').innerHTML = x.fichiers.length ? `<h3>${t('sv_distantes')}</h3><div class="defile"><table><tr><th>${t('fichier')}</th><th>${t('taille')}</th><th></th></tr>${x.fichiers.map(f => `<tr><td class="mono">${esc(f.nom)}</td>
      <td>${octets(f.taille)}</td><td><button type="button" class="second" data-rec="${esc(f.nom)}">${t('sv_restaurer')}</button></td></tr>`).join('')}</table></div>` : `<p>${t('sv_aucune')}</p>`;
    $$('[data-rec]').forEach(z => { z.onclick = async () => { const h = await essai(() => appel('POST', '/api/v1/appbackup/destination/recuperer', { nom: z.dataset.rec })); if (h) choisir(h); }; });
  };
};
// Fichier choisi : contrôle avec sa phrase de passe, contenu montré, puis restauration avec une nouvelle preuve d'identité.
function fichierChoisi(c) {
  const z = $('#sv-choix');
  z.innerHTML = `<h3>${t('sv_choisi')}</h3>${cv([[t('fichier'), `<span class="mono">${esc(c.fichier)}</span>`], [t('sv_hote_src'), esc(c.host)], [t('sv_cree'), dateIso(c.created)], [t('version'), esc(c.version)]])}
    ${champ('sv-rp', t('sv_phrase_fichier'), '', 'secret')}<div class="actions"><button type="button" class="second" id="b-ap">${t('sv_apercu')}</button></div><div id="sv-apercu"></div>`;
  $('#b-ap').onclick = async () => {
    const phrase = $('#sv-rp').value, a = await essai(() => appel('POST', '/api/v1/appbackup/apercu', { fichier: c.fichier, phrase }));
    if (!a) { $('#sv-apercu').innerHTML = ''; return; }
    const k = a.contenu;
    $('#sv-apercu').innerHTML = `${cv([[t('sv_integrite'), esc(t('sv_elements', a.elements, octets(a.taille_donnees)))], [t('systemes'), esc((k.systemes || []).join(', ') || '—')], ['vCenter', esc((k.vcenters || []).join(', ') || '—')],
      ['BMC', esc(k.bmc)], [t('sv_politiques'), esc(k.politiques)], [t('sv_audit'), esc(k.audit)], [t('adresse_publiee'), `${esc(k.adresse || '—')} (${esc(t('sv_cette_appliance', a.adresse_actuelle || '—'))})`]])}
      ${a.identite_conservee ? bandeau(t('sv_identite'), t('sv_identite_suite')) : ''}${bandeau(t('sv_remplace'), t('sv_remplace_suite'))}
      <div class="actions"><button type="button" class="danger" id="b-rest">${t('sv_restaurer')}</button></div>`;
    $('#b-rest').onclick = () => restaurer(c, phrase, a);
  };
}
async function restaurer(c, phrase, a) {
  const corps = { fichier: c.fichier, phrase }, demande = t('sv_confirmer', c.fichier);
  const r = await demander(t('sv_restaurer'), demande) && await essai(() => avecReauth(x => appel('POST', '/api/v1/appbackup/restaurer', { ...corps, ...preuve(x) })));
  if (!r) return;
  const dl = dialogue({ titre: t('sv_restau_titre'), surFermer: () => { location.hash = '#/'; location.reload(); } });
  dl.el.innerHTML = `<p class="dlg-texte">${esc(t('sv_restau_ok', dateIso(c.created), c.version, c.host, r.avant || '—'))} ${esc(t(r.acces_conserves ? 'sv_acces_gardes' : 'sv_acces_repris'))}</p>
    <div class="btn-ligne"><button type="button" class="btn btn-primary">${esc(t('sv_reconnecter'))}</button></div>`;
  $('.btn', dl.el).onclick = () => dl.fermer();
}

// ------------------------------------------------------------------ Ports : composant commun, données de tools/docs/schema-ports.py
P.ports = async () => {
  $('#page').innerHTML = `${entetePage(t('ports'))}<div id="vue-ports"></div>`;
  window.PortsView.render($('#vue-ports'), window.PORTS_DATA, langue, themeEffectif() === 'sombre' ? 'dark' : 'light');
};

// ------------------------------------------------------------------ menu et routes (coquille de ksocle)
const ico = d => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const cles = ['accueil'];
textes([['cnx.tagline', T.fr.accroche, T.en.accroche], ['kv.menu', T.fr.appliance, T.en.appliance], ['apropos.desc', T.fr.ap_desc, T.en.ap_desc],
  ['kv.vcenter', 'vCenter', 'vCenter'], ['kv.sauvegarde', 'Sauvegarde de l\'appli', 'Application backup'], ...cles.map(k => ['kv.' + k, T.fr[k], T.en[k]])]);
window.SOCLE = {
  appli: NOM, accueil: '#/',
  marque: grand => `<span class="marque${grand ? ' marque-lg' : ''}"><img class="logo-marque vt-clair" src="/static/logo-complet-clair.svg" alt="${NOM}"><img class="logo-marque vt-sombre" src="/static/logo-complet-sombre.svg" alt="${NOM}"></span>`,
  fonctions: T[langue].fonctions.split('|').map(esc),
};
const ecran = (k, titre, role = 'reader', nav) => ({ titre, role, nav, fn: async (page, ctx) => {
  page.id = 'page'; page.classList.add('kv');
  await P[k](ctx.segments[0] || ctx.params.get('onglet') || undefined);
  if (k !== 'ports') return;
  let th = themeEffectif();
  kyTheme.surChangement(n => { if (ctx.actif() && n !== th) { th = n; P[k](); } });
} });
coquille({
  nom: 'kstore vCenter Plugin', logo: '/static/logo-sombre.svg', sansReglages: true,
  menu: [{ titre: 'kv.menu', entrees: [
    { route: '', cle: 'kv.accueil', ico: ico('<path d="M3.5 15a8.5 8.5 0 0 1 17 0"/><path d="m12 15 4.2-4.2"/><circle cx="12" cy="15" r="1.4"/><path d="M4 19.5h16"/>'), role: 'reader' },
    { route: 'vcenter', cle: 'kv.vcenter', ico: ico('<rect x="3.5" y="3.5" width="17" height="7" rx="1"/><rect x="3.5" y="13.5" width="17" height="7" rx="1"/><path d="M7 7h.01M7 17h.01M11 7h6M11 17h6"/>'), role: 'admin' }] }],
  adminEnPlus: [{ route: 'appbackup', cle: 'kv.sauvegarde', ico: ICA.m_sauvegarde, role: 'admin', avant: 'alerts' }],
  ecrans: {
    '': ecran('accueil', 'kv.accueil', 'reader', ''), vcenter: ecran('vcenter', 'kv.vcenter', 'admin'),
    appbackup: ecran('appbackup', 'adm.sauvegarde', 'admin'), ports: ecran('ports', 'adm.ports'),
  },
});
