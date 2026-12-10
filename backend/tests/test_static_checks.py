from app.agents.static_checks import iter_source_files, scan_secrets, unused_exports
from app.services.parser import build_codemap


def test_secrets_detected_masked_and_placeholders_ignored(tmp_path, write_tree):
    write_tree(
        tmp_path,
        {
            "src/config.js": 'const awsKey = "AKIAIOSFODNN7EXAMPLE";\n'
            'const password = "changeme123";\n'
            "const dbPassword = process.env.DB_PASSWORD;\n"
            'const apiKey = "sk-real-looking-value-9876";\n'
            'const url = "mongodb://admin:S3cretPw@db.example.org/app";\n',
            "src/key.js": "const k = `-----BEGIN RSA PRIVATE KEY-----`;\n",
            "package-lock.json": '{"a":"AKIAIOSFODNN7EXAMPLE"}',
        },
    )
    issues = scan_secrets(tmp_path, iter_source_files(tmp_path))
    got = {(i.file, i.line, i.severity) for i in issues}
    assert got == {
        ("src/config.js", 1, "critical"),
        ("src/config.js", 4, "high"),
        ("src/config.js", 5, "high"),
        ("src/key.js", 1, "critical"),
    }
    assert all("AKIAIOSFODNN7EXAMPLE" not in i.evidence and "S3cretPw" not in i.evidence for i in issues)


def test_unused_exports(tmp_path, write_tree):
    write_tree(
        tmp_path,
        {
            "package.json": "{}",
            "src/main.js": "import { used } from './lib';\nused();\n",
            "src/lib.js": "export function used() {}\nexport function dead() {}\nexport const alsoDead = 1;\n",
            "src/orphan.js": "export function neverImported() {}\n",
            "src/all.js": "export function a() {}\n",
            "src/useall.js": "const all = require('./all');\n",
        },
    )
    cm = build_codemap("p", tmp_path)
    issues = unused_exports(cm, {"src/main.js"}, None)
    assert [(i.file, i.severity) for i in issues] == [("src/lib.js", "low")]
    assert "dead" in issues[0].title and "alsoDead" in issues[0].title and "used," not in issues[0].title
    assert unused_exports(cm, set(), {"src/orphan.js"}) == []  # scoped to a file nobody imports