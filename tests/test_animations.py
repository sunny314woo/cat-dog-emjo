from io import BytesIO
import asyncio
import hashlib
import json
from zipfile import ZipFile

import httpx
from PIL import Image, ImageDraw, ImageSequence

from server.animations import ANIMATION_ZIP, export_animation
from server.imaging import transparent_gif_frame
from server.main import create_app
from server.providers import Providers
from server.scene_packs import SCENES
from server.settings import Settings
from server.store import DemoStore


def test_animation_batch_uses_each_sticker_and_resumes_without_repeating_finished_cells(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','test-key')
    settings = Settings(mode='test',image_provider='openai',data_dir=tmp_path,
                        public_url='http://127.0.0.1:4174/sticker')
    store = DemoStore()
    app = create_app(settings,store,start_worker=False)
    service = app.state.service
    cookie,session = service.session()
    jid = 'test-animation'
    directory = tmp_path/'jobs'/jid
    directory.mkdir(parents=True)
    (directory/'stickers.zip').touch()
    sources = [f'static-{index}'.encode() for index in range(1,10)]
    for index,source in enumerate(sources,1):
        (directory/f'sticker-{index}.png').write_bytes(source)
    with store.transaction() as tx:
        tx.put('jobs',jid,{'id':jid,'state':'READY','unlocked':True,'session_id':session['id'],
                          'created':0,'scene':{'id':'work','name':'工作'},'cells':SCENES['work'].cells(),
                          'captions':False})
    frames = []
    for x in (50,90,70):
        frame = Image.new('RGBA',(512,512))
        ImageDraw.Draw(frame).ellipse((x,60,x+385,455),fill=(255,185,130,255))
        frames.append(transparent_gif_frame(frame))
    raw = BytesIO()
    frames[0].save(raw,format='GIF',save_all=True,append_images=frames[1:],duration=[100,120,160],loop=0,
                   transparency=255,background=255,disposal=2,optimize=False)
    calls = []

    def request(provider, form, files):
        assert form['output_format']=='gif' and form['frame_count']=='10' and form['size']=='768x768'
        assert len(files)==1 and files[0][1][2]=='image/png'
        source = files[0][1][1]
        if source==sources[0]:
            assert '耳根轻轻转向前方，两眼一起缓慢眨一下' in form['prompt']
        calls.append(source)
        if source==sources[1] and calls.count(source)==1:
            return b'invalid-gif'
        return raw.getvalue()

    monkeypatch.setattr(Providers,'_request_openai_edit',request)
    prefix = settings.api_prefix
    route = prefix+f'/generations/{jid}/animations'

    async def scenario():
        local = httpx.ASGITransport(app=app,client=('127.0.0.1',10000))
        async with httpx.AsyncClient(transport=local,base_url='http://127.0.0.1:4174') as browser:
            assert (await browser.get(route)).status_code==404
            browser.cookies.set('emjo_image_test_openai_session',cookie)
            assert (await browser.post(route,json={})).status_code==200
            assert (await browser.post(route,json={})).status_code==200
            while service.animations.work_once():
                pass
            assert calls==sources
            status = (await browser.get(route)).json()
            assert status['ready']==8 and status['cells'][1]['state']=='FAILED'
            assert status['cells'][0]['hd_size']==[512,512] and status['cells'][1]['hd_size'] is None
            assert (await browser.get(route+'/sticker-02-hd.gif')).status_code==404
            hd = await browser.get(route+'/sticker-01-hd.gif')
            assert hd.status_code==200 and hd.content==raw.getvalue()
            assert (await browser.get(route+'/'+ANIMATION_ZIP)).status_code==404
            assert (await browser.post(route,json={'retry':True})).status_code==200
            assert service.animations.work_once() and not service.animations.work_once()
            assert calls==sources+[sources[1]]
            assert (await browser.get(route)).json()['ready']==9
            archive = await browser.get(route+'/'+ANIMATION_ZIP)
            assert archive.status_code==200
            archive_route=prefix+f'/image-test/archive/{jid}/'+ANIMATION_ZIP
            assert (await browser.get(archive_route)).content==archive.content
            with ZipFile(BytesIO(archive.content)) as zipped:
                assert len([name for name in zipped.namelist() if name.endswith('.gif')])==9
                with Image.open(BytesIO(zipped.read('02-我来跟进.gif'))) as gif:
                    assert gif.n_frames==3 and gif.size==(240,240) and gif.info['loop']==0
                    assert [frame.info['duration'] for frame in ImageSequence.Iterator(gif)]==[100,120,160]
                    assert all(frame.convert('RGBA').getchannel('A').getextrema()==(0,255)
                               for frame in ImageSequence.Iterator(gif))
            receipt=json.loads((directory/'animations'/'02.json').read_text())
            assert receipt['source_sha256']==hashlib.sha256(sources[1]).hexdigest()
            assert list((directory/'animations').glob('02-provider-rejected-*.gif'))
            assert (await browser.get(route+'/02-provider.gif')).status_code==404

    asyncio.run(scenario())


def test_captioned_native_animation_keeps_size_loop_and_source_timing(tmp_path, monkeypatch):
    def caption(image, label):
        assert label=='确认'
        ImageDraw.Draw(image).rectangle((165,440,345,460),fill=(201,70,20,255))

    monkeypatch.setattr('server.animations.add_caption',caption)
    frames=[]
    for x in (80,110,90):
        image=Image.new('RGBA',(768,768))
        ImageDraw.Draw(image).rectangle((x,110,x+540,470),fill=(230,145,90,255))
        frames.append(transparent_gif_frame(image))
    raw=BytesIO()
    durations=[120,100,140]
    frames[0].save(raw,format='GIF',save_all=True,append_images=frames[1:],duration=durations,
                   loop=0,transparency=255,background=255,disposal=2,optimize=False)
    for native,size in ((True,768),(False,240)):
        result=tmp_path/f'{size}.gif'
        assert export_animation(raw.getvalue(),'确认',result,native=native)==3
        with Image.open(result) as gif:
            assert gif.size==(size,size) and gif.info['loop']==0
            assert [frame.info['duration'] for frame in ImageSequence.Iterator(gif)]==durations
            for frame in ImageSequence.Iterator(gif):
                rgba=frame.convert('RGBA')
                assert rgba.getpixel((size//2,round(size*450/512)))[:3]==(201,70,20)
                assert rgba.getpixel((0,0))[3]==0
