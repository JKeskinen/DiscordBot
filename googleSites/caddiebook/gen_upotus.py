# Tekee Caddiebook-sivun Google Sites -upotuskoodin.
# Käyttö: python googleSites/caddiebook/gen_upotus.py   -> kirjoittaa upotuskoodi.html samaan kansioon
# Väylätiedot: vaylat.json (par, pituus metreinä, YouTube-videon tunnus), opasteet: opasteet/vayla_N.jpg.
# Väyläisännät luetaan ratakumppanien listasta ../ratakumppanit/vaylaisannat.json, joten isäntä päivitetään vain yhteen paikkaan.
# Yksi väylä per rivi: vasemmalla otsikko ja opaste (suurenee napautuksesta), oikealla väyläisäntä ja video. Kaikki mitat ovat vw-yksiköissä, joten sisältö skaalautuu upotuslaatikon leveyden mukaan
# ja korkeus on aina sama suhde leveyteen (Google Sites säilyttää upotuksen kuvasuhteen mobiilissa).
# Video latautuu vasta napautuksesta. Väylät tulevat esiin siirtymällä, kun sivua vieritetään alaspäin.
import json, base64, io, html, os
from PIL import Image
D=os.path.dirname(os.path.abspath(__file__))
vaylat={int(k):v for k,v in json.load(open(os.path.join(D,'vaylat.json'),encoding='utf-8')).items()}
isannat={int(k):v for k,v in json.load(open(os.path.join(D,'..','ratakumppanit','vaylaisannat.json'),encoding='utf-8')).items()}
POSTI='info@lakeusdiscgolf.com'
def kuva(n):
    im=Image.open(os.path.join(D,'opasteet',f'vayla_{n}.jpg')).convert('RGB').resize((480,684),Image.LANCZOS)
    b=io.BytesIO(); im.save(b,'WEBP',quality=64,method=6)
    return 'data:image/webp;base64,'+base64.b64encode(b.getvalue()).decode()
kortit=[]
for n in range(1,19):
    v=vaylat[n]; yt=html.escape(v['youtube'])
    if n in isannat:
        isanta=f'<div class="isanta">Väyläisäntänä<b>{html.escape(isannat[n])}</b></div>'
    else:
        aihe=f'V%C3%A4yl%C3%A4is%C3%A4nnyys%2C%20v%C3%A4yl%C3%A4%20{n}'
        isanta=f'<div class="isanta">Väyläisäntä haussa<b><a href="mailto:{POSTI}?subject={aihe}" target="_blank" rel="noopener">Ota yhteyttä</a></b></div>'
    kortit.append(f'''<li class="v" id="v{n}"><div class="rivi"><div class="otsa"><span class="nro">VÄYLÄ <b>{n}</b></span><span class="tiedot">PAR {v['par']} · {v['m']} M</span></div>
{isanta}
<button class="taulu" aria-label="Suurenna väylän {n} opaste"><img src="{kuva(n)}" alt="Väylän {n} opastaulu: par {v['par']}, {v['m']} m" width="480" height="684"></button>
<button class="video" data-yt="{yt}" aria-label="Toista väylän {n} esittelyvideo"><img src="https://i.ytimg.com/vi/{yt}/hqdefault.jpg" alt="" loading="lazy"><span class="play"><span></span></span></button></div></li>''')
CSS="""*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:#111;color:#f9f9f9;font:3.8vw/1.4 Comfortaa,system-ui,sans-serif;overflow:hidden}
body{position:relative}
a{color:#f5c500}
.sarake{padding:3vw 3vw 4vw}
.ali{color:#b9bcb8;margin:0 0 3vw;font-size:min(3.2vw,15px);line-height:4.5vw;height:4.5vw}
.lista{list-style:none;margin:0;padding:0;display:grid;gap:6vw}
.rivi{display:grid;grid-template-columns:35vw 1fr;gap:1.2vw 3vw;align-items:start}
.otsa{display:flex;flex-direction:column;justify-content:flex-end;height:10vw;white-space:nowrap;overflow:hidden}
.nro{font:800 min(5vw,26px)/min(6vw,30px) 'League Spartan',sans-serif;color:#fff}
.nro b{color:#f5c500;font-weight:inherit}
.tiedot{font:700 min(2.6vw,13px)/min(4vw,20px) 'League Spartan',sans-serif;color:#b9bcb8;letter-spacing:.04em}
.taulu{display:block;width:35vw;height:49.9vw;border:0;padding:0;border-radius:1.6vw;overflow:hidden;background:#181a18;box-shadow:0 1.5vw 3.5vw rgb(0 0 0/.5);cursor:zoom-in}
.taulu img{width:100%;height:100%;object-fit:cover;display:block;transition:transform .3s}
.taulu:hover img{transform:scale(1.03)}
.taulu:focus-visible,.video:focus-visible{outline:.6vw solid #fff;outline-offset:.4vw}
.video{position:relative;display:block;width:100%;height:49.9vw;border:0;padding:0;border-radius:2vw;overflow:hidden;background:#000;cursor:pointer}
.video img{width:100%;height:100%;object-fit:cover;display:block;opacity:.85;transition:opacity .2s,transform .3s}
.video:hover img,.video:focus-visible img{opacity:1;transform:scale(1.03)}
.play{position:absolute;inset:0;display:flex;align-items:center;justify-content:center}
.play span{width:min(9vw,56px);height:min(9vw,56px);border-radius:50%;background:#fff;display:flex;align-items:center;justify-content:center;box-shadow:0 1vw 3vw rgb(0 0 0/.5)}
.play span::after{content:"";border-left:min(2.8vw,17px) solid #111;border-top:min(1.8vw,11px) solid transparent;border-bottom:min(1.8vw,11px) solid transparent;margin-left:min(.7vw,4px)}
.video iframe{position:absolute;inset:0;width:100%;height:100%;border:0}
.isanta{height:10vw;display:flex;flex-direction:column;justify-content:flex-end;font-size:min(2.9vw,14px);line-height:min(4vw,20px);color:#b9bcb8;overflow:hidden}
.isanta b{display:block;color:#f9f9f9;font-size:min(3.6vw,18px);line-height:min(6vw,28px);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.js .v{opacity:0;transform:translateY(6vw) scale(.97);transition:opacity .7s ease,transform .7s cubic-bezier(.2,.7,.2,1)}
.js .v.esiin{opacity:1;transform:none}
.suuri{position:absolute;left:0;right:0;z-index:9;display:flex;justify-content:center;align-items:flex-start;padding:3vw;background:rgb(10 10 10/.88);cursor:zoom-out;opacity:0;transition:opacity .25s}
.suuri.auki{opacity:1}
.suuri img{width:min(94vw,600px);height:auto;border-radius:2vw;box-shadow:0 2vw 6vw rgb(0 0 0/.7);transform:scale(.94);transition:transform .25s}
.suuri.auki img{transform:none}
.suuri button{position:absolute;top:2vw;right:2vw;width:min(9vw,44px);height:min(9vw,44px);border-radius:50%;border:0;background:#fff;color:#111;font:700 min(5vw,24px)/1 system-ui,sans-serif;cursor:pointer}
@media(prefers-reduced-motion:reduce){.js .v,.suuri,.suuri img{opacity:1;transform:none;transition:none}}"""
JS="""{const d=document.documentElement,v=[...document.querySelectorAll('.v')];
if('IntersectionObserver' in window){d.classList.add('js');let kuuli=false;
const io=new IntersectionObserver(es=>{kuuli=true;for(const e of es)if(e.isIntersecting){e.target.classList.add('esiin');io.unobserve(e.target)}},{rootMargin:'0px 0px -12% 0px',threshold:.1});
v.forEach(x=>io.observe(x));setTimeout(()=>{if(!kuuli)v.forEach(x=>x.classList.add('esiin'))},2500)}
document.querySelectorAll('.video').forEach(b=>b.addEventListener('click',()=>{const f=document.createElement('iframe');
f.src='https://www.youtube-nocookie.com/embed/'+encodeURIComponent(b.dataset.yt)+'?autoplay=1&rel=0&playsinline=1';
f.allow='autoplay; encrypted-media; picture-in-picture; fullscreen';f.allowFullscreen=true;f.title=b.getAttribute('aria-label');
b.replaceChildren(f);b.style.cursor='default'},{once:true}));
let auki=null;const sulje=()=>{if(!auki)return;const o=auki;auki=null;o.classList.remove('auki');setTimeout(()=>o.remove(),250)};
document.querySelectorAll('.taulu').forEach(t=>t.addEventListener('click',()=>{sulje();const li=t.closest('.v'),o=document.createElement('div');
o.className='suuri';o.setAttribute('role','dialog');o.setAttribute('aria-label',t.getAttribute('aria-label'));
const im=document.createElement('img');im.src=t.querySelector('img').src;im.alt=t.querySelector('img').alt;
const x=document.createElement('button');x.type='button';x.textContent='×';x.setAttribute('aria-label','Sulje');
o.append(im,x);document.body.append(o);
const k=Math.min(innerWidth*.94,600)*684/480+innerWidth*.06,yla=Math.max(0,Math.min(li.offsetTop,document.body.scrollHeight-k));
o.style.top=yla+'px';o.style.height=k+'px';o.addEventListener('click',sulje);auki=o;requestAnimationFrame(()=>o.classList.add('auki'));x.focus({preventScroll:true})}));
addEventListener('keydown',e=>{if(e.key==='Escape')sulje()});}"""
out=f"""<!DOCTYPE html>
<html lang="fi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link href="https://fonts.googleapis.com/css2?family=Comfortaa:wght@400;700&family=League+Spartan:wght@700;800&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body><div class="sarake">
<p class="ali">Napauta opastetta, niin se suurenee.</p>
<ul class="lista" aria-label="Ahonkylän väylät 1–18">
{chr(10).join(kortit)}
</ul>
</div><script>{JS}</script></body></html>
"""
open(os.path.join(D,'upotuskoodi.html'),'w',encoding='utf-8').write(out)
print('upotuskoodi.html', len(out)//1024, 'kt')
