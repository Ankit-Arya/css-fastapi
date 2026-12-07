import os
import json
import shutil
import threading
from fastapi import UploadFile
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import logging
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv()
logger = logging.getLogger(__name__)

DB_URI = os.getenv("MONGO_URI")

# ASYNC DB CLIENT
worker_client = AsyncIOMotorClient(
    DB_URI,
    tls=False
)

worker_db = worker_client["user_auth_db"]
worker_notices_collection = worker_db["notices"]




parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# STATUS_FILE = os.path.join(parent_dir, "status_store.json")
# _status_lock = threading.Lock()   # 🔒 global lock for JSON file


async def save_file_locally(execution_id: str, file: UploadFile) -> str:
    path = os.path.join(parent_dir, f"temp_files/{execution_id}_{file.filename}")
    with open(path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    return path


async def update_status(
    execution_id: str,
    step_name: str,
    status: str,
    message: str = ""
):
    """Atomically update execution status and its steps in MongoDB."""

    now = datetime.now(ZoneInfo("Asia/Kolkata"))

    new_step = {
        "name": step_name,
        "status": status,
        "message": message,
        "updated_at": now
    }

    try:
        result = await worker_notices_collection.update_one(
            {"executionId": execution_id},
            [
                {
                    "$set": {
                        "current_status": status,
                        "steps": {
                            "$concatArrays": [
                                {
                                    "$filter": {
                                        "input": {
                                            "$ifNull": ["$steps", []]
                                        },
                                        "as": "step",
                                        "cond": {
                                            "$ne": [
                                                "$$step.name",
                                                step_name
                                            ]
                                        }
                                    }
                                },
                                [new_step]
                            ]
                        },
                        "updated_at": now
                    }
                }
            ]
        )

        if result.matched_count == 0:
            logger.warning(
                "No notice found for execution_id: %s",
                execution_id
            )
            return False

        return True

    except Exception:
        logger.exception(
            "Error updating status for execution_id: %s",
            execution_id
        )
        return False


async def get_status(execution_id: str) -> dict:

    try:
        notice = await worker_notices_collection.find_one(
            {"executionId": execution_id},
            {
                "_id": 0,
                "current_status": 1,
                "steps": 1
            }
        )

        if not notice:
            return {
                "current_status": "Unknown",
                "steps": []
            }

        return {
            "current_status": notice.get("current_status", "Unknown"),
            "steps": notice.get("steps", [])
        }

    except Exception:
        logger.exception(
            "Error fetching status for execution_id: %s",
            execution_id
        )

        return {
            "current_status": "Unknown",
            "steps": []
        }