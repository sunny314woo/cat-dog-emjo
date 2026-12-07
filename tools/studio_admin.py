"""Loopback settings and local test mailbox for the standalone sticker App server."""
import argparse
from email.parser import BytesHeaderParser
from email.policy import default
from html import escape
from pathlib import Path
import os
import re
import secrets
import sys
from urllib.parse import parse_qs, quote

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.studio_local import StudioCredentials, studio_image_options

LAUNCHER = 'App 服务设置.html'
CSS = '''
*{box-sizing:border-box}body{font:16px/1.6 system-ui,sans-serif;background:#f7f6f9;color:#251e2a;margin:0}
main{max-width:44rem;margin:7vh auto;padding:0 1.2rem}h1{font-size:1.8rem;line-height:1.2}
section{margin:1.2rem 0;background:white;border:1px solid #dcd6e1;border-radius:14px;padding:1.2rem}
h2{font-size:1.12rem;margin:0}p{margin:.55rem 0 .85rem}input{display:block;width:100%;font:inherit;padding:.55rem;border:1px solid #8c8094;border-radius:6px}
button{font:inherit;margin:.7rem .55rem 0 0;padding:.38rem .85rem;border:1px solid #553967;background:#553967;color:white;border-radius:8px;cursor:pointer}a{color:#57356a}
.status{border-left:3px solid #77528a;background:#f1ebf7;padding:.6rem .8rem}small{color:#605665}ul{padding-left:1.3rem}
'''


def page(title, body):
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>' + escape(title) + '</title><style>' + CSS + '</style><main><h1>' + escape(title) + '</h1>' + body + '</main></html>'


def control_app(folder, port=4187, model_check=None):
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    credentials = StudioCredentials(folder)
    public = f'http://127.0.0.1:{port}'
    host = f'127.0.0.1:{port}'
    ticket = secrets.token_urlsafe(40)
    session = secrets.token_urlsafe(40)
    csrf = secrets.token_urlsafe(32)
    script_nonce = secrets.token_urlsafe(24)
    inbox = folder / 'mailbox'
    model = studio_image_options('openai').model_id
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    login_form = (f'<form method="post" action="{public}/open"><input type="hidden" name="ticket" value="{ticket}">'
                  '<button>进入本机服务设置</button></form>')
    launcher = folder / LAUNCHER
    launcher.write_text(page('贴纸 App · 本机服务设置', login_form +
        '<script>document.forms[0].submit()</script>'), encoding='utf-8')
    launcher.chmod(0o600)

    def authenticated(request):
        return secrets.compare_digest(request.cookies.get('studio_admin', '').encode(), session.encode())

    @app.middleware('http')
    async def local_only(request, next_handler):
        if (not request.client or request.client.host != '127.0.0.1' or request.headers.get('host') != host):
            return Response(status_code=403)
        response = await next_handler(request)
        response.headers.update({
            'Cache-Control':'no-store', 'Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff',
            'Content-Security-Policy':f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{script_nonce}'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        })
        return response

    async def fields(request):
        if request.headers.get('content-type', '').split(';')[0] != 'application/x-www-form-urlencoded':
            return {}
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > 4096: return {}
            data.extend(chunk)
        try:
            values = parse_qs(data.decode('utf-8'), max_num_fields=4)
        except (UnicodeError, ValueError):
            return {}
        return {key:items[0] for key,items in values.items() if len(items) == 1}

    def dashboard(message=''):
        ready = bool(credentials.key())
        status = '已保存' if ready else '待填写'
        notice = f'<p class="status" role="status">{escape(message)}</p>' if message else ''
        hidden = f'<input type="hidden" name="csrf" value="{csrf}">'
        body = (notice + f'<section><h2>OpenAI 图像服务 · {status}</h2><p>当前模型 <b>{escape(model)}</b>。'
                '在 iPhone 上确认上传后，风格预览和九张成品分别调用一次图像服务。</p>'
                f'<form method="post" action="/key">{hidden}<label for="key">OpenAI API Key</label>'
                '<input id="key" type="password" name="key" autocomplete="new-password" autocapitalize="none" spellcheck="false" required maxlength="512">'
                '<button type="submit">保存密钥</button></form>'
                '<small>密钥只保存在这台 Mac 的 App 服务目录，保存后下次调用即时生效。</small>')
        if ready:
            body += f'<form method="post" action="/check">{hidden}<button>检查模型访问权限</button></form><small>检查只查询模型信息，不上传照片。</small>'
        body += '</section><section><h2>本机测试收件箱</h2>'
        files = sorted(inbox.glob('*.eml'), key=lambda f:f.stat().st_mtime, reverse=True)[:25]
        if files:
            body += '<ul>'
            for item in files:
                if not re.fullmatch(r'[a-f0-9]{64}\.eml', item.name): continue
                with item.open('rb') as mail: headers = BytesHeaderParser(policy=default).parsebytes(mail.read(8192))
                body += f'<li><a href="/mail/{item.name}">{escape(str(headers.get("Subject","邮件")))}</a> · {escape(str(headers.get("To","")))}</li>'
            body += '</ul><small>打开邮件文件可查看正文及交付附件。</small>'
        else:
            body += '<p>暂无测试邮件。使用本地邮件模式登录或解锁作品后，可在这里查看邮件。</p>'
        # Some embedded browsers turn a form navigation into GET. Keep credentials
        # inside a same-origin POST body and update the existing document in place.
        submit = '''<p id="save-status" role="status"></p><script nonce="%s">
document.addEventListener('submit', async event => {
  const form = event.target;
  if (!form.matches('form[action="/key"], form[action="/check"]')) return;
  event.preventDefault();
  const status = document.getElementById('save-status');
  const button = form.querySelector('button');
  const data = new URLSearchParams(new FormData(form));
  button.disabled = true;
  status.textContent = '正在处理…';
  try {
    const response = await fetch(form.action, {method:'POST', body:data, credentials:'same-origin'});
    if (!response.ok) {
      status.textContent = response.status === 403 ? '设置会话已过期，请重新打开 Mac 上的「App 服务设置.html」。' : '保存请求失败，请重试。';
      return;
    }
    const next = new DOMParser().parseFromString(await response.text(), 'text/html');
    document.querySelector('main').replaceChildren(...next.querySelector('main').children);
  } catch {
    status.textContent = '未连上本机设置服务，请重试。';
  } finally {
    button.disabled = false;
  }
});
</script>''' % script_nonce
        return HTMLResponse(page('贴纸 App · 本机服务设置', body + '</section>' + submit))

    @app.get('/')
    @app.get('/open')
    @app.get('/key')
    @app.get('/check')
    def home(request:Request):
        if authenticated(request): return dashboard()
        return HTMLResponse(page('贴纸 App · 本机服务设置',
            '<p>请从 Finder 打开本机专用入口。</p><section><code>' + escape(str(launcher)) + '</code></section>'))

    @app.post('/open')
    async def open_local(request:Request):
        data = await fields(request)
        if request.headers.get('origin') not in (None, 'null', public) or not secrets.compare_digest(data.get('ticket','').encode(), ticket.encode()):
            return Response(status_code=403)
        response = dashboard()
        response.set_cookie('studio_admin', session, httponly=True, samesite='strict', max_age=8*3600)
        return response

    async def authorize(request):
        if not authenticated(request) or request.headers.get('origin') != public:
            return None
        data = await fields(request)
        if not secrets.compare_digest(data.get('csrf','').encode(), csrf.encode()):
            return None
        return data

    @app.post('/key')
    async def save(request:Request):
        data = await authorize(request)
        if data is None: return Response(status_code=403)
        try: credentials.save(data.get('key',''))
        except ValueError as error: return dashboard(str(error))
        except OSError: return dashboard('本机未能写入配置，请检查服务目录的空间和权限。')
        return dashboard('密钥已保存。可以检查模型访问权限。')

    @app.post('/check')
    async def check(request:Request):
        if await authorize(request) is None: return Response(status_code=403)
        key = credentials.key()
        if not key: return dashboard('请先保存 API Key。')
        try:
            async with httpx.AsyncClient(transport=model_check, timeout=10, follow_redirects=False) as client:
                result = await client.get('https://api.openai.com/v1/models/' + quote(model, safe=''),
                                          headers={'Authorization': 'Bearer ' + key})
        except httpx.HTTPError:
            return dashboard('暂时无法连接 OpenAI，请稍后再试。')
        if result.status_code == 200: return dashboard('OpenAI 已确认可以读取该模型。实际出图在手机确认制作后验证。')
        messages = {401:'OpenAI 未接受此密钥，请检查后重新保存。',403:'此密钥没有读取模型资料的权限，请核对项目权限。',
                    404:'当前项目无法查询此模型，请核对模型名称和访问权限。',429:'OpenAI 返回限流或额度限制，请检查项目额度。'}
        return dashboard(messages.get(result.status_code, f'OpenAI 返回 HTTP {result.status_code}，请稍后重试。'))

    @app.get('/mail/{name}')
    def mail_file(name:str, request:Request):
        if not authenticated(request) or not re.fullmatch(r'[a-f0-9]{64}\.eml', name): return Response(status_code=404)
        path = inbox / name
        if not path.is_file(): return Response(status_code=404)
        return FileResponse(path, media_type='message/rfc822', filename='贴纸测试邮件.eml')

    return app


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, default=ROOT / '.local-data' / 'ios-studio-openai')
    parser.add_argument('--port', type=int, default=4187)
    args = parser.parse_args()
    os.umask(0o077)
    print(f'本机设置入口：{args.state / LAUNCHER}', flush=True)
    uvicorn.run(control_app(args.state, args.port), host='127.0.0.1', port=args.port,
                access_log=False, log_level='warning', proxy_headers=False)
