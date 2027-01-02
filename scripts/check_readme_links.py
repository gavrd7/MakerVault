"""Check local file targets in GitHub README Markdown and embedded HTML."""

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

import markdown


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets = []

    def handle_starttag(self, tag, attrs):
        self.targets.extend(
            value for key, value in attrs if key in {"href", "src"} and value
        )


def main():
    root = Path(__file__).resolve().parents[1]
    parser = Links()
    parser.feed(markdown.markdown((root / "README.md").read_text(), extensions=["fenced_code"]))
    missing = []
    for value in parser.targets:
        url = urlsplit(value)
        if url.scheme or url.netloc or not url.path:
            continue
        target = (root / unquote(url.path)).resolve()
        if not target.is_relative_to(root) or not target.exists():
            missing.append(value)
    if missing:
        raise SystemExit("Missing or invalid README local targets: " + ", ".join(missing))
    print("Checked README local file and image targets.")


if __name__ == "__main__":
    main()
