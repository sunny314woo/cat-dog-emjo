"""Fail closed before starting production. Print names only, never values."""
import os
import sys
import importlib.util
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.settings import LIVE_IMAGE_PROVIDERS, image_provider, required_image_env

required = ['EMJO_SESSION_SIGNING_SECRET','EMJO_MYSQL_HOST','EMJO_MYSQL_DATABASE',
 'EMJO_MYSQL_USER','EMJO_MYSQL_PASSWORD','EMJO_PUBLIC_URL','PADDLE_API_KEY','PADDLE_CLIENT_TOKEN',
 'PADDLE_PRODUCT_ID','PADDLE_PRICE_PACK_1_ID','PADDLE_WEBHOOK_SECRET',
 'RESEND_API_KEY','MAIL_FROM']
provider = image_provider()
if provider in LIVE_IMAGE_PROVIDERS:
 required.extend(required_image_env(provider))
missing = [k for k in required if not os.getenv(k) or 'PLACEHOLDER' in os.getenv(k, '')]
if provider not in LIVE_IMAGE_PROVIDERS: missing.append('EMJO_IMAGE_PROVIDER=volcengine or openai')
if os.getenv('EMJO_MODE') != 'live': missing.append('EMJO_MODE=live')
if os.getenv('EMJO_BACKGROUND_REMOVAL_MODE') == 'rembg':
 if importlib.util.find_spec('rembg') is None: missing.append('rembg dependency')
 model_home = os.getenv('U2NET_HOME', '')
 if not model_home or not (Path(model_home) / 'u2netp.onnx').is_file():
  missing.append('U2NET_HOME/u2netp.onnx')
if missing:
 print('Configuration pending: ' + ', '.join(missing)); sys.exit(1)
print('Required production configuration present; external integrations still need validation.')
