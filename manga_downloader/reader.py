from html import escape
from pathlib import Path
from urllib.parse import quote


def write_reader(folder: Path, title: str, files: list[str]) -> None:
    images = "\n".join(
        f'<img src="{quote(name)}" alt="第 {i} 頁" loading="lazy">'
        for i, name in enumerate(files, 1))
    page = '''<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title><style>
body{margin:0;background:#181b20;color:#eee;font:16px system-ui}
header{position:sticky;top:0;background:#252b32ed;padding:12px;display:flex;
gap:14px;align-items:center;flex-wrap:wrap;z-index:1}a{color:#9cd6ff}
main{width:min(100%,900px);margin:auto}img{display:block;width:100%;height:auto}
button,input{cursor:pointer}h1{font-size:15px;margin:0}button{padding:6px 12px}
</style><header><h1>__TITLE__</h1>
<label>寬度 <input id="width" type="range" min="360" max="1600" value="900"></label>
<label>速度 <input id="speed" type="range" min="10" max="200" value="45"></label>
<button id="toggle">自動捲動</button><a href="../index.html">章節目錄</a></header>
<main>__IMAGES__</main><script>
const main=document.querySelector('main'),btn=document.querySelector('#toggle');
document.querySelector('#width').oninput=e=>main.style.width=`min(100%,${e.target.value}px)`;
let running=false,last=0,position=0;
btn.onclick=()=>{running=!running;position=window.scrollY;last=0;
btn.textContent=running?'暫停捲動':'自動捲動'};
function tick(t){if(running&&last){position+=Math.min(t-last,100)*
document.querySelector('#speed').value/1000;window.scrollTo(0,position);
if(window.scrollY+innerHeight>=document.documentElement.scrollHeight-1){
running=false;btn.textContent='自動捲動'}}last=t;requestAnimationFrame(tick)}
window.addEventListener('wheel',()=>{position=window.scrollY},{passive:true});
window.addEventListener('keydown',e=>{if(e.code==='Space'&&e.target.tagName!=='INPUT'){
e.preventDefault();btn.click()}});requestAnimationFrame(tick);
</script></html>'''
    (folder / "reader.html").write_text(
        page.replace("__TITLE__", escape(title)).replace("__IMAGES__", images), encoding="utf-8")


def write_index(folder: Path, title: str) -> None:
    links = []
    for reader in sorted(folder.glob("*/reader.html")):
        label = reader.parent.name
        links.append(f'<li><a href="{quote(label)}/reader.html">{escape(label)}</a></li>')
    (folder / "index.html").write_text(
        '<!doctype html><html lang="zh-Hant"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<style>body{max-width:900px;margin:40px auto;padding:20px;background:#181b20;'
        'color:#eee;font:18px system-ui}a{color:#9cd6ff}li{margin:14px}</style>'
        f'<title>{escape(title)}</title><h1>{escape(title)}</h1><ol>{"".join(links)}</ol></html>',
        encoding="utf-8")
