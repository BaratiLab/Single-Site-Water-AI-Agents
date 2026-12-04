from waterpot.adaptive import decide, replica_compatible


def estimate(mean=1.0, se=1.0, ess=100):
    return {"mean": mean, "standard_error": se, "effective_sample_size": ess}


def test_adaptive_extends_every_replica_and_stops_inconclusive_at_ceiling():
    job = {"id": "eos-x", "maximum_production_ps": 2000,
           "adaptive_precision": {"minimum_effective_samples": 100,
                                  "pressure_absolute_se_bar": 15,
                                  "replica_compatibility_z": 3}}
    results = [{"observables": {"pressure": estimate(1, 20, 99)}} for _ in range(3)]
    decision = decide(job, results, 200)
    assert decision.disposition == "extend" and decision.extend_all_replicas
    assert decide(job, results, 2000).disposition == "inconclusive"


def test_replica_compatibility_uses_combined_standard_error():
    assert replica_compatible([estimate(0, 1), estimate(4, 1)], z_limit=3)
    assert not replica_compatible([estimate(0, 1), estimate(5, 1)], z_limit=3)


def test_adaptive_requires_every_relevant_observable_and_all_replica_compatibility():
    job = {"id": "conv-x", "purposes": ["timestep-sensitivity"],
           "maximum_production_ps": 2000,
           "adaptive_precision": {"minimum_effective_samples": 100,
                                  "replica_compatibility_z": 3}}
    good = {name: estimate() for name in ("energy", "pressure", "density")}
    results = [{"observables": dict(good)} for _ in range(3)]
    assert decide(job, results, 200).disposition == "complete"
    del results[1]["observables"]["density"]
    decision = decide(job, results, 200)
    assert decision.disposition == "extend" and decision.extend_all_replicas
