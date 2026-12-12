"""The JSON codec writes with pydantic-core, in the form lib_log_rich files have always had.

pydantic-core ships free-threaded wheels, so one encoder serves every interpreter. The value is
shaped first, so the bytes match what orjson wrote: ``null`` for NaN and infinity, ISO text for
datetimes (UTC as ``+00:00``, which Python 3.10 can read back), the string form of a UUID, an
Enum's value. The golden strings below are orjson's own output for the same values.
"""

from __future__ import annotations

import datetime as dt
import enum
import math
import sys
import sysconfig
import uuid
from importlib import metadata

import pytest
from packaging.requirements import Requirement

from lib_log_rich.domain import json_codec
from tests.os_markers import OS_AGNOSTIC

pytestmark = [OS_AGNOSTIC]

_FREE_THREADED = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))


class _Colour(enum.Enum):
    RED = "red"


class _Opaque:
    def __str__(self) -> str:
        return "opaque"


_SHARED = {
    "text": "plain",
    "unicode": "grüße ☃",
    "control": "a\x00b\nc",
    "int": 42,
    "negative": -7,
    "float": 0.30000000000000004,
    "big_float": 1e20,
    "bool": True,
    "none": None,
    "list": [1, "two", 3.5, None],
    "nested": {"b": 2, "a": {"z": 1, "y": [{"k": "v"}]}},
    "nan": math.nan,
    "inf": math.inf,
    "neg_inf": -math.inf,
    "aware": dt.datetime(2025, 9, 30, 12, 0, 5, 6, tzinfo=dt.timezone.utc),
    "naive": dt.datetime(2025, 9, 30, 12, 0, 5),
    "date": dt.date(2025, 9, 30),
    "time": dt.time(12, 0, 5),
    "uuid": uuid.UUID(int=1),
    "enum": _Colour.RED,
    "empty_list": [],
    "empty_dict": {},
}

# orjson.dumps(_SHARED, option=orjson.OPT_SORT_KEYS), the form earlier releases wrote.
_SHARED_SORTED = (
    '{"aware":"2025-09-30T12:00:05.000006+00:00","big_float":1e+20,"bool":true,'
    '"control":"a\\u0000b\\nc","date":"2025-09-30","empty_dict":{},"empty_list":[],"enum":"red",'
    '"float":0.30000000000000004,"inf":null,"int":42,"list":[1,"two",3.5,null],'
    '"naive":"2025-09-30T12:00:05","nan":null,"neg_inf":null,"negative":-7,'
    '"nested":{"a":{"y":[{"k":"v"}],"z":1},"b":2},"none":null,"text":"plain","time":"12:00:05",'
    '"unicode":"grüße ☃","uuid":"00000000-0000-0000-0000-000000000001"}'
)


def test_the_codec_writes_the_bytes_orjson_wrote() -> None:
    assert json_codec.dumps(_SHARED, sort_keys=True) == _SHARED_SORTED


def test_an_indented_document_matches_orjson_indent_2() -> None:
    expected = '{\n  "b": [\n    1,\n    {\n      "c": null\n    }\n  ],\n  "a": "x"\n}'

    assert json_codec.dumps({"b": [1, {"c": None}], "a": "x"}, indent=True) == expected


def test_a_utc_timestamp_keeps_the_offset_python_3_10_can_read() -> None:
    stamp = dt.datetime(2025, 9, 30, 12, 0, 5, tzinfo=dt.timezone.utc)

    written = json_codec.dumps({"t": stamp})

    assert written == '{"t":"2025-09-30T12:00:05+00:00"}'
    assert dt.datetime.fromisoformat(written[6:-2]) == stamp


def test_non_finite_floats_are_written_as_null_at_any_depth() -> None:
    assert json_codec.dumps({"a": [math.nan, {"b": math.inf}], "c": -math.inf}) == '{"a":[null,{"b":null}],"c":null}'


def test_a_caller_default_converts_what_json_has_no_form_for() -> None:
    payload = {"raw": b"\x00", "obj": object.__new__(_Opaque), "set": {1}}

    assert json_codec.dumps(payload, default=str) == '{"raw":"b\'\\\\x00\'","obj":"opaque","set":"{1}"}'


@pytest.mark.parametrize("value", [b"\x00", {1}, object()], ids=["bytes", "set", "object"])
def test_a_value_json_has_no_form_for_raises_type_error_without_a_default(value: object) -> None:
    with pytest.raises(TypeError):
        json_codec.dumps({"raw": value})


def test_text_with_a_lone_surrogate_raises_type_error() -> None:
    with pytest.raises(TypeError):
        json_codec.dumps({"s": "\ud800"})


def _nested_list(depth: int, leaf: object) -> object:
    value = leaf
    for _ in range(depth):
        value = [value]
    return value


def test_a_value_nested_past_pydantic_cores_limit_is_still_written() -> None:
    # 300 levels is past pydantic-core's write limit on every platform (98 on Windows, 254 on
    # Linux), so this takes the standard-library path everywhere.
    written = json_codec.dumps({"deep": _nested_list(300, math.nan)})

    assert written == '{"deep":' + "[" * 300 + "null" + "]" * 300 + "}"


def test_an_indented_value_nested_past_pydantic_cores_limit_is_indented_by_two() -> None:
    written = json_codec.dumps(_nested_list(300, 1), indent=True)

    assert written.splitlines()[:3] == ["[", "  [", "    ["]


def test_a_lone_surrogate_nested_past_pydantic_cores_limit_raises_type_error() -> None:
    with pytest.raises(TypeError):
        json_codec.dumps(_nested_list(300, "\ud800"))


def test_non_string_keys_are_spelled_as_json_spells_them() -> None:
    assert json_codec.dumps({1: "a", False: "b", None: "c", 1.5: "d"}) == '{"1":"a","false":"b","null":"c","1.5":"d"}'


def test_a_key_json_has_no_spelling_for_raises_type_error() -> None:
    with pytest.raises(TypeError):
        json_codec.dumps({(1, 2): "x"})


def test_an_integer_beyond_64_bits_is_written_exactly() -> None:
    assert json_codec.dumps([2**70]) == "[1180591620717411303424]"


def test_importing_the_package_leaves_the_gil_off_on_a_free_threaded_build() -> None:
    if not _FREE_THREADED:
        pytest.skip("only a free-threaded build can turn the GIL back on")
    is_gil_enabled = getattr(sys, "_is_gil_enabled")  # noqa: B009 - absent before 3.13

    assert is_gil_enabled() is False


def test_no_python_version_or_extra_installs_orjson() -> None:
    requirements = [Requirement(line) for line in metadata.requires("lib_log_rich") or []]

    assert [req for req in requirements if req.name == "orjson"] == []
