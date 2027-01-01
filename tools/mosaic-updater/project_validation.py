"""Static data checks; this module never imports a recipe or evaluates Nix."""
import json
from pathlib import Path, PurePosixPath
import re
from urllib.parse import urlsplit

from project_storage import ModelError

ROOT = Path(__file__).resolve().parent
SCHEMA = json.loads((ROOT / "resources/package-sources.schema.json").read_text())
PKG = SCHEMA["$defs"]["package"]
TYPES = frozenset(PKG["properties"]["type"]["enum"])
IDENT = re.compile(SCHEMA["$defs"]["package"]["properties"]["attribute"]["pattern"])
MULTI = {"fonts","printers"}
PIN_FIELDS = {"expectedVersion","archiveHash","attribute","release","recipe"}
SECTIONS = frozenset(SCHEMA["properties"])
# Only build recipes and compositor patches also approved by the Nix handlers.
RECIPE_PATHS = {"sourceOverride":"pkgs/by-name/ch/chatgpt/package.nix",
                "binaryRecipe":"pkgs/by-name/lm/lmstudio/linux.nix"}
PATCH_PATHS = {"patches/labwc-force-close.patch","patches/labwc-auto-fullscreen.patch"}


def safe_key(key):
    return isinstance(key,str) and len(key) <= 256 and bool(IDENT.fullmatch(key))


def safe_label(value):
    return (isinstance(value,str) and 0 < len(value) <= 128 and value.strip() == value
            and all(c.isprintable() for c in value))


def protected(record):
    return isinstance(record,dict) and (record.get("type","nixpkgs") != "nixpkgs"
                                        or any(field in record for field in PIN_FIELDS))


def choice_protected(record):
    return isinstance(record,dict) and (protected(record) or "role" in record or "group" not in record)


def legacy(doc):
    # Nix treats a reserved section name as structural only when the value
    # isn't a string (formatVersion always selects the structured format).
    # In a valid flat manifest *every* key is an attribute and every value
    # is an old Stable/Unstable choice, even if a key happens to be "editor"
    # or "packages". Do not reinterpret malformed structured fields.
    return ("formatVersion" not in doc and
            all(safe_key(k) and isinstance(v,str) and v in ("stable","unstable")
                for k,v in doc.items()))


def incomplete_structured(doc):
    return not legacy(doc) and "packages" not in doc


def issue(path, msg):
    return (".".join(path) or "/") + ": " + msg


def check_schema(node, value, path, errors, warnings):
    """Check only the fixed keywords used in our own bundled schema, never an external $ref."""
    if "$ref" in node:
        return check_schema(SCHEMA["$defs"][node["$ref"].split("/")[-1]],value,path,errors,warnings)
    if "const" in node and (type(value) is not type(node["const"]) or value != node["const"]):
        errors.append(issue(path,"неподдерживаемая версия/значение"))
    if "enum" in node and value not in node["enum"]:
        if len(path)==3 and path[0]=="packages" and path[-1]=="type" and isinstance(value,str):
            warnings.append(issue(path, "неизвестный тип сборки; запись только для чтения"))
        else:
            errors.append(issue(path,"недопустимое значение"))
    typ = node.get("type")
    expect = {"object":dict,"array":list,"string":str,"integer":int}
    if typ and type(value) is not expect[typ]:
        errors.append(issue(path, "неверный тип; нужен "+typ))
        return
    if isinstance(value,str):
        if (len(value) < node.get("minLength",0) or len(value) > node.get("maxLength",65536)
                or ("pattern" in node and not re.fullmatch(node["pattern"],value))):
            errors.append(issue(path,"неверный формат"))
    if isinstance(value,dict):
        for k in node.get("required",()):
            if k not in value: errors.append(issue((*path,k),"обязательное поле"))
        for k, item in value.items():
            rule = node.get("properties",{}).get(k,node.get("additionalProperties",{}))
            if rule:
                check_schema(rule,item,(*path,k),errors,warnings)
        for cond in node.get("allOf",()):
            if value.get("type") == cond["if"]["properties"]["type"]["const"]:
                check_schema(cond["then"], value, path,errors,warnings)
    if isinstance(value,list) and "items" in node:
        for i,item in enumerate(value):
            check_schema(node["items"], item, (*path,str(i)),errors,warnings)


def valid_relative(path):
    if (not isinstance(path,str) or not path or "\\" in path or "\0" in path or
            not all(c.isprintable() for c in path) or path.startswith("/")):
        return False
    return all(x not in {"",".",".."} for x in path.split("/"))


def within(root, path):
    if not valid_relative(path):
        return False
    current = root
    for part in PurePosixPath(path).parts:
        current = current / part
        if current.is_symlink(): return False
    return True


def valid_url(url):
    try:
        p = urlsplit(url)
        return p.scheme == "https" and bool(p.hostname) and p.username is None and p.password is None and not any(
            c.isspace() or not c.isprintable() for c in url)
    except (ValueError,TypeError):
        return False


def diagnostics(doc, channels, root, previous=None):
    errors, warnings = [], []
    check_schema(SCHEMA,doc,(),errors,warnings)
    def obj(sec):
        value=doc.get(sec,{})
        return value if isinstance(value,dict) else {}
    def arr(sec):
        value=doc.get(sec,[])
        return value if isinstance(value,list) else []

    packages, choices = obj("packages"),obj("choices")
    providers={}
    for k,item in packages.items():
        path=("packages",k)
        if not safe_key(k):
            errors.append(issue(path,"неверный ключ атрибута"))
        if not isinstance(item,dict): continue
        kind=item.get("type","nixpkgs")
        if not isinstance(kind,str) or kind not in TYPES:
            continue
        for field in ("source","builderSource"):
            if field in item and item[field] not in channels:
                errors.append(issue((*path,field),"вход flake отсутствует или не является nixpkgs"))
        if "group" in item and not safe_label(item["group"]):
            errors.append(issue((*path,"group"),"недопустимое название"))
        role=item.get("role")
        if isinstance(role,str):
            providers.setdefault(role,[]).append(k)
        if kind in RECIPE_PATHS and "recipe" in item and item["recipe"] != RECIPE_PATHS[kind]:
            errors.append(issue((*path,"recipe"),"непроверенный рецепт"))
        if "patches" in item and isinstance(item["patches"],dict):
            for patches in item["patches"].values():
                if isinstance(patches,list) and any(not valid_relative(p) or p not in PATCH_PATHS for p in patches):
                    errors.append(issue((*path,"patches"),"непроверенный путь патча"))
        if "arguments" in item and item["arguments"] != {"codex":None}:
            errors.append(issue((*path,"arguments"),"параметры рецепта не разрешены"))
        if "replace" in item:
            sub=item["replace"]
            if (not isinstance(sub,dict) or set(sub) != {"from","to"} or sub["from"]!="{toolName}"
                or not isinstance(sub["to"],str) or not re.fullmatch(r"[A-Za-z0-9._+-]{1,100}",sub["to"])):
                errors.append(issue((*path,"replace"),"недопустимая операция переименования"))
        if "toolNameTemplate" in item and item["toolNameTemplate"] != "{version}-x86_64":
            errors.append(issue((*path,"toolNameTemplate"),"неизвестный шаблон имени"))
        for key in ("urlTemplate","changelogTemplate"):
            if key not in item: continue
            url=item[key]
            if not isinstance(url,str) or not valid_url(url) or re.search(r"[{}]",url.replace(
                    "{version}","v").replace("{toolName}","tool")):
                errors.append(issue((*path,key),"недопустимый шаблон HTTPS"))
        release=item.get("release")
        if isinstance(release,dict):
            for obj_ in (release,release.get("src",{})):
                if isinstance(obj_,dict) and "url" in obj_ and not valid_url(obj_["url"]):
                    errors.append(issue((*path,"release","url"),"требуется HTTPS без учётных данных"))

    for role,keys in providers.items():
        if role not in MULTI and len(keys)>1:
            errors.append(f"role.{role}: одиночная роль у нескольких поставщиков: "+", ".join(keys))
    old=(previous or {}).get("packages",{})
    prior_role=isinstance(old,dict) and any(isinstance(v,dict) and v.get("role")=="compositor" for v in old.values())
    if prior_role or (isinstance(doc.get("shell"),dict) and "packages" in doc):
        if "compositor" not in providers:
            errors.append("role.compositor: требуется замена композитора в том же плане")
    for k,value in choices.items():
        if not safe_key(k): errors.append(issue(("choices",k),"неверный ключ"))
        if choice_protected(packages.get(k)):
            errors.append(issue(("choices",k),"выбор канала перекрывает защищённую сборку"))

    shell=obj("shell")
    ref=shell.get("ref")
    if isinstance(ref,str) and (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./+-]*",ref) or
            ".." in ref or "//" in ref or ref.endswith(("/",".",".lock"))):
        errors.append("shell.ref: неверное имя ветки")
    for section,records in (("appImages",arr("appImages")),("editor",[obj("editor")])):
        for rec in records:
            if not isinstance(rec,dict) or "urlTemplate" not in rec: continue
            url=rec["urlTemplate"]
            if (not isinstance(url,str) or not valid_url(url) or
                    re.search(r"[{}]",url.replace("{version}","v").replace("{name}","n"))):
                errors.append(issue((section,"urlTemplate"),"разрешены HTTPS и шаблоны {version}/{name}"))
    apps=set()
    for i,rec in enumerate(arr("appImages")):
        if not isinstance(rec,dict): continue
        name=rec.get("name")
        if not isinstance(name,str): continue
        if name in apps: errors.append(issue(("appImages",str(i),"name"),"повторяется "+name))
        apps.add(name)
    for k,rec in obj("local").items():
        if not isinstance(rec,dict): continue
        recipe=rec.get("recipe",rec.get("path"))
        if recipe is not None and (not within(root,recipe) or recipe not in {
                "modules/applications/basalt.nix","modules/applications/bb.nix"}):
            errors.append(issue(("local",k,"recipe"),"небезопасный путь рецепта"))
    available=set(packages)|set(choices)|set(obj("local"))|apps
    ed=obj("editor").get("name")
    if isinstance(ed,str): available.add(ed)
    for section in ("modules","desktopModules"):
        for i,rec in enumerate(arr(section)):
            if not isinstance(rec,dict): continue
            p=rec.get("path")
            if not within(root,p) or not p.startswith("modules/") or not p.endswith(".nix"):
                errors.append(issue((section,str(i),"path"),"недопустимый путь модуля"))
            req=rec.get("requires",[])
            if isinstance(req,list):
                for key in req:
                    if isinstance(key,str) and key not in available:
                        warnings.append(f"{section}: {p}: отключится без {key}")
    for k,rec in packages.items():
        if isinstance(rec,dict) and isinstance(rec.get("requires"),list):
            for req in rec["requires"]:
                if isinstance(req,str) and req not in available:
                    warnings.append(f"packages.{k}.requires: отсутствует {req}")
    libs=arr("libraries")
    for k in dict.fromkeys(v for v in libs if isinstance(v,str)):
        if libs.count(k)>1: warnings.append(f"libraries: повторяется {k}")
    return tuple(dict.fromkeys(errors)),tuple(dict.fromkeys(warnings))
