from phase2.corpus_profile import headings, normalize_heading


def test_normalize_heading():
    assert normalize_heading("1. Running Tests 🧪") == "running tests"
    assert normalize_heading("Build & Run") == "build & run"
    assert normalize_heading("Project Structure:") == "project structure"


def test_headings_skip_code_fences():
    md = "# Title\n## Setup\n```bash\n## not a heading\n```\n## Testing ##\n### Sub\n"
    assert headings(md) == ["setup", "testing"]
