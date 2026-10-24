const fs=require('fs');
const {chromium}=require('C:/Users/Fiona/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const dir='datasets/m5_acceptance/browser';fs.mkdirSync(dir,{recursive:true});fs.mkdirSync('.tmp',{recursive:true});
const statePath=dir+'/state.json',cookies='.tmp/m5-browser-session.json';
const state=fs.existsSync(statePath)?JSON.parse(fs.readFileSync(statePath)): {checks:[]};
function save(){fs.writeFileSync(statePath,JSON.stringify(state,null,2));}
function mark(name,ok){state.checks.push({name,passed:!!ok});save();if(!ok)throw Error(name);console.log(name,'pass');}
let browser,context,page;
const root='http://localhost:3000';
async function request(path,method='GET',data){const token=(await context.cookies()).find(c=>c.name==='csrf-token')?.value;const r=await context.request.fetch(root+path,{method,headers:{'x-csrf-token':token||''},...(data?{data}:{}),timeout:180000});return r;}
async function json(path,method='GET',body){const r=await request(path,method,body);if(!r.ok())throw Error(path+' '+r.status()+' '+(await r.text()).slice(0,150));return r.json();}
async function waitJob(id){for(let i=0;i<180;i++){const j=await json('/api/jobs/'+id);if(j.status==='succeeded')return j;if(['failed','cancelled'].includes(j.status))throw Error(j.error_code||j.status);await new Promise(r=>setTimeout(r,1000));}throw Error('job timeout');}
async function prepare(){
 await page.goto(root+'/wiki');await page.getByRole('heading',{name:'Wiki 导航',exact:true}).waitFor();
 if(!state.kb){state.kb=(await json('/api/knowledge/libraries','POST',{name:'M5 browser financial fixture',source_scope:'personal',idempotency_key:'m5-browser-'+Date.now()})).knowledge_base_id;save();}
 if(!state.document){const token=(await context.cookies()).find(c=>c.name==='csrf-token').value;const r=await context.request.post(root+`/api/knowledge/libraries/${state.kb}/documents`,{headers:{'x-csrf-token':token},multipart:{idempotency_key:'m5-browser-upload',file:{name:'meridian-browser.md',mimeType:'text/markdown',buffer:Buffer.from('# Meridian Bank\n\nMeridian Bank is a fictional testing institution. In 2025, Meridian Bank reported revenue of USD 125 million and net income of USD 30 million.\n\nLiquidity coverage ratio (LCR) measures liquid assets against net cash outflows over a 30-day stress period.\n')}}});if(!r.ok())throw Error('upload '+r.status());state.document=await r.json();save();}
 await waitJob(state.document.job_id);
 if(!state.chat){state.chat=await json('/api/chats','POST',{input:'What revenue and net income did Meridian Bank report in 2025? Answer in English.'});save();}
 let chat=await json('/api/chats/'+state.chat.id);
 if(!chat.messages.some(m=>m.role==='assistant')){const user=chat.messages.find(m=>m.role==='user');const r=await request('/api/chats/'+chat.id,'POST',{messages:[user],source_selection:{mode:'personal_only',personal_knowledge_base_ids:[state.kb]}});mark('private-chat-stream-http-success',r.ok());state.stream=await r.text();save();}
 for(let i=0;i<30;i++){chat=await json('/api/chats/'+state.chat.id);if(chat.messages.some(m=>m.role==='assistant'))break;await new Promise(r=>setTimeout(r,200));}
 state.assistant=chat.messages.find(m=>m.role==='assistant');save();mark('persisted-private-proof',state.assistant?.parts.some(p=>p.type==='data-source-proof'&&p.data.sources.some(s=>s.source_scope==='personal')));
 if(!state.branch){state.branch=await json('/api/chats/'+chat.id+'/branch','POST',{parentMessageId:state.assistant.id,initialQuery:'Private owner follow-up'});save();}
 mark('private-branch-has-no-topic',state.branch.topicId===null&&state.branch.branchChat.visibility==='private');
 mark('private-share-refused',(await request('/api/chats/visibility/'+chat.id,'PATCH',{visibility:'public'})).status()===403);
 mark('private-topic-refused',(await request('/api/chats/topic/'+chat.id,'PATCH',{topicId:'m5-nonexistent-topic'})).status()===403);
 await json('/api/messages/'+state.assistant.id+'/feedback','POST',{isFavorite:true});
 const favorites=await json('/api/chats/favorites');mark('private-favorite-readable',JSON.stringify(favorites).includes(state.assistant.id));
 await page.reload();await page.getByLabel('知识库',{exact:true}).selectOption(state.kb);
 if(!state.build){await page.getByText('构建与审核',{exact:true}).click();await page.getByLabel('同意此次远程处理').check();const pending=page.waitForResponse(r=>r.url().endsWith('/api/wiki/builds')&&r.request().method()==='POST');await page.getByRole('button',{name:'构建 Wiki',exact:true}).click();state.build=await (await pending).json();save();}
 await waitJob(state.build.job_id);state.draft=await json('/api/wiki/builds/'+state.build.build_id);save();
 mark('browser-real-wiki-draft-ready',state.draft.status==='reviewing'&&state.draft.result.pages.length>0);
 await context.storageState({path:cookies});
}
async function finish(){
 const review=JSON.parse(fs.readFileSync(dir+'/semantic_review.json'));if(!review.passed||review.build_id!==state.build.build_id||review.input_hash!==state.draft.input_hash)throw Error('review missing');
 await page.goto(root+'/wiki');await page.getByLabel('知识库',{exact:true}).selectOption(state.kb);
 const currentBuild=await json('/api/wiki/builds/'+state.build.build_id);
 if(currentBuild.status!=='published'){
 // Reopen the existing immutable draft through the idempotent build API without a new provider call.
 await page.getByText('构建与审核',{exact:true}).click();await page.getByLabel('同意此次远程处理').check();
 const pending=page.waitForResponse(r=>r.url().endsWith('/api/wiki/builds')&&r.request().method()==='POST');await page.getByRole('button',{name:'构建 Wiki',exact:true}).click();const reused=await(await pending).json();mark('browser-reuses-existing-draft',reused.build_id===state.build.build_id);
 await page.getByRole('button',{name:'刷新构建状态',exact:true}).click();await page.getByLabel('审核理由（至少 12 字）').fill(review.rationale);
 await page.getByRole('button',{name:'原文核验通过',exact:true}).click();await page.getByRole('button',{name:'发布此版本',exact:true}).click();await page.getByRole('status').getByText('已发布。',{exact:true}).waitFor();
 }
 await page.getByLabel('概念或别名').fill('LCR');await page.getByRole('button',{name:'查找',exact:true}).click();await page.getByRole('heading',{name:'Liquidity coverage ratio',exact:true}).first().waitFor();
 await page.getByRole('link',{name:/查看原文/}).first().waitFor();mark('wiki-browser-alias-to-original-link',await page.getByRole('link',{name:/查看原文/}).count()>0);
 await page.screenshot({path:dir+'/wiki-desktop.png',fullPage:true});await page.setViewportSize({width:390,height:844});await page.screenshot({path:dir+'/wiki-mobile.png',fullPage:true});mark('wiki-mobile-no-overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.setViewportSize({width:1440,height:1000});await page.goto(root+'/memory');await page.getByLabel('希望记住的内容').fill('M5 browser: prefer English answers with original citations.');await page.getByRole('button',{name:'提交待确认记忆',exact:true}).click();await page.getByRole('button',{name:'确认记忆',exact:true}).last().click();await page.getByText(/^已确认 · 到期/).last().waitFor();mark('browser-memory-explicit-confirmation',(await json('/api/memory/items')).items.some(i=>i.status==='confirmed'&&i.content.includes('M5 browser:')));
 await page.screenshot({path:dir+'/memory-desktop.png',fullPage:true});await page.setViewportSize({width:390,height:844});await page.screenshot({path:dir+'/memory-mobile.png',fullPage:true});mark('memory-mobile-no-overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.getByRole('button',{name:'撤销',exact:true}).last().click();await page.getByText('M5 browser: prefer English answers with original citations.',{exact:true}).waitFor({state:'hidden'});mark('browser-memory-revoke',!(await json('/api/memory/items')).items.some(i=>i.content.includes('M5 browser:')));
 const doc=await json('/api/knowledge/documents/'+state.document.document_id);const proof=state.assistant.parts.find(p=>p.type==='data-source-proof').data;
 const fact=await json('/api/memory/items','POST',{session_id:state.chat.id,category:'source_fact',trace_id:proof.artifact_id});await json('/api/memory/items/'+fact.item_id+'/decision','POST',{decision:'confirm',expected_revision:fact.revision});
 mark('source-delete-accepted',(await request('/api/knowledge/documents/'+state.document.document_id,'DELETE')).status()===202);
 mark('deleted-source-history-denied',[403,404,409].includes((await request('/api/chats/'+state.chat.id)).status()));
 mark('deleted-source-branch-history-denied',[403,404,409].includes((await request('/api/chats/'+state.branch.branchChat.id)).status()));
 mark('deleted-source-favorites-hidden',!JSON.stringify(await json('/api/chats/favorites')).includes(state.assistant.id));
 mark('deleted-source-memory-hidden',!(await json('/api/memory/items')).items.some(i=>i.item_id===fact.item_id));
 const wiki=await json('/api/wiki/online/search','POST',{query:'LCR',source_selection:{mode:'personal_only',personal_knowledge_base_ids:[state.kb]}});mark('deleted-source-wiki-hidden',wiki.items.length===0);
 await context.storageState({path:cookies});
 state.error=null;state.finish_passed=true;save();
}
async function inspect(){await page.goto(root+'/wiki');await page.getByRole('heading',{name:'Wiki 导航',exact:true}).waitFor();console.log((await page.locator('main').last().innerText()).slice(0,2000));console.log(await page.locator('label').allTextContents());console.log('selects',await page.locator('select').count());}
async function postdelete(){const response=await request('/api/wiki/online/search','POST',{query:'LCR',source_selection:{mode:'personal_only',personal_knowledge_base_ids:[state.kb]}});const body=await response.json();mark('deleted-source-wiki-hidden',response.status()===409&&body.code==='no_authorized_sources'||response.ok()&&body.items?.length===0);state.error=null;state.finish_passed=true;save();}
async function cleanup(){const r=await request('/api/knowledge/libraries/'+state.kb,'DELETE');mark('browser-isolated-library-cleaned',r.status()===202);for(const id of [state.branch.branchChat.id,state.chat.id])mark('browser-isolated-chat-cleaned-'+id,(await request('/api/chats/'+id,'DELETE')).ok());state.cleanup_passed=true;save();}
(async()=>{browser=await chromium.launch({channel:'msedge',headless:true});context=await browser.newContext({viewport:{width:1440,height:1000},...(fs.existsSync(cookies)?{storageState:cookies}:{})});page=await context.newPage();await (process.argv[2]==='cleanup'?cleanup():process.argv[2]==='postdelete'?postdelete():process.argv[2]==='inspect'?inspect():process.argv[2]==='finish'?finish():prepare());})().catch(e=>{state.error=String(e);save();console.error(e);process.exitCode=1}).finally(async()=>{if(context)await context.storageState({path:cookies});if(browser)await browser.close();});
