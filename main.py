from datetime import datetime
import json
import signal
from typing import Optional
from fastapi import FastAPI, File, Form, HTTPException, Depends, UploadFile, APIRouter, status
from models.request_models import UserSignUp, UserLogin, TokenResponse, ChangePassword
from services.auth_service import register_user, authenticate_user, create_access_token, verify_password, update_user_password
import certifi
from fastapi.middleware.cors import CORSMiddleware
from db_file import users_collection, notices_collection, fs, check_connection, SECRET_KEY, ALGORITHM


from fastapi import FastAPI, UploadFile, Form, BackgroundTasks
from fastapi.responses import FileResponse
from helpers import save_file_locally, update_status, get_status
from worker import process_file, job_registry,process_fileL1, process_fileL34, process_fileL5, process_fileL7, process_fileL342
import os
from fastapi.responses import StreamingResponse
from bson import ObjectId
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from dotenv import load_dotenv
import mimetypes

load_dotenv()  # Load environment variables from .env file

app = FastAPI()

# Check DB connection at startup
@app.on_event("startup")
async def startup_event():
    await check_connection()
    await notices_collection.create_index(
        "executionId",
        unique=True
    )

# Ensure temp_files directory exists
os.makedirs("temp_files", exist_ok=True)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # or ["*"] for testing
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)




oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/login")  # Disable auto error to handle it manually
async def get_current_user(
    token: str = Depends(oauth2_scheme)
):
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

        email = payload.get("sub")

        if not email:
            raise HTTPException(
                status_code=401,
                detail="Invalid token"
            )

    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )

    user = await users_collection.find_one({
        "email": email
    })

    if not user:
        raise HTTPException(
            status_code=401,
            detail="User not found"
        )

    if not user.get("is_active", True):
        raise HTTPException(
            status_code=403,
            detail="User account is disabled"
        )

    return user



async def get_admin_user(
    user: dict = Depends(get_current_user)
):
    if user.get("userType") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )

    return user


# ---------------- LOGIN ----------------
@app.post("/login", response_model=TokenResponse)
async def login(user: UserLogin):
    auth_success = await authenticate_user(
        user.email,
        user.password,
        users_collection
    )

    if not auth_success:
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password."
        )

    token = create_access_token(user.email)

    return {
        "access_token": token,
        "token_type": "bearer"
    }


protected_router = APIRouter(
    dependencies=[Depends(get_current_user)]
)


# ---------------- SIGNUP ----------------
@protected_router.post("/signup")
async def signup(
    user: UserSignUp,
    curr_user: dict = Depends(get_admin_user)
):

    if user.userType.lower() == "admin":
        raise HTTPException(
            status_code=403,
            detail="You are not authorized to create an admin."
        )

    success = await register_user(user, users_collection)

    if not success:
        raise HTTPException(
            status_code=400,
            detail="Email already registered or invalid domain."
        )

    return {"message": "Sign up successful."}


@protected_router.get("/lines")
def get_dmrc_lines(curr_user: dict = Depends(get_current_user)):
    lines = [
        "Red", "Yellow", "Blue", "Green", "Violet",
        "Pink", "Magenta", "Grey", "Orange",
        "Aqua"
    ]
    if curr_user["userType"].lower() == "admin":
        return lines
    curr_line = curr_user["line_no"]
    if curr_line == "L-1":
        return ["Red"]
    elif curr_line == "L-2":
        return ["Yellow"]
    elif curr_line == "L-34":
        return ["Blue"]
    elif curr_line == "L-5":
        return ["Green"]
    elif curr_line == "L-6":
        return ["Violet"]
    elif curr_line == "L-7":
        return ["Pink"]
    elif curr_line == "L-8":
        return ["Magenta"]
    elif curr_line == "L-9":
        return ["Grey"]
    elif curr_line == "AEL":
        return ["Orange"]
    elif curr_line == "Aqua":
        return ["Aqua"]

    

@protected_router.post("/simulate")
async def simulate(
    background_tasks: BackgroundTasks,
    execution_id: str = Form(...),
    file: UploadFile = File(...),
    user_id: str = Form(""),
    user_name: str = Form(""),
    user_email: str = Form(""),
    stepping_back: Optional[str] = Form(None),
    timetable_type: str = Form("large"),  # 🆕 new field from frontend,
    duty_hours: Optional[str] = Form(""),
    driving_hours: Optional[str] = Form(""),
    continuous_drive: Optional[str] = Form(""),
    short_break: Optional[str] = Form(""),
    long_break: Optional[str] = Form(""),
    gap_percent: Optional[str] = Form("")

):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        return {
            "message": "Please upload only valid .xlsx Time Table file.",
            "execution_id": None
        }

    matching_exec_id = [
        key
        for key, value in job_registry.items()
        if value.get("line_no") == "1" and value.get("status") == "running"
    ]

    if matching_exec_id:
        return {
            "message": "A Line 1 time table is already running, please upload new after its completion.",
            "execution_id": ""
        }
    
    
    # Just for testing, print the incoming data
    print(f"execution_id={execution_id}")
    print(f"user_id={user_id}, user_name={user_name}, user_email={user_email}")
    print(f"file name={file.filename}")
    print(f"stepping_back={stepping_back}")
    print(f"timetable_type={timetable_type}")  # 🆕 log the new field

    # ✅ Parse stepping_back JSON if provided
    parsed_stepping_back = []
    if stepping_back:
        try:
            parsed_stepping_back = json.loads(stepping_back)
        except Exception as e:
            print("Failed to parse stepping_back JSON:", e)
    # Save uploaded file into MongoDB GridFS
    file_id = await fs.upload_from_stream(
        filename=file.filename,
        source=file.file,
        metadata={
            "uploaded_by": user_name or user_email or user_id or "Unknown",
            "execution_id": execution_id,
            "content_type": file.content_type,
            "timetable_type": timetable_type,  # 🆕 Save it as metadata too

        }
    )
    # ✅ Reset file pointer before reusing
    file.file.seek(0)
    # Determine initiatedBy using whichever field is available
    initiated_by = user_name or user_email or user_id or "Unknown"
    SOP_PARAMETERS = json.loads(os.getenv(f"PARAMETERS_LINE1"))

    # Save notice entry in MongoDB
    notice = {
        "executionId": execution_id,
        "initiatedBy": initiated_by,
        "line_no": "L-1",
        "timestamp": datetime.now(),
        "file_id": str(file_id),
        "file_name": file.filename,
        "timetable_type": timetable_type,
        "duty_hours": duty_hours or SOP_PARAMETERS["duty_hours"],
        "driving_hours": driving_hours or SOP_PARAMETERS["driving_hours"],
        "continuous_drive": continuous_drive or SOP_PARAMETERS["continuous_drive"],
        "long_break": long_break or SOP_PARAMETERS["long_break"],
        "short_break": short_break or SOP_PARAMETERS["short_break"],
        "gap_percent": gap_percent or SOP_PARAMETERS["gap_percent"],
        "sbc_1_start": parsed_stepping_back["SBC1"]["start"],
        "sbc_1_end": parsed_stepping_back["SBC1"]["end"],
        "sbc_2_start": parsed_stepping_back["SBC2"]["start"],
        "sbc_2_end": parsed_stepping_back["SBC2"]["end"]
    }
    await notices_collection.insert_one(notice)
       
    # Save uploaded file
    saved_path = await save_file_locally(execution_id, file)

    # Start background processing
    background_tasks.add_task(
        process_fileL1, execution_id, saved_path, user_id, user_name,user_email, parsed_stepping_back, timetable_type
    )

    return {"message": "File received. Processing started.", "execution_id": execution_id}

@protected_router.post("/simulateL34")
async def simulateL34(
    background_tasks: BackgroundTasks,
    execution_id: str = Form(...),
    file: UploadFile = File(...),
    user_id: str = Form(""),
    user_name: str = Form(""),
    user_email: str = Form(""),
    stepping_back: Optional[str] = Form(None),
    timetable_type: str = Form("large")  # 🆕 new field from frontend

):
    # Just for testing, print the incoming data
    print(f"execution_id={execution_id}")
    print(f"user_id={user_id}, user_name={user_name}, user_email={user_email}")
    print(f"file name={file.filename}")
    print(f"stepping_back={stepping_back}")
    print(f"timetable_type={timetable_type}")  # 🆕 log the new field

    # ✅ Parse stepping_back JSON if provided
    parsed_stepping_back = []
    if stepping_back:
        try:
            parsed_stepping_back = json.loads(stepping_back)
        except Exception as e:
            print("Failed to parse stepping_back JSON:", e)
    # Save uploaded file into MongoDB GridFS
    file_id = await fs.upload_from_stream(
        filename=file.filename,
        source=file.file,
        metadata={
            "uploaded_by": user_name or user_email or user_id or "Unknown",
            "execution_id": execution_id,
            "content_type": file.content_type,
            "timetable_type": timetable_type,  # 🆕 Save it as metadata too

        }
    )
    # ✅ Reset file pointer before reusing
    file.file.seek(0)
    # Determine initiatedBy using whichever field is available
    initiated_by = user_name or user_email or user_id or "Unknown"

    # Save notice entry in MongoDB
    notice = {
        "executionId": execution_id,
        "initiatedBy": initiated_by,
        "timestamp": datetime.now(),
        "file_id": str(file_id),
        "file_name": file.filename,
        "timetable_type": timetable_type
    }
    await notices_collection.insert_one(notice)        
    # Save uploaded file
    saved_path = await save_file_locally(execution_id, file)

    # Start background processing
    background_tasks.add_task(
        process_fileL34, execution_id, saved_path, user_id, user_name,user_email, parsed_stepping_back,timetable_type  
    )

    return {"message": "File received. Processing started.", "execution_id": execution_id}


@protected_router.post("/simulateL342")
async def simulateL342(
    background_tasks: BackgroundTasks,
    execution_id: str = Form(...),
    file: UploadFile = File(...),
    user_id: str = Form(""),
    user_name: str = Form(""),
    user_email: str = Form(""),
    stepping_back: Optional[str] = Form(None),
    timetable_type: str = Form("large")  # 🆕 new field from frontend

):
    # Just for testing, print the incoming data
    print(f"execution_id={execution_id}")
    print(f"user_id={user_id}, user_name={user_name}, user_email={user_email}")
    print(f"file name={file.filename}")
    print(f"stepping_back={stepping_back}")
    print(f"timetable_type={timetable_type}")  # 🆕 log the new field

    # ✅ Parse stepping_back JSON if provided
    parsed_stepping_back = []
    if stepping_back:
        try:
            parsed_stepping_back = json.loads(stepping_back)
        except Exception as e:
            print("Failed to parse stepping_back JSON:", e)
    # Save uploaded file into MongoDB GridFS
    file_id = await fs.upload_from_stream(
        filename=file.filename,
        source=file.file,
        metadata={
            "uploaded_by": user_name or user_email or user_id or "Unknown",
            "execution_id": execution_id,
            "content_type": file.content_type,
            "timetable_type": timetable_type,  # 🆕 Save it as metadata too

        }
    )
    # ✅ Reset file pointer before reusing
    file.file.seek(0)
    # Determine initiatedBy using whichever field is available
    initiated_by = user_name or user_email or user_id or "Unknown"

    # Save notice entry in MongoDB
    notice = {
        "executionId": execution_id,
        "initiatedBy": initiated_by,
        "timestamp": datetime.now(),
        "file_id": str(file_id),
        "file_name": file.filename,
        "timetable_type": timetable_type
    }
    await notices_collection.insert_one(notice)        
    # Save uploaded file
    saved_path = await save_file_locally(execution_id, file)

    # Start background processing
    background_tasks.add_task(
        process_fileL342, execution_id, saved_path, user_id, user_name,user_email, parsed_stepping_back,timetable_type  
    )

    return {"message": "File received. Processing started.", "execution_id": execution_id}


@protected_router.post("/simulateL7")
async def simulateL7(
    background_tasks: BackgroundTasks,
    execution_id: str = Form(...),
    file: UploadFile = File(...),
    user_id: str = Form(""),
    user_name: str = Form(""),
    user_email: str = Form(""),
    stepping_back: Optional[str] = Form(None),
    timetable_type: str = Form("large")  # 🆕 new field from frontend

):
    # Just for testing, print the incoming data
    print(f"execution_id={execution_id}")
    print(f"user_id={user_id}, user_name={user_name}, user_email={user_email}")
    print(f"file name={file.filename}")
    print(f"stepping_back={stepping_back}")
    print(f"timetable_type={timetable_type}")  # 🆕 log the new field

    # ✅ Parse stepping_back JSON if provided
    parsed_stepping_back = []
    if stepping_back:
        try:
            parsed_stepping_back = json.loads(stepping_back)
        except Exception as e:
            print("Failed to parse stepping_back JSON:", e)
    # Save uploaded file into MongoDB GridFS
    file_id = await fs.upload_from_stream(
        filename=file.filename,
        source=file.file,
        metadata={
            "uploaded_by": user_name or user_email or user_id or "Unknown",
            "execution_id": execution_id,
            "content_type": file.content_type,
            "timetable_type": timetable_type,  # 🆕 Save it as metadata too

        }
    )
    # ✅ Reset file pointer before reusing
    file.file.seek(0)
    # Determine initiatedBy using whichever field is available
    initiated_by = user_name or user_email or user_id or "Unknown"

    # Save notice entry in MongoDB
    notice = {
        "executionId": execution_id,
        "initiatedBy": initiated_by,
        "timestamp": datetime.now(),
        "file_id": str(file_id),
        "file_name": file.filename,
        "timetable_type": timetable_type
    }
    await notices_collection.insert_one(notice)        
    # Save uploaded file
    saved_path = await save_file_locally(execution_id, file)

    # Start background processing
    background_tasks.add_task(
        process_fileL7, execution_id, saved_path, user_id, user_name,user_email, parsed_stepping_back,timetable_type  
    )

    return {"message": "File received. Processing started.", "execution_id": execution_id}


# @protected_router.post("/simulateL5")
# async def simulateL5(
#     background_tasks: BackgroundTasks,
#     execution_id: str = Form(...),
#     file: UploadFile = File(...),
#     user_id: str = Form(""),
#     user_name: str = Form(""),
#     user_email: str = Form(""),
#     stepping_back: Optional[str] = Form(None),
#     timetable_type: str = Form("large")  # 🆕 new field from frontend

# ):
#     # Just for testing, print the incoming data
#     print(f"execution_id={execution_id}")
#     print(f"user_id={user_id}, user_name={user_name}, user_email={user_email}")
#     print(f"file name={file.filename}")
#     print(f"stepping_back={stepping_back}")
#     print(f"timetable_type={timetable_type}")  # 🆕 log the new field

#     # ✅ Parse stepping_back JSON if provided
#     parsed_stepping_back = []
#     if stepping_back:
#         try:
#             parsed_stepping_back = json.loads(stepping_back)
#         except Exception as e:
#             print("Failed to parse stepping_back JSON:", e)
#     # Save uploaded file into MongoDB GridFS
#     file_id = await fs.upload_from_stream(
#         filename=file.filename,
#         source=file.file,
#         metadata={
#             "uploaded_by": user_name or user_email or user_id or "Unknown",
#             "execution_id": execution_id,
#             "content_type": file.content_type,
#             "timetable_type": timetable_type,  # 🆕 Save it as metadata too

#         }
#     )
#     # ✅ Reset file pointer before reusing
#     file.file.seek(0)
#     # Determine initiatedBy using whichever field is available
#     initiated_by = user_name or user_email or user_id or "Unknown"

#     # Save notice entry in MongoDB
#     notice = {
#         "executionId": execution_id,
#         "initiatedBy": initiated_by,
#         "timestamp": datetime.now(),
#         "file_id": str(file_id),
#         "file_name": file.filename,
#         "timetable_type": timetable_type
#     }
#     await notices_collection.insert_one(notice)        
#     # Save uploaded file
#     saved_path = await save_file_locally(execution_id, file)

#     # Start background processing
#     background_tasks.add_task(
#         process_fileL5, execution_id, saved_path, user_id, user_name,user_email, parsed_stepping_back, timetable_type
#     )

#     return {"message": "File received. Processing started.", "execution_id": execution_id}

@protected_router.post("/simulateL5")
async def simulateL5(
    background_tasks: BackgroundTasks,
    execution_id: str = Form(...),
    file: UploadFile = File(...),

    user_id: str = Form(""),
    user_name: str = Form(""),
    user_email: str = Form(""),

    stepping_back: Optional[str] = Form(None),
    timetable_type: str = Form("large"),

    # 🆕 NEW FIELDS
    duty_hours: str = Form(""),       # HH:MM
    running_hours: str = Form(""),    # HH:MM
    single_run_max: str = Form(""),   # HH:MM

    break_small: int = Form(0),       # minutes
    break_large: int = Form(0),       # minutes
):
    # --- Debug Logging ---
    print(f"execution_id={execution_id}")
    print(f"user_id={user_id}, user_name={user_name}, user_email={user_email}")
    print(f"file name={file.filename}")
    print(f"stepping_back={stepping_back}")
    print(f"timetable_type={timetable_type}")

    # 🆕 Print new fields
    print(f"duty_hours={duty_hours}")
    print(f"running_hours={running_hours}")
    print(f"single_run_max={single_run_max}")
    print(f"break_small={break_small}")
    print(f"break_large={break_large}")

    # --- Parse stepping_back JSON ---
    # parsed_stepping_back = []
    # if stepping_back:
    #     try:
    #         parsed_stepping_back = json.loads(stepping_back)
    #     except Exception as e:
    #         print("Failed to parse stepping_back JSON:", e)
    parsed_stepping_back = {}

    if stepping_back:
        try:
            parsed_stepping_back = json.loads(stepping_back)

            # Safety: ensure expected keys exist
            parsed_stepping_back.setdefault("SBC1", {})
            parsed_stepping_back.setdefault("SBC2", {})

        except Exception as e:
            print("Failed to parse stepping_back JSON:", e)
            parsed_stepping_back = {}

    # --- Save uploaded file to GridFS ---
    file_id = await fs.upload_from_stream(
        filename=file.filename,
        source=file.file,
        metadata={
            "uploaded_by": user_name or user_email or user_id or "Unknown",
            "execution_id": execution_id,
            "content_type": file.content_type,
            "timetable_type": timetable_type,

            # 🆕 Save new metadata
            # "duty_hours": duty_hours,
            # "running_hours": running_hours,
            "single_run_max": single_run_max,
            "break_small": break_small,
            "break_large": break_large,
        }
    )

    # Reset file pointer
    file.file.seek(0)

    initiated_by = user_name or user_email or user_id or "Unknown"

    # --- Save notice entry ---
    notice = {
        "executionId": execution_id,
        "initiatedBy": initiated_by,
        "timestamp": datetime.now(),
        "file_id": str(file_id),
        "file_name": file.filename,
        "timetable_type": timetable_type,

        # 🆕 Log new fields also
        # "duty_hours": duty_hours,
        # "running_hours": running_hours,
        "single_run_max": single_run_max,
        "break_small": break_small,
        "break_large": break_large,
    }
    await notices_collection.insert_one(notice)

    # Save file locally
    saved_path = await save_file_locally(execution_id, file)

    # --- Start background processing ---
    background_tasks.add_task(
        process_fileL5,
        execution_id,
        saved_path,
        user_id,
        user_name,
        user_email,
        parsed_stepping_back,
        timetable_type,

        # 🆕 Pass new fields to processing
        # duty_hours,
        # running_hours,
        single_run_max,
        break_small,
        break_large
    )

    return {
        "message": "File received. Processing started.",
        "execution_id": execution_id
    }


# @protected_router.post("/simulateL34")
# async def simulateL34(
#     background_tasks: BackgroundTasks,
#     execution_id: str = Form(...),
#     file: UploadFile = File(...),
#     user_id: str = Form(""),
#     user_name: str = Form(""),
#     user_email: str = Form(""),
#     stepping_back: Optional[str] = Form(None),
#     timetable_type: str = Form("large")  # 🆕 new field from frontend

# ):
#     # Just for testing, print the incoming data
#     print(f"execution_id={execution_id}")
#     print(f"user_id={user_id}, user_name={user_name}, user_email={user_email}")
#     print(f"file name={file.filename}")
#     print(f"stepping_back={stepping_back}")
#     print(f"timetable_type={timetable_type}")  # 🆕 log the new field

#     # ✅ Parse stepping_back JSON if provided
#     parsed_stepping_back = []
#     if stepping_back:
#         try:
#             parsed_stepping_back = json.loads(stepping_back)
#         except Exception as e:
#             print("Failed to parse stepping_back JSON:", e)
#     # Save uploaded file into MongoDB GridFS
#     file_id = await fs.upload_from_stream(
#         filename=file.filename,
#         source=file.file,
#         metadata={
#             "uploaded_by": user_name or user_email or user_id or "Unknown",
#             "execution_id": execution_id,
#             "content_type": file.content_type,
#             "timetable_type": timetable_type,  # 🆕 Save it as metadata too

#         }
#     )
#     # ✅ Reset file pointer before reusing
#     file.file.seek(0)
#     # Determine initiatedBy using whichever field is available
#     initiated_by = user_name or user_email or user_id or "Unknown"

#     # Save notice entry in MongoDB
#     notice = {
#         "executionId": execution_id,
#         "initiatedBy": initiated_by,
#         "timestamp": datetime.now(),
#         "file_id": str(file_id),
#         "file_name": file.filename,
#         "timetable_type": timetable_type
#     }
#     await notices_collection.insert_one(notice)        
#     # Save uploaded file
#     saved_path = await save_file_locally(execution_id, file)

#     # Start background processing
#     background_tasks.add_task(
#         process_fileL34, execution_id, saved_path, user_id, user_name,user_email, parsed_stepping_back,timetable_type  
#     )

#     return {"message": "File received. Processing started.", "execution_id": execution_id}

@protected_router.get("/notices")
async def get_notices(
    user: dict = Depends(get_current_user)
    ):

    if user["userType"].lower() == "admin":
        notices = await notices_collection.find().sort(
                "timestamp", -1
            ).to_list(20)
    else:
        notices = await notices_collection.find(
                            {"initiatedBy": user["email"]}
                        ).sort(
                            "timestamp", -1
                        ).to_list(20)
    for n in notices:
        n["_id"] = str(n["_id"])
    return notices



@protected_router.get("/status/{execution_id}")
async def check_status(execution_id: str):
    return await get_status(execution_id)

# @protected_router.api_route("/download/{execution_id}", methods=["GET", "HEAD"])
# def download_file(execution_id: str):
#     # Always resolve to absolute path from this script's location
#     base_dir = os.path.dirname(os.path.abspath(__file__))
#     file_path = os.path.join(base_dir, "temp_files", f"trip_chart_{execution_id}.xlsx")

#     print("📁 Trying to serve file at:", file_path)

#     if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
#         return FileResponse(
#             path=file_path,
#             filename=f"trip_chart_{execution_id}.xlsx",
#             media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
#         )
    
#     raise HTTPException(status_code=404, detail="File not ready or corrupted")
@protected_router.api_route("/download/{execution_id}", methods=["GET", "HEAD"])
def download_file(execution_id: str):
    """
    Serve the Excel file corresponding to the execution_id.
    Handles both cases where execution_id may already contain 'trip_chart_' prefix.
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))

    # Ensure no double prefix
    # if not execution_id.startswith("trip_chart_"):
    #     execution_id = f"trip_chart_{execution_id}"

    # Ensure proper file extension
    if execution_id.endswith(".xlsx"):
        file_name = execution_id
    elif execution_id.endswith(".zip"):
        file_name = execution_id
    else:
        file_name = f"{execution_id}.xlsx"

    file_path = os.path.join(base_dir, "temp_files", file_name)
    media_type, _ = mimetypes.guess_type(file_path)
    # ✅ Only log when file is found
    if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
        print(f"✅ File ready to serve: {file_name}")
        return FileResponse(
            path=file_path,
            filename=file_name,
            media_type = media_type or "application/octet-stream"
        )

    # ❌ Don't print anything for missing/empty files to reduce spam
    raise HTTPException(status_code=404, detail="File not found.")


@protected_router.delete("/cancel/{execution_id}")
async def cancel_simulation(execution_id: str):
    job = job_registry.get(execution_id)
    if not job:
        raise HTTPException(
            status_code=404,
            detail="No running job found for this execution ID."
        )

    process = job.get("process")
    if process is None:
        raise HTTPException(
            status_code=400,
            detail="Process info missing."
        )

    try:
        os.kill(process.pid, signal.SIGTERM)

        # ✅ Correct update_status usage
        await update_status(
            execution_id,
            "Process Cancelled",   # step_name
            "cancelled",           # status
            "User requested cancellation"  # message (optional)
        )

        job["status"] = "cancelled"
        return {"status": "cancelled", "message": "Simulation cancelled."}

    except Exception as e:
        await update_status(
            execution_id,
            "Cancel Failed",
            "error",
            str(e)
            
        )
        print(str(e))
        return {"status": "cancelled", "message": "Process already terminated"}

    
@protected_router.get("/files/{file_id}")
async def get_file(file_id: str):
    try:
        grid_out = await fs.open_download_stream(ObjectId(file_id))
    except Exception:
        raise HTTPException(status_code=404, detail="File not found")
    return StreamingResponse(
        grid_out,
        media_type=grid_out.metadata.get("content_type", "application/octet-stream"),
        headers={"Content-Disposition": f"attachment; filename={grid_out.filename}"}
    )

@protected_router.get("/errorFile/{execution_id}")
async def download_error_file(
    execution_id: str,
):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(
        base_dir,
        "temp_files",
        f"InitialServices_check_{execution_id}.csv"
    )

    if not os.path.isfile(file_path):
        raise HTTPException(
            status_code=404,
            detail="Error file not found"
        )

    media_type, _ = mimetypes.guess_type(file_path)

    return FileResponse(
        path=file_path,
        filename=os.path.basename(file_path),
        media_type=media_type or "application/octet-stream"
    )


@protected_router.post("/change-password")
async def change_password(
    data: ChangePassword,
    curr_user: dict = Depends(get_current_user)
):
    current_password = data.current_password.get_secret_value()
    new_password = data.new_password.get_secret_value()
    confirm_password = data.confirm_password.get_secret_value()

    # 1. Check whether new passwords match
    if new_password != confirm_password:
        raise HTTPException(
            status_code=400,
            detail="New passwords do not match."
        )

    # 2. Verify current password
    if not verify_password(current_password, curr_user["password"]):
        raise HTTPException(
            status_code=400,
            detail="Current password is incorrect."
        )

    # 3. Prevent reusing the current password
    if verify_password(new_password, curr_user["password"]):
        raise HTTPException(
            status_code=400,
            detail="New password must be different from current password."
        )

    # 4. Update password
    update_success = await update_user_password(
        curr_user["_id"],
        new_password,
        users_collection
    )

    if not update_success:
        raise HTTPException(
            status_code=404,
            detail="User not found."
        )

    return {
        "message": "Password changed successfully."
    }

app.include_router(protected_router)