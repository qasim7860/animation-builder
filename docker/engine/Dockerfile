# Video engine: ComfyUI + the GGUF and MMAudio add-ons, on the NVIDIA GPU.
# Runs under Docker Desktop (WSL2). Models live in a Docker volume, not baked in.
FROM python:3.12-slim-bookworm

# Same ComfyUI version as the portable package; add-ons pinned to tested commits.
ARG COMFYUI_REF=v0.45.0
ARG GGUF_REF=6ea2651
ARG MMAUDIO_REF=8eaeb72
# PyTorch build: cu130 (CUDA 13) enables ComfyUI's optimized CUDA kernels and needs
# NVIDIA driver 580+. Use --build-arg TORCH_VARIANT=cu128 for drivers 570-579.
ARG TORCH_VARIANT=cu130
ARG TORCH_VERSION=2.11.0
ARG TORCHVISION_VERSION=0.26.0
ARG TORCHAUDIO_VERSION=2.11.0

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/comfy/models/.hf-cache

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ffmpeg libgl1 libglib2.0-0 curl \
 && rm -rf /var/lib/apt/lists/*

# Flaky networks: long timeouts, many retries, and a persistent download cache so a
# failed build resumes instead of re-downloading several GB of wheels.
ENV PIP_DEFAULT_TIMEOUT=180 \
    PIP_RETRIES=10 \
    PIP_NO_CACHE_DIR=

# PyTorch first, then pin it so nothing below can swap it out. If wheels/<variant> was
# filled by fetch-wheels.ps1 (big wheels, checksummed, resumable), install those from
# disk first, then let pip fetch only the small dependencies still missing (pip would
# otherwise re-download the big ones from PyPI); without them, download everything from
# the PyTorch index.
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=bind,source=wheels,target=/wheels \
    set -e; \
    PKGS="torch==${TORCH_VERSION}+${TORCH_VARIANT} torchvision==${TORCHVISION_VERSION}+${TORCH_VARIANT} torchaudio==${TORCHAUDIO_VERSION}+${TORCH_VARIANT}"; \
    if ls /wheels/${TORCH_VARIANT}/torch-*.whl >/dev/null 2>&1; then \
      echo "installing PyTorch from local wheels/${TORCH_VARIANT}"; \
      pip install --no-deps /wheels/${TORCH_VARIANT}/*.whl; \
      pip install --find-links /wheels/${TORCH_VARIANT} $PKGS; \
    else \
      pip install $PKGS --index-url https://download.pytorch.org/whl/${TORCH_VARIANT}; \
    fi; \
    pip list --format=freeze | grep -E '^(torch|torchvision|torchaudio)==' > /opt/torch-constraints.txt; \
    cat /opt/torch-constraints.txt

WORKDIR /comfy
RUN --mount=type=cache,target=/root/.cache/pip \
    git clone --depth 1 --branch ${COMFYUI_REF} https://github.com/Comfy-Org/ComfyUI.git . \
 && pip install -r requirements.txt -c /opt/torch-constraints.txt

RUN --mount=type=cache,target=/root/.cache/pip \
    git clone https://github.com/city96/ComfyUI-GGUF custom_nodes/ComfyUI-GGUF \
 && git -C custom_nodes/ComfyUI-GGUF checkout ${GGUF_REF} \
 && git clone https://github.com/kijai/ComfyUI-MMAudio custom_nodes/ComfyUI-MMAudio \
 && git -C custom_nodes/ComfyUI-MMAudio checkout ${MMAUDIO_REF} \
 && pip install -r custom_nodes/ComfyUI-GGUF/requirements.txt -c /opt/torch-constraints.txt \
 && pip install -r custom_nodes/ComfyUI-MMAudio/requirements.txt -c /opt/torch-constraints.txt

EXPOSE 8188
HEALTHCHECK --interval=15s --timeout=5s --start-period=180s --retries=5 \
  CMD curl -fs http://127.0.0.1:8188/system_stats > /dev/null || exit 1

# Low-VRAM flags for an 8 GB laptop GPU (see PLAN.md).
CMD ["python", "main.py", "--listen", "0.0.0.0", "--port", "8188", \
     "--lowvram", "--reserve-vram", "1", "--preview-method", "none", "--disable-auto-launch"]
