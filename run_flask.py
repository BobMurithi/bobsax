import json
import os
import socket
import time

# Load local secrets/config (kept outside the project folder).
_config_path = os.path.join(os.path.expanduser("~"), ".bobsave", "config.json")
if os.path.exists(_config_path):
    with open(_config_path, "r", encoding="utf-8") as _fh:
        for _key, _value in json.load(_fh).items():
            os.environ.setdefault(_key, str(_value))

# Defaults so the app can start even when these are not set in the shell.
os.environ.setdefault("SECRET_KEY", "bobsave-local-secret-change-me")
os.environ.setdefault("AI_INTEGRATIONS_OPENAI_API_KEY", "sk-placeholder")
os.environ.setdefault("AI_INTEGRATIONS_OPENAI_BASE_URL", "https://api.openai.com/v1")

# Local PostgreSQL (Docker container bobsave-postgres, 127.0.0.1:5432)
os.environ.setdefault("PGHOST", "127.0.0.1")
os.environ.setdefault("PGDATABASE", "bobsave")
os.environ.setdefault("PGUSER", "bobsave")
os.environ.setdefault("PGPASSWORD", "securepass123")
os.environ.setdefault("PGPORT", "5432")


def wait_for_postgres(timeout=90):
    host = os.environ["PGHOST"]
    port = int(os.environ["PGPORT"])
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            time.sleep(2)
    return False


if __name__ == "__main__":
    print("Waiting for PostgreSQL...", flush=True)
    ready = wait_for_postgres()
    print(f"PostgreSQL reachable: {ready}", flush=True)

    import app as bobsave

    print("BobSave Flask starting on http://127.0.0.1:5000", flush=True)
    bobsave.app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
