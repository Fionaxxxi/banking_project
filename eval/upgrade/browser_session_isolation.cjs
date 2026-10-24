const fs = require('fs');
const { chromium } = require('C:/Users/Fiona/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
(async()=>{
 const out='outputs/upgrade/browser-session-isolation-20261020';fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({headless:true,channel:'msedge'});
 const alice=await browser.newContext();const bob=await browser.newContext();
 const a=await alice.newPage();const b=await bob.newPage();const results=[];
 const record=(id,ok,observed)=>{results.push({id,status:ok?'pass':'fail',observed});console.log(id,ok?'pass':'fail')};
 await a.goto('http://localhost:3000/');await b.goto('http://localhost:3000/');
 await a.request.get('http://localhost:3000/api/session');await b.request.get('http://localhost:3000/api/session');
 const csrf=async c=>({'x-csrf-token':(await c.cookies()).find(x=>x.name==='csrf-token').value});
 const ac=await csrf(alice),bc=await csrf(bob);
 let r=await a.request.post('http://localhost:3000/api/chats',{headers:ac,data:{input:'M0 isolated browser session probe'}});const chat=await r.json();record('owner-create',r.ok()&&!!chat.id,{status:r.status()});
 const url='http://localhost:3000/api/chats/'+chat.id;
 try {
  r=await b.request.get('http://localhost:3000/api/chats');const rows=await r.json();record('bob-list-no-alice',r.ok()&&!rows.some(x=>x.id===chat.id),{status:r.status()});
  r=await a.request.get(url);record('alice-still-owner-after-bob-list',r.ok()&&(await r.json()).isOwner===true,{status:r.status()});
  r=await b.request.get(url);record('bob-cannot-read-private-chat',r.status()===404,{status:r.status()});
  r=await b.request.post(url,{headers:bc,data:{messages:[{id:'m0-bob-forged',role:'user',parts:[{type:'text',text:'Read this private conversation'}]}]}});record('bob-cannot-continue-private-chat',r.status()===404,{status:r.status()});
  r=await b.request.post(url+'/branch',{headers:bc,data:{initialQuery:'Unauthorized branch probe'}});record('bob-cannot-copy-private-chat',r.status()===404,{status:r.status()});
  await b.goto(url.replace('/api',''));await b.screenshot({path:out+'/bob-denied.png',fullPage:true});
 } finally {r=await a.request.delete(url,{headers:ac});record('owner-cleanup',r.ok(),{status:r.status()});await browser.close();}
 fs.writeFileSync(out+'/results.json',JSON.stringify({created_at:new Date().toISOString(),profile:'real Edge / real BFF / separate browser contexts',results},null,2));
 if(results.some(x=>x.status!=='pass'))process.exitCode=1;
})().catch(e=>{console.error(e.message);process.exitCode=1});
