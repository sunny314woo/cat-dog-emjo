"""Generate an independent looping GIF from each finished sticker."""
from io import BytesIO
from pathlib import Path
import hashlib
import json
import logging
import os
import tempfile
import time
import zipfile

from PIL import Image, ImageSequence

from .catalog import EXPRESSIONS
from .imaging import add_caption, transparent_gif_frame
from .providers import ProviderError
from .slicing import fit_subject


PROMPT_VERSION = 'gif-v2-pet-motion'
STICKER_COUNT = 9
CELL_NUMBERS = range(1, STICKER_COUNT + 1)
ANIMATION_ZIP = 'animated-stickers.zip'
CHAT_SIZE = 240
MOTIONS = {
    'work': (
        '先把头略往前送，用清楚的一下点头表示接到消息，耳尖随动作弹一下，再恢复原姿势。',
        '把原图抬起的前肢向上挥一下、收回，胸口随动作小幅上扬。原有徽章跟着摆动。',
        '身体先压低蓄力，已有前肢向画面一侧明显伸出去，再退回，做出赶去处理的瞬间。',
        '头明显偏向一侧、凑近看一下再退回。若图中已有放大镜，跟着抬到脸旁，始终留出眼睛。',
        '往前轻鞠躬并一同闭眼，抬头时露出亲切笑意。原有杯子随前肢稳稳抬一下再放回。',
        '眉毛抬起、两眼一起睁亮，头和身体向上弹一下。图中已有灯泡时，短暂亮起再暗回去。',
        '用明显的侧头转向与短暂停顿表达认真听，随后点一下头。已有耳麦始终贴合头部。',
        '先略收起两侧肢体，再向上和两侧舒展庆祝。笑容和两侧轮廓同时打开，再回到原姿势。',
        '身体向外转、带着明显的回头笑向上小跳一下，耳毛或衣角顺着动作轻摆，然后回原位。',
    ),
    'social': (
        '探头、举起已有手或前肢来回挥一下，停半拍再收回。',
        '向后仰头大笑，肩膀带着轮廓颤两下，再低头回到起始画面。',
        '先偏开视线再歪头靠近，露出甜笑。若已有爱心，沿胸口轻轻弹跳再落回。',
        '前探并朝镜头展开原有肢体，靠近后停半拍，再慢慢收回。',
        '压低头和上身做一次完整的鞠躬，双眼一起笑弯，再抬起头。',
        '突然往后缩，双眼一起睁圆、嘴张开，停半拍再回复原姿势。',
        '肩膀和头同时向里收，两眼含泪。原有泪滴或纸巾随身体小幅颤动，再回复。',
        '向上有力地跃起，已有肢体向两侧舒展庆祝，再柔和落回。',
        '闭着眼缓缓呼吸一次，身体轻轻起伏，若已戴帽就让帽尖轻垂再回起点。',
    ),
    'study': (
        '压低视线和头部，明显凑近正在看的东西，停一下再略退回。',
        '头先歪一下表达困惑，单侧可见肢体抬起请教，保持自然结构再放回。',
        '朝斜下方低头做两次短促的记笔记动作，抬眼确认后回到原位。',
        '上身向一侧探出仔细搜寻，再往另一侧轻扫，最后回到原位。',
        '歪头皱眉，做一次明显的推敲修改动作，表情从犹豫转为认真。',
        '肩颈向前一送，既有肢体做两次短促的最后冲刺，再挺回原位。',
        '双侧已有肢体向上抬一下，一起做出打气动作，随后收回来。',
        '两眼睁亮，抬高脑袋并把上身向后展开，呈现看到惊喜结果的反应。',
        '肩膀向下塌，头松垮地歪过去，短暂放空再弹回原姿势。',
    ),
    'everyday': (
        '探头打招呼，已有肢体来回挥一下再复位。','昂头点一下表示确认，再恢复原姿势。',
        '含笑低头鞠躬，再恢复原姿势。','鼓腮、转身瞪回来，再复位。',
        '缩起肩膀，带着已有泪滴微微颤动两次。','挺身向上跃一下欢呼，伸展后再落回。',
        '肩膀耸一下，两只眼睛一起侧看，再回到原位。','闭眼呼吸，主体轻轻起伏一次。',
        '身体朝观者探过去，做一次亲近或拥抱动作，再自然退回。'
    ),
}

PET_ACKNOWLEDGE = (
    '猫狗保持输入的头部高度与站姿，已有脚爪和尾巴留在原位。开场短暂停住，'
    '耳根轻轻转向前方，两眼一起缓慢眨一下，再睁开恢复原眼神。'
    '动作只来自耳根和眼睑，颈肩没有大幅点头或鞠躬。'
)
PET_POLITE = (
    '猫狗保持原姿和脸的朝向，让耳根和眼睑一起柔和放松一下。'
    '下巴轻收少许后立即回到原脸角度，整个动作中鼻尖、眼睛和脸颊都可辨。'
    '脚爪和身体支撑点稳住，不深低头、不鞠躬。'
)
PET_MOTIONS = {
    ('work',1):PET_ACKNOWLEDGE, ('work',5):PET_POLITE,
    ('social',5):PET_POLITE, ('everyday',2):PET_ACKNOWLEDGE, ('everyday',3):PET_POLITE,
}


def animation_prompt(job, cell):
    scene = (job.get('scene') or {}).get('id') or 'everyday'
    motion=MOTIONS.get(scene,MOTIONS['everyday'])[cell-1]
    pet_motion=PET_MOTIONS.get((scene,cell))
    if pet_motion:
        motion='输入为猫或狗时，按下面的动物动作执行。'+pet_motion+'仅在输入为其他角色时才使用以下动作。'+motion
    return (
        '用输入这张完整静态贴纸作为角色与构图参考，制作同一个角色的一段透明底循环 GIF。'
        '保留参考图的脸、年龄或物种、毛色花纹、画法、白色外轮廓及原有配饰。主体比例和镜头保持稳定。'
        f'本张的动画动作：{motion}'
        '动作有预备、清楚的主动作和收势。把动作放在角色局部，保持原样开场并自然回到起始姿态。'
        '不增加角色、肢体或新道具。两眼协调开合。无镜头摇晃、背景或底板，四边留空。'
        '移除原图字幕并留出空白，字幕由应用统一加回。'
    )


def export_animation(raw, caption, path, *, native=False):
    with Image.open(BytesIO(raw)) as image:
        if image.format != 'GIF' or max(image.size)>2048 or not 2 <= image.n_frames <= 16:
            raise ValueError('图片服务未返回多帧 GIF')
        source_size=max(image.size)
        loops=image.info.get('loop')==0
        frames=[]
        durations=[]
        for frame in ImageSequence.Iterator(image):
            frames.append(frame.convert('RGBA'))
            durations.append(frame.info.get('duration') or 120)
    bounds = []
    for frame in frames:
        alpha = frame.getchannel('A')
        if alpha.getextrema() != (0, 255):
            raise ValueError('GIF 帧缺少透明背景或角色')
        bounds.append(alpha.getbbox())
    first_frame=frames[0].tobytes()
    if all(frame.tobytes()==first_frame for frame in frames[1:]):
        raise ValueError('GIF 没有可见动作')
    if native and not caption and loops:
        write_bytes(path,raw)
        return len(frames)
    union = (min(box[0] for box in bounds), min(box[1] for box in bounds),
             max(box[2] for box in bounds), max(box[3] for box in bounds))
    encoded = []
    output_size=source_size if native else CHAT_SIZE
    caption_layer=None
    if caption:
        caption_layer=Image.new('RGBA',(512,512))
        add_caption(caption_layer,caption)
        caption_layer=caption_layer.resize((output_size,output_size),Image.Resampling.LANCZOS)
    for frame in frames:
        sticker=fit_subject(frame.crop(union),output_size,caption_space=bool(caption))
        if caption_layer is not None:
            sticker.alpha_composite(caption_layer)
        encoded.append(transparent_gif_frame(sticker))
    result = BytesIO()
    encoded[0].save(result,format='GIF',save_all=True,append_images=encoded[1:],duration=durations,
                    loop=0,transparency=255,background=255,disposal=2,optimize=False)
    data = result.getvalue()
    with Image.open(BytesIO(data)) as check:
        if check.n_frames < 2 or any(frame.convert('RGBA').getchannel('A').getextrema() != (0,255)
                                     for frame in ImageSequence.Iterator(check)):
            raise ValueError('导出未通过多帧和透明度检查')
        count = check.n_frames
    write_bytes(path,data)
    return count


def native_resolution(path):
    try:
        with Image.open(path) as image:
            if image.format=='GIF' and min(image.size)>CHAT_SIZE and max(image.size)<=2048:
                return image.size
    except (OSError,ValueError):
        pass
    return None


def write_bytes(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        temporary = Path(temp.name)
        try:
            temp.write(data)
            temp.close()
            os.replace(temporary,path)
        finally:
            temporary.unlink(missing_ok=True)


def render_cell(job, folder, index, provider):
    source = (folder/f'sticker-{index}.png').read_bytes()
    animation_dir = folder/'animations'
    animation_dir.mkdir(mode=0o700,exist_ok=True)
    raw_path = animation_dir/f'{index:02d}-provider.gif'
    receipt_path = animation_dir/f'{index:02d}.json'
    output = animation_dir/f'sticker-{index:02d}.gif'
    label = (job.get('cells') or EXPRESSIONS)[index-1]['label']
    prompt = animation_prompt(job,index)
    receipt = {'cell':index,'label':label,'prompt':prompt,'prompt_version':PROMPT_VERSION,
               'model':provider.image_options.model_id,'source_sha256':hashlib.sha256(source).hexdigest(),'usage':None}
    if receipt_path.is_file():
        receipt = json.loads(receipt_path.read_text())
    if not raw_path.is_file():
        raw = provider.generate_animation(prompt,source)
        receipt['usage'] = provider.image_usage
        write_bytes(raw_path,raw)
    else:
        raw = raw_path.read_bytes()
    write_bytes(receipt_path,json.dumps(receipt,ensure_ascii=False,indent=2).encode())
    if not output.is_file():
        try:
            receipt['frames'] = export_animation(raw,label if job['captions'] else None,output)
        except (ValueError,OSError) as exc:
            # Keep rejected provider files for review. The next explicit retry can make a new request.
            suffix = f'rejected-{time.time_ns()}'
            raw_path.rename(raw_path.with_name(f'{raw_path.stem}-{suffix}.gif'))
            receipt_path.rename(receipt_path.with_name(f'{receipt_path.stem}-{suffix}.json'))
            raise ValueError('动画未通过多帧或透明度检查') from exc
        write_bytes(receipt_path,json.dumps(receipt,ensure_ascii=False,indent=2).encode())
    return receipt


def build_zip(folder):
    destination = folder/ANIMATION_ZIP
    stream = BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:
        for index in CELL_NUMBERS:
            receipt = json.loads((folder/f'{index:02d}.json').read_text())
            archive.write(folder/f'sticker-{index:02d}.gif',f"{index:02d}-{receipt['label']}.gif")
        archive.writestr('README.txt','九张独立的 240×240 透明循环 GIF。\n'
                         '每张由同编号静态贴纸生成，再统一加字。\n')
    write_bytes(destination,stream.getvalue())
    return destination


class AnimationTasks:
    """Queue cell work in the same private store as the associated image jobs."""
    def __init__(self, folder, store, providers, clock):
        self.folder, self.store, self.providers, self.clock = folder, store, providers, clock

    def directory(self, jid):
        return self.folder/'jobs'/jid/'animations'

    def hd_file(self, job, index):
        folder=self.directory(job['id'])
        raw=folder/f'{index:02d}-provider.gif'
        if not (folder/f'sticker-{index:02d}.gif').is_file() or not native_resolution(raw):
            return None
        output=folder/f'sticker-{index:02d}-hd.gif'
        if not output.is_file():
            caption=(job.get('cells') or EXPRESSIONS)[index-1]['label'] if job.get('captions') else None
            try:
                export_animation(raw.read_bytes(),caption,output,native=True)
            except (OSError,ValueError):
                return None
        return output

    def status(self, job):
        jid = job['id']
        with self.store.transaction() as tx:
            batch = tx.get('animation_batches',jid) or {}
        files = self.directory(jid)
        labels = job.get('cells') or EXPRESSIONS
        cells = []
        for index in CELL_NUMBERS:
            saved = batch.get('cells',{}).get(str(index),{})
            state = 'READY' if (files/f'sticker-{index:02d}.gif').is_file() else saved.get('state','IDLE')
            hd = native_resolution(files/f'{index:02d}-provider.gif') if state=='READY' else None
            cells.append({'cell':index,'label':labels[index-1]['label'],'state':state,'error':saved.get('error'),
                          'hd_size':hd})
        return {'cells':cells,'ready':sum(cell['state']=='READY' for cell in cells)}

    def queue(self, job, retry=False):
        jid = job['id']
        folder = self.directory(jid)
        with self.store.transaction() as tx:
            batch = tx.get('animation_batches',jid) or {'id':jid,'created':self.clock(),'cells':{}}
            for index in CELL_NUMBERS:
                if (folder/f'sticker-{index:02d}.gif').is_file():
                    continue
                entry = batch['cells'].get(str(index))
                if entry is None or (retry and entry['state']=='FAILED'):
                    batch['cells'][str(index)] = {'state':'QUEUED'}
            tx.put('animation_batches',jid,batch)
        return self.status(job)

    def work_once(self):
        claimed = None
        now = self.clock()
        with self.store.transaction() as tx:
            for batch in sorted(tx.all('animation_batches'),key=lambda item:item['created']):
                job = tx.get('jobs',batch['id'])
                if not job or job['state']!='READY':
                    continue
                changed = False
                for cell in batch['cells'].values():
                    if cell['state']=='GENERATING' and cell['lease_until']<=now:
                        cell.update(state='FAILED',error='制作中断，可重试未完成的动画')
                        changed = True
                for key, cell in batch['cells'].items():
                    if cell['state']=='QUEUED':
                        cell.update(state='GENERATING',lease_until=now+360)
                        claimed = (job,int(key))
                        changed = True
                        break
                if changed:
                    tx.put('animation_batches',batch['id'],batch)
                if claimed:
                    break
        if not claimed:
            return False
        job,index = claimed
        directory = self.directory(job['id'])
        error = None
        pause = False
        try:
            render_cell(job,directory.parent,index,self.providers.for_job(job))
        except ProviderError as exc:
            error = str(exc)
            pause = exc.code in ('image_auth_failed','image_permission_failed','image_quota_exceeded','image_spending_limit')
        except Exception as exc:
            error = '动画未通过导出检查或请求中断，可重试'
            logging.getLogger('emjo').warning('Animation failed: job=%s cell=%s type=%s',job['id'],index,type(exc).__name__)
        with self.store.transaction() as tx:
            batch = tx.get('animation_batches',job['id'])
            batch['cells'][str(index)] = {'state':'FAILED','error':error} if error else {'state':'READY'}
            if pause:
                for cell in batch['cells'].values():
                    if cell['state']=='QUEUED':
                        cell.update(state='FAILED',error=error)
            tx.put('animation_batches',job['id'],batch)
        if not error and self.complete(job['id']):
            build_zip(directory)
        return True

    def complete(self, jid):
        directory = self.directory(jid)
        return all((directory/f'sticker-{index:02d}.gif').is_file() for index in CELL_NUMBERS)
