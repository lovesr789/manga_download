"""Optional browser check: python tests/check_reader_browser.py (uses local Edge)."""
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from manga_downloader.reader import write_reader


CHECK = r"""
<script>
window.addEventListener('load',()=>{
 const results=[];
 function check(ok,name){if(!ok)throw new Error(name);results.push(name)}
 try{
  show(0);check(index===0 && images[0].classList.contains('active'),'initial page');
  check($('prev').disabled && !$('next').disabled,'navigation bounds');
  $('next').click();check(index===1,'next');
  $('prev').click();check(index===0,'previous');
  $('interval').value=1;$('play').click();
  let t=100;tick(t);for(let j=0;j<10;j++){t+=100;tick(t)}
  check(index===1 && running,'timed advance');
  // Eager fixture images are decoded before testing the next timer interval.
  loading=false;
  for(let j=0;j<10;j++){t+=100;tick(t)}
  check(index===2 && running,'last page displayed');loading=false;
  for(let j=0;j<10;j++){t+=100;tick(t)}
  check(!running && index===2,'stops at end');
  $('play').click();check(index===0 && running,'replay');
  document.dispatchEvent(new KeyboardEvent('keydown',{code:'Space',bubbles:true}));
  check(!running,'space pauses');
  document.dispatchEvent(new KeyboardEvent('keydown',{code:'ArrowRight',bubbles:true}));
  check(index===1,'arrow navigation');
  $('mode').value='scroll';$('mode').onchange();
  check(!document.body.classList.contains('paged') && !$('speedControl').hidden,'scroll mode');
  $('mode').value='paged';$('mode').onchange();
  check(document.body.classList.contains('paged') && $('speedControl').hidden,'page mode');
  document.body.dataset.test='PASS: '+results.join(', ');
 }catch(e){document.body.dataset.test='FAIL: '+e.message}
});
</script>
"""


def main():
    browser = Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
    with tempfile.TemporaryDirectory(prefix='manga-reader-check-') as temp:
        root = Path(temp)
        names = []
        for i in range(3):
            name = f'{i}.svg'
            (root / name).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="600">'
                f'<rect width="400" height="600" fill="#{i+2}34567"/></svg>', encoding='utf-8')
            names.append(name)
        write_reader(root, 'Reader test', names)
        page = root / 'reader.html'
        source = page.read_text(encoding='utf-8').replace('loading="lazy"', 'loading="eager"')
        source = source.replace('<script>', '<script>window.requestAnimationFrame=()=>{};</script><script>', 1)
        page.write_text(source + CHECK, encoding='utf-8')
        result = subprocess.run([
            str(browser), '--headless', '--disable-gpu', '--no-first-run',
            '--no-default-browser-check', f'--user-data-dir={root / "profile"}',
            '--dump-dom', '--virtual-time-budget=2000', page.as_uri()],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=45)
        import re
        match = re.search(r'data-test="([^"]+)"', result.stdout)
        if not match:
            raise RuntimeError(result.stderr[-2000:] or 'Browser returned no test result')
        print(match.group(1))
        if not match.group(1).startswith('PASS:'):
            raise SystemExit(1)


if __name__ == '__main__':
    main()
