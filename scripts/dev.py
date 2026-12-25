"""Local SC-T1 stack. Run from the repository root."""
import os
import secrets
import socket
import subprocess
import sys
import time


def main():
    for port in (8001, 8502):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    env = dict(os.environ, CROSSR_API_URL="http://127.0.0.1:8001",
               CROSSR_DEMO_TOKEN=secrets.token_hex(32))
    processes = []
    try:
        for args in [
            ["uvicorn", "ecom_agent.api.main:app", "--host", "127.0.0.1",
             "--port", "8001", "--no-access-log"],
            ["ecom_agent.jobs.worker"],
            ["streamlit", "run", "apps/web/app.py", "--server.port=8502",
             "--server.address=127.0.0.1", "--server.headless=true"],
        ]:
            processes.append(subprocess.Popen([sys.executable, "-m", *args], env=env))
        while all(p.poll() is None for p in processes):
            time.sleep(1)
        raise SystemExit("A service exited unexpectedly")
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
            process.wait()


if __name__ == "__main__":
    main()

