"""Autenticação JWT do administrador (painel de gestão da loja).

O login é único (a equipe da loja) e vem de variáveis de ambiente,
nunca de credencial fixa no código:

- ``ADMIN_USERNAME``: usuário do administrador.
- ``ADMIN_PASSWORD_HASH``: hash PBKDF2 da senha, no formato
  ``salt$hash_hex`` (forma recomendada; veja o README para gerar).
  Como alternativa simples, ``ADMIN_PASSWORD`` guarda a senha em texto
  e a comparação é feita com ``secrets.compare_digest``.
- ``JWT_SECRET_KEY``: segredo que assina os tokens (HS256).
- ``JWT_EXPIRE_MINUTES``: validade do token (padrão: 720 = 12 horas).

Sem essas variáveis configuradas, o login e os endpoints de gestão
respondem 503: a gestão nasce fechada, nunca aberta por acidente.
O catálogo público e a criação de pedidos não passam por aqui.
"""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

ALGORITHM = "HS256"
DEFAULT_EXPIRE_MINUTES = 720

bearer_scheme = HTTPBearer(auto_error=False)


def _admin_username() -> str:
    return os.getenv("ADMIN_USERNAME", "")


def _secret_key() -> str:
    return os.getenv("JWT_SECRET_KEY", "")


def auth_configured() -> bool:
    """True somente com usuário, senha (ou hash) e segredo definidos."""
    has_password = bool(
        os.getenv("ADMIN_PASSWORD_HASH") or os.getenv("ADMIN_PASSWORD")
    )
    return bool(_admin_username() and has_password and _secret_key())


def hash_password(password: str) -> str:
    """Gera o valor para ADMIN_PASSWORD_HASH (salt$hash_hex, PBKDF2)."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${dk.hex()}"


def _verify_password(password: str) -> bool:
    password_hash = os.getenv("ADMIN_PASSWORD_HASH", "")
    if password_hash:
        try:
            salt, expected = password_hash.split("$", 1)
        except ValueError:
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
        return secrets.compare_digest(dk.hex(), expected)
    expected_plain = os.getenv("ADMIN_PASSWORD", "")
    return bool(expected_plain) and secrets.compare_digest(password, expected_plain)


def check_admin_credentials(username: str, password: str) -> bool:
    # Compara usuário e senha sempre, para não revelar qual dos dois errou.
    username_ok = secrets.compare_digest(username, _admin_username())
    password_ok = _verify_password(password)
    return bool(username_ok and password_ok)


def expire_minutes() -> int:
    try:
        return max(1, int(os.getenv("JWT_EXPIRE_MINUTES", DEFAULT_EXPIRE_MINUTES)))
    except ValueError:
        return DEFAULT_EXPIRE_MINUTES


def create_access_token(username: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "role": "admin",
        "iat": now,
        "exp": now + timedelta(minutes=expire_minutes()),
    }
    return jwt.encode(payload, _secret_key(), algorithm=ALGORITHM)


def require_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    """Dependência dos endpoints de gestão: exige JWT válido de admin."""
    if not auth_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Autenticação de gestão não configurada. Defina ADMIN_USERNAME, "
                "ADMIN_PASSWORD_HASH (ou ADMIN_PASSWORD) e JWT_SECRET_KEY."
            ),
        )
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido ou ausente",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        payload = jwt.decode(
            credentials.credentials, _secret_key(), algorithms=[ALGORITHM]
        )
    except jwt.PyJWTError:
        raise unauthorized from None
    if payload.get("sub") != _admin_username() or payload.get("role") != "admin":
        raise unauthorized
    return str(payload["sub"])
