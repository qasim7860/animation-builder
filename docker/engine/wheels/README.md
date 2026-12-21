# Local PyTorch wheels (optional)

Big PyTorch and NVIDIA wheels sometimes arrive corrupted or stall when Docker downloads
them during a build ("THESE PACKAGES DO NOT MATCH THE HASHES", read timeouts). If that
happens, fill this folder first, on Windows:

```powershell
.\docker\engine\fetch-wheels.ps1                 # CUDA 13 (driver 580+), about 2.5 GB
.\docker\engine\fetch-wheels.ps1 -Variant cu128  # CUDA 12.8 (driver 570+)
.\docker\engine\fetch-wheels.ps1 -ListOnly       # just show what it would download
```

The script works out which wheels PyTorch needs (PyTorch itself plus the NVIDIA and
Triton wheels it pins), downloads them with resume, and checks each against its published
sha256. If the connection drops, run it again: finished files are kept and half-finished
ones continue where they stopped. The engine build then takes these from disk and gets
only the small dependencies from PyPI.

Each variant goes in its own subfolder (`cu130`, `cu128`), with a `wheels.json` listing
every file, its source URL and checksum. The subfolders are git-ignored.
