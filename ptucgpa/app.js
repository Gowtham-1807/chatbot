const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const KEY='ptu-campus-multidept-v1',D=PTU_DATA,G=D.grades,GP=Object.fromEntries(G.map(g=>[g[0],g[2]]));
const reduce=matchMedia('(prefers-reduced-motion:reduce)').matches;
let profile=null,state={grades:{},electives:{}},sem=1,shown=0,animId=0;
const load=()=>{try{return JSON.parse(localStorage.getItem(KEY))||{}}catch{return{}}};
const save=()=>{try{localStorage.setItem(KEY,JSON.stringify({profile,state}))}catch{}};
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const key=(n,c)=>`${profile.department}-${n}-${c}`;
const courses=n=>(D.departments[profile.department].curriculum.semesters.find(s=>s.number===n)?.courses||[]).map(c=>({code:c[0],name:c[1],credits:+c[2],cat:c[3]||'PCC',n}));
const calc=cs=>{let p=0,cr=0,g=0,t=0;for(const c of cs){if(c.cat==='HNC')continue;t++;const v=state.grades[key(c.n,c.code)];if(!v||v==='W')continue;p+=c.credits*(GP[v]??0);cr+=c.credits;g++}return{p,cr,g,t,sgpa:cr?p/cr:null}};
const stats=()=>Array.from({length:8},(_,i)=>({n:i+1,...calc(courses(i+1))}));
const tier=g=>g==='W'?'w':GP[g]>=9?'a':GP[g]>=7?'b':GP[g]>=5?'c':'d';
const level=c=>c===null?['—','Tap grades to begin']:c>=9?['Outstanding','Top of the class']:c>=8?['Excellent','Brilliant momentum']:c>=7?['Very good','Solid and steady']:c>=6?['Good','Room to climb']:['Keep going','Every credit counts'];
const fmt=n=>(+n).toFixed(1).replace(/\.0$/,'');
let tt;function toast(m){const t=$('#toast');t.textContent=m;t.classList.add('show');clearTimeout(tt);tt=setTimeout(()=>t.classList.remove('show'),2600)}
function setTheme(t,s=true){document.documentElement.dataset.theme=t;$('meta[name=theme-color]').content=t==='dark'?'#0a0b1e':'#f4f4fb';if(s)try{localStorage.setItem('ptu-theme',t)}catch{}}
let th=null;try{th=localStorage.getItem('ptu-theme')}catch{}
setTheme(th||(matchMedia('(prefers-color-scheme:light)').matches?'light':'dark'),false);
$('#themeBtn').onclick=()=>setTheme(document.documentElement.dataset.theme==='dark'?'light':'dark');
function confetti(){if(reduce)return;const c=$('#fx'),x=c.getContext('2d');if(!x)return;c.width=innerWidth;c.height=innerHeight;const cols=['#7357e8','#f0629f','#33bfd1','#f4bb5c','#5fe0a8'];const ps=Array.from({length:120},()=>({x:innerWidth/2,y:innerHeight*.55,vx:(Math.random()-.5)*18,vy:-Math.random()*16-4,r:Math.random()*7+3,c:cols[Math.random()*5|0],a:1}));(function f(){x.clearRect(0,0,c.width,c.height);let n=0;ps.forEach(p=>{p.x+=p.vx;p.y+=p.vy;p.vy+=.45;p.a-=.011;if(p.a>0){n++;x.globalAlpha=p.a;x.fillStyle=p.c;x.fillRect(p.x,p.y,p.r,p.r*.6)}});n?requestAnimationFrame(f):x.clearRect(0,0,c.width,c.height)})()}
function countTo(to){const el=$('#cgpaValue');if(to===null){el.innerHTML='—<sub>/ 10</sub>';shown=0;return}const from=shown,t0=performance.now(),id=++animId;shown=to;if(reduce){el.innerHTML=to.toFixed(2)+'<sub>/ 10</sub>';return}(function f(t){if(id!==animId)return;const k=Math.min(1,(t-t0)/800),e=1-Math.pow(1-k,3);el.innerHTML=(from+(to-from)*e).toFixed(2)+'<sub>/ 10</sub>';if(k<1)requestAnimationFrame(f)})(t0)}
function chart(st){const X=i=>30+i*340/7,Y=v=>150-v/10*130,pts=st.filter(s=>s.sgpa!==null);
 const d=pts.map((s,i)=>(i?'L':'M')+X(s.n-1).toFixed(1)+' '+Y(s.sgpa).toFixed(1)).join(' ');
 $('#chart').innerHTML=`<defs><linearGradient id="lg" gradientUnits="userSpaceOnUse" x1="0" x2="400" y1="0" y2="0"><stop offset="0" stop-color="#7357e8"/><stop offset=".6" stop-color="#f0629f"/><stop offset="1" stop-color="#33bfd1"/></linearGradient></defs>`+[0,5,10].map(v=>`<line class="gr" x1="14" x2="386" y1="${Y(v)}" y2="${Y(v)}"/><text x="6" y="${Y(v)+3}">${v}</text>`).join('')+(pts.length>1?`<path class="ln" pathLength="1" d="${d}"/>`:'')+st.map(s=>`<text x="${X(s.n-1)}" y="172">S${s.n}</text>`).join('')+pts.map(s=>`<circle class="dot" cx="${X(s.n-1)}" cy="${Y(s.sgpa)}" r="5"/><text class="v" x="${X(s.n-1)}" y="${Y(s.sgpa)-12}">${s.sgpa.toFixed(2)}</text>`).join('')}
function planner(pts,cr){const out=$('#plan'),t=parseFloat($('#target').value);if(!(t>0)){out.textContent='Enter a target to see what you need.';return}
 let total=0;for(let n=1;n<=8;n++)courses(n).forEach(c=>{if(c.cat!=='HNC')total+=c.credits});const rem=total-cr;
 if(rem<=0){out.textContent=cr?`All credits graded. Your CGPA is ${(pts/cr).toFixed(2)}.`:'No credits found.';return}
 const need=(t*total-pts)/rem;
 if(need>10)out.innerHTML=`<b>Out of reach.</b> Even straight 10s on the remaining ${fmt(rem)} credits won't reach ${t}.`;
 else if(need<=0)out.innerHTML=`<b>Locked in!</b> You're already on track for ${t}.`;
 else{const g=G.filter(x=>x[2]>=need).sort((a,b)=>a[2]-b[2])[0];out.innerHTML=`Average <b>${need.toFixed(2)}</b> grade points on the remaining ${fmt(rem)} credits${g?` (about <b>${esc(g[0])}</b> or better)`:''}.<small>Estimate: assumes every listed course counts.</small>`}}
function renderTop(){const st=stats();let pts=0,cr=0,done=0,last=null;st.forEach(s=>{if(s.sgpa!==null){pts+=s.p;cr+=s.cr;done++;last=s}});
 const cgpa=cr?pts/cr:null,[t,m]=level(cgpa);
 $('#arc').style.strokeDashoffset=339.3*(1-(cgpa||0)/10);$('#tier').textContent=t;$('#tierMsg').textContent=m;
 $('#foot').textContent=cgpa===null?'Tap grades below to see your CGPA':`${done} semester${done>1?'s':''} graded · weighted by credits`;
 countTo(cgpa);$('#mini').classList.toggle('hidden',cgpa===null);$('#miniV').textContent=cgpa===null?'':cgpa.toFixed(2);
 $('#stDone').textContent=`${done} / 8`;$('#stCr').textContent=fmt(cr);$('#stLast').textContent=last?last.sgpa.toFixed(2):'—';
 $('#tabs').innerHTML=st.map(s=>`<button class="tab ${s.n===sem?'on':''}" data-n="${s.n}" aria-pressed="${s.n===sem}"><small>SEM ${s.n}</small><b>${s.sgpa===null?'—':s.sgpa.toFixed(2)}</b></button>`).join('');
 chart(st);planner(pts,cr)}
function renderSem(fresh){const cs=courses(sem),r=calc(cs);
 $('#semTitle').textContent=`Semester ${sem}`;$('#semMeta').textContent=`${cs.length} subjects · ${fmt(cs.reduce((a,c)=>a+c.credits,0))} credits · ${r.g}/${r.t} graded`;
 $('#semSgpa').textContent=r.sgpa===null?'—':r.sgpa.toFixed(2);$('#semProg').style.width=(r.t?r.g/r.t*100:0)+'%';
 const h=$('#courses');h.classList.toggle('fresh',!!fresh);
 h.innerHTML=cs.length?cs.map((c,i)=>{const k=key(sem,c.code),cur=state.grades[k]||'';return `<article class="course card" style="animation-delay:${i*45}ms"><div><strong>${esc(c.name)}</strong><small>${esc(c.code)} · ${c.credits} credits · ${esc(c.cat)}${c.cat==='HNC'?' · extra, not in CGPA':''}</small></div><div class="chips" role="group" aria-label="Grade for ${esc(c.name)}">${G.map(g=>`<button class="chip ${cur===g[0]?'on':''}" data-t="${tier(g[0])}" data-k="${esc(k)}" data-g="${esc(g[0])}" title="${esc(g[0])} = ${g[2]} points" aria-pressed="${cur===g[0]}">${esc(g[0])}</button>`).join('')}</div></article>`}).join(''):'<p class="note">No courses found for this semester in the supplied curriculum.</p>'}
const renderAll=f=>{renderTop();renderSem(f);save()};
function go(n){if(n<1||n>8||n===sem)return;sem=n;renderTop();renderSem(true);$('.tab.on')?.scrollIntoView({inline:'center',block:'nearest',behavior:'smooth'})}
$('#tabs').onclick=e=>{const b=e.target.closest('.tab');if(b)go(+b.dataset.n)};
$('#courses').onclick=e=>{const b=e.target.closest('.chip');if(!b)return;const k=b.dataset.k,g=b.dataset.g,was=calc(courses(sem));
 if(state.grades[k]===g)delete state.grades[k];else state.grades[k]=g;
 const now=calc(courses(sem));renderAll(false);
 if(now.t&&now.g===now.t&&was.g<was.t){confetti();toast(`Semester ${sem} complete · SGPA ${now.sgpa?.toFixed(2)??'—'}`)}};
$('#clearSem').onclick=()=>{courses(sem).forEach(c=>delete state.grades[key(sem,c.code)]);renderAll(true);toast(`Semester ${sem} cleared`)};
$('#target').oninput=renderTop;
function show(){$('#welcome').classList.add('hidden');$('#app').classList.remove('hidden');$('#hi').textContent=`Welcome, ${profile.name.split(' ')[0]} ✦`;$('#meta').textContent=`${profile.register} · ${D.departments[profile.department].name}`;sem=1;shown=0;renderAll(true);scrollTo({top:0,behavior:'smooth'})}
$('#profileForm').onsubmit=e=>{e.preventDefault();const p={name:$('#studentName').value.trim(),register:$('#registerNo').value.trim(),department:$('#department').value};if(!p.name||!p.register||!p.department)return;const old=load();state=old.profile?.register===p.register&&old.profile?.department===p.department?(old.state||{grades:{},electives:{}}):{grades:{},electives:{}};profile=p;show()};
$('#editBtn').onclick=()=>{$('#studentName').value=profile.name;$('#registerNo').value=profile.register;$('#department').value=profile.department;$('#app').classList.add('hidden');$('#welcome').classList.remove('hidden');scrollTo({top:0,behavior:'smooth'})};
$('#resetBtn').onclick=()=>{if(confirm('Clear your profile and all saved grades from this browser?')){try{localStorage.removeItem(KEY)}catch{}location.reload()}};
$('#printBtn').onclick=()=>print();
$('#copyBtn').onclick=async()=>{const st=stats().filter(s=>s.sgpa!==null),cr=st.reduce((a,s)=>a+s.cr,0),c=cr?st.reduce((a,s)=>a+s.p,0)/cr:null;const t=`${profile.name} (${profile.register}) · ${profile.department}\nCGPA: ${c===null?'—':c.toFixed(2)}\n`+st.map(s=>`Sem ${s.n}: ${s.sgpa.toFixed(2)}`).join('\n');try{await navigator.clipboard.writeText(t);toast('Summary copied')}catch{toast('Copy not available here')}};
addEventListener('beforeprint',()=>{if(!profile)return;const st=stats(),done=st.filter(s=>s.sgpa!==null),cr=done.reduce((a,s)=>a+s.cr,0),c=cr?done.reduce((a,s)=>a+s.p,0)/cr:null;
 $('#print').innerHTML=`<h2>${esc(profile.name)} · ${esc(profile.register)}</h2><p>${esc(D.departments[profile.department].name)} · CGPA <b>${c===null?'—':c.toFixed(2)}</b> / 10</p>`+st.map(s=>`<h3>Semester ${s.n} · SGPA ${s.sgpa===null?'—':s.sgpa.toFixed(2)}</h3><table><tr><th>Code</th><th>Course</th><th>Credits</th><th>Grade</th></tr>${courses(s.n).map(c=>`<tr><td>${esc(c.code)}</td><td>${esc(c.name)}</td><td>${c.credits}</td><td>${esc(state.grades[key(s.n,c.code)]||'—')}</td></tr>`).join('')}</table>`).join('')});
addEventListener('keydown',e=>{if(!profile||$('#app').classList.contains('hidden')||/INPUT|SELECT|TEXTAREA/.test(e.target.tagName))return;if(e.key==='ArrowRight')go(sem+1);if(e.key==='ArrowLeft')go(sem-1)});
(function init(){const sel=$('#department');Object.entries(D.departments).forEach(([k,v])=>{const o=document.createElement('option');o.value=k;o.textContent=v.name;sel.append(o)});const s=load();if(s.profile&&D.departments[s.profile.department]){profile=s.profile;state=s.state||state;show()}})();
if('serviceWorker'in navigator&&location.protocol.startsWith('http'))addEventListener('load',()=>navigator.serviceWorker.register('sw.js').catch(()=>{}));
