import plistlib

from tools.check_ios_release import check


def test_release_artifact_requires_independent_services_and_public_pages(tmp_path):
    bundle_id = 'uk.wisteriasoftware.emjo.prototype'
    group = 'group.' + bundle_id
    app = tmp_path / 'Stickers.xcarchive/Products/Applications/MyPetStickers.app'
    ext = app / 'PlugIns/PetMessages.appex'
    for bundle, suffix in ((app, ''), (ext, '.MessagesExtension')):
        bundle.mkdir(parents=True)
        fields = {'CFBundleIdentifier': bundle_id + suffix, 'DTPlatformName': 'iphoneos',
                  'CFBundleVersion': '9', 'CFBundleShortVersionString': '0.1', 'StickerAppGroup': group}
        (bundle / 'Info.plist').write_bytes(plistlib.dumps(fields))
        (bundle / 'PrivacyInfo.xcprivacy').write_bytes(plistlib.dumps({'NSPrivacyTracking': False}))
        for language in ('en', 'zh-Hans', 'zh-Hant'):
            path = bundle / (language + '.lproj'); path.mkdir()
            (path / ('CreateFlow.strings' if bundle == app else 'Localizable.strings')).touch()
    info = app / 'Info.plist'
    archive = app.parents[2]
    assert len(check(archive, bundle_id)) == 4
    ready = plistlib.loads(info.read_bytes())
    ready.update(StickerStudioProductionAPIRoot='https://studio.fixture.dev/api',
                 StickerStudioSandboxAPIRoot='https://studio-sandbox.fixture.dev/api',
                 StickerStudioPrivacyURL='https://docs.fixture.dev/privacy',
                 StickerStudioSupportURL='https://docs.fixture.dev/help')
    info.write_bytes(plistlib.dumps(ready))
    assert check(archive, bundle_id) == []
    for change in ({'StickerStudioSandboxAPIRoot': ready['StickerStudioProductionAPIRoot']},
                   {'StickerStudioProductionAPIRoot': 'https://api.wisteriasoftware.uk/sticker/api'},
                   {'StickerStudioProductionAPIRoot': 'https://127.0.0.1/api'},
                   {'StickerStudioPrivacyURL': 'http://docs.fixture.dev/privacy'},
                   {'StickerStudioPair': 'fixture-pair'}):
        info.write_bytes(plistlib.dumps({**ready, **change}))
        assert check(archive, bundle_id)
