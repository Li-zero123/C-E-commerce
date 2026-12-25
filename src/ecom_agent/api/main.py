import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from ecom_agent.contexts import ads, after_sales, finance, product_research, supply_chain
from ecom_agent.shared.config import Settings
from .runs import router

settings = Settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(__name__)
app = FastAPI(title="Crossr API", version="0.1.0")
app.include_router(router)
MODULES = (supply_chain, product_research, finance, ads, after_sales)


@app.exception_handler(Exception)
@app.exception_handler(RequestValidationError)
@app.exception_handler(HTTPException)
async def handle_error(request: Request, exc: Exception):
    status = 422 if isinstance(exc, RequestValidationError) else getattr(exc, "status_code", 500)
    request_id = uuid4().hex
    log.warning("request_id=%s status=%s error=%s", request_id, status, type(exc).__name__)
    messages = {401: "请登录", 403: "没有操作权限", 404: "资源不存在",
                405: "请求方法不支持", 409: "请求冲突，请刷新版本或更换请求键",
                422: "请求参数无效", 503: "服务尚未就绪"}
    return JSONResponse(
        {"code": f"HTTP_{status}", "message": messages.get(status, "请求失败"),
         "request_id": request_id, "fields": []},
        status_code=status,
        headers=exc.headers if isinstance(exc, HTTPException) else None,
    )


@app.get("/health/live")
def live():
    return {"status": "ok", "mode": settings.data_mode}


@app.get("/platform/v1/modules")
def modules():
    return [{"key": m.__name__.split(".")[-1], "name": m.TITLE, "status": "已注册"}
            for m in MODULES]

