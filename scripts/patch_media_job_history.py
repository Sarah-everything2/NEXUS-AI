from pathlib import Path

engine_path = Path("integrations/media_generation/engine.py")
test_path = Path("tests/test_media_engine.py")

source = engine_path.read_text(encoding="utf-8-sig")

old = '''def _read_jobs():
    try:
        data = json.loads(JOB_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        return [item for item in data if isinstance(item, dict)]
    except (OSError, ValueError):
        return []
'''

new = '''def _read_jobs():
    try:
        raw = JOB_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        # A missing file is normal on first use.
        return []

    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError(
            "Local video job history is corrupt; refusing to overwrite it."
        ) from exc

    if not isinstance(data, list):
        raise ValueError(
            "Local video job history must contain a JSON list."
        )

    if not all(isinstance(item, dict) for item in data):
        raise ValueError(
            "Local video job history contains an invalid record."
        )

    return data
'''

if old not in source:
    raise SystemExit("PATCH STOPPED: expected _read_jobs() code was not found.")

source = source.replace(old, new, 1)
engine_path.write_text(source, encoding="utf-8")

tests = test_path.read_text(encoding="utf-8-sig")
marker = '\n\nif __name__ == "__main__":'

addition = '''

    def test_missing_job_file_returns_empty_history(self):
        self.assertFalse(self.job_file.exists())
        self.assertEqual(engine._read_jobs(), [])

    def test_corrupt_job_file_fails_closed(self):
        self.job_file.write_text("{broken json", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "corrupt"):
            engine._read_jobs()

    def test_non_list_job_history_fails_closed(self):
        self.job_file.write_text('{"job": "record"}', encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "JSON list"):
            engine._read_jobs()

    def test_invalid_job_record_fails_closed(self):
        self.job_file.write_text(
            '[{"job_id": "valid"}, "invalid-record"]',
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ValueError, "invalid record"):
            engine._read_jobs()
'''

if marker not in tests:
    raise SystemExit("PATCH STOPPED: test insertion point was not found.")

if "test_corrupt_job_file_fails_closed" in tests:
    raise SystemExit("PATCH STOPPED: these tests already appear to exist.")

tests = tests.replace(marker, addition + marker, 1)
test_path.write_text(tests, encoding="utf-8")

print("Job-history integrity patch applied.")
