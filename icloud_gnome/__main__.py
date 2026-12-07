import sys

# Before anything touches the network or spawns WebKit's network process.
from .netsec import sanitize_environment

sanitize_environment()

from .app import main  # noqa: E402

sys.exit(main())
