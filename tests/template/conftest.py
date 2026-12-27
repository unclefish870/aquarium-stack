"""The tests of the template read all its variants: in a copy settled on one of them there is none.

The CI settles a checkout on each variant and runs there what a program has
(scripts/maintain/in_variant.py, docs/development.md).
"""

import prune
from blocks import ROOT

collect_ignore_glob = ["*"] if prune.is_settled(ROOT) else []
