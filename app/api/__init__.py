"""FastAPI REST API router aggregation."""

from fastapi import APIRouter

from app.api.routers import (
    cart,
    chat,
    dishes,
    group_orders,
    health,
    orders,
    restaurants,
    users,
)

api_router = APIRouter()
api_router.include_router(restaurants.router)
api_router.include_router(dishes.router)
api_router.include_router(users.router)
api_router.include_router(cart.router)
api_router.include_router(orders.router)
api_router.include_router(group_orders.router)
api_router.include_router(chat.router)

__all__ = ["api_router", "health"]
