import test from 'node:test';
import assert from 'node:assert/strict';
import { bridgeLegacy } from '../src/python-edge.js';
import worker from '../src/worker.js';
const legacy = {fetch: async req=>new Response('legacy:'+new URL(req.url).pathname)};
const env = {ASSETS:{fetch:async req=>new Response('asset:'+new URL(req.url).pathname)}};
const req=(path,options)=>new Request('https://artisanatlas.in'+path,options);
test('selected public paths reach fixed upstream and private headers are stripped',async()=>{
  const wrapped=bridgeLegacy(legacy,async (url,options)=>{
    assert.equal(url,'https://hopeful-simplicity-production-56878f31.up.railway.app/trace/?id=AA-PRD-123');
    assert.equal(options.headers.get('cookie'),null);
    assert.equal(options.headers.get('authorization'),null);
    assert.equal(options.headers.get('x-forwarded-host'),null);
    assert.equal(options.redirect,'manual');
    return new Response('new django',{headers:{'set-cookie':'should-not-be-forwarded','x-robots-tag':'noindex, nofollow'}});
  });
  const res=await wrapped.fetch(req('/trace/?id=AA-PRD-123',{headers:{cookie:'private=1',authorization:'Bearer secret','x-forwarded-host':'bad.invalid'}}),env);
  assert.equal(await res.text(),'new django');
  assert.equal(res.headers.get('set-cookie'),null);
  assert.equal(res.headers.get('cache-control'),'no-store');
  assert.equal(res.headers.get('x-robots-tag'),'noindex, nofollow');
});
test('legacy routes preserved and admin/evidence never sent upstream',async()=>{
  const wrapped=bridgeLegacy(legacy,()=>{throw Error('unexpected upstream')});
  for(const path of ['/atlas','/passport/AA-DEMO-001','/artisan/old-id','/village/old-id','/material/old-id','/batch/old-id','/supplier/old-id','/admin/','/admin-setup/','/admin-qr/AA-PRD-123/','/staff/evidence/abc/']){
    assert.equal(await (await wrapped.fetch(req(path),env)).text(),'legacy:'+path);
  }
  assert.equal((await wrapped.fetch(req('/admin/zoom',{method:'POST'}),env)).status,405);
  assert.equal(await (await wrapped.fetch(req('/bimi.svg'),env)).text(),'asset:/bimi.svg');
});
test('new passport 404 and withdrawal do not fall back to old data',async()=>{
  for(const status of [404,410]){
    const wrapped=bridgeLegacy(legacy,async()=>new Response('hidden',{status}));
    const res=await wrapped.fetch(req('/p/AA-PRD-TEST/'),env);
    assert.equal(res.status,status);
    assert.equal(await res.text(),'hidden');
  }
});
test('upstream outage falls back only for existing public pages',async()=>{
  for(const fetcher of [async()=>{throw Error('offline')},async()=>new Response('bad',{status:503})]){
    const wrapped=bridgeLegacy(legacy,fetcher);
    assert.equal(await (await wrapped.fetch(req('/'),env)).text(),'legacy:/');
    assert.equal((await wrapped.fetch(req('/p/AA-PRD-TEST/'),env)).status,503);
    assert.equal((await wrapped.fetch(req('/static/atlas/site.css'),env)).status,503);
  }
});
test('redirects are limited to public first-party routes',async()=>{
  let wrapped=bridgeLegacy(legacy,async()=>new Response(null,{status:302,headers:{location:'/p/AA-PRD-TEST/'}}));
  assert.equal((await wrapped.fetch(req('/trace/'),env)).headers.get('location'),'/p/AA-PRD-TEST/');
  assert.equal((await wrapped.fetch(req('/p/AA-PRD-TEST'),env)).status,308);
  for(const location of ['https://evil.invalid/p/AA-PRD-TEST/','/admin/','/admin-setup/']){
    wrapped=bridgeLegacy(legacy,async()=>new Response(null,{status:302,headers:{location}}));
    assert.equal((await wrapped.fetch(req('/trace/'),env)).status,503);
  }
});
test('legacy demo remains accessible from actual Worker',async()=>{
  const stubDB={prepare(){throw Error('Should not query D1 for demo route')}};
  const res=await worker.fetch(req('/passport/AA-DEMO-001'),{...env,DB:stubDB});
  assert.equal(res.status,200);
  assert.match(await res.text(),/Illustrative record only/);
});
test('legacy public pages show the current business contact links',async()=>{
  const stubDB={prepare(){throw Error('Should not query D1 for contact pages')}};
  for(const path of ['/contact','/sales','/pricing','/privacy','/passport/AA-DEMO-001']){
    const res=await worker.fetch(req(path),{...env,DB:stubDB});
    assert.equal(res.status,200);
    const html=await res.text();
    assert.match(html,/href="tel:\+916305396195"/);
    assert.match(html,/href="mailto:origin@artisanatlas\.in"/);
    assert.match(html,/\+91 63053 96195/);
    assert.doesNotMatch(html,/Telephone contact details will be added/);
  }
});

const html=(head='')=>new Response('<!doctype html><html><head><title>Old</title><meta name="description" content="Old">'+head+'</head><body><h1>Public page</h1></body></html>',{headers:{'Content-Type':'text/html; charset=utf-8','X-Robots-Tag':'noindex, nofollow'}});
test('canonical informational routes index only at first-party host',async()=>{
  const wrapped=bridgeLegacy(legacy,async()=>html('<link rel="canonical" href="https://artisanatlas.in/">'));
  const res=await wrapped.fetch(req('/'),env);
  assert.equal(res.headers.get('x-robots-tag'),null);
  const body=await res.text();
  assert.match(body,/<title>Artisan Atlas \| Digital Product Passports &amp; Product Provenance<\/title>/);
  assert.match(body,/rel="canonical" href="https:\/\/artisanatlas.in\//);
  assert.equal((body.match(/rel="canonical"/g)||[]).length,1);
  assert.match(body,/"@type":"Organization"/);
  const graph=JSON.parse(body.match(/<script type="application\/ld\+json">([^<]+)<\/script>/)[1])['@graph'];
  const org=graph.find(row=>row['@type']==='Organization');
  assert.equal(org.name,'Artisan Atlas');
  assert.deepEqual(org.sameAs,['https://www.instagram.com/artisanatlas_in/']);
  assert.equal(org.url,'https://artisanatlas.in/');
  assert.equal(graph.find(row=>row['@type']==='WebSite').publisher['@id'],org['@id']);
  assert.match(body,/property="og:title"/);
  assert.match(body,/href="https:\/\/artisanatlas.in\//);
  for(const path of ['/p/AA-PRD-EXAMPLE/','/atlas/','/categories/','/products/','/sales/?q=test']){
    const r=await wrapped.fetch(req(path),env);
    assert.equal(r.headers.get('x-robots-tag'),'noindex, nofollow',path);
  }
  const other=await wrapped.fetch(new Request('https://staging.example/'),env);
  assert.equal(other.headers.get('x-robots-tag'),'noindex, nofollow');
  assert.doesNotMatch(await other.text(),/application\/ld\+json/);
  const withQuery = await wrapped.fetch(req('/?ref=test'),env);
  assert.equal(withQuery.headers.get('x-robots-tag'),'noindex, nofollow');
  assert.doesNotMatch(await withQuery.text(),/application\/ld\+json/);
});
test('explicit HTML noindex and other robots policies are never lifted',async()=>{
  let wrapped=bridgeLegacy(legacy,async()=>html('<meta content="noindex,follow" name="robots">'));
  assert.equal((await wrapped.fetch(req('/about/'),env)).headers.get('x-robots-tag'),'noindex, nofollow');
  wrapped=bridgeLegacy(legacy,async()=>new Response('<html><head><title>Restricted</title></head></html>',{headers:{'Content-Type':'text/html','X-Robots-Tag':'noindex'}}));
  assert.equal((await wrapped.fetch(req('/about/'),env)).headers.get('x-robots-tag'),'noindex');
});
test('sitemap contains canonical confirmed informational routes only; robots permits their crawl',async()=>{
  const wrapped=bridgeLegacy(legacy,()=>{throw Error('No upstream needed')});
  const sitemap=await (await wrapped.fetch(req('/sitemap.xml'),env)).text();
  assert.match(sitemap,/<loc>https:\/\/artisanatlas.in\/<\/loc>/);
  assert.match(sitemap,/<loc>https:\/\/artisanatlas.in\/about\/<\/loc>/);
  assert.doesNotMatch(sitemap,/\/p\/|\/passport\/|\/products\/|\/admin\/|railway.app/);
  const robots=await (await wrapped.fetch(req('/robots.txt'),env)).text();
  assert.match(robots,/Sitemap: https:\/\/artisanatlas.in\/sitemap.xml/);
  assert.match(robots,/Disallow: \/admin\//);
  const head=await wrapped.fetch(req('/sitemap.xml',{method:'HEAD'}),env);
  assert.equal(await head.text(),'');
});
test('legacy demo is noindex and BIMI remains static',async()=>{
  const response=await worker.fetch(req('/passport/AA-DEMO-001'),env);
  assert.equal(response.headers.get('x-robots-tag'),'noindex, nofollow');
  assert.equal(await (await worker.fetch(req('/bimi.svg'),env)).text(),'asset:/bimi.svg');
});

test('HTTP and www requests redirect to canonical HTTPS without changing path or query',async()=>{
  const wrapped=bridgeLegacy(legacy,()=>{throw Error('No upstream on redirect')});
  for(const origin of ['http://artisanatlas.in','http://www.artisanatlas.in','https://www.artisanatlas.in']){
    for(const p of ['/','/bimi.svg','/passport/AA-DEMO-001?ref=one','/admin/']){
      const response=await wrapped.fetch(new Request(origin+p,{method:'HEAD'}),env);
      assert.equal(response.status,308);
      assert.equal(response.headers.get('location'),'https://artisanatlas.in'+p);
      assert.equal(await response.text(),'');
    }
    const rejected=await wrapped.fetch(new Request(origin+'/admin/',{method:'POST'}),env);
    assert.equal(rejected.status,405);
  }
});

test('Google ownership file returns exact contents at the canonical URL',async()=>{
  const path='/google7399a1934dd4a6c7.html';
  const wrapped=bridgeLegacy({fetch:()=>{throw Error('No legacy fetch needed')}},()=>{throw Error('No upstream fetch needed')});
  const res=await wrapped.fetch(req(path),env);
  assert.equal(res.status,200);
  assert.equal(res.headers.get('location'),null);
  assert.equal(await res.text(),'google-site-verification: google7399a1934dd4a6c7.html');
  const head=await wrapped.fetch(req(path,{method:'HEAD'}),env);
  assert.equal(head.status,200);
  assert.equal(await head.text(),'');
  assert.equal((await wrapped.fetch(req(path,{method:'POST'}),env)).status,405);
  const http=await wrapped.fetch(new Request('http://artisanatlas.in'+path),env);
  assert.equal(http.status,308);
  assert.equal(http.headers.get('location'),'https://artisanatlas.in'+path);
});


test('additional authorized Search Console ownership file is served without losing founder verification',async()=>{
  const wrapped=bridgeLegacy(legacy,()=>{throw Error('No upstream fetch needed')});
  for(const file of ['google7399a1934dd4a6c7.html','google9c91b31c4bbb0c88.html']){
    const path='/'+file;
    const get=await wrapped.fetch(req(path),env);
    assert.equal(get.status,200);
    assert.equal(get.headers.get('location'),null);
    assert.equal(get.headers.get('content-type'),'text/plain; charset=utf-8');
    assert.equal(await get.text(),'google-site-verification: '+file);
    const head=await wrapped.fetch(req(path,{method:'HEAD'}),env);
    assert.equal(head.status,200);
    assert.equal(await head.text(),'');
    assert.equal((await wrapped.fetch(req(path,{method:'POST'}),env)).status,405);
    const redirect=await wrapped.fetch(new Request('http://artisanatlas.in'+path),env);
    assert.equal(redirect.status,308);
    assert.equal(redirect.headers.get('location'),'https://artisanatlas.in'+path);
  }
  const unknown='/google-not-authorized.html';
  assert.equal(await (await wrapped.fetch(req(unknown),env)).text(),'legacy:'+unknown);
});


test('retailer guide serves canonical static copy without upstream or D1',async()=>{
  const path='/learn/retailer-provenance-checklist/';
  const wrapped=bridgeLegacy({fetch:()=>{throw Error('No legacy needed')}},()=>{throw Error('No upstream needed')});
  const r=await wrapped.fetch(req(path),env);
  assert.equal(r.status,200);
  assert.equal(r.headers.get('x-robots-tag'),null);
  const body=await r.text();
  assert.match(body,/From workshop to shop shelf/);
  assert.match(body,/Illustrative example only/);
  assert.match(body,/eur-lex\.europa\.eu\/eli\/reg\/2024\/1781\/oj/);
  assert.match(body,/rel="canonical" href="https:\/\/artisanatlas\.in\/learn\/retailer-provenance-checklist\/"/);
  assert.equal((body.match(/rel="canonical"/g)||[]).length,1);
  assert.equal((await wrapped.fetch(req(path.slice(0,-1)),env)).headers.get('location'),path);
  const head=await wrapped.fetch(req(path,{method:'HEAD'}),env);
  assert.equal(head.status,200); assert.equal(await head.text(),'');
  assert.equal((await wrapped.fetch(req(path+'?ref=test'),env)).headers.get('x-robots-tag'),'noindex, nofollow');
  assert.equal((await wrapped.fetch(req(path,{method:'POST'}),env)).status,405);
  const sitemap=await (await wrapped.fetch(req('/sitemap.xml'),env)).text();
  assert.match(sitemap,/<loc>https:\/\/artisanatlas\.in\/learn\/retailer-provenance-checklist\/<\/loc>/);
});
test('the indexable homepage introduces the educational guide, not private pages',async()=>{
  const wrapped=bridgeLegacy(legacy,async()=>new Response('<html><head><title>Old</title></head><body><main>Home</main></body></html>',{headers:{'Content-Type':'text/html','X-Robots-Tag':'noindex, nofollow'}}));
  assert.match(await (await wrapped.fetch(req('/'),env)).text(),/href="\/learn\/retailer-provenance-checklist\/"/);
  assert.doesNotMatch(await (await wrapped.fetch(req('/?q=test'),env)).text(),/aa-retailer-guide-heading/);
  assert.doesNotMatch(await (await wrapped.fetch(req('/p/AA-PRD-EXAMPLE/'),env)).text(),/aa-retailer-guide-heading/);
});

test('IndexNow proof serves only the authorized public canonical root filename',async()=>{
  const path='/5898783fddc213a0d9630abd89925f9d.txt';
  const wrapped=bridgeLegacy(legacy,()=>{throw Error('No upstream needed')});
  const get=await wrapped.fetch(req(path),env);
  assert.equal(get.status,200);
  assert.equal(await get.text(),'5898783fddc213a0d9630abd89925f9d');
  assert.equal(get.headers.get('content-type'),'text/plain; charset=utf-8');
  assert.equal(get.headers.get('x-robots-tag'),'noindex');
  const head=await wrapped.fetch(req(path,{method:'HEAD'}),env);
  assert.equal(head.status,200);
  assert.equal(await head.text(),'');
  assert.equal((await wrapped.fetch(req(path,{method:'POST'}),env)).status,405);
  assert.equal((await wrapped.fetch(new Request('https://www.artisanatlas.in'+path),env)).headers.get('location'),'https://artisanatlas.in'+path);
  assert.equal(await (await wrapped.fetch(req('/not-indexnow.txt'),env)).text(),'legacy:/not-indexnow.txt');
  const sitemap=await (await wrapped.fetch(req('/sitemap.xml'),env)).text();
  assert.doesNotMatch(sitemap,/5898783fddc213a0d9630abd89925f9d/);
});

test('Experiences pre-launch page is a canonical static route without personal data or payments',async()=>{
  const path='/experiences/';
  const wrapped=bridgeLegacy({fetch:()=>{throw Error('No legacy needed')}},()=>{throw Error('No upstream needed')});
  const get=await wrapped.fetch(req(path),env);
  assert.equal(get.status,200);
  assert.equal(get.headers.get('x-robots-tag'),null);
  const body=await get.text();
  assert.match(body,/Learn the craft/);
  assert.match(body,/ENQUIRIES OPEN/);
  assert.match(body,/mailto:origin@artisanatlas\.in/);
  assert.match(body,/href="\/enquire\/\?purpose=experience-visitor&amp;craft=woodcraft"/);
  assert.match(body,/A suitable host, schedule and cost are confirmed/);
  assert.match(body,/before you book/);
  assert.doesNotMatch(body,/pilot|illustrative|sample session/i);
  assert.match(body,/href="\/enquire\/\?purpose=experience-visitor"/);
  assert.doesNotMatch(body,/<form|checkout|type="password"/i);
  assert.match(body,/rel="canonical" href="https:\/\/artisanatlas\.in\/experiences\/"/);
  assert.equal((body.match(/rel="canonical"/g)||[]).length,1);
  const css=await wrapped.fetch(req('/experiences.css'),env);
  assert.equal(css.headers.get('content-type'),'text/css; charset=utf-8');
  assert.match(await css.text(),/@media\(max-width:760px\)/);
  assert.equal((await wrapped.fetch(req(path.slice(0,-1)),env)).headers.get('location'),path);
  const head=await wrapped.fetch(req(path,{method:'HEAD'}),env);
  assert.equal(head.status,200); assert.equal(await head.text(),'');
  assert.equal((await wrapped.fetch(req(path+'?ref=test'),env)).headers.get('x-robots-tag'),'noindex, nofollow');
  assert.equal((await wrapped.fetch(req(path,{method:'POST'}),env)).status,405);
  const sitemap=await (await wrapped.fetch(req('/sitemap.xml'),env)).text();
  assert.match(sitemap,/<loc>https:\/\/artisanatlas\.in\/experiences\/<\/loc>/);
  assert.doesNotMatch(sitemap,/experiences\.css/);
});
test('homepage navigation and main content link to Experiences without indexing private pages',async()=>{
  const wrapped=bridgeLegacy(legacy,async()=>new Response('<html><head><title>Old</title></head><body><nav><a href="/about/">About</a></nav><main>Home</main></body></html>',{headers:{'Content-Type':'text/html','X-Robots-Tag':'noindex, nofollow'}}));
  const body=await (await wrapped.fetch(req('/'),env)).text();
  assert.match(body,/<nav>[\s\S]*href="\/experiences\/"[\s\S]*<\/nav>/);
  assert.match(body,/aa-experiences-heading/);
  assert.doesNotMatch(await (await wrapped.fetch(req('/?q=test'),env)).text(),/aa-experiences-heading/);
  assert.doesNotMatch(await (await wrapped.fetch(req('/p/AA-PRD-EXAMPLE/'),env)).text(),/aa-experiences-heading/);
});

test('future Experiences custom domains are redirect-only and never forward requests',async()=>{
  const wrapped=bridgeLegacy({fetch:()=>{throw Error('No legacy needed')}},()=>{throw Error('No upstream needed')});
  for(const host of ['experience.artisanatlas.in','experiences.artisanatlas.in']){
    for(const path of ['/','/experiences/','/admin/?token=private','/p/PRIVATE/','/robots.txt']){
      for(const method of ['GET','HEAD']){
        const response=await wrapped.fetch(new Request('https://'+host+path,{method}),env);
        assert.equal(response.status,308);
        assert.equal(response.headers.get('location'),'https://artisanatlas.in/experiences/');
        assert.equal(await response.text(),'');
      }
      assert.equal((await wrapped.fetch(new Request('https://'+host+path,{method:'POST'}),env)).status,405);
    }
  }
  const primary=await wrapped.fetch(req('/experiences/'),env);
  assert.equal(primary.status,200);
  assert.equal(primary.headers.get('location'),null);
  const www=await wrapped.fetch(new Request('https://www.artisanatlas.in/experiences/'),env);
  assert.equal(www.headers.get('location'),'https://artisanatlas.in/experiences/');
  const robots=await wrapped.fetch(req('/robots.txt'),env);
  assert.match(await robots.text(),/Disallow: \/admin\//);
});

test('website enquiry form is private and preselects purpose',async()=>{
  const wrapped=bridgeLegacy({fetch:()=>{throw Error('No legacy needed')}},()=>{throw Error('No upstream needed')});
  const get=await wrapped.fetch(req('/enquire/?purpose=experience-host'),env);
  assert.equal(get.status,200);
  assert.equal(get.headers.get('x-robots-tag'),'noindex, nofollow');
  const body=await get.text();
  assert.match(body,/type="hidden" name="purpose" value="experience-host"/);
  assert.equal((body.match(/ required(?:[ >])/g)||[]).length,3);
  assert.doesNotMatch(body,/name="(?:craft_region|preferred_date|party_size)"|<select|type="checkbox"/);
  assert.match(body,/By sending, you acknowledge our/);
  assert.match(body,/autocomplete="name"/);
  assert.match(body,/autocomplete="email"/);
  const craft=await (await wrapped.fetch(req('/enquire/?purpose=experience-visitor&craft=woodcraft'),env)).text();
  assert.match(craft,/Enquire about woodcraft/);
  assert.match(craft,/type="hidden" name="craft_region" value="Woodcraft"/);
  assert.match(body,/name="email"[^>]*required/);
  assert.match(body,/action="\/enquire\/" method="post"/);
  assert.match(body,/mailto:origin@artisanatlas\.in/);
});
test('enquiry receipt shown only after upstream durable success and exact ID',async()=>{
  const id='e4aa2087-fc76-4c8d-bf6c-a3e25236ec1f';
  const fields=new URLSearchParams({request_id:id,purpose:'general',name:'Test',email:'test@example.invalid',message:'Test message',acknowledged_privacy:'yes',website:''});
  const request=origin=>req('/enquire/',{method:'POST',headers:{Origin:origin,'Content-Type':'application/x-www-form-urlencoded','Sec-Fetch-Site':'same-origin',Cookie:'private=secret'},body:fields.toString()});
  let calls=0;
  const wrapped=bridgeLegacy(legacy,async (url,options)=>{
    calls++;
    assert.match(url,/\/public-enquiries\/v1\/$/);
    assert.equal(options.method,'POST');
    assert.equal(options.headers.Cookie,undefined);
    assert.equal(JSON.parse(options.body).email,'test@example.invalid');
    return Response.json({ok:true,receipt:id},{status:201});
  });
  const got=await wrapped.fetch(request('https://artisanatlas.in'),env);
  assert.equal(got.status,200);
  assert.match(await got.text(),/Your message has been saved/);
  assert.equal((await wrapped.fetch(request('https://other.invalid'),env)).status,403);
  assert.equal(calls,1);
  const blocked=bridgeLegacy(legacy,async()=>new Response('No backend',{status:503}));
  const unavailable=await blocked.fetch(request('https://artisanatlas.in'),env);
  assert.equal(unavailable.status,503);
  const body=await unavailable.text();
  assert.doesNotMatch(body,/Your message has been saved/);
  assert.match(body,/could not confirm receipt/i);
});
test('public enquiry CTA rewriting retains visible business email',async()=>{
  const wrapped=bridgeLegacy(legacy,async()=>new Response('<html><head><title>Old</title></head><body><main><a href="mailto:origin@artisanatlas.in?subject=Artisan%20Atlas%20sales%20enquiry">Email sales</a><a href="mailto:origin@artisanatlas.in">origin@artisanatlas.in</a></main></body></html>',{headers:{'Content-Type':'text/html','X-Robots-Tag':'noindex, nofollow'}}));
  const html=await (await wrapped.fetch(req('/contact/'),env)).text();
  assert.match(html,/href="\/enquire\/\?purpose=sales"/);
  assert.match(html,/href="mailto:origin@artisanatlas\.in">origin@artisanatlas\.in/);
  assert.match(html,/Send a sales enquiry/);
});

test('each informational page without an email CTA still offers the online form',async()=>{
  const wrapped=bridgeLegacy(legacy,async()=>new Response('<html><head><title>Old</title></head><body><main><p>Contact us</p></main><footer><a href="mailto:origin@artisanatlas.in">origin@artisanatlas.in</a></footer></body></html>',{headers:{'Content-Type':'text/html','X-Robots-Tag':'noindex, nofollow'}}));
  for(const path of ['/','/impact/','/about/','/verification/']) {
    const html=await (await wrapped.fetch(req(path),env)).text();
    assert.match(html,/href="\/enquire\/\?purpose=general"/);
    assert.match(html,/href="mailto:origin@artisanatlas\.in">origin@artisanatlas\.in/);
  }
});
test('privacy page provides specific direct forms while keeping address visible',async()=>{
  const wrapped=bridgeLegacy(legacy,async()=>new Response('<html><head><title>Old</title></head><body><main><p>To request a correction or withdrawal of permission, email <a href="mailto:origin@artisanatlas.in?subject=Artisan%20Atlas%20consent%20withdrawal">origin@artisanatlas.in</a>.</p></main></body></html>',{headers:{'Content-Type':'text/html','X-Robots-Tag':'noindex, nofollow'}}));
  const html=await (await wrapped.fetch(req('/privacy/'),env)).text();
  assert.match(html,/href="\/enquire\/\?purpose=correction"/);
  assert.match(html,/href="\/enquire\/\?purpose=consent-withdrawal"/);
  assert.match(html,/mailto:origin@artisanatlas\.in/);
});
