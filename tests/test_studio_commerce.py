from concurrent.futures import ThreadPoolExecutor
import uuid

import pytest
from fastapi.testclient import TestClient

from server.main import create_app
from server.settings import Settings
from server.store import DemoStore
from test_ios_studio import API, MOBILE, login, upload


@pytest.fixture
def sandbox(tmp_path):
    return create_app(Settings(data_dir=tmp_path, mobile_commerce_simulation=True), DemoStore(), start_worker=False)


def order(client, product='PACK_2', work=None, key=None):
    payload = {'request_id': key or str(uuid.uuid4()), 'product': product}
    if work:
        payload['generation_id'] = work
    return client.post(API + '/mobile/orders', json=payload)


def make_ready(client, app):
    config = client.get(API + '/mobile/config').json()
    work = upload(client, config, str(uuid.uuid4()), 'pet').json()
    assert app.state.service.work_once()
    assert client.post(API + '/generations/' + work['id'] + '/style',
                       json={'style': work['preview_styles'][0]['id']}).status_code == 200
    assert app.state.service.work_once()
    return work['id']


def test_paid_and_unpaid_history_concurrency_recovery_and_isolation(sandbox):
    with TestClient(sandbox, headers=MOBILE) as owner, TestClient(sandbox, headers=MOBILE) as stranger:
        assert order(owner).status_code == 401
        login(owner, 'buyer@example.test')
        login(stranger, 'stranger@example.test')
        config = owner.get(API + '/mobile/config').json()
        assert config['commerce_mode'] == 'simulation' and config['storekit_product_ids'] == []
        assert [(p['packs'],p['amount_minor']) for p in config['simulated_products']] == [(1,1000),(2,1899),(3,1999)]
        key = str(uuid.uuid4())
        with ThreadPoolExecutor(max_workers=4) as pool:
            created = list(pool.map(lambda _: order(owner, 'PACK_3', key=key).json(), range(4)))
        assert len({o['id'] for o in created}) == 1
        oid = created[0]['id']
        assert created[0]['amount_minor'] == 1999 and created[0]['state'] == 'PENDING'
        path = API + '/mobile/orders/' + oid
        assert stranger.get(path).status_code == 404 and stranger.post(path + '/pay').status_code == 404
        assert owner.get(API + '/me').json()['pack_balance'] == 0
        assert order(owner, 'PACK_1', key=key).json()['code'] == 'order_conflict'
        assert order(owner, 'PACK_5').json()['code'] == 'invalid_product'
        assert order(owner, 'FIRST_PACK_UNLOCK').json()['code'] == 'invalid_product'
        pending = order(owner, 'PACK_2').json()
        with ThreadPoolExecutor(max_workers=4) as pool:
            paid = list(pool.map(lambda _: owner.post(path + '/pay').json(), range(4)))
        assert all(row['state'] == 'PAID' for row in paid)
        assert owner.get(API + '/me').json()['pack_balance'] == 3
        assert stranger.get(API + '/mobile/orders').json()['orders'] == []
        assert {o['state'] for o in owner.get(API + '/mobile/orders').json()['orders']} == {'PAID','PENDING'}
        assert owner.post(path + '/cancel').json()['code'] == 'order_closed'
        cancel = API + '/mobile/orders/' + pending['id'] + '/cancel'
        assert owner.post(cancel).json()['state'] == owner.post(cancel).json()['state'] == 'CANCELLED'
        assert owner.post(cancel.replace('cancel', 'pay')).status_code == 409
        svc = sandbox.state.service
        now = svc.clock()
        svc.clock = lambda: now + 61
        with TestClient(sandbox) as web:
            login(web, 'buyer@example.test')
            assert web.get(API + '/me').json()['pack_balance'] == 0
            assert web.get(path).status_code == 404
            assert not web.get(API + '/account/history').json()['orders']
            with svc.store.transaction() as tx:
                svc._grant(tx, 'web-only', svc.digest('buyer@example.test'), 5, 'web')
            assert web.get(API + '/me').json()['pack_balance'] == 5
            assert owner.get(API + '/me').json()['pack_balance'] == 3
        assert owner.post(API + '/checkout', json={'product': 'PACK_1'}).status_code == 403


def test_preserve_old_simulation_price_without_accepting_a_new_payment(sandbox):
    service = sandbox.state.service
    with TestClient(sandbox, headers=MOBILE) as client:
        login(client, 'old-quote@example.test')
        oid = order(client, 'PACK_1').json()['id']
        with service.store.transaction() as tx:
            historical = tx.get('studio_orders', oid)
            historical['amount_minor'] = 699
            tx.put('studio_orders', oid, historical)
        path = API + '/mobile/orders/' + oid
        assert client.get(path).json()['amount_minor'] == 699
        blocked = client.post(path + '/pay')
        assert (blocked.status_code, blocked.json()['code']) == (409, 'retired_product')
        assert client.get(API + '/me').json()['pack_balance'] == 0
        assert client.post(path + '/cancel').json()['state'] == 'CANCELLED'
        current = order(client, 'PACK_1').json()
        assert current['amount_minor'] == 1000
        assert client.post(API + '/mobile/orders/' + current['id'] + '/pay').json()['state'] == 'PAID'
        assert client.get(API + '/me').json()['pack_balance'] == 1


def test_bound_order_mail_retry_receipts_and_existing_credit(sandbox, monkeypatch):
    svc = sandbox.state.service
    with TestClient(sandbox, headers=MOBILE) as client, TestClient(sandbox, headers=MOBILE) as stranger:
        login(client, 'mailbox@example.test')
        login(stranger, 'other@example.test')
        jid = make_ready(client, sandbox)
        status = API + '/generations/' + jid + '/delivery'
        assert client.get(status).json()['state'] == 'NOT_QUEUED'
        assert client.post(status + '/retry').status_code == 409
        assert stranger.get(status).status_code == 404
        assert order(stranger, work=jid).status_code == 404
        purchase = order(client, 'PACK_2', work=jid).json()
        complete = API + '/mobile/orders/' + purchase['id'] + '/pay'
        assert client.post(complete).json()['packs_used_for_work'] == 1
        assert client.post(complete).json()['packs_used_for_work'] == 1
        assert client.get(API + '/me').json()['pack_balance'] == 1
        claim = API + '/generations/' + jid
        assert len(client.get(claim + '/stickers').json()['items']) == 9
        assert client.post(claim + '/unlock').status_code == 200
        assert client.get(API + '/me').json()['pack_balance'] == 1
        assert client.get(status).json()['state'] == 'PENDING'
        calls = []
        def email(addr, title, html, key, attachment):
            calls.append((html,key,attachment))
            if len(calls) == 1:
                raise IOError('simulate transport failure')
            return 'local-test-message-id'
        monkeypatch.setattr(svc.providers, 'email', email)
        svc.mail_once()
        assert client.get(status).json() == {'work_id':jid, 'mode':'simulated', 'state':'FAILED','attempts':1,'can_retry':True}
        assert client.post(status + '/retry').json()['state'] == 'PENDING'
        assert client.post(status + '/retry').json()['state'] == 'PENDING'
        svc.mail_once()
        assert client.get(status).json()['state'] == 'SIMULATED'
        assert client.post(status + '/retry').json()['state'] == 'SIMULATED'
        assert calls[0][1] == calls[1][1] and calls[1][2].startswith(b'PK') and 'href=' not in calls[1][0]
        assert not client.get(status).json()['can_retry']
        next_jid = make_ready(client, sandbox)
        assert client.get(API + '/me').json()['pack_balance'] == 0
        assert client.get(API + '/me').json()['pack_used'] == 2
        history_order = client.get(API + '/mobile/orders/' + purchase['id']).json()
        assert set(history_order['generation_ids']) == {jid,next_jid}
        assert history_order['entitlement'] == {'quantity':2,'used':2,'pending':0,'remaining':0}
        assert history_order['transaction_id'].startswith('sim-') and history_order['paid_at'] is not None
        monkeypatch.setattr(svc.providers, 'mobile_delivery_mode', 'provider', raising=False)
        svc.mail_once()
        assert client.get(API + '/generations/' + next_jid + '/delivery').json()['state'] == 'PROVIDER_ACCEPTED'
        assert client.get(status).json()['state'] == 'SIMULATED'


def test_key_missing_never_spends_and_paid_preview_cancellation_releases(sandbox):
    svc = sandbox.state.service
    with TestClient(sandbox, headers=MOBILE) as client:
        login(client, 'maker@example.test')
        key = str(uuid.uuid4())
        config = client.get(API + '/mobile/config').json()
        svc.providers.image_generation_ready = False
        assert not client.get(API + '/mobile/config').json()['image_generation_ready']
        assert upload(client, config, key, 'human').json()['code'] == 'image_provider_unconfigured'
        assert client.get(API + '/me').json()['trial_available']
        oid = order(client).json()['id']
        client.post(API + '/mobile/orders/' + oid + '/pay')
        assert upload(client, config, key, 'human').status_code == 503
        assert client.get(API + '/me').json()['pack_balance'] == 2
        svc.providers.image_generation_ready = True
        work = upload(client, config, key, 'human').json()
        assert client.get(API + '/me').json()['pack_pending'] == 1
        svc.providers.image_generation_ready = False
        assert upload(client, config, key, 'human').json()['id'] == work['id']
        assert client.get(API + '/generation-requests/' + key).json()['id'] == work['id']
        assert svc.work_once()
        selection = {'style':work['preview_styles'][0]['id']}
        path = API + '/generations/' + work['id']
        assert client.post(path+'/style',json=selection).json()['code'] == 'image_provider_unconfigured'
        assert client.get(path).json()['state'] == 'STYLE_READY'
        assert len(client.get(path).json()['preview_styles']) == 4
        assert client.get(API + '/me').json()['pack_pending'] == 1
        assert client.delete(API + '/style-previews/' + work['id']).status_code == 200
        me = client.get(API + '/me').json()
        assert (me['pack_balance'], me['pack_pending'], me['pack_used']) == (2,0,0)
        svc.providers.image_generation_ready = True
        another = upload(client,config,str(uuid.uuid4()),'human').json()
        assert svc.work_once()
        choose = API + '/generations/' + another['id'] + '/style'
        assert client.post(choose,json=selection).json()['state'] == 'QUEUED'
        svc.providers.image_generation_ready = False
        assert client.post(choose,json=selection).json()['state'] == 'QUEUED'


def test_no_simulation_flag_routes_closed_and_email_provider_otp_not_disclosed(tmp_path, sandbox, monkeypatch):
    with pytest.raises(RuntimeError, match='simulation'):
        Settings(mode='live', mobile_commerce_simulation=True).validate()
    ordinary = create_app(Settings(data_dir=tmp_path/'normal'), DemoStore(), start_worker=False)
    with TestClient(ordinary, headers=MOBILE) as attacker:
        assert attacker.get(API + '/mobile/config').json()['commerce_mode'] == 'disabled'
        assert order(attacker).status_code == 404
    svc = sandbox.state.service
    monkeypatch.setattr(svc.providers, 'mobile_delivery_mode', 'provider', raising=False)
    monkeypatch.setattr('server.service.secrets.randbelow', lambda maximum: 567890)
    captured = []
    monkeypatch.setattr(svc.providers, 'email', lambda addr,title,body,key: captured.append(body) or 'accepted')
    with TestClient(sandbox, headers=MOBILE) as client:
        address = 'otp@example.test'
        assert client.post(API + '/auth/code', json={'email':address}).json() == {'demo_code':None}
        assert '567890' in captured[0]
        assert client.post(API + '/auth/verify', json={'email':address,'code':'123456'}).status_code == 400
        assert client.post(API + '/auth/verify', json={'email':address,'code':'567890'}).status_code == 200


def test_unavailable_bound_work_cannot_consume_or_deposit_and_order_race_is_atomic(sandbox):
    svc = sandbox.state.service
    with TestClient(sandbox, headers=MOBILE) as client:
        login(client, 'race@example.test')
        jid = make_ready(client,sandbox)
        bound = order(client, 'PACK_3', work=jid).json()
        (svc.s.data_dir / 'jobs' / jid / 'sticker-9.png').unlink()
        pay = API + '/mobile/orders/' + bound['id'] + '/pay'
        assert client.post(pay).status_code == 410
        assert client.get(API + '/mobile/orders/' + bound['id']).json()['state'] == 'PENDING'
        assert client.get(API + '/me').json()['pack_balance'] == 0
        assert not client.get(API + '/generations/' + jid).json()['unlocked']
        open_order = order(client,'PACK_2').json()
        path = API + '/mobile/orders/' + open_order['id']
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda op: client.post(path + '/' + op).status_code, ['pay','cancel']))
        assert sorted(result) == [200,409]
        state = client.get(path).json()['state']
        assert client.get(API + '/me').json()['pack_balance'] == (2 if state == 'PAID' else 0)
