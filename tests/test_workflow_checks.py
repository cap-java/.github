import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


class WorkflowChecksTest(unittest.TestCase):
    def load(self, name):
        return yaml.safe_load(
            (ROOT / ".github/workflows" / name).read_text()
        )

    def events(self, name):
        # BaseLoader preserves YAML 1.2's `on` key without YAML 1.1 coercion.
        return yaml.load(
            (ROOT / ".github/workflows" / name).read_text(),
            Loader=yaml.BaseLoader,
        )["on"]

    def test_local_lint_caller_and_separate_tests(self):
        workflow = self.load("checks.yml")
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertEqual(
            workflow["jobs"]["lint"]["uses"],
            "./.github/workflows/workflow-lint.yml",
        )
        self.assertNotIn("needs", workflow["jobs"]["test"])
        self.assertNotIn("codeql", workflow["jobs"])
        self.assertIn("unittest discover", workflow["jobs"]["test"]["steps"][-1]["run"])

    def test_lint_is_reusable_and_read_only(self):
        workflow = self.load("workflow-lint.yml")
        self.assertEqual(set(self.events("workflow-lint.yml")), {"workflow_call"})
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        job = workflow["jobs"]["lint"]
        self.assertEqual(job["runs-on"], "ubuntu-latest")
        self.assertEqual(job["timeout-minutes"], 5)
        self.assertNotIn("needs", job)
        self.assertNotIn("environment", job)

    def test_checkout_uses_caller_repository_without_credentials(self):
        step = self.load("workflow-lint.yml")["jobs"]["lint"]["steps"][0]
        self.assertRegex(step["uses"], r"^actions/checkout@[0-9a-f]{40}$")
        self.assertEqual(step["with"], {"persist-credentials": False})

    def test_linter_archive_is_pinned_and_verified_before_extraction(self):
        steps = self.load("workflow-lint.yml")["jobs"]["lint"]["steps"]
        install = steps[1]
        self.assertRegex(install["env"]["ACTIONLINT_VERSION"], r"^\d+\.\d+\.\d+$")
        self.assertRegex(install["env"]["ACTIONLINT_SHA256"], r"^[0-9a-f]{64}$")
        self.assertEqual(install["working-directory"], "${{ runner.temp }}")
        script = install["run"]
        self.assertIn("curl --fail", script)
        self.assertIn("sha256sum --check --strict", script)
        self.assertLess(script.index("sha256sum"), script.index("tar -xzf"))
        self.assertEqual(steps[2]["run"], '"$RUNNER_TEMP/actionlint" -color')

    def test_tampered_archive_is_not_extracted(self):
        install = self.load("workflow-lint.yml")["jobs"]["lint"]["steps"][1]
        with tempfile.TemporaryDirectory() as directory:
            tools = Path(directory) / "tools"
            tools.mkdir()
            for name, script in {
                "curl": 'printf tampered > "${@: -1}"',
                "tar": 'touch "$EXTRACTION_MARKER"',
            }.items():
                tool = tools / name
                tool.write_text("#!/bin/bash\n" + script + "\n")
                tool.chmod(0o755)
            marker = Path(directory) / "extracted"
            result = subprocess.run(
                ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail",
                 "-c", install["run"]],
                cwd=directory,
                env={
                    **os.environ, **install["env"],
                    "PATH": str(tools) + os.pathsep + os.environ["PATH"],
                    "EXTRACTION_MARKER": str(marker),
                },
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("FAILED", result.stdout)
            self.assertFalse(marker.exists())

    def test_actions_scan_runs_independently_and_weekly(self):
        workflow = self.load("codeql.yml")
        events = self.events("codeql.yml")
        self.assertEqual(
            set(events), {"push", "pull_request", "workflow_dispatch", "schedule"}
        )
        self.assertEqual(events["push"]["branches"], ["main"])
        self.assertEqual(events["schedule"], [{"cron": "27 16 * * 1"}])
        job = workflow["jobs"]["codeql"]
        self.assertNotIn("needs", job)
        self.assertEqual(job["permissions"], {
            "contents": "read", "security-events": "write",
        })
        self.assertEqual(job["steps"][0]["with"], {"persist-credentials": False})
        self.assertEqual(job["steps"][-1]["with"], {
            "language": "actions", "queries": "security-extended",
        })

    def test_codeql_build_modes(self):
        action = yaml.safe_load(
            (ROOT / "actions/scan-with-codeql/action.yml").read_text()
        )
        init = next(step for step in action["runs"]["steps"]
                    if step["name"] == "Initialize CodeQL")
        self.assertEqual(init["with"]["build-mode"],
                         "${{ inputs.language == 'java-kotlin' && 'manual' || 'none' }}")

    def test_external_actions_in_new_workflows_are_sha_pinned(self):
        for name in ("checks.yml", "codeql.yml", "workflow-lint.yml"):
            with self.subTest(workflow=name):
                for job in self.load(name)["jobs"].values():
                    for step in job.get("steps", []):
                        reference = step.get("uses", "")
                        if reference and not reference.startswith("./"):
                            self.assertIsNotNone(re.fullmatch(r"[^@]+@[0-9a-f]{40}", reference))


if __name__ == "__main__":
    unittest.main()
