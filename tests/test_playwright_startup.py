"""Exercise Docker browser selection without downloading a browser."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "plugins/playwright/install_browser.py"


class BrowserStartupTest(unittest.TestCase):
    def test_config_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.yaml"
            (Path(directory) / "playwright.py").write_text(
                "import sys\nprint(' '.join(sys.argv[1:]))\n", encoding="utf-8"
            )
            for yaml, env, cli, expected in [
                ("", None, [], ""),
                ("disabled", "enabled", [], "install --only-shell chromium"),
                ("enabled", None, [], "install --only-shell chromium"),
                ("enabled", "disabled", [], ""),
                ("disabled", "enabled", ["playwrightBrowserEnabled=disabled"], ""),
                ("disabled", "disabled", ["playwrightBrowserEnabled=enabled",
                                          "playwrightBrowser=firefox"], "install firefox"),
            ]:
                with self.subTest(yaml=yaml, env=env, cli=cli):
                    config.write_text(
                        f"playwrightBrowserEnabled: {yaml}\n" if yaml else "{}\n",
                        encoding="utf-8",
                    )
                    environment = {"PYTHONPATH": os.pathsep.join([directory, str(ROOT / "src")])}
                    if env:
                        environment["OMEGA_playwrightBrowserEnabled"] = env
                    result = subprocess.run(
                        [sys.executable, str(INSTALLER), f"config={config}", *cli],
                        env=environment, capture_output=True, text=True, check=True,
                    )
                    self.assertEqual(result.stdout.strip(), expected)
