"""Bridge native queue planning to original, lossless JSON objects. No file or process permissions."""
import native_runtime
from project_storage import ModelError

_ERRORS = {
    "not-release-type": "Для этого типа нет отдельного релиза",
    "read-only-section": "Раздел только для чтения",
    "unknown-field": "Неизвестная запись или поле источника",
    "shell-pin": "Для закрепления оболочки укажите полную ревизию и narHash вместе",
    "expected-version": "Существующее закрепление отличается от релиза. Сначала согласуйте expectedVersion.",
    "source-shape": "src: нужны URL и хеш",
}
# Only the *presence* of these four existing fields affects required companions.
_RECORD_KEYS = ("url", "buildNumber", "src", "sha256")


def package_release_suffix(record):
    """The relative address ProjectModel may edit for this concrete recipe."""
    kind=record.get("type","nixpkgs") if isinstance(record,dict) else None
    if kind in ("fetchzip","tarball"):
        return ()
    if kind in ("appimage","archive","github","sourceOverride","binaryRecipe"):
        return ("release",)
    return None


def plan_release(section, kind, record, values, parent, equal, absent):
    if any(not isinstance(key,str) for key in values):
        raise ModelError(_ERRORS["unknown-field"])
    present=isinstance(record,dict)
    target=record if present else {}
    expected=(parent["expectedVersion"]==target.get("version")
              if isinstance(parent,dict) and "expectedVersion" in parent else None)
    src=values.get("src")
    # Send no existing values, candidate values, hashes, URLs or foreign metadata.
    # Preserve arbitrary-precision numbers and unknown extensions in the owner.
    try:
        result=native_runtime.evaluate("release_plan",section=section,kind=kind,
            record_present=present,record_fields=[k for k in _RECORD_KEYS if k in target],
            submitted=list(values),changed=[k for k,v in values.items() if not equal(v,target.get(k,absent))],
            expected_matches=expected,valid_src=isinstance(src,dict) and set(src)=={"url","hash"})
    except (RuntimeError, ValueError) as exc:
        raise ModelError("Не удалось проверить план изменения релиза.") from exc
    if isinstance(result,dict):
        error=result.get("error")
        if error=="missing-fields":
            fields=result.get("fields")
            if isinstance(fields,list) and fields and all(k in (
                    "version","hash","expectedVersion","archiveHash","src","url","buildNumber","sha256") for k in fields):
                raise ModelError("Связанные поля релиза нужны вместе: "+", ".join(fields))
        elif isinstance(error,str) and error in _ERRORS:
            raise ModelError(_ERRORS[error])
        elif set(result)=={"sync_expected"} and type(result["sync_expected"]) is bool:
            if not result["sync_expected"] or (isinstance(parent,dict) and expected is True and "version" in values):
                return result["sync_expected"]
    raise ModelError("Неполный ответ при проверке изменения релиза.")
