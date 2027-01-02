"""The plugins this build ships. Importing a plugin module registers it.

The list is explicit and closed: add a plugin by importing it here. The import
order is the order of the tool rail.
"""

from . import catalog  # noqa: F401, I001
from . import handles  # noqa: F401
from . import query  # noqa: F401
from . import instances  # noqa: F401
from . import inspector  # noqa: F401
from . import console  # noqa: F401
from . import ontology  # noqa: F401, I001
