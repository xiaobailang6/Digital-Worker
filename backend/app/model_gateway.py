import os
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import perf_counter

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from .config import OLLAMA

key_lock = Lock()
key_path = Path(__file__).resolve().parents[1] / "data" / "model-credentials.key"


@lru_cache
def credential_cipher():
    key = os.getenv("OPENSTAFF_MODEL_KEY")
    if key:
        return Fernet(key.encode())
    with key_lock:
        try:
            return Fernet(key_path.read_bytes())
        except FileNotFoundError:
            key_path.parent.mkdir(parents=True, exist_ok=True)
            key = Fernet.generate_key()
            with key_path.open("xb") as file:
                file.write(key)
            return Fernet(key)


def protect_key(key):
    try:
        return credential_cipher().encrypt(key.encode())
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "无法保存凭据，请检查服务端加密配置。") from exc


def read_key(ciphertext):
    if ciphertext is None:
        return ""
    try:
        return credential_cipher().decrypt(ciphertext).decode()
    except (InvalidToken, OSError, ValueError) as exc:
        raise HTTPException(503, "无法读取凭据，请恢复服务端加密密钥或重新填写 API Key。") from exc


def request_json(url, *, payload, headers=None):
    try:
        response = httpx.post(url, json=payload, headers=headers,
                              timeout=httpx.Timeout(90, connect=10), follow_redirects=False)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or body.get("error"):
            raise ValueError("unexpected response")
        return body
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        hint = {
            400: "检查模型 ID、协议及输出上限参数。",
            401: "检查 API Key 是否正确或已失效。",
            402: "检查上游账户余额或套餐。",
            403: "检查 API Key、地区或模型访问权限。",
            404: "检查 Base URL、接口协议和模型 ID。",
            429: "检查上游限流、余额或配额。",
        }.get(code, "检查上游服务状态和 Base URL。")
        raise HTTPException(502, f"上游返回 HTTP {code}。{hint}") from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "模型请求超时，请检查连接或稍后重试。") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "无法连接模型服务，请检查 Base URL 和网络。") from exc
    except ValueError as exc:
        raise HTTPException(502, "上游返回了无法识别的响应，请检查所选协议。") from exc


def text_blocks(blocks, kind):
    return "\n".join(part["text"] for part in blocks if part.get("type") == kind)


def generate(model, prompt, max_tokens):
    start = perf_counter()
    protocol = model["protocol"]
    model_id = model["model_id"]
    messages = [{"role": "user", "content": prompt}]
    payload = {"model": model_id}
    headers = {}
    secret = read_key(model.get("api_key_ciphertext"))
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    base = model.get("base_url", OLLAMA)

    if protocol == "ollama":
        endpoint = "/api/chat"
        payload.update(messages=messages, stream=False, options={"num_predict": max_tokens})
    elif protocol == "anthropic":
        endpoint = "/messages"
        headers = {"anthropic-version": "2023-06-01", **({"x-api-key": secret} if secret else {})}
        payload.update(messages=messages, max_tokens=max_tokens)
    elif protocol == "openai_responses":
        endpoint = "/responses"
        payload.update(input=prompt, max_output_tokens=max_tokens, store=False)
    else:
        endpoint = "/chat/completions"
        payload.update(messages=messages, stream=False)
        payload[model["chat_token_field"]] = max_tokens

    body = request_json(base + endpoint, payload=payload, headers=headers)
    try:
        usage = body.get("usage") or {}
        if protocol == "ollama":
            answer = body["message"]["content"]
            input_count, output_count = body.get("prompt_eval_count"), body.get("eval_count")
        elif protocol == "anthropic":
            answer = text_blocks(body["content"], "text")
            input_count, output_count = usage.get("input_tokens"), usage.get("output_tokens")
        elif protocol == "openai_responses":
            answer = "\n".join(
                text_blocks(item["content"], "output_text") for item in body.get("output", [])
                if item.get("type") == "message"
            ).strip()
            input_count, output_count = usage.get("input_tokens"), usage.get("output_tokens")
        else:
            answer = body["choices"][0]["message"]["content"]
            input_count, output_count = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError("no text")
    except (IndexError, KeyError, TypeError, AttributeError, ValueError) as exc:
        raise HTTPException(502, "上游未返回正文。请核对协议，推理模型可尝试提高输出上限。") from exc

    actual_model = body.get("model") or model_id
    if not isinstance(actual_model, str):
        actual_model = model_id
    if secret:
        answer = answer.replace(secret, "[已隐藏]")
        actual_model = actual_model.replace(secret, "[已隐藏]")
    input_count = input_count if type(input_count) is int and input_count >= 0 else None
    output_count = output_count if type(output_count) is int and output_count >= 0 else None
    return {"answer": answer, "model": actual_model, "input_tokens": input_count,
            "output_tokens": output_count, "elapsed_ms": round((perf_counter() - start) * 1000)}
