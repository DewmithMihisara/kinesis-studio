# Source this before installing anything by hand, so downloads stay in the project folder.
C="$(cygpath -m "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)")/tools/cache"
export UV_CACHE_DIR="$C/uv" UV_PYTHON_INSTALL_DIR="$C/python" PIP_CACHE_DIR="$C/pip" HF_HOME="$C/huggingface" TORCH_HOME="$C/torch"
