// Runs after `npm run build`. Link previews (WhatsApp, LinkedIn, X) need full addresses, so this
// fills in the site's own. Vercel provides its domain; on other hosts set SITE_URL.
import { readFileSync, writeFileSync } from 'node:fs';

const domain = process.env.SITE_URL || process.env.VERCEL_PROJECT_PRODUCTION_URL || '';
const site = domain && (domain.startsWith('http') ? domain : `https://${domain}`).replace(/\/+$/, '');
const file = new URL('./dist/frontend/index.html', import.meta.url);

writeFileSync(file, readFileSync(file, 'utf8').replaceAll('%SITE_URL%', site));
console.log(site ? `Link preview address: ${site}` : 'No SITE_URL set: link previews will have no picture.');
