// Run inside the existing Web container. Source folders only; no environment reads.
const fs=require('fs'),path=require('path'),crypto=require('crypto');const files={};
function walk(folder,prefix){for(const name of fs.readdirSync(folder)){const p=path.join(folder,name),relative=prefix+'/'+name;const stat=fs.statSync(p);if(stat.isDirectory())walk(p,relative);else if(/\.(vue|ts|css)$/.test(name)&&!name.endsWith('.d.ts'))files[relative]=crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex')}}
walk('/app/src','web/src');walk('/app/server','web/server');console.log(JSON.stringify({code_sha256:files}));
