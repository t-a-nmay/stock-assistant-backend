from fastapi import APIRouter
from auth import register_user, login_user, UserAuth

router = APIRouter()


@router.post("/register")
async def register(credentials: UserAuth):
    response = await register_user(credentials)
    return {
        "user": {
            "id": response.user.id,
            "email": response.user.email,
        }
    }


@router.post("/login")
async def login(credentials: UserAuth):
    response = await login_user(credentials)
    return {
        "access_token": response.session.access_token,
        "user": {
            "id": response.user.id,
            "email": response.user.email,
        },
    }