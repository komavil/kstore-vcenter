import { platformBrowserDynamic } from '@angular/platform-browser-dynamic';
import { AppModule } from './app/app.module';

function demarrer() {
  platformBrowserDynamic().bootstrapModule(AppModule).catch(err => console.error(err));
}
// Le SDK du vSphere Client doit être initialisé avant toute autre méthode (guide du SDK : « Bootstrapping the
// JavaScript API »). L'administration de l'appliance est servie à part, à la racine
// (server/kvcp/static/admin) : l'ancienne adresse « ui/#/appliance » y renvoie.
const sdk = (window as any).htmlClientSdk;
if (location.hash.startsWith('#/appliance')) {
  location.replace('/');
} else if (sdk) {
  sdk.initialize(demarrer);
} else {
  demarrer();
}
