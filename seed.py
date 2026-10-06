# seed.py
import secrets

from database import engine, SessionLocal
from models import Base, GatewayAPIKey, User, hash_api_key

# Create the database tables
Base.metadata.create_all(bind=engine)

db = SessionLocal()

try:
    user = db.query(User).filter(User.email == "test@gateway.dev").first()
    if not user:
        user = User(email="test@gateway.dev")
        db.add(user)
        db.flush()

    raw_test_key = "gw-" + secrets.token_hex(32)
    test_key = GatewayAPIKey(
        hashed_key=hash_api_key(raw_test_key),
        label="My First Gateway Key",
        user_id=user.id,
        token_balance=100000,
        is_active=True,
    )
    db.add(test_key)
    db.commit()
    print("Success! Save this new gateway API key; it will not be shown again:")
    print(raw_test_key)
finally:
    db.close()