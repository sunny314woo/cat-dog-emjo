from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from server.apple_commerce import AppleCommerce
from server.main import create_app
from server.service import RuleError
from server.settings import Settings
from server.store import DemoStore
from server.studio_local import StudioProviders
from test_apple_commerce import VerifiedFixtures
from test_ios_studio import API, MOBILE, login, upload


CODE = API + '/mobile/account/deletion-code'
DELETE = API + '/mobile/account/delete'
ALICE = 'erase-this@example.invalid'
BOB = 'keep-this@example.invalid'


@pytest.fixture
def setup(tmp_path, monkeypatch):
    for key in ('EMJO_STUDIO_RESEND_API_KEY', 'EMJO_STUDIO_MAIL_FROM'):
        monkeypatch.delenv(key, raising=False)
    settings = Settings(mode='demo', data_dir=tmp_path/'data', mobile_commerce_simulation=True,
                        studio_only=False, apple_environment='disabled')
    provider = StudioProviders(settings, tmp_path, 'demo')
    return create_app(settings, DemoStore(settings.data_dir/'demo-state.json'), provider, start_worker=False)


def test_isolation_separate_challenge_and_bruteforce_limits(setup, tmp_path):
    shared = create_app(Settings(data_dir=tmp_path/'shared', mobile_commerce_simulation=False,
                                 studio_only=False), DemoStore(), start_worker=False)
    with TestClient(shared, headers=MOBILE) as c:
        for env in ('Sandbox','Production',''):
            denied = c.post(API+'/auth/code',content=b'bad',headers={'X-EMJO-Apple-Environment':env})
            assert (denied.status_code,denied.json()['code']) == (409,'apple_environment_mismatch')
        assert not shared.state.service.store.data
        cfg = c.get(API+'/mobile/config').json()
        assert cfg['account_deletion_enabled'] is False and cfg['apple_environment'] is None
        assert c.post(CODE).status_code == c.post(DELETE, json={'code':'123456'}).status_code == 404
    service = setup.state.service
    now = [service.clock()]
    service.clock = lambda: now[0]
    with TestClient(setup, headers=MOBILE) as c, TestClient(setup, headers=MOBILE) as second, TestClient(setup) as web:
        assert c.post(CODE).json()['code'] == 'authentication_required'
        login(c, ALICE)
        now[0] += 61
        login(second, ALICE)
        assert web.post(CODE).status_code == 401
        code = c.post(CODE).json()['demo_code']
        assert code != service.s.demo_code
        assert second.post(DELETE, json={'code':code}).json()['code'] == 'deletion_code_expired'
        assert second.post(CODE).json()['code'] == 'deletion_rate_limited'
        for _ in range(5):
            assert c.post(DELETE, json={'code':service.s.demo_code}).json()['code'] == 'deletion_code_invalid'
        assert c.post(DELETE,json={'code':code}).json()['code'] == 'deletion_code_expired'
        now[0] += 61
        another = c.post(CODE).json()['demo_code']
        now[0] += 601
        assert c.post(DELETE,json={'code':another}).json()['code'] == 'deletion_code_expired'
        assert c.get(API+'/me').json()['email'] == ALICE


def test_data_files_mail_sessions_cleanup_and_reregistration(setup, tmp_path):
    service = setup.state.service
    now = [service.clock()]
    service.clock = lambda: now[0]
    with TestClient(setup, headers=MOBILE) as c, TestClient(setup, headers=MOBILE) as old, TestClient(setup, headers=MOBILE) as other:
        login(c, ALICE); now[0] += 61
        login(old, ALICE)
        login(other, BOB)
        user = service.digest(ALICE)
        cfg = c.get(API+'/mobile/config').json()
        work = upload(c, cfg, str(uuid4()), 'pet').json()['id']
        keep = upload(other, cfg, str(uuid4()), 'pet').json()['id']
        first = c.post(API+'/mobile/orders',json={'product':'PACK_2','request_id':str(uuid4())}).json()['id']
        c.post(API+'/mobile/orders/'+first+'/pay')
        with service.store.transaction() as tx:
            tx.put('feedback', work, {'id':work, 'description':'remove my feedback'})
            tx.put('mail', 'delivery-'+work, {'id':'delivery-'+work,'job_id':work, 'state':'PENDING'})
            tx.put('calibration', work, {'id':work, 'expires':now[0]+999})
            tx.put('animation_batches', work, {'id':work})
            bob = tx.get('users', service.digest(BOB))
            bob['referrer'] = user
            tx.put('users', bob['id'], bob)
        cal = service.s.data_dir/'calibration'/work
        cal.mkdir(parents=True)
        (cal/'calibration-original.jpg').write_bytes(b'synthetic fixture')
        assert (service.s.data_dir/'jobs'/work/'input-1.jpg').is_file()
        code = c.post(CODE).json()['demo_code']
        token = c.cookies['emjo_mobile_session']
        assert c.post(DELETE,json={'code':code}).json() == {'deleted':True}
        assert 'emjo_mobile_session' not in c.cookies
        assert old.get(API+'/me').json()['email'] is None
        assert old.get(API+'/generations/'+work).status_code == 404
        assert old.post(DELETE,json={'code':code}).status_code == 401
        assert other.get(API+'/generations/'+keep).status_code == 200
        assert (service.s.data_dir/'jobs'/keep/'input-1.jpg').is_file()
        assert not (service.s.data_dir/'jobs'/work).exists() and not cal.exists()
        state = json.dumps(service.store.data)
        for value in (ALICE,user,work,first,service.digest(token)):
            assert value not in state
        assert len(list((tmp_path/'mailbox').glob('*.eml'))) == 1
        assert BOB in next((tmp_path/'mailbox').glob('*.eml')).read_text()
        login(c, ALICE)
        assert c.get(API+'/account/history').json()['jobs'] == []
        assert c.get(API+'/me').json()['pack_balance'] == 0
        assert old.get(API+'/me').json()['email'] is None


def test_worker_in_flight_and_restartable_cleanup(setup, tmp_path, monkeypatch):
    started, release = threading.Event(), threading.Event()
    service = setup.state.service
    provider = service.providers
    real = provider.generate_styles
    def blocked(prompt, photos):
        started.set()
        assert release.wait(12)
        return real(prompt, photos)
    monkeypatch.setattr(provider, 'generate_styles', blocked)
    monkeypatch.setattr(provider, 'for_job', lambda _: provider)
    with TestClient(setup, headers=MOBILE) as c, ThreadPoolExecutor(max_workers=1) as pool:
        login(c,ALICE)
        cfg = c.get(API+'/mobile/config').json()
        jid = upload(c,cfg,str(uuid4()),'pet').json()['id']
        code = c.post(CODE).json()['demo_code']
        work = pool.submit(service.work_once)
        try:
            assert started.wait(8)
            assert c.post(DELETE,json={'code':code}).json() == {'deleted':True}
            assert c.get(API+'/generations/'+jid).status_code == 404
            with service.store.transaction() as tx:
                assert len(tx.all('erasure_tasks')) == 1
        finally:
            release.set()
        assert work.result(timeout=12)
        assert not service.store.data['jobs']
        # The old daemon can stop without erasing personal files itself. Its successor drains the persisted task.
        path = service.s.data_dir/'demo-state.json'
        successor = create_app(service.s, DemoStore(path), provider, start_worker=False).state.service
        successor.maintenance()
        assert not (service.s.data_dir/'jobs'/jid).exists()
        assert not successor.store.data['erasure_tasks']
        assert not list((tmp_path/'mailbox').glob('*.eml'))


def test_failed_upload_and_uncommitted_photos_are_recoverable(setup, monkeypatch):
    service = setup.state.service
    with TestClient(setup, headers=MOBILE, raise_server_exceptions=False) as c:
        login(c, ALICE)
        cfg = c.get(API+'/mobile/config').json()
        write = Path.write_bytes
        partial = []
        def interrupted(path, data):
            size = write(path, data)
            if path.name == 'input-1.jpg':
                partial.append(path)
                raise OSError('synthetic interrupted disk write')
            return size
        with monkeypatch.context() as patch:
            patch.setattr(Path,'write_bytes',interrupted)
            assert upload(c,cfg,str(uuid4()),'pet').status_code == 500
        assert len(partial) == 1 and not partial[0].exists()
        assert c.get(API+'/me').json()['trial_available']
        assert not service.store.data.get('jobs') and not service.store.data.get('erasure_tasks')

        # A process killed between the file write and database commit retains the pre-upload record.
        orphan = uuid4().hex
        directory = service.s.data_dir/'jobs'/orphan
        directory.mkdir()
        (directory/'input-1.jpg').write_bytes(b'synthetic interrupted input')
        with service.store.transaction() as tx:
            tx.put('erasure_tasks',orphan,{'id':orphan,'jobs':[orphan],'upload_owner':service.digest(ALICE)})
        code = c.post(CODE).json()['demo_code']
        assert c.post(DELETE,json={'code':code}).json() == {'deleted':True}
        assert not directory.exists() and not service.store.data['erasure_tasks']


def test_cleanup_failure_retry_preserves_new_mail(setup, tmp_path, monkeypatch):
    service = setup.state.service
    with TestClient(setup,headers=MOBILE) as c:
        login(c,ALICE)
        code = c.post(CODE).json()['demo_code']
        purge = service.providers.purge_account_mail
        monkeypatch.setattr(service.providers,'purge_account_mail',
                            lambda *_: (_ for _ in ()).throw(OSError('simulated temporary disk failure')))
        assert c.post(DELETE,json={'code':code}).json() == {'deleted':True}
        assert service.store.data['erasure_tasks']
        login(c,ALICE)
        monkeypatch.setattr(service.providers,'purge_account_mail',purge)
        service.maintenance()
        assert not service.store.data['erasure_tasks']
        assert len(list((tmp_path/'mailbox').glob('*.eml'))) == 1


def test_live_sender_random_hidden_code_and_failed_delivery(setup, monkeypatch):
    service = setup.state.service
    with TestClient(setup, headers=MOBILE) as c:
        login(c, ALICE)
        service.providers.mobile_delivery_mode='provider'
        sent = []
        monkeypatch.setattr(service.providers, 'email', lambda *args: sent.append(args) or 'fake-provider')
        assert c.post(CODE).json()=={'demo_code':None}
        assert sent[0][0] == ALICE
        assert not c.post(DELETE,json={'code':'123456'}).is_success
        service.clock=lambda: 2000000000
        monkeypatch.setattr(service.providers, 'email', lambda *_: None)
        assert c.post(CODE).json()['code'] == 'deletion_mail_unavailable'
        with service.store.transaction() as tx:
            assert tx.get('deletion_codes',service.digest(ALICE))['expires'] == 0


def test_apple_receipts_cannot_resurrect_an_erased_account(setup, tmp_path):
    service=setup.state.service
    verifier=VerifiedFixtures()
    settings = service.s
    with TestClient(setup,headers=MOBILE) as c:
        login(c,ALICE)
        sid=service.session(c.cookies['emjo_mobile_session'],mobile=True)[1]['id']
        # Keep the real demo database and its authenticated session, overlaying the standalone App commerce configuration.
        settings.apple_environment='Sandbox'
        settings.apple_bundle_id='local.test.stickers'
        settings.mobile_commerce_simulation=False
        settings.mode='live'
        settings.studio_only=True
        apple=AppleCommerce(service,verifier=verifier)
        token=apple.account(sid)['app_account_token']
        buy=verifier.purchase(token)
        first=apple.submit(sid,buy)
        event=verifier.event('REFUND',verifier.purchase(token,revocationDate=2000))
        apple.notification(event)
        partial=verifier.purchase(token,transactionId='888888',revocationDate=2000,revocationPercentage=25000)
        partial_event=verifier.event('REFUND',partial)
        apple.notification(partial_event)
        sent=[]
        service.providers.email=lambda *args: sent.append(args) or 'fake-provider'
        assert service.deletion.request_code(sid)=={'demo_code':None}
        code=sent[0][2].split('<strong>')[1].split('</strong>')[0]
        entered, release = threading.Event(), threading.Event()
        original = verifier.transaction
        def delayed_verify(key):
            signed = original(key)
            entered.set()
            assert release.wait(8)
            return signed
        verifier.transaction=delayed_verify
        with ThreadPoolExecutor(max_workers=1) as pool:
            in_flight=pool.submit(apple.submit,sid,buy)
            try:
                assert entered.wait(5)
                assert service.deletion.confirm(sid,code)=={'deleted':True}
            finally:
                release.set()
                verifier.transaction=original
            with pytest.raises(RuleError): in_flight.result(timeout=5)
        assert service.store.data['apple_transactions'][first['order']['id']]=={'erased':True}
        reversed_event=verifier.event('REFUND_REVERSED',buy,at=3000)
        unseen=verifier.purchase(token,transactionId='777777')
        tokenless_partial=verifier.purchase(None,transactionId='888888',revocationDate=2000,revocationPercentage=25000)
        for event_id in [event,reversed_event,partial_event,verifier.event('REFUND',tokenless_partial),
                         verifier.event('ONE_TIME_CHARGE',unseen)]:
            assert apple.notification(event_id)=={'ok':True}
        assert list(service.store.data['apple_transactions'].values())==[{'erased':True}]*2
        assert not service.store.data['apple_notifications']
        assert token not in json.dumps(service.store.data)
        with service.store.transaction() as tx:
            owner=service.digest(ALICE)
            tx.put('users',owner,{'id':owner})
            tx.put('sessions','new',{'id':'new','user_id':owner,'mobile':True})
        assert apple.account('new')['app_account_token']!=token
        for replay in (buy,unseen):
            with pytest.raises(RuleError,match='其他 App 账户'): apple.submit('new',replay)
        assert not service.store.data['grants']


@pytest.mark.parametrize('bucket,record_id,payload',[
    ('orders','old-web-order',{}),
    ('studio_orders','unpaid-foreign-order',{'channel':'apple_production','state':'PENDING'}),
    ('apple_account_tokens','apple_production:'+str(uuid4()),{}),
    ('jobs','legacy-web-job',{'ai_consent':None}),
])
def test_scope_guard_preserves_mixed_store(setup,bucket,record_id,payload):
    svc=setup.state.service
    with TestClient(setup,headers=MOBILE) as c:
        login(c,ALICE)
        with svc.store.transaction() as tx:
            field = 'owner' if bucket == 'apple_account_tokens' else 'user_id'
            tx.put(bucket,record_id,{'id':record_id,field:svc.digest(ALICE),**payload})
        code=c.post(CODE).json()['demo_code']
        assert c.post(DELETE,json={'code':code}).json()['code']=='deletion_scope_conflict'
        assert c.get(API+'/me').json()['email']==ALICE
        assert record_id in svc.store.data[bucket]


def test_isolated_demo_order_fixture_can_pay_and_cancel_before_erasure(tmp_path):
    settings=Settings(mode='demo',data_dir=tmp_path,studio_only=True,mobile_commerce_simulation=True)
    api=create_app(settings,DemoStore(),start_worker=False)
    with TestClient(api,headers=MOBILE) as c:
        login(c,ALICE)
        for action in ('pay','cancel'):
            order=c.post(API+'/mobile/orders',json={'product':'PACK_2','request_id':str(uuid4())}).json()
            assert c.post(API+'/mobile/orders/'+order['id']+'/'+action).status_code==200
        code=c.post(CODE).json()['demo_code']
        assert c.post(DELETE,json={'code':code}).json()=={'deleted':True}


def test_new_trial_uses_the_existing_sitewide_budget(setup, monkeypatch):
    service=setup.state.service
    with TestClient(setup,headers=MOBILE) as c:
        login(c,ALICE)
        code=c.post(CODE).json()['demo_code']
        assert c.post(DELETE,json={'code':code}).json()=={'deleted':True}
        login(c,ALICE)
        cfg=c.get(API+'/mobile/config').json()
        service.s.mode='live'
        monkeypatch.setenv('EMJO_DAILY_FREE_BUDGET_CNY','1')
        monkeypatch.delenv('EMJO_COST_PER_GENERATION_CNY',raising=False)
        denied=upload(c,cfg,str(uuid4()),'pet')
        assert (denied.status_code,denied.json()['code'])==(503,'free_trial_unavailable')
        monkeypatch.setenv('EMJO_COST_PER_GENERATION_CNY','2')
        denied=upload(c,cfg,str(uuid4()),'pet')
        assert (denied.status_code,denied.json()['code'])==(429,'free_daily_budget')
        for budget_value, cost_value in [('NaN','1'),('Infinity','1'),('-0.01','1'),('10','-1'),
                                         ('10','0'),('10','-Infinity'),('10','NaN'),('10','bad')]:
            monkeypatch.setenv('EMJO_DAILY_FREE_BUDGET_CNY',budget_value)
            monkeypatch.setenv('EMJO_COST_PER_GENERATION_CNY',cost_value)
            denied=upload(c,cfg,str(uuid4()),'pet')
            assert (denied.status_code,denied.json()['code'])==(503,'free_trial_unavailable')
        assert not service.store.data.get('jobs')
        assert c.get(API+'/me').json()['trial_available']


def test_storekit_production_budget_startup_validation(tmp_path, monkeypatch):
    certificate=tmp_path/'fake-root-for-settings-only.cer'
    certificate.write_bytes(b'offline fixture')
    settings=Settings(mode='live',studio_only=True,apple_environment='Production',
                      public_url='https://testserver/sticker',apple_app_id=1,apple_bundle_id='local.test.app',
                      apple_root_certificates=(certificate,),data_dir=tmp_path/'data')
    for key in ('EMJO_SESSION_SIGNING_SECRET','EMJO_MYSQL_HOST','EMJO_MYSQL_DATABASE','EMJO_MYSQL_USER','EMJO_MYSQL_PASSWORD'):
        monkeypatch.setenv(key,'placeholder')
    for limit,cost in [('1','NaN'),('1','Infinity'),('9','0'),('10','-1'),('Infinity','1'),('-1','1')]:
        monkeypatch.setenv('EMJO_DAILY_FREE_BUDGET_CNY',limit)
        monkeypatch.setenv('EMJO_COST_PER_GENERATION_CNY',cost)
        with pytest.raises(RuntimeError,match='must be finite'): settings.validate()
    monkeypatch.setenv('EMJO_DAILY_FREE_BUDGET_CNY','0')
    monkeypatch.setenv('EMJO_COST_PER_GENERATION_CNY','0.001')
    settings.validate()
    assert settings.free_budget_terms()[0]==0
    # Operators may disable the entire cap, or keep access to existing purchases while pricing their free offer.
    monkeypatch.delenv('EMJO_COST_PER_GENERATION_CNY')
    settings.validate()
    assert settings.free_budget_terms()==(0,None)
    monkeypatch.delenv('EMJO_DAILY_FREE_BUDGET_CNY')
    assert settings.free_budget_terms() is None
