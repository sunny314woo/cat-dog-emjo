"""Server-only integration adapters."""
import base64
from dataclasses import dataclass
import hashlib
import hmac
import os
import re
import time
import httpx
from .settings import ROOT, image_provider


@dataclass(frozen=True)
class ImageOptions:
    provider: str
    model_id: str = ''
    size: str = ''
    quality: str = ''
    preview_size: str = ''
    preview_quality: str = ''

    @classmethod
    def from_env(cls, provider):
        if provider == 'openai':
            return cls(
                provider,
                model_id=os.getenv('OPENAI_IMAGE_MODEL') or 'gpt-image-2.6-flare',
                size=os.getenv('OPENAI_IMAGE_FINAL_SIZE') or '2048x2048',
                quality=os.getenv('OPENAI_IMAGE_FINAL_QUALITY') or 'medium',
                preview_size=os.getenv('OPENAI_IMAGE_PREVIEW_SIZE') or '1024x1024',
                preview_quality=os.getenv('OPENAI_IMAGE_PREVIEW_QUALITY') or 'medium',
            )
        if provider == 'volcengine':
            return cls(provider, os.getenv('VOLCENGINE_MODEL_ID', ''), os.getenv('VOLCENGINE_FINAL_SIZE', ''))
        return cls(provider)

class ProviderError(Exception):
    def __init__(self,message,code='provider_failure',diagnostics=None):
        super().__init__(message);self.code=code;self.diagnostics=diagnostics or {}

def image_error(response, active_key=None):
    # Preserve only bounded identifiers, never upstream messages, headers or bodies.
    try:
        body=response.json()
        error=body.get('error',{}) if isinstance(body,dict) else {}
        if not isinstance(error,dict):error={}
    except ValueError:
        error={}
    def identifier(value):
        if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',value):return None
        if any(key and key in value for key in (active_key,os.getenv('VOLCENGINE_API_KEY'),os.getenv('OPENAI_API_KEY'))):
            return None
        return value
    upstream=identifier(error.get('code'))
    details={'status':response.status_code,'upstream_code':upstream,
             'request_id':identifier(response.headers.get('x-request-id') or error.get('request_id'))}
    code='image_http_'+str(response.status_code)
    message='图片服务暂未完成，请稍后重试'
    if response.status_code==401:
        code,message='image_auth_failed','图片服务密钥未通过验证，请联系站点管理员更新配置'
    elif response.status_code==403:
        code,message='image_permission_failed','图片服务权限未开通，请联系站点管理员检查模型权限'
    elif response.status_code==429:
        code,message='image_rate_limited','图片服务返回限流或额度限制，请等待站点核查后再试'
        if upstream and (upstream.startswith('QuotaExceeded') or upstream in ('insufficient_quota','credit_balance_exhausted')):
            code,message='image_quota_exceeded','图片服务额度受限，请等待站点补齐额度配置'
        elif upstream=='SetLimitExceeded':
            code,message='image_spending_limit','图片服务已达到账户设置的限额，请等待站点核查'
        elif upstream=='ServerOverloaded':
            code,message='image_capacity_failed','图片服务当前繁忙，请稍后再试'
    return ProviderError(message,code,details)

def require(*names):
    missing=[n for n in names if not os.getenv(n)]
    if missing: raise ProviderError('服务配置尚未完成：'+', '.join(missing))

class Providers:
    def __init__(self, settings, image_options=None, safety_id=None, openai_key=None):
        self.settings = settings
        selected = 'demo' if settings.mode == 'demo' else getattr(settings, 'image_provider', None) or image_provider()
        self.image_options = image_options or ImageOptions.from_env(selected)
        self.safety_id = safety_id
        self.openai_key = openai_key
        self.image_usage = None

    def for_job(self, job):
        options = self.image_options
        if job.get('image_options'):
            options = ImageOptions(**job['image_options'])
        elif self.settings.mode == 'live':
            # Jobs queued before provider selection was added were created with Ark.
            legacy = ImageOptions.from_env('volcengine')
            options = ImageOptions('volcengine', job.get('model_id') or legacy.model_id,
                                   job.get('image_size') or legacy.size)
        if options.provider == 'openai' or options != self.image_options:
            return Providers(self.settings, options, job.get('user_id') or job['session_id'], self.openai_key)
        return self

    def generate(self, prompt, photos):
        if self.image_options.provider == 'demo': return (ROOT/'assets/cat-grid.png').read_bytes()
        if self.image_options.provider == 'openai': return self._openai_edit(prompt, photos, preview=False)
        require('VOLCENGINE_API_KEY')
        options = self.image_options
        if not options.model_id or not options.size:
            raise ProviderError('服务配置尚未完成：VOLCENGINE_MODEL_ID, VOLCENGINE_FINAL_SIZE')
        payload={'model':options.model_id,'prompt':prompt,
                 'image':['data:image/jpeg;base64,'+base64.b64encode(p).decode() for p in photos],
                 'size':options.size,'response_format':'b64_json','output_format':'png',
                 'watermark':False}
        with httpx.Client(timeout=180) as client:
            response=client.post(os.getenv('VOLCENGINE_BASE_URL','https://ark.cn-beijing.volces.com/api/v3').rstrip('/')+'/images/generations',
                headers={'Authorization':'Bearer '+os.environ['VOLCENGINE_API_KEY']},json=payload)
        image, _ = self._image_result(response)
        return image

    def generate_styles(self,prompt,photos):
        if self.image_options.provider == 'demo': return (ROOT/'assets/cat-styles.png').read_bytes()
        if self.image_options.provider == 'openai': return self._openai_edit(prompt, photos, preview=True)
        return self.generate(prompt,photos)

    def _openai_edit(self, prompt, photos, preview):
        options = self.image_options
        form = {
            'model': options.model_id,
            'prompt': prompt,
            'size': options.preview_size if preview else options.size,
            'quality': options.preview_quality if preview else options.quality,
            'background': 'opaque' if preview else 'transparent',
            'output_format': 'png',
            'n': '1',
        }
        files = [('image[]', (f'reference-{index}.jpg', photo, 'image/jpeg'))
                 for index, photo in enumerate(photos, 1)]
        return self._request_openai_edit(form, files)

    def generate_animation(self, prompt, sticker):
        form = {
            'model': self.image_options.model_id, 'prompt': prompt, 'n': '1',
            'size': '768x768', 'quality': 'medium', 'background': 'transparent',
            'output_format': 'gif', 'frame_count': '10', 'frame_duration_ms': '120',
        }
        files = [('image[]', ('sticker.png', sticker, 'image/png'))]
        return self._request_openai_edit(form, files)

    def _request_openai_edit(self, form, files):
        key = self.openai_key() if self.openai_key is not None else os.getenv('OPENAI_API_KEY')
        if not key:
            raise ProviderError('请先在服务器端设置 OpenAI API Key', 'image_provider_unconfigured')
        if self.safety_id:
            form['safety_identifier'] = self.safety_id
        with httpx.Client(timeout=httpx.Timeout(240, connect=15)) as client:
            response = client.post('https://api.openai.com/v1/images/edits', data=form, files=files,
                                   headers={'Authorization': 'Bearer ' + key})
        image, usage = self._image_result(response, key)
        if isinstance(usage, dict):
            inputs = usage.get('input_tokens_details') or {}
            outputs = usage.get('output_tokens_details') or {}
            if isinstance(inputs, dict) and isinstance(outputs, dict):
                counts = (inputs.get('text_tokens'), inputs.get('image_tokens'),
                          outputs.get('image_tokens', usage.get('output_tokens')))
                if all(type(count) is int and count >= 0 for count in counts):
                    self.image_usage = dict(zip(('text_input', 'image_input', 'image_output'), counts))
        return image

    @staticmethod
    def _image_result(response, active_key=None):
        if not response.is_success:
            raise image_error(response, active_key)
        try:
            body = response.json()
            rows = body['data']
            if len(rows) == 1 and rows[0]['b64_json']:
                return base64.b64decode(rows[0]['b64_json'], validate=True), body.get('usage')
        except (KeyError, IndexError, TypeError, ValueError):
            pass
        raise ProviderError('图片服务未返回单张有效母图')

    def email(self, address, subject, html, key, attachment=None):
        if self.settings.mode!='live': return 'demo-mail-'+key
        require('RESEND_API_KEY','MAIL_FROM')
        return self.send_email(os.environ['RESEND_API_KEY'], os.environ['MAIL_FROM'], address, subject, html, key, attachment)

    @staticmethod
    def send_email(api_key, sender, address, subject, html, key, attachment):
        payload={'from':sender,'to':[address],'subject':subject,'html':html}
        if attachment:
            payload['attachments']=[{'filename':'my-stickers.zip','content':base64.b64encode(attachment).decode()}]
        with httpx.Client(timeout=25) as client:
            response=client.post('https://api.resend.com/emails',json=payload,headers={
                'Authorization':'Bearer '+api_key,'Idempotency-Key':key})
            if not response.is_success: raise ProviderError('邮件发送暂未完成')
            return response.json()['id']
    def paddle(self, method, path, body=None):
        if self.settings.mode!='live': raise ProviderError('本地模式不创建支付或扣款')
        require('PADDLE_API_KEY')
        base='https://api.paddle.com' if os.getenv('PADDLE_ENVIRONMENT')=='live' else 'https://sandbox-api.paddle.com'
        try:
            with httpx.Client(timeout=25) as client:
                response=client.request(method,base+path,json=body,headers={'Authorization':'Bearer '+os.environ['PADDLE_API_KEY']})
                response.raise_for_status()
                data=response.json()['data']
                if not isinstance(data, dict):
                    raise ValueError('Invalid payment response')
                return data
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            raise ProviderError('支付服务暂未完成，请稍后重试') from exc

def verify_signature(raw, header, secret, now=None):
    fields={}
    for pair in header.split(';'):
        if '=' in pair:
            key,value=pair.split('=',1); fields.setdefault(key,[]).append(value)
    try:
        timestamp=fields['ts'][0]
        if abs((now if now is not None else time.time())-int(timestamp))>5: return False
        expected=hmac.new(secret.encode(),timestamp.encode()+b':'+raw,hashlib.sha256).hexdigest()
        return bool(secret) and any(hmac.compare_digest(expected,v) for v in fields.get('h1',[]))
    except (KeyError,ValueError): return False
