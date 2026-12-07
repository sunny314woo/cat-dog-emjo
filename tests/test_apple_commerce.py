from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import re
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from server.apple_commerce import AppleCommerce, AppleJWSVerifier, invalid
from server.main import create_app
from server.mobile_commerce import StudioCommerce
from server.service import RuleError, Service
from server.settings import Settings
from server.store import DemoStore


SKU = 'uk.wisteriasoftware.emjo.pack.3'
API = '/sticker/api'


class VerifiedFixtures:
    """Only pre-registered, opaque test inputs are treated as already authenticated."""
    def __init__(self):
        self.transactions = {}
        self.events = {}

    def purchase(self, token, **values):
        key = str(uuid4())
        defaults = dict(bundleId='local.test.stickers', rawEnvironment='Sandbox', transactionId='300001',
                        appAccountToken=token, productId=SKU, rawType='Consumable', rawInAppOwnershipType='PURCHASED',
                        quantity=1, purchaseDate=1000, price=10990, currency='USD', revocationDate=None,
                        revocationPercentage=None, rawRevocationType=None)
        self.transactions[key] = SimpleNamespace(**(defaults | values))
        return key

    def event(self, kind, inner, at=3000):
        key = str(uuid4())
        self.events[key] = SimpleNamespace(version='2.0', rawNotificationType=kind, notificationUUID=str(uuid4()),
                                           signedDate=at, data=SimpleNamespace(signedTransactionInfo=inner))
        return key

    def transaction(self, key):
        if key not in self.transactions:
            raise invalid()
        return self.transactions[key]

    def notification(self, key):
        if key not in self.events:
            raise invalid()
        return self.events[key]


class OfflineProviders:
    image_options = SimpleNamespace(provider='demo')
    mobile_delivery_mode = 'simulated'
    image_generation_ready = True

    def email(self, address, subject, html, key, attachment=None):
        self.code = re.search(r'<strong>([0-9]{6})</strong>', html)[1]
        return 'test-inbox'


@pytest.fixture
def local(tmp_path):
    root = tmp_path / 'test-bootstrap.cer'
    root.write_bytes(b'only for injected verifier')
    settings = Settings(mode='live', studio_only=True, public_url='https://testserver/sticker',
                        data_dir=tmp_path, apple_environment='Sandbox', apple_bundle_id='local.test.stickers',
                        apple_root_certificates=(root,))
    service = Service(settings, DemoStore(), OfflineProviders())
    verifier = VerifiedFixtures()
    apple = AppleCommerce(service, verifier=verifier)
    with service.store.transaction() as tx:
        for name in ('alice', 'bob'):
            tx.put('users', name, dict(id=name, email=name+'@example.invalid', paid_once=False, trial_used=False,
                                      referral_code=name))
            tx.put('sessions', name, dict(user_id=name, mobile=True, trial_used=False))
        tx.put('sessions', 'anon', dict(user_id=None, mobile=True))
        tx.put('sessions', 'web', dict(user_id='alice'))
    return apple, verifier, service


def test_account_binding_replay_concurrency_and_environment(local):
    apple, verifier, service = local
    with ThreadPoolExecutor(max_workers=4) as pool:
        issued = list(pool.map(lambda _: apple.account('alice')['app_account_token'], range(15)))
    assert len(set(issued)) == 1
    token = issued[0]
    assert apple.account('bob')['app_account_token'] != token
    key = verifier.purchase(token, quantity=2)
    with pytest.raises(RuleError) as mismatch:
        apple.submit('bob', key)
    assert mismatch.value.code == 'apple_account_mismatch'
    with ThreadPoolExecutor(max_workers=5) as pool:
        settled = list(pool.map(lambda _: apple.submit('alice', key), range(12)))
    first = settled[0]
    assert all(result == first for result in settled)
    assert first['state'] == 'CREDITED' and first['app_account_token'] == token
    assert first['product_id'] == SKU and first['transaction_id'] == '300001'
    assert first['order']['packs'] == service.me('alice')['pack_balance'] == 6
    assert first['order']['price_milliunits'] == 10990
    assert len(apple.history('alice')['orders']) == 1
    assert not apple.history('bob')['orders']
    for sid in ('anon', 'web'):
        with pytest.raises(RuleError):
            apple.submit(sid, key)
    for overrides in [dict(rawEnvironment='Production'), dict(rawEnvironment='Xcode'),
                      dict(bundleId='other'), dict(productId='unsupported'), dict(quantity=0),
                      dict(rawType='Non-Consumable'), dict(rawInAppOwnershipType='FAMILY_SHARED')]:
        with pytest.raises(RuleError):
            apple.submit('alice', verifier.purchase(token, **overrides))
    with pytest.raises(RuleError):
        apple.submit('alice', 'unverified-fixture')
    with pytest.raises(RuleError):
        StudioCommerce(service).create('alice', str(uuid4()), 'PACK_1', None)
    prod = Service(replace(service.s, apple_environment='Production', apple_app_id=22), service.store, OfflineProviders())
    production = AppleCommerce(prod, verifier=verifier)
    assert prod.me('alice')['pack_balance'] == 0 and prod.me('alice')['trial_available']
    assert production.history('alice')['orders'] == []
    with pytest.raises(RuleError):
        production.get('alice', first['order']['id'])
    prod_token = production.account('alice')['app_account_token']
    assert prod_token != token
    prod_receipt = production.submit('alice', verifier.purchase(prod_token, rawEnvironment='Production'))
    assert prod_receipt['order']['id'] != first['order']['id']
    assert prod.me('alice')['pack_balance'] == 3 and service.me('alice')['pack_balance'] == 6


def test_new_two_pack_and_historical_prices_keep_their_signed_entitlements(local):
    apple, verifier, service = local
    token = apple.account('alice')['app_account_token']
    new = verifier.purchase(token, productId='uk.wisteriasoftware.emjo.pack.2', price=18990)
    old = verifier.purchase(token, productId='uk.wisteriasoftware.emjo.pack.5', price=29990, transactionId='300002')
    assert 'uk.wisteriasoftware.emjo.pack.5' not in apple.settings.apple_sale_product_ids
    assert apple.submit('alice', new)['order']['packs'] == 2
    old_receipt = apple.submit('alice', old)
    assert old_receipt['order']['packs'] == 5 and old_receipt['order']['price_milliunits'] == 29990
    assert apple.submit('alice', old) == old_receipt
    old_one = verifier.purchase(token, productId='uk.wisteriasoftware.emjo.pack.1', price=6990, transactionId='300003')
    assert apple.submit('alice', old_one)['order']['price_milliunits'] == 6990
    assert service.me('alice')['pack_balance'] == 8
    old_refund = verifier.purchase(token, productId='uk.wisteriasoftware.emjo.pack.5', price=29990,
                                  transactionId='300002', revocationDate=2000)
    apple.notification(verifier.event('REFUND', old_refund))
    assert service.me('alice')['pack_balance'] == 3


def test_early_refund_reversal_and_replay(local):
    apple, verifier, service = local
    token = apple.account('alice')['app_account_token']
    buy = verifier.purchase(token)
    # A trusted refund without account token can arrive before the phone ever reports its transaction.
    refund = verifier.event('REFUND', verifier.purchase(None, revocationDate=2000))
    assert apple.notification(refund)['ok']
    assert apple.submit('alice', buy)['state'] == 'REVOKED'
    assert service.me('alice')['pack_balance'] == 0
    with pytest.raises(RuleError):
        apple.submit('bob', buy)
    reverse = verifier.event('REFUND_REVERSED', verifier.purchase(token, revocationDate=2000), at=4000)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(apple.notification, [reverse, refund] * 5))
    assert apple.submit('alice', buy)['state'] == 'CREDITED'
    assert service.me('alice')['pack_balance'] == 3
    # An older revocation with a fresh notification UUID cannot supersede the later reversal.
    apple.notification(verifier.event('REVOKE', verifier.purchase(token, revocationDate=2500)))
    assert service.me('alice')['pack_balance'] == 3
    apple.notification(verifier.event('REVOKE', verifier.purchase(token, revocationDate=5000), at=5100))
    assert apple.submit('alice', buy)['state'] == 'REVOKED'


def test_notification_credit_refund_and_paid_file_access(local):
    apple, verifier, service = local
    token = apple.account('alice')['app_account_token']
    key = verifier.purchase(token)
    apple.notification(verifier.event('ONE_TIME_CHARGE', key))
    oid = apple.submit('alice', key)['order']['id']
    gid = 'apple-' + oid
    path = service.s.data_dir / 'jobs' / 'work'
    path.mkdir(parents=True)
    (path / 'stickers.zip').write_bytes(b'fixture zip')
    with service.store.transaction() as tx:
        tx.put('jobs', 'work', dict(id='work', session_id='alice', user_id='alice', unlocked=False,
                                   free=True, selected=[2, 4], state='READY', expires=None,
                                   mobile_commerce_channel=apple.channel))
        service._unlock_with_grant(tx, tx.get('jobs', 'work'), tx.get('grants', gid))
    assert apple.delivery('alice', 'work')['state'] == 'PENDING'
    refund = verifier.event('REFUND', verifier.purchase(token, revocationDate=2000))
    apple.notification(refund)
    assert apple.get('alice', oid)['state'] == 'REFUNDED'
    assert apple.delivery('alice', 'work')['state'] == 'REVOKED'
    with pytest.raises(RuleError):
        apple.delivery('alice', 'work', retry=True)
    with service.store.transaction() as tx:
        job = tx.get('jobs', 'work')
        assert not job['unlocked'] and job['selected'] == [2, 4]
        assert tx.get('mail', 'delivery-work')['state'] == 'REVOKED'
    apple.notification(verifier.event('REFUND_REVERSED', verifier.purchase(token), at=3000))
    assert apple.delivery('alice', 'work')['state'] == 'PENDING'
    assert service.me('alice')['pack_balance'] == 2
    with service.store.transaction() as tx:
        assert tx.get('jobs', 'work')['unlocked']
        # If the work has since gained a separate entitlement, refunding this order cannot remove it.
        job = tx.get('jobs', 'work')
        job.update(grant_id='independent-grant', unlocked=True)
        tx.put('jobs', 'work', job)
    apple.notification(verifier.event('REFUND', verifier.purchase(token, revocationDate=4000)))
    with service.store.transaction() as tx:
        assert tx.get('jobs', 'work')['unlocked']
    apple.notification(verifier.event('REFUND_REVERSED', key, at=5000))
    assert service.me('alice')['pack_balance'] == 3
    with service.store.transaction() as tx:
        assert tx.get('jobs', 'work')['grant_id'] == 'independent-grant'


def test_invalid_and_partial_notifications(local):
    apple, verifier, service = local
    token = apple.account('alice')['app_account_token']
    key = verifier.purchase(token)
    apple.submit('alice', key)
    for event in ('unknown-signature', verifier.event('REFUND', 'unsigned-inner'),
                  verifier.event('REFUND', key),
                  verifier.event('REFUND', verifier.purchase(token, rawEnvironment='Production', revocationDate=2000))):
        with pytest.raises(RuleError):
            apple.notification(event)
    partial = verifier.purchase(token, revocationDate=2000, rawRevocationType='REFUND_PRORATED', revocationPercentage=50000)
    apple.notification(verifier.event('REFUND', partial))
    with service.store.transaction() as tx:
        assert any(n.get('review') == 'partial_refund' for n in tx.all('apple_notifications'))
    assert service.me('alice')['pack_balance'] == 3


def test_real_verifier_rejects_xcode_and_untrusted_root(local, monkeypatch):
    apple, _, _ = local
    for env in ('Xcode', 'LocalTesting'):
        with pytest.raises(ValueError):
            AppleJWSVerifier(replace(apple.settings, apple_environment=env))
    pytest.importorskip('appstoreserverlibrary')
    with pytest.raises(RuntimeError, match='DER root'):
        AppleJWSVerifier(apple.settings)
    # Inject a temporary trust anchor for the SDK interface test only. Missing/malformed
    # signatures must fail before any trust-chain or OCSP lookup.
    import hashlib
    digest = hashlib.sha256(apple.settings.apple_root_certificates[0].read_bytes()).hexdigest()
    monkeypatch.setattr('server.apple_commerce.APPLE_ROOT_DIGESTS', {digest})
    for env in ('Sandbox', 'Production'):
        actual = AppleJWSVerifier(replace(apple.settings, apple_environment=env, apple_app_id=42))
        for verify in (actual.transaction, actual.notification):
            with pytest.raises(RuleError) as rejected:
                verify('not-a-valid-jws')
            assert rejected.value.code == 'invalid_apple_transaction'


def test_storekit_https_contract_and_isolated_routes(local, monkeypatch):
    apple, verifier, _ = local
    for name in ('EMJO_SESSION_SIGNING_SECRET', 'EMJO_MYSQL_HOST', 'EMJO_MYSQL_DATABASE',
                 'EMJO_MYSQL_USER', 'EMJO_MYSQL_PASSWORD'):
        monkeypatch.setenv(name, 'test-only')
    providers = OfflineProviders()
    production = replace(apple.settings, apple_environment='Production', apple_app_id=42)
    prod_app = create_app(production, DemoStore(), providers, start_worker=False, apple_verifier=verifier)
    with TestClient(prod_app, base_url='https://testserver', headers={'X-EMJO-Client':'ios'}) as prod_client:
        good = {'X-EMJO-Apple-Environment':'Production'}
        wrong = {'X-EMJO-Apple-Environment':'Sandbox'}
        probe = prod_client.get(API+'/mobile/config', headers=good)
        assert probe.json()['apple_environment'] == 'Production' and 'set-cookie' not in probe.headers
        assert not prod_app.state.service.store.data
        assert prod_client.post(API+'/mobile/apple/transactions',content=b'bad',headers=wrong).json()['code'] == 'apple_environment_mismatch'
    app = create_app(apple.settings, DemoStore(), providers, start_worker=False, apple_verifier=verifier)
    with TestClient(app, base_url='https://testserver', headers={'X-EMJO-Client': 'ios'}) as client:
        cfg = client.get(API+'/mobile/config',headers={'X-EMJO-Apple-Environment':'Sandbox'}).json()
        assert cfg['apple_environment'] == 'Sandbox'
        assert cfg['commerce_mode'] == 'storekit'
        assert cfg['storekit_product_ids'] == [f'uk.wisteriasoftware.emjo.pack.{amount}' for amount in (1, 2, 3)]
        assert cfg['simulated_products'] == []
        assert client.get(API+'/mobile/apple/account').status_code == 401
        address = 'new-account@example.invalid'
        assert client.post(API+'/auth/code', json={'email': address}).status_code == 200
        assert client.post(API+'/auth/verify', json={'email': address, 'code': providers.code}).status_code == 200
        token = client.get(API+'/me').json()['app_account_token']
        assert client.get(API+'/mobile/apple/account').json() == {'app_account_token': token}
        key = verifier.purchase(token)
        for _ in range(2):
            response = client.post(API+'/mobile/apple/transactions', json={'signed_transaction': key})
            assert response.status_code == 200, response.text
            assert response.json()['state'] == 'CREDITED'
        assert client.get(API+'/me').json()['pack_balance'] == 3
        assert len(client.get(API+'/mobile/orders').json()['orders']) == 1
        for path in ('checkout', 'webhooks/paddle', 'mobile/orders', 'mobile/orders/fake/pay'):
            assert client.post(API+'/'+path, json={}).status_code in (404, 405)
        with TestClient(app, base_url='https://testserver') as webhook:
            assert webhook.get(API+'/me').status_code == 404
            assert webhook.post(API+'/apple/notifications', json={'signedPayload':'tampered'}).status_code == 400
            event = verifier.event('REFUND', verifier.purchase(token, revocationDate=2000))
            assert webhook.post(API+'/apple/notifications', json={'signedPayload':event}).json() == {'ok':True}
        assert client.get(API+'/me').json()['pack_balance'] == 0
        assert client.post(API+'/mobile/apple/transactions', json={'signed_transaction':key}).json()['state'] == 'REVOKED'
