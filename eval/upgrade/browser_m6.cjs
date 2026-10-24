const fs=require('fs');const {chromium}=require('C:/Users/Fiona/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const dir='datasets/m6_acceptance/browser';const checks=[];let browser;
function mark(name,passed){checks.push({name,passed});if(!passed)throw Error(name)}
(async()=>{browser=await chromium.launch({channel:'msedge',headless:true});const context=await browser.newContext({viewport:{width:1440,height:1000},storageState:'.tmp/m5-browser-session.json'});const page=await context.newPage();
for(const route of ['wiki','memory']){await page.goto('http://localhost:3000/'+route);await page.getByRole('heading',{name:route==='wiki'?'Wiki 导航':'我的记忆',exact:true}).waitFor();mark(route+'-final-route-ready',true);
if(route==='wiki'){await page.getByLabel('概念或别名').fill('LCR');await page.getByRole('button',{name:'查找',exact:true}).click();await page.getByText('暂无可用 Wiki，请使用原文问答。',{exact:true}).waitFor();mark('business-corpus-no-unpublished-wiki',true)}
else{await page.getByText('暂无有效记忆。添加偏好或目标后，在这里确认。',{exact:true}).waitFor();mark('cleaned-memory-not-served',true)}
await page.screenshot({path:dir+'/'+route+'-final-desktop.png',fullPage:true});await page.setViewportSize({width:390,height:844});await page.screenshot({path:dir+'/'+route+'-final-mobile.png',fullPage:true});mark(route+'-final-mobile-no-overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await page.setViewportSize({width:1440,height:1000});await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
}
fs.writeFileSync(dir+'/final-smoke.json',JSON.stringify({checks,passed:checks.every(c=>c.passed)},null,2));console.log(JSON.stringify({passed:true,checks:checks.length}));})().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{if(browser)await browser.close()});

