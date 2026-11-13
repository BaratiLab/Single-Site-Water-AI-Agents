import json
import zipfile
from pathlib import Path

import pytest

from waterpot.cli import mechanics
from waterpot.release import verify

ROOT = Path(__file__).parents[1]


def test_all_available_release_hashes_and_tag():
    result = verify(ROOT)
    assert result["status"] == "verified"
    assert result["tag_status"] == "verified"
    assert result["available_archive_count"] == 0
    assert result["coordinate_count_attributed"] == 6_681_600
    assert result["coordinate_evidence_regenerated"] is False


def test_archived_mechanics_exact_and_tolerance_regression():
    result = mechanics(ROOT)
    assert result["status"] == "passed"
    assert result["comparisons"]["exact"]["status"] == "verified"
    assert all(result["comparisons"]["tolerance_based"]["checks"].values())
    assert result["comparisons"]["statistical"]["status"] == "not-run"


def test_archived_property_fixtures_are_frozen():
    with zipfile.ZipFile(ROOT / "Campaign-source-and-audit.zip") as archive:
        ambient = json.loads(archive.read("outputs/cg_water/round6_validation/ambient/REPORT.json"))
        eos = json.loads(archive.read("outputs/cg_water/round6_validation/eos/REPORT.json"))
    assert ambient["density"]["mean"] == pytest.approx(0.9954243771119262, rel=1e-14)
    assert ambient["fluctuation"]["CG_Cp_J_mol_K"] == pytest.approx(36.01941346622452, rel=1e-14)
    assert ambient["ideal_vapor_cohesion_proxy_kJ_mol"]["mean"] == pytest.approx(43.967905201449625, rel=1e-14)
    assert ambient["structure"]["RDF_RMSE_2p4_5.8"] == pytest.approx(0.23144435131902602, rel=1e-14)
    assert eos["EOS"]["intercept_bar"] == pytest.approx(66.44728629035369, rel=1e-14)
    assert eos["EOS"]["kappa_bar_inverse"] == pytest.approx(4.4351761120792514e-5, rel=1e-14)
    assert eos["EOS"]["alpha_K_inverse"] == pytest.approx(1.3660312956934948e-4, rel=1e-14)
    assert eos["states"][1]["pressure"]["mean"] == pytest.approx(182.64523271492257, rel=1e-14)
