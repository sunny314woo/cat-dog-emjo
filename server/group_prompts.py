"""Four previews and one reaction pack for the visible subjects in a group photo."""
from .scene_packs import SCENES

PREVIEW_VERSION = 'v2-group-preview'
PACK_VERSION = 'v2-group-social'

STYLES = {
    'soft_kawaii_chibi': {
        'name': '软萌 Q 版', 'outline': 6,
        'prompt': '像彩色剪纸的软萌 Q 版。人和动物的头略放大，身体压缩成圆润色块。'
                  '用贴近原色的柔和色缘勾轮廓，保留五官和关键花纹，衣服褶皱简成大色块。'},
    'human_urban_animation': {
        'name': '都市动画', 'outline': 6,
        'prompt': '二维都市动画。保留自然头身比例，转折处线条利落。'
                  '人物发束、衣褶和动物毛色分区用深色细线加硬边的两阶明暗，衣物保留原主色。'},
    'clay_toy_3d': {
        'name': '3D 黏土', 'outline': 6,
        'prompt': '轻柔立体光，哑光黏土表面与清楚的体块分界。用不同色块还原每位成员的穿戴和花纹。'},
    'human_retro_comic': {
        'name': '复古彩漫', 'outline': 6,
        'prompt': '复古印刷彩漫。粗墨外轮廓和局部排线在缩小时仍能看见，主要阴影区有彩印网点。'
                  '用亮面与暗面的大块对比保留衣服和动物标记。'},
}


def group_identity(count):
    return (
        f'以唯一一张合照为身份参考。根据可见主体，保留同一组共 {count} 位人物或动物，每格每位恰好出现一次。'
        '单独保持每位人物的年龄感、脸形、发型、衣物颜色，以及每只动物的物种、耳型、口鼻、体型和毛色花纹。'
        '成员脸部清楚可见，避免互换衣物、花纹、五官、体格或增加背景路人。只用照片能支持的身体范围。'
    )


def build_preview(style_ids, count):
    return '\n'.join([
        '画一张正方形 2×2 合照贴纸风格预览。四格同一组成员，保持合照的相对位置、朝向和构图。',
        group_identity(count),
        '每组整体居中并紧凑排列；允许成员间有自然空隙。全组轮廓收在每格中央约 70% 的范围内，四边留白。',
        *(f'{i}. {STYLES[style_id]["prompt"]}' for i, style_id in enumerate(style_ids, 1)),
        '整页共用纯白底。小图依靠轮廓、比例和材质就能分辨四种画法。留白保持纯净，去除边框、地板、文字和水印。',
    ])


def build_pack(style_id, count, accessories):
    instructions = [
        '画一张正方形 3×3 社交贴纸母图。每格一张贴纸，并包含合照里的同一组人物或动物。',
        group_identity(count),
        '第一张合照负责身份。最后一张是选定的单一画风样张，只参考色彩、材质、轮廓和比例处理。',
        '统一画法：' + STYLES[style_id]['prompt'],
        '每格轮换各成员的视线和头部角度以表现互动；从近景原照出发，用眉眼、口鼻、耳位或可见肢体表达。'
        '人物保留自然手势，动物按各自物种用爪、喙、翼或身体表达。两眼可见时开合同步。',
        '按从左到右、从上到下的顺序给每格一个清楚的组内动作：',
    ]
    for i, (name, action, prop) in enumerate(SCENES['social'].reactions, 1):
        instructions.append(f'{i}. {name} · {action}' + (f' 可选贴身配饰：{prop}' if accessories and prop else ''))
    instructions.append(
        '每格把全组放在本格中央 70% 宽高内，每一位成员的脸、耳朵和可见外轮廓完整。'
        '成员可自然分离，外圈和格间保持足够透明或均匀纯色空隙以便裁切。'
        '同一格内允许成员互动，禁止人物或动物跨格。去除文字、场景、格线、地面阴影和水印。'
    )
    return '\n'.join(instructions)
