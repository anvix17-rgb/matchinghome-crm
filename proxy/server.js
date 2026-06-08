// 알리고 고정 IP 프록시 — 고정 공인 IP가 있는 서버(예: VPS, Oracle Cloud 무료 VM)에서 실행
// 이 서버의 IP만 알리고 API 인증 IP에 등록하면 됩니다. (Vercel은 IP가 유동이라 직접 등록 불가)
// 실행: ALIGO_API_KEY=... ALIGO_USER_ID=... ALIGO_SENDER=... ALIGO_SENDERKEY=... ALIGO_TPL_CODE=... PROXY_TOKEN=... node server.js
// Node 18 이상 필요(전역 fetch 사용).
const http = require('http');
const { URL } = require('url');

const TOKEN  = process.env.PROXY_TOKEN || '';
const KEY    = process.env.ALIGO_API_KEY || '';
const UID    = process.env.ALIGO_USER_ID || '';
const SENDER = process.env.ALIGO_SENDER || '';
const SK     = process.env.ALIGO_SENDERKEY || '';
const TPL    = process.env.ALIGO_TPL_CODE || '';
const PORT   = process.env.PORT || 8080;

function readBody(req){ return new Promise(r=>{ let b=''; req.on('data',c=>b+=c); req.on('end',()=>{ try{ r(JSON.parse(b||'{}')); }catch(e){ r({}); } }); }); }
async function form(url, params){
  const f = new URLSearchParams(params);
  const r = await fetch(url, { method:'POST', headers:{ 'Content-Type':'application/x-www-form-urlencoded' }, body: f.toString() });
  return r.json().catch(()=>({}));
}
async function aligoToken(){ const j = await form('https://kakaoapi.aligo.in/akv10/token/create/30/s/', { apikey:KEY, userid:UID }); return j.token; }

const server = http.createServer(async (req, res)=>{
  res.setHeader('Content-Type','application/json; charset=utf-8');
  const u = new URL(req.url, 'http://x');
  if(u.pathname === '/health'){ res.end(JSON.stringify({ ok:true })); return; }
  if((req.headers.authorization||'') !== ('Bearer ' + TOKEN)){ res.statusCode = 401; res.end(JSON.stringify({ ok:false, error:'UNAUTHORIZED' })); return; }
  const body = await readBody(req);
  try{
    if(u.pathname === '/sms'){
      const receiver = String(body.receiver||'').replace(/\D/g,''); const msg = String(body.msg||'');
      if(!receiver || !msg){ res.end(JSON.stringify({ ok:false, error:'BAD_PARAM' })); return; }
      const p = { key:KEY, user_id:UID, sender:SENDER, receiver, msg, msg_type: Buffer.byteLength(msg,'utf8')>90?'LMS':'SMS' };
      if(body.title) p.title = String(body.title).slice(0,40);
      if(body.testmode) p.testmode_yn = 'Y';
      const j = await form('https://apis.aligo.in/send/', p);
      res.end(JSON.stringify({ ok:String(j.result_code)==='1', message:j.message||'', raw:j })); return;
    }
    if(u.pathname === '/alimtalk'){
      const token = await aligoToken(); if(!token){ res.end(JSON.stringify({ ok:false, error:'TOKEN' })); return; }
      const receiver = String(body.receiver||'').replace(/\D/g,'');
      const j = await form('https://kakaoapi.aligo.in/akv10/alimtalk/send/', {
        apikey:KEY, userid:UID, token, senderkey:SK, tpl_code:TPL, sender:SENDER||'',
        receiver_1:receiver, recvname_1:String(body.recvname||''), subject_1:String(body.subject||'안내'), message_1:String(body.message||'')
      });
      res.end(JSON.stringify({ ok:String(j.code)==='0', message:j.message||'', raw:j })); return;
    }
    if(u.pathname === '/templates'){
      const token = await aligoToken(); if(!token){ res.end(JSON.stringify({ ok:false, error:'TOKEN' })); return; }
      const j = await form('https://kakaoapi.aligo.in/akv10/template/list/', { apikey:KEY, userid:UID, token, senderkey:SK });
      const arr = j.list || j.data || [];
      const list = (Array.isArray(arr)?arr:[]).map(t=>({ code:t.templtCode||t.tpl_code||t.templateCode||'', name:t.templtName||t.tpl_name||'', content:t.templtContent||t.tpl_content||'', status:t.status||t.inspStatus||'' }));
      res.end(JSON.stringify({ ok:list.length>0, list, raw:j })); return;
    }
    res.statusCode = 404; res.end(JSON.stringify({ ok:false, error:'NOT_FOUND' }));
  }catch(e){ res.end(JSON.stringify({ ok:false, error:'EXCEPTION', message:String(e&&e.message||e) })); }
});
server.listen(PORT, ()=>console.log('aligo-proxy listening on :' + PORT));
