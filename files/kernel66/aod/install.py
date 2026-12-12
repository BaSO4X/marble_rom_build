#!/usr/bin/env python3
"""Install the Marble AOD product files during the kernel-6.6 ROM build."""

import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def under(root, relative):
    path = root / relative
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError(f"unexpected path in ROM build tree: {path}")
    return path


def append_lines(data, lines):
    existing = data.splitlines()
    missing = [line for line in lines if line not in existing]
    return data.rstrip(b"\n") + b"\n" + b"\n".join(missing) + b"\n" if missing else data


def install(assets, workspace):
    config = json.loads((assets / "baseline.json").read_text(encoding="utf-8"))
    images = under(workspace, "images")
    product = under(images, "product")
    tracked_apks = {Path(name).name for name in config["assets"] if name.startswith("app/")}
    for candidate in (product / "app").glob("MarbleAodAls*.apk"):
        if candidate.name not in tracked_apks:
            raise ValueError(f"stale AOD APK in product staging: {candidate.name}")
    policy = product / "etc/selinux"
    updated = {}
    original = {}
    mismatches = []
    installed = False
    for name, (before, after) in config["policy"].items():
        path = under(policy, name)
        data = path.read_bytes() if path.is_file() else None
        current = digest(data) if data is not None else None
        if current == before:
            original[name] = data
        elif current == after:
            installed = True
        else:
            mismatches.append(name)
    mapping_path = under(policy, "mapping/202604.cil")
    if file_digest(mapping_path) != config["mapping_sha256"]:
        mismatches.append("mapping/202604.cil")

    drm_relative = "images/vendor_dlkm/lib/modules/msm_drm.ko"
    drm = under(workspace, drm_relative)
    current_drm = file_digest(drm)
    # make.sh stages the release module directly from vendor_dlkm.
    if current_drm not in (config["prebuilt"]["modules/msm_drm.ko"],
                           config["original_drm_sha256"]):
        raise ValueError("unexpected staged msm_drm.ko")
    if not mismatches:
        for relative, expected in config["boot_and_touch"].items():
            if file_digest(under(workspace, relative)) != expected:
                mismatches.append(relative)
    if mismatches:
        if installed:
            raise ValueError(f"inconsistent AOD staging: {', '.join(mismatches)}")
        if current_drm != config["original_drm_sha256"]:
            fallback = (assets / "fallback/msm_drm.ko").read_bytes()
            if digest(fallback) != config["original_drm_sha256"]:
                raise ValueError("fallback msm_drm.ko checksum mismatch")
            drm.write_bytes(fallback)
        print(f"Marble AOD: keeping original ROM payloads ({', '.join(mismatches)})", file=sys.stderr)
        return False

    mapping = mapping_path.read_bytes()
    payloads = {}
    for relative, expected in config["prebuilt"].items():
        source = assets / "prebuilt"
        if relative == "modules/msm_drm.ko":
            source = assets.parent / "vendor_dlkm/lib"
        payload = (source / relative).read_bytes()
        if digest(payload) != expected:
            raise ValueError(f"payload checksum mismatch: {relative}")
        payloads[relative] = payload
    if original:
        for name, fragment in {
            "product_file_contexts": "sysfs_file_contexts",
            "product_seapp_contexts": "seapp_contexts",
            "product_sepolicy.cil": "marble_aod_als.cil",
        }.items():
            if name in original:
                updated[name] = original[name].rstrip() + b"\n" + (assets / fragment).read_bytes()
        xml_name = "product_mac_permissions.xml"
        if xml_name in original:
            xml = ET.fromstring(original[xml_name])
            cert = (assets / "aod-service-cert.der").read_bytes().hex()
            signer = ET.SubElement(xml, "signer", signature=cert)
            package = ET.SubElement(signer, "package", name="org.zeroarch.marble.aod")
            ET.SubElement(package, "seinfo", value="marble_aod_als")
            updated[xml_name] = ET.tostring(xml, encoding="utf-8", xml_declaration=True)
        cil_name = "product_sepolicy.cil"
        cil = updated.get(cil_name)
        if cil is None:
            cil = (policy / cil_name).read_bytes()
        updated["product_sepolicy_and_mapping.sha256"] = (digest(cil + mapping) + "\n").encode()
    files = {drm: payloads["modules/msm_drm.ko"]}
    for name, data in updated.items():
        if digest(data) != config["policy"][name][1]:
            raise ValueError(f"generated product policy differs from validated bytes: {name}")
        files[policy / name] = data

    contexts = []
    fs_config = []
    for relative, expected in config["assets"].items():
        source = assets / "product" / relative
        data = source.read_bytes()
        if digest(data) != expected:
            raise ValueError(f"payload checksum mismatch: {relative}")
        target = under(product, relative)
        if target.exists() and target.read_bytes() != data:
            raise ValueError(f"refusing to overwrite an unrelated file: {relative}")
        files[target] = data
        context_path = re.escape(relative).replace(r"\-", "-")
        contexts.append(f"/product/{context_path} u:object_r:system_file:s0".encode())
        fs_config.append(f"product/{relative} 0 0 0644".encode())

    for name, lines in (("product_file_contexts", contexts), ("product_fs_config", fs_config)):
        path = under(images, f"config/{name}")
        files[path] = append_lines(path.read_bytes(), lines)
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    print("Marble AOD: validated kernel-6.6 payloads selected", file=sys.stderr)
    return True


def verify_zip(assets, archive, super_image, aod_enabled):
    config = json.loads((assets / "baseline.json").read_text(encoding="utf-8"))
    with ZipFile(archive) as package:
        names = package.namelist()
        if len(names) != len(set(names)):
            raise ValueError("duplicate entries in the finished ROM ZIP")
        if "super.img.zst" not in names:
            raise ValueError("missing super.img.zst in the finished ROM ZIP")
        expected_super = file_digest(super_image)
        with package.open("super.img.zst") as compressed:
            if hashlib.file_digest(compressed, "sha256").hexdigest() != expected_super:
                raise ValueError("super.img.zst differs from the just-built image")
        name = "images/dtbo.img"
        if aod_enabled and (name not in names or
                            digest(package.read(name)) != config["prebuilt"][name]):
            raise ValueError("wrong DTBO in the finished ROM ZIP")


if __name__ == "__main__":
    try:
        assets = Path(__file__).resolve().parent
        if len(sys.argv) == 5 and sys.argv[1] == "--verify-zip" and sys.argv[4] in ("enabled", "stock"):
            verify_zip(assets, Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4] == "enabled")
        elif len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
            enabled = install(assets, Path(sys.argv[1]).resolve())
            print("enabled" if enabled else "stock")
        else:
            sys.exit("Usage: install.py WORKSPACE | --verify-zip ZIP SUPER_ZST enabled|stock")
    except (OSError, ValueError, ET.ParseError, BadZipFile) as error:
        sys.exit(f"Marble AOD: {error}")
