// Read-only production bridge. The original Worker and its D1 binding remain
// authoritative for existing, slashless URLs and legacy identifiers.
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
      if (!['GET','HEAD'].includes(req.method)) {
        return new Response('Method not allowed', {status:405,headers:{Allow:'GET, HEAD','Cache-Control':'no-store'}});
      }
      // The BIMI file is served by Cloudflare's own static asset binding.
      if (path === '/bimi.svg') return env.ASSETS.fetch(req);
      // Keep all existing detail routes on D1, including the illustrative demo.
      // Only newly issued Django IDs use /p/. Never fall back to D1 after a
      // Django 404/410 (withdrawn or hidden records must remain hidden).
      if (/^\/p\/[A-Za-z0-9-]{1,100}$/.test(path)) {
        return new Response(null,{status:308,headers:{Location:path+'/'+url.search,'Cache-Control':'no-store'}});
      }
      if (!publicPath(path)) return legacy.fetch(req,env,ctx);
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
        return fallbackPath(path) ? legacy.fetch(req,env,ctx) : unavailable();
      }
      if (upstream.status >= 500) {
        return fallbackPath(path) ? legacy.fetch(req,env,ctx) : unavailable();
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
      // Keep the upstream noindex header during the early-access release.
      // Removing it is a separate indexing/privacy decision, not a proxy trick.
      return new Response(req.method === 'HEAD' ? null : upstream.body,{
        status:upstream.status,statusText:upstream.statusText,headers:out
      });
    }
  };
}
