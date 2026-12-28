import os
import subprocess
import sys
import time
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.join(BASE, "logs")
os.makedirs(LOGS, exist_ok=True)

PYTHON = sys.executable
CLOUDFLARED = r"C:\Program Files (x86)\cloudflared\cloudflared.exe"
TUNNEL_CONFIG = r"C:\Users\admin\.cloudflared\config.yml"
TUNNEL_NAME = "9d99ebe8-59af-40c9-b233-db04b0c67e36"

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(message):
    line = f"{datetime.now().isoformat(timespec='seconds')} {message}"
    with open(os.path.join(LOGS, "supervisor.log"), "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def start_process(name, args, stdout_name, stderr_name):
    out = open(os.path.join(LOGS, stdout_name), "ab")
    err = open(os.path.join(LOGS, stderr_name), "ab")
    proc = subprocess.Popen(
        args,
        cwd=BASE,
        stdout=out,
        stderr=err,
        stdin=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
    )
    log(f"started {name} pid={proc.pid}")
    return proc


def launch_flask():
    return start_process(
        "flask",
        [PYTHON, os.path.join(BASE, "run_flask.py")],
        "flask.out.log",
        "flask.err.log",
    )


def launch_tunnel():
    return start_process(
        "cloudflared",
        [CLOUDFLARED, "tunnel", "--config", TUNNEL_CONFIG, "run", TUNNEL_NAME],
        "tunnel.out.log",
        "tunnel.err.log",
    )


def main():
    log("supervisor starting")
    flask = launch_flask()
    tunnel = launch_tunnel()
    while True:
        time.sleep(5)
        if flask.poll() is not None:
            log(f"flask exited code={flask.returncode}; restarting")
            time.sleep(2)
            flask = launch_flask()
        if tunnel.poll() is not None:
            log(f"cloudflared exited code={tunnel.returncode}; restarting")
            time.sleep(2)
            tunnel = launch_tunnel()


if __name__ == "__main__":
    main()
