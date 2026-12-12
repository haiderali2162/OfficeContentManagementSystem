"""PyInstaller runtime hook for restriction-free builds (v0.2.75).

The spec adds this hook only when ``build_portable_exe.bat --no-security``
sets ``LANDOFFICE_BUILD_NO_SECURITY=1``. It runs inside the frozen app before
any application module is imported, so ``core.security_flags.security_enabled``
returns ``False`` and the registration lock is skipped entirely — no key and
no developer details are needed.

Normal builds never include this hook.
"""

import sys

sys._landoffice_no_security = True
