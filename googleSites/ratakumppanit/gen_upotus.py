# Tekee Ratakumppanit-sivun Google Sites -upotuskoodin.
# Käyttö: python googleSites/ratakumppanit/gen_upotus.py   -> kirjoittaa upotuskoodi.html samaan kansioon
# Väyläisännät: vaylaisannat.json (väylänumero -> nimi), kortit: kortit/vayla_N.jpg tai .png (1080x1350).
# Väylät ovat yhdessä 260 px levyisessä sarakkeessa kiinteillä korkeuksilla, joten upotuksen korkeus on sama kaikilla näytöillä.
# Ei sivuttaisvieritystä. Väylät tulevat esiin siirtymällä, kun sivua vieritetään alaspäin.
# Johdantoteksti on Google Sitesin omassa tekstilohkossa, ei tässä koodissa.
# Kuvat upotetaan koodiin (base64 WebP), joten ne eivät tarvitse erillistä julkista osoitetta.
import json, base64, io, html, os
from PIL import Image
D=os.path.dirname(os.path.abspath(__file__))
isannat={int(k):v for k,v in json.load(open(os.path.join(D,'vaylaisannat.json'),encoding='utf-8')).items()}
POSTI='info@lakeusdiscgolf.com'
def kuva(n):
    p=next(os.path.join(D,'kortit',f'vayla_{n}{e}') for e in ('.jpg','.png') if os.path.exists(os.path.join(D,'kortit',f'vayla_{n}{e}')))
    im=Image.open(p).convert('RGB').resize((440,550),Image.LANCZOS)
    b=io.BytesIO(); im.save(b,'WEBP',quality=80,method=6)
    return 'data:image/webp;base64,'+base64.b64encode(b.getvalue()).decode()
kortit=[]
for n in range(1,19):
    if n in isannat:
        nimi=html.escape(isannat[n])
        kortit.append(f'<li class="k"><div class="kuva"><img src="{kuva(n)}" alt="Väylän {n} väyläisäntä: {nimi}" width="440" height="550"></div><div class="nro">VÄYLÄ {n}</div><div class="nimi">{nimi}</div></li>')
    else:
        aihe=f'V%C3%A4yl%C3%A4is%C3%A4nnyys%2C%20v%C3%A4yl%C3%A4%20{n}'
        kortit.append(f'<li class="k vapaa"><div class="laatikko"><div class="iso"><b>#{n}</b> VÄYLÄ</div><p class="t">Vapaana.<br>Logosi tähän?</p><a class="nappi" href="mailto:{POSTI}?subject={aihe}" target="_blank" rel="noopener">Ota yhteyttä</a></div></li>')
CSS="""*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:#111;color:#f9f9f9;font:16px/1.6 Comfortaa,system-ui,sans-serif;overflow:hidden}
a{color:#f5c500}
.sarake{width:260px;margin:0 auto;padding:12px 0 8px}
.lista{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:24px}
.k{height:393px}
.k.vapaa{height:118px}
.kuva{width:260px;height:325px;border-radius:10px;overflow:hidden;background:#181a18;box-shadow:0 8px 20px rgb(0 0 0/.5);margin-bottom:10px}
.kuva img{width:100%;height:100%;object-fit:cover;display:block}
.nro{font:700 13px/16px 'League Spartan',sans-serif;color:#f5c500;letter-spacing:.02em;height:16px}
.nimi{font-weight:700;font-size:15px;line-height:21px;height:42px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.laatikko{height:118px;border:2px dashed rgb(245 197 0/.55);border-radius:10px;background:radial-gradient(120% 120% at 50% 0%,#24261f,#141513 70%);display:grid;grid-template-columns:1fr auto;grid-template-rows:auto 1fr;gap:4px 10px;padding:14px 14px 12px;align-items:center}
.iso{font:800 24px/1 'League Spartan',sans-serif;grid-column:1/3}.iso b{color:#f5c500}
.t{margin:0;font-size:13px;line-height:18px;color:#b9bcb8}
.nappi{display:inline-block;padding:9px 14px;border-radius:999px;background:#f5c500;color:#111;font-weight:700;font-size:13px;line-height:1.3;text-decoration:none;white-space:nowrap}
.nappi:focus-visible{outline:3px solid #fff;outline-offset:3px}
.cta{margin-top:32px;height:150px;border-radius:14px;background:#1b1d19;padding:20px;text-align:center}
.cta h2{margin:0 0 6px;font:800 22px/1.1 'League Spartan',sans-serif}.cta p{margin:0 0 14px;color:#b9bcb8;font-size:14px;line-height:20px}
.js .k{opacity:0;transform:translateY(40px) scale(.97);transition:opacity .7s ease,transform .7s cubic-bezier(.2,.7,.2,1)}
.js .k.esiin{opacity:1;transform:none}
@media(prefers-reduced-motion:reduce){.js .k{opacity:1;transform:none;transition:none}}"""
JS="""{const d=document.documentElement,k=[...document.querySelectorAll('.k')];
if('IntersectionObserver' in window){d.classList.add('js');let kuuli=false;
const io=new IntersectionObserver(es=>{kuuli=true;for(const e of es)if(e.isIntersecting){e.target.classList.add('esiin');io.unobserve(e.target)}},{rootMargin:'0px 0px -12% 0px',threshold:.15});
k.forEach(x=>io.observe(x));setTimeout(()=>{if(!kuuli)k.forEach(x=>x.classList.add('esiin'))},2500)}}"""
out=f"""<!DOCTYPE html>
<html lang="fi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link href="https://fonts.googleapis.com/css2?family=Comfortaa:wght@400;700&family=League+Spartan:wght@700;800&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body><div class="sarake">
<ul class="lista" aria-label="Väyläisännät, väylät 1–18">
{chr(10).join(kortit)}
</ul>
<div class="cta"><h2>Kiinnostuitko paikasta?</h2><p>Vapaita väyliä on vielä jäljellä.</p><a class="nappi" href="mailto:{POSTI}" target="_blank" rel="noopener">{POSTI}</a></div>
</div><script>{JS}</script></body></html>
"""
def main():
    p=os.path.join(D,'upotuskoodi.html'); open(p,'w',encoding='utf-8').write(out); print(p, len(out.encode())//1024,'kt')
if __name__=='__main__':
    main()
