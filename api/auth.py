import base64
import binascii
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt


PASSWORD_SCRYPT_N = 2**14
PASSWORD_SCRYPT_R = 8
PASSWORD_SCRYPT_P = 1
PASSWORD_SALT_SIZE = 16
PASSWORD_DERIVED_KEY_SIZE = 32
PASSWORD_MIN_LENGTH = 8
ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)
PRE_AUTH_TOKEN_LIFETIME = timedelta(minutes=3)
JWT_ISSUER = "healthcare-iomt-api"
JWT_AUDIENCE = "healthcare-iomt-dashboard"


class InvalidAccessToken(Exception):
    pass


def hash_password(password: str) -> str:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(
            f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
        )
    if len(password) > 1024:
        raise ValueError("Password is too long.")

    salt = secrets.token_bytes(PASSWORD_SALT_SIZE)
    derived_key = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=PASSWORD_SCRYPT_N,
        r=PASSWORD_SCRYPT_R,
        p=PASSWORD_SCRYPT_P,
        dklen=PASSWORD_DERIVED_KEY_SIZE,
    )
    return "$".join((
        "scrypt",
        str(PASSWORD_SCRYPT_N),
        str(PASSWORD_SCRYPT_R),
        str(PASSWORD_SCRYPT_P),
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(derived_key).decode("ascii"),
    ))


def verify_password(password: str, password_hash: str) -> bool:
    try:
        algorithm, n, r, p, salt_text, expected_text = password_hash.split("$")
        if (
            algorithm != "scrypt"
            or int(n) != PASSWORD_SCRYPT_N
            or int(r) != PASSWORD_SCRYPT_R
            or int(p) != PASSWORD_SCRYPT_P
        ):
            return False

        salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
        expected = base64.urlsafe_b64decode(expected_text.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=PASSWORD_SCRYPT_N,
            r=PASSWORD_SCRYPT_R,
            p=PASSWORD_SCRYPT_P,
            dklen=PASSWORD_DERIVED_KEY_SIZE,
        )
        return hmac.compare_digest(actual, expected)
    except (
        binascii.Error,
        ValueError,
        TypeError,
        UnicodeEncodeError,
    ):
        return False


def _jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET")
    if secret is None or len(secret.encode("utf-8")) < 32:
        raise RuntimeError(
            "JWT_SECRET must be configured with at least 32 bytes."
        )
    return secret


def create_access_token(actor_id: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": actor_id,
            "token_use": "access",
            "iat": now,
            "exp": now + ACCESS_TOKEN_LIFETIME,
            "iss": JWT_ISSUER,
            "aud": JWT_AUDIENCE,
        },
        _jwt_secret(),
        algorithm="HS256",
    )


def create_pre_auth_token(actor_id: str, purpose: str, challenge_id: str) -> str:
    if purpose not in {"totp", "enroll"}:
        raise ValueError("Unsupported pre-authentication purpose.")

    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": actor_id,
            "token_use": "pre_auth",
            "purpose": purpose,
            "jti": challenge_id,
            "iat": now,
            "exp": now + PRE_AUTH_TOKEN_LIFETIME,
            "iss": JWT_ISSUER,
            "aud": JWT_AUDIENCE,
        },
        _jwt_secret(),
        algorithm="HS256",
    )


def decode_pre_auth_token(token: str) -> dict:
    try:
        claims = jwt.decode(
            token,
            _jwt_secret(),
            algorithms=["HS256"],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={
                "require": ["exp", "iat", "sub", "iss", "aud", "jti"],
            },
        )
    except jwt.InvalidTokenError as exc:
        raise InvalidAccessToken from exc

    if (
        claims.get("token_use") != "pre_auth"
        or claims.get("purpose") not in {"totp", "enroll"}
        or not isinstance(claims.get("sub"), str)
        or not claims["sub"]
        or not isinstance(claims.get("jti"), str)
        or not claims["jti"]
    ):
        raise InvalidAccessToken
    return claims


def get_actor_id_from_access_token(token: str) -> str:
    try:
        claims = jwt.decode(
            token,
            _jwt_secret(),
            algorithms=["HS256"],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.InvalidTokenError as exc:
        raise InvalidAccessToken from exc

    actor_id = claims.get("sub")
    if (
        not isinstance(actor_id, str)
        or not actor_id
        or claims.get("token_use", "access") != "access"
    ):
        raise InvalidAccessToken
    return actor_id
