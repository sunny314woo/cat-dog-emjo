"""Render the style lab's retained work and decision trail from saved results."""
import argparse
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw

from style_lab import digest, load_json, preview_prompt, write_json
from style_lab_review import AXES, paste, preserve_identity, score_gates, sheet_path, stamp

AXIS_NAMES = ('吸引力','差异性','表情动作','猫狗统一','稳定性')
PAPER = '#fafbf9'


def asset(name,path):
    if not path.is_file():
        raise ValueError(f'缺少交付文件 {path}')
    return f'[{name}]({path})'


def escape(value):
    return str(value).replace('|','｜').replace('\n',' ')


def grade(record):
    return ' / '.join(str(record['scores'][axis]) for axis in AXES)


def gallery(run, retained, pilot):
    board=Image.new('RGB',(1326,882),PAPER)
    draw=ImageDraw.Draw(board)
    stamp(draw,'猫狗贴纸 · 三个保留风格',(24,15),29)
    stamp(draw,'左为眼神格，右为大笑格。每列使用同一只猫和同一只狗。',(25,54),17)
    for col,row in enumerate(retained):
        style,role=row['style'],row['role']
        x=24+col*432
        stamp(draw,f'{role} · {style["name"]}',(x,102),22)
        for index,case in enumerate(pilot):
            folder=sheet_path(run,row['phase'],style,case)/'delivery'
            y=145+index*335
            stamp(draw,case['name'],(x,y),18)
            for column,cell in enumerate((3,2)):
                paste(board,folder/f'sticker-{cell}.png',x+column*204,y+32,195,195)
            stamp(draw,'眼神格',(x+58,y+245),16)
            stamp(draw,'大笑格',(x+260,y+245),16)
    gallery_path=run/'三个保留风格.jpg'
    board.crop((0,0,1326,790)).save(gallery_path,quality=95)
    return gallery_path


def winner_board(run, primary, cases):
    board=Image.new('RGB',(1120,1140),PAPER)
    draw=ImageDraw.Draw(board)
    stamp(draw,primary['name']+' · 两套九宫格',(20,13),27)
    for index,case in enumerate(cases):
        folder=sheet_path(run,'round-3',primary,case)
        x=20+index*555
        stamp(draw,case['name'],(x,58),20)
        paste(board,folder/'photo.jpg',x,92,520,403,'white')
        result=folder/'delivery'/'grid.png'
        if not result.exists():
            result=folder/'api.png'
        paste(board,result,x,520,520,520)
    path=run/'主风格-猫狗九宫格.jpg'
    board.crop((0,0,1120,1060)).save(path,quality=95)
    return path


def audit(run):
    counts=Counter()
    output_hashes=set()
    for phase in ('round-1','round-2','round-3'):
        for folder in sorted((run/phase).glob('*/*')):
            raw=folder/'api.png'
            output_hash=digest(raw.read_bytes())
            assert output_hash==load_json(folder/'api.json')['sha256']
            output_hashes.add(output_hash)
            expected=load_json(folder/'request.json')['inputs']
            assert [digest((folder/name).read_bytes()) for name in ('photo.jpg','reference.jpg')]==expected
            status=load_json(folder/'result.json')
            counts[phase]+=1
            if status['exported']:
                with ZipFile(folder/'delivery'/'stickers.zip') as archive:
                    assert len(archive.namelist())==47 and archive.testzip() is None
                counts['zip']+=1
    assert [counts[f'round-{i}'] for i in (1,2,3)]==[18,18,12]
    assert len(output_hashes)==48
    counts['references']=len(list((run/'references').glob('*/*/api.json')))
    write_json(run/'generation-audit.json',dict(counts))
    return counts


def render(run, settings):
    all_scores=load_json(run/'selection.json')
    baseline=all_scores['baseline']
    second=all_scores['variants']
    pressure=all_scores['pressure']
    pilot=settings['pilot']
    choices=all_scores['retained']
    winner=all_scores['winner']
    options=sorted(choices,key=lambda row: row['style']['id']!=winner)
    for row in options:
        row['role']='主风格' if row['style']['id']==winner else '备选'
    primary=options[0]['style']
    gallery_path=gallery(run,options,pilot)
    winner_path=winner_board(run,primary,pilot)
    scores_path=run/'selection.json'
    render_counts=audit(run)
    lines=[
        '# 宠物贴纸自主风格实验',
        '',
        f'选出 {primary["name"]} 为本轮主风格。四轮依次做九方向初选、三个方向各三个改进版、两个方向压力测试、三个候选交付。'
        f'实测 48 套 API 九宫格，{render_counts["zip"]} 套通过透明切图与 ZIP 检查。'
        f'沿用旧的 18 张初始风格裁片，压力测试新做了 {render_counts["references"]} 张个性化风格参考。'
        f' {asset("三个风格代表图",gallery_path)} · {asset("主风格猫狗九宫格",winner_path)}',
        '',
        '同一轮固定原照、九项表情和模型选项。风格改进轮保持当初的单张风格参考，改变传给成品生成的风格段落。'
        '压力轮加入不同犬猫和同输入独立复跑。评审模型独立读取原照、实际贴纸和 96 像素缩略图。'
        '分数反映这批样本的视觉评审结果，稳定性另结合切图和重复生成。'
        f' {asset("完整评分与决策日志",scores_path)}',
        '',
        '旧版四风格在大图可见笔触差异，缩小后许多小样压成相似圆脸和坐姿。进入九宫格后，部分线条与照片方向还会回到相似的自然毛感。'
        '本轮用轮廓、切面、材质和重心控制区分画法，用第 3 格与原照来约束身份。',
        '',
        '## 三个保留风格',
        '',
        '| 角色 | 风格及最终版本 | 试验评分（吸引力／差异／表情／统一／稳定） | 证据 |',
        '|---|---|---:|---|',
    ]
    for row in options:
        style=row['style']
        score=row['evaluation']
        directory=run/'round-4'/style['id']
        for framing,suffix in ((None,'auto'),('head','head')):
            (directory/f'preview-{suffix}.txt').write_text(preview_prompt(style,framing)+'\n')
        lines.append(f'| {row["role"]} | {style["name"]} · {style["id"]} | '
                     f'{grade(score)} · **{score["total"]}** | '
                     f'{asset("风格与模型参数",directory/"style.json")} · '
                     f'{asset("普通风格预览提示词",directory/"preview-auto.txt")} · '
                     f'{asset("头颈风格预览提示词",directory/"preview-head.txt")} · '
                     f'{asset("普通照片提示词",directory/"pack-auto.txt")} · '
                     f'{asset("头颈照片提示词",directory/"pack-head.txt")} |')
        assert style['id'] in (baseline|second)
    lines+=['']
    for row in options:
        style=row['style']
        score=row['evaluation']
        evidence=run/'reviews'/row['phase']/f"{style['id']}-pilot"/'evidence.jpg'
        links=[]
        for case in pilot:
            out=sheet_path(run,row['phase'],style,case)/'delivery'/'stickers.zip'
            links.append(asset(case['name']+' ZIP',out))
        lines.append(f'- **{style["name"]}。** {score["strength"]} {score["weakness"]} '
                     f'{asset("同图评审",evidence)} · ' + ' · '.join(links))
    lines+=['','## 第一轮 · 9 个方向','',
            '| 风格 | 五项得分 | 总分 | 实图缺陷 |',
            '|---|---:|---:|---|']
    for style in settings['styles']:
        score=baseline[style['id']]
        evidence=run/'reviews'/'round-1'/f"{style['id']}-pilot"/'evidence.jpg'
        lines.append(f'| {style["name"]} | {grade(score)} | {score["total"]} | '
                     f'{escape(score["weakness"])} {asset("实图",evidence)} |')
    lines+=['', '相似度去重同时参考实际缩略图与风格家族。']
    lines.extend(f'- {pair["first"]} 与 {pair["second"]}。{pair["evidence"]}' for pair in all_scores['lookalikes'])
    lines+=['','## 第二轮 · 9 个改进版','',
            '| 版本 | 问题及修改 | 原分 → 新分 | 盲评 | 决定 |',
            '|---|---|---:|---|---|']
    selected_ids={row['style']['id'] for row in options}
    for variant in load_json(run/'variant-plan.json'):
        vid=variant['id']
        comparison=all_scores['comparisons'][vid]
        link=asset('盲评实图',run/'reviews'/'comparisons'/vid/'A-B.jpg')
        old,new=baseline[variant['reference_id']],second[vid]
        reasons=[]
        if not all(new['delivery']):
            reasons.append('出包未全过')
        if new['total']<old['total']+2:
            reasons.append('未达加两分门槛')
        if score_gates(new)<score_gates(old) or not preserve_identity(old,new):
            reasons.append('有已通过的关键项回退')
        if not comparison['new_preferred']:
            reasons.append('盲评未选中')
        outcome='保留新版' if vid in selected_ids else '未替换，'+('、'.join(reasons) or '同方向有更优版本')
        lines.append(f'| {variant["name"]} {vid} | {escape(variant["defect"])} {escape(variant["change"])} | '
                     f'{baseline[variant["reference_id"]]["total"]} → {second[vid]["total"]} | '
                     f'{escape(comparison["visual_gain"])} {escape(comparison["regression"])} {link} | {outcome} |')
    lines+=['','## 第三轮 · 压力测试','',
            '眼神与左右朝向另看第 3、4、5 格的独立放大图。保留全图评分与放大复核的原始判断。','',
            '| 风格 | 出包 | AI 判读通过项（原眼神、角度、构图、花纹） | 平均分 | 同输入复跑分差 |',
            '|---|---:|---:|---:|---:|']
    for sid,details in pressure.items():
        style=next(row['style'] for row in options if row['style']['id']==sid)
        lines.append(f'| {style["name"]} | {details["delivery"]}/6 | {details["gates"]}/24 | '
                     f'{details["average"]} | {details["repeat_delta"]:+} |')
    lines+=['']
    for row in options:
        style=row['style']
        sid=style['id']
        if sid not in pressure:
            continue
        links=[]
        for key,label in (('repeat','同输入复跑'),('cats','换猫'),('dogs','换狗')):
            folder=run/'reviews'/'round-3'/f'{sid}-{key}'
            links.append(asset(label,folder/'evidence.jpg'))
            if (folder/'focus.json').is_file():
                links.append(asset(label+'放大复核',folder/'眼神和左右转向.jpg'))
        lines.append(f'- **{style["name"]}。** '+' · '.join(links))
    lines+=['', '压力试验按出包数、通过项、分数依次比较。第三候选完成两只动物的初评和改进轮。']
    notes=run/'目视复核.md'
    if notes.is_file():
        lines+=['',notes.read_text().strip()]
    path=run/'实验报告.md'
    path.write_text('\n'.join(lines)+'\n')
    return path


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config',type=Path)
    args=parser.parse_args()
    run=args.config.resolve().parent
    resolved=run/'resolved-config.json'
    print(render(run,load_json(resolved if resolved.is_file() else args.config)))
