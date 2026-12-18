import re

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


def _check_password_strength(password: str) -> str:
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValueError("Password must contain letters and digits")
    return password


class UserCreate(BaseModel):
    email: EmailStr = Field(examples=["kair@example.kz"])
    full_name: str = Field(min_length=2, max_length=100, examples=["Kair Danabek"])
    password: str = Field(min_length=8, max_length=128)
    password_confirm: str = Field(min_length=8, max_length=128)

    model_config = {"extra": "forbid"}

    @field_validator("full_name", mode="after")
    @classmethod
    def clean_name(cls, full_name: str) -> str:
        return " ".join(full_name.split())  # collapse double spaces

    @field_validator("password", mode="after")
    @classmethod
    def strong_password(cls, password: str) -> str:
        return _check_password_strength(password)

    @model_validator(mode="after")
    def validate_passwords(self):
        if self.password != self.password_confirm:
            raise ValueError("Passwords do not match")
        return self


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=128)
    password_confirm: str = Field(min_length=8, max_length=128)

    model_config = {"extra": "forbid"}

    @field_validator("new_password", mode="after")
    @classmethod
    def strong_password(cls, password: str) -> str:
        return _check_password_strength(password)

    @model_validator(mode="after")
    def validate_passwords(self):
        if self.new_password != self.password_confirm:
            raise ValueError("Passwords do not match")
        return self


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class TokenPairsResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Seconds until the access token expires")


class SessionResponse(BaseModel):
    jti: str
    ip_address: str | None
    user_agent: str | None
    created_at: str
    expires_at: str
    is_current: bool = False
