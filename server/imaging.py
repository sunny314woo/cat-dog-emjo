from io import BytesIO
from pathlib import Path
import hashlib
import os
import subprocess
import sys
import tempfile
import zipfile
from PIL import Image, ImageOps, ImageDraw, ImageFont, ImageFilter
from .catalog import EXPRESSIONS
from .slicing import extract_subjects, fit_subject

Image.MAX_IMAGE_PIXELS = 40_000_000

def messages_png(folder: Path, cell: int) -> Path:
    """Content-addressed so repaired masters invalidate an existing export."""
    original=(folder/f'sticker-{cell}.png').read_bytes()
    fingerprint=hashlib.sha256(original).hexdigest()
    target=folder/f'.messages-v1-{cell}-{fingerprint}.png'
    if target.is_file():
        return target
    with Image.open(BytesIO(original)) as image:
        if image.format!='PNG' or image.size!=(512,512):
            raise ValueError('Invalid sticker master')
        result=image.convert('RGBA').resize((408,408),Image.Resampling.LANCZOS)
    alpha=result.getchannel('A')
    if alpha.getextrema()[0]!=0 or not alpha.getbbox():
        raise ValueError('Invalid sticker transparency')
    with tempfile.NamedTemporaryFile(dir=folder,prefix='.messages-export-',delete=False) as output:
        temporary=Path(output.name)
    try:
        result.save(temporary,format='PNG',optimize=True)
        if temporary.stat().st_size>=500_000:
            raise ValueError('Sticker exceeds Messages size limit')
        os.replace(temporary,target)
    finally:
        temporary.unlink(missing_ok=True)
    return target

def read_upload(content: bytes, max_pixels=40_000_000, edge=2048) -> bytes:
    with Image.open(BytesIO(content)) as image:
        if image.format not in ('JPEG','PNG','WEBP') or image.width*image.height > max_pixels:
            raise ValueError('请使用符合大小限制的 JPG、PNG 或 WebP')
        if getattr(image, 'n_frames', 1) != 1: raise ValueError('请上传静态照片')
        image = ImageOps.exif_transpose(image).convert('RGB')
        image.thumbnail((edge,edge), Image.Resampling.LANCZOS)
        result=BytesIO(); image.save(result, 'JPEG', quality=92)
        return result.getvalue()  # Re-encoding also strips EXIF and location metadata.

def has_transparency(image):
    if image.mode != 'RGBA': return False
    hist = image.getchannel('A').histogram()
    total=image.width*image.height
    return sum(hist[:32]) > total*.025 and sum(hist[160:]) > total*.03

def remove_background(image, folder):
    with tempfile.TemporaryDirectory(prefix='matting-',dir=folder) as temporary:
        source=Path(temporary)/'input.png';target=Path(temporary)/'output.png'
        image.save(source)
        # Do not pass provider credentials to the image-only subprocess.
        env={k:os.environ[k] for k in ('PATH','HOME','LANG','U2NET_HOME') if k in os.environ}
        interpreter=os.getenv('EMJO_MATTING_PYTHON') or sys.executable
        command=[interpreter,str(Path(__file__).with_name('matting_worker.py')),str(source),str(target)]
        if model:=os.getenv('EMJO_MATTING_MODEL'):
            command.append(model)
        try:
            subprocess.run(command,
                           env=env,timeout=120,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except (subprocess.SubprocessError,OSError) as exc:
            raise ValueError('本地抠图未完成，请检查抠图依赖与模型文件') from exc
        with Image.open(target) as output:
            output.load();return output.convert('RGBA')

def prepare_styles(source,folder,demo=False):
    folder.mkdir(parents=True,exist_ok=True)
    with Image.open(BytesIO(source)) as image:
        image.load()
        if not .97<=image.width/image.height<=1.03:raise ValueError('风格预览母图必须为正方形')
        # Preview cells are references, not transparent sticker deliverables.
        for i in range(4):
            x,y=i%2,i//2
            crop=image.crop((round(x*image.width/2),round(y*image.height/2),
                             round((x+1)*image.width/2),round((y+1)*image.height/2)))
            background=Image.new('RGB',crop.size,'white')
            if crop.mode=='RGBA':background.paste(crop,mask=crop.getchannel('A'))
            else:background.paste(crop.convert('RGB'))
            background.save(folder/f'style-reference-{i+1}.jpg',quality=95)
            background.thumbnail((512,512),Image.Resampling.LANCZOS)
            if demo:
                ImageDraw.Draw(background).text((12,12),'DEMO',fill='black')
            background.save(folder/f'style-choice-{i+1}.jpg',quality=88)

def font(size):
    candidates=[os.getenv('EMJO_FONT_PATH',''), '/System/Library/Fonts/PingFang.ttc', '/System/Library/Fonts/STHeiti Medium.ttc',
                '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']
    for name in candidates:
        if name and Path(name).exists(): return ImageFont.truetype(name,size)
    raise ValueError('请配置支持中文的 EMJO_FONT_PATH，不能输出缺字贴纸')

def validate_grid_boundaries(image):
    """Reject occupied cut lines; this is a guard, not a semantic matting guarantee."""
    alpha=image.getchannel('A')
    for axis in ('x','y'):
        length=image.height if axis=='x' else image.width
        dimension=image.width if axis=='x' else image.height
        for fraction in (1,2):
            cut=round(dimension*fraction/3)
            occupied=sum(any(alpha.getpixel((p,q) if axis=='x' else (q,p))>128
                             for p in range(max(0,cut-1),min(dimension,cut+2)))
                         for q in range(length))
            if occupied>max(3,length*.01):
                raise ValueError('主体跨越九宫格切线，不能直接等分交付；需要重新生成合格留白的母图')

def validate_canvas_edges(image):
    """Reject a solid subject cut off by the provider's canvas."""
    width, height = image.size
    alpha = image.getchannel('A').point(lambda value: 255 if value > 128 else 0)
    run = b'\xff' * max(4, round(min(width, height) * .004))
    edges = ((0, 0, 1, height), (0, 0, width, 1),
             (width - 1, 0, width, height), (0, height - 1, width, height))
    if any(run in alpha.crop(edge).tobytes() for edge in edges):
        raise ValueError('主体在九宫格画布外缘被截断，需要重新生成留有边距的母图')

def add_white_outline(sticker, radius):
    edge = Image.new('RGBA', sticker.size, 'white')
    edge.putalpha(sticker.getchannel('A').filter(ImageFilter.MaxFilter(radius * 2 + 1)))
    return Image.alpha_composite(edge, sticker)


def group_grid_subjects(image, core_threshold):
    """Keep every foreground member in each cell and reject art at shared edges."""
    validate_grid_boundaries(image)
    validate_canvas_edges(image)
    width, height = image.size
    x_edges = [round(width * i / 3) for i in range(4)]
    y_edges = [round(height * i / 3) for i in range(4)]
    stickers = []
    for row in range(3):
        for column in range(3):
            cell = image.crop((x_edges[column], y_edges[row], x_edges[column + 1], y_edges[row + 1]))
            alpha = cell.getchannel('A')
            if sum(alpha.histogram()[core_threshold + 1:]) < max(16, cell.width * cell.height * .01):
                raise ValueError('合照九宫格中有贴纸为空或前景太小')
            stickers.append(cell.crop(alpha.getbbox()))
    return stickers


def prepare_pack(source: bytes, folder: Path, captions=True, background_mode='alpha_only', strict_boundaries=True,
                 *, expressions=EXPRESSIONS, outline_px=0, scene=None, reject_clipped_canvas=False,
                 group_cells=False):
    folder.mkdir(parents=True, exist_ok=True)
    with Image.open(BytesIO(source)) as incoming:
        incoming.load()
        image=incoming.convert('RGBA')
    if image.width/image.height < .97 or image.width/image.height > 1.03:
        raise ValueError('母图不是有效的方形九宫格')
    # Reject non-transparent output, or use the explicitly configured matting adapter.
    matted=False
    if not has_transparency(image):
        if background_mode != 'rembg': raise ValueError('输出还没有合格透明背景，需要配置并验证抠图适配器')
        image=remove_background(image,folder)
        matted=True
        if not has_transparency(image): raise ValueError('背景处理未通过透明度检查')
    if reject_clipped_canvas and not group_cells:
        validate_canvas_edges(image)
    # Matting can connect separate subjects with a low-confidence alpha fringe.
    extract = group_grid_subjects if group_cells else extract_subjects
    subjects=extract(image,core_threshold=160 if matted else 128)
    image.save(folder/'mother.png')
    grid=Image.new('RGBA',(1536,1536),(0,0,0,0))
    for i, expression in enumerate(expressions):
        col,row=i%3,i//3
        sticker=fit_subject(subjects[i],512,caption_space=captions)
        if outline_px:
            sticker=add_white_outline(sticker,outline_px)
        if captions:
            add_caption(sticker,expression['label'])
        sticker.save(folder/f'sticker-{i+1}.png')
        sticker.resize((256,256),Image.Resampling.LANCZOS).save(folder/f'sticker-{i+1}-256.png')
        wechat=sticker.resize((240,240),Image.Resampling.LANCZOS)
        wechat.save(folder/f'sticker-{i+1}-240.png')
        save_wechat_gif(wechat,folder/f'sticker-{i+1}-240.gif')
        sticker.save(folder/f'sticker-{i+1}.webp',format='WEBP',quality=80,method=0)
        grid.alpha_composite(sticker,(col*512,row*512))
        # Protection is baked into the pixels on the server; no HD is sent for locked cells.
        preview=Image.new('RGB',(256,256),'#fff2d9')
        pd=ImageDraw.Draw(preview)
        for x in range(10,256,24):
            for y in range(10,256,24):pd.ellipse((x,y,x+2,y+2),fill='#e9d9bc')
        tiny=sticker.resize((256,256),Image.Resampling.LANCZOS)
        preview.paste(tiny,(0,0),tiny)
        overlay=Image.new('RGBA',(256,256));od=ImageDraw.Draw(overlay)
        for y in (91,171):
            od.text((128,y),'表情预览 · EMJO',font=font(19),anchor='mm',fill=(109,83,63,135),stroke_width=1,stroke_fill=(255,255,255,185))
        preview=Image.alpha_composite(preview.convert('RGBA'),overlay).convert('RGB')
        preview.save(folder/f'preview-{i+1}.jpg',quality=80)
    grid.save(folder/'grid.png')
    build_delivery_archive(folder, scene=scene, expressions=expressions)
    return {'width':512,'height':512,'cells':9}

def build_delivery_archive(folder, *, scene=None, expressions=EXPRESSIONS):
    """Export the same nine masters; never regenerate or remat existing artwork."""
    folder=Path(folder)
    with tempfile.TemporaryDirectory(prefix='.delivery-',dir=folder) as temporary:
        staging=Path(temporary)
        with zipfile.ZipFile(staging/'stickers.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for index in range(1,10):
                name=f'sticker-{index}'
                with Image.open(folder/(name+'.png')) as original:
                    original.load();sticker=original.convert('RGBA')
                if sticker.size!=(512,512) or not has_transparency(sticker):
                    raise ValueError('正式贴纸未通过尺寸与透明度检查')
                alpha=sticker.getchannel('A')
                if alpha.getextrema()[0]!=0 or any(alpha.crop(box).getextrema()[1] for box in
                    ((0,0,512,1),(0,511,512,512),(0,0,1,512),(511,0,512,512))):
                    raise ValueError('正式贴纸外围必须完全透明')
                archive.write(folder/(name+'.png'),name+'.png')
                for size in (256,240):
                    path=staging/f'{name}-{size}.png'
                    sticker.resize((size,size),Image.Resampling.LANCZOS).save(path)
                    archive.write(path,f'PNG-{size}/{name}.png')
                gif=staging/(name+'.gif')
                save_wechat_gif(sticker.resize((240,240),Image.Resampling.LANCZOS),gif)
                archive.write(gif,f'GIF-240/{name}.gif')
                webp=staging/(name+'.webp');sticker.save(webp,format='WEBP',quality=80,method=0)
                archive.write(webp,f'WebP-512/{name}.webp')
            archive.write(folder/'grid.png','grid.png')
            scene_note = ''
            if scene:
                labels = '\n'.join(f"{cell['cell_index']}. {cell['label']}" for cell in expressions)
                scene_note = f"{scene['name']}场景 · 1 套（9 张）\n{labels}\n\n"
            archive.writestr('README.txt', scene_note +
                '微信使用：请优先打开 GIF-240/，使用其中九张 .gif 原文件。\n'
                'PNG 是透明母版，但作为普通图片拖入微信时可能显示白底；文件透明不等于各聊天应用都保留透明效果。\n'
                'GIF 是静态透明贴纸，不是动画；PNG 母版继续保留较平滑的半透明边缘。\n\n'
                '同一套九张贴纸，多尺寸、多格式透明文件：\n'
                '根目录 sticker-1.png 至 sticker-9.png：512×512 RGBA PNG 正式母版，保留半透明边缘。\n'
                'PNG-256/：九张 256×256 透明 PNG。\n'
                'PNG-240/：九张 240×240 透明 PNG。\n'
                'GIF-240/：九张 240×240 静态透明 GIF（二值透明，不是动画）。\n'
                'WebP-512/：九张 512×512 透明 WebP。\n'
                'grid.png：整套九宫格。\n'
                '请解压后保存原文件；普通相册发送可能改变透明效果，各聊天软件需按各自流程导入。\n'
                '请在下载链接失效前保存本地副本。\n')
        os.replace(staging/'stickers.zip',folder/'stickers.zip')
    return folder/'stickers.zip'

def add_caption(sticker,label):
    ImageDraw.Draw(sticker).text((256,453),label,font=font(38),anchor='mm',fill='#594735',stroke_width=5,stroke_fill='white')


def transparent_gif_frame(image):
    image=image.convert('RGBA')
    rgb=Image.new('RGB',image.size,'white');rgb.paste(image,mask=image.getchannel('A'))
    palette=rgb.quantize(colors=255,dither=Image.Dither.NONE)
    transparent=image.getchannel('A').point(lambda a:255 if a<128 else 0)
    palette.paste(255,mask=transparent)
    # Reserve a real color-table entry for transparency even on low-color images.
    colors=palette.getpalette()
    palette.putpalette(colors+[0]*(768-len(colors)))
    return palette


def save_wechat_gif(image,path):
    palette=transparent_gif_frame(image)
    palette.save(path,format='GIF',transparency=255,background=255,disposal=2,optimize=False)
