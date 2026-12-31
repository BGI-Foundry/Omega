"""Install the selected browser on Docker startup using Omega's configuration."""

import subprocess
import sys

from config import config_get_by_key, init_config


def main(args):
    init_config(args)
    if config_get_by_key("playwrightBrowserEnabled", "disabled") != "enabled":
        return

    browser = str(config_get_by_key("playwrightBrowser", "chromium")).strip().lower()
    if browser not in {"chromium", "firefox", "webkit"}:
        raise ValueError("playwrightBrowser must be chromium, firefox, or webkit")
    command = [sys.executable, "-m", "playwright", "install"]
    headless = str(config_get_by_key("playwrightHeadless", True)).strip().lower()
    if browser == "chromium" and headless in {"1", "true", "yes", "on"}:
        command.append("--only-shell")
    subprocess.run([*command, browser], check=True)


if __name__ == "__main__":
    main(sys.argv[1:])
