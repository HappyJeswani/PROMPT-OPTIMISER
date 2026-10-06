# seed_db.py
# ---------------------------------------------------------------
# Run this script ONCE to:
#   1. Create the database tables (the gateway.db file)
#   2. Insert a test user
#   3. Generate and insert a test API key
#
# Run it with:
#   .\venv\Scripts\python seed_db.py
# ---------------------------------------------------------------

import secrets
from database import engine, SessionLocal
from models import Base, User, GatewayAPIKey, hash_api_key

# Step 1: Create all tables defined in models.py
# This reads our class definitions and creates the actual SQL tables.
# Safe to run multiple times — it won't delete existing data.
print("Creating database tables...")
Base.metadata.create_all(bind=engine)
print("  Done. Tables created (or already existed).")

# Step 2: Open a session (open the filing cabinet drawer)
db = SessionLocal()

try:
    # Step 3: Check if our test user already exists
    existing_user = db.query(User).filter(User.email == "test@gateway.dev").first()

    if existing_user:
        print(f"\nTest user already exists: {existing_user}")
        print("Skipping seed. Delete gateway.db to start fresh.")
    else:
        # Step 4: Create a test user
        test_user = User(email="test@gateway.dev")
        db.add(test_user)
        db.flush()  # flush assigns an ID without committing — we need the ID next
        print(f"\nCreated user: {test_user}")

        # Step 5: Generate a cryptographically random API key
        # secrets.token_hex(32) creates a 64-character random hex string
        # This is WAY harder to guess than a password — there are 2^256 possibilities
        raw_key = "gw-" + secrets.token_hex(32)

        # Step 6: Hash it and store only the hash
        hashed = hash_api_key(raw_key)

        test_key = GatewayAPIKey(
            user_id=test_user.id,
            hashed_key=hashed,
            token_balance=100_000,
            label="Test Key",
        )
        db.add(test_key)
        db.commit()  # commit = permanently save everything

        print(f"Created API key record: {test_key}")
        print("\n" + "=" * 60)
        print("YOUR TEST API KEY (save this — it won't be shown again!):")
        print(f"\n  {raw_key}\n")
        print("=" * 60)
        print("\nUse this key in the x-api-key header when testing.")

finally:
    db.close()
