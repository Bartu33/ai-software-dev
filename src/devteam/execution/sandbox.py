"""Sandboxes that run the verification runner (design §8).

`DockerSandbox` is the real one: no network, read-only root file system,
memory/CPU/PID limits, a non-root user, no capabilities and no writable host
mount. `SubprocessSandbox` runs the same runner as a plain child process; it
enforces timeouts but provides NO isolation and is for development only.

Command line:
    python -m devteam.execution.sandbox build    # build the sandbox image
    python -m devteam.execution.sandbox check    # check Docker and the image
    python -m devteam sandbox demo               # bad programs, live (execution/demo.py)
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from devteam.execution.report import parse_runner_output
from devteam.execution.runner import ALL_FILES, MAX_OUTPUT
from devteam.schemas import VerifyReport
from devteam.settings import PolicySettings, SandboxSettings, Settings, load_settings

if TYPE_CHECKING:
    from devteam.ports import Sandbox

PACKAGE_DIR = Path(__file__).resolve().parent
RUNNER_PATH = PACKAGE_DIR / "runner.py"
DOCKERFILE_PATH = PACKAGE_DIR / "sandbox.Dockerfile"


class SandboxUnavailable(RuntimeError):
    """Docker is not running, or the sandbox image has not been built."""


def runner_env(
    function_name: str,
    sandbox: SandboxSettings,
    policy: PolicySettings,
    *,
    tests_only: bool = False,
) -> dict[str, str]:
    return {
        "TESTS_ONLY": "1" if tests_only else "0",
        "FUNCTION_NAME": function_name,
        "BANNED_MODULES": ",".join(policy.banned_modules),
        "ALLOWED_IMPORTS": ",".join(policy.allowed_imports),
        "PER_TEST_TIMEOUT": f"{sandbox.per_test_timeout_s:g}",
        "PYTEST_TIMEOUT": f"{sandbox.pytest_timeout_s:g}",
        "TOOL_TIMEOUT": f"{sandbox.tool_timeout_s:g}",
        "MYPY_STRICT": "1" if policy.mypy_strict else "0",
    }


def _write_files(work: Path, files: Mapping[str, str]) -> None:
    work.mkdir(parents=True, exist_ok=True)
    for name in ALL_FILES:
        # newline="\n": identical line endings on Windows and inside the container
        (work / name).write_text(files.get(name, ""), encoding="utf-8", newline="\n")


# ------------------------------------------------------------------------- Docker


class DockerSandbox:
    def __init__(
        self,
        sandbox: SandboxSettings | None = None,
        policy: PolicySettings | None = None,
        client: Any = None,
    ) -> None:
        self.sandbox = sandbox or SandboxSettings()
        self.policy = policy or PolicySettings()
        self.client = client if client is not None else connect()
        ensure_image(self.client, self.sandbox.image)

    def verify(
        self, files: Mapping[str, str], function_name: str, *, tests_only: bool = False
    ) -> VerifyReport:
        """`tests_only=True`: no lint/type stages, only test_solution.py (benchmark)."""
        from docker.types import LogConfig

        s = self.sandbox
        with tempfile.TemporaryDirectory(prefix="devteam-") as tmp:
            work = Path(tmp, "work")
            _write_files(work, files)
            container = self.client.containers.run(
                s.image,
                detach=True,
                network_mode="none",
                mem_limit=s.memory,
                memswap_limit=s.memory,  # no escape into swap
                nano_cpus=int(s.cpus * 1_000_000_000),
                pids_limit=s.pids_limit,
                read_only=True,
                tmpfs={"/tmp": f"size={s.tmpfs_size}"},
                user="1000:1000",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                volumes={str(work): {"bind": "/work", "mode": "ro"}},
                working_dir="/work",
                environment=runner_env(function_name, s, self.policy, tests_only=tests_only),
                log_config=LogConfig(
                    type="json-file", config={"max-size": s.log_max_size, "max-file": "1"}
                ),
            )
            timed_out = False
            exit_code: int | None = None
            try:
                result = container.wait(timeout=s.total_timeout_s)
                exit_code = int(result.get("StatusCode", -1))
            except Exception:  # requests ReadTimeout / ConnectionError on timeout
                timed_out = True
                with contextlib.suppress(Exception):
                    container.kill()
            finally:
                try:
                    raw = container.logs(stdout=True, stderr=False)
                    output = raw.decode("utf-8", errors="replace")[-MAX_OUTPUT:]
                finally:
                    container.remove(force=True)
        return parse_runner_output(output, timed_out=timed_out, exit_code=exit_code)


def connect() -> Any:
    """Return a Docker client, or raise SandboxUnavailable with a clear message."""
    try:
        import docker
        from docker.errors import DockerException
    except ImportError as exc:  # pragma: no cover - docker is a declared dependency
        raise SandboxUnavailable("The 'docker' package is not installed.") from exc
    try:
        client = docker.from_env()
        client.ping()
    except DockerException as exc:
        raise SandboxUnavailable(
            "Cannot reach Docker. Start Docker Desktop and try again."
        ) from exc
    return client


IMAGE_LABEL = "devteam.sandbox"
BUILD_HINT = "python -m devteam.execution.sandbox build"


def sandbox_fingerprint() -> str:
    """Hash of the Dockerfile and runner.py the image is built from.

    It is stored as a label on the image; an image built from other files is "out of date",
    so a changed runner can never run silently with an old image. Line endings are
    normalized, so a Windows checkout (CRLF) and a Linux one give the same hash.
    """
    digest = hashlib.sha256()
    for path in (DOCKERFILE_PATH, RUNNER_PATH):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
        digest.update(b"\0")
    return digest.hexdigest()[:16]


def ensure_image(client: Any, image: str) -> None:
    from docker.errors import ImageNotFound

    try:
        found = client.images.get(image)
    except ImageNotFound as exc:
        raise SandboxUnavailable(
            f"Sandbox image '{image}' not found. Build it with: {BUILD_HINT}"
        ) from exc
    labels = getattr(found, "labels", None) or {}
    if labels.get(IMAGE_LABEL) != sandbox_fingerprint():
        raise SandboxUnavailable(
            f"Sandbox image '{image}' is out of date (runner.py or the Dockerfile changed "
            f"since it was built). Rebuild it with: {BUILD_HINT}"
        )


def build_image(image: str, *, client: Any = None) -> None:
    """Build the sandbox image from sandbox.Dockerfile + runner.py."""
    client = client if client is not None else connect()
    # Proxy settings of the host are passed on, so `pip install` works behind a proxy.
    build_args = {
        k: v for k in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY")
        if (v := os.environ.get(k) or os.environ.get(k.lower()))
    }
    from docker.errors import APIError, BuildError

    with tempfile.TemporaryDirectory(prefix="devteam-build-") as ctx:
        shutil.copy(DOCKERFILE_PATH, Path(ctx, "Dockerfile"))
        shutil.copy(RUNNER_PATH, Path(ctx, "runner.py"))
        try:
            client.images.build(path=ctx, tag=image, rm=True, forcerm=True,
                                buildargs=build_args,
                                labels={IMAGE_LABEL: sandbox_fingerprint()})
        except BuildError as exc:
            log = "".join(str(e.get("stream", "")) for e in exc.build_log)
            raise SandboxUnavailable(f"Image build failed: {exc.msg}\n{log[-2000:]}") from exc
        except APIError as exc:
            raise SandboxUnavailable(f"Image build failed: {exc}") from exc


# --------------------------------------------------------------------- subprocess


class SubprocessSandbox:
    """Development-only fallback: same runner, same report, NO isolation."""

    isolated = False

    def __init__(
        self, sandbox: SandboxSettings | None = None, policy: PolicySettings | None = None
    ) -> None:
        self.sandbox = sandbox or SandboxSettings(backend="subprocess")
        self.policy = policy or PolicySettings()

    def verify(
        self, files: Mapping[str, str], function_name: str, *, tests_only: bool = False
    ) -> VerifyReport:
        with tempfile.TemporaryDirectory(prefix="devteam-") as tmp:
            work, scratch = Path(tmp, "work"), Path(tmp, "tmp")
            _write_files(work, files)
            scratch.mkdir()
            # A minimal environment: API keys and other secrets are not passed on.
            keep = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG")
            env = {k: v for k, v in os.environ.items() if k in keep}
            env.update(runner_env(function_name, self.sandbox, self.policy,
                                  tests_only=tests_only))
            env.update(WORK_DIR=str(work), TMP_DIR=str(scratch), PYTHONDONTWRITEBYTECODE="1")
            output, timed_out, code = _run_capped(
                [sys.executable, str(RUNNER_PATH)], cwd=work, env=env,
                timeout=self.sandbox.total_timeout_s,
            )
        return parse_runner_output(output, timed_out=timed_out, exit_code=code)


def _run_capped(
    args: Sequence[str], *, cwd: Path, env: dict[str, str], timeout: float
) -> tuple[str, bool, int | None]:
    proc = subprocess.Popen(list(args), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    chunks: list[bytes] = []
    size = 0

    def reader() -> None:
        nonlocal size
        assert proc.stdout is not None
        while chunk := proc.stdout.read(8192):
            chunks.append(chunk)
            size += len(chunk)
            while size > MAX_OUTPUT and len(chunks) > 1:  # keep the tail: the report is last
                size -= len(chunks.pop(0))

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    timed_out = False
    try:
        code: int | None = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out, code = True, None
        proc.kill()
        proc.wait()
    thread.join(timeout=5)
    return b"".join(chunks).decode("utf-8", errors="replace"), timed_out, code


# ------------------------------------------------------------------------ factory


def make_sandbox(settings: Settings) -> Sandbox:
    if settings.sandbox.backend == "subprocess":
        return SubprocessSandbox(settings.sandbox, settings.policy)
    return DockerSandbox(settings.sandbox, settings.policy)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m devteam.execution.sandbox")
    parser.add_argument("command", choices=["build", "check"])
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args(argv)
    image = load_settings(args.config).sandbox.image
    try:
        if args.command == "build":
            print(f"Building sandbox image '{image}' (the first build takes a few minutes)...")
            build_image(image)
            print("Done.")
        else:
            client = connect()
            ensure_image(client, image)
            print(f"Docker is running and the sandbox image '{image}' is available.")
    except SandboxUnavailable as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
