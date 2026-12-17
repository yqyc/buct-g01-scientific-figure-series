#!/usr/bin/env python3
"""Deterministic SVG restyling and delivery checks for scientific figure series.

The tool verifies declared structure, text, final role styles, asset references,
visual-evidence hashes and contracts. It cannot independently judge scientific
meaning or visual quality; those observations must come from actual readback.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote, unquote_to_bytes
import xml.etree.ElementTree as ET

from PIL import Image

TEXT_CONTAINER_TAGS = {"text", "title", "desc"}
VECTOR_TAGS = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text"}
ASSET_TAGS = {"image", "use"}
ALLOWED_STYLE_ATTRS = {
    "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
    "font-family", "font-size", "font-weight", "font-style", "letter-spacing",
    "text-anchor", "dominant-baseline", "color",
}
TYPE_CHECKS = {
    "string": lambda value: isinstance(value, str),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "null": lambda value: value is None,
}
UNSUPPORTED_SCHEMA_KEYS = {
    "oneOf", "anyOf", "allOf", "not", "pattern", "patternProperties", "dependencies",
    "dependentRequired", "dependentSchemas", "contains", "if", "then", "else",
    "$ref", "exclusiveMinimum", "exclusiveMaximum", "minimum", "maximum",
    "multipleOf", "uniqueItems", "const", "format", "propertyNames",
    "minProperties", "maxProperties", "unevaluatedProperties", "prefixItems",
    "unevaluatedItems", "minContains", "maxContains", "contentEncoding",
    "contentMediaType", "contentSchema",
}
COUNT_FIELDS = {
    "chemical_state_nodes": "node_elements",
    "node_count": "node_elements",
    "catalyst_icons": "icon_elements",
    "icon_count": "icon_elements",
    "edges": "edge_elements",
    "edge_count": "edge_elements",
    "arrows": "arrow_elements",
    "arrow_count": "arrow_elements",
}


class GuardError(Exception):
    """A user-facing validation or input error."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def bytes_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise GuardError(f"JSON file not found: {path}") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GuardError(f"Cannot parse UTF-8 JSON {path}: {exc}") from exc


def resolve_path(base: Path, value: str) -> Path:
    path = Path(value)
    return (path if path.is_absolute() else base / path).resolve()


def local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def normalized_text(value: str | None) -> str:
    return " ".join((value or "").split())


def parse_svg(path: Path) -> ET.Element:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise GuardError(f"Cannot parse SVG {path}: {exc}") from exc
    if local_name(root.tag) != "svg":
        raise GuardError(f"Not an SVG root element: {path}")
    return root


def text_containers(root: ET.Element) -> list[ET.Element]:
    return [element for element in root.iter() if local_name(element.tag) in TEXT_CONTAINER_TAGS]


def preserve_whitespace(element: ET.Element) -> bool:
    return element.attrib.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"


def text_sequence(root: ET.Element) -> list[str]:
    """Read complete text containers, including tspan tails and nested content."""
    values = []
    for element in text_containers(root):
        full_text = "".join(element.itertext())
        values.append(full_text if preserve_whitespace(element) else normalized_text(full_text))
    return values


def text_matches(root: ET.Element, expected: list[str]) -> bool:
    containers = text_containers(root)
    if len(containers) != len(expected):
        return False
    for element, expected_value in zip(containers, expected):
        actual = "".join(element.itertext())
        if preserve_whitespace(element):
            if actual != expected_value:
                return False
        elif normalized_text(actual) != normalized_text(expected_value):
            return False
    return True


def attribute_value(element: ET.Element, name: str) -> str | None:
    if name == "href":
        accepted = {"href", "{http://www.w3.org/1999/xlink}href"}
        values = [value for key, value in element.attrib.items() if key in accepted]
    else:
        values = [value for key, value in element.attrib.items() if key == name]
    if not values or any(value != values[0] for value in values[1:]):
        return None
    return values[0]


def attributes(element: ET.Element) -> dict[str, str]:
    """Keep ElementTree expanded names; never collapse distinct namespace attrs."""
    return dict(element.attrib)


def elements_by_id(root: ET.Element) -> dict[str, list[ET.Element]]:
    targets: dict[str, list[ET.Element]] = {}
    for element in root.iter():
        element_id = element.attrib.get("id")
        if element_id:
            targets.setdefault(element_id, []).append(element)
    return targets


def structure_signature(root: ET.Element) -> list[tuple[Any, ...]]:
    """Restyle safety signature: all non-presentation attributes remain locked."""
    signature = []
    for element in root.iter():
        attrs = tuple(sorted(
            (key, value) for key, value in attributes(element).items()
            if key not in ALLOWED_STYLE_ATTRS
        ))
        embedded_content = "".join(element.itertext()) if local_name(element.tag) in {"style", "script"} else None
        signature.append((element.tag, attrs, embedded_content))
    return signature


def vector_counts(root: ET.Element) -> Counter[str]:
    return Counter(local_name(element.tag) for element in root.iter() if local_name(element.tag) in VECTOR_TAGS)


def dotted_value(data: Any, path: str) -> tuple[bool, Any]:
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return False, None
    return True, current


def within_directory(path: Path, directory: Path) -> bool:
    try:
        path.relative_to(directory)
        return True
    except ValueError:
        return False


def numeric_length(value: str | None) -> float | None:
    if value is None:
        return None
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)(?:px)?\s*", value)
    return float(match.group(1)) if match else None


def svg_aspect_ratio(root: ET.Element) -> float | None:
    view_box = root.attrib.get("viewBox")
    if view_box:
        parts = re.split(r"[\s,]+", view_box.strip())
        if len(parts) == 4:
            try:
                width, height = float(parts[2]), float(parts[3])
                if width > 0 and height > 0:
                    return width / height
            except ValueError:
                pass
    width = numeric_length(root.attrib.get("width"))
    height = numeric_length(root.attrib.get("height"))
    if width and height and width > 0 and height > 0:
        return width / height
    return None


def register_namespaces(path: Path) -> None:
    try:
        for _, item in ET.iterparse(path, events=("start-ns",)):
            prefix, uri = item
            if not re.fullmatch(r"ns\d+", prefix or ""):
                ET.register_namespace(prefix or "", uri)
    except (OSError, ET.ParseError, ValueError) as exc:
        raise GuardError(f"Cannot read SVG namespaces {path}: {exc}") from exc


def inline_styles(element: ET.Element) -> dict[str, str]:
    declarations = {}
    for item in (element.attrib.get("style") or "").split(";"):
        if ":" not in item:
            continue
        name, value = item.split(":", 1)
        value = re.sub(r"\s*!important\s*$", "", value, flags=re.IGNORECASE).strip()
        declarations[name.strip().lower()] = value
    return declarations


def hidden_by_inline_style(element: ET.Element) -> bool:
    attrs = attributes(element)
    inline = inline_styles(element)
    display = inline.get("display", attrs.get("display"))
    visibility = inline.get("visibility", attrs.get("visibility"))
    opacity_value = inline.get("opacity", attrs.get("opacity"))
    if (display or "").lower() == "none" or (visibility or "").lower() in {"hidden", "collapse"}:
        return True
    try:
        if isinstance(opacity_value, str) and opacity_value.endswith("%"):
            return float(opacity_value[:-1]) == 0.0
        return opacity_value is not None and float(opacity_value) == 0.0
    except (TypeError, ValueError):
        return False


def role_application_errors(root: ET.Element, style: Any, figure_id: str) -> list[str]:
    if not isinstance(style, dict):
        return ["Style configuration is not an object"]
    roles = style.get("roles")
    rules = style.get("figure_rules")
    if not isinstance(roles, dict) or not roles:
        return ["Style configuration requires non-empty roles"]
    errors = []
    for role_name, role_spec in roles.items():
        if not isinstance(role_spec, dict) or not role_spec:
            errors.append(f"Role {role_name!r} is empty or not an object")
            continue
        disallowed = sorted(set(role_spec) - ALLOWED_STYLE_ATTRS)
        if disallowed:
            errors.append(f"Role {role_name!r} has locked/non-style attributes {disallowed}")
        for attribute, value in role_spec.items():
            if not isinstance(value, (str, int, float)) or isinstance(value, bool):
                errors.append(f"Role {role_name!r}.{attribute} is not a scalar")
    if not isinstance(rules, dict) or not isinstance(rules.get(figure_id), dict):
        return errors + [f"Missing figure_rules.{figure_id}"]
    element_roles = rules[figure_id].get("element_roles")
    if not isinstance(element_roles, dict) or not element_roles:
        return errors + [f"figure_rules.{figure_id}.element_roles must be non-empty"]
    targets = elements_by_id(root)
    for element_id, role_name in element_roles.items():
        if not isinstance(element_id, str) or not element_id:
            errors.append("Every styled target needs a non-empty element id")
            continue
        if role_name not in roles or not isinstance(roles.get(role_name), dict):
            errors.append(f"Element {element_id!r} references unknown role {role_name!r}")
            continue
        matched = targets.get(element_id, [])
        if len(matched) != 1:
            errors.append(f"Styled target {element_id!r} is missing or non-unique")
            continue
        actual = attributes(matched[0])
        inline = inline_styles(matched[0])
        for attribute, value in roles[role_name].items():
            actual_value = inline.get(attribute, actual.get(attribute))
            if actual_value != str(value):
                errors.append(f"{element_id}.{attribute}: expected {value!r}, actual {actual_value!r}")
    return errors


def restyle_svg(source: Path, output: Path, style_path: Path, figure_id: str) -> dict[str, Any]:
    if output.exists():
        raise GuardError(f"Refusing to overwrite existing output: {output}")
    if source.resolve() == output.resolve():
        raise GuardError("Source and output SVG must be different files")
    style = load_json(style_path)
    register_namespaces(source)
    root = parse_svg(source)
    if any(local_name(element.tag) == "style" for element in root.iter()):
        raise GuardError("restyle does not infer external CSS; inline the authorized styles or provide renderer-computed final styles in the audit")
    # Validate schema and target existence before applying any changes.
    probe_errors = role_application_errors(root, style, figure_id)
    expected_prefixes = [": expected " in error for error in probe_errors]
    schema_errors = [error for error, is_value_mismatch in zip(probe_errors, expected_prefixes) if not is_value_mismatch]
    if schema_errors:
        raise GuardError("; ".join(schema_errors))
    roles = style["roles"]
    element_roles = style["figure_rules"][figure_id]["element_roles"]
    targets = elements_by_id(root)
    before_structure = structure_signature(root)
    before_text = text_sequence(root)
    changed = []
    for element_id, role_name in element_roles.items():
        element = targets[element_id][0]
        for attribute, value in roles[role_name].items():
            element.set(attribute, str(value))
        changed.append({"element_id": element_id, "role": role_name})
    if structure_signature(root) != before_structure or text_sequence(root) != before_text:
        raise GuardError("Internal safety check failed: restyling changed locked structure or text")
    output.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
    try:
        readback = parse_svg(output)
        if structure_signature(readback) != before_structure or text_sequence(readback) != before_text:
            raise GuardError("Saved SVG readback changed locked structure or text")
        errors = role_application_errors(readback, style, figure_id)
        if errors:
            raise GuardError("Saved SVG role readback failed: " + "; ".join(errors))
    except Exception:
        output.unlink(missing_ok=True)
        raise
    return {
        "status": "success", "figure_id": figure_id, "source": str(source),
        "output": str(output), "output_sha256": sha256(output),
        "changed_elements": changed, "structure_preserved": True,
        "text_preserved": True, "visual_readback_performed": False,
    }


def case_figure_map(case: dict[str, Any]) -> dict[str, dict[str, Any]]:
    figures = case.get("figures")
    if not isinstance(figures, list):
        return {}
    result = {}
    for item in figures:
        if isinstance(item, dict) and isinstance(item.get("figure_id"), str):
            result[item["figure_id"]] = item
    return result


def referenced_hash(svg_path: Path, href: str) -> tuple[str | None, str | None]:
    """Return (hash, error) for an external file or data URI; never fetch network."""
    try:
        if href.startswith("data:"):
            header, payload = href.split(",", 1)
            data = base64.b64decode(payload, validate=True) if ";base64" in header else unquote_to_bytes(payload)
            return bytes_sha256(data), None
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", href):
            return None, "Network references require explicit runtime retrieval; not fetched by this checker"
        clean = href.split("#", 1)[0]
        if not clean:
            return None, "Internal fragment-only references need a separately declared asset file"
        path = resolve_path(svg_path.parent, unquote(clean))
        if not path.is_file():
            return None, f"Referenced file not found: {path}"
        return sha256(path), None
    except (OSError, ValueError, base64.binascii.Error) as exc:
        return None, str(exc)


def compare_structure(
    source: ET.Element,
    output: ET.Element,
    figure_id: str,
    style: Any,
    asset_claims: set[tuple[str, str]],
) -> list[str]:
    source_elements = list(source.iter())
    output_elements = list(output.iter())
    if len(source_elements) != len(output_elements):
        return [f"Element count differs: source={len(source_elements)}, output={len(output_elements)}"]
    roles = style.get("roles", {}) if isinstance(style, dict) else {}
    rules = style.get("figure_rules", {}) if isinstance(style, dict) else {}
    element_roles = rules.get(figure_id, {}).get("element_roles", {}) if isinstance(rules.get(figure_id, {}), dict) else {}
    errors = []
    for index, (before, after) in enumerate(zip(source_elements, output_elements)):
        if before.tag != after.tag:
            errors.append(f"Element {index}: expanded tag {before.tag!r} -> {after.tag!r}")
            continue
        before_attrs, after_attrs = attributes(before), attributes(after)
        if local_name(before.tag) in {"style", "script"} and "".join(before.itertext()) != "".join(after.itertext()):
            errors.append(f"Element {index}: embedded {local_name(before.tag)} content changed")
        element_id = after.attrib.get("id") or before.attrib.get("id") or ""
        role_name = element_roles.get(element_id)
        allowed = set(roles.get(role_name, {})) if role_name in roles else set()
        keys = set(before_attrs) | set(after_attrs)
        for key in sorted(keys):
            before_value, after_value = before_attrs.get(key), after_attrs.get(key)
            if before_value == after_value or key in allowed:
                continue
            if local_name(key) == "href" and (figure_id, element_id) in asset_claims:
                continue
            errors.append(f"Element {element_id or index}.{key}: {before_value!r} -> {after_value!r}")
    return errors


def editable_errors(root: ET.Element, figure: dict[str, Any]) -> list[str]:
    required = figure.get("editable_elements")
    if not isinstance(required, list) or not required or not all(isinstance(value, str) and value for value in required):
        return ["editable_elements must list the scientific vector/text element ids"]
    targets = elements_by_id(root)
    parent_map = {child: parent for parent in root.iter() for child in parent}
    errors = []
    for element_id in required:
        matched = targets.get(element_id, [])
        if len(matched) != 1:
            errors.append(f"Editable element {element_id!r} missing or non-unique")
            continue
        element = matched[0]
        if local_name(element.tag) not in VECTOR_TAGS:
            errors.append(f"Editable element {element_id!r} is not vector/text")
        current: ET.Element | None = element
        while current is not None:
            if hidden_by_inline_style(current):
                errors.append(f"Editable element {element_id!r} is hidden by a direct or inline-style attribute")
                break
            current = parent_map.get(current)
    return errors


def scan_unsupported_schema(node: Any, path: str, add) -> None:
    """Statically traverse the complete contract, independent of result data."""
    if isinstance(node, dict):
        for key in sorted(UNSUPPORTED_SCHEMA_KEYS & set(node)):
            add(f"contract_unsupported:{path or '<root>'}.{key}", False, "Explicit manual validation required; checker refuses silent omission")
        for key, value in node.items():
            child_path = f"{path}.{key}" if path else key
            scan_unsupported_schema(value, child_path, add)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            scan_unsupported_schema(value, f"{path}[{index}]", add)


def validate_schema_value(data: Any, schema: Any, path: str, add) -> None:
    if not isinstance(schema, dict):
        if schema not in (None, True, False):
            add(f"contract_schema:{path or '<root>'}", False, "Schema node must be an object/boolean")
        return
    if "type" in schema:
        expected_type = schema["type"]
        checker = TYPE_CHECKS.get(expected_type)
        add(f"result_type:{path or '<root>'}", bool(checker and checker(data)), {"expected": expected_type, "actual": type(data).__name__})
    if "enum" in schema:
        allowed = schema["enum"]
        add(f"result_enum:{path or '<root>'}", isinstance(allowed, list) and data in allowed, {"allowed": allowed, "actual": data})
    if isinstance(schema.get("required"), list):
        for name in schema["required"]:
            child_path = f"{path}.{name}" if path else name
            exists = isinstance(data, dict) and isinstance(name, str) and name in data and data[name] is not None
            add(f"result_required:{child_path}", exists, data.get(name) if isinstance(data, dict) and isinstance(name, str) and name in data else "missing")
    properties = schema.get("properties")
    if isinstance(properties, dict) and isinstance(data, dict):
        for name, child_schema in properties.items():
            if name in data:
                child_path = f"{path}.{name}" if path else name
                validate_schema_value(data[name], child_schema, child_path, add)
    if "additionalProperties" in schema and isinstance(data, dict):
        additional = schema["additionalProperties"]
        known = set(properties) if isinstance(properties, dict) else set()
        extra_names = sorted(set(data) - known)
        if additional is False:
            add(f"result_additionalProperties:{path or '<root>'}", not extra_names, {"unexpected": extra_names})
        elif isinstance(additional, dict):
            for name in extra_names:
                child_path = f"{path}.{name}" if path else name
                validate_schema_value(data[name], additional, child_path, add)
        elif additional is not True:
            add(f"contract_schema:{path or '<root>'}.additionalProperties", False, "Must be boolean or a schema object")
    if isinstance(schema.get("items"), dict) and isinstance(data, list):
        for index, item in enumerate(data):
            validate_schema_value(item, schema["items"], f"{path}[{index}]", add)
    for key in ("minItems", "maxItems"):
        if key in schema:
            valid = isinstance(data, list) and isinstance(schema[key], int) and (
                len(data) >= schema[key] if key == "minItems" else len(data) <= schema[key]
            )
            add(f"result_{key}:{path or '<root>'}", valid, {"expected": schema[key], "actual": len(data) if isinstance(data, list) else None})
    if "minLength" in schema or "maxLength" in schema:
        for key in ("minLength", "maxLength"):
            if key in schema:
                valid = isinstance(data, str) and isinstance(schema[key], int) and (
                    len(data) >= schema[key] if key == "minLength" else len(data) <= schema[key]
                )
                add(f"result_{key}:{path or '<root>'}", valid, {"expected": schema[key], "actual": len(data) if isinstance(data, str) else None})


def contract_rules(contract: Any) -> tuple[list[str], dict[str, dict[str, Any]], list[str], list[dict[str, Any]]]:
    required_fields: list[str] = []
    field_specs: dict[str, dict[str, Any]] = {}
    required_files: list[str] = []
    schemas: list[dict[str, Any]] = []
    if not isinstance(contract, dict):
        return required_fields, field_specs, required_files, schemas
    sources = [contract]
    for key in ("result_json", "result", "metadata"):
        if isinstance(contract.get(key), dict):
            sources.append(contract[key])
    for source in sources:
        for key in ("required_fields", "required_result_fields"):
            values = source.get(key)
            if isinstance(values, list):
                required_fields.extend(value for value in values if isinstance(value, str))
        if isinstance(source.get("required"), list) and not isinstance(source.get("properties"), dict):
            required_fields.extend(value for value in source["required"] if isinstance(value, str))
        fields = source.get("fields")
        if isinstance(fields, dict):
            for name, spec in fields.items():
                if isinstance(spec, dict):
                    field_specs[name] = spec
                    if spec.get("required") is True:
                        required_fields.append(name)
        files = source.get("required_files")
        if isinstance(files, list):
            for item in files:
                if isinstance(item, str):
                    required_files.append(item)
                elif isinstance(item, dict) and isinstance(item.get("path"), str):
                    required_files.append(item["path"])
        schema_keys = {"properties", "items", "type", "enum", "minItems", "maxItems", "minLength", "maxLength", "additionalProperties"} | UNSUPPORTED_SCHEMA_KEYS
        if any(key in source for key in schema_keys):
            schemas.append(source)
    return list(dict.fromkeys(required_fields)), field_specs, list(dict.fromkeys(required_files)), schemas


def audit_series(case_path: Path, manifest_path: Path, output_dir: Path, report_path: Path) -> dict[str, Any]:
    if report_path.exists():
        raise GuardError(f"Refusing to overwrite existing audit report: {report_path}")
    case = load_json(case_path)
    manifest = load_json(manifest_path)
    if not isinstance(case, dict) or not isinstance(manifest, dict):
        raise GuardError("Case and manifest must be JSON objects")
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id:
        raise GuardError("case.json requires a non-empty case_id")
    base = manifest_path.parent.resolve()
    output_root = output_dir.resolve()
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: Any) -> None:
        checks.append({"check": name, "pass": bool(passed), "detail": detail})

    add("manifest_case_id", manifest.get("case_id") == case_id, {"expected": case_id, "actual": manifest.get("case_id")})
    figure_specs = manifest.get("figures")
    if not isinstance(figure_specs, list) or not figure_specs:
        raise GuardError("Manifest requires a non-empty figures list")
    figure_ids = [item.get("figure_id") for item in figure_specs if isinstance(item, dict)]
    add("unique_figure_ids", len(figure_ids) == len(figure_specs) and len(set(figure_ids)) == len(figure_ids) and all(isinstance(value, str) and value for value in figure_ids), figure_ids)
    requirements = case_figure_map(case)
    if isinstance(case.get("figures"), list):
        add("case_figure_set_exact", set(requirements) == set(figure_ids) and len(requirements) == len(case["figures"]), {"case": list(requirements), "manifest": figure_ids})

    json_documents: dict[str, Any] = {}
    resolved_documents: dict[str, Path] = {}
    for key in ("style_config", "asset_map", "result", "visual_review"):
        value = manifest.get(key)
        if not isinstance(value, str) or not value:
            add(f"manifest_{key}", False, "A path string is required")
            continue
        path = resolve_path(base, value)
        resolved_documents[key] = path
        add(f"{key}_inside_output", within_directory(path, output_root), str(path))
        try:
            json_documents[key] = load_json(path)
            add(f"{key}_json", isinstance(json_documents[key], dict), str(path))
        except GuardError as exc:
            add(f"{key}_json", False, str(exc))

    if case.get("output_contract") is not None:
        scan_unsupported_schema(case["output_contract"], "", add)

    style = json_documents.get("style_config")
    if isinstance(style, dict):
        add("style_case_id", style.get("case_id") == case_id, style.get("case_id"))
        required_style_paths = manifest.get("style_required_paths", ["config_version", "roles", "figure_rules"])
        if isinstance(required_style_paths, list):
            for dotted in required_style_paths:
                exists, value = dotted_value(style, dotted)
                add(f"style_field:{dotted}", exists and value is not None, value if exists else "missing")
        rules = style.get("figure_rules")
        if isinstance(rules, dict):
            for figure_id in figure_ids:
                add(f"style_figure_rule:{figure_id}", isinstance(rules.get(figure_id), dict), "present" if figure_id in rules else "missing")
        else:
            add("style_figure_rules", False, "figure_rules must be an object")

    figure_ids_set = set(figure_ids)
    asset_registry: dict[str, dict[str, Any]] = {}
    asset_claims: set[tuple[str, str]] = set()
    claim_details: dict[tuple[str, str], list[dict[str, Any]]] = {}
    asset_map = json_documents.get("asset_map")
    if isinstance(asset_map, dict):
        add("asset_map_case_id", asset_map.get("case_id") == case_id, asset_map.get("case_id"))
        assets = asset_map.get("assets")
        add("asset_map_list", isinstance(assets, list), "assets must be a list")
        if isinstance(assets, list):
            if manifest.get("require_assets", True):
                add("asset_map_nonempty", len(assets) > 0, len(assets))
            asset_ids = [item.get("asset_id") for item in assets if isinstance(item, dict)]
            add("unique_asset_ids", len(asset_ids) == len(assets) and len(set(asset_ids)) == len(asset_ids), asset_ids)
            for index, asset in enumerate(assets):
                if not isinstance(asset, dict):
                    add(f"asset:{index}", False, "Asset entry must be an object")
                    continue
                asset_id = asset.get("asset_id", f"index-{index}")
                actual_hash = None
                source_value = asset.get("source")
                if not isinstance(source_value, str):
                    add(f"asset_source:{asset_id}", False, "source path is required")
                else:
                    source_path = resolve_path(base, source_value)
                    exists = source_path.is_file()
                    actual_hash = sha256(source_path) if exists else None
                    add(f"asset_source:{asset_id}", exists and actual_hash == asset.get("sha256"), {"path": str(source_path), "expected": asset.get("sha256"), "actual": actual_hash})
                asset_registry[asset_id] = {"sha256": actual_hash, "declared_sha256": asset.get("sha256")}
                uses = asset.get("uses")
                add(f"asset_uses:{asset_id}", isinstance(uses, list) and len(uses) > 0, uses)
                if isinstance(uses, list):
                    for use_index, use in enumerate(uses):
                        valid = (
                            isinstance(use, dict) and use.get("figure_id") in figure_ids_set
                            and isinstance(use.get("element_id"), str) and bool(use.get("element_id"))
                            and any(isinstance(use.get(key), str) and use.get(key) for key in ("object_id", "stage", "role"))
                        )
                        add(f"asset_use:{asset_id}:{use_index}", valid, use)
                        if valid:
                            key = (use["figure_id"], use["element_id"])
                            if key in asset_claims:
                                add(f"asset_use_duplicate:{asset_id}:{use_index}", False, key)
                            asset_claims.add(key)
                            claim_details.setdefault(key, []).append({"asset_id": asset_id, "sha256": asset.get("sha256"), **use})

    figure_reports = []
    actual_asset_uses: set[tuple[str, str]] = set()
    final_hashes: dict[str, dict[str, str]] = {}
    final_text: dict[str, list[str]] = {}
    visual_pre = json_documents.get("visual_review")
    visual_pre_figures = visual_pre.get("figures", []) if isinstance(visual_pre, dict) else []
    visual_pre_by_id = {item.get("figure_id"): item for item in visual_pre_figures if isinstance(item, dict)} if isinstance(visual_pre_figures, list) else {}
    for index, figure in enumerate(figure_specs):
        if not isinstance(figure, dict):
            add(f"figure:{index}", False, "Figure entry must be an object")
            continue
        figure_id = figure.get("figure_id", f"index-{index}")
        requirement = requirements.get(figure_id)
        if requirements and requirement is None:
            add(f"case_requirement:{figure_id}", False, "No matching case figure_id")
        figure_report: dict[str, Any] = {"figure_id": figure_id}
        svg_value, png_value = figure.get("svg"), figure.get("png")
        if not isinstance(svg_value, str) or not isinstance(png_value, str):
            add(f"figure_paths:{figure_id}", False, "svg and png paths are required")
            continue
        svg_path = resolve_path(base, svg_value)
        png_path = resolve_path(base, png_value)
        add(f"figure_svg_inside_output:{figure_id}", within_directory(svg_path, output_root), str(svg_path))
        add(f"figure_png_inside_output:{figure_id}", within_directory(png_path, output_root), str(png_path))
        output_svg: ET.Element | None = None
        try:
            output_svg = parse_svg(svg_path)
            counts = vector_counts(output_svg)
            figure_report["vector_elements"] = dict(counts)
            add(f"figure_svg_parse:{figure_id}", True, str(svg_path))
            if figure.get("editable_vector", True):
                errors = editable_errors(output_svg, figure)
                add(f"figure_editable_vector:{figure_id}", not errors and sum(counts.values()) > 0, errors or dict(counts))
                if not isinstance(figure.get("source_svg"), str):
                    expected_counts = figure.get("expected_vector_counts")
                    valid_counts = isinstance(expected_counts, dict) and bool(expected_counts) and all(
                        key in VECTOR_TAGS and type(value) is int and value > 0
                        for key, value in expected_counts.items()
                    )
                    add(f"expected_vector_counts_schema:{figure_id}", valid_counts, expected_counts)
                    if valid_counts:
                        add(f"expected_vector_counts:{figure_id}", dict(counts) == expected_counts, {"expected": expected_counts, "actual": dict(counts)})
            if isinstance(style, dict):
                errors = role_application_errors(output_svg, style, figure_id)
                add(f"final_role_readback:{figure_id}", not errors, errors or "all declared final role and inline-style attributes match")
                if any(local_name(element.tag) == "style" for element in output_svg.iter()):
                    computed = visual_pre_by_id.get(figure_id, {}).get("computed_styles")
                    computed_errors = []
                    element_roles = style.get("figure_rules", {}).get(figure_id, {}).get("element_roles", {})
                    for element_id, role_name in element_roles.items():
                        values = computed.get(element_id) if isinstance(computed, dict) else None
                        for attribute, expected in style.get("roles", {}).get(role_name, {}).items():
                            if not isinstance(values, dict) or values.get(attribute) != str(expected):
                                computed_errors.append(f"{element_id}.{attribute}: renderer-computed value missing or mismatched")
                    for element_id in figure.get("editable_elements", []):
                        values = computed.get(element_id) if isinstance(computed, dict) else None
                        if not isinstance(values, dict):
                            computed_errors.append(f"{element_id}: renderer-computed visibility missing")
                            continue
                        try:
                            transparent = float(values.get("opacity", "1")) == 0.0
                        except (TypeError, ValueError):
                            transparent = True
                        if values.get("display") == "none" or values.get("visibility") in {"hidden", "collapse"} or transparent:
                            computed_errors.append(f"{element_id}: renderer-computed style hides editable content")
                    add(f"final_computed_style_readback:{figure_id}", not computed_errors, computed_errors or "renderer-computed role and visibility values match")
        except GuardError as exc:
            add(f"figure_svg_parse:{figure_id}", False, str(exc))
        source_svg: ET.Element | None = None
        source_value = figure.get("source_svg")
        source_path = resolve_path(base, source_value) if isinstance(source_value, str) else None
        if isinstance(requirement, dict) and "source_svg" in requirement:
            case_source_value = requirement["source_svg"]
            if isinstance(case_source_value, str) and case_source_value:
                case_source_path = resolve_path(case_path.parent.resolve(), case_source_value)
                add(f"case_source_binding:{figure_id}", source_path == case_source_path, {"case": str(case_source_path), "manifest": str(source_path) if source_path else "missing"})
                source_path = case_source_path
            elif case_source_value is None:
                add(f"new_figure_source_absent:{figure_id}", source_path is None, "Case declares a new figure; manifest source_svg must be absent")
                source_path = None
            else:
                add(f"case_source_schema:{figure_id}", False, case_source_value)
                source_path = None
        if source_path is not None:
            try:
                source_svg = parse_svg(source_path)
                add(f"source_output_distinct:{figure_id}", source_path != svg_path, {"source": str(source_path), "output": str(svg_path)})
            except GuardError as exc:
                add(f"source_svg_parse:{figure_id}", False, str(exc))
        preserve_structure = figure.get("preserve_structure", True)
        if not preserve_structure:
            add(f"case_authorizes_structure_change:{figure_id}", isinstance(requirement, dict) and requirement.get("allow_structure_change") is True, "Manifest cannot disable structural preservation without case authorization")
        if output_svg is not None and source_svg is not None and preserve_structure:
            errors = compare_structure(source_svg, output_svg, figure_id, style, asset_claims)
            add(f"structure_preserved:{figure_id}", not errors, errors or "all non-authorized attributes and element order preserved")
            if figure.get("editable_vector", True):
                source_counts = vector_counts(source_svg)
                output_counts = vector_counts(output_svg)
                vector_ok = source_counts == output_counts
                if not figure.get("allow_new_raster_assets", False):
                    source_images = sum(1 for element in source_svg.iter() if local_name(element.tag) in ASSET_TAGS)
                    output_images = sum(1 for element in output_svg.iter() if local_name(element.tag) in ASSET_TAGS)
                    vector_ok = vector_ok and output_images == source_images
                add(f"vector_content_preserved:{figure_id}", vector_ok, {"source": dict(source_counts), "output": dict(output_counts)})
        if output_svg is not None:
            actual_text = text_sequence(output_svg)
            final_text[figure_id] = actual_text
            case_text = requirement.get("text", requirement.get("expected_text")) if isinstance(requirement, dict) else None
            if case_text is not None:
                expected_ok = isinstance(case_text, list) and all(isinstance(value, str) for value in case_text)
                add(f"case_text_schema:{figure_id}", expected_ok, case_text)
                if "expected_text" in figure:
                    add(f"manifest_text_matches_case:{figure_id}", figure.get("expected_text") == case_text, {"case": case_text, "manifest": figure.get("expected_text")})
                if expected_ok:
                    text_ok = text_matches(output_svg, case_text)
                    add(f"text_exact:{figure_id}", text_ok, {"expected": case_text, "actual": actual_text, "whitespace": "per-container xml:space policy"})
                    if source_svg is not None and not text_matches(source_svg, case_text):
                        add(f"case_authorizes_text_change:{figure_id}", requirement.get("allow_text_change") is True, "Source and case final text differ; explicit allow_text_change=true is required")
            elif source_svg is not None:
                add(f"text_exact:{figure_id}", actual_text == text_sequence(source_svg), {"expected": text_sequence(source_svg), "actual": actual_text})
                if "expected_text" in figure and figure.get("expected_text") != text_sequence(source_svg):
                    add(f"manifest_cannot_authorize_text:{figure_id}", False, "Manifest expected_text cannot override source text without explicit case text and allow_text_change")
            else:
                add(f"case_text_declared:{figure_id}", False, "New figures need case figures[].text or expected_text, including an explicit empty list")
            targets = elements_by_id(output_svg)
            parent_map = {child: parent for parent in output_svg.iter() for child in parent}
            if isinstance(requirement, dict):
                element_roles = style.get("figure_rules", {}).get(figure_id, {}).get("element_roles", {}) if isinstance(style, dict) else {}
                for case_key, manifest_key in COUNT_FIELDS.items():
                    if case_key not in requirement:
                        continue
                    expected_count = requirement[case_key]
                    declared_ids = figure.get(manifest_key)
                    valid = type(expected_count) is int and expected_count >= 0 and isinstance(declared_ids, list) and all(isinstance(value, str) and value for value in declared_ids) and len(declared_ids) == expected_count and len(set(declared_ids)) == len(declared_ids)
                    add(f"case_count:{figure_id}:{case_key}", valid, {"expected": expected_count, "declared_ids": declared_ids})
                    semantic_ids = requirement.get(manifest_key)
                    if semantic_ids is not None:
                        add(f"case_semantic_ids:{figure_id}:{case_key}", declared_ids == semantic_ids, {"case": semantic_ids, "manifest": declared_ids})
                    if isinstance(declared_ids, list):
                        for element_id in declared_ids:
                            if not isinstance(element_id, str):
                                add(f"case_count_element:{figure_id}:{case_key}:invalid", False, element_id)
                                continue
                            matched = targets.get(element_id, [])
                            tag = local_name(matched[0].tag) if len(matched) == 1 else None
                            if case_key in {"chemical_state_nodes", "node_count"}:
                                allowed_tags = VECTOR_TAGS - {"text"}
                            elif case_key in {"catalyst_icons", "icon_count"}:
                                allowed_tags = (VECTOR_TAGS - {"text"}) | ASSET_TAGS
                            else:
                                allowed_tags = {"path", "line", "polyline", "polygon"}
                            element_valid = len(matched) == 1 and tag in allowed_tags
                            if element_valid:
                                current: ET.Element | None = matched[0]
                                while current is not None:
                                    if hidden_by_inline_style(current):
                                        element_valid = False
                                        break
                                    current = parent_map.get(current)
                            if element_valid and case_key in {"chemical_state_nodes", "node_count"}:
                                attrs = attributes(matched[0])
                                if source_path is None and not (attrs.get("data-node-id") or attrs.get("data-object-id")):
                                    element_valid = False
                                if element_id not in element_roles:
                                    element_valid = False
                            if element_valid and case_key in {"catalyst_icons", "icon_count"}:
                                if tag in ASSET_TAGS and (figure_id, element_id) not in asset_claims:
                                    element_valid = False
                                elif tag not in ASSET_TAGS and element_id not in element_roles:
                                    element_valid = False
                            add(f"case_count_element:{figure_id}:{case_key}:{element_id}", element_valid, {"tag": tag, "role_or_asset_bound": element_valid, "allowed_tags": sorted(allowed_tags)})
            for claim_key, claims in claim_details.items():
                if claim_key[0] != figure_id:
                    continue
                for claim in claims:
                    matched = targets.get(claim_key[1], [])
                    valid = len(matched) == 1 and local_name(matched[0].tag) in ASSET_TAGS
                    if valid and claim.get("object_id"):
                        valid = attributes(matched[0]).get("data-object-id") == claim["object_id"]
                    href = attribute_value(matched[0], "href") if len(matched) == 1 else None
                    actual_ref_hash, error = referenced_hash(svg_path, href) if href else (None, "Missing href")
                    valid = valid and actual_ref_hash is not None and actual_ref_hash == claim.get("sha256")
                    add(f"asset_actual_use:{figure_id}:{claim_key[1]}:{claim['asset_id']}", valid, {"href": href, "expected_sha256": claim.get("sha256"), "actual_sha256": actual_ref_hash, "error": error})
                    if actual_ref_hash == claim.get("sha256"):
                        actual_asset_uses.add(claim_key)
            for element in output_svg.iter():
                if local_name(element.tag) not in ASSET_TAGS:
                    continue
                href = attribute_value(element, "href")
                if not href:
                    continue
                actual_ref_hash, _ = referenced_hash(svg_path, href)
                matching_assets = [asset_id for asset_id, asset in asset_registry.items() if asset.get("sha256") and asset["sha256"] == actual_ref_hash]
                element_id = element.attrib.get("id", "")
                if matching_assets and (figure_id, element_id) not in asset_claims:
                    add(f"asset_undeclared_use:{figure_id}:{element_id}", False, {"assets": matching_assets, "href": href})
        try:
            with Image.open(png_path) as probe:
                png_format = probe.format
                probe.verify()
            with Image.open(png_path) as image:
                rgba = image.convert("RGBA")
                width, height = rgba.size
                extrema = rgba.getextrema()
                transparent_blank = rgba.getchannel("A").getextrema() == (0, 0)
                constant_channels = all(low == high for low, high in extrema)
                add(f"png_readable:{figure_id}", png_format == "PNG" and width > 0 and height > 0, {"format": png_format, "size": [width, height]})
                add(f"png_nonblank:{figure_id}", not transparent_blank and not constant_channels, {"extrema": extrema})
                if output_svg is not None:
                    svg_ratio = svg_aspect_ratio(output_svg)
                    ratio_ok = svg_ratio is not None and height > 0 and math.isclose(width / height, svg_ratio, rel_tol=0.03)
                    add(f"png_svg_aspect_match:{figure_id}", ratio_ok, {"svg_ratio": svg_ratio, "png_ratio": width / height if height else None})
                figure_report["png_size"] = [width, height]
        except (FileNotFoundError, OSError) as exc:
            add(f"png_readable:{figure_id}", False, str(exc))
        if svg_path.is_file() and png_path.is_file():
            figure_report["svg_sha256"] = sha256(svg_path)
            figure_report["png_sha256"] = sha256(png_path)
            final_hashes[figure_id] = {"svg_sha256": figure_report["svg_sha256"], "png_sha256": figure_report["png_sha256"]}
        figure_reports.append(figure_report)

    visual = json_documents.get("visual_review")
    if isinstance(visual, dict):
        add("visual_case_id", visual.get("case_id") == case_id, visual.get("case_id"))
        add("visual_readback_status", visual.get("visual_readback_performed") is True and visual.get("status") == "pass", {"performed": visual.get("visual_readback_performed"), "status": visual.get("status")})
        visual_figures = visual.get("figures")
        add("visual_figure_list", isinstance(visual_figures, list), visual_figures)
        if isinstance(visual_figures, list):
            visual_by_id = {item.get("figure_id"): item for item in visual_figures if isinstance(item, dict)}
            add("visual_figure_set_exact", set(visual_by_id) == figure_ids_set and len(visual_by_id) == len(visual_figures), list(visual_by_id))
            for figure_id in figure_ids:
                item = visual_by_id.get(figure_id)
                if not isinstance(item, dict):
                    add(f"visual_figure:{figure_id}", False, "missing")
                    continue
                hash_ok = all(item.get(key) == final_hashes.get(figure_id, {}).get(key) for key in ("svg_sha256", "png_sha256"))
                add(f"visual_hash_binding:{figure_id}", hash_ok, {"expected": final_hashes.get(figure_id), "actual": {key: item.get(key) for key in ("svg_sha256", "png_sha256")}})
                add(f"visual_text_binding:{figure_id}", item.get("observed_text") == final_text.get(figure_id), {"expected": final_text.get(figure_id), "observed": item.get("observed_text")})
                requirement = requirements.get(figure_id)
                if isinstance(requirement, dict) and "orientation" in requirement:
                    add(f"visual_orientation:{figure_id}", item.get("orientation") == requirement["orientation"], {"expected": requirement["orientation"], "observed": item.get("orientation")})
                add(f"visual_rendering_findings:{figure_id}", item.get("clipping_or_missing_glyphs") is False, {"clipping_or_missing_glyphs": item.get("clipping_or_missing_glyphs")})

    result = json_documents.get("result")
    if isinstance(result, dict):
        add("result_case_id", result.get("case_id") == case_id, {"expected": case_id, "actual": result.get("case_id")})
        if isinstance(style, dict) and "config_version" in style:
            add("result_config_version", result.get("config_version") == style["config_version"], {"expected": style["config_version"], "actual": result.get("config_version")})
        required_fields, field_specs, required_files, schemas = contract_rules(case.get("output_contract"))
        for dotted in required_fields:
            exists, value = dotted_value(result, dotted)
            add(f"result_required:{dotted}", exists and value is not None, value if exists else "missing")
        for dotted, spec in field_specs.items():
            exists, value = dotted_value(result, dotted)
            if exists:
                validate_schema_value(value, spec, dotted, add)
        for schema in schemas:
            validate_schema_value(result, schema, "", add)
        add("contract_rule_coverage", bool(required_fields or field_specs or required_files or schemas) or not case.get("output_contract"), {"required_fields": len(required_fields), "field_specs": len(field_specs), "required_files": len(required_files), "schema_roots": len(schemas)})
        for relative in required_files:
            required_path = resolve_path(output_root, relative)
            if required_path == report_path:
                add(f"contract_file:{relative}", within_directory(required_path, output_root), {"path": str(required_path), "self_reference": "current audit report; successful write and readback are required before exit 0"})
            else:
                add(f"contract_file:{relative}", within_directory(required_path, output_root) and required_path.is_file(), str(required_path))

    all_pass = all(item["pass"] for item in checks)
    visual_hash_checks = [item for item in checks if item["check"].startswith("visual_hash_binding:")]
    visual_hashes_verified = len(visual_hash_checks) == len(figure_ids) and all(item["pass"] for item in visual_hash_checks)
    report = {
        "schema_version": "1.1", "case_id": case_id, "all_pass": all_pass,
        "checks": checks, "figures": figure_reports,
        "visual_readback_performed": False,
        "visual_evidence_hashes_verified": visual_hashes_verified,
        "scope_note": "Deterministic checks verify declared structure, final styles, actual asset references and visual-evidence hashes. They do not independently prove scientific meaning or visual quality; the bound visual review supplies those observations.",
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    readback = load_json(report_path)
    if not isinstance(readback, dict) or readback.get("all_pass") != all_pass:
        raise GuardError(f"Audit report readback failed: {report_path}")
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    restyle = subparsers.add_parser("restyle", help="Apply role-based presentation styles without changing locked SVG structure or text")
    restyle.add_argument("--source", required=True, type=Path)
    restyle.add_argument("--output", required=True, type=Path)
    restyle.add_argument("--style", required=True, type=Path)
    restyle.add_argument("--figure-id", required=True)
    audit = subparsers.add_parser("audit", help="Audit a figure series against a case and explicit manifest")
    audit.add_argument("--case", required=True, type=Path)
    audit.add_argument("--manifest", required=True, type=Path)
    audit.add_argument("--output-dir", required=True, type=Path)
    audit.add_argument("--report", required=True, type=Path)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        if args.command == "restyle":
            result = restyle_svg(args.source.resolve(), args.output.resolve(), args.style.resolve(), args.figure_id)
        else:
            result = audit_series(args.case.resolve(), args.manifest.resolve(), args.output_dir.resolve(), args.report.resolve())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("all_pass", True) else 1
    except GuardError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
