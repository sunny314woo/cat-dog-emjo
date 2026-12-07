import uuid

import pytest
from fastapi.testclient import TestClient

from server.main import create_app
from server.providers import Providers, ProviderError
from server.settings import ROOT, Settings
from server.store import DemoStore
from server.catalog import EXPRESSIONS, PACK_PROMPT_VERSION, build_prompt
from server.expressive_prompts import PET_CELL_VIEWS, PET_GAZE_CELL
from server.scene_packs import SCENES


@pytest.fixture
def workflow(tmp_path):
    settings=Settings(data_dir=tmp_path)
    providers=Providers(settings)
    app=create_app(settings,DemoStore(),providers,False)
    with TestClient(app) as client:
        client.get('/sticker/api/catalog')
        yield client,app.state.service,providers


def preview(client,key=None):
    return client.post('/sticker/api/style-previews',data={'request_id':key or str(uuid.uuid4())},
                       files={'photos':('original.png',(ROOT/'assets/cat-photo.png').read_bytes(),'image/png')})


def test_original_and_only_selected_style_reach_final_request(workflow,monkeypatch):
    client,service,providers=workflow
    calls=[]
    original=providers.generate
    def capture(prompt,photos):
        calls.append((prompt,photos));return original(prompt,photos)
    monkeypatch.setattr(providers,'generate',capture)
    key=str(uuid.uuid4());first=preview(client,key).json();jid=first['id']
    assert first['state']=='PREVIEW_QUEUED'
    assert preview(client,key).json()['id']==jid
    assert service.work_once()
    folder=service.s.data_dir/'jobs'/jid
    source=(folder/'input-1.jpg').read_bytes()
    result=client.get('/sticker/api/generations/'+jid).json()
    assert result['state']=='STYLE_READY'
    assert len(result['preview_styles'])==4
    assert client.get('/sticker/api/style-previews/'+jid+'/2').status_code==200
    assert client.get('/sticker/api/files/'+jid+'/sticker-1.png').status_code==409
    with TestClient(client.app) as stranger:
        assert stranger.get('/sticker/api/style-previews/'+jid+'/2').status_code==404
    chosen=result['preview_styles'][1]['id']
    reference=(folder/'style-reference-2.jpg').read_bytes()
    path='/sticker/api/generations/'+jid+'/style'
    assert client.post(path,json={'style':chosen}).json()['state']=='QUEUED'
    assert client.post(path,json={'style':chosen}).status_code==200
    assert client.post(path,json={'style':result['preview_styles'][0]['id']}).status_code==409
    assert service.work_once()
    assert len(calls)==1
    assert calls[0][1]==[source,reference]
    assert '最后第2张' in calls[0][0]
    final_prompt=calls[0][0]
    assert '原照片不锁定九格的姿势、视角或轮廓' in final_prompt
    assert '本页没有单眼眨眼表情' in final_prompt
    assert '第一张为身份与构图主参考' not in final_prompt
    assert len({e['pose'] for e in EXPRESSIONS})==9
    for expression in EXPRESSIONS:
        prefix = f"其他角色第{expression['cell_index']}格："
        line = next(line for line in final_prompt.splitlines() if line.startswith(prefix))
        assert expression['pose'] in line and expression['eyes'] in line
        assert expression['label'] not in line
    with service.store.transaction() as tx:
        assert tx.get('jobs',jid)['prompt_version']==PACK_PROMPT_VERSION
    assert not (folder/'input-1.jpg').exists()
    assert client.get('/sticker/api/generations/'+jid).json()['state']=='READY'
    assert not service.work_once()


def test_older_preview_keeps_its_saved_final_prompt_and_version(workflow):
    client,service,_=workflow
    jid=preview(client).json()['id'];service.work_once()
    with service.store.transaction() as tx:
        job=tx.get('jobs',jid);job.pop('final_prompt_version',None)
        job['prompt_version']='legacy-two-stage'
        chosen=job['preview_styles'][0]['id']
        job['final_prompts'][chosen]='legacy-saved-final-prompt'
        tx.put('jobs',jid,job)
    assert client.post('/sticker/api/generations/'+jid+'/style',json={'style':chosen}).status_code==200
    with service.store.transaction() as tx:
        job=tx.get('jobs',jid)
        assert job['prompt']=='legacy-saved-final-prompt'
        assert job['prompt_version']=='legacy-two-stage'


@pytest.mark.parametrize('scene_id', SCENES)
def test_expressive_pack_has_nine_ordered_actions_with_optional_props(scene_id):
    scene = SCENES[scene_id]
    prompts = {
        on: build_prompt('photo_real_cutout', 3, on, style_reference=True, expressive=True, scene_id=scene_id)
        for on in (True, False)
    }
    for on, prompt in prompts.items():
        assert '前3张是原照片' in prompt and '最后第4张是所选画风样张' in prompt
        numbered = [line for line in prompt.splitlines() if line[:1].isdigit()]
        assert len(numbered) == len(EXPRESSIONS) == 9
        for i, (line, (_, action, prop)) in enumerate(zip(numbered, scene.reactions), 1):
            general_action = action + (prop if on else '')
            gaze_cell = {'work': 1, 'social': 3, 'study': 3}[scene_id]
            assert (PET_GAZE_CELL in line) is (i == gaze_cell)
            pet_action, separator, other_action = line.partition(' 其他角色：')
            assert separator and other_action == general_action
            assert pet_action.startswith(f'{i}. 猫狗：')
            if i != gaze_cell:
                assert PET_CELL_VIEWS[scene_id][i - 1] in pet_action
            if scene_id == 'social':
                pet_props = {3: '心形', 5: '花束', 7: '纸巾', 8: '缎带', 9: '睡帽'}
                assert {prop for prop in pet_props.values() if prop in pet_action} == (
                    {pet_props[i]} if on and i in pet_props else set())
        assert all(cell['label'] not in prompt for cell in scene.cells())
    assert sum(bool(prop) for _, _, prop in scene.reactions) == 5


@pytest.mark.parametrize('scene_id,gaze_cell', [('work', 1), ('social', 3), ('study', 3)])
def test_head_framing_preserves_original_gaze_in_one_cell(scene_id, gaze_cell):
    prompt = build_prompt('soft_kawaii_chibi', 1, False, True, expressive=True,
                          pet_framing='head', scene_id=scene_id)
    lines = [line for line in prompt.splitlines() if line[:1].isdigit()]
    assert len(lines) == 9
    assert [i for i, line in enumerate(lines, 1) if PET_GAZE_CELL in line] == [gaze_cell]
    assert '颈部只在下巴下保留短段' in prompt
    other_cells = ' '.join(line for i, line in enumerate(lines, 1) if i != gaze_cell)
    assert all(view in other_cells for view in ('正面', '画面左', '画面右'))


def test_regular_pack_keeps_gaze_in_pet_affection_cell_only():
    from server.catalog import preview_style_ids
    prompt = build_prompt(preview_style_ids()[0], 2, False, True)
    lines = [line for line in prompt.splitlines() if line[:1].isdigit()]
    assert len(lines) == 9
    assert [i for i, line in enumerate(lines, 1) if PET_GAZE_CELL in line] == [9]
    assert lines[8].startswith('9. 猫狗：')
    assert '双眼同时柔和睁开' not in lines[8]
    assert '其他角色第9格：' in prompt
    assert lines[0].startswith('1. 猫狗：正面看向观者')
    assert '鼻尖指向画面右边缘' in lines[3]


def test_white_outline_keeps_opaque_fur_and_transparent_canvas():
    from PIL import Image, ImageDraw
    from server.imaging import add_white_outline

    sticker = Image.new('RGBA', (64, 64))
    ImageDraw.Draw(sticker).rectangle((20, 20, 43, 43), fill=(136, 86, 45, 255))
    outlined = add_white_outline(sticker, 5)
    assert outlined.getpixel((20, 30)) == (136, 86, 45, 255)
    assert outlined.getpixel((15, 30)) == (255, 255, 255, 255)
    assert outlined.getpixel((14, 30))[3] == 0
    assert outlined.getpixel((0, 0))[3] == 0


def test_expired_and_cancelled_preview_release_reservation_once(workflow):
    client,service,_=workflow
    jid=preview(client).json()['id'];service.work_once()
    assert not client.get('/sticker/api/me').json()['trial_available']
    assert client.delete('/sticker/api/style-previews/'+jid).status_code==200
    assert client.delete('/sticker/api/style-previews/'+jid).status_code==200
    assert client.get('/sticker/api/me').json()['trial_available']
    assert not (service.s.data_dir/'jobs'/jid).exists()
    jid=preview(client).json()['id'];service.work_once()
    with service.store.transaction() as tx:expires=tx.get('jobs',jid)['expires']
    service.clock=lambda:expires+1
    service.maintenance();service.maintenance()
    assert client.get('/sticker/api/me').json()['trial_available']
    assert client.get('/sticker/api/style-previews/'+jid+'/1').status_code!=200


def test_paid_final_failure_does_not_charge_twice(workflow,monkeypatch):
    client,service,providers=workflow
    client.post('/sticker/api/auth/code',json={'email':'test@example.com'})
    client.post('/sticker/api/auth/verify',json={'email':'test@example.com','code':'123456'})
    uid=service.digest('test@example.com')
    with service.store.transaction() as tx:
        user=tx.get('users',uid);user['paid_once']=True;tx.put('users',uid,user)
        service._grant(tx,'test-grant',uid,1,'test')
    jid=preview(client).json()['id'];service.work_once()
    assert client.get('/sticker/api/me').json()['pack_pending']==1
    result=client.get('/sticker/api/generations/'+jid).json()
    client.post('/sticker/api/generations/'+jid+'/style',json={'style':result['preview_styles'][0]['id']})
    def fail(*args):raise ProviderError('quota','image_quota_exceeded',{'status':429,'upstream_code':'QuotaExceeded'})
    monkeypatch.setattr(providers,'generate',fail)
    service.work_once();assert not service.work_once()
    me=client.get('/sticker/api/me').json()
    assert (me['pack_balance'],me['pack_used'],me['pack_pending'])==(1,0,0)
    with service.store.transaction() as tx:
        job=tx.get('jobs',jid)
        assert job['failure_stage']=='generation'
        assert job['provider_diagnostics']['upstream_code']=='QuotaExceeded'


def test_preview_recovery_uses_saved_output_without_second_call(workflow,monkeypatch):
    client,service,providers=workflow
    jid=preview(client).json()['id']
    folder=service.s.data_dir/'jobs'/jid
    (folder/'style-output.png').write_bytes((ROOT/'assets/cat-styles.png').read_bytes())
    with service.store.transaction() as tx:
        job=tx.get('jobs',jid);job.update(state='PREVIEW_GENERATING',lease_until=0);tx.put('jobs',jid,job)
    def unexpected(*args):raise AssertionError('must not call the model again')
    monkeypatch.setattr(providers,'generate_styles',unexpected)
    service.maintenance();service.work_once()
    assert client.get('/sticker/api/generations/'+jid).json()['state']=='STYLE_READY'
    assert (folder/'input-1.jpg').exists()


def test_soft_matting_bridge_does_not_merge_solid_subjects():
    from PIL import Image, ImageDraw
    from server.slicing import extract_subjects
    image=Image.new('RGBA',(600,600))
    draw=ImageDraw.Draw(image)
    for y in range(3):
        for x in range(3):draw.rectangle((x*200+40,y*200+40,x*200+160,y*200+160),fill=(80,100,120,255))
    draw.rectangle((160,80,240,100),fill=(80,100,120,145))
    assert len(extract_subjects(image,core_threshold=160))==9
    draw.rectangle((160,80,240,100),fill=(80,100,120,255))
    with pytest.raises(ValueError,match='主体数量'):
        extract_subjects(image,core_threshold=160)
