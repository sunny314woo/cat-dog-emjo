import base64
import asyncio
from types import SimpleNamespace
import uuid
from zipfile import ZipFile
from io import BytesIO

import httpx
import pytest

from server.providers import ProviderError, Providers, image_error
from server.main import create_app
from server.expressive_prompts import EXPRESSIVE_PACK_VERSION, EXPRESSIVE_PREVIEW_VERSION, STYLES
from server.scene_packs import SCENES
from server.settings import ROOT, Settings
from server.store import DemoStore


@pytest.mark.parametrize('count', [1, 2])
def test_flash_reference_request_and_single_output(monkeypatch, count):
    monkeypatch.setenv('VOLCENGINE_API_KEY', 'test-key')
    monkeypatch.setenv('VOLCENGINE_MODEL_ID', 'doubao-seedream-5-0-flash-260915')
    monkeypatch.setenv('VOLCENGINE_FINAL_SIZE', '2K')
    monkeypatch.setenv('VOLCENGINE_BASE_URL', 'https://ark.cn-beijing.volces.com/api/v3')
    photos = [b'original-photo-one', b'original-photo-two']

    def post(self, url, *, headers, json):
        assert url.endswith('/images/generations')
        assert 'sequential_image_generation' not in json
        assert json['model'] == 'doubao-seedream-5-0-flash-260915'
        assert [base64.b64decode(p.split(',', 1)[1]) for p in json['image']] == photos
        assert json['size'] == '2K'
        return httpx.Response(200, json={'data': [
            {'b64_json': base64.b64encode(b'generated-grid').decode()}
            for _ in range(count)
        ]})

    monkeypatch.setattr(httpx.Client, 'post', post)
    provider = Providers(SimpleNamespace(mode='live'))
    if count == 1:
        assert provider.generate('nine-cell grid', photos) == b'generated-grid'
    else:
        with pytest.raises(ProviderError, match='单张有效母图'):
            provider.generate('nine-cell grid', photos)


@pytest.mark.parametrize('upstream,expected', [
    ('QuotaExceeded','image_quota_exceeded'),
    ('SetLimitExceeded','image_spending_limit'),
    ('ModelAccountIpmRateLimitExceeded','image_rate_limited'),
    ('ServerOverloaded','image_capacity_failed'),
])
def test_429_diagnostics_exclude_upstream_private_message(monkeypatch, upstream, expected):
    monkeypatch.setenv('VOLCENGINE_API_KEY','private-test-key')
    response=httpx.Response(429,headers={'x-request-id':'req-123'},json={
        'error':{'code':upstream,'message':'private-test-key personal-photo-base64 otp-123456'}})
    error=image_error(response)
    assert error.code==expected
    assert error.diagnostics=={'status':429,'upstream_code':upstream,'request_id':'req-123'}
    assert 'private-test-key' not in str(error)
    assert 'personal-photo' not in str(error.diagnostics)


def test_invalid_error_body_and_sensitive_identifier_are_not_logged(monkeypatch):
    monkeypatch.setenv('VOLCENGINE_API_KEY','private-test-key')
    error=image_error(httpx.Response(429,headers={'x-request-id':'private-test-key'},content=b'not-json'))
    assert error.diagnostics=={'status':429,'upstream_code':None,'request_id':None}
    assert image_error(httpx.Response(429,json={'error':[]})).code=='image_rate_limited'


def test_local_openai_uses_two_edits_and_delivers_without_checkout(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'fake-local-key')
    monkeypatch.setenv('OPENAI_IMAGE_MODEL', 'gpt-image-2.6-flare')
    monkeypatch.setenv('PADDLE_CLIENT_TOKEN', 'must-not-be-published')
    settings = Settings(mode='test', image_provider='openai', data_dir=tmp_path,
                        public_url='http://127.0.0.1:4174/sticker')
    store = DemoStore()
    app = create_app(settings, store, start_worker=False)
    service = app.state.service
    calls = []

    def edit(client, url, *, headers, data, files):
        assert url == 'https://api.openai.com/v1/images/edits'
        assert headers == {'Authorization': 'Bearer fake-local-key'}
        assert all(key == 'image[]' and part[2] == 'image/jpeg' for key, part in files)
        assert data['model'] == 'gpt-image-2.6-flare'
        assert (data['n'], data['output_format']) == ('1', 'png')
        calls.append((data, [part[1] for _, part in files]))
        asset = 'cat-styles.png' if data['background'] == 'opaque' else 'cat-grid.png'
        return httpx.Response(200, json={
            'data': [{'b64_json': base64.b64encode((ROOT/'assets'/asset).read_bytes()).decode()}],
            'usage': {'input_tokens_details': {'text_tokens': 100, 'image_tokens': 200},
                      'output_tokens_details': {'image_tokens': 300}, 'output_tokens': 310},
        })

    monkeypatch.setattr(httpx.Client, 'post', edit)
    prefix = settings.api_prefix
    photo = (ROOT/'assets/cat-photo.png').read_bytes()

    async def scenario():
        local = httpx.ASGITransport(app=app, client=('127.0.0.1', 10000))
        async with httpx.AsyncClient(transport=local, base_url='http://127.0.0.1:4174') as browser:
            catalog = (await browser.get(prefix+'/catalog')).json()
            assert catalog['image_test']['provider'] == 'openai'
            assert catalog['pack_prompt_version'] == EXPRESSIVE_PACK_VERSION
            assert [s['id'] for s in catalog['styles']] == list(STYLES)
            assert [s['id'] for s in catalog['scenes']] == ['work', 'social', 'study']
            assert not catalog['paddle']['clientToken'] and not catalog['generation_requires_email']
            assert (await browser.get(prefix+'/catalog', headers={'Host':'other.test'})).status_code == 403
            assert (await browser.post(prefix+'/checkout', json={'product':'PACK_1'})).status_code == 403
            assert (await browser.post(prefix+'/webhooks/paddle')).status_code == 404
            request_id = str(uuid.uuid4())
            path = prefix+'/style-previews'
            files = {'photos': ('photo.png', photo, 'image/png')}
            upload = {'request_id':request_id, 'scene_id':'work', 'pet_framing':'head'}
            assert (await browser.post(path, data={**upload,'scene_id':'other'}, files=files)).status_code == 400
            assert (await browser.post(path, data={**upload,'pet_framing':'other'}, files=files)).status_code == 400
            first = (await browser.post(path, data=upload, files=files)).json()
            jid = first['id']
            assert first['scene'] == {'id':'work','name':'工作'}
            assert first['pet_framing'] == 'head'
            assert (await browser.post(path, data=upload, files=files)).json()['id'] == jid
            assert (await browser.post(path, data={**upload,'scene_id':'study'}, files=files)).status_code == 409
            assert (await browser.post(path, data={'request_id':request_id,'scene_id':'work'}, files=files)).status_code == 409
            assert service.work_once()
            job_url = prefix+'/generations/'+jid
            preview = (await browser.get(job_url)).json()
            assert preview['state'] == 'STYLE_READY'
            assert preview['prompt_version'] == EXPRESSIVE_PREVIEW_VERSION
            assert [s['id'] for s in preview['preview_styles']] == list(STYLES)
            folder = tmp_path/'jobs'/jid
            source = (folder/'input-1.jpg').read_bytes()
            chosen = (folder/'style-reference-4.jpg').read_bytes()
            # Restart with Ark selected after the first stage. This work still uses its saved OpenAI settings.
            settings.image_provider = 'volcengine'
            service.providers = Providers(settings)
            choose = await browser.post(job_url+'/style', json={'style':'photo_real_cutout'})
            assert choose.json()['state'] == 'QUEUED'
            assert service.work_once()
            assert not service.work_once()
            result = (await browser.get(job_url)).json()
            assert result['state'] == 'READY' and result['unlocked'] and not result['free'] and not result['demo']
            assert result['prompt_version'] == EXPRESSIVE_PACK_VERSION
            assert result['pet_framing'] == 'head'
            assert result['cells'] == SCENES['work'].cells()
            assert result['image_usage'] == dict.fromkeys(('preview','final'),
                                                         {'text_input':100,'image_input':200,'image_output':300})
            archive = await browser.get(prefix+f'/files/{jid}/stickers.zip')
            assert archive.status_code == 200
            archive_url = prefix+'/image-test/archive'
            saved = (await browser.get(archive_url)).json()['jobs']
            assert saved[0]['id'] == jid and saved[0]['style'] == 'photo_real_cutout'
            assert {'style-output.png', 'provider-output.png', 'mother.png', 'grid.png', 'stickers.zip'} <= set(saved[0]['files'])
            assert all(f'style-choice-{i}.jpg' in saved[0]['files'] for i in range(1, 5))
            assert (await browser.get(archive_url+f'/{jid}/stickers.zip')).content == archive.content
            assert (await browser.get(archive_url+f'/{jid}/input-1.jpg')).status_code == 404
            with store.transaction() as tx:
                deadline = tx.get('jobs',jid)['expires']
            service.clock = lambda: deadline+1
            service.maintenance()
            assert (await browser.get(job_url)).json()['state'] == 'READY'
            assert (await browser.get(archive_url+f'/{jid}/grid.png')).status_code == 200
            async with httpx.AsyncClient(transport=local, base_url='http://127.0.0.1:4174') as stranger:
                assert (await stranger.get(archive_url)).json()['jobs'] == []
                assert (await stranger.get(archive_url+f'/{jid}/grid.png')).status_code == 404
            with ZipFile(BytesIO(archive.content)) as delivery:
                names = set(delivery.namelist())
                assert '工作场景 · 1 套（9 张）\n1. 收到\n' in delivery.read('README.txt').decode()
                for i in range(1, 10):
                    assert {f'sticker-{i}.png', f'PNG-256/sticker-{i}.png', f'PNG-240/sticker-{i}.png',
                            f'GIF-240/sticker-{i}.gif', f'WebP-512/sticker-{i}.webp'} <= names
            assert (await browser.post(path, data={'request_id':str(uuid.uuid4())}, files=files)).status_code == 200
            assert (await browser.get(prefix+'/me')).json()['pack_balance'] == 0
            assert calls[0][1] == [source]
            assert calls[1][1] == [source, chosen]
            assert all(style['prompt'] in calls[0][0]['prompt'] for style in STYLES.values())
            assert [key for key, style in STYLES.items() if style['prompt'] in calls[1][0]['prompt']] == [
                'photo_real_cutout']
            assert '最后第2张是所选画风样张' in calls[1][0]['prompt']
            assert all('用户明确选择宠物头颈特写' in form['prompt'] for form, _ in calls)
            assert '四格都保留第一张原照的眼神' in calls[0][0]['prompt']
            assert '1. 用从原照姿态轻点一下头的定格表达回应' in calls[1][0]['prompt']
            assert '举起一只手、前爪或单翼请缨' not in calls[1][0]['prompt']
            assert all(prop in calls[1][0]['prompt'] for prop in ['名牌', '放大镜', '小热饮', '灯泡', '耳麦'])
            assert '半垂，嘴巴放空' not in calls[1][0]['prompt']
            assert [(form['size'],form['quality'],form['background']) for form, _ in calls] == [
                ('1024x1024','medium','opaque'), ('2048x2048','medium','transparent')]
            assert calls[0][0]['safety_identifier'] == calls[1][0]['safety_identifier']
        outside = httpx.ASGITransport(app=app, client=('192.0.2.1', 10000))
        async with httpx.AsyncClient(transport=outside, base_url='http://127.0.0.1:4174') as remote:
            assert (await remote.get(prefix+'/catalog')).status_code == 403

    asyncio.run(scenario())
    with store.transaction() as tx:
        assert not any(tx.all(bucket) for bucket in ('orders', 'grants', 'mail', 'attempts'))


@pytest.mark.parametrize('outcome', ['CANCELLED','EXPIRED','FAILED'])
def test_image_test_archive_keeps_generated_previews_after_workflow_ends(tmp_path, monkeypatch, outcome):
    monkeypatch.setenv('OPENAI_API_KEY','placeholder-for-mock')
    settings = Settings(mode='test',image_provider='openai',data_dir=tmp_path)
    store = DemoStore(tmp_path/'state.json')
    app = create_app(settings,store,start_worker=False)
    service = app.state.service
    _, session = service.session()
    sid = session['id']
    source = (ROOT/'assets/cat-photo.png').read_bytes()
    styles = (ROOT/'assets/cat-styles.png').read_bytes()
    monkeypatch.setattr(Providers,'_openai_edit',lambda *args, preview: styles if preview else b'invalid-output')
    start = service.create_job(sid,str(uuid.uuid4()),[source],None,preview=True)
    jid = start['id']
    folder = tmp_path/'jobs'/jid
    assert service.work_once()
    assert (folder/'input-1.jpg').is_file()
    if outcome == 'CANCELLED':
        service.cancel_preview(sid,jid)
    if outcome == 'FAILED':
        service.choose_style(sid,jid,start['preview_styles'][0]['id'])
        assert service.work_once()
    with store.transaction() as tx:
        deadline = tx.get('jobs',jid)['expires']
    service.clock = lambda: deadline+1
    service.maintenance()

    reopened = create_app(settings,DemoStore(store.path),start_worker=False).state.service
    entry, = reopened.image_test_archive(sid)
    assert entry['state'] == outcome
    assert 'style-output.png' in entry['files']
    assert all(f'style-choice-{i}.jpg' in entry['files'] for i in range(1, 5))
    assert not (folder/'input-1.jpg').exists()
    assert ('provider-output.png' in entry['files']) == (outcome == 'FAILED')
    assert 'grid.png' not in entry['files']
