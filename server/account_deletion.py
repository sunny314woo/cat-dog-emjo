"""Account erasure for the independent Studio database and media directory."""
from contextlib import contextmanager
import fcntl
import hashlib
import hmac
import re
import secrets
import shutil
import time
import uuid

from .service import RuleError
from .studio_mail import code_email, mail_language


def deleted_apple_token(service, channel, token):
    return service.digest('erased-apple-token:' + channel + ':' + token)


class AccountDeletion:
    def __init__(self, service):
        self.service = service

    @contextmanager
    def lock(self, kind, key, *, exclusive=False, wait=True):
        """Serialize mail with erasure and media with physical cleanup across server processes."""
        if not self.service.s.account_deletion_enabled:
            yield True
            return
        directory = self.service.s.data_dir / '.studio-locks'
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Bounded stripes keep neither email addresses nor account/work identifiers on disk.
        stripe = hashlib.sha256(key.encode()).hexdigest()[:2]
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        with (directory / (kind + '-' + stripe)).open('ab') as fd:
            try:
                fcntl.flock(fd, mode if wait else mode | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            yield True

    def _owner(self, tx, sid):
        if not self.service.s.account_deletion_enabled:
            raise RuleError('接口不存在', 404)
        session = tx.get('sessions', sid)
        if not session or not session.get('mobile') or not session.get('user_id'):
            raise RuleError('请先登录', 401, 'authentication_required')
        user = tx.get('users', session['user_id'])
        if not user:
            raise RuleError('请先登录', 401, 'authentication_required')
        return user

    @contextmanager
    def upload_transaction(self, sid, owner, jid):
        store = self.service.store
        if not owner or not self.service.s.account_deletion_enabled:
            with store.transaction() as tx:
                yield tx
            return
        # Record ownership before a private photo reaches disk. Committing the work cancels
        # this cleanup in the same transaction. A process crash leaves a recoverable task.
        try:
            with self.lock('work', jid):
                with store.transaction() as tx:
                    if self._owner(tx, sid)['id'] != owner:
                        raise RuleError('登录账户已更换，请重新制作', 409)
                    tx.put('erasure_tasks', jid, {'id': jid, 'jobs': [jid], 'upload_owner': owner})
                with store.transaction() as tx:
                    yield tx
                    tx.delete('erasure_tasks', jid)
        except Exception:
            self.cleanup(jid)
            raise

    def request_code(self, sid, language_header=None):
        service = self.service
        with service.store.transaction() as tx:
            owner = self._owner(tx, sid)['id']
        with self.lock('mail', owner):
            now = service.clock()
            with service.store.transaction() as tx:
                user = self._owner(tx, sid)
                if user['id'] != owner:
                    raise RuleError('请先登录', 401, 'authentication_required')
                previous = tx.get('deletion_codes', owner)
                if previous and (now - previous['sent'] < 60 or
                                 now - previous['hour'] < 3600 and previous['count'] >= 10):
                    raise RuleError('请稍后再获取删除验证码', 429, 'deletion_rate_limited')
                login = tx.get('codes', owner)
                code = f'{secrets.randbelow(1_000_000):06d}'
                while code == service.s.demo_code or login and login['hash'] == service.digest(code + owner):
                    code = f'{secrets.randbelow(1_000_000):06d}'
                digest = service.digest('delete:' + sid + ':' + code)
                continuing = previous and now - previous['hour'] < 3600
                tx.put('deletion_codes', owner, {
                    'hash': digest, 'sid': sid, 'sent': now, 'expires': now + 600, 'tries': 0,
                    'hour': previous['hour'] if continuing else now, 'count': previous['count'] + 1 if continuing else 1})
            try:
                subject, body = code_email(mail_language(language_header), 'delete', code)
                sent = service.providers.email(user['email'], subject, body, 'delete-' + uuid.uuid4().hex)
                if not sent:
                    raise RuntimeError('Missing delivery confirmation')
            except Exception:
                with service.store.transaction() as tx:
                    old = tx.get('deletion_codes', owner)
                    if old and old['hash'] == digest:
                        old['expires'] = 0
                        tx.put('deletion_codes', owner, old)
                raise RuleError('暂时无法发送删除验证码', 503, 'deletion_mail_unavailable') from None
            demo = service.s.mode == 'demo' and service.studio_mail_mode == 'simulated'
            return {'demo_code': code if demo else None}

    def confirm(self, sid, code):
        service = self.service
        with service.store.transaction() as tx:
            owner = self._owner(tx, sid)['id']
        with self.lock('mail', owner, exclusive=True):
            with service.store.transaction() as tx:
                user = self._owner(tx, sid)
                challenge = tx.get('deletion_codes', owner)
                if (user['id'] != owner or not challenge or challenge['sid'] != sid or
                        challenge['expires'] <= service.clock() or challenge['tries'] >= 5):
                    raise RuleError('删除验证码已失效', 400, 'deletion_code_expired')
                valid = hmac.compare_digest(challenge['hash'], service.digest('delete:' + sid + ':' + code))
                if not valid:
                    challenge['tries'] += 1
                    tx.put('deletion_codes', owner, challenge)
                else:
                    task = self._erase(tx, user)
            if not valid:
                raise RuleError('删除验证码不正确', 400, 'deletion_code_invalid')
        # Logical erasure, session invalidation and a durable cleanup task have already committed.
        self.cleanup(task['id'])
        return {'deleted': True}

    def _erase(self, tx, user):
        owner = user['id']
        # Abort if a supposedly dedicated database contains this customer's records from another store.
        channel = self.service.s.mobile_grant_channel
        expected_order = 'simulation' if channel == 'mobile_simulation' else channel
        job_channels = (channel,) if self.service.s.apple_commerce else (None, channel)
        if (any(row.get('user_id') == owner and not row.get('mobile') for row in tx.all('sessions')) or
            any(row.get('user_id') == owner for row in tx.all('orders')) or
            any(row.get('user_id') == owner and row.get('channel') != expected_order
                for row in tx.all('studio_orders')) or
            any(row.get('owner') == owner and key.partition(':')[0] != channel
                for key, row in tx.items('apple_account_tokens')) or
            any(row.get('user_id') == owner and (not channel or row.get('channel') != channel)
                for row in tx.all('grants')) or
            any(row.get('user_id') == owner and (not row.get('ai_consent') or
                row.get('mobile_commerce_channel') not in job_channels)
                for row in tx.all('jobs'))):
            raise RuleError('账户的数据来源需要核对', 503, 'deletion_scope_conflict')
        sessions = {key for key, row in tx.items('sessions') if row.get('user_id') == owner}
        jobs = {key for key, row in tx.items('jobs') if row.get('user_id') == owner or
                not row.get('user_id') and row.get('session_id') in sessions}
        for key, task in tx.items('erasure_tasks'):
            if task.get('upload_owner') == owner:
                jobs.update(task['jobs'])
                tx.delete('erasure_tasks', key)
        order_ids = set()
        transaction_ids = set()
        apple_events = set()
        for bucket in ('studio_orders', 'orders'):
            for key, order in tx.items(bucket):
                if order.get('user_id') == owner:
                    order_ids.add(key)
                    if order.get('transaction_id'):
                        if order.get('channel') in ('apple_sandbox', 'apple_production'):
                            apple_events.add((order['channel'], order['transaction_id']))
                        else:
                            transaction_ids.add(order['transaction_id'])
                    tx.delete(bucket, key)
        tokens = set()
        for key, account in tx.items('apple_account_tokens'):
            if account.get('owner') == owner:
                channel, token = key.split(':', 1)
                tokens.add(token)
                tx.put('erased_apple_tokens', deleted_apple_token(self.service, channel, token), {'blocked': True})
                tx.delete('apple_account_tokens', key)
        for key, row in tx.items('apple_transactions'):
            if key in order_ids or row.get('token') in tokens:
                tx.put('apple_transactions', key, {'erased': True})

        def remove(bucket, belongs):
            for key, row in tx.items(bucket):
                if belongs(key, row):
                    tx.delete(bucket, key)

        remove('mobile_tokens', lambda key, row: row['sid'] in sessions)
        remove('referrals', lambda key, row: row.get('user_id') == owner)
        remove('rates', lambda key, row: key == 'email' + owner or key.removeprefix('device') in sessions)
        remove('attempts', lambda key, row: key[:-10] == owner or key[:-10] in sessions)
        remove('requests', lambda key, row: row.get('job_id') in jobs)
        remove('studio_order_requests', lambda key, row: row.get('id') in order_ids)
        remove('grants', lambda key, row: row.get('user_id') == owner)
        remove('grant_uses', lambda key, row: row.get('user_id') == owner or row.get('job_id') in jobs)
        remove('mail', lambda key, row: row.get('job_id') in jobs)
        for key, row in tx.items('apple_notifications'):
            if row.get('owner') == owner:
                if row.get('transaction_key'):
                    tx.put('apple_transactions', row['transaction_key'], {'erased': True})
                tx.delete('apple_notifications', key)
            elif (key.partition(':')[0], row.get('transaction_id')) in apple_events:
                tx.delete('apple_notifications', key)
        for bucket in ('review', 'payment_notifications'):
            for key, row in tx.items(bucket):
                if row.get('order_id') in order_ids or row.get('transaction_id') in transaction_ids:
                    tx.delete(bucket, key)
                    tx.delete('events', key)
        for tid in transaction_ids:
            tx.delete('payment_refunds', tid)
        for key, other in tx.items('users'):
            if other.get('referrer') == owner:
                other['referrer'] = None
                tx.put('users', key, other)
        for sid in sessions:
            tx.delete('sessions', sid)
        for jid in jobs:
            for bucket in ('jobs', 'feedback', 'calibration', 'animation_batches'):
                tx.delete(bucket, jid)
        for bucket in ('users', 'codes', 'deletion_codes'):
            tx.delete(bucket, owner)
        task = {'id': uuid.uuid4().hex, 'jobs': sorted(jobs), 'mail_owner': owner,
                'mail_cutoff_ns': time.time_ns()}
        tx.put('erasure_tasks', task['id'], task)
        return task

    def cleanup(self, task_id=None):
        """An interrupted attempt may repeat every operation, including after a process restart."""
        if not self.service.s.account_deletion_enabled:
            return
        store = self.service.store
        with store.transaction() as tx:
            tasks = [tx.get('erasure_tasks', task_id)] if task_id else tx.all('erasure_tasks')
        for task in filter(None, tasks):
            try:
                for jid in task['jobs']:
                    if not re.fullmatch(r'[A-Za-z0-9_-]+', jid):
                        raise ValueError('Invalid stored work identifier')
                    with self.lock('work', jid, exclusive=True, wait=False) as acquired:
                        if not acquired:
                            break
                        if task.get('upload_owner'):
                            # This snapshot can predate a successful upload commit.
                            with store.transaction() as tx:
                                if not tx.get('erasure_tasks', task['id']):
                                    break
                        for kind in ('jobs', 'calibration'):
                            path = self.service.s.data_dir / kind / jid
                            if path.is_symlink():
                                path.unlink(missing_ok=True)
                            else:
                                try:
                                    shutil.rmtree(path)
                                except FileNotFoundError:
                                    pass
                else:
                    purge = getattr(self.service.providers, 'purge_account_mail', None)
                    if purge is not None and task.get('mail_owner'):
                        with self.lock('mail', task['mail_owner'], exclusive=True):
                            purge(task['mail_owner'], task['mail_cutoff_ns'], self.service.digest)
                    with store.transaction() as tx:
                        tx.delete('erasure_tasks', task['id'])
            except (OSError, ValueError):
                # Private paths and addresses never enter the logs. The task is still in the store.
                continue
