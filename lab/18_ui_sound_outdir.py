"""화면 시험: 미리보기 소리(켜기·끄기, 화면과 맞춤, 느린 재생에서 꺼짐)와 저장 폴더(기억, 없어졌을 때 다시 고르기). NOFRAMECAT_HOME 을 임시 폴더로 두고 lab/devserver.py 를 먼저 띄운다."""
import asyncio, json, os, glob, shutil
from playwright.async_api import async_playwright
D='/home/claude/work/ui/'
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(args=['--autoplay-policy=no-user-gesture-required'])
        pg=await b.new_page(viewport={'width':1040,'height':680})
        pg.on('pageerror', lambda e: print('PAGEERROR', e))
        await pg.goto('http://127.0.0.1:8765/index.html?dev'); await pg.wait_for_timeout(800)
        api=lambda name,*a: pg.evaluate(f"fetch('/api/{name}',{{method:'POST',body:JSON.stringify({json.dumps(list(a))})}}).then(r=>r.json())")
        await api('add_paths',[D+'scene8_cut3_1080.mp4',D+'scene_cut4_1080.mp4']); await pg.wait_for_timeout(3000)
        await pg.click('#btnAnalyze')
        await pg.wait_for_function("document.querySelector('#btnAnalyze').textContent==='다시 찾기'", timeout=300000)
        await pg.wait_for_function("!document.querySelector('#preview').classList.contains('loading')", timeout=120000)
        await pg.wait_for_timeout(500)
        print('sound btn', await pg.evaluate("[document.querySelector('#pvSound').disabled, document.querySelector('#pvSound').getAttribute('aria-pressed'), document.querySelector('#pvAudio').src.length, document.querySelector('#pvAudio').canPlayType('audio/wav')]"))
        print('audio paused (sound off)', await pg.evaluate("document.querySelector('#pvAudio').paused"))
        await pg.click('#pvSound'); await pg.wait_for_timeout(1500)
        r=await pg.evaluate("(()=>{const a=document.querySelector('#pvAudio');return [a.paused, a.currentTime.toFixed(2)]})()")
        print('after sound on: paused, t', r)
        # 동기 확인: 오디오 시각과 프레임 시각 차이를 여러 번
        diffs=[]
        for _ in range(6):
            await pg.wait_for_timeout(250)
            diffs.append(await pg.evaluate("(()=>{const a=document.querySelector('#pvAudio');const img=document.querySelector('#pvPos').style.width;return [a.paused,a.currentTime.toFixed(2), img]})()"))
        print('sync samples', diffs)
        await pg.click('#pvSpeed button[data-speed="0.5"]'); await pg.wait_for_timeout(600)
        print('slow: paused', await pg.evaluate("document.querySelector('#pvAudio').paused"), await pg.get_attribute('#pvSound','title'))
        await pg.click('#pvSpeed button[data-speed="1"]')
        await pg.evaluate("document.querySelector('#outDir').scrollIntoView()"); await pg.wait_for_timeout(300)
        await pg.screenshot(path=D+'31_outdir_default.png')
        await pg.evaluate("document.querySelector('#preview').scrollIntoView()"); await pg.wait_for_timeout(300)
        await pg.screenshot(path=D+'32_preview_sound.png')
        print('set_out_dir', await api('set_out_dir','/tmp/outA'))
        await pg.wait_for_timeout(500)
        print('settings', open('/tmp/nfchome/settings.json').read())
        await pg.evaluate("document.querySelector('#outDir').scrollIntoView()"); await pg.wait_for_timeout(300)
        await pg.screenshot(path=D+'33_outdir_set.png')
        await pg.click('#btnRender')
        await pg.wait_for_function("document.querySelector('#result').dataset.mode==='done'", timeout=900000)
        print('saved', glob.glob('/tmp/outA/*'))
        # 폴더가 없어진 경우
        shutil.rmtree('/tmp/outA')
        print('render with missing dir ->', await api('render'))
        await pg.wait_for_timeout(500)
        print('toast', await pg.text_content('#toast'))
        await b.close()
asyncio.run(main())
