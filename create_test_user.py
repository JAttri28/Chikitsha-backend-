import os

from app.database.session import SessionLocal
from app.models.user import User, UserRole
from app.core.security import hash_password

db = SessionLocal()
test_phone = os.environ.get("TEST_USER_PHONE")
test_password = os.environ.get("TEST_USER_PASSWORD")

if not test_phone or not test_password:
    raise RuntimeError(
        "Set TEST_USER_PHONE and TEST_USER_PASSWORD before creating a test user"
    )

try:
    existing_user = db.query(User).filter(
        User.phone == test_phone
    ).first()

    if existing_user:
        print("Test user already exists.")

    else:
        user = User(
            full_name="Test ASHA Worker",
            phone=test_phone,
            password_hash=hash_password(test_password),
            role=UserRole.ASHA,
            is_active=True,
            preferred_language="en"
        )

        db.add(user)
        db.commit()

        print("Test user created successfully!")

finally:
    db.close()
