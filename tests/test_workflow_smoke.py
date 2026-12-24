"""Smoke tests for module imports and pure functions."""

import pytest


class FakeClient:
    """Answers the heated chamber lookup and records the mutations sent."""

    def __init__(self, heated_chamber):
        self.heated_chamber = heated_chamber
        self.sent = []

    def query(self, query, variables=None):
        if "heatedChamber" in query:
            return {"gcodeV2": {"printer": {"heatedChamber": self.heated_chamber}}}, None, ""
        self.sent.append(variables["input"])
        created = {"id": "run-1", "name": "run"}
        return {"createOptimizationV2": created, "createSimulationV2": created}, None, ""


def test_import_helio_api():
    """Top-level package imports successfully."""
    import helio_api

    assert hasattr(helio_api, "HelioClient")
    assert hasattr(helio_api, "load_pat_token")
    assert hasattr(helio_api, "run_simulation")
    assert hasattr(helio_api, "run_optimization")


def test_import_all_modules():
    """All submodules are importable."""
    from helio_api import (  # noqa: F401
        auth,
        catalog,
        client,
        download,
        optimize,
        queries,
        simulate,
        upload,
    )


def test_compute_simulation_settings_with_temps():
    """compute_simulation_settings converts temperatures correctly."""
    from helio_api.simulate import compute_simulation_settings

    settings = compute_simulation_settings(chamber_temp=40, bed_temp=80)
    assert "stabilizedAirTemperature" in settings
    # 40 + 273.15 = 313.15
    assert abs(settings["stabilizedAirTemperature"] - 313.15) < 0.01
    # (40 + 80) / 2 + 273.15 = 333.15
    assert abs(settings["airTemperatureAboveBuildPlate"] - 333.15) < 0.01


def test_compute_simulation_settings_no_temps():
    """compute_simulation_settings with no temps returns minimal settings."""
    from helio_api.simulate import compute_simulation_settings

    settings = compute_simulation_settings()
    assert "temperatureStabilizationHeight" in settings
    assert "stabilizedAirTemperature" not in settings


def test_build_optimization_settings_basic():
    """build_optimization_settings sets HYBRID optimizer and converts units."""
    from helio_api.optimize import build_optimization_settings

    settings = build_optimization_settings(
        min_velocity_mm=20,
        max_velocity_mm=300,
        from_layer=2,
        to_layer=100,
    )
    assert settings["optimizer"] == "HYBRID"
    assert settings["residualStrategySettings"] == {"strategy": "LINEAR"}
    assert settings["minVelocity"] == 0.02
    assert settings["maxVelocity"] == 0.3
    assert settings["layersToOptimize"] == [{"fromLayer": 2, "toLayer": 100}]


def test_build_optimization_settings_clamps_from_layer():
    """fromLayer is clamped to minimum 2."""
    from helio_api.optimize import build_optimization_settings

    settings = build_optimization_settings(from_layer=1, to_layer=-1)
    assert settings["layersToOptimize"] == [{"fromLayer": 2, "toLayer": -1}]


def test_build_optimization_settings_with_priority():
    """Print priority is included in settings."""
    from helio_api.optimize import build_optimization_settings

    settings = build_optimization_settings(print_priority="QUALITY")
    assert settings["printPriority"] == "QUALITY"
    assert settings["optimizer"] == "HYBRID"


def test_convert_units():
    """Unit conversion functions produce correct results."""
    from helio_api.optimize import convert_speed_mm_to_m, convert_volumetric_mm3_to_m3

    assert convert_speed_mm_to_m(1000) == 1.0
    assert convert_speed_mm_to_m(5) == 0.005
    assert convert_volumetric_mm3_to_m3(1e9) == 1.0


def test_queries_are_strings():
    """GraphQL query constants are non-empty strings."""
    from helio_api import queries

    assert isinstance(queries.QUERY_PRESIGNED_URL, str)
    assert "getPresignedUrl" in queries.QUERY_PRESIGNED_URL
    assert isinstance(queries.MUTATION_CREATE_SIMULATION, str)
    assert "CreateSimulation" in queries.MUTATION_CREATE_SIMULATION
    assert isinstance(queries.MUTATION_CREATE_OPTIMIZATION, str)
    assert "CreateOptimization" in queries.MUTATION_CREATE_OPTIMIZATION
    assert isinstance(queries.QUERY_THERMAL_HISTORIES, str)


def test_api_url_constants():
    """API URL constants point to correct endpoints."""
    from helio_api.client import API_URL_CHINA, API_URL_GLOBAL

    assert "api.helioadditive.com" in API_URL_GLOBAL
    assert "api.helioam.cn" in API_URL_CHINA


def test_optimize_refuses_chamber_temp_for_heated_chamber():
    """A heated chamber gets its temperature from the filament profile."""
    from helio_api import compute_simulation_settings, create_optimization

    client = FakeClient(heated_chamber=True)
    with pytest.raises(ValueError, match="filament profile and slice again"):
        create_optimization(client, "g", compute_simulation_settings(chamber_temp=40))
    assert client.sent == []

    # Without a chamber temperature the optimization goes through.
    create_optimization(client, "g", compute_simulation_settings())
    assert "stabilizedAirTemperature" not in client.sent[0]["simulationSettings"]


@pytest.mark.parametrize("heated_chamber", [False, None])
def test_optimize_accepts_chamber_temp_otherwise(heated_chamber):
    """Not heated and unknown printers keep accepting a chamber temperature."""
    from helio_api import compute_simulation_settings, create_optimization

    client = FakeClient(heated_chamber)
    settings = compute_simulation_settings(chamber_temp=40)
    create_optimization(client, "g", settings)
    assert client.sent[0]["simulationSettings"] == settings


def test_optimize_accepts_chamber_temp_when_lookup_fails():
    """A failed heated chamber lookup counts as unknown."""
    from helio_api import has_heated_chamber

    class FailingClient:
        def query(self, query, variables=None):
            return None, ["Network error"], ""

    assert has_heated_chamber(FailingClient(), "g") is None


def test_simulate_accepts_chamber_temp_for_heated_chamber():
    """Simulations accept a chamber temperature on every printer."""
    from helio_api import compute_simulation_settings, create_simulation

    client = FakeClient(heated_chamber=True)
    settings = compute_simulation_settings(chamber_temp=40)
    create_simulation(client, "g", settings)
    assert client.sent[0]["simulationSettings"] == settings


@pytest.mark.parametrize("cli", ["basic_cli", "interactive_cli"])
def test_cli_skips_chamber_prompt_when_refused(cli, monkeypatch, capsys):
    """The CLIs ask only for the bed temperature when a chamber value is refused."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[1] / "examples" / f"{cli}.py"
    spec = importlib.util.spec_from_file_location(cli, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    prompts = []
    monkeypatch.setattr("builtins.input", lambda p: prompts.append(p) or "60")
    assert module._prompt_temperatures(ask_chamber=False) == (None, 60.0)
    assert len(prompts) == 1 and "Bed" in prompts[0]
    assert "slice again" in capsys.readouterr().out
