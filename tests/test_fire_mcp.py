"""End-to-end tests for openfoam-fire-mcp including live MCP stdio and real OpenFOAM solvers."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from openfoam_fire_mcp import server as srv


def _run_tool_json(fn, **kwargs):
    return json.loads(fn(**kwargs))


def test_environment_detection(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "runner", srv.OpenFOAMRunner(workspace_dir=tmp_path))
    env = _run_tool_json(srv.check_openfoam_environment)
    assert env["mode"] in {"native", "docker", "unavailable"}
    assert env["workspace_dir"] == str(tmp_path.resolve())
    if env["mode"] == "native":
        assert env["solvers"]["fireFoam"] is True
        assert env["solvers"]["XiFoam"] is True
        assert env["utilities"]["blockMesh"] is True


def test_pool_fire_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "runner", srv.OpenFOAMRunner(workspace_dir=tmp_path))
    created = _run_tool_json(
        srv.create_fire_case,
        scenario="pool_fire",
        case_name="test_pool_fire",
        fuel="CH4",
        pool_diameter_m=1.0,
        heat_release_rate_mw=1.5,
        mesh_resolution="coarse",
        end_time_s=1.5,
        write_interval_s=0.5,
    )
    assert created["ok"] is True
    assert created["metadata"]["solver"] == "fireFoam"

    # Test parameter update via foamDictionary
    upd = _run_tool_json(
        srv.update_case_parameter,
        case_name="test_pool_fire",
        dict_file="system/controlDict",
        entry="maxCo",
        value="0.5",
    )
    assert upd["ok"] is True

    meshed = _run_tool_json(srv.generate_mesh, case_name="test_pool_fire", run_check_mesh=True)
    assert meshed["ok"] is True, meshed
    assert meshed["mesh_quality"]["mesh_ok_flag"] is True

    sim = _run_tool_json(
        srv.run_simulation,
        case_name="test_pool_fire",
        background=False,
        timeout_s=120,
    )
    assert sim["ok"] is True, sim.get("tail")

    status = _run_tool_json(srv.get_simulation_status, job_id=sim["job_id"])
    assert status["ok"] is True
    assert status["solver_progress"]["finished_cleanly"] is True
    assert status["solver_progress"]["has_fatal_error"] is False

    metrics = _run_tool_json(srv.extract_fire_metrics_tool, case_name="test_pool_fire")
    assert metrics["ok"] is True
    assert metrics["metrics"].get("peak_temperature_k", 0) > 800.0, metrics
    assert metrics["metrics"].get("estimated_latest_hrr_mw", 0) > 0.1, metrics

    viz = _run_tool_json(srv.export_visualization, case_name="test_pool_fire", export_vtk=False, generate_plot=True)
    assert viz["ok"] is True
    assert Path(viz["paraview_file"]).is_file()
    assert viz["summary_plot"]["ok"] is True


def test_jet_fire_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "runner", srv.OpenFOAMRunner(workspace_dir=tmp_path))
    created = _run_tool_json(
        srv.create_fire_case,
        scenario="jet_fire",
        case_name="test_jet_fire",
        fuel="C3H8",
        nozzle_diameter_m=0.1,
        mass_flow_rate_kg_s=0.25,
        orientation="horizontal",
        mesh_resolution="coarse",
        end_time_s=1.0,
        write_interval_s=0.25,
    )
    assert created["ok"] is True
    assert created["metadata"]["solver"] == "fireFoam"

    meshed = _run_tool_json(srv.generate_mesh, case_name="test_jet_fire", run_check_mesh=True)
    assert meshed["ok"] is True, meshed
    assert meshed["mesh_quality"]["mesh_ok_flag"] is True

    sim = _run_tool_json(
        srv.run_simulation,
        case_name="test_jet_fire",
        background=False,
        timeout_s=120,
    )
    assert sim["ok"] is True, sim.get("tail")

    metrics = _run_tool_json(srv.extract_fire_metrics_tool, case_name="test_jet_fire")
    assert metrics["ok"] is True
    assert metrics["metrics"].get("peak_temperature_k", 0) > 800.0, metrics
    assert metrics["metrics"].get("estimated_latest_hrr_mw", 0) > 0.5, metrics


def test_flash_fire_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "runner", srv.OpenFOAMRunner(workspace_dir=tmp_path))
    created = _run_tool_json(
        srv.create_fire_case,
        scenario="flash_fire",
        case_name="test_flash_fire",
        fuel="C3H8",
        cloud_length_m=6.0,
        cloud_width_m=4.0,
        cloud_height_m=2.5,
        equivalence_ratio=1.0,
        confinement="unconfined",
        mesh_resolution="coarse",
        end_time_s=0.02,
        write_interval_s=0.01,
    )
    assert created["ok"] is True
    assert created["metadata"]["solver"] == "XiFoam"

    meshed = _run_tool_json(srv.generate_mesh, case_name="test_flash_fire", run_check_mesh=True)
    assert meshed["ok"] is True, meshed
    assert meshed["mesh_quality"]["mesh_ok_flag"] is True

    sim = _run_tool_json(
        srv.run_simulation,
        case_name="test_flash_fire",
        background=False,
        timeout_s=120,
    )
    assert sim["ok"] is True, sim.get("tail")

    metrics = _run_tool_json(srv.extract_fire_metrics_tool, case_name="test_flash_fire")
    assert metrics["ok"] is True
    assert metrics["metrics"].get("peak_temperature_k", 0) > 800.0, metrics
    assert metrics["metrics"].get("min_regress_b", 1.0) < 0.95, metrics


def test_mcp_stdio_protocol_handshake(tmp_path):
    """Spawn the real MCP server subprocess over stdio and verify tools/resources/prompts."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def _run():
        env = os.environ.copy()
        env["OPENFOAM_WORKSPACE"] = str(tmp_path)
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "openfoam_fire_mcp.server"],
            env=env,
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                tool_names = {t.name for t in tools_resp.tools}
                expected = {
                    "check_openfoam_environment",
                    "create_fire_case",
                    "inspect_case",
                    "update_case_parameter",
                    "generate_mesh",
                    "run_simulation",
                    "get_simulation_status",
                    "stop_simulation",
                    "extract_fire_metrics_tool",
                    "export_visualization",
                }
                assert expected.issubset(tool_names), f"Missing tools: {expected - tool_names}"

                res_resp = await session.list_resources()
                res_uris = {str(r.uri) for r in res_resp.resources}
                assert "openfoam://scenarios" in res_uris
                assert "openfoam://safety-thresholds" in res_uris

                prompts_resp = await session.list_prompts()
                prompt_names = {p.name for p in prompts_resp.prompts}
                assert {"simulate_pool_fire", "simulate_jet_fire", "simulate_flash_fire"}.issubset(prompt_names)

                call_resp = await session.call_tool("check_openfoam_environment", {})
                assert call_resp.content
                payload = json.loads(call_resp.content[0].text)
                assert payload["mode"] == "native"

    asyncio.run(_run())
