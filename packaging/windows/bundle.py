"""Build from tracked resources only. Run from a clean Windows checkout."""
import hashlib
import runpy
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

version = runpy.run_path("app/__init__.py")["__version__"]
cache=Path("dist/win-cache")
cache.mkdir(parents=True,exist_ok=True)
(cache/"wheels").mkdir(exist_ok=True)
python=cache/"python.zip"
if not python.exists():
    urllib.request.urlretrieve("https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip",python)
if hashlib.sha256(python.read_bytes()).hexdigest()!="76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0":
    raise ValueError("Invalid runtime archive")
with tempfile.TemporaryDirectory(dir=cache,ignore_cleanup_errors=True) as tmp:
    root=Path(tmp).resolve()
    with zipfile.ZipFile(python) as z:
        z.extractall(root)
    (root/"python313._pth").write_text("python313.zip\n.\nLib/site-packages\nimport site\n")
    subprocess.run([sys.executable,"-m","pip","install","--disable-pip-version-check",
        "--only-binary=:all:","--ignore-installed","--no-compile","--require-hashes",
        *(["--no-index"] if "--offline" in sys.argv else []),
        "--find-links",str(cache/"wheels"),"--target",str(root/"Lib/site-packages"),
        "-r","packaging/windows/requirements.lock"],check=True)
    subprocess.run(["git","checkout-index","--prefix="+root.as_posix()+"/","--",
                    *subprocess.check_output(["git","ls-files","-z","app","models","web","templates","workflows","STUDIO.md"]).decode().strip("\0").split("\0")],check=True)
    (root/"runtime.py").write_bytes(Path("packaging/windows/runtime.py").read_bytes())
    status = subprocess.check_output([str(root/"python.exe"),"-B","runtime.py","--check"],
                                     cwd=root,text=True,timeout=100).strip()
    if status != "STUDIO_OK "+version:
        raise ValueError("Check staged version: "+status)
    print(status)
    with zipfile.ZipFile("dist/win-cache/payload.zip","w",zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for file in sorted(root.rglob("*")):
            if file.is_file() and "__pycache__" not in file.parts:
                z.write(file,file.relative_to(root))

