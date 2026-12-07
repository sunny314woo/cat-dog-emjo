"""Shared mobile order queries and the isolated Studio simulation."""
import re
import uuid

from .catalog import SALE_PACKS
from .service import RuleError, STUDIO_CHANNEL


class MobileOrderLedger:
    channel = 'simulation'
    grant_prefix = 'studio-'
    def __init__(self, service):
        self.service = service

    def _owner(self, tx, sid):
        session = tx.get('sessions', sid)
        if not session or not session.get('mobile'):
            raise RuleError('接口不存在', 404)
        if not session.get('user_id'):
            raise RuleError('请先验证邮箱', 401)
        return session['user_id']

    def _order(self, tx, owner, oid):
        order = tx.get('studio_orders', oid)
        if not order or order['user_id'] != owner or order['channel'] != self.channel:
            raise RuleError('订单不存在', 404)
        return order

    def _used_works(self, tx, owner):
        works = {}
        for use in tx.all('grant_uses'):
            if use['user_id'] == owner and use['grant_id'].startswith(self.grant_prefix):
                works.setdefault(use['source'], set()).add(use['job_id'])
        return works

    def _public(self, tx, order, used=None):
        fields = ('id', 'product', 'state', 'created', 'generation_id', 'packs', 'amount_minor',
                  'currency', 'packs_used_for_work', 'channel')
        used = self._used_works(tx, order['user_id']) if used is None else used
        ids = set(used.get(order['id'], ()))
        if order['generation_id']:
            ids.add(order['generation_id'])
        grant = tx.get('grants', self.grant_prefix + order['id'])
        entitlement = None if grant is None else {
            'quantity': grant['quantity'], 'used': grant['consumed'], 'remaining': grant['available'],
            'pending': max(0, grant['quantity'] - grant['consumed'] - grant['available'])}
        return {**{key: order[key] for key in fields},
                'generation_ids': sorted(ids), 'entitlement': entitlement,
                'transaction_id': order.get('transaction_id'), 'paid_at': order.get('paid_at'),
                'cancelled_at': order.get('cancelled_at')}

    def get(self, sid, oid):
        with self.service.store.transaction() as tx:
            return self._public(tx, self._order(tx, self._owner(tx, sid), oid))

    def history(self, sid, cursor=None):
        with self.service.store.transaction() as tx:
            owner = self._owner(tx, sid)
            orders = [o for o in tx.all('studio_orders') if o['user_id'] == owner and o['channel'] == self.channel]
            if cursor:
                last = self._order(tx, owner, cursor)
                orders = [o for o in orders if (o['created'], o['id']) < (last['created'], last['id'])]
            orders.sort(key=lambda o: (o['created'], o['id']), reverse=True)
            used = self._used_works(tx, owner)
            return {'orders': [self._public(tx, o, used) for o in orders[:30]],
                    'next_cursor': orders[29]['id'] if len(orders) > 30 else None}

    def delivery(self, sid, jid, retry=False):
        with self.service.store.transaction() as tx:
            self._owner(tx, sid)
            job = self.service._owned(tx, sid, jid)
            mail = tx.get('mail', 'delivery-' + jid)
            available = job.get('unlocked') and job['state'] == 'READY' and not self.service._expired(job)
            mode = self.service.studio_mail_mode
            if (not job.get('unlocked') and job.get('apple_revoked_grant') and
                    job['apple_revoked_grant'] == job.get('grant_id')):
                if retry:
                    raise RuleError('作品暂时无法交付', 409, 'delivery_unavailable')
                return {'work_id': jid, 'state': 'REVOKED', 'mode': mode,
                        'attempts': mail['attempts'] if mail else 0, 'can_retry': False}
            if retry and not available:
                raise RuleError('作品暂时无法交付', 409, 'delivery_unavailable')
            if retry and mail and mail['state'] == 'FAILED':
                self.service._deliverable(job)
                mail.update(state='PENDING', next=self.service.clock(),
                            max_attempts=max(4, mail['attempts'] + 1))
                tx.put('mail', mail['id'], mail)
            if retry and not mail and available:
                self.service._deliverable(job)
                self.service._queue_delivery(tx, job)
                mail = tx.get('mail', 'delivery-' + jid)
            state = mail['state'] if mail else 'NOT_QUEUED'
            if state == 'SENT':
                mode = mail.get('delivery_mode', 'simulated')
                state = 'PROVIDER_ACCEPTED' if mode == 'provider' else 'SIMULATED'
            return {'work_id': jid, 'state': state, 'mode': mode,
                    'attempts': mail['attempts'] if mail else 0,
                    'can_retry': bool(available and state in ('FAILED', 'NOT_QUEUED'))}


class StudioCommerce(MobileOrderLedger):
    def _owner(self, tx, sid):
        if self.service.s.mode != 'demo' or not self.service.s.mobile_commerce_simulation:
            raise RuleError('接口不存在', 404)
        return super()._owner(tx, sid)

    def config(self):
        enabled = self.service.s.mode == 'demo' and self.service.s.mobile_commerce_simulation
        products = [{'id': p['id'], 'packs': p['packs'], 'amount_minor': p['usd_minor'], 'currency': 'USD'}
                    for p in SALE_PACKS.values()]
        return {'commerce_mode': 'simulation' if enabled else 'disabled',
                'simulated_products': products if enabled else [],
                'paid_generation_enabled': enabled, 'balance_unlock_enabled': enabled,
                'delivery_mode': self.service.studio_mail_mode if enabled else 'disabled'}

    @staticmethod
    def _verify_offered_price(order):
        offer = SALE_PACKS.get(order['product'])
        if (not offer or order.get('currency') != 'USD' or order.get('packs') != offer['packs']
                or order.get('amount_minor') != offer['usd_minor']):
            raise RuleError('旧套餐报价已下架，请选择当前套餐', 409, 'retired_product')

    def create(self, sid, request_id, product_id, jid):
        with self.service.store.transaction() as tx:
            owner = self._owner(tx, sid)
            if not re.fullmatch(r'[a-zA-Z0-9-]{16,64}', request_id):
                raise RuleError('订单请求标识无效')
            key = self.service.digest('studio-order:' + owner + ':' + request_id)
            previous = tx.get('studio_order_requests', key)
            if previous:
                order = self._order(tx, owner, previous['id'])
                if order['product'] != product_id or order['generation_id'] != jid:
                    raise RuleError('下单请求已用于另一笔订单', 409, 'order_conflict')
                return self._public(tx, order)
            product = SALE_PACKS.get(product_id)
            if not product:
                raise RuleError('请选择当前可购买的套餐', 400, 'invalid_product')
            if jid is not None:
                job = self.service._owned(tx, sid, jid)
                self.service._deliverable(job)
                if job['unlocked']:
                    raise RuleError('这份作品已解锁', 409, 'order_conflict')
            oid = uuid.uuid4().hex
            order = {'id': oid, 'user_id': owner, 'product': product_id, 'state': 'PENDING',
                     'created': self.service.clock(), 'generation_id': jid, 'packs': product['packs'],
                     'amount_minor': product['usd_minor'], 'currency': 'USD',
                     'packs_used_for_work': 0, 'channel': 'simulation'}
            tx.put('studio_orders', oid, order)
            tx.put('studio_order_requests', key, {'id': oid})
            return self._public(tx, order)

    def finish(self, sid, oid, pay):
        state = 'PAID' if pay else 'CANCELLED'
        if pay:
            existing = self.get(sid, oid)
            if existing['state'] == 'PENDING':
                self._verify_offered_price(existing)
                if existing['generation_id']:
                    self.service.check_studio_pack(sid, existing['generation_id'])
        with self.service.store.transaction() as tx:
            owner = self._owner(tx, sid)
            order = self._order(tx, owner, oid)
            if order['state'] == state:
                return self._public(tx, order)
            if order['state'] != 'PENDING':
                raise RuleError('此订单已经结束', 409, 'order_closed')
            if pay:
                self._verify_offered_price(order)
                jid = order['generation_id']
                job = self.service._owned(tx, sid, jid) if jid else None
                if job:
                    self.service._deliverable(job)
                grant_id = 'studio-' + oid
                self.service._grant(tx, grant_id, owner, order['packs'], oid)
                grant = tx.get('grants', grant_id)
                grant['channel'] = STUDIO_CHANNEL
                tx.put('grants', grant_id, grant)
                if job and self.service._unlock_with_grant(tx, job, grant):
                    order['packs_used_for_work'] = 1
                user = tx.get('users', owner)
                user['studio_paid_once'] = True
                tx.put('users', owner, user)
                order.update(transaction_id='sim-' + oid, paid_at=self.service.clock())
            else:
                order['cancelled_at'] = self.service.clock()
            order['state'] = state
            tx.put('studio_orders', oid, order)
            return self._public(tx, order)
