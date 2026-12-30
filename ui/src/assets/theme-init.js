/* Thème avant le premier rendu (aucun flash), exécuté en tête de <body>.
   - Hors du vSphere Client (fenêtre de premier niveau) : thème du système.
   - Vues du plugin dans le vSphere Client (cadre) : le thème est celui du vSphere Client, connu seulement quand le
     SDK est prêt ; la page reste invisible jusque-là (SdkService.appliquerTheme), 3 s au plus. */
(function () {
  var b = document.body, t;
  var cadre = false;
  try { cadre = window.self !== window.top; } catch (e) { cadre = true; }
  var sombre = !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  t = sombre ? 'dark' : 'light';
  if (cadre) {
    b.style.visibility = 'hidden';
    setTimeout(function () { b.style.visibility = ''; }, 3000);
  }
  b.setAttribute('cds-theme', t);
  document.documentElement.style.colorScheme = t;
})();
