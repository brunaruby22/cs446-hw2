import json
import math
from dataclasses import dataclass
from typing import Any, Optional
from rpc.frame import VERSION_2


@dataclass
class RPCRequest:
    method: str
    params: dict
    version: int = VERSION_2
    request_id: int = 0
    deadline_ms: int = 0

    def to_json(self) -> str:
        return json.dumps({"method": self.method, "params": self.params}, allow_nan=False)


@dataclass
class RPCResponse:
    ok: bool
    result: Optional[Any] = None
    error: Optional[dict] = None
    version: int = VERSION_2
    request_id: int = 0
    deadline_ms: int = 0

    def to_json(self) -> str:
        data = {"ok": self.ok}
        if self.ok:
            data["result"] = self.result
        else:
            data["error"] = self.error
        return json.dumps(data, allow_nan=False)


def _reject_non_standard_json(constant: str):
    raise ValueError(f"Non-standard JSON constant not allowed: {constant}")


def encode_message(msg) -> bytes:
    if isinstance(msg, (RPCRequest, RPCResponse)):
        return msg.to_json().encode("utf-8")
    raise TypeError("Expected RPCRequest or RPCResponse")


def decode_request(
    body_bytes: bytes,
    version: int = VERSION_2,
    request_id: int = 0,
    deadline_ms: int = 0,
) -> RPCRequest:
    try:
        data = json.loads(
            body_bytes.decode("utf-8"),
            parse_constant=_reject_non_standard_json,
        )
        if not isinstance(data, dict):
            raise ValueError("Body is not a JSON object")
        if "method" not in data or "params" not in data:
            raise ValueError("Missing method or params")
        method = data.get("method")
        params = data.get("params")
        if not isinstance(method, str) or not isinstance(params, dict):
            raise ValueError("Invalid method or params type")
        return RPCRequest(
            method=method,
            params=params,
            version=version,
            request_id=request_id,
            deadline_ms=deadline_ms,
        )
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as e:
        raise ValueError(f"Malformed JSON: {e}")


def decode_response(
    body_bytes: bytes,
    version: int = VERSION_2,
    request_id: int = 0,
    deadline_ms: int = 0,
) -> RPCResponse:
    try:
        data = json.loads(
            body_bytes.decode("utf-8"),
            parse_constant=_reject_non_standard_json,
        )
        if not isinstance(data, dict):
            raise ValueError("Body is not a JSON object")
        if "ok" not in data:
            raise ValueError("Missing 'ok' field")
        ok = data.get("ok")
        if not isinstance(ok, bool):
            raise ValueError("Invalid 'ok' field")

        if ok:
            if "result" not in data or not isinstance(data.get("result"), dict):
                raise ValueError("Missing or invalid 'result' object")
            return RPCResponse(
                ok=True,
                result=data.get("result"),
                version=version,
                request_id=request_id,
                deadline_ms=deadline_ms,
            )
        else:
            error = data.get("error")
            if not isinstance(error, dict):
                raise ValueError("Missing or invalid 'error' object")
            code = error.get("code")
            message = error.get("message")
            if not isinstance(code, str) or not isinstance(message, str):
                raise ValueError("Invalid 'error' fields")
            return RPCResponse(
                ok=False,
                error=error,
                version=version,
                request_id=request_id,
                deadline_ms=deadline_ms,
            )
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as e:
        raise ValueError(f"Malformed JSON: {e}")