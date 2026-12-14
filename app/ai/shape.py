"""Checking a structured answer against the schema it was asked for (T12), with Pydantic.

Deliberately lenient, so an answer the studio handles today is not turned into a failure: the top-level required fields
must be there, whatever is present must have the right type, extra fields are ignored and nested fields may be missing.
"""
import json
from functools import lru_cache
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, ValidationError, create_model

_SIMPLE = {"string": str, "integer": int, "number": float, "boolean": bool}


class WrongShape(ValueError):
    """The AI's answer is not in the form that was asked for."""


def _type(schema: dict, top: bool, name: str):
    kind = schema.get("type")
    if kind == "object" and schema.get("properties"):
        required = set(schema.get("required") or []) if top else set()
        fields = {}
        for key, sub in schema["properties"].items():
            t = _type(sub, False, f"{name}_{key}")
            fields[f"f_{key}"] = ((t, ...) if key in required else (Optional[t], None))      # prefixed: any key is a safe name
        return create_model(name, __config__=ConfigDict(extra="ignore", alias_generator=lambda f: f[2:]), **fields)
    if kind == "object":
        return Dict[str, Any]
    if kind == "array":
        return List[Optional[_type(schema.get("items") or {}, False, f"{name}_item")]]
    return _SIMPLE.get(kind, Any)


@lru_cache(maxsize=64)
def _model(schema_text: str) -> type[BaseModel]:
    return _type(json.loads(schema_text), True, "Answer")


def check(answer: Any, schema: dict) -> None:
    """Raises WrongShape, naming what is wrong. Changes nothing."""
    if schema.get("type") != "object" or not schema.get("properties"):
        return
    model = _model(json.dumps(schema, sort_keys=True))
    try:
        model.model_validate(answer)
    except ValidationError as e:
        where = "; ".join(f"{'.'.join(str(x) for x in err['loc']) or 'the answer'}: {err['msg']}" for err in e.errors()[:3])
        raise WrongShape(f"The AI's answer was not in the expected form ({where}). Try the step again.") from None
