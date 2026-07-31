from __future__ import annotations

import csv
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = PROJECT_ROOT / "plugin-src" / "instagram-brand-studio"
INGEST_SCRIPTS = (
    PLUGIN_ROOT / "skills" / "ingest-instagram-content" / "scripts"
)
BUILD_SCRIPT = INGEST_SCRIPTS / "build_manifest.py"
VALIDATE_SCRIPT = INGEST_SCRIPTS / "validate_manifest.py"
FIXTURES = PROJECT_ROOT / "tests" / "fixtures"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.input = self.root / "workspace" / "inputs" / "instagram-export"
        shutil.copytree(FIXTURES / "instagram-export", self.input)
        self.output = self.root / "workspace" / "catalog" / "media-manifest.jsonl"

    def tearDown(self):
        self.temp.cleanup()

    def run_build(self):
        return subprocess.run(
            [
                sys.executable,
                str(BUILD_SCRIPT),
                "--project-root",
                str(self.root),
                "--input",
                str(self.input),
                "--output",
                str(self.output),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    def records(self):
        return [
            json.loads(line)
            for line in self.output.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_ingest_is_idempotent_and_covers_duplicates(self):
        first = self.run_build()
        first_content = self.output.read_text(encoding="utf-8")
        second = self.run_build()
        self.assertEqual(first_content, self.output.read_text(encoding="utf-8"))

        summary = json.loads(second.stdout)
        records = self.records()
        represented = len(records) + sum(
            len(record.get("duplicate_locators", [])) for record in records
        )
        self.assertEqual(summary["discovered_locators"], 5)
        self.assertEqual(summary["duplicates"], 1)
        self.assertEqual(represented, summary["discovered_locators"])
        self.assertEqual(len({record["content_id"] for record in records}), len(records))

    def test_manifest_contract_and_partial_limitations(self):
        self.run_build()
        result = subprocess.run(
            [sys.executable, str(VALIDATE_SCRIPT), str(self.output)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for record in self.records():
            self.assertIn(
                record["analysis_status"],
                {"analyzed", "partial", "blocked", "needs-user"},
            )
            if record["analysis_status"] in {"partial", "blocked"}:
                self.assertTrue(record["analysis_limitations"])
        video = next(record for record in self.records() if record["media_type"] == "video")
        self.assertEqual(video["transcript_status"], "missing")
        self.assertNotEqual(video["visual_review_status"], "complete")
        self.assertEqual(video["analysis_status"], "needs-user")
        self.assertTrue(
            any("сигнатура контейнера" in item for item in video["analysis_limitations"])
        )
        metadata = next(
            record
            for record in self.records()
            if record["source_locator"].endswith("complete-metadata.json")
        )
        self.assertEqual(metadata["published_at"], "2026-01-01T10:00:00+00:00")
        self.assertEqual(metadata["analysis_status"], "partial")
        self.assertTrue(
            any("media/fake-reel.mp4" in item for item in metadata["analysis_limitations"])
        )

    def test_validator_rejects_invalid_status(self):
        self.run_build()
        record = self.records()[0]
        record["analysis_status"] = "skipped"
        self.output.write_text(json.dumps(record) + "\n", encoding="utf-8")
        validator = load_module("validate_manifest", VALIDATE_SCRIPT)
        errors = validator.validate_manifest(self.output)
        self.assertTrue(any("invalid analysis_status" in error for error in errors))

    def test_invalid_container_cannot_preserve_stale_analyzed_status(self):
        self.run_build()
        records = self.records()
        video = next(record for record in records if record["media_type"] == "video")
        video["analysis_status"] = "analyzed"
        video["analysis_limitations"] = []
        video["evidence_card"] = "workspace/evidence/content-cards/stale.md"
        video["transcript_status"] = "complete"
        video["visual_review_status"] = "complete"
        self.output.write_text(
            "".join(json.dumps(record) + "\n" for record in records), encoding="utf-8"
        )
        self.run_build()
        refreshed = next(
            record for record in self.records() if record["media_type"] == "video"
        )
        self.assertEqual(refreshed["analysis_status"], "needs-user")
        self.assertNotEqual(refreshed["visual_review_status"], "complete")


class PolicyFixtureTests(unittest.TestCase):
    def test_empty_insight_is_not_zero(self):
        with (FIXTURES / "insights.csv").open(encoding="utf-8", newline="") as handle:
            row = next(csv.DictReader(handle))
        self.assertEqual(row["saves"], "")
        self.assertEqual(row["shares"], "0")
        self.assertEqual(row["measurement_window_days"], "7")

    def test_brand_dna_evidence_confidence(self):
        claims = json.loads((FIXTURES / "brand-dna.json").read_text(encoding="utf-8"))
        for claim in claims:
            evidence = claim["evidence_content_ids"]
            if len(evidence) == 1 and claim["kind"] != "fact":
                self.assertEqual(claim["confidence"], "low")

    def test_partial_visual_fixture_is_explicit(self):
        record = json.loads(
            (FIXTURES / "partial-visual-record.json").read_text(encoding="utf-8")
        )
        self.assertEqual(record["visual_review_status"], "sampled")
        self.assertEqual(record["transcript_status"], "partial")
        self.assertEqual(record["analysis_status"], "partial")
        self.assertTrue(record["analysis_limitations"])

    def test_script_fixture_has_required_sections_and_three_hooks(self):
        text = (FIXTURES / "reels-script-15s.md").read_text(encoding="utf-8")
        for required in (
            "## Hooks",
            "## Сценарий",
            "Spoken script",
            "Кадр / B-roll",
            "## Caption",
            "CTA",
            "## A/B-тест",
            "## Production checklist",
        ):
            self.assertIn(required, text)
        hooks = text.split("## Hooks", 1)[1].split("## Сценарий", 1)[0]
        self.assertEqual(sum(f"{number}." in hooks for number in (1, 2, 3)), 3)


if __name__ == "__main__":
    unittest.main()
