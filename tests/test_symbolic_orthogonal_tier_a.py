from pathlib import Path

from waterpot.bounded_symbolic import _read_parent, load_bounded_protocol
from waterpot.symbolic_orthogonal_tier_a import load_protocol, orthogonal_candidate


ROOT = Path(__file__).resolve().parents[1]


def test_protocol_has_mandatory_tier_a_pause_and_new_md_cap():
    protocol = load_protocol(ROOT / "protocols/c35-symbolic-orthogonal-tier-a-v1.json", root=ROOT)
    assert protocol["tier_a"]["new_md_aggregate_budget_ps"] == 310.0
    assert protocol["handoff"]["terminal_status"] == "tier-a-complete-paused"
    assert protocol["handoff"]["tier_b_authorized"] is False


def test_candidate_extrema_only():
    parent_candidate, _, _, _ = _read_parent(ROOT, load_bounded_protocol())
    shape = [-0.02, 0.08, 0.15, -0.41]
    assert orthogonal_candidate(parent_candidate, shape, -40.0)["coefficients"]["pressure_orthogonal_angular_coupling"] == -40.0
    assert orthogonal_candidate(parent_candidate, shape, 40.0)["coefficients"]["pressure_orthogonal_angular_coupling"] == 40.0
