from pathlib import Path
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal, DecimalException, Inexact, localcontext
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import time
import uuid
import zipfile
from . import group_prompts, human_prompts
from .catalog import (EXPRESSIONS, MIN_PURCHASE_USD_MINOR, MOBILE_SUBJECT_TYPES, PRODUCTS, SALE_PACKS,
                      PACK_PROMPT_VERSION, STYLE_PREVIEW_PROMPT_VERSION,
                      build_prompt, build_style_prompt, image_test_styles, mobile_style_specs, public_preview_styles)
from .expressive_prompts import EXPRESSIVE_PACK_VERSION, EXPRESSIVE_PREVIEW_VERSION
from .scene_packs import DEFAULT_SCENE, SCENES
from .imaging import messages_png, prepare_pack, prepare_styles, read_upload, save_wechat_gif
from .providers import ProviderError
from .studio_mail import code_email, delivery_email, mail_language
from .animations import ANIMATION_ZIP, AnimationTasks, build_zip

ARCHIVE_ASSET_TYPES = {
    'style-output.png': 'image/png',
    'provider-output.png': 'image/png',
    'mother.png': 'image/png',
    'grid.png': 'image/png',
    'stickers.zip': 'application/zip',
    **{f'style-choice-{i}.jpg': 'image/jpeg' for i in range(1, 5)},
    **{f'style-reference-{i}.jpg': 'image/jpeg' for i in range(1, 5)},
}


class RuleError(Exception):
    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.status=status
        self.code=code

AI_CONSENT_VERSION = 'ai-photos-v1'
STUDIO_CHANNEL = 'mobile_simulation'
MOBILE_GRANT_CHANNELS = (STUDIO_CHANNEL, 'apple_sandbox', 'apple_production')

# The first set is the mobile social pack. The second covers existing H5 works.
STICKER_LABELS = {
    '哈喽': ('Hello', '哈囉'), '笑死了': ('Laughing out loud', '笑死了'), '爱你': ('Love you', '愛你'),
    '抱抱': ('Hugs', '抱抱'), '谢谢你': ('Thank you', '謝謝你'), '震惊': ('Shocked', '震驚'),
    '委屈了': ('Feeling hurt', '委屈了'), '好耶': ('Hooray', '好耶'), '晚安': ('Good night', '晚安'),
    '来啦': ('Here I come', '來啦'), '收到': ('Got it', '收到'), '哼': ('Hmph', '哼'),
    '委屈巴巴': ('Feeling hurt', '委屈巴巴'), '冲鸭': ("Let's go", '衝呀'), '已读': ('Seen', '已讀'),
    '贴贴': ('Cuddle', '貼貼'),
}

class Service:
    def __init__(self, settings, store, providers, clock=time.time):
        self.s,self.store,self.providers,self.clock=settings,store,providers,clock
        from .account_deletion import AccountDeletion
        self.deletion=AccountDeletion(self)
        self.animations=AnimationTasks(settings.data_dir,store,providers,lambda:self.clock())
    def digest(self, value): return hmac.new(self.s.secret.encode(),value.encode(),hashlib.sha256).hexdigest()
    @property
    def studio_mail_mode(self):
        return 'provider' if getattr(self.providers,'mobile_delivery_mode',None)=='provider' else 'simulated'

    def _channel_grants(self,tx,uid,mobile=False):
        if not uid or (mobile and not self.s.studio_commerce):return []
        return sorted((g for g in tx.all('grants') if g['user_id']==uid and not g['revoked'] and
                       self._grant_matches_channel(g, mobile)),key=lambda g:(g['created'],g['id']))

    def _grant_matches_channel(self, grant, mobile):
        channel = grant.get('channel')
        return channel == self.s.mobile_grant_channel if mobile else channel not in MOBILE_GRANT_CHANNELS
    def session(self, token=None, mobile=False):
        if token and re.fullmatch(r'[a-f0-9]{64}',token):
            with self.store.transaction() as tx:
                key=self.digest(token)
                if mobile:
                    entry=tx.get('mobile_tokens',key)
                    old=tx.get('sessions',entry['sid']) if entry else None
                else:
                    old=tx.get('sessions',key)
                if old and bool(old.get('mobile'))==mobile: return token,old
        token=secrets.token_hex(32)
        row={'id':self.digest(token),'user_id':None,'trial_used':False,'created':self.clock()}
        if mobile:row['mobile']=True
        with self.store.transaction() as tx:
            tx.put('sessions',row['id'],row)
            if mobile:tx.put('mobile_tokens',self.digest(token),{'sid':row['id']})
        return token,row
    def current(self,sid):
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if not session: raise RuleError('请刷新页面后重试',401)
            user=tx.get('users',session['user_id']) if session['user_id'] else None
            balance=sum(g['available'] for g in self._channel_grants(tx,session['user_id'],bool(session.get('mobile'))))
            return session,user,balance
    def normalize_email(self,email):
        email=email.strip().casefold()
        if len(email)>254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email): raise RuleError('请输入有效邮箱')
        return email
    def request_code(self,sid,email,language_header=None):
        email=self.normalize_email(email); key=self.digest(email)
        with self.deletion.lock('mail',key):
            return self._send_login_code(sid,email,key,language_header)

    def _send_login_code(self,sid,email,key,language_header):
        demo_code=self.s.mode=='demo' and self.studio_mail_mode!='provider'
        now=self.clock(); code=self.s.demo_code if demo_code else f'{secrets.randbelow(1000000):06d}'
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if not session:raise RuleError('登录会话已失效',401,'authentication_required')
            for kind,value in [('email',key),('device',sid)]:
                rate=tx.get('rates',kind+value) or {'id':kind+value,'time':0,'count':0,'hour':now}
                if now-rate['time']<60: raise RuleError('稍等一分钟，再获取验证码',429)
                if now-rate['hour']>3600: rate.update(count=0,hour=now)
                if rate['count']>=10: raise RuleError('验证码请求较多，请稍后再试',429)
                rate.update(time=now,count=rate['count']+1); tx.put('rates',kind+value,rate)
            if self.s.account_deletion_enabled:
                deletion=tx.get('deletion_codes',key)
                while deletion and deletion['expires']>now and hmac.compare_digest(
                    deletion['hash'],self.digest('delete:'+deletion['sid']+':'+code)):
                    code=f'{secrets.randbelow(1000000):06d}'
            tx.put('codes',key,{'id':key,'email':email,'hash':self.digest(code+key),'expires':now+600,'tries':0,'used':False})
        subject,body=(code_email(mail_language(language_header),'login',code) if session.get('mobile') else
                      ('你的 EMJO 登录验证码',f'<p>你的验证码是 <strong>{code}</strong>，10 分钟内有效。</p>'))
        self.providers.email(email,subject,body,f'otp-{uuid.uuid4().hex}')
        return {'demo_code':code if demo_code else None}
    def verify_code(self,sid,email,code,referral=None,mobile_tokens=None):
        email=self.normalize_email(email); key=self.digest(email); error=None; now=self.clock()
        with self.store.transaction() as tx:
            row=tx.get('codes',key)
            if not row or row['used'] or row['expires']<now or row['tries']>=5:
                error=RuleError('验证码已失效，请重新获取',400,'otp_expired')
            elif not hmac.compare_digest(row['hash'],self.digest(code+key)):
                row['tries']+=1; tx.put('codes',key,row); error=RuleError('验证码不正确',400,'otp_invalid')
            else:
                row['used']=True; tx.put('codes',key,row)
                session=tx.get('sessions',sid)
                if not session:raise RuleError('登录会话已失效',401,'authentication_required')
                if session.get('mobile'):
                    if not mobile_tokens:raise RuleError('请重新验证邮箱',401)
                    current,replacement=mobile_tokens
                    entry=tx.get('mobile_tokens',self.digest(current))
                    if not entry or entry['sid']!=sid:raise RuleError('请重新验证邮箱',401)
                    tx.delete('mobile_tokens',self.digest(current))
                    if session.get('user_id') and session['user_id']!=key:
                        # In-flight requests from the previous account keep their old, signed-out session ID.
                        session['user_id']=None
                        tx.put('sessions',sid,session)
                        sid=self.digest(replacement)
                        session={'id':sid,'mobile':True,'trial_used':False,'created':now}
                    tx.put('mobile_tokens',self.digest(replacement),{'sid':sid})
                user=tx.get('users',key)
                if not user:
                    ref=tx.get('referrals',referral) if referral else None
                    ref_id=ref['user_id'] if ref and ref['user_id']!=key else None
                    user={'id':key,'email':email,'trial_used':False,'paid_once':False,
                          'referrer':ref_id,'referral_code':secrets.token_urlsafe(9),'created':now}
                    tx.put('referrals',user['referral_code'],{'user_id':key})
                account_used_trial=bool(user.get('trial_used') or user.get('paid_once'))
                if not session.get('mobile'):
                    user['trial_used']=user['trial_used'] or session['trial_used']
                session['user_id']=key
                tx.put('users',key,user); tx.put('sessions',sid,session)
                for job in ([] if session.get('mobile') else tx.all('jobs')):
                    if job['session_id']==sid and not job.get('user_id'):
                        job['user_id']=key
                        if account_used_trial and job.get('free') and job['state'] in (
                            'READY','QUEUED','GENERATING','PROCESSING',
                            'PREVIEW_QUEUED','PREVIEW_GENERATING','STYLE_READY'):
                            job['free']=False
                            grants=[g for g in self._channel_grants(tx,key) if g['available']>0]
                            if grants:
                                grant=grants[0];grant['available']-=1
                                if job['state']=='READY':
                                    grant['consumed']+=1
                                    self._record_grant_use(tx,job,grant,'unlock_existing')
                                    job['expires']=max(job.get('expires') or 0,now+self.s.paid_ttl_hours*3600)
                                tx.put('grants',grant['id'],grant);job.update(grant_id=grant['id'],unlocked=True)
                                if job['state']=='READY':self._queue_delivery(tx,job)
                        tx.put('jobs',job['id'],job)
        if error: raise error
        return self.me(sid)
    def me(self,sid):
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if not session:raise RuleError('请刷新页面后重试',401)
            user=tx.get('users',session['user_id']) if session.get('user_id') else None
            grants=self._channel_grants(tx,session['user_id'],bool(session.get('mobile')))
        balance=sum(g['available'] for g in grants)
        total=sum(g['quantity'] for g in grants)
        used=sum(g['consumed'] for g in grants)
        return {'pack_total':total,'pack_used':used,'pack_pending':max(0,total-used-balance),'email':user['email'] if user else None,'pack_balance':balance,
                'referral_code':user['referral_code'] if user else None,
                'trial_available':self._trial_available(session,user),
                'demo':self.s.mode=='demo'}
    def _trial_available(self,session,user):
        paid_flag = self.s.mobile_grant_channel + '_paid_once' if self.s.apple_commerce else 'studio_paid_once'
        account_used=user and (user['trial_used'] or user['paid_once'] or
                               self.s.studio_commerce and session.get('mobile') and user.get(paid_flag))
        anonymous_trial=not session.get('mobile') and session['trial_used']
        return not (anonymous_trial or account_used)
    def _owned(self,tx,sid,jid):
        job=tx.get('jobs',jid); session=tx.get('sessions',sid)
        if not job or not session or not((not job.get('user_id') and job['session_id']==sid) or session['user_id'] and job.get('user_id')==session['user_id']):
            raise RuleError('没有找到这份作品',404)
        if self.s.apple_commerce and job.get('mobile_commerce_channel') != self.s.mobile_grant_channel:
            raise RuleError('没有找到这份作品',404)
        return job
    def _public_job(self,job):
        data={k:job.get(k) for k in ('id','state','style','created','expires','selected','unlocked','free','error','demo','calibration','captions','accessories','workflow','preview_styles')}
        if job.get('subject_type'):data['subject_type']=job['subject_type']
        if job.get('group_size'):data['group_size']=job['group_size']
        if self.s.mode=='test':
            data.update(image_model=job.get('model_id'),image_usage=job.get('image_usage',{}),
                        prompt_version=job['prompt_version'],pet_framing=job.get('pet_framing'),
                        subject_type=job.get('subject_type'))
        if job.get('scene'):
            data.update(scene=job['scene'],cells=job['cells'])
        if self.s.calibration_enabled:
            data['calibration_consent']=bool(job.get('consent'))
        data['debug_retained']=self.s.retain_generated_assets
        if self.s.retain_generated_assets and job['state']=='READY':data['expires']=None
        return data
    def _expired(self,job):
        return bool(job.get('expires') and job['expires']<=self.clock() and
                    not(self.s.retain_generated_assets and job['state']=='READY'))
    def _visible_state(self,job):
        if job.get('ai_consent') and job['state'] in ('CANCELLED','FAILED'):return job['state']
        return 'EXPIRED' if self._expired(job) else job['state']
    def job(self,sid,jid):
        with self.store.transaction() as tx:
            job=self._owned(tx,sid,jid)
            data=self._public_job(job)
            data['state']=self._visible_state(job)
            data.setdefault('cells',EXPRESSIONS)
            data.update(self._job_purchase_details(tx,job,bool(tx.get('sessions',sid).get('mobile'))))
            return data
    def create_job(self,sid,request_id,photos,style,captions=True,accessories=True,consent=False,preview=False,
                   scene_id=None,pet_framing=None,subject_type=None,ai_consent=False,ai_provider=None,
                   consent_version=None,group_size=None,language_header=None):
        image_test=self.s.mode=='test'
        session,user,_=self.current(sid)
        starting_user_id=session.get('user_id')
        mobile=bool(session.get('mobile') or (not image_test and subject_type is not None))
        if (self.s.mode=='live' or mobile) and not user:
            raise RuleError('请先验证邮箱，再开始制作；每个邮箱账户限一次免费体验',401)
        if not re.fullmatch(r'[a-zA-Z0-9-]{16,64}',request_id): raise RuleError('生成请求标识无效')
        if not 1<=len(photos)<=3: raise RuleError('请上传 1–3 张同一主体的照片')
        if any(len(p)>self.s.upload_bytes for p in photos): raise RuleError('每张照片请小于 15MB',413)
        scene_key=scene_id if scene_id is not None else DEFAULT_SCENE
        if mobile:
            if not preview or subject_type not in MOBILE_SUBJECT_TYPES:
                raise RuleError('请选择动物、人物或合照，再开始风格预览')
            if not ai_consent:
                raise RuleError('上传前请确认照片处理说明',400,'ai_consent_required')
            if ai_provider!=self.providers.image_options.provider or consent_version!=AI_CONSENT_VERSION:
                raise RuleError('照片处理说明已更新，请重新确认',409,'ai_consent_changed')
        elif subject_type is not None and (not image_test or subject_type != 'human'):
            raise RuleError('当前制作入口不支持所选主体类型')
        group = subject_type == 'group'
        if group and (not session.get('mobile') or len(photos) != 1 or group_size not in (2, 3, 4)):
            raise RuleError('合照使用一张照片，选择 2–4 位人物或动物',400,'invalid_group')
        if not group and group_size is not None:
            raise RuleError('合照人数只用于合照制作',400,'invalid_group')
        expressive=image_test or mobile
        human=subject_type=='human'
        if image_test and scene_key not in SCENES:
            raise RuleError('请选择工作、社交或学习场景')
        if human and scene_key != 'social':
            raise RuleError('人物目前使用社交套')
        if not image_test and scene_id is not None:
            raise RuleError('当前制作入口不支持场景选择')
        if pet_framing is not None and (not image_test or human or pet_framing != 'head'):
            raise RuleError('请选择有效的宠物构图')
        style_specs=mobile_style_specs(subject_type) if mobile else image_test_styles(human=human)
        preview_styles=([{'id':key,'name':spec['name']} for key,spec in style_specs.items()]
                        if group else public_preview_styles(expressive,human=human))
        style_ids=[entry['id'] for entry in preview_styles]
        if group:
            pack_version,preview_version=group_prompts.PACK_VERSION,group_prompts.PREVIEW_VERSION
        elif human:
            pack_version,preview_version=human_prompts.PACK_VERSION,human_prompts.PREVIEW_VERSION
        elif expressive:
            pack_version,preview_version=EXPRESSIVE_PACK_VERSION,EXPRESSIVE_PREVIEW_VERSION
        else:
            pack_version,preview_version=PACK_PROMPT_VERSION,STYLE_PREVIEW_PROMPT_VERSION
        try:
            if group:
                prompt=group_prompts.build_preview(style_ids,group_size)
            else:
                prompt=(build_style_prompt(style_ids,len(photos),expressive=expressive,pet_framing=pet_framing,
                                           human=human) if preview else
                        build_prompt(style,len(photos),accessories,expressive=image_test,scene_id=scene_key,
                                     pet_framing=pet_framing,human=human))
            normalized=[read_upload(p,self.s.upload_pixels,self.s.max_edge) for p in photos]
        except Exception as exc: raise RuleError(str(exc)) from exc
        fingerprint_hash=hashlib.sha256(b''.join(normalized)+json.dumps([style,captions,accessories,consent,preview]).encode())
        legacy_fingerprint=fingerprint_hash.hexdigest()
        if image_test: fingerprint_hash.update(scene_key.encode())
        if pet_framing: fingerprint_hash.update(b':'+pet_framing.encode())
        if human: fingerprint_hash.update(b':human')
        if mobile:
            fingerprint_hash.update(json.dumps([subject_type,ai_provider,consent_version]).encode())
        if group:
            fingerprint_hash.update(f':group:{group_size}'.encode())
        fingerprint=fingerprint_hash.hexdigest()
        jid=uuid.uuid4().hex; now=self.clock(); folder=self.s.data_dir/'jobs'/jid
        with self.deletion.upload_transaction(sid, starting_user_id if session.get('mobile') else None, jid) as tx:
            session=tx.get('sessions',sid); user=tx.get('users',session['user_id']) if session and session['user_id'] else None
            if (self.s.mode=='live' or mobile) and not user:raise RuleError('请先验证邮箱，再开始制作',401)
            if mobile and user['id']!=starting_user_id:raise RuleError('登录账户已更换，请重新制作',409)
            request_key=self.digest('mobile:'+user['id']+':'+request_id if mobile else sid+request_id)
            existing=tx.get('requests',request_key)
            if existing:
                previous=self._owned(tx,sid,existing['job_id'])
                legacy_retry=(not mobile and scene_id is None and pet_framing is None and not human and not previous.get('scene') and
                              existing['fingerprint']==legacy_fingerprint)
                if existing['fingerprint']!=fingerprint and not legacy_retry:
                    raise RuleError('该请求已用于另一份作品',409,'request_conflict')
                return self._public_job(previous)
            if mobile and not getattr(self.providers,'image_generation_ready',True):
                raise RuleError('App 生图服务尚未配置',503,'image_provider_unconfigured')
            if any((j['session_id']==sid or user and j.get('user_id')==user['id']) and j['state'] in ('QUEUED','GENERATING','PROCESSING','PREVIEW_QUEUED','PREVIEW_GENERATING','STYLE_READY') for j in tx.all('jobs')):
                raise RuleError('上一份正在制作，先等待它完成吧',409,'generation_active')
            free=not image_test and self._trial_available(session,user)
            if mobile and not free and not (self.s.studio_commerce and session.get('mobile')):
                raise RuleError('当前 App 仅开放首次免费制作',402,'mobile_trial_unavailable')
            grant=None
            day=datetime.fromtimestamp(now,ZoneInfo('Asia/Shanghai')).date().isoformat()
            attempt_key=(user['id'] if user else sid)+day
            attempt=tx.get('attempts',attempt_key) or {'count':0}
            if free and attempt['count']>=3:raise RuleError('今天已尝试三次，请明天再来',429)
            if free:
                attempt['count']+=1;tx.put('attempts',attempt_key,attempt)
            if not free and not image_test:
                grants=[g for g in self._channel_grants(tx,session.get('user_id'),mobile) if g['available']>0]
                if not grants: raise RuleError('首次免费体验已用过，可以购买或通过邀请获得新的一套',402,'insufficient_balance')
                grant=grants[0]
                grant['available']-=1;tx.put('grants',grant['id'],grant)
            if free and self.s.mode=='live':
                self._reserve_free_budget(tx,day)
            if free:
                session['trial_used']=True;tx.put('sessions',sid,session)
                if user:user['trial_used']=True;tx.put('users',user['id'],user)
            folder.mkdir(parents=True,exist_ok=True)
            for index,photo in enumerate(normalized): (folder/f'input-{index+1}.jpg').write_bytes(photo)
            image_options=self.providers.image_options
            job={'id':jid,'session_id':sid,'user_id':user['id'] if user else None,'style':style,
                 'captions':captions,'accessories':accessories,'consent':bool(consent and self.s.calibration_enabled),
                 'consent_version':'calibration-v1-100-30d' if consent and self.s.calibration_enabled else None,
                 'created':now,'state':'PREVIEW_QUEUED' if preview else 'QUEUED','photo_count':len(normalized),
                 'prompt':prompt,'prompt_version':preview_version if preview else pack_version,
                 'model_id':image_options.model_id,'image_size':image_options.size,
                 'image_options':asdict(image_options),
                 'grant_id':grant['id'] if grant else None,'free':free,'selected':[],
                 'unlocked':not free,'expires':now+86400 if preview else None,'demo':image_options.provider=='demo','calibration':False,'error':None}
            if mobile:
                job.update(subject_type=subject_type,ai_consent={'version':consent_version,'provider':ai_provider,
                           'purpose':'personalized_styles_and_stickers','accepted_at':now})
                if session.get('mobile'): job['studio_mail_language']=mail_language(language_header)
                if self.s.apple_commerce: job['mobile_commerce_channel']=self.s.mobile_grant_channel
            if group:
                job['group_size']=group_size
            if expressive:
                scene=SCENES[scene_key]
                job.update(scene={'id':scene_key,'name':scene.name},cells=scene.cells(),pet_framing=pet_framing)
                if human:
                    job['subject_type']=subject_type
                if not preview:
                    job['outline_px']=style_specs[style]['outline']
            if preview:
                job.update(workflow='personalized_styles_v1',style=None,
                           final_prompt_version=pack_version,
                           preview_styles=[{'id':s['id'],'name':s['name'],'index':i}
                                           for i,s in enumerate(preview_styles,1)],
                           final_prompts={s:(group_prompts.build_pack(s,group_size,accessories) if group else
                                             build_prompt(s,len(photos),accessories,style_reference=True,
                                                          expressive=expressive,scene_id=scene_key,
                                                          pet_framing=pet_framing,human=human)) for s in style_ids})
                if expressive:
                    job['style_outlines']={s:style_specs[s]['outline'] for s in style_ids}
                    job.update(preview_prompt=prompt,preview_prompt_version=preview_version)
            tx.put('jobs',jid,job);tx.put('requests',request_key,{'fingerprint':fingerprint,'job_id':jid})
        return self._public_job(job)

    def _reserve_free_budget(self, tx, day):
        try:
            terms = self.s.free_budget_terms()
            if terms is None:
                return
            limit, cost = terms
            record = tx.get('budgets',day) or {'id':day,'used':'0'}
            used = Decimal(record['used'])
            if cost is None or not used.is_finite() or used < 0:
                raise ValueError('Free budget unavailable')
            with localcontext() as currency:
                currency.traps[Inexact] = True
                total = used + cost
        except (ValueError, DecimalException):
            raise RuleError('免费制作暂未开放，欢迎稍后回来',503,'free_trial_unavailable') from None
        if total > limit:
            raise RuleError('今天的小画室暂时满员，已有作品仍可领取',429,'free_daily_budget')
        record['used'] = str(total)
        tx.put('budgets',day,record)

    def generation_request(self,sid,request_id):
        if not re.fullmatch(r'[a-zA-Z0-9-]{16,64}',request_id):raise RuleError('生成请求标识无效')
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if not session or not session.get('user_id'):raise RuleError('请先验证邮箱',401)
            key=self.digest('mobile:'+session['user_id']+':'+request_id)
            row=tx.get('requests',key)
            if not row:raise RuleError('没有找到这份作品',404)
            job=self._owned(tx,sid,row['job_id'])
            data=self._public_job(job)
            data['state']=self._visible_state(job)
            return data

    def choose_style(self,sid,jid,style):
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if self.s.mode=='live' and not (session and session.get('user_id')):
                raise RuleError('请先验证邮箱，再继续制作',401)
            job=self._owned(tx,sid,jid)
            if job.get('workflow')!='personalized_styles_v1':raise RuleError('该作品没有个性化风格预览',409)
            if job.get('style'):
                if job['style']!=style:raise RuleError('本次制作的风格已锁定',409)
                if job['state'] in ('QUEUED','GENERATING','PROCESSING','READY'):return self._public_job(job)
            if job['state']!='STYLE_READY':raise RuleError('请先完成风格预览',409)
            if job['expires']<=self.clock():raise RuleError('风格预览已过期，请重新上传',410)
            if style not in job['final_prompts']:raise RuleError('请选择本次生成的风格')
            mobile=bool(session.get('mobile'))
            if job.get('ai_consent') and not getattr(self.providers,'image_generation_ready',True):
                raise RuleError('App 生图服务尚未配置',503,'image_provider_unconfigured')
            if not job.get('free') and self.s.mode!='test':
                if mobile and not self.s.studio_commerce:raise RuleError('当前 App 仅开放首次免费制作',402,'mobile_trial_unavailable')
                if job.get('grant_id'):
                    grant=tx.get('grants',job['grant_id'])
                    if not grant or grant['revoked'] or not self._grant_matches_channel(grant, mobile):
                        raise RuleError('请从原制作渠道继续',403)
            if self.s.mode!='test' and not job.get('free') and not job.get('grant_id'):
                grants=[g for g in self._channel_grants(tx,session.get('user_id'),mobile) if g['available']>0]
                if not grants:raise RuleError('这份作品已关联到邮箱，但该邮箱的免费体验已用过。请先购买制作套数再继续生成。',402)
                grant=grants[0];grant['available']-=1;tx.put('grants',grant['id'],grant)
                job.update(grant_id=grant['id'],unlocked=True)
            index=next(s['index'] for s in job['preview_styles'] if s['id']==style)
            job.update(style=style,style_index=index,prompt=job['final_prompts'][style],state='QUEUED',expires=None)
            if job.get('style_outlines'):
                job['outline_px']=job['style_outlines'][style]
            # Existing previews keep the exact prompt/version saved when they were created.
            job['prompt_version']=job.get('final_prompt_version',job['prompt_version'])
            tx.put('jobs',jid,job)
            return self._public_job(job)

    def _release_reservation(self,tx,job):
        if job.get('reservation_released'):return
        if job.get('grant_id'):
            grant=tx.get('grants',job['grant_id'])
            if grant and not grant['revoked']:grant['available']+=1;tx.put('grants',grant['id'],grant)
        elif job.get('free'):
            session=tx.get('sessions',job['session_id']);session['trial_used']=False;tx.put('sessions',session['id'],session)
            if job.get('user_id'):
                user=tx.get('users',job['user_id']);user['trial_used']=False;tx.put('users',user['id'],user)
        job['reservation_released']=True

    def cancel_preview(self,sid,jid):
        with self.store.transaction() as tx:
            job=self._owned(tx,sid,jid)
            if job.get('workflow')!='personalized_styles_v1':raise RuleError('不是风格预览任务',409)
            if job['state']=='CANCELLED':return {'ok':True}
            if job['state']!='STYLE_READY':raise RuleError('制作中不能更换照片，请等待当前步骤完成',409)
            self._release_reservation(tx,job)
            job.update(state='CANCELLED',expires=self.clock());tx.put('jobs',jid,job)
        folder=self.s.data_dir/'jobs'/jid
        if self.s.retain_generated_assets:
            for path in folder.glob('input-*.jpg'):path.unlink(missing_ok=True)
        else:shutil.rmtree(folder,ignore_errors=True)
        return {'ok':True}

    def preview_file(self,sid,jid,index,full=False):
        if index not in range(1,5):raise RuleError('风格不存在',404)
        with self.store.transaction() as tx:
            job=self._owned(tx,sid,jid)
            if job.get('workflow')!='personalized_styles_v1' or job['state'] not in ('STYLE_READY','QUEUED','GENERATING','PROCESSING','READY'):
                raise RuleError('风格预览尚未准备好',409)
            if self._expired(job):raise RuleError('风格预览已过期',410)
        folder=self.s.data_dir/'jobs'/jid
        reference=folder/f'style-reference-{index}.jpg'
        path=reference if full and reference.is_file() else folder/f'style-choice-{index}.jpg'
        if not path.is_file():raise RuleError('风格预览已清理',410)
        return path

    def image_test_archive(self, sid):
        with self.store.transaction() as tx:
            jobs=sorted((job for job in tx.all('jobs') if job['session_id']==sid),
                        key=lambda job:job['created'],reverse=True)
        archive=[]
        for job in jobs:
            folder=self.s.data_dir/'jobs'/job['id']
            files=[name for name in ARCHIVE_ASSET_TYPES if (folder/name).is_file()]
            if self.animations.complete(job['id']):
                files.append(ANIMATION_ZIP)
            if files:
                archive.append({
                    'id':job['id'],'created':job['created'],'state':job['state'],
                    'scene':job.get('scene'),'style':job.get('style'),
                    'styles':job.get('preview_styles') or [],'files':files,
                })
        return archive

    def image_test_archive_file(self,sid,jid,name):
        if name==ANIMATION_ZIP:
            return self.animation_file(sid,jid,name), 'application/zip'
        if name not in ARCHIVE_ASSET_TYPES:
            raise RuleError('档案文件不存在',404)
        with self.store.transaction() as tx:
            self._owned(tx,sid,jid)
        path=self.s.data_dir/'jobs'/jid/name
        if not path.is_file():
            raise RuleError('档案文件不存在',404)
        return path,ARCHIVE_ASSET_TYPES[name]

    def animation_job(self,sid,jid):
        with self.store.transaction() as tx:
            job=self._owned(tx,sid,jid)
            self._deliverable(job)
            if not job['unlocked']:
                raise RuleError('请先解锁整套静态贴纸',403)
        return job

    def queue_animations(self,sid,jid,retry):
        job=self.animation_job(sid,jid)
        folder=self.animations.directory(jid).parent
        if not all((folder/f'sticker-{index}.png').is_file() for index in range(1,10)):
            raise RuleError('九张静态贴纸还未全部准备好',409)
        return self.animations.queue(job,retry)

    def animation_file(self,sid,jid,name):
        job=self.animation_job(sid,jid)
        folder=self.animations.directory(jid)
        if name==ANIMATION_ZIP and self.animations.complete(jid):
            path=folder/name
            return path if path.is_file() else build_zip(folder)
        if re.fullmatch(r'sticker-0[1-9]\.gif',name) and (folder/name).is_file():
            return folder/name
        hd=re.fullmatch(r'sticker-0([1-9])-hd\.gif',name)
        if hd:
            path=self.animations.hd_file(job,int(hd[1]))
            if path:
                return path
        raise RuleError('动画文件尚未准备好',404)

    def claim(self,sid,jid,cells):
        if len(cells)!=2 or len(set(cells))!=2 or any(type(i)!=int or not 1<=i<=9 for i in cells):
            raise RuleError('请选择不同的两张贴纸')
        with self.store.transaction() as tx:
            job=self._owned(tx,sid,jid)
            self._ready(job)
            if not job.get('free'):raise RuleError('免费两张仅适用于首次体验作品',403)
            if job['selected'] and sorted(job['selected'])!=sorted(cells): raise RuleError('两张已经锁定，可以继续下载它们',409)
            job['selected']=sorted(cells);tx.put('jobs',jid,job)
            return self._public_job(job)
    def _ready(self,job):
        if job['state']!='READY': raise RuleError('作品还没有准备好',409)
        if self._expired(job): raise RuleError('作品已过期，请使用之前保存的副本',410)
    def _deliverable(self,job):
        self._ready(job)
        if not (self.s.data_dir/'jobs'/job['id']/'stickers.zip').is_file():
            raise RuleError('作品文件暂时不可交付，请联系站点管理员',409)
    def _unlock_with_grant(self,tx,job,grant):
        # All callers hold the store mutex. An already-unlocked work never spends twice.
        self._deliverable(job)
        if job['unlocked']:return False
        if grant['user_id']!=job.get('user_id') or grant['revoked'] or grant['available']<1:
            raise RuleError('没有可用的制作套数，请先购买',402)
        grant.update(available=grant['available']-1,consumed=grant['consumed']+1)
        tx.put('grants',grant['id'],grant)
        self._record_grant_use(tx,job,grant,'unlock_existing')
        job.update(unlocked=True,grant_id=grant['id'],unlock_order_id=None,
                   unlocked_at=self.clock(),expires=self.clock()+self.s.paid_ttl_hours*3600)
        tx.put('jobs',job['id'],job)
        self._queue_delivery(tx,job,requeue=True)
        return True
    def unlock(self,sid,jid):
        if self.s.studio_commerce:self.check_studio_pack(sid,jid)
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if not session or not session.get('user_id'):raise RuleError('请先验证邮箱',401)
            job=self._owned(tx,sid,jid);self._deliverable(job)
            if not job['unlocked']:
                mobile=bool(session.get('mobile'))
                if mobile and not self.s.studio_commerce:raise RuleError('当前 App 暂未开放余额解锁',403)
                grants=[g for g in self._channel_grants(tx,session['user_id'],mobile) if g['available']>0]
                if not grants:raise RuleError('没有可用的制作套数，请先购买',402,'insufficient_balance')
                self._unlock_with_grant(tx,job,grants[0])
            data=self._public_job(job);data.setdefault('cells',EXPRESSIONS)
            data.update(self._job_purchase_details(tx,job,bool(session.get('mobile'))))
            return data

    def check_studio_pack(self,sid,jid):
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if not session or not session.get('mobile'):return
            if not session.get('user_id'):raise RuleError('请先验证邮箱',401)
            job=self._owned(tx,sid,jid)
            self._deliverable(job)
            if job.get('unlocked'):return
        # Complete older works' Messages exports before committing a pack of credit.
        for cell in range(1,10):self._messages_asset(jid,cell)

    def _messages_access(self,sid,jid):
        if self.s.mode=='test':raise RuleError('接口不存在',404)
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if not session or not session.get('user_id'):raise RuleError('请先验证邮箱',401)
            job=self._owned(tx,sid,jid)
            self._ready(job)
            cells=sorted(job.get('selected',[])) if job.get('free') else []
            if job.get('unlocked'):cells=list(range(1,10))
            return job,cells

    def _messages_asset(self,jid,cell):
        try:
            return messages_png(self.s.data_dir/'jobs'/jid,cell)
        except FileNotFoundError as exc:
            raise RuleError('作品文件已清理',410) from exc
        except (OSError,ValueError) as exc:
            raise RuleError('这张贴纸暂时无法导出',409,'asset_unavailable') from exc

    def messages_stickers(self,sid,jid):
        job,cells=self._messages_access(sid,jid)
        items=[]
        labels={entry['cell_index']:entry['label'] for entry in job.get('cells',EXPRESSIONS)}
        for cell in cells:
            path=self._messages_asset(jid,cell)
            label=labels.get(cell,'')
            english,traditional=STICKER_LABELS.get(label,(f'Sticker {cell}',f'貼圖 {cell}'))
            items.append({'cell':cell,'variant':'imessage408','width':408,'height':408,'bytes':path.stat().st_size,
                          'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                          'path':f'{self.s.api_prefix}/files/{jid}/sticker-{cell}-408.png',
                          'descriptions':{'en':english,'zh-Hans':label or f'贴纸 {cell}','zh-Hant':traditional}})
        # Derivation is outside the SQL mutex. A refund may have occurred during export.
        _,permitted=self._messages_access(sid,jid)
        if cells!=permitted:raise RuleError('作品权限已更新，请刷新',409)
        return {'work_id':jid,'asset_version':hashlib.sha256(''.join(i['sha256'] for i in items).encode()).hexdigest(),
                'entitlement_revision':self.digest(jid+':'+','.join(str(cell) for cell in cells)),'items':items}

    def authorize_file(self,sid,jid,name,token=None):
        messages=re.fullmatch(r'sticker-([1-9])-408\.png',name)
        if messages:
            cell=int(messages[1])
            _,cells=self._messages_access(sid,jid)
            if cell not in cells:raise RuleError('这张还未解锁',403)
            path=self._messages_asset(jid,cell)
            _,cells=self._messages_access(sid,jid)
            if cell not in cells:raise RuleError('这张还未解锁',403)
            return path
        archive=name.endswith('.zip') and name!='stickers.zip'
        asset_name=name[:-4] if archive else name
        match=re.fullmatch(r'(preview-[1-9]\.jpg|sticker-[1-9](?:-256\.png|-240\.(?:png|gif)|\.png|\.webp)|grid\.png|stickers\.zip)',asset_name)
        if archive and not asset_name.startswith('sticker-'):raise RuleError('文件不存在',404)
        if not match: raise RuleError('文件不存在',404)
        with self.store.transaction() as tx:
            job=tx.get('jobs',jid)
            if not job: raise RuleError('文件不存在',404)
            signed=False
            if token:
                try:
                    stamp,signature=token.split('.')
                    signed=int(stamp)>=self.clock() and hmac.compare_digest(signature,self.digest(jid+name+stamp))
                except (ValueError,TypeError): pass
            if not signed:self._owned(tx,sid,jid)
            self._ready(job)
            if asset_name.startswith('preview-') and not signed: pass
            elif not job['unlocked']:
                cell=int(asset_name[8]) if asset_name.startswith('sticker-') else None
                if cell not in job['selected']: raise RuleError('这张还未解锁',403)
            folder=self.s.data_dir/'jobs'/jid
            path=folder/asset_name
            needs_export=not path.is_file()
            if asset_name.endswith('-240.gif') and path.is_file():
                from PIL import Image
                with Image.open(path) as image:needs_export=image.info.get('background')!=255
            if needs_export and re.fullmatch(r'sticker-[1-9]-240\.(png|gif)',asset_name):
                from PIL import Image
                original=folder/f'{asset_name[:9]}.png'
                if original.is_file():
                    with Image.open(original) as image:
                        scaled=image.convert('RGBA').resize((240,240),Image.Resampling.LANCZOS)
                    temporary=folder/f'.export-{uuid.uuid4().hex}'
                    try:
                        if asset_name.endswith('.gif'):save_wechat_gif(scaled,temporary)
                        else:scaled.save(temporary,format='PNG')
                        os.replace(temporary,path)
                    finally:
                        temporary.unlink(missing_ok=True)
            if not path.is_file(): raise RuleError('文件已清理',410)
            if archive:
                target=folder/name
                if not target.is_file() or target.stat().st_mtime_ns<path.stat().st_mtime_ns:
                    temporary=folder/f'.export-{uuid.uuid4().hex}'
                    try:
                        with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED) as output:output.write(path,asset_name)
                        os.replace(temporary,target)
                    finally:temporary.unlink(missing_ok=True)
                path=target
            return path
    def share_link(self,sid,jid,cell,variant):
        if type(cell)!=int or cell not in range(1,10):raise RuleError('贴纸不存在',404)
        suffix={'png512':'.png','png256':'-256.png','png240':'-240.png','gif240':'-240.gif','webp512':'.webp'}.get(variant)
        if not suffix:raise RuleError('分享格式无效')
        name=f'sticker-{cell}{suffix}'
        path=self.authorize_file(sid,jid,name)
        with self.store.transaction() as tx:
            job=self._owned(tx,sid,jid);expires=self.clock()+86400
            if not self.s.retain_generated_assets:expires=min(job['expires'],expires)
        token=self.file_token(jid,name,expires)
        base=(self.s.asset_url or self.s.public_url).rstrip('/')+'/api/files/'+jid+'/'
        archive_name=name+'.zip'
        from PIL import Image
        with Image.open(path) as image:
            alpha=image.convert('RGBA').getchannel('A')
            transparent=alpha.getextrema()[0]<255
            width,height=image.size
        return {'url':base+name+'?token='+token,
                'archive_url':base+archive_name+'?token='+self.file_token(jid,archive_name,expires),
                'expires':expires,'name':name,'local_only':self.s.mode!='live',
                'width':width,'height':height,'has_transparency':transparent,
                'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}

    def file_token(self,jid,name,expires):
        stamp=str(int(expires));return stamp+'.'+self.digest(jid+name+stamp)
    def _grant(self,tx,gid,uid,quantity,source):
        if tx.get('grants',gid):return
        tx.put('grants',gid,{'id':gid,'user_id':uid,'available':quantity,'quantity':quantity,'consumed':0,
                            'revoked':False,'source':source,'created':self.clock()})
    def _record_grant_use(self,tx,job,grant,purpose):
        key=grant['id']+':'+job['id']
        if not tx.get('grant_uses',key):
            tx.put('grant_uses',key,{'id':key,'grant_id':grant['id'],'job_id':job['id'],
                                   'user_id':grant['user_id'],'source':grant['source'],
                                   'purpose':purpose,'created':self.clock()})
    def payment_ready(self,product):
        return product in SALE_PACKS and self.s.mode=='live' and all(os.getenv(key) for key in (
            'PADDLE_PRICE_'+product+'_ID','PADDLE_PRODUCT_ID','PADDLE_WEBHOOK_SECRET','PADDLE_API_KEY'))

    def _verify_paddle_sale_price(self, product, price_id):
        """Check the configured base price before publishing a new checkout."""
        price = self.providers.paddle('GET', '/prices/' + price_id)
        unit = price.get('unit_price')
        if (price.get('id') != price_id or price.get('status') != 'active' or
                price.get('product_id') != os.getenv('PADDLE_PRODUCT_ID') or
                price.get('billing_cycle') is not None or price.get('trial_period') is not None or
                price.get('unit_price_overrides') != [] or not isinstance(unit, dict) or unit.get('currency_code') != 'USD' or
                str(unit.get('amount')) != str(SALE_PACKS[product]['usd_minor'])):
            raise RuleError('套餐价格暂未核对，请稍后再试', 503, 'paddle_price_mismatch')

    def _first_unlock_used(self,tx,user_id):
        # Pack purchases do not consume the separate first-trial unlock offer.
        # A completed unlock remains used after refund, as with the existing trial policy.
        return any(o['user_id']==user_id and o['product']=='FIRST_PACK_UNLOCK' and
                   o['state'] in ('PAID','REFUNDED') for o in tx.all('orders'))
    def _job_purchase_details(self,tx,job,mobile=False):
        uid=job.get('user_id')
        if mobile and self.s.studio_commerce:
            grants=self._channel_grants(tx,uid,True)
            available=sum(g['available'] for g in grants)
            source=next((g['source'] for g in grants if g['id']==job.get('grant_id')),None)
            used={u['source'] for u in tx.all('grant_uses') if u['user_id']==uid and u['job_id']==job['id']
                  and u['grant_id'].startswith(('studio-', 'apple-'))}
            related=[o['id'] for o in tx.all('studio_orders') if o['user_id']==uid and
                     (o['generation_id']==job['id'] or o['id']==source or o['id'] in used)]
            eligible=job['state']=='READY' and not job['unlocked'] and not self._expired(job)
            return {'unlock_options':{'first_offer_available':False,'can_use_balance':eligible and available>0,
                                      'can_purchase_pack':eligible},
                    'related_order_ids':related,'grant_source_order_id':source,'unlock_order_id':source}
        orders=[o for o in tx.all('orders') if uid and o['user_id']==uid]
        grant=tx.get('grants',job['grant_id']) if job.get('grant_id') else None
        source=next((o['id'] for o in orders if grant and o['id']==grant.get('source')),None)
        past_sources={u['source'] for u in tx.all('grant_uses') if u.get('user_id')==uid and u['job_id']==job['id']}
        related=[o['id'] for o in orders if o.get('job_id')==job['id'] or o['id']==source or o['id'] in past_sources]
        balance=sum(g['available'] for g in self._channel_grants(tx,uid,mobile))
        deliverable=job['state']=='READY' and not self._expired(job) and (self.s.data_dir/'jobs'/job['id']/'stickers.zip').is_file()
        eligible=bool(uid and deliverable and not job['unlocked'])
        reason=('这一套已经解锁' if job['unlocked'] else '作品还没有准备好' if job['state']!='READY' else
                '作品文件暂时不可交付' if not deliverable else '请先验证邮箱' if not uid else
                '可使用 1 套余额解锁当前九张' if balance else '可购买套餐解锁当前九张')
        return {'unlock_options':{'first_offer_available':False,'can_use_balance':eligible and balance>0,
                                  'can_purchase_pack':eligible,'reason':reason},
                'related_order_ids':related,'grant_source_order_id':source,
                'unlock_order_id':job.get('unlock_order_id') or source}
    def _public_order(self,tx,order):
        grant=tx.get('grants','order-'+order['id'])
        used_jobs={u['job_id'] for u in tx.all('grant_uses') if u.get('user_id')==order['user_id'] and
                   u['grant_id']=='order-'+order['id']}
        jobs=[j for j in tx.all('jobs') if j.get('user_id')==order['user_id'] and
              (j['id']==order.get('job_id') or j.get('grant_id')=='order-'+order['id'] or j['id'] in used_jobs)]
        generation_ids=[j['id'] for j in jobs]
        deliveries=[]
        for job in jobs:
            mail=tx.get('mail','delivery-'+job['id'])
            deliveries.append({'generation_id':job['id'],'state':mail.get('state') if mail else None,
                               'attempts':mail.get('attempts',0) if mail else 0})
        states=[d['state'] for d in deliveries]
        delivery_state=('FAILED' if 'FAILED' in states else 'SENT' if states and all(s=='SENT' for s in states) else
                        'SENDING' if 'SENDING' in states else 'PENDING' if 'PENDING' in states else None)
        issues=sorted({r['reason'] for r in tx.all('review') if r.get('order_id')==order['id']})
        entitlement=({'quantity':grant['quantity'],'used':grant['consumed'],'remaining':grant['available'],
                      'pending':max(0,grant['quantity']-grant['consumed']-grant['available']) if not grant['revoked'] else 0,
                      'revoked':grant['revoked']} if grant else None)
        payment_state=self.order_payment_state(tx,order)
        can_resume=(order['state']=='PENDING' and not payment_state and order.get('checkout_mode')=='paddlejs' and
                    self.payment_ready(order['product']) and order.get('price_id')==os.getenv('PADDLE_PRICE_'+order['product']+'_ID'))
        return {'id':order['id'],'product':order['product'],'state':order['state'],
                'payment_state':payment_state,'can_resume_checkout':can_resume,'generation_id':order.get('job_id'),
                'generation_ids':generation_ids,'created':order['created'],
                'delivery_state':delivery_state,'delivery_attempts':max([d['attempts'] for d in deliveries],default=0),
                'deliveries':deliveries,'payment_review_required':bool(issues),'payment_issues':issues,
                'entitlement':entitlement,'fulfillment':order.get('fulfillment',
                    'WORK_UNLOCKED' if order['product']=='FIRST_PACK_UNLOCK' and order['state']=='PAID' else 'CREDITS_ONLY'),
                'packs_used_for_work':order.get('packs_used_for_work',0),
                'amount':order.get('amount'),'currency':order.get('currency')}
    def checkout(self,sid,product,jid=None,order_id=None):
        if self.s.mode=='test':raise RuleError('本地生图测试不收款，生成后可直接下载',403)
        if product not in PRODUCTS:raise RuleError('商品不存在',404)
        session,user,_=self.current(sid)
        if not user:raise RuleError('请先验证邮箱',401)
        if session.get('mobile'):raise RuleError('当前 App 并未开放购买',403)
        if self.s.mode=='demo': raise RuleError('当前是示例体验，不会收款；真实支付待配置',503)
        if product not in SALE_PACKS:
            raise RuleError('旧套餐已下架，请选择当前套餐', 409, 'retired_product')
        price=os.getenv('PADDLE_PRICE_'+product+'_ID','')
        if not self.payment_ready(product):raise RuleError('支付通知配置尚未完成，暂不能付款',503)
        self._verify_paddle_sale_price(product,price)
        now=self.clock(); oid=uuid.uuid4().hex
        with self.store.transaction() as tx:
            current_session=tx.get('sessions',sid)
            user=tx.get('users',current_session['user_id']) if current_session and current_session.get('user_id') else None
            if not user:raise RuleError('请先验证邮箱',401)
            if jid is not None:
                job=self._owned(tx,sid,jid);self._deliverable(job)
                # Keep the exact selected asset alive while its payment is being completed.
                job['expires']=max(job.get('expires') or 0,now+3600);tx.put('jobs',jid,job)
            related=[o for o in tx.all('orders') if o['user_id']==user['id'] and o['state']=='PENDING' and
                     o.get('job_id')==jid and (jid is not None or o['product']==product)]
            if any(self.order_payment_state(tx,o) for o in related):
                raise RuleError('这笔订单正在核验付款，请勿重复付款；请刷新订单状态',409)
            existing=[o for o in related if o['product']==product and o.get('checkout_mode')=='paddlejs']
            same=next((o for o in existing if o['id']==order_id),None) if order_id else next(
                (o for o in existing if o.get('price_id')==price),None)
            if order_id and not same:raise RuleError('这笔订单已完成，请刷新订单记录后重试',409)
            if same:
                oid=same['id']
                if same.get('price_id')!=price:
                    raise RuleError('这个套餐的价格已更新，请按当前套餐重新下单',409,'order_price_changed')
            else:
                order={'id':oid,'user_id':user['id'],'job_id':jid,'product':product,'price_id':price,
                       'state':'PENDING','transaction_id':None,'created':now,'checkout_mode':'paddlejs',
                       'purchase_min_usd_minor':MIN_PURCHASE_USD_MINOR}
                tx.put('orders',oid,order)
        # Paddle.js creates the transaction. Only signed, API-verified completion grants delivery.
        return {'order_id':oid,'items':[{'priceId':price,'quantity':1}],
                'customData':{'emjo_order_id':oid},'customer':{'email':user['email']}}

    def account_history(self,sid,cursor=None):
        with self.store.transaction() as tx:
            session=tx.get('sessions',sid)
            if not session or not session.get('user_id'):raise RuleError('请先验证邮箱',401)
            owner=session['user_id']
            jobs=sorted([j for j in tx.all('jobs') if j.get('user_id')==owner and
                         (not self.s.apple_commerce or j.get('mobile_commerce_channel')==self.s.mobile_grant_channel)],
                        key=lambda j:(j['created'],j['id']),reverse=True)
            if session.get('mobile') and cursor:
                last=tx.get('jobs',cursor)
                if not last or last.get('user_id')!=owner:raise RuleError('历史记录位置无效',404)
                jobs=[j for j in jobs if (j['created'],j['id'])<(last['created'],last['id'])]
            orders=sorted([o for o in tx.all('orders') if o['user_id']==owner],
                          key=lambda o:o['created'],reverse=True)
            history_jobs=[]
            for job in jobs[:30]:
                mail=tx.get('mail','delivery-'+job['id'])
                history_jobs.append({'id':job['id'],'state':self._visible_state(job),
                    'created':job['created'],'style':job.get('style'),'selected':job.get('selected',[]),
                    **({'subject_type':job['subject_type']} if session.get('mobile') and job.get('subject_type') else {}),
                    'unlocked':bool(job.get('unlocked')),'free':bool(job.get('free')),
                    'demo':bool(job.get('demo')),'delivery_state':mail.get('state') if mail else None,
                    **self._job_purchase_details(tx,job,bool(session.get('mobile')))})
            history_orders=[self._public_order(tx,o) for o in orders[:30]]
        result={'jobs':history_jobs,'orders':history_orders}
        if session.get('mobile'):result['next_cursor']=jobs[29]['id'] if len(jobs)>30 else None
        return result
    def order_payment_state(self,tx,order):
        if order['state']!='PENDING':return None
        notifications=[n for n in tx.all('payment_notifications') if n.get('order_id')==order['id']]
        if any(n['state']=='REVIEW' for n in notifications):return 'REVIEW'
        if any(n['state'] in ('PENDING','PROCESSING','FAILED') for n in notifications):return 'CONFIRMING'
        return None
    def enqueue_payment(self,event):
        if not isinstance(event,dict):raise RuleError('Invalid event')
        eid=event.get('event_id');kind=event.get('event_type');data=event.get('data',{})
        if not isinstance(eid,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',eid) or not isinstance(data,dict):
            raise RuleError('Invalid event')
        if kind=='transaction.completed':transaction_id=data.get('id');refund_type=None
        elif kind=='adjustment.updated' and data.get('action')=='refund' and data.get('status')=='approved':
            transaction_id=data.get('transaction_id');refund_type=data.get('type')
            if refund_type not in ('full','partial'):raise RuleError('Invalid refund')
        else:return
        if not isinstance(transaction_id,str) or not re.fullmatch(r'txn_[a-zA-Z0-9_]{1,80}',transaction_id):
            raise RuleError('Invalid transaction')
        now=self.clock()
        # Store only identifiers needed for recovery, never customer/payment payloads.
        with self.store.transaction() as tx:
            if tx.get('payment_notifications',eid) or tx.get('events',eid):return
            tx.put('payment_notifications',eid,{'id':eid,'kind':kind,'transaction_id':transaction_id,
                'refund_type':refund_type,'state':'PENDING','attempts':0,'created':now,'next':now})
    def payment_once(self):
        now=self.clock();notification=None
        with self.store.transaction() as tx:
            candidates=sorted([n for n in tx.all('payment_notifications') if
                (n['state'] in ('PENDING','FAILED') and n['next']<=now) or
                (n['state']=='PROCESSING' and n.get('lease_until',0)<=now)],key=lambda n:n['created'])
            if candidates:
                notification=candidates[0]
                notification.update(state='PROCESSING',attempts=notification['attempts']+1,lease_until=now+120)
                tx.put('payment_notifications',notification['id'],notification)
        if not notification:return False
        state='DONE';reason=None
        try:
            if notification['kind']=='transaction.completed':
                actual=self.providers.paddle('GET','/transactions/'+notification['transaction_id'])
                if actual.get('id')!=notification['transaction_id']:raise RuleError('交易不匹配',409)
                notification['order_id']=(actual.get('custom_data') or {}).get('emjo_order_id')
                self.complete_payment(notification['id'],actual)
            elif notification['refund_type']=='full':
                self.refund(notification['id'],notification['transaction_id'])
            else:
                with self.store.transaction() as tx:
                    tx.put('review',notification['id'],{'id':notification['id'],
                        'transaction_id':notification['transaction_id'],'reason':'partial_refund'})
        except RuleError as exc:
            state,reason='REVIEW','invalid_amount' if str(exc)=='交易金额无效' else 'transaction_mismatch'
        except Exception:
            state,reason='FAILED','provider_unavailable'
        with self.store.transaction() as tx:
            notification.update(state=state,next=self.clock()+min(3600,30*2**min(notification['attempts']-1,7)))
            if reason:notification['failure_code']=reason
            if state=='REVIEW':tx.put('review',notification['id'],{'id':notification['id'],
                'transaction_id':notification['transaction_id'],'reason':reason})
            tx.put('payment_notifications',notification['id'],notification)
        return True
    def complete_payment(self,event_id,data):
        """Call only with a signed webhook and freshly fetched Paddle transaction."""
        oid=(data.get('custom_data') or {}).get('emjo_order_id')
        if not oid:return
        with self.store.transaction() as tx:
            if tx.get('events',event_id):return
            order=tx.get('orders',oid)
            if not order:return
            if order['state'] in ('PAID','REFUNDED','REFUND_REQUIRED'):
                if order.get('transaction_id') and order['transaction_id']!=data.get('id'):
                    tx.put('review',event_id,{'id':event_id,'order_id':oid,'transaction_id':data.get('id'),
                                            'reason':'duplicate_order_transaction'})
                tx.put('events',event_id,{'id':event_id});return
            items=data.get('items',[])
            if data.get('status')!='completed' or len(items)!=1 or items[0].get('quantity')!=1:
                raise RuleError('交易内容不匹配',409)
            price=items[0].get('price',{})
            if price.get('id')!=order['price_id'] or price.get('product_id')!=os.getenv('PADDLE_PRODUCT_ID'):
                raise RuleError('支付商品不匹配',409)
            if order['transaction_id'] and order['transaction_id']!=data['id']: raise RuleError('支付交易不匹配',409)
            totals=data.get('details',{}).get('totals',{})
            if not re.fullmatch(r'[0-9]+',str(totals.get('total',''))) or not re.fullmatch('[A-Z]{3}',data.get('currency_code','')):
                raise RuleError('交易金额无效',409)
            total=int(totals['total'])
            if total==0:
                # Paddle legitimately completes fully discounted orders without a charge.
                # Accept only a verified full discount, never an unexplained zero total.
                fields=('subtotal','tax','discount','grand_total','balance')
                if not all(re.fullmatch(r'[0-9]+',str(totals.get(k,''))) for k in fields):
                    raise RuleError('交易金额无效',409)
                if not (data.get('discount_id') and int(totals['subtotal'])>0 and
                        int(totals['discount'])==int(totals['subtotal'])+int(totals['tax']) and
                        int(totals['grand_total'])==0 and int(totals['balance'])==0 and
                        totals.get('currency_code')==data['currency_code']):
                    raise RuleError('交易金额无效',409)
            minimum=order.get('purchase_min_usd_minor')
            if minimum and data['currency_code']=='USD' and 0<total<minimum:
                # A verified charge still belongs to the buyer. Surface unexpected discounting to the operator.
                tx.put('review',event_id,{'id':event_id,'order_id':oid,'transaction_id':data['id'],
                                         'reason':'below_purchase_minimum'})
            order.update(transaction_id=data['id'],state='PAID',amount=total,currency=data['currency_code'],paid_at=self.clock())
            user=tx.get('users',order['user_id'])
            if tx.get('payment_refunds',data['id']):
                order['state']='REFUNDED';tx.put('orders',oid,order);tx.put('events',event_id,{'id':event_id});return
            if order['product']=='FIRST_PACK_UNLOCK':
                job=tx.get('jobs',order['job_id'])
                if not job or job.get('user_id')!=user['id'] or job['state']!='READY' or self._expired(job) or job['unlocked'] or not job.get('free') or self._first_unlock_used(tx,user['id']) or not (self.s.data_dir/'jobs'/job['id']/'stickers.zip').is_file():
                    order['state']='REFUND_REQUIRED'
                else:
                    job.update(unlocked=True,user_id=user['id'],grant_id=None,unlock_order_id=oid,
                               unlocked_at=self.clock(),expires=self.clock()+self.s.paid_ttl_hours*3600)
                    tx.put('jobs',job['id'],job);self._queue_delivery(tx,job,requeue=True)
                    order.update(fulfillment='WORK_UNLOCKED',packs_used_for_work=0)
            else:
                job=tx.get('jobs',order['job_id']) if order.get('job_id') else None
                valid=not order.get('job_id') or (job and job.get('user_id')==user['id'] and
                    job['state']=='READY' and not self._expired(job) and
                    (self.s.data_dir/'jobs'/job['id']/'stickers.zip').is_file())
                if not valid:
                    order.update(state='REFUND_REQUIRED',fulfillment='REVIEW')
                else:
                    self._grant(tx,'order-'+oid,user['id'],PRODUCTS[order['product']]['packs'],oid)
                    order.update(fulfillment='CREDITS_ONLY',packs_used_for_work=0)
                    if job:
                        spent=self._unlock_with_grant(tx,job,tx.get('grants','order-'+oid))
                        order.update(fulfillment='WORK_UNLOCKED' if spent else 'ALREADY_UNLOCKED',
                                     packs_used_for_work=1 if spent else 0)
            if order['state']=='PAID':
                if not user['paid_once'] and user.get('referrer'):
                    self._grant(tx,'referral-'+user['id'],user['referrer'],1,oid)
                user['paid_once']=True;tx.put('users',user['id'],user)
            tx.put('orders',oid,order);tx.put('events',event_id,{'id':event_id})
    def refund(self,event_id,transaction_id):
        with self.store.transaction() as tx:
            if tx.get('events',event_id):return
            tx.put('payment_refunds',transaction_id,{'id':transaction_id,'event_id':event_id})
            for order in tx.all('orders'):
                if order['transaction_id']!=transaction_id:continue
                order['state']='REFUNDED';tx.put('orders',order['id'],order)
                revoked_grants=set()
                for grant in tx.all('grants'):
                    if grant['source']==order['id']:
                        grant.update(revoked=True,available=0);tx.put('grants',grant['id'],grant)
                        revoked_grants.add(grant['id'])
                if order.get('job_id') and order['product']=='FIRST_PACK_UNLOCK':
                    job=tx.get('jobs',order['job_id'])
                    # Historical direct unlocks lack unlock_order_id. Never revoke a newer grant.
                    if job and job.get('user_id')==order['user_id'] and not job.get('grant_id') and (
                            job.get('unlock_order_id')==order['id'] or not job.get('unlock_order_id')):
                        job['unlocked']=False;tx.put('jobs',job['id'],job)
                for job in tx.all('jobs'):
                    if job.get('grant_id') in revoked_grants:
                        job['unlocked']=False;tx.put('jobs',job['id'],job)
            tx.put('events',event_id,{'id':event_id})
    def _queue_delivery(self,tx,job,requeue=False):
        if self.s.mode!='test' and job.get('user_id'):
            mid='delivery-'+job['id']
            old=tx.get('mail',mid)
            source=job.get('unlock_order_id') or job.get('grant_id')
            delivery_key=mid+'-'+source if source else mid
            if not old or requeue and old.get('idempotency_key',mid)!=delivery_key:
                tx.put('mail',mid,{'id':mid,'job_id':job['id'],'state':'PENDING','attempts':0,
                                  'next':self.clock(),'idempotency_key':delivery_key})
    def work_once(self):
        now=self.clock(); job=None
        with self.store.transaction() as tx:
            candidates=sorted([j for j in tx.all('jobs') if j['state'] in ('QUEUED','PREVIEW_QUEUED')],key=lambda j:j['created'])
            if candidates:
                job=candidates[0];job.update(state='PREVIEW_GENERATING' if job['state']=='PREVIEW_QUEUED' else 'GENERATING',lease_until=now+360);tx.put('jobs',job['id'],job)
        if not job:return False
        with self.deletion.lock('work',job['id']):
            if self.s.account_deletion_enabled:
                with self.store.transaction() as tx:
                    if not tx.get('jobs',job['id']):return True
            return self._process_job(job)

    def _process_job(self,job):
        folder=self.s.data_dir/'jobs'/job['id']
        image_provider=(job.get('image_options') or {}).get('provider')
        fixture_output=(image_provider=='demo' if image_provider else bool(job.get('demo',self.s.mode=='demo')))
        is_preview=job['state']=='PREVIEW_GENERATING'
        stage='style_generation' if is_preview else 'generation'
        try:
            raw=folder/('style-output.png' if is_preview else 'provider-output.png')
            if raw.exists():output=raw.read_bytes()
            else:
                photos=[(folder/f'input-{i+1}.jpg').read_bytes() for i in range(job['photo_count'])]
                if not is_preview and job.get('workflow')=='personalized_styles_v1':
                    photos.append((folder/f"style-reference-{job['style_index']}.jpg").read_bytes())
                provider=self.providers.for_job(job)
                output=(provider.generate_styles if is_preview else provider.generate)(job['prompt'],photos)
                temporary=raw.with_suffix('.tmp');temporary.write_bytes(output);temporary.replace(raw)
                if provider.image_usage is not None:
                    with self.store.transaction() as tx:
                        current=tx.get('jobs',job['id'])
                        if not current:return True
                        current.setdefault('image_usage',{})['preview' if is_preview else 'final']=provider.image_usage
                        tx.put('jobs',job['id'],current)
            if is_preview:
                stage='style_processing'
                prepare_styles(output,folder,demo=fixture_output)
                with self.store.transaction() as tx:
                    current=tx.get('jobs',job['id'])
                    if not current:return True
                    current.update(state='STYLE_READY',error=None)
                    tx.put('jobs',job['id'],current)
                return True
            with self.store.transaction() as tx:
                current=tx.get('jobs',job['id'])
                if not current:return True
                current.update(state='PROCESSING',lease_until=self.clock()+360)
                tx.put('jobs',job['id'],current)
            stage='processing'
            prepare_pack(output,folder,job['captions'],os.getenv('EMJO_BACKGROUND_REMOVAL_MODE') or 'alpha_only',
                         strict_boundaries=not fixture_output,expressions=job.get('cells',EXPRESSIONS),
                         outline_px=job.get('outline_px',0),scene=job.get('scene'),
                         reject_clipped_canvas=not fixture_output and (self.s.mode=='test' or bool(job.get('ai_consent'))),
                         group_cells=job.get('subject_type')=='group' and not fixture_output)
            if self.s.studio_commerce and job.get('ai_consent'):
                for cell in range(1,10):self._messages_asset(job['id'],cell)
            with self.store.transaction() as tx:
                current=tx.get('jobs',job['id'])
                if not current:return True
                if current.get('grant_id'):
                    grant=tx.get('grants',current['grant_id'])
                    if grant['revoked']:raise RuleError('该生成权益已退款')
                    grant['consumed']+=1;tx.put('grants',grant['id'],grant)
                    self._record_grant_use(tx,current,grant,'generation')
                current.update(state='READY',expires=self.clock()+3600*(self.s.paid_ttl_hours if current['unlocked'] else self.s.ttl_hours))
                if current['consent'] and self.s.calibration_enabled:
                    counter=tx.get('settings','calibration') or {'count':0}
                    if counter['count']<self.s.calibration_limit:
                        counter['count']+=1;tx.put('settings','calibration',counter)
                        current['calibration']=True
                        tx.put('calibration',job['id'],{'id':job['id'],'expires':self.clock()+self.s.calibration_days*86400,
                            'consent_version':job['consent_version'],'state':'COPY_PENDING'})
                tx.put('jobs',job['id'],current)
                if current['unlocked']:self._queue_delivery(tx,current)
            if current['calibration']:
                destination=self.s.data_dir/'calibration'/job['id']
                shutil.copytree(folder,destination,dirs_exist_ok=True)
                (destination/'metadata.json').write_text(json.dumps({'prompt':job['prompt'],'style':job['style'],
                    'version':job['prompt_version'],'consent_version':job['consent_version']},ensure_ascii=False))
                with self.store.transaction() as tx:
                    case=tx.get('calibration',job['id'])
                    latest=tx.get('jobs',job['id'])
                    if case and latest and latest['consent'] and case['expires']>self.clock():
                        case['state']='READY';tx.put('calibration',job['id'],case)
                    else:shutil.rmtree(destination,ignore_errors=True)
        except Exception as exc:
            with self.store.transaction() as tx:
                current=tx.get('jobs',job['id'])
                # An optional calibration copy error must not undo an otherwise READY delivery.
                if current and current['state']!='READY':
                    code=exc.code if isinstance(exc,ProviderError) else 'image_processing_failed' if stage.endswith('processing') else 'image_generation_failed'
                    message='图片服务配置异常，生成机会已退回。请等待站点修复后再试。' if code in ('image_auth_failed','image_permission_failed') else '这次没能制作完成，生成机会已退回。请稍后再试。'
                    if code in ('image_rate_limited','image_quota_exceeded','image_spending_limit','image_capacity_failed'):
                        message=str(exc)+'。生成机会已退回，请勿连续重试。'
                    elif code=='image_processing_failed':
                        message='图片已生成，但透明处理或主体完整性检查未通过，生成机会已退回。'
                    if self.s.mode=='test':
                        if code=='image_processing_failed':
                            message='模型已出图，但透明处理或版式检查未通过。本次 API 调用仍可能计费。'
                        elif isinstance(exc,ProviderError):
                            message=str(exc)+'。'
                        else:
                            message='生图请求未完成，请先核对 API 用量再重试。'
                    diagnostics=exc.diagnostics if isinstance(exc,ProviderError) else {}
                    current.update(state='FAILED',error=message,failure_code=code,failure_stage=stage,
                                   provider_diagnostics=diagnostics,expires=self.clock()+86400)
                    import logging
                    logging.getLogger('emjo').warning('Generation failed: job=%s stage=%s code=%s diagnostics=%s',job['id'],stage,code,json.dumps(diagnostics))
                    self._release_reservation(tx,current)
                    tx.put('jobs',job['id'],current)
        finally:
            with self.store.transaction() as tx:latest=tx.get('jobs',job['id'])
            if latest and latest['state']!='STYLE_READY':
                for path in folder.glob('input-*.jpg'):path.unlink(missing_ok=True)
        return True
    def maintenance(self):
        self.deletion.cleanup()
        now=self.clock(); to_delete=[];uploads_to_delete=[]
        with self.store.transaction() as tx:
            for job in tx.all('jobs'):
                if self._expired(job) and job['state'] not in ('GENERATING','PROCESSING','PREVIEW_GENERATING'):
                    if job['state'] in ('STYLE_READY','PREVIEW_QUEUED'):self._release_reservation(tx,job)
                    if self.s.mode=='test' or (job.get('ai_consent') and job['state'] in ('CANCELLED','FAILED')):
                        if job['state'] not in ('CANCELLED','FAILED'):job['state']='EXPIRED'
                        job['expires']=None
                    else:
                        job['state']='EXPIRED';job.pop('prompt',None);job.pop('final_prompts',None)
                    tx.put('jobs',job['id'],job)
                    folder=self.s.data_dir/'jobs'/job['id']
                    if self.s.retain_generated_assets:uploads_to_delete.extend(folder.glob('input-*.jpg'))
                    else:to_delete.append(folder)
                # Uncertain upstream outcomes are surfaced for recovery, never blindly reissued.
                if job['state'] in ('GENERATING','PROCESSING','PREVIEW_GENERATING') and job.get('lease_until',0)<now:
                    preview=job['state']=='PREVIEW_GENERATING'
                    raw=self.s.data_dir/'jobs'/job['id']/('style-output.png' if preview else 'provider-output.png')
                    if raw.exists():
                        job.update(state='PREVIEW_QUEUED' if preview else 'QUEUED',error=None)
                    else:
                        job.update(state='FAILED',error='制作中断，机会已退回。请重新尝试。',expires=now+86400)
                        self._release_reservation(tx,job)
                        if self.s.mode=='test':
                            uploads_to_delete.extend(raw.parent.glob('input-*.jpg'))
                        elif not self.s.retain_generated_assets:
                            to_delete.append(raw.parent)
                    tx.put('jobs',job['id'],job)
            for case in tx.all('calibration'):
                if case['expires']<=now:
                    to_delete.append(self.s.data_dir/'calibration'/case['id']);tx.delete('calibration',case['id'])
            for mail in tx.all('mail'):
                if mail['state']=='SENDING' and mail.get('lease_until',0)<now:
                    mail.update(state='FAILED',next=now);tx.put('mail',mail['id'],mail)
            for code in tx.all('codes'):
                if code['expires']+86400<=now:tx.delete('codes',code['id'])
            if self.s.account_deletion_enabled:
                for owner, challenge in tx.items('deletion_codes'):
                    if challenge['sent']+3600<=now:tx.delete('deletion_codes',owner)
        for folder in to_delete:shutil.rmtree(folder,ignore_errors=True)
        for path in uploads_to_delete:path.unlink(missing_ok=True)
    def mail_once(self):
        now=self.clock(); mail=None
        with self.store.transaction() as tx:
            candidates=[m for m in tx.all('mail') if m['state'] in ('PENDING','FAILED') and
                        m['attempts']<m.get('max_attempts',4) and m['next']<=now]
            if candidates:
                mail=candidates[0]
                job=tx.get('jobs',mail['job_id']);user=tx.get('users',job['user_id']) if job else None
                if job and 'link_expires' not in mail:
                    mail['link_expires']=now+86400 if self.s.debug_retain_assets else job['expires']
                mail.update(state='SENDING',attempts=mail['attempts']+1,lease_until=now+120);tx.put('mail',mail['id'],mail)
        if not mail:return
        owner=job.get('user_id') if job else None
        with self.deletion.lock('mail',owner or 'unassigned'):
            if self.s.account_deletion_enabled:
                with self.store.transaction() as tx:
                    current=tx.get('mail',mail['id'])
                    if not current or current['state'] != 'SENDING' or current['attempts'] != mail['attempts']:return
                    job=tx.get('jobs',mail['job_id'])
                    user=tx.get('users',owner) if job and owner else None
            self._deliver_mail(mail,job,user)

    def _deliver_mail(self,mail,job,user):
        try:
            if not job or not user or not job['unlocked'] or self._expired(job):raise RuleError('交付已失效')
            path=self.s.data_dir/'jobs'/job['id']/'stickers.zip'
            content=path.read_bytes();attachment=content if len(content)<=10*1024*1024 else None
            language=job.get('studio_mail_language')
            if not language and job.get('ai_consent'):
                with self.store.transaction() as tx:session=tx.get('sessions',job['session_id'])
                if (session and session.get('mobile')) or (session is None and self.s.studio_only):language='en'
            if language:
                mail['delivery_mode']=self.studio_mail_mode
                subject,body=delivery_email(language,attachment is not None)
            else:
                subject='你的九种小心情，准备好啦'
                body='<p>你的九张贴纸已经准备好。请解压附件，保存透明原文件。</p><p>内含同一套九张：PNG 512／256／240、静态透明 GIF 240、WebP 512，以及整套拼图。</p>'
                token=self.file_token(job['id'],'stickers.zip',mail['link_expires'])
                link=(self.s.asset_url or self.s.public_url).rstrip('/')+'/api/files/'+job['id']+'/stickers.zip?token='+token
                body+=f'<p><a href="{link}">下载完整贴纸包</a></p><p>链接仅在本次24小时交付窗口内有效，请及时保存。</p>'
            provider_id=self.providers.email(user['email'],subject,body,mail.get('idempotency_key',mail['id']),attachment)
            if language and not provider_id:raise RuleError('邮件服务尚未确认接收')
            mail['provider_id']=provider_id;state='SENT'
        except Exception:state='FAILED'
        with self.store.transaction() as tx:
            current=tx.get('mail',mail['id'])
            if (current and current['state']=='SENDING' and current['attempts']==mail['attempts'] and
                current.get('idempotency_key',current['id'])==mail.get('idempotency_key',mail['id'])):
                mail.update(state=state,next=self.clock()+300*mail['attempts']);tx.put('mail',mail['id'],mail)
