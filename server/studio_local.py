"""Private settings and transport adapters for the standalone App development service."""
from email.message import EmailMessage
from email.policy import SMTP
import hashlib
import os
from pathlib import Path
import tempfile

from .providers import ImageOptions, Providers


class StudioCredentials:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.path = self.folder / 'openai.secret'

    def key(self):
        try:
            return self.path.read_text(encoding='ascii').strip()
        except FileNotFoundError:
            return ''

    def save(self, value):
        value = value.strip()
        if not value.startswith('sk-') or not 12 <= len(value) <= 512 or not value.isascii() or not value.isprintable() or ' ' in value:
            raise ValueError('请输入完整的 OpenAI API Key。')
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as temp:
            temp.write(value.encode('ascii'))
            temp.flush()
            os.fsync(temp.fileno())
        try:
            os.replace(temp.name, self.path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def studio_image_options(provider):
    if provider != 'openai':
        return ImageOptions.from_env(provider)
    return ImageOptions('openai', model_id=os.getenv('EMJO_STUDIO_OPENAI_MODEL') or 'gpt-image-2.6-flare',
                        size='2048x2048', quality='medium', preview_size='1024x1024', preview_quality='medium')


class StudioProviders(Providers):
    def __init__(self, settings, folder, provider):
        folder = Path(folder)
        self.credentials = StudioCredentials(folder)
        super().__init__(settings, studio_image_options(provider), openai_key=self.credentials.key)
        self.inbox = folder / 'mailbox'
        self.mail_key = os.getenv('EMJO_STUDIO_RESEND_API_KEY', '')
        self.mail_from = os.getenv('EMJO_STUDIO_MAIL_FROM', '')
        if bool(self.mail_key) != bool(self.mail_from):
            raise ValueError('独立 App 邮件服务需同时配置 EMJO_STUDIO_RESEND_API_KEY 和 EMJO_STUDIO_MAIL_FROM。')
        self.mobile_delivery_mode = 'provider' if self.mail_key else 'simulated'

    @property
    def image_generation_ready(self):
        return self.image_options.provider != 'openai' or bool(self.credentials.key())

    def purge_account_mail(self, owner, cutoff_ns, digest):
        from email import policy
        from email.parser import BytesHeaderParser
        # Also remove historical demo mail written before an account could be erased.
        if not self.inbox.exists():
            return
        for file in self.inbox.iterdir():
            if not (file.suffix == '.eml' or file.name.startswith(('.emjo-mail-', 'tmp'))):
                continue
            if not file.is_file() or file.is_symlink() or file.stat().st_mtime_ns > cutoff_ns:
                continue
            with file.open('rb') as stream:
                lines = []
                for line in stream:
                    if line in (b'\r\n', b'\n'): break
                    lines.append(line)
            recipient = BytesHeaderParser(policy=policy.default).parsebytes(b''.join(lines)).get('To')
            if recipient and any(digest(addr.addr_spec.strip().casefold()) == owner for addr in recipient.addresses):
                file.unlink(missing_ok=True)

    def email(self, address, subject, html, key, attachment=None):
        if self.mobile_delivery_mode == 'provider':
            return self.send_email(self.mail_key, self.mail_from, address, subject, html, key, attachment)
        self.inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
        message_id = hashlib.sha256(key.encode()).hexdigest()
        dest = self.inbox / (message_id + '.eml')
        if not dest.exists():
            msg = EmailMessage(policy=SMTP)
            msg['From'] = 'My Pet Stickers <studio@localhost.invalid>'
            msg['To'] = address
            msg['Subject'] = subject
            msg['Message-ID'] = '<' + message_id + '@localhost.invalid>'
            msg.set_content(html, subtype='html', charset='utf-8')
            if attachment:
                msg.add_attachment(attachment, maintype='application', subtype='zip', filename='my-stickers.zip')
            with tempfile.NamedTemporaryFile(dir=self.inbox, prefix='.emjo-mail-', delete=False) as temp:
                temp.write(msg.as_bytes())
            try:
                os.link(temp.name, dest)
            except FileExistsError:
                pass
            finally:
                Path(temp.name).unlink(missing_ok=True)
        return 'local-' + message_id
