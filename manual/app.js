{
const $=i=>document.getElementById(i),esc=s=>String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt()+';'),pad=(n,l=2)=>String(n).padStart(l,'0'),range=(a,b,s=1)=>{const o=[];for(let i=a;i<=b;i+=s)o.push(String(i));return o};
const nn=n=>['C','C#','D','D#','E','F','F#','G','G#','A','A#','B'][n%12]+(Math.floor(n/12)-2);
const BANKS=['USER','PRESET1','PRESET2','PRESET3','GenMIDI'];
/* ---------- parameter definitions ---------- */
const opts=r=>r==='notes'?range(0,127):r==='<99..99>'?range(-99,99):r.split(',').flatMap(t=>{const m=t.match(/^(-?\d+)\.\.(-?\d+)(?:\/(\d+))?$/);return m?range(+m[1],+m[2],+(m[3]||1)):[t]});
const DEF={};for(const k in FN){DEF[k]={};for(const f in FN[k])DEF[k][f]={name:FN[k][f][0],p:FN[k][f][1].map(s=>{const[n,r,d,h]=s.split('|');return{n,r,d,h,o:opts(r)}})}}
const show=(d,v)=>d.r==='notes'?pad(v,3)+' '+nn(+v):v;
const fxLimit=()=>{const c=DEF.fx[40].p[0].o.indexOf(val('fx','40',0));return S.fn==='50'&&c<3||S.fn==='70'&&c!==2&&c!==4||S.fn==='110'&&c!==4};
/* ---------- state ---------- */
let S,P,M,U,UM,G;
const fresh=()=>{S={mode:'prog',view:'play',kind:'prog',bank:1,num:0,ch:1,mb:1,mn:0,mc:0,fn:'40',pg:0,snd:1,send:1,cmp:0,hold:0,sp:0,sn:0,msg:''};P={};M={};U={};UM={};G={}};
const newMix=()=>({name:'PracticeMx',dirty:0,c:Array.from({length:16},(_,i)=>({b:1,n:i?i*10%120:0,p:{}}))});
const mix=()=>{const k=S.mb+':'+S.mn;return M[k]||=S.mb===0&&UM[S.mn]?structuredClone(UM[S.mn]):newMix()};
const mch=()=>mix().c[Math.max(1,S.mc)-1];
const cp=()=>S.mode==='prog'?[S.bank,S.num]:[mch().b,mch().n];
const src=(b,n)=>b===0&&U[n]?U[n]:{b,n};
const nm=(b,n)=>{const s=src(b,n);return NAMES[BANKS[s.b]][s.n]};
const GMT=[0,1,2,3,4,5,5,6,7,7,10,8,9,3,1,11],tg=(b,n)=>{const s=src(b,n);return s.b===4?GMT[s.n>>3]:Math.floor(s.n/10)};
const pp=(b,n)=>P[b+':'+n]||={e:{},s:{}};
const pdef=(d,b,n,s)=>{if(d[0]!=='@')return d;const t=TONE[tg(b,n)];return{EN:s===1?'On':'Off',SG:SG[tg(b,n)],F:t[1],A:t[2],D:t[3],S:t[4],R:t[5],SD:t[6]}[d.slice(1)]+''};
const pval=(kind,f,i,b,n,s=1,cmp)=>{const k=[kind,kind==='prog'?s:0,f,i].join('|'),q=pp(b,n);return(cmp?undefined:q.e[k])??q.s[k]??pdef(DEF[kind][f].p[i].d,b,n,s)};
const mval=(c,f,i)=>mix().c[c].p[f+'|'+i]??(DEF.mix[f].p[i].d==='@CH'?(c?'Off':'On'):DEF.mix[f].p[i].d);
const gval=i=>G[i]??DEF.glob.G.p[i].d;
function val(kind,f,i){return kind==='glob'?gval(i):kind==='mix'?mval(S.mc-1,f,i):pval(kind,f,i,...cp(),S.snd,S.cmp)}
function setv(kind,f,i,v){if(kind==='glob')G[i]=v;else if(kind==='mix'){mch().p[f+'|'+i]=v;mix().dirty=1}else{const e=pp(...cp()).e;if(kind==='fx'&&f==='40')for(const k in e)if(k.startsWith('fx'))delete e[k];e[[kind,kind==='prog'?S.snd:0,f,i].join('|')]=v}}
const dirty=()=>S.mode==='prog'?Object.keys(pp(S.bank,S.num).e).length:mix().dirty;
const cur=()=>{const kind=S.view==='glob'?'glob':S.kind,f=S.view==='glob'?'G':S.fn;return{kind,f,d:DEF[kind][f].p[S.pg],fn:DEF[kind][f]}};
const chg=(b,n)=>{if(S.mode==='prog'){if(b!==S.bank||n!==S.num)pp(S.bank,S.num).e={};S.bank=b;S.num=n}else if(S.mc){const c=mch();if(b!==c.b||n!==c.n)pp(c.b,c.n).e={};c.b=b;c.n=n;mix().dirty=1}else{delete M[S.mb+':'+S.mn];S.mb=b;S.mn=n}};
const at=()=>S.mode==='prog'?[S.bank,S.num,127]:S.mc?[mch().b,mch().n,127]:[S.mb,S.mn,99];
/* ---------- buttons ---------- */
function press(id){
 S.msg='';if(id[0]==='k'){key(+id.slice(1));return}
 const digit=/^d\d$/.test(id)?+id[1]:-1,grp=/^g\d+$/.test(id)?+id.slice(1):-1;
 if(S.view==='store'&&!/^(d|g|UP|DN|PAGE|BANK|STORE)/.test(id)){S.view=S.back;S.msg='Store cancelled'}
 else if(id==='PROGRAM'||id==='MIX'){S.mode=id==='MIX'?'mix':'prog';S.view='play';S.mc=0;S.cmp=0;S.hold=0;S.snd=1}
 else if(id==='EDIT'){const ks=S.mode==='prog'?['prog','fx']:['mix','prog','fx'];S.kind=S.view==='edit'?ks[(ks.indexOf(S.kind)+1)%ks.length]:ks[0];S.view='edit';S.cmp=0;S.hold=0;if(S.mode==='mix'&&!S.mc)S.mc=1;S.fn=S.kind==='mix'?'60':'40';S.pg=0}
 else if(id==='COMPARE'){if(S.view!=='edit')S.msg='Compare works in Edit';else if(S.kind==='mix')S.msg='Try it in Program Edit';else S.cmp^=1}
 else if(id==='STORE'){if(S.view!=='store'){S.back=S.view;S.what=S.mode==='mix'&&(S.view!=='edit'||S.kind==='mix')?'mix':'prog';S.view='store';S.sp=0;S.sn=S.what==='mix'?S.mn:cp()[1];S.cmp=0}
  else if(S.sp)S.msg='Not simulated here';
  else if(S.what==='mix'){const m=structuredClone(mix());m.dirty=0;UM[S.sn]=m;delete M['0:'+S.sn];delete M[S.mb+':'+S.mn];S.mb=0;S.mn=S.sn;S.mc=0;S.view='play';S.msg='Mix stored'}
  else{const[b,n]=cp(),q=pp(b,n),s=src(b,n);const sv={...q.s,...q.e};q.e={};U[S.sn]={b:s.b,n:s.n};P['0:'+S.sn]={e:{},s:sv};if(S.mode==='prog'){S.bank=0;S.num=S.sn;S.view='play'}else S.view=S.back;S.msg='Program stored'}}
 else if(id==='BANKR'||id==='BANKL'){if(S.view==='edit'&&id==='BANKR'){S.view='glob';S.pg=0}else if(S.view==='play'){const[b,n]=at();chg((b+(id==='BANKR'?1:4))%5,n)}else if(S.view==='store')S.msg='No RAM card: User only'}
 else if(id==='PAGER'||id==='PAGEL'){const d=id==='PAGER'?1:-1,cl=(v,a,b)=>Math.min(b,Math.max(a,v));if(S.view==='play'){if(S.mode==='mix')S.mc=cl(S.mc+d,1,16);else S.ch=cl(S.ch+d,1,16)}else if(S.view==='store')S.sp=cl(S.sp+d,0,6);else S.pg=cl(S.pg+d,0,cur().fn.p.length-1)}
 else if(id==='BOTHP'){if(S.view==='play'){S.mode==='mix'?S.mc=1:S.ch=1}}
 else if(id==='UP'||id==='DN'||id==='BOTHV'){
  if(S.view==='play'){if(id!=='BOTHV'){const[b,n,m]=at();chg(b,Math.min(m,Math.max(0,n+(id==='UP'?1:-1))))}}
  else if(S.view==='store')S.sn=Math.min(S.what==='mix'?99:127,Math.max(0,S.sn+(id==='UP'?1:-1)));
  else if(!S.cmp){const c=cur(),o=c.d.o;let v;if(id==='BOTHV'){v=c.d.d==='@CH'?(S.mc>1?'Off':'On'):c.d.d[0]==='@'?pdef(c.d.d,...cp(),S.snd):c.d.d}else v=o[Math.min(o.length-1,Math.max(0,o.indexOf(val(c.kind,c.f,S.pg))+(id==='UP'?1:-1)))];setv(c.kind,c.f,S.pg,v);if(c.kind==='glob'&&S.pg===6&&v==='On'){S.mode='mix';S.mb=4;S.mn=0;S.mc=0}}else S.msg='Press COMPARE to edit'}
 else if(digit>=0||grp>=0){
  if(S.view==='play'||S.view==='store'){const st=S.view==='store',[b,n,m]=st?[0,S.sn,S.what==='mix'?99:127]:at(),t=digit>=0?Math.floor(n/10)*10+digit:grp+(grp===120?Math.min(7,n%10):n%10);if(t<=m)st?S.sn=t:chg(b,t)}
  else if(S.view==='edit'){
   if(S.kind==='mix'){if(digit>=0)S.mc=digit+1;else if(grp<=50)S.mc=11+grp/10;else{if(grp===110&&S.fn==='110')S.hold^=1;else{S.hold=0;S.pg=0}S.fn=''+grp}}
   else if(grp>=0&&grp<=30)S.kind==='prog'?S.snd=grp/10+1:S.send=grp/10+1;
   else{const f=digit>=0?'d'+digit:''+grp;if(DEF[S.kind][f]){S.fn=f;S.pg=0}}}}
 after();
}
/* ---------- display ---------- */
function lcd(){
 let L;const st=S.msg;
 if(S.view==='store')L=S.sp?['STORE  PAGE '+(S.sp+1),['','COPY SOUND 1','SEND ALL DATA TO MIDI','SEND ONE PROGRAM','SEND ONE MIX','SAVE TO CARD','LOAD FROM CARD'][S.sp],'Press STORE to run',st]:[S.what==='mix'?'SaveMix?':'SavePrg?','(STORE) to USER '+pad(S.sn,3),'over: '+(S.what==='mix'?(UM[S.sn]?.name||'(practice slot)'):nm(0,S.sn)),st];
 else if(S.view==='play'){if(S.mode==='prog')L=[`PROG  ${BANKS[S.bank]}  ${pad(S.num)}${dirty()?'*':''}`,`${nm(S.bank,S.num)}`,`Ch${pad(S.ch)}`,st];
  else{const m=mix(),on=m.c.map((c,i)=>mval(i,'60',0)==='On'?i+1:0).filter(Boolean);L=S.mc?[`MIX  ${BANKS[S.mb]}  ${pad(S.mn)}${m.dirty?'*':''}`,`CH${pad(S.mc)}: ${BANKS[mch().b]} ${pad(mch().n)}`,nm(mch().b,mch().n),st||(mval(S.mc-1,'60',0)==='On'?'':'(channel is off)')]:[`MIX  ${BANKS[S.mb]}  ${pad(S.mn)}${m.dirty?'*':''}`,m.name,'Channels on: '+on.join(' '),st]}}
 else{const c=cur(),v=val(c.kind,c.f,S.pg);L=[S.view==='glob'?'EDITING: GLOBAL':(S.cmp?'Cm:':'ED:')+(S.kind==='mix'?'MIX  CHAN '+pad(S.mc):(S.kind==='prog'?'PROG  SOUND '+S.snd:'EFFECT  SEND '+S.send)),`${c.fn.name.toUpperCase()}  page ${S.pg+1} of ${c.fn.p.length}`,c.d.n,st||(S.kind==='fx'&&S.view==='edit'&&fxLimit()?'Not in this configuration':'= '+show(c.d,v))+(S.hold?'   [110] held: tap a key':'')]}
 $('lcd').innerHTML=L.map(x=>`<div>${esc(x)}</div>`).join('');
}
const LBL={prog:{g0:'Sound 1',g10:'Sound 2',g20:'Sound 3',g30:'Sound 4',g40:'Voice',g50:'Level',g60:'Pitch',g70:'Filter',g80:'Amp/Rng',g90:'P Env',g100:'F Env',g110:'A Env',g120:'Name',d0:'Mod 1',d1:'Mod 2',d2:'Mod 3',d3:'Mod 4',d4:'Mod 5',d5:'Mod 6',d6:'P LFO',d7:'F LFO',d8:'A LFO',d9:'Track'},
 mix:{...Object.fromEntries(range(0,9).map(i=>['d'+i,'Ch '+(+i+1)])),...Object.fromEntries(range(0,5).map(i=>['g'+i*10,'Ch '+(+i+11)])),g60:'Level',g70:'Pitch',g80:'Effect',g90:'Key/MIDI',g100:'Ctrls',g110:'Range',g120:'Name'},
 fx:{g0:'Send 1',g10:'Send 2',g20:'Send 3',g30:'Send 4',g40:'Config',g50:'EQ',g60:'Mod',g70:'Lezlie',g80:'Pitch',g90:'Delay',g100:'Reverb',g110:'Ovrdrive',g120:'Mix'}};
const bt=(id,t,s='')=>`<button data-b="${id}">${t}<small>${s}</small></button>`;
$('fnb').innerHTML=bt('PROGRAM','PROGRAM')+bt('MIX','MIX')+bt('EDIT','EDIT SELECT')+bt('STORE','STORE')+bt('BANKL','◂ BANK')+bt('BANKR','BANK ▸','Global')+bt('PAGEL','◂ PAGE')+bt('PAGER','PAGE ▸')+bt('UP','▴ VALUE')+bt('DN','VALUE ▾')+bt('BOTHV','Both','VALUEs')+bt('COMPARE','COMPARE');
$('dir').innerHTML=`<div class="r">${range(0,12).map(i=>bt('g'+i*10,i==='0'?'00':i*10,' ')).join('')}</div><div class="r">${range(0,9).map(i=>bt('d'+i,i,' ')).join('')}</div>`;
$('sl').innerHTML=['Vol','A','B','C','D'].map(l=>`<label><input type="range" id="s${l}" min="0" max="100" value="${l==='Vol'?80:50}" aria-label="${l==='D'?'Slider D, edit value':l==='Vol'?'Volume':'Slider '+l}">${l}</label>`).join('');
$('sD').addEventListener('input',e=>{if(S.view==='edit'||S.view==='glob'){const c=cur();if(!S.cmp){setv(c.kind,c.f,S.pg,c.d.o[Math.round(e.target.value/100*(c.d.o.length-1))]);after(1)}}});
document.querySelector('.face').addEventListener('click',e=>{const b=e.target.closest('[data-b]');if(b)press(b.dataset.b)});
/* ---------- keys ---------- */
const LO=28,HI=103,blk=n=>[1,3,6,8,10].includes(n%12),whites=[];for(let n=LO;n<=HI;n++)if(!blk(n))whites.push(n);
const W=100/whites.length,xl=n=>blk(n)?(whites.indexOf(n-1)+1)*W-W*.3:whites.indexOf(n)*W,xr=n=>xl(n)+(blk(n)?W*.6:W);
let kh='';for(let n=LO;n<=HI;n++)kh+=`<button class="${blk(n)?'b':'w'}" data-n="${n}" tabindex="-1" aria-label="${nn(n)}" style="left:${xl(n)}%;width:${blk(n)?W*.6:W}%">${n%12?'':nn(n)}</button>`;$('kb').innerHTML=kh;
const ZC=['#c9e265','#9cc0ff','#ffb46b','#f3a6c8','#fff'];
function zones(){const z=S.mode==='mix'?mix().c.map((c,i)=>({c,i})).filter(({i})=>mval(i,'60',0)==='On'):[];
 $('zones').innerHTML=z.map(({c,i},j)=>{const a=Math.max(LO,+mval(i,'110',0)),b=Math.min(HI,+mval(i,'110',1));return b<a?'':`<i style="margin-left:${xl(a)}%;width:${xr(b)-xl(a)}%;background:${ZC[j%5]}">Ch ${i+1} ${esc(nm(c.b,c.n))}</i>`}).join('')}
let ac,out,rev,rg,irk='';const live={};
function audio(){if(!ac){ac=new(window.AudioContext||webkitAudioContext)();out=ac.createGain();const cmp=ac.createDynamicsCompressor();out.connect(cmp).connect(ac.destination);rev=ac.createConvolver();rg=ac.createGain();rev.connect(rg).connect(out)}if(ac.state==='suspended')ac.resume();out.gain.value=$('sVol').value/100*.5}
function room(b,n){const dec=+pval('fx','100',9,b,n,1,S.cmp),k=''+dec;rg.gain.value=pval('fx','120',2,b,n,1,S.cmp)/99*1.4;if(k===irk)return;irk=k;const len=ac.sampleRate*(.3+dec/99*5)|0,bf=ac.createBuffer(2,len,ac.sampleRate);for(let c=0;c<2;c++){const d=bf.getChannelData(c);for(let i=0;i<len;i++)d[i]=(Math.random()*2-1)*Math.pow(1-i/len,3)*.25}rev.buffer=bf}
const T=v=>.004+Math.pow(v/99,2)*5;
function voices(n){const v=[],mp=+gval(0)+ +gval(4);if(gval(5).startsWith('Out'))return v;
 if(S.mode==='prog')v.push([S.bank,S.num,n+mp,1]);else mix().c.forEach((c,i)=>{if(gval(5)==='Ch Solo'&&i!==Math.max(1,S.mc)-1)return;if(mval(i,'60',0)==='On'&&mval(i,'90',2)==='On'&&n>=+mval(i,'110',0)&&n<=+mval(i,'110',1))v.push([c.b,c.n,n+mp+12*mval(i,'70',0)+ +mval(i,'70',1),mval(i,'60',1)/99])});return v}
function on(n){off(n);audio();const t=ac.currentTime,L=live[n]=[];const vs=voices(n);if(vs[0])room(vs[0][0],vs[0][1]);
 for(const[b,p,m,lv]of vs)for(let s=1;s<=4;s++){const g=(f,i)=>pval('prog',f,i,b,p,s,S.cmp);if(g('40',0)!=='On')continue;const w=TONE[tg(b,p)][0],a=ac.createGain(),f=ac.createBiquadFilter();let o;
  if(w==='noise'){o=ac.createBufferSource();const bf=ac.createBuffer(1,ac.sampleRate,ac.sampleRate),d=bf.getChannelData(0);for(let i=0;i<d.length;i++)d[i]=Math.random()*2-1;o.buffer=bf;o.loop=true;f.type='lowpass'}else{o=ac.createOscillator();o.type=w;o.frequency.value=440*2**((m+ +g('60',0)-69)/12);o.detune.value=+g('60',1)}
  f.frequency.value=Math.min(18000,60*2**(g('70',0)/99*8.2));const pk=lv*g('50',0)/99*(w==='triangle'||w==='sine'?.5:.2),A=T(g('110',0)),D=T(g('110',1)),Su=g('110',2)/99*pk,sd=+g('110',5);
  a.gain.setValueAtTime(0,t);a.gain.linearRampToValueAtTime(pk,t+A);a.gain.setTargetAtTime(Su,t+A,D/3);if(sd<99)a.gain.setTargetAtTime(0,t+A+D,T(sd));
  o.connect(f).connect(a).connect(out);const e=ac.createGain();e.gain.value=g('50',3)/99;a.connect(e).connect(rev);o.start();L.push([o,a,T(g('110',3))])}}
function off(n){for(const[o,a,r]of live[n]||[]){const t=ac.currentTime;a.gain.cancelAndHoldAtTime?a.gain.cancelAndHoldAtTime(t):a.gain.cancelScheduledValues(t);a.gain.setTargetAtTime(0,t,r/4);o.stop(t+r*1.6+.05)}delete live[n]}
function key(n,quiet){if(S.hold&&S.view==='edit'&&S.fn==='110'){setv('mix','110',S.pg,''+n);S.hold=0}S.played=n;S.pc=(S.pc||0)+1;after()}
const kb=$('kb');let dn=null;const up=()=>{if(dn!==null){kb.querySelector(`[data-n="${dn}"]`).classList.remove('dn');off(dn);dn=null}};
kb.addEventListener('pointerdown',e=>{const b=e.target.closest('[data-n]');if(!b)return;up();dn=+b.dataset.n;b.classList.add('dn');on(dn);key(dn)});
for(const x of['pointerup','pointercancel','blur'])addEventListener(x,up);
const QK='awsedftgyhujk',held={};addEventListener('keydown',e=>{if(e.repeat||e.ctrlKey||e.metaKey||e.altKey||/INPUT|SELECT|TEXTAREA/.test(e.target.tagName)&&e.target.type!=='range')return;const i=QK.indexOf(e.key.toLowerCase());if(i<0||e.key.length>1)return;const n=60+i;held[e.key.toLowerCase()]=n;kb.querySelector(`[data-n="${n}"]`).classList.add('dn');on(n);key(n)});
addEventListener('keyup',e=>{const n=held[e.key.toLowerCase()];if(n){off(n);kb.querySelector(`[data-n="${n}"]`).classList.remove('dn');delete held[e.key.toLowerCase()]}});
/* ---------- lessons ---------- */
const ed=(k,f,pg)=>S.view==='edit'&&S.kind===k&&(!f||S.fn===f)&&(pg===undefined||S.pg===pg),rep=(b,n)=>Array(n).fill(b);
const seed=()=>{S.mode='mix';const m=mix();m.name='PracticeMx';m.c[1].b=1;m.c[1].n=41;m.c[1].p['60|0']='On'};
const LES=[
['Pick a sound',null,[
 ['Press <kbd>PROGRAM</kbd>. The display shows the bank, the number and the name.',['PROGRAM'],()=>S.lp==='PROGRAM'],
 ['You want Real Brass, address 64. Press <kbd>60</kbd> for the tens.',['g60'],()=>Math.floor(S.num/10)===6],
 ['Now <kbd>4</kbd> for the ones.',['d4'],()=>S.num===64&&S.bank===1],
 ['Play a key, any key.',['k60'],()=>S.pc>S.p0],
 ['Now step up a bank with <kbd>BANK ▸</kbd>. Same number, different sound: the group stays brass.',['BANKR'],()=>S.bank===2],
 ['<kbd>▴ VALUE</kbd> steps up one sound at a time. Good for browsing.',['UP'],()=>S.num===65]],
 'That\'s how you find anything. All 128 programs in a bank run in families of ten: 00 pianos, 10 chromatic, 20 organs, 30 guitars, 40 basses, 50 strings, 60 brass.'],
['Make a piano darker',null,[
 ['You\'re on TrueStereo. Press <kbd>EDIT SELECT</kbd> to open Program Edit.',['EDIT'],()=>ed('prog')],
 ['The number buttons now do the jobs in blue. Press <kbd>70</kbd> for Filter. You land on Frequency, which is brightness.',['g70'],()=>ed('prog','70',0)],
 ['Bring it below 50. Use slider D, it\'s faster than <kbd>VALUE ▾</kbd>.',rep('DN',24),()=>+val('prog','70',0)<50],
 ['Play a key and listen for the missing highs.',['k60'],()=>S.pc>S.p0],
 ['Press <kbd>COMPARE</kbd> to hear the original. The display says Cm.',['COMPARE'],()=>S.cmp],
 ['Press <kbd>COMPARE</kbd> again to come back to your edit.',['COMPARE'],()=>!S.cmp&&+val('prog','70',0)<50],
 ['Changed your mind? Press both VALUE buttons together to reset. Here that\'s the <kbd>Both</kbd> button.',['BOTHV'],()=>val('prog','70',0)===pdef('@F',1,0,1)]],
 'On the real QS7 a program can use up to four sounds. If an edit seems to do nothing, try sounds 2 to 4 with 10, 20 and 30.'],
['Soften the start and the end',()=>{S.num=53},[
 ['LA Phil strings are loaded. Press <kbd>EDIT SELECT</kbd>.',['EDIT'],()=>ed('prog')],
 ['Press <kbd>110</kbd> for the amp envelope, which shapes loudness over time. Page 1 is Attack.',['g110'],()=>ed('prog','110',0)],
 ['Raise Attack above 55 so the strings swell in.',rep('UP',20),()=>+val('prog','110',0)>55],
 ['Press <kbd>PAGE ▸</kbd> three times to reach Release.',rep('PAGER',3),()=>ed('prog','110',3)],
 ['Raise Release above 60 so notes fade instead of stopping.',rep('UP',18),()=>+val('prog','110',3)>60],
 ['Hold a key, then let go and listen to the tail.',['k60'],()=>S.pc>S.p0]],
 'Attack and Release are the two settings you\'ll reach for most. High release under fast changes gets muddy, so back it off for busy parts.'],
['Save your sound',()=>{P['1:5']={e:{'prog|1|70|0':'50'},s:{}};S.num=5},[
 ['Rayz Roadz has been edited. See the * by the number? It would be lost if you picked another sound. Press <kbd>STORE</kbd>.',['STORE'],()=>S.view==='store'],
 ['It offers a User location. Choose 012: press <kbd>10</kbd>.',['g10'],()=>S.view==='store'&&Math.floor(S.sn/10)===1],
 ['Then <kbd>2</kbd>.',['d2'],()=>S.view==='store'&&S.sn===12],
 ['Press <kbd>STORE</kbd> again to write it.',['STORE'],()=>S.view==='play'&&S.bank===0&&S.num===12]],
 'You\'re now playing User 012. Storing overwrites that slot with no warning, so before saving on a used QS7, look through the User bank for slots you don\'t need.'],
['Layer piano and strings',null,[
 ['Layers live in mixes. Press <kbd>MIX</kbd>.',['MIX'],()=>S.mode==='mix'&&S.view==='play'],
 ['Channel 1 has the piano. Press <kbd>EDIT SELECT</kbd> for Mix Edit.',['EDIT'],()=>ed('mix')],
 ['Press <kbd>1</kbd> to pick channel 2. The digits are off by one because channels start at 1 and the buttons start at 0.',['d1'],()=>ed('mix')&&S.mc===2],
 ['You\'re on Level page 1, Enable. Press <kbd>▴ VALUE</kbd> to turn channel 2 on.',['UP'],()=>mval(1,'60',0)==='On'],
 ['Press <kbd>MIX</kbd> to get back to playing.',['MIX'],()=>S.view==='play'&&S.mode==='mix'&&mval(1,'60',0)==='On'],
 ['Press <kbd>PAGE ▸</kbd> twice to land on CH02. Now the number buttons change that channel\'s program.',rep('PAGER',2),()=>S.view==='play'&&S.mc===2],
 ['Pick LA Phil: <kbd>50</kbd>, then <kbd>3</kbd>.',['g50','d3'],()=>mix().c[1].n===53&&mix().c[1].b===1],
 ['Play a key. Both sound together, and both bars cover the whole keyboard.',['k60'],()=>S.pc>S.p0],
 ['Tuck the strings under. Press <kbd>EDIT SELECT</kbd>, then <kbd>PAGE ▸</kbd> to reach Volume.',['EDIT','PAGER'],()=>ed('mix','60',1)&&S.mc===2],
 ['Bring it below 70.',rep('DN',22),()=>+mval(1,'60',1)<70],
 ['Save it: <kbd>STORE</kbd>, then <kbd>STORE</kbd> again.',['STORE','STORE'],()=>S.mb===0&&S.view==='play'&&UM[S.mn]]],
 'That\'s a layer. The mix remembers which programs it uses, not your edits to them, so store edited programs separately. And only one channel supplies the effects for the whole mix.'],
['Split bass and piano',seed,[
 ['This mix has piano on channel 1 and QS Bass on channel 2, both across every key. Press <kbd>EDIT SELECT</kbd>.',['EDIT'],()=>ed('mix')],
 ['Choose the bass: <kbd>1</kbd> for channel 2.',['d1'],()=>ed('mix')&&S.mc===2],
 ['Press <kbd>110</kbd> for Range.',['g110'],()=>ed('mix','110')&&S.mc===2],
 ['Press <kbd>PAGE ▸</kbd> for High Limit, the top of the bass.',['PAGER'],()=>ed('mix','110',1)&&S.mc===2],
 ['On the real QS7, hold <kbd>110</kbd> and tap the key you want. Here, press <kbd>110</kbd> once to latch it, then tap B2, the key just left of C3.',['g110','k59'],()=>mval(1,'110',1)==='59'],
 ['Now the piano: <kbd>0</kbd> for channel 1.',['d0'],()=>S.mc===1&&ed('mix','110')],
 ['Press <kbd>◂ PAGE</kbd> for Low Limit.',['PAGEL'],()=>S.mc===1&&ed('mix','110',0)],
 ['Press <kbd>110</kbd> again and tap C3.',['g110','k60'],()=>mval(0,'110',0)==='60'],
 ['Try both sides of the split. The bars above the keys show the two zones.',['k48'],()=>S.pc>S.p0]],
 'If the piano is now too high, use Mix Edit 70 to shift it down an octave. To keep the sustain pedal off the bass, use Mix Edit 100, page 3, on channel 2.'],
['Play everything a half step down',null,[
 ['For a whole set tuned to E flat. Press <kbd>EDIT SELECT</kbd>.',['EDIT'],()=>ed('prog')],
 ['Press <kbd>BANK ▸</kbd>. It has Global printed in blue underneath.',['BANKR'],()=>S.view==='glob'],
 ['Page 1 is Master Pitch. Press <kbd>VALUE ▾</kbd> once for -1.',['DN'],()=>gval(0)==='-1'],
 ['Press <kbd>PROGRAM</kbd> to go back and play.',['PROGRAM'],()=>S.view==='play'&&gval(0)==='-1'],
 ['Play a C. It sounds as B.',['k60'],()=>S.pc>S.p0]],
 'Master Pitch affects every program and mix until you change it back. Drums don\'t move, and notes sent out over MIDI aren\'t shifted. Global page 5, Keyboard Transpose, is the one that changes MIDI too.'],
['A half step down for one song only',seed,[
 ['Better on stage: store the shift in a mix, so changing songs changes the tuning. Press <kbd>EDIT SELECT</kbd>.',['EDIT'],()=>ed('mix')&&S.mc===1],
 ['Press <kbd>70</kbd> for Pitch.',['g70'],()=>ed('mix','70')],
 ['Press <kbd>PAGE ▸</kbd> for Semitone.',['PAGER'],()=>ed('mix','70',1)],
 ['Set channel 1 to -1.',['DN'],()=>mval(0,'70',1)==='-1'],
 ['Channel 2 is in this mix too. Press <kbd>1</kbd>, and you stay on the same page.',['d1'],()=>S.mc===2&&ed('mix','70',1)],
 ['Set it to -1 as well.',['DN'],()=>mval(1,'70',1)==='-1'],
 ['Press <kbd>STORE</kbd> twice.',['STORE','STORE'],()=>S.mb===0&&S.view==='play'&&UM[S.mn]]],
 'Do every channel that\'s on, except drums. One mix per song, stored in set order, means one press of VALUE between songs.'],
['Adjust the reverb',null,[
 ['Press <kbd>EDIT SELECT</kbd> twice. The first press is Program Edit, the second is Effects Edit.',['EDIT','EDIT'],()=>ed('fx')],
 ['Press <kbd>120</kbd> for Mix, the effect levels.',['g120'],()=>ed('fx','120')],
 ['Press <kbd>PAGE ▸</kbd> twice for Reverb Level.',rep('PAGER',2),()=>ed('fx','120',2)],
 ['Turn it below 20 for a drier sound that cuts through live.',rep('DN',31),()=>+val('fx','120',2)<20],
 ['Now the tail. Press <kbd>100</kbd> for Reverb.',['g100'],()=>ed('fx','100')],
 ['Press <kbd>PAGE ▸</kbd> until you reach Decay, page 10.',rep('PAGER',9),()=>ed('fx','100',9)],
 ['Bring it below 35.',rep('DN',16),()=>+val('fx','100',9)<35],
 ['Play a key.',['k60'],()=>S.pc>S.p0]],
 'Effects save with the program. For one sound only, there\'s a quicker way: Program Edit 50, page 4, Effect Level.'],
['Use it as a MIDI controller',null,[
 ['Press <kbd>EDIT SELECT</kbd>.',['EDIT'],()=>ed('prog')],
 ['Press <kbd>BANK ▸</kbd> for Global.',['BANKR'],()=>S.view==='glob'],
 ['Press <kbd>PAGE ▸</kbd> five times, to page 6, Keyboard Mode.',rep('PAGER',5),()=>S.view==='glob'&&S.pg===5],
 ['Press <kbd>▴ VALUE</kbd> past Ch Solo to Out 1.',rep('UP',2),()=>gval(5)==='Out 1'],
 ['Play a key. Silence is right: the notes go out on MIDI channel 1 and no longer play the QS7.',['k60'],()=>S.pc>S.p0],
 ['Set it back to Normal, or you\'ll think it\'s broken tomorrow.',rep('DN',2),()=>gval(5)==='Normal']],
 'With a computer, this stops doubled notes. If the QS7 ever goes silent from its own keys but still answers MIDI, look here first.'],
['Free play',null,[],'The whole panel is live. Press anything, or pick a setting from the lists below and press Show.']];
let li=0,si=0,busy=0;const done=new Set();
try{JSON.parse(localStorage.qs7done||'[]').forEach(i=>done.add(i))}catch{}
const opt=()=>{$('les').innerHTML=LES.map((l,i)=>`<option value="${i}">${done.has(i)?'✓ ':''}${esc(l[0])}</option>`).join('');$('les').value=li};
function start(i){li=i;si=0;fresh();LES[i][1]?.();S.pc=0;S.p0=0;opt();after()}
function coach(){const l=LES[li],n=l[2].length,end=si>=n;document.querySelectorAll('.hint').forEach(b=>b.classList.remove('hint'));
 $('say').innerHTML=end?`<b>${n?'Lesson done':'Free play'}</b>${esc(l[3])}`:`<b>Step ${si+1} of ${n}</b>${l[2][si][0]}`;
 $('dots').innerHTML=l[2].map((_,i)=>`<i class="${i<si?'d':''}"></i>`).join('');$('doit').hidden=end;$('doit').style.display=end?'none':'';$('next').className=end&&n?'go':'';$('next').style.display=li===LES.length-1?'none':'';
 if(!end){const h=l[2][si][1],t=h[0][0]==='k'&&h.length===1?`[data-n="${h[0].slice(1)}"]`:`[data-b="${S.hold&&h[1]?.[0]==='k'?'':S.view==='store'&&h[0]==='STORE'?'STORE':h[0]}"]`;const e=S.hold&&h[1]?.[0]==='k'?document.querySelector(`[data-n="${h[1].slice(1)}"]`):document.querySelector(t);e?.classList.add('hint')}}
function after(slider){
 while(si<LES[li][2].length&&LES[li][2][si][2]()){si++;S.p0=S.pc;S.lp='';if(si===LES[li][2].length){done.add(li);opt();try{localStorage.qs7done=JSON.stringify([...done])}catch{}}}
 lcd();zones();const m=S.view==='edit'?LBL[S.kind]:{};
 document.querySelectorAll('[data-b]').forEach(b=>{const i=b.dataset.b;if(/^[gd]\d/.test(i))b.lastElementChild.textContent=m[i]||' ';
  let l=0;if(i==='PROGRAM')l=S.mode==='prog';else if(i==='MIX')l=S.mode==='mix';else if(i==='EDIT')l=S.view==='edit';else if(i==='STORE')l=S.view==='store';else if(i==='COMPARE')l=S.cmp;else if(i==='BANKR')l=S.view==='glob';
  else if(S.view==='edit'){const ch=S.kind==='mix'?(S.mc<=10?'d'+(S.mc-1):'g'+(S.mc-11)*10):'g'+((S.kind==='prog'?S.snd:S.send)-1)*10;l=i===ch||i===(S.fn[0]==='d'?S.fn:'g'+S.fn)}
  else if(S.view==='play'||S.view==='store'){const n=S.view==='store'?S.sn:at()[1];l=i==='d'+n%10||i==='g'+Math.floor(n/10)*10}
  b.classList.toggle('lit',!!l)});
 if(!slider&&(S.view==='edit'||S.view==='glob')){const c=cur();$('sD').value=100*c.d.o.indexOf(val(c.kind,c.f,S.pg))/(c.d.o.length-1||1)}
 coach();
}
const press0=press;press=function(id){S.lp=id;press0(id)};
async function doStep(){if(busy||si>=LES[li][2].length)return;busy=1;const q=[...LES[li][2][si][1]],w=q.length>6?45:260,l=li,s=si;for(const id of q){if(li!==l||si!==s)break;press(id);if(id[0]==='k'){on(+id.slice(1));setTimeout(()=>off(+id.slice(1)),500)}await new Promise(r=>setTimeout(r,w))}busy=0}
$('doit').onclick=doStep;$('redo').onclick=()=>start(li);$('next').onclick=()=>start((li+1)%LES.length);$('les').onchange=e=>start(+e.target.value);
/* ---------- sound finder ---------- */
$('qg').innerHTML='<option value="">All groups</option>'+GROUPS.map((g,i)=>`<option value="${i}">${pad(i*10,3)} ${g}</option>`).join('');
const ALL=Object.entries(NAMES).flatMap(([b,a])=>a.map((n,i)=>({b,n,i})));
function finder(){const q=$('q').value.toLowerCase().trim(),b=$('qb').value,g=$('qg').value;const r=ALL.filter(p=>(!b||p.b===b)&&(g===''||p.b!=='GenMIDI'&&Math.floor(p.i/10)===+g)&&(!q||p.n.toLowerCase().includes(q)||p.b!=='GenMIDI'&&GROUPS[Math.floor(p.i/10)].toLowerCase().includes(q)));
 $('plist').innerHTML=r.map(p=>`<button data-p="${p.b}:${p.i}"><b>${esc(p.n)}</b><span>${pad(p.i,3)}</span><span class="k">${p.b.replace('T','T ')}, press ${p.i<10?'00':Math.floor(p.i/10)*10} then ${p.i%10}</span></button>`).join('');$('pc').textContent=r.length?r.length+' sounds. Group names from 080 to 110 are my descriptions of what\'s there.':'No preset has that name. Try part of a word.'}
for(const i of['q','qb','qg'])$(i).addEventListener('input',finder);
const goTop=()=>$('syn').scrollIntoView({block:'start',behavior:'smooth'});
$('plist').onclick=e=>{const b=e.target.closest('[data-p]');if(!b)return;const[k,i]=b.dataset.p.split(':');start(LES.length-1);S.bank=BANKS.indexOf(k);S.num=+i;after();goTop()};
/* ---------- parameter reference ---------- */
let tab='prog';const TABS={prog:'Program Edit',mix:'Mix Edit',fx:'Effects Edit',glob:'Global'};
const ENTER={prog:'EDIT SELECT, then ',mix:'MIX, EDIT SELECT, then ',fx:'EDIT SELECT twice, then ',glob:'EDIT SELECT, then BANK ▸'};
const order=k=>Object.keys(DEF[k]).sort((a,b)=>(a[0]==='d')-(b[0]==='d')||parseInt(a)-parseInt(b)||0);
const nice=d=>d.r==='notes'?'Any key, C-2 to G8':d.o.length===1?'Letters':/\.\./.test(d.r)?d.r.replace(/(-?\d+)\.\.(-?\d+)(\/10)?/g,'$1 to $2').replace(/<99\.\.99>/,'-99 to 99').replace(/,/g,', '):d.o.length>9?d.o.length+' choices':d.o.join(', ');
function ptable(){$('tabs').innerHTML=Object.entries(TABS).map(([k,v])=>`<button class="btn ${k===tab?'on':''}" aria-pressed="${k===tab}" data-t="${k}">${v}</button>`).join('');const q=$('pq').value.toLowerCase().trim(),ks=q?Object.keys(TABS):[tab];let h='';
 for(const k of ks)for(const f of order(k)){if(k==='prog'&&/^d[1-5]$/.test(f))continue;const D=DEF[k][f],t=k==='prog'&&f==='d0'?'Mod 1 to 6':D.name,r=D.p.map((d,i)=>[d,i]).filter(([d])=>!q||(d.n+' '+d.h+' '+t).toLowerCase().includes(q));if(!r.length)continue;
  h+=`<div class="fg"><div><h3>${t}</h3><p class="n">${ENTER[k]}${k==='glob'?'':f==='d0'?'0 to 5':f.replace('d','')}</p></div><dl>${r.map(([d,i])=>`<div><span class="n">${i+1}</span><dt>${esc(d.n)}</dt><dd class="rg">${esc(nice(d))}</dd><dd class="h">${esc(d.h)}</dd><button data-g="${k}|${f}|${i}" aria-label="Show ${esc(t+' '+d.n)} on the panel">Show</button></div>`).join('')}</dl></div>`}
 $('ptab').innerHTML=h||'<p>Nothing matches. Try a simpler word, like pan, release or pitch.</p>'}
$('pq').addEventListener('input',ptable);$('tabs').onclick=e=>{const b=e.target.closest('[data-t]');if(b){tab=b.dataset.t;$('pq').value='';ptable()}};
function jump(k,f,i){start(LES.length-1);if(k==='mix'){S.mode='mix';S.mc=1}if(k==='glob')S.view='glob';else{S.view='edit';S.kind=k;S.fn=f;if(k==='fx'){if(f==='50')setv('fx','40',0,'Reverb+EQ');if(f==='70')setv('fx','40',0,'Lezlie+Reverb');if(f==='110')setv('fx','40',0,'Overdrive+Lezlie')}}S.pg=i;after();goTop()}
$('ptab').onclick=e=>{const b=e.target.closest('[data-g]');if(b){const[k,f,i]=b.dataset.g.split('|');jump(k,f,+i)}};
$('flow').innerHTML=[['Voice','40','the sample'],['Pitch','60','tuning'],['Filter','70','brightness'],['Amp','110','loudness shape'],['Level','50','volume, pan, send'],['Effects','fx','reverb and more']].map(([n,f,s])=>`<button data-f="${f}">${n}<small>${s}</small></button>`).join('');
$('flow').onclick=e=>{const b=e.target.closest('[data-f]');if(b)b.dataset.f==='fx'?jump('fx','40',0):jump('prog',b.dataset.f,0)};
finder();ptable();
const boot=d=>{start(0);if(d?.S){({S,P,M,U,UM,G,li,si}=d);opt();after()}$('kw').scrollLeft=($('kb').offsetWidth-$('kw').clientWidth)*.42};
boot();
window.QS7={LES,start,press:id=>press(id),st:()=>({li,si,S}),NAMES};
}
