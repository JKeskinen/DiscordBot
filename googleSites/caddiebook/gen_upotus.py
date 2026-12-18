# Tekee Caddiebook-sivun Google Sites -upotuskoodin.
# Käyttö: python googleSites/caddiebook/gen_upotus.py   -> kirjoittaa upotuskoodi.html samaan kansioon
# Väylätiedot: vaylat.json (par, pituus metreinä, YouTube-videon tunnus), opasteet: opasteet/vayla_N.jpg.
# Väyläisännät luetaan ratakumppanien listasta ../ratakumppanit/vaylaisannat.json, joten isäntä päivitetään vain yhteen paikkaan.
# Kaksi väylää vierekkäin. Kaikki mitat ovat vw-yksiköissä, joten sisältö skaalautuu upotuslaatikon leveyden mukaan
# ja korkeus on aina sama suhde leveyteen (Google Sites säilyttää upotuksen kuvasuhteen mobiilissa).
# Video latautuu vasta napautuksesta. Väylät tulevat esiin siirtymällä, kun sivua vieritetään alaspäin.
import json, base64, io, html, os
from PIL import Image
D=os.path.dirname(os.path.abspath(__file__))
vaylat={int(k):v for k,v in json.load(open(os.path.join(D,'vaylat.json'),encoding='utf-8')).items()}
isannat={int(k):v for k,v in json.load(open(os.path.join(D,'..','ratakumppanit','vaylaisannat.json'),encoding='utf-8')).items()}
POSTI='info@lakeusdiscgolf.com'
def kuva(n):
    im=Image.open(os.path.join(D,'opasteet',f'vayla_{n}.jpg')).convert('RGB').resize((360,513),Image.LANCZOS)
    b=io.BytesIO(); im.save(b,'WEBP',quality=74,method=6)
    return 'data:image/webp;base64,'+base64.b64encode(b.getvalue()).decode()
pikat=''.join(f'<a href="#v{n}" data-n="{n}" aria-label="Väylä {n}">{n}</a>' for n in range(1,19))
kortit=[]
for n in range(1,19):
    v=vaylat[n]; yt=html.escape(v['youtube'])
    if n in isannat:
        isanta=f'<div class="isanta">Väyläisäntänä<b>{html.escape(isannat[n])}</b></div>'
    else:
        aihe=f'V%C3%A4yl%C3%A4is%C3%A4nnyys%2C%20v%C3%A4yl%C3%A4%20{n}'
        isanta=f'<div class="isanta">Väyläisäntä haussa<b><a href="mailto:{POSTI}?subject={aihe}" target="_blank" rel="noopener">Ota yhteyttä</a></b></div>'
    kortit.append(f'''<li class="v" id="v{n}"><div class="otsa"><span class="nro">VÄYLÄ <b>{n}</b></span><span class="tiedot">PAR {v['par']} · {v['m']} M</span></div>
<div class="taulu"><img src="{kuva(n)}" alt="Väylän {n} opastaulu: par {v['par']}, {v['m']} m" width="360" height="513"></div>
<button class="video" data-yt="{yt}" aria-label="Toista väylän {n} esittelyvideo"><img src="https://i.ytimg.com/vi/{yt}/hqdefault.jpg" alt="" loading="lazy"><span class="play"><span></span></span></button>
{isanta}</li>''')
CSS="""*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:#111;color:#f9f9f9;font:3.8vw/1.4 Comfortaa,system-ui,sans-serif;overflow:hidden}
a{color:#f5c500}
.sarake{padding:3vw 3vw 4vw}
.ali{color:#b9bcb8;margin:0 0 3vw;font-size:min(3.2vw,15px);line-height:4.5vw;height:4.5vw}
.pikat{display:grid;grid-template-columns:repeat(9,1fr);grid-auto-rows:8.4vw;gap:1.6vw;margin:0 0 6vw;justify-items:center;align-items:center}
.pikat a{display:flex;align-items:center;justify-content:center;width:min(8.4vw,48px);height:min(8.4vw,48px);border-radius:50%;background:#1d1f1c;border:.25vw solid #2c2f2a;color:#fff;font:700 min(3.4vw,17px)/1 'League Spartan',sans-serif;text-decoration:none;transition:background .2s,color .2s}
.pikat a:hover,.pikat a:focus-visible{background:#fff;color:#111;outline:none}
.lista{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:1fr 1fr;gap:7vw 3vw}
.otsa{display:flex;align-items:baseline;gap:1.6vw;height:6vw;margin-bottom:1.5vw;white-space:nowrap;overflow:hidden}
.nro{font:800 min(5vw,26px)/6vw 'League Spartan',sans-serif;color:#fff}
.nro b{color:#f5c500;font-weight:inherit}
.tiedot{font:700 min(2.6vw,13px)/1 'League Spartan',sans-serif;color:#b9bcb8;letter-spacing:.04em}
.taulu{height:64.85vw;border-radius:2vw;overflow:hidden;background:#181a18;box-shadow:0 1.5vw 3.5vw rgb(0 0 0/.5);margin-bottom:2vw}
.taulu img{width:100%;height:100%;object-fit:cover;display:block}
.video{position:relative;display:block;width:100%;height:25.6vw;border:0;padding:0;border-radius:2vw;overflow:hidden;background:#000;cursor:pointer;margin-bottom:1.8vw}
.video img{width:100%;height:100%;object-fit:cover;display:block;opacity:.85;transition:opacity .2s,transform .3s}
.video:hover img,.video:focus-visible img{opacity:1;transform:scale(1.03)}
.video:focus-visible{outline:.6vw solid #f5c500;outline-offset:.4vw}
.play{position:absolute;inset:0;display:flex;align-items:center;justify-content:center}
.play span{width:min(9vw,56px);height:min(9vw,56px);border-radius:50%;background:#fff;display:flex;align-items:center;justify-content:center;box-shadow:0 1vw 3vw rgb(0 0 0/.5)}
.play span::after{content:"";border-left:min(2.8vw,17px) solid #111;border-top:min(1.8vw,11px) solid transparent;border-bottom:min(1.8vw,11px) solid transparent;margin-left:min(.7vw,4px)}
.video iframe{position:absolute;inset:0;width:100%;height:100%;border:0}
.isanta{font-size:min(2.9vw,14px);line-height:min(4vw,20px);color:#b9bcb8;height:9vw;overflow:hidden}
.isanta b{display:block;color:#f9f9f9;font-size:min(3.4vw,17px);line-height:min(4.6vw,24px);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.js .v{opacity:0;transform:translateY(6vw) scale(.97);transition:opacity .7s ease,transform .7s cubic-bezier(.2,.7,.2,1)}
.js .v.esiin{opacity:1;transform:none}
@media(prefers-reduced-motion:reduce){.js .v{opacity:1;transform:none;transition:none}}"""
JS="""{const d=document.documentElement,v=[...document.querySelectorAll('.v')];
if('IntersectionObserver' in window){d.classList.add('js');let kuuli=false;
const io=new IntersectionObserver(es=>{kuuli=true;for(const e of es)if(e.isIntersecting){e.target.classList.add('esiin');io.unobserve(e.target)}},{rootMargin:'0px 0px -12% 0px',threshold:.1});
v.forEach(x=>io.observe(x));setTimeout(()=>{if(!kuuli)v.forEach(x=>x.classList.add('esiin'))},2500)}
document.querySelectorAll('.video').forEach(b=>b.addEventListener('click',()=>{const f=document.createElement('iframe');
f.src='https://www.youtube-nocookie.com/embed/'+encodeURIComponent(b.dataset.yt)+'?autoplay=1&rel=0&playsinline=1';
f.allow='autoplay; encrypted-media; picture-in-picture; fullscreen';f.allowFullscreen=true;f.title=b.getAttribute('aria-label');
b.replaceChildren(f);b.style.cursor='default'},{once:true}));
document.querySelector('.pikat').addEventListener('click',e=>{const a=e.target.closest('a');if(!a)return;e.preventDefault();
const el=document.getElementById('v'+a.dataset.n);el.classList.add('esiin');el.scrollIntoView({behavior:'smooth',block:'start'})})}"""
out=f"""<!DOCTYPE html>
<html lang="fi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link href="https://fonts.googleapis.com/css2?family=Comfortaa:wght@400;700&family=League+Spartan:wght@700;800&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body><div class="sarake">
<p class="ali">Napauta videota, niin väylän esittely käynnistyy.</p>
<nav class="pikat" aria-label="Siirry väylälle">{pikat}</nav>
<ul class="lista" aria-label="Ahonkylän väylät 1–18">
{chr(10).join(kortit)}
</ul>
</div><script>{JS}</script></body></html>
"""
open(os.path.join(D,'upotuskoodi.html'),'w',encoding='utf-8').write(out)
print('upotuskoodi.html', len(out)//1024, 'kt')
