import bcrypt
import jwt
from datetime import datetime, timedelta
import os
from dotenv import load_dotenv

load_dotenv()  # Load environment variables from .env file
SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = os.getenv("ALGORITHM")

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())

def create_access_token(email: str) -> str:
    expire = datetime.utcnow() + timedelta(hours=2)
    payload = {"sub": email, "exp": expire}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

async def register_user(user_data, users_collection):
    # Restrict to @dmrc.org emails
    if not user_data.email.endswith("@dmrc.org"):
        return None  # invalid domain
    
    # Check if the user already exists
    existing_user = await users_collection.find_one({"email": user_data.email})
    if existing_user:
        return None  # User already exists

    # Hash the password
    hashed_password = hash_password(user_data.password)

    # Prepare user document
    new_user = {
        "email": user_data.email,
        "password": hashed_password,
        "line_no": user_data.line_no,
        "userType": user_data. userType,
        "is_Active": True,
        "created_at": datetime.utcnow()
    }

    # Insert user into the database
    await users_collection.insert_one(new_user)

    return True  # Indicate success


async def authenticate_user(email: str, password: str, users_collection):

    # 1. Find user
    user = await users_collection.find_one({"email": email})

    # 2. Check whether user exists
    if not user:
        return False

    # 3. Check whether account is active
    if not user.get("is_active", False):
        return False

    # 4. Verify password
    if not verify_password(password, user.get("password", "")):
        return False

    return True

async def update_user_password(userid, new_password: str, users_collection):
    new_hashed_password = hash_password(new_password)
    result = await users_collection.update_one(
            {"_id": userid},
            {
                "$set": {
                    "password": new_hashed_password
                }
            }
        )
    
    return result.matched_count > 0