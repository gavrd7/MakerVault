import unittest

from ci_change_scope import docs_only


def change(path, old=b"100644", new=b"100644", status=b"M"):
    return b":" + old + b" " + new + b" abcd ef01 " + status + b"\0" + path + b"\0"


class DocumentationScopeTests(unittest.TestCase):
    def test_documentation_only(self):
        self.assertTrue(docs_only(change(b"README.md")))
        self.assertTrue(docs_only(change(b"docs/ROADMAP.md") + change(
            b"docs/guide/assets/screenshots/photo.webp", b"000000", status=b"A"
        )))

    def test_runtime_and_mixed_changes(self):
        for path in (
            b"backend/core/models.py", b"frontend/package.json",
            b"requirements.txt", b"docs/requirements.txt", b"mkdocs.yml",
            b".github/workflows/ci.yml", b"scripts/ci_change_scope.py",
            b"docs/guide/assets/guide.css", b"docs/runtime.json",
            b"docs/.hidden.md", b"docker-compose.yml",
        ):
            with self.subTest(path=path):
                self.assertFalse(docs_only(change(b"README.md") + change(path)))

    def test_renamed_runtime_file_reported_as_delete_and_add(self):
        self.assertFalse(docs_only(
            change(b"backend/module.py", new=b"000000", status=b"D")
            + change(b"docs/module.md", old=b"000000", status=b"A")
        ))

    def test_nonregular_modes_and_unknown_changes(self):
        self.assertFalse(docs_only(change(b"README.md", new=b"120000")))
        self.assertFalse(docs_only(change(b"README.md", new=b"100755")))
        self.assertFalse(docs_only(change(b"docs/guide/linked.md", new=b"160000")))
        self.assertFalse(docs_only(change(b"README.md", status=b"T")))

    def test_empty_or_malformed_diff_fails_closed(self):
        for raw in (b"", b"README.md", change(b"README.md")[:-1], b":x\0README.md\0"):
            self.assertFalse(docs_only(raw))

    def test_newline_does_not_hide_runtime_change(self):
        self.assertFalse(docs_only(
            change(b"README.md") + change(b"backend/a\nREADME.md")
        ))


if __name__ == "__main__":
    unittest.main()
