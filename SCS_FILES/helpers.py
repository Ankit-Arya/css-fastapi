import os
import json
import shutil
import threading
from fastapi import UploadFile
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


from motor.motor_asyncio import AsyncIOMotorClient

worker_client = AsyncIOMotorClient(
    "mongodb://localhost:27017",
    tls=False,
)

worker_db = worker_client["user_auth_db"]
worker_notices_collection = worker_db["notices"]




parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

STATUS_FILE = os.path.join(parent_dir, "status_store.json")
_status_lock = threading.Lock()   # 🔒 global lock for JSON file


async def save_file_locally(execution_id: str, file: UploadFile) -> str:
    path = os.path.join(parent_dir, f"temp_files/{execution_id}_{file.filename}")
    with open(path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    return path


async def update_status(execution_id: str, step_name: str, status: str, message: str = ""):
    """Thread-safe status update for a given execution_id."""
    #update the status in the mongo db also:

    try:
        result = await worker_notices_collection.update_one(
            {"executionId": execution_id},
            {
                "$set": {
                    "current_status": status
                }
            }
        )

        if result.matched_count == 0:
            print(f"No notice found for execution_id: {execution_id}")
        else:
            print(f"Status updated to {status} for {execution_id}")

    except Exception as e:
        print(f"Error updating status: {e}")

    finally:
        with _status_lock:
            # Read existing statuses safely
            if os.path.exists(STATUS_FILE):
                try:
                    with open(STATUS_FILE, "r") as f:
                        statuses = json.load(f)
                except json.JSONDecodeError:
                    # If file got corrupted mid-write, reset it
                    statuses = {}
            else:
                statuses = {}

            steps = statuses.get(execution_id, [])

            # Remove any existing step with same name
            steps = [step for step in steps if step["name"] != step_name]

            # Add updated step
            steps.append({
                "name": step_name,
                "status": status,
                "message": message
            })

            statuses[execution_id] = steps

            # Write atomically: write to temp then replace
            tmp_file = STATUS_FILE + ".tmp"
            with open(tmp_file, "w") as f:
                json.dump(statuses, f, indent=2)
            os.replace(tmp_file, STATUS_FILE)   # atomic replace


def get_status(execution_id: str) -> dict:
    """Thread-safe status read for a given execution_id."""
    with _status_lock:
        if os.path.exists(STATUS_FILE):
            try:
                with open(STATUS_FILE, "r") as f:
                    statuses = json.load(f)
                    return {"steps": statuses.get(execution_id, [])}
            except json.JSONDecodeError:
                return {"steps": []}
        return {"steps": []}
