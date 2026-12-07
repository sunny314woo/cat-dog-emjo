"""Run the opt-in pet sticker style lab against the configured image API."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from zipfile import ZipFile

from dotenv import load_dotenv
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.expressive_prompts import build_pack, PET_CELL_VIEWS
from server.imaging import prepare_pack, read_upload
from server.providers import ImageOptions, ProviderError, Providers
from server.scene_packs import SCENES

KEY = 'photo_real_cutout'
STYLE_LINE = '统一画风：'
CELLS = SCENES['social'].cells()
CELLS[3] = CELLS[3] | {'label':'生气了','emotion':'生气了'}
CELLS[5] = CELLS[5] | {'label':'惊讶','emotion':'惊讶'}
TRANSIENT = {'image_rate_limited','image_capacity_failed','image_http_502','image_http_503'}


def load_json(path):
    return json.loads(path.read_text())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')
    temporary.replace(path)


def digest(data):
    return sha256(data).hexdigest()


def style_prompt(style, framing):
    base = build_pack(KEY,1,False,True,'social',pet_framing=framing)
    lines = base.splitlines()
    for index,line in enumerate(lines):
        if line.startswith(STYLE_LINE):
            lines[index] = STYLE_LINE+style['brief']
        if line.startswith('4. '):
            lines[index] = (
                '4. 生气：鼻尖明确转向画面右侧，眉眼收紧、耳根往后、嘴紧闭，'
                '头颈向前压出角度。两眼协调。身体可见时用四足自然压低重心。'
                + PET_CELL_VIEWS['social'][3]
            )
    lines.extend((
        '指定眼神格仍按原照，不受以下夸张表演要求影响。四肢只画原照有依据的取景范围。',
        '5格用轻点头与柔和闭嘴笑表达感谢。7格用低垂眼色、轻垂嘴角和收肩表达委屈，保留鼻口和眼睛。',
        '检查四肢、脸朝向和嘴形，4格明确向画面右侧，5格明确向画面左侧，不镜像不对称花纹。'
    ))
    return '\n'.join(lines)


def call_image(provider, preview, prompt, inputs, path):
    path.mkdir(parents=True, exist_ok=True)
    raw = path/'api.png'
    config = {'prompt':prompt,'inputs':[digest(item) for item in inputs],
              'options':asdict(provider.image_options),'phase':'preview' if preview else 'pack'}
    ledger = path/'request.json'
    if ledger.exists() and load_json(ledger)!=config:
        raise ValueError(f'{path}: input, prompt or model changed for this saved attempt')
    write_json(ledger,config)
    metadata = path/'api.json'
    if not raw.exists():
        method = provider.generate_styles if preview else provider.generate
        for trial in range(3):
            try:
                image = method(prompt,inputs)
                break
            except ProviderError as exc:
                write_json(path/'api-error.json', {'code':exc.code,'diagnostics':exc.diagnostics})
                if trial==2 or exc.code not in TRANSIENT:
                    raise
                time.sleep(5*(trial+1))
        temporary = raw.with_suffix('.part')
        temporary.write_bytes(image)
        write_json(metadata,{'sha256':digest(image),'usage':provider.image_usage,'attempt':trial+1})
        temporary.replace(raw)
    image=raw.read_bytes()
    if not metadata.exists() or digest(image)!=load_json(metadata)['sha256']:
        raise ValueError(f'{path}: cached image does not match its API ledger')
    return image


def photo_for(case):
    return read_upload((ROOT/case['photo']).read_bytes())


def preview_prompt(style, framing):
    scope = '严格头颈范围，无四肢或尾巴。' if framing=='head' else '保留原照可见的身体和腿。'
    return ('从原照生成一张独立的居中宠物贴纸样张。锁定原照姿势、眼形、开合、'
            '视线、左右花纹、耳型和吻部。'+scope+'纯白背景，完整轮廓、留出白边。'+style['brief'])


def reference_for(provider, run, case, style, photo):
    reference = case.get('references',{}).get(style.get('reference_id',style['id']))
    if reference:
        return (ROOT/reference).read_bytes()
    path = run/'references'/style['id']/case['id']
    prompt = preview_prompt(style,case.get('framing'))
    raw = call_image(provider,True,prompt,[photo],path)
    jpg = path/'reference.jpg'
    if not jpg.exists():
        with Image.open(BytesIO(raw)) as source:
            source.convert('RGB').save(jpg,quality=95)
    return jpg.read_bytes()


def deliver(run, phase, style, case, options):
    folder = run/phase/style['id']/case['id']
    folder.mkdir(parents=True,exist_ok=True)
    status = folder/'result.json'
    provider = Providers(SimpleNamespace(mode='test',image_provider='openai'),options,
                         safety_id='emjo-local-style-lab')
    photo = photo_for(case)
    reference = reference_for(provider,run,case,style,photo)
    prompt = style_prompt(style,case.get('framing'))
    raw = call_image(provider,False,prompt,[photo,reference],folder)
    (folder/'photo.jpg').write_bytes(photo)
    (folder/'reference.jpg').write_bytes(reference)
    delivery = folder/'delivery'
    try:
        archive = delivery/'stickers.zip'
        if not archive.exists():
            prepare_pack(raw,delivery,False,'alpha_only',expressions=CELLS,
                         outline_px=style['outline'],scene={'id':'style-lab','name':'风格测试'},
                         reject_clipped_canvas=True)
        with ZipFile(archive) as package:
            ok = len(package.namelist())==47 and package.testzip() is None
        if not ok:
            raise ValueError('ZIP 文件数或完整性校验未通过')
    except (ValueError,OSError) as exc:
        write_json(status,{'exported':False,'issue':str(exc)})
    else:
        write_json(status,{'exported':True})
    print(phase,style['id'],case['id'],'ZIP' if load_json(status)['exported'] else '仅保留母图',flush=True)


def run_jobs(run, phase, designs, cases, options, workers):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda job: deliver(run,phase,*job,options),
                      [(design,case) for design in designs for case in cases]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config',type=Path)
    parser.add_argument('--workers',type=int,default=6,choices=range(1,7))
    parser.add_argument('--baseline-only',action='store_true')
    args = parser.parse_args()
    load_dotenv(ROOT/'.env.image-test',override=True,interpolate=False)
    settings = load_json(args.config)
    run = args.config.resolve().parent
    options = ImageOptions.from_env('openai')
    if not os.getenv('OPENAI_API_KEY'):
        parser.error('缺少 .env.image-test 中的图像 API 配置')
    if 'styles' not in settings:
        from style_lab_review import design_directions
        settings['styles'] = design_directions(run,settings)
    write_json(run/'resolved-config.json',settings)
    designs = settings['styles']
    pilot = settings['pilot']
    if len(designs)!=9 or len({style['id'] for style in designs})!=9:
        parser.error('需要九个不同 ID 的风格')
    stress=settings['stress']
    if len(pilot)!=2 or len(stress)!=4 or len({case['id'] for case in pilot+stress})!=6:
        parser.error('需要两个独立初选样本与四个独立压力样本')
    run_jobs(run,'round-1',designs,pilot,options,args.workers)
    if not args.baseline_only:
        from style_lab_review import evolve
        evolve(run,settings,options,args.workers)
        from style_lab_report import render
        print(render(run,settings))


if __name__=='__main__':
    main()
