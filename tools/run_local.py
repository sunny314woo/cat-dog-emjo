"""Run the sample demo or the loopback-only image test."""
import argparse
from pathlib import Path
import os
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import uvicorn
from dotenv import load_dotenv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', help='run real image generation without shop checkout')
    parser.add_argument('--provider', choices=('openai', 'volcengine'), help='image provider for --test')
    args = parser.parse_args()
    if args.provider and not args.test:
        parser.error('--provider requires --test')

    port = 4173
    if args.test:
        port = 4174
        provider = args.provider or 'openai'
        load_dotenv(ROOT / '.env.image-test', override=True, interpolate=False)
        os.environ.update(
            EMJO_MODE='test',
            EMJO_IMAGE_PROVIDER=provider,
            EMJO_DATA_DIR=str(ROOT / '.local-data' / f'image-test-{provider}'),
            EMJO_PUBLIC_URL=f'http://127.0.0.1:{port}/sticker',
            EMJO_ASSET_URL='',
            EMJO_CALIBRATION_ENABLED='false',
        )
        from server.settings import required_image_env
        missing = [key for key in required_image_env(provider) if not os.getenv(key)]
        if missing:
            parser.error('本机生图测试缺少配置 ' + ', '.join(missing))
        print(f'本机生图测试（{provider}） http://127.0.0.1:{port}/sticker/', flush=True)
    else:
        os.environ['EMJO_MODE'] = 'demo'
        os.environ.setdefault('EMJO_DATA_DIR', str(ROOT / '.local-data'))
        os.environ.setdefault('EMJO_PUBLIC_URL', f'http://127.0.0.1:{port}/sticker')

    uvicorn.run('server.main:app', host='127.0.0.1', port=port, log_level='warning', proxy_headers=False)


if __name__ == '__main__':
    main()
