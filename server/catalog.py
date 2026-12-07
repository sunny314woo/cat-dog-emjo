from pathlib import Path
import json
from . import expressive_prompts, group_prompts, human_prompts
from .scene_packs import DEFAULT_SCENE

CATALOG = json.loads((Path(__file__).resolve().parents[1] / 'config/catalog.json').read_text())
EXPRESSIONS = CATALOG['theme']['expressions']
STYLES = {s['id']: s for s in CATALOG['styles']}
PRODUCTS = {p['id']: p for p in CATALOG['products']}
MIN_PURCHASE_PACKS = 1
MIN_PURCHASE_USD_MINOR = 1_000
SALE_PACKS = {key: item for key, item in PRODUCTS.items()
              if item.get('for_sale') and item['packs'] >= MIN_PURCHASE_PACKS and item['usd_minor'] >= MIN_PURCHASE_USD_MINOR}
MOBILE_SUBJECT_TYPES = ('pet', 'human', 'group')
PACK_PROMPT_VERSION = 'v0.12-pet-view-variety'
STYLE_PREVIEW_PROMPT_VERSION = 'v0.8-pet-gaze'

REGULAR_PET_POSES = (
    '正面看向观者，鼻尖居中。微笑、头轻快前探，原照可见前腿时可以低抬一爪。',
    '近正面，头微抬、嘴角轻扬，双眼自然睁开。',
    '鼻尖向画面左边，轻点头致意，双眼协调笑弯，口鼻和脸颊可见。',
    '从明显的三分之二侧面看，鼻尖指向画面右边缘，双眼协调眯紧，抿嘴向前。',
    '近正面，轻垂视线、耳位落下、嘴角微垂。保留脸和双眼，两颊少量泪珠。',
    '正面略仰头，两颊均可见，双眼一起笑弯，张嘴欢呼。身体可见时自然扬起。',
    '鼻尖朝画面右侧，双眼协调半睁，嘴部放平。',
    '低而宽的横向侧卧，脸朝画面左下方，双眼完全闭合。原照可见前爪时贴着爪休息。',
    expressive_prompts.SOCIAL_GAZE_POSE + expressive_prompts.PET_GAZE_CELL,
)


def image_test_styles(*, human=False):
    return human_prompts.STYLES if human else expressive_prompts.STYLES


def mobile_style_specs(subject_type):
    if subject_type == 'group':
        return group_prompts.STYLES
    return image_test_styles(human=subject_type == 'human')


def preview_style_ids(expressive=False, *, human=False):
    if expressive:
        return tuple(image_test_styles(human=human))
    return tuple(s['id'] for s in CATALOG['styles'] if s['active'])


def public_preview_styles(expressive=False, *, human=False):
    if expressive:
        return [{'id': key, 'name': style['name'], 'active': True}
                for key, style in image_test_styles(human=human).items()]
    return [{k: v for k, v in STYLES[key].items() if k != 'prompt'}
            for key in preview_style_ids()]


def build_style_prompt(style_ids, reference_count, *, expressive=False, pet_framing=None, human=False):
    if len(style_ids)!=4 or len(set(style_ids))!=4 or set(style_ids)-set(preview_style_ids(expressive, human=human)):
        raise ValueError('需要四种已开放的风格')
    if reference_count not in (1,2,3):raise ValueError('需要 1–3 张照片')
    if expressive:
        if human:
            return human_prompts.build_preview(style_ids)
        return expressive_prompts.build_preview(style_ids, pet_framing=pet_framing)
    lines=['根据原照片中的同一个指定主体，生成一张正方形2×2四风格预览母图。',
           '第一张照片是身份主参考，其余照片只补充同一主体特征。保留脸型、花纹、发型或耳型及原有穿戴。',
           expressive_prompts.PET_GAZE + '四格都保留第一张原照的眼神，预览只切换画法。',
           '四格保持同一个自然姿势、视角和构图；按原照片可见范围选择头部、半身或全身，不强补未展示的下半身。可见头发、耳朵、手部或尾巴必须完整，每格只有一个主体。',
           '人物按原有年龄感画出自然脸型、发际线和五官关系，保留服装款式与花纹，不套用统一宝宝脸。半身像的衣服底部需自然收成独立贴纸轮廓，四周可见留白，不把衣服横切在格子边缘。',
           '按从左到右、从上到下顺序分别采用以下四种风格，不混合画风：']
    for i,sid in enumerate(style_ids):lines.append(f'{i+1}. '+STYLES[sid]['prompt'])
    lines.extend(['每个主体完整位于自己格子中央70%范围，四周留白，禁止主体或配饰跨格。',
                  '纯白背景，不要格线、阴影、棋盘格、文字、编号、水印和额外道具。'])
    return '\n'.join(lines)

def build_prompt(style_id: str, reference_count: int, accessories: bool, style_reference=False, *,
                 expressive=False, scene_id=DEFAULT_SCENE, pet_framing=None, human=False) -> str:
    """Captions/display labels NEVER enter model inputs. Order is the reveal contract."""
    if style_id not in preview_style_ids(expressive, human=human):
        raise ValueError('请选择已开放的风格')
    if reference_count not in (1, 2, 3): raise ValueError('需要 1–3 张照片')
    if expressive:
        if human:
            if scene_id != 'social':
                raise ValueError('人物目前使用社交套')
            return human_prompts.build_pack(style_id, reference_count, accessories, style_reference)
        return expressive_prompts.build_pack(style_id, reference_count, accessories, style_reference, scene_id,
                                             pet_framing=pet_framing)
    lines = ['根据参考照片绘制同一个指定主体的一张正方形3×3九宫格表情母图。',
             '自行识别可见主体是人物还是动物及其年龄感或物种结构，不需要用户指定类别。',
             '第一张为身份主参考，其余照片仅补充同一主体的可见特征，不合成人或动物；原照片不锁定九格的姿势、视角或轮廓。',
             '保留脸型、眼位、发型或耳型、口鼻或喙、颜色花纹和已有配件；不推断不可见身份信息。',
             '猫狗的眼形以第一张原照为准。' + expressive_prompts.PET_EYE_SHAPE +
             '猫狗只在第9格锁定原照的眼神和头部角度，其余格按各自情绪改变视线与开合。',
             expressive_prompts.PET_POSE_VARIATION,
             '每格仅一个相同主体。合照只处理第一张框选范围内的唯一主体；主体不清时不得混合。',
             '身份一致只锁定脸型、年龄、毛色花纹和原有穿戴，不等于九格同一张正面证件照。',
             '人物分支：先在内部确认原照片的脸颊轮廓、发际线与发型、眼鼻口相对位置、服装款式和花纹，再用这些特征画同一个人；不要将真人五官贴到九个相同躯干上，不把儿童成人化或成人幼儿化。',
             '人物情绪由眉毛、双眼、嘴形、头颈姿态和肩臂动作共同表达；在保持相似度的前提下增强反应幅度。高兴可舒展、委屈可收拢、生气可挺直、困倦可松弛，不能只移动嘴角。手势保持自然解剖，不用复杂交叠手指，不出现多余肢体。动物分支仍按物种结构表达，不套用人的手臂。',
             '四风格预览使用同一姿势和角度。九宫格各自设计动作，猫狗指定的第9格保留原照的头部角度。',
             '每格必须有清楚的主动作，并在眉眼嘴形、头部视角、身体轮廓中至少两项与其他格明显区分；遮住文案仍应能区分九种反应。',
             '动作幅度鲜明、自然、符合物种与年龄；通过肢体舒展、收拢、身体倾斜与转向变化，不以放大到触边制造大动作。原照不可见的身体不强补，只有头部时加强头姿和眉眼差异。',
             '本页没有单眼眨眼表情。双眼可见时必须同时睁开、协调眯起或同时闭合；禁止无意的一眼睁一眼闭。侧向透视自然遮住一只眼不等于眨眼，不强求透视下两眼同样大。',
             '风格：' + STYLES[style_id]['prompt'].replace('Q版比例变化不改变四风格阶段指定姿势与角度。', ''),
             '九格按从左到右、从上到下排列。猫狗执行下面的九个编号动作：']
    cells = []
    other_actions = []
    for expression, pet_pose in zip(EXPRESSIONS, REGULAR_PET_POSES):
        cell = expression['cell_index']
        action = expression['semantic'] + '；视角与轮廓：' + expression['pose'] + '；眼睛：' + expression['eyes']
        prop = '；允许的小配饰：' + expression['accessory'] if accessories and expression['accessory'] else ''
        cells.append(f'{cell}. 猫狗：{pet_pose}{prop}')
        other_actions.append(f'其他角色第{cell}格：{action}{prop}')
    lines.extend(cells)
    lines.append('下面仅适用于人物或猫狗以外的动物，猫狗使用上面的编号动作。')
    lines.extend(other_actions)
    lines.extend(['九宫格使用3×3等大逻辑区域，每个主体连同耳朵、尾巴、配饰完全放在本区域中央72%宽高内，四周各留14%空白。主体和配饰不得触及边界，不绘制格线；不靠换配饰重复情绪。最终512×512是程序排版交付尺寸，不是要求模型逐像素定位。',
                  '半身人物的衣服下沿在区域内部自然收成连续完整的贴纸轮廓，底部仍有留白；不画成沿整格下边缘齐切的矩形肖像。白色衣料、花纹、袖口和浅色配件属于不透明前景，不能当作背景留洞，不能让衣服融入背景。',
                  '无文字、字母、数字、标点、标志、水印；不把未提供的贴纸文案解释为物种或道具。',
                  '仅保留指定小配饰和少量情绪装饰，不遮挡脸部，不增加其他主体、场景、地面投影。',
                  '背景为整页一致、均匀无纹理的纯色，并与主体外缘的衣物和毛发颜色明显区分，或输出真实透明；禁止九块独立奶油色纸卡、米白色底板、渐变、背景纸纹和棋盘格。纸张与蜡笔颗粒仅在主体内部，不在白衣周围加白色矩形。'])
    if not accessories: lines.append('不新增小道具或穿戴；保留原照片可见配件和少量情绪线。')
    if style_reference:
        lines.append(f'前{reference_count}张是原照片，负责锁定身份。最后第{reference_count+1}张是用户选中的单一风格参考，只沿用其线条、色彩、比例处理和材质；其姿势、角度和表情不作为九格模板，不混入其他风格。身份有冲突时以原照片为准。')
    lines.append('出图前单独复核猫狗第9格的眼睑对照。原照双眼完全闭合时，第9格也只画两条闭合的眼睑线，'
                 '不留眼缝，不画眼白、瞳孔、虹膜或眼内高光。原照睁眼或半睁时，沿用可见眼睛的开合幅度。')
    return '\n'.join(lines)
