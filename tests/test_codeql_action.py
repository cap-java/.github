import os
from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


class CodeQLActionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.action = yaml.safe_load(
            (ROOT / "actions/scan-with-codeql/action.yml").read_text()
        )
        cls.steps = {
            step["name"]: step for step in cls.action["runs"]["steps"]
        }

    def test_workflow_uses_local_action(self):
        workflow = yaml.safe_load(
            (ROOT / ".github/workflows/checks.yml").read_text()
        )
        steps = workflow["jobs"]["codeql"]["steps"]
        self.assertEqual(steps[-1]["uses"], "./actions/scan-with-codeql")
        self.assertEqual(steps[-1]["with"]["language"], "actions")
        self.assertEqual(steps[-1]["with"]["queries"], "security-extended")
        self.assertFalse(any(
            step.get("uses", "").startswith("github/codeql-action/")
            for step in steps
        ))

    def test_java_inputs_are_optional_for_actions(self):
        for name in ("java-version", "maven-version"):
            self.assertFalse(self.action["inputs"][name]["required"])
        for name in ("Validate Java build inputs", "Set up Java ${{ inputs.java-version }}",
                     "Set up Maven ${{ inputs.maven-version }}", "Install @sap/cds-dk",
                     "Build Java code"):
            self.assertEqual(
                self.steps[name]["if"], "inputs.language == 'java-kotlin'"
            )

    def test_java_input_validation(self):
        step = self.steps["Validate Java build inputs"]
        self.assertEqual(step["env"], {
            "JAVA_VERSION": "${{ inputs.java-version }}",
            "MAVEN_VERSION": "${{ inputs.maven-version }}",
        })
        self.assertEqual(self.action["runs"]["steps"][0], step)
        for java, maven in (("21", "3.9.16"), ("", "3.9.16"), ("21", ""), ("", "")):
            with self.subTest(java=java, maven=maven):
                result = subprocess.run(
                    ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c",
                     step["run"]],
                    env={**os.environ, "JAVA_VERSION": java, "MAVEN_VERSION": maven},
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, int(not java or not maven))
                self.assertEqual(result.stderr, "")
                if result.returncode:
                    self.assertIn("::error::java-version and maven-version", result.stdout)


if __name__ == "__main__":
    unittest.main()
