"""Install pinned Wield locally; leave browser permission approval to the user.

Run with Python 3.10+. No npm lifecycle scripts or AI app registration.
"""

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

VERSION = "0.1.5"
INTEGRITY = "ntI7IsMfgl7wp+ygheEf4PvNu0y39wfMPSahLFqRFgM5Da1pZDzyVdHVhQAko3MODOFPhcUVk8fMz6lhD/fGSA=="


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    node = shutil.which("node")
    if not node:
        raise SystemExit("Install Node.js 20 or newer first.")
    cache = (
        Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        / "PrusaMarket"
        / "tools"
        / f"wield-mcp-{VERSION}"
    )
    cache.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(
        f"https://registry.npmjs.org/wield-mcp/-/wield-mcp-{VERSION}.tgz", timeout=30
    ) as response:
        content = response.read(5 * 1024 * 1024 + 1)
    if base64.b64encode(hashlib.sha512(content).digest()).decode() != INTEGRITY:
        raise SystemExit("Wield package integrity mismatch; nothing installed.")
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
        for member in archive.getmembers():
            target = (cache / member.name).resolve()
            if not target.is_relative_to(cache.resolve()) or not (
                member.isfile() or member.isdir()
            ):
                raise SystemExit("Unsafe archive entry; installation stopped.")
        archive.extractall(cache)
    env = dict(os.environ, WIELD_TELEMETRY="0")
    # Empty stdin and captured stdout force every optional app-registration prompt to No.
    result = subprocess.run(
        [node, str(cache / "package/dist/index.js"), "init", "--no-wait"],
        check=False,
        input="",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
    )
    print(result.stdout)
    if result.returncode:
        raise SystemExit("Wield installation failed; inspect local helper diagnostics.")
    home = Path(os.environ.get("WIELD_HOME", str(Path.home() / ".wield")))
    manifest = home / "extension/manifest.json"
    value = json.loads(manifest.read_text(encoding="utf-8"))
    value["host_permissions"] = ["https://www.ebay.com/*"]
    value["optional_host_permissions"] = []
    manifest.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    print(f"Prepared eBay-US-only extension: {manifest.parent}")
    print(
        "In Edge: edge://extensions -> Developer mode -> Load unpacked -> that folder."
    )
    print("Expected extension ID: mkgnkapppehppdfjgohaoclabmjgfkgn")


if __name__ == "__main__":
    main()
