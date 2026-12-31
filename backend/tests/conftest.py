import os
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

# Thiết lập biến môi trường cấu hình JWT & DB để chạy kiểm thử
os.environ["SECRET_KEY"] = "super-secret-test-key-must-be-32-bytes-long-for-jwt-hs256!"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
# Keep DTO URL expectations independent of a developer's local object-store settings.
os.environ["MINIO_BUCKET"] = "product-images"
os.environ["MINIO_ENDPOINT"] = "localhost:9000"
os.environ["MINIO_ACCESS_KEY"] = "test-minio-access-key"
os.environ["MINIO_SECRET_KEY"] = "test-minio-secret-key"
os.environ["MINIO_EXTERNAL_URL"] = ""
# A developer's real try-on engine setup (backend/.env) must not leak into tests.
# Never let a test reach the real try-on app.
os.environ["VTON_FASHN_URL"] = "http://fashn.invalid/fashn-vton-1-5"
os.environ["VTON_HF_TOKEN"] = ""
# A developer's sandbox key must not leak into tests: without one, nothing calls Stripe.
os.environ["STRIPE_SECRET_KEY"] = ""
os.environ["STRIPE_WEBHOOK_SECRET"] = ""
os.environ["STOREFRONT_URL"] = "http://localhost:3000"
# backend/.env points at a developer's running shop, whose worker runs every job tests queue.
# Only CI brings a disposable Redis of its own.
if os.environ.get("GITHUB_ACTIONS") != "true":
    os.environ["REDIS_URL"] = "memory://"
    os.environ["EMAILS_ENABLED"] = "false"

# Import các thành phần của ứng dụng sau khi đã thiết lập biến môi trường
from app.core.database import Base, get_db
from app.features.users.model import User
from app.integrations.storage import get_product_storage
from app.integrations.stripe_checkout import get_payment_gateway
from app.main import app
from tests.order_helpers import FakeStripe

# Sử dụng database sqlite tạm thời cho test
SQLALCHEMY_DATABASE_URL = "sqlite:///./test.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)


@event.listens_for(engine, "connect")
def configure_sqlite_transactions(dbapi_connection, _connection_record):
    dbapi_connection.isolation_level = None


@event.listens_for(engine, "begin")
def begin_sqlite_transaction(connection):
    connection.exec_driver_sql("BEGIN")


TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(scope="session", autouse=True)
def setup_db():
    # Tạo bảng dữ liệu mới cho quá trình test
    Base.metadata.create_all(bind=engine)
    yield
    # Xóa bảng dữ liệu sau khi kết thúc session test
    Base.metadata.drop_all(bind=engine)
    if os.path.exists("./test.db"):
        try:
            os.remove("./test.db")
        except PermissionError:
            pass


@pytest.fixture
def db_session():
    from app.features.dashboard.service import invalidate_dashboard_cache
    from app.features.products.service import invalidate_catalog_cache

    invalidate_dashboard_cache()
    invalidate_catalog_cache()

    connection = engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    yield session

    session.close()
    if transaction.is_active:
        transaction.rollback()
    connection.close()
    invalidate_dashboard_cache()
    invalidate_catalog_cache()


@pytest.fixture
def product_storage():
    class FakeProductStorage:
        def __init__(self):
            self.ensure_bucket_calls = 0
            self.put_objects = []
            self.put_payloads = []
            self.content_types = []
            self.deleted = []
            self.written_at = {}

        def ensure_bucket(self):
            self.ensure_bucket_calls += 1

        def put(self, object_name, stream, content_type):
            self.put_objects.append(object_name)
            self.put_payloads.append(stream.read())
            self.content_types.append(content_type)
            self.written_at[object_name] = datetime.now(timezone.utc).replace(
                tzinfo=None
            )

        def list_older(self, prefix, cutoff):
            return [
                name
                for name, written_at in self.written_at.items()
                if name.startswith(prefix)
                and written_at < cutoff
                and name not in self.deleted
            ]

        def get(self, object_name):
            if object_name not in self.put_objects:
                raise KeyError(object_name)
            return self.put_payloads[
                len(self.put_objects) - 1 - self.put_objects[::-1].index(object_name)
            ]

        def delete(self, object_name):
            self.deleted.append(object_name)

        def public_url(self, object_name):
            return f"https://images.example.test/{object_name}"

    return FakeProductStorage()


@pytest.fixture
def fake_stripe():
    return FakeStripe()


@pytest.fixture
def client(db_session, product_storage, fake_stripe):
    # Ghi đè database dependency để sử dụng Database Test Session
    def override_get_db():
        try:
            yield db_session
            db_session.commit()
        except Exception:
            db_session.rollback()
            raise

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_product_storage] = lambda: product_storage
    app.dependency_overrides[get_payment_gateway] = lambda: fake_stripe
    app.state.product_storage = product_storage
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def mock_admin_auth(client, db_session):
    # Fixture dùng để giả lập quyền Admin đã đăng nhập thành công
    existing = db_session.query(User).filter(User.id == 999).first()
    if not existing:
        mock_admin = User(
            id=999,
            username="admin_test",
            email="admin@test.com",
            password_hash="mock_hash",
            role="admin",
            first_name="Admin",
            last_name="Test",
        )
        db_session.add(mock_admin)
        db_session.commit()
        db_session.refresh(mock_admin)
    else:
        mock_admin = existing

    from app.core.security import get_current_admin, get_current_user_optional

    app.dependency_overrides[get_current_admin] = lambda: mock_admin
    app.dependency_overrides[get_current_user_optional] = lambda: mock_admin
    yield mock_admin
    if get_current_admin in app.dependency_overrides:
        del app.dependency_overrides[get_current_admin]
    if get_current_user_optional in app.dependency_overrides:
        del app.dependency_overrides[get_current_user_optional]


@pytest.fixture
def mock_user_auth(client, db_session):
    # Fixture giả lập tài khoản khách hàng (Customer) bình thường đã đăng nhập
    existing = db_session.query(User).filter(User.id == 123).first()
    if not existing:
        mock_user = User(
            id=123,
            username="customer_test",
            email="customer@test.com",
            password_hash="mock_hash",
            role="customer",
            first_name="Customer",
            last_name="Test",
        )
        db_session.add(mock_user)
        db_session.commit()
        db_session.refresh(mock_user)
    else:
        mock_user = existing

    from app.core.security import get_current_user, get_current_user_optional

    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[get_current_user_optional] = lambda: mock_user
    yield mock_user
    if get_current_user in app.dependency_overrides:
        del app.dependency_overrides[get_current_user]
    if get_current_user_optional in app.dependency_overrides:
        del app.dependency_overrides[get_current_user_optional]


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Rate-limit counters live in process memory; keep tests independent of each other."""
    from app.core.rate_limiter import limiter

    limiter.reset()
    yield
