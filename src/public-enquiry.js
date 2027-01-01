// First-party contact form; activation only after backend migration + verified intake.
export const ENQUIRY_PATH = '/enquire/';
const PURPOSES = new Map([
  ['general','General enquiry'],['experience-visitor','Plan an experience'],['experience-host','Become a host'],
  ['sales','Sales enquiry'],['enterprise','Enterprise quotation'],['artisan','Artisan onboarding'],
  ['farmer','Farmer onboarding'],['partnership','Institutional partnership'],['correction','Provenance correction'],
  ['consent-withdrawal','Consent withdrawal']
]);
const escape = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const privacy='We will use your enquiry details to respond to your request and arrange any follow-up you agree to. Authorised staff can access them privately. Do not include identity documents, payment details, medical information or confidential records.';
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
export function linkEnquiries(html, insertContact=false) {
  let out=html.replace(/(<a\b[^>]*?)href=(["'])mailto:origin@artisanatlas\.in\?subject=([^"'<>]+)\2([^>]*>)([\s\S]*?<\/a>)/gi,(whole,prefix,q,encoded,suffix,label)=>{if(/origin@artisanatlas\.in/i.test(label))return whole;
    let subject; try{subject=decodeURIComponent(encoded)}catch{subject=''}
    return prefix+'href='+q+ENQUIRY_PATH+'?purpose='+mailSubjectPurpose(subject)+q+suffix+label;
  }).replace(/>Email us</gi,'>Send an enquiry<').replace(/>Email sales</gi,'>Send a sales enquiry<').replace(/>Email about /gi,'>Enquire about ');
  out=out.replace('To request a correction or withdrawal of permission, email ', 'For a <a href="/enquire/?purpose=correction">provenance correction</a> or <a href="/enquire/?purpose=consent-withdrawal">consent withdrawal</a>, use our online forms, or email ');
  if((insertContact||!/href=["']\/enquire\//i.test(out))&&!out.includes('id="aa-contact-form"')){
    out=out.replace(/<\/main>/i,'<section class="section wrap" id="aa-contact-form"><h2>Write to us online</h2><p><a class="button" href="/enquire/?purpose=general">Open our enquiry form</a></p><p>Prefer email? <a href="mailto:origin@artisanatlas.in">origin@artisanatlas.in</a></p></section></main>');
  }
  return out;
}
function page(values={},error='',receipt=''){
  const purpose=PURPOSES.has(values.purpose)?values.purpose:'general';
  const id=uuid.test(values.request_id || '')?values.request_id:crypto.randomUUID();
  const opt=[...PURPOSES].map(([k,v])=>'<option value="'+k+'"'+(k===purpose?' selected':'')+'>'+escape(v)+'</option>').join('');
  const title=receipt?'Enquiry received':'Tell us what you have in mind';
  const field=(name,label,max,required=false,type='text')=>'<label for="'+name+'">'+label+(required?' (required)':' (optional)')+'</label><input id="'+name+'" name="'+name+'" type="'+type+'" maxlength="'+max+'" value="'+escape(values[name])+'"'+(required?' required':'')+'>';
  return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex, nofollow"><title>'+title+' | Artisan Atlas</title><link rel="stylesheet" href="/experiences.css?v=enquiry1"><link rel="icon" href="/bimi.svg"></head><body><a class="skip" href="#main-content">Skip to content</a><header class="site-header"><div class="container header-inner"><a class="brand" href="/" aria-label="Artisan Atlas home"><img src="/bimi.svg" alt="" width="44" height="44"><span>ARTISAN <em>ATLAS</em><small>TRACE · DISCOVER · PRESERVE</small></span></a><nav aria-label="Main navigation"><a href="/experiences/">Experiences</a><a href="/sales/">Sales</a><a href="/contact/">Contact</a></nav></div></header><main id="main-content" class="container calls enquiry-form"><p class="eyebrow">ARTISAN ATLAS · CONTACT</p><h1>'+title+'</h1>'+
  (receipt?'<p>Your message has been saved for the Artisan Atlas team. Keep this receipt for your records: <strong>'+escape(receipt)+'</strong>.</p><p>Sending an enquiry is not a booking, payment or guarantee of availability.</p><p><a class="button" href="/">Return home</a></p>':
  '<p>Share your request. We confirm the relevant details with you before any commitment.</p>'+(error?'<p role="alert" class="notice">'+escape(error)+'</p>':'')+
  '<form class="card" action="/enquire/" method="post"><input type="hidden" name="request_id" value="'+escape(id)+'"><p><label for="purpose">What can we help you with?</label><select id="purpose" name="purpose" required>'+opt+'</select></p><p>'+
  field('name','Your name',100,true)+'</p><p>'+field('email','Email address for our reply',254,true,'email')+'</p><p>'+
  field('craft_region','Craft, region or organisation',180)+'</p><p>'+field('preferred_date','Preferred date or flexibility',100)+'</p><p><label for="party_size">Party size / host capacity (optional)</label><input id="party_size" name="party_size" type="number" min="1" max="200" value="'+escape(values.party_size)+'"></p><p><label for="message">What would you like to tell us? (required)</label><textarea id="message" name="message" required maxlength="2000" rows="6">'+escape(values.message)+'</textarea></p><div hidden aria-hidden="true"><label for="website">Leave blank</label><input id="website" name="website" tabindex="-1" autocomplete="off"></div><p>'+privacy+'</p><p><a href="/privacy/">Privacy information</a></p><p><label><input type="checkbox" name="acknowledged_privacy" value="yes" required '+(values.acknowledged_privacy?'checked':'')+'> I have read the privacy information and understand how this enquiry will be handled.</label></p><p><button type="submit">Send enquiry</button></p></form>')+
  '<p>Prefer email? <a href="mailto:origin@artisanatlas.in">origin@artisanatlas.in</a>.</p></main></body></html>';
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
    const body=page({purpose:url.searchParams.get('purpose')});
    return response(req.method==='HEAD'?null:body);
  }
  if(req.method!=='POST')return new Response('Method not allowed',{status:405,headers:{Allow:'GET, HEAD, POST','Cache-Control':'no-store','X-Robots-Tag':'noindex'}});
  if(url.search||req.headers.get('Origin')!=='https://artisanatlas.in'||(req.headers.has('Sec-Fetch-Site')&&req.headers.get('Sec-Fetch-Site')!=='same-origin')||!/^application\/x-www-form-urlencoded(?:;|$)/i.test(req.headers.get('content-type')||''))return response(page({},'This request was not accepted. Please open the form again.'),403);
  let values={};
  try{for(const [key,value] of new URLSearchParams(await readBounded(req))){if(!exactFields.has(key)||Object.hasOwn(values,key))throw Error('fields');values[key]=value.trim()}}catch{return response(page({},'Please submit a valid message within the size limit.'),400)}
  const party=values.party_size?Number(values.party_size):null;
  if(!uuid.test(values.request_id||'')||!PURPOSES.has(values.purpose)||!values.name||values.name.length>100||!values.email||values.email.length>254||!/^\S+@\S+\.\S+$/.test(values.email)||!values.message||values.message.length>2000||(values.craft_region||'').length>180||(values.preferred_date||'').length>100||(party!==null&&(!Number.isInteger(party)||party<1||party>200))||values.acknowledged_privacy!=='yes'||values.website)return response(page(values,'Please check the required fields and your privacy acknowledgment.'),400);
  try{
    const upstream=await upstreamFetch(upstreamOrigin+'/public-enquiries/v1/',{method:'POST',headers:{'Content-Type':'application/json','Origin':'https://artisanatlas.in','Accept':'application/json'},body:JSON.stringify({...values,party_size:party,acknowledged_privacy:true}),redirect:'manual',signal:AbortSignal.timeout(15000)});
    if(upstream.status===200||upstream.status===201){const result=await upstream.json();if(result.ok===true&&result.receipt===values.request_id)return response(page({},'',result.receipt),200)}
    if(upstream.status===429)return response(page(values,'We cannot accept further requests right now. Please try later.'),429);
    if(upstream.status===400||upstream.status===409)return response(page(values,'We could not save this request. Please check your message or open a fresh form.'),400);
  }catch{/* Never expose upstream errors or personal details in logs. */}
  return response(page(values,'We could not confirm receipt. Your message may not have been saved; please retry this same form or use the displayed email.'),503);
}
