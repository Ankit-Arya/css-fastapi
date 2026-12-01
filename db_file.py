from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorGridFSBucket
import motor.motor_asyncio
import os
from dotenv import load_dotenv

load_dotenv()

SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = os.getenv("ALGORITHM")

DB_URI = os.getenv("MONGO_URI")

# ASYNC DB CLIENT
client = AsyncIOMotorClient(
    DB_URI,
    tls=False
)

# DATABASE
db = client["user_auth_db"]

# COLLECTIONS
users_collection = db["users"]
notices_collection = db["notices"]

# GRIDFS
fs = motor.motor_asyncio.AsyncIOMotorGridFSBucket(db)

async def check_connection(): 
    try: 
        # Ping the server 
        await client.admin.command("ping") 
        print("✅ Database connected successfully!") 
    except Exception as e: 
        print("❌ Database connection failed:", e)
    # Print the users collection reference 
    print("Users collection object:", users_collection)