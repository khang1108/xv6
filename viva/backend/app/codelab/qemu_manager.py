"""Compiler runner and WebSocket PTY interactive QEMU session manager."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
import os
from pathlib import Path
import pty
import re
import signal
import subprocess
import time
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from app.codelab.workspace_manager import WorkspaceManager
from app.schemas.codelab import BuildDiagnostic, WorkspaceBuildResponse

_DIAG_RE = re.compile(
    r"^(?:\./)?([^:\s][^:]*):(\d+):(?:(\d+):)?\s*(?:fatal\s+)?(error|warning):\s*(.+)$",
    re.MULTILINE,
)

QEMU_BASE_CMD: tuple[str, ...] = (
    "qemu-system-riscv64",
    "-machine",
    "virt",
    "-bios",
    "none",
    "-kernel",
    "kernel/kernel",
    "-m",
    "128M",
    "-smp",
    "1",
    "-nographic",
    "-global",
    "virtio-mmio.force-legacy=false",
    "-drive",
    "file=fs.img,if=none,format=raw,id=x0",
    "-device",
    "virtio-blk-device,drive=x0,bus=virtio-mmio-bus.0",
)


def parse_build_diagnostics(output: str) -> list[BuildDiagnostic]:
    diagnostics: list[BuildDiagnostic] = []
    seen: set[tuple[str, int, int, str]] = set()
    for m in _DIAG_RE.finditer(output):
        raw_path, line_s, col_s, sev_s, msg = m.groups()
        norm = raw_path.strip().lstrip("./")
        line = int(line_s)
        col = int(col_s) if col_s else 1
        sev = "error" if sev_s == "error" else "warning"
        key = (norm, line, col, msg.strip())
        if key in seen:
            continue
        seen.add(key)
        diagnostics.append(
            BuildDiagnostic(
                path=norm,
                line=line,
                column=col,
                severity=sev,
                message=msg.strip(),
            )
        )
    return diagnostics[:50]


def kill_process_group(proc: subprocess.Popen[Any] | None) -> None:
    """Safely terminate a subprocess and its entire process group."""
    if proc is None:
        return
    try:
        if proc.poll() is None:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.wait(timeout=2.0)
    except Exception:
        with suppress(Exception):
            proc.kill()


def run_make_build(work_dir: Path, timeout_sec: float = 60.0) -> WorkspaceBuildResponse:
    """Run make kernel/kernel fs.img inside an isolated xv6 workspace."""
    t0 = time.monotonic()
    cmd = ["make", "-j4", "LAB=", "CPUS=1", "kernel/kernel", "fs.img"]
    proc = subprocess.Popen(
        cmd,
        cwd=work_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, _ = proc.communicate(timeout=timeout_sec)
        rc = proc.returncode or 0
    except subprocess.TimeoutExpired:
        kill_process_group(proc)
        duration_ms = int((time.monotonic() - t0) * 1000)
        return WorkspaceBuildResponse(
            ok=False,
            exit_code=-1,
            output=f"Biên dịch vượt quá thời gian cho phép ({int(timeout_sec)}s).",
            diagnostics=[],
            duration_ms=duration_ms,
        )
    except Exception as exc:
        kill_process_group(proc)
        duration_ms = int((time.monotonic() - t0) * 1000)
        return WorkspaceBuildResponse(
            ok=False,
            exit_code=-1,
            output=f"Lỗi khi chạy make: {exc}",
            diagnostics=[],
            duration_ms=duration_ms,
        )

    duration_ms = int((time.monotonic() - t0) * 1000)
    output_text = (stdout or "")[-120_000:]
    diags = parse_build_diagnostics(output_text)
    return WorkspaceBuildResponse(
        ok=(rc == 0),
        exit_code=rc,
        output=output_text,
        diagnostics=diags,
        duration_ms=duration_ms,
    )


@dataclass(slots=True)
class _ActiveQemuSession:
    slug: str
    proc: subprocess.Popen[Any]
    master_fd: int
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)


class QemuSessionManager:
    """Manages interactive PTY QEMU sessions with single-active cap and guaranteed killpg cleanup."""

    def __init__(self, ws_manager: WorkspaceManager) -> None:
        self._ws_manager = ws_manager
        self._lock = asyncio.Lock()
        self._active: _ActiveQemuSession | None = None

    def is_running(self, slug: str | None = None) -> bool:
        sess = self._active
        if sess is None or sess.proc.poll() is not None:
            return False
        if slug is None:
            return True
        return sess.slug == slug

    async def stop_active(self, slug: str | None = None) -> bool:
        async with self._lock:
            sess = self._active
            if sess is None:
                return False
            if slug is not None and sess.slug != slug:
                return False
            self._active = None
            sess.cancel_event.set()
            kill_process_group(sess.proc)
            return True

    async def run_websocket(self, websocket: WebSocket, slug: str, max_session_sec: float = 600.0) -> None:
        self._ws_manager.ensure_initialized(slug)
        work_dir = self._ws_manager.current_dir(slug)

        await websocket.accept()
        # Ensure any previous interactive QEMU session is stopped before starting a new one
        await self.stop_active()

        await websocket.send_json(
            {
                "type": "status",
                "phase": "building",
                "message": "Đang biên dịch make LAB= CPUS=1 kernel/kernel fs.img...",
            }
        )

        build_res = await asyncio.to_thread(run_make_build, work_dir, 60.0)
        if build_res.output:
            await websocket.send_json({"type": "output", "data": build_res.output})

        if not build_res.ok:
            await websocket.send_json(
                {
                    "type": "build_failed",
                    "exit_code": build_res.exit_code,
                    "diagnostics": [d.model_dump(mode="json") for d in build_res.diagnostics],
                }
            )
            with suppress(Exception):
                await websocket.close(code=1000)
            return

        master_fd, slave_fd = pty.openpty()
        os.set_blocking(master_fd, False)
        try:
            proc = subprocess.Popen(
                list(QEMU_BASE_CMD),
                cwd=work_dir,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                start_new_session=True,
                close_fds=True,
            )
        finally:
            with suppress(OSError):
                os.close(slave_fd)

        sess = _ActiveQemuSession(slug=slug, proc=proc, master_fd=master_fd)
        async with self._lock:
            self._active = sess

        loop = asyncio.get_running_loop()
        out_queue: asyncio.Queue[bytes | None] = asyncio.Queue()

        def _on_pty_readable() -> None:
            try:
                while True:
                    chunk = os.read(master_fd, 4096)
                    if not chunk:
                        out_queue.put_nowait(None)
                        break
                    out_queue.put_nowait(chunk)
            except BlockingIOError:
                return
            except OSError:
                out_queue.put_nowait(None)

        loop.add_reader(master_fd, _on_pty_readable)
        await websocket.send_json(
            {
                "type": "status",
                "phase": "running",
                "message": "QEMU đang chạy (xv6 shell).",
            }
        )

        async def _forward_pty_to_ws() -> None:
            while not sess.cancel_event.is_set():
                chunk = await out_queue.get()
                if chunk is None:
                    break
                text = chunk.decode("utf-8", errors="replace")
                await websocket.send_json({"type": "output", "data": text})

        async def _forward_ws_to_pty() -> None:
            try:
                while not sess.cancel_event.is_set():
                    msg = await websocket.receive_json()
                    kind = msg.get("type")
                    if kind == "input":
                        data = str(msg.get("data", ""))
                        if data:
                            payload = data.encode("utf-8")
                            # Write reliably even if non-blocking PTY requires small loop
                            view = memoryview(payload)
                            while len(view) > 0:
                                try:
                                    written = os.write(master_fd, view)
                                    view = view[written:]
                                except BlockingIOError:
                                    await asyncio.sleep(0.01)
                    elif kind == "stop":
                        break
            except WebSocketDisconnect:
                return
            except Exception:
                return

        reader_task = asyncio.create_task(_forward_pty_to_ws())
        writer_task = asyncio.create_task(_forward_ws_to_pty())
        timeout_task = asyncio.create_task(asyncio.sleep(max_session_sec))
        cancel_task = asyncio.create_task(sess.cancel_event.wait())

        try:
            done, pending = await asyncio.wait(
                {reader_task, writer_task, timeout_task, cancel_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if timeout_task in done:
                with suppress(Exception):
                    await websocket.send_json(
                        {
                            "type": "status",
                            "phase": "stopped",
                            "message": "Đã dừng QEMU vì vượt quá thời gian phiên tương tác.",
                        }
                    )
            else:
                with suppress(Exception):
                    await websocket.send_json(
                        {
                            "type": "status",
                            "phase": "stopped",
                            "message": "Phiên QEMU đã dừng.",
                        }
                    )
        finally:
            for t in (reader_task, writer_task, timeout_task, cancel_task):
                if not t.done():
                    t.cancel()
            with suppress(Exception):
                loop.remove_reader(master_fd)
            async with self._lock:
                if self._active is sess:
                    self._active = None
            sess.cancel_event.set()
            kill_process_group(proc)
            with suppress(OSError):
                os.close(master_fd)
            with suppress(Exception):
                await websocket.close(code=1000)
