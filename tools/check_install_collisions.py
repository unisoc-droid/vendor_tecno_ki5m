#!/usr/bin/env python3
"""Read literal vendor copies and optional existing Soong install rules; never run Make."""

import argparse
import json
from pathlib import Path
import re
import sys


SOURCE_OWNERS = {
    "vendor/bin/hw/hostapd": "hostapd",
    "vendor/bin/hw/wpa_supplicant": "wpa_supplicant",
    "vendor/bin/vndservicemanager": "vndservicemanager",
    "vendor/etc/init/hostapd.android.rc": "hostapd",
    "vendor/etc/init/android.hardware.wifi.supplicant-service.rc": "wpa_supplicant",
    # Legacy alternate destination retained in this ownership ledger.
    "vendor/etc/init/wpa_supplicant.rc": "wpa_supplicant",
    "vendor/etc/init/vndservicemanager.rc": "vndservicemanager",
    "vendor/bin/hw/android.hardware.cas@1.2-service": "android.hardware.cas@1.2-service",
    "vendor/etc/init/android.hardware.cas@1.2-service.rc": "android.hardware.cas@1.2-service",
    "vendor/etc/vintf/manifest/android.hardware.cas@1.2-service.xml": "android.hardware.cas@1.2-service",
    "vendor/lib64/mediacas/libclearkeycasplugin.so": "libclearkeycasplugin",
    "vendor/lib/mediacas/libclearkeycasplugin.so": "libclearkeycasplugin",
}
ASSIGNMENT = re.compile(
    r"^(?:(?:override|export)\s+)?([^\s:=+?]+)\s*(?:\+=|::=|:=|\?=|=)\s*(.*)$")


class InputError(ValueError):
    pass


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise InputError(message)


def literal_path(path):
    return bool(path) and not any(char in path for char in "$*?%\\") and all(
        part not in ("", ".", "..") for part in path.lstrip("/").split("/")
    )


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise InputError(f"Cannot read {path}: {error}") from error


def copy_words(content):
    # Keep unresolved Make expressions together, without evaluating their contents.
    start, closers = 0, []
    for index, char in enumerate(content):
        if closers and char == closers[-1]:
            closers.pop()
        elif char in "({" and (closers or (index and content[index - 1] == "$")):
            closers.append(")" if char == "(" else "}")
        elif char.isspace() and not closers:
            if start < index:
                yield content[start:index]
            start = index + 1
    if start < len(content):
        yield content[start:]


def parse_copies(text):
    copies, unresolved = [], []
    continuation = None
    for number, raw in enumerate(text.splitlines(), 1):
        if raw.startswith("\t"):
            continue
        content = raw.split("#", 1)[0].strip()
        if not content:
            continue
        continued = content.endswith("\\")
        content = content.removesuffix("\\").strip()
        assignment = ASSIGNMENT.match(content)
        if assignment:
            active = assignment[1] == "PRODUCT_COPY_FILES"
            content = assignment[2]
        else:
            active = continuation
        continuation = active if continued else None
        if active is False:
            continue
        for token in copy_words(content):
            expanded = token.replace("$(TARGET_COPY_OUT_VENDOR)/", "vendor/")
            if "$" in expanded:
                if active or ":" in token:
                    unresolved.append({"line": number, "entry": token,
                                       "reason": "Unresolved Make variable or expression"})
                continue
            if ":" not in token and not active:
                continue
            fields = expanded.split(":")
            if len(fields) not in (2, 3) or not all(fields):
                raise InputError(f"Copy line {number}: expected source:destination[:owner]: {token}")
            source, destination = fields[:2]
            if not literal_path(source) or not literal_path(destination) or destination.startswith("/"):
                raise InputError(f"Copy line {number}: invalid literal path: {token}")
            if destination.startswith("vendor/"):
                entry = {"source": source, "destination": destination, "line": number}
                if len(fields) == 3:
                    entry["owner"] = fields[2]
                copies.append(entry)
    return copies, unresolved


def parse_installs(text, product_out):
    if not literal_path(product_out):
        raise InputError(f"Invalid --product-out path: {product_out}")
    prefix = product_out + "/vendor/"
    targets = {}
    for number, raw in enumerate(text.splitlines(), 1):
        if raw.startswith("\t"):
            continue
        content = raw.split("#", 1)[0].strip()
        if not content or ASSIGNMENT.match(content):
            continue
        left, colon, _ = content.partition(":")
        if not colon:
            continue
        for target in left.split():
            if target.startswith(prefix):
                if not literal_path(target):
                    raise InputError(f"Soong line {number}: invalid literal install target: {target}")
                destination = "vendor/" + target[len(prefix):]
                targets.setdefault(destination, []).append({"target": target, "line": number})
    if not targets:
        raise InputError(f"No recognizable explicit vendor install rules under {prefix} in Soong input")
    return targets


def main(argv=None):
    report = {
        "copy_count": 0,
        "copies": [],
        "known_ownership_conflicts": [],
        "duplicate_destination_conflicts": [],
        "generated_target_conflicts": [],
        "unresolved_entries": [],
        "graph_checked": False,
        "limits": [
            "Literal vendor copy entries only; source file existence is not checked",
            "No Make evaluation or conditional expansion",
            "Generated graph checks only when --soong-installs is supplied",
            "No-conflict results do not establish Kati or build success",
        ],
        "errors": [],
    }
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--copy-mk", type=Path,
                        default=Path(__file__).resolve().parents[1] / "ki5m-vendor.mk")
    parser.add_argument("--soong-installs", type=Path,
                        help="Read existing installs-lineage_ki5m.mk; never generate it")
    parser.add_argument("--product-out", default="out/target/product/ki5m",
                        help="Literal output prefix used in generated install targets")
    try:
        args = parser.parse_args(argv)
        copies, unresolved = parse_copies(read_text(args.copy_mk))
        report.update(copy_count=len(copies), copies=copies, unresolved_entries=unresolved)
        if not copies:
            raise InputError("No recognizable literal vendor copy entries in copy input")
        seen = {}
        for copy in copies:
            destination = copy["destination"]
            if destination in SOURCE_OWNERS:
                report["known_ownership_conflicts"].append(
                    {**copy, "module": SOURCE_OWNERS[destination]})
            previous = seen.setdefault(destination, copy)
            if previous["source"] != copy["source"]:
                report["duplicate_destination_conflicts"].append(
                    {"destination": destination, "first_copy": previous, "copy": copy})
        if args.soong_installs is not None:
            targets = parse_installs(read_text(args.soong_installs), args.product_out)
            report["graph_checked"] = True
            for copy in copies:
                for target in targets.get(copy["destination"], []):
                    report["generated_target_conflicts"].append(
                        {**copy, "soong_line": target["line"], "target": target["target"]})
        failed = any(report[key] for key in (
            "known_ownership_conflicts", "duplicate_destination_conflicts",
            "generated_target_conflicts", "unresolved_entries"))
        report["status"] = "conflicts_or_unresolved" if failed else "no_conflicts_detected"
        code = int(failed)
    except InputError as error:
        report["errors"].append(str(error))
        report["status"] = "input_error"
        code = 2
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
