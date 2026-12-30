"""Conservative uninstall plans. Never run shell strings from the registry."""
import re
from .registry import local_target

GUID=r'\{[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\}'
def plan(catalog, ident):
    row=catalog.row(ident)
    value=row["uninstall"].strip()
    m=re.fullmatch(r'(?i)msiexec(?:\.exe)?\s+/[ix]\s*('+GUID+r')',value)
    if m:
        return ["msiexec", "/x", m[1]]
    m=re.fullmatch(r'(?i)(?:"([^"]+\.exe)"|([a-z]:\\[^"]+?\.exe))(\s+(?:/uninstall|--uninstall))?', value)
    if not m:
        raise ValueError("Unrecognized uninstall command; it has not been run")
    path=local_target(catalog.prefix(ident),m[1] or m[2])
    if not path or not path.is_file() or path.parent!=catalog.target(ident).parent:
        raise ValueError("Uninstaller is not a verified sibling of the application")
    if not path.name.casefold().startswith(("unins","uninst")) and not m[3]:
        raise ValueError("No explicitly recognized uninstaller")
    return [path,*([m[3].strip()] if m[3] else [])]

