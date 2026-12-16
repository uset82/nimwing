"""Build and verify Nimwing Controls on Windows x64 using pinned, portable tools."""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / "build" / "android"
JDK = "jdk-17.0.21.1+2"
GOOGLE = "https://dl.google.com/dl/android/maven2/com/android/tools"
TOOLS = {
    "jdk.zip": (
        "https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/"
        "OpenJDK17U-jdk_x64_windows_hotspot_17.0.21.1_2.zip",
        "eafba0944f777abdc74d5aad16049c9b5a1275b6ce99e2939ba9f7f3e6f08c87",
    ),
    "android.jar": (
        "https://android.googlesource.com/platform/prebuilts/sdk/+/3af7c93524be6f51e092b87b17f009f13ee98b43/"
        "35/public/android.jar?format=TEXT",
        "ee568219aa3754977207a8fd849fdbf3a299658dd26dd0907d39ca830587f8aa",
    ),
    "aapt2.jar": (
        f"{GOOGLE}/build/aapt2/8.7.3-12006047/aapt2-8.7.3-12006047-windows.jar",
        "9406af8e4742da01e4ce65773e23bda40ed5f599917b38cacc261c9ba0952331",
    ),
    "r8.jar": (
        f"{GOOGLE}/r8/8.7.18/r8-8.7.18.jar",
        "58366f77067207c39a17d469de7b05701d2877212a9c55201bcb0af43e59e903",
    ),
    "apksig.jar": (
        f"{GOOGLE}/build/apksig/8.7.3/apksig-8.7.3.jar",
        "c070ed1394629d74641aa0906f60b2ffa1ee77e6366a1f93437f59717b1aeb89",
    ),
}


def sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def prepare(work: Path) -> None:
    for name, (url, expected) in TOOLS.items():
        target = BUILD / name
        if not target.exists():
            print("Fetching", name, flush=True)
            with urllib.request.urlopen(url, timeout=120) as response, (work / name).open("wb") as dest:
                if url.endswith("?format=TEXT"):
                    dest.write(base64.b64decode(response.read()))
                else:
                    shutil.copyfileobj(response, dest)
            if sha256(work / name) != expected:
                raise RuntimeError(f"Unexpected download checksum for {name}")
            (work / name).replace(target)
        elif sha256(target) != expected:
            raise RuntimeError(f"Unexpected checksum for {target}. Delete this file to fetch a clean copy.")
    with zipfile.ZipFile(BUILD / "jdk.zip") as archive:
        archive.extractall(work)
    with zipfile.ZipFile(BUILD / "aapt2.jar") as archive:
        archive.extract("aapt2.exe", work)


def build(work: Path) -> None:
    tools = work / JDK / "bin"
    java = tools / "java.exe"
    android = BUILD / "android.jar"
    aapt = work / "aapt2.exe"
    output = BUILD / "Nimwing-Controls.apk"
    env = os.environ.copy()
    password = env.pop("NIMWING_APK_PASSWORD", None)

    def run(*args: str | Path) -> None:
        subprocess.run(args, check=True, cwd=work, env=env)

    resources = work / "res" / "drawable-nodpi"
    resources.mkdir(parents=True)
    shutil.copyfile(HERE.parent / "assets/nimwing/nimwing-mark.png", resources / "nimwing.png")
    run(aapt, "compile", "--dir", "res", "-o", "res.zip")
    run(aapt, "link", "-I", android, "--manifest", HERE / "AndroidManifest.xml", "-o", "unsigned.apk", "res.zip")
    sources = sorted((HERE / "src").rglob("*.java"))
    run(tools / "javac.exe", "-encoding", "UTF-8", "--release", "8", "-cp", android, "-d", "classes", *sources)
    run(tools / "javac.exe", "-cp", "classes", "-d", "tests", HERE / "test" / "ControlLinkTest.java")
    run(java, "-cp", os.pathsep.join(("classes", "tests")), "io.nimwing.controls.ControlLinkTest")
    run(
        java,
        "-cp",
        BUILD / "r8.jar",
        "com.android.tools.r8.D8",
        "--min-api",
        "26",
        "--lib",
        android,
        "--output",
        ".",
        *sorted((work / "classes").rglob("*.class")),
    )
    with zipfile.ZipFile(work / "unsigned.apk", "a") as apk:
        apk.writestr(zipfile.ZipInfo("classes.dex"), (work / "classes.dex").read_bytes(), zipfile.ZIP_DEFLATED)

    # Default to a machine-local development key. Never pass passwords through argv.
    if "NIMWING_APK_KEYSTORE" in env:
        key = Path(env["NIMWING_APK_KEYSTORE"]).resolve(strict=True)
        if not password:
            raise ValueError("Set NIMWING_APK_PASSWORD for your PKCS12 keystore")
    else:
        key = BUILD / "local.p12"
        pw = BUILD / "local.password"
        if not key.exists() and not pw.exists():
            pw.write_text(secrets.token_hex(32), encoding="ascii")
        password = pw.read_text(encoding="ascii")
    env["NIMWING_APK_PASSWORD"] = password
    if not key.exists():
        run(
            tools / "keytool.exe",
            "-genkeypair",
            "-keystore",
            key,
            "-storetype",
            "PKCS12",
            "-storepass:env",
            "NIMWING_APK_PASSWORD",
            "-alias",
            "nimwing",
            "-keyalg",
            "RSA",
            "-keysize",
            "3072",
            "-validity",
            "10000",
            "-dname",
            "CN=Nimwing Local Development",
        )
    run(java, "-cp", BUILD / "apksig.jar", HERE / "Sign.java", key, "unsigned.apk", "signed.apk")
    (work / "signed.apk").replace(output)
    print(output, sha256(output))


if __name__ == "__main__":
    BUILD.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        prepare(Path(tmp))
        build(Path(tmp))
