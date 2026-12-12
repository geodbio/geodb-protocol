"""One self-contained binary glTF 2 per mesh, as the mesh layer contract asks:
plain geometry, a material colour, no node transform, positions written as
computed (the project's local grid, Z up)."""

import json
import struct

import numpy as np

MAX_MESH_BYTES = 104_857_600
MAX_TRIANGLES = 2_000_000


def outward(vertices, faces):
    """Triangles wound so the enclosed volume is positive: (faces, volume)."""
    a, b, c = (vertices[faces[:, i]] for i in range(3))
    volume = float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)
    return (faces[:, ::-1].copy(), -volume) if volume < 0 else (faces, volume)


def closed(faces):
    """True when every edge is shared by exactly two triangles."""
    edges = np.sort(np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    _, shared = np.unique(edges, axis=0, return_counts=True)
    return bool(len(shared) and np.all(shared == 2))


def write_glb(vertices, faces, color, generator="geodb-implicit"):
    positions = np.ascontiguousarray(vertices, dtype="<f4")
    indices = np.ascontiguousarray(faces, dtype="<u4").ravel()
    blob = positions.tobytes() + indices.tobytes()
    blob += b"\0" * (-len(blob) % 4)
    document = {
        "asset": {"version": "2.0", "generator": generator},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0, "mode": 4}]}],
        "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [c / 255.0 for c in color] + [1.0],
                                                "metallicFactor": 0.0, "roughnessFactor": 0.9},
                       "doubleSided": True}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": int(len(positions)), "type": "VEC3",
             "min": [float(v) for v in positions.min(axis=0)], "max": [float(v) for v in positions.max(axis=0)]},
            {"bufferView": 1, "componentType": 5125, "count": int(len(indices)), "type": "SCALAR"}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": positions.nbytes, "target": 34962},
                        {"buffer": 0, "byteOffset": positions.nbytes, "byteLength": indices.nbytes, "target": 34963}],
        "buffers": [{"byteLength": len(blob)}],
    }
    text = json.dumps(document, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    body = struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(blob), 0x004E4942) + blob
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body
