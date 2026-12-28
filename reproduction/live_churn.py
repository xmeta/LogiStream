"""Hold topology size fixed while varying provenance and bucket turnover."""
import json

from reproduction.live_reverse import compare
from reproduction.reverse_churn import groups


def measure(n, rotate, duplicates):
    data = groups(n, rotate=rotate, duplicates=duplicates)
    result = compare(("rotate" if rotate else "same", *data), False)
    return dict(replacements=n, duplicates=duplicates, **result)


if __name__ == "__main__":
    for n in (513, 2048):
        for duplicates in (0, 16000):
            for rotate in (False, True):
                print(json.dumps(measure(n, rotate, duplicates)))
