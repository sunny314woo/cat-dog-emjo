from contextlib import asynccontextmanager
from pathlib import Path
import asyncio
import json
import os
import re
import secrets
from urllib.parse import urlparse
from fastapi import FastAPI, Request, Response, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from .settings import ROOT, Settings
from .store import DemoStore, MySQLStore
from .providers import Providers, ProviderError, verify_signature
from .service import AI_CONSENT_VERSION, Service, RuleError
from .mobile_commerce import StudioCommerce
from .catalog import (CATALOG, MIN_PURCHASE_PACKS, MIN_PURCHASE_USD_MINOR, MOBILE_SUBJECT_TYPES,
                      PRODUCTS, SALE_PACKS, PACK_PROMPT_VERSION, mobile_style_specs, public_preview_styles)
from .expressive_prompts import EXPRESSIVE_PACK_VERSION
from .scene_packs import DEFAULT_SCENE, public_scenes

class EmailInput(BaseModel): email: str = Field(max_length=254)
class VerifyInput(EmailInput):
    code: str = Field(max_length=6)
    referral: str | None = Field(default=None,max_length=40)
class DeleteAccountInput(BaseModel): code: str = Field(max_length=32)
class ClaimInput(BaseModel): cells: list[int]
class StyleInput(BaseModel): style: str = Field(max_length=80)
class AnimationInput(BaseModel): retry: bool = False
class ShareInput(BaseModel):
    cell: int
    variant: str = "png512"
class CheckoutInput(BaseModel):
    product: str
    generation_id: str | None = None
    order_id: str | None = Field(default=None,max_length=64)
class StudioOrderInput(BaseModel):
    request_id: str = Field(max_length=64)
    product: str = Field(max_length=32)
    generation_id: str | None = Field(default=None,max_length=64)
class AppleTransactionInput(BaseModel):
    signed_transaction: str = Field(min_length=1, max_length=50000)
class AppleNotificationInput(BaseModel):
    signedPayload: str = Field(min_length=1, max_length=100000)
class FeedbackInput(BaseModel):
    category: str = Field(max_length=80)
    description: str = Field(default='',max_length=1000)

def create_app(settings=None, store=None, providers=None, start_worker=True, *, apple_verifier=None):
    settings=settings or Settings();settings.validate()
    image_test=settings.mode=='test'
    image_animation=image_test and settings.image_provider=='openai'
    local_name='image-test-state.json' if image_test else 'demo-state.json'
    store=store or (MySQLStore() if settings.mode=='live' else DemoStore(settings.data_dir/local_name))
    if providers is None and settings.studio_only:
        from .studio_local import StudioProviders
        providers = StudioProviders(settings, settings.data_dir, settings.image_provider)
        if settings.apple_commerce and (providers.mobile_delivery_mode != 'provider' or not providers.image_generation_ready):
            raise RuntimeError('Configure the standalone Studio image and email providers before enabling Apple commerce')
    service=Service(settings,store,providers or Providers(settings))
    commerce=StudioCommerce(service)
    apple = None
    if settings.apple_commerce:
        from .apple_commerce import AppleCommerce
        apple = AppleCommerce(service, verifier=apple_verifier)
    async def worker(operation):
        while True:
            try:
                await run_in_threadpool(operation)
            except Exception:
                # Never log private upload data, emails, provider credentials or OTPs.
                import logging;logging.getLogger('emjo').error('Background operation failed; retained state for recovery')
            await asyncio.sleep(1)
    @asynccontextmanager
    async def lifespan(app):
        def payments():
            service.maintenance()
            service.payment_once()
        operations=(service.work_once,service.maintenance) if image_test else (service.work_once,payments,service.mail_once)
        if settings.studio_only:operations=(service.work_once,service.maintenance,service.mail_once)
        if image_animation:operations+= (service.animations.work_once,)
        tasks=[asyncio.create_task(worker(operation)) for operation in operations] if start_worker else []
        yield
        for task in tasks:task.cancel()
        for task in tasks:
            try:await task
            except asyncio.CancelledError:pass
    app=FastAPI(title='EMJO isolated API',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.add_middleware(CORSMiddleware,allow_origins=[urlparse(settings.public_url).scheme+'://'+urlparse(settings.public_url).netloc],allow_credentials=True,allow_methods=['GET','POST','DELETE'],allow_headers=['Content-Type'])
    app.state.service=service
    @app.exception_handler(RuleError)
    async def rule_handler(request,exc):
        payload={'error':str(exc)}
        if exc.code:payload['code']=exc.code
        return JSONResponse(payload,status_code=exc.status)
    @app.exception_handler(ProviderError)
    async def provider_handler(request,exc):return JSONResponse({'error':str(exc)},status_code=503)
    @app.middleware('http')
    async def safeguards(request,call_next):
        client_environment = request.headers.get('X-EMJO-Apple-Environment')
        if client_environment is not None and (apple is None or client_environment != settings.apple_environment):
            return JSONResponse({'error':'App 商店环境不匹配','code':'apple_environment_mismatch'},status_code=409)
        if settings.studio_only:
            suffix = request.url.path.removeprefix(settings.api_prefix + '/')
            allow_apple = apple is not None and request.method == 'POST' and suffix == 'apple/notifications'
            allow_mobile = (request.headers.get('X-EMJO-Client') == 'ios' and re.fullmatch(
                r'me|mobile/(?:config|orders(?:/[\w-]+)?|apple/(?:account|transactions)|account/(?:deletion-code|delete))|'
                r'account/history|auth/(?:code|verify|logout)|style-previews(?:/[\w-]+(?:/[1-4])?)?|'
                r'generation-requests/[\w-]+|files/[\w-]+/[\w.-]+|'
                r'generations/[\w-]+(?:/(?:style|claim|unlock|stickers|feedback|delivery(?:/retry)?))?', suffix))
            allow_simulated_order_change = (settings.mode == 'demo' and settings.mobile_commerce_simulation
                and request.method == 'POST' and request.headers.get('X-EMJO-Client') == 'ios'
                and re.fullmatch(r'mobile/orders/[\w-]+/(pay|cancel)', suffix))
            if (not request.url.path.startswith(settings.api_prefix + '/') or
                    not (allow_apple or allow_mobile or allow_simulated_order_change)):
                return JSONResponse({'error':'接口不存在'},status_code=404)
        if image_test and request.headers.get('X-EMJO-Client')=='ios':
            return JSONResponse({'error':'接口不存在'},status_code=404)
        if image_test and (not request.client or request.client.host!='127.0.0.1' or
                           request.headers.get('host')!=urlparse(settings.public_url).netloc):
            return JSONResponse({'error':'生图测试入口仅限本机'},status_code=403)
        if request.method in ('POST','PUT','DELETE','PATCH'):
            origin=request.headers.get('origin')
            if origin and origin != urlparse(settings.public_url).scheme+'://'+urlparse(settings.public_url).netloc and urlparse(origin).netloc!=request.headers.get('host'):
                return JSONResponse({'error':'请求来源不匹配'},status_code=403)
            length=request.headers.get('content-length')
            if length and (not length.isdigit() or int(length)>48*1024*1024):return JSONResponse({'error':'上传内容过大'},status_code=413)
            if request.url.path.endswith(('/generations','/style-previews')) and request.method=='POST' and not length:
                return JSONResponse({'error':'上传请求需要指定长度'},status_code=411)
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
        if '/api/' in request.url.path:response.headers.setdefault('Cache-Control','private, no-store')
        return response
    cookie_name=f'emjo_image_test_{settings.image_provider}_session' if image_test else 'emjo_session'
    mobile_cookie='emjo_mobile_session'
    def identity(request):
        mobile=not image_test and (request.headers.get('X-EMJO-Client')=='ios' or
            request.url.path==settings.api_prefix+'/mobile/config')
        current_cookie=mobile_cookie if mobile else cookie_name
        token,row=service.session(request.cookies.get(current_cookie),mobile=mobile)
        request.state.emjo_cookie=current_cookie
        request.state.emjo_token=token
        return row['id']
    def session_response(request,data):
        response=JSONResponse(data)
        response.set_cookie(request.state.emjo_cookie,request.state.emjo_token,max_age=365*86400,httponly=True,
                            secure=settings.mode=='live',samesite='lax',path='/')
        return response
    prefix=settings.api_prefix
    orders = apple if apple is not None else commerce
    if not image_test:
        @app.get(prefix+'/mobile/config')
        def mobile_config(request:Request):
            styles={kind:[{'id':key,'name':spec['name']} for key,spec in mobile_style_specs(kind).items()]
                    for kind in MOBILE_SUBJECT_TYPES}
            payment = commerce.config()
            product_ids = []
            if apple is not None:
                payment.update(commerce_mode='storekit', simulated_products=[],
                               paid_generation_enabled=True, balance_unlock_enabled=True,
                               delivery_mode=service.studio_mail_mode)
                product_ids = settings.apple_sale_product_ids
            data={'api_version':1,'subject_types':list(MOBILE_SUBJECT_TYPES),'styles':styles,
                'ai_provider':service.providers.image_options.provider,'consent_version':AI_CONSENT_VERSION,
                **payment,'account_deletion_enabled':settings.account_deletion_enabled,'image_generation_ready':bool(getattr(service.providers,'image_generation_ready',True)),
                'storekit_product_ids':product_ids,'apple_environment':settings.apple_environment if apple is not None else None,
                'asset_variant':'imessage408'}
            if request.headers.get('X-EMJO-Apple-Environment') is not None:
                return data
            identity(request)
            return session_response(request,data)

        @app.get(prefix+'/generation-requests/{request_id}')
        def generation_request(request_id:str,request:Request):
            return service.generation_request(identity(request),request_id)

        @app.get(prefix+'/generations/{jid}/stickers')
        def messages_stickers(jid:str,request:Request):
            return service.messages_stickers(identity(request),jid)
    if settings.studio_commerce:
        @app.get(prefix+'/mobile/orders')
        def studio_order_history(request:Request,cursor:str|None=None):
            return orders.history(identity(request),cursor)

        @app.get(prefix+'/mobile/orders/{oid}')
        def studio_order(oid:str,request:Request):return orders.get(identity(request),oid)
    if settings.mobile_commerce_simulation:
        @app.post(prefix+'/mobile/orders')
        def create_studio_order(body:StudioOrderInput,request:Request):
            return commerce.create(identity(request),body.request_id,body.product,body.generation_id)
        @app.post(prefix+'/mobile/orders/{oid}/pay')
        def pay_studio_order(oid:str,request:Request):return commerce.finish(identity(request),oid,True)

        @app.post(prefix+'/mobile/orders/{oid}/cancel')
        def cancel_studio_order(oid:str,request:Request):return commerce.finish(identity(request),oid,False)
    if settings.studio_commerce:
        @app.get(prefix+'/generations/{jid}/delivery')
        def studio_delivery(jid:str,request:Request):return orders.delivery(identity(request),jid)

        @app.post(prefix+'/generations/{jid}/delivery/retry')
        def retry_studio_delivery(jid:str,request:Request):return orders.delivery(identity(request),jid,retry=True)
    if settings.account_deletion_enabled:
        @app.post(prefix+'/mobile/account/deletion-code')
        def deletion_code(request:Request):
            return service.deletion.request_code(identity(request),request.headers.get('Accept-Language'))

        @app.post(prefix+'/mobile/account/delete')
        def delete_account(body:DeleteAccountInput,request:Request):
            result=service.deletion.confirm(identity(request),body.code)
            response=JSONResponse(result)
            response.delete_cookie(mobile_cookie,path='/')
            return response
    if apple is not None:
        @app.get(prefix+'/mobile/apple/account')
        def apple_account(request:Request):return apple.account(identity(request))

        @app.post(prefix+'/mobile/apple/transactions')
        def apple_transaction(body:AppleTransactionInput,request:Request):
            return apple.submit(identity(request),body.signed_transaction)

        @app.post(prefix+'/apple/notifications')
        def apple_notification(body:AppleNotificationInput):return apple.notification(body.signedPayload)
    @app.get(prefix+'/catalog')
    def catalog(request:Request):
        sid=identity(request)
        scenes={'scenes':public_scenes(),'default_scene':DEFAULT_SCENE} if image_test else {}
        products=[dict(p,price_id=(os.getenv('PADDLE_PRICE_'+p['id']+'_ID') or None) if p['id'] in SALE_PACKS else None,
                       available=service.payment_ready(p['id']) and bool(os.getenv('PADDLE_CLIENT_TOKEN'))) for p in PRODUCTS.values()]
        return session_response(request,{'styles':public_preview_styles(image_test),'theme':CATALOG['theme'],'products':products,
            **scenes,
            'me':service.me(sid),'calibration':{'enabled':settings.calibration_enabled,'limit':settings.calibration_limit,'days':settings.calibration_days},
            'workflow':'personalized_styles_v1',
            'payment_workflow':'durable_notifications_v1',
            'order_workflow':'work_bound_packs_v1',
            'min_purchase_packs':MIN_PURCHASE_PACKS,'min_purchase_usd_minor':MIN_PURCHASE_USD_MINOR,
            'delivery_workflow':'discounted_multiformat_v2',
            'generation_requires_email':settings.mode=='live',
            'image_test':{'provider':settings.image_provider,'model':service.providers.image_options.model_id,
                          'archive':True,'animation':image_animation,
                          'human_styles':public_preview_styles(True,human=True)} if image_test else None,
            'pack_prompt_version':EXPRESSIVE_PACK_VERSION if image_test else PACK_PROMPT_VERSION,
            'debug_retain_assets':settings.retain_generated_assets,
            'paddle':{'environment':os.getenv('PADDLE_ENVIRONMENT','sandbox'),'clientToken':'' if image_test else os.getenv('PADDLE_CLIENT_TOKEN','')}})
    @app.get(prefix+'/me')
    def me(request:Request):
        sid=identity(request)
        data=service.me(sid)
        if apple is not None and data['email']:data.update(apple.account(sid))
        return session_response(request,data)
    @app.get(prefix+'/account/history')
    def account_history(request:Request,cursor:str|None=None):return service.account_history(identity(request),cursor)
    if image_test:
        @app.get(prefix+'/image-test/archive')
        def image_test_archive(request:Request):
            return session_response(request,{'jobs':service.image_test_archive(identity(request))})

        @app.get(prefix+'/image-test/archive/{jid}/{name}')
        def image_test_archive_file(jid:str,name:str,request:Request):
            path,media_type=service.image_test_archive_file(identity(request),jid,name)
            return FileResponse(path,media_type=media_type,
                                filename=name if media_type=='application/zip' else None,
                                headers={'Cross-Origin-Resource-Policy':'same-origin'})

    if image_animation:
        @app.get(prefix+'/generations/{jid}/animations')
        def animation_status(jid:str,request:Request):
            return service.animations.status(service.animation_job(identity(request),jid))

        @app.post(prefix+'/generations/{jid}/animations')
        def animation_start(jid:str,body:AnimationInput,request:Request):
            return service.queue_animations(identity(request),jid,body.retry)

        @app.get(prefix+'/generations/{jid}/animations/{name}')
        def animation_file(jid:str,name:str,request:Request):
            path=service.animation_file(identity(request),jid,name)
            zipped=name.endswith('.zip')
            return FileResponse(path,filename=name if zipped else None,media_type='application/zip' if zipped else 'image/gif',
                                headers={'Cross-Origin-Resource-Policy':'same-origin'})

    @app.post(prefix+'/auth/code')
    def code(body:EmailInput,request:Request):
        if image_test:raise RuleError('本地生图测试无需验证邮箱',404)
        return session_response(request,service.request_code(identity(request),body.email,request.headers.get('Accept-Language')))
    @app.post(prefix+'/auth/verify')
    def verify(body:VerifyInput,request:Request):
        if image_test:raise RuleError('本地生图测试无需验证邮箱',404)
        sid=identity(request)
        tokens=None
        if request.state.emjo_cookie==mobile_cookie:
            tokens=(request.state.emjo_token,secrets.token_hex(32))
        data=service.verify_code(sid,body.email,body.code,body.referral,mobile_tokens=tokens)
        if tokens:
            request.state.emjo_token=tokens[1]
            if apple is not None: data.update(apple.account(service.session(tokens[1],mobile=True)[1]['id']))
        return session_response(request,data)
    @app.post(prefix+'/auth/logout')
    def logout(request:Request):
        sid=identity(request)
        with store.transaction() as tx:
            row=tx.get('sessions',sid)
            if row:
                row['user_id']=None;tx.put('sessions',sid,row)
            if request.state.emjo_cookie==mobile_cookie:
                tx.delete('mobile_tokens',service.digest(request.state.emjo_token))
        response=JSONResponse({'ok':True})
        if request.state.emjo_cookie==mobile_cookie:response.delete_cookie(mobile_cookie,path='/')
        return response
    @app.post(prefix+'/generations')
    def generate(request:Request,photos:list[UploadFile]=File(...),request_id:str=Form(...),style:str=Form(...),
                 captions:bool=Form(True),accessories:bool=Form(True),calibration_consent:bool=Form(False)):
        if image_test or settings.mode=='live' and os.getenv('EMJO_REQUIRE_STYLE_PREVIEW')=='true':
            raise RuleError('制作流程已更新，请刷新页面后先生成四种风格',409)
        sid=identity(request)
        if not 1<=len(photos)<=3:raise RuleError('请上传 1–3 张照片')
        content=[p.file.read(settings.upload_bytes+1) for p in photos]
        return session_response(request,service.create_job(sid,request_id,content,style,captions,accessories,calibration_consent))
    @app.get(prefix+'/generations/{jid}')
    def generation(jid:str,request:Request):return service.job(identity(request),jid)
    @app.post(prefix+'/style-previews')
    def style_preview(request:Request,photos:list[UploadFile]=File(...),request_id:str=Form(...),
                      captions:bool=Form(True),accessories:bool=Form(True),calibration_consent:bool=Form(False),
                      scene_id:str|None=Form(None,max_length=24), pet_framing:str|None=Form(None,max_length=12),
                      subject_type:str|None=Form(None,max_length=12),ai_consent:bool=Form(False),
                      ai_provider:str|None=Form(None,max_length=40),consent_version:str|None=Form(None,max_length=64),
                      group_size:int|None=Form(None)):
        sid=identity(request)
        if not 1<=len(photos)<=3:raise RuleError('请上传 1–3 张照片')
        content=[p.file.read(settings.upload_bytes+1) for p in photos]
        return session_response(request,service.create_job(
            sid,request_id,content,None,captions,accessories,calibration_consent,preview=True,
            scene_id=scene_id,pet_framing=pet_framing,subject_type=subject_type,ai_consent=ai_consent,
            ai_provider=ai_provider,consent_version=consent_version,group_size=group_size,
            language_header=request.headers.get('Accept-Language')))
    @app.post(prefix+'/generations/{jid}/style')
    def choose_style(jid:str,body:StyleInput,request:Request):return service.choose_style(identity(request),jid,body.style)
    @app.delete(prefix+'/style-previews/{jid}')
    def cancel_style_preview(jid:str,request:Request):return service.cancel_preview(identity(request),jid)
    @app.get(prefix+'/style-previews/{jid}/{index}')
    def style_image(jid:str,index:int,request:Request,full:bool=False):
        return FileResponse(service.preview_file(identity(request),jid,index,full),media_type='image/jpeg')
    @app.post(prefix+'/generations/{jid}/claim')
    def claim(jid:str,body:ClaimInput,request:Request):return service.claim(identity(request),jid,body.cells)
    @app.post(prefix+'/generations/{jid}/share')
    def share(jid:str,body:ShareInput,request:Request):
        return service.share_link(identity(request),jid,body.cell,body.variant)
    @app.get(prefix+'/files/{jid}/{name}')
    def asset(jid:str,name:str,request:Request,token:str|None=None):
        path=service.authorize_file(identity(request),jid,name,token)
        return FileResponse(path,filename=name if not name.startswith('preview-') else None,
                            headers={'Cache-Control':'private, no-store, no-transform','X-Content-Type-Options':'nosniff'},
                            media_type='application/zip' if name.endswith('.zip') else 'image/png' if name.endswith('.png') else 'image/gif' if name.endswith('.gif') else 'image/webp' if name.endswith('.webp') else 'image/jpeg')
    @app.post(prefix+'/checkout')
    def checkout(body:CheckoutInput,request:Request):return service.checkout(identity(request),body.product,body.generation_id,body.order_id)
    @app.post(prefix+'/generations/{jid}/unlock')
    def unlock(jid:str,request:Request):return service.unlock(identity(request),jid)
    @app.get(prefix+'/orders/{oid}')
    def order(oid:str,request:Request):
        _,user,_=service.current(identity(request))
        with store.transaction() as tx:
            row=tx.get('orders',oid)
            if not user or not row or row['user_id']!=user['id']:raise RuleError('订单不存在',404)
            return service._public_order(tx,row)
    @app.post(prefix+'/generations/{jid}/feedback')
    def feedback(jid:str,body:FeedbackInput,request:Request):
        sid=identity(request)
        with store.transaction() as tx:
            job=service._owned(tx,sid,jid)
            tx.put('feedback',jid,{'id':jid,'category':body.category,'description':body.description,
                                  'prompt_version':job['prompt_version'],'created':service.clock()})
        return {'ok':True}
    @app.delete(prefix+'/generations/{jid}/calibration')
    def withdraw(jid:str,request:Request):
        sid=identity(request)
        with store.transaction() as tx:
            job=service._owned(tx,sid,jid);job.update(consent=False,calibration=False);tx.put('jobs',jid,job)
            case=tx.get('calibration',jid)
            if case:case['expires']=0;tx.put('calibration',jid,case)
        service.maintenance()
        return {'ok':True}
    @app.post(prefix+'/demo/unlock/{jid}')
    def demo_unlock(jid:str,request:Request):
        if settings.mode!='demo':raise RuleError('接口不存在',404)
        sid=identity(request)
        if request.state.emjo_cookie==mobile_cookie:raise RuleError('当前 App 暂未开放付费解锁',403)
        with store.transaction() as tx:
            job=service._owned(tx,sid,jid);service._ready(job);job['unlocked']=True;tx.put('jobs',jid,job)
        return service.job(sid,jid)
    @app.post('/pet-stickers/api/webhooks/paddle')
    @app.post(prefix+'/webhooks/paddle')
    async def webhook(request:Request):
        if settings.mode!='live':raise RuleError('本地模式不接收真实支付',404)
        raw=await request.body()
        if not verify_signature(raw,request.headers.get('paddle-signature',''),os.getenv('PADDLE_WEBHOOK_SECRET','')):
            raise RuleError('Invalid signature',401)
        try:event=json.loads(raw)
        except ValueError:raise RuleError('Invalid event')
        await run_in_threadpool(service.enqueue_payment,event)
        return {'ok':True}
    # Explicit public allowlist. Never mount the repository or private data directory.
    @app.get('/')
    @app.get('/sticker/')
    @app.get('/sticker/checkout')
    def index():return FileResponse(ROOT/'index.html')
    for filename in ('styles.css','app.js','config.js'):
        def make_public_file(name):
            def public_file():return FileResponse(ROOT/name)
            return public_file
        public_file=make_public_file(filename)
        app.add_api_route('/'+filename,public_file,methods=['GET'])
        app.add_api_route('/sticker/'+filename,public_file,methods=['GET'])
    app.mount('/assets',StaticFiles(directory=ROOT/'assets'),name='assets')
    app.mount('/sticker/assets',StaticFiles(directory=ROOT/'assets'),name='product-assets')
    return app

app=create_app()
