"""
DevPilot AI — Test Suite Root Configuration
Sets environment variable to mark internal test runner execution context for trusted local dev unit tests.
Flask application routes explicitly ignore this environment variable and hardcode trusted_local_dev_mode=False.
"""

import os

os.environ["DEVPILOT_TRUSTED_LOCAL_DEV"] = "1"

