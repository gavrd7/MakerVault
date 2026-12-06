"""Candidate-only adapter: use profiles from the exact checked-out upstream tree."""
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

import build_orca_253_reference_fixture as fixtures
import probe_orca_253_candidate as candidate

def main():
    action, *args = sys.argv[1:]
    if action == "fixtures":
        upstream = Path(args[0]).resolve()
        def opener(request, timeout):
            relative = unquote(urlsplit(request.full_url).path.split("/resources/profiles/", 1)[1])
            root = upstream / "resources/profiles"
            path = (root / relative).resolve()
            if not path.is_relative_to(root.resolve()):
                raise ValueError("Fixture escaped upstream profile tree")
            return path.open("rb")
        for printer in ("k1", "k2"):
            fixtures.generate("/tmp/orca-official-" + printer, printer, opener=opener,
                              preserve_official_values=True)
    elif action == "config":
        version, sha, image = args
        if not re.fullmatch(r"\d+\.\d+\.\d+", version) or not re.fullmatch(r"[a-f0-9]{64}", sha) or not candidate.IMAGE_ID.fullmatch(image):
            raise ValueError("Invalid candidate identity")
        data = {"orcaslicer": {"binary": "/opt/engines/orcaslicer.AppImage", "version": version, "binary_sha256": sha}}
        path = Path(".slicer-staging.env")
        with path.open("x") as stream:
            path.chmod(0o600)
            stream.write(f"MAKERVAULT_SLICER_WORKER_IMAGE={image}\nMAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST={image}\nSLICER_ENGINES_JSON='{json.dumps(data)}'\n")
    elif action == "test":
        version, = args
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ValueError("Invalid candidate version")
        # Only this disposable process accepts the explicitly selected candidate.
        candidate.APPROVED_ORCA_RELEASES = {version}
        for printer in ("k1", "k2"):
            path = Path("/tmp/orca-official-" + printer)
            if candidate.probe(path/"printer.json", path/"filament.json", path/"process.json"):
                raise SystemExit("Native single-tool acceptance failed")
        path = Path("/tmp/orca-official-k2")
        if candidate.probe(path/"printer.json", path/"filament.json", path/"process.json",
                           model="/tmp/orca-two-tool.3mf", second_filament=path/"filament.json"):
            raise SystemExit("Native two-tool acceptance failed")
    else:
        raise ValueError("Unknown candidate action")

if __name__ == "__main__":
    main()
