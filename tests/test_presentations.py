import json
import runpy
from pathlib import Path

from nuckelavee.controls import CONTROLS


def test_automation_actions_reference_commands():
    folder = Path(__file__).resolve().parents[1] / "config" / "smartthings"
    documents = runpy.run_path(str(folder / "generate.py"))["documents"]
    airflow = json.loads((folder / "airflow.presentation.json").read_text(encoding="utf-8"))
    presentations = [(airflow, "setAirflow")]
    for control in CONTROLS:
        presentations.append((dict(documents(control))["presentation"], control.command))
    for presentation, expected in presentations:
        action = presentation["automation"]["actions"][0]["list"]
        assert action["command"] == expected
        assert action["argumentType"] == "string"
        assert "name" not in action
        detail = presentation["detailView"][0]
        assert detail[detail["displayType"]]["command"]["name"] == expected
