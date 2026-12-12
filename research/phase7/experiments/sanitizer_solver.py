"""Reproduce NeuralTextSanitizer's CP-SAT component on fictional span constraints."""
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
import json
from time import perf_counter

import numpy as np

from evaluation.phase7 import write_report
from evaluation.semantic_cohorts import digest
from identity_study import fixture_rows, hitting
from prepare import ROOT
from veil_engine.local_only import offline


def main():
    offline()
    import ortools

    path = ROOT / "upstream/sanitizer/OptimizationAlgorithm/linearProgramming.py"
    metadata = json.loads((ROOT / "manifests/upstream.json").read_text())["sanitizer"]
    expected = metadata["solver_sha256"]
    if digest(path) != expected:
        raise ValueError("The inspected solver source differs from the pinned version")
    spec = spec_from_file_location("sanitizer_reference_solver", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    findings = Counter()
    started = perf_counter()
    for _, _, mentions in fixture_rows():
        costs = {i: m.end - m.start for i, m in enumerate(mentions)}
        no_keep = {i for i, m in enumerate(mentions) if m.category in {"PERSON", "EMAIL_ADDRESS"}}
        groups = [{a, b} for a in costs for b in range(a + 1, len(mentions))
                  if a not in no_keep and b not in no_keep and mentions[a].subject == mentions[b].subject
                  and mentions[a].category != mentions[b].category]
        forbidden = [[(i, 1)] for i in sorted(no_keep)] + [[(i, 1) for i in sorted(g)] for g in groups]
        score = np.array([[costs[i], 0] for i in costs], dtype=int)
        solver = module.linearOpt(len(mentions), 2, forbidden, score)
        result = solver.solve()
        selected = {i for i, option in enumerate(result) if option == 0}
        reference_total = sum(costs[i] for i in selected)
        exact = hitting(costs, groups, no_keep, "exact")
        exact_total = sum(costs[i] for i in exact)
        findings.update(documents=1, identical_cost=int(reference_total == exact_total),
                        constraints_met=int(no_keep <= selected and all(selected & g for g in groups)),
                        selected_characters=reference_total, local_exact_selected_characters=exact_total)
    write_report(ROOT / "results/sanitizer-cpsat.json", {"status": "evaluated", "commit": metadata["commit"],
                 "source_sha256": expected, "ortools": ortools.__version__, "seconds": perf_counter() - started,
                 "control": "Fictional protected-attribute pairs; character cost; no risk probability",
                 "results": findings})


if __name__ == "__main__":
    main()
