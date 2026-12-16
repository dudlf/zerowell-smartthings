"""Prepare SmartThings resources locally. Only --register writes to SmartThings."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess
import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "config" / "smartthings"
OUT = ROOT / "cloudflare" / ".local"


def build(folder):
    generator = runpy.run_path(str(SRC / "generate.py"))
    files = {}
    for control in generator["CONTROLS"]:
        files[control.capability] = {}
        for kind, doc in generator["documents"](control):
            dest = folder / f"{control.capability}.{kind}.json"
            dest.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf8")
            files[control.capability][kind] = dest
    for name in ("airflow", "tank"):
        files["zerowell" + name.title()] = {
            kind: SRC / (name + suffix + ".json")
            for kind, suffix in [("definition", ""), ("ko", ".ko"), ("en", ".en"),
                                 ("presentation", ".presentation")]}
    return files


def register(folder, files, cli):
    state = folder / "registration.json"
    done = json.loads(state.read_text(encoding="utf8")) if state.exists() else {}

    def step(key, operation, path, target=None):
        if key in done:
            return done[key]
        print(key, flush=True)
        result = folder / (key + ".result.json")
        args = [cli, operation, *([target] if target else []), "-i", str(path), "-j", "-o", str(result)]
        subprocess.run(args, check=True)
        value = True
        if not target:
            data = json.loads(result.read_text(encoding="utf-8-sig"))
            value = data["vid"] if key == "view" else data["id"]
        done[key] = value
        tmp = state.with_suffix(".tmp")
        tmp.write_text(json.dumps(done, indent=2), encoding="utf8")
        tmp.replace(state)
        return value

    namespace = None
    for name, docs in files.items():
        cap = step(name, "capabilities:create", docs["definition"])
        prefix, _, suffix = cap.partition(".")
        if suffix != name or (namespace and namespace != prefix):
            raise SystemExit(f"Unexpected capability ID: {cap}. Check registration.json")
        namespace = prefix
        for lang in ("en", "ko"):
            step(name + lang, "capabilities:translations:upsert", docs[lang], cap)
        step(name + "View", "capabilities:presentation:create", docs["presentation"], cap)
    template = (SRC.parent / "smartthings-device-profile.yaml").read_text(encoding="utf8")
    profile = yaml.safe_load(template.replace("YOUR_NAMESPACE", namespace))
    config = folder / "device-config.json"
    config.write_text((SRC / config.name).read_text(encoding="utf8").replace(
        "YOUR_NAMESPACE", namespace), encoding="utf8")
    vid = step("view", "presentation:device-config:create", config)
    profile["metadata"].update(vid=vid, mnmn="SmartThingsCommunity")
    dest = folder / "profile.json"
    dest.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf8")
    pid = step("profile", "deviceprofiles:create", dest)
    for lang in ("en", "ko"):
        step("profile" + lang, "deviceprofiles:translations:upsert", SRC / f"profile.{lang}.json", pid)
    print(f"ST_DEVICE_PROFILE_ID={pid}\nST_ZEROWELL_NAMESPACE={namespace}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--cli", default="smartthings")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    files = build(OUT)
    if args.register:
        register(OUT, files, args.cli)
    else:
        print(f"Prepared {len(files)} capabilities locally. No account changes.")
