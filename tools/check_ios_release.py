"""Check an already built iPhone app or Xcode archive before App Store Connect upload."""
import argparse
import ipaddress
from pathlib import Path
import plistlib
from urllib.parse import urlsplit


LANGUAGES = ('en', 'zh-Hans', 'zh-Hant')
ENDPOINTS = ('StickerStudioProductionAPIRoot', 'StickerStudioSandboxAPIRoot')
PUBLIC_LINKS = ('StickerStudioPrivacyURL', 'StickerStudioSupportURL')
H5_HOSTS = {'wisteriasoftware.uk', 'www.wisteriasoftware.uk', 'api.wisteriasoftware.uk', 'pet.wisteriasoftware.uk'}


def public_host(value):
    try:
        url = urlsplit(value)
        host = (url.hostname or '').lower().rstrip('.')
        if (url.scheme != 'https' or url.username is not None or url.password is not None or not host or
                host == 'localhost' or host.endswith(('.local', '.localhost', '.invalid', '.test', '.example')) or
                host in ('example.com', 'example.org', 'example.net') or '$(' in value or url.fragment):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            if '.' not in host:
                return None
        return host
    except ValueError:
        return None


def check(app, expected_id):
    issues = []
    if app.suffix == '.xcarchive':
        candidates = list((app / 'Products' / 'Applications').glob('*.app'))
        if len(candidates) != 1:
            return ['归档应包含一个主 App。']
        app = candidates[0]
    if app.suffix != '.app' or not (app / 'Info.plist').is_file():
        return ['请选择已构建的 .app 或 .xcarchive。']
    main = plistlib.loads((app / 'Info.plist').read_bytes())
    if main.get('CFBundleIdentifier') != expected_id:
        issues.append('主 App Bundle ID 与指定的 App Store Connect 记录不同。')
    if main.get('DTPlatformName') != 'iphoneos':
        issues.append('需要 iPhone 真机平台的构建。')
    for key in ENDPOINTS + PUBLIC_LINKS:
        url = main.get(key, '')
        host = public_host(url)
        if not host:
            issues.append(f'{key} 缺少可公开使用的 HTTPS 地址。')
        elif key in ENDPOINTS:
            parts = urlsplit(url)
            if parts.query or host in H5_HOSTS or ':' in host or all(c in '0123456789.' for c in host):
                issues.append(f'{key} 必须指向独立 App 服务。')
    store_host, sandbox_host = (public_host(main.get(key, '')) for key in ENDPOINTS)
    if sandbox_host and sandbox_host == store_host:
        issues.append('正式服务与 Apple 沙盒需要独立主机名。')
    if any(main.get(key) for key in ('StickerStudioPair', 'StickerStudioCertificate', 'StickerStudioAPIRoot')):
        issues.append('包内含本地配对配置，请检查归档使用的构建设置。')
    for bundle in (app, app / 'PlugIns' / 'PetMessages.appex'):
        info = bundle / 'Info.plist'
        if not info.is_file():
            issues.append('缺少 Messages 扩展。')
            continue
        meta = plistlib.loads(info.read_bytes())
        if bundle != app and (meta.get('CFBundleIdentifier') != expected_id + '.MessagesExtension' or
                any(main.get(key) != meta.get(key) for key in ('CFBundleVersion', 'CFBundleShortVersionString', 'StickerAppGroup'))):
            issues.append('Messages 扩展与主 App 的标识、版本或共享组不一致。')
        if not meta.get('StickerAppGroup'):
            issues.append(f'{bundle.name} 缺少共享组配置。')
        for lang in LANGUAGES:
            table = 'CreateFlow.strings' if bundle == app else 'Localizable.strings'
            if not (bundle / (lang + '.lproj') / table).is_file():
                issues.append(f'{bundle.name} 缺少 {lang} 语言资源。')
        manifest = bundle / 'PrivacyInfo.xcprivacy'
        if not manifest.is_file() or not isinstance(plistlib.loads(manifest.read_bytes()), dict):
            issues.append(f'{bundle.name} 缺少有效的隐私清单。')
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--bundle-id', required=True, help='Bundle ID selected in App Store Connect')
    args = parser.parse_args()
    try:
        issues = check(args.bundle, args.bundle_id)
    except (OSError, ValueError, plistlib.InvalidFileException):
        parser.exit(1, '无法读取构建包或解析属性列表。\n')
    if issues:
        parser.exit(1, '\n'.join('• ' + item for item in issues) + '\n')
    print('构建包配置检查通过。请另行核验签名、公开网址、Apple 沙盒交易、可售地区和收款协议。')


if __name__ == '__main__':
    main()
