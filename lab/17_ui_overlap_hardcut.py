"""화면 시험: 이음매 종류(멈춘 구간 겹치기·하드컷)와 보간 길이 버튼 (lab/devserver.py 를 먼저 띄운다)."""
import asyncio, json
from playwright.async_api import async_playwright
D='/home/claude/work/ui/'
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch()
        pg=await b.new_page(viewport={'width':1040,'height':680})
        pg.on('pageerror', lambda e: print('PAGEERROR', e))
        await pg.goto('http://127.0.0.1:8765/index.html?dev'); await pg.wait_for_timeout(800)
        api=lambda name,*a: pg.evaluate(f"fetch('/api/{name}',{{method:'POST',body:JSON.stringify({json.dumps(list(a))})}}).then(r=>r.json())")
        await api('add_paths',[D+'scene9_cut1_1080.mp4',D+'scene9_cut2_1080.mp4',D+'scene9_cut3_1080.mp4']); await pg.wait_for_timeout(3000)
        await pg.click('#btnAnalyze')
        await pg.wait_for_function("document.querySelector('#btnAnalyze').textContent==='다시 찾기'", timeout=300000)
        await pg.wait_for_function("!document.querySelector('#preview').classList.contains('loading')", timeout=120000)
        await pg.evaluate("document.querySelector('.seam').scrollIntoView()")
        await pg.wait_for_timeout(300)
        await pg.screenshot(path=D+'21_seam1.png')
        await pg.evaluate("document.querySelector('.seam[data-seam=\"1\"]').scrollIntoView()")
        await pg.wait_for_timeout(300)
        await pg.screenshot(path=D+'22_seam2.png')
        # 이음매 1 보간 0.5초로
        await pg.click('.seam[data-seam="0"] button[data-len="0.5"]')
        await pg.wait_for_timeout(500)
        st=await api('state'); print('len', st['seams'][0]['morph_len'], st['seams'][1]['morph_len'], st['seams'][1]['hardcut'])
        # 이음매 2 하드컷 미리보기
        await pg.click('.seam[data-seam="1"] .cand[data-idx="0"]')
        await pg.wait_for_function("!document.querySelector('#preview').classList.contains('loading')", timeout=120000)
        await pg.evaluate("document.querySelector('#preview').scrollIntoView()")
        await pg.wait_for_timeout(1500)
        await pg.screenshot(path=D+'23_hc_preview.png')
        await b.close()
asyncio.run(main())
