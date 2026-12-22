"""OpenFOAM execution engine supporting native (Linux/WSL) and Docker runtimes.

Handles environment auto-detection, safe workspace path resolution,
synchronous commands (blockMesh, checkMesh, foamDictionary, foamToVTK),
and background solver job management (fireFoam, reactingFoam, XiFoam).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


DEFAULT_DOCKER_IMAGE = "opencfd/openfoam-default"


@dataclass
class OpenFOAMEnv:
    mode: str  # "native", "docker", or "unavailable"
    bashrc_path: str | None
    docker_image: str | None
    version: str
    solvers: dict[str, bool]
    utilities: dict[str, bool]
    cpu_count: int
    workspace_dir: str
    platform_info: str
    notes: list[str]


@dataclass
class JobRecord:
    job_id: str
    case_dir: str
    solver: str
    parallel: bool
    n_procs: int
    pid: int | None
    container_name: str | None
    log_file: str
    status: str  # "running", "completed", "failed", "stopped"
    started_at: float
    ended_at: float | None = None
    return_code: int | None = None


class OpenFOAMRunner:
    """Executes OpenFOAM commands via native installation or Docker."""

    def __init__(self, workspace_dir: str | Path | None = None) -> None:
        env_ws = os.environ.get("OPENFOAM_WORKSPACE")
        if workspace_dir is not None:
            self.workspace_dir = Path(workspace_dir).expanduser().resolve()
        elif env_ws:
            self.workspace_dir = Path(env_ws).expanduser().resolve()
        else:
            self.workspace_dir = (Path.home() / "openfoam-fire-cases").resolve()

        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self._jobs_dir = self.workspace_dir / ".mcp_jobs"
        self._jobs_dir.mkdir(parents=True, exist_ok=True)
        self._processes: dict[str, subprocess.Popen[Any]] = {}

        self.forced_mode = os.environ.get("OPENFOAM_MODE", "auto").lower()
        self.custom_bashrc = os.environ.get("OPENFOAM_BASHRC", "").strip() or None
        self.docker_image = os.environ.get("OPENFOAM_DOCKER_IMAGE", DEFAULT_DOCKER_IMAGE).strip()

    def resolve_case_dir(self, case_path: str) -> Path:
        """Resolve a case name or path safely inside workspace_dir (or allowed absolute path)."""
        raw = Path(case_path).expanduser()
        if raw.is_absolute():
            resolved = raw.resolve()
        else:
            resolved = (self.workspace_dir / raw).resolve()

        # Prevent path traversal outside workspace unless OPENFOAM_ALLOW_ANY_PATH=1
        allow_any = os.environ.get("OPENFOAM_ALLOW_ANY_PATH", "0") == "1"
        if not allow_any:
            try:
                resolved.relative_to(self.workspace_dir)
            except ValueError as exc:
                raise ValueError(
                    f"Case path '{resolved}' is outside workspace '{self.workspace_dir}'. "
                    "Pass a relative case name (e.g. 'pool_fire_01') or set OPENFOAM_WORKSPACE."
                ) from exc
        return resolved

    def _find_bashrc(self) -> str | None:
        if self.custom_bashrc and Path(self.custom_bashrc).is_file():
            return self.custom_bashrc

        candidates = [
            # ESI OpenCFD (v2412, v2406, v2312, v2306, v2212, etc.)
            *sorted(Path("/usr/lib/openfoam").glob("openfoam*/etc/bashrc"), reverse=True),
            # OpenFOAM Foundation (v12, v11, v10, etc.)
            *sorted(Path("/opt").glob("openfoam*/etc/bashrc"), reverse=True),
            Path("/usr/share/openfoam/etc/bashrc"),
        ]
        for cand in candidates:
            if cand.is_file():
                return str(cand)
        return None

    def _native_binaries_on_path(self) -> bool:
        return any(shutil.which(b) is not None for b in ("fireFoam", "reactingFoam", "XiFoam", "blockMesh"))

    def _docker_available(self) -> bool:
        if shutil.which("docker") is None:
            return False
        try:
            res = subprocess.run(
                ["docker", "info"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            return res.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def detect_environment(self) -> OpenFOAMEnv:
        """Detect OpenFOAM runtime (native or Docker) and available solvers."""
        notes: list[str] = []
        bashrc = self._find_bashrc()
        has_native_bins = self._native_binaries_on_path()
        mode = "unavailable"
        docker_img: str | None = None

        if self.forced_mode == "native":
            if bashrc or has_native_bins:
                mode = "native"
            else:
                notes.append("OPENFOAM_MODE=native is set, but no OpenFOAM bashrc or binaries were found.")
        elif self.forced_mode == "docker":
            if self._docker_available():
                mode = "docker"
                docker_img = self.docker_image
            else:
                notes.append("OPENFOAM_MODE=docker is set, but Docker daemon is not reachable.")
        else:
            if bashrc or has_native_bins:
                mode = "native"
            elif self._docker_available():
                mode = "docker"
                docker_img = self.docker_image
                notes.append(f"Using Docker runtime with image '{self.docker_image}'.")
            else:
                notes.append(
                    "Neither native OpenFOAM nor Docker was detected. "
                    "Install OpenFOAM (Linux/WSL2) or Docker Desktop and pull opencfd/openfoam-default."
                )

        solver_names = ["fireFoam", "reactingFoam", "XiFoam", "foamRun"]
        util_names = ["blockMesh", "checkMesh", "setFields", "topoSet", "createPatch", "decomposePar", "reconstructPar", "foamDictionary", "foamToVTK", "mpirun"]
        solvers = {s: False for s in solver_names}
        utilities = {u: False for u in util_names}
        version = "unknown"

        if mode == "native":
            probe_cmd = (
                "echo WM_PROJECT_VERSION=${WM_PROJECT_VERSION:-system}; "
                + "; ".join(f"command -v {b} >/dev/null 2>&1 && echo HAS_{b}=1" for b in solver_names + util_names)
            )
            res = self._run_raw_native(probe_cmd, cwd=self.workspace_dir, bashrc=bashrc, timeout=15)
            out = res.stdout
            m = re.search(r"WM_PROJECT_VERSION=(\S+)", out)
            if m:
                version = m.group(1)
            for s in solver_names:
                solvers[s] = f"HAS_{s}=1" in out
            for u in util_names:
                utilities[u] = f"HAS_{u}=1" in out
            if version == "system" and solvers["fireFoam"]:
                ver_res = self._run_raw_native("dpkg-query -W -f='${Version}' openfoam 2>/dev/null || echo system", cwd=self.workspace_dir, bashrc=bashrc, timeout=5)
                if ver_res.stdout.strip():
                    version = f"ubuntu-{ver_res.stdout.strip()}"
        elif mode == "docker" and docker_img:
            # Check if image is already pulled locally
            img_check = subprocess.run(
                ["docker", "image", "inspect", docker_img],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
            if img_check.returncode == 0:
                probe_cmd = (
                    "echo WM_PROJECT_VERSION=${WM_PROJECT_VERSION:-docker}; "
                    + "; ".join(f"command -v {b} >/dev/null 2>&1 && echo HAS_{b}=1" for b in solver_names + util_names)
                )
                res = self._run_raw_docker(probe_cmd, cwd=self.workspace_dir, image=docker_img, timeout=20)
                out = res.stdout
                m = re.search(r"WM_PROJECT_VERSION=(\S+)", out)
                if m:
                    version = m.group(1)
                for s in solver_names:
                    solvers[s] = f"HAS_{s}=1" in out
                for u in util_names:
                    utilities[u] = f"HAS_{u}=1" in out
            else:
                version = f"docker-image-not-pulled ({docker_img})"
                notes.append(f"Run `docker pull {docker_img}` to download the OpenFOAM image.")

        return OpenFOAMEnv(
            mode=mode,
            bashrc_path=bashrc,
            docker_image=docker_img,
            version=version,
            solvers=solvers,
            utilities=utilities,
            cpu_count=os.cpu_count() or 1,
            workspace_dir=str(self.workspace_dir),
            platform_info=f"{platform.system()} {platform.release()} ({platform.machine()})",
            notes=notes,
        )

    def _build_native_bash_cmd(self, command: str, bashrc: str | None) -> list[str]:
        if bashrc:
            wrapped = f"source {shlex.quote(bashrc)} >/dev/null 2>&1 || true; {command}"
        else:
            wrapped = command
        return ["bash", "-lc", wrapped]

    def _run_raw_native(
        self,
        command: str,
        cwd: Path,
        bashrc: str | None,
        timeout: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        cmd = self._build_native_bash_cmd(command, bashrc)
        return subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def _build_docker_cmd(self, command: str, cwd: Path, image: str, container_name: str | None = None) -> list[str]:
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        gid = os.getgid() if hasattr(os, "getgid") else 1000
        cmd = [
            "docker",
            "run",
            "--rm",
            "-u",
            f"{uid}:{gid}",
            "-v",
            f"{cwd.resolve()}:/case",
            "-w",
            "/case",
        ]
        if container_name:
            cmd.extend(["--name", container_name])
        # Source OpenFOAM bashrc inside container automatically
        inner = (
            "for f in /usr/lib/openfoam/openfoam*/etc/bashrc /opt/openfoam*/etc/bashrc /openfoam/bash.rc; do "
            "[ -f \"$f\" ] && source \"$f\" && break; done; "
            + command
        )
        cmd.extend([image, "bash", "-lc", inner])
        return cmd

    def _run_raw_docker(
        self,
        command: str,
        cwd: Path,
        image: str,
        timeout: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        cmd = self._build_docker_cmd(command, cwd, image)
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def run_command(self, command: str, case_dir: Path, timeout: int = 300) -> dict[str, Any]:
        """Run a synchronous OpenFOAM command inside case_dir."""
        env = self.detect_environment()
        if env.mode == "unavailable":
            return {
                "ok": False,
                "returncode": -1,
                "stdout": "",
                "stderr": "OpenFOAM runtime is unavailable. " + " ".join(env.notes),
                "mode": env.mode,
            }

        t0 = time.time()
        try:
            if env.mode == "native":
                res = self._run_raw_native(command, cwd=case_dir, bashrc=env.bashrc_path, timeout=timeout)
            else:
                assert env.docker_image is not None
                res = self._run_raw_docker(command, cwd=case_dir, image=env.docker_image, timeout=timeout)
            elapsed = round(time.time() - t0, 2)
            return {
                "ok": res.returncode == 0,
                "returncode": res.returncode,
                "elapsed_sec": elapsed,
                "stdout": res.stdout,
                "stderr": res.stderr,
                "mode": env.mode,
            }
        except subprocess.TimeoutExpired as exc:
            return {
                "ok": False,
                "returncode": -2,
                "elapsed_sec": round(time.time() - t0, 2),
                "stdout": (exc.stdout or "") if isinstance(exc.stdout, str) else "",
                "stderr": f"Command timed out after {timeout}s",
                "mode": env.mode,
            }

    def _job_meta_path(self, job_id: str) -> Path:
        return self._jobs_dir / f"{job_id}.json"

    def _save_job(self, job: JobRecord) -> None:
        self._job_meta_path(job.job_id).write_text(json.dumps(asdict(job), indent=2), encoding="utf-8")

    def load_job(self, job_id: str) -> JobRecord | None:
        path = self._job_meta_path(job_id)
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return JobRecord(**data)

    def list_jobs(self) -> list[JobRecord]:
        jobs: list[JobRecord] = []
        for path in sorted(self._jobs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                jobs.append(JobRecord(**json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError, TypeError):
                continue
        return jobs

    def start_simulation(
        self,
        case_dir: Path,
        solver: str,
        parallel: bool = False,
        n_procs: int = 1,
        background: bool = True,
        timeout: int = 600,
    ) -> dict[str, Any]:
        """Run an OpenFOAM solver either in background (returning job_id) or synchronously."""
        env = self.detect_environment()
        if env.mode == "unavailable":
            return {"ok": False, "error": "OpenFOAM runtime is unavailable. " + " ".join(env.notes)}

        allowed_solvers = {"fireFoam", "reactingFoam", "XiFoam", "foamRun"}
        if solver not in allowed_solvers:
            return {"ok": False, "error": f"Unsupported solver '{solver}'. Allowed: {sorted(allowed_solvers)}"}

        extra_flags = ""
        if env.mode == "native" and "1912" in env.version:
            # Ubuntu 24.04's openfoam 1912 build has a known OSHA1stream bug in functionObjectList;
            # postprocess.py extracts full metrics directly from written ASCII fields + solver logs.
            extra_flags = " -noFunctionObjects"

        if parallel and n_procs > 1:
            n_procs = min(n_procs, max(1, env.cpu_count))
            shell_cmd = (
                f"decomposePar -force && "
                f"mpirun --allow-run-as-root -np {n_procs} {solver} -parallel{extra_flags} && "
                f"reconstructPar -newTimes"
            )
            # Standard OpenMPI on non-root Linux doesn't require --allow-run-as-root, avoid warning if non-root
            if hasattr(os, "geteuid") and os.geteuid() != 0:
                shell_cmd = (
                    f"decomposePar -force && "
                    f"mpirun -np {n_procs} {solver} -parallel{extra_flags} && "
                    f"reconstructPar -newTimes"
                )
        else:
            parallel = False
            n_procs = 1
            shell_cmd = f"{solver}{extra_flags}"

        job_id = f"{solver}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        log_file = case_dir / f"log.{job_id}"

        if not background:
            res = self.run_command(shell_cmd, case_dir=case_dir, timeout=timeout)
            log_text = (res.get("stdout") or "") + ("\n" + res.get("stderr", "") if res.get("stderr") else "")
            log_file.write_text(log_text, encoding="utf-8")
            job = JobRecord(
                job_id=job_id,
                case_dir=str(case_dir),
                solver=solver,
                parallel=parallel,
                n_procs=n_procs,
                pid=None,
                container_name=None,
                log_file=str(log_file),
                status="completed" if res["ok"] else "failed",
                started_at=time.time() - res.get("elapsed_sec", 0),
                ended_at=time.time(),
                return_code=res["returncode"],
            )
            self._save_job(job)
            return {
                "ok": res["ok"],
                "job_id": job_id,
                "status": job.status,
                "returncode": res["returncode"],
                "elapsed_sec": res.get("elapsed_sec", 0),
                "log_file": str(log_file),
                "tail": "\n".join(log_text.splitlines()[-40:]),
            }

        container_name = f"of_mcp_{job_id}" if env.mode == "docker" else None
        if env.mode == "native":
            cmd = self._build_native_bash_cmd(shell_cmd, env.bashrc_path)
        else:
            assert env.docker_image is not None
            cmd = self._build_docker_cmd(shell_cmd, case_dir, env.docker_image, container_name=container_name)

        log_handle = open(log_file, "w", encoding="utf-8")
        proc = subprocess.Popen(
            cmd,
            cwd=str(case_dir),
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        # Keep handle closed in parent once inherited by child
        log_handle.close()
        self._processes[job_id] = proc

        job = JobRecord(
            job_id=job_id,
            case_dir=str(case_dir),
            solver=solver,
            parallel=parallel,
            n_procs=n_procs,
            pid=proc.pid,
            container_name=container_name,
            log_file=str(log_file),
            status="running",
            started_at=time.time(),
        )
        self._save_job(job)
        return {
            "ok": True,
            "job_id": job_id,
            "status": "running",
            "pid": proc.pid,
            "log_file": str(log_file),
            "mode": env.mode,
            "message": f"Started {solver} in background. Poll with get_simulation_status(job_id='{job_id}').",
        }

    def refresh_job_status(self, job_id: str) -> JobRecord | None:
        """Check live process status and persist transitions."""
        job = self.load_job(job_id)
        if job is None:
            return None
        if job.status != "running":
            return job

        proc = self._processes.get(job_id)
        if proc is not None:
            rc = proc.poll()
            if rc is not None:
                job.return_code = rc
                job.ended_at = time.time()
                job.status = "completed" if rc == 0 else "failed"
                self._save_job(job)
                return job
            return job

        # Check OS PID if server was restarted
        if job.pid is not None:
            try:
                os.kill(job.pid, 0)
                return job  # still alive
            except OSError:
                # Process exited; infer status from log
                log_path = Path(job.log_file)
                text = log_path.read_text(encoding="utf-8", errors="ignore") if log_path.is_file() else ""
                job.status = "completed" if re.search(r"\bEnd\b", text[-2000:]) else "failed"
                job.ended_at = time.time()
                self._save_job(job)
        return job

    def stop_simulation(self, job_id: str, graceful: bool = True) -> dict[str, Any]:
        """Stop a running simulation, optionally requesting clean OpenFOAM writeNow first."""
        job = self.refresh_job_status(job_id)
        if job is None:
            return {"ok": False, "error": f"Unknown job_id: {job_id}"}
        if job.status != "running":
            return {"ok": True, "job_id": job_id, "status": job.status, "message": "Job is not running."}

        if graceful:
            # Trigger OpenFOAM runTimeModifiable stopAt writeNow
            control_dict = Path(job.case_dir) / "system" / "controlDict"
            if control_dict.is_file():
                content = control_dict.read_text(encoding="utf-8")
                updated = re.sub(r"(stopAt\s+)\S+;", r"\1writeNow;", content)
                if updated != content:
                    control_dict.write_text(updated, encoding="utf-8")
                    # Wait briefly for clean step completion
                    for _ in range(10):
                        time.sleep(0.5)
                        refreshed = self.refresh_job_status(job_id)
                        if refreshed and refreshed.status != "running":
                            refreshed.status = "stopped"
                            self._save_job(refreshed)
                            return {
                                "ok": True,
                                "job_id": job_id,
                                "status": "stopped",
                                "method": "graceful_writeNow",
                            }

        # Fallback: terminate container or process group
        if job.container_name:
            subprocess.run(["docker", "stop", "-t", "5", job.container_name], check=False, capture_output=True)
        elif job.pid is not None:
            try:
                os.killpg(os.getpgid(job.pid), signal.SIGTERM)
            except OSError:
                try:
                    os.kill(job.pid, signal.SIGTERM)
                except OSError:
                    pass

        job.status = "stopped"
        job.ended_at = time.time()
        self._save_job(job)
        return {"ok": True, "job_id": job_id, "status": "stopped", "method": "sigterm"}
