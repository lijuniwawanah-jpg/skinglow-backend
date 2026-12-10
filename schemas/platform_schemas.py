# schemas/platform_schemas.py
"""Pydantic request schemas for SkinSightAI expanded modules."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, EmailStr, Field


class PromoterRegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2)
    email: EmailStr
    phone_number: str = Field(..., min_length=7)
    country: str = "Tanzania"
    password: str = Field(..., min_length=6)
    mobile_money_provider: str = Field(..., description="M-Pesa, Mixx by Yas, Airtel Money, Halopesa")
    mobile_money_number: str = Field(..., min_length=7)
    agreed_to_terms: bool = True


class PromoterUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    phone_number: Optional[str] = None
    country: Optional[str] = None


class PromoCodeCreateRequest(BaseModel):
    code: str = Field(..., min_length=3, max_length=24)
    discount_percent: float = Field(10.0, ge=0, le=50)


class InstallAttributionRequest(BaseModel):
    platform: str = Field("android", description="android or ios")
    distribution_channel: str = Field("play_store", description="play_store, apk, app_store")
    referral_code: Optional[str] = None
    promo_code: Optional[str] = None
    click_token: Optional[str] = None
    install_referrer_raw: Optional[str] = None
    device_fingerprint: Optional[str] = None
    attribution_type: str = Field("inferred", description="confirmed_referrer, deferred_link, promo_code, inferred")
    is_confirmed: bool = False


class BindUserAttributionRequest(BaseModel):
    referral_code: Optional[str] = None
    promo_code: Optional[str] = None
    click_token: Optional[str] = None
    install_id: Optional[str] = None


class SubscriptionCheckoutRequest(BaseModel):
    plan_id: str
    payment_method: str = Field(..., description="mobile_money or card")
    provider: str = Field("azampay", description="azampay, selcom, dpo, clickpesa, google_play")
    phone_number: Optional[str] = None
    currency: str = "TZS"


class PaymentWebhookRequest(BaseModel):
    provider_reference: str
    external_transaction_id: Optional[str] = None
    status: str = Field(..., description="paid or failed")
    amount: Optional[float] = None
    raw_payload: Optional[Dict[str, Any]] = None


class PlayBillingVerifyRequest(BaseModel):
    plan_id: str
    purchase_token: str
    product_id: str
    order_id: Optional[str] = None


class PaymentAccountCreateRequest(BaseModel):
    provider: str
    phone_number: str
    account_name: str
    is_default: bool = True


class WithdrawalCreateRequest(BaseModel):
    amount: float = Field(..., gt=0)
    payment_method: str
    phone_number: str
    account_name: str
    payment_account_id: Optional[str] = None


class IngredientScanRequest(BaseModel):
    raw_text: Optional[str] = None
    barcode: Optional[str] = None
    product_name: Optional[str] = None
    skin_type: Optional[str] = None


class OrderItemInput(BaseModel):
    product_id: str
    quantity: int = Field(..., ge=1)


class OrderCreatePayload(BaseModel):
    store_id: Optional[str] = None
    items: List[OrderItemInput]
    delivery_address: str = Field(..., min_length=3)
    delivery_latitude: Optional[float] = None
    delivery_longitude: Optional[float] = None
    payment_method: str = "mobile_money"
    notes: Optional[str] = None


class AdminRoleUpdateRequest(BaseModel):
    role: str = Field(..., description="customer, promoter, vendor, admin")


class AdminActionReasonRequest(BaseModel):
    reason: Optional[str] = None


class CommissionRuleCreateRequest(BaseModel):
    name: str
    plan_id: Optional[str] = None
    percentage: float = Field(..., gt=0, le=80)
    duration_days: int = Field(365, ge=1)
    is_recurring: bool = True
    is_active: bool = True


class WithdrawalMarkPaidRequest(BaseModel):
    transaction_reference: str = Field(..., min_length=3)


class AdminProductUpsertRequest(BaseModel):
    store_id: Optional[str] = None
    name: str
    description: Optional[str] = None
    price: float = Field(..., gt=0)
    compare_price: Optional[float] = None
    category: str
    skin_type: Optional[str] = None
    images: Optional[List[str]] = None
    stock: int = Field(0, ge=0)
    tags: Optional[List[str]] = None
    is_active: bool = True
    is_approved: bool = True


class AdminStoreCreateRequest(BaseModel):
    name: str
    description: Optional[str] = None
    address: str
    latitude: float = -6.7924
    longitude: float = 39.2083
    phone: Optional[str] = None
