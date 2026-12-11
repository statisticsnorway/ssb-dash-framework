import importlib
import warnings


def test_hb_method_is_exported_from_experimental_package() -> None:
    package = importlib.import_module("ssb_dash_framework")
    experimental = importlib.import_module("ssb_dash_framework.experimental")
    hb_module = importlib.import_module("ssb_dash_framework.modules.hb")
    experimental_hb_module = importlib.import_module(
        "ssb_dash_framework.experimental.modules.hb"
    )

    assert not hasattr(package, "HBMethod")
    assert experimental.HBMethod is experimental_hb_module.HBMethod
    assert not hasattr(hb_module, "HBMethod")


def test_legacy_hb_module_warns_and_points_to_supported_api() -> None:
    with warnings.catch_warnings(record=True) as captured_warnings:
        warnings.simplefilter("always", FutureWarning)
        legacy_module = importlib.import_module(
            "ssb_dash_framework.experimental.modules.hb_method"
        )
        importlib.reload(legacy_module)

    assert any(
        issubclass(captured_warning.category, FutureWarning)
        and "ssb_dash_framework.experimental import HBMethod"
        in str(captured_warning.message)
        for captured_warning in captured_warnings
    )
