import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


class ReleaseVersionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = yaml.safe_load(
            (ROOT / ".github/workflows/release.yml").read_text()
        )
        cls.step = next(
            step for step in workflow["jobs"]["verify-version"]["steps"]
            if step.get("name") == "Verify pom.xml revision matches release tag"
        )

    def verify(self, tag, revision):
        with tempfile.TemporaryDirectory() as directory:
            maven = Path(directory) / "mvn"
            maven.write_text('#!/bin/bash\nprintf "%s" "$TEST_REVISION"\n')
            maven.chmod(0o755)
            env = {
                **os.environ,
                "PATH": directory + os.pathsep + os.environ["PATH"],
                "TAG_NAME": tag,
                "TEST_REVISION": revision,
            }
            return subprocess.run(
                ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c",
                 self.step["run"]],
                cwd=directory,
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
            )

    def test_tag_environment(self):
        self.assertEqual(
            self.step["env"]["TAG_NAME"], "${{ github.event.release.tag_name }}"
        )
        self.assertNotIn("${{", self.step["run"])

    def test_matching_version(self):
        result = self.verify("1.2.3", "1.2.3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Tag:      1.2.3", result.stdout)
        self.assertIn("Revision: 1.2.3", result.stdout)

    def test_mismatching_version(self):
        result = self.verify("1.2.3", "1.2.4")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("::error::Release tag '1.2.3'", result.stdout)
        self.assertIn("does not match pom.xml <revision> '1.2.4'", result.stdout)

    def test_special_characters(self):
        for tag in ('1.2.3"beta', "1.2.3'beta", "1.2.3$HOME", "1.2.3$()",
                    "1.2.3`printf`", "1.2.3;beta", "1.2.3*beta"):
            for revision in (tag, "1.2.3"):
                with self.subTest(tag=tag, revision=revision):
                    result = self.verify(tag, revision)
                    self.assertEqual(
                        result.returncode, int(tag != revision), result.stderr
                    )
                    self.assertIn(f"Tag:      {tag}\n", result.stdout)
                    self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
