"""Run an isolated, paired HTTPS development server for an iPhone Debug build."""
import argparse
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import sys

import uvicorn
from dotenv import dotenv_values
from starlette.responses import Response

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PREFIX = '/sticker/api'
READ = re.compile(r'(me|mobile/config|account/history|generation-requests/[\w-]+|'
                  r'mobile/orders(?:/[\w-]+)?|generations/[\w-]+(?:/stickers|/delivery)?|style-previews/[\w-]+/[1-4]|'
                  r'files/[\w-]+/(?:sticker-[1-9]-408\.png|preview-[1-9]\.jpg|stickers\.zip))')
WRITE = re.compile(r'(mobile/account/(?:deletion-code|delete)|auth/(?:code|verify|logout)|style-previews|mobile/orders(?:/[\w-]+/(?:pay|cancel))?|generations/[\w-]+/(?:style|claim|feedback|unlock|delivery/retry))')


def configure_matting(python=None, home=None):
    """Use an installed CPU runtime and an existing, verified u2netp model."""
    local = ROOT / '.local-data' / 'matting-investigation-20261018'
    specified_home = home or os.getenv('U2NET_HOME')
    homes = [Path(specified_home).expanduser()] if specified_home else [Path.home() / '.u2net', local / 'models']
    models = [folder / 'u2netp.onnx' for folder in homes]
    expected = '309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8'
    model = next((path for path in models if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected), None)
    if model is None:
        raise ValueError('未找到已验证的 u2netp.onnx。请通过 --u2net-home 指定已有模型目录。')
    model = model.resolve()
    specified_python = python or os.getenv('EMJO_MATTING_PYTHON')
    candidates = [Path(specified_python).expanduser()] if specified_python else [Path(sys.executable), local / 'venv/bin/python']
    # Keep the venv symlink in the executable path. Resolving it would run the base Python.
    env = {k: os.environ[k] for k in ('HOME', 'LANG', 'PATH') if k in os.environ}
    env.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', NUMBA_NUM_THREADS='1')
    probe = ('import sys; from PIL import Image; from scipy.ndimage import binary_fill_holes; '
             'from rembg import new_session; '
             'new_session("u2net_custom", model_path=sys.argv[1], providers=["CPUExecutionProvider"])')
    for candidate in candidates:
        try:
            subprocess.run([str(candidate.absolute()), '-I', '-c', probe, str(model)], env=env, timeout=90,
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (subprocess.SubprocessError, OSError):
            continue
        os.environ.update(EMJO_MATTING_PYTHON=str(candidate.absolute()), EMJO_MATTING_MODEL=str(model),
                          U2NET_HOME=str(model.parent), EMJO_BACKGROUND_REMOVAL_MODE='rembg')
        return
    raise ValueError('无法用本地 rembg 与 CPU ONNX Runtime 加载模型。请通过 --matting-python 指定装有 server/requirements-matting.txt 的 Python。')


def credentials(folder, host):
    key, cert = folder / 'server.key', folder / 'server.pem'
    pair_file, host_file = folder / 'pair', folder / 'host'
    valid_cert = cert.is_file() and subprocess.run(
        ['openssl', 'x509', '-in', str(cert), '-checkend', '86400', '-noout'], capture_output=True
    ).returncode == 0
    if not host_file.is_file() or host_file.read_text() != host or not valid_cert or not key.is_file():
        config = folder / 'openssl.cnf'
        config.write_text(f'[req]\nprompt=no\ndistinguished_name=name\nx509_extensions=server\n'
                          f'[name]\nCN={host}\n[server]\nsubjectAltName=IP:{host}\n'
                          'extendedKeyUsage=serverAuth\nkeyUsage=digitalSignature,keyEncipherment\n'
                          'basicConstraints=critical,CA:FALSE\n')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-sha256', '-nodes',
                        '-days', '30', '-config', str(config), '-keyout', str(key), '-out', str(cert)],
                       capture_output=True, check=True)
        host_file.write_text(host)
    if not pair_file.exists():
        pair_file.write_text(secrets.token_urlsafe(32))
    return key, cert, pair_file.read_text()


def paired(app, pair):
    async def wrapper(scope, receive, send):
        if scope['type'] != 'http':
            return await app(scope, receive, send)
        headers = dict(scope['headers'])
        method = scope['method']
        path = scope['path'].removeprefix(PREFIX + '/')
        allowed = ((method == 'GET' and READ.fullmatch(path)) or
                   (method == 'POST' and WRITE.fullmatch(path)) or
                   (method == 'DELETE' and re.fullmatch(r'style-previews/[\w-]+', path)))
        if (not scope['path'].startswith(PREFIX + '/') or not allowed or headers.get(b'x-emjo-client') != b'ios' or
                not secrets.compare_digest(headers.get(b'x-sticker-test-pair', b''), pair.encode())):
            return await Response(status_code=404)(scope, receive, send)
        return await app(scope, receive, send)
    return wrapper


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1', help='private Mac IPv4 address reachable by the phone')
    parser.add_argument('--port', type=int, default=4185)
    parser.add_argument('--provider', choices=['demo', 'openai', 'volcengine'], default='demo')
    parser.add_argument('--matting-python', type=Path, help='Python interpreter with the installed rembg CPU dependencies')
    parser.add_argument('--u2net-home', type=Path, help='directory containing the preinstalled u2netp.onnx model')
    parser.add_argument('--state', type=Path, help='private data and generated Debug.xcconfig directory')
    args = parser.parse_args()
    ip = ipaddress.IPv4Address(args.host)
    allowed = ['10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.0/8']
    if not any(ip in ipaddress.ip_network(net) for net in allowed):
        parser.error('--host must be loopback or a private LAN interface')
    os.umask(0o077)
    folder = (args.state or ROOT / '.local-data' / ('ios-studio-' + args.provider)).resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    key, cert, pair = credentials(folder, str(ip))
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    config = folder / 'Debug.xcconfig'
    config.write_text('EMJO_URL_SLASH = /\n' + f'EMJO_STUDIO_ROOT = https:$(EMJO_URL_SLASH)$(EMJO_URL_SLASH){ip}:{args.port}{PREFIX}\n'
                      + f'EMJO_STUDIO_CERTIFICATE = {digest}\nEMJO_STUDIO_PAIR = {pair}\n')
    # No production database, mail, billing, or webhook configuration is loaded.
    if args.provider == 'volcengine':
        for name, value in dotenv_values(ROOT / '.env.image-test', interpolate=False).items():
            if value and (name.startswith(('VOLCENGINE_', 'EMJO_MATTING_', 'EMJO_REMBG_'))
                          or name in {'EMJO_BACKGROUND_REMOVAL_MODE', 'EMJO_FONT_PATH', 'U2NET_HOME'}):
                os.environ.setdefault(name, value)
    os.environ.update(EMJO_MODE='demo', EMJO_DATA_DIR=str(folder / 'data'), EMJO_PUBLIC_URL=f'https://{ip}:{args.port}/sticker',
                      EMJO_ASSET_URL='', EMJO_CALIBRATION_ENABLED='false', EMJO_DEBUG_RETAIN_ASSETS='false')
    from server.main import create_app
    from server.settings import Settings, required_image_env
    from server.studio_local import StudioProviders
    if args.provider != 'demo':
        missing = [name for name in required_image_env(args.provider) if args.provider != 'openai' and not os.getenv(name)]
        if missing:
            parser.error('Missing local image provider configuration: ' + ', '.join(missing))
        try:
            configure_matting(args.matting_python, args.u2net_home)
        except (ValueError, OSError) as error:
            parser.error(str(error))
    settings = Settings(mobile_commerce_simulation=True, studio_only=False, apple_environment='disabled')
    api = create_app(settings=settings, providers=StudioProviders(settings, folder, args.provider))
    print(f'Studio ({args.provider}) at https://{ip}:{args.port}, build with -xcconfig {config}', flush=True)
    uvicorn.run(paired(api, pair), host=str(ip), port=args.port, ssl_keyfile=str(key), ssl_certfile=str(cert),
                access_log=False, proxy_headers=False, log_level='warning')


if __name__ == '__main__':
    main()
