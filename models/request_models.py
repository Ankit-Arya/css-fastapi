from pydantic import BaseModel, EmailStr, SecretStr, Field

class UserSignUp(BaseModel):
    email: EmailStr
    password: str
    line_no : str
    userType: str
class UserLogin(BaseModel):
    email: EmailStr
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"



class ChangePassword(BaseModel):

    current_password: SecretStr
    new_password: SecretStr = Field(min_length=8)
    confirm_password: SecretStr