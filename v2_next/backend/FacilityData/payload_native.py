"""Select the optional compiled payload engine when this process starts."""

import importlib
import os
from types import BuiltinFunctionType, ModuleType


engine = os.environ.get("SFL_PAYLOAD_ENGINE", "python")
native: ModuleType | None = None
if engine == "rust":
    try:
        native = importlib.import_module("sfl_payload_native")
    except (ImportError, OSError) as error:
        raise RuntimeError(
            "SFL_PAYLOAD_ENGINE=rust requires a loadable sfl_payload_native extension"
        ) from error
    for function in ("unicode_string_profile", "string_storage_width",
                     "json_string_escape_extra", "csv_record_sizes_if_exact"):
        if not isinstance(getattr(native, function, None), BuiltinFunctionType):
            raise RuntimeError(f"sfl_payload_native is missing compiled function {function}")
elif engine != "python":
    raise RuntimeError(f"Invalid SFL_PAYLOAD_ENGINE {engine!r}; expected 'python' or 'rust'")
