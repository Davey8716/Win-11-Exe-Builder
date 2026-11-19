"""Compatibility rules shared by current state and portable saved setups."""
from .output_name import output_folder_name


def normalize_setup(setup, mode):
    if not isinstance(setup, dict):
        return setup
    setup = dict(setup)
    setup.setdefault("name_mode", "folder")
    if setup["name_mode"] == "folder" and isinstance(setup.get("output", ""), str):
        setup["name"] = output_folder_name(setup.get("output", ""))
    if mode == "python":
        setup.setdefault("console_mode", "windowed")
    elif setup.get("trim") is True:
        setup["self_contained"] = True
    return setup


def settings_are_valid(setup, mode):
    if setup.get("name_mode", "folder") not in ("folder", "custom"):
        return False
    if mode == "python":
        return setup.get("console_mode", "windowed") in ("windowed", "console")
    return (all(type(setup.get(key)) is bool for key in
                ("self_contained", "single_file", "trim"))
            and (not setup["trim"] or setup["self_contained"]))
