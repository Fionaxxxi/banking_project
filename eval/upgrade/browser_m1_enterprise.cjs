const fs=require('fs');
const {chromium}=require('C:/Users/Fiona/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out='outputs/upgrade/m1-enterprise-'+new Date().toISOString().replace(/[:.]/g,'-');fs.mkdirSync(out,{recursive:true});
let browser,alice,chatId,topicId;const checks=[];
function record(name,passed,details={}){checks.push({name,passed,details});fs.writeFileSync(out+'/observations.json',JSON.stringify({checks},null,2));console.log(name,passed?'pass':'FAIL');if(!passed)throw new Error(name);}
(async()=>{
 browser=await chromium.launch({channel:'msedge',headless:true});alice=await browser.newContext();const bob=await browser.newContext();const page=await alice.newPage();await page.goto('http://localhost:3000/');await bob.newPage().then(p=>p.goto('http://localhost:3000/'));
 const headers={'x-csrf-token':(await alice.cookies()).find(c=>c.name==='csrf-token').value};
 await page.locator('textarea').first().fill('What is the purpose of the FINOS Common Domain Model? Answer in English, using the local FINOS README.');
 const answered=page.waitForResponse(r=>/\/api\/chats\/[^/]+$/.test(r.url())&&r.request().method()==='POST',{timeout:180000});await page.locator('textarea').first().press('Enter');let response=await answered;const stream=await response.text();fs.writeFileSync(out+'/stream.txt',stream);chatId=page.url().split('/chat/')[1]?.split('?')[0];
 const events=stream.split('\n').filter(l=>l.startsWith('data: {')).map(l=>JSON.parse(l.slice(6)));const proof=events.find(e=>e.type==='data-source-proof')?.data;
 record('enterprise-chat-current-proof',!!proof&&proof.sources.every(s=>s.source_scope==='enterprise'));
 response=await page.request.post('http://localhost:3000/api/topics',{headers,data:{chatId}});const topic=await response.json();topicId=topic.id;record('enterprise-topic-created',response.ok()&&!!topicId,{status:response.status()});
 response=await bob.request.get('http://localhost:3000/api/topics/'+topicId);record('topic-other-owner-denied',response.status()===404,{status:response.status()});
 let final;
 for(let i=0;i<120;i++){
  response=await page.request.get('http://localhost:3000/api/topics/'+topicId);final=await response.json();
  if(final.status==='ready')break;await new Promise(r=>setTimeout(r,1000));
 }
 fs.writeFileSync(out+'/topic.json',JSON.stringify(final,null,2));
 record('enterprise-topic-summary',response.ok()&&final.status==='ready'&&(final.soulContent||'').length>100&&!/^# Topic Cognition: [^\n]*$/.test(final.soulContent||''),{status:final.status,characters:(final.soulContent||'').length});
 record('enterprise-topic-english',!/[\u4e00-\u9fff]/.test([final.title,final.description,final.soulContent,...(final.tags||[])].join('\n')));
 response=await page.request.get('http://localhost:3000/api/topics/'+topicId+'/documents');record('enterprise-topic-documents-authorized',response.ok(),{status:response.status()});
})().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{
 if(alice){const headers={'x-csrf-token':(await alice.cookies()).find(c=>c.name==='csrf-token')?.value};if(topicId)await alice.request.delete('http://localhost:3000/api/topics/'+topicId,{headers}).catch(()=>{});if(chatId)await alice.request.delete('http://localhost:3000/api/chats/'+chatId,{headers}).catch(()=>{});}if(browser)await browser.close();
});
