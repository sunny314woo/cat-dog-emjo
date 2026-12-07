import hashlib
import uuid
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from server.main import create_app
from server.providers import ImageOptions, Providers
from server.settings import Settings
from server.store import DemoStore

API = '/sticker/api'
MOBILE = {'X-EMJO-Client': 'ios'}


@pytest.fixture
def studio(tmp_path):
    return create_app(Settings(data_dir=tmp_path, public_url='http://testserver/sticker'), DemoStore(), start_worker=False)


def login(client, email):
    result = client.post(API + '/auth/code', json={'email': email})
    assert result.status_code == 200
    verified = client.post(API + '/auth/verify', json={'email': email, 'code': result.json()['demo_code']})
    assert verified.json()['email'] == email


def upload(client, config, key, kind, **overrides):
    photo = BytesIO()
    Image.new('RGB', (100, 100), 'brown').save(photo, format='JPEG')
    fields = {'request_id': key, 'subject_type': kind, 'ai_provider': config['ai_provider'],
              'consent_version': config['consent_version'], 'ai_consent': 'true', 'captions': 'false',
              **overrides}
    return client.post(API + '/style-previews', data=fields, files={'photos': ('ref.jpg', photo.getvalue(), 'image/jpeg')})


@pytest.mark.parametrize('kind', ['pet', 'human', 'group'])
def test_account_two_stage_claim_and_authorized_messages_download(studio, kind):
    service = studio.state.service
    with TestClient(studio, headers=MOBILE) as client:
        config = client.get(API + '/mobile/config').json()
        assert set(config['subject_types']) == {'pet', 'human', 'group'}
        assert not config['paid_generation_enabled'] and not config['balance_unlock_enabled']
        assert config['ai_provider'] == 'demo' and not config['storekit_product_ids']
        key = str(uuid.uuid4())
        options = {'group_size': '2'} if kind == 'group' else {}
        assert upload(client, config, key, kind, **options).status_code == 401
        initial_token = client.cookies['emjo_mobile_session']
        login(client, 'owner@example.test')
        assert client.cookies['emjo_mobile_session'] != initial_token
        assert upload(client, config, key, kind, ai_consent='false').json()['code'] == 'ai_consent_required'
        assert upload(client, config, key, kind, ai_provider='old').json()['code'] == 'ai_consent_changed'
        assert upload(client, config, key, kind, consent_version='old').status_code == 409
        assert upload(client, config, key, kind, scene_id='work').status_code == 400
        assert upload(client, config, key, 'other').status_code == 400
        if kind == 'group':
            assert upload(client, config, key, kind).json()['code'] == 'invalid_group'
            assert upload(client, config, key, kind, group_size='5').json()['code'] == 'invalid_group'
        else:
            assert upload(client, config, key, kind, group_size='2').json()['code'] == 'invalid_group'
        result = upload(client, config, key, kind, **options).json()
        jid = result['id']
        work = API + '/generations/' + jid
        assert result['state'] == 'PREVIEW_QUEUED' and result['subject_type'] == kind
        assert [entry['id'] for entry in result['preview_styles']] == [entry['id'] for entry in config['styles'][kind]]
        assert upload(client, config, key, kind, accessories='false', **options).json()['code'] == 'request_conflict'
        assert upload(client, config, str(uuid.uuid4()), kind, **options).json()['code'] == 'generation_active'
        if kind == 'group':
            assert result['group_size'] == 2
            assert upload(client, config, key, kind, group_size='3').json()['code'] == 'request_conflict'
        assert service.work_once()
        assert client.get(API + '/style-previews/' + jid + '/2').status_code == 200
        chosen = result['preview_styles'][1]['id']
        assert client.post(work + '/style', json={'style': chosen}).json()['state'] == 'QUEUED'
        assert service.work_once() and client.get(work).json()['state'] == 'READY'
        with service.store.transaction() as tx:
            job = tx.get('jobs', jid)
            assert job['ai_consent']['provider'] == config['ai_provider']
            assert job['ai_consent']['version'] == config['consent_version']
            assert job['ai_consent']['purpose'] and job['ai_consent']['accepted_at'] >= job['created']
            assert not job['consent']
        assert not list((service.s.data_dir / 'jobs' / jid).glob('input-*.jpg'))
        assert client.get(work + '/stickers').json()['items'] == []
        assert client.get(API + '/files/' + jid + '/preview-4.jpg').status_code == 200
        assert client.post(work + '/claim', json={'cells': [6, 5]}).status_code == 200
        manifest = client.get(work + '/stickers').json()
        assert manifest['work_id'] == jid and [item['cell'] for item in manifest['items']] == [5, 6]
        assert manifest == client.get(work + '/stickers').json()
        for item in manifest['items']:
            response = client.get(item['path'])
            assert len(response.content) == item['bytes'] < 500_000
            assert hashlib.sha256(response.content).hexdigest() == item['sha256']
            assert set(item['descriptions']) == {'en', 'zh-Hans', 'zh-Hant'}
            with Image.open(BytesIO(response.content)) as png:
                assert png.size == (408, 408) and png.mode == 'RGBA'
                assert png.getchannel('A').getextrema() == (0, 255)
        assert client.get(API + f'/files/{jid}/sticker-4-408.png').status_code == 403
        assert client.post(API + '/demo/unlock/' + jid).status_code == 403
        assert client.post(work + '/unlock').status_code == 403
        assert client.post(API + '/checkout', json={'product': 'PACK_3'}).status_code == 403
        item = manifest['items'][0]
        with TestClient(studio, headers=MOBILE) as stranger:
            # Even a valid H5 share token cannot confer permission on native PNGs.
            name = item['path'].split('/')[-1]
            token = service.file_token(jid, name, int(service.clock()) + 600)
            assert stranger.get(item['path'], params={'token': token}).status_code == 401
            login(stranger, 'other@example.test')
            assert stranger.get(item['path'], params={'token': token}).status_code == 404
            assert stranger.get(work + '/stickers').status_code == 404
            assert stranger.get(API + '/generation-requests/' + key).status_code == 404
        with service.store.transaction() as tx:
            service._grant(tx, 'web-credit', job['user_id'], 3, 'web')
        assert upload(client, config, str(uuid.uuid4()), kind, **options).json()['code'] == 'mobile_trial_unavailable'
        with service.store.transaction() as tx:
            assert tx.get('grants', 'web-credit')['available'] == 3
        authenticated_token = client.cookies['emjo_mobile_session']
        assert client.post(API + '/auth/logout').status_code == 200
        with TestClient(studio, headers=MOBILE) as replay:
            for stale in (initial_token, authenticated_token):
                assert replay.get(item['path'], headers={'Cookie': 'emjo_mobile_session=' + stale}).status_code == 401


def test_request_recovery_across_sessions_and_cancellation(studio):
    service = studio.state.service
    now = [service.clock()]
    service.clock = lambda: now[0]
    with TestClient(studio, headers=MOBILE) as a, TestClient(studio, headers=MOBILE) as b:
        config = a.get(API + '/mobile/config').json()
        login(a, 'same@example.test')
        now[0] += 61
        login(b, 'same@example.test')
        key = str(uuid.uuid4())
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda client: upload(client, config, key, 'human'), [a, b]))
        assert all(reply.status_code == 200 for reply in replies)
        jid = replies[0].json()['id']
        assert replies[1].json()['id'] == jid
        assert b.get(API + '/generation-requests/' + key).json()['id'] == jid
        assert upload(b, config, key, 'pet').status_code == 409
        assert len(b.get(API + '/account/history').json()['jobs']) == 1
        assert service.work_once()
        assert b.delete(API + '/style-previews/' + jid).json() == {'ok': True}
        assert a.delete(API + '/style-previews/' + jid).json() == {'ok': True}
        assert b.get(API + '/me').json()['trial_available']
        assert a.get(API + '/me').json()['trial_available']
        assert b.get(API + '/generation-requests/' + key).json()['state'] == 'CANCELLED'


def test_real_provider_inside_demo_account_preserves_production_image_validation(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    providers = Providers(settings, ImageOptions('volcengine', 'fixture-model', '2048x2048'))
    app = create_app(settings, DemoStore(), providers, start_worker=False)
    # Stand in for the provider only. Observe which processing checks the worker actually selects.
    monkeypatch.setattr(providers, 'generate_styles', lambda *args: b'raw-style')
    monkeypatch.setattr(providers, 'generate', lambda *args: b'raw-final')
    observed = {}
    def preview(source, folder, demo):
        observed['preview_demo'] = demo
        (folder / 'style-reference-1.jpg').write_bytes(b'fake-reference')
    def pack(source, folder, *args, **kwargs):
        observed.update(kwargs)
        raise ValueError('simulated rejected real output')
    monkeypatch.setattr('server.service.prepare_styles', preview)
    monkeypatch.setattr('server.service.prepare_pack', pack)
    with TestClient(app, headers=MOBILE) as client:
        config = client.get(API + '/mobile/config').json()
        assert config['ai_provider'] == 'volcengine'
        login(client, 'authorized@example.test')
        result = upload(client, config, str(uuid.uuid4()), 'human').json()
        assert not result['demo']
        assert app.state.service.work_once()
        work = API + '/generations/' + result['id']
        assert client.post(work + '/style', json={'style': result['preview_styles'][0]['id']}).status_code == 200
        assert app.state.service.work_once()
        assert client.get(work).json()['state'] == 'FAILED'
        assert client.get(API + '/me').json()['trial_available']
        assert not observed['preview_demo'] and observed['strict_boundaries'] and observed['reject_clipped_canvas']


def test_existing_paid_work_repair_refund_and_mobile_history_pages(studio, tmp_path):
    service = studio.state.service
    email = 'existing@example.test'
    jid = uuid.uuid4().hex
    folder = tmp_path / 'jobs' / jid
    folder.mkdir(parents=True)
    master = Image.new('RGBA', (512, 512))
    ImageDraw.Draw(master).ellipse((100, 100, 411, 411), fill='green')
    for cell in range(1, 10):
        master.save(folder / f'sticker-{cell}.png')
    with TestClient(studio, headers=MOBILE) as client:
        login(client, email)
        owner = service.digest(email)
        with service.store.transaction() as tx:
            job = {'id': jid, 'user_id': owner, 'session_id': 'historical', 'created': 10,
                   'state': 'READY', 'unlocked': True, 'free': False, 'selected': [], 'expires': None}
            tx.put('jobs', jid, job)
            for number in range(33):
                past = dict(job, id=f'history-{number:02}', state='EXPIRED', created=1)
                tx.put('jobs', past['id'], past)
        first = client.get(API + '/account/history').json()
        second = client.get(API + '/account/history', params={'cursor': first['next_cursor']}).json()
        assert len(first['jobs']) == 30 and len(second['jobs']) == 4
        assert len({job['id'] for job in first['jobs'] + second['jobs']}) == 34
        assert second['next_cursor'] is None
        assert client.get(API + '/account/history', params={'cursor': 'missing'}).status_code == 404
        path = API + f'/generations/{jid}/stickers'
        original = client.get(path).json()
        assert [item['cell'] for item in original['items']] == list(range(1, 10))
        item = original['items'][0]
        ImageDraw.Draw(master).rectangle((120, 120, 250, 250), fill='blue')
        master.save(folder / 'sticker-1.png')
        repaired = client.get(path).json()
        assert repaired['asset_version'] != original['asset_version']
        assert repaired['entitlement_revision'] == original['entitlement_revision']
        assert repaired['items'][0]['sha256'] != item['sha256']
        assert hashlib.sha256(client.get(item['path']).content).hexdigest() == repaired['items'][0]['sha256']
        with service.store.transaction() as tx:
            current = tx.get('jobs', jid)
            current['unlocked'] = False
            tx.put('jobs', jid, current)
        revoked = client.get(path).json()
        assert not revoked['items'] and revoked['entitlement_revision'] != original['entitlement_revision']
        assert client.get(item['path']).status_code == 403


def test_mobile_session_separate_from_h5_and_local_image_test(studio, tmp_path, monkeypatch):
    with TestClient(studio) as client:
        client.get(API + '/mobile/config')
        login(client, 'web@example.test')
        assert client.get(API + '/me', headers=MOBILE).json()['email'] is None
        assert client.get(API + '/me').json()['email'] == 'web@example.test'
        assert 'next_cursor' not in client.get(API + '/account/history').json()

    monkeypatch.setenv('OPENAI_API_KEY', 'unit-test-only')
    settings = Settings(mode='test', image_provider='openai', data_dir=tmp_path / 'image-test')
    app = create_app(settings, DemoStore(), start_worker=False)
    with TestClient(app, headers=MOBILE) as client:
        for path in ('/mobile/config', '/account/history', '/image-test/archive', '/generations/anything/stickers'):
            assert client.get(API + path).status_code == 404


def test_mobile_reverification_switches_owner_without_importing_previous_trial(studio):
    service = studio.state.service
    now = [service.clock()]
    service.clock = lambda: now[0]
    with TestClient(studio, headers=MOBILE) as client:
        config = client.get(API + '/mobile/config').json()
        login(client, 'old@example.test')
        old_token = client.cookies['emjo_mobile_session']
        key = str(uuid.uuid4())
        old_work = upload(client, config, key, 'pet').json()
        assert not client.get(API + '/me').json()['trial_available']
        now[0] += 61
        login(client, 'new@example.test')
        assert client.get(API + '/me').json()['trial_available']
        assert client.get(API + '/generation-requests/' + key).status_code == 404
        assert client.get(API + '/generations/' + old_work['id']).status_code == 404
        new_work = upload(client, config, key, 'human').json()
        assert new_work['id'] != old_work['id']
        assert new_work['free'] and new_work['subject_type'] == 'human'
        with TestClient(studio, headers=MOBILE) as stale:
            response = stale.get(API + '/account/history', headers={'Cookie': 'emjo_mobile_session=' + old_token})
            assert response.status_code == 401
