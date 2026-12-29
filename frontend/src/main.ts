import { provideZoneChangeDetection } from "@angular/core";
import { platformBrowserDynamic } from '@angular/platform-browser-dynamic';

import { AppModule } from './app/app.module';


// The app is a single page. Hosts that answer every address with it would hide wrong links.
if (!['/', '/index.html', '/404.html'].includes(location.pathname)) {
  location.replace('/404.html');
} else {
  platformBrowserDynamic().bootstrapModule(AppModule, { applicationProviders: [provideZoneChangeDetection()], })
    .catch(err => console.error(err));
}
