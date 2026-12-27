"""请求级数据库会话与角色鉴权依赖。"""

from __future__ import annotations

from collections.abc import Callable, Iterator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session, sessionmaker

from backend.config import SESSION_COOKIE_NAME
from backend.models import Role, User
from backend.security import parse_session_token


def get_db(request: Request) -> Iterator[Session]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as session:
        yield session


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    claims = parse_session_token(token, request.app.state.settings.session_secret)
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="会话无效或已过期，请重新登录"
        )
    user = db.query(User).filter_by(username=claims.username).first()
    # 同时核对数据库当前角色，避免角色调整后旧 Cookie 继续沿用原权限
    if user is None or user.role != claims.role:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="会话无效或已过期，请重新登录"
        )
    return user


def require_roles(*roles: Role) -> Callable[..., User]:
    allowed = {role.value for role in roles}

    def _check(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="当前角色无权执行此操作"
            )
        return user

    return _check
