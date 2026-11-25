import json
from dataclasses import dataclass, asdict
from typing import Any, Optional

@dataclass
class RPCRequest:
    method: str
    params: dict

    def to_json(self) -> str:
        return json.dumps({"method": self.method, "params": self.params})

@dataclass
class RPCResponse:
    ok: bool
    result: Optional[Any] = None
    error: Optional[dict] = None

    def to_json(self) -> str:
        data = {"ok": self.ok}
        if self.ok:
            data["result"] = self.result
        else:
            data["error"] = self.error
        return json.dumps(data)

def encode_message(msg) -> bytes:
    if isinstance(msg, RPCRequest):
        return msg.to_json().encode('utf-8')
    elif isinstance(msg, RPCResponse):
        return msg.to_json().encode('utf-8')
    raise TypeError("Expected RPCRequest or RPCResponse")

def decode_request(body_bytes: bytes) -> RPCRequest:
    try:
        data = json.loads(body_bytes.decode('utf-8'))
        if not isinstance(data, dict):
            raise ValueError("Body is not a JSON object")
        method = data.get("method")
        params = data.get("params")
        if not isinstance(method, str) or not isinstance(params, dict):
            raise ValueError("Missing or invalid method/params")
        return RPCRequest(method, params)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ValueError(f"Malformed JSON: {e}")

def decode_response(body_bytes: bytes) -> RPCResponse:
    try:
        data = json.loads(body_bytes.decode('utf-8'))
        if not isinstance(data, dict):
            raise ValueError("Body is not a JSON object")
        ok = data.get("ok")
        if not isinstance(ok, bool):
            raise ValueError("Missing or invalid 'ok' field")
        
        if ok:
            return RPCResponse(ok=True, result=data.get("result"))
        else:
            error = data.get("error")
            if not isinstance(error, dict):
                raise ValueError("Missing or invalid 'error' object")
            return RPCResponse(ok=False, error=error)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ValueError(f"Malformed JSON: {e}")
