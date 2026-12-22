# Tekee Google Sites -upotuskoodin, jossa on pelkät väyläisäntien logot (ei kortteja, väylänumeroita eikä vapaita väyliä).
# Käyttö: python googleSites/vaylaisannat_logot/gen_logot.py   -> kirjoittaa upotuskoodi.html samaan kansioon
# Logot: logot/vayla_N_Nimi.png, järjestys väylänumeron mukaan. Logoja ei muokata: ne asetetaan sellaisinaan
# valkoiselle pohjalle ja vain tyhjät reunat rajataan pois.
# Vaakamuoto: viisi logoa rinnakkain kahdella rivillä. Kaikki mitat vw-yksiköissä: Google Sites säilyttää upotuksen
# kuvasuhteen mobiilissa, joten korkeus on aina noin 0,25 × leveys.
import base64, glob, html, io, os, re
import numpy as np
from PIL import Image
D = os.path.dirname(os.path.abspath(__file__))

def logot():
    out = []
    for p in glob.glob(os.path.join(D, 'logot', 'vayla_*.png')):
        m = re.match(r'vayla_(\d+)_(.+)\.png$', os.path.basename(p))
        if m:
            out.append((int(m.group(1)), m.group(2), p))
    return sorted(out)

def kuva(p):
    lg = Image.open(p).convert('RGBA')
    bg = Image.new('RGBA', lg.size, (255, 255, 255, 255)); bg.alpha_composite(lg); lg = bg.convert('RGB')
    a = np.array(lg).min(2) < 245; ys, xs = np.where(a)
    lg = lg.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    s = min(1.0, 600 / lg.width, 280 / lg.height)
    if s < 1:
        lg = lg.resize((round(lg.width * s), round(lg.height * s)), Image.LANCZOS)
    b = io.BytesIO(); lg.save(b, 'WEBP', quality=92, method=6)
    return 'data:image/webp;base64,' + base64.b64encode(b.getvalue()).decode()

CSS = """*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:#111;overflow:hidden}
ul{list-style:none;margin:0;padding:2.5vw;display:grid;grid-template-columns:repeat(5,1fr);gap:1.8vw}
li{height:9vw;background:#fff;border-radius:1.2vw;display:flex;align-items:center;justify-content:center;padding:1.3vw 1.8vw;box-shadow:0 .6vw 1.8vw rgb(0 0 0/.45)}
img{max-width:100%;max-height:100%;display:block}
.js li{opacity:0;transform:translateY(2vw) scale(.96);transition:opacity .7s ease,transform .7s cubic-bezier(.2,.7,.2,1);transition-delay:calc(var(--i)*70ms)}
.js li.esiin{opacity:1;transform:none}
@media(prefers-reduced-motion:reduce){.js li{opacity:1;transform:none;transition:none}}"""
JS = """{const d=document.documentElement,k=[...document.querySelectorAll('li')];
if('IntersectionObserver' in window){d.classList.add('js');let kuuli=false;
const io=new IntersectionObserver(es=>{kuuli=true;for(const e of es)if(e.isIntersecting){e.target.classList.add('esiin');io.unobserve(e.target)}},{rootMargin:'0px 0px -8% 0px',threshold:.2});
k.forEach(x=>io.observe(x));setTimeout(()=>{if(!kuuli)k.forEach(x=>x.classList.add('esiin'))},2500)}}"""

rivit = [f'<li style="--i:{i}"><img src="{kuva(p)}" alt="{html.escape(nimi)}"></li>' for i, (_, nimi, p) in enumerate(logot())]
out = f"""<!DOCTYPE html>
<html lang="fi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>{CSS}</style></head><body>
<ul aria-label="Ahonkylän radan väyläisännät">
{chr(10).join(rivit)}
</ul>
<script>{JS}</script></body></html>
"""

def main():
    p = os.path.join(D, 'upotuskoodi.html')
    open(p, 'w', encoding='utf-8').write(out)
    print(p, len(out.encode()) // 1024, 'kt,', len(rivit), 'logoa')

if __name__ == '__main__':
    main()


# --- Banneri: vain seuran ja radan logot (Lakeus Disc Golf + Ahonkylä Disc Golf) metsätaustalla -> banneri.html ---
def data_uri(p, muoto='WEBP', q=85, maxw=None):
    im = Image.open(p)
    im = im.convert('RGBA' if im.mode in ('RGBA', 'LA', 'P') else 'RGB')
    if maxw and im.width > maxw:
        im = im.resize((maxw, round(im.height * maxw / im.width)), Image.LANCZOS)
    b = io.BytesIO(); im.save(b, muoto, quality=q, method=6)
    return f'data:image/{muoto.lower()};base64,' + base64.b64encode(b.getvalue()).decode()

BCSS = """*{box-sizing:border-box}
html,body{margin:0;background:#0d0e0d;overflow:hidden}
.banneri{height:26vw;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2.6vw;background:linear-gradient(180deg,rgb(10 11 10/.5),rgb(10 11 10/.3) 50%,rgb(10 11 10/.75)),url(TAUSTA) center 30%/cover no-repeat}
.logot{display:flex;align-items:center;gap:4.5vw}
.logot img{display:block;height:7.5vw;width:auto}
.logot .ahonkyla{height:8.5vw}
.viiva{width:.25vw;height:9vw;background:rgb(245 197 0/.8)}
h1{margin:0;font:800 3vw/1 'League Spartan',sans-serif;color:#fff;letter-spacing:.12em}
h1 b{color:#f5c500}
.js .logot,.js h1{opacity:0;transform:translateY(2vw);transition:opacity .9s ease,transform .9s cubic-bezier(.2,.7,.2,1)}
.js h1{transition-delay:.25s}
.js .esiin .logot,.js .esiin h1{opacity:1;transform:none}
@media(prefers-reduced-motion:reduce){.js .logot,.js h1{opacity:1;transform:none;transition:none}}"""
BJS = """{const d=document.documentElement,b=document.querySelector('.banneri');
if('IntersectionObserver' in window){d.classList.add('js');let kuuli=false;
const io=new IntersectionObserver(es=>{kuuli=true;if(es.some(e=>e.isIntersecting)){b.classList.add('esiin');io.disconnect()}},{threshold:.3});
io.observe(b);setTimeout(()=>{if(!kuuli)b.classList.add('esiin')},2500)}}"""

def banneri():
    k = lambda n: os.path.join(D, 'kuvat', n)
    css = BCSS.replace('TAUSTA', data_uri(k('tausta_metsa.jpg'), 'WEBP', 80, 1400))
    return f"""<!DOCTYPE html>
<html lang="fi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link href="https://fonts.googleapis.com/css2?family=League+Spartan:wght@800&display=swap" rel="stylesheet">
<style>{css}</style></head><body><div class="banneri">
<div class="logot"><img src="{data_uri(k('Lakeus_DG_gradient_nega_vaaka_taustaton.png'), 'WEBP', 92, 1400)}" alt="Lakeus Disc Golf"><span class="viiva"></span><img class="ahonkyla" src="{data_uri(k('ahonkyla-DG-logo-negatiivi-vaaka.png'), 'WEBP', 92, 1400)}" alt="Ahonkylä Disc Golf"></div>
<h1>YHTEISTYÖ<b>KUMPPANIT</b></h1>
</div>
<script>{BJS}</script></body></html>
"""

def main_banneri():
    p = os.path.join(D, 'banneri.html')
    open(p, 'w', encoding='utf-8').write(banneri())
    print(p, os.path.getsize(p) // 1024, 'kt')

if __name__ == '__main__':
    main_banneri()
