// Read-only production bridge. The original Worker and its D1 binding remain
// authoritative for existing, slashless URLs and legacy identifiers.
// SEO is restricted to genuinely public informational pages. The Django staging
// app remains noindex at its own hostname, and record/search URLs stay noindex.
import { RETAILER_GUIDE_PATH, RETAILER_GUIDE_TITLE, RETAILER_GUIDE_DESCRIPTION, retailerGuide } from './retailer-guide.js';
import { EXPERIENCES_PATH, EXPERIENCES_CSS_PATH, EXPERIENCES_TITLE, EXPERIENCES_DESCRIPTION, experiencesPage, experiencesCss } from './experiences.js';
import {ENQUIRY_PATH, handleEnquiry, linkEnquiries} from './public-enquiry.js';
const ORIGIN = 'https://artisanatlas.in';
const SEO = new Map([
  [EXPERIENCES_PATH, [EXPERIENCES_TITLE, EXPERIENCES_DESCRIPTION]],
  [RETAILER_GUIDE_PATH, [RETAILER_GUIDE_TITLE, RETAILER_GUIDE_DESCRIPTION]],
  ['/', ['Digital Product Passports & Product Provenance', 'Explore Artisan Atlas, a consent-led digital product passport platform linking products, artisans, farmers, materials and origins.']],
  ['/about/', ['About Our Product Provenance Platform', 'Learn how Artisan Atlas connects documented product, producer, material and origin records in both directions, with appropriate consent.']],
  ['/pricing/', ['Digital Product Passport Pricing', 'See planned Artisan Atlas pricing and passport allowances. Public browsing is free and paid subscriptions are not yet available.']],
  ['/sales/', ['Provenance for Cooperatives, Producers & Retailers', 'Discuss early access to digital product passports for artisans, farmer producer organisations, cooperatives, suppliers, brands and retailers.']],
  ['/contact/', ['Contact Artisan Atlas', 'Contact Artisan Atlas about product provenance, producer participation, institutional partnerships, corrections or consent withdrawal.']],
  ['/impact/', ['Community Impact & Artisan Visibility', 'Learn about Artisan Atlas’s mission to support artisan visibility, community upliftment and craftsmanship preservation.']],
  ['/verification/', ['Product Passport Verification Methodology', 'Understand documented claims, verification scope and why issuing a digital product passport is not certification or proof of authenticity.']],
  ['/privacy/', ['Privacy & Consent', 'Read Artisan Atlas’s early-access privacy and consent information and how to request a correction or withdrawal.']],
  ['/terms/', ['Early Access Terms', 'Read Artisan Atlas’s current early-access availability and terms information; commercial activation is not yet available.']],
]);
const xml = value => String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function crawlerFile(path) {
  if(path === '/robots.txt') return new Response('User-agent: *\nDisallow: /admin/\nDisallow: /admin-qr/\nDisallow: /admin-setup/\nDisallow: /staff/\nSitemap: '+ORIGIN+'/sitemap.xml\n',{headers:{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store'}});
  const body='<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+[...SEO.keys()].map(p=>'<url><loc>'+xml(ORIGIN+p)+'</loc></url>').join('')+'</urlset>';
  return new Response(body,{headers:{'Content-Type':'application/xml; charset=utf-8','Cache-Control':'no-store'}});
}
async function seoResponse(req,response) {
  const url = new URL(req.url);
  const path = url.pathname;
  const normalized = path === '/' ? '/' : path.replace(/\/$/,'')+'/';
  const metadata = SEO.get(normalized);
  if (!response.headers.get('Content-Type')?.toLowerCase().includes('text/html')) return response;
  const headers = new Headers(response.headers);
  const eligible = url.origin === ORIGIN && path === normalized && !url.search && response.status === 200 && metadata;
  const robots = headers.get('X-Robots-Tag')?.trim().toLowerCase();
  // Only the single known staging header may be lifted for the approved public
  // pages on the canonical host. Any other explicit indexing policy remains.
  if (!eligible) headers.set('X-Robots-Tag','noindex, nofollow');
  if (req.method === 'HEAD') {
    // A HEAD response must never claim indexability for unknown upstream policy.
    if (eligible && robots === 'noindex, nofollow') headers.delete('X-Robots-Tag');
    return new Response(null,{status:response.status,statusText:response.statusText,headers});
  }
  if (!metadata || response.status !== 200) return new Response(response.body,{status:response.status,statusText:response.statusText,headers});
  let body = await response.text();
  if (eligible && robots === 'noindex, nofollow' && !/<meta\b(?=[^>]*\bname=["']robots["'])(?=[^>]*\bcontent=["'][^"']*noindex)[^>]*>/i.test(body)) headers.delete('X-Robots-Tag');
  const [title,description] = metadata;
  const canonical = ORIGIN+normalized;
  const fullTitle = normalized==='/' ? 'Artisan Atlas | '+title : title+' | Artisan Atlas';
  const additions = '<title>'+xml(fullTitle)+'</title><meta name="description" content="'+xml(description)+'"><link rel="canonical" href="'+xml(canonical)+'">'+
    '<meta property="og:title" content="'+xml(fullTitle)+'"><meta property="og:description" content="'+xml(description)+'"><meta property="og:url" content="'+xml(canonical)+'"><meta property="og:type" content="website"><meta property="og:site_name" content="Artisan Atlas">';
  const schema = eligible && normalized==='/' ? '<script type="application/ld+json">'+JSON.stringify({'@context':'https://schema.org','@graph':[{'@type':'Organization','@id':ORIGIN+'/#organization',name:'Artisan Atlas',url:ORIGIN+'/',logo:ORIGIN+'/bimi.svg',description:'Consent-led digital product passports and product provenance linking products, producers, materials and origins.',email:'origin@artisanatlas.in',telephone:'+916305396195',sameAs:['https://www.instagram.com/artisanatlas_in/']},{'@type':'WebSite','@id':ORIGIN+'/#website',name:'Artisan Atlas',url:ORIGIN+'/',publisher:{'@id':ORIGIN+'/#organization'}}]})+'</script>' : '';
  body=body.replace(/<head\b[^>]*>[\s\S]*?<\/head>/i, head=>head
    .replace(/<title\b[^>]*>[\s\S]*?<\/title>/gi,'')
    .replace(/<meta\b[^>]*(?:name=["']description["']|property=["']og:(?:title|description|url|type|site_name)["'])[^>]*>/gi,'')
    .replace(/<link\b[^>]*rel=["']canonical["'][^>]*>/gi,'')
    .replace(/<\/head>/i, additions+schema+'</head>'));
  if (eligible && normalized==='/' && !body.includes('href="'+RETAILER_GUIDE_PATH+'"')) {
    const link = '<section class="section wrap" aria-labelledby="aa-retailer-guide-heading"><h2 id="aa-retailer-guide-heading">Start tracing one product.</h2><p><a href="'+RETAILER_GUIDE_PATH+'">Read our product provenance checklist for retailers and producers</a>.</p></section>';
    body=body.replace(/<\/main>/i,link+'</main>');
  }
  if (eligible && normalized==='/' && !body.includes('href="'+EXPERIENCES_PATH+'"')) {
    const experienceLink = '<section class="section wrap" aria-labelledby="aa-experiences-heading"><h2 id="aa-experiences-heading">Meet the maker. Learn the craft.</h2><p>We are exploring artisan-led craft learning visits in India. <a href="'+EXPERIENCES_PATH+'">Discover Artisan Atlas Experiences and express interest</a>.</p></section>';
    body=body.replace(/<nav\b[^>]*>[\s\S]*?<\/nav>/i,nav=>nav.replace(/<\/nav>/i,'<a href="'+EXPERIENCES_PATH+'">Experiences</a></nav>'));
    body=body.replace(/<\/main>/i,experienceLink+'</main>');
  }
  if (metadata && normalized==='/privacy/') {
    body=body.replace('This version does not collect enquiries through website forms or accept payments.','Our enquiry form stores the information you submit for authorised staff to respond privately. We do not accept payments through this form.').replace('This release does not collect enquiries through website forms or accept payments.','Our enquiry form stores the information you submit for authorised staff to respond privately. We do not accept payments through this form.');
  }
  if (metadata) body=linkEnquiries(body,normalized==='/contact/');
  headers.delete('Content-Length'); headers.delete('Content-Encoding'); headers.delete('ETag');
  return new Response(body,{status:response.status,statusText:response.statusText,headers});
}

const UPSTREAM = 'https://hopeful-simplicity-production-56878f31.up.railway.app';
const PUBLIC_PAGES = new Set([
  '/', '/atlas/', '/trace/', '/categories/', '/about/', '/impact/', '/pricing/',
  '/sales/', '/contact/', '/privacy/', '/terms/', '/verification/', '/products/',
  '/artisans/', '/farmers/', '/materials/', '/suppliers/', '/villages/', '/crafts/', '/gi/',
  '/robots.txt', '/sitemap.xml',
]);
const LEGACY_FALLBACK = new Set([
  '/', '/atlas/', '/trace/', '/categories/', '/impact/', '/pricing/', '/sales/',
  '/contact/', '/privacy/', '/materials/', '/suppliers/',
]);
const publicPath = path => PUBLIC_PAGES.has(path) ||
  /^\/directory\/(products|artisans|farmers|materials|suppliers|villages|crafts|gi)\/$/.test(path) ||
  /^\/categories\/[a-z0-9-]{1,100}\/$/.test(path) ||
  /^\/p\/[A-Za-z0-9-]{1,100}\/$/.test(path) ||
  /^\/static\/atlas\/[A-Za-z0-9_.-]{1,100}$/.test(path);
const fallbackPath = path => LEGACY_FALLBACK.has(path) ||
  /^\/categories\/[a-z0-9-]{1,100}\/$/.test(path);
const unavailable = () => new Response(
  'Artisan Atlas is temporarily unavailable. Please try again shortly.',
  {status:503, headers:{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store','Retry-After':'30'}}
);
export function bridgeLegacy(legacy, upstreamFetch = fetch) {
  return {
    async fetch(req, env, ctx) {
      const url = new URL(req.url);
      const path = url.pathname;
      // Only the exact canonical enquiry path may receive a bounded public POST.
      if (url.origin === ORIGIN && path === ENQUIRY_PATH) {
        return handleEnquiry(req,upstreamFetch,UPSTREAM);
      }
      if (!['GET','HEAD'].includes(req.method)) {
        return new Response('Method not allowed', {status:405,headers:{Allow:'GET, HEAD','Cache-Control':'no-store'}});
      }
      // Future Experiences custom domains are redirect-only aliases. No path,
      // query, credential, private route, or upstream request is forwarded.
      if (['experience.artisanatlas.in','experiences.artisanatlas.in'].includes(url.hostname)) {
        return new Response(null,{status:308,headers:{Location:ORIGIN+EXPERIENCES_PATH,'Cache-Control':'no-store','Referrer-Policy':'no-referrer'}});
      }
      // Canonicalize only the two owned public hostnames. Never forward a
      // private/admin request upstream; the normal route allowlist still applies.
      if (['artisanatlas.in','www.artisanatlas.in'].includes(url.hostname) && url.origin !== ORIGIN) {
        return new Response(null,{status:308,headers:{Location:ORIGIN+url.pathname+url.search,'Cache-Control':'no-store'}});
      }
      // Search Console ownership files: serve exact bytes only for the two
      // authorized filenames, preserving the founder's original verification.
      // Do not accept arbitrary verification paths or redirect HTML filenames.
      const verificationFiles = new Set(['/google7399a1934dd4a6c7.html', '/google9c91b31c4bbb0c88.html']);
      if (url.origin === ORIGIN && verificationFiles.has(path)) {
        return new Response(req.method === 'HEAD' ? null : 'google-site-verification: '+path.slice(1), {
          headers:{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}
        });
      }
      // This public key is only IndexNow domain-ownership proof. Match a single
      // canonical root filename rather than exposing other paths or upstream data.
      if (url.origin === ORIGIN && path === '/5898783fddc213a0d9630abd89925f9d.txt' && !url.search) {
        return new Response(req.method === 'HEAD' ? null : '5898783fddc213a0d9630abd89925f9d', {
          headers:{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Robots-Tag':'noindex'}
        });
      }
      // The BIMI file is served by Cloudflare's own static asset binding.
      if (path === '/bimi.svg') return env.ASSETS.fetch(req);
      if (url.origin === ORIGIN && ['/robots.txt','/sitemap.xml'].includes(path)) {
        const file = crawlerFile(path);
        return req.method === 'HEAD' ? new Response(null,{status:file.status,headers:file.headers}) : file;
      }
      // Public pre-launch Experiences content, exact route and static CSS only.
      if (url.origin === ORIGIN && path === EXPERIENCES_PATH.slice(0,-1)) {
        return new Response(null,{status:308,headers:{Location:EXPERIENCES_PATH+url.search,'Cache-Control':'no-store'}});
      }
      if (url.origin === ORIGIN && path === EXPERIENCES_CSS_PATH) {
        return new Response(req.method === 'HEAD' ? null : experiencesCss(), {headers:{'Content-Type':'text/css; charset=utf-8','Cache-Control':'public, max-age=3600','X-Content-Type-Options':'nosniff','X-Robots-Tag':'noindex'}});
      }
      if (url.origin === ORIGIN && path === EXPERIENCES_PATH) {
        const page = new Response(req.method === 'HEAD' ? null : experiencesPage(),{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'public, max-age=3600','X-Content-Type-Options':'nosniff','Referrer-Policy':'strict-origin-when-cross-origin','Content-Security-Policy':"default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"}});
        return seoResponse(req,page);
      }
      // The educational guide is static public copy, not a private record.
      // Serve it only on the canonical domain, without waking Django or D1.
      if (url.origin === ORIGIN && path === RETAILER_GUIDE_PATH.slice(0,-1)) {
        return new Response(null,{status:308,headers:{Location:RETAILER_GUIDE_PATH+url.search,'Cache-Control':'no-store'}});
      }
      if (url.origin === ORIGIN && path === RETAILER_GUIDE_PATH) {
        const guide = new Response(req.method === 'HEAD' ? null : retailerGuide(),{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'public, max-age=3600','X-Content-Type-Options':'nosniff','Referrer-Policy':'strict-origin-when-cross-origin'}});
        return seoResponse(req,guide);
      }
      // Keep all existing detail routes on D1, including the illustrative demo.
      // Only newly issued Django IDs use /p/. Never fall back to D1 after a
      // Django 404/410 (withdrawn or hidden records must remain hidden).
      if (/^\/p\/[A-Za-z0-9-]{1,100}$/.test(path)) {
        return new Response(null,{status:308,headers:{Location:path+'/'+url.search,'Cache-Control':'no-store'}});
      }
      if (!publicPath(path)) return seoResponse(req,await legacy.fetch(req,env,ctx));
      const target = new URL(UPSTREAM);
      target.pathname = path;
      target.search = url.search;
      // Deliberately do NOT forward cookies, credentials, caller-supplied
      // proxy headers or requests to admin/bootstrap/evidence endpoints.
      const headers = new Headers();
      for (const name of ['accept','accept-language']) {
        const value = req.headers.get(name);
        if (value) headers.set(name,value);
      }
      let upstream;
      try {
        upstream = await upstreamFetch(target.href,{
          method:req.method,headers,redirect:'manual',signal:AbortSignal.timeout(18000),
          cf:{cacheEverything:false,cacheTtl:0}
        });
      } catch (_) {
        return fallbackPath(path) ? seoResponse(req,await legacy.fetch(req,env,ctx)) : unavailable();
      }
      if (upstream.status >= 500) {
        return fallbackPath(path) ? seoResponse(req,await legacy.fetch(req,env,ctx)) : unavailable();
      }
      const out = new Headers(upstream.headers);
      out.delete('set-cookie');
      out.delete('set-cookie2');
      out.set('Cache-Control','no-store');
      // Rewrite only redirects to known first-party public paths. Fail closed
      // rather than exposing an upstream admin URL or redirecting off-site.
      if (upstream.status >= 300 && upstream.status < 400) {
        const location = out.get('location');
        if (location) {
          const destination = new URL(location,target);
          if (![UPSTREAM,'https://artisanatlas.in'].includes(destination.origin) || !publicPath(destination.pathname)) return unavailable();
          out.set('Location',destination.pathname+destination.search+destination.hash);
        }
      }
      return seoResponse(req,new Response(req.method === 'HEAD' ? null : upstream.body,{
        status:upstream.status,statusText:upstream.statusText,headers:out
      }));
    }
  };
}
