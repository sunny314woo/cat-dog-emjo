"""StoreKit consumable pack accounting. Only Apple's verified JWS crosses the trust boundary."""
import hashlib
import re
import uuid

from .account_deletion import deleted_apple_token
from .catalog import PRODUCTS
from .mobile_commerce import MobileOrderLedger
from .service import RuleError


# SHA-256 of DER files published under Apple Root Certificates on www.apple.com/certificateauthority/.
APPLE_ROOT_DIGESTS = {
    'b0b1730ecbc7ff4505142c49f1295e6eda6bcaed7e2c68c5be91b5a11001f024',
    'c2b9b042dd57830e7d117dac55ac8ae19407d38e41d88f3215bc3a890444a050',
    '63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179',
}


def invalid():
    return RuleError('Apple 交易验证失败', 400, 'invalid_apple_transaction')


def canonical_uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise invalid() from None


class AppleJWSVerifier:
    def __init__(self, settings):
        # The SDK skips signature verification for Xcode and LocalTesting. Never construct those verifiers.
        if settings.apple_environment not in ('Production', 'Sandbox'):
            raise ValueError('A Sandbox or Production environment is required')
        try:
            from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier, Environment
        except ImportError as error:
            raise RuntimeError('Install the Apple App Store Server Library before enabling StoreKit') from error
        roots = [path.read_bytes() for path in settings.apple_root_certificates]
        if not roots or any(hashlib.sha256(root).hexdigest() not in APPLE_ROOT_DIGESTS for root in roots):
            raise RuntimeError('Expected a DER root certificate from the Apple PKI')
        self.verifier = SignedDataVerifier(roots, True, Environment(settings.apple_environment),
                                           settings.apple_bundle_id, settings.apple_app_id)

    def _verify(self, method, signed):
        from appstoreserverlibrary.signed_data_verifier import VerificationException, VerificationStatus
        try:
            return method(signed)
        except VerificationException as error:
            if error.status == VerificationStatus.RETRYABLE_VERIFICATION_FAILURE:
                raise RuleError('Apple 验证服务暂时不可用', 503, 'apple_verification_unavailable') from None
            raise invalid() from None
        except (ValueError, TypeError, KeyError):
            raise invalid() from None

    def transaction(self, signed):
        return self._verify(self.verifier.verify_and_decode_signed_transaction, signed)

    def notification(self, signed):
        return self._verify(self.verifier.verify_and_decode_notification, signed)


class AppleCommerce(MobileOrderLedger):
    grant_prefix = 'apple-'

    def __init__(self, service, *, verifier=None):
        super().__init__(service)
        self.settings = service.s
        self.channel = self.settings.mobile_grant_channel
        self.verifier = None
        if self.settings.apple_environment != 'disabled':
            if (not self.settings.apple_commerce or not self.settings.studio_only or self.settings.mode != 'live'
                    or self.settings.mobile_commerce_simulation):
                raise RuntimeError('Apple commerce requires an isolated live App service')
            self.verifier = verifier if verifier is not None else AppleJWSVerifier(self.settings)

    def _enabled(self):
        if self.verifier is None:
            raise RuleError('接口不存在', 404)

    def _owner(self, tx, sid):
        self._enabled()
        return super()._owner(tx, sid)

    def account(self, sid):
        with self.service.store.transaction() as tx:
            owner = self._owner(tx, sid)
            user = tx.get('users', owner)
            key = 'app_account_token_' + self.settings.apple_environment.lower()
            token = user.get(key)
            if not token:
                token = str(uuid.uuid4())
                user[key] = token
                tx.put('users', owner, user)
                tx.put('apple_account_tokens', self.channel + ':' + token, {'owner': owner})
            return {'app_account_token': token}

    def _key(self, transaction_id):
        value = ':'.join((self.channel, self.settings.apple_bundle_id, transaction_id))
        return hashlib.sha256(value.encode()).hexdigest()

    def _transaction(self, signed):
        item = self.verifier.transaction(signed)
        if (item.bundleId != self.settings.apple_bundle_id or item.rawEnvironment != self.settings.apple_environment
                or not isinstance(item.transactionId, str) or not re.fullmatch(r'[0-9]{1,64}', item.transactionId)):
            raise invalid()
        return item

    def _purchased(self, item):
        if item.productId not in self.settings.apple_products:
            raise RuleError('此产品无法在 App 使用', 400, 'invalid_product')
        if (item.rawType != 'Consumable' or item.rawInAppOwnershipType != 'PURCHASED'
                or type(item.quantity) is not int or not 1 <= item.quantity <= 10
                or type(item.purchaseDate) is not int or item.purchaseDate <= 0):
            raise invalid()

    def _public(self, tx, order, used=None):
        return {**super()._public(tx, order, used), 'price_milliunits': order.get('price_milliunits'),
                'product_id': order['product_id']}

    def _open_order(self, tx, owner, item, oid):
        product = self.settings.apple_products[item.productId]
        packs = PRODUCTS[product]['packs'] * item.quantity
        # Apple may omit price/currency on older transactions. Keep its original thousandths unchanged.
        price = item.price if type(item.price) is int and item.price >= 0 else None
        currency = item.currency if isinstance(item.currency, str) and re.fullmatch('[A-Z]{3}', item.currency) else None
        order = {'id': oid, 'user_id': owner, 'product': product, 'product_id': item.productId,
                 'state': 'PAID', 'created': item.purchaseDate / 1000, 'paid_at': item.purchaseDate / 1000,
                 'packs': packs, 'packs_used_for_work': 0, 'generation_id': None, 'channel': self.channel,
                 'transaction_id': item.transactionId, 'price_milliunits': price, 'currency': currency,
                 'amount_minor': None}
        gid = self.grant_prefix + oid
        self.service._grant(tx, gid, owner, packs, oid)
        grant = tx.get('grants', gid)
        grant['channel'] = self.channel
        tx.put('grants', gid, grant)
        user = tx.get('users', owner)
        user[self.channel + '_paid_once'] = True
        tx.put('users', owner, user)
        return order

    def _set_revocation(self, tx, order, revoked):
        gid = self.grant_prefix + order['id']
        grant = tx.get('grants', gid)
        if revoked == grant['revoked']:
            return
        grant['revoked'] = revoked
        reservations = 0
        for job in tx.all('jobs'):
            if job.get('grant_id') != gid or job.get('user_id') != order['user_id']:
                continue
            if revoked:
                if not job.get('unlocked'):
                    continue
                job['apple_revoked_grant'] = gid
                job['unlocked'] = False
            else:
                if job.pop('apple_revoked_grant', None) != gid:
                    continue
                if job['state'] not in ('FAILED', 'EXPIRED', 'CANCELLED'):
                    job['unlocked'] = True
                    if job['state'] != 'READY' and not job.get('reservation_released'):
                        reservations += 1
            tx.put('jobs', job['id'], job)
            mid = 'delivery-' + job['id']
            mail = tx.get('mail', mid)
            if mail and revoked and mail['state'] in ('PENDING', 'FAILED', 'SENDING'):
                mail['state'] = 'REVOKED'
                tx.put('mail', mid, mail)
            elif mail and not revoked and mail['state'] == 'REVOKED' and job['unlocked'] and job['state'] == 'READY':
                mail.update(state='PENDING', next=self.service.clock(), attempts=0)
                tx.put('mail', mid, mail)
        if not revoked:
            # A customer may have bought the same work again while its first payment was refunded.
            # The later grant keeps that work; give the restored pack its corresponding credit back.
            uses = [use for use in tx.all('grant_uses') if use['grant_id'] == gid]
            consumed = 0
            for use in uses:
                job = tx.get('jobs', use['job_id'])
                if not job or job.get('grant_id') == gid:
                    consumed += 1
            grant['consumed'] = consumed
        grant['available'] = 0 if revoked else max(0, grant['quantity'] - grant['consumed'] - reservations)
        tx.put('grants', gid, grant)
        order['state'] = 'REFUNDED' if revoked else 'PAID'

    def _apply(self, tx, item, owner, revoked=None, event_date=None):
        """Record order, credits and authoritative revocation in the same serialized store transaction."""
        oid = self._key(item.transactionId)
        existing = tx.get('apple_transactions', oid)
        if (existing and existing.get('erased')) or self._erased_token(tx, item):
            if owner is not None:
                raise RuleError('该购买属于其他 App 账户', 403, 'apple_account_mismatch')
            return None
        record = existing or {'product_id': item.productId, 'quantity': item.quantity, 'revoked': False, 'event_date': 0}
        token = canonical_uuid(item.appAccountToken) if item.appAccountToken else record.get('token')
        if (record['product_id'] != item.productId or record['quantity'] != item.quantity or
                (record.get('token') and token != record['token'])):
            raise RuleError('Apple 交易信息不匹配', 409, 'apple_transaction_conflict')
        account = tx.get('apple_account_tokens', self.channel + ':' + token) if token else None
        if owner is not None and (not item.appAccountToken or not account or account['owner'] != owner):
            raise RuleError('该购买属于其他 App 账户', 403, 'apple_account_mismatch')
        if token:
            record['token'] = token
        if revoked is not None:
            if type(event_date) is not int or event_date <= 0:
                raise invalid()
            if event_date > record['event_date'] or event_date == record['event_date'] and revoked:
                record.update(revoked=revoked, event_date=event_date)
        tx.put('apple_transactions', oid, record)
        if not account:
            # A refund may precede the first device submission and omit its account token.
            return None
        owner = account['owner']
        order = tx.get('studio_orders', oid) or self._open_order(tx, owner, item, oid)
        if order['user_id'] != owner or order['channel'] != self.channel:
            raise RuleError('Apple 交易信息不匹配', 409, 'apple_transaction_conflict')
        self._set_revocation(tx, order, record['revoked'])
        tx.put('studio_orders', oid, order)
        return {'transaction_id': item.transactionId, 'product_id': item.productId, 'app_account_token': token,
                'state': 'REVOKED' if record['revoked'] else 'CREDITED', 'order': self._public(tx, order)}

    def _erased_token(self, tx, item):
        if not item.appAccountToken:
            return False
        token = canonical_uuid(item.appAccountToken)
        return bool(tx.get('erased_apple_tokens', deleted_apple_token(self.service, self.channel, token)))

    @staticmethod
    def _partial(item):
        return (item.rawRevocationType == 'REFUND_PRORATED' or
                item.revocationPercentage is not None and item.revocationPercentage != 100000)

    def submit(self, sid, signed_transaction):
        with self.service.store.transaction() as tx:
            self._owner(tx, sid)
        item = self._transaction(signed_transaction)
        self._purchased(item)
        # A positive device receipt may credit once, but cannot undo a later server-side refund.
        revoked = True if item.revocationDate is not None and not self._partial(item) else None
        with self.service.store.transaction() as tx:
            owner = self._owner(tx, sid)
            return self._apply(tx, item, owner, revoked, item.revocationDate)

    def notification(self, signed_payload):
        self._enabled()
        event = self.verifier.notification(signed_payload)
        event_id = self.channel + ':' + canonical_uuid(event.notificationUUID)
        if event.version != '2.0':
            raise invalid()
        kind = event.rawNotificationType
        if kind not in ('REFUND', 'REVOKE', 'REFUND_REVERSED', 'ONE_TIME_CHARGE'):
            return {'ok': True}
        if not event.data or not event.data.signedTransactionInfo:
            raise invalid()
        item = self._transaction(event.data.signedTransactionInfo)
        if item.productId not in self.settings.apple_products:
            return {'ok': True}
        self._purchased(item)
        revoked = kind in ('REFUND', 'REVOKE')
        if ((revoked and item.revocationDate is None) or
                (kind == 'ONE_TIME_CHARGE' and item.revocationDate is not None)):
            raise invalid()
        with self.service.store.transaction() as tx:
            transaction = tx.get('apple_transactions', self._key(item.transactionId))
            if ((transaction and transaction.get('erased')) or self._erased_token(tx, item) or
                    tx.get('apple_notifications', event_id)):
                return {'ok': True}
            record = {'kind': kind, 'transaction_id': item.transactionId}
            if revoked and self._partial(item):
                # Indivisible pack benefits follow the existing partial-refund review policy.
                record['review'] = 'partial_refund'
                if item.appAccountToken:
                    account = tx.get('apple_account_tokens', self.channel + ':' + canonical_uuid(item.appAccountToken))
                    if account:
                        # This review can precede purchase submission and have no order to locate during erasure.
                        record.update(owner=account['owner'], transaction_key=self._key(item.transactionId))
            else:
                transition = None if kind == 'ONE_TIME_CHARGE' else revoked
                self._apply(tx, item, None, transition, item.revocationDate if revoked else event.signedDate)
            tx.put('apple_notifications', event_id, record)
        return {'ok': True}
