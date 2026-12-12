"""JSON encoding with pydantic-core.

pydantic-core encodes in Rust and ships free-threaded wheels, so every interpreter, 3.14t and
3.15t included, writes events, checkpoints and dumps with the same encoder and the same bytes.

The value is shaped before pydantic-core writes it, so the output keeps the form readers of
lib_log_rich files already parse: NaN and infinity become ``null``; a datetime, date or time
its ``isoformat()`` text (UTC as ``+00:00``: pydantic-core's own ``Z`` is refused by Python
3.10's ``datetime.fromisoformat``); a UUID its string form; an Enum its value. Every other
type JSON has no form for (bytes, a set, a Decimal, any other object) goes to the caller's
``default``, or raises :class:`TypeError` when there is none, as the standard library does.

pydantic-core stops writing at a platform-dependent depth (98 levels on Windows, 254 on Linux,
measured with pydantic-core 2.50.5). A value nested deeper is written by the standard library's
``json`` instead, so how deep a value may nest does not depend on the platform; a small float
in such a value is spelled the stdlib way (``1e-07`` rather than ``1e-7``).
"""

from __future__ import annotations

import datetime as dt
import enum
import json
import math
import uuid
from typing import TYPE_CHECKING, Any, Final, Protocol, cast

import pydantic_core

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ["CODEC", "JsonCodec", "PydanticCoreCodec", "dumps"]

#: What a pydantic-core write error says when the value nests past its own limit.
_PYDANTIC_CORE_TOO_DEEP: Final[str] = "Maximum serialization depth exceeded"


class JsonCodec(Protocol):
    """Encode a value as JSON text."""

    def dumps(
        self,
        value: object,
        *,
        sort_keys: bool = False,
        indent: bool = False,
        default: Callable[[Any], object] | None = None,
    ) -> str:
        """Return ``value`` as JSON: compact, or indented by two spaces.

        Raises:
            TypeError: For a value the encoder cannot represent and ``default``
                does not convert.
        """
        ...


class PydanticCoreCodec:
    """Encode with pydantic-core after shaping the value (see the module docstring).

    Example:
        >>> PydanticCoreCodec().dumps({"b": float("nan"), "a": 1}, sort_keys=True)
        '{"a":1,"b":null}'
    """

    def dumps(
        self,
        value: object,
        *,
        sort_keys: bool = False,
        indent: bool = False,
        default: Callable[[Any], object] | None = None,
    ) -> str:
        """Return ``value`` as JSON text (see :class:`JsonCodec`)."""
        shaped = _shape(value, default=default, sort_keys=sort_keys)
        try:
            encoded = pydantic_core.to_json(shaped, indent=2 if indent else None, inf_nan_mode="null")
        except pydantic_core.PydanticSerializationError as error:
            if _PYDANTIC_CORE_TOO_DEEP in str(error):
                return _stdlib_dumps(shaped, indent=indent)
            # Left after shaping: text with a lone surrogate, which has no UTF-8 form.
            raise TypeError(str(error)) from error
        return encoded.decode()


def _stdlib_dumps(shaped: object, *, indent: bool) -> str:
    """Write a shaped value nested past pydantic-core's limit with the standard library.

    Raises:
        TypeError: For text with a lone surrogate, as pydantic-core refuses it.
    """
    text = json.dumps(shaped, ensure_ascii=False, indent=2 if indent else None, separators=None if indent else (",", ":"), allow_nan=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as error:
        raise TypeError(str(error)) from error
    return text


def _shape(value: object, *, default: Callable[[Any], object] | None, sort_keys: bool) -> object:
    """Return ``value`` built only from types JSON writes directly.

    Examples:
        >>> _shape({2: dt.date(2025, 1, 2)}, default=None, sort_keys=False)
        {'2': '2025-01-02'}
        >>> _shape(b"x", default=None, sort_keys=False)
        Traceback (most recent call last):
        ...
        TypeError: Type is not JSON serializable: bytes
    """
    if isinstance(value, enum.Enum):
        return _shape(cast("object", value.value), default=default, sort_keys=sort_keys)
    if isinstance(value, float):
        # null for NaN and infinity here, not only in pydantic-core: the stdlib writer that
        # takes over past pydantic-core's depth limit has no such mode.
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, dict):
        return _shape_mapping(cast("dict[object, object]", value), default=default, sort_keys=sort_keys)
    if isinstance(value, (list, tuple)):
        items = cast("list[object] | tuple[object, ...]", value)
        return [_shape(item, default=default, sort_keys=sort_keys) for item in items]
    return _shape_other(value, default=default, sort_keys=sort_keys)


def _shape_other(value: object, *, default: Callable[[Any], object] | None, sort_keys: bool) -> object:
    """Shape a value that is neither a JSON scalar nor a container (see :func:`_shape`)."""
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if default is None:
        raise TypeError(f"Type is not JSON serializable: {type(value).__name__}")
    return _shape(default(value), default=default, sort_keys=sort_keys)


def _shape_mapping(mapping: dict[object, object], *, default: Callable[[Any], object] | None, sort_keys: bool) -> dict[str, object]:
    shaped = {_key(key): _shape(item, default=default, sort_keys=sort_keys) for key, item in mapping.items()}
    return dict(sorted(shaped.items())) if sort_keys else shaped


def _key(key: object) -> str:
    # The standard library's rule for object keys: text as is, a number, bool or None as its
    # JSON spelling, anything else refused.
    if isinstance(key, enum.Enum):
        key = cast("object", key.value)
    if isinstance(key, str):
        return key
    if key is None or isinstance(key, (int, float)):
        return json.dumps(key)
    raise TypeError(f"keys must be str, int, float, bool or None, not {type(key).__name__}")


#: The codec this library encodes with.
CODEC: JsonCodec = PydanticCoreCodec()


def dumps(
    value: object,
    *,
    sort_keys: bool = False,
    indent: bool = False,
    default: Callable[[Any], object] | None = None,
) -> str:
    """Encode ``value`` with :data:`CODEC` (see :class:`JsonCodec`).

    Example:
        >>> dumps({"b": 1, "a": [1.5, None]}, sort_keys=True)
        '{"a":[1.5,null],"b":1}'
    """
    return CODEC.dumps(value, sort_keys=sort_keys, indent=indent, default=default)
