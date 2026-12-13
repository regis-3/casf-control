import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS


ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ["--schemas", str(ROOT / "config" / "library"),
           str(ROOT / "config" / "examples" / "thermal")]
SCENARIO = ROOT / "config" / "scenarios" / "thermal_quick.json"
RECONFIGURE_SCENARIO = ROOT / "config" / "scenarios" / "thermal_reconfigure.json"
ENERGY_SCHEMAS = ["--schemas", str(ROOT / "config" / "examples" / "energy")]
ENERGY_SCENARIO = ROOT / "config" / "scenarios" / "energy_meter_quick.json"


def cli(*args):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-m", "control_model", *args], cwd=ROOT,
                          env=env, capture_output=True, text=True)


class CliTests(unittest.TestCase):
    def test_config_action_between_ticks_and_replay(self):
        result = cli("run", "ThermalSil", *SCHEMAS, "--scenario", str(RECONFIGURE_SCENARIO))
        self.assertEqual(result.returncode, 0, result.stderr)
        records = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(records), 7)
        self.assertAlmostEqual(records[2]["outputs"]["heater"], 0.912)
        self.assertAlmostEqual(records[3]["outputs"]["temperature"], 21.994)
        self.assertEqual(records[4]["action"], "config")
        self.assertEqual(records[4]["config"], {"controller.loop.pid.kp": 0.4,
                                                 "controller.loop.pid.ki": 0.0})
        self.assertEqual(records[4]["checks"]["controller.loop.pid.kp"]["pass"], True)
        self.assertNotIn("dt", records[4])
        self.assertAlmostEqual(records[5]["outputs"]["heater"], 0.412)
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory, "run.json")
            saved = cli("run", "ThermalSil", *SCHEMAS, "--scenario", str(RECONFIGURE_SCENARIO),
                        "--save-run", str(manifest))
            self.assertEqual(saved.returncode, 0, saved.stderr)
            replayed = cli("replay", str(manifest))
            self.assertEqual(replayed.returncode, 0, replayed.stderr)
            self.assertEqual(replayed.stdout, saved.stdout)
            wrong = json.loads(RECONFIGURE_SCENARIO.read_text(encoding="utf-8"))
            wrong["steps"][4]["expect"]["controller.loop.pid.kp"] = 0.5
            wrong_path = Path(directory, "wrong_expect.json")
            wrong_path.write_text(json.dumps(wrong), encoding="utf-8")
            failed = cli("run", "ThermalSil", *SCHEMAS, "--scenario", str(wrong_path))
            self.assertEqual(failed.returncode, 1)
            self.assertIn("step[4] config controller.loop.pid.kp", failed.stderr)
            self.assertEqual(len(failed.stdout.splitlines()), 7)

    def test_invalid_config_action_rejected_before_trajectory(self):
        base = json.loads(RECONFIGURE_SCENARIO.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as directory:
            scenario = Path(directory, "bad_config.json")
            output = Path(directory, "trajectory.jsonl")
            cases = [
                ({"config": {"controller.loop.pid.i_limit": -1.0}}, "i_limit >= 0"),
                ({"config": {"controller.loop.pid.kp": 0.5,
                              "controller.loop.pid.i_limit": -1.0}}, "i_limit >= 0"),
                ({"config": {"controller.loop.pid.unknown": 1.0}}, "Unknown configuration parameter"),
                ({"config": {"controller.loop.pid.kp": True}}, "finite number"),
                ({"config": {"controller.loop.pid.kp": 1e100}}, "does not fit C float"),
                ({"config": {}}, "non-empty object"),
                ({"config": {"controller.loop.pid.kp": 0.5}, "domain": "control_10hz"},
                 "unknown fields"),
            ]
            for action, message in cases:
                with self.subTest(action=action):
                    altered = dict(base, steps=[base["steps"][0], action])
                    scenario.write_text(json.dumps(altered), encoding="utf-8")
                    result = cli("run", "ThermalSil", *SCHEMAS, "--scenario", str(scenario),
                                 "--output", str(output))
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("step[1]", result.stderr)
                    self.assertIn(message, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertFalse(output.exists())

    def test_new_energy_model_from_manual(self):
        validated = cli("validate", "EnergyMeter", *ENERGY_SCHEMAS)
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertEqual(json.loads(validated.stdout)["rows"], 2)
        inspected = cli("inspect", "EnergyMeter", *ENERGY_SCHEMAS)
        self.assertEqual(inspected.returncode, 0, inspected.stderr)
        self.assertEqual([row["type"] for row in json.loads(inspected.stdout)["operators"]],
                         ["Integrator", "Gain"])
        self.assertEqual(json.loads(inspected.stdout)["operators"][0]["state_details"]["val"]["initial"], 0.0)
        self.assertIn("out.energy_j", json.loads(inspected.stdout)["signal_paths"])
        ran = cli("run", "EnergyMeter", *ENERGY_SCHEMAS,
                  "--scenario", str(ENERGY_SCENARIO), "--format", "table")
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("Checks: 5/5 passed", ran.stdout)
        with tempfile.TemporaryDirectory() as directory:
            exported = cli("export-c", "EnergyMeter", *ENERGY_SCHEMAS,
                           "--out", directory, "--symbol", "energy_meter")
            self.assertEqual(exported.returncode, 0, exported.stderr)
            source = Path(json.loads(exported.stdout)["source"])
            self.assertTrue(source.is_file())
            subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                "-I", str(ROOT / "c_runtime"), "-I", directory,
                *(str(ROOT / "c_runtime" / name) for name in (
                    "cs_cdc.c", "cs_ops.c", "cs_pipeline.c")),
                str(source), "-lm", "-o", str(Path(directory, "libenergy_meter.so")),
            ], check=True, capture_output=True, text=True)

    def test_diagnostics_include_file_step_and_suggestions(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario = Path(directory, "bad.json")
            scenario.write_text(json.dumps({"version": 1, "schema": "EnergyMeter",
                                            "steps": [{"domain": "sample_10hzz"}]}), encoding="utf-8")
            bad_domain = cli("run", "EnergyMeter", *ENERGY_SCHEMAS,
                             "--scenario", str(scenario))
            self.assertEqual(bad_domain.returncode, 2)
            self.assertIn("bad.json: step[0]", bad_domain.stderr)
            self.assertIn("did you mean 'sample_10hz'", bad_domain.stderr)
            scenario.write_text(json.dumps({"version": 1, "schema": "EnergyMeter",
                                            "steps": [{"domain": "sample_10hz",
                                                       "inputs": {"powr_w": 10}}]}), encoding="utf-8")
            bad_port = cli("run", "EnergyMeter", *ENERGY_SCHEMAS,
                           "--scenario", str(scenario))
            self.assertEqual(bad_port.returncode, 2)
            self.assertIn("did you mean 'power_w'", bad_port.stderr)
            scenario.write_text('{"version":1,"version":1}', encoding="utf-8")
            duplicate = cli("run", "EnergyMeter", *ENERGY_SCHEMAS,
                            "--scenario", str(scenario))
            self.assertEqual(duplicate.returncode, 2)
            self.assertIn("bad.json", duplicate.stderr)
            self.assertIn("Duplicate JSON key 'version'", duplicate.stderr)

    def test_validate_and_inspect_report_compiled_model(self):
        validated = cli("validate", "ThermalSil", *SCHEMAS)
        self.assertEqual(validated.returncode, 0, validated.stderr)
        summary = json.loads(validated.stdout)
        self.assertEqual((summary["rows"], summary["pool_size"], summary["cdc_channels"]), (11, 53, 4))
        self.assertEqual(summary["domains"],
                         ["command_irq", "control_10hz", "sensor_25hz", "plant_50hz"])

        cut = cli("validate", "ThermalSil", *SCHEMAS, "--unit", "controller_mcu")
        self.assertEqual(cut.returncode, 0, cut.stderr)
        self.assertEqual((json.loads(cut.stdout)["rows"], json.loads(cut.stdout)["pool_size"]),
                         (3, 10))
        inspected_cut = cli("inspect", "ThermalSil", *SCHEMAS, "--unit", "controller_mcu")
        self.assertEqual(inspected_cut.returncode, 0, inspected_cut.stderr)
        boundary = json.loads(inspected_cut.stdout)["boundary_cdc"]
        self.assertEqual({(link["port"], link["mode"]) for link in boundary},
                         {("command.out", "zoh"), ("sensor.out.measured", "zoh"),
                          ("controller.out.heater", "unit_delay")})

        inspected = cli("inspect", "ThermalControllerFirmware", *SCHEMAS,
                        "--set", "controller.loop.pid.kp=1.25")
        self.assertEqual(inspected.returncode, 0, inspected.stderr)
        plan = json.loads(inspected.stdout)
        self.assertEqual((plan["rows"], plan["pool_size"], plan["cdc_channels"]), (3, 20, 0))
        self.assertEqual(plan["initial_config"]["controller.loop.pid.kp"], 1.25)
        self.assertEqual(set(plan["domain_details"][0]["inputs"]), {"target", "measurement"})
        self.assertEqual([row["type"] for row in plan["operators"]],
                         ["Subtractor", "PID_Basic", "Clamp"])

    def test_run_json_lines_matches_pipeline_and_can_write_file(self):
        executed = cli("run", "ThermalSil", *SCHEMAS, "--scenario", str(SCENARIO))
        self.assertEqual(executed.returncode, 0, executed.stderr)
        records = [json.loads(line) for line in executed.stdout.splitlines()]
        scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
        self.assertEqual(len(records), len(scenario["steps"]))
        pipe = SchemaCompiler(SCHEMA_DIRS).compile("ThermalSil")
        for number, (step, record) in enumerate(zip(scenario["steps"], records)):
            expected = pipe.step(index=step["domain"], inputs=step.get("inputs"), dt=step.get("dt"))
            self.assertEqual(record["step"], number)
            self.assertEqual(record["domain"], step["domain"])
            self.assertEqual(record["inputs"], step.get("inputs", {}))
            self.assertEqual(record["dt"], pipe.indices[step["domain"]].spec.clamp_dt(step.get("dt")))
            self.assertEqual(record["outputs"], expected)
            self.assertEqual(record["observed"],
                             {name: pipe.probe(name) for name in scenario["observe"]})
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory, "trajectory.jsonl")
            saved = cli("run", "ThermalSil", *SCHEMAS, "--scenario", str(SCENARIO),
                        "--output", str(output))
            self.assertEqual(saved.returncode, 0, saved.stderr)
            self.assertEqual(saved.stdout, "")
            self.assertEqual(output.read_text(encoding="utf-8"), executed.stdout)

    def test_export_c_writes_compilable_model(self):
        with tempfile.TemporaryDirectory() as directory:
            exported = cli("export-c", "ThermalControllerFirmware", *SCHEMAS,
                           "--out", directory, "--symbol", "cli_controller")
            self.assertEqual(exported.returncode, 0, exported.stderr)
            report = json.loads(exported.stdout)
            header = Path(report["header"])
            source = Path(report["source"])
            self.assertTrue(header.is_file())
            self.assertTrue(source.is_file())
            self.assertIn("#define CLI_CONTROLLER_POOL_SIZE 20u", header.read_text(encoding="utf-8"))
            library = Path(directory, "libcli_controller.so")
            subprocess.run([
                "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                "-I", str(ROOT / "c_runtime"), "-I", directory,
                *(str(ROOT / "c_runtime" / name) for name in (
                    "cs_cdc.c", "cs_ops.c", "cs_pipeline.c")),
                str(source), "-lm", "-o", str(library),
            ], check=True, capture_output=True, text=True)
            self.assertTrue(library.is_file())

    def test_run_reports_effective_dt(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario = Path(directory, "one_step.json")
            scenario.write_text(json.dumps({
                "version": 1,
                "schema": "ThermalControllerFirmware",
                "steps": [{"domain": "control_10hz", "dt": 0.5,
                           "inputs": {"target": 26.0, "measurement": 22.0}}],
            }), encoding="utf-8")
            result = cli("run", "ThermalControllerFirmware", *SCHEMAS,
                         "--scenario", str(scenario))
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads(result.stdout)
            self.assertEqual(record["dt"], 0.2)
            self.assertEqual(record["inputs"], {"target": 26.0, "measurement": 22.0})

    def test_expectations_and_readable_report(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario = Path(directory, "checks.json")
            report = Path(directory, "report.txt")
            base = {"version": 1, "schema": "ThermalControllerFirmware",
                    "observe": ["out.heater"],
                    "steps": [{"domain": "control_10hz",
                               "inputs": {"target": 26.0, "measurement": 22.0},
                               "expect": {"out.heater": {"value": 1.0005, "abs_tol": 0.001}}}]}
            scenario.write_text(json.dumps(base), encoding="utf-8")
            passed = cli("run", "ThermalControllerFirmware", *SCHEMAS,
                         "--scenario", str(scenario), "--format", "table", "--report", str(report))
            self.assertEqual(passed.returncode, 0, passed.stderr)
            self.assertIn("out.heater=1", passed.stdout)
            self.assertIn("Checks: 1/1 passed | Result: PASS", passed.stdout)
            self.assertEqual(report.read_text(encoding="utf-8"), passed.stdout)

            base["steps"][0]["expect"]["out.heater"] = 0.0
            scenario.write_text(json.dumps(base), encoding="utf-8")
            failed = cli("run", "ThermalControllerFirmware", *SCHEMAS,
                         "--scenario", str(scenario))
            self.assertEqual(failed.returncode, 1)
            check = json.loads(failed.stdout)["checks"]["out.heater"]
            self.assertEqual((check["actual"], check["expected"], check["pass"]), (1.0, 0.0, False))
            self.assertIn("step[0] control_10hz out.heater", failed.stderr)
            failed_report = cli("run", "ThermalControllerFirmware", *SCHEMAS,
                                "--scenario", str(scenario), "--format", "table")
            self.assertEqual(failed_report.returncode, 1)
            self.assertIn("Failures:", failed_report.stdout)
            self.assertIn("expected 0, actual 1", failed_report.stdout)

    def test_saved_run_replays_and_detects_changed_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario = Path(directory, "scenario.json")
            scenario.write_bytes(SCENARIO.read_bytes())
            manifest = Path(directory, "run.json")
            initial = cli("run", "ThermalSil", *SCHEMAS, "--scenario", str(scenario),
                          "--set", "controller.loop.pid.kp=1.1", "--save-run", str(manifest))
            self.assertEqual(initial.returncode, 0, initial.stderr)
            saved = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(saved["overrides"], {"controller.loop.pid.kp": 1.1})
            self.assertEqual(saved["schema"], "ThermalSil")
            self.assertIn(str(scenario.resolve()), saved["sha256"])
            replayed = cli("replay", str(manifest))
            self.assertEqual(replayed.returncode, 0, replayed.stderr)
            self.assertEqual(replayed.stdout, initial.stdout)
            changed_format = cli("replay", str(manifest), "--format", "table")
            self.assertEqual(changed_format.returncode, 0, changed_format.stderr)
            self.assertIn("Result: PASS", changed_format.stdout)
            overwrite = cli("replay", str(manifest), "--output", str(manifest))
            self.assertEqual(overwrite.returncode, 2)
            self.assertIn("must not overwrite", overwrite.stderr)
            self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), saved)

            scenario.write_text(scenario.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            changed = cli("replay", str(manifest))
            self.assertEqual(changed.returncode, 2)
            self.assertIn("Run inputs changed", changed.stderr)
            self.assertEqual(changed.stdout, "")

    def test_invalid_expectations_are_rejected_before_output(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario = Path(directory, "scenario.json")
            output = Path(directory, "trajectory.jsonl")
            base = {"version": 1, "schema": "ThermalControllerFirmware",
                    "steps": [{"domain": "control_10hz", "expect": {}}]}
            for expectation, message in (
                ({"out.unknown": 1.0}, "unknown expected signal"),
                ({"out.heater": {"value": 1.0, "abs_tol": -0.1}}, "nonnegative"),
                ({"out.heater": {"abs_tol": 0.1}}, "requires value"),
                ({"out.heater": float("nan")}, "finite number"),
            ):
                base["steps"][0]["expect"] = expectation
                scenario.write_text(json.dumps(base), encoding="utf-8")
                result = cli("run", "ThermalControllerFirmware", *SCHEMAS,
                             "--scenario", str(scenario), "--output", str(output))
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)
                self.assertFalse(output.exists())

    def test_errors_are_reported_without_tracebacks_or_partial_output(self):
        with tempfile.TemporaryDirectory() as directory:
            invalid = Path(directory, "invalid.json")
            output = Path(directory, "trajectory.jsonl")
            base = json.loads(SCENARIO.read_text(encoding="utf-8"))
            cases = [
                (["validate", "Missing", *SCHEMAS], "not found"),
                (["validate", "ThermalSil", "--schemas", str(Path(directory, "missing"))],
                 "does not exist"),
                (["inspect", "ThermalSil", *SCHEMAS, "--set", "bad=1"],
                 "Unknown parameter override"),
                (["export-c", "ThermalSil", *SCHEMAS, "--out", directory,
                  "--symbol", "not-valid"], "symbol"),
            ]
            for arguments, message in cases:
                with self.subTest(arguments=arguments):
                    result = cli(*arguments)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(message, result.stderr)
                    self.assertNotIn("Traceback", result.stderr)

            for change, message in (
                ({"version": 2}, "version 1"),
                ({"steps": [{"domain": "control_10hz", "inputs": {"typo": 1}}]}, "unknown inputs"),
                ({"observe": ["out.unknown"]}, "Unknown observed signal"),
                ({"steps": [{"domain": "plant_50hz", "inputs": {"ambient": float("nan")}}]},
                 "finite number"),
            ):
                altered = dict(base, **change)
                invalid.write_text(json.dumps(altered), encoding="utf-8")
                result = cli("run", "ThermalSil", *SCHEMAS, "--scenario", str(invalid),
                             "--output", str(output))
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, result.stderr)
                self.assertFalse(output.exists())

            first = Path(directory, "first")
            second = Path(directory, "second")
            first.mkdir()
            second.mkdir()
            duplicate = {"id": "Repeated", "in": {}, "out": {}, "nodes": [], "links": []}
            for folder in (first, second):
                Path(folder, "model.json").write_text(json.dumps(duplicate), encoding="utf-8")
            result = cli("validate", "Repeated", "--schemas", str(first), str(second))
            self.assertEqual(result.returncode, 2)
            self.assertIn("Duplicate schema ID", result.stderr)


if __name__ == "__main__":
    unittest.main()
