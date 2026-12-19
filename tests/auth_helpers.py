from enum import StrEnum

from fastapi import Request
from fastapi_startkit.masoniteorm.models import Model


class UserRole(StrEnum):
    USER = "user"
    ADMIN = "admin"


class User(Model):
    __table__ = "users"
    __fillable__ = ["email", "hashed_password", "full_name", "role", "is_active"]

    async def set_role(self, role: UserRole) -> None:
        self.role = role.value
        await self.save()


def get_password_hash(password: str) -> str:
    return f"hashed:{password}"


async def _make_user(
    email: str, role: UserRole = UserRole.USER, full_name: str | None = "Test User"
) -> User:
    return await User.create(
        {
            "email": email,
            "hashed_password": get_password_hash("password123"),
            "full_name": full_name,
            "role": role.value,
            "is_active": True,
        }
    )


async def _login(test, email: str, password: str = "password123"):
    response = await test.post("/login", json={"email": email, "password": password})
    assert response.status_code < 400
    return response


def _bearer(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer user-{user.id}"}


async def lens_test_user(request: Request) -> dict | None:
    email = request.cookies.get("lens_test_user")
    if not email:
        return None
    user = await User.where("email", email).first()
    if user is None:
        return None
    return {
        "id": user.id,
        "name": user.full_name or user.email,
        "role": user.role,
    }


async def lens_test_gate(request: Request) -> bool:
    email = request.cookies.get("lens_test_user")
    if not email:
        return False
    user = await User.where("email", email).first()
    return user is not None and user.role == UserRole.ADMIN.value
