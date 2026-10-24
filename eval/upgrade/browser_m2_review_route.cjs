const fs=require('fs');
const {chromium}=require('C:/Users/Fiona/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out='outputs/upgrade/m2-browser-review-route-v2';fs.mkdirSync(out,{recursive:true});
const checks=[];let browser,alice,kb;
function mark(name,passed,details={}){checks.push({name,passed,details});fs.writeFileSync(out+'/observations.json',JSON.stringify({checks},null,2));if(!passed)throw Error(name+JSON.stringify(details));console.log(name,'pass');}
(async()=>{
 browser=await chromium.launch({channel:'msedge',headless:true});alice=await browser.newContext({viewport:{width:1440,height:1000}});const page=await alice.newPage();const bob=await browser.newContext();
 await page.goto('http://localhost:3000/knowledge-base');await page.getByRole('link',{name:'版本与解析',exact:true}).first().waitFor();mark('enterprise-catalog-review-entry',true);await page.goto('http://localhost:3000/personal-library');const other=await bob.newPage();await other.goto('http://localhost:3000/personal-library');
 await page.getByPlaceholder('例如：金融研究资料').fill('M2 browser '+Date.now());
 let response=page.waitForResponse(r=>r.url().endsWith('/api/knowledge/libraries')&&r.request().method()==='POST');await page.getByRole('button',{name:'新建知识库'}).click();let r=await response;kb=(await r.json()).knowledge_base_id;mark('ui-create',r.status()===201&&!!kb);
 response=page.waitForResponse(r=>r.url().endsWith(`/libraries/${kb}/documents`)&&r.request().method()==='POST');
 await page.getByLabel('上传文件',{exact:true}).setInputFiles('datasets/m2_acceptance/browser/review.xlsx');r=await response;const doc=await r.json();mark('ui-upload',r.status()===202);
 await page.getByText('解析需要复核，候选尚未发布，旧版本继续可用。',{exact:true}).waitFor({timeout:180000});mark('ui-review-hold',true);
 await page.goto('http://localhost:3000/parse-review?document='+doc.document_id);await page.getByRole('heading',{name:'版本与解析复核'}).waitFor();mark('dedicated-review-route',true);const panel=page.getByRole('region',{name:'解析质量与原文定位'});
 await panel.getByText('复核此候选版本',{exact:true}).waitFor();mark('ui-original-formula-unconfirmed',await panel.getByText('未确认',{exact:true}).count()>0);
 const inputs=panel.locator('input[aria-label^="修订"]');const count=await inputs.count();await inputs.nth(count-1).fill('1200');await inputs.nth(count-1).blur();
 await panel.locator('form select').selectOption('accepted');await panel.getByLabel('复核原因',{exact:true}).fill('Checked original cash and total cells; total is 1200 USD million.');
 response=page.waitForResponse(r=>r.url().endsWith('/review')&&r.request().method()==='POST');await panel.getByRole('button',{name:'确认复核并构建索引'}).click();r=await response;const reviewed=await r.json();mark('ui-review-queued',r.status()===200&&reviewed.status==='queued');
 await panel.getByText('复核已记录，正在构建候选索引。发布前继续使用旧版本。',{exact:true}).waitFor();
 await panel.getByText('复核记录',{exact:true}).click();mark('ui-audit',await panel.getByText(/Checked original cash/).isVisible());
 await page.screenshot({path:out+'/desktop.png',fullPage:true});await page.setViewportSize({width:390,height:844});await page.screenshot({path:out+'/mobile.png',fullPage:true});mark('mobile-no-overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 r=await other.request.get(`http://localhost:3000/api/knowledge/documents/${doc.document_id}/versions/${doc.document_version_id}/parse`);mark('other-owner-denied',r.status()===404);
 for(let i=0;i<120;i++){r=await page.request.get(`http://localhost:3000/api/jobs/${reviewed.job_id}`);const job=await r.json();if(job.status==='succeeded'){mark('reviewed-published',job.result?.status==='active');break;}if(['failed','cancelled'].includes(job.status))throw Error('Publish failed');if(i===119)throw Error('Publish timeout');await new Promise(r=>setTimeout(r,1500));}
 await page.goto('http://localhost:3000/personal-library');await page.getByText('当前版本 1',{exact:true}).waitFor();mark('ui-published-version',true);
})().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{if(kb&&alice){const token=(await alice.cookies()).find(c=>c.name==='csrf-token')?.value;const r=await alice.request.delete('http://localhost:3000/api/knowledge/libraries/'+kb,{headers:{'x-csrf-token':token}}).catch(()=>null);if(r)mark('fixture-cleanup',r.status()===202);}if(browser)await browser.close();});
