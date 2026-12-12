"""Compare a verified official TAB run with Pilán et al. Table 8. Does not score text."""
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

TARGET = dict(token_recall=919, direct_entity_recall=1000, quasi_entity_recall=916,
              token_precision=836, weighted_token_precision=850)

def compare(run):
    required = dict(dataset="TAB", split="test", expected_documents=127,
                    scored_documents=127, failed_documents=0, unique_documents=127,
                    all_annotators=True, official_protocol_verified=True,
                    exact_split_verified=True, frozen_before_scoring=True,
                    unrounded_metrics=True, single_configuration=True)
    blockers = [k for k,v in required.items()
                if type(run.get(k)) is not type(v) or run[k] != v]
    for key in ("config_sha256", "split_sha256", "scorer_sha256"):
        if not re.fullmatch('[a-f0-9]{64}', str(run.get(key,''))):
            blockers.append(key)
    delta = {}
    metrics = run.get('metrics')
    for key, thousandths in TARGET.items():
        value = metrics.get(key) if isinstance(metrics,dict) else None
        if type(value) not in (int,float,Decimal) or not 0 <= value <= 1:
            blockers.append(key)
            continue
        delta[key] = float(Decimal(str(value))*100 - Decimal(thousandths)/10)
    status = ('inconclusive' if blockers else 'below_one_or_more_targets'
              if min(delta.values()) < 0 else 'meets_printed_targets')
    return dict(status=status, blockers=blockers, gap_percentage_points=delta if not blockers else {},
                note='Input attestations require audit. Point comparison only. No release decision.')
if __name__ == '__main__':
    result=compare(json.loads(Path(sys.argv[1]).read_text(), parse_float=Decimal))
    print(json.dumps(result,indent=2))
    sys.exit(dict(meets_printed_targets=0,below_one_or_more_targets=1,inconclusive=2)[result['status']])
