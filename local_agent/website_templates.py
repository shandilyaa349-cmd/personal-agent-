"""Original bounded offline website templates and real Chromium acceptance."""
from __future__ import annotations
import base64,hashlib,html,json,re
from threading import BoundedSemaphore
from .engine import safe_text
from .browser_lab import _available,_browser_path

_SLOT=BoundedSemaphore(1)
THEMES={
    'modern':('#0b1320','#10283a','#eef8fc','#98b8c5','#4ee2b5','#142d3d'),
    'dark':('#100f20','#27223b','#f7f2ff','#bab1ce','#c3a7ff','#211d32'),
    'light':('#f8f5ed','#fffefd','#243229','#57705c','#11684e','#fffdf6'),
    'minimal':('#eff1f1','#ffffff','#222c30','#5a686b','#244d67','#ffffff'),
}
KINDS={'business','portfolio','catalog','landing'}

def _literal(value,limit):
    if not isinstance(value,str) or not 1<=len(value)<=limit or any(not c.isprintable() for c in value):raise ValueError('Invalid website text')
    value=safe_text(value)
    if len(value)>limit:raise ValueError('Website text too long')
    return value

def validate_spec(raw):
    fields={'name','kind','theme','headline','intro','cards','placeholders'}
    if not isinstance(raw,dict) or set(raw) not in (fields,fields|{'template_version'}):raise ValueError('Invalid website specification')
    if 'template_version' in raw and (type(raw['template_version']) is not int or raw['template_version']!=2):raise ValueError('Unsupported exact website template version')
    if raw['kind'] not in KINDS or raw['theme'] not in THEMES or type(raw['placeholders']) is not bool:raise ValueError('Invalid site type or theme')
    cards=raw['cards']
    if not isinstance(cards,list) or not 1<=len(cards)<=6:raise ValueError('Provide one to six cards')
    clean=[]
    for card in cards:
        if not isinstance(card,dict) or set(card)!={'category','title','description'}:raise ValueError('Invalid website card')
        category=_literal(card['category'],32)
        if category.casefold()=='all':raise ValueError('Reserved category name')
        clean.append({'category':category,'title':_literal(card['title'],70),'description':_literal(card['description'],200)})
    result={'name':_literal(raw['name'],70),'kind':raw['kind'],'theme':raw['theme'],'headline':_literal(raw['headline'],110),'intro':_literal(raw['intro'],250),'cards':clean,'placeholders':raw['placeholders']}
    if 'template_version' in raw:result['template_version']=raw['template_version']
    return result

_HEAD=re.compile(r'(?i)(?:create|build|make|update|fix)\s+(?:an?\s+)?(?:(modern|dark|light|minimal)\s+)?(?:(business|portfolio|catalog|landing)\s+)?website\s+for\s+(.+?)\s*\Z')
def parse_prompt(prompt):
    if not isinstance(prompt,str) or len(prompt)>3000:raise ValueError('Website prompt too long')
    clauses=[v.strip() for v in prompt.split(';')]
    m=_HEAD.fullmatch(clauses[0]) if clauses else None
    if not m:raise ValueError('Use: Build a modern business website for NAME; headline: TEXT; card: CATEGORY | TITLE | DESCRIPTION')
    theme,kind,name=m.groups();name=_literal(name,70)
    data={'name':name,'kind':(kind or 'business').lower(),'theme':(theme or 'modern').lower(),'headline':None,'intro':None,'cards':[],'placeholders':False,'template_version':2}
    for clause in clauses[1:]:
        if not clause:continue
        key,sep,val=clause.partition(':');key=key.strip().lower();val=val.strip()
        if not sep:raise ValueError('Use explicit headline:, intro: or card: clauses')
        if key in ('headline','intro') and data[key] is None:data[key]=val
        elif key=='card':
            parts=[v.strip() for v in val.split('|')]
            if len(parts)!=3:raise ValueError('Each card uses CATEGORY | TITLE | DESCRIPTION')
            data['cards'].append(dict(zip(('category','title','description'),parts)))
        else:raise ValueError('Unsupported or repeated website clause')
    if data['headline'] is None:data['headline']='Discover '+name;data['placeholders']=True
    if data['intro'] is None:data['intro']='Preview this original offline website. Replace the sample content with your own details.';data['placeholders']=True
    if not data['cards']:
        data['cards']=[{'category':'Overview','title':'About '+name,'description':'Sample content: add your own introduction.'},{'category':'Highlights','title':'Featured work','description':'Sample content: add your own products, services or projects.'},{'category':'Highlights','title':'Next steps','description':'Sample content: add your own details. No submission or external service is enabled.'}];data['placeholders']=True
        data['cards'][0]['title']=('About '+name)[:70]
    return validate_spec(data)

_SCRIPT="""'use strict';const search=document.getElementById('search'),category=document.getElementById('category'),status=document.getElementById('status'),cards=Array.from(document.querySelectorAll('[data-card]'));function apply(){const query=search.value.trim().toLowerCase(),selected=category.value;let count=0;for(const card of cards){const show=(selected==='all'||card.dataset.category===selected)&&card.dataset.search.toLowerCase().includes(query);card.hidden=!show;if(show)count++;}status.textContent=count===0?'No matches':count+' of '+cards.length+' shown';}search.addEventListener('input',apply);category.addEventListener('change',apply);document.getElementById('reset').addEventListener('click',()=>{search.value='';category.value='all';apply();});apply();"""

def _css_v1(theme):
    bg,panel,text,muted,accent,card=THEMES[theme]
    return f""":root{{color-scheme:{'light' if theme in ('light','minimal') else 'dark'};--bg:{bg};--panel:{panel};--text:{text};--muted:{muted};--accent:{accent};--card:{card}}}*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}body{{margin:0;background:var(--bg);color:var(--text);font:16px/1.55 system-ui,sans-serif}}.wrap{{max-width:1120px;margin:auto;padding:0 24px}}header{{border-bottom:1px solid color-mix(in srgb,var(--muted) 28%,transparent)}}nav{{min-height:78px;display:flex;align-items:center;justify-content:space-between;gap:18px}}.brand{{font-weight:750;letter-spacing:-.02em}}nav a{{color:var(--muted);text-decoration:none;font-size:14px}}.hero{{padding:70px 0 50px}}.hero-inner{{border-radius:24px;padding:48px;background:linear-gradient(125deg,var(--panel),var(--card));border:1px solid color-mix(in srgb,var(--muted) 20%,transparent)}}.eyebrow{{text-transform:uppercase;letter-spacing:.14em;color:var(--accent);font-size:12px;font-weight:700}}h1{{font-size:clamp(32px,6vw,60px);line-height:1.05;letter-spacing:-.04em;max-width:850px;margin:14px 0}}.intro{{color:var(--muted);max-width:710px;font-size:18px}}.section{{padding:22px 0 60px}}.section h2{{font-size:30px;letter-spacing:-.03em;margin:0 0 16px}}.controls{{display:grid;grid-template-columns:minmax(0,1fr) minmax(150px,240px) auto;gap:12px;align-items:end}}label{{display:block;font-size:13px;color:var(--muted);font-weight:650;margin-bottom:4px}}input,select,button{{min-height:44px;border:1px solid color-mix(in srgb,var(--muted) 35%,transparent);border-radius:10px;background:var(--panel);color:var(--text);padding:9px 12px;font:inherit;width:100%}}button{{cursor:pointer;color:var(--bg);background:var(--accent);font-weight:700}}button:focus-visible,input:focus-visible,select:focus-visible,a:focus-visible{{outline:3px solid var(--accent);outline-offset:3px}}#status{{color:var(--muted);font-size:14px;min-height:24px;margin:14px 0}}.grid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}}article{{min-width:0;padding:23px;border-radius:18px;background:var(--card);border:1px solid color-mix(in srgb,var(--muted) 20%,transparent);overflow-wrap:anywhere}}article[hidden]{{display:none}}.category{{display:inline-block;font-size:12px;font-weight:700;color:var(--accent);margin:0}}article h3{{margin:12px 0 6px;font-size:21px;line-height:1.2}}article p{{color:var(--muted);margin:0}}footer{{border-top:1px solid color-mix(in srgb,var(--muted) 25%,transparent);padding:26px 0;color:var(--muted);font-size:13px}}@media(max-width:700px){{.wrap{{padding:0 16px}}.hero{{padding:32px 0 22px}}.hero-inner{{padding:25px}}.controls{{grid-template-columns:1fr}}.grid{{grid-template-columns:1fr}}.intro{{font-size:16px}}}}@media(prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}}}"""

def _css(theme,version=1):
    original=_css_v1(theme)
    # Real mobile overflow regression: literal unbroken headings/brand text
    # exceeded the 390px viewport. Retain exact v1 bytes for historical
    # verified artifacts; generate v2 with bounded wrapping and flexible cards.
    if version==1:return original
    if version!=2:raise ValueError('Unsupported template version')
    return original+".brand,h1,.intro,footer{overflow-wrap:anywhere;min-width:0}nav a{flex-shrink:0}input,select,button{min-width:0}.grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr))}"


def csp(spec):
    hashes=[base64.b64encode(hashlib.sha256(x.encode()).digest()).decode() for x in (_SCRIPT,_css(spec['theme'],spec.get('template_version',1)))]
    return "default-src 'none'; script-src 'sha256-"+hashes[0]+"'; style-src 'sha256-"+hashes[1]+"'; connect-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'; frame-src 'none'; worker-src 'none'"

def artifact(spec):
    s=validate_spec(spec);e=html.escape;categories=list(dict.fromkeys(c['category'] for c in s['cards']));kind=s['kind'];version=s.get('template_version',1);version_attr=' data-template-version="2"' if version==2 else ''
    options="<option value='all'>All categories</option>"+''.join(f'<option value="{e(c,quote=True)}">{e(c)}</option>' for c in categories)
    cards=[]
    for i,c in enumerate(s['cards']):
        search=' '.join((c['category'],c['title'],c['description']))
        cards.append(f'<article data-card="{i}" data-category="{e(c["category"],quote=True)}" data-search="{e(search,quote=True)}"><span class="category">{e(c["category"])}</span><h3>{e(c["title"])}</h3><p>{e(c["description"])}</p></article>')
    return (f'<!doctype html><html lang="en" data-theme="{s["theme"]}" data-kind="{kind}"{version_attr}><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="{e(csp(s),quote=True)}"><title>{e(s["name"])}</title><style>{_css(s["theme"],version)}</style></head><body><header><nav class="wrap"><span class="brand" id="brand">{e(s["name"])}</span><a href="#explore">Explore</a></nav></header><main class="wrap"><section class="hero"><div class="hero-inner"><p class="eyebrow">{e(kind)} • offline website</p><h1 id="headline">{e(s["headline"])}</h1><p class="intro" id="intro">{e(s["intro"])}</p></div></section><section class="section" id="explore"><h2>Explore</h2><div class="controls"><div><label for="search">Search cards</label><input id="search" type="search" placeholder="Find a card" autocomplete="off"></div><div><label for="category">Category</label><select id="category">{options}</select></div><button id="reset" type="button">Reset filters</button></div><p id="status" role="status" aria-live="polite"></p><div class="grid">{"".join(cards)}</div></section></main><footer><div class="wrap">{e(s["name"])} • Offline generated preview. No accounts, submissions, payments or network services.</div></footer><script>{_SCRIPT}</script></body></html>').encode('utf-8')

def observed_spec(spec):
    return {k:spec[k] for k in ('name','kind','theme','headline','intro','cards','template_version') if k in spec}

def _vectors(spec):
    cards=spec['cards'];query=cards[0]['title'].lower();category=cards[0]['category'];missing='zzzz-no-generated-match-9f3a';
    while any(missing in ' '.join(c.values()).lower() for c in cards):missing+='x'
    return [{'action':'initial','visible':len(cards)}, {'action':'search','value':query,'visible':sum(query in ' '.join(c.values()).lower() for c in cards)}, {'action':'no_match','value':missing,'visible':0},{'action':'reset','visible':len(cards)},{'action':'category','value':category,'visible':sum(c['category']==category for c in cards)},{'action':'reset','visible':len(cards)}]

def verify_receipt(spec,data,receipt,desired=None):
    if not isinstance(receipt,dict) or receipt.get('test')!='passed' or receipt.get('artifact_sha256')!=hashlib.sha256(data).hexdigest() or receipt.get('observed')!=observed_spec(spec) or receipt.get('vectors')!=_vectors(spec) or receipt.get('network_requests')!=0 or receipt.get('responsive') is not True or receipt.get('browser_rendered') is not True or receipt.get('requirement_match')!=(observed_spec(spec)==observed_spec(desired or spec)):raise ValueError('Website browser receipt mismatch')
    if receipt.get('screenshot_sha256') is not None and not re.fullmatch('[a-f0-9]{64}',receipt['screenshot_sha256']):raise ValueError('Invalid screenshot receipt')


def accept(spec,data,active,desired=None,capture=False):
    spec=validate_spec(spec);desired=validate_spec(desired) if desired is not None else spec
    if data!=artifact(spec):raise ValueError('Only exact generated offline website can run')
    if not _available():raise OSError('Optional local Chromium unavailable')
    if not _SLOT.acquire(blocking=False):raise OSError('Website acceptance busy')
    try:
        from playwright.sync_api import sync_playwright,Error
        with sync_playwright() as pw:
            active();browser=pw.chromium.launch(executable_path=_browser_path(),timeout=8000,proxy={'server':'http://127.0.0.1:1'},args=['--proxy-bypass-list=<-loopback>','--disable-background-networking'])
            try:
                ctx=browser.new_context(viewport={'width':1280,'height':900},service_workers='block',accept_downloads=False);ctx.set_default_timeout(3000)
                requests=[];errors=[]
                def deny(route):requests.append(1);route.abort()
                ctx.route('**/*',deny)
                if not hasattr(ctx,'route_web_socket'):raise OSError('Browser socket block unavailable')
                ctx.route_web_socket('**/*',lambda ws:(requests.append(1),ws.close()))
                page=ctx.new_page();page.on('pageerror',lambda _:errors.append(1));page.set_content(data.decode('utf-8'),wait_until='domcontentloaded')
                observed={'name':page.locator('#brand').text_content(),'headline':page.locator('#headline').text_content(),'intro':page.locator('#intro').text_content(),'theme':page.locator('html').get_attribute('data-theme'),'kind':page.locator('html').get_attribute('data-kind'),'cards':[]}
                marker=page.locator('html').get_attribute('data-template-version')
                if marker is not None:observed['template_version']=int(marker)
                for card in page.locator('[data-card]').all():observed['cards'].append({'category':card.locator('.category').text_content(),'title':card.locator('h3').text_content(),'description':card.locator('p').text_content()})
                if observed!=observed_spec(spec) or page.title()!=spec['name']:raise OSError('Rendered website content mismatch')
                vectors=_vectors(spec)
                for v in vectors:
                    active();action=v['action']
                    if action in ('search','no_match'):page.locator('#search').fill(v['value'])
                    elif action=='category':page.locator('#category').select_option(v['value'])
                    elif action=='reset':page.locator('#reset').click()
                    found=page.locator('[data-card]:visible').count();status=page.locator('#status').inner_text();expected='No matches' if v['visible']==0 else f"{v['visible']} of {len(spec['cards'])} shown"
                    if found!=v['visible'] or status!=expected:raise OSError('Rendered filter behavior mismatch')
                active();desktop=page.evaluate('document.documentElement.scrollWidth <= innerWidth');page.set_viewport_size({'width':390,'height':844});mobile=page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                page.set_viewport_size({'width':1280,'height':900});image=page.screenshot(full_page=True,timeout=5000) if capture else None
                if image is not None and (len(image)>1500000 or not image.startswith(b'\x89PNG\r\n\x1a\n')):raise OSError('Invalid screenshot')
                if requests or errors or len(ctx.pages)!=1 or page.url!='about:blank' or not (desktop and mobile):raise OSError('Website render/network invariant failed')
                receipt={'test':'passed','browser_rendered':True,'artifact_sha256':hashlib.sha256(data).hexdigest(),'observed':observed,'vectors':vectors,'network_requests':0,'responsive':True,'requirement_match':observed==observed_spec(desired),'screenshot_sha256':hashlib.sha256(image).hexdigest() if image else None}
                verify_receipt(spec,data,receipt,desired)
            finally:browser.close()
        active();return receipt,image
    except Error:raise OSError('Website Chromium acceptance did not complete') from None
    finally:_SLOT.release()
