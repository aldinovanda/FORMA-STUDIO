"""Isolated CPU inference using upstream SF3D APIs and local weights only."""
import os
import socket
import sys
from pathlib import Path

# Prevent ordinary Python network sockets in this dedicated inference process.
# This is not an operating-system network sandbox.
_original_socket = socket.socket
class LocalOnlySocket(_original_socket):
    def connect(self, address):
        if self.family in (socket.AF_INET,socket.AF_INET6):
            raise OSError("Network disabled for offline SF3D worker")
        return super().connect(address)
    def connect_ex(self,address):
        if self.family in (socket.AF_INET,socket.AF_INET6):
            return 13
        return super().connect_ex(address)
socket.socket = LocalOnlySocket


def main():
    source, weights, photo, result, resolution = sys.argv[1:]
    sys.path.insert(0,str(Path(source).resolve()))
    os.environ["SF3D_USE_CPU"]="1"
    import torch
    from PIL import Image
    from sf3d.system import SF3D
    torch.set_num_threads(min(6,os.cpu_count() or 1))
    model = SF3D.from_pretrained(str(Path(weights).resolve()),config_name="config.yaml",weight_name="model.safetensors").to("cpu").eval()
    with Image.open(photo) as img, torch.inference_mode():
        mesh,_ = model.run_image(img.convert("RGBA"),bake_resolution=int(resolution),remesh="none",vertex_count=-1)
    if len(mesh.vertices)==0 or len(mesh.faces)==0:
        raise RuntimeError("Empty SF3D mesh")
    mesh.export(result,include_normals=True)


if __name__=="__main__":
    main()
