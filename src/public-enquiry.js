// First-party contact form; activation only after backend migration + verified intake.
export const ENQUIRY_PATH = '/enquire/';
const PURPOSES = new Map([
  ['general','General enquiry'],['experience-visitor','Plan an experience'],['experience-host','Become a host'],
  ['sales','Sales enquiry'],['enterprise','Enterprise quotation'],['artisan','Artisan onboarding'],
  ['farmer','Farmer onboarding'],['partnership','Institutional partnership'],['correction','Provenance correction'],
  ['consent-withdrawal','Consent withdrawal']
]);
const CRAFTS = new Map([['woodcraft','Woodcraft'],['textiles','Textiles'],['pottery','Pottery']]);
const escape = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const privacy='We use your details to reply. Please do not include sensitive personal or payment information.';
const exactFields=new Set(['request_id','purpose','name','email','message','craft_region','preferred_date','party_size','acknowledged_privacy','website']);
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const mailSubjectPurpose = subject => {
  const s=subject.toLowerCase();
  if(s.includes('visitor')) return 'experience-visitor';
  if(s.includes('host')) return 'experience-host';
  if(s.includes('withdrawal')) return 'consent-withdrawal';
  if(s.includes('correction')) return 'correction';
  if(s.includes('enterprise')) return 'enterprise';
  if(s.includes('artisan onboarding')) return 'artisan';
  if(s.includes('farmer onboarding')) return 'farmer';
  if(s.includes('partnership')) return 'partnership';
  if(s.includes('sales')||s.includes('starter')||s.includes('growth')||s.includes('business')) return 'sales';
  return 'general';
};
export function linkEnquiries(html) {
  let out=html.replace(/(<a\b[^>]*?)href=(["'])mailto:origin@artisanatlas\.in\?subject=([^"'<>]+)\2([^>]*>)([\s\S]*?<\/a>)/gi,(whole,prefix,q,encoded,suffix,label)=>{if(/origin@artisanatlas\.in/i.test(label))return whole;
    let subject; try{subject=decodeURIComponent(encoded)}catch{subject=''}
    return prefix+'href='+q+ENQUIRY_PATH+'?purpose='+mailSubjectPurpose(subject)+q+suffix+label;
  }).replace(/>Email us</gi,'>Send an enquiry<').replace(/>Email sales</gi,'>Send a sales enquiry<').replace(/>Email about /gi,'>Enquire about ');
  out=out.replace('To request a correction or withdrawal of permission, email ', 'For a <a href="/enquire/?purpose=correction">provenance correction</a> or <a href="/enquire/?purpose=consent-withdrawal">consent withdrawal</a>, use our online forms, or email ');
  if(!/href=["']\/enquire\//i.test(out)&&!out.includes('id="aa-contact-form"')){
    out=out.replace(/<\/main>/i,'<p id="aa-contact-form"><a class="text-link" href="/enquire/?purpose=general">Send us a message</a> · <a href="mailto:origin@artisanatlas.in">origin@artisanatlas.in</a></p></main>');
  }
  return out;
}
function page(values={},error='',receipt=''){
  const purpose=PURPOSES.has(values.purpose)?values.purpose:'general';
  const id=uuid.test(values.request_id || '')?values.request_id:crypto.randomUUID();
  const craft=purpose==='experience-visitor'&&[...CRAFTS.values()].includes(values.craft_region)?values.craft_region:'';
  const title=receipt?'Message sent':craft?'Enquire about '+craft.toLowerCase():purpose==='general'?'Contact us':PURPOSES.get(purpose);
  const hints={'experience-visitor':'Tell us where and when you’d like to visit, and how many people are coming.','experience-host':'Tell us about your craft and where you are based.','correction':'Include the passport ID or link and what needs correcting.','consent-withdrawal':'Include the passport ID or link and the information you want removed.'};
  const field=(name,label,max,type,autocomplete)=>'<label for="'+name+'">'+label+'</label><input id="'+name+'" name="'+name+'" type="'+type+'" autocomplete="'+autocomplete+'" maxlength="'+max+'" value="'+escape(values[name])+'" required>';
  return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow"><title>'+escape(title)+' | Artisan Atlas</title><link rel="stylesheet" href="/experiences.css?v=enquiry2"><link rel="icon" href="/bimi.svg"></head><body><a class="skip" href="#main-content">Skip to content</a><header class="site-header"><div class="container header-inner"><a class="brand" href="/" aria-label="Artisan Atlas home"><img src="/bimi.svg" alt="" width="44" height="44"><span>ARTISAN <em>ATLAS</em><small>TRACE · DISCOVER · PRESERVE</small></span></a><nav aria-label="Main navigation"><a href="/">Home</a><a href="/experiences/">Experiences</a></nav></div></header><main id="main-content" class="container calls enquiry-form"><h1>'+escape(title)+'</h1>'+
  (receipt?'<p>Your message has been saved. Thank you for getting in touch.</p><details><summary>Reference number</summary><p>'+escape(receipt)+'</p></details><p><a class="button" href="/">Return home</a></p>':
  '<p>Send us a message and we’ll reply by email.</p>'+(error?'<p role="alert" class="notice">'+escape(error)+'</p>':'')+
  '<form class="card" action="/enquire/" method="post"><input type="hidden" name="request_id" value="'+escape(id)+'"><input type="hidden" name="purpose" value="'+purpose+'">'+(craft?'<input type="hidden" name="craft_region" value="'+escape(craft)+'">':'')+'<input type="hidden" name="acknowledged_privacy" value="yes"><p>'+
  field('name','Name',100,'text','name')+'</p><p>'+field('email','Email',254,'email','email')+'</p><p><label for="message">Message</label>'+(hints[purpose]?'<small id="message-hint">'+escape(hints[purpose])+'</small>':'')+'<textarea id="message" name="message" required maxlength="2000" rows="4"'+(hints[purpose]?' aria-describedby="message-hint"':'')+'>'+escape(values.message)+'</textarea></p><div hidden aria-hidden="true"><label for="website">Leave blank</label><input id="website" name="website" tabindex="-1" autocomplete="off"></div><p class="fine" id="privacy-note">'+privacy+' By sending, you acknowledge our <a href="/privacy/">privacy notice</a>.</p><p><button type="submit" aria-describedby="privacy-note">Send message</button></p></form>')+
  '<p class="fine">Email: <a href="mailto:origin@artisanatlas.in">origin@artisanatlas.in</a> · <a href="tel:+916305396195">+91 63053 96195</a></p></main></body></html>';

}
function response(body,status=200){return new Response(body,{status,headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','X-Robots-Tag':'noindex, nofollow','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}})}
async function readBounded(req){
  const reader=req.body?.getReader(); if(!reader)throw Error('body');
  const chunks=[];let bytes=0;
  while(true){const {value,done}=await reader.read();if(done)break;bytes+=value.byteLength;if(bytes>16384){await reader.cancel();throw Error('size')}chunks.push(value)}
  const data=new Uint8Array(bytes);let at=0;for(const chunk of chunks){data.set(chunk,at);at+=chunk.length}
  return new TextDecoder('utf-8',{fatal:true}).decode(data);
}
export async function handleEnquiry(req, upstreamFetch, upstreamOrigin){
  const url=new URL(req.url);
  if(req.method==='GET'||req.method==='HEAD'){
    const body=page({purpose:url.searchParams.get('purpose'),craft_region:CRAFTS.get(url.searchParams.get('craft'))});
    return response(req.method==='HEAD'?null:body);
  }
  if(req.method!=='POST')return new Response('Method not allowed',{status:405,headers:{Allow:'GET, HEAD, POST','Cache-Control':'no-store','X-Robots-Tag':'noindex'}});
  if(url.search||req.headers.get('Origin')!=='https://artisanatlas.in'||(req.headers.has('Sec-Fetch-Site')&&req.headers.get('Sec-Fetch-Site')!=='same-origin')||!/^application\/x-www-form-urlencoded(?:;|$)/i.test(req.headers.get('content-type')||''))return response(page({},'This request was not accepted. Please open the form again.'),403);
  let values={};
  try{for(const [key,value] of new URLSearchParams(await readBounded(req))){if(!exactFields.has(key)||Object.hasOwn(values,key))throw Error('fields');values[key]=value.trim()}}catch{return response(page({},'Please submit a valid message within the size limit.'),400)}
  const party=values.party_size?Number(values.party_size):null;
  if(!uuid.test(values.request_id||'')||!PURPOSES.has(values.purpose)||!values.name||values.name.length>100||!values.email||values.email.length>254||!/^\S+@\S+\.\S+$/.test(values.email)||!values.message||values.message.length>2000||(values.craft_region||'').length>180||(values.preferred_date||'').length>100||(party!==null&&(!Number.isInteger(party)||party<1||party>200))||values.acknowledged_privacy!=='yes'||values.website)return response(page(values,'Please enter your name, a valid email address and a message.'),400);
  try{
    const upstream=await upstreamFetch(upstreamOrigin+'/public-enquiries/v1/',{method:'POST',headers:{'Content-Type':'application/json','Origin':'https://artisanatlas.in','Accept':'application/json'},body:JSON.stringify({...values,party_size:party,acknowledged_privacy:true}),redirect:'manual',signal:AbortSignal.timeout(15000)});
    if(upstream.status===200||upstream.status===201){const result=await upstream.json();if(result.ok===true&&result.receipt===values.request_id)return response(page({},'',result.receipt),200)}
    if(upstream.status===429)return response(page(values,'We cannot accept further requests right now. Please try later.'),429);
    if(upstream.status===400||upstream.status===409)return response(page(values,'We could not save this request. Please check your message or open a fresh form.'),400);
  }catch{/* Never expose upstream errors or personal details in logs. */}
  return response(page(values,'We could not confirm receipt. Your message may not have been saved; please retry this same form or use the displayed email.'),503);
}
