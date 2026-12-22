"""Settings for the test suite: no MySQL server, .env file or Cloudinary account needed."""
import os

os.environ.setdefault("SECRET_KEY", "test-only-key-that-is-long-enough-for-hs256")
os.environ.setdefault("DB_PASSWORD", "unused")
for name in ("CLOUD_NAME", "API_KEY", "API_SECRET"):
    os.environ[f"CLOUDINARY_{name}"] = "test"

from .settings import *  # noqa: E402,F401,F403

DATABASES = {
    "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
