"""Knowledge-domain write verbs."""

from .index import index_group
from . import index_init  # noqa: F401  (attaches the engine commands to the index group)
from .system import system_group
from .integration import integration_group
from .candidate import candidate_group
from .project import archive_project, register_project, unarchive_project
from .testconfig import testconfig_group

__all__ = [
    "index_group",
    "system_group",
    "integration_group",
    "candidate_group",
    "archive_project",
    "unarchive_project",
    "register_project",
    "testconfig_group",
]
