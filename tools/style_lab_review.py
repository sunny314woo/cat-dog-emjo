"""Independent visual review and bounded style selection for the pet sticker lab."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
import os
from random import Random
from statistics import mean
import time

import httpx
from PIL import Image, ImageDraw, ImageOps

from style_lab import CELLS, digest, load_json, photo_for, run_jobs, style_prompt, write_json
from server.expressive_prompts import STYLES as CURRENT_STYLES
from server.imaging import font

AXES = {
    'appeal': '视觉吸引力，取决于构图、轮廓处理、笔触或材质和小图精致度',
    'distinctness': '相对候选的辨识度，比较明显的视觉语言，忽略参考板上本风格的最近对应项',
    'expression': '表情与动作表现力，关注开口、耳位、重心与角度，评估九个不同意图',
    'unity': '猫狗画风统一和格间不漂移，兼顾原照中的眼形、视线、花色及轮廓',
    'stability': '实图中的材质、描线和身份一致性，随样本及格位的变化，拒绝推测未观察的复现结果',
}
PALE = '#edf1f3'
INK = '#22343a'


def object_schema(properties):
    return {'type':'object','properties':properties,
            'required':list(properties),'additionalProperties':False}


STRING = {'type':'string'}
MATCH = object_schema({
    'sample':{'type':'integer'},
    'gaze':{'type':'string','enum':['pass','fail','uncertain']},
    'pose':{'type':'string','enum':['pass','fail','uncertain']},
    'framing':{'type':'string','enum':['pass','fail','uncertain']},
    'markings':{'type':'string','enum':['pass','fail','uncertain']},
    'readable_reactions':{'type':'integer'},
    'evidence':STRING,
})
REVIEW_SCHEMA = object_schema({
    'scores':object_schema({axis:{'type':'integer'} for axis in AXES}),
    'strength':STRING,'weakness':STRING,
    'samples':{'type':'array','items':MATCH},
})
VARIANTS_SCHEMA = object_schema({'variants':{
    'type':'array','items':object_schema({'defect':STRING,'change':STRING,'brief':STRING,'check':STRING}),
}})
CHOICE_SCHEMA = object_schema({
    'winner':{'type':'string','enum':['A','B','tie']},
    'visual_gain':STRING,'regression':STRING,
})
DUPLICATES_SCHEMA = object_schema({'pairs':{
    'type':'array','items':object_schema({'first':STRING,'second':STRING,'evidence':STRING}),
}})


def response(review_model, prompt, images, schema, cache):
    fingerprint = digest(json.dumps([review_model,prompt,schema,[digest(path.read_bytes()) for path in images]],
                                    ensure_ascii=False).encode())
    if cache.exists():
        record = load_json(cache)
        if record['fingerprint']!=fingerprint:
            raise ValueError(f'保留的评审与输入指纹不一致 {cache}')
        return record['result']
    parts = [{'type':'input_text','text':prompt}]
    for path in images:
        value = b64encode(path.read_bytes()).decode()
        parts.append({'type':'input_image','detail':'high','image_url':'data:image/jpeg;base64,'+value})
    payload = {'model':review_model,'store':False,'max_output_tokens':2900,
               'input':[{'role':'user','content':parts}],
               'text':{'format':{'type':'json_schema','name':'style_lab','strict':True,'schema':schema}}}
    if review_model.startswith('gpt-5'):
        payload['reasoning'] = {'effort':'low'}
    headers = {'Authorization':'Bearer '+os.environ['OPENAI_API_KEY']}
    for attempt in range(3):
        try:
            result = httpx.post('https://api.openai.com/v1/responses',headers=headers,json=payload,timeout=130)
        except (httpx.TimeoutException,httpx.NetworkError):
            if attempt==2:
                raise
        else:
            if result.is_success:
                break
            if result.status_code not in (429,500,502,503,504) or attempt==2:
                issue = result.json().get('error',{}).get('type') if 'json' in result.headers.get('content-type','') else None
                raise RuntimeError(f'视觉评审 API HTTP {result.status_code} {issue or ""}')
        time.sleep(5*(attempt+1))
    envelope = result.json()
    messages = [part['text'] for item in envelope.get('output',[]) for part in item.get('content',[])
                if part.get('type')=='output_text']
    if len(messages)!=1 or envelope.get('status')!='completed':
        raise RuntimeError(f'视觉评审结果不完整，状态 {envelope.get("status")}')
    parsed = json.loads(messages[0])
    write_json(cache,{'fingerprint':fingerprint,'model':envelope.get('model'),'result':parsed})
    return parsed


def paste(canvas, source, x, y, width, height, bg=PALE):
    with Image.open(source) as image:
        scaled = ImageOps.contain(image.convert('RGBA'),(width,height),Image.Resampling.LANCZOS)
    tile = Image.new('RGBA',(width,height),bg)
    tile.alpha_composite(scaled,((width-scaled.width)//2,(height-scaled.height)//2))
    canvas.paste(tile.convert('RGB'),(x,y))


def stamp(draw, text, xy, size=18):
    draw.text(xy,text,font=font(size),fill=INK)


def design_directions(run, settings):
    """Design initial directions from a goal and the two fixed reference photos."""
    folder=run/'design'
    folder.mkdir(parents=True,exist_ok=True)
    photos=[]
    for index,case in enumerate(settings['pilot'],1):
        path=folder/f'photo-{index}.jpg'
        path.write_bytes(photo_for(case))
        photos.append(path)
    style_schema=object_schema({'name':STRING,'brief':STRING,'family':STRING,'outline':{'type':'integer'}})
    slots={f's{index:02d}':style_schema for index in range(1,10)}
    existing='、'.join(style['name'] for style in CURRENT_STYLES.values())
    prompt=(
        '你为同一批宠物设计九种可以重复生成的聊天贴纸画风。先看两张照片中的外观和取景。'
        f'现有方向为 {existing}。此次目标 {settings.get("exploration_goal") or "九种肉眼明显不同的画风"}。'
        '用轮廓、比例、线条、色彩、材质和气质拉开区别，涵盖极简、粗线漫画、涂鸦、'
        '蜡笔绘本、复古像素、立体手作、抽象和现代平面等技法。'
        '每个 brief 是完整可生图的中文画风段落，说明可见特征和容易误入的画法，保留原宠物身份。'
        '近似画法使用同一个英文 family。outline 是程序白描边建议像素，只用 0 到 8。'
    )
    result=response(settings['review_model'],prompt,photos,object_schema(slots),folder/'directions.json')
    return [dict(result[key],id=key,outline=max(0,min(8,result[key]['outline']))) for key in slots]


def sheet_path(run, phase, style, case):
    return run/phase/style['id']/case['id']


def sheet_image(folder):
    delivered = folder/'delivery'/'grid.png'
    return delivered if load_json(folder/'result.json')['exported'] else folder/'api.png'


def evidence_board(run, assignments, cases, destination):
    """Make a blind board with each photo and numbered 96px sticker cells."""
    single = len(assignments)==1
    image = Image.new('RGB',(868 if single else 998,len(cases)*405+15),'#f9fafb')
    draw = ImageDraw.Draw(image)
    for row, case in enumerate(cases,1):
        y=(row-1)*406+8
        first = sheet_path(run,*assignments[0][1:],case)
        framing='头颈' if case.get('framing')=='head' else '自动'
        stamp(draw,f'样本 {row} · {case["name"]} · {framing}',(12,y),15)
        paste(image,first/'photo.jpg',12,y+30,176,215,'#fff')
        for column,(mark,phase,style) in enumerate(assignments):
            folder=sheet_path(run,phase,style,case)
            x=222+column*389
            stamp(draw,mark,(x,y),16)
            paste(image,sheet_image(folder),x,y+30,336,336)
            if single and load_json(folder/'result.json')['exported']:
                for cell in range(9):
                    sticker=folder/'delivery'/f'sticker-{cell+1}.png'
                    paste(image,sticker,x+345+cell%3*98,y+30+cell//3*98,96,96)
                stamp(draw,'右侧为 96 像素贴纸',(x+348,y+332),15)
    destination.parent.mkdir(parents=True,exist_ok=True)
    image.save(destination,quality=94)
    return destination


def comparison_bench(run, styles, cases):
    path=run/'评审参照板.jpg'
    sheet=Image.new('RGB',(1240,328),'white')
    draw=ImageDraw.Draw(sheet)
    stamp(draw,'初始方向参照 · 同一批原照',(14,10),20)
    for col,style in enumerate(styles):
        x=12+col*136
        for row,case in enumerate(cases):
            folder=sheet_path(run,'round-1',style,case)
            paste(sheet,folder/'reference.jpg',x,44+row*136,126,126,'white')
    sheet.save(path,quality=94)
    return path


def technical(run, phase, style, cases):
    return [load_json((sheet_path(run,phase,style,case)/'result.json'))['exported'] for case in cases]


def assess(run, phase, styles, cases, bench, review_model, workers, label='pilot'):
    order = ', '.join(f'{cell["cell_index"]} {cell["label"]}' for cell in CELLS)
    rubric = '。'.join(f'{key} 为 {value}' for key,value in AXES.items())
    prompt = (
        '你是独立视觉评委，依据两张输入图的实际内容评分，不推测制作意图。'
        '第一张给出原照和一套九宫格，请按行识别样本。第二张是九类初始风格参照板。'
        '分项满分20，0到6为明显失败、7到11有实质缺陷、12到15可用、16到18较强、19到20必须非常突出。'
        f'逐项给整数。{rubric}。九格按从左到右从上到下排列，目标为 {order}。'
        '先看脸和身体实际画法，基于图判断，不因说明自动给分。'
        '第3格原照眼形、视线和开合确实相似才标 gaze pass，有左右异瞳时检查其顺序。'
        'pose 核对鼻尖方向，4格明显向画面右，5格明显向画面左，并有正面。'
        'framing 核对原照范围：只见头颈时九格都省去四肢，有可见身体时多格应保留。'
        'markings 判断身份标记，特别检查孟加拉猫躯干的分离玫瑰斑有无连成条纹；检查原照左右脸纹、色块随头转动，深浅毛色有无互换。'
        '看不清请标 uncertain。readable_reactions 估计无需文字即可辨别的格数0到9。'
        '用中文给每个样本的具体格位证据以及全局优点、缺点。严格避免笼统好评。'
    )
    def one(style):
        folder = run/'reviews'/phase/f"{style['id']}-{label}"
        board = evidence_board(run,[('待评九宫格',phase,style)],cases,folder/'evidence.jpg')
        entries={f'row_{index}':object_schema({key:value for key,value in MATCH['properties'].items()
                                              if key!='sample'})
                 for index in range(1,len(cases)+1)}
        schema=object_schema(REVIEW_SCHEMA['properties']|{'samples':object_schema(entries)})
        row_prompt=prompt+'每个样本是一只动物的一整套九宫格。只返回每只动物一条记录。'
        review = response(review_model,row_prompt,[board,bench],schema,folder/'vision-by-animal.json')
        review['samples']=[{'sample':index}|value for index,value in enumerate(review['samples'].values(),1)]
        scores = review['scores']
        if any(not 0<=value<=20 for value in scores.values()) or any(
            not 0<=sample['readable_reactions']<=9 for sample in review['samples']
        ):
            raise ValueError('视觉评审超出分数范围')
        delivery = technical(run,phase,style,cases)
        scores['stability'] = max(0,scores['stability']-4*delivery.count(False))
        review.update(style=style['id'],delivery=delivery,total=sum(scores.values()))
        write_json(folder/'score.json',review)
        return review
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return {item['style']:item for item in pool.map(one,styles)}


def propose(run, baseline, styles, review_model, workers):
    def one(style):
        score=baseline[style['id']]
        folder=run/'reviews'/'round-1'/f"{style['id']}-pilot"
        prompt = (
            '你是猫狗聊天贴纸设计师。请实际看图，定义同一视觉方向的三个可直接生图的完整风格段落。'
            f'视觉方向 {style["name"]}。基础规格 {style["brief"]}。独立初评薄弱点 {score["weakness"]}。'
            f'逐图证据 {json.dumps(score["samples"],ensure_ascii=False)}。'
            '三个版本各改变一个主要变量：1 轮廓或用线策略，2 反应表情的造型语言，3 材质或关键色块。'
            '每个段落都必须保留同一身份、原照眼神格和原有画风家族，给出可观察的具体动作或材质规则。'
            '不要变更九格顺序、固定转向、表情种类或构图范围。'
            '将关键信息整理成150到250字中文，完整可独立替换旧风格段落。'
            '分别记录当前缺陷、一次改动、替换后的完整段落和复测判据。输出恰好三个版本。'
        )
        proposal=response(review_model,prompt,[folder/'evidence.jpg'],VARIANTS_SCHEMA,folder/'proposals.json')
        variants=proposal['variants']
        if len(variants)!=3 or len({variant['brief'] for variant in variants})!=3:
            raise ValueError('改进方向需要三个独立版本')
        return [style|variant|{'id':f"{style['id']}-v{number}",'reference_id':style['id']}
                for number,variant in enumerate(variants,1)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [variant for family in pool.map(one,styles) for variant in family]


def review_comparison(run, style, variant, pilot, review_model):
    assignments=[('A','round-1',style),('B','round-2',variant)]
    if Random(variant['id']).randrange(2):
        assignments=[('A','round-2',variant),('B','round-1',style)]
    folder=run/'reviews'/'comparisons'/variant['id']
    board=evidence_board(run,assignments,pilot,folder/'A-B.jpg')
    prompt=(
        '独立目视评审。左右 A、B 是同风格的不同版本，按两行比较同一只猫和同一只狗。'
        '第3格要维持原照眼形、开合、视线与左右色差。4、5格朝向分开。'
        '优先看轮廓和情绪清晰度、风格辨识度与一致性。两只都可用且整体确实更好才推荐某个版本。'
        '出现明显身份、眼神、比例或动作回退请说明。说出实际格号和可见理由，难区分时选 tie。'
    )
    result=response(review_model,prompt,[board],CHOICE_SCHEMA,folder/'vision.json')
    result['new_preferred']=any(mark==result['winner'] and phase=='round-2' for mark,phase,_ in assignments)
    write_json(folder/'decision.json',result)
    return result


def find_lookalikes(run, styles, cases, model):
    sheet=Image.new('RGB',(1240,924),PALE)
    draw=ImageDraw.Draw(sheet)
    stamp(draw,'每列为一个候选，从上到下依次是猫与狗的第3、6格',(15,11))
    for index,style in enumerate(styles):
        x=12+index*135
        stamp(draw,style['id'],(x,42))
        for row,case in enumerate(cases):
            folder=sheet_path(run,'round-1',style,case)
            for next_row,slot in enumerate((3,6)):
                delivered=folder/'delivery'/f'sticker-{slot}.png'
                if delivered.is_file():
                    paste(sheet,delivered,x,72+row*395+next_row*133,126,126)
                else:
                    paste(sheet,folder/'reference.jpg',x,72+row*395+next_row*133,126,126)
    path=run/'初选相似度对照.jpg'
    sheet.save(path,quality=95)
    prompt=('看图列出最容易认成同一画风的候选编号。只列两只动物上都很近、缩小后靠线条、色块、'
            '材质与轮廓无法可靠区分的组合。只看实际图，不以动物身份、姿势或编号相近作为证据。'
            '可输出空列表。每对指出很接近的实际画面特征。')
    result=response(model,prompt,[path],DUPLICATES_SCHEMA,run/'reviews'/'lookalikes.json')
    ids={style['id'] for style in styles}
    return [pair for pair in result['pairs'] if pair['first'] in ids and pair['second'] in ids
            and pair['first']!=pair['second']]


def shortlist(styles, scores, lookalikes):
    eligible=[style for style in styles if all(scores[style['id']]['delivery'])]
    similar={frozenset(pair) for pair in lookalikes}

    def diverse(group):
        if len({style['family'] for style in group})!=3:
            return False
        ids={style['id'] for style in group}
        return all(not pair<=ids for pair in similar)

    groups=(group for group in combinations(eligible,3) if diverse(group))
    selected=max(groups,key=lambda group:sum(scores[style['id']]['total'] for style in group),default=None)
    if selected is None:
        raise RuntimeError('能够完整出包的独立风格家族不足三个')
    return sorted(selected,key=lambda style:scores[style['id']]['total'],reverse=True)


RULES=('gaze','pose','framing','markings')


def focus_pressure(run,style,cases,model,label):
    """Recheck eye and orientation with isolated crops and an explicit rubric."""
    folder=run/'reviews'/'round-3'/f"{style['id']}-{label}"
    board=Image.new('RGB',(1004,548),'#f9fafb')
    draw=ImageDraw.Draw(board)
    files=('photo.jpg','delivery/sticker-3.png','delivery/sticker-4.png','delivery/sticker-5.png')
    for row,case in enumerate(cases):
        y=10+row*269
        case_dir=sheet_path(run,'round-3',style,case)
        if not load_json(case_dir/'result.json')['exported']:
            return None
        for slot,(title,file) in enumerate(zip(('原照','第3格','第4格','第5格'),files)):
            x=10+slot*248
            stamp(draw,f'样本 {row+1} · {title}',(x,y),16)
            paste(board,case_dir/file,x,y+32,234,222)
    path=folder/'眼神和左右转向.jpg'
    board.save(path,quality=95)
    direction={'type':'string','enum':['left','right','front','uncertain']}
    slot=object_schema({
        'gaze':{'type':'string','enum':['pass','fail','uncertain']},
        'turn4':direction,'turn5':direction,'evidence':STRING,
    })
    schema=object_schema({'row_1':slot,'row_2':slot})
    text=('独立核对图上两行，每行一只动物。第一列是原照，第二列是第3格，后两列明确标第4、5格。'
          'gaze 比较第二列与第一列的眼睛开合、眼形、视线和可见眼色。闭眼与睁眼不能判同，异瞳须核对画面左右。'
          'turn4 和 turn5 用鼻尖相对两侧脸颊的位置读画面方向。鼻尖朝屏幕右边写 right，朝左边写 left，正脸写 front。'
          '即使眼睛闭着，也要按鼻尖和脸颊判断。给出一句可见证据，无法分辨写 uncertain。')
    data=response(model,text,[path],schema,folder/'focus.json')
    return [data[f'row_{index}'] for index in range(1,len(cases)+1)]


def score_gates(record):
    return sum(sample[rule]=='pass' for sample in record['samples'] for rule in RULES)


def preserve_identity(old, new):
    previous={sample['sample']:sample for sample in old['samples']}
    return all(
        previous[sample['sample']][rule]!='pass' or sample[rule]=='pass'
        for sample in new['samples'] for rule in ('gaze','framing','markings')
    )


def evolve(run, settings, options, workers):
    styles,pilot,stress=(settings[key] for key in ('styles','pilot','stress'))
    model=settings['review_model']
    bench=comparison_bench(run,styles,pilot)
    baseline=assess(run,'round-1',styles,pilot,bench,model,workers)
    lookalikes=find_lookalikes(run,styles,pilot,model)
    duplicate_pairs=[(pair['first'],pair['second']) for pair in lookalikes]
    selected=shortlist(styles,baseline,duplicate_pairs)
    print('入选三个方向', [style['id'] for style in selected],flush=True)
    variants=propose(run,baseline,selected,model,workers)
    write_json(run/'variant-plan.json',variants)
    print('九个实图改进版已排队',flush=True)
    run_jobs(run,'round-2',variants,pilot,options,workers)
    second=assess(run,'round-2',variants,pilot,bench,model,workers)
    parents={style['id']:style for style in selected}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        comparisons=dict(zip(
            (variant['id'] for variant in variants),
            pool.map(lambda variant:review_comparison(run,parents[variant['reference_id']],variant,pilot,model),variants),
            strict=True,
        ))
    retained=[]
    for parent in selected:
        old=baseline[parent['id']]
        viable=[]
        for variant in variants:
            if variant['reference_id']!=parent['id']:
                continue
            score=second[variant['id']]
            comparable=(all(score['delivery']) and score['total']>=old['total']+2
                        and score_gates(score)>=score_gates(old) and preserve_identity(old,score))
            if comparable and comparisons[variant['id']]['new_preferred']:
                viable.append(variant)
        best=max(viable,key=lambda style:second[style['id']]['total'],default=parent)
        phase='round-1' if best is parent else 'round-2'
        retained.append({'style':best,'phase':phase,
                         'evaluation':(baseline if phase=='round-1' else second)[best['id']]})
    retained.sort(key=lambda row:row['evaluation']['total'],reverse=True)
    write_json(run/'retained.json',retained)
    finalists=[row['style'] for row in retained[:2]]
    print('压力测试', [style['id'] for style in finalists],flush=True)
    run_jobs(run,'round-3',finalists,pilot+stress,options,workers)
    rounds={
        key:assess(run,'round-3',finalists,case_group,bench,model,workers,key)
        for key,case_group in (('repeat',pilot),('cats',stress[:2]),('dogs',stress[2:]))
    }
    groups={'repeat':pilot,'cats':stress[:2],'dogs':stress[2:]}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending={(style['id'],key):pool.submit(focus_pressure,run,style,group,model,key)
                 for style in finalists for key,group in groups.items()}
        focused={item:future.result() for item,future in pending.items()}
    results={}
    for row in retained[:2]:
        style=row['style']
        reviews=[rounds[key][style['id']] for key in rounds]
        for key,review in zip(rounds,reviews):
            decisions=focused[(style['id'],key)]
            if decisions is None:
                continue
            review['focused_check']=decisions
            for sample,decision in zip(review['samples'],decisions,strict=True):
                sample['full_grid_gaze']=sample['gaze']
                sample['full_grid_pose']=sample['pose']
                sample['gaze']=decision['gaze']
                turns=(decision['turn4'],decision['turn5'])
                sample['pose']='pass' if turns==('right','left') else ('uncertain' if 'uncertain' in turns else 'fail')
        results[style['id']]={
            'delivery':sum(sum(review['delivery']) for review in reviews),
            'average':round(mean(review['total'] for review in reviews),1),
            'gates':sum(score_gates(review) for review in reviews),
            'repeat_delta':round(rounds['repeat'][style['id']]['total']-row['evaluation']['total'],1),
            'reviews':reviews,
        }
    primary=max(finalists,key=lambda style:(
        results[style['id']]['delivery'],results[style['id']]['gates'],results[style['id']]['average'],
    ))
    data={'baseline':baseline,'lookalikes':lookalikes,'variants':second,'comparisons':comparisons,'retained':retained,
          'pressure':results,'winner':primary['id']}
    write_json(run/'selection.json',data)
    final_dir=run/'round-4'
    for entry in retained:
        style=entry['style']
        destination=final_dir/style['id']
        write_json(destination/'style.json',style|{
            'selected_phase':entry['phase'],'role':'主风格' if style['id']==primary['id'] else '备选',
            'parameters':load_json(sheet_path(run,entry['phase'],style,pilot[0])/'request.json')['options'],
            'image_roles':['原照锁定身份和眼神','同一只宠物的一张风格裁片锁定画法'],
        })
        (destination/'pack-auto.txt').write_text(style_prompt(style,None)+'\n')
        (destination/'pack-head.txt').write_text(style_prompt(style,'head')+'\n')
    print('主风格',primary['id'],'评审和可复用提示词已保存',flush=True)
