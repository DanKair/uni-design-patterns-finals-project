"""
ElectroMarket — application entry point.

Run:   uvicorn main:app --reload
Docs:  http://127.0.0.1:8000/docs
"""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

# CRITICAL: Import your models HERE so SQLAlchemy registers them
import models  # noqa: F401
from api import admin as api_admin
from api import auth as api_auth
from api import orders as api_orders
from api import products as api_products
from core.config import settings
from core.database import Base, engine
from core.events import event_bus
from core.middleware import build_security_chain, security_middleware
from exceptions.handlers import register_exception_handlers
from scripts.seed import seed
from services.event_handlers import register_event_handlers
from services.orders.auto_delivery import auto_delivery_loop
from web import auth as web_auth
from web import cart as web_cart
from web import shop as web_shop
from web import staff as web_staff

logging.basicConfig(level=logging.DEBUG if settings.DEBUG_ENABLED else logging.INFO,
                    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # This runs when the app starts
    Base.metadata.create_all(bind=engine)
    seed()
    register_event_handlers(event_bus)          # Observer: wire subscribers once
    app.state.security_chain = build_security_chain()  # Chain of Responsibility
    delivery_task = (asyncio.create_task(auto_delivery_loop())
                     if settings.AUTO_DELIVER_AFTER_SECONDS > 0 else None)
    yield
    # This runs when the app shuts down
    if delivery_task:
        delivery_task.cancel()


app = FastAPI(
    title=f"{settings.APP_NAME} API",
    description=(
        "Electronics e-commerce platform — Design Patterns final project.\n\n"
        "JWT access tokens (15 min) + rotating refresh tokens, Redis token & IP blacklists, "
        "rate limiting, event-driven order processing."
    ),
    version="2.0.0",
    lifespan=lifespan,
    debug=settings.DEBUG_ENABLED,
)

app.mount("/static", StaticFiles(directory="static"), name="static")
app.middleware("http")(security_middleware)
register_exception_handlers(app)


@app.get("/health", tags=["Health"])
def health_check():
    return {"health_status": "ok"}


# Website (HTML)
for router in (web_shop.router, web_auth.router, web_cart.router, web_staff.router):
    app.include_router(router)

# REST API (JSON)
for router in (api_auth.router, api_products.router, api_orders.router, api_admin.router):
    app.include_router(router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
