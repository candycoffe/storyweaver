"""请求发送前检查真实组装消息：字符软预算与模型 token 硬窗口分开。"""
from __future__ import annotations

from app.errors import AppError
from app.llm.context_manifest import estimate_tokens
from app.llm.model_policy import select_model


class PreparedPrompt(str):
    """表现为普通字符串；仅生成服务在每次重试前回调，不向供应方传递对象。"""

    def __new__(cls, value, prepare):
        instance = super().__new__(cls, value)
        instance.prepare = prepare
        return instance


def prepare_input(settings, endpoint, system, user, note, max_output):
    model = select_model(endpoint, settings.llm_model, settings.llm_task_models)
    limit = settings.content_model_windows.get(model)
    if limit is not None and (type(limit) is not int or limit <= 0):
        raise AppError(422, "CONTEXT_MODEL_WINDOW_INVALID", "模型窗口必须是正整数。")
    if isinstance(user, PreparedPrompt):
        value = user.prepare(note, limit, max_output, model)
    else:
        value = str(user) + note
    needed = estimate_tokens(system) + estimate_tokens(value) + max_output
    if limit is not None and needed > limit:
        raise AppError(422, "CONTEXT_HARD_WINDOW",
                       f"明确要求与输出预留共需约 {needed} token，超过 {model} 配置窗口 {limit}；已停止本次调用，原稿未改变。")
    return value
