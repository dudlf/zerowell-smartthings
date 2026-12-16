"""Create a local setup form, then build the Worker secrets file once."""
import argparse
import json
from pathlib import Path
import secrets
from dotenv import dotenv_values

OUT = Path(__file__).resolve().parent / ".local"
KEYS = ("TUYA_ACCESS_ID", "TUYA_ACCESS_SECRET", "DEVICE_ID", "ST_DEVICE_PROFILE_ID",
        "ST_ZEROWELL_NAMESPACE", "OAUTH_CLIENT_ID", "OAUTH_CLIENT_SECRET",
        "ST_CLIENT_ID", "ST_CLIENT_SECRET")


def prepare(folder, finish=False):
    folder.mkdir(exist_ok=True)
    form = folder / "setup.env"
    dest = folder / "secrets.json"
    pin = folder / "PIN.txt"
    if dest.exists() or pin.exists():
        raise SystemExit("Already prepared. Existing secrets and PIN kept.")
    if not finish:
        if not form.exists():
            defaults = dict(OAUTH_CLIENT_ID="nuckelavee-st-client",
                            OAUTH_CLIENT_SECRET=secrets.token_hex(32))
            with form.open("x", encoding="utf8") as f:
                for key in KEYS:
                    f.write(f"{key}={defaults.get(key, '')}\n")
        print("Open .local/setup.env locally. Do not share it.")
        return
    cfg = dotenv_values(form, encoding="utf-8-sig", interpolate=False)
    missing = [key for key in KEYS if not (cfg.get(key) or "").strip()]
    if missing:
        raise SystemExit("Missing: " + ", ".join(missing))
    values = {k: cfg[k].strip() for k in KEYS}
    if not values["DEVICE_ID"].isalnum() or len(values["OAUTH_CLIENT_SECRET"]) < 32:
        raise SystemExit("Check DEVICE_ID and OAUTH_CLIENT_SECRET.")
    values["ADMIN_PIN"] = str(secrets.randbelow(900000) + 100000)
    with dest.open("x", encoding="utf8") as f:
        json.dump(values, f, indent=2)
    with pin.open("x", encoding="ascii") as f:
        f.write(values["ADMIN_PIN"] + "\n")
    print("Ready. Keep .local private.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--finish", action="store_true")
    prepare(OUT, parser.parse_args().finish)
