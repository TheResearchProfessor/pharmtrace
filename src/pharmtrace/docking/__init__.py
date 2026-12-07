"""Docking validation.

Nothing in this subpackage establishes that a ligand binds a target. A docking
score is not an affinity, and a pose is a hypothesis. The only claim a redocking
control supports is that a given receptor preparation and search box can
reproduce an experimentally determined pose for that one target.

Heavy dependencies (RDKit, Meeko, spyrmsd, Open Babel) are imported lazily, so
importing :mod:`pharmtrace` on a machine without them still works.
"""

from pharmtrace.docking.redock import RedockResult, validate

__all__ = ["RedockResult", "validate"]
