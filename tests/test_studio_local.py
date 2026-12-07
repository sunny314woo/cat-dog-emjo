"""Exercise the standalone Mac settings page and its adapters without network access."""
import asyncio
import base64
from dataclasses import asdict
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from io import BytesIO
import stat
from zipfile import ZipFile

import httpx
import pytest

from server.providers import ProviderError
from server.settings import Settings
from server.studio_local import StudioCredentials, StudioProviders
from tools.studio_admin import LAUNCHER, control_app


PORT = 49731
ORIGIN = f'http://127.0.0.1:{PORT}'


class FormFields(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.values = {}
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        values = dict(attributes)
        if tag == 'input' and values.get('type') == 'hidden':
            self.values[values['name']] = values['value']


def browser(app, peer='127.0.0.1'):
    transport = httpx.ASGITransport(app=app, client=(peer, 51000))
    return httpx.AsyncClient(transport=transport, base_url=ORIGIN)


def no_upstream(_request):
    raise AssertionError('This test must not make an upstream request')


async def authenticate(client, folder):
    ticket = FormFields((folder / LAUNCHER).read_text()).values['ticket']
    result = await client.post('/open', data={'ticket': ticket}, headers={'Origin': 'null'})
    assert result.status_code == 200
    assert 'httponly' in result.headers['set-cookie'].lower()
    assert 'samesite=strict' in result.headers['set-cookie'].lower()
    return FormFields(result.text).values['csrf']


@pytest.fixture
def local_mail(monkeypatch):
    monkeypatch.delenv('EMJO_STUDIO_RESEND_API_KEY', raising=False)
    monkeypatch.delenv('EMJO_STUDIO_MAIL_FROM', raising=False)


def test_admin_session_host_origin_csrf_and_safe_get_fallback(tmp_path):
    app = control_app(tmp_path, PORT, model_check=httpx.MockTransport(no_upstream))
    credentials = StudioCredentials(tmp_path)
    sample = 'sk-unit-only-never-real-0001'
    ticket = FormFields((tmp_path / LAUNCHER).read_text()).values['ticket']

    async def run():
        async with browser(app, peer='192.0.2.19') as remote:
            assert (await remote.get('/')).status_code == 403
        async with browser(app) as client:
            assert (await client.get('/', headers={'Host': 'unauthorized.example'})).status_code == 403
            assert (await client.post('/open', data={'ticket': 'wrong'})).status_code == 403
            assert (await client.post('/open', data={'ticket': ticket},
                                      headers={'Origin': 'https://elsewhere.invalid'})).status_code == 403
            home = await client.get('/key')
            assert home.status_code == 200 and 'Finder' in home.text
            assert (await client.post('/key', data={'key': sample}, headers={'Origin': ORIGIN})).status_code == 403
            token = await authenticate(client, tmp_path)

            for path in ('/key', '/check'):
                for headers, value in [({}, token), ({'Origin':'null'}, token),
                                       ({'Origin':'https://elsewhere.invalid'}, token), ({'Origin': ORIGIN}, 'wrong')]:
                    response = await client.post(path, data={'csrf': value,'key':sample}, headers=headers)
                    assert response.status_code == 403
            assert not credentials.path.exists()
            fallback = await client.get('/key', params={'key': sample, 'csrf':token})
            assert fallback.status_code == 200 and '保存密钥' in fallback.text and sample not in fallback.text
            assert fallback.headers['cache-control'] == 'no-store' and not credentials.path.exists()
            bad = await client.post('/key', data={'csrf':token,'key':'not-a-key'}, headers={'Origin':ORIGIN})
            assert '请输入完整' in bad.text and not credentials.path.exists()

            saved = await client.post('/key', data={'csrf':token,'key':sample}, headers={'Origin':ORIGIN})
            assert saved.status_code == 200 and '密钥已保存' in saved.text
            assert credentials.key() == sample and stat.S_IMODE(credentials.path.stat().st_mode) == 0o600
            for page in (saved, await client.get('/key'), await client.get('/')):
                assert sample not in page.text and sample not in str(page.headers)
            query = await client.get('/key', params={'key':'sk-invalid-get-replacement'})
            assert query.status_code == 200 and credentials.key() == sample
        assert stat.S_IMODE((tmp_path / LAUNCHER).stat().st_mode) == 0o600

    asyncio.run(run())


def test_admin_explicit_check_is_model_lookup_only_with_safe_feedback(tmp_path, monkeypatch):
    model = 'test-image-model'
    monkeypatch.setenv('EMJO_STUDIO_OPENAI_MODEL', model)
    secret = 'sk-unit-only-model-query'
    statuses = [200, 401, 429]
    requests = []

    def metadata(request):
        assert request.method == 'GET'
        assert str(request.url) == 'https://api.openai.com/v1/models/' + model
        assert request.headers['authorization'] == 'Bearer ' + secret
        assert request.content == b''
        requests.append(request.url.path)
        return httpx.Response(statuses[len(requests)-1], json={'upstream-private-message':secret})

    app = control_app(tmp_path, PORT, model_check=httpx.MockTransport(metadata))

    async def run():
        async with browser(app) as client:
            csrf = await authenticate(client,tmp_path)
            form = {'csrf':csrf}
            assert '请先保存' in (await client.post('/check',data=form,headers={'Origin':ORIGIN})).text
            assert not requests
            await client.post('/key',data={**form,'key':secret},headers={'Origin':ORIGIN})
            assert not requests
            for message in ('已确认可以读取该模型', '未接受此密钥', '限流或额度限制'):
                result = await client.post('/check',data=form,headers={'Origin':ORIGIN})
                assert result.status_code == 200 and message in result.text
                assert secret not in result.text and 'upstream-private-message' not in result.text
            assert len(requests) == 3

    asyncio.run(run())


def test_job_keeps_frozen_model_and_reads_rotated_studio_key_without_h5_fallback(tmp_path, monkeypatch, local_mail):
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-h5-only-never-use')
    monkeypatch.setenv('OPENAI_IMAGE_MODEL', 'h5-only-model')
    monkeypatch.setenv('EMJO_STUDIO_OPENAI_MODEL', 'studio-frozen-model')
    providers = StudioProviders(Settings(data_dir=tmp_path / 'data'),tmp_path,'openai')
    assert not providers.image_generation_ready
    job = {'user_id':'unit-user','image_options':asdict(providers.image_options)}
    worker = providers.for_job(job)
    seen = []
    expected = ['sk-unit-only-rotation-first','sk-unit-only-rotation-second']

    def edit(request):
        key = expected[len(seen)]
        assert request.headers['authorization'] == 'Bearer ' + key
        assert str(request.url) == 'https://api.openai.com/v1/images/edits'
        assert request.method == 'POST' and b'studio-frozen-model' in request.content
        assert b'h5-only-model' not in request.content
        seen.append(request.url.path)
        return httpx.Response(200,json={'data':[{'b64_json':base64.b64encode(b'unit-image').decode()}]})

    client_class = httpx.Client
    transport = httpx.MockTransport(edit)
    monkeypatch.setattr(httpx,'Client',lambda **kwargs: client_class(transport=transport,**kwargs))
    with pytest.raises(ProviderError) as missing:
        worker.generate_styles('unit',[b'fixture'])
    assert missing.value.code == 'image_provider_unconfigured' and not seen
    for value, operation in zip(expected, [worker.generate_styles, worker.generate]):
        providers.credentials.save(value)
        assert providers.image_generation_ready and operation('unit',[b'fixture']) == b'unit-image'
        assert stat.S_IMODE(providers.credentials.path.stat().st_mode) == 0o600
    providers.credentials.path.unlink()
    assert not providers.image_generation_ready
    with pytest.raises(ProviderError) as removed:
        worker.generate('unit',[b'fixture'])
    assert removed.value.code == 'image_provider_unconfigured' and len(seen) == 2


def test_local_eml_is_idempotent_and_available_only_in_the_authenticated_admin(tmp_path, local_mail):
    provider = StudioProviders(Settings(data_dir=tmp_path / 'data'), tmp_path, 'demo')
    subject = '交付 <sample>'
    archive = BytesIO()
    with ZipFile(archive, 'w') as zipped:
        zipped.writestr('sample.txt', b'unit')
    attachment = archive.getvalue()
    first = provider.email('only@example.invalid',subject,'<p>ready</p>','unit-delivery',attachment)
    again = provider.email('only@example.invalid',subject,'<p>ready</p>','unit-delivery',attachment)
    assert first == again and provider.mobile_delivery_mode == 'simulated'
    eml, = (tmp_path / 'mailbox').glob('*.eml')
    assert stat.S_IMODE(eml.stat().st_mode) == 0o600
    app = control_app(tmp_path, PORT, model_check=httpx.MockTransport(no_upstream))

    async def run():
        async with browser(app) as client:
            path = '/mail/' + eml.name
            assert (await client.get(path)).status_code == 404
            await authenticate(client,tmp_path)
            dashboard = await client.get('/')
            assert path in dashboard.text and '交付 &lt;sample&gt;' in dashboard.text
            assert (await client.get('/mail/missing.eml')).status_code == 404
            response = await client.get(path)
            assert response.status_code == 200 and response.headers['content-type'].startswith('message/rfc822')
            assert response.content == eml.read_bytes()
            parsed = BytesParser(policy=policy.default).parsebytes(response.content)
            assert parsed['Subject'] == subject and parsed['To'] == 'only@example.invalid'
            part, = parsed.iter_attachments()
            assert part.get_filename() == 'my-stickers.zip' and part.get_payload(decode=True) == attachment

    asyncio.run(run())
