"""The clipping reader of nfit-forecast (1 January 2027) for the tests that extract functions of it with ast."""
import ast
import hashlib
from datetime import datetime, timedelta


def clipping_parts(tree, ns):
    """The nodes of the reader and its state, to put before a test's own; what they use is added to ns."""
    ns.setdefault('hashlib', hashlib)
    ns.setdefault('datetime', datetime)
    ns.setdefault('timedelta', timedelta)
    wanted = {'_zone2_number', '_iso_day', 'zone2_record_origin_end', 'zone2_record_combination', 'zone1_observations_usable'}
    return [n for n in tree.body
            if (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id.lstrip('_').startswith('CLIPPING_') for t in n.targets))
            or (isinstance(n, ast.FunctionDef) and ('clipping' in n.name or n.name in wanted))]
