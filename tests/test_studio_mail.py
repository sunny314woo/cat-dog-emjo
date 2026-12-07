from email import policy
from email.parser import BytesParser
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from server.main import create_app
from server.settings import Settings
from server.store import DemoStore
from server.studio_local import StudioProviders
from server.studio_mail import mail_language
from test_ios_studio import API, MOBILE, login, upload


@pytest.fixture
def studio(tmp_path,monkeypatch):
    monkeypatch.delenv('EMJO_STUDIO_RESEND_API_KEY',raising=False)
    monkeypatch.delenv('EMJO_STUDIO_MAIL_FROM',raising=False)
    settings=Settings(mode='demo',data_dir=tmp_path/'media',mobile_commerce_simulation=True,studio_only=False)
    provider=StudioProviders(settings,tmp_path,'demo')
    return create_app(settings,DemoStore(settings.data_dir/'state.json'),provider,start_worker=False)


def messages(provider):
    return [BytesParser(policy=policy.default).parsebytes(path.read_bytes()) for path in provider.inbox.glob('*.eml')]


@pytest.mark.parametrize('header,lang,login_title,deletion_title,delivery_title,attached_text,large_text',[
    ('fr-CA, en-GB;q=0.9, zh-Hans;q=0.5','en','sign-in code','Confirm deletion',
     'Your nine stickers are ready','Unzip the attached','Save sticker pack ZIP'),
    ('zh-Hans-CN, en;q=0.8','zh-Hans','登录验证码','确认删除','你的九张贴纸已准备好','解压附件','保存整套 ZIP'),
    ('zh-HK, en;q=0.8','zh-Hant','登入驗證碼','確認刪除','你的九張貼圖已準備好','解壓縮附件','儲存整套 ZIP'),
])
@pytest.mark.parametrize('large',[False,True])
def test_native_mailbox_in_creation_language_after_restart(studio,header,lang,login_title,deletion_title,
                                                          delivery_title,attached_text,large_text,large):
    svc=studio.state.service
    provider=svc.providers
    with TestClient(studio,headers={**MOBILE,'Accept-Language':header}) as c:
        login(c,'language@example.invalid')
        sign_in,=messages(provider)
        assert login_title in sign_in['Subject']
        assert '<strong>123456</strong>' in sign_in.get_body(('html',)).get_content()
        code=c.post(API+'/mobile/account/deletion-code').json()['demo_code']
        erasure,=[m for m in messages(provider) if deletion_title in m['Subject']]
        assert '<strong>'+code+'</strong>' in erasure.get_body(('html',)).get_content()
        cfg=c.get(API+'/mobile/config').json()
        jid=upload(c,cfg,str(uuid4()),'pet').json()['id']
        c.headers['Accept-Language']='zh-Hant' if lang=='en' else 'en-US'
        assert c.get(API+'/me').status_code==200
    archive=svc.s.data_dir/'jobs'/jid/'stickers.zip'
    with ZipFile(archive,'w') as out:
        out.writestr('fixture.txt',b'x'*(10*1024*1024+1) if large else b'offline delivery fixture')
    with svc.store.transaction() as tx:
        job=tx.get('jobs',jid)
        assert job['studio_mail_language']==lang
        job.update(state='READY',unlocked=True)
        tx.put('jobs',jid,job)
        svc._queue_delivery(tx,job)
    resumed=create_app(svc.s,DemoStore(svc.store.path),provider,start_worker=False).state.service
    resumed.mail_once()
    delivered,=[m for m in messages(provider) if m['Subject']==delivery_title]
    body=delivered.get_body(('html',)).get_content()
    assert (large_text if large else attached_text) in body and 'href=' not in body
    attachments=list(delivered.iter_attachments())
    assert len(attachments)==(0 if large else 1)
    if attachments:
        assert attachments[0].get_payload(decode=True)==archive.read_bytes()


def test_h5_login_and_delivery_keep_the_original_copy(studio):
    svc=studio.state.service
    with TestClient(studio,headers={'Accept-Language':'en'}) as c:
        login(c,'web@example.invalid')
        message,=messages(svc.providers)
        assert message['Subject']=='你的 EMJO 登录验证码'
        path=svc.s.data_dir/'jobs'/'web'
        path.mkdir(parents=True)
        (path/'stickers.zip').write_bytes(b'web fixture')
        with svc.store.transaction() as tx:
            job={'id':'web','user_id':svc.digest('web@example.invalid'),'state':'READY','unlocked':True,
                 'expires':svc.clock()+86400}
            tx.put('jobs','web',job)
            svc._queue_delivery(tx,job)
        svc.mail_once()
        delivered,=[m for m in messages(svc.providers) if m['Subject']=='你的九种小心情，准备好啦']
        assert '下载完整贴纸包' in delivered.get_body(('html',)).get_content()


def test_language_fallback_and_script_precedence():
    for header,expected in [(None,'en'),('fr-FR','en'),('zh-TW;q=0,en-US;q=0.5','en'),
                            ('zh-Hant-CN','zh-Hant'),('zh-Hans-HK','zh-Hans'),('zh-MO','zh-Hant'),
                            ('zh-SG','zh-Hans'),('en;q=0.2, zh-TW;q=0.9','zh-Hant')]:
        assert mail_language(header)==expected


def test_live_mail_transport_never_echoes_login_code_on_demo_without_commerce(studio,monkeypatch):
    svc=studio.state.service
    svc.s.mobile_commerce_simulation=False
    svc.s.studio_only=True
    monkeypatch.setattr(svc.providers,'mobile_delivery_mode','provider')
    sent=[]
    monkeypatch.setattr(svc.providers,'email',lambda *args: sent.append(args) or 'offline-accept')
    with TestClient(studio,headers={**MOBILE,'Accept-Language':'zh-Hant'}) as c:
        response=c.post(API+'/auth/code',json={'email':'provider@example.invalid'})
        assert response.json()=={'demo_code':None}
        assert sent[0][1]=='「我的貼圖」登入驗證碼'
