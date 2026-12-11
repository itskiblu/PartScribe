# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 PartScribe Team

"""
BlendCAD backward-compatibility alias module.
Redirects all imports to the renamed `partscribe` package.
"""

from partscribe import *
from partscribe import __all__ as _partscribe_all

__all__ = list(_partscribe_all)

