import sys
from importlib.metadata import version

import torch

print("Python:", sys.version.split()[0])
print("PyTorch:", torch.__version__)
print("Kokoro:", version("kokoro"))
print("CUDA available:", torch.cuda.is_available())
print("CUDA version (torch built against):", torch.version.cuda or "n/a")
if torch.cuda.is_available():
    print("GPU name:", torch.cuda.get_device_name(0))
    print("Compute capability:", ".".join(str(x) for x in torch.cuda.get_device_capability(0)))
    props = torch.cuda.get_device_properties(0)
    total_mib = props.total_memory // (1024 * 1024)
    free_mib = torch.cuda.mem_get_info()[0] // (1024 * 1024)
    print("Total GPU memory (MiB):", total_mib)
    print("Free GPU memory (MiB):", free_mib)
else:
    print("GPU name: n/a")
    print("Compute capability: n/a")
    print("Total GPU memory (MiB): n/a")
    print("Free GPU memory (MiB): n/a")