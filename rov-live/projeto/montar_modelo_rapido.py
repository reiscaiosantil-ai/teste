"""Builds models/aplicar_rapido.onnx (0.3.23): the per-frame step of the
high-rate path. Run once on the development machine (needs the `onnx`
package); the portable runtime only loads the resulting file.

    frame  uint8   [1, H, W, 3]   current camera frame (BGR)
    mapa   float32 [1, 6, h, w]   local affine correction: gain (3) + offset (3)
    nitidez float32 [1]           unsharp amount (0 = none)
    saida  uint8   [1, H, W, 3]   clip((x + nitidez·(x − média3×3(x)))·ganho + offset)

Every output pixel is the current pixel times a smooth gain plus a smooth
offset: nothing is synthesized.
"""
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto as T, helper as h, numpy_helper as nh


def build():
    def const(name, values, dtype):
        return nh.from_array(np.asarray(values, dtype), name)

    init = [const("eixo0", [0], np.int64), const("dois", [2], np.int64), const("quatro", [4], np.int64),
            const("partes", [3, 3], np.int64), const("meio", .5, np.float32),
            const("zero", 0., np.float32), const("teto", 255., np.float32),
            const("vazio", [], np.float32)]
    n = h.make_node
    nodes = [
        n("Cast", ["frame"], ["xf"], to=T.FLOAT),
        n("Transpose", ["xf"], ["x"], perm=[0, 3, 1, 2]),
        n("Shape", ["x"], ["forma"]),
        n("Slice", ["forma", "dois", "quatro", "eixo0"], ["hw"]),
        n("Shape", ["mapa"], ["forma_mapa"]),
        n("Slice", ["forma_mapa", "eixo0", "dois", "eixo0"], ["nc"]),
        n("Concat", ["nc", "hw"], ["tamanho"], axis=0),
        n("Resize", ["mapa", "vazio", "vazio", "tamanho"], ["cheio"], mode="linear",
          coordinate_transformation_mode="half_pixel"),
        n("Split", ["cheio", "partes"], ["ganho", "offset"], axis=1),
        n("AveragePool", ["x"], ["media"], kernel_shape=[3, 3], pads=[1, 1, 1, 1], count_include_pad=0),
        n("Sub", ["x", "media"], ["fino"]),
        n("Mul", ["fino", "nitidez"], ["realce"]),
        n("Add", ["x", "realce"], ["xs"]),
        n("Mul", ["xs", "ganho"], ["ya"]),
        n("Add", ["ya", "offset"], ["yb"]),
        n("Add", ["yb", "meio"], ["yr"]),
        n("Clip", ["yr", "zero", "teto"], ["yc"]),
        n("Transpose", ["yc"], ["yt"], perm=[0, 2, 3, 1]),
        n("Cast", ["yt"], ["saida"], to=T.UINT8),
    ]
    graph = h.make_graph(nodes, "aplicar_rapido", [
        h.make_tensor_value_info("frame", T.UINT8, [1, "H", "W", 3]),
        h.make_tensor_value_info("mapa", T.FLOAT, [1, 6, "h", "w"]),
        h.make_tensor_value_info("nitidez", T.FLOAT, [1])],
        [h.make_tensor_value_info("saida", T.UINT8, [1, "H", "W", 3])], init)
    model = h.make_model(graph, opset_imports=[h.make_opsetid("", 17)], producer_name="ROV Live")
    model.ir_version = 8
    onnx.checker.check_model(model)
    return model


if __name__ == "__main__":
    target = Path(__file__).parent / "models" / "aplicar_rapido.onnx"
    onnx.save(build(), target)
    print(target, target.stat().st_size, "bytes")
