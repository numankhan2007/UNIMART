"""Focused regression tests for security-sensitive UNIMART behaviours."""
import asyncio
import os
import sys
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.datastructures import UploadFile

os.environ.setdefault("APP_ENV", "test")
os.environ["DATABASE_URL"] = "sqlite:////tmp/unimart_ci_import.db"
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import models  # noqa: E402
import routers.auth as auth_router  # noqa: E402
import routers.orders as orders_router  # noqa: E402
import routers.otp as otp_router  # noqa: E402
import routers.upload as upload_router  # noqa: E402
from admin_schemas import AdminProductStatusUpdate, AdminOrderStatusOverride  # noqa: E402
from database import Base  # noqa: E402
from dependencies import get_current_user  # noqa: E402
from models import OfficialRecord, UserProfile, Product, Order, OrderStatus, ProductStatus  # noqa: E402
from schemas import ProductCreate, UserSignup, UserUpdate  # noqa: E402


class FakeRedis:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def setex(self, key, ttl, value):
        self.data[key] = str(value)

    def delete(self, key):
        self.data.pop(key, None)

    def incr(self, key):
        value = int(self.data.get(key, 0)) + 1
        self.data[key] = str(value)
        return value


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def student_records(db):
    official = OfficialRecord(
        register_number="STU001",
        full_name="Test Student",
        university="Test University",
        college="Test College",
        department="Computer Science",
        official_email="student@test.edu",
    )
    student = UserProfile(
        register_number="STU001",
        username="student_one",
        hashed_password="not-used-in-this-test",
        personal_mail_id="student@test.edu",
    )
    seller_official = OfficialRecord(
        register_number="STU002",
        full_name="Seller Student",
        university="Test University",
        college="Test College",
        department="Computer Science",
        official_email="seller@test.edu",
    )
    seller = UserProfile(
        register_number="STU002",
        username="seller_one",
        hashed_password="not-used-in-this-test",
        personal_mail_id="seller@test.edu",
    )
    db.add_all([official, student, seller_official, seller])
    db.commit()
    return student, seller


def test_public_registry_lookup_does_not_return_student_pii(db, student_records):
    response = auth_router.verify_register_number("STU001", db)
    assert response == {"eligible": True}
    assert "full_name" not in response
    assert "official_email" not in response


def test_registration_otp_is_sent_only_to_official_email(db, student_records, monkeypatch):
    # The fixture creates a separate student to support other auth tests;
    # registration OTP must be tested against an unregistered registry row.
    db.query(UserProfile).filter_by(register_number="STU001").delete()
    db.commit()
    fake_redis = FakeRedis()
    monkeypatch.setattr(auth_router, "redis_client", fake_redis)
    sent = {}

    async def fake_send(**kwargs):
        sent.update(kwargs)

    monkeypatch.setattr(auth_router, "send_registration_otp_email", fake_send)
    response = asyncio.run(
        auth_router.send_registration_otp(
            auth_router.RegistrationOTPRequest(register_number=" stu001 "),
            db,
        )
    )
    assert response["sent"] is True
    assert sent["to_email"] == "student@test.edu"
    assert sent["student_id"] == "STU001"
    assert "reg_otp:STU001" in fake_redis.data
    assert "reg_otp:student@test.edu" not in fake_redis.data


def test_registration_otp_verification_returns_record_only_after_verification(db, student_records, monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(auth_router, "redis_client", fake_redis)
    fake_redis.setex("reg_otp:STU001", 600, auth_router._hash_otp("123456"))

    response = auth_router.verify_registration_otp(
        auth_router.RegistrationOTPVerify(register_number="STU001", otp="123456"),
        db,
    )
    assert response["verified"] is True
    assert response["record"]["official_email"] == "student@test.edu"
    assert fake_redis.get("reg_verified:STU001") == "true"


def test_registration_rejects_unverified_alternate_email(db, student_records, monkeypatch):
    fake_redis = FakeRedis()
    fake_redis.setex("reg_verified:STU001", 600, "true")
    monkeypatch.setattr(auth_router, "redis_client", fake_redis)
    signup = UserSignup(
        register_number="STU001",
        username="new_student",
        password="StrongPassword123!",
        personal_mail_id="attacker@example.com",
    )

    with pytest.raises(HTTPException) as exc:
        auth_router.register_user(signup, None, db)
    assert exc.value.status_code == 400
    assert "official email" in exc.value.detail.lower()
    assert db.query(UserProfile).filter_by(username="new_student").first() is None


def test_user_cannot_change_verified_email_without_admin_review(db, student_records):
    student, _ = student_records
    with pytest.raises(HTTPException) as exc:
        auth_router.update_profile(
            UserUpdate(personal_mail_id="new-address@example.com"),
            student,
            db,
        )
    assert exc.value.status_code == 400
    assert student.personal_mail_id == "student@test.edu"


@pytest.mark.parametrize("field,value", [("is_suspended", True), ("is_deleted", True)])
def test_protected_dependency_rejects_unavailable_accounts(db, student_records, monkeypatch, field, value):
    student, _ = student_records
    setattr(student, field, value)
    db.commit()
    monkeypatch.setattr("dependencies.decode_access_token", lambda token: {"sub": "STU001"})
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="test-token")

    with pytest.raises(HTTPException) as exc:
        get_current_user(credentials, db)
    assert exc.value.status_code == 401


def test_order_reservation_is_committed_as_reserved(db, student_records, monkeypatch):
    buyer, seller = student_records
    product = Product(
        seller_register_number=seller.register_number,
        title="Used textbook",
        description="Good condition",
        price=100,
        product_status=ProductStatus.AVAILABLE,
    )
    db.add(product)
    db.commit()
    monkeypatch.setattr(orders_router, "create_notification", lambda **kwargs: None)

    created = orders_router.create_order(
        orders_router.OrderCreate(product_id=product.id),
        buyer,
        db,
    )
    db.refresh(product)
    assert created["order_status"] == OrderStatus.PENDING
    assert product.product_status == ProductStatus.RESERVED


def test_admin_status_schemas_match_model_states():
    assert AdminProductStatusUpdate(product_status="DELETED")
    with pytest.raises(ValidationError):
        AdminProductStatusUpdate(product_status="REMOVED")
    with pytest.raises(ValidationError):
        AdminOrderStatusOverride(order_status="IN_DELIVERY", reason="test override")


def test_product_price_must_be_positive():
    with pytest.raises(ValidationError):
        ProductCreate(title="Invalid listing", price=0)
    with pytest.raises(ValidationError):
        ProductCreate(title="Invalid listing", price=-1)


def test_delivery_otp_generation_never_returns_the_code(db, student_records, monkeypatch):
    _, seller = student_records
    order = Order(
        product_id=1,
        buyer_register_number="STU001",
        seller_register_number="STU002",
        order_status=OrderStatus.CONFIRMED,
    )
    product = Product(
        seller_register_number=seller.register_number,
        title="Notebook",
        price=10,
        product_status=ProductStatus.RESERVED,
    )
    db.add(product)
    db.commit()
    order.product_id = product.id
    db.add(order)
    db.commit()
    fake_redis = FakeRedis()
    monkeypatch.setattr(otp_router, "redis_client", fake_redis)

    response = otp_router.generate_otp(
        otp_router.OTPGenerate(orderId=order.id),
        seller,
        db,
    )
    assert response.get("generated") is True
    assert "otp" not in response
    assert fake_redis.get(f"delivery_otp:{order.id}") is not None


def test_upload_rejects_spoofed_image_content_type():
    upload = UploadFile(filename="fake.png", file=BytesIO(b"<html>not an image</html>"), headers={"content-type": "image/png"})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_router.read_validated_image(upload))
    assert exc.value.status_code == 400


def test_upload_accepts_real_png_signature():
    png_header = b"\x89PNG\r\n\x1a\n" + b"test-data"
    upload = UploadFile(filename="image.png", file=BytesIO(png_header), headers={"content-type": "image/png"})
    result = asyncio.run(upload_router.read_validated_image(upload))
    assert result == png_header


def test_strict_rate_limit_fails_closed_when_redis_is_unavailable(monkeypatch):
    import middleware.rate_limit as rate_limit_module

    class BrokenRedis:
        def pipeline(self, transaction=True):
            raise RuntimeError("Redis unavailable")

    monkeypatch.setattr(rate_limit_module, "_get_redis", lambda: BrokenRedis())
    dependency = rate_limit_module.rate_limit_strict(5, 60)
    request = SimpleNamespace(
        url=SimpleNamespace(path="/api/auth/login"),
        headers={},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(dependency(request))
    assert exc.value.status_code == 503

def test_registration_password_policy_is_enforced_by_api():
    valid = UserSignup(
        register_number="STU001",
        username="abc",
        password="StrongPassword123!",
        personal_mail_id="student@test.edu",
    )
    assert valid.username == "abc"

    with pytest.raises(ValidationError):
        UserSignup(
            register_number="STU001",
            username="abc",
            password="weak",
            personal_mail_id="student@test.edu",
        )

    with pytest.raises(ValidationError):
        UserSignup(
            register_number="STU001",
            username="abc",
            password="StrongPassword123!" + ("a" * 80),
            personal_mail_id="student@test.edu",
        )


def test_profile_username_policy_matches_registration():
    assert UserUpdate(username="abc").username == "abc"
    with pytest.raises(ValidationError):
        UserUpdate(username="user with spaces")
    with pytest.raises(ValidationError):
        UserUpdate(username="x")
def test_confirmed_order_cannot_move_back_to_pending(db, student_records, monkeypatch):
    buyer, seller = student_records
    product = Product(
        seller_register_number=seller.register_number,
        title="Reserved item",
        price=100,
        product_status=ProductStatus.RESERVED,
    )
    db.add(product)
    db.commit()
    order = Order(
        product_id=product.id,
        buyer_register_number=buyer.register_number,
        seller_register_number=seller.register_number,
        order_status=OrderStatus.CONFIRMED,
    )
    db.add(order)
    db.commit()

    with pytest.raises(HTTPException) as exc:
        orders_router.update_order_status(
            order.id,
            orders_router.OrderStatusUpdate(status="PENDING"),
            seller,
            db,
        )
    assert exc.value.status_code == 400


def test_cancelling_order_does_not_resurrect_sold_out_product(db, student_records, monkeypatch):
    buyer, seller = student_records
    product = Product(
        seller_register_number=seller.register_number,
        title="Previously sold item",
        price=100,
        product_status=ProductStatus.SOLD_OUT,
    )
    db.add(product)
    db.commit()
    order = Order(
        product_id=product.id,
        buyer_register_number=buyer.register_number,
        seller_register_number=seller.register_number,
        order_status=OrderStatus.CONFIRMED,
    )
    db.add(order)
    db.commit()
    monkeypatch.setattr(orders_router, "create_notification", lambda **kwargs: None)

    orders_router.update_order_status(
        order.id,
        orders_router.OrderStatusUpdate(status="CANCELLED", reason="Test cancellation"),
        buyer,
        db,
    )
    db.refresh(product)
    assert product.product_status == ProductStatus.SOLD_OUT
