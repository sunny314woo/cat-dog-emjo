"""Localized email for the native sticker app."""
import re


def mail_language(header):
    language, best = 'en', 0.0
    for item in (header or '').lower().split(','):
        match = re.fullmatch(r'\s*([a-z0-9_-]+)\s*(?:;\s*q\s*=\s*(0(?:\.\d{0,3})?|1(?:\.0{0,3})?))?\s*', item)
        if not match:
            continue
        parts = match[1].replace('_', '-').split('-')
        weight = float(match[2]) if match[2] else 1.0
        if weight <= best or parts[0] not in ('zh', 'en'):
            continue
        language = 'en'
        if parts[0] == 'zh':
            traditional = 'hant' in parts or ('hans' not in parts and bool({'tw','hk','mo'}.intersection(parts)))
            language = 'zh-Hant' if traditional else 'zh-Hans'
        best = weight
    return language


MAIL = {
    'en': {
        'login': ('Your My Pet Stickers sign-in code',
                  '<p>Enter <strong>{code}</strong> in My Pet Stickers to sign in. This code expires in 10 minutes.</p>'),
        'delete': ('Confirm deletion of your My Pet Stickers account',
                   '<p>Enter <strong>{code}</strong> in My Pet Stickers to permanently delete your account. '
                   'This code expires in 10 minutes.</p><p>If you want to keep your account, ignore this email.</p>'),
        'ready': 'Your nine stickers are ready',
        'attached': '<p>Unzip the attached file to save your nine stickers. It contains PNG files in three sizes '
                    '(512, 256 and 240 px), transparent GIFs (240 px), WebP files (512 px), and the full sticker sheet.</p>',
        'large': '<p>Your sticker pack is too large for an email attachment. Sign in to My Pet Stickers with this email '
                 'address, open the pack in <strong>My works</strong>, and tap <strong>Save sticker pack ZIP</strong>.</p>',
    },
    'zh-Hans': {
        'login': ('「我的贴纸」登录验证码',
                  '<p>请在「我的贴纸」输入 <strong>{code}</strong> 登录。验证码 10 分钟内有效。</p>'),
        'delete': ('确认删除「我的贴纸」账户',
                   '<p>请在「我的贴纸」输入 <strong>{code}</strong> 永久删除账户。验证码 10 分钟内有效。</p>'
                   '<p>如果你想保留账户，请忽略这封邮件。</p>'),
        'ready': '你的九张贴纸已准备好',
        'attached': '<p>解压附件即可保存九张贴纸。内含 512、256 和 240 像素 PNG、240 像素透明 GIF、'
                    '512 像素 WebP，以及整套拼图。</p>',
        'large': '<p>贴纸包超过邮件附件大小限制。请用此邮箱登录「我的贴纸」，在「作品」打开这套贴纸，轻点「保存整套 ZIP」。</p>',
    },
    'zh-Hant': {
        'login': ('「我的貼圖」登入驗證碼',
                  '<p>請在「我的貼圖」輸入 <strong>{code}</strong> 登入。驗證碼在 10 分鐘內有效。</p>'),
        'delete': ('確認刪除「我的貼圖」帳號',
                   '<p>請在「我的貼圖」輸入 <strong>{code}</strong> 永久刪除帳號。驗證碼在 10 分鐘內有效。</p>'
                   '<p>如果你想保留帳號，請忽略這封郵件。</p>'),
        'ready': '你的九張貼圖已準備好',
        'attached': '<p>解壓縮附件即可儲存九張貼圖。內含 512、256 和 240 像素的 PNG、240 像素的透明 GIF、'
                    '512 像素的 WebP，以及整組貼圖的合圖。</p>',
        'large': '<p>貼圖包超過郵件附件的大小限制。請用這個電子郵件地址登入「我的貼圖」，在「作品」開啟這組貼圖，點選「儲存整套 ZIP」。</p>',
    },
}


def code_email(language, purpose, code):
    subject, body = MAIL[language][purpose]
    return subject, body.format(code=code)


def delivery_email(language, attached):
    copy = MAIL.get(language, MAIL['en'])
    return copy['ready'], copy['attached' if attached else 'large']
