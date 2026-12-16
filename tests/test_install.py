import json
from pathlib import Path
import subprocess

import pytest

from cloudflare import prepare, register


def test_private_setup(tmp_path):
    prepare.prepare(tmp_path)
    form = tmp_path / "setup.env"
    original = form.read_text()
    prepare.prepare(tmp_path)
    assert form.read_text() == original
    with pytest.raises(SystemExit, match="Missing"):
        prepare.prepare(tmp_path, True)
    form.write_text("\n".join(s + "sample" if s.endswith("=") else s for s in original.splitlines()))
    prepare.prepare(tmp_path, True)
    values = json.loads((tmp_path / "secrets.json").read_text())
    assert values["DEVICE_ID"] == "sample"
    assert len(values["ADMIN_PIN"]) == 6
    assert values["ADMIN_PIN"] == (tmp_path / "PIN.txt").read_text().strip()
    with pytest.raises(SystemExit, match="Already prepared"):
        prepare.prepare(tmp_path, True)


def test_registration_resume(tmp_path, monkeypatch):
    files = register.build(tmp_path)
    calls = []

    def fake_cli(args, check):
        doc = json.loads(Path(args[args.index("-i") + 1]).read_text(encoding="utf8"))
        op = args[1]
        calls.append(op)
        response = {}
        if op == "capabilities:create":
            name = "zerowell" + doc["name"].split()[1]
            response["id"] = "example1." + name
        if op == "presentation:device-config:create":
            response["vid"] = "example-view"
            assert "YOUR_NAMESPACE" not in str(doc)
            actions = [a for a in doc["automation"]["actions"] if "." in a["capability"]]
            assert len(actions) == 9
            for action in actions:
                key = action["capability"].split(".")[1]
                data = json.loads(files[key]["presentation"].read_text(encoding="utf8"))
                assert action["patch"][0]["value"] == data["automation"]["actions"][0]["list"]["command"]
        if op == "deviceprofiles:create":
            assert doc["metadata"]["vid"] == "example-view"
            ids = {c["id"] for c in doc["components"][0]["capabilities"] if "." in c["id"]}
            assert ids == {"example1." + k for k in files}
            response["id"] = "example-profile"
        Path(args[-1]).write_text(json.dumps(response))

    monkeypatch.setattr(subprocess, "run", fake_cli)
    register.register(tmp_path, files, "mock")
    register.register(tmp_path, files, "mock")
    assert calls.count("capabilities:create") == 10
    assert len(calls) == 44
