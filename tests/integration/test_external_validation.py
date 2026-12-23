"""External validation framework: adapters, integrity, schema, alignment, leakage, metrics,
holdout evaluation, reproducibility and provenance.

All fixtures are tiny files written here; nothing is downloaded. Fixture data are generated
for the tests and are never registered as experimental data.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pytest

from motionproof.external_validation.adapters import ADAPTERS
from motionproof.external_validation.experiments import runs
from motionproof.external_validation.metrics.errors import by_group, errors
from motionproof.external_validation.provenance import store
from motionproof.external_validation.reports import record
from motionproof.external_validation.schemas.trial import SchemaError, Signal, align


def _register(root: Path, key: str, rel: str) -> None:
    """Enter an already written raw file in the manifest, as an import would."""
    m = store.load_manifest(root, key)
    m["files"][rel] = store.verify(store.dataset_dir(root, key) / "raw" / rel, None, None)
    store.save_manifest(root, key, m)


# ---- schema and units -----------------------------------------------------------------------

def test_signal_rejects_missing_samples_and_non_si_units() -> None:
    with pytest.raises(SchemaError, match="non-finite"):
        Signal("q", np.array([0.0, np.nan, 1.0]), "rad", "q")
    with pytest.raises(SchemaError, match="not an SI unit"):
        Signal("q", np.array([0.0, 1.0]), "deg", "q")
    with pytest.raises(SchemaError, match="strictly increasing"):
        Signal("q", np.array([0.0, 1.0, 2.0]), "rad", "q", time_s=np.array([0.0, 0.1, 0.1]))


def test_alignment_interpolates_and_never_extrapolates() -> None:
    s = Signal("q", np.array([0.0, 2.0, 4.0]), "rad", "q", time_s=np.array([0.0, 1.0, 2.0]))
    assert np.allclose(align(np.array([0.5, 1.5]), s), [1.0, 3.0])
    with pytest.raises(SchemaError, match="extrapolate"):
        align(np.array([2.5]), s)


def test_nist_adapter_converts_units_and_reads_conditions(tmp_path: Path) -> None:
    raw = tmp_path / "nist-ur5" / "raw"
    raw.mkdir(parents=True)
    rows = []
    for i in range(5):
        groups = [[0.008 * i]] + [[10.0 * i + j for j in range(6)] for _ in range(11)] \
            + [[25.0 + i] * 6]
        rows.append("(" + ", ".join("[" + ", ".join(map(str, g)) + "]" for g in groups) + ")")
    (raw / "coldstart_halfspeed_payload45lb_2.csv").write_text("\n".join(rows) + "\n")
    _register(tmp_path, "nist-ur5", "coldstart_halfspeed_payload45lb_2.csv")
    tr = ADAPTERS["nist-ur5"].load(tmp_path, "coldstart_halfspeed_payload45lb_2.csv")
    assert tr.conditions == {"cold_start": True, "speed": "half", "payload_kg": 20.412,
                             "payload_lb": 45, "repeat": 2}
    assert tr.signals["J2/q"].values[1] == pytest.approx(11.0 * math.pi / 180)
    assert tr.signals["J1/temperature"].values[0] == pytest.approx(298.15)
    assert tr.signals["J1/temperature"].unit == "K"


def test_malformed_rows_are_rejected(tmp_path: Path) -> None:
    raw = tmp_path / "nist-ur5" / "raw"
    raw.mkdir(parents=True)
    (raw / "halfspeed_payload16lb_1.csv").write_text("([1.0], [1, 2, 3])\n")
    with pytest.raises(SchemaError, match="groups"):
        ADAPTERS["nist-ur5"].load(tmp_path, "halfspeed_payload16lb_1.csv")


def test_anchor_parquet_long_format(tmp_path: Path) -> None:
    pa = pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq

    raw = tmp_path / "anchor-lab" / "raw" / "h1_elbow_teststand"
    raw.mkdir(parents=True)
    name = "h1-elbow-teststand-sysid-1p0hz-amp-small-position9"
    tn, fields, vals = [], [], []
    for i in range(10):
        for f, v in (("elbow_q", 0.1 * i), ("elbow_temp", 30.0), ("elbow_tau", 1.0)):
            tn.append(1_000_000_000 + 2_000_000 * i)
            fields.append(f)
            vals.append(v)
    pq.write_table(pa.table({"time_ns": tn, "experiment": [name] * len(tn), "field": fields,
                             "value": vals}), raw / f"{name}.parquet")
    tr = ADAPTERS["anchor-lab"].load(tmp_path, f"h1_elbow_teststand/{name}.parquet")
    assert tr.conditions["position"] == 9 and tr.conditions["frequency_hz"] == 1.0
    assert tr.signals["elbow/temperature"].values[0] == pytest.approx(303.15)
    assert tr.signals["elbow/q"].time_s[1] == pytest.approx(0.002)  # type: ignore[index]
    assert tr.t0_ns == 1_000_000_000
    with pytest.raises(SchemaError, match="required signals missing"):
        tr.require("elbow/dq")


# ---- integrity ---------------------------------------------------------------------------

def test_download_is_verified_and_original_never_overwritten(tmp_path: Path) -> None:
    src = tmp_path / "source.bin"
    src.write_bytes(b"measured data")
    md5 = hashlib.md5(b"measured data").hexdigest()
    root = tmp_path / "data"
    e = store.fetch(root, "kuka-kr300", "a.bin", src.as_uri(), "md5", md5)
    assert e["integrity"] == "verified against published checksum"
    src.write_bytes(b"changed upstream")
    store.fetch(root, "kuka-kr300", "a.bin", src.as_uri(), "md5", md5)  # not re-downloaded
    assert (root / "kuka-kr300" / "raw" / "a.bin").read_bytes() == b"measured data"
    with pytest.raises(store.IntegrityError):
        store.fetch(root, "kuka-kr300", "b.bin", src.as_uri(), "md5", md5)
    manifest = json.loads((root / "kuka-kr300" / "manifest.json").read_text())
    assert manifest["licence"] and manifest["citation"] and manifest["files"]["a.bin"]["url"]


# ---- metrics ------------------------------------------------------------------------------

def test_error_metrics() -> None:
    obs, pred = np.array([1.0, 2.0, 3.0, 4.0]), np.array([1.0, 2.0, 2.0, 6.0])
    e = errors(obs, pred)
    assert e["rmse"] == pytest.approx(math.sqrt(5 / 4))
    assert e["mae"] == pytest.approx(0.75)
    assert e["max_abs"] == pytest.approx(2.0)
    assert e["mean_error"] == pytest.approx(-0.25)
    g = by_group(obs, pred, ["a", "a", "b", "b"])
    assert g["a"]["rmse"] == 0.0 and g["b"]["n"] == 2
    with pytest.raises(ValueError):
        errors(obs, pred[:3])


def test_leakage_guard() -> None:
    with pytest.raises(runs.LeakageError):
        runs.check_disjoint(["t1", "t2"], ["t2", "t3"])


# ---- transmission-error protocol on a fixture -------------------------------------------

def _te_fixture(root: Path, validation_scale: float = 1.0) -> None:
    rng = np.random.default_rng(0)
    for role in ("identification", "validation"):
        for axis in ("axis_2", "axis_3"):
            d = store.dataset_dir(root, "stuttgart-te") / "raw" / role / axis
            d.mkdir(parents=True, exist_ok=True)
            for v in (-0.1, 0.1):
                q = np.arange(-1.0, 1.0, 2e-4) * np.sign(v)
                te = (1e-3 + 2e-4 * np.sign(v) + 5e-4 * np.sin(37 * q) + 2e-4 * np.cos(120 * q))
                if role == "validation":
                    te = te * validation_scale
                te = te + rng.normal(0, 1e-5, len(q))
                rel = f"{role}/{axis}/q_set_dot={v:.4f}.csv"
                rows = "\n".join(f"{a},{b},{c}" for a, b, c in zip(q + te, q, te, strict=True))
                (d / f"q_set_dot={v:.4f}.csv").write_text("theta,q_set,theta_TE\n" + rows)
                _register(root, "stuttgart-te", rel)


def test_te_fit_uses_identification_only_and_predicts_holdout(tmp_path: Path) -> None:
    _te_fixture(tmp_path)
    r = runs.run("transmission-error", tmp_path)
    assert r["status"] == "PASS"
    ax = r["axes"]["axis_2"]
    assert 37 in ax["orders"] and 120 in ax["orders"]
    assert ax["fit"]["parameters"]["b_half"] == pytest.approx(2e-4, abs=2e-5)
    assert all(t.startswith("identification/") for t in ax["identification_trials"])
    assert all(t.startswith("validation/") for t in ax["validation_trials"])
    # changing only the validation files must not change the fitted model
    other = tmp_path / "other"
    _te_fixture(other, validation_scale=3.0)
    r2 = runs.run("transmission-error", other)
    assert r2["axes"]["axis_2"]["fit"] == ax["fit"]
    assert r2["axes"]["axis_2"]["orders"] == ax["orders"]
    assert r2["status"] == "FAIL"  # and the holdout honestly reports the mismatch


def test_runs_are_recorded_reproducibly_with_provenance(tmp_path: Path) -> None:
    _te_fixture(tmp_path)
    a = record.save(tmp_path, runs.run("transmission-error", tmp_path))
    b = record.save(tmp_path, runs.run("transmission-error", tmp_path))
    assert (a["id"], b["id"]) == ("VALIDATION_001", "VALIDATION_002")
    ra, rb = a["result"], b["result"]
    assert ra["axes"]["axis_3"]["metrics"] == rb["axes"]["axis_3"]["metrics"]
    assert len(a["files"]) == 8 and all("sha256" in f for f in a["files"].values())
    assert (tmp_path / "runs" / "VALIDATION_001" / "report.md").exists()
    assert ra["reproduce"] == "motionproof external validate transmission-error"
    ev = ra["evidence"]
    assert {e["evidence"] for e in ev} == {"EXTERNAL_CALIBRATION", "EXTERNAL_VALIDATION"}
    assert all("not a measurement of the MotionProof reference gearbox" in e["scope"]
               for e in ev)
    assert all("doi:10.18419/DARUS-5760" in e["citation"] for e in ev)
    assert [r["id"] for r in record.list_runs(tmp_path)] == ["VALIDATION_001", "VALIDATION_002"]


def test_missing_data_is_not_run_and_tcp_is_insufficient(tmp_path: Path) -> None:
    for pid in ("h1-friction", "so101-tracking", "kuka-inverse", "kuka-inverse-v2",
                "nist-tracking", "nist-tracking-v2", "transmission-error-v4",
                "transmission-error-axis1", "nist-dynamics", "so101-joints", "g1-arm-servo",
                "g1-arm-servo-v2", "g1-leg-servo", "cycloidal-te"):
        assert runs.run(pid, tmp_path)["status"] == "NOT RUN"
    assert runs.run("nist-tcp", tmp_path)["status"] == "INSUFFICIENT DATA"


def test_field_names_split_on_the_longest_known_suffix() -> None:
    from motionproof.external_validation.adapters.anchor_lab import G1_ARM_RE, split_field

    assert split_field("elbow/actual_q") == ("elbow", "actual_q")
    assert split_field("elbow_q") == ("elbow", "q")
    assert split_field("elbow_dq") == ("elbow", "dq")
    assert split_field("left_elbow_command_q") == ("left_elbow", "command_q")
    assert split_field("left_elbow_tau_abs") == ("left_elbow", "tau_abs")
    assert split_field("elbow/present_load_raw") is None
    assert split_field("kp") is None
    g = G1_ARM_RE.match("g1-arm-single-joint-shoulder-pitch-sine-sweep-pose-b-forward-x.parquet")
    assert g is not None and g.groups() == ("shoulder-pitch", "sine-sweep", "b")


def test_excited_joint_is_the_largest_command_span() -> None:
    from motionproof.external_validation.schemas.trial import Trial

    t = np.linspace(0, 1, 50)
    sig = {f"{j}/{k}": Signal(f"{j}/{k}", a * np.sin(t), "rad", k, "none", t)
           for j, a in (("a", 0.2), ("b", 0.9), ("c", 2.0)) for k in ("q", "q_cmd")}
    del sig["c/q"]  # c has no measured position, so it cannot be the excited joint
    tr = Trial("anchor-lab", "x", "x.parquet", sig, {}, 0)
    j = runs.excited_joint(tr)
    assert j is not None and j[0] == "b" and j[1] == pytest.approx(0.9 * np.sin(1.0))


def test_gravity_sag_uses_cumulative_chain_angles() -> None:
    from motionproof.external_validation.schemas.trial import Trial

    assert runs.gravity_sag_names("right_shoulder_yaw") == ()
    assert runs.gravity_sag_names("left_knee") == ("sag_sin_knee", "sag_cos_knee",
                                                    "sag_sin_ankle_pitch",
                                                    "sag_cos_ankle_pitch")
    t = np.linspace(0, 1, 11)
    sig = {f"left_{j}/{k}": Signal(f"left_{j}/{k}", np.full_like(t, a), "rad", k, "none", t)
           for j, a in (("hip_pitch", 0.3), ("knee", 0.5), ("ankle_pitch", -0.2))
           for k in ("q", "q_cmd")}
    d = runs.g1_gravity_series(Trial("anchor-lab", "x", "x.parquet", sig, {}, 0), "left_knee")
    assert d["sag"].shape == (11, 4)
    assert d["sag"][0] == pytest.approx([np.sin(0.8), np.cos(0.8), np.sin(0.6), np.cos(0.6)])


def test_servo_sag_shifts_the_set_point_by_the_static_deflection() -> None:
    t = np.arange(0, 3, 0.01)
    cmd = np.zeros_like(t)
    p = np.array([40.0, 0.9, 20.0, 0.0, 0.0, 0.05])
    q = runs._servo_sim(p, t, t, cmd, 0.0, sag=np.ones((len(t), 1)))
    assert q[-1] == pytest.approx(0.05, abs=1e-4)
    assert np.array_equal(runs._servo_sim(p[:5], t, t, cmd, 0.0), np.zeros_like(t))


def test_joint_friction_fit_recovers_known_parameters() -> None:
    t = np.arange(0, 20, 0.002)
    q = 0.6 * np.sin(2 * np.pi * 0.5 * t)
    dq = np.gradient(q, t)
    ddq = np.gradient(dq, t)
    tau = 0.05 * ddq + 0.3 * dq + 0.8 * np.tanh(dq / 0.02) + 2.0 * np.sin(q) + 0.1
    d = {"t": t, "q": q, "dq": dq, "ddq": ddq, "tau": tau}
    r = runs._joint_validation([d], [d], ["x"])
    p = r["model"]["fit"]["parameters"]
    assert p["c_viscous"] == pytest.approx(0.3, rel=1e-6)
    assert p["F_coulomb"] == pytest.approx(0.8, rel=1e-6)
    assert r["model"]["validation"]["rmse"] < 1e-9 < r["baseline"]["validation"]["rmse"]


def test_te_windup_column_recovers_speed_dependent_offset() -> None:
    from motionproof.external_validation.schemas.trial import Trial

    trials = []
    for v in (-0.5, -0.2, 0.2, 0.5):
        q = np.linspace(-1.0, 2.0, 3000)
        te = 1e-4 + 5e-4 * np.sign(v) - 6e-3 * v + 2e-4 * np.sin(40 * q)
        trials.append(Trial("stuttgart-te", f"v{v}", "x", {
            "q_set": Signal("q_set", q, "rad", "q_set"),
            "theta_TE": Signal("theta_TE", te, "rad", "theta_TE")}, {"q_set_dot_rad_s": v}))
    X, y, _, names = runs._te_design(trials, [40], windup=True)
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    assert names[:3] == ["c0", "b_half", "w_windup"]
    assert beta[2] == pytest.approx(-6e-3, rel=1e-6)
    X3, _, _, names3 = runs._te_design(trials, [40])
    assert "w_windup" not in names3 and X3.shape[1] == X.shape[1] - 1


def test_coupled_gravity_is_added_to_the_model_only() -> None:
    t = np.arange(0, 20, 0.01)
    q2, q3 = 0.3 * np.sin(0.7 * t), 0.8 * np.sin(0.4 * t + 1.0)
    dq = np.gradient(q3, t)
    ddq = np.gradient(dq, t)
    tau = 0.05 * ddq + 0.5 * np.tanh(dq / 0.02) + 3.0 * np.cos(q2 + q3)
    d = {"t": t, "q": q3, "dq": dq, "ddq": ddq, "tau": tau,
         "gravity": np.column_stack([np.sin(q2 + q3), np.cos(q2 + q3)])}
    r = runs._joint_validation([d], [d], ["x"], coupled=True)
    assert "gc0" in r["model"]["fit"]["parameters"]
    assert "gc0" not in r["baseline"]["fit"]["parameters"]
    assert "F_coulomb" not in r["coupled_rigid"]["fit"]["parameters"]
    assert r["model"]["validation"]["rmse"] < 1e-9 < r["coupled_rigid"]["validation"]["rmse"]


def test_ur5_gravity_columns_follow_the_parallel_joint_angles() -> None:
    n = 50
    q = {k: np.linspace(-1.0, 1.0, n) * k for k in range(1, 7)}
    s = {f"J{k}/q": Signal(f"J{k}/q", q[k], "rad", "q") for k in range(1, 7)}
    assert runs._ur5_gravity(s, 1) is None and runs._ur5_gravity(s, 6) is None
    g2 = runs._ur5_gravity(s, 2)
    assert g2 is not None and g2.shape == (n, 4)
    assert np.allclose(g2[:, 2], np.sin(q[2] + q[3] + q[4]))
    g4, g5 = runs._ur5_gravity(s, 4), runs._ur5_gravity(s, 5)
    assert g4 is not None and g4.shape == (n, 6)
    assert g5 is not None and g5.shape == (n, 4)


def test_baseline_columns_are_shared_by_every_variant() -> None:
    t = np.arange(0, 10, 0.01)
    q = 0.5 * np.sin(t)
    d = {"t": t, "q": q, "dq": np.cos(t), "ddq": -np.sin(t), "tau": q,
         "base": np.column_stack([2 * q]), "gravity": np.column_stack([np.cos(2 * q)])}
    r = runs._joint_validation([d], [d], ["x"], coupled=True)
    for v in ("baseline", "model", "coupled_rigid"):
        assert "b0" in r[v]["fit"]["parameters"]
    assert "gc0" not in r["baseline"]["fit"]["parameters"]


def test_parallel_map_keeps_order() -> None:
    assert runs.parallel_map(pow, [(2, 3), (3, 2), (5, 1)]) == [8, 9, 5]
    assert runs.parallel_map(pow, [(2, 10)]) == [1024]


def _toothed(teeth: int, r_root: float, r_tip: float, tooth_angle: float, internal: bool,
             height: float = 4.0):  # type: ignore[no-untyped-def]
    """A gear with straight-sided sector teeth: the tooth thickness on any circle r is exactly
    r * tooth_angle, which makes the measurement checkable."""
    import trimesh
    from shapely.geometry import Point, Polygon

    sectors = []
    for k in range(teeth):
        a = 2 * math.pi * k / teeth
        arc = np.linspace(a - tooth_angle / 2, a + tooth_angle / 2, 40)
        lo, hi = (r_tip, r_root) if internal else (r_root, r_tip)
        pts = [(lo * math.cos(t), lo * math.sin(t)) for t in arc] + \
              [(hi * math.cos(t), hi * math.sin(t)) for t in arc[::-1]]
        sectors.append(Polygon(pts))
    if internal:
        shape = Point(0, 0).buffer(r_root + 3.0, 2048).difference(Point(0, 0).buffer(r_root, 2048))
    else:
        shape = Point(0, 0).buffer(r_root, 2048)
    for s in sectors:
        shape = shape.union(s.buffer(1e-6))
    # side walls only: a horizontal cut through them is exactly the outline of the shape
    vertices, faces = [], []
    for ring in [shape.exterior, *shape.interiors]:
        xy = np.asarray(ring.coords)[:-1]
        n, base = len(xy), len(vertices)
        vertices += [(x, y, 0.0) for x, y in xy] + [(x, y, height) for x, y in xy]
        for i in range(n):
            j = (i + 1) % n
            faces += [(base + i, base + j, base + n + j), (base + i, base + n + j, base + n + i)]
    return trimesh.Trimesh(np.array(vertices), np.array(faces), process=False)


@pytest.mark.parametrize("internal", [False, True])
def test_print_file_tooth_thickness_is_measured_on_the_pitch_circle(internal: bool) -> None:
    from motionproof.external_validation.adapters import compact_sspg as cs

    teeth, module = 40, 1.0
    rp = module * teeth / 2
    angle = 0.9 * math.pi / teeth                      # teeth 10 % thinner than the space
    mesh = _toothed(teeth, rp + (1.25 if internal else -1.25), rp + (-1.0 if internal else 1.0),
                    angle, internal)
    r = cs.tooth_thickness(mesh, 2.0, teeth, module, internal)
    assert r["teeth"] == teeth and abs(r["centre_x"]) < 1e-3 and abs(r["centre_y"]) < 1e-3
    assert r["tooth_thickness"] == pytest.approx(rp * angle, rel=2e-3)
    assert r["space_width"] == pytest.approx(rp * (2 * math.pi / teeth - angle), rel=2e-3)


def test_sspg_prediction_follows_the_stage_model() -> None:
    """With no variation the result is the stage relation (j_sp + j_pr) / 2 / a; the tolerance
    model only adds play, and the run is fixed by its seed."""
    pred = runs.predict_sspg_backlash(0.0238, 0.0024, 0.0, samples=400)
    assert pred["cad_only"] == pytest.approx((0.0238 + 0.0024) / 2 / 22.5, rel=1e-9)
    assert pred["cad_only"] < pred["q05"] < pred["median"] < pred["q95"]
    again = runs.predict_sspg_backlash(0.0238, 0.0024, 0.0, samples=400)
    assert again["q95"] == pred["q95"]


def test_compact_check_is_not_run_without_its_print_files(tmp_path: Path) -> None:
    r = runs.run("compact-sspg-backlash", tmp_path)
    assert r["status"] == "NOT RUN" and r["benchmark"] == "X7"
    assert "motionproof external import compact-sspg" in r["reason"]


# ---- X13 cycloidal-drive protocol on fixtures --------------------------------------------

CYC = "stuttgart-cycloid"
CYC_IDENT = [(tau, w, t) for tau in (-500.0, 0.0, 500.0) for w in (-0.15, -0.05, 0.05, 0.15)
             for t in (30.0, 45.0)]
CYC_VALID = [(250.0, 0.1, 36.0), (-375.0, -0.12, 41.0), (125.0, -0.08, 28.0)]


def _cyc_write(root: Path, role: str, op: tuple[float, float, float], theta: np.ndarray,
               te: np.ndarray) -> str:
    rel = f"{role}/tau_load={op[0]}_theta_dot={op[1]}_T={op[2]}.csv"
    path = store.dataset_dir(root, CYC) / "raw" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("theta,theta_TE\n" + "\n".join(
        f"{a:.9g},{b:.9g}" for a, b in zip(theta, te, strict=True)))
    _register(root, CYC, rel)
    return rel


def _cyc_te(u: np.ndarray, op: tuple[float, float, float], periodic: float = 1.0) -> np.ndarray:
    """A drive that is exactly of the protocol's form, with known coefficients."""
    load, w, tc = op[0] / 1000, op[1], op[2] - 40
    return (1e-4 + 2e-4 * load + 1e-6 * tc + 5e-5 * np.sign(w) + 3e-4 * w
            + periodic * ((2e-4 + 1e-4 * load) * np.sin(11 * u) + 1.5e-4 * np.cos(40 * u)))


def _cyc_fixture(root: Path, monkeypatch: pytest.MonkeyPatch, periodic: float = 1.0,
                 validation_scale: float = 1.0) -> None:
    monkeypatch.setattr(runs, "CYC_FILES", {"identification": len(CYC_IDENT),
                                            "validation": len(CYC_VALID)})
    rng = np.random.default_rng(1)
    for role, ops in (("identification", CYC_IDENT), ("validation", CYC_VALID)):
        for op in ops:
            u = np.arange(0.0, 7.0, 4e-3) * np.sign(op[1])
            te = _cyc_te(u, op, periodic) + rng.normal(0, 2e-6, len(u))
            _cyc_write(root, role, op, u, te * (validation_scale if role == "validation" else 1))


def test_cycloidal_fit_recovers_the_drive_and_predicts_unseen_operating_points(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _cyc_fixture(tmp_path, monkeypatch)
    r = runs.run("cycloidal-te", tmp_path)
    assert r["status"] == "PASS" and [c["pass"] for c in r["criteria"]] == [True] * 4
    p = r["fit"]["parameters"]
    assert p["c1_load"] == pytest.approx(2e-4, abs=2e-6)
    assert p["b_half"] == pytest.approx(5e-5, abs=2e-6)
    assert p["v_windup"] == pytest.approx(3e-4, abs=2e-5)
    terms = {t["order"]: t for t in r["periodic_terms"]}
    assert terms[11]["sin"] == pytest.approx(2e-4, abs=2e-6)
    assert terms[11]["sin_load"] == pytest.approx(1e-4, abs=4e-6)
    assert terms[40]["cos"] == pytest.approx(1.5e-4, abs=2e-6)
    assert r["fit"]["rank"] == r["fit"]["columns"] == 5 + 4 * len(r["orders"])
    # at least 2 periods over the shortest identification recording (7 rad): k >= 4 pi / 7
    assert min(r["orders"]) >= 2 and len(r["orders"]) == 30
    # every file's errors, checked against the generating noise
    assert len(r["per_file_validation"]) == 3
    assert all(f["rmse_model"] == pytest.approx(2e-6, rel=0.2) and f["r2_model"] > 0.99
               for f in r["per_file_validation"])
    assert sum(g["files"] for g in r["validation_by_load"].values()) == 3
    # the plot stays inside one input revolution, where 120 orders are still resolved
    assert np.ptp(r["plot"]["x"]) <= 2 * math.pi


def test_cycloidal_fit_never_sees_validation_files(tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    _cyc_fixture(tmp_path / "a", monkeypatch)
    _cyc_fixture(tmp_path / "b", monkeypatch, validation_scale=3.0)
    a, b = (runs.run("cycloidal-te", tmp_path / d) for d in "ab")
    assert a["fit"] == b["fit"] and a["orders"] == b["orders"]
    assert a["periodic_terms"] == b["periodic_terms"]
    assert b["status"] == "FAIL" and b["headline"].endswith("criteria 1, 4 not met")


def test_cycloidal_fails_when_the_periodic_term_is_not_needed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Load, temperature and dead band explain everything: the protocol calls that a FAIL."""
    _cyc_fixture(tmp_path, monkeypatch, periodic=0.0)
    r = runs.run("cycloidal-te", tmp_path)
    assert [c["pass"] for c in r["criteria"]] == [True, True, False, True]
    assert r["status"] == "FAIL" and r["headline"].endswith("criterion 3 not met")


def test_cycloidal_gives_no_verdict_on_a_partial_import(tmp_path: Path,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    _cyc_fixture(tmp_path, monkeypatch)
    raw = store.dataset_dir(tmp_path, CYC) / "raw" / "validation"
    next(raw.iterdir()).unlink()
    r = runs.run("cycloidal-te", tmp_path)
    assert r["status"] == "NOT RUN" and "2 of 3 validation files" in r["reason"]
    assert "criteria" not in r


def test_cycloidal_orders_use_amplitude_not_recording_length(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Order 20 has the larger amplitude but sits in the shorter recording."""
    rels = []
    for op, span, k, amp in (((0.0, 0.05, 30.0), 40.0, 10, 1.0e-4),
                             ((0.0, 0.10, 30.0), 8.0, 20, 1.5e-4)):
        u = np.arange(0.0, span, 5e-3)
        rels.append(_cyc_write(tmp_path, "identification", op, u, amp * np.sin(k * u)))
    monkeypatch.setattr(runs, "CYC_ORDERS", 1)
    assert runs._cyc_orders(tmp_path, rels, np.zeros(5)) == [20]


def test_cycloidal_parse_cache_follows_the_raw_file(tmp_path: Path) -> None:
    op, u = (0.0, 0.05, 30.0), np.linspace(0, 1, 50)
    rel = _cyc_write(tmp_path, "identification", op, u, 1e-4 * u)
    raw = store.dataset_dir(tmp_path, CYC) / "raw" / rel
    before = raw.read_bytes()
    first = runs._cyc_arrays(tmp_path, rel)[1]
    assert np.array_equal(runs._cyc_arrays(tmp_path, rel)[1], first)  # from the cache
    assert raw.read_bytes() == before
    _cyc_write(tmp_path, "identification", op, u, 2e-4 * u + 1e-3)
    assert runs._cyc_arrays(tmp_path, rel)[1][-1] == pytest.approx(1.2e-3)
    assert not list((store.dataset_dir(tmp_path, CYC) / "cache").glob("*.part"))


def test_cycloidal_adapter_reads_names_columns_and_original_files(tmp_path: Path) -> None:
    from motionproof.external_validation.adapters.stuttgart_cycloid import operating_point

    assert operating_point("validation/tau_load=-812.5_theta_dot=0.1636_T=26.5.csv") == (
        -812.5, 0.1636, 26.5)
    with pytest.raises(SchemaError, match="operating point"):
        operating_point("identification/readme.csv")
    a = ADAPTERS[CYC]
    rel = _cyc_write(tmp_path, "validation", (125.0, -0.05, 31.0), np.array([0.0, 0.1]),
                     np.array([1e-4, 2e-4]))
    tr = a.load(tmp_path, rel)
    assert tr.conditions == {"published_role": "validation", "tau_load_Nm": 125.0,
                             "theta_dot_rad_s": -0.05, "T_degC": 31.0}
    assert tr.signals["theta_TE"].unit == "rad" and tr.signals["theta"].time_s is None
    raw = store.dataset_dir(tmp_path, CYC) / "raw"
    (raw / rel).write_text("theta,q\n0,1\n")
    with pytest.raises(SchemaError, match="columns"):
        a.load(tmp_path, rel)
    names = [("identification", "a"), ("validation", "b"), (None, "read_data.m")]
    (raw / "_darus_metadata.json").write_text(json.dumps({"data": {"latestVersion": {"files": [
        {"directoryLabel": d, "dataFile": {"id": i, "filename": f"{n}.tab", "md5": f"m{i}",
                                           "originalFileName": f"{n}.csv"}}
        for i, (d, n) in enumerate(names)]}}}))
    files = a.remote_files(tmp_path)
    assert [(f.rel, f.algo, f.expected) for f in files] == [
        ("identification/a.csv", "md5", "m0"), ("validation/b.csv", "md5", "m1")]
    assert all(f.url.endswith("?format=original") for f in files)


def test_criteria_and_headline_reach_the_report_and_the_results_table(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from motionproof.external_validation.benchmark import write_results

    _cyc_fixture(tmp_path, monkeypatch, validation_scale=3.0)
    rec = record.save(tmp_path, runs.run("cycloidal-te", tmp_path))
    report = (tmp_path / "runs" / rec["id"] / "report.md").read_text(encoding="utf-8")
    table = write_results([rec], tmp_path / "out.md").read_text(encoding="utf-8")
    for text in (report, table):
        assert rec["result"]["headline"] in text
        assert "| 1. mean of RMSE(M)/RMSE(B0) over the validation files |" in text
        assert "| ≤ 0.5 | **no** |" in text
    assert all(f["file"] in report for f in rec["result"]["per_file_validation"])
    assert rec["plots"] == ["plot.png"] and len(rec["files"]) == len(CYC_IDENT) + len(CYC_VALID)


def test_import_stops_when_cancelled_and_continues_later(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from motionproof.external_validation.adapters.base import RemoteFile

    src = tmp_path / "source"
    src.mkdir()
    for n in "abc":
        (src / n).write_text(n)
    a = ADAPTERS[CYC]
    monkeypatch.setattr(type(a), "remote_files", lambda self, root: [
        RemoteFile(f"validation/{n}", (src / n).as_uri(), None, None, "validation")
        for n in "abc"])
    root, seen = tmp_path / "data", []
    r = a.import_(root, None, lambda i, n, f: seen.append(f), lambda: len(seen) >= 1)
    assert len(r["files"]) == 1 and r["total"] == 3
    assert a.available(root) == ["validation/a"]
    assert len(a.import_(root)["files"]) == 3
    assert a.available(root) == [f"validation/{n}" for n in "abc"]


def test_an_import_started_from_the_web_app_can_be_cancelled(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    import time

    from fastapi.testclient import TestClient

    from motionproof.api.app import create_app
    from motionproof.external_validation.adapters.base import RemoteFile
    from tests.conftest import signed_in

    monkeypatch.setenv("MOTIONPROOF_EXTERNAL_DATA", str(tmp_path / "data"))
    src = tmp_path / "f"
    src.write_text("x")
    monkeypatch.setattr(type(ADAPTERS[CYC]), "remote_files", lambda self, root: [
        RemoteFile(f"validation/{i}", src.as_uri(), None, None, "validation") for i in range(9)])
    second, go = threading.Event(), threading.Event()
    fetch = store.fetch

    def gated(root: Path, key: str, rel: str, *a: object) -> dict[str, object]:
        if rel == "validation/1":       # hold the second file until the job has been cancelled
            second.set()
            assert go.wait(30)
        return fetch(root, key, rel, *a)  # type: ignore[arg-type]

    monkeypatch.setattr(store, "fetch", gated)
    client = signed_in(TestClient(create_app(tmp_path / "ws")))
    job = client.post(f"/api/v1/external/datasets/{CYC}/import").json()
    assert second.wait(30)
    client.post(f"/api/v1/jobs/{job['id']}/cancel")
    go.set()
    for _ in range(300):
        j = client.get(f"/api/v1/jobs/{job['id']}").json()
        if j["status"] not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert j["status"] == "cancelled" and j["progress"]["total"] == 9
    assert ADAPTERS[CYC].available(tmp_path / "data") == ["validation/0", "validation/1"]
