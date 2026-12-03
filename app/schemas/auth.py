from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=15)
    password: str = Field(min_length=1, max_length=128)


class LoginResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: str
    full_name: str
    role: str
    preferred_language: str


class TokenRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class ActivationRequest(TokenRequest):
    new_password: str = Field(min_length=12, max_length=128)


class PasswordResetRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=15)


class ActivationResendRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=15)


class OtpRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=24)


class OtpVerifyRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=24)
    otp: str = Field(min_length=1, max_length=12)


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=12, max_length=128)
