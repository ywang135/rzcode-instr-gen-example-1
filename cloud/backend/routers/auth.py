"""登录、登出与当前会话接口。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.config import SESSION_COOKIE_NAME, SESSION_TTL_SECONDS
from backend.deps import get_current_user, get_db
from backend.models import User
from backend.security import create_session_token, verify_password

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

LOGIN_FAILED_DETAIL = "用户名或密码错误"


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=64)


class UserInfo(BaseModel):
    username: str
    role: str
    owner_ref: str | None = None


@router.post("/login")
def login(
    payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)
) -> UserInfo:
    user = db.query(User).filter_by(username=payload.username).first()
    # 统一失败文案，不区分账号不存在与口令错误，避免枚举已注册账号
    if user is None or not verify_password(payload.password, user.password_hash):
        logger.info("登录失败,user=%s", payload.username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=LOGIN_FAILED_DETAIL,
            headers={"WWW-Authenticate": "Cookie"},
        )
    token = create_session_token(
        user.username, user.role, request.app.state.settings.session_secret
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )
    logger.info("登录成功,user=%s,role=%s", user.username, user.role)
    return UserInfo(username=user.username, role=user.role, owner_ref=user.owner_ref)


@router.post("/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "ok"}


@router.get("/me")
def get_me(user: User = Depends(get_current_user)) -> UserInfo:
    return UserInfo(username=user.username, role=user.role, owner_ref=user.owner_ref)
