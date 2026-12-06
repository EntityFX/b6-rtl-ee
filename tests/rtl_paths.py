"""Resolve canonical RTL sources during the compatibility-facade transition.

``str(RTL)`` remains the legacy include directory.  ``RTL / name.sv`` returns
the single canonical layer implementation if it exists; an ambiguous basename
is an error rather than a silently selected source.
"""
from pathlib import Path


class RtlRoot(type(Path())):
    _LAYERS = ("common", "cpu", "soc", "services", "storage", "video", "input", "platform")

    def __truediv__(self, other):
        direct = Path(str(self)) / other
        if isinstance(other, str) and other.endswith(".sv") and "/" not in other and "\\" not in other:
            matches = [Path(str(self)) / layer / other for layer in self._LAYERS]
            if other == "besm6_machine.sv":
                matches.append(Path(str(self)).parent / "tb" / "system" / other)
            matches = [path for path in matches if path.is_file()]
            if len(matches) > 1:
                raise ValueError(f"ambiguous RTL source {other}: {matches}")
            if matches:
                return matches[0]
        return direct
