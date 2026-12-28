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
