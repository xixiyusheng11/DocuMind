from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

_FIELD_MESSAGES = {
    "missing": "该字段为必填项",
    "string_too_short": "长度过短",
    "string_too_long": "长度过长",
    "string_type": "必须是字符串",
    "int_parsing": "必须是整数",
    "int_type": "必须是整数",
    "float_parsing": "必须是数字",
    "float_type": "必须是数字",
    "bool_parsing": "必须是布尔值",
    "bool_type": "必须是布尔值",
    "value_error": "字段值不合法",
    "json_invalid": "请求体不是合法的 JSON",
    "literal_error": "取值不在允许范围内",
    "enum": "取值不在允许范围内",
    "greater_than_equal": "数值小于允许的最小值",
    "less_than_equal": "数值大于允许的最大值",
    "uuid_parsing": "必须是合法的 UUID",
    "list_type": "必须是列表",
    "dict_type": "必须是对象",
    "string_pattern_mismatch": "格式不正确",
    "bytes_type": "必须是字节类型",
}


def _field_name(loc: tuple[Any, ...]) -> str:
    parts = [
        str(part)
        for part in loc
        if part not in {"body", "query", "path", "header", "cookie"}
    ]
    return ".".join(parts) or "请求体"


def _message(error: dict[str, Any], field: str) -> str:
    error_type = error.get("type", "")
    ctx = error.get("ctx") or {}

    if "email" in field.lower() and error_type in {"value_error", "string_type"}:
        return "邮箱格式不正确"
    if error_type == "string_too_short" and "min_length" in ctx:
        return f"长度不能少于 {ctx['min_length']} 个字符"
    if error_type == "string_too_long" and "max_length" in ctx:
        return f"长度不能超过 {ctx['max_length']} 个字符"
    if error_type == "greater_than_equal" and "ge" in ctx:
        return f"数值不能小于 {ctx['ge']}"
    if error_type == "less_than_equal" and "le" in ctx:
        return f"数值不能大于 {ctx['le']}"
    return _FIELD_MESSAGES.get(error_type, "参数不合法")


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = []
    for error in exc.errors():
        field = _field_name(tuple(error.get("loc", ())))
        errors.append(
            {
                "field": field,
                "message": _message(error, field),
                "type": error.get("type", "invalid"),
            }
        )
    return JSONResponse(
        status_code=422,
        content={"detail": "请求参数校验失败", "errors": errors},
    )
