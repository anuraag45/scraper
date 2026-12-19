"""End-to-end readiness check for a disposable Compose deployment."""
import json
import subprocess
import time
from urllib.request import urlopen


def get(path):
    with urlopen("http://127.0.0.1:8000/api/v1/"+path, timeout=10) as response:
        return json.load(response)


def enqueue():
    raw = subprocess.check_output(
        ["docker", "compose", "exec", "-T", "api", "python", "-m", "webbench", "enqueue"],
        text=True,
    )
    return json.loads(raw)["id"]


if __name__ == "__main__":
    run = enqueue()
    for _ in range(60):
        status = get("runs/"+run)
        if status["ended"]:
            break
        time.sleep(1)
    assert status["state"] == "completed", status
    assert status["counts"] == {"done": 2160}
    assert len(get("leaderboards?run="+run)) == 12
    print("Compose worker completed all 2160 jobs")
