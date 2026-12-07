from dataclasses import dataclass, field
from decimal import Decimal, DecimalException
from pathlib import Path
import os
from .catalog import SALE_PACKS

ROOT = Path(__file__).resolve().parents[1]
LIVE_IMAGE_PROVIDERS = ('volcengine', 'openai')
APPLE_PACK_PRODUCTS = {
    'uk.wisteriasoftware.emjo.pack.1': 'PACK_1',
    'uk.wisteriasoftware.emjo.pack.2': 'PACK_2',
    'uk.wisteriasoftware.emjo.pack.3': 'PACK_3',
    'uk.wisteriasoftware.emjo.pack.5': 'PACK_5',
}


def image_provider():
    return os.getenv('EMJO_IMAGE_PROVIDER') or 'volcengine'


def required_image_env(provider):
    if provider == 'openai':
        return ['OPENAI_API_KEY']
    return ['VOLCENGINE_API_KEY', 'VOLCENGINE_MODEL_ID', 'VOLCENGINE_FINAL_SIZE']


@dataclass
class Settings:
    mode: str = field(default_factory=lambda: os.getenv('EMJO_MODE', 'demo'))
    image_provider: str = field(default_factory=image_provider)
    data_dir: Path = field(default_factory=lambda: Path(os.getenv('EMJO_DATA_DIR') or ROOT / '.local-data'))
    secret: str = field(default_factory=lambda: os.getenv('EMJO_SESSION_SIGNING_SECRET', 'local-demo-only-do-not-deploy'))
    api_prefix: str = '/sticker/api'
    public_url: str = field(default_factory=lambda: os.getenv('EMJO_PUBLIC_URL', 'http://127.0.0.1:4173'))
    asset_url: str = field(default_factory=lambda: os.getenv('EMJO_ASSET_URL', ''))
    ttl_hours: int = field(default_factory=lambda: int(os.getenv('EMJO_FREE_ASSET_TTL_HOURS') or 24))
    paid_ttl_hours: int = field(default_factory=lambda: int(os.getenv('EMJO_PAID_DELIVERY_TTL_HOURS') or 24))
    debug_retain_assets: bool = field(default_factory=lambda: os.getenv('EMJO_DEBUG_RETAIN_ASSETS') == 'true')
    calibration_enabled: bool = field(default_factory=lambda: os.getenv('EMJO_CALIBRATION_ENABLED') == 'true')
    calibration_limit: int = field(default_factory=lambda: int(os.getenv('EMJO_CALIBRATION_MAX_CASES') or 100))
    calibration_days: int = field(default_factory=lambda: int(os.getenv('EMJO_CALIBRATION_RETENTION_DAYS') or 30))
    upload_bytes: int = 15 * 1024 * 1024
    upload_pixels: int = 40_000_000
    max_edge: int = 2048
    demo_code: str = '123456'
    mobile_commerce_simulation: bool = False
    studio_only: bool = field(default_factory=lambda: os.getenv('EMJO_STUDIO_ONLY') == 'true')
    apple_environment: str = field(default_factory=lambda: os.getenv('EMJO_APPLE_ENVIRONMENT', 'disabled'))
    apple_bundle_id: str = field(default_factory=lambda: os.getenv('EMJO_APPLE_BUNDLE_ID', ''))
    apple_app_id: int | None = field(default_factory=lambda: int(os.getenv('EMJO_APPLE_APP_ID') or 0) or None)
    apple_root_certificates: tuple[Path, ...] = field(default_factory=lambda: tuple(
        Path(p.strip()) for p in os.getenv('EMJO_APPLE_ROOT_CERTIFICATES', '').split(',') if p.strip()))
    apple_products: dict[str, str] = field(default_factory=lambda: dict(APPLE_PACK_PRODUCTS))

    @property
    def account_deletion_enabled(self):
        return self.mode != 'test' and (self.studio_only or (self.mode == 'demo' and self.mobile_commerce_simulation))

    @property
    def apple_commerce(self):
        return self.apple_environment in ('Sandbox', 'Production')

    @property
    def apple_sale_product_ids(self):
        return [sku for sku, pack in self.apple_products.items() if pack in SALE_PACKS]

    @property
    def mobile_grant_channel(self):
        if self.apple_commerce:
            return 'apple_' + self.apple_environment.lower()
        return 'mobile_simulation' if self.mobile_commerce_simulation else None

    @property
    def studio_commerce(self):
        return (self.mode=='demo' and self.mobile_commerce_simulation is True) or self.apple_commerce

    @property
    def retain_generated_assets(self):
        return self.mode == 'test' or self.debug_retain_assets or self.apple_commerce

    @staticmethod
    def free_budget_terms():
        budget = os.getenv('EMJO_DAILY_FREE_BUDGET_CNY')
        if not budget:
            return None
        cost = os.getenv('EMJO_COST_PER_GENERATION_CNY')
        try:
            limit = Decimal(budget)
            unit = Decimal(cost) if cost else None
        except DecimalException:
            raise ValueError('Invalid free generation budget or cost') from None
        if not limit.is_finite() or limit < 0:
            raise ValueError('EMJO_DAILY_FREE_BUDGET_CNY must be finite and nonnegative')
        if unit is not None and (not unit.is_finite() or unit <= 0):
            raise ValueError('EMJO_COST_PER_GENERATION_CNY must be finite and positive')
        return limit, unit

    def validate(self):
        if self.mobile_commerce_simulation and self.mode!='demo':
            raise RuntimeError('Mobile commerce simulation requires an isolated demo instance')
        if self.mode not in ('demo', 'test', 'live'):
            raise RuntimeError('EMJO_MODE must be demo, test or live')
        if self.apple_environment not in ('disabled', 'Sandbox', 'Production'):
            raise RuntimeError('EMJO_APPLE_ENVIRONMENT must be disabled, Sandbox or Production')
        if self.apple_commerce:
            if self.mode != 'live' or not self.studio_only or not self.public_url.startswith('https://'):
                raise RuntimeError('Apple commerce requires a dedicated live Studio HTTPS service')
            if (not self.apple_bundle_id or not self.apple_root_certificates or
                any(not path.is_file() for path in self.apple_root_certificates) or
                (self.apple_environment == 'Production' and not self.apple_app_id)):
                raise RuntimeError('Configure Apple bundle ID, trusted root certificates and the production App Apple ID')
            if not self.apple_sale_product_ids or set(self.apple_products.values()) - set(APPLE_PACK_PRODUCTS.values()):
                raise RuntimeError('Apple products must point to supported pack quantities')
        if self.mode != 'demo' and self.image_provider not in LIVE_IMAGE_PROVIDERS:
            raise RuntimeError('EMJO_IMAGE_PROVIDER must be volcengine or openai')
        if self.mode == 'test':
            missing = [key for key in required_image_env(self.image_provider) if not os.getenv(key)]
            if missing:
                raise RuntimeError('Missing local image test configuration: ' + ', '.join(missing))
        if self.mode == 'live':
            try:
                self.free_budget_terms()
            except ValueError as exc:
                raise RuntimeError(str(exc)) from None
            required = ['EMJO_SESSION_SIGNING_SECRET', 'EMJO_MYSQL_HOST', 'EMJO_MYSQL_DATABASE',
                        'EMJO_MYSQL_USER', 'EMJO_MYSQL_PASSWORD']
            missing = [key for key in required if not os.getenv(key)]
            if missing:
                raise RuntimeError('Missing server configuration: ' + ', '.join(missing))
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.chmod(0o700)
